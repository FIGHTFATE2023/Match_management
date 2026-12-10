"""排名、同分集合、跨组和淘汰名次的纯计算；不以姓名隐式打破同分。"""
from collections import defaultdict
from fractions import Fraction

from .store import decode


def statistics(entries, matches, rules):
    table = {entry: {"entry": entry, "played": 0, "wins": 0, "draws": 0, "losses": 0,
                     "points": 0, "sets_for": 0, "sets_against": 0, "scored": 0, "conceded": 0} for entry in entries}
    for match in matches:
        if match["state"] != "finished" or match["entry_a"] not in table or match["entry_b"] not in table:
            continue
        # 视图层会把 statistics_json 解析到 stats；两处都兼容，避免净胜分被算成 0。
        stat = match.get("stats") or decode(match.get("statistics_json"), {})
        for side, other in (("a", "b"), ("b", "a")):
            entry = match["entry_" + side]
            row = table[entry]
            row["played"] += 1
            if match["winner"] == entry:
                row["wins"] += 1
                row["points"] += rules.get("points_win", 0)
            elif match["winner"] is None:
                row["draws"] += 1
                row["points"] += rules.get("points_draw", 0)
            else:
                row["losses"] += 1
                row["points"] += rules.get("points_forfeit", rules.get("points_loss", 0)) if match.get("result_kind") != "played" else rules.get("points_loss", 0)
            row["sets_for"] += stat.get("sets_" + side, 0)
            row["sets_against"] += stat.get("sets_" + other, 0)
            row["scored"] += stat.get("points_" + side, 0)
            row["conceded"] += stat.get("points_" + other, 0)
    for row in table.values():
        row["net_sets"] = row["sets_for"] - row["sets_against"]
        row["net_points"] = row["scored"] - row["conceded"]
    return table


def ranked(entries, matches, rules, lottery=None):
    table = statistics(entries, matches, rules)
    if rules.get("ranking_method", "").startswith("国际"):
        cohorts = defaultdict(list)
        for entry in entries:
            cohorts[table[entry]["points"]].append(entry)
        keys = {}
        for points, group in cohorts.items():
            internal = statistics(group, matches, rules)
            for entry in group:
                row = internal[entry]
                keys[entry] = (points, row["wins"], row["net_sets"], row["net_points"])
    else:
        keys = {entry: (row["wins"], row["net_sets"], row["net_points"]) for entry, row in table.items()}
    return sort_with_lottery(table, keys, lottery)


def sort_with_lottery(table, keys, lottery=None):
    positions = {entry: i for i, entry in enumerate(lottery or [])}
    cohorts = defaultdict(list)
    for entry, key in keys.items():
        cohorts[key].append(entry)
    ordered, ties = [], []
    for key in sorted(cohorts, reverse=True):
        group = cohorts[key]
        if len(group) > 1:
            if all(entry in positions for entry in group):
                group.sort(key=lambda entry: positions[entry])
            else:
                ties.append(group)
        ordered.extend(group)
    rows = [{**table[entry], "rank": i + 1} for i, entry in enumerate(ordered)]
    # 未抽签集合展示并列名次，不能把数据库读取顺序当作有效竞技顺序。
    for group in ties:
        rank = min(row["rank"] for row in rows if row["entry"] in group)
        for row in rows:
            if row["entry"] in group:
                row["rank"] = rank
    return rows, ties


def live_standings(groups, matches, rules, lottery=None):
    """实时分组积分榜：已完赛场次即计入，各组单独排名，不要求阶段全部结束。"""
    board = []
    for name, members in groups.items():
        group_matches = [match for match in matches if match["bracket"] == name]
        rows, _ = ranked(members, group_matches, rules, lottery)
        for row in rows:
            row["group"] = name
        board.append({"label": name + "组", "rows": rows})
    return board


def cross_rank(group_rows, rule, lottery=None, by_group_rank=False):
    table = {row["entry"]: row for row in group_rows}
    keys = {}
    for entry, row in table.items():
        rate = Fraction(row["wins"], row["played"]) if row["played"] else Fraction(0)
        denominator = row["scored"] + row["conceded"]
        net_rate = Fraction(row["net_points"], denominator) if denominator else Fraction(0)
        values = (row["wins"], row["net_points"]) if rule.startswith("总胜场") else (rate, net_rate)
        keys[entry] = (-row["group_rank"], *values) if by_group_rank else values
    return sort_with_lottery(table, keys, lottery)


def knockout_results(entries, matches, double=False):
    finished = [m for m in matches if m["state"] == "finished"]
    finals = [m for m in matches if m["state"] in ("finished", "bye") and m["winner"] and m["purpose"] in ("final", "reset")]
    finals.sort(key=lambda m: m["round_no"])
    rows, placed = [], set()
    def place(entry, rank):
        if entry and entry not in placed:
            placed.add(entry)
            rows.append({"entry": entry, "rank": rank})
    if not finals:
        return []
    final = finals[-1]
    place(final["winner"], 1)
    place(final["loser"], 2)
    if double:
        lb = [m for m in finished if m["bracket"] == "L"]
        cohorts = defaultdict(list)
        for m in lb:
            if m["loser"]:
                cohorts[m["round_no"]].append(m["loser"])
        for round_no in sorted(cohorts, reverse=True):
            rank = len(placed) + 1
            for entry in cohorts[round_no]:
                place(entry, rank)
    else:
        bronze = next((m for m in finished if m["purpose"] == "bronze"), None)
        if bronze:
            place(bronze["winner"], 3)
            place(bronze["loser"], 4)
        cohorts = defaultdict(list)
        for m in finished:
            if m["bracket"] == "W" and m["loser"]:
                cohorts[m["round_no"]].append(m["loser"])
        for round_no in sorted(cohorts, reverse=True):
            remaining = [e for e in cohorts[round_no] if e not in placed]
            rank = len(placed) + 1
            for entry in remaining:
                place(entry, rank)
    return sorted(rows, key=lambda row: row["rank"])


def placement_label(rank, knockout=False):
    """淘汰赛最终名次用阶段称谓，循环赛仍保留数字名次。"""
    if not knockout:
        return ""
    try:
        rank = int(rank)
    except (TypeError, ValueError):
        return ""
    if rank < 1:
        return ""
    if rank <= 3:
        return {1: "冠军", 2: "亚军", 3: "季军"}[rank]
    for boundary, name in ((4, "四强"), (8, "八强"), (16, "十六强"), (32, "三十二强")):
        if rank <= boundary:
            return name
    return "第%d名" % rank


def round_losers(matches, remaining):
    wb = [m for m in matches if m["bracket"] == "W"]
    if not wb:
        return []
    final_round = max(m["round_no"] for m in wb)
    wanted = final_round - (1 if remaining == 4 else 2)
    return [m["loser"] for m in wb if m["round_no"] == wanted and m["state"] == "finished" and m["loser"]]
