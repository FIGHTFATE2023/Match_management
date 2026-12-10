"""v4运行合同集成回归，所有比赛及登录数据仅写入临时数据库。"""
import io
import json
import sys
import tempfile
import unittest
import subprocess
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))
from event_core import contract, options, fields
from event_runtime import EventService
from event_runtime import planning, scoring, guessing
from event_runtime.errors import EventError
from event_runtime.config import parse_config


def configuration(count=4, kinds=(planning.SE,), team=False, embedded=True, **overrides):
    sample = json.loads((ROOT / "config/配置文件格式.md").read_text(encoding="utf-8").split("```json\n")[1].split("```")[0])
    event = sample["event"]
    event.update(name="运行回归", participant_count=count, referees=["裁判甲", "裁判乙"], referee_source="单独设置裁判",
                 end_confirm_count="1", walkover="裁判页按钮判定（赛前弃权/迟到判负，系统不计时）")
    if team:
        event["tournament_mode"] = "团体赛（以队伍为单位参赛）"
    units = [{"name": "选手%d" % i, "gender": "女"} for i in range(1, count + 1)]
    if team:
        units = [{"name": "队%d" % i, "captain": "队%d甲" % i,
                  "all_members": [{"name": "队%d%s" % (i, name), "gender": gender} for name, gender in (("甲", "男"), ("乙", "男"), ("丙", "女"), ("丁", "女"))]} for i in range(1, count + 1)]
    event["participants"] = {"mode": "team" if team else "solo", "count": count, "units": units} if embedded else None
    stages = []
    for kind in kinds:
        stage = {}
        for code in fields.STAGE_CODES:
            item = fields.BY_CODE[code]
            value = options.BASIC_SCORING_DEFAULTS.get(code) or item.get("default")
            if not value:
                value = "1" if item["type"] == "数值" else options.choices(item)[0]
            stage[code] = int(value) if item["type"] == "数值" else value
        stage.update(stage_type=kind, draw_size=2 ** (count - 1).bit_length(), group_count=1,
                     group_assignment="全体同组", advancement_count=2, knockout_qualifiers=2,
                     games=[{"type": "无限制单打"}], scoring_scheme="独立计分制（每局独立胜负）",
                     best_of_sets=options.choices(fields.BY_CODE["best_of_sets"])[0], points_per_set="11分制",
                     switch_offset=6, guess_rule="按本局胜负判定", deuce_and_cap="无平分追分·金球制",
                     last_weight=1, lineup_lock="对应项目开赛后锁定", **{})
        stages.append(stage)
    event["stages"] = stages
    event.update(overrides)
    sample["event"] = contract.canonical_event(event)
    return sample


def stage_options(config, index=0, **updates):
    for stage in config["event"]["stages"]:
        for code in fields.STAGE_CODES:
            if code not in stage:
                item = fields.BY_CODE[code]
                value = options.BASIC_SCORING_DEFAULTS.get(code) or item.get("default") or ("1" if item["type"] == "数值" else options.choices(item)[0])
                stage[code] = int(value) if item["type"] == "数值" else value
    config["event"]["stages"][index].update(updates)
    config["event"] = contract.canonical_event(config["event"])
    return config


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "runtime.db"
        self.service = EventService(self.path)

    def create(self, config=None, **kwargs):
        self.config = config or configuration(**kwargs)
        self.event = self.service.import_config(self.config, new_instance=True)["event_id"]
        self.ref = self.service.login(self.event, "裁判甲", "1234")
        return self.service.view(self.event, admin=True)

    def view(self):
        return self.service.view(self.event, admin=True)

    def admin(self, action, **payload):
        return self.service.command(self.event, action, payload, admin=True)

    def referee(self, action, **payload):
        return self.service.command(self.event, action, payload, person_id=self.ref)

    def publish(self, index=0, **payload):
        stage = self.view()["stages"][index]
        if stage['state'] == 'active' and not payload:
            return stage
        stage_id = stage["id"]
        self.admin("prepare_stage", stage_id=stage_id, **payload)
        self.admin("publish_stage", stage_id=stage_id)
        return self.view()["stages"][index]

    def finish(self, match, side="a", score=11):
        self.referee("claim", match_id=match["id"], court="裁判输入1号场")
        for project in match["projects"]:
            latest = next(m for s in self.view()["stages"] for m in s["matches"] if m["id"] == match["id"])
            project = next(p for p in latest["projects"] if p["id"] == project["id"])
            if project["state"] not in ("pending",):
                continue
            result = self.referee("start_project", project_id=project["id"])
            while result.get("set_id"):
                sid = result["set_id"]
                for _ in range(score):
                    self.referee("add_point", set_id=sid, side=side)
                result = self.referee("finish_set", set_id=sid)

    def finish_stage(self, index=0, loser_wins_final=False):
        while True:
            stage = self.view()["stages"][index]
            ready = [match for match in stage["matches"] if match["state"] == "ready"]
            if not ready:
                if stage["state"] == "awaiting_draw":
                    self.admin("resolve_ties", stage_id=stage["id"], order=stage["entries"])
                    continue
                return stage
            match = ready[0]
            self.finish(match, "b" if loser_wins_final and match["purpose"] == "final" else "a")

    def test_contract_rejects_drafts_versions_and_huge_draw(self):
        for data in ({"format": "赛事配置草稿"}, {**configuration(), "version": 3}):
            with self.assertRaises(EventError):
                parse_config(data)
        config = configuration()
        config["event"]["stages"][0]["draw_size"] = 2 ** 63
        with self.assertRaisesRegex(EventError, "4096"):
            parse_config(config)

    def test_import_persistence_no_reshuffle_or_legacy_tables(self):
        self.create()
        stage = self.publish()
        restarted = EventService(self.path)
        self.assertEqual(restarted.import_config(self.config), {"event_id": self.event, "created": False})
        self.assertEqual(restarted.view(self.event, admin=True)["stages"], self.view()["stages"])
        with self.assertRaises(EventError):
            self.admin("prepare_stage", stage_id=stage["id"])
        with self.service.store.connection() as conn:
            self.assertFalse(conn.execute("SELECT name FROM sqlite_master WHERE name='matches'").fetchone())

    def test_prepared_stage_keeps_editable_plan_until_publish(self):
        config = stage_options(configuration(count=4), draw_method="组织者手动安排")
        self.create(config=config)
        stage_id = self.view()["stages"][0]["id"]
        entries = [entry["id"] for entry in self.view()["entries"]]
        slots = list(entries)
        self.admin("prepare_stage", stage_id=stage_id, slots=slots)
        prepared = self.view()["stages"][0]
        self.assertEqual(prepared["state"], "prepared")
        # 发布前保留已保存的签位，管理端可继续修改
        self.assertEqual(prepared["preparation_pairs"], [{"a": slots[0], "b": slots[1]},
                                                         {"a": slots[2], "b": slots[3]}])
        swapped = [slots[2], slots[3], slots[0], slots[1]]
        self.admin("prepare_stage", stage_id=stage_id, slots=swapped)
        again = self.view()["stages"][0]
        pairs = [(match["entry_a"], match["entry_b"]) for match in again["matches"] if match["entry_a"] and match["entry_b"]]
        self.assertEqual(sorted(pairs), sorted([(swapped[0], swapped[1]), (swapped[2], swapped[3])]))
        self.assertEqual(again["preparation_pairs"], [{"a": swapped[0], "b": swapped[1]},
                                                      {"a": swapped[2], "b": swapped[3]}])
        self.admin("publish_stage", stage_id=stage_id)
        with self.assertRaises(EventError):
            self.admin("prepare_stage", stage_id=stage_id, slots=slots)

    def test_manual_court_scoring_idempotency_and_frozen_results(self):
        self.create(count=2)
        match = self.publish()["matches"][0]
        with self.assertRaises(EventError):
            self.referee("start_project", project_id=match["projects"][0]["id"])
        self.referee("claim", match_id=match["id"], court="2号场")
        sid = self.referee("start_project", project_id=match["projects"][0]["id"])["set_id"]
        payload = {"set_id": sid, "side": "a", "set_version": 0}
        first = self.service.command(self.event, "add_point", payload, self.ref, request_id="same")
        self.assertEqual(first, self.service.command(self.event, "add_point", payload, self.ref, request_id="same"))
        with self.assertRaisesRegex(EventError, "比分已变化"):
            self.referee("add_point", **payload)
        self.referee("undo_point", set_id=sid)
        with self.assertRaises(EventError):
            self.referee("undo_point", set_id=sid)
        for _ in range(11):
            self.referee("add_point", set_id=sid, side="a")
        self.referee("finish_set", set_id=sid)
        self.assertEqual(self.view()["state"], "awaiting_confirmation")
        spectator = self.service.login(self.event, "观众", "5678")
        with self.assertRaises(EventError):
            self.service.command(self.event, "confirm_end", person_id=spectator)
        self.referee("confirm_end")
        self.assertEqual(self.view()["final"]["placements"][0]["rank"], 1)
        with self.assertRaises(EventError):
            self.referee("add_point", set_id=sid, side="a")

    def test_single_elimination_bronze_and_byes(self):
        for count in (3, 4, 6, 8):
            with self.subTest(count=count):
                self.create(count=count)
                self.publish()
                stage = self.finish_stage()
                self.assertEqual(stage["state"], "finished")
                self.assertEqual(len(stage["results"]["rows"]), count)
                self.assertEqual(len({r["entry"] for r in stage["results"]["rows"]}), count)

    def test_double_elimination_reset_and_two_loss_exits(self):
        for count in (2, 3, 4, 8):
            for reset in (False, True):
                with self.subTest(count=count, reset=reset):
                    self.create(count=count, kinds=(planning.DE,))
                    self.publish()
                    stage = self.finish_stage(loser_wins_final=reset)
                    self.assertEqual(stage["state"], "finished")
                    rows = stage["results"]["rows"]
                    self.assertEqual(len(rows), count)
                    champion = rows[0]["entry"]
                    losses = Counter(m["loser"] for m in stage["matches"] if m["state"] == "finished")
                    for entry, loss in losses.items():
                        self.assertLessEqual(loss, 1 if entry == champion else 2)
                    reset_match = next(m for m in stage["matches"] if m["purpose"] == "reset")
                    self.assertEqual(reset_match["state"], "finished" if reset else "not_required")

    def test_round_robin_to_knockout(self):
        config = configuration(count=4, kinds=(planning.RR, planning.SE))
        self.create(config)
        self.publish()
        stage = self.finish_stage()
        self.assertEqual(stage["state"], "finished")
        self.assertEqual(len(stage["results"]["qualified"]), 2)
        second = self.publish(1)
        self.assertEqual(set(second["entries"]), set(stage["results"]["qualified"]))
        self.assertEqual(self.finish_stage(1)["state"], "finished")

    def test_seeded_draw_after_round_robin_uses_previous_results(self):
        config = configuration(count=4, kinds=(planning.RR, planning.SE))
        config["event"]["stages"][1]["draw_method"] = planning.SEED_ADJACENT
        self.create(config)
        self.publish()
        first = self.finish_stage()
        qualified = first["results"]["qualified"]
        second = self.publish(1)
        self.assertEqual(set(second["entries"]), set(qualified))
        seeds = planning.seed_order_from_result(qualified, first["results"])
        first_matches = [m for m in second["matches"] if m["round_no"] == 1 and m["entry_a"]]
        expected_leads = [seeds[i] for i in range(0, len(seeds), 2)]
        self.assertEqual([m["entry_a"] for m in first_matches], expected_leads)
        self.assertTrue(all(m["entry_a"] in qualified for m in first_matches))

    def test_missing_roster_and_cross_event_auth(self):
        full = configuration(count=2)
        self.event = self.service.import_config(configuration(count=2, embedded=False))["event_id"]
        with self.assertRaises(EventError):
            self.publish()
        self.admin("attach_roster", roster=full["event"]["participants"])
        ref = self.service.login(self.event, "裁判甲", "1234")
        self.create(count=4)
        with self.assertRaises(EventError):
            self.service.command(self.event, "confirm_end", person_id=ref)

    def test_referee_cannot_guess_but_player_referee_can(self):
        self.create(count=2)
        match = self.publish()["matches"][0]
        ref = self.service.login(self.event, "裁判甲", "1234")
        with self.assertRaisesRegex(EventError, "裁判不参与"):
            self.service.command(self.event, "save_guess", {"kind": "champion", "pick": match["entry_a"]}, ref)
        self.assertFalse(guessing.can_guess({"roles": ["referee"]}))
        self.assertTrue(guessing.can_guess({"roles": ["referee", "player"]}))
        self.assertTrue(guessing.can_guess({"roles": ["spectator"]}))

    def test_guess_locks_and_recalculation(self):
        self.create(count=2)
        match = self.publish()["matches"][0]
        p = self.service.login(self.event, "观众", "1234")
        self.service.command(self.event, "save_guess", {"kind": "champion", "pick": match["entry_a"]}, p)
        self.service.command(self.event, "save_guess", {"kind": "set", "project_id": match["projects"][0]["id"], "pick": match["entry_a"]}, p)
        self.finish(match)
        with self.assertRaises(EventError):
            self.service.command(self.event, "save_guess", {"kind": "champion", "pick": match["entry_b"]}, p)
        self.referee("confirm_end")
        records = self.service.view(self.event, p)["guessing"]["records"]
        self.assertEqual(sum(r["gain"] for r in records), 6)
        self.assertEqual(self.service.view(self.event)["guessing"]["records"], [])
        self.admin("rollback_stage", stage_id=self.view()["stages"][0]["id"], reason="纠错", acknowledge=True)
        self.assertEqual(self.view()["state"], "preparing")
        self.assertTrue(any(r["action"] == "rollback_archive" for r in self.service.audit_records(self.event)))

    def test_web_renders_forms_and_rejects_missing_csrf(self):
        from flask import Flask, session
        from event_runtime.web import create_blueprint
        self.create(count=4)
        self.publish()
        app = Flask(__name__, template_folder=str(ROOT / "frontend/templates"), static_folder=str(ROOT / "frontend/static"))
        app.secret_key = "test-only"
        app.testing = True
        app.register_blueprint(create_blueprint(self.service, lambda: {"username":"admin","display_name":"管理员"} if session.get("test_admin") else None))
        client = app.test_client()
        self.assertEqual(client.get("/events/" ).status_code, 200)
        with client.session_transaction() as state:
            state["test_admin"] = True
        response = client.get("/admin/competitions/" + self.event)
        self.assertEqual(response.status_code, 200)
        self.assertIn("操作与回退归档", response.get_data(as_text=True))
        self.assertEqual(client.get("/admin/competitions/" + self.event + "/audit").status_code, 200)
        response = client.post("/events/" + self.event + "/commands/cancel_event", json={"payload": {"reason": "x"}})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(client.get("/events/missing").status_code, 404)
        with client.session_transaction() as state:
            csrf = state["event_admin_csrf"]
        response = client.post("/admin/competitions/import", data={"csrf": csrf, "config": (io.BytesIO(json.dumps(self.config).encode()), "event.json")}, content_type="multipart/form-data")
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.location.endswith(self.event))
        client.get("/events/" + self.event + "/login")
        with client.session_transaction() as state:
            csrf = state["event_csrf"]
        client.post("/events/" + self.event + "/login", data={"csrf": csrf, "name": "裁判甲", "pin": "1234"})
        self.assertEqual(client.get("/events/" + self.event).status_code, 200)
        match = self.view()["stages"][0]["matches"][0]
        def send(action, payload):
            return client.post("/events/" + self.event + "/commands/" + action, json={"csrf": csrf, "request_id": action, "payload": payload})
        self.assertEqual(send("claim", {"match_id": match["id"], "court": "1号场"}).status_code, 200)
        sid = send("start_project", {"project_id": match["projects"][0]["id"]}).json["set_id"]
        response = send("add_point", {"set_id": sid, "side": "a", "set_version": 0})
        self.assertEqual(response.json["score_set"]["score_a"], 1)
        self.assertEqual(send("undo_point", {"set_id": sid}).status_code, 400)
        self.assertEqual(client.get("/events/" + self.event).status_code, 200)
        self.assertEqual(client.get("/events/" + self.event + "/audit").status_code, 404)

    def test_team_lineup_permissions_lock_and_early_stop(self):
        config = stage_options(configuration(count=2, team=True), games=[{"type": "无限制单打"}] * 3,
                               **{"team_player_rules.max_appearances": 0, "team_player_rules.order_change_by": "由队长修改"})
        self.create(config)
        match = self.publish()["matches"][0]
        captains = []
        for side in ("a", "b"):
            entry = next(e for e in self.view()["entries"] if e["id"] == match["entry_" + side])
            captain = self.service.login(self.event, entry["captain"], "1234")
            captains.append(captain)
            assignments = {str(i): [entry["captain"]] for i in range(1, 4)}
            with self.assertRaises(EventError):
                self.service.command(self.event, "save_lineup", {"match_id": match["id"], "entry_id": entry["id"], "assignments": assignments}, self.ref)
            self.service.command(self.event, "save_lineup", {"match_id": match["id"], "entry_id": entry["id"], "assignments": assignments}, captain)
            self.service.command(self.event, "publish_lineup", {"match_id": match["id"], "entry_id": entry["id"]}, captain)
        match = self.view()["stages"][0]["matches"][0]
        self.finish(match)
        latest = self.view()["stages"][0]["matches"][0]
        self.assertEqual([p["state"] for p in latest["projects"]], ["finished", "finished", "not_required"])
        with self.assertRaises(EventError):
            self.service.command(self.event, "save_lineup", {"match_id": match["id"], "entry_id": match["entry_a"], "assignments": {"3": ["x"]}}, captains[0])

    def test_lineup_retraction_respects_started_projects_and_match_lock(self):
        for lock in ('整场对阵开赛后锁定','对应项目开赛后锁定','阵容发布后锁定'):
            with self.subTest(lock=lock):
                config=stage_options(configuration(count=2,team=True),games=[{'type':'无限制单打'}]*3,
                    lineup_lock=lock,**{'team_player_rules.max_appearances':0,'team_player_rules.order_change_by':'由队长修改'})
                self.create(config)
                match=self.publish()['matches'][0]
                entries={e['id']:e for e in self.view()['entries']}
                for entry_id in (match['entry_a'],match['entry_b']):
                    self.admin('save_lineup',match_id=match['id'],entry_id=entry_id,assignments={str(i):[entries[entry_id]['captain']] for i in range(1,4)})
                    self.admin('publish_lineup',match_id=match['id'],entry_id=entry_id)
                own=entries[match['entry_a']]
                captain=self.service.login(self.event,own['captain'],'1234')
                payload={'match_id':match['id'],'entry_id':own['id']}
                with self.assertRaisesRegex(EventError,'先撤回'):
                    self.service.command(self.event,'save_lineup',{**payload,'assignments':{'2':[own['captain']]}},person_id=captain)
                self.referee('claim',match_id=match['id'],court='1号场')
                self.referee('start_project',project_id=match['projects'][0]['id'])
                if lock in ('整场对阵开赛后锁定','阵容发布后锁定'):
                    with self.assertRaisesRegex(EventError,'不能撤回'):
                        self.service.command(self.event,'unpublish_lineup',payload,person_id=captain)
                    side=self.service.view(self.event,captain)['stages'][0]['matches'][0]['lineup_sides'][0]
                    self.assertFalse(side['withdrawable'])
                else:
                    before=self.view()['stages'][0]['matches'][0]['projects'][0]['sets']
                    self.service.command(self.event,'unpublish_lineup',payload,person_id=captain)
                    replacement=next(m['name'] for m in own['members'] if m['name']!=own['captain'])
                    with self.assertRaisesRegex(EventError,'已经开赛'):
                        self.service.command(self.event,'save_lineup',{**payload,'assignments':{'1':[replacement]}},person_id=captain)
                    self.service.command(self.event,'save_lineup',{**payload,'assignments':{'2':[replacement]}},person_id=captain)
                    self.service.command(self.event,'publish_lineup',payload,person_id=captain)
                    latest=self.view()['stages'][0]['matches'][0]
                    self.assertEqual(latest['projects'][0]['sets'],before)
                    self.assertEqual(latest['projects'][0]['lineup_a'],[own['captain']])
                    self.assertEqual(latest['projects'][1]['lineup_a'],[replacement])

    def test_chase_carries_scores_and_never_undoes_inherited_points(self):
        config = stage_options(configuration(count=2, team=True), games=[{"type": "无限制单打"}] * 2,
                               scoring_scheme="追分制（多局累计总分定胜负）", base_step=3, switch_offset=2, guess_step=2,
                               **{"team_player_rules.max_appearances": 0, "team_player_rules.order_change_by": "由队长修改"})
        self.create(config)
        match = self.publish()["matches"][0]
        for entry_id in (match["entry_a"], match["entry_b"]):
            entry = next(e for e in self.view()["entries"] if e["id"] == entry_id)
            self.admin("save_lineup", match_id=match["id"], entry_id=entry_id, assignments={"1": [entry["captain"]], "2": [entry["captain"]]})
            self.admin("publish_lineup", match_id=match["id"], entry_id=entry_id)
        self.referee("claim", match_id=match["id"], court="裁判现场填写")
        sid = self.referee("start_project", project_id=match["projects"][0]["id"])["set_id"]
        for _ in range(3):
            self.referee("add_point", set_id=sid, side="a")
        self.referee("finish_set", set_id=sid)
        sid = self.referee("start_project", project_id=match["projects"][1]["id"])["set_id"]
        new_set = self.view()["stages"][0]["matches"][0]["projects"][1]["sets"][0]
        self.assertEqual((new_set["start_a"], new_set["score_a"]), (3, 3))
        with self.assertRaises(EventError):
            self.referee("undo_point", set_id=sid)
        for _ in range(6):
            self.referee("add_point", set_id=sid, side="b")
        self.referee("finish_set", set_id=sid)
        latest = self.view()["stages"][0]["matches"][0]
        self.assertEqual(latest["winner"], match["entry_b"])
        self.assertEqual((latest["stats"]["points_a"], latest["stats"]["points_b"]), (3, 6))

    def test_bo3_cap_and_deciding_set_switch(self):
        config = stage_options(configuration(count=2), best_of_sets="三局两胜 BO3", switch_scope="仅决胜小局",
                               deuce_and_cap="净胜2分，最高N分封顶", deuce_and_cap_n=15)
        self.create(config)
        self.publish()
        rules = self.view()["stages"][0]["rules"]
        self.assertFalse(scoring.can_finish(11, 10, rules))
        self.assertTrue(scoring.can_finish(12, 10, rules))
        self.assertTrue(scoring.can_finish(15, 14, rules))
        self.assertFalse(scoring.switch_due({"number": 1, "switched": 0, "score_a": 6, "score_b": 0}, {}, rules))
        self.assertTrue(scoring.switch_due({"number": 3, "switched": 0, "score_a": 6, "score_b": 0}, {}, rules))
        self.finish_stage()
        sets = self.view()["stages"][0]["matches"][0]["projects"][0]["sets"]
        self.assertEqual(len(sets), 2)

    def test_knockout_stop_at_n_and_placement_inherits_medals(self):
        config = stage_options(configuration(count=8, kinds=(planning.SE, planning.SE)), knockout_finish="剩余N名即结束并全部晋级", knockout_qualifiers=4)
        self.create(config)
        self.publish()
        result = self.finish_stage()
        self.assertEqual(len(result["results"]["qualified"]), 4)
        self.assertTrue(all(r["rank"] is None for r in result["results"]["rows"]))
        self.publish(1)
        self.finish_stage(1)
        config = stage_options(configuration(count=4, kinds=(planning.SE, planning.PLACEMENT)), index=1,
                               placement_source="上一阶段半决赛负者（争季军）", placement_format="相邻名次排位（1对2、3对4…）")
        self.create(config)
        self.publish()
        first = self.finish_stage()
        self.publish(1)
        last = self.finish_stage(1)
        self.assertEqual([r["rank"] for r in last["results"]["rows"]], [1, 2, 3, 4])
        self.assertEqual(last["results"]["rows"][:2], first["results"]["rows"][:2])

    def test_withdraw_clear_and_retain_and_forfeit(self):
        for clear in (False, True):
            with self.subTest(clear=clear):
                self.create(count=4, kinds=(planning.RR, planning.SE), retirement="清除已有成绩" if clear else "保留已完赛成绩（未打判负）")
                stage = self.publish()
                retired = stage["entries"][0]
                self.admin("withdraw", stage_id=stage["id"], entry_id=retired, reason="伤退")
                stage = self.finish_stage()
                self.assertNotIn(retired, stage["results"]["qualified"])
                self.assertEqual(stage["state"], "finished")
        self.create(count=4, kinds=(planning.DE,))
        stage = self.publish()
        retired = stage["matches"][0]["entry_a"]
        self.admin("withdraw", stage_id=stage["id"], entry_id=retired, reason="伤退")
        final = self.finish_stage()
        self.assertEqual(final["state"], "finished")
        self.assertNotEqual(final["results"]["rows"][0]["entry"], retired)

    def test_all_confirmation_deduplicates_people_and_can_not_finish_early(self):
        self.create(count=2, end_confirm_count="全体")
        with self.assertRaises(EventError):
            self.referee("confirm_end")
        self.publish()
        self.finish_stage()
        self.referee("confirm_end")
        self.referee("confirm_end")
        self.assertEqual(len(self.view()["confirmation"]["confirmed"]), 1)
        self.assertEqual(self.view()["state"], "awaiting_confirmation")
        other = self.service.login(self.event, "裁判乙", "1234")
        self.service.command(self.event, "confirm_end", person_id=other)
        self.assertEqual(self.view()["state"], "finalized")

    def test_guess_off_rejected_by_backend(self):
        self.create(count=2, guess_enabled="不开设比赛竞猜")
        match = self.publish()["matches"][0]
        with self.assertRaisesRegex(EventError, "未开设"):
            self.referee("save_guess", kind="champion", pick=match["entry_a"])

    def test_pin_changes_only_revoke_this_person_stamp(self):
        self.create(count=2)
        other = self.service.login(self.event, "裁判乙", "1234")
        before = self.service.session_stamp(self.event, self.ref)
        unchanged = self.service.session_stamp(self.event, other)
        self.service.change_pin(self.event, self.ref, "1234", "5678")
        self.assertNotEqual(self.service.session_stamp(self.event, self.ref), before)
        self.assertEqual(self.service.session_stamp(self.event, other), unchanged)
        with self.assertRaises(EventError):
            self.service.login(self.event, "裁判甲", "1234")
        self.assertEqual(self.service.login(self.event, "裁判甲", "5678"), self.ref)

    def test_team_tie_can_draw_or_activate_reserved_playoff(self):
        rules = configuration(team=True, count=2)["event"]["stages"][0]
        rules.update(team_tie_policy="加赛指定项目", team_match_termination="打满全场 Full Play")
        projects = [{"id": "p1", "state": "finished", "winner": "a", "weight": 1},
                    {"id": "p2", "state": "finished", "winner": "b", "weight": 1},
                    {"id": "extra", "state": "reserved", "winner": None, "weight": 0}]
        self.assertEqual(scoring.match_decision(projects, [], rules, True)[:2], ("tiebreak", None))
        projects[-1].update(state="finished", winner="b")
        self.assertEqual(scoring.match_decision(projects, [], rules, True)[:2], ("finished", "b"))
        rules["team_tie_policy"] = "允许平局（仅循环赛）"
        self.assertEqual(scoring.match_decision(projects, [], rules, True)[:2], ("finished", None))

    def test_clear_knockout_withdrawal_rebinds_unplayed_dependencies(self):
        self.create(count=4, kinds=(planning.DE,), retirement="清除已有成绩")
        stage = self.publish()
        retired = stage["matches"][0]["entry_a"]
        self.admin("withdraw", stage_id=stage["id"], entry_id=retired, reason="伤退")
        stage = self.finish_stage()
        self.assertEqual(stage["state"], "finished")
        self.assertEqual(len(stage["results"]["rows"]), 3)
        self.assertNotIn(retired, [row["entry"] for row in stage["results"]["rows"]])

    def test_planning_pair_coverage_and_avoidance(self):
        entries = list("abcdefg")
        games = planning.round_robin({"A": entries})
        pairs = [frozenset((g["a"]["entry"], g["b"]["entry"])) for g in games]
        self.assertEqual(len(pairs), 21)
        self.assertEqual(len(set(pairs)), 21)
        with self.assertRaises(EventError):
            planning.grouped_entries(entries, 2, "组织者手动分组", {"A": entries, "B": []})
        origins = {"a": {"group": "A", "rank": 1}, "b": {"group": "A", "rank": 2}, "c": {"group": "B", "rank": 1}, "d": {"group": "B", "rank": 2}}
        draw = planning.draw_entries(list("abcd"), 4, "两组交叉入签", origins=origins, avoidance="同小组首轮回避")
        self.assertEqual(draw, list("adcb"))

    def test_round_robin_slot_numbers_are_continuous_after_byes(self):
        for size in (2, 3, 4, 5, 7):
            games = planning.round_robin({"A": list("abcdefg")[:size]})
            by_round = {}
            for game in games:
                by_round.setdefault(game["round"], []).append(game["slot"])
            for slots in by_round.values():
                self.assertEqual(slots, list(range(1, len(slots) + 1)))

    def test_seeded_draw_adjacent_and_cross_pairing(self):
        previous = {"rows": [
            {"entry": "a", "group_rank": 1, "points": 6, "wins": 2, "net_sets": 3, "net_points": 20},
            {"entry": "b", "group_rank": 1, "points": 4, "wins": 2, "net_sets": 1, "net_points": 8},
            {"entry": "c", "group_rank": 1, "points": 3, "wins": 1, "net_sets": 0, "net_points": 2},
            {"entry": "d", "group_rank": 1, "points": 1, "wins": 0, "net_sets": -2, "net_points": -9},
        ]}
        entries = list("abcd")
        adjacent = planning.draw_entries(entries, 4, planning.SEED_ADJACENT, previous=previous)
        self.assertEqual(adjacent, list("abcd"))
        cross = planning.draw_entries(entries, 4, planning.SEED_CROSS, previous=previous)
        self.assertEqual(cross, list("adbc"))

    def test_seeded_draw_uses_group_rank_then_points(self):
        previous = {"rows": [
            {"entry": "a", "group_rank": 2, "points": 9, "wins": 3},
            {"entry": "b", "group_rank": 1, "points": 2, "wins": 1},
            {"entry": "c", "group_rank": 1, "points": 4, "wins": 2},
        ]}
        order = planning.seed_order_from_result(list("abc"), previous)
        self.assertEqual(order, list("cba"))

    def test_seeded_draw_slot_count_and_avoidance(self):
        previous = {"rows": [{"entry": c, "group_rank": 1, "points": n} for n, c in enumerate("abcd")]}
        with self.assertRaises(EventError):
            planning.draw_entries(list("abcde"), 4, planning.SEED_ADJACENT, previous=previous)
        entries = list("abcd")
        origins = {"a": {"group": "A", "rank": 1}, "b": {"group": "A", "rank": 1},
                   "c": {"group": "B", "rank": 1}, "d": {"group": "B", "rank": 1}}
        with self.assertRaises(EventError):
            planning.draw_entries(entries, 4, planning.SEED_ADJACENT, origins=origins,
                                  avoidance="同小组首轮回避", previous=previous)
        bye = planning.draw_entries(list("abc"), 4, planning.SEED_CROSS, previous={"rows": [
            {"entry": c, "group_rank": 1, "points": n} for n, c in enumerate("abc")]})
        self.assertEqual(len(bye), 4)
        self.assertIn(None, bye)
        self.assertNotEqual(bye[-1], None)


class DraftTests(unittest.TestCase):
    def test_login_throttle_expires_and_isolates_accounts(self):
        from event_runtime.auth_limits import LoginThrottle
        time = [100.0]
        throttle = LoginThrottle(clock=lambda: time[0])
        for _ in range(5):
            throttle.fail("甲")
        self.assertGreater(throttle.remaining("甲"), 0)
        self.assertEqual(throttle.remaining("乙"), 0)
        time[0] += 61
        self.assertEqual(throttle.remaining("甲"), 0)

    def test_binary_draft_is_distinct_from_formal_json(self):
        from event_core import drafts
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "event.eventdraft"
            payload = {"format": "赛事配置草稿", "version": 1, "event_name": "未完成", "ui_options": {}}
            drafts.write_draft(path, payload)
            self.assertTrue(path.read_bytes().startswith(drafts.MAGIC))
            self.assertEqual(drafts.read_draft(path), payload)
            with self.assertRaises(EventError):
                parse_config(path.read_bytes())


class AppIntegrationTests(unittest.TestCase):
    def test_real_entry_routes_to_events_and_uses_only_er_tables(self):
        script = '''
import os, sys, tempfile
from pathlib import Path
test_data = tempfile.TemporaryDirectory()
os.environ["EVENT_DATA_DIR"] = test_data.name
sys.path.insert(0, str(Path.cwd() / "backend"))
import app
client = app.app.test_client()
assert client.get("/").location.endswith("/events/")
assert client.get("/events/").status_code == 200
assert client.get("/events/admin-login").location.endswith("/admin/login")
assert client.get("/admin/login").status_code == 200
sys.path.insert(0, str(Path.cwd() / "tests"))
from test_event_runtime import configuration
runtime = app.app.extensions["event_runtime"]
event_id = runtime.import_config(configuration(count=2), new_instance=True)["event_id"]
assert client.get("/events/" + event_id).location.endswith("/login")
import sqlite3
conn = sqlite3.connect(app.DB_PATH)
tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
assert all(t.startswith("er_") or t == "sqlite_sequence" for t in tables), tables
assert "er_admins" in tables
assert conn.execute("SELECT COUNT(*) FROM er_admins").fetchone()[0] >= 1
conn.close()
assert app.SECRET_PATH.exists()

# 竞猜页：选项默认不选中、脚本可用，竞猜命令可真正落库和取消。
runtime.activate(event_id)
with runtime.store.connection() as conn:
    person = conn.execute("SELECT id FROM er_people WHERE event_id=? ORDER BY rowid LIMIT 1", (event_id,)).fetchone()
with client.session_transaction() as session:
    session["event_identity"] = {"event_id": event_id, "person_id": person["id"], "stamp": runtime.session_stamp(event_id, person["id"])}
    session["event_csrf"] = "test-csrf"
page = client.get("/events/" + event_id + "/guess")
assert page.status_code == 200, page.status_code
html = page.get_data(as_text=True)
assert "events/guess.js" in html
assert 'class="guess-selected"' in html
assert 'aria-pressed="true"' not in html
assert client.get("/static/events/guess.js").status_code == 200
css = (Path.cwd() / "frontend/static/events/runtime.css").read_text(encoding="utf-8")
assert ".guess-selected { display:none;" in css
assert '.guess-choice[aria-pressed="true"] .guess-selected { display:inline-flex; }' in css
with runtime.store.connection() as conn:
    entry = conn.execute("SELECT id FROM er_entries WHERE event_id=? LIMIT 1", (event_id,)).fetchone()
saved = client.post("/events/" + event_id + "/commands/save_guess",
                    data={"kind": "champion", "pick": entry["id"], "csrf": "test-csrf", "request_id": "guess-page-1"},
                    headers={"X-Requested-With": "XMLHttpRequest"})
assert saved.status_code == 200 and saved.get_json()["pick"] == entry["id"], saved.get_data(as_text=True)
assert 'aria-pressed="true"' in client.get("/events/" + event_id + "/guess").get_data(as_text=True)
cancelled = client.post("/events/" + event_id + "/commands/cancel_guess",
                        data={"kind": "champion", "csrf": "test-csrf", "request_id": "guess-page-2"},
                        headers={"X-Requested-With": "XMLHttpRequest"})
assert cancelled.status_code == 200 and cancelled.get_json()["pick"] is None
assert 'aria-pressed="true"' not in client.get("/events/" + event_id + "/guess").get_data(as_text=True)

# 裁判不进入竞猜；积分榜把最终名次与结束确认放在竞猜榜之后。
with runtime.store.connection() as conn:
    referee = conn.execute("SELECT id FROM er_people WHERE event_id=? AND roles_json LIKE '%referee%' AND roles_json NOT LIKE '%player%' LIMIT 1", (event_id,)).fetchone()
assert referee, "缺少纯裁判账号"
with client.session_transaction() as session:
    session["event_identity"] = {"event_id": event_id, "person_id": referee["id"], "stamp": runtime.session_stamp(event_id, referee["id"])}
assert client.get("/events/" + event_id + "/guess").status_code == 403
standings = client.get("/events/" + event_id + "/standings")
assert standings.status_code == 200
body = standings.get_data(as_text=True)
nav = body.split('<nav class="function-nav"', 1)[1].split("</nav>", 1)[0]
assert "比赛竞猜" not in nav
assert body.index("竞猜积分榜") < body.index("赛事最终名次")
assert "比赛结束确认" in body and "人确认" in body
assert "tkinter" not in sys.modules
assert "features" not in sys.modules
print("isolated app entry OK")
'''
        result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
