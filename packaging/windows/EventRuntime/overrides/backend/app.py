"""赛事组织系统 · 唯一后端入口（配置驱动版）。

只运行一个 Flask 进程：v4 赛事中心（/events/）由正式配置驱动，
数据落在项目内 .local/match.db 的 er_ 系列独立表中。
桌面配置器（configure_event.cmd）生成正式 JSON，赛事中心导入后组织比赛。

本机 / 局域网：双击 start.cmd，访问 127.0.0.1:8768
公网：双击 start-public.cmd，由 Cloudflare / ngrok 隧道转发回本进程。
本机、局域网、公网共用同一后端与同一数据库，不存在多份数据需要同步。

所有路径相对本文件推导，换机器 / 换盘符都可用。请勿同时启动第二个 app.py。
"""
from __future__ import annotations

import os
import secrets
from datetime import timedelta
from pathlib import Path

from flask import Flask, redirect, url_for
from app_paths import RESOURCE_ROOT, data_directory

ROOT = Path(__file__).resolve().parent.parent
LOCAL_DIR = data_directory("Runtime")
DB_PATH = LOCAL_DIR / "match.db"
SECRET_PATH = LOCAL_DIR / "secret_key.txt"
PORT = int(os.environ.get("PORT", "8768"))
HOST = os.environ.get("HOST", "0.0.0.0")


def load_secret() -> str:
    """签名密钥落盘，服务重启后已登录用户不需要重新登录。"""
    SECRET_PATH.parent.mkdir(parents=True, exist_ok=True)
    if SECRET_PATH.exists():
        value = SECRET_PATH.read_text(encoding="utf-8").strip()
        if value:
            return value
    value = secrets.token_hex(32)
    SECRET_PATH.write_text(value, encoding="utf-8")
    return value


app = Flask(
    __name__,
    template_folder=str(RESOURCE_ROOT / "frontend/templates"),
    static_folder=str(RESOURCE_ROOT / "frontend/static"),
    static_url_path="/static",
)
app.config.update(
    SESSION_COOKIE_NAME="event_session",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=False,
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    MAX_CONTENT_LENGTH=2 * 1024 * 1024 + 64 * 1024,
    TEMPLATES_AUTO_RELOAD=True,
)
app.secret_key = load_secret()


@app.get("/")
def root():
    return redirect(url_for("events.index"), code=302)


from event_runtime.web import register_runtime

register_runtime(app, lambda: DB_PATH)


if __name__ == "__main__":
    if os.name == "nt":
        from werkzeug.serving import ThreadedWSGIServer
        # Windows permits duplicate listeners with SO_REUSEADDR; serve one process per port.
        ThreadedWSGIServer.allow_reuse_address = False
    print(f"赛事中心: http://{HOST}:{PORT}")
    app.run(host=HOST, port=PORT, threaded=True, use_reloader=False, debug=False)
