"""HandBrakeCLI 封装：能力探测、预设列表、媒体扫描、命令构建、进度解析。"""
import glob
import json
import os
import re
import shlex
import subprocess
import threading

from . import config

_cache_lock = threading.Lock()
_caps_cache = None
_presets_cache = None
_encopt_cache = {}

CONTAINERS = {"mp4": ".mp4", "mkv": ".mkv", "mov": ".mov", "webm": ".webm"}


def _run(args, timeout=60):
    """运行 HandBrakeCLI 并返回 (returncode, stdout, stderr)。"""
    try:
        p = subprocess.run([config.HANDBRAKE_CLI, *args], capture_output=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
        return (p.returncode, p.stdout.decode("utf-8", "replace"),
                p.stderr.decode("utf-8", "replace"))
    except FileNotFoundError:
        return (-1, "", f"HandBrakeCLI not found: {config.HANDBRAKE_CLI}")
    except subprocess.TimeoutExpired:
        return (-2, "", "timeout")


# ---------------------------------------------------------------- 能力探测
def _parse_option_values(text, option_regex):
    """从 --help 输出中解析某个选项下列出的取值（缩进的单词列表）。"""
    lines = text.splitlines()
    values, capture = [], False
    for line in lines:
        if not capture:
            if re.search(option_regex, line):
                capture = True
            continue
        s = line.strip()
        if re.match(r"^\s{0,8}-", line) or not s:
            break
        if s.startswith(("\"", "default", "Defaults", "Separate", "copy:<", "if ", "corresponding")):
            break
        if re.fullmatch(r"[A-Za-z0-9_:]+", s):
            values.append(s)
    return values


def capabilities(refresh=False):
    global _caps_cache
    with _cache_lock:
        if _caps_cache and not refresh:
            return _caps_cache
    rc, out, err = _run(["--help"], timeout=30)
    text = out + "\n" + err
    venc = _parse_option_values(text, r"-e, --encoder")
    aenc = _parse_option_values(text, r"-E, --aencoder")
    _, vout, verr = _run(["--version"], timeout=30)
    version = ""
    for line in (vout + "\n" + verr).splitlines():
        m = re.match(r"^\s*HandBrake\s+(\S+)", line)
        if m:
            version = m.group(1)
            break
    caps = {
        "ok": bool(venc),
        "error": "" if venc else (err.strip()[-500:] or "unable to run HandBrakeCLI"),
        "version": version,
        "video_encoders": venc or ["h265_rkmpp", "h264_rkmpp", "x265", "x264"],
        "audio_encoders": aenc or ["copy", "av_aac", "ac3", "eac3", "mp3", "flac24", "opus", "none"],
        "containers": list(CONTAINERS.keys()),
        "hw_decoders": ["rkmpp"] if "rkmpp" in text else [],
    }
    with _cache_lock:
        _caps_cache = caps
    return caps


def encoder_options(encoder):
    """查询某个视频编码器支持的 preset / profile / level / tune。"""
    if not re.fullmatch(r"[A-Za-z0-9_]+", encoder or ""):
        return {}
    with _cache_lock:
        if encoder in _encopt_cache:
            return _encopt_cache[encoder]
    result = {}
    for kind in ("preset", "profile", "level", "tune"):
        _, out, err = _run([f"--encoder-{kind}-list", encoder], timeout=30)
        vals, capture = [], False
        for line in (out + "\n" + err).splitlines():
            if "Available --encoder-" in line:
                capture = True
                continue
            if capture:
                s = line.strip()
                if not s or s.startswith("[") or "HandBrake has exited" in s:
                    if vals:
                        break
                    continue
                vals.extend(v.strip() for v in s.split(",") if v.strip())
        result[kind] = vals
    with _cache_lock:
        _encopt_cache[encoder] = result
    return result


# ---------------------------------------------------------------- 预设
def custom_preset_sources():
    files = sorted(glob.glob(os.path.join(config.PRESET_DIR, "*.json")))
    files += [f for f in config.GUI_PRESET_FILES if os.path.isfile(f)]
    return files


def build_custom_preset_file():
    """把网页导入的预设 + GUI 中保存的预设合并为一个文件，供 --preset-import-file 使用。"""
    merged, bare, version = [], [], {}
    for f in custom_preset_sources():
        try:
            with open(f, "r", encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError):
            continue
        items = []
        if isinstance(data, dict) and "PresetList" in data:
            items = data.get("PresetList") or []
            for k in ("VersionMajor", "VersionMinor", "VersionMicro"):
                if k in data and k not in version:
                    version[k] = data[k]
        elif isinstance(data, list):
            items = data
        elif isinstance(data, dict) and "PresetName" in data:
            items = [data]
        for it in items:
            if not isinstance(it, dict):
                continue
            if it.get("Folder"):
                merged.append(it)
            elif it.get("PresetName"):
                bare.append(it)
    if bare:
        merged.append({"Folder": True, "PresetName": "Custom", "Type": 1, "ChildrenArray": bare})
    if not merged:
        return None
    out = dict(version)
    out["PresetList"] = merged
    path = os.path.join(config.CACHE_DIR, "custom_presets.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    return path


def _preset_import_args():
    path = build_custom_preset_file()
    return ["--preset-import-file", path] if path else []


def list_presets(refresh=False):
    global _presets_cache
    with _cache_lock:
        if _presets_cache is not None and not refresh:
            return _presets_cache
    _, out, err = _run([*_preset_import_args(), "-z"], timeout=60)
    groups, by_cat, cur, last = [], {}, None, None
    in_bare = False
    for line in (out + "\n" + err).splitlines():
        if not line.strip() or line.startswith("[") or line.startswith("mpp["):
            continue
        if line.startswith(("HandBrake ", "Compile-time", "Valid presets")):
            continue
        if re.match(r"^\S.*/\s*$", line):
            cat = line.strip().rstrip("/")
            cur = by_cat.get(cat)
            if cur is None:
                cur = {"category": cat, "presets": []}
                by_cat[cat] = cur
                groups.append(cur)
            last = None
            in_bare = False
        elif re.match(r"^\S", line):
            # 顶层未分组预设（无末尾 /），放入 Custom 分组，其 4 空格缩进行为描述而非预设名
            cat = "Custom"
            cur = by_cat.get(cat)
            if cur is None:
                cur = {"category": cat, "presets": []}
                by_cat[cat] = cur
                groups.append(cur)
            name = line.strip()
            if not any(p["name"] == name for p in cur["presets"]):
                last = {"name": name, "description": ""}
                cur["presets"].append(last)
            else:
                last = None
            in_bare = True
        elif cur is not None and re.match(r"^ {4}\S", line):
            if in_bare:
                if last is not None:
                    last["description"] = (last["description"] + " " + line.strip()).strip()
            else:
                name = line.strip()
                if not any(p["name"] == name for p in cur["presets"]):
                    last = {"name": name, "description": ""}
                    cur["presets"].append(last)
                else:
                    last = None
        elif last is not None and re.match(r"^ {8}\S", line):
            last["description"] = (last["description"] + " " + line.strip()).strip()
    groups = [g for g in groups if g["presets"]]
    with _cache_lock:
        _presets_cache = groups
    return groups


def invalidate_presets():
    global _presets_cache
    with _cache_lock:
        _presets_cache = None


# ---------------------------------------------------------------- 媒体扫描
class JsonBlockParser:
    """解析 HandBrakeCLI --json 输出中的 `Key: { ... }` 多行 JSON 块。"""

    def __init__(self):
        self.key = None
        self.buf = []

    def feed(self, line):
        line = line.rstrip("\r\n")
        if self.key is None:
            m = re.match(r"^([A-Za-z][A-Za-z ]*):\s*\{\s*$", line)
            if m:
                self.key = m.group(1)
                self.buf = ["{"]
            return None
        self.buf.append(line)
        if line.rstrip() == "}":
            key, text = self.key, "\n".join(self.buf)
            self.key, self.buf = None, []
            try:
                return key, json.loads(text)
            except ValueError:
                return None
        return None


_scan_cache = {}
_scan_lock = threading.Lock()


def scan(path):
    cache_key = None
    file_size = 0
    try:
        st = os.stat(path)
        file_size = st.st_size
        cache_key = (os.path.realpath(path), st.st_mtime_ns, st.st_size)
        with _scan_lock:
            cached = _scan_cache.get(cache_key)
        if cached is not None:
            return cached
    except OSError:
        pass

    rc, out, err = _run(["-i", path, "-t", "1", "--scan", "--json", "--previews", "1:0"],
                        timeout=180)
    parser = JsonBlockParser()
    title_set = None
    for line in out.splitlines():
        r = parser.feed(line)
        if r and r[0] == "JSON Title Set":
            title_set = r[1]
    if not title_set or not title_set.get("TitleList"):
        tail = "\n".join((err or "").strip().splitlines()[-15:])
        raise RuntimeError(tail or "scan failed")
    t = title_set["TitleList"][0]
    dur = t.get("Duration") or {}
    fr = t.get("FrameRate") or {}
    geo = t.get("Geometry") or {}
    fps = round(fr["Num"] / fr["Den"], 3) if fr.get("Den") else 0
    duration_sec = dur.get("Hours", 0) * 3600 + dur.get("Minutes", 0) * 60 + dur.get("Seconds", 0)
    bitrate_kbps = int(round(file_size * 8 / duration_sec / 1000)) if (file_size > 0 and duration_sec > 0) else 0
    info = {
        "duration": duration_sec,
        "width": geo.get("Width"),
        "height": geo.get("Height"),
        "fps": fps,
        "bitrate_kbps": bitrate_kbps,
        "video_codec": t.get("VideoCodec", ""),
        "container": t.get("Container", ""),
        "hdr": (t.get("Color") or {}).get("Transfer") in (16, 18),
        "audio": [{
            "track": i + 1,
            "description": a.get("Description", ""),
            "language": a.get("Language", ""),
            "lang_code": a.get("LanguageCode", ""),
            "codec": a.get("CodecName", ""),
            "channels": a.get("ChannelLayoutName", ""),
            "bitrate": a.get("BitRate", 0),
        } for i, a in enumerate(t.get("AudioList") or [])],
        "subtitles": [{
            "track": i + 1,
            "name": s.get("Name", "") or s.get("Language", ""),
            "language": s.get("Language", ""),
            "lang_code": s.get("LanguageCode", ""),
            "source": s.get("SourceName", ""),
        } for i, s in enumerate(t.get("SubtitleList") or [])],
        "chapters": len(t.get("ChapterList") or []),
    }
    if cache_key is not None:
        with _scan_lock:
            if len(_scan_cache) >= 500:
                _scan_cache.pop(next(iter(_scan_cache)))
            _scan_cache[cache_key] = info
    return info


# ---------------------------------------------------------------- 编码配置
DEFAULT_PROFILE = {
    "base_preset": "",
    "format": "mp4",
    "video": {
        "encoder": "h265_rkmpp",
        "rc": "bitrate",           # bitrate | quality | ""(跟随预设)
        "quality": 26,
        "bitrate": 18000,
        "encoder_preset": "",
        "encoder_profile": "",
        "encoder_level": "",
        "encoder_tune": "",
        "encopts": "",
        "framerate": "",           # ""=同源
        "fr_mode": "",             # vfr | cfr | pfr | ""
        "hw_decode": "rkmpp",      # rkmpp(全硬件管线，补丁版实测 4K50p 10-bit ~123fps) | none | ""
        "multi_pass": False,
    },
    "picture": {"max_width": 0, "max_height": 0, "crop_mode": "none"},
    "filters": {"deinterlace": "off", "denoise": "off", "deblock": "off", "sharpen": "off", "rotate": "",
                "grayscale": False},
    "audio": {"select": "all", "tracks": "", "lang_list": "", "encoder": "copy",
              "fallback": "av_aac", "bitrate": 0, "mixdown": ""},
    "subtitle": {"select": "all", "tracks": "", "lang_list": "", "burn": False, "default": False},
    "container": {"optimize": "on", "markers": "", "keep_metadata": "on"},
    "extra_args": "",
}


def normalize_profile(p):
    """用默认值补全配置，避免缺字段。"""
    base = json.loads(json.dumps(DEFAULT_PROFILE))
    p = p or {}
    for k, v in p.items():
        if isinstance(base.get(k), dict) and isinstance(v, dict):
            base[k].update(v)
        else:
            base[k] = v
    if base.get("format") not in CONTAINERS:
        base["format"] = "mp4"
    return base


def _tri(args, value, on_flag, off_flag):
    if value is True or value == "on":
        args.append(on_flag)
    elif value is False or value == "off":
        args.append(off_flag)


def build_args(profile, src, dst):
    """根据编码配置生成 HandBrakeCLI 参数列表（不含可执行文件本身）。"""
    p = normalize_profile(profile)
    v, pic, flt = p["video"], p["picture"], p["filters"]
    au, sub, ct = p["audio"], p["subtitle"], p["container"]
    args = ["--json"]
    if p.get("base_preset"):
        args += _preset_import_args()
        args += ["-Z", p["base_preset"]]
    args += ["-i", src, "-o", dst, "-f", "av_" + p["format"]]

    # 视频
    if v.get("encoder"):
        args += ["-e", v["encoder"]]
    if v.get("rc") == "quality" and v.get("quality") not in (None, ""):
        args += ["-q", str(v["quality"])]
    elif v.get("rc") == "bitrate" and v.get("bitrate"):
        args += ["-b", str(int(v["bitrate"]))]
    for key, flag in (("encoder_preset", "--encoder-preset"), ("encoder_profile", "--encoder-profile"),
                      ("encoder_level", "--encoder-level"), ("encoder_tune", "--encoder-tune"),
                      ("encopts", "-x")):
        if v.get(key):
            args += [flag, str(v[key])]
    if v.get("framerate"):
        args += ["-r", str(v["framerate"])]
    if v.get("fr_mode") in ("vfr", "cfr", "pfr"):
        args.append("--" + v["fr_mode"])
    if v.get("hw_decode") == "rkmpp":
        args += ["--enable-hw-decoding", "rkmpp"]
    elif v.get("hw_decode") == "none":
        args.append("--disable-hw-decoding")
    if v.get("multi_pass"):
        args.append("--multi-pass")

    # 画面
    if pic.get("max_width"):
        args += ["-X", str(int(pic["max_width"]))]
    if pic.get("max_height"):
        args += ["-Y", str(int(pic["max_height"]))]
    if pic.get("crop_mode"):
        args += ["--crop-mode", pic["crop_mode"]]

    # 滤镜
    di = flt.get("deinterlace")
    if di == "off":
        args += ["--no-decomb", "--no-deinterlace", "--no-bwdif", "--no-comb-detect"]
    elif di == "decomb":
        args.append("--decomb")
    elif di == "yadif":
        args.append("--deinterlace")
    elif di == "bwdif":
        args.append("--bwdif")
    dn = flt.get("denoise") or ""
    if dn == "off":
        args += ["--no-hqdn3d", "--no-nlmeans"]
    elif re.fullmatch(r"(hqdn3d|nlmeans)=\w+", dn):
        args.append("--" + dn)
    db = flt.get("deblock") or ""
    if db == "off":
        args.append("--no-deblock")
    elif re.fullmatch(r"\w+", db):
        args.append("--deblock=" + db)
    sh = flt.get("sharpen") or ""
    if sh == "off":
        args += ["--no-unsharp", "--no-lapsharp"]
    elif re.fullmatch(r"(unsharp|lapsharp)=\w+", sh):
        args.append("--" + sh)
    rot = str(flt.get("rotate") or "")
    if rot in ("90", "180", "270"):
        args.append(f"--rotate=angle={rot}:hflip=0")
    elif rot == "hflip":
        args.append("--rotate=angle=0:hflip=1")
    if flt.get("grayscale"):
        args.append("-g")

    # 音频
    sel = au.get("select")
    if sel == "none":
        args += ["-a", "none"]
    else:
        if au.get("lang_list") and sel in ("first", "all"):
            args += ["--audio-lang-list", au["lang_list"]]
        if sel == "first":
            args.append("--first-audio")
        elif sel == "all":
            args.append("--all-audio")
        elif sel == "tracks" and au.get("tracks"):
            args += ["-a", str(au["tracks"]).replace(" ", "")]
        if au.get("encoder"):
            args += ["-E", au["encoder"]]
        if au.get("fallback"):
            args += ["--audio-fallback", au["fallback"]]
        if au.get("bitrate"):
            args += ["-B", str(int(au["bitrate"]))]
        if au.get("mixdown"):
            args += ["-6", au["mixdown"]]

    # 字幕
    ss = sub.get("select")
    if ss == "none":
        args += ["-s", "none"]
    elif ss:
        if sub.get("lang_list") and ss in ("first", "all"):
            args += ["--subtitle-lang-list", sub["lang_list"]]
        if ss == "first":
            args.append("--first-subtitle")
        elif ss == "all":
            args.append("--all-subtitles")
        elif ss == "tracks" and sub.get("tracks"):
            args += ["-s", str(sub["tracks"]).replace(" ", "")]
        if sub.get("burn"):
            args.append("--subtitle-burned")
        if sub.get("default"):
            args.append("--subtitle-default")

    # 容器
    _tri(args, ct.get("optimize"), "-O", "--no-optimize")
    _tri(args, ct.get("markers"), "-m", "--no-markers")
    _tri(args, ct.get("keep_metadata"), "--keep-metadata", "--no-metadata")

    if p.get("extra_args"):
        args += shlex.split(p["extra_args"])
    return args


def format_command(args):
    return " ".join(shlex.quote(a) for a in [config.HANDBRAKE_CLI, *args])


PLAIN_PROGRESS_RE = re.compile(
    r"Encoding: task (\d+) of (\d+), ([\d.]+) %(?: \(([\d.]+) fps, avg ([\d.]+) fps, ETA "
    r"(\d+)h(\d+)m(\d+)s\))?")
