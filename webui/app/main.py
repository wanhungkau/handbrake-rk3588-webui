"""FastAPI 入口：REST API + 静态网页。"""
import datetime
import json
import mimetypes
import os
import re
import threading
import time
from contextlib import asynccontextmanager

from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from . import auth, config, db, fs, handbrake, notify, system
from .jobs import _makedirs, manager
from .watcher import watcher

STATIC_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static")


def _seed_profiles():
    existing = db.list_profiles()
    h265_name = "RKMPP H.265 通用不限分辨率 (推荐)"
    h264_name = "RKMPP H.264 通用不限分辨率 (兼容)"

    h265_prof = handbrake.normalize_profile({
        "video": {"encoder": "h265_rkmpp", "rc": "bitrate", "bitrate": 18000, "hw_decode": "rkmpp", "encopts": ""},
        "picture": {"max_width": 0, "max_height": 0, "crop_mode": "none"},
        "filters": {"deinterlace": "off", "denoise": "off", "deblock": "off", "sharpen": "off",
                    "rotate": "", "grayscale": False},
        "audio": {"select": "all", "encoder": "copy", "fallback": "av_aac", "bitrate": 0, "mixdown": ""},
        "subtitle": {"select": "all", "burn": False, "default": False},
        "container": {"optimize": "on", "markers": "", "keep_metadata": "on"},
    })
    h264_prof = handbrake.normalize_profile({
        "video": {"encoder": "h264_rkmpp", "rc": "bitrate", "bitrate": 20000, "hw_decode": "rkmpp", "encopts": ""},
        "picture": {"max_width": 0, "max_height": 0, "crop_mode": "none"},
        "filters": {"deinterlace": "off", "denoise": "off", "deblock": "off", "sharpen": "off",
                    "rotate": "", "grayscale": False},
        "audio": {"select": "all", "encoder": "copy", "fallback": "av_aac", "bitrate": 0, "mixdown": ""},
        "subtitle": {"select": "all", "burn": False, "default": False},
        "container": {"optimize": "on", "markers": "", "keep_metadata": "on"},
    })

    if not existing:
        db.save_profile(None, h265_name, h265_prof)
        db.save_profile(None, h264_name, h264_prof)
        db.set_setting("seeded_rkmpp_universal", True)
        db.set_setting("migrated_profiles_v130", True)
        return

    # 一次性平滑迁移：移除旧版默认模板（保留用户自建配置），并确保新版 H.265/H.264 通用不限分辨率配置就绪
    if not db.get_setting("migrated_profiles_v130"):
        by_name = {p["name"]: p for p in existing}
        if h265_name in by_name:
            h265_id = by_name[h265_name]["id"]
            db.save_profile(h265_id, h265_name, h265_prof)
        else:
            h265_id = db.save_profile(None, h265_name, h265_prof)

        if h264_name in by_name:
            h264_id = by_name[h264_name]["id"]
        else:
            h264_id = db.save_profile(None, h264_name, h264_prof)

        legacy_map = {
            "RKMPP H.265 (推荐 / Recommended)": h265_id,
            "RKMPP H.264 (通用兼容 / Compatible)": h264_id,
            "RKMPP H.264 通用兼容 / Compatible": h264_id,
        }
        legacy_id_remap = {
            by_name[old_name]["id"]: new_id
            for old_name, new_id in legacy_map.items()
            if old_name in by_name
        }
        if legacy_id_remap:
            # 若监控规则引用了旧默认配置 ID，自动迁移到对应新版配置 ID
            for rule in db.list_rules():
                data = rule.get("data") or {}
                old_pid = data.get("profile_id")
                if old_pid in legacy_id_remap:
                    data["profile_id"] = legacy_id_remap[old_pid]
                    db.save_rule(rule["id"], rule["name"], bool(rule["enabled"]), data)
            for old_id in legacy_id_remap:
                db.delete_profile(old_id)

        db.set_setting("seeded_rkmpp_universal", True)
        db.set_setting("migrated_profiles_v130", True)


@asynccontextmanager
async def lifespan(_app):
    db.init()
    _seed_profiles()
    manager.start()
    watcher.start()
    threading.Thread(target=handbrake.capabilities, daemon=True).start()
    yield
    watcher.stop()
    manager.stop()


app = FastAPI(title="HandBrake RK3588 WebUI", lifespan=lifespan, docs_url=None, redoc_url=None)

PUBLIC_API = {"/api/login", "/api/auth"}


@app.middleware("http")
async def auth_middleware(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and path not in PUBLIC_API:
        if not auth.verify_token(request.cookies.get(auth.COOKIE_NAME)):
            return JSONResponse({"detail": "unauthorized"}, status_code=401)
    resp = await call_next(request)
    if path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    elif path.startswith("/static/") and not path.startswith("/static/vendor/"):
        # 避免升级重建后浏览器继续使用旧版 JS/CSS 缓存
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def _client_ip(request: Request):
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _err(status, msg):
    raise HTTPException(status_code=status, detail=msg)


# ================================================================ 登录
@app.get("/api/auth")
def auth_status(request: Request):
    return {"enabled": auth.enabled(),
            "authenticated": auth.verify_token(request.cookies.get(auth.COOKIE_NAME))}


@app.post("/api/login")
def login(request: Request, body: dict = Body(...)):
    ip = _client_ip(request)
    if not auth.enabled():
        return {"ok": True}
    if auth.locked_out(ip):
        _err(429, "too many attempts, try again later")
    if not auth.check_password(body.get("password", "")):
        auth.record_failure(ip)
        _err(401, "wrong password")
    auth.clear_failures(ip)
    remember = bool(body.get("remember", True))
    days = config.SESSION_DAYS if remember else 1
    resp = JSONResponse({"ok": True})
    resp.set_cookie(auth.COOKIE_NAME, auth.make_token(days), httponly=True, samesite="lax",
                    max_age=days * 86400 if remember else None)
    return resp


@app.post("/api/logout")
def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE_NAME)
    return resp


# ================================================================ 总览
def _merge_live(job):
    live = manager.live_info(job["id"])
    if live:
        job.update({k: v for k, v in live.items() if k != "output" or v})
    return job


def _rkmpp_status():
    """汇总 RKMPP 硬编环境状态（编码器能力 + Linux 硬件设备节点）。"""
    caps = handbrake._caps_cache
    checked = caps is not None
    encoders = [e for e in (caps or {}).get("video_encoders", []) if "rkmpp" in e]
    hw_decode = "rkmpp" in ((caps or {}).get("hw_decoders") or [])
    is_linux = os.name == "posix"
    devices = {
        "mpp_service": os.path.exists("/dev/mpp_service") if is_linux else True,
        "rga": os.path.exists("/dev/rga") if is_linux else True,
        "dri": os.path.exists("/dev/dri") if is_linux else True,
    }
    available = bool(checked and caps.get("ok") and encoders and devices["mpp_service"])
    return {
        "checked": checked,
        "available": available,
        "encoders": encoders,
        "hw_decode": hw_decode,
        "devices": devices,
    }


@app.get("/api/state")
def state():
    s = db.get_settings()
    active = db.q(f"SELECT {db.JOB_LIST_FIELDS} FROM jobs WHERE status IN ('queued','running','paused') "
                  "ORDER BY CASE status WHEN 'queued' THEN 1 ELSE 0 END, position, id")
    active = [_merge_live(j) for j in active]
    counts = {r["status"]: r["n"] for r in db.q("SELECT status, COUNT(*) AS n FROM jobs GROUP BY status")}
    return {
        "queue": {"paused": bool(s.get("queue_paused")), "max_concurrent": s.get("max_concurrent", 1),
                  "running": manager.running_count(),
                  "queued": sum(1 for j in active if j["status"] == "queued")},
        "jobs": active,
        "counts": counts,
        "system": system.status(),
        "rkmpp": _rkmpp_status(),
        "watcher": {"last_scan": watcher.last_scan, "pending": watcher.pending_count(),
                    "error": watcher.last_error},
    }


@app.get("/api/system/disks")
def disks():
    return system.disks()


# ================================================================ 队列
@app.post("/api/queue/{action}")
def queue_action(action: str, body: dict = Body(default={})):
    if action == "pause":
        db.set_setting("queue_paused", True)
    elif action == "resume":
        db.set_setting("queue_paused", False)
    elif action == "concurrency":
        n = int(body.get("value", 1))
        db.set_setting("max_concurrent", max(1, min(n, 8)))
    elif action == "clear":
        db.ex("UPDATE jobs SET status='cancelled', finished_at=? WHERE status='queued'", (time.time(),))
    else:
        _err(404, "unknown action")
    return {"ok": True}


# ================================================================ 任务
def _resolve_profile(body):
    pid = body.get("profile_id")
    if pid:
        p = db.get_profile(int(pid))
        if not p:
            _err(400, "profile not found")
        return p["name"], handbrake.normalize_profile(p["data"])
    return body.get("profile_name") or "Custom", handbrake.normalize_profile(body.get("profile") or {})


def _validate_output(out):
    out = dict(out or {})
    try:
        if out.get("output_dir") and not out.get("same_as_source"):
            out["output_dir"] = fs.check_path(out["output_dir"], must_exist=False)
        if out.get("source_action") == "move":
            if not out.get("move_dir"):
                _err(400, "move_dir required")
            out["move_dir"] = fs.check_path(out["move_dir"], must_exist=False)
    except fs.PathError as e:
        _err(400, str(e))
    if out.get("conflict") not in ("rename", "overwrite", "skip"):
        out["conflict"] = "rename"
    return out


@app.post("/api/jobs")
def create_jobs(body: dict = Body(...)):
    paths = body.get("paths") or []
    if not paths:
        _err(400, "no files selected")
    name, profile = _resolve_profile(body)
    out = _validate_output(body.get("output"))
    try:
        files = fs.expand(
            paths,
            recursive=bool(body.get("recursive", True)),
            skip_transcoded=bool(body.get("skip_transcoded", False)),
        )
    except fs.PathError as e:
        _err(400, str(e))
    ids = []
    for f, rel in files:
        try:
            size = os.path.getsize(f)
        except OSError:
            size = 0
        ids.append(db.add_job(f, name, profile, out, rel_dir=rel, src_size=size))
    return {"ok": True, "count": len(ids), "ids": ids}


def _parse_date_ts(val, end_of_day=False):
    if not val:
        return None
    try:
        dt = datetime.datetime.strptime(val.strip(), "%Y-%m-%d")
        if end_of_day:
            dt += datetime.timedelta(days=1)
        return dt.timestamp()
    except ValueError:
        return None


@app.get("/api/jobs")
def list_jobs(scope: str = "history", status: str = "", profile: str = "",
              date_from: str = "", date_to: str = "", q: str = "", page: int = 1, size: int = 50):
    if scope == "active":
        return state()["jobs"]
    where, params = ["status IN ('done','failed','cancelled','skipped')"], []
    if status:
        where.append("status=?")
        params.append(status)
    if profile:
        where.append("profile_name=?")
        params.append(profile)
    ts_from = _parse_date_ts(date_from, end_of_day=False)
    if ts_from is not None:
        where.append("finished_at >= ?")
        params.append(ts_from)
    ts_to = _parse_date_ts(date_to, end_of_day=True)
    if ts_to is not None:
        where.append("finished_at < ?")
        params.append(ts_to)
    if q:
        where.append("(source LIKE ? OR output LIKE ?)")
        params += [f"%{q}%", f"%{q}%"]
    w = " AND ".join(where)
    total = db.q1(f"SELECT COUNT(*) AS n FROM jobs WHERE {w}", params)["n"]
    st_row = db.q1(
        f"SELECT COUNT(*) AS done_count, "
        f"COALESCE(SUM(src_size), 0) AS src_bytes, "
        f"COALESCE(SUM(out_size), 0) AS out_bytes "
        f"FROM jobs WHERE {w} AND status='done' AND out_size > 0",
        params,
    ) or {"done_count": 0, "src_bytes": 0, "out_bytes": 0}
    src_b = int(st_row["src_bytes"] or 0)
    out_b = int(st_row["out_bytes"] or 0)
    saved_b = max(0, src_b - out_b)
    ratio_pct = round(100.0 * out_b / src_b, 1) if src_b > 0 else 0.0
    stats = {
        "done_count": int(st_row["done_count"] or 0),
        "src_bytes": src_b,
        "out_bytes": out_b,
        "saved_bytes": saved_b,
        "ratio_pct": ratio_pct,
    }
    size = max(1, min(size, 500))
    rows = db.q(f"SELECT {db.JOB_LIST_FIELDS} FROM jobs WHERE {w} "
                f"ORDER BY finished_at DESC, id DESC LIMIT ? OFFSET ?",
                (*params, size, (max(page, 1) - 1) * size))
    hist_profiles = [r["profile_name"] for r in db.q(
        "SELECT DISTINCT profile_name FROM jobs "
        "WHERE status IN ('done','failed','cancelled','skipped') AND profile_name != '' "
        "ORDER BY profile_name")]
    return {"total": total, "items": rows, "profiles": hist_profiles, "stats": stats}


@app.get("/api/jobs/{jid}")
def job_detail(jid: int):
    job = db.get_job(jid)
    if not job:
        _err(404, "job not found")
    return _merge_live(job)


@app.get("/api/jobs/{jid}/log")
def job_log(jid: int, offset: int = 0):
    path = os.path.join(config.LOG_DIR, f"{jid}.log")
    if not os.path.exists(path):
        return {"text": "", "offset": 0, "size": 0}
    size = os.path.getsize(path)
    if offset > size:
        offset = 0
    start = offset if offset else max(0, size - 200_000)
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read(min(size - start, 500_000))
    return {"text": data.decode("utf-8", "replace"), "offset": start + len(data), "size": size}


@app.post("/api/jobs/{jid}/{action}")
def job_action(jid: int, action: str):
    actions = {
        "pause": manager.pause_job, "resume": manager.resume_job, "cancel": manager.cancel_job,
        "retry": manager.retry_job,
        "up": lambda j: manager.move_job(j, "up"), "down": lambda j: manager.move_job(j, "down"),
        "top": lambda j: manager.move_job(j, "top"), "bottom": lambda j: manager.move_job(j, "bottom"),
    }
    fn = actions.get(action)
    if not fn:
        _err(404, "unknown action")
    return {"ok": bool(fn(jid))}


@app.delete("/api/jobs/{jid}")
def job_delete(jid: int):
    return {"ok": manager.delete_job(jid)}


@app.post("/api/history/clear")
def history_clear(body: dict = Body(default={})):
    statuses = body.get("statuses") or list(db.FINISHED_STATUSES)
    statuses = [s for s in statuses if s in db.FINISHED_STATUSES]
    if not statuses:
        return {"ok": True, "count": 0}
    marks = ",".join("?" * len(statuses))
    rows = db.q(f"SELECT id FROM jobs WHERE status IN ({marks})", statuses)
    for r in rows:
        manager.delete_job(r["id"])
    return {"ok": True, "count": len(rows)}


# ================================================================ 文件
@app.get("/api/fs")
def fs_list(path: str = "", all_mounts: int = 0):
    try:
        return fs.list_dir(path, all_mounts=bool(all_mounts))
    except fs.PathError as e:
        _err(400, str(e))


@app.post("/api/fs/count")
def fs_count(body: dict = Body(...)):
    try:
        files = fs.expand(
            body.get("paths") or [],
            recursive=bool(body.get("recursive", True)),
            skip_transcoded=bool(body.get("skip_transcoded", False)),
        )
    except fs.PathError as e:
        _err(400, str(e))
    return {"count": len(files), "size": sum(os.path.getsize(f) for f, _ in files if os.path.exists(f))}


@app.get("/api/media/stream")
def media_stream(request: Request, path: str = ""):
    """支持 HTTP Range 的本地媒体流式预览（严格限制在允许目录内）。"""
    try:
        target = fs.check_path(path, must_exist=True)
    except fs.PathError as e:
        _err(400, str(e))
    if not os.path.isfile(target):
        _err(404, "file not found")
    file_size = os.path.getsize(target)
    mime = mimetypes.guess_type(target)[0] or "application/octet-stream"
    if target.lower().endswith(".mkv"):
        mime = "video/x-matroska"
    range_header = request.headers.get("range")
    chunk_size = 256 * 1024

    def _iter_file(start_pos, length):
        with open(target, "rb") as fh:
            fh.seek(start_pos)
            remaining = length
            while remaining > 0:
                data = fh.read(min(chunk_size, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    if range_header and range_header.startswith("bytes="):
        spec = range_header[6:].split(",")[0].strip()
        start_s, _, end_s = spec.partition("-")
        try:
            if start_s == "":
                suffix = int(end_s)
                start = max(0, file_size - suffix)
                end = file_size - 1
            else:
                start = int(start_s)
                end = int(end_s) if end_s else file_size - 1
        except ValueError:
            _err(416, "invalid range")
        if start < 0 or start >= file_size or end < start:
            _err(416, "range not satisfiable")
        end = min(end, file_size - 1)
        length = end - start + 1
        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(length),
        }
        return StreamingResponse(_iter_file(start, length), status_code=206, media_type=mime, headers=headers)

    headers = {"Accept-Ranges": "bytes", "Content-Length": str(file_size)}
    return StreamingResponse(_iter_file(0, file_size), status_code=200, media_type=mime, headers=headers)


@app.post("/api/fs/scan")
def fs_scan(body: dict = Body(...)):
    try:
        path = fs.check_path(body.get("path", ""))
    except fs.PathError as e:
        _err(400, str(e))
    try:
        return handbrake.scan(path)
    except RuntimeError as e:
        _err(500, str(e))


@app.post("/api/fs/mkdir")
def fs_mkdir(body: dict = Body(...)):
    try:
        parent = fs.check_path(body.get("path", ""))
        name = (body.get("name") or "").strip()
        if not name or re.search(r"[/\\\x00]", name) or name in (".", ".."):
            _err(400, "invalid name")
        target = os.path.join(parent, name)
        _makedirs(target)
        return {"ok": True, "path": target}
    except fs.PathError as e:
        _err(400, str(e))


# ================================================================ 编码配置 / 预设
@app.get("/api/capabilities")
def capabilities(refresh: int = 0):
    return handbrake.capabilities(refresh=bool(refresh))


@app.get("/api/encoder-options/{encoder}")
def encoder_options(encoder: str):
    return handbrake.encoder_options(encoder)


@app.get("/api/profiles")
def profiles_list():
    return db.list_profiles()


@app.post("/api/profiles")
def profiles_create(body: dict = Body(...)):
    name = (body.get("name") or "").strip()
    if not name:
        _err(400, "name required")
    pid = db.save_profile(None, name, handbrake.normalize_profile(body.get("data")))
    return db.get_profile(pid)


@app.put("/api/profiles/{pid}")
def profiles_update(pid: int, body: dict = Body(...)):
    if not db.get_profile(pid):
        _err(404, "not found")
    name = (body.get("name") or "").strip()
    if not name:
        _err(400, "name required")
    db.save_profile(pid, name, handbrake.normalize_profile(body.get("data")))
    return db.get_profile(pid)


@app.delete("/api/profiles/{pid}")
def profiles_delete(pid: int):
    db.delete_profile(pid)
    return {"ok": True}


@app.post("/api/profiles/preview")
def profiles_preview(body: dict = Body(...)):
    dirs = fs.get_dir_config()
    default_src = os.path.join(dirs["storage_roots"][0], "input.mkv") if dirs["storage_roots"] else "/storage/input.mkv"
    src = body.get("source") or default_src
    prof = handbrake.normalize_profile(body.get("profile"))
    dst = os.path.join(dirs["output_dir"] or config.DEFAULT_OUTPUT_DIR, "output" + handbrake.CONTAINERS[prof["format"]])
    try:
        return {"command": handbrake.format_command(handbrake.build_args(prof, src, dst))}
    except ValueError as e:
        _err(400, f"extra args error: {e}")


@app.get("/api/presets")
def presets(refresh: int = 0):
    return handbrake.list_presets(refresh=bool(refresh))


@app.get("/api/presets/custom")
def presets_custom():
    out = []
    for f in handbrake.custom_preset_sources():
        names = []
        try:
            with open(f, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            items = data.get("PresetList", []) if isinstance(data, dict) else data
            if isinstance(data, dict) and "PresetName" in data:
                items = [data]

            def walk(lst):
                for it in lst or []:
                    if it.get("Folder"):
                        walk(it.get("ChildrenArray"))
                    elif it.get("PresetName"):
                        names.append(it["PresetName"])
            walk(items)
        except (OSError, ValueError, AttributeError):
            pass
        out.append({"file": os.path.basename(f), "path": f, "presets": names,
                    "deletable": os.path.dirname(f) == config.PRESET_DIR})
    return out


@app.post("/api/presets/custom")
def presets_custom_add(body: dict = Body(...)):
    name = re.sub(r"[^\w\-.\u4e00-\u9fff]", "_", (body.get("name") or "").strip())
    content = body.get("content") or ""
    if not name:
        _err(400, "name required")
    try:
        data = json.loads(content)
    except ValueError as e:
        _err(400, f"invalid JSON: {e}")
    if not (isinstance(data, (dict, list))):
        _err(400, "invalid preset file")
    if not name.endswith(".json"):
        name += ".json"
    with open(os.path.join(config.PRESET_DIR, name), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    handbrake.invalidate_presets()
    return {"ok": True}


@app.delete("/api/presets/custom/{name}")
def presets_custom_delete(name: str):
    path = os.path.join(config.PRESET_DIR, os.path.basename(name))
    if os.path.isfile(path):
        os.remove(path)
    handbrake.invalidate_presets()
    return {"ok": True}


# ================================================================ 监控文件夹
def _rule_payload(body):
    name = (body.get("name") or "").strip()
    data = dict(body.get("data") or {})
    if not name:
        _err(400, "name required")
    try:
        data["watch_dir"] = fs.check_path(data.get("watch_dir") or "")
    except fs.PathError as e:
        _err(400, str(e))
    if not os.path.isdir(data["watch_dir"]):
        _err(400, "watch_dir must be a directory")
    data["output"] = _validate_output(data.get("output"))
    if data.get("profile_id"):
        data["profile_id"] = int(data["profile_id"])
    data["stable_seconds"] = max(0, int(data.get("stable_seconds", 60) or 0))
    return name, bool(body.get("enabled", True)), data


@app.get("/api/watch")
def watch_list():
    rules = db.list_rules()
    for r in rules:
        r["seen"] = db.q1("SELECT COUNT(*) AS n FROM watch_seen WHERE rule_id=?", (r["id"],))["n"]
        r["jobs"] = db.q1("SELECT COUNT(*) AS n FROM jobs WHERE origin=?", (f"watch:{r['id']}",))["n"]
    return rules


@app.post("/api/watch")
def watch_create(body: dict = Body(...)):
    name, enabled, data = _rule_payload(body)
    rid = db.save_rule(None, name, enabled, data)
    if not data.get("process_existing"):
        watcher.baseline(db.get_rule(rid))
    watcher.trigger()
    return db.get_rule(rid)


@app.put("/api/watch/{rid}")
def watch_update(rid: int, body: dict = Body(...)):
    if not db.get_rule(rid):
        _err(404, "not found")
    name, enabled, data = _rule_payload(body)
    db.save_rule(rid, name, enabled, data)
    watcher.trigger()
    return db.get_rule(rid)


@app.delete("/api/watch/{rid}")
def watch_delete(rid: int):
    db.delete_rule(rid)
    return {"ok": True}


@app.post("/api/watch/{rid}/scan")
def watch_scan(rid: int):
    return {"ok": True, "added": watcher.scan_rule_now(rid)}


@app.post("/api/watch/{rid}/reset")
def watch_reset(rid: int):
    db.ex("DELETE FROM watch_seen WHERE rule_id=?", (rid,))
    return {"ok": True}


@app.post("/api/watch/{rid}/baseline")
def watch_baseline(rid: int):
    rule = db.get_rule(rid)
    if not rule:
        _err(404, "not found")
    watcher.baseline(rule)
    return {"ok": True}


# ================================================================ 设置
SETTING_KEYS = {"max_concurrent", "watch_interval", "video_extensions", "exclude_extensions",
                "history_keep_days", "notify"}


@app.get("/api/settings")
def settings_get():
    caps = handbrake.capabilities()
    dirs = fs.get_dir_config()
    eff_roots = [it["path"] for it in fs.effective_browse_roots()]
    return {
        "settings": db.get_settings(),
        "dirs": dirs,
        "env": {
            "browse_roots": eff_roots,
            "mount_roots": dirs["mount_roots"],
            "default_output": dirs["output_dir"],
            "default_watch": dirs["watch_dir"],
            "auth_enabled": auth.enabled(), "version": config.VERSION,
            "handbrake_cli": config.HANDBRAKE_CLI, "handbrake_version": caps.get("version"),
            "handbrake_ok": caps.get("ok"), "handbrake_error": caps.get("error"),
            "output_uid": config.OUTPUT_UID, "output_gid": config.OUTPUT_GID,
            "data_dir": config.DATA_DIR,
        },
    }


@app.put("/api/dirs")
def dirs_put(body: dict = Body(...)):
    """保存工作目录配置（素材目录、输出目录、监控目录），并可自动创建不存在的子目录。"""
    raw_storage = body.get("storage_roots")
    if isinstance(raw_storage, str):
        raw_storage = [x.strip() for x in raw_storage.split(",") if x.strip()]
    storage_roots = []
    try:
        for p in (raw_storage or []):
            p = str(p or "").strip()
            if not p:
                continue
            norm = fs.check_path(p, must_exist=False)
            if norm not in storage_roots:
                storage_roots.append(norm)
        out_raw = str(body.get("output_dir") or "").strip()
        output_dir = fs.check_path(out_raw, must_exist=False) if out_raw else ""
        watch_raw = str(body.get("watch_dir") or "").strip()
        watch_dir = fs.check_path(watch_raw, must_exist=False) if watch_raw else ""
    except fs.PathError as e:
        _err(400, str(e))

    if not storage_roots:
        _err(400, "at least one storage directory is required")
    if not output_dir:
        _err(400, "output directory is required")

    if body.get("create_missing", True):
        for p in list(storage_roots) + [output_dir] + ([watch_dir] if watch_dir else []):
            try:
                _makedirs(p)
            except OSError as e:
                _err(400, f"failed to create {p}: {e}")

    db.set_setting("dirs", {
        "storage_roots": storage_roots,
        "output_dir": output_dir,
        "watch_dir": watch_dir,
    })
    if body.get("setup_completed", True):
        db.set_setting("setup_completed", True)
    return {"ok": True, "dirs": fs.get_dir_config()}


@app.post("/api/setup/skip")
def setup_skip():
    db.set_setting("setup_completed", True)
    return {"ok": True}


@app.put("/api/settings")
def settings_put(body: dict = Body(...)):
    for k, v in body.items():
        if k not in SETTING_KEYS:
            continue
        if k == "max_concurrent":
            v = max(1, min(int(v), 8))
        elif k == "watch_interval":
            v = max(5, int(v))
        elif k == "history_keep_days":
            v = max(0, int(v))
        db.set_setting(k, v)
    if "video_extensions" in body or "exclude_extensions" in body:
        watcher.trigger()
    return {"ok": True}


@app.post("/api/notify/test")
def notify_test(body: dict = Body(default={})):
    cfg = body.get("notify") or None
    res = notify.send_now("🔔 HandBrake WebUI", "测试通知 / Test notification", "test", cfg=cfg)
    if not res:
        _err(400, "no channel configured")
    return res


# ================================================================ 静态页面
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC_DIR, "index.html"),
                        headers={"Cache-Control": "no-cache"})
