"""执行设置 v4：关联条件、规模传递、旧文件升级和正式文件合同。"""
import copy
import json
import unittest
from unittest import mock

import test_multistage_wizard as base

C, W, O, F = base.C, base.W, base.O, base.F
D, E = C.D, F.E


class ExecutionSettingsTests(unittest.TestCase):
    setUp = base.GeneratorTests.setUp
    fill = base.GeneratorTests.fill
    set = base.GeneratorTests.set
    independent = base.GeneratorTests.independent
    export = base.GeneratorTests.export

    def team(self):
        self.app._set_option("tournament_mode", "团体赛（以队伍为单位参赛）")

    def roundtrip(self):
        payload = self.export()
        F.write_json(self.path, payload)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.export()["event"], payload["event"])
        return payload

    def test_new_fields_start_blank_and_have_no_venue_settings(self):
        blank = C.ConfigApp(self.root)
        for code in O.NEW_STAGE_CODES:
            self.assertEqual(blank.stage_vars[0][code][1].get(), "", code)
        for code in O.NEW_GLOBAL_CODES:
            self.assertEqual(blank.option_vars[code][1].get(), "", code)
        self.assertFalse(any("court" in code or "venue" in code for code in W.GLOBAL_CODES + W.STAGE_CODES))

    def test_chase_fixes_bo_and_switch_scope_and_preserves_hidden_selections(self):
        self.team()
        self.set("best_of_sets", "三局两胜 BO3")
        self.set("switch_scope", "仅决胜小局")
        for code in ("best_of_sets", "last_weight", "team_match_termination", "switch_scope"):
            self.assertFalse(W.stage_item_visible(self.app, 0, code))
        stage = self.roundtrip()["event"]["stages"][0]
        self.assertEqual(stage["best_of_sets"], O.choices(W.BY_CODE["best_of_sets"])[0])
        self.assertEqual(stage["switch_scope"], "每个追分段")
        self.assertEqual(stage["team_result_basis"], "追分最终累计比分")
        self.assertEqual(stage["guess_unit"], "追分段")

    def test_bo_switch_scope_only_asks_when_multiple_sets(self):
        self.independent()
        self.assertFalse(W.stage_item_visible(self.app, 0, "switch_scope"))
        self.assertEqual(self.export()["event"]["stages"][0]["switch_scope"], "每小局")
        self.set("best_of_sets", "三局两胜 BO3")
        self.set("switch_scope", "")
        with self.assertRaisesRegex(ValueError, "换边提示适用小局"):
            self.export()
        self.set("switch_scope", "仅决胜小局")
        stage = self.roundtrip()["event"]["stages"][0]
        self.assertEqual(stage["switch_scope"], "仅决胜小局")
        self.assertEqual(stage["guess_unit"], "小局")

    def test_solo_has_no_lineup_or_team_termination_fields(self):
        self.independent()
        for code in W.LINEUP_CODES + ("team_match_termination", "last_weight", "team_tie_policy"):
            self.assertFalse(W.stage_item_visible(self.app, 0, code))
            self.assertNotIn(code, self.export()["event"]["stages"][0])

    def test_lineup_lock_controls_permissions_without_resetting_widgets(self):
        self.team()
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        row = page.stage_items[0]["lineup_lock"]
        self.set("lineup_lock", "对应项目开赛后锁定")
        self.assertTrue(W.stage_item_visible(self.app, 0, "team_player_rules.order_change_by"))
        self.set("team_player_rules.order_change_by", "由裁判修改")
        self.assertEqual(self.export()["event"]["stages"][0]["team_player_rules.order_change_by"], "由裁判修改")
        self.set("lineup_lock", "阵容发布后锁定")
        self.assertNotIn("team_player_rules.order_change_by", self.export()["event"]["stages"][0])
        self.assertEqual(self.app.stage_configs[0]["team_player_rules.order_change_by"], "由裁判修改")
        self.assertIs(page.stage_items[0]["lineup_lock"], row)

    def test_unlimited_appearances_zero_roundtrips_and_survives_draft(self):
        self.team()
        self.set("team_player_rules.max_appearances", 0)
        payload = self.roundtrip()
        self.assertEqual(payload["event"]["stages"][0]["team_player_rules.max_appearances"], 0)
        self.assertEqual(self.app.stage_vars[0]["team_player_rules.max_appearances"][1].get(), "0")
        self.app._save()
        reopened = C.ConfigApp(self.root)
        self.assertEqual(reopened.stage_vars[0]["team_player_rules.max_appearances"][1].get(), "0")

    def test_weighted_tie_detection_handles_dominant_last_project(self):
        self.team()
        self.independent()
        self.app.stage_configs[0]["games"] = [{"type": "无限制单打"}] * 3
        self.set("last_weight", "4")
        self.assertFalse(D.team_tie_possible(self.app.stage_configs[0]))
        self.assertFalse(W.stage_item_visible(self.app, 0, "team_tie_policy"))
        self.set("last_weight", "2")
        self.assertTrue(D.team_tie_possible(self.app.stage_configs[0]))
        self.set("team_tie_policy", "允许平局（仅循环赛）")
        with self.assertRaisesRegex(ValueError, "团体总胜场相同时"):
            self.export()
        self.set("team_tie_policy", "加赛指定项目")
        self.set("team_tiebreak_event", "混合双打")
        stage = self.roundtrip()["event"]["stages"][0]
        self.assertEqual(stage["team_tiebreak_event"], "混合双打")
        self.assertEqual(stage["team_result_basis"], "项目胜场加权合计")

    def test_round_robin_draw_points_and_nonnegative_values(self):
        self.team()
        self.fill(0, D.RR)
        self.independent()
        self.app.stage_configs[0]["games"] = [{"type": "无限制单打"}] * 2
        self.set("last_weight", "1")
        self.set("team_tie_policy", D.DRAW_ALLOWED)
        self.set("ranking_method", O.choices(W.BY_CODE["ranking_method"])[0])
        for code, value in (("points_win", 3), ("points_draw", 1), ("points_loss", 0), ("points_forfeit", 0)):
            self.set(code, value)
        stage = self.roundtrip()["event"]["stages"][0]
        self.assertEqual(stage["points_loss"], 0)
        self.assertEqual(stage["points_draw"], 1)
        self.assertEqual(stage["ranking_tie_fallback"], "抽签")
        self.set("points_draw", "3")
        with self.assertRaisesRegex(ValueError, "平局积分"):
            self.export()
        self.set("points_draw", "1")
        self.set("points_forfeit", "2")
        with self.assertRaisesRegex(ValueError, "排名积分须满足"):
            self.export()

    def test_simple_ranking_omits_points_even_if_hidden_values_are_invalid(self):
        self.fill(0, D.RR)
        for code in W.POINT_CODES:
            self.set(code, "invalid")
        stage = self.export()["event"]["stages"][0]
        self.assertFalse(any(code in stage for code in W.POINT_CODES))
        self.assertEqual(stage["ranking_tie_fallback"], "抽签")

    def test_single_group_derives_assignment_and_multiple_groups_require_choice(self):
        self.fill(0, D.RR)
        self.set("group_assignment", "")
        self.assertFalse(W.stage_item_visible(self.app, 0, "group_assignment"))
        self.assertEqual(self.export()["event"]["stages"][0]["group_assignment"], "全体同组")
        self.set("group_count", "4")
        self.assertTrue(W.stage_item_visible(self.app, 0, "group_assignment"))
        with self.assertRaisesRegex(ValueError, "分配到小组"):
            self.export()
        self.set("group_assignment", "组织者手动分组")
        self.roundtrip()

    def test_forfeit_points_are_hidden_when_no_forfeit_result_is_possible(self):
        self.fill(0, D.RR)
        self.set("ranking_method", O.choices(W.BY_CODE["ranking_method"])[0])
        self.app._set_option("walkover", "不启用")
        self.set("points_forfeit", "invalid")
        self.assertFalse(W.stage_item_visible(self.app, 0, "points_forfeit"))
        self.assertNotIn("points_forfeit", self.roundtrip()["event"]["stages"][0])

    def test_knockout_qualifiers_propagate_to_next_stage(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.set("knockout_finish", D.KO_STOP)
        self.set("knockout_qualifiers", "4")
        self.fill(1, D.RR)
        self.assertEqual(D.stage_context(self.app, 1)["available"], 4)
        self.assertEqual(D.stage_context(self.app, 0)["output"], 4)
        self.roundtrip()
        self.set("knockout_qualifiers", "3")
        with self.assertRaisesRegex(ValueError, "2的幂"):
            self.export()
        self.set("knockout_qualifiers", "16")
        with self.assertRaisesRegex(ValueError, "否则本阶段无需"):
            self.export()
        self.set("knockout_finish", D.KO_COMPLETE)
        self.export()

    def test_missing_knockout_output_blocks_next_stage_and_export(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(1)
        self.set("knockout_finish", "")
        self.set("knockout_qualifiers", "")
        self.assertIsNone(D.stage_context(self.app, 1)["available"])
        with self.assertRaisesRegex(ValueError, "参赛来源尚不能确定"):
            self.export()

    def test_double_elimination_stopping_early_does_not_ask_grand_final_reset(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, D.DE)
        self.fill(1)
        self.set("knockout_finish", D.KO_STOP)
        self.set("knockout_qualifiers", "4")
        self.assertFalse(W.stage_item_visible(self.app, 0, "grand_final_reset"))
        stage = self.roundtrip()["event"]["stages"][0]
        self.assertNotIn("grand_final_reset", stage)
        self.set("knockout_finish", D.KO_COMPLETE)
        self.assertTrue(W.stage_item_visible(self.app, 0, "grand_final_reset"))

    def test_placement_uses_its_source_without_extra_knockout_output_settings(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(1, D.PLACEMENT)
        self.set("placement_source", D.PLACEMENT_BRONZE, 1)
        self.set("knockout_finish", "")
        self.set("knockout_qualifiers", "")
        self.assertFalse(W.stage_item_visible(self.app, 0, "knockout_finish"))
        self.assertEqual(D.stage_context(self.app, 1)["available"], 2)
        self.roundtrip()

    def test_cross_draw_is_only_offered_for_two_groups_two_qualifiers(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, D.RR)
        self.fill(1)
        crossing = next(c for c in O.choices(W.BY_CODE["draw_method"]) if c.startswith("两组交叉"))
        self.set("group_count", "2")
        self.set("advancement_count", "2")
        self.assertIn(crossing, W.item_choices(self.app, 1, "draw_method"))
        self.set("draw_method", crossing, 1)
        self.roundtrip()
        self.set("group_count", "4")
        self.assertNotIn(crossing, W.item_choices(self.app, 1, "draw_method"))
        with self.assertRaisesRegex(ValueError, "签位编排方式"):
            self.export()

    def test_no_avoidance_and_impossible_split_are_checked(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, D.RR)
        self.fill(1)
        self.set("group_count", "4")
        self.set("advancement_count", "3")
        self.set("avoidance_rules.knockout", "不回避", 1)
        self.assertEqual(self.roundtrip()["event"]["stages"][1]["avoidance_rules.knockout"], "不回避")
        impossible = O.choices(W.BY_CODE["avoidance_rules.knockout"])[1]
        self.assertNotIn(impossible, W.item_choices(self.app, 1, "avoidance_rules.knockout"))
        self.set("avoidance_rules.knockout", impossible, 1)
        with self.assertRaisesRegex(ValueError, "首轮回避"):
            self.export()

    def test_singleton_round_robin_groups_are_not_executable(self):
        self.fill(0, D.RR)
        self.set("group_count", "16")
        with self.assertRaisesRegex(ValueError, "每组至少需要2"):
            self.export()

    def test_forfeit_and_guess_settings_only_export_when_applicable(self):
        self.app._set_option("walkover", "不启用")
        self.app._set_option("guess_enabled", "不开设比赛竞猜")
        self.app._set_option("forfeit_stats", "bad")
        self.app._set_option("guess_exception_policy", "bad")
        event = self.roundtrip()["event"]
        self.assertNotIn("forfeit_stats", event)
        self.assertNotIn("guess_exception_policy", event)
        self.assertNotIn("guess_unit", event["stages"][0])
        self.app._set_option("retirement", "保留已完赛成绩（未打判负）")
        with self.assertRaisesRegex(ValueError, "比分统计"):
            self.export()
        self.app._set_option("forfeit_stats", O.choices(W.BY_CODE["forfeit_stats"])[1])
        self.app._set_option("retirement_scope", "整场赛事")
        event = self.roundtrip()["event"]
        self.assertEqual(event["retirement_scope"], "整场赛事")

    def test_lineup_flow_checks_double_partners_gender_and_total_appearances(self):
        male, female = {"gender": "男"}, {"gender": "女"}
        self.assertFalse(E.lineup_possible([male], ["无限制双打"], 0))
        self.assertFalse(E.lineup_possible([male, male], ["混合双打"], 2))
        self.assertTrue(E.lineup_possible([male, female], ["混合双打"], 1))
        self.assertFalse(E.lineup_possible([male, female], ["混合双打"] * 2, 1))
        self.assertTrue(E.lineup_possible([male, female], ["混合双打"] * 2, 2))

    def test_imported_roster_is_checked_against_project_capacity(self):
        ok, data = C.roster.parse_file(base.ROOT / "examples" / "rosters" / "参赛名单测试表_12队8人.xlsx")
        self.assertTrue(ok, data)
        self.app.roster_data = data
        self.team()
        self.app.participant_count.set(str(len(data["units"])))
        self.app.stage_configs[0]["games"] = [{"type": "无限制双打"}] * 5
        self.set("team_player_rules.max_appearances", "1")
        with self.assertRaisesRegex(ValueError, "出场次数上限内"):
            self.export()
        self.set("team_player_rules.max_appearances", "2")
        self.roundtrip()

    def test_solo_doubles_and_multiple_independent_projects_are_rejected(self):
        self.app.stage_configs[0]["games"] = [{"type": "无限制双打"}]
        with self.assertRaisesRegex(ValueError, "未定义搭档"):
            self.export()
        self.app.stage_configs[0]["games"] = [{"type": "无限制单打"}] * 2
        self.independent()
        with self.assertRaisesRegex(ValueError, "每阶段只设置一项"):
            self.export()

    def test_later_stage_capacity_checks_candidates_without_rejecting_eliminated_teams(self):
        ok, data = C.roster.parse_file(base.ROOT / "examples" / "rosters" / "参赛名单测试表_12队8人.xlsx")
        self.assertTrue(ok, data)
        for member in data["units"][0]["all_members"]:
            member["gender"] = "男"
        self.app.roster_data = data
        self.team()
        self.app.participant_count.set("12")
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, D.RR)
        self.app.stage_configs[0]["games"] = [{"type": "无限制单打"}]
        self.set("group_count", "4")
        self.set("advancement_count", "1")
        self.fill(1)
        self.app.stage_configs[1]["games"] = [{"type": "混合双打"}]
        self.export()  # 后续4队尚未确定，不应强制原始12队都能打混双。
        for unit in data["units"][:9]:
            for member in unit["all_members"]:
                member["gender"] = "男"
        with self.assertRaisesRegex(ValueError, "能完成本阶段阵容的队伍仅3队"):
            self.export()

    def test_solo_roster_gender_and_malformed_roster_are_checked(self):
        self.app.roster_data = {"mode": "solo", "units": [{"name": "甲", "gender": "男"}, {"name": "乙", "gender": "女"}]}
        self.app.participant_count.set("2")
        with self.assertRaisesRegex(ValueError, "项目性别要求"):
            self.export()
        self.app.stage_configs[0]["games"] = [{"type": "无限制单打"}]
        self.export()
        payload = self.export()
        payload["event"]["participants"]["units"] = ["invalid", "invalid"]
        F.write_json(self.path, payload)
        self.assertFalse(C.read_import_payload(self.path)[0])

    def test_legacy_v3_import_leaves_new_choices_blank_without_writing(self):
        payload = self.export()
        payload["version"] = 3
        payload["event"].pop("execution_rules_version")
        for code in O.NEW_GLOBAL_CODES:
            payload["event"].pop(code, None)
        for stage in payload["event"]["stages"]:
            for code in set(O.NEW_STAGE_CODES) | E.DERIVED_STAGE_CODES:
                stage.pop(code, None)
        F.write_json(self.path, payload)
        original = self.path.read_bytes()
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.path.read_bytes(), original)
        self.assertIn("v3", self.app.migration_notice)
        self.assertEqual(self.app.opt_value("retirement_scope"), "")
        self.assertEqual(self.app.stage_configs[0]["draw_method"], "")
        with self.assertRaises(ValueError):
            self.export()
        self.fill(0)
        for code in O.NEW_GLOBAL_CODES:
            self.app._set_option(code, O.choices(W.BY_CODE[code])[0])
        self.assertEqual(self.export()["version"], 4)

    def test_v4_rejects_missing_rules_and_inconsistent_derived_fields(self):
        valid = self.export()
        for change in (lambda p: p["event"].pop("retirement_scope"),
                       lambda p: p["event"].pop("participant_count"),
                       lambda p: p["event"].update(execution_rules_version=99),
                       lambda p: p["event"]["stages"][0].update(guess_unit="整项对局"),
                       lambda p: p["event"]["stages"][0].update(best_of_sets="三局两胜 BO3"),
                       lambda p: p["event"]["stages"][0].pop("draw_method")):
            bad = copy.deepcopy(valid)
            change(bad)
            F.write_json(self.path, bad)
            self.assertFalse(C.read_import_payload(self.path)[0])

    def test_numeric_booleans_are_rejected_and_new_errors_are_locatable(self):
        self.team()
        payload = self.export()
        payload["event"]["stages"][0]["team_player_rules.max_appearances"] = False
        F.write_json(self.path, payload)
        self.assertFalse(C.read_import_payload(self.path)[0])
        self.set("team_player_rules.max_appearances", "-1")
        self.app._show_stage(3)
        page = self.app.stage_holder.winfo_children()[0]
        key = (0, "team_player_rules.max_appearances")
        self.assertTrue(page.validation_targets[key][0]["widget"].cget("text").startswith("！"))


if __name__ == "__main__":
    unittest.main()
