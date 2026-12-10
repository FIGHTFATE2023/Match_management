"""只读视图组装：不泄露验证码哈希，不在查看页面时生成赛程。"""
import json
from collections import defaultdict
from event_core.dependencies import team_tie_possible
from event_core.execution import project_slots
from . import access, closing, guessing, ranking, scoring, presentation, knockout_display, celebration, planning, live
from .visibility import RESOLVED, arrangements_complete
from .store import rows, decode
from .config import is_chase
from .exceptions import walkover_referee
from .guide import build_guide
from .replacements import ReplacementHistory


def group_by(items, key):
    grouped = defaultdict(list)
    for item in items:
        grouped[item[key]].append(item)
    return grouped


def bracket_label(bracket):
    """淘汰签表的领域标识；循环组名称由实际分组结果覆盖。"""
    return {"W": "胜者组", "L": "败者组", "F": "总决赛", "P": "排位赛"}.get(bracket, bracket + "组")


def source_label(source, names, matches):
    if "entry" in source:
        return names.get(source["entry"], "轮空")
    kind = "winner" if "winner" in source else "loser"
    previous = matches.get(source[kind])
    if not previous:
        return "待定"
    bracket = bracket_label(previous["bracket"])
    return "%s第%d轮第%d场%s" % (bracket, previous["round_no"], previous["slot_no"], "胜者" if kind == "winner" else "负者")


def configured_schedule_kinds(config):
    """从正式赛制快照提取项目，包含尚未编排的阶段及生效的加赛项目。"""
    kinds = []
    for rules in config["stages"]:
        kinds.extend(game["type"] for game in rules["games"])
        # 正式配置已清理不适用的选项，与编排创建加赛项目的条件一致。
        if rules.get("team_tiebreak_event"):
            kinds.append(rules["team_tiebreak_event"])
    return list(dict.fromkeys(kinds))


def project_started(project, sets=None):
    """开赛阵容永久公开；裁定作废的项目仍保留其中已完成的小局。"""
    return project["state"] in ("running", "finished") or any(
        score_set["state"] == "finished" for score_set in (project.get("sets", []) if sets is None else sets))


def schedule_match(match, referee_names, group_label=None, group_id="", started_only=False):
    """公开赛程单独投影；即使是本队队长，也不在赛程中回显未发布阵容。"""
    public = (match["lineups_public"] or match["state"] in ("bye", "not_required", "void")
              or (match["state"] == "finished" and match["result_kind"] != "played"))
    result = {key: match[key] for key in ("id", "entry_a", "entry_b", "label_a", "label_b", "round_no", "slot_no", "bracket", "state")}
    result.update(bracket_label=group_label or bracket_label(match["bracket"]), group_id=group_id,
                  details_public=bool(public), published_a=match["entry_a"] in match["published"],
                  published_b=match["entry_b"] in match["published"],
                  kinds=list(dict.fromkeys(p["kind"] for p in match["projects"])), projects=[])
    if public:
        result.update(court=match["court_input"], referee=referee_names.get(match["referee_id"], ""),
                      winner=match["winner"], result_kind=match["result_kind"], result_reason=match["result_reason"])
        for project in match["projects"]:
            if started_only and not project_started(project):
                continue
            item = {key: project[key] for key in ("id", "sequence", "kind", "state", "weight", "lineup_a", "lineup_b", "court", "referee", "display_lineup_a", "display_lineup_b", "label_a", "label_b")}
            item["lineups_public"] = all(entry in match["published"] for entry in (match["entry_a"], match["entry_b"])) or project_started(project)
            if not item["lineups_public"]:
                item["lineup_a"], item["lineup_b"] = [], []
                item['display_lineup_a'], item['display_lineup_b'] = [], []
            item["sets"] = [{key: score_set[key] for key in ("number", "state", "score_a", "score_b", "start_a", "start_b", "gain_a", "gain_b", "rallies", "label_a", "label_b", "break_started_at")} for score_set in project["sets"]]
            item["score_display"] = {**project["score_display"], "current": next((score_set for score_set in reversed(item["sets"]) if score_set["state"] == "running"), item["sets"][-1] if item["sets"] else None)}
            result["projects"].append(item)
    return result


def schedule_groups(stage, names, referee_names):
    """组内逐场公开；撤回仅隐藏该场未开赛项目，保留其他已发布对阵。"""
    groups = []
    for key, members in stage["groups"].items():
        matches = [match for match in stage["matches"] if match["bracket"] == key]
        if not matches:
            continue
        teams = []
        for entry in members:
            own = [match for match in matches if entry in (match["entry_a"], match["entry_b"])]
            published = sum(entry in match["published"] for match in own)
            # 已发布的记录始终计入进度；弃权、作废等已处理场次不再等待发布。
            exempt = sum(entry not in match["published"] and match["state"] in RESOLVED for match in own)
            teams.append({"id": entry, "name": names.get(entry, ""), "published": published,
                          "total": len(own), "exempt": exempt, "complete": published + exempt == len(own)})
        complete = all(arrangements_complete(match) for match in matches)
        group_id = stage["id"] + ":" + key
        groups.append({"id": group_id, "key": key, "label": key + "组", "teams": teams, "complete": complete,
                       "completed_count": sum(team["complete"] for team in teams),
                       "match_count": len(matches),
                       "kinds": list(dict.fromkeys(project["kind"] for match in matches for project in match["projects"])),
                       "matches": [schedule_match(match, referee_names, key + "组", group_id, started_only=not arrangements_complete(match))
                                   for match in matches if arrangements_complete(match) or match["state"] in ("running", "finished")
                                   or any(project_started(project) for project in match["projects"])]})
    return groups


def event_view(conn, event, actor=None):
    actor = actor or {"roles": []}
    config = event["config"]
    history = ReplacementHistory(conn, event['id'])
    actor['replacement'] = history.notice(actor.get('id'))
    entries = rows(conn, "SELECT id,name,members_json,captain FROM er_entries WHERE event_id=? ORDER BY rowid", (event["id"],))
    for entry in entries:
        visible = actor.get("admin") or "referee" in actor.get("roles", []) or not actor.get("entry_id") or actor.get("entry_id") == entry["id"]
        entry["members"] = decode(entry.pop("members_json")) if visible else []
    names = {entry["id"]: entry["name"] for entry in entries}
    ranking_names = names if '团体' in config['tournament_mode'] else {eid: history.entry_label(eid, name) for eid, name in names.items()}
    entries_by_id = {entry["id"]: entry for entry in entries}
    referee_names = {person["id"]: person["name"] for person in rows(conn, "SELECT id,name FROM er_people WHERE event_id=?", (event["id"],))}
    stages = rows(conn, "SELECT * FROM er_stages WHERE event_id=? ORDER BY ordinal", (event["id"],))
    match_list = rows(conn, "SELECT * FROM er_matches WHERE event_id=? ORDER BY rowid", (event["id"],))
    matches_by_id = {match["id"]: match for match in match_list}
    projects = rows(conn, "SELECT p.* FROM er_projects p JOIN er_matches m ON m.id=p.match_id WHERE m.event_id=? ORDER BY p.sequence", (event["id"],))
    sets = rows(conn, "SELECT z.* FROM er_sets z JOIN er_projects p ON p.id=z.project_id JOIN er_matches m ON m.id=p.match_id WHERE m.event_id=? ORDER BY z.number", (event["id"],))
    points = rows(conn, "SELECT x.set_id,x.side FROM er_points x JOIN er_sets z ON z.id=x.set_id JOIN er_projects p ON p.id=z.project_id JOIN er_matches m ON m.id=p.match_id WHERE m.event_id=? AND x.voided=0 ORDER BY x.sequence", (event["id"],))
    stage_matches = group_by(match_list, "stage_id")
    match_projects = group_by(projects, "match_id")
    project_sets = group_by(sets, "project_id")
    set_points = group_by(points, "set_id")
    project_owners = {project["id"]: project["referee_id"] or matches_by_id[project["match_id"]]["referee_id"] for project in projects}
    referee_busy = any(score_set["state"] == "running" and project_owners[score_set["project_id"]] == actor.get("id") for score_set in sets)
    guesses = decode(event["final_json"], {}).get("guessing") if event["state"] == "finalized" else None
    guesses = guesses or guessing.settlements(conn, event)
    all_guess_records = list(guesses.get("records", []))
    if not actor.get("admin"):
        guesses["records"] = [record for record in guesses.get("records", []) if record.get("person_id") == actor.get("id")]
    player_stats = {}
    for stage in stages:
        stage["rules"] = decode(stage.pop("rules_json"))
        stage['automatic_draw'] = planning.automatic_knockout(stage['rules'])
        stage["preparation_entries"] = []
        stage["preparation_error"] = ""
        if actor.get("admin") and stage["state"] in ("pending", "prepared"):
            from .lifecycle import input_entries
            from .errors import EventError
            try:
                candidates, previous = input_entries(conn, event, stage, stage["rules"])
                if not event["roster_json"]:
                    raise EventError("请先导入参赛名单。")
                if len(candidates) < 2:
                    raise EventError("本阶段需要至少2名实际参赛方。")
                origins = (previous or {}).get("origins", {})
                ranks = {row["entry"]: row.get("rank") for row in (previous or {}).get("rows", [])}
                for candidate in candidates:
                    origin = origins.get(candidate, {})
                    source = ("%s组第%s名" % (origin["group"], origin["rank"]) if origin.get("group")
                              else "上阶段第%s名" % ranks[candidate] if ranks.get(candidate) else "")
                    stage["preparation_entries"].append({"id": candidate, "name": names.get(candidate, ""), "source": source})
            except EventError as exc:
                stage["preparation_error"] = str(exc)
        stage["entries"] = decode(stage.pop("entries_json"))
        stage["groups"] = decode(stage.pop("groups_json"))
        stage["results"] = decode(stage.pop("results_json"), {})
        stage["draw"] = decode(stage.pop("draw_json"), {})
        stage["preparation_pairs"] = []
        stage["preparation_seeds_text"] = ""
        stage["preparation_groups_text"] = ""
        if actor.get("admin") and stage["state"] == "prepared":
            # 发布前保留可修改的编排：把已保存的签位/种子/分组回填到表单，便于调整后再保存。
            slots = list(stage["draw"].get("slots") or [])
            stage["preparation_pairs"] = [{"a": slots[i] if i < len(slots) else None,
                                           "b": slots[i + 1] if i + 1 < len(slots) else None}
                                          for i in range(0, len(slots), 2)]
            stage["preparation_seeds_text"] = "\n".join(
                names.get(entry, "") for entry in (stage["draw"].get("seeds") or []) if entry)
            if stage["groups"]:
                stage["preparation_groups_text"] = json.dumps(
                    {label: [names.get(entry, "") for entry in members] for label, members in stage["groups"].items()},
                    ensure_ascii=False)
        stage["matches"] = stage_matches[stage["id"]] if actor.get("admin") or stage["state"] not in ("pending", "prepared") else []
        if not actor.get("admin") and stage["state"] in ("pending", "prepared"):
            stage["groups"] = {}
            stage["draw"] = {}
        batch_counts = defaultdict(int)
        batch_sources = set()
        batch_projects = {}
        if '团体' in config['tournament_mode'] and stage['state'] == 'active' and event['state'] not in ('finalized', 'cancelled'):
            for candidate in stage['matches']:
                projects_for_match = match_projects[candidate['id']]
                started = any(project_sets[p['id']] for p in projects_for_match)
                if access.batch_lineup_available(candidate, projects_for_match, started):
                    batch_sources.add(candidate['id'])
                    published = decode(candidate['publications_json'], [])
                    for eid in (candidate['entry_a'], candidate['entry_b']):
                        if eid and eid not in published:
                            batch_counts[eid] += 1
                            batch_projects.setdefault(eid, projects_for_match)
        stage['bulk_lineup'] = None
        if 'captain' in actor.get('roles', []) and actor.get('entry_id') in entries_by_id:
            eid = actor['entry_id']
            stage['bulk_lineup'] = {'entry': entries_by_id[eid], 'count': batch_counts[eid],
                'projects': [{'sequence': p['sequence'], 'kind': p['kind'], 'weight': p['weight'],
                              'lineup_size': len(project_slots(p['kind'])), 'state': 'pending', 'lineup_a': []}
                             for p in batch_projects.get(eid, [])]}
        for match in stage["matches"]:
            match["projects"] = match_projects[match["id"]]
            match["published"] = decode(match.pop("publications_json"), [])
            match["stats"] = decode(match.pop("statistics_json"), {})
            match["source_a"] = decode(match.pop("source_a_json"))
            match["source_b"] = decode(match.pop("source_b_json"))
            match["label_a"] = names.get(match["entry_a"]) or source_label(match["source_a"], names, matches_by_id)
            match["label_b"] = names.get(match["entry_b"]) or source_label(match["source_b"], names, matches_by_id)
            if '团体' not in config['tournament_mode'] and match['state'] in ('finished', 'bye'):
                for side in ('a', 'b'):
                    match['label_' + side] = ranking_names.get(match['entry_' + side], match['label_' + side])
            match["bracket_label"] = match["bracket"] + "组" if match["bracket"] in stage["groups"] else bracket_label(match["bracket"])
            match["can_score"] = "referee" in actor.get("roles", []) and match["referee_id"] == actor.get("id") and stage["state"] == "active" and event["state"] not in ("finalized", "cancelled")
            match["can_claim"] = "referee" in actor.get("roles", []) and stage["state"] == "active" and event["state"] not in ("finalized", "cancelled") and match["state"] in ("ready", "running") and (not match["referee_id"] or match["referee_id"] == actor.get("id"))
            adjudicator = walkover_referee(match, match["projects"])
            match["can_adjudicate"] = bool(config["walkover"].startswith("裁判") and stage["state"] == "active"
                and match["state"] in ("ready", "running") and event["state"] not in ("finalized", "cancelled")
                and (actor.get("admin") or ("referee" in actor.get("roles", []) and (not adjudicator or adjudicator == actor.get("id")))))
            match["adjudication_court"] = match["court_input"] or next(
                (project["court_input"] for project in reversed(match["projects"]) if project["court_input"]), "")
            match["is_mine"] = bool(actor.get("entry_id") and actor["entry_id"] in (match["entry_a"], match["entry_b"]))
            match["lineups_public"] = all(entry in match["published"] for entry in (match["entry_a"], match["entry_b"])) or match["state"] in ("running", "finished")
            match["lineup_sides"] = []
            for side in ("a", "b"):
                entry = entries_by_id.get(match["entry_" + side])
                if not entry:
                    continue
                can_captain = "captain" in actor.get("roles", []) and actor.get("entry_id") == entry["id"]
                can_ref = match["can_score"] and stage["rules"].get("team_player_rules.order_change_by") == "由裁判修改"
                started = any(project_sets[project["id"]] for project in match["projects"])
                lock = stage["rules"].get("lineup_lock")
                locked = entry["id"] in match["published"] or (lock == "整场对阵开赛后锁定" and started)
                available = event["state"] not in ("finalized", "cancelled") and stage["state"] == "active" and match["state"] in ("ready", "running")
                change_role = can_captain and (not started or stage["rules"].get("team_player_rules.order_change_by") == "由队长修改")
                editable = available and not locked and any(p["state"] in ("pending", "reserved") for p in match["projects"]) and (actor.get("admin") or change_role or can_ref)
                withdrawable = available and entry["id"] in match["published"] and (actor.get("admin") or can_captain) and not (started and lock in ("整场对阵开赛后锁定", "阵容发布后锁定")) and any(p["state"] in ("pending", "reserved") for p in match["projects"])
                match["lineup_sides"].append({"side": side, "entry": entry, "editable": bool(editable), "publishable": bool(available and (actor.get("admin") or can_captain) and entry["id"] not in match["published"]), "withdrawable": bool(withdrawable),
                                             "bulk_publish_count": batch_counts[entry['id']] if match['id'] in batch_sources and (actor.get('admin') or can_captain) else 0})
            for project in match["projects"]:
                project["lineup_size"] = len(project_slots(project["kind"]))
                project["lineup_a"] = decode(project.pop("lineup_a_json"), [])
                project["lineup_b"] = decode(project.pop("lineup_b_json"), [])
                for side in ("a", "b"):
                    public_lineup = all(entry in match["published"] for entry in (match["entry_a"], match["entry_b"])) or project_started(project, project_sets[project["id"]])
                    visible = actor.get("admin") or match["can_score"] or public_lineup or actor.get("entry_id") == match["entry_" + side]
                    project["lineup_" + side + "_visible"] = bool(visible)
                    if not visible:
                        project["lineup_" + side] = []
                    lineup = project['lineup_' + side]
                    project['display_lineup_' + side] = [history.label(n, match['entry_' + side]) if project['state'] == 'finished'
                                                        else history.current(n, match['entry_' + side]) for n in lineup]
                    project['label_' + side] = match['label_' + side]
                    if '团体' not in config['tournament_mode'] and project['state'] == 'finished' and lineup:
                        project['label_' + side] = history.label(lineup[0], match['entry_' + side])
                project["sets"] = project_sets[project["id"]]
                project["court"] = project["court_input"] or (match["court_input"] if project["sets"] else "")
                project["referee"] = referee_names.get(project_owners[project["id"]], "") if project["sets"] else ""
                project["can_score"] = bool("referee" in actor.get("roles", []) and project_owners[project["id"]] == actor.get("id")
                                            and stage["state"] == "active" and match["state"] == "running" and event["state"] not in ("finalized", "cancelled"))
                previous_done = all(p["state"] in ("finished", "not_required") for p in match["projects"] if p["sequence"] < project["sequence"])
                resuming = project["state"] == "running" and project["sets"] and all(s["state"] == "finished" for s in project["sets"])
                project["start_available"] = bool("referee" in actor.get("roles", []) and stage["state"] == "active"
                    and match["state"] in ("ready", "running") and event["state"] not in ("finalized", "cancelled")
                    and (project["state"] == "pending" or (resuming and project["can_score"]))
                    and (resuming or not match["referee_id"] or match["referee_id"] == actor.get("id"))
                    and (not is_chase(stage["rules"]) or previous_done))
                match_busy = any(s["state"] == "running" for p in match["projects"] for s in project_sets[p["id"]])
                project["can_start"] = project["start_available"] and not referee_busy and not match_busy and all(entry in match["published"] for entry in (match["entry_a"], match["entry_b"]))
                project["start_number"] = project["sets"][-1]["number"] + 1 if resuming else 1
                for score_set in project["sets"]:
                    for side in ('a', 'b'):
                        played = history.set_lineups.get((score_set['id'], side), project['lineup_' + side])
                        score_set['label_' + side] = (history.label(played[0], match['entry_' + side])
                            if '团体' not in config['tournament_mode'] and score_set['state'] == 'finished' and played
                            else project['label_' + side])
                    score_set.update(scoring.set_display(score_set, set_points[score_set["id"]]))
                    score_set["serve"] = scoring.serve_hint(score_set, set_points[score_set["id"]])
                    score_set["can_finish"] = scoring.can_finish(score_set["score_a"], score_set["score_b"], stage["rules"], project["sequence"])
                    score_set["switch_due"] = scoring.switch_due(score_set, project, stage["rules"])
                project["score_display"] = scoring.project_display(project, stage["rules"])
        stage["awaiting_lineups"] = any(not match["lineups_public"] for match in stage["matches"])
        stage["is_chase"] = is_chase(stage["rules"])
        stage["show_draws"] = ("团体" in config["tournament_mode"] and not stage["is_chase"]
                               and len(stage["rules"]["games"]) % 2 == 0
                               and team_tie_possible(stage["rules"])
                               and stage["rules"].get("team_tie_policy", "").startswith("允许"))
        stage["standings"] = ranking.live_standings(stage["groups"], stage["matches"], stage["rules"], stage["draw"].get("lottery", [])) if stage["groups"] else []
        for match in stage["matches"]:
            for project in match["projects"]:
                for score_set in project["sets"]:
                    if score_set["state"] != "finished":
                        continue
                    points = set_points[score_set["id"]]
                    for side in ("a", "b"):
                        members = history.set_lineups.get((score_set['id'], side), project["lineup_" + side]) if project["lineup_" + side + "_visible"] else []
                        if not members:
                            continue
                        gain = score_set["score_" + side] - score_set["start_" + side]
                        streak = scoring.longest_streak(points, side)
                        group = match["bracket"] if match["bracket"] in stage["groups"] else "—"
                        for member in members:
                            member = history.current(member, match['entry_' + side])
                            stat = player_stats.setdefault(member, {"name": member, "entry_id": match['entry_' + side], "group": group,
                                "team": names.get(match["entry_" + side], "") if "团体" in config["tournament_mode"] else "",
                                "games": 0, "wins": 0, "set_games": 0, "points": 0, "best_streak": 0})
                            stat["games"] += 1
                            if not stage['is_chase']:
                                stat['set_games'] += 1
                                stat['wins'] += int(score_set['score_' + side] > score_set['score_' + ('b' if side == 'a' else 'a')])
                            stat["points"] += gain
                            stat["best_streak"] = max(stat["best_streak"], streak)
        stage["knockout"] = knockout_display.build(stage, ranking_names, "团体" in config["tournament_mode"])
        stage["schedule_groups"] = schedule_groups(stage, names, referee_names)
        stage["schedule_matches"] = ([match for group in stage["schedule_groups"] for match in group["matches"]]
                                     if stage["groups"] else [schedule_match(match, referee_names) for match in stage["matches"]])
        if not actor.get("admin") and "referee" not in actor.get("roles", []):
            stage["matches"] = [match for match in stage["matches"] if match["is_mine"] or match["lineups_public"] or match["state"] in ("bye", "not_required", "void")]
    grouped_stages = [stage for stage in stages if stage["schedule_groups"]]
    guessing.decorate_choices(conn, event, stages, actor, guesses, all_guess_records)
    decorated_projects = {project["id"]: project for stage in stages
                          for match in stage["schedule_matches"] for project in match["projects"]}
    live_feeds = rows(conn, "SELECT id,court,room,label FROM er_live_feeds WHERE event_id=? ORDER BY rowid", (event["id"],))
    live_games = []
    referee_active = []
    for stage in stages:
        for match in stage["matches"]:
            if not any(score_set["state"] == "running" for project in match["projects"] for score_set in project["sets"]):
                continue
            label = match["bracket"] + "组" if match["bracket"] in stage["groups"] else None
            group_id = stage["id"] + ":" + match["bracket"] if label else ""
            public_match = schedule_match(match, referee_names, label, group_id)
            for project in public_match["projects"]:
                for score_set in project["sets"]:
                    if score_set["state"] == "running":
                        decorated = decorated_projects.get(project["id"], {})
                        feed = live.find_feed(live_feeds, project.get("court", ""))
                        live_games.append({"stage": stage["ordinal"] + 1, "match": public_match, "project": project, "score": score_set,
                                           "live_feed": feed, "guess_units": decorated.get("guess_units", [])})
            for project in match["projects"]:
                if project["can_score"]:
                    for score_set in project["sets"]:
                        if score_set["state"] == "running":
                            referee_active.append({"stage": {"ordinal": stage["ordinal"], "rules": stage["rules"]}, "match": match, "project": project, "score": score_set})
    group_filters = [{"id": group["id"], "label": ("阶段%d · " % (stage["ordinal"] + 1) if len(grouped_stages) > 1 else "") + group["label"]}
                     for stage in grouped_stages for group in stage["schedule_groups"]]
    people = rows(conn, "SELECT id,name,roles_json,entry_id FROM er_people WHERE event_id=? ORDER BY name", (event["id"],)) if actor.get("admin") else []
    player_rows = sorted(player_stats.values(), key=lambda row: (-row["points"], -row["best_streak"], -row["games"], row["name"]))
    for row in player_rows:
        row['name'] = history.identity_label(row['name'], row['entry_id'])
    for row in guesses['leaderboard']:
        person = history.people.get(row.get('person_id'))
        if person:
            row['name'] = history.identity_label(person['name'], person['entry_id'])
    for person in people:
        person["roles"] = decode(person.pop("roles_json"))
    confirmation = closing.confirmation_state(conn, event)
    actor["can_guess"] = guessing.can_guess(actor)
    final = decode(event["final_json"], {})
    if "guessing" in final:
        final["guessing"] = guesses
    # 最终名次由最后一个非排位赛阶段决定；淘汰赛（含其后的排位赛）用冠军/四强等称谓。
    deciding = next((stage for stage in reversed(stages)
                     if stage["rules"]["stage_type"] != planning.PLACEMENT), None)
    final["knockout_named"] = bool(deciding and "淘汰" in deciding["rules"]["stage_type"])
    final["placement_labels"] = [ranking.placement_label(row.get("rank"), final["knockout_named"])
                                 for row in final.get("placements", [])]
    return {"id": event["id"], "name": event["name"], "state": event["state"], "revision": event["revision"],
            "live_room": event.get("live_room") or "", "live_feeds": live_feeds,
            "config": config if actor.get("admin") else {key: value for key, value in config.items() if key not in ("participants", "referees")},
            "entries": entries, "names": ranking_names, "stages": stages, "people": people,
            "schedule_kinds": configured_schedule_kinds(config), "schedule_colors": presentation.game_colors(configured_schedule_kinds(config)),
            "schedule_live": live_games, "referee_active": referee_active, "schedule_group_filters": group_filters if len(group_filters) > 1 else [],
            "player_standings": player_rows,
            "player_set_stats": any(not stage['is_chase'] for stage in stages),
            "player_mixed_scoring": any(stage['is_chase'] for stage in stages) and any(not stage['is_chase'] for stage in stages),
            "is_team_event": "团体" in config["tournament_mode"],
            "roster_ready": bool(event["roster_json"]), "actor": actor, "guessing": guesses,
            "confirmation": confirmation, "can_confirm": actor.get("id") in confirmation["eligible"] and event["state"] == "awaiting_confirmation",
            "guide": build_guide(config, stages, confirmation),
            "final": final, "celebration": celebration.state(conn, event, actor)}
