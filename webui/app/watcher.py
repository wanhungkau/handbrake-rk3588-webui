"""监控文件夹：定时扫描目录，发现新的（且已写入完成的）视频自动加入队列。"""
import os
import threading
import time
import traceback

from . import db, fs, handbrake


class Watcher:
    def __init__(self):
        self.pending = {}   # path -> (size, mtime, first_stable_ts)
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self.last_scan = 0
        self.last_error = ""

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="watcher").start()

    def stop(self):
        self._stop.set()
        self._wake.set()

    def trigger(self):
        self._wake.set()

    def _loop(self):
        time.sleep(5)
        while not self._stop.is_set():
            try:
                self.scan_all()
                self.last_error = ""
            except Exception as e:  # noqa: BLE001
                self.last_error = str(e)
                traceback.print_exc()
            interval = max(5, int(db.get_setting("watch_interval") or 30))
            self._wake.wait(interval)
            self._wake.clear()

    @staticmethod
    def _iter_files(rule):
        d = rule["data"]
        root = d.get("watch_dir")
        if not root or not os.path.isdir(root):
            return
        exts = None
        if d.get("extensions"):
            exts = {"." + e.strip().lower().lstrip(".") for e in d["extensions"].split(",") if e.strip()}
        exts = exts or fs.video_exts()
        excl = fs.exclude_exts()
        if d.get("recursive", True):
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = [x for x in dirnames if not x.startswith((".", "@"))]
                for f in filenames:
                    if not fs.is_temp(f) and fs.is_video(f, exts, excl):
                        yield os.path.join(dirpath, f), root
        else:
            for f in os.listdir(root):
                p = os.path.join(root, f)
                if os.path.isfile(p) and not fs.is_temp(f) and fs.is_video(f, exts, excl):
                    yield p, root

    def baseline(self, rule):
        """把目录中现有文件标记为已处理（新建规则且不处理已有文件时使用）。"""
        now = time.time()
        for path, _ in self._iter_files(rule):
            try:
                st = os.stat(path)
            except OSError:
                continue
            db.ex("INSERT OR REPLACE INTO watch_seen(path, size, mtime, rule_id, seen_at) "
                  "VALUES(?,?,?,?,?)", (path, st.st_size, st.st_mtime, rule["id"], now))

    def scan_all(self):
        self.last_scan = time.time()
        active = {r["source"] for r in db.q(
            "SELECT source FROM jobs WHERE status IN ('queued','running','paused')")}
        for rule in db.list_rules():
            if rule["enabled"]:
                self._scan_rule(rule, active)

    def scan_rule_now(self, rid):
        rule = db.get_rule(rid)
        if not rule:
            return 0
        active = {r["source"] for r in db.q(
            "SELECT source FROM jobs WHERE status IN ('queued','running','paused')")}
        return self._scan_rule(rule, active)

    def _scan_rule(self, rule, active):
        d = rule["data"]
        stable = max(0, int(d.get("stable_seconds", 60) or 0))
        now = time.time()
        added = 0
        for path, root in self._iter_files(rule):
            if path in active:
                continue
            try:
                st = os.stat(path)
            except OSError:
                continue
            seen = db.q1("SELECT size, mtime FROM watch_seen WHERE path=?", (path,))
            if seen and seen["size"] == st.st_size and abs((seen["mtime"] or 0) - st.st_mtime) < 1:
                continue
            with self.lock:
                prev = self.pending.get(path)
                if prev and prev[0] == st.st_size and prev[1] == st.st_mtime:
                    first = prev[2]
                else:
                    first = now
                    self.pending[path] = (st.st_size, st.st_mtime, now)
                if now - first < stable or now - st.st_mtime < stable:
                    continue
                self.pending.pop(path, None)
            self._enqueue(rule, path, root, st)
            active.add(path)
            added += 1
        return added

    @staticmethod
    def _enqueue(rule, path, root, st):
        d = rule["data"]
        prof_name, prof = "", None
        if d.get("profile_id"):
            p = db.get_profile(d["profile_id"])
            if p:
                prof_name, prof = p["name"], p["data"]
        if prof is None:
            prof = d.get("profile") or handbrake.DEFAULT_PROFILE
            prof_name = prof_name or rule["name"]
        rel = os.path.relpath(os.path.dirname(path), root)
        rel_dir = "" if rel == "." else rel
        db.add_job(path, prof_name, handbrake.normalize_profile(prof), d.get("output") or {},
                   rel_dir=rel_dir, origin=f"watch:{rule['id']}", src_size=st.st_size)
        db.ex("INSERT OR REPLACE INTO watch_seen(path, size, mtime, rule_id, seen_at) "
              "VALUES(?,?,?,?,?)", (path, st.st_size, st.st_mtime, rule["id"], time.time()))

    def pending_count(self):
        with self.lock:
            return len(self.pending)


watcher = Watcher()
