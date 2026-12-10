# -*- coding: utf-8 -*-
"""参赛名单表格解析：自动识别模板；保留指定性质的兼容接口。

约定（与两份名单模板严格对齐）：
  - 工作表名为「参赛名单」，表头固定第 4 行，数据从第 5 行起。
  - 单人赛 solo（横排）：序号 / 姓名 / 性别，一行一人 → N = 姓名非空行数
  - 团体赛 team（竖排，一列一队）：
      每 2 列 = 1 支队伍：「队伍X」信息列 +「队伍X性别」性别列
      A 列行标签：序号 / 队名 / 队长 / 队员1 / 队员2 …
      性别只对「人」有效：仅队长行、队员行填 男/女；序号行与队名行的性别格留空
      → N = 队名行有内容的队伍列数
      队伍数（向右加列）、队员数（向下加行）均不设上限

支持 .xlsx / .csv。本模块只做「读取 → 清洗 → 校验 → 结构化」，
不写任何文件；调用方决定是否落盘 config/participants.json。
"""
from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from pathlib import Path

VALID_PERSON_GENDER = {"男", "女"}

_TEAM_COL_RE = re.compile(r"^队伍\s*(\d+)$")
_TEAM_GENDER_COL_RE = re.compile(r"^队伍\s*(\d+)\s*性别$")
_MEMBER_ROW_RE = re.compile(r"^队员\s*(\d+)$")

HEADER_ROW = 3          # 0-based → Excel 第 4 行
FIRST_DATA_ROW = 4      # 0-based → Excel 第 5 行
LABEL_COL = 0           # A 列 = 行标签


@dataclass
class RosterResult:
    ok: bool
    mode: str
    source: str
    units: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    headers: list = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.units)

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "mode": self.mode,
            "source": self.source,
            "count": self.count,
            "units": self.units,
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }


def normalize_mode(mode: str) -> str:
    """把界面里的中文赛事性质折算成 solo / team。"""
    s = str(mode or "")
    if "团体" in s or s.lower() in ("team", "group"):
        return "team"
    return "solo"


def _read_grid(path: str | Path) -> list[list]:
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in (".xlsx", ".xlsm", ".xltx"):
        from openpyxl import load_workbook
        wb = load_workbook(str(p), data_only=True)
        try:
            if "参赛名单" not in wb.sheetnames:
                raise ValueError("缺少名为「参赛名单」的工作表，请勿改名")
            ws = wb["参赛名单"]
            return [[c.value for c in row] for row in ws.iter_rows()]
        finally:
            wb.close()
    if suffix == ".csv":
        with open(str(p), "r", encoding="utf-8-sig", newline="") as f:
            return [list(row) for row in csv.reader(f)]
    raise ValueError("仅支持 .xlsx 模板或 .csv 名单文件")


def _text(v) -> str:
    return "" if v is None else str(v).strip()


def _cell(grid, r: int, c: int):
    if r < 0 or c < 0 or r >= len(grid):
        return None
    row = grid[r]
    return row[c] if c < len(row) else None


def _find_col(headers: list[str], *names: str) -> int | None:
    for i, h in enumerate(headers):
        if h in names:
            return i
    return None


def _gender(value, valid: set, label: str, warnings: list) -> str:
    v = _text(value)
    if not v:
        warnings.append("%s 未填写性别" % label)
        return ""
    if v not in valid:
        warnings.append("%s 的性别取值「%s」不在允许范围（%s）" %
                        (label, v, "/".join(sorted(valid))))
    return v


def parse_roster(path: str | Path, mode: str) -> RosterResult:
    """解析名单文件。mode 可为 'solo'/'team' 或中文「单人赛」「团体赛」。"""
    m = normalize_mode(mode)
    src = str(Path(path).name)
    try:
        grid = _read_grid(path)
    except Exception as exc:
        return RosterResult(False, m, src, errors=["无法读取文件：%s" % exc])

    if len(grid) <= HEADER_ROW:
        return RosterResult(False, m, src, errors=["表格行数不足，找不到第 4 行表头"])

    headers = [_text(v) for v in grid[HEADER_ROW]]
    res = RosterResult(True, m, src, headers=headers)

    if m == "solo":
        _parse_solo(grid, headers, res)
    else:
        _parse_team(grid, headers, res)

    res.ok = not res.errors
    return res


def parse_roster_auto(path: str | Path) -> RosterResult:
    """只按文件内容识别，混合模板、残缺结构及错误数据一律拒绝。"""
    source = Path(path).name
    try:
        grid = _read_grid(path)
    except Exception as exc:
        return RosterResult(False, "", source, errors=["无法读取文件：%s" % exc])
    if len(grid) <= HEADER_ROW:
        return RosterResult(False, "", source, errors=["表格行数不足，找不到第 4 行表头"])
    headers = [_text(value) for value in grid[HEADER_ROW]]
    solo = any(h in ("姓名", "选手姓名", "名字") for h in headers)
    team = any(_TEAM_COL_RE.fullmatch(h) or _TEAM_GENDER_COL_RE.fullmatch(h) for h in headers)
    if solo and team:
        return RosterResult(False, "", source, errors=["同时包含个人和队伍表头，无法唯一识别赛事性质；请使用一种名单模板"])
    if not solo and not team:
        return RosterResult(False, "", source, errors=["第 4 行未找到个人名单的「姓名」列或团体名单的「队伍X」列"])
    result = RosterResult(True, "solo" if solo else "team", source, headers=headers)
    if solo:
        if sum(h in ("姓名", "选手姓名", "名字") for h in headers) != 1:
            result.errors.append("姓名列重复，无法确定应读取哪一列")
        if headers.count("性别") != 1:
            result.errors.append("个人名单必须包含唯一的「性别」列")
        _parse_solo(grid, headers, result)
    else:
        info, genders = {}, {}
        for header in headers:
            match = _TEAM_COL_RE.fullmatch(header)
            gender = _TEAM_GENDER_COL_RE.fullmatch(header)
            if match:
                key = int(match.group(1))
                info[key] = info.get(key, 0) + 1
            if gender:
                key = int(gender.group(1))
                genders[key] = genders.get(key, 0) + 1
        for key in sorted(set(info) | set(genders)):
            if info.get(key) != 1 or genders.get(key) != 1:
                result.errors.append("队伍%d 的信息列和性别列必须各有一列且完整配对" % key)
        labels = [_text(_cell(grid, row, LABEL_COL)) for row in range(FIRST_DATA_ROW, len(grid))]
        seen_labels = set()
        for label in labels:
            if label in ("序号", "队名", "队长") or _MEMBER_ROW_RE.fullmatch(label):
                if label in seen_labels:
                    result.errors.append("行标签重复：%s" % label)
                seen_labels.add(label)
        _parse_team(grid, headers, result)
        if "队名" in labels:
            name_row = labels.index("队名") + FIRST_DATA_ROW
            for column, header in enumerate(headers):
                if _TEAM_COL_RE.fullmatch(header) and not _text(_cell(grid, name_row, column)):
                    if any(_text(_cell(grid, row, column)) for row in range(FIRST_DATA_ROW, len(grid))):
                        result.errors.append("%s 列有参赛信息但缺少队名" % header)
        people = set()
        for unit in result.units:
            for person in unit["all_members"]:
                if person["name"] in people:
                    result.errors.append("参赛人员姓名重复：%s" % person["name"])
                people.add(person["name"])
    # 空白性别允许后续补齐并给出提示；非空非法性别不能作为合规数据导入。
    people = result.units if solo else [person for unit in result.units for person in unit["all_members"]]
    for person in people:
        if person["gender"] and person["gender"] not in VALID_PERSON_GENDER:
            result.errors.append("%s 的性别必须为男或女" % person["name"])
    result.ok = not result.errors
    return result


def _parse_solo(grid, headers, res: RosterResult) -> None:
    """横排：一行一名选手。"""
    c_name = _find_col(headers, "姓名", "选手姓名", "名字")
    if c_name is None:
        res.errors.append("找不到「姓名」列，请确认使用单人赛模板且未改动表头")
        return
    c_gender = _find_col(headers, "性别")

    seen = set()
    for r in range(FIRST_DATA_ROW, len(grid)):
        name = _text(_cell(grid, r, c_name))
        if not name:
            continue                                   # 空行 / 提示行自动跳过
        if name in seen:
            res.errors.append("第 %d 行姓名重复：%s" % (r + 1, name))
            continue
        seen.add(name)
        gender = _gender(_cell(grid, r, c_gender) if c_gender is not None else "",
                         VALID_PERSON_GENDER, "选手「%s」" % name, res.warnings)
        res.units.append({"name": name, "gender": gender})

    if not res.units:
        res.errors.append("未识别到任何选手（姓名列全为空）")


def _parse_team(grid, headers, res: RosterResult) -> None:
    """竖排：每 2 列一支队伍，A 列行标签 = 序号/队名/队长/队员X。

    性别只对「人」有效；队名行、序号行的性别格忽略，不读取、不校验。
    """
    # 1) 按表头收集「队伍X / 队伍X性别」成对列，数量不设上限
    pairs: dict[int, dict] = {}
    for i, h in enumerate(headers):
        m1 = _TEAM_COL_RE.match(h)
        m2 = _TEAM_GENDER_COL_RE.match(h)
        if m1:
            pairs.setdefault(int(m1.group(1)), {})["info"] = i
        elif m2:
            pairs.setdefault(int(m2.group(1)), {})["gender"] = i
    slots = [(k, v["info"], v.get("gender"))
             for k, v in sorted(pairs.items()) if "info" in v]
    if not slots:
        res.errors.append(
            "找不到「队伍X / 队伍X性别」成对表头，请确认使用团体赛模板且未改动第 4 行表头")
        return

    # 2) 扫描 A 列行标签，定位固定行与所有队员行（队员行数不设上限）
    fixed_rows: dict[str, int] = {}
    member_rows: list[tuple[int, int]] = []
    for r in range(FIRST_DATA_ROW, len(grid)):
        label = _text(_cell(grid, r, LABEL_COL))
        if not label:
            continue
        if label in ("序号", "队名", "队长"):
            fixed_rows[label] = r
        else:
            mm = _MEMBER_ROW_RE.match(label)
            if mm:
                member_rows.append((int(mm.group(1)), r))
    member_rows.sort()

    if "队名" not in fixed_rows:
        res.errors.append("A 列缺少「队名」行")
    if "队长" not in fixed_rows:
        res.errors.append("A 列缺少「队长」行")
    if "队名" not in fixed_rows or "队长" not in fixed_rows:
        return

    r_team = fixed_rows["队名"]
    r_cap = fixed_rows["队长"]
    r_no = fixed_rows.get("序号")

    # 3) 逐列（逐队）解析
    seen = set()
    for k, ci, cg in slots:
        team = _text(_cell(grid, r_team, ci))
        if not team:
            continue                                   # 空列不算队伍
        duplicate = team in seen
        if duplicate:
            res.errors.append("队伍%d 队名重复：%s" % (k, team))
        else:
            seen.add(team)

        captain = _text(_cell(grid, r_cap, ci))
        if not captain:
            res.errors.append("队伍%d「%s」未填队长" % (k, team))
        captain_gender = _gender(
            _cell(grid, r_cap, cg) if cg is not None else "",
            VALID_PERSON_GENDER, "队长「%s」" % captain, res.warnings)

        members = []
        for _, mr in member_rows:
            mname = _text(_cell(grid, mr, ci))
            if not mname:
                continue                               # 空姓名格跳过，性别列一并忽略
            mgender = _gender(
                _cell(grid, mr, cg) if cg is not None else "",
                VALID_PERSON_GENDER, "队员「%s」" % mname, res.warnings)
            members.append({"name": mname, "gender": mgender})

        all_members = ([{"name": captain, "gender": captain_gender}]
                       if captain else []) + members
        index = _text(_cell(grid, r_no, ci)) if r_no is not None else str(k)

        if not duplicate:
            res.units.append({
                "index": index or str(k),
                "name": team,
                "captain": captain,
                "captain_gender": captain_gender,
                "members": members,
                "all_members": all_members,
            })

    if not res.units:
        res.errors.append("未识别到任何队伍（「队名」行全为空）")
    if not member_rows:
        res.warnings.append("未找到任何「队员X」行，各队将只有队长一名成员")


def to_participants_json(res: RosterResult) -> dict:
    """转成 config/participants.json 的内容（不含校验信息）。"""
    return {
        "source": res.source,
        "mode": res.mode,
        "count": res.count,
        "units": res.units,
    }


def preview_text(res: RosterResult, limit: int = 8) -> str:
    """给配置程序预览框用的可读文本。"""
    if not res.ok:
        return "解析失败：\n  - " + "\n  - ".join(res.errors)

    lines = ["识别到 %d %s，来源：%s" %
             (res.count, "支队伍" if res.mode == "team" else "名选手", res.source)]
    if res.mode == "solo":
        for u in res.units[:limit]:
            lines.append("  · %s（%s）" % (u["name"], u["gender"] or "性别未填"))
    else:
        for u in res.units[:limit]:
            names = "、".join(
                "%s(%s)" % (x["name"], x["gender"] or "?")
                for x in u["all_members"])
            lines.append("  · %s %s｜队长 %s｜成员 %d 人：%s" %
                         (u["index"], u["name"], u["captain"] or "缺",
                          len(u["all_members"]), names or "无"))
    if res.count > limit:
        lines.append("  …… 其余 %d 项省略" % (res.count - limit))
    if res.warnings:
        lines.append("提示 %d 条：" % len(res.warnings))
        for w in res.warnings[:5]:
            lines.append("  ! " + w)
        if len(res.warnings) > 5:
            lines.append("  ! …… 另有 %d 条" % (len(res.warnings) - 5))
    return "\n".join(lines)
