"""阶段结果、晋级绑定、附加排位继承与结束就绪判定。"""
from collections import Counter
from random import SystemRandom

from . import planning, ranking
from .access import require_admin
from .context import event_context, stage_context
from .errors import EventError
from .lifecycle import resolve_matches, prepare_stage, publish_stage
from .store import one, rows, encode, decode, audit

from .visibility import RESOLVED


def calculate_stage(conn, stage, rules):
    matches = rows(conn, "SELECT * FROM er_matches WHERE stage_id=? ORDER BY rowid", (stage["id"],))
    entries = decode(stage["entries_json"], [])
    draw = decode(stage["draw_json"], {})
    lottery = draw.get("lottery", [])
    result = {"rows": [], "qualified": [], "ties": [], "origins": {}, "group_rows": [],
              "semifinal_losers": [], "quarterfinal_losers": []}
    kind = rules["stage_type"]
    if kind in (planning.SE, planning.DE) and rules.get("knockout_finish") == "剩余N名即结束并全部晋级":
        losses = Counter(match["loser"] for match in matches if match["state"] == "finished" and match["loser"])
        threshold = 2 if kind == planning.DE else 1
        remaining = [entry for entry in entries if losses[entry] < threshold and entry not in draw.get("withdrawn", [])]
        if len(remaining) == rules["knockout_qualifiers"]:
            conn.execute("UPDATE er_matches SET state='not_required' WHERE stage_id=? AND state IN ('waiting','ready','running')", (stage["id"],))
            conn.execute("UPDATE er_sets SET state='void',version=version+1 WHERE state='running' AND project_id IN (SELECT p.id FROM er_projects p JOIN er_matches m ON m.id=p.match_id WHERE m.stage_id=? AND m.state='not_required')", (stage["id"],))
            conn.execute("UPDATE er_projects SET state='not_required' WHERE state IN ('pending','reserved','running') AND match_id IN (SELECT id FROM er_matches WHERE stage_id=? AND state='not_required')", (stage["id"],))
            result["rows"] = [{"entry": entry, "rank": None} for entry in remaining]
            result["qualified"] = remaining
            result["kind"] = "qualifiers"
            return result
    if any(match["state"] not in RESOLVED for match in matches):
        return None
    if kind == planning.RR:
        groups = decode(stage["groups_json"], {})
        ties = []
        for name, members in groups.items():
            group_matches = [match for match in matches if match["bracket"] == name]
            ranked, tied = ranking.ranked(members, group_matches, rules, lottery)
            ties.extend(tied)
            for row in ranked:
                row.update(group=name, group_rank=row["rank"])
                result["origins"][row["entry"]] = {"group": name, "rank": row["rank"]}
            result["group_rows"].extend(ranked)
        if "advancement_count" in rules:
            q = rules["advancement_count"]
            withdrawn = draw.get("withdrawn", [])
            if any(len([entry for entry in group if entry not in withdrawn]) < q for group in groups.values()):
                result["error"] = "退赛后小组人数不足以产生配置要求的出线名额。"
            result["rows"] = result["group_rows"]
            for name in groups:
                eligible = [row for row in result["rows"] if row["group"] == name and row["entry"] not in withdrawn]
                result["qualified"].extend(row["entry"] for row in eligible[:q])
            result["ties"] = ties
        elif len(groups) > 1:
            result["rows"], result["ties"] = ranking.cross_rank(result["group_rows"], rules["cross_group_ranking"], lottery)
        else:
            result["rows"], result["ties"] = result["group_rows"], ties
    elif kind in (planning.SE, planning.DE):
        result["rows"] = ranking.knockout_results(entries, matches, kind == planning.DE)
        if not result["rows"]:
            result["error"] = "尚未产生有效最终胜者，请检查退赛或取消对局。"
        result["semifinal_losers"] = ranking.round_losers(matches, 4)
        result["quarterfinal_losers"] = ranking.round_losers(matches, 8)
        if "knockout_qualifiers" in rules:
            q = rules["knockout_qualifiers"]
            result["qualified"] = [row["entry"] for row in result["rows"] if row["rank"] <= q]
            if len(result["qualified"]) != q:
                result["error"] = "实际名次边界不能唯一选出前%d名，不得截断并列名次。" % q
        else:
            result["qualified"] = [row["entry"] for row in result["rows"]]
    else:
        for match in matches:
            if match["purpose"].startswith("rank_") and match["state"] == "finished":
                rank = int(match["purpose"].split("_")[1])
                result["rows"].extend([{"entry": match["winner"], "rank": rank}, {"entry": match["loser"], "rank": rank + 1}])
        placed = {row["entry"] for row in result["rows"]}
        order = draw.get("slots", entries)
        for i, entry in enumerate(order):
            if entry not in placed:
                result["rows"].append({"entry": entry, "rank": draw.get("start_rank", 1) + i})
        if "负者" in rules["placement_source"]:
            previous = one(conn, "SELECT results_json FROM er_stages WHERE event_id=? AND ordinal=?", (stage["event_id"], stage["ordinal"] - 1))
            result["rows"].extend(row for row in decode(previous["results_json"])["rows"] if row["entry"] not in entries)
        result["rows"].sort(key=lambda row: row["rank"])
    return result


def advance_event(conn, event_id):
    event = event_context(conn, event_id)
    if event['state'] in ('finalized', 'cancelled'):
        return
    count = conn.execute('SELECT COUNT(*) FROM er_stages WHERE event_id=?', (event_id,)).fetchone()[0]
    for _ in range(count + 1):
        changed = False
        resolve_matches(conn, event_id)
        for stage in rows(conn, "SELECT * FROM er_stages WHERE event_id=? AND state IN ('active','awaiting_draw','blocked') ORDER BY ordinal", (event_id,)):
            rules = decode(stage["rules_json"])
            result = calculate_stage(conn, stage, rules)
            if result is None:
                continue
            state = "blocked" if result.get("error") else "awaiting_draw" if result["ties"] else "finished"
            conn.execute("UPDATE er_stages SET state=?,results_json=? WHERE id=?", (state, encode(result), stage["id"]))
            changed |= state != stage['state']
        for stage in rows(conn, "SELECT * FROM er_stages WHERE event_id=? AND ordinal>0 AND state IN ('pending','prepared') ORDER BY ordinal", (event_id,)):
            rules = decode(stage['rules_json'])
            if not planning.automatic_knockout(rules):
                continue
            previous = one(conn, 'SELECT state FROM er_stages WHERE event_id=? AND ordinal=?', (event_id,stage['ordinal']-1))
            if previous['state'] != 'finished':
                continue
            # 签位约束失败不能撤销上一阶段刚刚确认的小局和成绩。
            conn.execute('SAVEPOINT automatic_stage')
            try:
                system = {'id':'system','admin':True,'roles':['admin']}
                if stage['state'] == 'prepared':
                    publish_stage(conn,event,system,{'stage_id':stage['id']})
                else:
                    prepare_stage(conn,event,system,{'stage_id':stage['id']})
                audit(conn,event_id,'system','auto_publish_stage',{'stage_id':stage['id'],'draw_method':rules['draw_method']})
                changed = True
            except EventError as error:
                conn.execute('ROLLBACK TO automatic_stage')
                draw = decode(stage['draw_json'], {})
                if draw.get('automatic_error') != str(error):
                    draw['automatic_error'] = str(error)
                    conn.execute('UPDATE er_stages SET draw_json=? WHERE id=?', (encode(draw),stage['id']))
                    audit(conn,event_id,'system','auto_publish_stage_failed',{'stage_id':stage['id'],'error':str(error)})
            finally:
                conn.execute('RELEASE automatic_stage')
        if not changed:
            break
    stages = rows(conn, "SELECT state FROM er_stages WHERE event_id=?", (event_id,))
    if stages and all(stage["state"] == "finished" for stage in stages):
        conn.execute("UPDATE er_events SET state='awaiting_confirmation' WHERE id=? AND state NOT IN ('finalized','cancelled')", (event_id,))


def resolve_ties(conn, event, actor, payload):
    require_admin(actor)
    stage, _ = stage_context(conn, event["id"], payload.get("stage_id"))
    if stage["state"] != "awaiting_draw":
        raise EventError("该阶段没有待抽签的同分集合。")
    order = payload.get("order")
    entries = decode(stage["entries_json"])
    if order is None:
        order = list(entries)
        SystemRandom().shuffle(order)
    if not isinstance(order, list) or Counter(order) != Counter(entries):
        raise EventError("抽签顺序必须完整、不重复地包含本阶段参赛者。", 400)
    draw = decode(stage["draw_json"], {})
    draw["lottery"] = order
    conn.execute("UPDATE er_stages SET draw_json=?,state='active' WHERE id=?", (encode(draw), stage["id"]))
