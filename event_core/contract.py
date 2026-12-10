"""赛事配置v4及v3升级合同：event是唯一权威数据，不携带旧运行端规则快照。"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from . import dependencies as D
from . import options as O
from . import fields as W
from . import roster
from . import execution as E

FORMAT = "赛事配置文件"
VERSION = 4


class ValidationIssue(tuple):
    """保留原四项详情接口，同时携带可定位到界面的字段。"""
    def __new__(cls, page, message, index=None, section=None, fields=()):
        issue = super().__new__(cls, (page, message, index, section))
        issue.fields = tuple(fields)
        return issue


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def validate(app, details=False):
    class Errors(list):
        index = None
        section = None
        def append(self, item, fields=()):
            super().append(ValidationIssue(*item, self.index, self.section, fields))
    errors = Errors()
    count = D.participant_count(app)
    if not count or count < 2:
        errors.append(("type", "请确认至少 2 支队伍或 2 名选手的参赛数量。"), fields=("participant_count",))
    if isinstance(app.roster_data, dict) and getattr(app, "participant_count", None):
        if D.positive(app.participant_count.get()) != count:
            errors.append(("type", "参赛数量与导入名单不一致，请重新确认数量。"), fields=("participant_count", "roster"))
    if not app.event_name.get().strip():
        errors.append(("type", "请填写赛事名称。"), fields=("event_name",))
    try:
        n = int(app.stage_count.get())
        if not 1 <= n <= 16 or n != len(app.stage_configs):
            raise ValueError
    except (ValueError, TypeError):
        errors.append(("type", "阶段数量必须为 1～16 的整数，并与实际阶段一致。"), fields=("stage_count",))
    for code in W.GLOBAL_CODES:
        if not W.item_visible(app, code):
            continue
        if code == "end_confirm_count":
            continue
        if app.opt_value(code) not in O.choices(W.BY_CODE[code]):
            errors.append(("type" if code in W.TYPE_CODES else "operations",
                           "请选择有效的%s。" % W.BY_CODE[code]["name"]), fields=(code,))
    total = D.confirmation_pool(app)
    required = app.opt_value("end_confirm_count")
    number = D.positive(required)
    if required == "全体":
        if not total:
            errors.append(("operations", "无法确定全体确认人的数量，请导入完整名单或单独设置裁判。"), fields=("end_confirm_count",))
    elif not number or (total and number > total) or (total is None and number > 1):
        errors.append(("operations", "确认人数必须在 1 到全体人数之间；当前全体人数为 %s。" % (total or "待识别")), fields=("end_confirm_count",))
    if "团体" not in app._event_mode_value() and app.opt_value("match_end_decider") != "由裁判判定":
        errors.append(("operations", "单人赛只能由裁判判定比赛结束。"), fields=("match_end_decider",))
    if app.opt_value("referee_source") == "单独设置裁判":
        names = app.referee_list()
        if not names:
            errors.append(("type", "单独设置裁判时，请至少填写一名裁判。"), fields=("referee_names",))
        elif len(set(names)) != len(names):
            errors.append(("type", "独立裁判名单中存在重复姓名，请检查。"), fields=("referee_names",))
    ok, msg = roster.from_import({"participants": app.roster_data})
    if ok:
        ok, msg = roster.verify_mode(app.roster_data, app._event_mode_value())
    if not ok:
        errors.append(("type", msg), fields=("roster", "tournament_mode"))
    previous_output = None
    for i, cfg in enumerate(app.stage_configs):
        errors.index = i
        prefix = "阶段 %d：" % (i + 1)
        def fail(message, *fields):
            errors.append(("stage", prefix + message), fields=fields)
        for code in W.STAGE_CODES:
            if not W.stage_item_visible(app, i, code):
                continue
            errors.section = section_for(code)
            item = W.BY_CODE[code]
            value = cfg.get(code, "")
            if item["type"] == "数值":
                try:
                    if not D.number_valid(code, value):
                        raise ValueError
                except (TypeError, ValueError):
                    fail(item["name"] + ("必须是非负整数。" if code in O.NONNEGATIVE_CODES else "必须是正整数。"), code)
            elif value not in W.item_choices(app, i, code):
                if code == "stage_type" and i == 0 and value == "附加排位赛 Placement Matches":
                    fail("第一阶段不能使用附加排位赛，请先设置循环赛或淘汰赛。", code)
                    continue
                fail("请选择有效的" + item["name"] + "。", code)
        errors.section = "games"
        games = cfg.get("games")
        if not isinstance(games, list) or not games:
            fail("请至少添加一条对局。", "games")
        elif any(not isinstance(g, dict) or g.get("type") not in O.GAME_TYPES for g in games):
            fail("对局类型无效，请重新选择。", "games")
        errors.section = "scoring"
        try:
            chase = "追分制" in cfg["scoring_scheme"]
            target = int(cfg["base_step"]) if chase else target_points(cfg)
            if not chase and cfg["points_per_set"].startswith("自定义") and target % 2 == 0:
                fail("自定义目标分必须是奇数。", "custom_points")
            if int(cfg["switch_offset"]) > target:
                fail("换边提示分不能大于每局目标分或追分步长。", "switch_offset")
            if not chase and "最高N分封顶" in cfg["deuce_and_cap"] and int(cfg["deuce_and_cap_n"]) < target:
                fail("封顶分数不能小于每局目标分。", "deuce_and_cap_n")
            if W.stage_item_visible(app, i, "guess_step") and chase and int(cfg["guess_step"]) > int(cfg["base_step"]):
                fail("竞猜判定步长不能大于每局新增分数。", "guess_step")
            if W.stage_item_visible(app, i, "guess_step") and not chase and int(cfg["guess_step"]) > target:
                fail("竞猜判定步长不能大于每局目标分。", "guess_step")
        except (KeyError, ValueError, TypeError):
            pass  # 字段错误由上面的逐项校验报告
        errors.section = "topology"
        ctx = D.stage_context(app, i)
        available = ctx["available"]
        if cfg.get("stage_type") == D.RR:
            groups = ctx["groups"]
            if available and groups and groups > available:
                fail("分组数量不能超过本阶段参赛人数或队伍数（最多 %d）。" % available, "group_count")
            size = D.positive(cfg.get("players_per_group"))
            if str(cfg.get("grouping_method", "")).startswith("指定每组") and size and available and size > available:
                fail("每组人数或队伍数量不能超过本阶段参赛数量（最多 %d）。" % available, "players_per_group")
            errors.section = "outcome"
            limit = ctx["min_size"]
            if not D.is_final(app, i):
                adv = D.positive(cfg.get("advancement_count"))
                if limit and adv and adv > limit:
                    fail("晋级名额不能超过最小分组的人数或队伍数（最多 %d）。" % limit, "advancement_count")
            elif len(app.stage_configs) == 1:
                if cfg.get("round_robin_final") == "出线后再比赛":
                    fail("出线后再比赛需要增加第二阶段，请在冠亚季军产生方式中选择该项以添加阶段2。", "round_robin_final")
                if (groups and groups > 1 and cfg.get("round_robin_final") == "直接比较各组成绩"
                        and cfg.get("cross_group_ranking") == "总胜场→总净胜分→抽签（各组场次相同）"
                        and ctx["min_size"] != ctx["max_size"]):
                    fail("各组参赛数量不同、循环场次不同，不能直接比较总胜场；请选择胜率与净胜分率规则。", "cross_group_ranking")
            elif groups and groups != 1:
                fail("多阶段赛事的最终循环赛需要只设 1 个循环组；直接比较各组成绩选项适用于单阶段循环赛。", "grouping_method", "group_count" if cfg.get("grouping_method") == "指定组数" else "players_per_group")
        elif "淘汰" in str(cfg.get("stage_type", "")):
            draw = D.positive(cfg.get("draw_size"))
            if draw and not D.is_power_of_two(draw):
                fail("签表大小必须是 2 的幂（2、4、8、16、32…）。", "draw_size")
            if draw and available and draw < available:
                fail("签表大小不能小于本阶段参赛人数或队伍数（至少 %d）。" % available, "draw_size")
            if draw and draw < 2:
                fail("淘汰赛签表至少需要 2 个签位。", "draw_size")
        elif cfg.get("stage_type") == D.PLACEMENT:
            if not D.is_final(app, i):
                fail("附加排位赛用于最终补排名，请放在最后一个阶段；当前未定义排位赛后继续出线的规则。", "stage_type")
            source = cfg.get("placement_source")
            if not D.placement_sources(app, i):
                fail("附加排位赛需要前一阶段为循环赛或单败淘汰赛；双败及排位赛后暂不支持继续附加排位。", "placement_source")
            if source in D.placement_sources(app, i):
                if available is None:
                    previous_count = ctx["previous"]["available"]
                    minimum = 4 if source == D.PLACEMENT_BRONZE else 8
                    if source == D.PLACEMENT_RR:
                        fail("请先确定上一循环阶段的有效分组和出线名额。", "placement_source")
                    else:
                        fail("%s要求上一单败阶段至少 %d 名实际参赛方，当前为 %s；不能用轮空签位充当负者。" % (source, minimum, previous_count or "待确定"), "placement_source")
                elif available < 2:
                    fail("附加排位赛至少需要 2 名实际参赛方。", "placement_source")
            if cfg.get("placement_format") == "四人交叉排位（1对4、2对3）" and available is not None and available != 4:
                fail("四人交叉排位要求恰好 4 名参赛方，当前为 %d；其他人数请选择相邻名次排位。" % available, "placement_format")
    for page, message, index, section, fields in E.issues(app):
        issue = ValidationIssue(page, message, index, section, fields)
        issue.execution_check = index is not None
        errors.extend([issue])
    return errors if details else [(page, message) for page, message, _, _ in errors]


def section_for(code):
    if code == "stage_type":
        return "stage_type"
    if code in W.LINEUP_CODES or code == "games":
        return "games"
    if code in ("ranking_method", "advancement_count", "third_place_match", "round_robin_final", "cross_group_ranking", "knockout_finish", "knockout_qualifiers") + W.POINT_CODES:
        return "outcome"
    if code in ("group_assignment", "draw_method"):
        return "topology"
    if code in {c for codes in W.TOPOLOGY_BY_TYPE.values() for c in codes}:
        return "topology"
    return "scoring"


def target_points(cfg):
    return int(cfg["custom_points"]) if cfg["points_per_set"].startswith("自定义") else int(cfg["points_per_set"].split("分")[0])


def event_data(app) -> dict:
    stages = []
    for i, cfg in enumerate(app.stage_configs):
        stage = {code: (int(cfg[code]) if W.BY_CODE[code]["type"] == "数值" else cfg[code])
                 for code in W.STAGE_CODES if W.stage_item_visible(app, i, code)}
        if cfg.get("stage_type") == D.RR and D.is_final(app, i) and len(app.stage_configs) > 1:
            stage["round_robin_final"] = "直接比较各组成绩"
        if "追分制" in cfg.get("scoring_scheme", ""):
            stage["best_of_sets"] = O.choices(W.BY_CODE["best_of_sets"])[0]
            stage["switch_scope"] = "每个追分段"
        elif not W.stage_item_visible(app, i, "switch_scope"):
            stage["switch_scope"] = "每小局"
        if app.opt_value("guess_enabled") == "开设比赛竞猜":
            stage["guess_unit"] = "追分段" if "追分制" in cfg.get("scoring_scheme", "") else "小局"
        if "团体" in app._event_mode_value():
            stage["team_result_basis"] = "追分最终累计比分" if "追分制" in cfg.get("scoring_scheme", "") else "项目胜场加权合计"
        if cfg.get("stage_type") == D.RR:
            stage["ranking_tie_fallback"] = "抽签"
            if D.stage_context(app, i)["groups"] == 1:
                stage["group_assignment"] = "全体同组"
        if cfg.get("stage_type") == D.SE and i + 1 < len(app.stage_configs):
            following = app.stage_configs[i + 1]
            if following.get("stage_type") == D.PLACEMENT and following.get("placement_source") == D.PLACEMENT_FIFTH:
                stage["third_place_match"] = O.choices(W.BY_CODE["third_place_match"])[1]
        stage["games"] = [{"type": g["type"]} for g in cfg["games"]]
        stages.append(stage)
    return {"name": app.event_name.get().strip(), "participant_count": D.participant_count(app), "execution_rules_version": E.RULES_VERSION,
            **{code: app.opt_value(code) for code in W.GLOBAL_CODES if W.item_visible(app, code)},
            "referees": app.referee_list() if app.opt_value("referee_source") == "单独设置裁判" else [],
            "stages": stages, "participants": roster.for_export(app.roster_data)}


def canonical_event(event):
    """领域数据规范化，不创建界面对象；去除不适用字段并明确派生设置。"""
    view = SimpleNamespace(
        event_name=SimpleNamespace(get=lambda: event["name"]),
        participant_count=SimpleNamespace(get=lambda: str(event["participant_count"])),
        stage_count=SimpleNamespace(get=lambda: str(len(event["stages"]))),
        stage_configs=event["stages"], roster_data=event.get("participants"),
        referee_list=lambda: [name.strip() for name in event.get("referees", [])],
        opt_value=lambda code: event.get(code),
        _event_mode_value=lambda: event["tournament_mode"])
    return event_data(view)


def to_editor(raw: dict) -> dict:
    """v4 严格导入；v3 保留原设置并允许新增执行设置留空待补。"""
    legacy = raw.get("version") == 3
    if raw.get("version") not in (3, VERSION) or raw.get("format") != FORMAT:
        raise ValueError("配置格式或版本不兼容。")
    event = raw.get("event")
    if not isinstance(event, dict) or not isinstance(event.get("stages"), list):
        raise ValueError("配置文件缺少 event 或 stages。")
    stages = event["stages"]
    if not 1 <= len(stages) <= 16 or any(not isinstance(s, dict) for s in stages):
        raise ValueError("阶段必须为 1～16 个对象。")
    if not isinstance(event.get("name"), str) or not event["name"].strip():
        raise ValueError("赛事名称无效。")
    event = dict(event)
    if not legacy and (type(event.get("execution_rules_version")) is not int or event["execution_rules_version"] != E.RULES_VERSION):
        raise ValueError("执行规则版本不兼容。")
    inferred = event.get("participant_count")
    if type(inferred) is not int:
        roster_data = event.get("participants")
        inferred = len(roster_data["units"]) if isinstance(roster_data, dict) and isinstance(roster_data.get("units"), list) else None
    stages = D.migrate_final_fields(stages, inferred) if legacy else [dict(stage) for stage in stages]
    for stage in stages:
        if "grouping_method" in stage:
            stage["grouping_method"] = D.grouping_method(stage["grouping_method"], event.get("tournament_mode", ""))
    # 兼容早期 v3 文件：旧程序未提供裁判来源和结束确认方式。
    if legacy:
        if event.get("retirement") == "标准国际规则（成绩全清）":
            event["retirement"] = "清除已有成绩"
        event.setdefault("referee_source", "由参赛选手作为裁判")
        event.setdefault("match_end_decider", "由裁判判定")
        event.setdefault("end_confirm_count", "1")
        event.setdefault("guess_enabled", "开设比赛竞猜")
    for stage in stages:
        if legacy and stage.get("stage_type") == "附加排位赛 Placement Matches":
            stage.setdefault("placement_format", "相邻名次排位（1对2、3对4…）")
        if legacy and event["guess_enabled"] == "开设比赛竞猜" and "独立" in stage.get("scoring_scheme", ""):
            stage.setdefault("guess_rule", "按本局新增得分判定")
    referees = event.get("referees", [])
    if not isinstance(referees, list) or any(not isinstance(name, str) or not name.strip() or any(c in name for c in "\n,，、;；") for name in referees):
        raise ValueError("独立裁判名单必须是姓名数组。")
    if event.get("referee_source") != "单独设置裁判" and referees:
        raise ValueError("裁判来源选择参赛选手时，不应同时提供独立裁判名单。")
    for code in W.GLOBAL_CODES:
        if code not in event and not W.item_visible(SimpleNamespace(opt_value=lambda key: event.get(key)), code):
            continue
        if legacy and code in O.NEW_GLOBAL_CODES and code not in event:
            continue
        if code == "end_confirm_count":
            if not isinstance(event.get(code), str) or (event[code] != "全体" and not D.positive(event[code])):
                raise ValueError("比赛结束确认人数无效。")
            continue
        if event.get(code) not in O.choices(W.BY_CODE[code]):
            raise ValueError("全局选项无效：" + code)
    for stage in stages:
        for code, value in stage.items():
            if code == "games":
                if not isinstance(value, list) or any(not isinstance(g, dict) or g.get("type") not in O.GAME_TYPES for g in value):
                    raise ValueError("对局列表无效。")
            elif code not in W.STAGE_CODES:
                if code not in E.DERIVED_STAGE_CODES:
                    raise ValueError("未知阶段字段：" + code)
            elif W.BY_CODE[code]["type"] == "数值":
                if type(value) is not int or not D.number_valid(code, value):
                    raise ValueError("数值字段必须是%s整数：%s" % ("非负" if code in O.NONNEGATIVE_CODES else "正", code))
            elif value not in O.choices(W.BY_CODE[code]):
                raise ValueError("选项取值无效：" + code)
    count = event.get("participant_count")
    if not legacy and (type(count) is not int or count < 2):
        raise ValueError("v4必须声明至少2名选手或2支队伍的参赛数量。")
    if count is None and isinstance(event.get("participants"), dict):
        count = len(event["participants"].get("units", []))
    if "participant_count" in event and (type(count) is not int or count < 2):
        raise ValueError("参赛数量必须是至少为 2 的整数。")
    result = {"event_name": event["name"], "participant_count": count or "", "referee_names": "\n".join(referees), "participants": event.get("participants"),
              "ui_options": {**{c: event.get(c, "") for c in W.GLOBAL_CODES},
                             "_stage_count": str(len(stages)), "_stages": stages}}
    if len(stages) != len(event["stages"]):
        result["_migration_notice"] = "旧版隐藏的淘汰决赛已拆分为独立阶段，请核对各阶段设置。"
    if legacy:
        result["_migration_notice"] = result.get("_migration_notice", "") + "已升级旧版v3配置；新增执行设置保持空白，请补填后导出v4。"
    ok, msg = roster.from_import(result)
    if not ok:
        raise ValueError(msg)
    view = SimpleNamespace(
        event_name=SimpleNamespace(get=lambda: event["name"]),
        participant_count=SimpleNamespace(get=lambda: str(count or "")),
        stage_count=SimpleNamespace(get=lambda: str(len(stages))),
        stage_configs=stages, roster_data=event.get("participants"),
        referee_list=lambda: [name.strip() for name in referees],
        opt_value=lambda code: event.get(code),
        _event_mode_value=lambda: event.get("tournament_mode"))
    errors = validate(view, details=True)
    if legacy and count is None:  # 早期v3未记录规模，允许导入后补填
        errors = [issue for issue in errors if "请确认至少" not in issue[1]]
    if legacy:
        missing = {(None, code) for code in O.NEW_GLOBAL_CODES if code not in event}
        missing.update((i, code) for i, stage in enumerate(stages) for code in O.NEW_STAGE_CODES if code not in stage)
        errors = [issue for issue in errors if not getattr(issue, "execution_check", False)
                  and not any((issue[2], code) in missing for code in issue.fields)]
    if errors:
        raise ValueError("\n".join(issue[1] for issue in errors))
    if not legacy:
        expected = event_data(view)
        for i, stage in enumerate(stages):
            if "追分制" in stage.get("scoring_scheme", "") and stage.get("best_of_sets") != O.choices(W.BY_CODE["best_of_sets"])[0]:
                raise ValueError("追分制固定按接力段运行，不支持BO多小局。")
            for code in E.DERIVED_STAGE_CODES:
                if stage.get(code) != expected["stages"][i].get(code):
                    raise ValueError("派生执行设置不一致：阶段%d.%s" % (i + 1, code))
    return result
