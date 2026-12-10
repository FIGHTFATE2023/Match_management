"""冠军庆祝仅使用已冻结的最终结果；关闭偏好不修改比赛状态或计分版本。"""
import hashlib

from .config import canonical
from .errors import EventError
from .store import decode, one, now


def state(conn, event, actor=None):
    actor = actor or {}
    result = {"finalized": False, "result": "", "champions": [], "dismissed": False,
              "is_team": "团体" in event["config"]["tournament_mode"], "settlement": ""}
    if event["state"] != "finalized":
        return result
    final = decode(event["final_json"], {})
    placements = final.get("placements", [])
    key = hashlib.sha256(canonical({"version": final.get("result_version"), "at": final.get("finalized_at"),
                                    "placements": placements}).encode("utf-8")).hexdigest()
    champions = []
    for row in placements:
        if row.get("rank") != 1:
            continue
        entry = one(conn, "SELECT id,name,members_json FROM er_entries WHERE event_id=? AND id=?", (event["id"], row["entry"]))
        if entry:
            champions.append({"id": entry["id"], "name": entry["name"],
                              "members": [member["name"] for member in decode(entry["members_json"], [])]})
    role = "队长" if event["config"]["match_end_decider"] == "由队长判定" else "裁判"
    settlement = "%d 位%s确认完成 · 最终名次已冻结" % (len(final.get("confirmed_by", [])), role)
    if event["config"].get("guess_enabled") == "开设比赛竞猜":
        settlement += " · 冠军竞猜已结算"
    dismissed = bool(actor.get("id") and one(conn,
        "SELECT 1 FROM er_celebration_dismissals WHERE event_id=? AND person_id=? AND result_key=?",
        (event["id"], actor["id"], key)))
    return {**result, "finalized": True, "result": key, "champions": champions,
            "dismissed": dismissed, "settlement": settlement}


def dismiss(conn, event, actor, result_key):
    current = state(conn, event, actor)
    if not current["finalized"] or not current["champions"] or result_key != current["result"]:
        raise EventError("冠军结果已变化，请刷新后重试。")
    conn.execute("INSERT OR IGNORE INTO er_celebration_dismissals(event_id,person_id,result_key,created_at) VALUES(?,?,?,?)",
                 (event["id"], actor["id"], result_key, now()))
    return {"ok": True}
