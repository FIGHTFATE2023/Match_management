"""弃权、退赛与可审计回退；不删除旧系统比赛数据。"""
from . import access, scoring
from .context import match_context, stage_context
from .errors import EventError
from .store import one, rows, encode, decode, audit


def walkover_referee(match, projects):
    """本场接管裁判优先，否则由正在执裁或最近执裁的项目裁判处理。"""
    if match["referee_id"]:
        return match["referee_id"]
    started = [project for project in projects if project["state"] in ("running", "finished") and project["referee_id"]]
    latest = max(started, key=lambda project: (project["state"] == "running", project["sequence"]), default=None)
    return latest["referee_id"] if latest else None


def adjudicate(conn, match, rules, winner, policy, kind="forfeit", reason="", preserve_completed=False):
    if winner not in (match["entry_a"], match["entry_b"]):
        raise EventError("裁定胜方不属于本场。", 400)
    if preserve_completed:
        projects = rows(conn, "SELECT * FROM er_projects WHERE match_id=?", (match["id"],))
        sets = rows(conn, "SELECT z.* FROM er_sets z JOIN er_projects p ON p.id=z.project_id WHERE p.match_id=?", (match["id"],))
        stat = scoring.match_statistics(projects, sets, rules)
    else:
        stat = scoring.forfeit_statistics(rules, policy)
    if not preserve_completed and winner == match["entry_b"]:
        for key in ("wins", "sets", "points"):
            stat[key + "_a"], stat[key + "_b"] = stat[key + "_b"], stat[key + "_a"]
    loser = match["entry_b"] if winner == match["entry_a"] else match["entry_a"]
    conn.execute("UPDATE er_matches SET state='finished',winner=?,loser=?,statistics_json=?,result_kind=?,result_reason=? WHERE id=?", (winner, loser, encode(stat), kind, str(reason).strip(), match["id"]))
    conn.execute("UPDATE er_sets SET state='void',version=version+1 WHERE project_id IN (SELECT id FROM er_projects WHERE match_id=?) AND state='running'", (match["id"],))
    conn.execute("UPDATE er_projects SET state='void' WHERE match_id=? AND state IN ('pending','running','reserved')", (match["id"],))


def walkover(conn, event, actor, payload):
    match, stage, rules = match_context(conn, event["id"], payload.get("match_id"))
    if not event["config"]["walkover"].startswith("裁判"):
        raise EventError("配置未启用弃权或迟到判负。", 403)
    if stage["state"] != "active" or match["state"] not in ("ready", "running"):
        raise EventError("弃权或迟到判负仅用于尚未结束的已发布实际对阵。")
    projects = rows(conn, "SELECT * FROM er_projects WHERE match_id=? ORDER BY sequence", (match["id"],))
    referee_id = walkover_referee(match, projects)
    if not actor.get("admin"):
        access.require_referee(actor)
        if referee_id and referee_id != actor["id"]:
            raise EventError("本场已由其他裁判接管，需组织者移交后再裁定。", 403)
        referee_id = actor["id"]
    court = str(payload.get("court", "")).strip()
    if len(court) > 20:
        raise EventError("实际场地最多20字。", 400)
    if not court:
        court = match["court_input"] or next((project["court_input"] for project in reversed(projects) if project["court_input"]), "")
    if not court and not actor.get("admin"):
        raise EventError("请填写裁定本场的实际场地。", 400)
    reason = str(payload.get("reason", "")).strip()
    if not reason:
        raise EventError("请填写裁定原因。", 400)
    conn.execute("UPDATE er_matches SET referee_id=?,court_input=? WHERE id=?", (referee_id, court, match["id"]))
    adjudicate(conn, match, rules, payload.get("winner"), event["config"]["forfeit_stats"],
               reason=reason, preserve_completed=match["state"] == "running")


def rollback_stage(conn, event, actor, payload):
    access.require_admin(actor)
    stage, _ = stage_context(conn, event["id"], payload.get("stage_id"))
    reason = str(payload.get("reason", "")).strip()
    if not reason or payload.get("acknowledge") is not True:
        raise EventError("回退会撤回本阶段及之后的数据；请填写原因并明确勾选确认，原记录将存入审计档案。", 400)
    stages = rows(conn, "SELECT id FROM er_stages WHERE event_id=? AND ordinal>=?", (event["id"], stage["ordinal"]))
    snapshot = {}
    for table, sql in (
        ("matches", "SELECT m.* FROM er_matches m JOIN er_stages s ON s.id=m.stage_id WHERE s.event_id=? AND s.ordinal>=?"),
        ("projects", "SELECT p.* FROM er_projects p JOIN er_matches m ON m.id=p.match_id JOIN er_stages s ON s.id=m.stage_id WHERE s.event_id=? AND s.ordinal>=?"),
        ("sets", "SELECT z.* FROM er_sets z JOIN er_projects p ON p.id=z.project_id JOIN er_matches m ON m.id=p.match_id JOIN er_stages s ON s.id=m.stage_id WHERE s.event_id=? AND s.ordinal>=?"),
        ("points", "SELECT x.* FROM er_points x JOIN er_sets z ON z.id=x.set_id JOIN er_projects p ON p.id=z.project_id JOIN er_matches m ON m.id=p.match_id JOIN er_stages s ON s.id=m.stage_id WHERE s.event_id=? AND s.ordinal>=?"),
        ("stages", "SELECT * FROM er_stages WHERE event_id=? AND ordinal>=?")):
        snapshot[table] = rows(conn, sql, (event["id"], stage["ordinal"]))
    snapshot["previous_final"] = decode(event["final_json"])
    audit(conn, event["id"], actor["id"], "rollback_archive", {"reason": reason, "data": snapshot})
    for item in stages:
        conn.execute("DELETE FROM er_points WHERE set_id IN (SELECT z.id FROM er_sets z JOIN er_projects p ON p.id=z.project_id JOIN er_matches m ON m.id=p.match_id WHERE m.stage_id=?)", (item["id"],))
        conn.execute("DELETE FROM er_sets WHERE project_id IN (SELECT p.id FROM er_projects p JOIN er_matches m ON m.id=p.match_id WHERE m.stage_id=?)", (item["id"],))
        conn.execute("DELETE FROM er_projects WHERE match_id IN (SELECT id FROM er_matches WHERE stage_id=?)", (item["id"],))
        conn.execute("DELETE FROM er_matches WHERE stage_id=?", (item["id"],))
        conn.execute("UPDATE er_stages SET state='pending',entries_json='[]',groups_json='{}',results_json=NULL,draw_json=NULL WHERE id=?", (item["id"],))
    conn.execute("UPDATE er_events SET state='preparing',final_json=NULL WHERE id=?", (event["id"],))


def withdraw(conn, event, actor, payload):
    access.require_admin(actor)
    reason = str(payload.get("reason", "")).strip()
    if not reason:
        raise EventError("请填写退赛原因。", 400)
    stage, _ = stage_context(conn, event["id"], payload.get("stage_id"))
    entry = payload.get("entry_id")
    if entry not in decode(stage["entries_json"], []):
        raise EventError("退赛者不是本阶段参赛方。", 400)
    if one(conn, "SELECT z.id FROM er_sets z JOIN er_projects p ON p.id=z.project_id JOIN er_matches m ON m.id=p.match_id JOIN er_stages s ON s.id=m.stage_id WHERE s.event_id=? AND s.ordinal>? LIMIT 1", (event["id"], stage["ordinal"])):
        raise EventError("后续阶段已有正式成绩，请先按回退流程归档并撤回后续阶段，禁止静默更换晋级者。")
    later = rows(conn, "SELECT id FROM er_stages WHERE event_id=? AND ordinal>? AND state<>'pending'", (event["id"], stage["ordinal"]))
    if later:
        raise EventError("后续阶段已有签表，请先回退后续阶段。")
    whole = event["config"]["retirement_scope"] == "整场赛事"
    affected = rows(conn, "SELECT * FROM er_stages WHERE event_id=? AND (ordinal=? OR ?=1) AND state<>'pending'", (event["id"], stage["ordinal"], int(whole)))
    if whole and stage["ordinal"] > 0:
        raise EventError("整场赛事范围会影响已完成前阶段，请先回退后续阶段并从首个受影响阶段登记退赛。")
    clear = event["config"]["retirement"] == "清除已有成绩"
    for current in affected:
        rules = decode(current["rules_json"])
        if clear and "淘汰" in rules["stage_type"]:
            clear_knockout_entry(conn, current, entry)
            continue
        for match in rows(conn, "SELECT * FROM er_matches WHERE stage_id=? AND (entry_a=? OR entry_b=?)", (current["id"], entry, entry)):
            if clear:
                conn.execute("UPDATE er_matches SET state='void',winner=NULL,loser=NULL,statistics_json=NULL,result_kind='withdrawn' WHERE id=?", (match["id"],))
                conn.execute("UPDATE er_sets SET state='void',version=version+1 WHERE project_id IN (SELECT id FROM er_projects WHERE match_id=?) AND state='running'", (match["id"],))
                conn.execute("UPDATE er_projects SET state='void' WHERE match_id=? AND state IN ('pending','running','reserved')", (match["id"],))
            elif match["state"] in ("ready", "running"):
                winner = match["entry_b"] if match["entry_a"] == entry else match["entry_a"]
                adjudicate(conn, match, rules, winner, event["config"]["forfeit_stats"], "withdrawn", reason)
        draw = decode(current["draw_json"], {})
        draw["withdrawn"] = list(set(draw.get("withdrawn", [])) | {entry})
        conn.execute("UPDATE er_stages SET draw_json=? WHERE id=?", (encode(draw), current["id"]))
        if clear:
            entries = [e for e in decode(current["entries_json"]) if e != entry]
            groups = {name: [e for e in members if e != entry] for name, members in decode(current["groups_json"], {}).items()}
            conn.execute("UPDATE er_stages SET entries_json=?,groups_json=?,state='active',results_json=NULL WHERE id=?", (encode(entries), encode(groups), current["id"]))
        else:
            conn.execute("UPDATE er_stages SET state='active',results_json=NULL WHERE id=?", (current["id"],))
    conn.execute("UPDATE er_events SET state='running',final_json=NULL WHERE id=?", (event["id"],))


def clear_knockout_entry(conn, stage, entry):
    """重算尚未开赛的依赖；已有后继成绩时要求显式归档回退。"""
    matches = rows(conn, "SELECT * FROM er_matches WHERE stage_id=? ORDER BY rowid", (stage["id"],))
    roots = {match["id"] for match in matches if any(decode(match[key]).get("entry") == entry for key in ("source_a_json", "source_b_json"))}
    affected = set(roots)
    for _ in matches:
        expanded = {match["id"] for match in matches if any(next(iter(decode(match[key]).values()), None) in affected for key in ("source_a_json", "source_b_json") if "entry" not in decode(match[key]))}
        if expanded <= affected:
            break
        affected |= expanded
    if any(match["id"] in affected - roots and match["state"] in ("running", "finished") for match in matches):
        raise EventError("清除该选手成绩会改变已有后继对阵成绩，请先归档回退本阶段，再重新编排并登记退赛。")
    for match in matches:
        if match["id"] not in affected:
            continue
        sources = [decode(match[key]) for key in ("source_a_json", "source_b_json")]
        sources = [{"entry": None} if source.get("entry") == entry else source for source in sources]
        conn.execute("UPDATE er_matches SET source_a_json=?,source_b_json=?,entry_a=NULL,entry_b=NULL,state='waiting',winner=NULL,loser=NULL,statistics_json=NULL,publications_json='[]' WHERE id=?", (encode(sources[0]), encode(sources[1]), match["id"]))
        conn.execute("UPDATE er_sets SET state='void',version=version+1 WHERE project_id IN (SELECT id FROM er_projects WHERE match_id=?)", (match["id"],))
        conn.execute("UPDATE er_projects SET state=CASE WHEN weight=0 THEN 'reserved' ELSE 'pending' END,winner=NULL,lineup_a_json='[]',lineup_b_json='[]' WHERE match_id=?", (match["id"],))
    draw = decode(stage["draw_json"], {})
    draw["withdrawn"] = list(set(draw.get("withdrawn", [])) | {entry})
    entries = [value for value in decode(stage["entries_json"]) if value != entry]
    conn.execute("UPDATE er_stages SET state='active',results_json=NULL,entries_json=?,draw_json=? WHERE id=?", (encode(entries), encode(draw), stage["id"]))


def cancel_event(conn, event, actor, payload):
    access.require_admin(actor)
    reason = str(payload.get("reason", "")).strip()
    if not reason:
        raise EventError("取消赛事须填写原因。", 400)
    conn.execute("UPDATE er_sets SET state='void',version=version+1 WHERE state='running' AND project_id IN (SELECT p.id FROM er_projects p JOIN er_matches m ON m.id=p.match_id WHERE m.event_id=?)", (event["id"],))
    conn.execute("UPDATE er_projects SET state='not_required' WHERE state IN ('running','pending','reserved') AND match_id IN (SELECT id FROM er_matches WHERE event_id=?)", (event["id"],))
    conn.execute("UPDATE er_matches SET state='not_required' WHERE event_id=? AND state IN ('running','ready','waiting')", (event["id"],))
    conn.execute("UPDATE er_events SET state='cancelled',final_json=? WHERE id=?", (encode({"cancelled": True, "reason": reason}), event["id"]))
