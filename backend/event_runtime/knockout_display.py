"""淘汰赛的只读展示投影；名次来自正式阶段结果，路径来自已保存的对阵依赖。"""
from collections import Counter, defaultdict

from . import planning, scoring
from .config import is_chase
from .visibility import RESOLVED


PURPOSE_LABELS = {"final": "决赛", "w_final": "胜者组决赛", "l_final": "败者组决赛",
                  "bronze": "季军赛", "reset": "重置赛"}
LANE_LABELS = {"W": "胜者组", "L": "败者组", "F": "总决赛", "P": "名次赛"}


def build(stage, names, team=False):
    kind = stage["rules"]["stage_type"]
    if kind not in (planning.SE, planning.DE):
        return None
    matches = stage["matches"]
    by_id = {match["id"]: match for match in matches}
    groups = defaultdict(lambda: defaultdict(list))
    max_w_round = max((m["round_no"] for m in matches if m["bracket"] == "W"), default=0)

    def known_entry(match, side):
        """展示已确定的单边签位；对阵仍等待双方确定后才可开赛。"""
        entry = match['entry_' + side]
        if entry:
            return entry
        source = match['source_' + side]
        if 'entry' in source:
            return source['entry']
        outcome = 'winner' if 'winner' in source else 'loser'
        previous = by_id.get(source.get(outcome))
        return previous.get(outcome) if previous and previous['state'] in RESOLVED else None

    known_sides = {match['id']: (known_entry(match,'a'), known_entry(match,'b')) for match in matches}

    def round_label(match):
        label = PURPOSE_LABELS.get(match["purpose"])
        if label:
            return "总决赛" if kind == planning.DE and match["purpose"] == "final" else label
        if match["bracket"] == "W" and match["round_no"] == max_w_round - 1:
            return "半决赛"
        return "第%d轮" % match["round_no"]

    for match in sorted(matches, key=lambda m: (m["round_no"], m["slot_no"])):
        sides = []
        for index, side in enumerate(("a", "b")):
            entry = known_sides[match['id']][index]
            source = match["source_" + side]
            source_id = source.get("winner") or source.get("loser")
            previous = by_id.get(source_id)
            source_label = ""
            if previous:
                prefix = LANE_LABELS.get(previous["bracket"], "") + " · " if previous["bracket"] != match["bracket"] else ""
                source_label = "%s%s 第%d场%s" % (prefix, round_label(previous), previous["slot_no"], "胜方" if "winner" in source else "负方")
            sides.append({"entry": entry, "name": names.get(entry, "") or ("轮空" if "entry" in source and not source["entry"] else "待定"),
                          "source_id": source_id, "source_label": source_label, "outcome": "loser" if "loser" in source else "winner",
                          "show_source": bool(source_label and (not entry or previous["bracket"] != match["bracket"])),
                          "winner": bool(entry and entry == match["winner"])})
        label = {"waiting": "待定", "ready": "待开始", "running": "进行中", "finished": "已结束",
                 "bye": "轮空晋级", "void": "已作废", "not_required": "无需进行"}.get(match["state"], match["state"])
        if match["purpose"] == "reset" and match["state"] == "not_required":
            label = "无需重置"
        adjudicated = match["state"] == "finished" and match["result_kind"] != "played"
        if adjudicated:
            label = "退赛判负" if match["result_kind"] == "withdrawn" else "弃权判负"
        sets = [s for project in match["projects"] for s in project["sets"]]
        stats = scoring.match_statistics(match["projects"], sets, stage["rules"])
        # 循环赛积分、项目比分、小局比分和累计得分各自保留其原有含义。
        score_label = "累计比分" if is_chase(stage["rules"]) else "项目比分" if team else "小局比分"
        score_key = "points" if is_chase(stage["rules"]) else "wins" if team else "sets"
        if is_chase(stage["rules"]) and sets:
            last_project = max((p for p in match["projects"] if p["sets"]), key=lambda p: p["sequence"])
            latest = last_project["sets"][-1]
            scores = [latest["score_a"], latest["score_b"]]
        else:
            scores = [stats[score_key + "_a"], stats[score_key + "_b"]]
        show_score = bool(sets and not adjudicated and match["state"] in ("running", "finished"))
        for index, side in enumerate(sides):
            side["score"] = scores[index] if show_score else None
        groups[match["bracket"]][match["round_no"]].append({
            "id": match["id"], "slot": match["slot_no"], "purpose": match["purpose"], "state": match["state"],
            "state_label": label, "round_label": round_label(match), "sides": sides,
            "score_label": score_label if show_score else "", "reason": match.get("result_reason", "") if adjudicated else "",
        })

    lanes = []
    for bracket in sorted(groups, key=lambda key: ({"W": 0, "L": 1, "F": 2, "P": 3}.get(key, 4), key)):
        rounds = [{"number": number, "label": items[0]["round_label"], "matches": items}
                  for number, items in sorted(groups[bracket].items())]
        lanes.append({"key": bracket, "label": "晋级对阵" if kind == planning.SE and bracket == "W" else LANE_LABELS.get(bracket, bracket), "rounds": rounds})

    result_rows = stage["results"].get("rows", [])
    counts = Counter(row["rank"] for row in result_rows if row.get("rank") is not None)
    places = []
    for row in result_rows:
        rank = row.get("rank")
        tied = rank is not None and counts[rank] > 1
        label = "已晋级" if rank is None else "并列第%d名" % rank if tied else {1: "冠军", 2: "亚军", 3: "季军"}.get(rank, "第%d名" % rank)
        places.append({"entry": row["entry"], "rank": rank, "label": label, "tied": tied,
                       "tone": {1: "gold", 2: "silver", 3: "bronze"}.get(rank, "neutral") if not tied else "neutral"})

    losses = Counter(m["loser"] for m in matches if m["state"] == "finished" and m["loser"])
    withdrawn = set(stage["draw"].get("withdrawn", []))
    statuses = []
    if matches and not result_rows:
        for entry in stage["entries"]:
            next_match = next((m for m in sorted(matches, key=lambda m: (m["round_no"], m["slot_no"]))
                               if entry in known_sides[m['id']] and m["state"] not in RESOLVED), None)
            eliminated = losses[entry] >= (2 if kind == planning.DE else 1)
            status = "已退赛" if entry in withdrawn else "待季军赛" if next_match and next_match["purpose"] == "bronze" else "已淘汰" if eliminated else "比赛中" if next_match and next_match["state"] == "running" else "待赛" if next_match else "等待下一轮"
            opponent = ""
            if next_match:
                a, b = known_sides[next_match['id']]
                opponent = names.get(b if a == entry else a, "待定")
            statuses.append({"entry": entry, "label": status, "losses": losses[entry], "opponent": opponent,
                             "position": (LANE_LABELS.get(next_match["bracket"], "") + " · " + round_label(next_match)) if next_match else "",
                             "active": status not in ("已退赛", "已淘汰")})
    return {"double": kind == planning.DE, "places": places, "lanes": lanes, "statuses": statuses,
            "qualifiers_only": bool(result_rows) and all(row.get("rank") is None for row in result_rows)}
