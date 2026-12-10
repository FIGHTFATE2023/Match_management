# -*- coding: utf-8 -*-
"""名单接入配置程序的端到端测试（只读真实测试表，写入全在临时目录）。

覆盖「读取名单后的功能」：
  解析 → 落盘 participants.json → 回读 → 导出配置 → 导入配置 → 摘要 → 性质校验
不启动 GUI，不碰真实 config/，不碰数据库。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import roster_bridge as R

TEAM_TABLE = ROOT / "examples" / "rosters" / "参赛名单测试表_12队8人.xlsx"


class RosterIntegrationTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    # ---------- 解析 ----------
    def test_parse_team_table_by_event_mode(self):
        ok, data = R.parse_file(TEAM_TABLE, "团体赛（以队伍为单位参赛）")
        self.assertTrue(ok, data)
        self.assertEqual(data["mode"], "team")
        self.assertEqual(data["count"], 12)
        self.assertEqual(len(data["units"]), 12)
        self.assertTrue(all(len(u["all_members"]) == 8 for u in data["units"]))
        self.assertEqual(data["source"], TEAM_TABLE.name)

    def test_same_table_parsed_as_solo_fails(self):
        """赛事性质是唯一开关：团体表按单人赛解析应当失败。"""
        ok, msg = R.parse_file(TEAM_TABLE, "单人赛（个人独立参赛）")
        self.assertFalse(ok)
        self.assertIn("姓名", str(msg))

    def test_parse_missing_file(self):
        ok, msg = R.parse_file(self.tmp / "nope.xlsx", "团体赛")
        self.assertFalse(ok)
        self.assertIn("不存在", str(msg))

    def test_auto_parse_team_and_solo(self):
        for path, mode, count in ((TEAM_TABLE, "team", 12), (ROOT / "examples" / "templates" / "参赛名单模板_单人赛.xlsx", "solo", 2)):
            ok, data = R.parse_file(path)
            self.assertTrue(ok, data)
            self.assertEqual((data["mode"], data["count"]), (mode, count))

    def test_auto_unrecognized_message_contains_reason(self):
        for path in (self.tmp / "missing.xlsx", self.tmp / "notes.txt"):
            if path.suffix == ".txt":
                path.write_text("普通文件", encoding="utf-8")
            ok, message = R.parse_file(path)
            self.assertFalse(ok)
            self.assertIn("名单不可识别", message)
            self.assertGreater(len(message), len("名单不可识别"))

    # ---------- 落盘 / 回读 / 清除 ----------
    def test_save_load_clear_roundtrip(self):
        ok, data = R.parse_file(TEAM_TABLE, "团体赛")
        self.assertTrue(ok)

        ok2, msg2 = R.save(data, self.tmp)
        self.assertTrue(ok2, msg2)
        path = R.participants_path(self.tmp)
        self.assertTrue(path.exists())
        self.assertFalse(list(self.tmp.glob("*.tmp")), "不应残留临时文件")

        loaded = R.load(self.tmp)
        self.assertEqual(loaded, data)

        ok3, _ = R.clear(self.tmp)
        self.assertTrue(ok3)
        self.assertIsNone(R.load(self.tmp))
        # 重复清除不报错
        self.assertTrue(R.clear(self.tmp)[0])

    def test_load_corrupt_file_returns_none(self):
        path = R.participants_path(self.tmp)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{坏 JSON", encoding="utf-8")
        self.assertIsNone(R.load(self.tmp))

    # ---------- 导出 / 导入 ----------
    def test_export_import_roundtrip(self):
        ok, data = R.parse_file(TEAM_TABLE, "团体赛")
        self.assertTrue(ok)
        exported = R.for_export(data)
        self.assertEqual(exported, data)
        exported["units"][0]["name"] = "改名后"       # 深拷贝校验
        self.assertNotEqual(data["units"][0]["name"], "改名后")

        ok2, back = R.from_import({"participants": exported})
        self.assertTrue(ok2)
        self.assertEqual(back, exported)

    def test_import_without_participants_is_ok(self):
        ok, back = R.from_import({"ui_options": {}})
        self.assertTrue(ok)
        self.assertIsNone(back)

    def test_import_rejects_bad_participants(self):
        for bad in ({"participants": "not-a-dict"},
                    {"participants": {"mode": "team"}},
                    {"participants": {"mode": "???", "units": []}},
                    {"participants": {"mode": "team", "units": "not-list"}}):
            ok, _ = R.from_import(bad)
            self.assertFalse(ok, bad)

    # ---------- 摘要与性质校验 ----------
    def test_brief_and_preview(self):
        self.assertEqual(R.brief(None), "未导入参赛名单")
        ok, data = R.parse_file(TEAM_TABLE, "团体赛")
        self.assertTrue(ok)
        self.assertIn("12 支队伍", R.brief(data))
        text = R.preview(data)
        self.assertIn("参赛名单：12 支队伍", text)
        self.assertIn("星火队", text)
        self.assertIn("队长", text)
        self.assertIn("其余 8 项省略", text)

    def test_verify_mode(self):
        ok, data = R.parse_file(TEAM_TABLE, "团体赛")
        self.assertTrue(ok)
        self.assertTrue(R.verify_mode(data, "团体赛（以队伍为单位参赛）")[0])
        good, _ = R.verify_mode(data, "单人赛（个人独立参赛）")
        self.assertFalse(good)
        self.assertTrue(R.verify_mode(None, "团体赛")[0])   # 未导入不算错

    # ---------- 全链路 ----------
    def test_full_flow_save_export_import(self):
        ok, data = R.parse_file(TEAM_TABLE, "团体赛")
        self.assertTrue(ok)
        R.save(data, self.tmp)
        payload = {"format": "赛事配置文件", "version": 1, "ui_options": {}}
        exported = R.for_export(R.load(self.tmp))
        payload["participants"] = exported
        written = self.tmp / "config.json"
        written.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

        raw = json.loads(written.read_text(encoding="utf-8"))
        ok2, imported = R.from_import(raw)
        self.assertTrue(ok2)
        self.assertEqual(imported["count"], 12)
        self.assertTrue(R.verify_mode(imported, "团体赛")[0])

        # 导入后再次落盘到另一临时根，结果一致
        other = self.tmp / "other"
        self.assertTrue(R.save(imported, other)[0])
        self.assertEqual(R.load(other), data)


if __name__ == "__main__":
    unittest.main(verbosity=2)
