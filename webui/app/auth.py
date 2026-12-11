"""登录验证：基于 HMAC 签名的 Cookie 会话。"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

from . import config

COOKIE_NAME = "hbw_session"
_fail_lock = threading.Lock()
_failures = {}  # ip -> [timestamps]


def enabled():
    return bool(config.PASSWORD)


def _secret():
    path = os.path.join(config.DATA_DIR, "secret.key")
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            f.write(secrets.token_hex(32))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    with open(path, "r", encoding="utf-8") as f:
        base = f.read().strip()
    # 混入密码：修改密码后旧会话自动失效
    return hashlib.sha256((base + "|" + config.PASSWORD).encode()).digest()


def _b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(days=None):
    exp = time.time() + (days or config.SESSION_DAYS) * 86400
    payload = _b64(json.dumps({"exp": exp}).encode())
    sig = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def verify_token(token):
    if not enabled():
        return True
    if not token or "." not in token:
        return False
    payload, sig = token.rsplit(".", 1)
    expect = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expect):
        return False
    try:
        return json.loads(_unb64(payload)).get("exp", 0) > time.time()
    except ValueError:
        return False


def check_password(pw):
    return hmac.compare_digest((pw or "").encode(), config.PASSWORD.encode())


def locked_out(ip):
    """5 分钟内失败 5 次则锁定 5 分钟。"""
    now = time.time()
    with _fail_lock:
        lst = [t for t in _failures.get(ip, []) if now - t < 300]
        _failures[ip] = lst
        return len(lst) >= 5


def record_failure(ip):
    with _fail_lock:
        _failures.setdefault(ip, []).append(time.time())


def clear_failures(ip):
    with _fail_lock:
        _failures.pop(ip, None)
