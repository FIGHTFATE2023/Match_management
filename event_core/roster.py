"""不含文件导入与界面依赖的名单合同。"""
import json

def mode_from_event(value):
    return 'team' if '团体' in str(value) else 'solo'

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

def brief(payload: dict | None) -> str:
    """配置总览/状态栏用的一行摘要。"""
    if not payload:
        return "未导入参赛名单"
    count = payload.get("count", 0)
    mode = payload.get("mode", "")
    src = payload.get("source", "")
    unit = "支队伍" if mode == "team" else "名选手"
    return "参赛名单：%d %s（来源：%s）" % (count, unit, src or "未知")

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
