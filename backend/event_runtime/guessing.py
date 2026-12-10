"""竞猜录入与可重算结算；关闭时后端同样拒绝提交。"""
from collections import defaultdict

from .config import bo_count, is_chase
from .context import project_context
from .errors import EventError
from .store import one, rows, decode, identifier
from .visibility import arrangements_complete


def champion_locked(conn, event):
    return event["state"] in ("finalized", "cancelled") or bool(one(conn, "SELECT id FROM er_matches WHERE event_id=? AND state IN ('running','finished') LIMIT 1", (event["id"],)))


def can_guess(actor):
    """纯裁判不参与竞猜；同时具备参赛角色的裁判仍按选手处理。"""
    roles = set(actor.get("roles") or [])
    return not ("referee" in roles and not roles.intersection(("player", "captain")))


def set_count(rules):
    return 1 if is_chase(rules) else bo_count(rules)


def project_guess(rules):
    """独立计分的 BO 对局只预测最终胜者，追分制仍使用各项目原有竞猜。"""
    return not is_chase(rules) and bo_count(rules) > 1


def targets(project_id, rules):
    if project_guess(rules):
        return [("project", project_id, 1)]
    return [("set", project_id + ":" + str(number), number) for number in range(1, set_count(rules) + 1)]


def guess_target(conn, event, actor, payload):
    if event["config"]["guess_enabled"] != "开设比赛竞猜":
        raise EventError("本赛事未开设竞猜。", 403)
    if actor.get("admin") or not actor.get("id"):
        raise EventError("请以观众或参赛人员身份登录后竞猜。", 403)
    if not can_guess(actor):
        raise EventError("裁判不参与比赛竞猜。", 403)
    kind = payload.get("kind")
    if kind == "champion":
        if champion_locked(conn, event):
            raise EventError("赛事已正式开始，冠军竞猜已锁定。")
        ref = event["id"]
        choices = {entry["id"] for entry in rows(conn, "SELECT id FROM er_entries WHERE event_id=?", (event["id"],))}
    elif kind in ("set", "project"):
        project, match, stage, rules = project_context(conn, event["id"], payload.get("project_id"))
        overall = project_guess(rules)
        if kind == "set" and overall:
            raise EventError("本对局仅竞猜整场最终胜者，不支持单独竞猜小局。", 400)
        if kind == "project" and not overall:
            raise EventError("本对局不使用整场胜者竞猜。", 400)
        try:
            number = 1 if overall else int(payload.get("number", 1))
        except (ValueError, TypeError) as exc:
            raise EventError("竞猜小局编号无效。", 400) from exc
        if kind == "set" and number not in range(1, set_count(rules) + 1):
            raise EventError("竞猜小局不存在。", 400)
        started = (one(conn, "SELECT id FROM er_sets WHERE project_id=? LIMIT 1", (project["id"],)) if overall
                   else one(conn, "SELECT id FROM er_sets WHERE project_id=? AND number=?", (project["id"], number)))
        if event["state"] in ("finalized", "cancelled") or stage["state"] != "active" or match["state"] not in ("ready", "running") or project["state"] in ("finished", "not_required", "void") or started or (overall and project["state"] == "running"):
            raise EventError("该整场对局已开始或已结束，竞猜锁定。" if overall else "该小局已开始或已不需要进行，竞猜锁定。")
        if not match["entry_a"] or not match["entry_b"]:
            raise EventError("对阵尚未确定或竞猜选项无效。", 400)
        if not arrangements_complete(match):
            raise EventError("人员安排尚未全部发布，请在对阵公开后竞猜。")
        ref = project["id"] if overall else project["id"] + ":" + str(number)
        choices = {match["entry_a"], match["entry_b"]}
    else:
        raise EventError("竞猜类型无效。", 400)
    return kind, ref, choices


def save_guess(conn, event, actor, payload):
    kind, ref, choices = guess_target(conn, event, actor, payload)
    pick = payload.get("pick")
    if pick not in choices:
        raise EventError("竞猜选项不在本次可选范围内。", 400)
    conn.execute("INSERT INTO er_guesses(id,event_id,person_id,kind,ref,pick,stake) VALUES(?,?,?,?,?,?,1) "
                 "ON CONFLICT(event_id,person_id,kind,ref) DO UPDATE SET pick=excluded.pick",
                 (identifier(), event["id"], actor["id"], kind, ref, pick))
    return {"pick": pick}


def cancel_guess(conn, event, actor, payload):
    kind, ref, _ = guess_target(conn, event, actor, payload)
    conn.execute("DELETE FROM er_guesses WHERE event_id=? AND person_id=? AND kind=? AND ref=?", (event["id"], actor["id"], kind, ref))
    return {"pick": None}


def decorate_choices(conn, event, stages, actor, guesses, all_records=None):
    """按公开对阵生成竞猜：多小局独立计分预测项目胜者，其余预测单局。

    all_records 是未做个人过滤的完整竞猜记录，用于赛程卡片展示双方竞猜
    分数与个人预期收益；只汇总分数，不暴露他人身份。
    """
    records = {(record["kind"], record["ref"]): record for record in guesses["records"] if record["person_id"] == actor.get("id")}
    guesses["champion"] = {"locked": champion_locked(conn, event), "pick": records.get(("champion", event["id"]), {}).get("pick")}
    if event["config"]["guess_enabled"] != "开设比赛竞猜":
        return
    ref_sides = {}
    for stage in stages:
        for match in stage["schedule_matches"]:
            for project in match["projects"]:
                for kind, ref, _ in targets(project["id"], stage["rules"]):
                    ref_sides[(kind, ref)] = (match["entry_a"], match["entry_b"])
    pools = defaultdict(lambda: {"a": [0.0, 0], "b": [0.0, 0]})
    for record in (all_records if all_records is not None else guesses.get("records", [])):
        if record.get("kind") not in ("set", "project"):
            continue
        key = (record.get("kind"), record.get("ref"))
        sides = ref_sides.get(key)
        if not sides:
            continue
        if record.get("pick") == sides[0]:
            slot = pools[key]["a"]
        elif record.get("pick") == sides[1]:
            slot = pools[key]["b"]
        else:
            continue
        slot[0] += record.get("stake", 1) or 0
        slot[1] += 1
    for stage in stages:
        rules = stage["rules"]
        for match in stage["schedule_matches"]:
            for project in match["projects"]:
                units = []
                existing = {score_set["number"]: score_set for score_set in project["sets"]}
                for kind, ref, number in targets(project["id"], rules):
                    overall = kind == "project"
                    record = records.get((kind, ref), {})
                    score_set = None if overall else existing.get(number)
                    started = bool(existing) or project["state"] == "running" if overall else score_set is not None
                    locked = event["state"] in ("finalized", "cancelled") or stage["state"] != "active" or match["state"] not in ("ready", "running") or project["state"] not in ("pending", "reserved", "running") or started
                    pool = pools.get((kind, ref), {"a": [0.0, 0], "b": [0.0, 0]})
                    my_pick = record.get("pick")
                    expected = None
                    if my_pick == match["entry_a"] and pool["a"][1]:
                        expected = 1 + pool["b"][0] / pool["a"][1]
                    elif my_pick == match["entry_b"] and pool["b"][1]:
                        expected = 1 + pool["a"][0] / pool["b"][1]
                    units.append({"ref": ref, "kind": kind, "number": number, "locked": locked, "pick": my_pick,
                                  "status": record.get("status"), "gain": record.get("gain", 0), "score": score_set,
                                  "summary": project["score_display"] if overall and project["state"] in ("running", "finished") else None,
                                  "a_stake": pool["a"][0], "b_stake": pool["b"][0],
                                  "expected": expected, "my_hit": record.get("hit"),
                                  "label": "第%d项 · 整场胜者（BO%d）" % (project["sequence"], bo_count(rules)) if overall else "第%d小局" % project["sequence"] if is_chase(rules) else "第%d项 · 第%d小局" % (project["sequence"], number),
                                  "rule": "预测整场最终胜者，先赢%d小局获胜" % (bo_count(rules) // 2 + 1) if overall else "预测本局胜方" if rules.get("guess_rule") == "按本局胜负判定" else "预测本局率先获得%d分的一方" % rules["guess_step"]})
                project["guess_units"] = units


def settlements(conn, event):
    if event["config"]["guess_enabled"] != "开设比赛竞猜":
        return {"records": [], "leaderboard": []}
    guesses = rows(conn, "SELECT g.*,p.name FROM er_guesses g JOIN er_people p ON p.id=g.person_id WHERE g.event_id=? ORDER BY g.id", (event["id"],))
    cohorts = defaultdict(list)
    for guess in guesses:
        cohorts[(guess["kind"], guess["ref"])].append(guess)
    result, totals = [], {}
    final_stage = one(conn, "SELECT results_json FROM er_stages WHERE event_id=? ORDER BY ordinal DESC LIMIT 1", (event["id"],))
    final_rows = decode(final_stage["results_json"], {}).get("rows", []) if final_stage else []
    champions = {row["entry"] for row in final_rows if row["rank"] == 1}
    for (kind, ref), group in cohorts.items():
        winner, status = None, "pending"
        if event["state"] == "cancelled":
            status = "void"
        elif kind == "champion":
            if event["state"] == "finalized":
                status = "settled"
        elif kind == "project":
            try:
                project, match, _, rules = project_context(conn, event["id"], ref)
            except EventError:
                status = "void"
            else:
                if not project_guess(rules):
                    status = "void"
                elif project["state"] == "finished" and match["result_kind"] == "played" and project["winner"] in ("a", "b"):
                    winner, status = match["entry_" + project["winner"]], "settled"
                elif match["state"] in ("finished", "void", "not_required", "bye") or project["state"] in ("finished", "void", "not_required"):
                    if match["result_kind"] != "played" and event["config"].get("guess_exception_policy", "").startswith("按裁定") and match["winner"]:
                        winner, status = match["winner"], "settled"
                    else:
                        status = "void"
        else:
            try:
                project_id, number = ref.rsplit(":", 1)
                project, match, _, rules = project_context(conn, event["id"], project_id)
            except (EventError, ValueError):
                status = "void"
            else:
                score_set = one(conn, "SELECT * FROM er_sets WHERE project_id=? AND number=?", (project_id, int(number)))
                if score_set and score_set["state"] == "finished" and match["result_kind"] == "played":
                    if rules.get("guess_rule") == "按本局胜负判定":
                        winner = match["entry_a"] if score_set["score_a"] > score_set["score_b"] else match["entry_b"]
                    else:
                        points = rows(conn, "SELECT side FROM er_points WHERE set_id=? AND voided=0 ORDER BY sequence", (score_set["id"],))
                        counts = {"a": 0, "b": 0}
                        for point in points:
                            counts[point["side"]] += 1
                            if counts[point["side"]] >= rules["guess_step"]:
                                winner = match["entry_" + point["side"]]
                                break
                    status = "settled" if winner else "void"
                elif match["state"] in ("finished", "void", "not_required", "bye") or project["state"] in ("finished", "void", "not_required"):
                    if match["result_kind"] != "played" and event["config"].get("guess_exception_policy", "").startswith("按裁定") and match["winner"]:
                        winner, status = match["winner"], "settled"
                    else:
                        status = "void"
        winners = [guess for guess in group if guess["pick"] == winner] if kind != "champion" else [guess for guess in group if guess["pick"] in champions]
        opposite = sum(guess["stake"] for guess in group if guess not in winners)
        for guess in group:
            gain = 0.0
            hit = status == "settled" and guess in winners
            if hit:
                gain = 5.0 if kind == "champion" else guess["stake"] + opposite / len(winners)
            record = {"id": guess["id"], "person_id": guess["person_id"], "name": guess["name"], "kind": kind,
                      "ref": ref, "pick": guess["pick"], "status": status, "gain": gain, "hit": hit,
                      "returned": guess["stake"] if status == "void" else 0}
            result.append(record)
            total = totals.setdefault(guess["person_id"], {"person_id": guess["person_id"], "name": guess["name"], "score": 0.0, "hits": 0})
            total["score"] += gain
            total["hits"] += int(hit)
    board = sorted(totals.values(), key=lambda row: (-row["score"], -row["hits"]))
    return {"records": result, "leaderboard": board}
