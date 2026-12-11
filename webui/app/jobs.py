"""任务队列：调度、执行 HandBrakeCLI、进度跟踪、后续处理。"""
import datetime
import os
import re
import shutil
import signal
import subprocess
import threading
import time
import traceback

from . import config, db, handbrake, notify

IS_POSIX = os.name == "posix"


def _now():
    return time.time()


def _sanitize_name(name):
    name = re.sub(r"[\x00/\\]", "_", name).strip()
    return name or "output"


def render_name(template, src, profile_name, profile):
    stem, ext = os.path.splitext(os.path.basename(src))
    now = datetime.datetime.now()
    values = {
        "name": stem,
        "ext": ext.lstrip("."),
        "parent": os.path.basename(os.path.dirname(src)),
        "date": now.strftime("%Y%m%d"),
        "time": now.strftime("%H%M%S"),
        "encoder": (profile.get("video") or {}).get("encoder", ""),
        "profile": profile_name or "",
    }
    out = template or "{name}"
    for k, v in values.items():
        out = out.replace("{" + k + "}", str(v))
    return _sanitize_name(out)


def _unique_path(path, reserved):
    base, ext = os.path.splitext(path)
    n = 1
    cand = path
    while os.path.exists(cand) or cand in reserved:
        cand = f"{base} ({n}){ext}"
        n += 1
    return cand


def _chown(path):
    if not IS_POSIX or config.OUTPUT_UID < 0:
        return
    try:
        os.chown(path, config.OUTPUT_UID, config.OUTPUT_GID if config.OUTPUT_GID >= 0 else -1)
    except OSError:
        pass


def _makedirs(path):
    """逐级创建目录，并把新建的目录交给 NAS 用户。"""
    path = os.path.normpath(path)
    missing = []
    while path and not os.path.isdir(path):
        missing.append(path)
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    for d in reversed(missing):
        os.makedirs(d, exist_ok=True)
        _chown(d)


class Runner(threading.Thread):
    def __init__(self, mgr, job_id):
        super().__init__(daemon=True, name=f"job-{job_id}")
        self.mgr = mgr
        self.job_id = job_id
        self.proc = None
        self.cancelled = False
        self.paused = False
        self.final_path = None
        self.tmp_path = None
        self.stderr_tail = []
        self.log_fh = None

    # ---------------------------------------------------------- 控制
    def _signal(self, sig):
        if not self.proc or self.proc.poll() is not None:
            return
        try:
            if IS_POSIX:
                os.killpg(os.getpgid(self.proc.pid), sig)
            else:
                self.proc.terminate()
        except (OSError, ProcessLookupError):
            pass

    def pause(self):
        if IS_POSIX and not self.paused:
            self._signal(signal.SIGSTOP)
            self.paused = True
            self.mgr.set_live(self.job_id, status="paused")
            db.update_job(self.job_id, status="paused")

    def resume(self):
        if IS_POSIX and self.paused:
            self._signal(signal.SIGCONT)
            self.paused = False
            self.mgr.set_live(self.job_id, status="running")
            db.update_job(self.job_id, status="running")

    def cancel(self):
        self.cancelled = True
        if self.paused:
            self.resume()
        self._signal(signal.SIGINT if IS_POSIX else signal.SIGTERM)

        def killer():
            time.sleep(15)
            if self.proc and self.proc.poll() is None:
                self._signal(signal.SIGKILL if IS_POSIX else signal.SIGTERM)
        threading.Thread(target=killer, daemon=True).start()

    # ---------------------------------------------------------- 执行
    def log(self, text):
        if self.log_fh:
            self.log_fh.write(text if text.endswith("\n") else text + "\n")
            self.log_fh.flush()

    def _read_stderr(self, stream):
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", "replace")
            self.log(line)
            self.stderr_tail.append(line.rstrip())
            if len(self.stderr_tail) > 40:
                self.stderr_tail.pop(0)

    def _prepare_output(self, job):
        """计算最终输出路径；返回 None 表示应跳过。"""
        prof = handbrake.normalize_profile(job["profile"])
        out = job["output"] or {}
        src = job["source"]
        ext = handbrake.CONTAINERS.get(prof["format"], ".mp4")
        if out.get("same_as_source") or not out.get("output_dir"):
            base_dir = os.path.dirname(src)
        else:
            base_dir = out["output_dir"]
            if out.get("keep_structure") and job.get("rel_dir"):
                base_dir = os.path.join(base_dir, job["rel_dir"])
        name = render_name(out.get("name_template") or "{name}", src, job.get("profile_name"), prof)
        final = os.path.normpath(os.path.join(base_dir, name + ext))
        conflict = out.get("conflict") or "rename"
        with self.mgr.lock:
            same_as_src = os.path.normpath(src) == final
            exists = os.path.exists(final) or final in self.mgr.reserved
            if exists or same_as_src:
                if conflict == "skip" and not same_as_src:
                    return None, base_dir
                if conflict == "rename" or same_as_src or final in self.mgr.reserved:
                    final = _unique_path(final, self.mgr.reserved)
            self.mgr.reserved.add(final)
        return final, base_dir

    def run(self):
        job = db.get_job(self.job_id)
        log_path = os.path.join(config.LOG_DIR, f"{self.job_id}.log")
        status, error = "failed", ""
        try:
            self.log_fh = open(log_path, "w", encoding="utf-8")
            src = job["source"]
            if not os.path.isfile(src):
                raise RuntimeError(f"源文件不存在 / source not found: {src}")
            final, base_dir = self._prepare_output(job)
            if final is None:
                status, error = "skipped", "输出文件已存在 / output exists"
                self.log(error)
                return
            self.final_path = final
            _makedirs(os.path.dirname(final))
            stem, ext = os.path.splitext(os.path.basename(final))
            self.tmp_path = os.path.join(os.path.dirname(final), f".{stem}.hbpart{ext}")
            args = handbrake.build_args(job["profile"], src, self.tmp_path)
            cmd_str = handbrake.format_command(args)
            db.update_job(self.job_id, status="running", started_at=_now(), output=final,
                          command=cmd_str, src_size=os.path.getsize(src), error="")
            self.mgr.set_live(self.job_id, status="running", progress=0, fps=0, avg_fps=0, eta=0,
                              output=final, started_at=_now(), phase="")
            self.log(f"# Source : {src}\n# Output : {final}\n# Command: {cmd_str}\n")
            if self.cancelled:
                status, error = "cancelled", ""
                return

            popen_kw = {"start_new_session": True} if IS_POSIX else {}
            self.proc = subprocess.Popen([config.HANDBRAKE_CLI, *args], stdout=subprocess.PIPE,
                                         stderr=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                         **popen_kw)
            t_err = threading.Thread(target=self._read_stderr, args=(self.proc.stderr,), daemon=True)
            t_err.start()
            self._read_progress(self.proc.stdout)
            rc = self.proc.wait()
            t_err.join(timeout=5)
            self.log(f"\n# HandBrakeCLI exit code: {rc}")

            if self.cancelled:
                status, error = "cancelled", ""
            elif rc == 0 and os.path.isfile(self.tmp_path) and os.path.getsize(self.tmp_path) > 0:
                os.replace(self.tmp_path, final)
                self.tmp_path = None
                _chown(final)
                st = os.stat(final)
                db.ex("INSERT OR REPLACE INTO watch_seen(path, size, mtime, rule_id, seen_at) "
                      "VALUES(?,?,?,0,?)", (final, st.st_size, st.st_mtime, _now()))
                out_meta = self._probe_output(final, job)
                db.update_job(self.job_id, out_size=st.st_size, **out_meta)
                status = "done"
                error = self._post_process(job, src)
            else:
                status = "failed"
                error = self._extract_error(rc)
        except Exception as e:  # noqa: BLE001
            status = "cancelled" if self.cancelled else "failed"
            error = str(e)
            self.log("\n# ERROR: " + str(e) + "\n" + traceback.format_exc())
        finally:
            if self.tmp_path and os.path.exists(self.tmp_path):
                try:
                    os.remove(self.tmp_path)
                except OSError:
                    pass
            if self.log_fh:
                self.log_fh.close()
            self.mgr.on_finished(self, status, error)

    def _read_progress(self, stream):
        parser = handbrake.JsonBlockParser()
        last_db = 0
        for raw in iter(stream.readline, b""):
            line = raw.decode("utf-8", "replace")
            res = parser.feed(line)
            info = None
            if res and res[0] == "Progress":
                info = self._parse_json_progress(res[1])
            elif res is None and "Encoding: task" in line:
                m = handbrake.PLAIN_PROGRESS_RE.search(line)
                if m:
                    info = {"progress": float(m.group(3)), "phase": f"{m.group(1)}/{m.group(2)}"}
                    if m.group(4):
                        info.update(fps=float(m.group(4)), avg_fps=float(m.group(5)),
                                    eta=int(m.group(6)) * 3600 + int(m.group(7)) * 60 + int(m.group(8)))
            if info:
                self.mgr.set_live(self.job_id, **info)
                if _now() - last_db > 5:
                    last_db = _now()
                    db.update_job(self.job_id, progress=info.get("progress", 0),
                                  fps=info.get("fps", 0), avg_fps=info.get("avg_fps", 0),
                                  eta=info.get("eta", 0))

    @staticmethod
    def _parse_json_progress(obj):
        state = obj.get("State", "")
        if state == "WORKING":
            w = obj.get("Working") or {}
            pass_count = w.get("PassCount", 1) or 1
            phase = f"{w.get('Pass', 1)}/{pass_count}" if pass_count > 1 else ""
            return {"progress": round(float(w.get("Progress", 0)) * 100, 2),
                    "fps": round(float(w.get("Rate", 0)), 1),
                    "avg_fps": round(float(w.get("RateAvg", 0)), 1),
                    "eta": int(w.get("ETASeconds", 0) or 0), "phase": phase}
        if state == "SCANNING":
            s = obj.get("Scanning") or {}
            return {"phase": "scanning", "progress": round(float(s.get("Progress", 0)) * 100, 2)}
        if state == "MUXING":
            return {"phase": "muxing", "progress": 99.9}
        return None

    def _probe_output(self, final_path, job):
        """转码完成后扫描输出视频的编码格式、分辨率与帧率。"""
        fallback_enc = ((job.get("profile") or {}).get("video") or {}).get("encoder", "")
        try:
            info = handbrake.scan(final_path)
            return {
                "out_codec": (info.get("video_codec") or fallback_enc or "").strip(),
                "out_width": int(info.get("width") or 0),
                "out_height": int(info.get("height") or 0),
                "out_fps": round(float(info.get("fps") or 0), 3),
            }
        except Exception as e:  # noqa: BLE001
            self.log(f"# 输出信息探测跳过 / output probe skipped: {e}")
            return {"out_codec": fallback_enc, "out_width": 0, "out_height": 0, "out_fps": 0}

    def _extract_error(self, rc):
        interesting = [l for l in self.stderr_tail
                       if re.search(r"error|fail|invalid|unable|cannot|not found|unknown", l, re.I)]
        msg = "\n".join((interesting or self.stderr_tail)[-6:])
        return f"exit code {rc}\n{msg}".strip()

    def _post_process(self, job, src):
        out = job["output"] or {}
        action = out.get("source_action") or "keep"
        try:
            if action == "delete":
                os.remove(src)
                self.log(f"# 已删除源文件 / source deleted: {src}")
            elif action == "move" and out.get("move_dir"):
                dest_dir = out["move_dir"]
                if out.get("keep_structure") and job.get("rel_dir"):
                    dest_dir = os.path.join(dest_dir, job["rel_dir"])
                _makedirs(dest_dir)
                dest = _unique_path(os.path.join(dest_dir, os.path.basename(src)), set())
                shutil.move(src, dest)
                self.log(f"# 已移动源文件 / source moved: {dest}")
        except OSError as e:
            self.log(f"# 源文件处理失败 / source action failed: {e}")
            return f"源文件处理失败 / source action failed: {e}"
        return ""


class JobManager:
    def __init__(self):
        self.lock = threading.RLock()
        self.runners = {}
        self.reserved = set()
        self.live = {}
        self.finished_since_idle = {"done": 0, "failed": 0, "cancelled": 0, "skipped": 0}
        self._stop = threading.Event()
        self._last_cleanup = 0

    def start(self):
        # 容器重启时，把中断的任务重新排队
        db.ex("UPDATE jobs SET status='queued', progress=0, fps=0, avg_fps=0, eta=0 "
              "WHERE status IN ('running','paused')")
        threading.Thread(target=self._loop, daemon=True, name="scheduler").start()

    def stop(self):
        self._stop.set()
        with self.lock:
            runners = list(self.runners.values())
        for r in runners:
            r.cancel()

    def _loop(self):
        while not self._stop.is_set():
            try:
                self._schedule()
                if _now() - self._last_cleanup > 3600:
                    self._last_cleanup = _now()
                    self._cleanup_history()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            self._stop.wait(1)

    def _schedule(self):
        s = db.get_settings()
        if s.get("queue_paused"):
            return
        max_c = max(1, int(s.get("max_concurrent") or 1))
        with self.lock:
            while len(self.runners) < max_c:
                exclude = list(self.runners.keys()) or [-1]
                marks = ",".join("?" * len(exclude))
                row = db.q1(f"SELECT id FROM jobs WHERE status='queued' AND id NOT IN ({marks}) "
                            f"ORDER BY position, id LIMIT 1", exclude)
                if not row:
                    break
                db.update_job(row["id"], status="running", started_at=_now())
                r = Runner(self, row["id"])
                self.runners[row["id"]] = r
                self.live[row["id"]] = {"status": "running", "progress": 0}
                r.start()

    def _cleanup_history(self):
        days = int(db.get_setting("history_keep_days") or 0)
        if days <= 0:
            return
        cutoff = _now() - days * 86400
        for row in db.q("SELECT id FROM jobs WHERE status IN ('done','failed','cancelled','skipped') "
                        "AND finished_at < ?", (cutoff,)):
            self.delete_job(row["id"])

    def set_live(self, jid, **kw):
        with self.lock:
            self.live.setdefault(jid, {}).update(kw)

    def on_finished(self, runner, status, error):
        jid = runner.job_id
        with self.lock:
            self.runners.pop(jid, None)
            self.live.pop(jid, None)
            if runner.final_path:
                self.reserved.discard(runner.final_path)
            self.finished_since_idle[status] = self.finished_since_idle.get(status, 0) + 1
        fields = {"status": status, "finished_at": _now(), "error": error or "", "fps": 0, "eta": 0}
        if status == "done":
            fields["progress"] = 100
        db.update_job(jid, **fields)
        job = db.get_job(jid)
        if job:
            notify.job_event(job)
        self._check_queue_done()

    def _check_queue_done(self):
        with self.lock:
            if self.runners:
                return
            if db.q1("SELECT 1 AS x FROM jobs WHERE status='queued' LIMIT 1"):
                return
            stats = dict(self.finished_since_idle)
            self.finished_since_idle = {k: 0 for k in stats}
        if sum(stats.values()) > 0:
            notify.queue_done(stats)

    # ---------------------------------------------------------- 操作
    def pause_job(self, jid):
        with self.lock:
            r = self.runners.get(jid)
        if r:
            r.pause()
            return True
        return False

    def resume_job(self, jid):
        with self.lock:
            r = self.runners.get(jid)
        if r:
            r.resume()
            return True
        return False

    def cancel_job(self, jid):
        with self.lock:
            r = self.runners.get(jid)
        if r:
            r.cancel()
            return True
        job = db.get_job(jid)
        if job and job["status"] == "queued":
            db.update_job(jid, status="cancelled", finished_at=_now())
            return True
        return False

    def retry_job(self, jid):
        job = db.get_job(jid)
        if not job or job["status"] in db.ACTIVE_STATUSES:
            return False
        pos = (db.q1("SELECT MAX(position) AS m FROM jobs")["m"] or 0) + 1
        db.update_job(jid, status="queued", progress=0, fps=0, avg_fps=0, eta=0, error="",
                      output="", out_size=0, out_codec="", out_width=0, out_height=0, out_fps=0,
                      started_at=None, finished_at=None, position=pos)
        return True

    def delete_job(self, jid):
        with self.lock:
            if jid in self.runners:
                return False
        db.ex("DELETE FROM jobs WHERE id=? AND status NOT IN ('running','paused')", (jid,))
        try:
            os.remove(os.path.join(config.LOG_DIR, f"{jid}.log"))
        except OSError:
            pass
        return True

    def move_job(self, jid, direction):
        queued = db.q("SELECT id, position FROM jobs WHERE status='queued' ORDER BY position, id")
        ids = [r["id"] for r in queued]
        if jid not in ids:
            return False
        i = ids.index(jid)
        if direction == "top":
            ids.insert(0, ids.pop(i))
        elif direction == "bottom":
            ids.append(ids.pop(i))
        elif direction == "up" and i > 0:
            ids[i - 1], ids[i] = ids[i], ids[i - 1]
        elif direction == "down" and i < len(ids) - 1:
            ids[i + 1], ids[i] = ids[i], ids[i + 1]
        base = min((r["position"] for r in queued), default=0)
        for n, x in enumerate(ids):
            db.update_job(x, position=base + n)
        return True

    def live_info(self, jid):
        with self.lock:
            return dict(self.live.get(jid, {}))

    def running_count(self):
        with self.lock:
            return len(self.runners)


manager = JobManager()
