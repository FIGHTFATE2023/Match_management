# -*- coding: utf-8 -*-
"""名单解析模块正式测试（tools/roster_parser.py）。

特点：
  - 全部使用 tempfile 临时文件，不写入项目 config/，不污染真实数据
  - 既覆盖模板基础场景，也覆盖 12 队 8 人测试表与「两个方向不设上限」的扩展场景
  - openpyxl 缺失时自动跳过（后端测试用的 .venv 没有该库）

运行：
  C:/ProgramData/anaconda3/python.exe tests/test_roster_parser.py
"""
from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import roster_parser as R

try:
    from openpyxl import Workbook
except ImportError:
    Workbook = None


def make_team_grid(teams: list[dict], max_members: int) -> list[list]:
    """按模板结构生成网格：第4行表头、第5行起数据、每2列一队。"""
    hdr = ["项目"]
    for i in range(len(teams)):
        hdr += ["队伍%d" % (i + 1), "队伍%d性别" % (i + 1)]
    grid = [[""] * 3, [""] * 3, [""] * 3, hdr]

    labels = ["序号", "队名", "队长"] + [
        "队员%d" % k for k in range(1, max_members + 1)
    ]
    for label in labels:
        row = [label]
        for ti, team in enumerate(teams):
            ci = 1 + 2 * ti           # 0-based 信息列
            cg = ci + 1               # 0-based 性别列
            row += [None, None]
            if label == "序号":
                row[ci] = ti + 1
            elif label == "队名":
                row[ci] = team.get("name")
            elif label == "队长":
                row[ci] = team.get("captain")
                row[cg] = team.get("captain_gender")
            else:
                k = int(label.replace("队员", ""))
                members = team.get("members") or []
                if k <= len(members):
                    m = members[k - 1]
                    row[ci] = m[0]
                    row[cg] = m[1]
        grid.append(row)
    return grid


class RosterParserTests(unittest.TestCase):
    def setUp(self):
        if Workbook is None:
            self.skipTest("本测试需要 openpyxl，请用 Anaconda Python 运行")
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def _xlsx(self, grid: list[list], sheet="参赛名单", name="roster.xlsx") -> Path:
        wb = Workbook()
        ws = wb.active
        ws.title = sheet
        for r, row in enumerate(grid, start=1):
            for c, v in enumerate(row, start=1):
                if v is not None:
                    ws.cell(row=r, column=c, value=v)
        p = self.tmp / name
        wb.save(str(p))
        return p

    def _csv(self, grid: list[list], name="roster.csv") -> Path:
        p = self.tmp / name
        with open(str(p), "w", encoding="utf-8-sig", newline="") as f:
            csv.writer(f).writerows(grid)
        return p

    def test_auto_detects_team_without_selected_mode(self):
        result = R.parse_roster_auto(ROOT / "examples" / "rosters" / "参赛名单测试表_12队8人.xlsx")
        self.assertTrue(result.ok, result.errors)
        self.assertEqual((result.mode, result.count), ("team", 12))

    def test_auto_detects_solo_by_content_not_filename(self):
        path = self._xlsx([[], [], [], ["序号", "姓名", "性别"], [1, "甲", "男"], [2, "乙", "女"]], name="团体赛名单.xlsx")
        result = R.parse_roster_auto(path)
        self.assertTrue(result.ok, result.errors)
        self.assertEqual((result.mode, result.count), ("solo", 2))

    def test_auto_rejects_mixed_or_unknown_headers(self):
        for headers in (["姓名", "性别", "队伍1", "队伍1性别"], ["日期", "金额", "备注"]):
            path = self._xlsx([[], [], [], headers, ["甲", "男", "一队", "男"]])
            self.assertFalse(R.parse_roster_auto(path).ok)

    def test_auto_rejects_missing_gender_pair_and_invalid_gender(self):
        team = make_team_grid([{"name": "一队", "captain": "甲", "captain_gender": "男", "members": [("乙", "女")]}], 1)
        team[3][2] = "错误表头"
        self.assertFalse(R.parse_roster_auto(self._xlsx(team)).ok)
        solo = [[], [], [], ["姓名", "性别"], ["甲", "未知"]]
        result = R.parse_roster_auto(self._xlsx(solo))
        self.assertFalse(result.ok)
        self.assertTrue(any("性别" in error for error in result.errors))

    def test_auto_rejects_empty_duplicate_and_corrupt_files(self):
        for rows in ([], [["甲", "男"], ["甲", "女"]]):
            path = self._xlsx([[], [], [], ["姓名", "性别"]] + rows)
            self.assertFalse(R.parse_roster_auto(path).ok)
        path = self.tmp / "broken.xlsx"
        path.write_text("不是工作簿", encoding="utf-8")
        self.assertFalse(R.parse_roster_auto(path).ok)

    def test_auto_rejects_team_person_duplicates_and_missing_team_name(self):
        team = make_team_grid([{"name": "一队", "captain": "甲", "captain_gender": "男", "members": [("甲", "男")]}], 1)
        self.assertFalse(R.parse_roster_auto(self._xlsx(team)).ok)
        team[5][1] = None
        self.assertFalse(R.parse_roster_auto(self._xlsx(team)).ok)

    # ---------- 正式交付的 12 队 8 人测试表 ----------
    def test_delivered_12_teams_8_members_table(self):
        p = ROOT / "examples" / "rosters" / "参赛名单测试表_12队8人.xlsx"
        self.assertTrue(p.exists(), "找不到交付的测试表格")
        res = R.parse_roster(p, "团体赛")
        self.assertTrue(res.ok)
        self.assertEqual(res.mode, "team")
        self.assertEqual(res.count, 12)
        self.assertEqual(res.errors, [])
        self.assertEqual(res.warnings, [])

        names = []
        for i, u in enumerate(res.units):
            members = u["all_members"]
            self.assertEqual(len(members), 8, u["name"])
            self.assertEqual(u["captain"], members[0]["name"])
            female = sum(1 for x in members if x["gender"] == "女")
            self.assertEqual(female, (2, 3, 4)[i % 3], u["name"])
            self.assertNotIn("team_gender", u)
            names += [x["name"] for x in members]
        self.assertEqual(len(names), 96)
        self.assertEqual(len(set(names)), 96)
        self.assertEqual(sum(1 for n in names if n), 96)

        # 表头与 A 列行标签
        self.assertEqual(len(res.headers), 25)
        self.assertEqual(res.headers[0], "项目")
        self.assertEqual(res.headers[1:5], ["队伍1", "队伍1性别", "队伍2", "队伍2性别"])

    # ---------- 单人赛 ----------
    def test_solo_basic(self):
        grid = [
            [""] * 3, [""] * 3, [""] * 3,
            ["序号", "姓名", "性别"],
            [1, "张三", "男"],
            [2, "李四", "女"],
            [None, None, None],
        ]
        res = R.parse_roster(self._xlsx(grid), "单人赛")
        self.assertTrue(res.ok)
        self.assertEqual(res.count, 2)
        self.assertEqual(res.units, [
            {"name": "张三", "gender": "男"},
            {"name": "李四", "gender": "女"},
        ])

    def test_solo_duplicate_and_invalid_gender(self):
        grid = [
            [""] * 3, [""] * 3, [""] * 3,
            ["序号", "姓名", "性别"],
            [1, "张三", "男"],
            [2, "张三", "女"],
            [3, "王五", "未知"],
        ]
        res = R.parse_roster(self._xlsx(grid), "solo")
        self.assertFalse(res.ok)
        self.assertTrue(any("重复" in e for e in res.errors))
        self.assertTrue(any("不在允许范围" in w for w in res.warnings))

    def test_solo_missing_name_column(self):
        grid = [[""] * 2, [""] * 2, [""] * 2, ["序号", "昵称"], [1, "张三"]]
        res = R.parse_roster(self._xlsx(grid), "solo")
        self.assertFalse(res.ok)
        self.assertTrue(any("姓名" in e for e in res.errors))

    # ---------- 团体赛基础与扩展 ----------
    def test_team_basic_and_no_team_gender_field(self):
        teams = [
            {"name": "一队", "captain": "张三", "captain_gender": "男",
             "members": [("李四", "女")]},
            {"name": "二队", "captain": "赵六", "captain_gender": "男",
             "members": [("钱七", "男"), ("吴八", "女")]},
        ]
        res = R.parse_roster(self._xlsx(make_team_grid(teams, 2)), "团体赛")
        self.assertTrue(res.ok)
        self.assertEqual(res.count, 2)
        self.assertEqual(len(res.units[0]["all_members"]), 2)
        self.assertEqual(len(res.units[1]["all_members"]), 3)
        self.assertNotIn("team_gender", res.units[0])

    def test_team_large_scale_50_teams_30_members(self):
        """压力测试：50 队 × 每队 31 人，确认大表不丢数据、不误判。"""
        teams = []
        for t in range(1, 51):
            teams.append({
                "name": "压力队%02d" % t,
                "captain": "C%02d" % t,
                "captain_gender": "男" if t % 2 else "女",
                "members": [("M%02d_%02d" % (t, k), "女" if k % 3 == 0 else "男")
                            for k in range(1, 31)],
            })
        res = R.parse_roster(self._xlsx(make_team_grid(teams, 30)), "team")
        self.assertTrue(res.ok)
        self.assertEqual(res.count, 50)
        self.assertEqual(len(res.headers), 1 + 50 * 2)
        for u in res.units:
            self.assertEqual(len(u["all_members"]), 31)
        self.assertEqual(len(res.errors), 0)

    def test_team_unlimited_right_and_down(self):
        """队伍 20 支、队员 12 名，验证两个方向都不设上限。"""
        teams = []
        for t in range(1, 21):
            teams.append({
                "name": "队伍%02d" % t,
                "captain": "队长%02d" % t,
                "captain_gender": "男" if t % 2 else "女",
                "members": [("队员%02d_%02d" % (t, k), "男" if k % 2 else "女")
                            for k in range(1, 13)],
            })
        res = R.parse_roster(self._xlsx(make_team_grid(teams, 12)), "team")
        self.assertTrue(res.ok)
        self.assertEqual(res.count, 20)
        self.assertEqual(len(res.headers), 1 + 20 * 2)
        for u in res.units:
            self.assertEqual(len(u["all_members"]), 13)
        self.assertEqual(len(res.errors), 0)

    def test_team_blank_member_is_skipped(self):
        teams = [
            {"name": "一队", "captain": "张三", "captain_gender": "男",
             "members": [("李四", "女"), (None, "男"), ("王五", "男")]},
        ]
        # 队员2 姓名省略但性别格有脏值，应整体跳过
        grid = make_team_grid(teams, 3)
        grid[7][2] = "女"       # 队员2 的性别格
        res = R.parse_roster(self._xlsx(grid), "team")
        self.assertTrue(res.ok)
        self.assertEqual([m["name"] for m in res.units[0]["all_members"]],
                         ["张三", "李四", "王五"])

    def test_team_dirty_gender_on_team_row_ignored(self):
        teams = [{"name": "一队", "captain": "张三", "captain_gender": "男",
                  "members": []}]
        grid = make_team_grid(teams, 1)
        grid[5][2] = "混合队"    # 队名行性别格写脏值
        grid[4][2] = "男女混合"  # 序号行性别格写脏值
        res = R.parse_roster(self._xlsx(grid), "team")
        self.assertTrue(res.ok)
        self.assertEqual(res.warnings, [])
        self.assertNotIn("team_gender", res.units[0])

    def test_team_duplicate_name_is_error(self):
        teams = [
            {"name": "一队", "captain": "张三", "captain_gender": "男",
             "members": []},
            {"name": "一队", "captain": "李四", "captain_gender": "女",
             "members": []},
        ]
        res = R.parse_roster(self._xlsx(make_team_grid(teams, 1)), "team")
        self.assertFalse(res.ok)
        self.assertTrue(any("队名重复" in e for e in res.errors))
        self.assertEqual(res.count, 1)

    def test_team_missing_captain_is_error(self):
        teams = [{"name": "一队", "captain": None, "members": []}]
        res = R.parse_roster(self._xlsx(make_team_grid(teams, 1)), "team")
        self.assertFalse(res.ok)
        self.assertTrue(any("未填队长" in e for e in res.errors))

    def test_team_invalid_gender_is_warning(self):
        teams = [{"name": "一队", "captain": "张三", "captain_gender": "未知",
                  "members": [("李四", "女")]}]
        res = R.parse_roster(self._xlsx(make_team_grid(teams, 1)), "team")
        self.assertTrue(res.ok)
        self.assertTrue(any("不在允许范围" in w for w in res.warnings))

    def test_team_missing_gender_header_degrades_with_warning(self):
        """缺「队伍X性别」表头时按宽容策略处理：可解析，性别留空并警告。

        这是解析器的设计选择（信息列必需、性别列可选）：errors 只放结构性
        阻断错误，性别缺失属于数据不完整，走 warnings。测试锁定该行为。
        """
        grid = [[""] * 2, [""] * 2, [""] * 2, ["项目", "队伍1"],
                ["序号", 1], ["队名", "一队"], ["队长", "张三"], ["队员1", "李四"]]
        res = R.parse_roster(self._xlsx(grid), "team")
        self.assertTrue(res.ok)
        self.assertEqual(res.count, 1)
        self.assertEqual(res.errors, [])
        self.assertTrue(any("未填写性别" in w for w in res.warnings))
        self.assertEqual(res.units[0]["captain_gender"], "")
        self.assertEqual(res.units[0]["members"][0]["gender"], "")

    def test_team_wrong_sheet_name(self):
        teams = [{"name": "一队", "captain": "张三", "captain_gender": "男",
                  "members": []}]
        p = self._xlsx(make_team_grid(teams, 1), sheet="Sheet1")
        res = R.parse_roster(p, "team")
        self.assertFalse(res.ok)
        self.assertTrue(any("参赛名单" in e for e in res.errors))

    # ---------- CSV 与输出 ----------
    def test_csv_team(self):
        teams = [{"name": "一队", "captain": "张三", "captain_gender": "男",
                  "members": [("李四", "女")]}]
        res = R.parse_roster(self._csv(make_team_grid(teams, 1)), "团体赛")
        self.assertTrue(res.ok)
        self.assertEqual(res.count, 1)
        self.assertEqual(len(res.units[0]["all_members"]), 2)

    def test_to_participants_json_and_preview(self):
        teams = [{"name": "一队", "captain": "张三", "captain_gender": "男",
                  "members": [("李四", "女")]}]
        res = R.parse_roster(self._xlsx(make_team_grid(teams, 1)), "team")
        payload = R.to_participants_json(res)
        self.assertEqual(set(payload), {"source", "mode", "count", "units"})
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["mode"], "team")
        text = R.preview_text(res)
        self.assertIn("识别到 1 支队伍", text)
        self.assertIn("张三(男)、李四(女)", text)

    def test_normalize_mode(self):
        self.assertEqual(R.normalize_mode("团体赛"), "team")
        self.assertEqual(R.normalize_mode("单人赛"), "solo")
        self.assertEqual(R.normalize_mode("group"), "team")
        self.assertEqual(R.normalize_mode("unknown"), "solo")

    def test_unsupported_suffix(self):
        p = self.tmp / "roster.txt"
        p.write_text("x", encoding="utf-8")
        res = R.parse_roster(p, "team")
        self.assertFalse(res.ok)
        self.assertTrue(any("仅支持" in e for e in res.errors))


if __name__ == "__main__":
    unittest.main(verbosity=2)
