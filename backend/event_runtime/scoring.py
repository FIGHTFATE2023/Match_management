"""计分规则纯函数；对阵/项目/小局层级明确，数据库命令由service调度。"""
from .config import bo_count, is_chase, target_points


def set_display(score_set, points):
    """重放有效得分，保留承接分；撤销的得分不进入公开逐分记录。"""
    a, b = score_set["start_a"], score_set["start_b"]
    rallies = []
    for point in points:
        if point["side"] == "a":
            a += 1
        else:
            b += 1
        rallies.append({"side": point["side"], "score_a": a, "score_b": b})
    return {"gain_a": score_set["score_a"] - score_set["start_a"],
            "gain_b": score_set["score_b"] - score_set["start_b"], "rallies": rallies}


def serve_hint(score_set, points):
    """旧版发球/换边提示：最近两分同方即换发球区，否则只提示发球方。

    发球方取最近一分的得分方（尚无得分时默认 a），发球区按该方当前
    累计分的奇偶判断：偶数右区、奇数左区。只交换显示，不改变记分归属。
    """
    if not points:
        server, streak, last = "a", False, None
    else:
        server = points[-1]["side"]
        streak = len(points) >= 2 and points[-2]["side"] == server
        last = server
    own = score_set["score_" + server]
    return {"server": server, "streak": streak, "last": last,
            "side": "右" if own % 2 == 0 else "左"}


def longest_streak(points, side):
    """单局内某一方连续得分的最长段；逐分流水已按 sequence 排序。"""
    best = current = 0
    for point in points:
        if point["side"] == side:
            current += 1
            best = max(best, current)
        else:
            current = 0
    return best


def project_display(project, rules):
    sets = project["sets"]
    current = next((item for item in reversed(sets) if item["state"] == "running"), sets[-1] if sets else None)
    wins = {"a": 0, "b": 0}
    for item in sets:
        if item["state"] == "finished":
            side = winning_side(item["score_a"], item["score_b"])
            if side:
                wins[side] += 1
    state = project["state"]
    labels = {"running": "正在进行中", "finished": "已结束", "reserved": "加赛预留", "not_required": "无需进行", "void": "已作废"}
    chase = is_chase(rules)
    return {"chase": chase, "current": current, "wins_a": wins["a"], "wins_b": wins["b"],
            "best_of": bo_count(rules), "target": project["sequence"] * rules["base_step"] if chase else target_points(rules),
            "state_label": labels.get(state, ""), "state_class": "is-live" if state == "running" else "is-done",
            "winner": project.get("winner") if state == "finished" else None}


def can_finish(a, b, rules, sequence=1):
    if is_chase(rules):
        return max(a, b) >= sequence * rules["base_step"] and a != b
    target = target_points(rules)
    if max(a, b) < target or a == b:
        return False
    policy = rules["deuce_and_cap"]
    if policy == "无平分追分·金球制":
        return True
    return abs(a - b) >= 2 or (policy == "净胜2分，最高N分封顶" and max(a, b) >= rules["deuce_and_cap_n"])


def winning_side(a, b):
    return "a" if a > b else "b" if b > a else None


def switch_due(score_set, project, rules):
    scope = rules.get("switch_scope")
    if scope == "仅决胜小局" and score_set["number"] != bo_count(rules):
        return False
    threshold = rules["switch_offset"]
    if is_chase(rules):
        threshold += (project["sequence"] - 1) * rules["base_step"]
    return not score_set["switched"] and max(score_set["score_a"], score_set["score_b"]) >= threshold


def project_winner(sets, rules):
    wins = {"a": 0, "b": 0}
    for row in sets:
        if row["state"] == "finished":
            side = winning_side(row["score_a"], row["score_b"])
            if side:
                wins[side] += 1
    needed = bo_count(rules) // 2 + 1
    return next((side for side, count in wins.items() if count >= needed), None)


def match_statistics(projects, sets, rules):
    stat = {"wins_a": 0, "wins_b": 0, "sets_a": 0, "sets_b": 0, "points_a": 0, "points_b": 0}
    by_project = {p["id"]: p for p in projects}
    for project in projects:
        if project["state"] == "finished" and project.get("winner") in ("a", "b"):
            stat["wins_" + project["winner"]] += project["weight"]
    for row in sets:
        if row["state"] != "finished" or row["project_id"] not in by_project:
            continue
        a, b = row["score_a"] - row["start_a"], row["score_b"] - row["start_b"]
        stat["points_a"] += a
        stat["points_b"] += b
        side = winning_side(a, b)
        if side:
            stat["sets_" + side] += 1
    return stat


def match_decision(projects, sets, rules, team):
    regular = [p for p in projects if p["weight"] > 0]
    stat = match_statistics(projects, sets, rules)
    if is_chase(rules):
        if not all(p["state"] == "finished" for p in regular):
            return "pending", None, stat
        latest = max(sets, key=lambda s: by_sequence(s, projects))
        return "finished", winning_side(latest["score_a"], latest["score_b"]), stat
    if not team:
        return ("finished", regular[0]["winner"], stat) if regular[0]["state"] == "finished" else ("pending", None, stat)
    unfinished = [p for p in regular if p["state"] != "finished"]
    remaining = sum(p["weight"] for p in unfinished)
    if rules["team_match_termination"].startswith("见胜") and abs(stat["wins_a"] - stat["wins_b"]) > remaining:
        return "finished", winning_side(stat["wins_a"], stat["wins_b"]), stat
    if unfinished:
        return "pending", None, stat
    side = winning_side(stat["wins_a"], stat["wins_b"])
    if side:
        return "finished", side, stat
    policy = rules.get("team_tie_policy", "")
    if policy.startswith("允许"):
        return "finished", None, stat
    if policy.startswith("净胜"):
        side = winning_side(stat["sets_a"], stat["sets_b"]) or winning_side(stat["points_a"], stat["points_b"])
        if side:
            return "finished", side, stat
    extra = [p for p in projects if p["weight"] == 0]
    if extra and extra[0]["state"] == "finished":
        return "finished", extra[0]["winner"], stat
    return "tiebreak", None, stat


def by_sequence(score_set, projects):
    return next(p["sequence"] for p in projects if p["id"] == score_set["project_id"]), score_set["number"]


def forfeit_statistics(rules, policy):
    if policy.startswith("仅记"):
        return {"sets_a": 0, "sets_b": 0, "points_a": 0, "points_b": 0, "wins_a": 0, "wins_b": 0}
    n = len(rules["games"])
    if is_chase(rules):
        return {"sets_a": n, "sets_b": 0, "points_a": n * rules["base_step"], "points_b": 0, "wins_a": 0, "wins_b": 0}
    sets = n * (bo_count(rules) // 2 + 1)
    return {"sets_a": sets, "sets_b": 0, "points_a": sets * target_points(rules), "points_b": 0,
            "wins_a": n - 1 + rules.get("last_weight", 1), "wins_b": 0}
