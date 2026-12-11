"""消息通知：Bark / Telegram / 企业微信机器人 / Server酱 / 通用 Webhook。"""
import json
import os
import threading
import urllib.parse
import urllib.request

from . import db


def _post_json(url, payload, timeout=10):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status


def _post_form(url, payload, timeout=10):
    data = urllib.parse.urlencode(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.status


def send_now(title, message, event="test", extra=None, cfg=None):
    """同步发送到所有已配置的渠道，返回 {渠道: 结果}。"""
    cfg = cfg or db.get_setting("notify") or {}
    results = {}

    def attempt(name, fn):
        try:
            fn()
            results[name] = "ok"
        except Exception as e:  # noqa: BLE001
            results[name] = f"error: {e}"

    if cfg.get("bark_url"):
        url = cfg["bark_url"].rstrip("/")
        attempt("bark", lambda: _post_json(url, {"title": title, "body": message,
                                                 "group": "HandBrake"}))
    if cfg.get("telegram_token") and cfg.get("telegram_chat_id"):
        url = f"https://api.telegram.org/bot{cfg['telegram_token']}/sendMessage"
        attempt("telegram", lambda: _post_json(url, {"chat_id": cfg["telegram_chat_id"],
                                                     "text": f"{title}\n{message}"}))
    if cfg.get("wecom_webhook"):
        attempt("wecom", lambda: _post_json(cfg["wecom_webhook"], {
            "msgtype": "text", "text": {"content": f"{title}\n{message}"}}))
    if cfg.get("serverchan_key"):
        key = cfg["serverchan_key"].strip()
        url = key if key.startswith("http") else f"https://sctapi.ftqq.com/{key}.send"
        attempt("serverchan", lambda: _post_form(url, {"title": title, "desp": message}))
    if cfg.get("webhook_url"):
        attempt("webhook", lambda: _post_json(cfg["webhook_url"], {
            "event": event, "title": title, "message": message, "data": extra or {}}))
    return results


def send(title, message, event="", extra=None):
    threading.Thread(target=send_now, args=(title, message, event, extra), daemon=True).start()


def _size(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}PB"


def job_event(job):
    cfg = db.get_setting("notify") or {}
    name = os.path.basename(job["source"])
    if job["status"] == "done" and cfg.get("on_success"):
        dur = int((job.get("finished_at") or 0) - (job.get("started_at") or 0))
        msg = (f"{name}\n{_size(job.get('src_size'))} → {_size(job.get('out_size'))}"
               f"  ({dur // 60}m{dur % 60}s)")
        send("✅ 转码完成 / Encode finished", msg, "job_done", {"id": job["id"]})
    elif job["status"] == "failed" and cfg.get("on_failure"):
        msg = f"{name}\n{(job.get('error') or '')[:300]}"
        send("❌ 转码失败 / Encode failed", msg, "job_failed", {"id": job["id"]})


def queue_done(stats):
    cfg = db.get_setting("notify") or {}
    if not cfg.get("on_queue_done"):
        return
    msg = (f"完成 done: {stats.get('done', 0)}  失败 failed: {stats.get('failed', 0)}  "
           f"取消 cancelled: {stats.get('cancelled', 0)}  跳过 skipped: {stats.get('skipped', 0)}")
    send("🏁 队列已全部完成 / Queue finished", msg, "queue_done", stats)
