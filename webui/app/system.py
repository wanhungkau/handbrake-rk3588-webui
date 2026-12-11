"""系统状态：CPU、内存、温度、磁盘、RK3588 VPU/RGA 负载。"""
import glob
import os
import re
import shutil
import threading
import time

from . import config

_lock = threading.Lock()
_last_cpu = None


def _read_text(path):
    try:
        with open(path, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    except OSError:
        return ""


def _parse_load_percent(raw):
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:@|%)", raw)
    if m:
        return min(100, max(0, int(round(float(m.group(1))))))
    m2 = re.match(r"^(\d+(?:\.\d+)?)$", raw.strip())
    if m2:
        return min(100, max(0, int(round(float(m2.group(1))))))
    return None


def _vpu_status():
    """尽力读取 RK3588 VPU（解码/编码）与 RGA 负载；不可读时返回 None。"""
    if os.name != "posix":
        return None
    dec_vals, enc_vals, rga_vals = [], [], []

    # 1. devfreq 节点（例如 rkvdec / rkvenc / vpu / rga）
    for d in glob.glob("/sys/class/devfreq/*"):
        name = os.path.basename(d).lower()
        load = _parse_load_percent(_read_text(os.path.join(d, "load")))
        if load is None:
            continue
        if any(k in name for k in ("rkvdec", "vdpu", "av1d", "vdec")):
            dec_vals.append(load)
        elif any(k in name for k in ("rkvenc", "vepu", "venc")):
            enc_vals.append(load)
        elif "rga" in name:
            rga_vals.append(load)

    # 2. Rockchip mpp_service / debugfs 节点（不同内核版本路径略有差异）
    for p in glob.glob("/proc/mpp_service/*/load") + glob.glob("/sys/kernel/debug/mpp_service/*/load"):
        parent = os.path.basename(os.path.dirname(p)).lower()
        load = _parse_load_percent(_read_text(p))
        if load is None:
            continue
        if any(k in parent for k in ("dec", "vdpu", "av1")):
            dec_vals.append(load)
        elif any(k in parent for k in ("enc", "vepu")):
            enc_vals.append(load)

    # 3. Rockchip RGA debugfs 负载
    rga_txt = _read_text("/sys/kernel/debug/rkrga/load")
    if rga_txt:
        for m in re.finditer(r"load\s*=\s*(\d+(?:\.\d+)?)\s*%", rga_txt, re.I):
            rga_vals.append(min(100, max(0, int(round(float(m.group(1)))))))

    if not (dec_vals or enc_vals or rga_vals):
        return None
    return {
        "dec": max(dec_vals) if dec_vals else None,
        "enc": max(enc_vals) if enc_vals else None,
        "rga": max(rga_vals) if rga_vals else None,
    }


def _cpu_percent():
    global _last_cpu
    try:
        with open("/proc/stat", "r") as f:
            parts = [float(x) for x in f.readline().split()[1:]]
    except OSError:
        return None
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)
    total = sum(parts)
    with _lock:
        prev, _last_cpu = _last_cpu, (idle, total)
    if not prev or total - prev[1] <= 0:
        return 0.0
    return round(100.0 * (1 - (idle - prev[0]) / (total - prev[1])), 1)


def _memory():
    info = {}
    try:
        with open("/proc/meminfo", "r") as f:
            for line in f:
                k, v = line.split(":", 1)
                info[k] = int(v.strip().split()[0]) * 1024
    except OSError:
        return None
    total = info.get("MemTotal", 0)
    avail = info.get("MemAvailable", info.get("MemFree", 0))
    return {"total": total, "used": total - avail,
            "percent": round(100.0 * (total - avail) / total, 1) if total else 0}


def _temperature():
    temps = []
    for p in glob.glob("/sys/class/thermal/thermal_zone*/temp"):
        try:
            with open(p) as f:
                temps.append(int(f.read().strip()) / 1000.0)
        except (OSError, ValueError):
            pass
    return round(max(temps), 1) if temps else None


def _load():
    try:
        return [round(x, 2) for x in os.getloadavg()]
    except (OSError, AttributeError):
        return None


def disks():
    from . import fs
    out, seen = [], set()
    candidates = [it["path"] for it in fs.effective_browse_roots()] + fs.mount_roots()
    for r in candidates:
        if r in seen or not os.path.isdir(r):
            continue
        seen.add(r)
        try:
            u = shutil.disk_usage(r)
            out.append({"path": r, "total": u.total, "used": u.used, "free": u.free})
        except OSError:
            pass
    return out


def status():
    return {"cpu": _cpu_percent(), "memory": _memory(), "temperature": _temperature(),
            "load": _load(), "vpu": _vpu_status(), "cpu_count": os.cpu_count(), "time": time.time()}
