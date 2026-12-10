"""按客观完赛条件及配置身份/人数结束赛事，冻结最终快照。"""
import hashlib

from .config import canonical
from .errors import EventError
from .guessing import settlements
from .store import one, rows, decode, encode, now


def result_version(conn, event_id):
    state = {}
    for table, query in (
        ("matches", "SELECT id,state,winner,loser,statistics_json,result_kind FROM er_matches WHERE event_id=? ORDER BY id"),
        ("projects", "SELECT p.id,p.state,p.lineup_a_json,p.lineup_b_json FROM er_projects p JOIN er_matches m ON m.id=p.match_id WHERE m.event_id=? ORDER BY p.id"),
        ("stages", "SELECT id,state,results_json FROM er_stages WHERE event_id=? ORDER BY ordinal")):
        state[table] = rows(conn, query, (event_id,))
    return int(hashlib.sha256(canonical(state).encode("utf-8")).hexdigest()[:15], 16)


def confirmation_state(conn, event):
    role = "captain" if event["config"]["match_end_decider"] == "由队长判定" else "referee"
    eligible = [person["id"] for person in rows(conn, "SELECT id,roles_json FROM er_people WHERE event_id=?", (event["id"],)) if role in decode(person["roles_json"])]
    required = len(eligible) if event["config"]["end_confirm_count"] == "全体" else int(event["config"]["end_confirm_count"])
    version = result_version(conn, event["id"])
    confirmed = [row["person_id"] for row in rows(conn, "SELECT person_id FROM er_confirmations WHERE event_id=? AND result_version=?", (event["id"], version))]
    confirmed_set, people = set(confirmed), []
    for person in rows(conn, "SELECT id,name FROM er_people WHERE event_id=? ORDER BY rowid", (event["id"],)):
        if person["id"] in eligible:
            people.append({"id": person["id"], "name": person["name"], "confirmed": person["id"] in confirmed_set})
    return {"eligible": eligible, "required": required, "version": version, "confirmed": confirmed, "role": role, "people": people}


def confirm_end(conn, event, actor, payload):
    if event["state"] != "awaiting_confirmation":
        raise EventError("所有阶段、应打比赛、名次及同分问题完成后，才能确认赛事结束。")
    if one(conn, "SELECT id FROM er_stages WHERE event_id=? AND state<>'finished'", (event["id"],)):
        raise EventError("仍有未完成阶段。")
    if one(conn, "SELECT id FROM er_matches WHERE event_id=? AND state NOT IN ('finished','bye','not_required','void')", (event["id"],)):
        raise EventError("仍有应打比赛没有完成。")
    state = confirmation_state(conn, event)
    if actor["id"] not in state["eligible"]:
        raise EventError("当前身份没有赛事结束确认权限。", 403)
    if not 1 <= state["required"] <= len(state["eligible"]):
        raise EventError("确认人数与实际有权人员集合不匹配。")
    conn.execute("INSERT OR IGNORE INTO er_confirmations VALUES(?,?,?,?)", (event["id"], actor["id"], state["version"], now()))
    state = confirmation_state(conn, event)
    if len(state["confirmed"]) >= state["required"]:
        final_stage = one(conn, "SELECT results_json FROM er_stages WHERE event_id=? ORDER BY ordinal DESC LIMIT 1", (event["id"],))
        final = {"placements": decode(final_stage["results_json"])["rows"], "result_version": state["version"], "confirmed_by": state["confirmed"], "finalized_at": now()}
        conn.execute("UPDATE er_events SET state='finalized' WHERE id=?", (event["id"],))
        final["guessing"] = settlements(conn, {**event, "state": "finalized"})
        conn.execute("UPDATE er_events SET final_json=? WHERE id=?", (encode(final), event["id"]))
    return {"confirmed": len(state["confirmed"]), "required": state["required"]}
