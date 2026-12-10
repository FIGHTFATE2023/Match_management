"""只接受正式v4配置，转换为不可变赛事规则快照，不读取编辑器草稿。"""
import copy
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from event_core import contract, options
from .errors import EventError

MAX_CONFIG_BYTES = 2 * 1024 * 1024
MAX_DRAW_SIZE = 4096
MAX_FIXTURES = 10000


def validate_runtime_capacity(event):
    """在展开签表前拒绝超出单进程运行端容量的输入。"""
    if type(event.get("participant_count")) is int and event["participant_count"] > 1024:
        raise EventError("当前运行端每赛事最多支持1024个参赛单位。", 400)
    if isinstance(event.get("referees"), list) and any(isinstance(name, str) and len(name.strip()) > 120 for name in event["referees"]):
        raise EventError("裁判姓名最多120字，须与登录姓名一致。", 400)
    stages = event.get("stages", [])
    for stage in stages if isinstance(stages, list) else []:
        if not isinstance(stage, dict):
            continue
        if type(stage.get("draw_size")) is int and stage["draw_size"] > MAX_DRAW_SIZE:
            raise EventError("当前运行端签表最多4096个签位。", 400)
        if isinstance(stage.get("games"), list) and len(stage["games"]) > 64:
            raise EventError("当前运行端每场最多支持64项对局。", 400)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def parse_config(content):
    if isinstance(content, bytes):
        if len(content) > MAX_CONFIG_BYTES:
            raise EventError("配置文件不能超过2MB。", 400)
        try:
            content = content.decode("utf-8-sig")
        except UnicodeError as exc:
            raise EventError("正式配置必须为UTF-8 JSON；草稿不能用于运行比赛。", 400) from exc
    if isinstance(content, str):
        if len(content.encode("utf-8")) > MAX_CONFIG_BYTES:
            raise EventError("配置文件不能超过2MB。", 400)
        try:
            content = json.loads(content)
        except ValueError as exc:
            raise EventError("正式配置JSON不可识别。", 400) from exc
    if not isinstance(content, dict) or content.get("format") != contract.FORMAT:
        raise EventError("只接受校验导出的正式赛事配置，不能导入编辑草稿。", 400)
    if type(content.get("version")) is not int or content["version"] != contract.VERSION:
        raise EventError("运行端只接受v4正式配置；旧文件请在配置器补填后重新导出。", 400)
    if not isinstance(content.get("event"), dict):
        raise EventError("配置缺少event对象。", 400)
    validate_runtime_capacity(content["event"])
    try:
        contract.to_editor(content)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        raise EventError("配置校验失败：" + str(exc), 400) from exc
    event = contract.canonical_event(copy.deepcopy(content["event"]))
    return event, hashlib.sha256(canonical(event).encode("utf-8")).hexdigest()


def validate_roster(config, roster):
    if not isinstance(roster, dict) or roster.get("mode") != ("team" if "团体" in config["tournament_mode"] else "solo"):
        raise EventError("名单性质与赛事配置不一致。", 400)
    roster = copy.deepcopy(roster)
    units = roster.get("units")
    if not isinstance(units, list) or len(units) != config["participant_count"]:
        raise EventError("实际参赛单位数量必须与配置声明一致。", 400)
    names, people = set(), set()
    for unit in units:
        if not isinstance(unit, dict) or not isinstance(unit.get("name"), str) or not unit["name"].strip():
            raise EventError("参赛单位必须有姓名或队名。", 400)
        unit["name"] = unit["name"].strip()
        if len(unit["name"]) > 120:
            raise EventError("参赛单位名称最多120字。", 400)
        if unit["name"] in names:
            raise EventError("参赛单位重名。", 400)
        names.add(unit["name"])
        members = unit.get("all_members") if roster["mode"] == "team" else [unit]
        if not isinstance(members, list) or not members:
            raise EventError("每支队伍必须有完整队员名单。", 400)
        for member in members:
            if not isinstance(member, dict) or not isinstance(member.get("name"), str) or not member["name"].strip():
                raise EventError("队员姓名无效。", 400)
            member["name"] = member["name"].strip()
            if len(member["name"]) > 120:
                raise EventError("参赛人员姓名最多120字，须与登录姓名一致。", 400)
            if member["name"] in people:
                raise EventError("参赛人员重名或同时属于多个参赛单位。", 400)
            if member.get("gender") not in ("男", "女", "", None):
                raise EventError("名单性别无效。", 400)
            people.add(member["name"])
        if roster["mode"] == "team":
            if not isinstance(unit.get("captain"), str) or unit["captain"].strip() not in {m["name"] for m in members}:
                raise EventError("队长必须在本队完整成员名单中。", 400)
            unit["captain"] = unit["captain"].strip()
    raw = {"format": contract.FORMAT, "version": contract.VERSION, "event": {**config, "participants": roster}}
    parse_config(raw)
    return copy.deepcopy(roster)


def bo_count(rules):
    return (1, 3, 5, 7)[options.choices(next(i for i in options.ITEMS if i["code"] == "best_of_sets")).index(rules["best_of_sets"])]


def is_chase(rules):
    return rules["scoring_scheme"] == "追分制（多局累计总分定胜负）"


def target_points(rules):
    return rules["custom_points"] if rules["points_per_set"] == "自定义分数（仅允许奇数）" else int(rules["points_per_set"].split("分")[0])
