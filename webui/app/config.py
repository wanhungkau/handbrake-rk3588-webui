"""全局配置：从环境变量读取部署参数。"""
import os


def _env(name, default=""):
    v = os.environ.get(name)
    return v if v not in (None, "") else default


def _int_env(name, default):
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


# 登录密码（部署时在 compose 中设置）。为空则不启用登录验证。
PASSWORD = _env("WEBUI_PASSWORD")

# 监听端口
PORT = _int_env("WEBUI_PORT", 5880)

# 面板数据目录（数据库、日志、预设等）
DATA_DIR = _env("WEBUI_DATA_DIR", "/config/webui")

# 允许在网页中浏览的宿主机挂载安全根边界（逗号分隔）
# 支持只挂载一个大目录（如 /data），再由网页首次向导/设置页自由划分子目录作为素材、监控、输出目录
MOUNT_ROOT = _env("WEBUI_MOUNT_ROOT", "").strip().rstrip("/")
_raw_roots = [p.strip().rstrip("/") or "/" for p in _env(
    "WEBUI_BROWSE_ROOTS", "/storage,/watch,/output").split(",") if p.strip()]
if MOUNT_ROOT and MOUNT_ROOT not in _raw_roots:
    _raw_roots.insert(0, MOUNT_ROOT)
BROWSE_ROOTS = _raw_roots

# 默认输出目录与监控目录（作为环境变量初始值，可在网页“设置 → 目录管理”中随时修改覆盖）
DEFAULT_OUTPUT_DIR = _env("WEBUI_DEFAULT_OUTPUT", (MOUNT_ROOT + "/output") if MOUNT_ROOT else "/output")
DEFAULT_WATCH_DIR = _env("WEBUI_DEFAULT_WATCH", (MOUNT_ROOT + "/watch") if MOUNT_ROOT else "/watch")

# HandBrakeCLI 路径
HANDBRAKE_CLI = _env("HANDBRAKE_CLI", "/usr/local/bin/HandBrakeCLI")

# 输出文件归属（优先读取 WEBUI_OUTPUT_UID/GID，其次兼容 PUID/PGID 与镜像内置 USER_ID/GROUP_ID）
OUTPUT_UID = _int_env("WEBUI_OUTPUT_UID", _int_env("PUID", _int_env("USER_ID", -1)))
OUTPUT_GID = _int_env("WEBUI_OUTPUT_GID", _int_env("PGID", _int_env("GROUP_ID", -1)))

# 会话有效期（天）
SESSION_DAYS = _int_env("WEBUI_SESSION_DAYS", 30)

# HandBrake GUI 保存自定义预设的位置（存在则自动导入）
GUI_PRESET_FILES = [
    "/config/ghb/presets.json",
    "/config/xdg/config/ghb/presets.json",
    "/config/.config/ghb/presets.json",
]

LOG_DIR = os.path.join(DATA_DIR, "logs")
PRESET_DIR = os.path.join(DATA_DIR, "presets")
CACHE_DIR = os.path.join(DATA_DIR, "cache")
DB_PATH = os.path.join(DATA_DIR, "webui.db")

VERSION = "1.4.0"


def ensure_dirs():
    for d in (DATA_DIR, LOG_DIR, PRESET_DIR, CACHE_DIR):
        os.makedirs(d, exist_ok=True)
