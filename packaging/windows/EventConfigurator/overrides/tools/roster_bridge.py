# -*- coding: utf-8 -*-
"""参赛名单接入配置程序的桥接层（不依赖 tkinter，便于独立测试）。

职责：
  - 自动识别外部名单的赛事性质，并解析成 participants 数据（复用 tools/roster_parser.py）
  - 读写 config/participants.json（与 config/event.json 分离）
  - 生成配置总览用的摘要文本
  - 导出/导入赛事配置文件时带上名单数据

本模块只处理「名单数据」，不改赛事运行逻辑，也不碰数据库。
"""
from __future__ import annotations

import json
from pathlib import Path

import roster_parser as Roster

from app_paths import data_directory
ROOT = data_directory("Configurator")


def participants_path(root: Path | str | None = None) -> Path:
    base = Path(root) if root is not None else ROOT
    return base / "config" / "participants.json"


def mode_from_event(value) -> str:
    """赛事性质中文值 -> 'solo' / 'team'，用于校验及旧接口。"""
    return Roster.normalize_mode(value)


def parse_file(path: Path | str, event_mode_value=None) -> tuple[bool, object]:
    """解析名单文件，返回 (成功, participants 字典 或 错误信息)。

    不传赛事性质时按内容自动识别；显式传入时保留旧调用方的兼容行为。
    """
    p = Path(path)
    if not p.exists():
        return False, "名单不可识别：文件不存在：%s" % p
    try:
        res = Roster.parse_roster_auto(p) if event_mode_value is None else Roster.parse_roster(p, event_mode_value)
    except Exception as exc:                       # 读取层异常也转成界面可读信息
        return False, "名单不可识别：无法读取文件：%s" % exc
    if not res.ok:
        return False, "名单不可识别：\n  - " + "\n  - ".join(res.errors)
    payload = Roster.to_participants_json(res)
    if event_mode_value is None and res.warnings:
        payload["warnings"] = list(res.warnings)
    return True, payload


def verify_mode(payload: dict | None, event_mode_value) -> tuple[bool, str]:
    """核对已导入名单的识别方式与当前赛事性质是否一致。

    未导入名单（None）视为合法——是否必须导入由调用方决定，本函数只负责
    「已导入的名单和当前赛事性质是否冲突」。
    """
    if payload is None:
        return True, ""
    if not isinstance(payload, dict):
        return False, "名单数据格式错误。"
    want = mode_from_event(event_mode_value)
    got = str(payload.get("mode") or "")
    if got and got != want:
        zh = {"solo": "单人赛", "team": "团体赛"}
        return False, ("参赛名单是按「%s」导入的，与当前赛事性质「%s」不一致；"
                       "请重新导入或改回赛事性质。" %
                       (zh.get(got, got), zh.get(want, want)))
    return True, ""


def save(payload: dict, root: Path | str | None = None) -> tuple[bool, str]:
    """写 config/participants.json，原子替换，避免半截文件。"""
    path = participants_path(root)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
        return True, "参赛名单已保存到 %s" % path
    except OSError as exc:
        return False, "保存参赛名单失败：%s" % exc


def load(root: Path | str | None = None) -> dict | None:
    """读 config/participants.json；文件不存在或格式错误时返回 None。"""
    path = participants_path(root)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) and "units" in data else None
    except (OSError, ValueError):
        return None


def clear(root: Path | str | None = None) -> tuple[bool, str]:
    """删除 config/participants.json（不存在也算成功）。"""
    path = participants_path(root)
    if not path.exists():
        return True, "没有已导入的参赛名单。"
    try:
        path.unlink()
        return True, "已清除参赛名单：%s" % path
    except OSError as exc:
        return False, "清除参赛名单失败：%s" % exc


def brief(payload: dict | None) -> str:
    """配置总览/状态栏用的一行摘要。"""
    if not payload:
        return "未导入参赛名单"
    count = payload.get("count", 0)
    mode = payload.get("mode", "")
    src = payload.get("source", "")
    unit = "支队伍" if mode == "team" else "名选手"
    return "参赛名单：%d %s（来源：%s）" % (count, unit, src or "未知")


def preview(payload: dict | None, limit: int | None = 4) -> str:
    """导入后给预览框用的可读文本（从 participants 字典生成，不依赖 RosterResult）。"""
    if not payload:
        return "尚未导入参赛名单。"
    lines = [brief(payload)]
    units = payload.get("units") or []
    if payload.get("mode") == "team":
        for u in units[:limit]:
            members = u.get("all_members") or []
            detail = "、".join(
                "%s(%s)" % (m.get("name", ""), m.get("gender") or "?")
                for m in (members if limit is None else members[:6])
            )
            more = "…" if limit is not None and len(members) > 6 else ""
            lines.append("  · %s %s｜队长 %s｜%d 人：%s%s" % (
                u.get("index", ""), u.get("name", ""),
                u.get("captain") or "缺", len(members), detail, more))
    else:
        for u in units[:limit]:
            lines.append("  · %s（%s）" % (
                u.get("name", ""), u.get("gender") or "性别未填"))
    if limit is not None and len(units) > limit:
        lines.append("  …… 其余 %d 项省略" % (len(units) - limit))
    return "\n".join(lines)


def for_export(payload: dict | None) -> dict | None:
    """导出赛事配置文件时附带名单（深拷贝基本字段，避免共享可变对象）。"""
    if not payload:
        return None
    return json.loads(json.dumps(payload, ensure_ascii=False))


def from_import(raw: dict) -> tuple[bool, object]:
    """导入赛事配置文件时校验名单字段，返回 (成功, payload 或 错误信息)。"""
    data = raw.get("participants")
    if data is None:
        return True, None
    if not isinstance(data, dict) or "units" not in data:
        return False, "配置文件中的参赛名单格式错误。"
    if str(data.get("mode", "")) not in ("solo", "team"):
        return False, "配置文件中的参赛名单识别方式无效。"
    if not isinstance(data.get("units"), list):
        return False, "配置文件中的参赛名单条目不是列表。"
    return True, data
