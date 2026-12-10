"""执行合同 v4 的关联校验；不依赖界面控件，不读写比赛数据库。"""
from collections import deque
from functools import lru_cache

from . import dependencies as D
from . import options as O

RULES_VERSION = 1
DERIVED_STAGE_CODES = {"guess_unit", "team_result_basis", "ranking_tie_fallback", "switch_scope", "group_assignment"}


def project_slots(kind):
    if "混合" in kind:
        return ["男", "女"]
    gender = "男" if "男子" in kind else "女" if "女子" in kind else None
    return [gender] * (2 if "双打" in kind else 1)


def lineup_possible(members, kinds, limit):
    return _lineup_possible(tuple(str(member.get("gender") or "") for member in members), tuple(kinds), limit)


@lru_cache(maxsize=256)
def _lineup_possible(genders, kinds, limit):
    """最大流同时约束出场总次数、项目性别和同一双打不得重复使用同一个人。"""
    graph = {}
    def edge(a, b, cap):
        graph.setdefault(a, {})[b] = cap
        graph.setdefault(b, {}).setdefault(a, 0)
    total = sum(len(project_slots(kind)) for kind in kinds)
    for p, actual_gender in enumerate(genders):
        person = ("person", p)
        edge("source", person, limit or len(kinds))
        for g, kind in enumerate(kinds):
            person_game = ("person_game", p, g)
            edge(person, person_game, 1)
            for s, gender in enumerate(project_slots(kind)):
                if gender is None or actual_gender == gender:
                    edge(person_game, ("slot", g, s), 1)
    for g, kind in enumerate(kinds):
        for s in range(len(project_slots(kind))):
            edge(("slot", g, s), "sink", 1)
    flow = 0
    while flow < total:
        previous = {"source": None}
        queue = deque(["source"])
        while queue and "sink" not in previous:
            node = queue.popleft()
            for nxt, capacity in graph.get(node, {}).items():
                if capacity > 0 and nxt not in previous:
                    previous[nxt] = node
                    queue.append(nxt)
        if "sink" not in previous:
            return False
        node = "sink"
        while previous[node] is not None:
            parent = previous[node]
            graph[parent][node] -= 1
            graph[node][parent] += 1
            node = parent
        flow += 1
    return True


def issues(app):
    result = []
    team = "团体" in app._event_mode_value()
    data = getattr(app, "roster_data", None)
    units = data.get("units", []) if isinstance(data, dict) else []
    if isinstance(data, dict) and (not isinstance(units, list) or any(
            not isinstance(unit, dict) or not isinstance(unit.get("name"), str) or not unit["name"].strip()
            or (data.get("mode") == "team" and (not isinstance(unit.get("all_members"), list)
                or not unit["all_members"] or any(not isinstance(member, dict) for member in unit["all_members"])))
            for unit in units)):
        return [("type", "参赛名单的选手、队伍或队员结构无效，请重新导入完整名单。", None, None, ("roster",))]
    def fail(index, section, message, *fields):
        result.append(("stage", "阶段 %d：%s" % (index + 1, message), index, section, fields))
    for i, cfg in enumerate(app.stage_configs):
        context = D.stage_context(app, i)
        available = context["available"]
        chase = "追分制" in cfg.get("scoring_scheme", "")
        games = cfg.get("games")
        kinds = [g["type"] for g in games if isinstance(g, dict) and g.get("type") in O.GAME_TYPES] if isinstance(games, list) else []
        if i and available is None:
            fail(i, "topology", "参赛来源尚不能确定，请先完成上一阶段的出线设置。", "stage_type")
        elif available is not None and available < 2:
            fail(i, "topology", "本阶段至少需要2名选手或2支队伍；请调整上一阶段出线名额。", "stage_type")
        if cfg.get("stage_type") == D.RR and context["min_size"] == 1:
            fail(i, "topology", "循环赛每组至少需要2名实际参赛方，不能以单人组的空赛程产生比赛成绩。", "grouping_method", "group_count" if cfg.get("grouping_method") == "指定组数" else "players_per_group")
        if not team and any("双打" in kind for kind in kinds):
            fail(i, "games", "个人参赛单位未定义搭档，个人赛仅支持单打；双打请使用有完整成员的团体赛。", "games")
        if not team and "独立" in cfg.get("scoring_scheme", "") and len(kinds) > 1:
            fail(i, "games", "个人独立计分每阶段只设置一项单打，多小局使用BO局制；多个独立项目应分别建赛。", "games")
        if not team and isinstance(data, dict) and data.get("mode") == "solo" and kinds and available:
            requirements = {gender for kind in kinds for gender in project_slots(kind) if gender}
            eligible = sum(not requirements or requirements == {str(unit.get("gender") or "")} for unit in units)
            needed = len(units) if i == 0 else available
            if eligible < needed:
                fail(i, "games", "个人名单中满足本阶段项目性别要求的选手仅%d名，无法组成所需的%d名参赛方；请核对项目或名单性别。" % (eligible, needed), "games")
        if D.knockout_flow_needed(app, i):
            qualifiers = D.positive(cfg.get("knockout_qualifiers"))
            if qualifiers and not D.is_power_of_two(qualifiers):
                fail(i, "outcome", "淘汰阶段晋级数量须为至少2的2的幂，避免截断同轮并列名次。", "knockout_qualifiers")
            if qualifiers and available and qualifiers > available:
                fail(i, "outcome", "淘汰阶段晋级数量不能超过本阶段实际参赛数量（最多%d）。" % available, "knockout_qualifiers")
            if cfg.get("knockout_finish") == D.KO_STOP and qualifiers and available and qualifiers >= available:
                fail(i, "outcome", "剩余人数即结束的目标必须小于本阶段参赛数量，否则本阶段无需进行比赛。", "knockout_qualifiers")
        if cfg.get("stage_type") == D.RR and str(cfg.get("ranking_method", "")).startswith("国际"):
            try:
                win, loss = (int(cfg[c]) for c in ("points_win", "points_loss"))
                forfeit_applies = str(app.opt_value("walkover") or "").startswith("裁判") or str(app.opt_value("retirement") or "").startswith("保留")
                forfeit = int(cfg["points_forfeit"]) if forfeit_applies else 0
                if not 0 <= forfeit <= loss < win:
                    fail(i, "outcome", "排名积分须满足：获胜积分＞正常失利积分≥弃权判负积分≥0。", "points_win", "points_loss", "points_forfeit")
                if D.draws_allowed(app, i) and not loss <= int(cfg["points_draw"]) < win:
                    fail(i, "outcome", "平局积分须不低于正常失利积分，且低于获胜积分。", "points_draw")
            except (KeyError, ValueError, TypeError):
                pass
        if team and D.number_valid("team_player_rules.max_appearances", cfg.get("team_player_rules.max_appearances")):
            reserve = cfg.get("team_tiebreak_event") if not chase and D.team_tie_possible(cfg) and cfg.get("team_tie_policy") in ("加赛指定项目", "净胜小局→净胜分→加赛指定项目") else None
            required = kinds + ([reserve] if reserve in O.GAME_TYPES else [])
            if isinstance(data, dict) and data.get("mode") == "team":
                failures = []
                for unit in units:
                    members = unit.get("all_members", [])
                    if members and all(isinstance(member, dict) for member in members):
                        if not lineup_possible(members, required, int(cfg["team_player_rules.max_appearances"])):
                            failures.append(unit.get("name", "某队"))
                if i == 0 or available == len(units):
                    for name in failures:
                        fail(i, "games", "%s的名单无法在性别、双打人数及出场次数上限内完成全部项目（含可能的加赛）。" % name, "games", "team_player_rules.max_appearances")
                elif available and len(units) - len(failures) < available:
                    fail(i, "games", "本阶段需要%d队，但原始名单中能完成本阶段阵容的队伍仅%d队；实际晋级阵容仍须在运行端核验。" % (available, len(units) - len(failures)), "games", "team_player_rules.max_appearances")
    return result
