"""人员角色、登录、项目阵容与锁定，不依赖Flask会话。"""
from werkzeug.security import check_password_hash, generate_password_hash

from event_core.execution import project_slots
from .errors import EventError, LineupError
from .store import identifier, encode, decode, one, rows


def require_admin(actor):
    if not actor.get("admin"):
        raise EventError("此操作需要赛事组织者权限。", 403)


def require_referee(actor):
    if "referee" not in actor.get("roles", []):
        raise EventError("只有配置指定的裁判候选人可以执裁。", 403)


def resolve_actor(conn, event_id, person_id=None, admin=False):
    if admin:
        return {"id": "admin", "admin": True, "roles": ["admin"]}
    person = one(conn, "SELECT * FROM er_people WHERE id=? AND event_id=?", (person_id, event_id))
    if not person:
        raise EventError("请先登录本赛事身份。", 401)
    return {"id": person["id"], "name": person["name"], "entry_id": person["entry_id"], "roles": decode(person["roles_json"])}


def create_people(conn, event_id, config, roster):
    initial_hash = generate_password_hash("1234", method="pbkdf2:sha256:120000")
    known = {}
    def person(name, role, entry_id=None):
        if name not in known:
            known[name] = {"id": identifier(), "roles": [], "entry_id": entry_id}
        record = known[name]
        if role not in record["roles"]:
            record["roles"].append(role)
        if entry_id:
            record["entry_id"] = entry_id
    for unit in roster["units"]:
        entry_id = identifier()
        members = unit["all_members"] if roster["mode"] == "team" else [unit]
        conn.execute("INSERT INTO er_entries(id,event_id,name,members_json,captain) VALUES(?,?,?,?,?)",
                     (entry_id, event_id, unit["name"], encode(members), unit.get("captain")))
        for member in members:
            person(member["name"], "player", entry_id)
            if roster["mode"] == "team" and member["name"] == unit["captain"]:
                person(member["name"], "captain", entry_id)
            if config["referee_source"] == "由参赛选手作为裁判":
                person(member["name"], "referee", entry_id)
    if config["referee_source"] == "单独设置裁判":
        for name in config["referees"]:
            person(name, "referee")
    for name, record in known.items():
        conn.execute("INSERT INTO er_people VALUES(?,?,?,?,?,?)",
                     (record["id"], event_id, name, encode(record["roles"]), record["entry_id"], initial_hash))


def login(conn, event_id, name, pin, allow_spectator=True):
    name, pin = str(name).strip(), str(pin)
    if not name or len(name) > 120 or len(pin) != 4 or not pin.isdigit():
        raise EventError("请填写姓名及4位数字验证码。", 400)
    person = one(conn, "SELECT * FROM er_people WHERE event_id=? AND name=?", (event_id, name))
    if not person:
        if not allow_spectator:
            raise EventError("姓名不在本赛事名单中。", 403)
        person_id = identifier()
        conn.execute("INSERT INTO er_people VALUES(?,?,?,?,NULL,?)", (person_id, event_id, name,
                     encode(["spectator"]), generate_password_hash(pin, method="pbkdf2:sha256:120000")))
        return person_id
    if not check_password_hash(person["pin_hash"], pin):
        raise EventError("姓名或验证码错误。", 403)
    return person["id"]


def validate_entry_lineup(conn, match, entry_id, rules):
    from .replacements import ReplacementHistory
    history = ReplacementHistory(conn, match['event_id'])
    entry = one(conn, "SELECT * FROM er_entries WHERE id=? AND event_id=?", (entry_id, match["event_id"]))
    members = {m["name"]: m for m in decode(entry["members_json"])}
    side = "a" if match["entry_a"] == entry_id else "b"
    appearances, issues = {}, []
    for project in rows(conn, "SELECT * FROM er_projects WHERE match_id=? ORDER BY sequence", (match["id"],)):
        lineup = [history.current(name, entry_id) for name in decode(project["lineup_" + side + "_json"], [])]
        requirements = project_slots(project["kind"])
        problems = []
        if len(lineup) != len(requirements):
            problems.append("需要%d人，当前安排%d人" % (len(requirements), len(lineup)))
        unknown = [name or "未选择队员" for name in lineup if name not in members]
        if unknown:
            problems.append("不在本队名单中：" + "、".join(unknown))
        if len(set(lineup)) != len(lineup):
            problems.append("同一项目重复安排了同一名队员")
        if problems:
            issues.append({"message": "%s第%d项（%s）：%s。" % (entry["name"], project["sequence"], project["kind"], "；".join(problems)),
                           "projects": [project["sequence"]], "names": lineup})
        actual = [members[name].get("gender") for name in lineup if name in members]
        if not problems and any(gender for gender in requirements):
            if sorted(actual, key=str) != sorted(requirements, key=str):
                issues.append({"message": "第%d项（%s）：%s的性别搭配与项目要求不符。" % (project["sequence"], project["kind"], "、".join(lineup)),
                               "projects": [project["sequence"]], "names": lineup})
        for name in dict.fromkeys(lineup):
            if name in members:
                appearances.setdefault(name, []).append(project["sequence"])
    limit = rules.get("team_player_rules.max_appearances", 0)
    for name, sequences in appearances.items():
        if limit and len(sequences) > limit:
            issues.append({"message": "%s：本场已安排%d次（第%s项），每人每场最多%d次，超出%d次；次数包含加赛预留项目，请减少该队员的安排。" %
                           (name, len(sequences), "、".join(map(str, sequences)), limit, len(sequences) - limit),
                           "projects": sequences, "names": [name], "count": len(sequences), "limit": limit})
    if issues:
        raise LineupError(issues)


def batch_lineup_available(match, projects, started=False):
    """批量发布只处理完整、尚未开赛的实际对阵。"""
    return (match['state'] == 'ready' and not started and bool(projects)
            and all(p['state'] in ('pending', 'reserved') for p in projects))


def save_lineup(conn, event, actor, match, rules, entry_id, assignments):
    if match["state"] not in ("ready", "running"):
        raise EventError("本场已结束或尚未确定参赛双方。")
    if entry_id not in (match["entry_a"], match["entry_b"]):
        raise EventError("参赛方不属于本场比赛。", 400)
    can_captain = actor.get("entry_id") == entry_id and "captain" in actor.get("roles", [])
    can_ref = ("referee" in actor.get("roles", []) and match["referee_id"] == actor["id"]
               and rules.get("team_player_rules.order_change_by") == "由裁判修改")
    if not (actor.get("admin") or can_captain or can_ref):
        raise EventError("没有本方阵容修改权限。", 403)
    publications = decode(match["publications_json"], [])
    lock = rules.get("lineup_lock", "对应项目开赛后锁定")
    started = one(conn, "SELECT s.id FROM er_sets s JOIN er_projects p ON p.id=s.project_id WHERE p.match_id=? LIMIT 1", (match["id"],))
    if entry_id in publications:
        raise EventError("本队出场安排已发布，人员已锁定；请先撤回本队发布，再修改和保存。")
    if started and lock == "整场对阵开赛后锁定":
        raise EventError("整场对阵已经开赛，人员已锁定。")
    if started and not actor.get("admin"):
        role = "captain" if rules.get("team_player_rules.order_change_by") == "由队长修改" else "referee"
        if role not in actor.get("roles", []) or (role == "captain" and not can_captain) or (role == "referee" and not can_ref):
            raise EventError("赛中改人须由配置指定的角色进行。", 403)
    side = "a" if match["entry_a"] == entry_id else "b"
    projects = rows(conn, "SELECT * FROM er_projects WHERE match_id=? ORDER BY sequence", (match["id"],))
    if not isinstance(assignments, dict):
        raise EventError("阵容须按项目编号提交。", 400)
    valid_keys = {str(p["sequence"]) for p in projects}
    if set(map(str, assignments)) - valid_keys:
        raise EventError("阵容包含不存在的项目编号。", 400)
    for project in projects:
        key = str(project["sequence"])
        if key not in assignments:
            continue
        selected = assignments[key]
        if not isinstance(selected, list) or any(not isinstance(name, str) for name in selected):
            raise EventError("每项阵容须为姓名数组。", 400)
        previous = decode(project["lineup_" + side + "_json"], [])
        if selected == previous:
            continue
        if project["state"] not in ("pending", "reserved"):
            raise EventError("已经开赛或结束的项目不能改人。")
        conn.execute("UPDATE er_projects SET lineup_" + side + "_json=? WHERE id=?", (encode(selected), project["id"]))
    validate_entry_lineup(conn, match, entry_id, rules)
    if entry_id in publications:
        publications.remove(entry_id)
    conn.execute("UPDATE er_matches SET publications_json=? WHERE id=?", (encode(publications), match["id"]))
