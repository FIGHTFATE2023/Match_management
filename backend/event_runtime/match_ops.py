"""执裁与阵容命令：事务、幂等和审计由上层统一处理。"""
from . import access, scoring
from .config import is_chase
from .context import match_context, project_context, set_context, stage_context
from .errors import EventError
from .store import one, rows, identifier, encode, decode, now, audit


def require_owner(actor, match, project=None):
    access.require_referee(actor)
    if actor["id"] != ((project or {}).get("referee_id") or match["referee_id"]):
        raise EventError("只有当前接管本场的裁判可以计分。", 403)


def claim(conn, event, actor, payload):
    access.require_referee(actor)
    match, _, _ = match_context(conn, event["id"], payload.get("match_id"))
    if match["state"] not in ("ready", "running"):
        raise EventError("比赛尚未确定双方，或已经结束。")
    if match["referee_id"] and match["referee_id"] != actor["id"]:
        raise EventError("比赛已由其他裁判接管，需组织者移交。")
    court = str(payload.get("court", "")).strip()
    if not court or len(court) > 20:
        raise EventError("请由裁判输入实际场地，最多20字。", 400)
    conn.execute("UPDATE er_matches SET referee_id=?,court_input=? WHERE id=?", (actor["id"], court, match["id"]))


def transfer(conn, event, actor, payload):
    access.require_admin(actor)
    match, _, _ = match_context(conn, event["id"], payload.get("match_id"))
    if match["state"] not in ("ready", "running"):
        raise EventError("仅可移交尚未结束的实际对阵。")
    person = one(conn, "SELECT * FROM er_people WHERE id=? AND event_id=?", (payload.get("person_id"), event["id"]))
    if not person or "referee" not in decode(person["roles_json"]):
        raise EventError("接任人不在本赛事裁判集合中。", 400)
    if one(conn, "SELECT s.id FROM er_sets s JOIN er_projects p ON p.id=s.project_id JOIN er_matches m ON m.id=p.match_id WHERE COALESCE(p.referee_id,m.referee_id)=? AND m.id<>? AND s.state='running' LIMIT 1", (person["id"], match["id"])):
        raise EventError("接任裁判已有正在执裁的小局，请先结束该小局。")
    conn.execute("UPDATE er_matches SET referee_id=? WHERE id=?", (person["id"], match["id"]))
    conn.execute("UPDATE er_projects SET referee_id=? WHERE match_id=? AND state='running'", (person["id"], match["id"]))


def lineup(conn, event, actor, payload):
    match, _, rules = match_context(conn, event["id"], payload.get("match_id"))
    access.save_lineup(conn, event, actor, match, rules, payload.get("entry_id"), payload.get("assignments"))


def publish_lineup(conn, event, actor, payload):
    match, _, rules = match_context(conn, event["id"], payload.get("match_id"))
    if match["state"] not in ("ready", "running"):
        raise EventError("本场已结束或尚未确定参赛双方。")
    entry_id = payload.get("entry_id")
    if entry_id not in (match["entry_a"], match["entry_b"]):
        raise EventError("发布对象不是本场参赛方。", 400)
    if not actor.get("admin") and not ("captain" in actor.get("roles", []) and actor.get("entry_id") == entry_id):
        raise EventError("只有本队队长或组织者可以发布本方阵容。", 403)
    access.validate_entry_lineup(conn, match, entry_id, rules)
    published = decode(match["publications_json"], [])
    if entry_id not in published:
        published.append(entry_id)
    conn.execute("UPDATE er_matches SET publications_json=? WHERE id=?", (encode(published), match["id"]))


def publish_lineup_all(conn, event, actor, payload):
    """将模板阵容保存并发布到本阶段本队未开赛、未发布的对阵；由上层原子提交。"""
    if '团体' not in event['config']['tournament_mode']:
        raise EventError('统一阵容发布仅用于团体赛。', 400)
    source = None
    if payload.get('stage_id'):
        stage, rules = stage_context(conn, event['id'], payload['stage_id'])
    else:
        source, stage, rules = match_context(conn, event['id'], payload.get('match_id'))
    entry_id = payload.get('entry_id')
    if source and entry_id not in (source['entry_a'], source['entry_b']):
        raise EventError('模板阵容不是本队的对阵。', 400)
    if not actor.get('admin') and not ('captain' in actor.get('roles', []) and actor.get('entry_id') == entry_id):
        raise EventError('只有本队队长或组织者可以统一发布本队阵容。', 403)
    if stage['state'] != 'active':
        raise EventError('只能统一本阶段已发布赛程中的阵容。')
    candidates = rows(conn, 'SELECT * FROM er_matches WHERE stage_id=? AND (entry_a=? OR entry_b=?) ORDER BY rowid',
                      (stage['id'], entry_id, entry_id))
    targets = []
    source_eligible = False
    for match in candidates:
        projects = rows(conn, 'SELECT * FROM er_projects WHERE match_id=? ORDER BY sequence', (match['id'],))
        started = one(conn, 'SELECT s.id FROM er_sets s JOIN er_projects p ON p.id=s.project_id WHERE p.match_id=? LIMIT 1', (match['id'],))
        eligible = access.batch_lineup_available(match, projects, bool(started))
        if source and match['id'] == source['id']:
            source_eligible = eligible
        if eligible and entry_id not in decode(match['publications_json'], []):
            targets.append(match)
    if source and not source_eligible:
        raise EventError('请选择尚未开赛的对阵作为统一阵容模板。')
    if not targets:
        raise EventError('本阶段没有本队尚未开赛、且尚未发布的对阵。')
    if source:
        if 'assignments' in payload:
            access.save_lineup(conn, event, actor, source, rules, entry_id, payload['assignments'])
        access.validate_entry_lineup(conn, source, entry_id, rules)
        side = 'a' if source['entry_a'] == entry_id else 'b'
        template = {str(p['sequence']): decode(p['lineup_' + side + '_json'], [])
                    for p in rows(conn, 'SELECT * FROM er_projects WHERE match_id=? ORDER BY sequence', (source['id'],))}
    else:
        template = payload.get('assignments')
        keys = {str(p['sequence']) for p in rows(conn, 'SELECT sequence FROM er_projects WHERE match_id=?', (targets[0]['id'],))}
        if not isinstance(template, dict) or set(template) != keys:
            raise EventError('请完整设置本阶段所有项目的出场人员。', 400)
    for match in targets:
        access.save_lineup(conn, event, actor, match, rules, entry_id, template)
        publish_lineup(conn, event, actor, {'match_id': match['id'], 'entry_id': entry_id})
    return {'published_count': len(targets), 'skipped_count': len(candidates) - len(targets),
            'match_ids': [m['id'] for m in targets]}


def unpublish_lineup(conn, event, actor, payload):
    match, stage, rules = match_context(conn, event["id"], payload.get("match_id"))
    entry_id = payload.get("entry_id")
    if entry_id not in (match["entry_a"], match["entry_b"]):
        raise EventError("撤回对象不是本场参赛方。", 400)
    if not actor.get("admin") and not ("captain" in actor.get("roles", []) and actor.get("entry_id") == entry_id):
        raise EventError("只有本队队长或组织者可以撤回本队发布。", 403)
    if stage["state"] != "active" or match["state"] not in ("ready", "running"):
        raise EventError("本场尚未发布赛程或已经结束，不能撤回出场安排。")
    started = one(conn, "SELECT s.id FROM er_sets s JOIN er_projects p ON p.id=s.project_id WHERE p.match_id=? LIMIT 1", (match["id"],))
    if started and rules.get("lineup_lock") in ("整场对阵开赛后锁定", "阵容发布后锁定"):
        raise EventError("本场对阵已开赛，按本阶段锁定规则不能撤回发布或修改人员。")
    if not one(conn, "SELECT id FROM er_projects WHERE match_id=? AND state IN ('pending','reserved') LIMIT 1", (match["id"],)):
        raise EventError("本场已没有可以调整的未开赛项目，不能撤回发布。")
    published = decode(match["publications_json"], [])
    if entry_id in published:
        published.remove(entry_id)
        conn.execute("UPDATE er_matches SET publications_json=? WHERE id=?", (encode(published), match["id"]))


def start_project(conn, event, actor, payload):
    project, match, stage, rules = project_context(conn, event["id"], payload.get("project_id"))
    access.require_referee(actor)
    if stage["state"] != "active" or match["state"] not in ("ready", "running"):
        raise EventError("阶段尚未发布或比赛不能开赛。")
    sets = rows(conn, "SELECT * FROM er_sets WHERE project_id=? ORDER BY number", (project["id"],))
    resuming = project["state"] == "running" and sets and all(item["state"] == "finished" for item in sets)
    if project["state"] != "pending" and not resuming:
        raise EventError("该项目不在待开赛状态。")
    if resuming:
        require_owner(actor, match, project)
    elif match["referee_id"] and match["referee_id"] != actor["id"]:
        # 兼容旧版整场接管及组织者指定，不能用新场地表单绕过已分配的执裁权。
        require_owner(actor, match)
    if "court" in payload:
        court = str(payload["court"]).strip()
    else:
        require_owner(actor, match, project)
        court = project["court_input"] or match["court_input"]
    if not court or len(court) > 20:
        raise EventError("请填写本项对局的实际场地，最多20字。", 400)
    busy = one(conn, "SELECT s.id FROM er_sets s JOIN er_projects p ON p.id=s.project_id JOIN er_matches m ON m.id=p.match_id WHERE (COALESCE(p.referee_id,m.referee_id)=? OR m.id=?) AND s.state='running'", (actor["id"], match["id"]))
    if busy:
        raise EventError("请先结束正在执裁的小局。")
    previous = rows(conn, "SELECT * FROM er_projects WHERE match_id=? AND sequence<? ORDER BY sequence", (match["id"], project["sequence"]))
    if is_chase(rules) and any(p["state"] not in ("finished", "not_required") for p in previous):
        raise EventError("请按项目列表顺序开赛。")
    published = decode(match["publications_json"], [])
    if not all(entry in published for entry in (match["entry_a"], match["entry_b"])):
        raise EventError("双方阵容尚未全部发布。")
    for entry_id in (match["entry_a"], match["entry_b"]):
        access.validate_entry_lineup(conn, match, entry_id, rules)
    a = b = 0
    if is_chase(rules) and previous:
        last = one(conn, "SELECT s.* FROM er_sets s JOIN er_projects p ON p.id=s.project_id WHERE p.match_id=? AND p.sequence<? ORDER BY p.sequence DESC,s.number DESC LIMIT 1", (match["id"], project["sequence"]))
        a, b = last["score_a"], last["score_b"]
    conn.execute("UPDATE er_projects SET state='running',court_input=?,referee_id=? WHERE id=?", (court, actor["id"], project["id"]))
    conn.execute("UPDATE er_matches SET state='running' WHERE id=?", (match["id"],))
    set_id = identifier()
    number = sets[-1]["number"] + 1 if resuming else 1
    conn.execute("INSERT INTO er_sets(id,project_id,number,state,start_a,start_b,score_a,score_b) VALUES(?,?,?,'running',?,?,?,?)", (set_id, project["id"], number, a, b, a, b))
    return {"set_id": set_id}


def writable_set(conn, event, actor, payload, allow_break=False):
    score_set, project, match, stage, rules = set_context(conn, event["id"], payload.get("set_id"))
    require_owner(actor, match, project)
    if stage["state"] != "active" or match["state"] != "running" or score_set["state"] != "running":
        raise EventError("小局不在计分状态。")
    if payload.get("set_version") is not None and str(payload["set_version"]) != str(score_set["version"]):
        raise EventError("比分已变化，请刷新后重试，避免重复或覆盖计分。")
    if score_set.get("break_started_at") and not allow_break:
        raise EventError("中场休息期间比分已冻结，请先结束休息。", 409)
    return score_set, project, match, stage, rules


def start_break(conn, event, actor, payload):
    import time
    score_set, *_ = writable_set(conn, event, actor, payload, allow_break=True)
    if score_set.get("break_started_at"):
        raise EventError("当前已在中场休息。", 409)
    conn.execute("UPDATE er_sets SET break_started_at=?,version=version+1 WHERE id=?", (time.time(), score_set["id"]))


def end_break(conn, event, actor, payload):
    score_set, *_ = writable_set(conn, event, actor, payload, allow_break=True)
    if not score_set.get("break_started_at"):
        raise EventError("当前没有进行中的中场休息。", 409)
    conn.execute("UPDATE er_sets SET break_started_at=NULL,version=version+1 WHERE id=?", (score_set["id"],))


def add_point(conn, event, actor, payload):
    score_set, project, match, _, rules = writable_set(conn, event, actor, payload)
    side = payload.get("side")
    if side not in ("a", "b"):
        raise EventError("得分方必须是a或b。", 400)
    if scoring.can_finish(score_set["score_a"], score_set["score_b"], rules, project["sequence"]):
        raise EventError("已达到结束条件，请确认本小局结束或回退纠错。")
    conn.execute("UPDATE er_sets SET score_" + side + "=score_" + side + "+1,version=version+1 WHERE id=?", (score_set["id"],))
    seq = conn.execute("SELECT COALESCE(MAX(sequence),0)+1 FROM er_points WHERE set_id=?", (score_set["id"],)).fetchone()[0]
    conn.execute("INSERT INTO er_points(id,set_id,sequence,side,created_at) VALUES(?,?,?,?,?)", (identifier(), score_set["id"], seq, side, now()))


def undo_point(conn, event, actor, payload):
    score_set, project, _, _, rules = writable_set(conn, event, actor, payload)
    last = one(conn, "SELECT * FROM er_points WHERE set_id=? AND voided=0 ORDER BY sequence DESC LIMIT 1", (score_set["id"],))
    if not last:
        raise EventError("本小局没有可回退的得分，不能退回继承分之前。")
    side = last["side"]
    conn.execute("UPDATE er_points SET voided=1 WHERE id=?", (last["id"],))
    threshold = rules["switch_offset"] + ((project["sequence"] - 1) * rules["base_step"] if is_chase(rules) else 0)
    after = {"a": score_set["score_a"], "b": score_set["score_b"]}
    after[side] -= 1
    switched = score_set["switched"] if max(after.values()) >= threshold else 0
    conn.execute("UPDATE er_sets SET score_" + side + "=score_" + side + "-1,version=version+1,switched=? WHERE id=?", (switched, score_set["id"]))


def cancel_set(conn, event, actor, payload):
    score_set, project, match, _, _ = writable_set(conn, event, actor, payload)
    if payload.get("acknowledge") is not True:
        raise EventError("请确认取消本小局；本局得分及换边状态将重置，已完成小局保留。", 400)
    points = rows(conn, "SELECT * FROM er_points WHERE set_id=? ORDER BY sequence", (score_set["id"],))
    audit(conn, event["id"], actor["id"], "cancel_set_archive", {"set": score_set, "points": points,
          "project_id": project["id"], "court": project["court_input"] or match["court_input"]})
    conn.execute("DELETE FROM er_points WHERE set_id=?", (score_set["id"],))
    conn.execute("DELETE FROM er_sets WHERE id=?", (score_set["id"],))
    remaining = one(conn, "SELECT id FROM er_sets WHERE project_id=? LIMIT 1", (project["id"],))
    if not remaining:
        conn.execute("UPDATE er_projects SET state='pending',winner=NULL,court_input='',referee_id=NULL WHERE id=?", (project["id"],))
    if not one(conn, "SELECT s.id FROM er_sets s JOIN er_projects p ON p.id=s.project_id WHERE p.match_id=? LIMIT 1", (match["id"],)):
        conn.execute("UPDATE er_matches SET state='ready' WHERE id=?", (match["id"],))
    return {"match_id": match["id"], "project_id": project["id"]}


def mark_switched(conn, event, actor, payload):
    score_set, project, _, _, rules = writable_set(conn, event, actor, payload)
    if not scoring.switch_due(score_set, project, rules):
        raise EventError("尚未达到本小局换边提示条件。")
    conn.execute("UPDATE er_sets SET switched=1,version=version+1 WHERE id=?", (score_set["id"],))


def finish_set(conn, event, actor, payload):
    score_set, project, match, _, rules = writable_set(conn, event, actor, payload)
    if not scoring.can_finish(score_set["score_a"], score_set["score_b"], rules, project["sequence"]):
        raise EventError("比分尚未满足本阶段的目标分、净胜分或封顶条件。")
    conn.execute("UPDATE er_sets SET state='finished',version=version+1 WHERE id=?", (score_set["id"],))
    sets = rows(conn, "SELECT * FROM er_sets WHERE project_id=? ORDER BY number", (project["id"],))
    side = scoring.project_winner(sets, rules)
    if is_chase(rules):
        side = scoring.winning_side(score_set["score_a"] - score_set["start_a"], score_set["score_b"] - score_set["start_b"])
    elif not side:
        next_id = identifier()
        conn.execute("INSERT INTO er_sets(id,project_id,number,start_a,start_b,score_a,score_b) VALUES(?,?,?,0,0,0,0)", (next_id, project["id"], score_set["number"] + 1))
        return {"set_id": next_id}
    conn.execute("UPDATE er_projects SET state='finished',winner=? WHERE id=?", (side, project["id"]))
    projects = rows(conn, "SELECT * FROM er_projects WHERE match_id=? ORDER BY sequence", (match["id"],))
    all_sets = rows(conn, "SELECT s.* FROM er_sets s JOIN er_projects p ON p.id=s.project_id WHERE p.match_id=?", (match["id"],))
    state, winner_side, stats = scoring.match_decision(projects, all_sets, rules, "团体" in event["config"]["tournament_mode"])
    if state == "tiebreak":
        conn.execute("UPDATE er_projects SET state='pending' WHERE match_id=? AND weight=0 AND state='reserved'", (match["id"],))
    elif state == "finished":
        winner = match["entry_" + winner_side] if winner_side else None
        loser = match["entry_b" if winner_side == "a" else "entry_a"] if winner_side else None
        conn.execute("UPDATE er_matches SET state='finished',winner=?,loser=?,statistics_json=? WHERE id=?", (winner, loser, encode(stats), match["id"]))
        conn.execute("UPDATE er_projects SET state='not_required' WHERE match_id=? AND state IN ('pending','reserved')", (match["id"],))
    return {"match_id": match["id"]}
