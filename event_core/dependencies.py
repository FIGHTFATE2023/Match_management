"""参赛规模与阶段间依赖推导，界面和文件校验共用。"""
from __future__ import annotations

from . import options as O

RR = "单循环赛 Round Robin"
SE = "单败淘汰赛 Single Elimination"
PLACEMENT = "附加排位赛 Placement Matches"
PLACEMENT_RR = "上一阶段各组出线者（争最终名次）"
PLACEMENT_BRONZE = "上一阶段半决赛负者（争季军）"
PLACEMENT_FIFTH = "上一阶段四分之一决赛负者（争第5至8名）"
DE = "双败淘汰赛 Double Elimination"
KO_COMPLETE = "打完整阶段后前N名晋级"
KO_STOP = "剩余N名即结束并全部晋级"
DRAW_ALLOWED = "允许平局（仅循环赛）"


def number_valid(code, value):
    try:
        n = int(str(value))
        return n >= 0 if code in O.NONNEGATIVE_CODES else n > 0
    except (ValueError, TypeError):
        return False


def knockout_flow_needed(app, index):
    return (app.stage_configs[index].get("stage_type") in (SE, DE) and not is_final(app, index)
            and app.stage_configs[index + 1].get("stage_type") != PLACEMENT)


def team_tie_possible(cfg):
    n = len(cfg.get("games") or [])
    weight = positive(cfg.get("last_weight"))
    if not n or not weight:
        return False
    total = n - 1 + weight
    half = total // 2
    return total % 2 == 0 and (half <= n - 1 or 0 <= half - weight <= n - 1)


def draws_allowed(app, index):
    cfg = app.stage_configs[index]
    return ("团体" in app._event_mode_value() and cfg.get("stage_type") == RR
            and "独立" in cfg.get("scoring_scheme", "") and team_tie_possible(cfg)
            and cfg.get("team_tie_policy") == DRAW_ALLOWED)


def crossing_available(app, index):
    previous = stage_context(app, index)["previous"]
    return bool(previous and previous["stage_type"] == RR and previous["groups"] == 2
                and previous["advancement_count"] == 2)


def placement_sources(app, index):
    if index <= 0:
        return []
    previous = app.stage_configs[index - 1].get("stage_type")
    if previous == RR:
        return [PLACEMENT_RR]
    if previous == SE:
        return [PLACEMENT_BRONZE, PLACEMENT_FIFTH]
    return []


def placement_needs_seeding(app, index):
    cfg = app.stage_configs[index]
    if cfg.get("placement_source") == PLACEMENT_FIFTH:
        return True
    ctx = stage_context(app, index)
    previous = ctx["previous"]
    return bool(cfg.get("placement_source") == PLACEMENT_RR and previous
                and (previous["groups"] or 0) > 1 and (ctx["available"] or 0) > 2)


def grouping_method(value, mode):
    if value in ("指定每组人数（自动计算组数）", "指定每组队伍数量（自动计算组数）"):
        return "指定每组队伍数量（自动计算组数）" if "团体" in str(mode) else "指定每组人数（自动计算组数）"
    return value


def is_power_of_two(value):
    number = positive(value)
    return bool(number and number >= 2 and number & (number - 1) == 0)


def next_power_of_two(number):
    return 1 << max(1, (number - 1).bit_length())


def is_final(app, index):
    return index == len(app.stage_configs) - 1


def medal_entries(app, index):
    return stage_context(app, index)["available"]


def migrate_final_fields(stages, count=None):
    """旧版隐藏淘汰决赛显式拆为两个阶段，不再导出隐含赛制。"""
    from types import SimpleNamespace
    stages = [dict(stage) for stage in stages]
    if not stages:
        return stages
    stage = stages[-1]
    if stage.get("stage_type") == RR:
        if stage.get("round_robin_final") == "小组出线后通过淘汰决赛确定冠亚季军":
            if len(stages) >= 16:
                raise ValueError("旧配置隐含一个淘汰阶段，拆分后超过 16 阶段，请先减少阶段后重新导入。")
            view = SimpleNamespace(stage_configs=stages, roster_data=None,
                                   participant_count=SimpleNamespace(get=lambda: str(count or "")))
            groups = stage_context(view, len(stages) - 1)["groups"]
            qualifiers = positive(stage.get("medal_qualifiers_per_group")) or 1
            final = dict(stage)
            stage["advancement_count"] = qualifiers
            stage.pop("round_robin_final", None)
            stage.pop("third_place_match", None)
            final.update(stage_type="单败淘汰赛 Single Elimination",
                         draw_size=next_power_of_two(groups * qualifiers) if groups else "",
                         third_place_match=final.get("third_place_match", "增设三、四名决赛"))
            final.setdefault("avoidance_rules.knockout", "同小组出线选手首轮回避（如A1对B2）")
            for key in ("grouping_method", "group_count", "players_per_group", "advancement_count", "ranking_method", "round_robin_final"):
                final.pop(key, None)
            stages.append(final)
        else:
            stage.setdefault("round_robin_final", "直接比较各组成绩")
            if stage["round_robin_final"] == "按循环赛总排名确定冠亚季军":
                stage["round_robin_final"] = "直接比较各组成绩"
    for i, stage in enumerate(stages):
        stage.pop("medal_qualifiers_per_group", None)
        if stage.get("placement_format") == "四强交叉排位（1对4、2对3）":
            stage["placement_format"] = "四人交叉排位（1对4、2对3）"
        if stage.get("stage_type") == PLACEMENT and i and stages[i - 1].get("stage_type") == RR:
            stage.setdefault("placement_source", PLACEMENT_RR)
    return stages


def positive(value):
    try:
        number = int(str(value))
        return number if number > 0 else None
    except (ValueError, TypeError):
        return None


def participant_count(app):
    data = getattr(app, "roster_data", None)
    if isinstance(data, dict) and isinstance(data.get("units"), list):
        return len(data["units"]) or None
    var = getattr(app, "participant_count", None)
    return positive(var.get()) if var else None


def confirmation_pool(app):
    """返回可确认人数，未知时不把队伍数误当作队员人数。"""
    if app.opt_value("match_end_decider") not in ("由队长判定", "由裁判判定"):
        return None
    if app.opt_value("match_end_decider") == "由队长判定":
        data = getattr(app, "roster_data", None)
        if isinstance(data, dict) and data.get("mode") == "team":
            return len({team.get("captain") for team in data.get("units", []) if team.get("captain")}) or None
        return participant_count(app)
    if app.opt_value("referee_source") == "单独设置裁判":
        return len(set(app.referee_list())) or None
    if app.opt_value("referee_source") != "由参赛选手作为裁判":
        return None
    if "团体" not in app._event_mode_value():
        return participant_count(app)
    data = getattr(app, "roster_data", None)
    if isinstance(data, dict) and data.get("mode") == "team":
        names = {member.get("name") for team in data.get("units", []) for member in team.get("all_members", []) if member.get("name")}
        return len(names) or None
    return None


def confirmation_value(app, value):
    total = confirmation_pool(app)
    return "全体" if total and positive(value) == total else value


def stage_context(app, index):
    available = participant_count(app)
    previous = None
    for i in range(index + 1):
        cfg = app.stage_configs[i]
        groups = min_size = max_size = output = None
        if cfg.get("stage_type") == PLACEMENT:
            available = None
            source = cfg.get("placement_source")
            if previous and source in placement_sources(app, i):
                if source == PLACEMENT_RR:
                    available = previous["output"]
                elif previous["available"]:
                    minimum = 4 if source == PLACEMENT_BRONZE else 8
                    if previous["available"] >= minimum:
                        available = 2 if source == PLACEMENT_BRONZE else 4
        if cfg.get("stage_type") == RR and available:
            if cfg.get("grouping_method") == "指定组数":
                groups = positive(cfg.get("group_count"))
            elif cfg.get("grouping_method") in ("指定每组人数（自动计算组数）", "指定每组队伍数量（自动计算组数）"):
                size = positive(cfg.get("players_per_group"))
                groups = (available + size - 1) // size if size else None
            if groups and groups <= available:
                min_size = available // groups
                max_size = (available + groups - 1) // groups
                adv = positive(cfg.get("advancement_count"))
                if adv and adv <= min_size:
                    output = groups * adv
        elif knockout_flow_needed(app, i) and available:
            qualifiers = positive(cfg.get("knockout_qualifiers"))
            if cfg.get("knockout_finish") in (KO_COMPLETE, KO_STOP) and is_power_of_two(qualifiers) and qualifiers <= available:
                if cfg.get("knockout_finish") != KO_STOP or qualifiers < available:
                    output = qualifiers
        current = {"available": available, "groups": groups, "min_size": min_size,
                   "max_size": max_size, "output": output, "previous": previous}
        if i == index:
            return current
        previous = {**current, "stage_type": cfg.get("stage_type"),
                    "advancement_count": positive(cfg.get("advancement_count"))}
        available = output


def avoidance_needed(app, index):
    if index <= 0:
        return False
    previous = stage_context(app, index)["previous"]
    return bool(previous and previous["stage_type"] == RR
                and previous["output"] and previous["groups"] > 1
                and previous["advancement_count"] > 1)


def context_text(app, index):
    ctx = stage_context(app, index)
    unit = "队" if "团体" in app._event_mode_value() else "人"
    count = ctx["available"]
    result = "本阶段参赛规模：%s%s。" % (count, unit) if count else "参赛规模待上游设置确定。"
    if ctx["min_size"]:
        if ctx["min_size"] == ctx["max_size"]:
            result += "分为 %d 组，每组 %d%s。" % (ctx["groups"], ctx["min_size"], unit)
        else:
            larger = count % ctx["groups"]
            result += "%d 组各 %d%s，%d 组各 %d%s。" % (larger, ctx["max_size"], unit, ctx["groups"] - larger, ctx["min_size"], unit)
        if not is_final(app, index):
            selected = positive(app.stage_configs[index].get("advancement_count"))
            result += "每组出线 %d%s，共 %d%s。" % (selected, unit, selected * ctx["groups"], unit) if selected and selected <= ctx["min_size"] else "待选择的每组晋级名额范围为 1～%d。" % ctx["min_size"]
    elif count and app.stage_configs[index].get("stage_type") == RR:
        result += "分组尚未确定，可选组数为 1～%d。" % count
    result += "这是最终阶段，在此确定最终名次，不设置下一阶段晋级。" if is_final(app, index) else "这是中间阶段，设置进入下一阶段的规则。"
    if index and not avoidance_needed(app, index) and app.stage_configs[index].get("stage_type") == "单败淘汰赛 Single Elimination":
        previous = ctx["previous"]
        if previous and previous["stage_type"] == RR and previous["output"]:
            reason = "每组仅一名出线，不会同组相遇" if previous["advancement_count"] == 1 else "只有一个来源小组，无法安排同组回避"
        elif previous and previous["stage_type"] == RR:
            reason = "前一阶段的有效分组及出线名额尚未确定"
        else:
            reason = "上一阶段没有循环赛分组来源"
        result += "首轮回避无需选择：" + reason + "。"
    return result


def number_summary(app, index):
    ctx = stage_context(app, index)
    cfg = app.stage_configs[index]
    unit = "队" if "团体" in app._event_mode_value() else "人"
    values = [f"参赛 {ctx['available']}{unit}"] if ctx["available"] else []
    if cfg.get("stage_type") == RR and ctx["min_size"]:
        groups = ctx["groups"]
        values.append(f"分为 {groups} 组")
        if ctx["min_size"] == ctx["max_size"]:
            values.append(f"每组 {ctx['min_size']}{unit}")
        else:
            larger = ctx["available"] % groups
            values.append(f"{larger}组 × {ctx['max_size']}{unit}，{groups-larger}组 × {ctx['min_size']}{unit}")
        advance = positive(cfg.get("advancement_count"))
        if not is_final(app, index) and advance and advance <= ctx["min_size"]:
            values.append(f"每组出线 {advance}{unit}")
    elif "淘汰" in str(cfg.get("stage_type", "")) and is_power_of_two(cfg.get("draw_size")):
        values.append(f"签表 {cfg['draw_size']} 签")
    return "  ·  ".join(values)


def outcome_text(app, index):
    cfg = app.stage_configs[index]
    if not is_final(app, index):
        following = app.stage_configs[index + 1]
        if cfg.get("stage_type") == SE and following.get("stage_type") == PLACEMENT:
            return "本阶段决赛仍产生冠亚军；后续附加排位赛只为指定负者补排名，不重新争夺冠军。"
        if cfg.get("stage_type") in (SE, DE):
            count = positive(cfg.get("knockout_qualifiers"))
            if cfg.get("knockout_finish") == KO_STOP:
                return "淘汰至剩余 %s 名参赛方即结束，全部进入下一阶段；本阶段不继续比赛争冠亚军。" % (count or "待定")
            return "本阶段打完后，排名前 %s 名进入下一阶段；同一淘汰轮次的并列名次不拆开，种子仍同分时抽签。" % (count or "待定")
        return "本阶段产生下一阶段参赛者；同分排名用于确定各组晋级顺序。"
    kind = cfg.get("stage_type")
    if kind == RR:
        if len(app.stage_configs) == 1:
            method = cfg.get("round_robin_final")
            if method == "出线后再比赛":
                return "此选项会增加阶段2；本阶段改为设置每组出线名额，后续比赛及最终名次在阶段2配置。"
            if method != "直接比较各组成绩":
                return "请选择直接比较各组成绩，或出线后再比赛；后者会增加第二阶段。"
            if (stage_context(app, index)["groups"] or 0) > 1:
                rule = cfg.get("cross_group_ranking") or "待选择"
                return f"不增加比赛；将全部参赛方按跨组规则统一排序：{rule}。第 1 名为冠军、第 2 名为亚军、第 3 名为季军；组内排名规则仍用于各组排序。"
        return "使用一个循环组的总排名：第 1 名为冠军、第 2 名为亚军、第 3 名为季军；仅 2 名参赛方时不设季军。"
    if kind == "双败淘汰赛 Double Elimination":
        return "总决赛（含重置决赛）的胜者为冠军、负者为亚军，败者组决赛负者为季军；仅 2 名参赛方时不设季军。"
    if kind == PLACEMENT:
        source = cfg.get("placement_source")
        if source not in placement_sources(app, index):
            return "请先明确前阶段及排位赛参赛来源；循环赛可取各组出线者，单败后可为半决赛或四分之一决赛负者补排名。双败及排位赛后暂不支持继续附加排位。"
        if source == PLACEMENT_BRONZE:
            return "上一单败阶段的冠亚军保留；两名半决赛负者再打一场，决定第3、4名。前阶段至少需要4名实际参赛方。"
        if source == PLACEMENT_FIFTH:
            detail = ("1对4、2对3先比赛，胜者争第5、6名，负者争第7、8名。" if cfg.get("placement_format") == "四人交叉排位（1对4、2对3）"
                      else "1对2决定第5、6名，3对4决定第7、8名。")
            return "上一单败阶段的冠亚军保留，半决赛负者并列季军；四名四分之一决赛负者抽签确定种子，" + detail + "前阶段至少需要8名实际参赛方。"
        ctx = stage_context(app, index)
        if placement_needs_seeding(app, index):
            prefix = "多组出线者先统一确定种子顺序（%s）。" % (cfg.get("placement_seeding") or "待选择")
        else:
            prefix = "按上一循环组的排名确定种子顺序。" if ctx["previous"] and ctx["previous"]["groups"] == 1 else "仅2名出线者直接对赛，无需种子排序。"
        if cfg.get("placement_format") == "四人交叉排位（1对4、2对3）":
            return prefix + "4 名参赛方进行 1 对 4、2 对 3 的半决赛；胜者争冠亚军，负者争季军。"
        return prefix + "相邻配对：1 对 2 决定冠亚军，3 对 4 决定第三、四名，5 对 6 决定第五、六名，以此类推；奇数最后一名保留对应名次。"
    count = medal_entries(app, index)
    prefix = "淘汰决赛胜者为冠军、负者为亚军；"
    if count is not None and count < 4:
        return prefix + ("只有 2 名参赛方，不设季军。" if count < 3 else "只有 3 名参赛方，半决赛唯一负者为季军，无需季军赛。")
    return prefix + "选择增设季军赛，或由两名半决赛负者并列季军。"
