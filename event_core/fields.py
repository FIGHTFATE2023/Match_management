"""页面和运行端共用的字段、枚举、适用条件，不依赖Tk。"""
from . import options as O, dependencies as D, roster as _roster

# 页面固定，不再按阶段数生成 stage:N 页
PAGE_KEYS = ("type", "stage", "operations", "confirm")
STAGE_PREFIX = "stage:"          # 仅兼容旧配置读取，不再用于生成页面

STAGE_TITLES = {
    "type": "赛事类型",
    "stage": "赛制阶段",
    "operations": "运行与异常",
    "confirm": "配置总览",
}
STAGE_SUBTITLES = {
    "type": "手动选择赛事性质，或导入名单自动识别赛事性质与参赛规模",
    "stage": "各阶段独立设置；分区可以折叠，可先填写已确定的内容",
    "operations": "比赛结束判定方式，以及弃权/迟到与中途退赛的成绩处理",
    "confirm": "进入本页自动校验；修正红色感叹号提示的问题，校验通过后导出",
}

# 全局选项（不随阶段变化）
TYPE_CODES = ("tournament_mode", "referee_source", "guess_enabled")
OPERATION_CODES = ("match_end_decider", "end_confirm_count", "walkover", "retirement") + O.NEW_GLOBAL_CODES
GLOBAL_CODES = TYPE_CODES + OPERATION_CODES

# 基础记分数值（v9 起每个阶段各自一份，不再全局共用）
BASIC_CODES = tuple(it["code"] for it in O.BASIC_SCORING_ITEMS)

# 阶段内选项（每个阶段各自一份）
STAGE_CODES = (
    "stage_type",
    "grouping_method", "group_count", "players_per_group", "advancement_count",
    "draw_size", "third_place_match", "grand_final_reset",
    "avoidance_rules.knockout",
    "ranking_method", "round_robin_final", "cross_group_ranking", "placement_source", "placement_format", "placement_seeding", "guess_rule",
    "scoring_scheme", "best_of_sets", "points_per_set", "custom_points",
    "deuce_and_cap", "deuce_and_cap_n",
) + BASIC_CODES + O.NEW_STAGE_CODES

LINEUP_CODES = ("team_player_rules.max_appearances", "lineup_lock", "team_player_rules.order_change_by")
POINT_CODES = ("points_win", "points_draw", "points_loss", "points_forfeit")

# 阶段拓扑严格互斥：按阶段类型的"完整取值"映射，不用子串包含
TOPOLOGY_BY_TYPE = {
    "单循环赛 Round Robin": (
        "grouping_method", "group_count", "players_per_group", "advancement_count"),
    "单败淘汰赛 Single Elimination": (
        "draw_size", "third_place_match", "avoidance_rules.knockout"),
    "双败淘汰赛 Double Elimination": ("draw_size", "grand_final_reset"),
    "附加排位赛 Placement Matches": ("placement_source", "placement_format", "placement_seeding"),
}

# 阶段内区块顺序（用于渐进披露）
STAGE_SECTIONS = (
    ("stage_type", "① 阶段类型"),
    ("topology", "② 分组与签表"),
    ("outcome", "③ 晋级与最终名次"),
    ("games", "④ 对局编排（类型 / 顺序）"),
    ("scoring", "⑤ 本阶段计分规则"),
)

STAGE_ITEMS = {
    "type": list(TYPE_CODES),
    "stage": list(STAGE_CODES),
    "operations": list(OPERATION_CODES),
    "confirm": [],
}

BY_CODE = {it["code"]: it for it in O.ITEMS}
BY_CODE.update({it["code"]: it for it in O.BASIC_SCORING_ITEMS})


def item_choices(app, index, code):
    values = O.choices(BY_CODE[code])
    if code == "stage_type" and index == 0:
        return [value for value in values if value != "附加排位赛 Placement Matches"]
    if code == "grouping_method":
        return ["指定组数", D.grouping_method("指定每组人数（自动计算组数）", app._event_mode_value())]
    if code == "group_assignment":
        return values[:3]
    if code == "placement_source":
        return D.placement_sources(app, index)
    if code == "placement_format" and stage_cfg(app, index).get("placement_source") == D.PLACEMENT_BRONZE:
        return values[:1]
    if code == "placement_seeding" and stage_cfg(app, index).get("placement_source") == D.PLACEMENT_FIFTH:
        return values[-1:]
    if code == "team_tie_policy" and stage_cfg(app, index).get("stage_type") != D.RR:
        return values[1:]
    if code == "draw_method" and not D.crossing_available(app, index):
        return [value for value in values if not value.startswith("两组交叉")]
    if code == "switch_scope":
        return values[:2]
    if code == "avoidance_rules.knockout":
        previous = D.stage_context(app, index)["previous"]
        if previous and (previous["advancement_count"] or 0) > 2:
            return values[:1] + ["不回避"]
        return values
    return values


def roster_brief(data):
    return _roster.brief(data)


def is_group(app) -> bool:
    return "团体" in str(app.opt_value("tournament_mode"))


def stage_count(app) -> int:
    try:
        return max(1, min(16, int(str(app.stage_count.get()).strip())))
    except (ValueError, TypeError, AttributeError):
        return 1


def stages_for(app) -> list[str]:
    """页面序列固定为 4 页，与阶段数量无关。"""
    return list(PAGE_KEYS)


def stage_index(key: str) -> int:
    """兼容旧接口：新页面不含阶段编号，统一返回 -1。"""
    if isinstance(key, str) and key.startswith(STAGE_PREFIX):
        try:
            return int(key.split(":", 1)[1]) - 1
        except ValueError:
            return -1
    return -1


def base_key(key: str) -> str:
    return key[6:] if key.startswith(STAGE_PREFIX) else key


def title_of(app, key: str) -> str:
    idx = stage_index(key)
    if idx >= 0:
        return "阶段 %d/%d" % (idx + 1, stage_count(app))
    return STAGE_TITLES.get(key, str(key))


def subtitle_of(key: str) -> str:
    return STAGE_SUBTITLES.get(base_key(key), "")


# ---------- 阶段配置读取与渐进披露判定 ----------
def stage_cfg(app, i: int) -> dict:
    if 0 <= i < len(app.stage_configs):
        return app.stage_configs[i]
    return {}


def stage_has_type(app, i: int) -> bool:
    return bool(str(stage_cfg(app, i).get("stage_type", "")).strip())


def stage_has_games(app, i: int) -> bool:
    return bool(stage_cfg(app, i).get("games"))


def stage_complete(app, i: int) -> bool:
    """一个阶段是否"完成到可开启下一阶段"：已选类型且已排对局。"""
    return stage_has_type(app, i) and stage_has_games(app, i)


def stage_block_open(app, i: int) -> bool:
    return True


def section_open(app, i: int, section: str) -> bool:
    """阶段内某区块是否展开。"""
    return section == "stage_type" or stage_has_type(app, i)


def topology_codes(app, i: int) -> tuple[str, ...]:
    st = str(stage_cfg(app, i).get("stage_type", ""))
    codes = list(TOPOLOGY_BY_TYPE.get(st, ()))
    return tuple(codes)


def item_visible(app, code: str) -> bool:
    """全局页的显隐（阶段内不调用本函数）。"""
    if code == "retirement":
        return bool(str(app.opt_value("walkover")).strip())
    if code == "retirement_scope":
        return bool(app.opt_value("retirement"))
    if code == "forfeit_stats":
        return str(app.opt_value("walkover") or "").startswith("裁判") or str(app.opt_value("retirement") or "").startswith("保留")
    if code == "guess_exception_policy":
        return app.opt_value("guess_enabled") == "开设比赛竞猜"
    return True


def stage_item_visible(app, i: int, code: str) -> bool:
    """阶段内选项显隐：严格按阶段类型映射，并按阶段序号调整。"""
    cfg = stage_cfg(app, i)
    chase = "追分制" in str(cfg.get("scoring_scheme", ""))
    rr = cfg.get("stage_type") == "单循环赛 Round Robin"
    final = D.is_final(app, i)
    guess = app.opt_value("guess_enabled") == "开设比赛竞猜"
    team = is_group(app)
    if code in LINEUP_CODES:
        return team and (code != "team_player_rules.order_change_by" or cfg.get("lineup_lock") in ("整场对阵开赛后锁定", "对应项目开赛后锁定"))
    if code == "team_match_termination":
        return team and bool(cfg.get("scoring_scheme")) and not chase
    if code in ("team_tie_policy", "team_tiebreak_event"):
        return team and not chase and D.team_tie_possible(cfg) and (code == "team_tie_policy" or cfg.get("team_tie_policy") in ("加赛指定项目", "净胜小局→净胜分→加赛指定项目"))
    if code in ("knockout_finish", "knockout_qualifiers"):
        return D.knockout_flow_needed(app, i)
    if code == "group_assignment":
        return rr and (D.stage_context(app, i)["groups"] or 0) > 1
    if code == "draw_method":
        return cfg.get("stage_type") in (D.SE, D.DE)
    if code in POINT_CODES:
        return (rr and str(cfg.get("ranking_method", "")).startswith("国际")
                and (code != "points_draw" or D.draws_allowed(app, i))
                and (code != "points_forfeit" or item_visible(app, "forfeit_stats")))
    if code == "best_of_sets":
        return bool(cfg.get("scoring_scheme")) and not chase
    if code == "switch_scope":
        return not chase and cfg.get("best_of_sets") in O.choices(BY_CODE["best_of_sets"])[1:]
    if code == "last_weight":
        return team and bool(cfg.get("scoring_scheme")) and not chase
    if code == "grand_final_reset" and D.knockout_flow_needed(app, i) and cfg.get("knockout_finish") == D.KO_STOP:
        return False
    if code in ("base_step", "points_per_set", "custom_points", "deuce_and_cap", "deuce_and_cap_n", "last_weight", "switch_offset", "guess_step", "guess_rule") and not cfg.get("scoring_scheme"):
        return False
    if code == "guess_rule":
        return guess and not chase
    if code == "guess_step":
        return guess and (chase or cfg.get("guess_rule") != "按本局胜负判定")
    if code in ("placement_source", "placement_format", "placement_seeding"):
        return cfg.get("stage_type") == D.PLACEMENT and (code != "placement_seeding" or D.placement_needs_seeding(app, i))
    if code == "advancement_count":
        return rr and not final
    if code == "round_robin_final":
        return rr and len(app.stage_configs) == 1
    if code == "cross_group_ranking":
        return rr and len(app.stage_configs) == 1 and cfg.get("round_robin_final") == "直接比较各组成绩" and (D.stage_context(app, i)["groups"] or 0) > 1
    if code == "third_place_match":
        eligible = cfg.get("stage_type") == "单败淘汰赛 Single Elimination"
        entries = D.medal_entries(app, i) if eligible else None
        return final and eligible and (entries is None or entries >= 4)
    if code == "ranking_method":
        return rr
    if code == "base_step":
        return chase
    if code in ("points_per_set", "deuce_and_cap", "last_weight"):
        return not chase
    if code == "custom_points":
        return not chase and str(cfg.get("points_per_set", "")).startswith("自定义")
    if code == "group_count":
        return rr and "指定组数" in str(cfg.get("grouping_method", ""))
    if code == "players_per_group":
        return rr and str(cfg.get("grouping_method", "")).startswith("指定每组")
    if code == "deuce_and_cap_n":
        return not chase and "最高N分封顶" in str(cfg.get("deuce_and_cap", ""))
    if code == "avoidance_rules.knockout":
        return code in topology_codes(app, i) and D.avoidance_needed(app, i)
    if code in TOPOLOGY_BY_TYPE["单循环赛 Round Robin"]:
        return code in topology_codes(app, i)
    if code in ("draw_size", "third_place_match", "grand_final_reset",
                "avoidance_rules.knockout"):
        return code in topology_codes(app, i)
    return True
