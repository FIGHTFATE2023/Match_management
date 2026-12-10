"""配置生成器回归：临时目录、隐藏窗口，不访问比赛数据库。"""
import copy
import json
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import configure_event as C
import config_wizard as W
import config_options as O
import config_contract as F

RR = "单循环赛 Round Robin"
SE = "单败淘汰赛 Single Elimination"
DE = "双败淘汰赛 Double Elimination"


class GeneratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "event.json"
        self.patches = [mock.patch.object(C.file_store, "CONFIG_PATH", self.path),
                        mock.patch.object(C.roster, "load", return_value=None),
                        mock.patch.object(C.messagebox, "showinfo"),
                        mock.patch.object(C.messagebox, "showwarning"),
                        mock.patch.object(C.messagebox, "showerror"),
                        mock.patch.object(C.messagebox, "askyesno", return_value=True)]
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.update()
        self.addCleanup(self.root.destroy)
        self.app = C.ConfigApp(self.root)
        self.app.event_name.set("测试赛事")
        self.app.participant_count.set("16")
        self.app.stage_count.set("1")
        for code, value in {"tournament_mode": "单人赛（个人独立参赛）", "referee_source": "由参赛选手作为裁判", "guess_enabled": "开设比赛竞猜", "match_end_decider": "由裁判判定", "end_confirm_count": "1", "walkover": "裁判页按钮判定（赛前弃权/迟到判负，系统不计时）", "retirement": "标准国际规则（成绩全清）"}.items():
            self.app._set_option(code, value)
        for code in O.NEW_GLOBAL_CODES:
            self.app._set_option(code, O.choices(W.BY_CODE[code])[0])
        self.fill(0)

    def fill(self, i, stage=SE):
        # 测试明确选择一套完整设置，不再依赖产品初始默认值。
        for code in W.STAGE_CODES:
            if self.app.stage_vars[i][code][1].get():
                continue
            item = W.BY_CODE[code]
            value = O.BASIC_SCORING_DEFAULTS.get(code) or item.get("default")
            if not value:
                value = "2" if code == "advancement_count" else (O.choices(item)[0] if item["type"] != "数值" else "1")
            self.app._set_stage_option(i, code, value)
        self.app._set_stage_option(i, "stage_type", stage)
        self.app._set_stage_option(i, "advancement_count", "2")
        self.app.stage_configs[i]["games"] = [{"type": "女子单打"}]
        self.app._sync_all()

    def set(self, code, value, i=0):
        self.app._set_stage_option(i, code, value)
        self.app._sync_all()

    def independent(self):
        self.set("scoring_scheme", O.choices(W.BY_CODE["scoring_scheme"])[1])
        self.set("points_per_set", "21分制")

    def export(self):
        return C.build_export_payload(self.app)

    def test_canonical_output_has_no_conflicting_snapshots(self):
        self.independent()
        data = self.export()
        self.assertEqual(data["version"], 4)
        self.assertEqual(set(data), {"format", "version", "exported_at", "event"})
        stage = data["event"]["stages"][0]
        self.assertIn("独立", stage["scoring_scheme"])
        self.assertEqual(stage["points_per_set"], "21分制")
        self.assertEqual(stage["games"], [{"type": "女子单打"}])
        self.assertNotIn("base_step", stage)
        self.assertNotIn("ranking_method", stage)

    def test_chase_output_excludes_independent_fields(self):
        stage = self.export()["event"]["stages"][0]
        self.assertEqual(stage["base_step"], 15)
        self.assertNotIn("points_per_set", stage)
        self.assertNotIn("last_weight", stage)
        self.assertNotIn("deuce_and_cap", stage)

    def test_export_import_roundtrip(self):
        self.independent()
        payload = self.export()
        F.write_json(self.path, payload)
        ok, raw = C.read_import_payload(self.path)
        self.assertTrue(ok, raw)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.export()["event"], payload["event"])

    def test_incomplete_export_rejected(self):
        self.app.stage_configs[0]["games"] = []
        with self.assertRaisesRegex(ValueError, "对局"):
            self.export()

    def test_empty_name_rejected(self):
        self.app.event_name.set("")
        with self.assertRaisesRegex(ValueError, "赛事名称"):
            self.export()

    def test_export_button_never_opens_save_dialog_if_invalid(self):
        self.app.stage_configs[0]["games"] = []
        with mock.patch("tkinter.filedialog.asksaveasfilename") as choose:
            self.app._export_file()
            choose.assert_not_called()
        self.assertEqual(self.app.current, 3)

    def test_summary_validates_on_entry_without_file_dialog_or_write(self):
        self.set("draw_size", "4")
        self.app._show_stage(2)
        with mock.patch("tkinter.filedialog.asksaveasfilename") as choose, mock.patch.object(F, "write_json") as write:
            self.app._next()
            self.assertEqual(self.app.current, 3)
            page = self.app.stage_holder.winfo_children()[0]
            self.assertIn("校验未通过", page.validation_result_label.cget("text"))
            self.assertEqual(len(page.validation_links), len(self.app.validation_errors))
            self.assertEqual(str(self.app.export_btn.cget("state")), "disabled")
            self.app.export_btn.invoke()
            choose.assert_not_called()
            write.assert_not_called()
        label = page.validation_targets[(0, "draw_size")][0]["widget"]
        self.assertTrue(label.cget("text").startswith("！"))
        self.assertEqual(str(label.cget("foreground")), "#B3261E")
        self.assertIn("！", self.app.progress_buttons["stage"].cget("text"))
        self.assertIn("！", self.app.progress_buttons["confirm"].cget("text"))
        C.messagebox.showwarning.assert_not_called()

    def test_summary_passes_before_export_and_enables_button(self):
        with mock.patch("tkinter.filedialog.asksaveasfilename") as choose, mock.patch.object(F, "write_json") as write:
            self.app._show_stage(3)
            page = self.app.stage_holder.winfo_children()[0]
            self.assertIn("校验通过", page.validation_result_label.cget("text"))
            self.assertEqual(str(page.validation_result_label.cget("foreground")), "#2E7D32")
            self.assertEqual(page.validation_links, [])
            self.assertEqual(str(self.app.export_btn.cget("state")), "normal")
            choose.assert_not_called()
            write.assert_not_called()

    def test_summary_problem_link_opens_section_and_marks_exact_input(self):
        self.set("draw_size", "4")
        self.app.section_states[(0, "topology")] = False
        self.app._show_stage(3)
        summary = self.app.stage_holder.winfo_children()[0]
        summary.validation_links[0].invoke()
        self.root.update()
        self.assertEqual(self.app.current, 1)
        self.assertTrue(self.app.section_states[(0, "topology")])
        page = self.app.stage_holder.winfo_children()[0]
        row = page.stage_items[0]["draw_size"]
        spin = row.winfo_children()[0].winfo_children()[0]
        self.assertEqual(row.cget("style"), "ValidationError.TLabelframe")
        self.assertTrue(row.cget("text").startswith("！"))
        self.assertEqual(spin.cget("style"), "ValidationError.TSpinbox")
        self.assertTrue(page.badges[(0, "topology")].cget("text").startswith("！"))
        self.assertFalse(page.stage_items[0]["best_of_sets"].cget("text").startswith("！"))
        self.set("draw_size", "16")
        self.assertIs(page.stage_items[0]["draw_size"], row)
        self.assertFalse(row.cget("text").startswith("！"))
        self.assertNotEqual(row.cget("style"), "ValidationError.TLabelframe")
        self.assertNotEqual(spin.cget("style"), "ValidationError.TSpinbox")
        self.assertEqual(page.badges[(0, "topology")].cget("text"), "✓ 已完成")
        self.assertEqual(str(self.app.export_btn.cget("state")), "normal")
        self.assertIn("校验通过", self.app.status.get())
        self.app._show_stage(3)
        self.assertIn("校验通过", self.app.stage_holder.winfo_children()[0].validation_result_label.cget("text"))

    def test_summary_marks_global_errors_and_clears_them_on_fix(self):
        self.app._set_option("end_confirm_count", "99")
        self.app._show_stage(3)
        summary = self.app.stage_holder.winfo_children()[0]
        label = summary.validation_targets[(None, "end_confirm_count")][0]["widget"]
        self.assertTrue(label.cget("text").startswith("！"))
        summary.validation_links[0].invoke()
        self.root.update()
        self.assertEqual(self.app.current, 2)
        page = self.app.stage_holder.winfo_children()[0]
        self.assertTrue(page.confirmation_row.cget("text").startswith("！"))
        self.app._set_option("end_confirm_count", "1")
        self.assertFalse(page.confirmation_row.cget("text").startswith("！"))
        self.assertEqual(str(self.app.export_btn.cget("state")), "normal")

    def test_summary_can_report_invalid_first_page_and_stage_count(self):
        self.app.event_name.set("")
        self.app.participant_count.set("1")
        self.app.stage_count.set("17")
        self.set("base_step", "0")
        self.app.progress_buttons["confirm"].invoke()
        self.assertEqual(self.app.current, 3)
        page = self.app.stage_holder.winfo_children()[0]
        for code in ("event_name", "participant_count", "stage_count"):
            self.assertTrue(page.validation_targets[(None, code)][0]["widget"].cget("text").startswith("！"))
        issue = next(issue for issue in self.app.validation_errors if "stage_count" in issue.fields)
        self.app._show_validation_issue(issue)
        self.root.update()
        self.assertEqual(self.app.current, 0)
        page = self.app.stage_holder.winfo_children()[0]
        label = page.validation_targets[(None, "event_name")][0]["widget"]
        self.assertEqual(str(label.cget("foreground")), "#B3261E")
        issue = next(issue for issue in self.app.validation_errors if "base_step" in issue.fields)
        self.app._show_validation_issue(issue)
        self.root.update()
        self.assertEqual(self.app.current, 1)
        self.assertEqual(len(self.app.stage_configs), 1)

    def test_summary_marks_games_and_excludes_inapplicable_fields(self):
        self.app.stage_configs[0]["games"] = []
        self.set("custom_points", "0")  # 追分制不使用该字段。
        self.app._show_stage(3)
        page = self.app.stage_holder.winfo_children()[0]
        self.assertTrue(page.validation_targets[(0, "games")][0]["widget"].cget("text").startswith("！"))
        self.assertNotIn((0, "custom_points"), page.validation_targets)
        issue = next(issue for issue in self.app.validation_errors if "games" in issue.fields)
        self.app._show_validation_issue(issue)
        self.root.update()
        page = self.app.stage_holder.winfo_children()[0]
        self.assertEqual(page.game_lists[0].cget("foreground"), "#B3261E")
        self.app.stage_configs[0]["games"] = [{"type": "女子单打"}]
        page._refresh_stage(0)
        self.assertNotEqual(page.game_lists[0].cget("foreground"), "#B3261E")

    def test_summary_validation_updates_when_configuration_changes(self):
        self.app._show_stage(3)
        page = self.app.stage_holder.winfo_children()[0]
        self.set("draw_size", "4")
        self.assertIn("校验未通过", page.validation_result_label.cget("text"))
        self.set("draw_size", "16")
        self.assertIn("校验通过", page.validation_result_label.cget("text"))
        label = page.validation_targets[(0, "draw_size")][0]["widget"]
        self.assertIn("16", label.cget("text"))
        self.assertFalse(label.cget("text").startswith("！"))

    def test_export_validates_and_builds_payload_before_save_dialog(self):
        def changed_in_dialog(**kwargs):
            self.assertEqual(F.validate(self.app), [])
            return str(self.path)
        with mock.patch.object(C, "build_export_payload", wraps=C.build_export_payload) as build, mock.patch("tkinter.filedialog.asksaveasfilename", side_effect=changed_in_dialog) as choose:
            order = mock.Mock()
            order.attach_mock(build, "build")
            order.attach_mock(choose, "choose")
            self.app._export_file()
        self.assertEqual([call[0] for call in order.mock_calls[:2]], ["build", "choose"])
        self.assertTrue(self.path.exists())

    def test_invalid_advancement_rejected(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(1)
        self.fill(0, RR)
        self.set("grouping_method", "指定每组人数（自动计算组数）")
        self.set("players_per_group", "4")
        self.set("advancement_count", "99")
        with self.assertRaisesRegex(ValueError, "晋级名额"):
            self.export()

    def test_cap_below_target_rejected(self):
        self.independent()
        self.set("deuce_and_cap", "净胜2分，最高N分封顶")
        self.set("deuce_and_cap_n", "1")
        with self.assertRaisesRegex(ValueError, "封顶分数不能"):
            self.export()

    def test_custom_odd_target_and_even_rejection(self):
        self.independent()
        self.set("points_per_set", "自定义分数（仅允许奇数）")
        self.set("custom_points", "25")
        self.assertEqual(self.export()["event"]["stages"][0]["custom_points"], 25)
        self.set("custom_points", "24")
        with self.assertRaisesRegex(ValueError, "奇数"):
            self.export()

    def test_switch_and_guess_thresholds_rejected(self):
        self.set("switch_offset", "99")
        self.set("guess_step", "99")
        with self.assertRaisesRegex(ValueError, "换边提示分"):
            self.export()

    def test_typed_stage_count_syncs_on_navigation(self):
        self.app.stage_count.set("3")
        self.app._next()
        self.assertEqual(len(self.app.stage_configs), 3)
        self.assertEqual(self.app.current, 1)

    def test_bad_stage_count_blocks_export_and_draft(self):
        for value in ("abc", "0", "17", "2.5"):
            self.app.stage_count.set(value)
            with self.assertRaises(ValueError):
                self.export()
            self.assertFalse(self.app._save())
        C.messagebox.showwarning.assert_not_called()
        self.assertIn("阶段数量", self.app.status.get())
        self.assertEqual(self.app.current, 0)
        self.assertTrue(self.app._validation_checked)

    def test_removed_stage_restored_on_add(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.set("base_step", "37", 1)
        self.app.stage_count.set("1")
        self.app._on_stage_count_change()
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.assertEqual(self.app.stage_configs[1]["base_step"], "37")

    def test_stage_removal_needs_no_confirmation_and_can_restore(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.set("base_step", "37", 1)
        self.app.stage_count.set("1")
        with mock.patch.object(C.messagebox, "askyesno") as ask:
            self.assertTrue(self.app._resize_stages())
            ask.assert_not_called()
        self.assertEqual(len(self.app.stage_configs), 1)
        self.app.stage_count.set("2")
        self.app._resize_stages()
        self.assertEqual(self.app.stage_configs[1]["base_step"], "37")

    def test_draft_allows_incomplete_and_reopens_all_data(self):
        self.app.stage_configs[0]["games"] = []
        self.app.tpl_key.set(C.R.INDEPENDENT_RULE_KEY)
        self.app.roster_data = {"mode": "solo", "units": [{"name": "选手"}]}
        self.assertTrue(self.app._save())
        self.assertFalse(self.path.exists())
        reopened = C.ConfigApp(self.root)
        self.assertEqual(reopened.event_name.get(), "测试赛事")
        self.assertEqual(reopened.tpl_key.get(), C.R.INDEPENDENT_RULE_KEY)
        self.assertEqual(reopened.roster_data, self.app.roster_data)
        self.assertEqual(reopened.stage_configs[0]["games"], [])

    def test_clear_roster_only_changes_editor_until_save(self):
        with mock.patch.object(C.roster, "clear") as clear:
            self.app.roster_data = {"mode": "solo", "units": []}
            self.app._clear_roster()
            clear.assert_not_called()
        self.assertIsNone(self.app.roster_data)

    def test_dirty_close_cancel(self):
        with mock.patch.object(C, "ask_save_changes", return_value=None):
            self.app._close()
        self.assertTrue(self.root.winfo_exists())

    def test_clean_state_no_discard_question(self):
        self.app._save()
        with mock.patch.object(C.messagebox, "askyesno") as ask:
            self.assertTrue(self.app._confirm_discard())
            ask.assert_not_called()

    def test_reset_cancel_keeps_values(self):
        with mock.patch.object(C.messagebox, "askyesno", return_value=False):
            self.app._reset_defaults()
        self.assertEqual(self.app.event_name.get(), "测试赛事")

    def test_first_stage_knockout_has_third_place(self):
        self.assertIn("third_place_match", W.topology_codes(self.app, 0))

    def test_stage_and_scoring_open_without_previous_games(self):
        self.app.stage_configs[0]["games"] = []
        self.assertTrue(W.section_open(self.app, 0, "scoring"))
        self.assertTrue(W.stage_block_open(self.app, 1))

    def test_ranking_single_choice_and_only_round_robin(self):
        self.assertNotIn("tie_breaking_rules.intl", W.STAGE_CODES)
        self.assertNotIn("tie_breaking_rules.simple", W.STAGE_CODES)
        self.assertFalse(W.stage_item_visible(self.app, 0, "ranking_method"))
        self.fill(0, RR)
        self.assertTrue(W.stage_item_visible(self.app, 0, "ranking_method"))

    def test_local_refresh_and_scoring_preview(self):
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        holder = page.stage_holders[0]
        page._refresh_stage(0)
        self.root.update()
        self.assertIs(page.stage_holders[0], holder)
        self.assertIn("15", self.app._scoring_preview(0))
        self.independent()
        self.assertIn("21", self.app._scoring_preview(0))

    def test_all_pages_render_in_both_scoring_modes(self):
        for independent in (False, True):
            if independent:
                self.independent()
            for page in range(4):
                self.app._show_stage(page)
                self.root.update()

    def test_new_file_rejects_malformed_and_missing_settings(self):
        payload = self.export()
        for mutate in (lambda d: d["event"].update(stages="bad"),
                       lambda d: d["event"]["stages"][0].update(draw_size=True),
                       lambda d: d["event"]["stages"][0].pop("base_step"),
                       lambda d: d["event"]["stages"][0].update(games=[])):
            bad = copy.deepcopy(payload)
            mutate(bad)
            F.write_json(self.path, bad)
            self.assertFalse(C.read_import_payload(self.path)[0])

    def test_legacy_import_and_ranking_migration(self):
        legacy = {"format": C.CONFIG_FILE_FORMAT, "version": 2, "event_name": "旧赛事",
                  "ui_options": {"_stage_count": "1", "_stages": [{"stage_type": RR,
                  "tie_breaking_rules.intl": "启用", "tie_breaking_rules.simple": "不启用"}]}}
        F.write_json(self.path, legacy)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.app.event_name.get(), "旧赛事")
        self.assertIn("国际", self.app.stage_configs[0]["ranking_method"])

    def test_export_file_matches_preview_and_saves_draft(self):
        self.independent()
        with mock.patch("tkinter.filedialog.asksaveasfilename", return_value=str(self.path)):
            self.app._export_file()
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(payload["event"]["stages"][0]["points_per_set"], "21分制")
        self.assertTrue(C.draft_path().exists())

    def test_reserved_draft_filename_cannot_be_exported(self):
        self.app._save()
        before = C.draft_path().read_bytes()
        with mock.patch("tkinter.filedialog.asksaveasfilename", return_value=str(C.draft_path())):
            self.app._export_file()
        self.assertEqual(C.draft_path().read_bytes(), before)

    def test_multistage_export_import_preserves_distinct_rules(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(1, DE)
        self.set("scoring_scheme", O.choices(W.BY_CODE["scoring_scheme"])[1], 1)
        self.set("points_per_set", "31分制", 1)
        self.set("base_step", "27")
        self.set("guess_step", "20")
        payload = self.export()
        F.write_json(self.path, payload)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.export()["event"], payload["event"])

    def test_collapsed_section_survives_refresh(self):
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        def find(w, text):
            for child in w.winfo_children():
                if child.winfo_class() == "TButton" and str(child.cget("text")).startswith(text):
                    return child
                found = find(child, text)
                if found:
                    return found
        find(page, "▼ ⑤").invoke()
        self.assertFalse(self.app.section_states[(0, "scoring")])
        page._refresh_stage(0)
        find(page, "▶ ⑤").invoke()
        self.assertTrue(self.app.section_states[(0, "scoring")])

    def test_import_cancel_preserves_unsaved_values(self):
        F.write_json(self.path, self.export())
        self.app.event_name.set("尚未保存")
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)), mock.patch.object(C.messagebox, "askyesno", return_value=False):
            self.app._import_file()
        self.assertEqual(self.app.event_name.get(), "尚未保存")

    def test_flat_legacy_stage_settings_are_not_lost(self):
        legacy = {"format": C.CONFIG_FILE_FORMAT, "version": 1,
                  "ui_options": {"stage_type": DE, "base_step": "27"}}
        F.write_json(self.path, legacy)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.app.stage_configs[0]["stage_type"], DE)
        self.assertEqual(self.app.stage_configs[0]["base_step"], "27")

    def test_legacy_v1_basics_import_preserves_first_stage(self):
        legacy = {"format": C.CONFIG_FILE_FORMAT, "version": 1,
                  "basics": {"base_step": "31"},
                  "ui_options": {"_stage_count": "1", "_stages": [{}]}}
        F.write_json(self.path, legacy)
        ok, raw = C.read_import_payload(self.path)
        self.assertTrue(ok, raw)
        self.assertEqual(raw["ui_options"]["_stages"][0]["base_step"], "31")

    def test_quantity_required_before_leaving_first_page(self):
        self.app.participant_count.set("")
        self.app._next()
        self.assertEqual(self.app.current, 0)
        with self.assertRaisesRegex(ValueError, "参赛数量"):
            self.export()

    def test_manual_quantity_saved_and_exported(self):
        self.app.participant_count.set("12")
        self.assertEqual(self.export()["event"]["participant_count"], 12)
        self.app._save()
        reopened = C.ConfigApp(self.root)
        self.assertEqual(reopened.participant_count.get(), "12")

    def test_roster_import_detects_quantity_and_shows_every_member(self):
        self.app._set_option("tournament_mode", "团体赛（以队伍为单位参赛）")
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(ROOT / "examples" / "rosters" / "参赛名单测试表_12队8人.xlsx")):
            self.app._import_roster()
        self.assertEqual(self.app.participant_count.get(), "12")
        text = self.app.roster_preview.get()
        for team in self.app.roster_data["units"]:
            self.assertIn(team["name"], text)
            for member in team["all_members"]:
                self.assertIn(member["name"], text)
        self.assertNotIn("省略", text)
        self.assertNotIn("…", text)
        page = self.app.stage_holder.winfo_children()[0]
        self.assertEqual(str(page.quantity_input.cget("state")), "readonly")
        self.app._show_stage(3)
        texts = []
        def collect(w):
            if w.winfo_class() == "Text":
                texts.append(w.get("1.0", "end"))
            for child in w.winfo_children():
                collect(child)
        collect(self.app.stage_holder)
        self.assertTrue(any(text.strip() in v for v in texts))

    def test_count_is_used_for_group_and_draw_limits(self):
        self.app.participant_count.set("3")
        self.fill(0, RR)
        self.set("group_count", "4")
        with self.assertRaisesRegex(ValueError, "最多 3"):
            self.export()
        self.fill(0, SE)
        self.set("draw_size", "2")
        with self.assertRaisesRegex(ValueError, "至少 3"):
            self.export()

    def test_one_qualifier_per_group_omits_avoidance(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.set("group_count", "4")
        self.set("advancement_count", "1")
        self.fill(1)
        self.set("draw_size", "4", 1)
        self.assertFalse(W.stage_item_visible(self.app, 1, "avoidance_rules.knockout"))
        self.assertNotIn("avoidance_rules.knockout", self.export()["event"]["stages"][1])
        self.set("advancement_count", "2")
        self.set("draw_size", "8", 1)
        self.assertTrue(W.stage_item_visible(self.app, 1, "avoidance_rules.knockout"))
        self.assertIn("avoidance_rules.knockout", self.export()["event"]["stages"][1])

    def test_uneven_grouping_checks_smallest_group_and_next_stage(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(1)
        self.app.participant_count.set("10")
        self.fill(0, RR)
        self.set("group_count", "3")
        self.set("advancement_count", "4")
        with self.assertRaisesRegex(ValueError, "最多 3"):
            self.export()

    def test_selected_option_explanation_changes_live(self):
        self.fill(0, RR)
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        labels = []
        def collect(w):
            if w.winfo_class() == "TLabel":
                labels.append(str(w.cget("text")))
            for child in w.winfo_children():
                collect(child)
        self.set("best_of_sets", "三局两胜 BO3")
        collect(page)
        self.assertTrue(any("先赢两局" in t for t in labels))
        labels.clear()
        self.set("best_of_sets", "五局三胜 BO5")
        collect(page)
        self.assertTrue(any("先赢三局" in t for t in labels))
        self.assertFalse(any("先赢两局" in t for t in labels))

    def test_completion_badge_invalidates_on_edit(self):
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        badge = page.badges[(0, "scoring")]
        self.assertEqual(badge.cget("text"), "✓ 已完成")
        self.set("base_step", "0")
        self.assertEqual(badge.cget("text"), "待完善")
        self.set("base_step", "15")
        self.assertEqual(badge.cget("text"), "✓ 已完成")

    def test_top_steps_complete_and_click_to_navigate(self):
        self.assertIn("type", self.app.completed)
        self.assertNotIn("operations", self.app.completed)
        for i in (1, 2, 3):
            self.app._show_stage(i)
        self.assertEqual(self.app.completed, set(W.PAGE_KEYS))
        self.assertIn("已完成", self.app.progress_buttons["confirm"].cget("text"))
        self.app.progress_buttons["type"].invoke()
        self.assertEqual(self.app.current, 0)
        self.app.progress_buttons["stage"].invoke()
        self.assertEqual(self.app.current, 1)

    def test_top_completion_invalidates_live_and_keeps_edits_on_jump(self):
        self.app._show_stage(1)
        self.app._show_stage(3)
        self.set("base_step", "0")
        self.assertNotIn("stage", self.app.completed)
        self.assertNotIn("confirm", self.app.completed)
        self.assertNotIn("已完成", self.app.progress_buttons["stage"].cget("text"))
        self.app.progress_buttons["type"].invoke()
        self.assertEqual(self.app.current, 0)
        self.assertEqual(self.app.stage_configs[0]["base_step"], "0")
        self.set("base_step", "15")
        self.assertIn("stage", self.app.completed)
        self.assertNotIn("confirm", self.app.completed)
        self.app._show_stage(3)
        self.assertIn("confirm", self.app.completed)

    def test_top_jump_requires_valid_event_information(self):
        self.app.progress_buttons["operations"].invoke()
        self.assertEqual(self.app.current, 2)
        self.app._show_stage(0)
        self.app.participant_count.set("")
        self.app.progress_buttons["operations"].invoke()
        self.assertEqual(self.app.current, 0)
        self.assertNotIn("type", self.app.completed)
        self.assertNotIn("confirm", self.app.completed)

    def test_top_completion_rechecks_upstream_scope(self):
        self.app._show_stage(1)
        self.assertIn("stage", self.app.completed)
        self.app.participant_count.set("32")
        self.assertNotIn("stage", self.app.completed)
        self.set("draw_size", "32")
        self.assertIn("stage", self.app.completed)

    def test_solo_fixed_referee_end_and_team_can_choose_captain(self):
        self.assertEqual(self.app.opt_value("match_end_decider"), "由裁判判定")
        self.app._set_option("tournament_mode", "团体赛（以队伍为单位参赛）")
        self.app._set_option("match_end_decider", "由队长判定")
        self.assertEqual(self.export()["event"]["match_end_decider"], "由队长判定")
        self.app._set_option("tournament_mode", "单人赛（个人独立参赛）")
        self.assertEqual(self.app.opt_value("match_end_decider"), "由裁判判定")
        self.app._set_option("match_end_decider", "由队长判定")
        self.assertEqual(self.app.opt_value("match_end_decider"), "由裁判判定")

    def test_solo_operations_has_no_captain_selection(self):
        self.app._show_stage(2)
        choices = []
        labels = []
        def collect(widget):
            if widget.winfo_class() == "TCombobox":
                choices.extend(widget.cget("values"))
            if widget.winfo_class() == "TLabel":
                labels.append(str(widget.cget("text")))
            for child in widget.winfo_children():
                collect(child)
        collect(self.app.stage_holder)
        self.assertNotIn("由队长判定", choices)
        self.assertTrue(any("单人赛固定" in text for text in labels))
        self.app._set_option("tournament_mode", "团体赛（以队伍为单位参赛）")
        self.app._show_stage(2)
        choices.clear()
        collect(self.app.stage_holder)
        self.assertIn("由队长判定", choices)

    def test_separate_referees_required_and_duplicate_names_rejected(self):
        self.app._set_option("referee_source", "单独设置裁判")
        with self.assertRaisesRegex(ValueError, "至少填写一名裁判"):
            self.export()
        self.app.referee_names.set("裁判甲\n裁判甲")
        with self.assertRaisesRegex(ValueError, "重复姓名"):
            self.export()
        self.app.referee_names.set("裁判甲\n裁判乙")
        self.assertEqual(self.export()["event"]["referees"], ["裁判甲", "裁判乙"])
        self.app._set_option("referee_source", "由参赛选手作为裁判")
        self.assertEqual(self.export()["event"]["referees"], [])

    def test_referees_and_end_policy_roundtrip_and_reopen(self):
        self.app._set_option("tournament_mode", "团体赛（以队伍为单位参赛）")
        self.app._set_option("referee_source", "单独设置裁判")
        self.app._set_option("match_end_decider", "由队长判定")
        self.app.referee_names.set("裁判甲\n裁判乙")
        data = self.export()
        F.write_json(self.path, data)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.export()["event"], data["event"])
        self.app._save()
        reopened = C.ConfigApp(self.root)
        self.assertEqual(reopened.referee_list(), ["裁判甲", "裁判乙"])
        self.assertEqual(reopened.opt_value("match_end_decider"), "由队长判定")

    def test_import_rejects_solo_captain_and_inconsistent_referees(self):
        data = self.export()
        for bad in (dict(data["event"], match_end_decider="由队长判定"),
                    dict(data["event"], referee_source="单独设置裁判", referees=[]),
                    dict(data["event"], referees=["裁判甲"]),
                    dict(data["event"], referees="裁判甲")):
            F.write_json(self.path, dict(data, event=bad))
            self.assertFalse(C.read_import_payload(self.path)[0])

    def test_old_v3_defaults_for_new_official_settings(self):
        data = self.export()
        data["version"] = 3
        for key in ("referee_source", "match_end_decider", "referees"):
            data["event"].pop(key)
        F.write_json(self.path, data)
        ok, raw = C.read_import_payload(self.path)
        self.assertTrue(ok, raw)
        self.assertEqual(raw["ui_options"]["referee_source"], "由参赛选手作为裁判")
        self.assertEqual(raw["ui_options"]["match_end_decider"], "由裁判判定")

    def test_separate_referee_text_editor_updates_model(self):
        self.app._set_option("referee_source", "单独设置裁判")
        self.app._refresh_page()
        page = self.app.stage_holder.winfo_children()[0]
        page.referee_editor.insert("end", "裁判甲\n裁判乙")
        self.root.update()
        self.assertEqual(self.app.referee_list(), ["裁判甲", "裁判乙"])

    def test_single_round_robin_decides_medals_without_next_stage(self):
        self.fill(0, RR)
        self.set("advancement_count", "")
        data = self.export()["event"]["stages"][0]
        self.assertEqual(data["round_robin_final"], "直接比较各组成绩")
        self.assertNotIn("cross_group_ranking", data)
        self.assertNotIn("advancement_count", data)
        self.assertNotIn("medal_qualifiers_per_group", data)
        self.assertNotIn("每组进入下一阶段", C.D.context_text(self.app, 0))
        self.assertIn("第 1 名为冠军", C.D.outcome_text(self.app, 0))

    def test_round_robin_followup_requires_explicit_second_stage(self):
        self.fill(0, RR)
        self.assertEqual(O.choices(W.BY_CODE["round_robin_final"]), ["直接比较各组成绩", "出线后再比赛"])
        self.assertNotIn("medal_qualifiers_per_group", W.STAGE_CODES)
        self.set("round_robin_final", "出线后再比赛")
        with self.assertRaisesRegex(ValueError, "增加第二阶段"):
            self.export()

    def test_direct_final_ranking_rejects_multiple_uncompared_groups(self):
        self.fill(0, RR)
        self.set("group_count", "4")
        self.set("cross_group_ranking", "")
        with self.assertRaisesRegex(ValueError, "跨组成绩比较规则"):
            self.export()

    def test_direct_cross_group_comparison_keeps_one_stage_and_roundtrips(self):
        self.fill(0, RR)
        self.set("group_count", "4")
        self.set("cross_group_ranking", "胜率→净胜分率→抽签")
        payload = self.export()
        stages = payload["event"]["stages"]
        self.assertEqual(len(stages), 1)
        self.assertEqual(stages[0]["round_robin_final"], "直接比较各组成绩")
        self.assertEqual(stages[0]["cross_group_ranking"], "胜率→净胜分率→抽签")
        self.assertNotIn("advancement_count", stages[0])
        F.write_json(self.path, payload)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.export()["event"], payload["event"])

    def test_cross_group_total_wins_requires_equal_group_sizes(self):
        self.fill(0, RR)
        self.set("group_count", "3")
        self.set("cross_group_ranking", "总胜场→总净胜分→抽签（各组场次相同）")
        with self.assertRaisesRegex(ValueError, "循环场次不同"):
            self.export()
        self.set("cross_group_ranking", "胜率→净胜分率→抽签")
        self.export()
        self.set("group_count", "4")
        self.set("cross_group_ranking", "总胜场→总净胜分→抽签（各组场次相同）")
        self.export()

    def test_selecting_followup_adds_blank_stage_and_preserves_first_stage(self):
        self.fill(0, RR)
        self.set("group_count", "4")
        original = copy.deepcopy(self.app.stage_configs[0])
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        combo = page.stage_items[0]["round_robin_final"].winfo_children()[0]
        self.assertEqual(tuple(combo.cget("values")), ("直接比较各组成绩", "出线后再比赛"))
        combo.set("出线后再比赛")
        combo.event_generate("<<ComboboxSelected>>")
        combo.event_generate("<<ComboboxSelected>>")
        self.root.update()
        self.assertEqual(self.app.stage_count.get(), "2")
        self.assertEqual(len(self.app.stage_configs), 2)
        for code, value in original.items():
            if code != "round_robin_final":
                self.assertEqual(self.app.stage_configs[0][code], value, code)
        self.assertEqual(self.app.stage_configs[0]["round_robin_final"], "")
        self.assertTrue(all(self.app.stage_configs[1][code] == "" for code in W.STAGE_CODES))
        self.assertEqual(self.app.stage_configs[1]["games"], [])
        self.assertFalse(W.stage_item_visible(self.app, 0, "round_robin_final"))
        self.assertFalse(W.stage_item_visible(self.app, 0, "cross_group_ranking"))
        self.assertTrue(W.stage_item_visible(self.app, 0, "advancement_count"))
        new_page = self.app.stage_holder.winfo_children()[0]
        self.assertIn(1, new_page.stage_items)
        C.messagebox.askyesno.assert_not_called()
        C.messagebox.showinfo.assert_not_called()
        C.messagebox.showwarning.assert_not_called()
        self.fill(1, SE)
        self.set("advancement_count", "1")
        self.set("draw_size", "4", 1)
        data = self.export()["event"]["stages"]
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["advancement_count"], 1)
        self.assertNotIn("round_robin_final", data[0])
        self.assertNotIn("cross_group_ranking", data[0])
        self.assertEqual(data[1]["stage_type"], SE)

    def test_legacy_direct_round_robin_method_migrates_without_adding_stage(self):
        self.fill(0, RR)
        payload = self.export()
        payload["version"] = 3
        payload["event"]["stages"][0]["round_robin_final"] = "按循环赛总排名确定冠亚季军"
        F.write_json(self.path, payload)
        ok, data = C.read_import_payload(self.path)
        self.assertTrue(ok, data)
        self.assertEqual(data["ui_options"]["_stage_count"], "1")
        self.assertEqual(data["ui_options"]["_stages"][0]["round_robin_final"], "直接比较各组成绩")

    def test_middle_stage_keeps_advancement_and_final_stage_omits_it(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.set("group_count", "4")
        self.set("advancement_count", "1")
        self.fill(1, RR)
        self.set("group_count", "1", 1)
        data = self.export()["event"]["stages"]
        self.assertIn("advancement_count", data[0])
        self.assertNotIn("round_robin_final", data[0])
        self.assertNotIn("advancement_count", data[1])
        self.assertIn("round_robin_final", data[1])

    def test_two_participants_does_not_offer_bronze_match(self):
        self.app.participant_count.set("2")
        self.set("draw_size", "2")
        self.assertFalse(W.stage_item_visible(self.app, 0, "third_place_match"))
        self.assertNotIn("third_place_match", self.export()["event"]["stages"][0])
        self.assertIn("不设季军", C.D.outcome_text(self.app, 0))

    def test_stage_count_change_reclassifies_final_outcome(self):
        self.fill(0, RR)
        self.set("advancement_count", "99")
        self.export()
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(1)
        with self.assertRaisesRegex(ValueError, "晋级名额"):
            self.export()
        self.app.stage_count.set("1")
        self.app._on_stage_count_change()
        self.assertNotIn("advancement_count", self.export()["event"]["stages"][0])

    def test_old_hidden_knockout_file_becomes_two_explicit_stages(self):
        self.fill(0, RR)
        self.set("group_count", "4")
        old_stage = dict(self.app.stage_configs[0], round_robin_final="小组出线后通过淘汰决赛确定冠亚季军", medal_qualifiers_per_group="1")
        legacy = {"format": C.CONFIG_FILE_FORMAT, "version": 2, "event_name": "旧赛事", "participant_count": 16,
                  "ui_options": {**self.app._collect_options(), "_stage_count": "1", "_stages": [old_stage]}}
        F.write_json(self.path, legacy)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        data = self.export()["event"]["stages"]
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["stage_type"], RR)
        self.assertEqual(data[0]["advancement_count"], 1)
        self.assertEqual(data[1]["stage_type"], SE)
        self.assertEqual(data[1]["draw_size"], 4)
        self.assertNotIn("medal_qualifiers_per_group", data[0])
        self.assertEqual(data[1]["base_step"], data[0]["base_step"])

    def test_old_hidden_knockout_v3_import_preserves_games_and_scoring(self):
        self.fill(0, RR)
        self.set("group_count", "4")
        raw = self.export()
        raw["version"] = 3
        raw["event"]["stages"][0].update(group_count=4, round_robin_final="小组出线后通过淘汰决赛确定冠亚季军", medal_qualifiers_per_group=2)
        F.write_json(self.path, raw)
        ok, editor = C.read_import_payload(self.path)
        self.assertTrue(ok, editor)
        self.assertEqual(editor["ui_options"]["_stage_count"], "2")
        stages = editor["ui_options"]["_stages"]
        self.assertEqual(stages[1]["draw_size"], 8)
        self.assertEqual(stages[1]["games"], stages[0]["games"])

    def test_group_inputs_survive_focus_and_visibility_updates(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.fill(1)
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        row = page.stage_items[0]["group_count"]
        descendants = []
        def collect(widget):
            if widget.winfo_class() == "TEntry":
                descendants.append(widget)
            for child in widget.winfo_children():
                collect(child)
        collect(row)
        entry = descendants[0]
        entry.delete(0, "end")
        entry.insert(0, "4")
        self.set("advancement_count", "1")
        for _ in range(4):
            entry.event_generate("<FocusOut>")
            self.root.update()
        self.assertIs(page.stage_items[0]["group_count"], row)
        self.assertTrue(entry.winfo_exists())
        self.assertEqual(entry.get(), "4")
        self.set("grouping_method", "指定每组人数（自动计算组数）")
        self.set("players_per_group", "8")
        self.root.update()
        self.set("grouping_method", "指定组数")
        self.root.update()
        self.assertIs(page.stage_items[0]["group_count"], row)
        self.assertEqual(entry.get(), "4")
        self.assertEqual(self.app.stage_configs[0]["advancement_count"], "1")

    def test_switch_stage_type_preserves_existing_controls_and_values(self):
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        draw_row = page.stage_items[0]["draw_size"]
        self.set("draw_size", "32")
        self.set("stage_type", RR)
        self.root.update()
        self.set("group_count", "1")
        self.set("stage_type", SE)
        self.root.update()
        self.assertIs(page.stage_items[0]["draw_size"], draw_row)
        self.assertEqual(self.app.stage_vars[0]["draw_size"][1].get(), "32")
        self.assertTrue(draw_row.winfo_manager())

    def test_roster_import_precedes_mode_and_preview_shares_quantity_section(self):
        page = self.app.stage_holder.winfo_children()[0]
        section = page.quantity_input.master.master
        self.assertEqual(section.cget("text"), "参赛规模与名单")
        found = []
        def collect(widget):
            if widget.winfo_class() == "TButton":
                found.append(widget.cget("text"))
            for child in widget.winfo_children():
                collect(child)
        collect(section)
        self.assertNotIn("导入参赛名单…", found)
        self.assertNotIn("裁判的选择", found)
        # 未导入时只显示摘要，不占用一整块空白文本区。
        self.assertFalse(any(w.winfo_class() == "TFrame" and
                             any(c.winfo_class() == "Text" for c in w.winfo_children())
                             for w in section.winfo_children()))
        self.assertTrue(any(w.winfo_class() == "TFrame" and
                            any(c.winfo_class() == "TLabel" and c.cget("text") == "未导入参赛名单"
                                for c in w.winfo_children()) for w in section.winfo_children()))
        mode_box = page.validation_targets[(None, "tournament_mode")][0]["widget"]
        siblings = mode_box.master.pack_slaves()
        import_row = next(w for w in siblings if any(
            c.winfo_class() == "TButton" and c.cget("text") == "导入参赛名单…"
            for c in w.winfo_children()))
        self.assertLess(siblings.index(import_row), siblings.index(mode_box))

    def test_stable_game_editor_can_add_from_empty_then_edit_and_delete(self):
        from types import SimpleNamespace
        self.app.stage_configs[0]["games"] = []
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        buttons = {}
        def collect(widget):
            if widget.winfo_class() == "TButton":
                buttons[widget.cget("text")] = widget
            for child in widget.winfo_children():
                collect(child)
        collect(page)
        with mock.patch.object(W, "GameEditDialog", return_value=SimpleNamespace(result={"type": "女子单打"})), mock.patch.object(page, "wait_window"):
            buttons["添加对局"].invoke()
        self.assertEqual(self.app.stage_configs[0]["games"], [{"type": "女子单打"}])
        listbox = page.game_lists[0]
        listbox.selection_set(0)
        with mock.patch.object(W, "GameEditDialog", return_value=SimpleNamespace(result={"type": "男子单打"})), mock.patch.object(page, "wait_window"):
            buttons["修改对局"].invoke()
        self.assertEqual(self.app.stage_configs[0]["games"], [{"type": "男子单打"}])
        with mock.patch.object(W.messagebox, "askyesno") as ask:
            buttons["删除对局"].invoke()
            ask.assert_not_called()
        self.assertEqual(self.app.stage_configs[0]["games"], [])
        buttons["撤销删除"].invoke()
        self.assertEqual(self.app.stage_configs[0]["games"], [{"type": "男子单打"}])
        self.assertTrue(buttons["添加对局"].winfo_exists())

    def test_auto_roster_import_changes_mode_and_quantity(self):
        self.assertIn("单人赛", self.app.opt_value("tournament_mode"))
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(ROOT / "examples" / "rosters" / "参赛名单测试表_12队8人.xlsx")):
            self.app._import_roster()
        self.assertIn("团体赛", self.app.opt_value("tournament_mode"))
        self.assertEqual(self.app.participant_count.get(), "12")
        self.app._set_option("match_end_decider", "由队长判定")
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(ROOT / "examples" / "templates" / "参赛名单模板_单人赛.xlsx")):
            self.app._import_roster()
        self.assertIn("单人赛", self.app.opt_value("tournament_mode"))
        self.assertEqual(self.app.participant_count.get(), "2")
        self.assertEqual(self.app.opt_value("match_end_decider"), "由裁判判定")

    def test_auto_roster_failure_keeps_every_setting(self):
        before = self.app._state_token()
        invalid = Path(self.tmp.name) / "bad.csv"
        invalid.write_text("错误名单", encoding="utf-8")
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(invalid)):
            self.app._import_roster()
        self.assertEqual(self.app._state_token(), before)
        C.messagebox.showerror.assert_called_once()
        self.assertEqual(C.messagebox.showerror.call_args.args[0], "名单不可识别")

    def test_auto_roster_locks_mode_until_roster_cleared(self):
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(ROOT / "examples" / "rosters" / "参赛名单测试表_12队8人.xlsx")):
            self.app._import_roster()
        def mode_selector(widget):
            if widget.winfo_class() == "TCombobox" and "单人赛（个人独立参赛）" in widget.cget("values"):
                return widget
            for child in widget.winfo_children():
                found = mode_selector(child)
                if found:
                    return found
        self.assertEqual(str(mode_selector(self.app.stage_holder).cget("state")), "disabled")
        self.app._clear_roster()
        self.assertEqual(str(mode_selector(self.app.stage_holder).cget("state")), "readonly")

    def test_wheel_never_changes_grouping_combo_and_scrolls_page(self):
        self.fill(0, RR)
        with mock.patch.object(W.WizardFrame, "_scroll_page") as scroll:
            self.app._show_stage(1)
            page = self.app.stage_holder.winfo_children()[0]
            combo = page.stage_items[0]["grouping_method"].winfo_children()[0]
            before = combo.get()
            for sequence, kwargs in (("<MouseWheel>", {"delta": -120}), ("<MouseWheel>", {"delta": 120}), ("<Button-4>", {}), ("<Button-5>", {})):
                combo.event_generate(sequence, **kwargs)
                self.root.update()
            self.assertEqual(combo.get(), before)
            self.assertEqual(scroll.call_count, 4)
            # 点击下拉后选择仍通过正常的选择事件生效。
            combo.current(1)
            combo.event_generate("<<ComboboxSelected>>")
            self.root.update()
            self.assertEqual(self.app.stage_configs[0]["grouping_method"], "指定每组人数（自动计算组数）")

    def test_wheel_never_changes_stage_count_spinbox(self):
        page = self.app.stage_holder.winfo_children()[0]
        found = []
        def collect(widget):
            if widget.winfo_class() == "TSpinbox":
                found.append(widget)
            for child in widget.winfo_children():
                collect(child)
        collect(page)
        spin = found[0]
        for delta in (120, -120, 240, -240):
            spin.event_generate("<MouseWheel>", delta=delta)
            self.root.update()
        self.assertEqual(self.app.stage_count.get(), "1")
        self.assertEqual(len(self.app.stage_configs), 1)
        spin.event_generate("<<Increment>>")
        self.root.update()
        self.assertEqual(self.app.stage_count.get(), "2")

    def test_wheel_never_changes_dialog_game_type(self):
        dialog = W.GameEditDialog(self.root)
        try:
            combo = next(widget for widget in dialog.winfo_children() if widget.winfo_class() == "TCombobox")
            before = dialog.type_var.get()
            for delta in (120, -120):
                combo.event_generate("<MouseWheel>", delta=delta)
                self.root.update()
            self.assertEqual(dialog.type_var.get(), before)
        finally:
            dialog.destroy()

    def test_no_guess_omits_all_guess_settings_and_ignores_hidden_step(self):
        self.app._set_option("guess_enabled", "不开设比赛竞猜")
        self.set("guess_step", "not-a-number")
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        self.assertFalse(page.stage_items[0]["guess_step"].winfo_manager())
        self.assertFalse(page.stage_items[0]["guess_rule"].winfo_manager())
        data = self.export()["event"]
        self.assertEqual(data["guess_enabled"], "不开设比赛竞猜")
        self.assertNotIn("guess_step", data["stages"][0])
        self.assertNotIn("guess_rule", data["stages"][0])
        F.write_json(self.path, dict(self.export()))
        self.assertTrue(C.read_import_payload(self.path)[0])

    def test_independent_winner_guess_needs_no_increment_step(self):
        self.independent()
        self.set("guess_rule", "按本局胜负判定")
        self.set("guess_step", "bad")
        data = self.export()["event"]["stages"][0]
        self.assertEqual(data["guess_rule"], "按本局胜负判定")
        self.assertNotIn("guess_step", data)
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        self.assertTrue(page.stage_items[0]["guess_rule"].winfo_manager())
        self.assertFalse(page.stage_items[0]["guess_step"].winfo_manager())
        self.set("scoring_scheme", "追分制（多局累计总分定胜负）")
        with self.assertRaisesRegex(ValueError, "竞猜判定步长"):
            self.export()

    def test_end_confirmation_captains_and_referees_have_different_totals(self):
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(ROOT / "examples" / "rosters" / "参赛名单测试表_12队8人.xlsx")):
            self.app._import_roster()
        self.app._set_option("match_end_decider", "由队长判定")
        self.assertEqual(C.D.confirmation_pool(self.app), 12)
        self.app._set_option("end_confirm_count", "全体")
        self.assertEqual(self.export()["event"]["end_confirm_count"], "全体")
        self.app._show_stage(2)
        page = self.app.stage_holder.winfo_children()[0]
        self.assertEqual(tuple(page.confirmation_combo.cget("values")), tuple([str(n) for n in range(1, 12)] + ["全体"]))
        self.app._set_option("match_end_decider", "由裁判判定")
        self.assertEqual(C.D.confirmation_pool(self.app), 96)
        self.assertIn("96", page.confirmation_info.cget("text"))

    def test_end_confirmation_independent_referees_and_bounds(self):
        self.app._set_option("referee_source", "单独设置裁判")
        self.app.referee_names.set("甲裁判\n乙裁判")
        self.app._set_option("end_confirm_count", "2")
        self.export()
        self.app._set_option("end_confirm_count", "3")
        with self.assertRaisesRegex(ValueError, "确认人数"):
            self.export()
        self.app._set_option("end_confirm_count", "全体")
        self.export()

    def test_unknown_team_member_count_is_not_used_as_referee_total(self):
        self.app._set_option("tournament_mode", "团体赛（以队伍为单位参赛）")
        self.assertIsNone(C.D.confirmation_pool(self.app))
        self.app._set_option("end_confirm_count", "全体")
        with self.assertRaisesRegex(ValueError, "无法确定全体"):
            self.export()
        self.app._set_option("end_confirm_count", "1")
        self.export()

    def test_knockout_status_is_complete_when_draw_fits_and_explains_failures(self):
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        self.assertEqual(page.badges[(0, "topology")].cget("text"), "✓ 已完成")
        self.set("stage_type", DE)
        self.assertEqual(page.badges[(0, "topology")].cget("text"), "✓ 已完成")
        self.set("draw_size", "4")
        self.assertIn("至少 16", page.badge_details[(0, "topology")].cget("text"))
        self.set("stage_type", RR)
        self.set("group_count", "4")
        self.set("cross_group_ranking", "")
        self.assertIn("跨组成绩比较规则", page.badge_details[(0, "outcome")].cget("text"))

    def test_placement_has_explicit_plan_and_participant_bounds(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.set("advancement_count", "16")
        self.fill(1, "附加排位赛 Placement Matches")
        data = self.export()["event"]["stages"][1]
        self.assertEqual(data["placement_format"], "相邻名次排位（1对2、3对4…）")
        self.assertIn("1 对 2", C.D.outcome_text(self.app, 1))
        self.set("placement_format", "四人交叉排位（1对4、2对3）", 1)
        with self.assertRaisesRegex(ValueError, "恰好 4"):
            self.export()
        self.set("advancement_count", "4")
        self.export()
        self.assertIn("1 对 4", C.D.outcome_text(self.app, 1))

    def test_stage_heading_sticks_switches_and_releases_without_rebuilding(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.fill(1)
        self.app._show_stage(1)
        self.root.update()
        page = self.app.stage_holder.winfo_children()[0]
        row = page.stage_items[0]["group_count"]
        self.assertIsNone(page.sticky_stage_index)
        region = page.canvas.bbox(page.canvas_window)
        height = region[3] - region[1]
        for i in (0, 1, 0):
            page.select_stage(i)
            self.root.update()
            region = page.canvas.bbox(page.canvas_window)
            height = region[3] - region[1]
            top = page.stage_holders[i].winfo_y() + page.stage_blocks[i].winfo_y()
            page.canvas.yview_moveto((top + 100) / height)
            self.root.update()
            self.assertEqual(page.sticky_stage_index, i)
            self.assertIn("阶段 %d / 2" % (i + 1), page.sticky_label.cget("text"))
            self.assertEqual(page.sticky_header.winfo_manager(), "place")
            self.assertNotIn("bold", str(page.sticky_label.cget("font")))
        page.canvas.yview_moveto(0)
        self.root.update()
        self.assertIsNone(page.sticky_stage_index)
        self.assertEqual(page.sticky_header.winfo_manager(), "")
        self.assertIs(page.stage_items[0]["group_count"], row)

    def test_placement_multigroup_requires_seed_rule_and_roundtrips(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.set("group_count", "4")
        self.set("advancement_count", "1")
        self.fill(1, C.D.PLACEMENT)
        self.set("placement_seeding", "", 1)
        with self.assertRaisesRegex(ValueError, "排位赛种子顺序"):
            self.export()
        self.set("placement_seeding", "小组名次→胜率→净胜分率→抽签", 1)
        payload = self.export()
        self.assertEqual(payload["event"]["stages"][1]["placement_source"], C.D.PLACEMENT_RR)
        F.write_json(self.path, payload)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.export()["event"], payload["event"])

    def test_placement_after_single_elimination_can_decide_bronze(self):
        self.app.participant_count.set("4")
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.set("draw_size", "4")
        self.fill(1, C.D.PLACEMENT)
        self.set("placement_source", C.D.PLACEMENT_BRONZE, 1)
        self.assertEqual(C.D.stage_context(self.app, 1)["available"], 2)
        self.assertFalse(W.stage_item_visible(self.app, 1, "placement_seeding"))
        payload = self.export()
        self.assertNotIn("third_place_match", payload["event"]["stages"][0])
        self.assertIn("冠亚军保留", C.D.outcome_text(self.app, 1))
        self.assertIn("第3、4名", C.D.outcome_text(self.app, 1))
        F.write_json(self.path, payload)
        self.assertTrue(C.read_import_payload(self.path)[0])
        self.set("placement_format", "四人交叉排位（1对4、2对3）", 1)
        with self.assertRaisesRegex(ValueError, "排位方案|恰好 4"):
            self.export()

    def test_placement_fifth_to_eighth_preserves_medals_and_roundtrips(self):
        self.app.participant_count.set("8")
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.set("draw_size", "8")
        self.fill(1, C.D.PLACEMENT)
        self.set("placement_source", C.D.PLACEMENT_FIFTH, 1)
        self.set("placement_seeding", "抽签确定种子顺序", 1)
        self.set("placement_format", "四人交叉排位（1对4、2对3）", 1)
        self.assertEqual(C.D.stage_context(self.app, 1)["available"], 4)
        payload = self.export()
        self.assertEqual(payload["event"]["stages"][0]["third_place_match"], O.choices(W.BY_CODE["third_place_match"])[1])
        self.assertIn("并列季军", C.D.outcome_text(self.app, 1))
        self.assertIn("第5、6名", C.D.outcome_text(self.app, 1))
        F.write_json(self.path, payload)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.export()["event"], payload["event"])

    def test_placement_rejects_insufficient_losers_and_unsupported_sources(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(1, C.D.PLACEMENT)
        self.set("placement_source", C.D.PLACEMENT_BRONZE, 1)
        self.app.participant_count.set("3")
        with self.assertRaisesRegex(ValueError, "至少 4 名实际参赛方"):
            self.export()
        self.set("placement_source", C.D.PLACEMENT_FIFTH, 1)
        self.app.participant_count.set("7")
        with self.assertRaisesRegex(ValueError, "至少 8 名实际参赛方"):
            self.export()
        self.set("stage_type", DE)
        with self.assertRaisesRegex(ValueError, "双败及排位赛后暂不支持"):
            self.export()

    def test_placement_source_choices_follow_previous_stage_without_reset(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.fill(1, C.D.PLACEMENT)
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        source = page.stage_items[1]["placement_source"].winfo_children()[0]
        self.assertEqual(tuple(source.cget("values")), (C.D.PLACEMENT_RR,))
        self.set("stage_type", SE)
        self.assertEqual(tuple(source.cget("values")), (C.D.PLACEMENT_BRONZE, C.D.PLACEMENT_FIFTH))
        self.assertEqual(source.get(), C.D.PLACEMENT_RR)
        self.assertIn("排位赛参赛来源", page.badge_details[(1, "topology")].cget("text"))
        self.assertIs(page.stage_items[1]["placement_source"].winfo_children()[0], source)

    def test_placement_needs_two_entrants_and_must_be_final(self):
        self.app.stage_count.set("3")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.set("advancement_count", "1")
        self.fill(1, C.D.PLACEMENT)
        self.fill(2)
        with self.assertRaisesRegex(ValueError, "至少需要 2 名实际参赛方"):
            self.export()
        self.set("advancement_count", "4")
        with self.assertRaisesRegex(ValueError, "请放在最后一个阶段"):
            self.export()

    def test_enter_and_blank_click_commit_without_changing_controls(self):
        from types import SimpleNamespace
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        row = page.stage_items[0]["draw_size"]
        self.set("draw_size", "32")
        self.app._finish_input(SimpleNamespace(widget=row.winfo_children()[0].winfo_children()[0]))
        self.app._blank_click(SimpleNamespace(widget=page.inner))
        self.assertIs(page.stage_items[0]["draw_size"], row)
        self.assertEqual(self.app.stage_configs[0]["draw_size"], "32")

    def test_dialog_center_and_enter_acceptance(self):
        dialog = W.GameEditDialog(self.root)
        self.root.update()
        self.assertGreaterEqual(dialog.winfo_x(), 0)
        self.assertGreaterEqual(dialog.winfo_y(), 0)
        dialog.type_var.set("女子单打")
        # 对话框的 Return 绑定调用与确定按钮相同的接受逻辑。
        self.assertTrue(dialog.bind("<Return>"))
        dialog._ok()
        self.assertEqual(dialog.result, {"type": "女子单打"})

    def test_new_policies_export_import_roundtrip(self):
        self.independent()
        self.set("guess_rule", "按本局胜负判定")
        self.app._set_option("end_confirm_count", "全体")
        data = self.export()
        F.write_json(self.path, data)
        with mock.patch("tkinter.filedialog.askopenfilename", return_value=str(self.path)):
            self.app._import_file()
        self.assertEqual(self.export()["event"], data["event"])

    def test_team_grouping_uses_team_count_words_and_preserves_quantity(self):
        self.app._set_option("tournament_mode", "团体赛（以队伍为单位参赛）")
        self.fill(0, RR)
        self.set("grouping_method", "指定每组人数（自动计算组数）")
        self.set("players_per_group", "6")
        self.assertEqual(self.app.stage_configs[0]["grouping_method"], "指定每组队伍数量（自动计算组数）")
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        combo = page.stage_items[0]["grouping_method"].winfo_children()[0]
        self.assertIn("指定每组队伍数量（自动计算组数）", combo.cget("values"))
        self.assertNotIn("指定每组人数（自动计算组数）", combo.cget("values"))
        self.assertEqual(page.stage_items[0]["players_per_group"].cget("text"), "每组队伍数量")
        self.app._set_option("tournament_mode", "单人赛（个人独立参赛）")
        self.assertEqual(self.app.stage_configs[0]["grouping_method"], "指定每组人数（自动计算组数）")
        self.assertEqual(self.app.stage_configs[0]["players_per_group"], "6")

    def test_first_stage_has_no_placement_choice_and_rejects_it(self):
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        combo = page.stage_items[0]["stage_type"].winfo_children()[0]
        self.assertNotIn("附加排位赛 Placement Matches", combo.cget("values"))
        self.set("stage_type", "附加排位赛 Placement Matches")
        with self.assertRaisesRegex(ValueError, "第一阶段不能"):
            self.export()
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        later = page.stage_items[1]["stage_type"].winfo_children()[0]
        self.assertIn("附加排位赛 Placement Matches", later.cget("values"))

    def test_confirmed_group_summary_shows_concrete_normal_numbers(self):
        self.app._set_option("tournament_mode", "团体赛（以队伍为单位参赛）")
        self.app.participant_count.set("12")
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.set("group_count", "2")
        self.set("advancement_count", "1")
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        self.assertIn("每组 6队", page.number_labels[0].cget("text"))
        self.assertNotIn("6～6", page.context_labels[0].cget("text"))
        self.assertNotIn("名额范围", page.context_labels[0].cget("text"))
        self.assertNotIn("bold", str(page.number_labels[0].cget("font")))
        self.set("advancement_count", "")
        self.assertIn("1～6", page.context_labels[0].cget("text"))
        self.set("group_count", "5")
        text = page.number_labels[0].cget("text")
        self.assertIn("2组 × 3队", text)
        self.assertIn("3组 × 2队", text)

    def test_draw_spinbox_steps_in_powers_of_two_and_ignores_wheel(self):
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        spin = page.stage_items[0]["draw_size"].winfo_children()[0].winfo_children()[0]
        self.assertEqual(spin.winfo_class(), "TSpinbox")
        self.set("draw_size", "4")
        spin.event_generate("<<Increment>>")
        self.root.update()
        self.assertEqual(spin.get(), "8")
        spin.event_generate("<<Decrement>>")
        self.root.update()
        self.assertEqual(spin.get(), "4")
        spin.event_generate("<MouseWheel>", delta=120)
        self.root.update()
        self.assertEqual(spin.get(), "4")
        self.set("draw_size", "24")
        with self.assertRaisesRegex(ValueError, "2 的幂"):
            self.export()

    def test_maximum_confirmers_is_all_in_ui_and_export(self):
        self.app._set_option("referee_source", "单独设置裁判")
        self.app.referee_names.set("甲裁判\n乙裁判")
        self.app._set_option("end_confirm_count", "2")
        self.assertEqual(self.app.opt_value("end_confirm_count"), "全体")
        self.assertEqual(self.export()["event"]["end_confirm_count"], "全体")
        self.app._show_stage(2)
        page = self.app.stage_holder.winfo_children()[0]
        self.assertEqual(tuple(page.confirmation_combo.cget("values")), ("1", "全体"))
        self.assertEqual(page.confirmation_combo.get(), "全体")
        self.app.referee_names.set("甲裁判\n乙裁判\n丙裁判")
        self.assertEqual(page.confirmation_combo.get(), "全体")
        self.assertEqual(tuple(page.confirmation_combo.cget("values")), ("1", "2", "全体"))
        self.assertIn("3 人", page.confirmation_info.cget("text"))

    def test_one_confirmer_has_only_all_option(self):
        self.app._set_option("referee_source", "单独设置裁判")
        self.app.referee_names.set("甲裁判")
        self.app._show_stage(2)
        page = self.app.stage_holder.winfo_children()[0]
        self.assertEqual(tuple(page.confirmation_combo.cget("values")), ("全体",))
        self.assertEqual(page.confirmation_combo.get(), "全体")

    def test_new_configuration_starts_blank_and_has_no_completed_sections(self):
        blank = C.ConfigApp(self.root)
        self.assertEqual(blank.event_name.get(), "")
        self.assertEqual(blank.participant_count.get(), "")
        self.assertEqual(blank.stage_count.get(), "")
        self.assertEqual(blank.referee_names.get(), "")
        for code in W.GLOBAL_CODES:
            self.assertEqual(blank.option_vars[code][1].get(), "", code)
        for code in W.STAGE_CODES:
            self.assertEqual(blank.stage_vars[0][code][1].get(), "", code)
        self.assertEqual(blank.completed, set())
        blank._show_stage(1)
        page = blank.stage_holder.winfo_children()[0]
        for badge in page.badges.values():
            self.assertNotIn("已完成", badge.cget("text"))
        self.assertTrue(all(not var.get() for _, var in blank.stage_vars[0].values()))

    def test_blank_draft_roundtrip_does_not_reintroduce_defaults(self):
        blank = C.ConfigApp(self.root)
        self.assertTrue(blank._save())
        reopened = C.ConfigApp(self.root)
        self.assertEqual(reopened.stage_count.get(), "")
        self.assertEqual(reopened.completed, set())
        self.assertTrue(all(not var.get() for _, var in reopened.option_vars.values()))
        self.assertTrue(all(not var.get() for _, var in reopened.stage_vars[0].values()))

    def test_reset_clears_all_options_and_group_count_font_is_normal(self):
        self.fill(0, RR)
        self.app._show_stage(1)
        page = self.app.stage_holder.winfo_children()[0]
        entry = page.stage_items[0]["group_count"].winfo_children()[0].winfo_children()[0]
        self.assertNotIn("bold", str(entry.cget("font")))
        self.app._reset_defaults()
        self.assertEqual(self.app.stage_count.get(), "")
        self.assertEqual(self.app.completed, set())
        self.assertTrue(all(not var.get() for _, var in self.app.option_vars.values()))

    def test_next_failure_marks_and_focuses_first_input(self):
        self.app.event_name.set("")
        self.app._next()
        self.root.update()
        page = self.app.stage_holder.winfo_children()[0]
        self.assertEqual(self.app.current, 0)
        self.assertTrue(self.app._validation_checked)
        self.assertEqual(self.app._validation_scope, {"type"})
        self.assertIn("待修正", page.page_error.cget("text"))
        targets = page.validation_targets[(None, "event_name")]
        entry = next(t["widget"] for t in targets if t["widget"].winfo_class() == "TEntry")
        self.assertEqual(entry.cget("style"), "ValidationError.TEntry")
        self.app.event_name.set("已修正")
        self.assertNotEqual(entry.cget("style"), "ValidationError.TEntry")

    def test_stage_switch_restores_scroll_and_keeps_input_widgets(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(1)
        self.app._show_stage(1)
        self.root.update()
        page = self.app.stage_holder.winfo_children()[0]
        row = page.stage_items[0]["draw_size"]
        page.canvas.yview_moveto(0.25)
        self.root.update()
        position = page.canvas.yview()[0]
        page.select_stage(1)
        self.assertEqual(page.stage_holders[0].winfo_manager(), "")
        self.assertEqual(page.stage_holders[1].winfo_manager(), "pack")
        page.select_stage(0)
        self.assertAlmostEqual(page.canvas.yview()[0], position, delta=0.01)
        self.assertIs(page.stage_items[0]["draw_size"], row)
        self.app._show_stage(2)
        self.app._show_stage(1)
        self.root.update()
        rebuilt = self.app.stage_holder.winfo_children()[0]
        self.assertAlmostEqual(rebuilt.canvas.yview()[0], position, delta=0.01)

    def test_section_shortcut_expands_and_locates_content(self):
        self.root.deiconify()
        self.app.section_states[(0, "scoring")] = False
        self.app._show_stage(1)
        self.root.update()
        page = self.app.stage_holder.winfo_children()[0]
        page.section_links["scoring"].invoke()
        self.root.update()
        self.assertTrue(self.app.section_states[(0, "scoring")])
        self.assertGreater(page.canvas.yview()[0], 0)
        shell = page.stage_sections[0]["scoring"]
        self.assertGreaterEqual(shell.winfo_rooty(), page.canvas.winfo_rooty())
        self.assertLess(shell.winfo_rooty(), page.canvas.winfo_rooty() + page.canvas.winfo_height())

    def test_footer_stays_visible_on_short_stage_page(self):
        self.root.deiconify()
        self.root.geometry("960x620")
        self.app._show_stage(1)
        self.root.update()
        for button in (self.app.prev_btn, self.app.next_btn, self.app.save_btn, self.app.export_btn):
            self.assertTrue(button.winfo_ismapped())
            self.assertLessEqual(button.winfo_rooty() + button.winfo_height(), self.root.winfo_rooty() + self.root.winfo_height())
        page = self.app.stage_holder.winfo_children()[0]
        self.assertGreater(page.canvas.winfo_height(), 80)

    def test_reset_drops_old_scroll_positions(self):
        self.app._show_stage(1)
        self.root.update()
        page = self.app.stage_holder.winfo_children()[0]
        page.canvas.yview_moveto(0.35)
        self.app._reset_defaults()
        self.root.update()
        self.assertEqual(self.app.scroll_positions, {})
        self.assertEqual(self.app.stage_holder.winfo_children()[0].canvas.yview()[0], 0)

    def test_stage_reduction_can_be_undone_with_values(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(1)
        expected = copy.deepcopy(self.app.stage_configs[1])
        self.app.stage_count.set("1")
        self.app._on_stage_count_change()
        self.assertIn("撤销", self.app.stage_notice.get())
        self.app._undo_stage_reduction()
        self.assertEqual(self.app.stage_count.get(), "2")
        self.assertEqual(self.app.stage_configs[1], expected)
        self.assertEqual(self.app.stage_notice.get(), "")

    def test_roster_replacement_cancel_keeps_existing_settings(self):
        original = {"mode": "solo", "units": [{"name": "原选手"}]}
        replacement = {"mode": "team", "units": [{"name": "新队伍", "members": []}]}
        self.app.roster_data = original
        before = self.app._state_token()
        with mock.patch("tkinter.filedialog.askopenfilename", return_value="new.csv"), \
             mock.patch.object(C.roster, "parse_file", return_value=(True, replacement)), \
             mock.patch.object(C.messagebox, "askyesno", return_value=False):
            self.app._import_roster()
        self.assertEqual(self.app._state_token(), before)
        self.assertIs(self.app.roster_data, original)

    def test_save_indicator_tracks_edits_and_success(self):
        self.assertIn("未保存", self.app.save_state.get())
        self.assertTrue(self.app._save())
        self.assertIn("已保存", self.app.save_state.get())
        self.app.event_name.set("新名称")
        self.assertIn("未保存", self.app.save_state.get())

    def test_failed_export_draft_emits_only_one_outcome(self):
        with mock.patch("tkinter.filedialog.asksaveasfilename", return_value=str(self.path)), \
             mock.patch.object(C.drafts, "write_draft", side_effect=OSError("磁盘写入失败")), \
             mock.patch.object(C.messagebox, "showwarning") as warning, \
             mock.patch.object(C.messagebox, "showinfo") as info, \
             mock.patch.object(C.messagebox, "showerror") as error:
            self.app._export_file()
        self.assertTrue(self.path.exists())
        warning.assert_called_once()
        info.assert_not_called()
        error.assert_not_called()
        self.assertIn("草稿未保存", warning.call_args.args[0])
        self.assertNotEqual(self.app._state_token(), self.app._saved_state)

    def test_close_save_failure_retains_editor(self):
        with mock.patch.object(C, "ask_save_changes", return_value="save"), \
             mock.patch.object(C.drafts, "write_draft", side_effect=OSError("只读")):
            self.app._close()
        self.assertTrue(self.root.winfo_exists())

    def test_second_stage_issue_selects_its_stage(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(1)
        self.set("draw_size", "1", 1)
        self.app._show_stage(3)
        issue = next(issue for issue in self.app.validation_errors if issue[2] == 1 and "draw_size" in issue.fields)
        self.app._show_validation_issue(issue)
        self.root.update()
        page = self.app.stage_holder.winfo_children()[0]
        self.assertEqual(page.stage_selector.current(), 1)
        self.assertEqual(page.stage_holders[0].winfo_manager(), "")
        self.assertEqual(page.stage_holders[1].winfo_manager(), "pack")

    def test_next_stage_capacity_checks_previous_qualifiers(self):
        self.app.stage_count.set("2")
        self.app._on_stage_count_change()
        self.fill(0, RR)
        self.set("group_count", "4")
        self.set("advancement_count", "2")
        self.fill(1)
        self.set("draw_size", "4", 1)
        with self.assertRaisesRegex(ValueError, "签表大小不能小于"):
            self.export()


if __name__ == "__main__":
    unittest.main(verbosity=2)
