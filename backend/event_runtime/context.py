"""所有对象按赛事隔离查询；计分总是从比赛反查其阶段规则。"""
from .errors import EventError
from .store import one, decode


def event_context(conn, event_id):
    event = one(conn, "SELECT * FROM er_events WHERE id=?", (event_id,))
    if not event:
        raise EventError("赛事不存在。", 404)
    event["config"] = decode(event["config_json"])
    return event


def stage_context(conn, event_id, stage_id):
    stage = one(conn, "SELECT * FROM er_stages WHERE id=? AND event_id=?", (stage_id, event_id))
    if not stage:
        raise EventError("阶段不属于本赛事。", 404)
    return stage, decode(stage["rules_json"])


def match_context(conn, event_id, match_id):
    match = one(conn, "SELECT * FROM er_matches WHERE id=? AND event_id=?", (match_id, event_id))
    if not match:
        raise EventError("比赛不属于本赛事。", 404)
    stage, rules = stage_context(conn, event_id, match["stage_id"])
    return match, stage, rules


def project_context(conn, event_id, project_id):
    project = one(conn, "SELECT * FROM er_projects WHERE id=?", (project_id,))
    if not project:
        raise EventError("项目不存在。", 404)
    match, stage, rules = match_context(conn, event_id, project["match_id"])
    return project, match, stage, rules


def set_context(conn, event_id, set_id):
    score_set = one(conn, "SELECT * FROM er_sets WHERE id=?", (set_id,))
    if not score_set:
        raise EventError("小局不存在。", 404)
    return score_set, *project_context(conn, event_id, score_set["project_id"])
