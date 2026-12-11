"""SQLite 数据存储：任务、编码配置、监控规则、设置。"""
import json
import sqlite3
import threading
import time

from . import config

_lock = threading.RLock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    status TEXT NOT NULL DEFAULT 'queued',
    source TEXT NOT NULL,
    output TEXT DEFAULT '',
    rel_dir TEXT DEFAULT '',
    profile_name TEXT DEFAULT '',
    profile_json TEXT NOT NULL,
    output_json TEXT NOT NULL,
    origin TEXT DEFAULT 'manual',
    position REAL DEFAULT 0,
    created_at REAL,
    started_at REAL,
    finished_at REAL,
    progress REAL DEFAULT 0,
    fps REAL DEFAULT 0,
    avg_fps REAL DEFAULT 0,
    eta INTEGER DEFAULT 0,
    error TEXT DEFAULT '',
    src_size INTEGER DEFAULT 0,
    out_size INTEGER DEFAULT 0,
    out_codec TEXT DEFAULT '',
    out_width INTEGER DEFAULT 0,
    out_height INTEGER DEFAULT 0,
    out_fps REAL DEFAULT 0,
    command TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS profiles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    data_json TEXT NOT NULL,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS watch_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    enabled INTEGER DEFAULT 1,
    data_json TEXT NOT NULL,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS watch_seen (
    path TEXT PRIMARY KEY,
    size INTEGER,
    mtime REAL,
    rule_id INTEGER,
    seen_at REAL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);
"""

ACTIVE_STATUSES = ("queued", "running", "paused")
FINISHED_STATUSES = ("done", "failed", "cancelled", "skipped")


def init():
    global _conn
    config.ensure_dirs()
    _conn = sqlite3.connect(config.DB_PATH, check_same_thread=False, isolation_level=None)
    _conn.row_factory = sqlite3.Row
    with _lock:
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.executescript(SCHEMA)
        existing = {r["name"] for r in _conn.execute("PRAGMA table_info(jobs)").fetchall()}
        migrations = [
            ("out_codec", "TEXT DEFAULT ''"),
            ("out_width", "INTEGER DEFAULT 0"),
            ("out_height", "INTEGER DEFAULT 0"),
            ("out_fps", "REAL DEFAULT 0"),
        ]
        for col, col_def in migrations:
            if col not in existing:
                _conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {col_def}")


def q(sql, params=()):
    with _lock:
        return [dict(r) for r in _conn.execute(sql, params).fetchall()]


def q1(sql, params=()):
    rows = q(sql, params)
    return rows[0] if rows else None


def ex(sql, params=()):
    with _lock:
        cur = _conn.execute(sql, params)
        return cur.lastrowid


# ---------------------------------------------------------------- settings
DEFAULT_SETTINGS = {
    "max_concurrent": 1,
    "queue_paused": False,
    "watch_interval": 30,
    "video_extensions": "mp4,mkv,mov,avi,ts,m2ts,mts,wmv,flv,webm,m4v,mpg,mpeg,vob,3gp,rmvb,rm",
    "exclude_extensions": "",
    "history_keep_days": 0,
    "setup_completed": False,
    "dirs": {
        "storage_roots": [],
        "output_dir": "",
        "watch_dir": "",
    },
    "notify": {
        "on_success": False,
        "on_failure": True,
        "on_queue_done": True,
        "bark_url": "",
        "telegram_token": "",
        "telegram_chat_id": "",
        "wecom_webhook": "",
        "serverchan_key": "",
        "webhook_url": "",
    },
}


def get_settings():
    s = json.loads(json.dumps(DEFAULT_SETTINGS))
    for row in q("SELECT key, value_json FROM settings"):
        try:
            val = json.loads(row["value_json"])
        except ValueError:
            continue
        if isinstance(s.get(row["key"]), dict) and isinstance(val, dict):
            s[row["key"]].update(val)
        else:
            s[row["key"]] = val
    return s


def set_setting(key, value):
    ex("INSERT INTO settings(key, value_json) VALUES(?, ?) "
       "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json",
       (key, json.dumps(value, ensure_ascii=False)))


def get_setting(key):
    return get_settings().get(key)


# ---------------------------------------------------------------- profiles
def _profile_row(r):
    return {"id": r["id"], "name": r["name"], "data": json.loads(r["data_json"]),
            "updated_at": r["updated_at"]}


def list_profiles():
    return [_profile_row(r) for r in q("SELECT * FROM profiles ORDER BY id")]


def get_profile(pid):
    r = q1("SELECT * FROM profiles WHERE id=?", (pid,))
    return _profile_row(r) if r else None


def save_profile(pid, name, data):
    now = time.time()
    if pid:
        ex("UPDATE profiles SET name=?, data_json=?, updated_at=? WHERE id=?",
           (name, json.dumps(data, ensure_ascii=False), now, pid))
        return pid
    return ex("INSERT INTO profiles(name, data_json, updated_at) VALUES(?,?,?)",
              (name, json.dumps(data, ensure_ascii=False), now))


def delete_profile(pid):
    ex("DELETE FROM profiles WHERE id=?", (pid,))


# ---------------------------------------------------------------- watch rules
def _rule_row(r):
    return {"id": r["id"], "name": r["name"], "enabled": bool(r["enabled"]),
            "data": json.loads(r["data_json"]), "updated_at": r["updated_at"]}


def list_rules():
    return [_rule_row(r) for r in q("SELECT * FROM watch_rules ORDER BY id")]


def get_rule(rid):
    r = q1("SELECT * FROM watch_rules WHERE id=?", (rid,))
    return _rule_row(r) if r else None


def save_rule(rid, name, enabled, data):
    now = time.time()
    payload = json.dumps(data, ensure_ascii=False)
    if rid:
        ex("UPDATE watch_rules SET name=?, enabled=?, data_json=?, updated_at=? WHERE id=?",
           (name, int(bool(enabled)), payload, now, rid))
        return rid
    return ex("INSERT INTO watch_rules(name, enabled, data_json, updated_at) VALUES(?,?,?,?)",
              (name, int(bool(enabled)), payload, now))


def delete_rule(rid):
    ex("DELETE FROM watch_rules WHERE id=?", (rid,))
    ex("DELETE FROM watch_seen WHERE rule_id=?", (rid,))


# ---------------------------------------------------------------- jobs
JOB_LIST_FIELDS = ("id, status, source, output, rel_dir, profile_name, origin, position, "
                   "created_at, started_at, finished_at, progress, fps, avg_fps, eta, error, "
                   "src_size, out_size, out_codec, out_width, out_height, out_fps")


def job_from_row(r):
    if r is None:
        return None
    d = dict(r)
    for k in ("profile_json", "output_json"):
        if k in d:
            d[k[:-5]] = json.loads(d.pop(k) or "{}")
    return d


def get_job(jid):
    return job_from_row(q1("SELECT * FROM jobs WHERE id=?", (jid,)))


def add_job(source, profile_name, profile, output, rel_dir="", origin="manual", src_size=0):
    now = time.time()
    pos = (q1("SELECT MAX(position) AS m FROM jobs")["m"] or 0) + 1
    return ex(
        "INSERT INTO jobs(status, source, rel_dir, profile_name, profile_json, output_json, origin, "
        "position, created_at, src_size) VALUES('queued',?,?,?,?,?,?,?,?,?)",
        (source, rel_dir, profile_name, json.dumps(profile, ensure_ascii=False),
         json.dumps(output, ensure_ascii=False), origin, pos, now, src_size))


def update_job(jid, **fields):
    if not fields:
        return
    keys = ", ".join(f"{k}=?" for k in fields)
    ex(f"UPDATE jobs SET {keys} WHERE id=?", (*fields.values(), jid))
