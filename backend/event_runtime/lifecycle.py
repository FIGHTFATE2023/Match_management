"""创建赛事、录入名单与阶段编排。不会写入任何旧比赛表。"""
from random import SystemRandom

from . import planning, ranking
from .access import create_people, require_admin
from .config import parse_config, validate_roster
from .context import stage_context
from .errors import EventError
from .store import identifier, now, encode, decode, one, rows, audit


def import_event(conn, content, new_instance=False):
    config, digest = parse_config(content)
    existing = one(conn, "SELECT id FROM er_events WHERE config_hash=? ORDER BY created_at DESC LIMIT 1", (digest,))
    if existing and not new_instance:
        conn.execute("UPDATE er_events SET active=0")
        conn.execute("UPDATE er_events SET active=1 WHERE id=?", (existing["id"],))
        return {"event_id": existing["id"], "created": False}
    event_id = identifier()
    conn.execute("UPDATE er_events SET active=0")
    conn.execute("INSERT INTO er_events(id,name,config_json,config_hash,state,active,created_at) VALUES(?,?,?,?,'preparing',1,?)",
                 (event_id, config["name"], encode(config), digest, now()))
    for ordinal, rules in enumerate(config["stages"]):
        conn.execute("INSERT INTO er_stages(id,event_id,ordinal,rules_json) VALUES(?,?,?,?)",
                     (identifier(), event_id, ordinal, encode(rules)))
    if config.get("participants") is not None:
        roster = validate_roster(config, config["participants"])
        conn.execute("UPDATE er_events SET roster_json=? WHERE id=?", (encode(roster), event_id))
        create_people(conn, event_id, config, roster)
    audit(conn, event_id, "admin", "import", {"config_hash": digest})
    return {"event_id": event_id, "created": True}


def attach_roster(conn, event, actor, payload):
    require_admin(actor)
    if event["roster_json"]:
        raise EventError("本赛事已导入名单；替换规则或名单请从配置器另建赛事实例。")
    roster = validate_roster(event["config"], payload.get("roster"))
    create_people(conn, event["id"], event["config"], roster)
    conn.execute("UPDATE er_events SET roster_json=? WHERE id=?", (encode(roster), event["id"]))


def input_entries(conn, event, stage, rules):
    if stage["ordinal"] == 0:
        return [row["id"] for row in rows(conn, "SELECT id FROM er_entries WHERE event_id=? ORDER BY rowid", (event["id"],))], None
    previous = one(conn, "SELECT * FROM er_stages WHERE event_id=? AND ordinal=?", (event["id"], stage["ordinal"] - 1))
    if previous["state"] != "finished":
        raise EventError("请先完成上一阶段并解决同分排名。")
    result = decode(previous["results_json"])
    if rules["stage_type"] == planning.PLACEMENT:
        source = rules["placement_source"]
        if source == "上一阶段半决赛负者（争季军）":
            entries = result.get("semifinal_losers", [])
            if len(entries) != 2:
                raise EventError("前阶段没有两名实际半决赛负者，不能用轮空制造排位者。")
        elif source == "上一阶段四分之一决赛负者（争第5至8名）":
            entries = result.get("quarterfinal_losers", [])
            if len(entries) != 4:
                raise EventError("前阶段没有四名实际四分之一决赛负者。")
        else:
            entries = result["qualified"]
    else:
        entries = result["qualified"]
    return list(entries), result


def prepare_stage(conn, event, actor, payload):
    require_admin(actor)
    if not event["roster_json"]:
        raise EventError("请先补齐与配置数量一致的实际名单。")
    stage, rules = stage_context(conn, event["id"], payload.get("stage_id"))
    if stage["state"] not in ("pending", "prepared"):
        raise EventError("本阶段赛程已发布，如需重新编排请先回退本阶段。")
    entries, previous = input_entries(conn, event, stage, rules)
    if len(entries) < 2 or len(set(entries)) != len(entries):
        raise EventError("本阶段需要至少2名不同的实际参赛方。")
    groups, draw = {}, {"lottery": []}
    kind = rules["stage_type"]
    keep_groups = payload.get("keep_groups") == "yes"
    if keep_groups and (kind != planning.RR or stage["state"] != "prepared"):
        raise EventError("仅未发布的循环赛编排可以交换分组位置。")
    if kind == planning.RR:
        count = rules["group_count"] if rules["grouping_method"] == "指定组数" else (len(entries) + rules["players_per_group"] - 1) // rules["players_per_group"]
        if keep_groups:
            original = decode(stage["groups_json"], {})
            supplied = payload.get("groups")
            if payload.get("expected_revision") is None:
                raise EventError("请刷新编排页面后重新保存分组调整。", 400)
            if not isinstance(supplied, dict) or set(supplied) != set(original) or any(
                not isinstance(values, list) or len(values) != len(original[label])
                or any(not isinstance(entry, str) for entry in values)
                for label, values in supplied.items()
            ):
                raise EventError("交换位置须保留原有组别和各组人数。", 400)
            groups = planning.grouped_entries(entries, count, "组织者手动分组", supplied)
        else:
            groups = planning.grouped_entries(entries, count, rules["group_assignment"], payload.get("groups"), payload.get("seeds"))
        from .config import MAX_FIXTURES
        if sum(len(group) * (len(group) - 1) // 2 for group in groups.values()) > MAX_FIXTURES:
            raise EventError("单阶段最多支持10000场对阵，请增加分组或减少规模。")
        specs = planning.round_robin(groups)
        draw["seeds"] = decode(stage["draw_json"], {}).get("seeds", []) if keep_groups else payload.get("seeds", [])
    elif kind in (planning.SE, planning.DE):
        order = planning.draw_entries(entries, rules["draw_size"], rules["draw_method"], payload.get("slots"),
                                      (previous or {}).get("origins"), rules.get("avoidance_rules.knockout"),
                                      previous=previous)
        needed = rules.get("knockout_qualifiers", 1)
        following = event["config"]["stages"][stage["ordinal"] + 1:stage["ordinal"] + 2]
        if following and following[0]["stage_type"] == planning.PLACEMENT:
            needed = 8 if "四分之一" in following[0]["placement_source"] else 4
        elif rules.get("third_place_match") == "增设三、四名决赛":
            needed = 4
        if needed > 1:
            width = len(order) // needed
            if not width or any(not any(order[i:i + width]) for i in range(0, len(order), width)):
                raise EventError("此签位分布不能保证所需名次或实际负者完整，请均匀安排轮空。")
        draw["slots"] = order
        specs = planning.knockout(order, kind == planning.DE,
                                  rules.get("third_place_match") == "增设三、四名决赛",
                                  rules.get("grand_final_reset", "").startswith("启用"))
    else:
        order = list(entries)
        lottery = list(entries)
        SystemRandom().shuffle(lottery)
        draw["lottery"] = lottery
        if rules.get("placement_seeding") == "小组名次→胜率→净胜分率→抽签":
            source_rows = [r for r in previous.get("group_rows", []) if r["entry"] in entries]
            ordered, _ = ranking.cross_rank(source_rows, "胜率", lottery, True)
            order = [r["entry"] for r in ordered]
        elif rules.get("placement_seeding") == "抽签确定种子顺序":
            order = lottery
        elif previous:
            positions = {row["entry"]: i for i, row in enumerate(previous["rows"])}
            order.sort(key=lambda entry: positions.get(entry, 0))
        draw["slots"] = order
        start_rank = 5 if "第5至8" in rules["placement_source"] else 3 if "半决赛负者" in rules["placement_source"] else 1
        draw["start_rank"] = start_rank
        specs = planning.placement(order, rules["placement_format"].startswith("四人"), start_rank)
    from .config import MAX_FIXTURES
    if len(specs) > MAX_FIXTURES:
        raise EventError("单阶段最多支持10000场对阵，请增加分组或减少规模。")
    if stage["state"] == "prepared":
        # 发布前允许反复调整编排：清空旧对阵后按新设置重建；已有比分或裁定结果时禁止覆盖。
        if one(conn, "SELECT z.id FROM er_sets z JOIN er_projects p ON p.id=z.project_id JOIN er_matches m ON m.id=p.match_id WHERE m.stage_id=? LIMIT 1", (stage["id"],)) or \
           one(conn, "SELECT id FROM er_matches WHERE stage_id=? AND (state IN ('running','finished') OR winner IS NOT NULL OR loser IS NOT NULL) LIMIT 1", (stage["id"],)):
            raise EventError("本阶段已有开赛或成绩记录，不能重新编排；如需调整请先回退本阶段。")
        conn.execute("DELETE FROM er_sets WHERE project_id IN (SELECT p.id FROM er_projects p JOIN er_matches m ON m.id=p.match_id WHERE m.stage_id=?)", (stage["id"],))
        conn.execute("DELETE FROM er_projects WHERE match_id IN (SELECT id FROM er_matches WHERE stage_id=?)", (stage["id"],))
        conn.execute("DELETE FROM er_matches WHERE stage_id=?", (stage["id"],))
    conn.execute("UPDATE er_stages SET entries_json=?,groups_json=?,draw_json=?,state='prepared' WHERE id=?",
                 (encode(entries), encode(groups), encode(draw), stage["id"]))
    for spec in specs:
        conn.execute("INSERT INTO er_matches(id,event_id,stage_id,round_no,bracket,slot_no,purpose,source_a_json,source_b_json) VALUES(?,?,?,?,?,?,?,?,?)",
                     (spec["id"], event["id"], stage["id"], spec["round"], spec["bracket"], spec["slot"], spec["purpose"], encode(spec["a"]), encode(spec["b"])))
        for i, game in enumerate(rules["games"], 1):
            weight = rules.get("last_weight", 1) if i == len(rules["games"]) else 1
            conn.execute("INSERT INTO er_projects(id,match_id,sequence,kind,weight) VALUES(?,?,?,?,?)", (identifier(), spec["id"], i, game["type"], weight))
        if "team_tiebreak_event" in rules:
            conn.execute("INSERT INTO er_projects(id,match_id,sequence,kind,weight,state) VALUES(?,?,?,?,0,'reserved')",
                         (identifier(), spec["id"], len(rules["games"]) + 1, rules["team_tiebreak_event"]))
    if planning.automatic_knockout(rules):
        publish_stage(conn, event, actor, {'stage_id': stage['id']})
        return {'auto_published': True, 'message': '已按规则生成并发布本阶段赛程。'}


def publish_stage(conn, event, actor, payload):
    require_admin(actor)
    stage, rules = stage_context(conn, event["id"], payload.get("stage_id"))
    draw = decode(stage['draw_json'], {})
    if stage['state'] == 'active' and draw.get('auto_published'):
        return {'auto_published': True, 'message': '本阶段已自动发布。'}
    if stage["state"] != "prepared":
        raise EventError("请先生成并核对阶段编排。")
    conn.execute("UPDATE er_stages SET state='active' WHERE id=?", (stage["id"],))
    conn.execute("UPDATE er_events SET state='running' WHERE id=?", (event["id"],))
    if planning.automatic_knockout(rules):
        draw.pop('automatic_error', None)
        draw['auto_published'] = True
        conn.execute('UPDATE er_stages SET draw_json=? WHERE id=?', (encode(draw), stage['id']))


def advance_stages(conn, event, actor, payload):
    """显式补齐启用自动发布策略前已经就绪的阶段，查询页面不写入数据。"""
    require_admin(actor)


def resolve_matches(conn, event_id):
    for _ in range(64):
        changed = False
        for match in rows(conn, "SELECT * FROM er_matches WHERE event_id=? AND state='waiting' ORDER BY rowid", (event_id,)):
            sides = []
            for source in (decode(match["source_a_json"]), decode(match["source_b_json"])):
                if "entry" in source:
                    sides.append((True, source["entry"]))
                else:
                    key = "winner" if "winner" in source else "loser"
                    previous = one(conn, "SELECT * FROM er_matches WHERE id=? AND event_id=?", (source[key], event_id))
                    ready = previous and previous["state"] in ("finished", "bye", "not_required", "void")
                    sides.append((bool(ready), previous[key] if ready else None))
            if not all(ready for ready, _ in sides):
                continue
            a, b = sides[0][1], sides[1][1]
            state, winner, loser = "ready", None, None
            if match["purpose"] == "reset":
                source = decode(match["source_a_json"])
                previous = one(conn, "SELECT * FROM er_matches WHERE id=?", (source["winner"],))
                if previous["winner"] == previous["entry_a"]:
                    state, winner, loser = "not_required", previous["winner"], previous["loser"]
            if state == "ready" and (not a or not b):
                state, winner = "bye", a or b
            conn.execute("UPDATE er_matches SET entry_a=?,entry_b=?,state=?,winner=?,loser=? WHERE id=?", (a, b, state, winner, loser, match["id"]))
            if state != "ready":
                conn.execute("UPDATE er_projects SET state='not_required' WHERE match_id=?", (match["id"],))
            else:
                event = one(conn, "SELECT config_json FROM er_events WHERE id=?", (event_id,))
                if "团体" not in decode(event["config_json"])["tournament_mode"]:
                    for side, entry_id in (("a", a), ("b", b)):
                        entry = one(conn, "SELECT name FROM er_entries WHERE id=?", (entry_id,))
                        conn.execute("UPDATE er_projects SET lineup_" + side + "_json=? WHERE match_id=?", (encode([entry["name"]]), match["id"]))
                    conn.execute("UPDATE er_matches SET publications_json=? WHERE id=?", (encode([a, b]), match["id"]))
                stage = one(conn, "SELECT rules_json,draw_json FROM er_stages WHERE id=?", (match["stage_id"],))
                withdrawn = decode(stage["draw_json"], {}).get("withdrawn", [])
                if a in withdrawn or b in withdrawn:
                    if a in withdrawn and b in withdrawn:
                        conn.execute("UPDATE er_matches SET state='void',result_kind='withdrawn' WHERE id=?", (match["id"],))
                        conn.execute("UPDATE er_projects SET state='void' WHERE match_id=?", (match["id"],))
                    else:
                        from .exceptions import adjudicate
                        resolved = one(conn, "SELECT * FROM er_matches WHERE id=?", (match["id"],))
                        config = decode(event["config_json"])
                        adjudicate(conn, resolved, decode(stage["rules_json"]), b if a in withdrawn else a, config["forfeit_stats"], "withdrawn")
            changed = True
        if not changed:
            break
