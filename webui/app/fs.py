"""文件浏览：限制在允许的根目录内。"""
import os

from . import config, db


class PathError(Exception):
    pass


def _allowed_root_paths():
    """返回宿主机挂载的安全边界目录列表（环境变量 + 可选自动探测的 /data）。"""
    roots = list(config.BROWSE_ROOTS)
    if os.name == "posix" and os.path.isdir("/data") and "/data" not in roots:
        roots.insert(0, "/data")
    seen, out = set(), []
    for r in roots:
        norm = os.path.normpath(r)
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def _roots():
    return [os.path.realpath(r) for r in _allowed_root_paths()]


def mount_roots():
    """返回实际存在的宿主机挂载根目录（用于首次向导与目录管理浏览）。"""
    all_r = _allowed_root_paths()
    existing = [r for r in all_r if os.path.isdir(r)]
    return existing or all_r


def _is_under_allowed(path):
    if not path:
        return False
    try:
        real = os.path.realpath(os.path.normpath(path))
    except OSError:
        return False
    for root in _roots():
        if real == root or real.startswith(root.rstrip(os.sep) + os.sep):
            return True
    return False


def get_dir_config():
    """返回生效的工作目录配置（优先采用 WebUI 设置页保存的值，否则回退环境变量默认值）。"""
    saved = db.get_setting("dirs") or {}
    mounts = mount_roots()

    raw_storage = saved.get("storage_roots") or []
    storage_roots = []
    for p in raw_storage:
        p = str(p or "").strip()
        if p and _is_under_allowed(p):
            norm = os.path.normpath(p)
            if norm not in storage_roots:
                storage_roots.append(norm)
    if not storage_roots:
        if config.MOUNT_ROOT and os.path.isdir(config.MOUNT_ROOT):
            storage_roots = [os.path.normpath(config.MOUNT_ROOT)]
        else:
            # 优先取 /storage（如存在），否则取所有已挂载目录
            pref = [r for r in mounts if os.path.basename(r).lower() == "storage"]
            storage_roots = pref or mounts

    out_dir = str(saved.get("output_dir") or "").strip()
    if out_dir and _is_under_allowed(out_dir):
        output_dir = os.path.normpath(out_dir)
    elif _is_under_allowed(config.DEFAULT_OUTPUT_DIR) and (
        os.path.isdir(config.DEFAULT_OUTPUT_DIR) or not config.MOUNT_ROOT
    ):
        output_dir = os.path.normpath(config.DEFAULT_OUTPUT_DIR)
    elif config.MOUNT_ROOT:
        output_dir = os.path.join(os.path.normpath(config.MOUNT_ROOT), "output")
    else:
        output_dir = os.path.normpath(config.DEFAULT_OUTPUT_DIR)

    w_dir = str(saved.get("watch_dir") or "").strip()
    if w_dir and _is_under_allowed(w_dir):
        watch_dir = os.path.normpath(w_dir)
    elif os.path.isdir(config.DEFAULT_WATCH_DIR) and _is_under_allowed(config.DEFAULT_WATCH_DIR):
        watch_dir = os.path.normpath(config.DEFAULT_WATCH_DIR)
    elif config.MOUNT_ROOT and os.path.isdir(os.path.join(config.MOUNT_ROOT, "watch")):
        watch_dir = os.path.join(os.path.normpath(config.MOUNT_ROOT), "watch")
    else:
        pref_w = [r for r in mounts if os.path.basename(r).lower() == "watch"]
        watch_dir = os.path.normpath(pref_w[0]) if pref_w else ""

    return {
        "storage_roots": storage_roots,
        "output_dir": output_dir,
        "watch_dir": watch_dir,
        "mount_roots": mounts,
        "setup_completed": bool(db.get_setting("setup_completed")),
    }


def effective_browse_roots():
    """返回文件浏览器根目录视图中的快捷入口（素材库 + 监控 + 输出，去重）。"""
    cfg = get_dir_config()
    items = []
    seen = set()

    def _add(p, role):
        if not p:
            return
        norm = os.path.normpath(p)
        key = os.path.realpath(norm)
        if key in seen:
            return
        seen.add(key)
        items.append({"path": norm, "role": role})

    for sr in cfg["storage_roots"]:
        _add(sr, "storage")
    if cfg["watch_dir"]:
        _add(cfg["watch_dir"], "watch")
    if cfg["output_dir"]:
        _add(cfg["output_dir"], "output")
    if not items:
        for m in cfg["mount_roots"]:
            _add(m, "mount")
    return items


def check_path(path, must_exist=True):
    """校验路径位于允许的根目录内，返回规范化后的路径。"""
    if not path:
        raise PathError("empty path")
    norm = os.path.normpath(path)
    real = os.path.realpath(norm)
    for root in _roots():
        if real == root or real.startswith(root.rstrip(os.sep) + os.sep):
            if must_exist and not os.path.exists(norm):
                raise PathError(f"not found: {path}")
            return norm
    raise PathError(f"path not allowed: {path}")


def video_exts():
    raw = db.get_setting("video_extensions") or ""
    return {"." + e.strip().lower().lstrip(".") for e in raw.split(",") if e.strip()}


def exclude_exts():
    raw = db.get_setting("exclude_extensions") or ""
    return {"." + e.strip().lower().lstrip(".") for e in raw.split(",") if e.strip()}


def is_video(name, exts=None, excl=None):
    ext = os.path.splitext(name)[1].lower()
    if not ext:
        return False
    excl = exclude_exts() if excl is None else excl
    if ext in excl:
        return False
    exts = video_exts() if exts is None else exts
    return ext in exts


def rel_dir_from_root(file_path):
    """计算文件父目录相对于其所属素材根目录（或挂载根目录）的相对路径。"""
    real_file = os.path.realpath(file_path)
    parent_dir = os.path.dirname(real_file)
    cfg = get_dir_config()
    candidates = [os.path.realpath(r) for r in cfg["storage_roots"]] + _roots()
    best_root = None
    for root in candidates:
        prefix = root.rstrip(os.sep) + os.sep
        if real_file == root or real_file.startswith(prefix):
            if best_root is None or len(root) > len(best_root):
                best_root = root
    if not best_root:
        return ""
    rel = os.path.relpath(parent_dir, best_root)
    return "" if rel in (".", "") else rel


def is_temp(name):
    return name.startswith(".") or ".hbpart" in name


def _done_sources():
    """返回所有已成功转码过的源文件路径集合（规范路径 + 真实路径）。"""
    out = set()
    try:
        rows = db.q("SELECT DISTINCT source FROM jobs WHERE status='done'")
    except Exception:
        return out
    for r in rows:
        src = r.get("source") or ""
        if not src:
            continue
        out.add(os.path.normpath(src))
        try:
            out.add(os.path.realpath(src))
        except OSError:
            pass
    return out


def list_dir(path, all_mounts=False):
    if not path:
        entries = []
        if all_mounts:
            for r in mount_roots():
                entries.append({"name": r, "path": r, "is_dir": True, "size": 0, "mtime": 0,
                                "is_video": False, "transcoded": False, "role": "mount",
                                "exists": os.path.isdir(r)})
        else:
            for it in effective_browse_roots():
                r = it["path"]
                entries.append({"name": r, "path": r, "is_dir": True, "size": 0, "mtime": 0,
                                "is_video": False, "transcoded": False, "role": it["role"],
                                "exists": os.path.isdir(r)})
        return {"path": "", "parent": None, "entries": entries}
    path = check_path(path)
    if not os.path.isdir(path):
        raise PathError("not a directory")
    exts = video_exts()
    excl = exclude_exts()
    done = _done_sources()
    entries = []
    try:
        with os.scandir(path) as it:
            for e in it:
                if e.name.startswith(".") or e.name.startswith("@"):
                    continue
                try:
                    is_dir = e.is_dir()
                    st = e.stat()
                except OSError:
                    continue
                full = os.path.join(path, e.name)
                norm = os.path.normpath(full)
                is_vid = (not is_dir) and is_video(e.name, exts, excl)
                transcoded = False
                if is_vid and done:
                    transcoded = norm in done or os.path.realpath(norm) in done
                entries.append({
                    "name": e.name, "path": full, "is_dir": is_dir,
                    "size": 0 if is_dir else st.st_size, "mtime": st.st_mtime,
                    "is_video": is_vid, "transcoded": transcoded,
                })
    except PermissionError as ex:
        raise PathError(f"permission denied: {path}") from ex
    entries.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
    parent = None
    real_cur = os.path.realpath(path)
    stop_roots = set(_roots())
    if not all_mounts:
        stop_roots |= {os.path.realpath(it["path"]) for it in effective_browse_roots()}
    if real_cur not in stop_roots:
        parent = os.path.dirname(path)
    return {"path": path, "parent": parent or "", "entries": entries}


def expand(paths, recursive=True, skip_transcoded=False):
    """把选中的文件/文件夹展开成视频文件列表 [(file, rel_dir)]。"""
    exts = video_exts()
    excl = exclude_exts()
    done = _done_sources() if skip_transcoded else set()
    result, seen = [], set()

    def _is_done(p):
        if not done:
            return False
        norm = os.path.normpath(p)
        return norm in done or os.path.realpath(norm) in done

    for p in paths:
        p = check_path(p)
        if os.path.isfile(p):
            fname = os.path.basename(p)
            ext = os.path.splitext(fname)[1].lower()
            if is_temp(fname) or ext in excl:
                continue
            if _is_done(p):
                continue
            if p not in seen:
                seen.add(p)
                result.append((p, rel_dir_from_root(p)))
            continue
        if recursive:
            walker = os.walk(p)
        else:
            walker = [(p, [], [f for f in os.listdir(p) if os.path.isfile(os.path.join(p, f))])]
        for dirpath, dirnames, filenames in walker:
            dirnames[:] = sorted(d for d in dirnames if not d.startswith((".", "@")))
            for f in sorted(filenames):
                if is_temp(f) or not is_video(f, exts, excl):
                    continue
                full = os.path.join(dirpath, f)
                if _is_done(full) or full in seen:
                    continue
                seen.add(full)
                result.append((full, rel_dir_from_root(full)))
    return result
