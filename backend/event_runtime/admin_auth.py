"""内置组织者身份认证 · 新版赛事中心自包含。

后台独立维护 er_admins 表，
提供与旧 admin_lookup 同签名的 current_admin()，供 /admin 后台验证管理员会话。
管理员账号与赛事数据同库（Store 的数据库路径），首次启动写入默认账号。
"""
from __future__ import annotations

import secrets
from datetime import datetime

from werkzeug.security import check_password_hash, generate_password_hash

from flask import session

from .store import one
from .errors import EventError

ADMIN_SESSION_KEY = "event_admin_id"
ADMIN_CSRF_KEY = "event_admin_csrf"
ADMIN_VERSION_KEY = "event_admin_version"
DEFAULT_USERNAME = "admin"
DEFAULT_PASSWORD = "admin123"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_admin_table(store, seed=True):
    """在 Store 所用的同一数据库里建组织者账号表（可重复调用）。"""
    with store.connection(write=True) as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS er_admins (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                display_name  TEXT NOT NULL DEFAULT '',
                enabled       INTEGER NOT NULL DEFAULT 1,
                session_version INTEGER NOT NULL DEFAULT 0,
                created_at    TEXT NOT NULL
            )"""
        )
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(er_admins)")}
        if "session_version" not in columns:
            conn.execute("ALTER TABLE er_admins ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")
        if seed and not one(conn, "SELECT 1 FROM er_admins LIMIT 1"):
            conn.execute(
                "INSERT INTO er_admins(username,password_hash,display_name,created_at) VALUES(?,?,?,?)",
                (DEFAULT_USERNAME, generate_password_hash(DEFAULT_PASSWORD), "组织者", _now()),
            )


def verify_login(store, username, password):
    """校验账号验证码，成功返回管理员记录字典，失败返回 None。"""
    username = (username or "").strip()
    if not username or not password:
        return None
    with store.connection() as conn:
        row = one(conn, "SELECT * FROM er_admins WHERE username=? AND enabled=1", (username,))
    if not row or not check_password_hash(row["password_hash"], password):
        return None
    return {"id": row["id"], "username": row["username"], "display_name": row["display_name"], "session_version": row["session_version"]}


def current_admin(store):
    """与旧 admin_lookup 同签名：返回当前会话的管理员字典，否则 None。"""
    admin_id = session.get(ADMIN_SESSION_KEY)
    if not admin_id:
        return None
    with store.connection() as conn:
        row = one(conn, "SELECT id,username,display_name,session_version FROM er_admins WHERE id=? AND enabled=1", (admin_id,))
    # 旧会话视为初始版本，首次修改验证码后也会失效。
    return dict(row) if row and session.get(ADMIN_VERSION_KEY, 0) == row["session_version"] else None


def change_password(store, admin_id, current_password, new_password, confirmation):
    if new_password != confirmation:
        raise EventError("两次输入的新验证码不一致。", 400)
    if not new_password:
        raise EventError("请输入新验证码。", 400)
    if new_password == current_password:
        raise EventError("新验证码不能与当前验证码相同。", 400)
    with store.connection(write=True) as conn:
        admin = one(conn, "SELECT * FROM er_admins WHERE id=? AND enabled=1", (admin_id,))
        if not admin or not check_password_hash(admin["password_hash"], current_password):
            raise EventError("当前验证码不正确。", 403)
        conn.execute("UPDATE er_admins SET password_hash=?,session_version=session_version+1 WHERE id=?",
                     (generate_password_hash(new_password), admin_id))


def login_session(admin):
    session[ADMIN_SESSION_KEY] = admin["id"]
    session[ADMIN_VERSION_KEY] = admin["session_version"]
    session[ADMIN_CSRF_KEY] = secrets.token_urlsafe(32)


def logout_session():
    session.pop(ADMIN_SESSION_KEY, None)
    session.pop(ADMIN_VERSION_KEY, None)
    session.pop(ADMIN_CSRF_KEY, None)
