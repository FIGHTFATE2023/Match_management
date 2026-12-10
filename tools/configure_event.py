"""赛事配置文件生成器。

四页设置可自由回看；草稿以专用格式保存在 config/event.eventdraft。
正式导出为v4文件，event是唯一权威配置，由支持执行合同的其他程序消费。
不访问比赛数据库，不启动或清空比赛管理系统。
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

import tkinter as tk
from tkinter import messagebox, ttk

import config_constants as R
import config_constants as file_store
import config_dependencies as D
import config_contract as contract
import config_options as O
import roster_bridge as roster
import ui_theme as T
from event_core import drafts
from ui_interactions import center_window, fit_window, ask_save_changes
from config_wizard import (
    WizardFrame, STAGE_TITLES, STAGE_SUBTITLES, STAGE_ITEMS,
    GLOBAL_CODES, STAGE_CODES, BASIC_CODES, stages_for, is_group, stage_count,
    stage_index, base_key, title_of, BY_CODE, roster_brief,
)

# 模板标识集合：仅用于校验草稿里的 tpl_key 是否合法，不承载规则数据。
TEMPLATES = {
    R.DEFAULT_RULE_KEY: None,
    R.INDEPENDENT_RULE_KEY: None,
}


def _default_option_values() -> dict:
    """新建配置不预选，避免把程序默认值当成用户已完成的设置。"""
    return {item["code"]: "" for item in O.ITEMS + O.BASIC_SCORING_ITEMS}


# 旧版选项文案 -> 新版选项（仅读入时兼容，不改写用户已有配置文件）
LEGACY_OPTION_MAP = {
    "retirement": {"标准国际规则（成绩全清）": "清除已有成绩"},
    "team_player_rules.order_locked": {
        "按固定顺序出场（保留追分版临时修改选手）": "锁定（按固定顺序出场）",
        "临时修改权限：队长修改": "不锁定（可自由调整）",
        "临时修改权限：裁判修改": "不锁定（可自由调整）",
        "修改（临时修改权限）": "不锁定（可自由调整）",
    },
}

NUMERIC_CODES = tuple(item["code"] for item in O.ITEMS + O.BASIC_SCORING_ITEMS if item["type"] == "数值")


def stage_count_from_saved(value) -> int:
    """从配置中解析阶段数量，非法值回退为 1。"""
    try:
        return max(1, min(16, int(str(value).strip())))
    except (ValueError, TypeError, AttributeError):
        return 1


def _coerce_legacy_option(code: str, value):
    """把旧版取值兼容到新版选项，避免旧配置打开后无法通过校验。"""
    text = str(value)
    if not text:
        return value
    mapped = LEGACY_OPTION_MAP.get(code)
    if mapped and text in mapped:
        return mapped[text]
    if code in NUMERIC_CODES:
        m = re.match(r"\s*(\d+)", text)
        if m:
            return m.group(1)
    return value


def _blank_stage_config(defaults: dict | None = None) -> dict:
    """生成一份空的阶段配置（用全局默认值）+ 空对局列表。"""
    d = defaults if defaults is not None else _default_option_values()
    cfg = {code: d.get(code, "") for code in STAGE_CODES}
    cfg["games"] = []
    return cfg


def load_ui_options() -> dict:
    raw = load_editor_file()
    saved = raw.get("ui_options")
    if not isinstance(saved, dict):
        return _default_option_values()
    merged = _default_option_values()
    for k, v in saved.items():
        if k in merged:
            merged[k] = _coerce_legacy_option(k, v)
        elif k in ("_stage_count", "_stages"):
            # v8 起阶段数量与各阶段配置存在这两个键里，必须一并回读，
            # 否则上次保存的多阶段配置在重开窗口时会退回到 1 阶段。
            merged[k] = v
    return merged


CONFIG_FILE_FORMAT = contract.FORMAT
CONFIG_FILE_VERSION = contract.VERSION


def draft_path():
    return file_store.CONFIG_PATH.with_name("event.eventdraft")


def load_editor_file():
    try:
        return drafts.read_draft(draft_path())
    except (OSError, ValueError):
        pass
    for path in (file_store.CONFIG_PATH.with_name("event.draft.json"), file_store.CONFIG_PATH):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                continue
            if raw.get("version") in (3, contract.VERSION) and "event" in raw:
                return contract.to_editor(raw)
            return raw
        except (OSError, ValueError, TypeError):
            continue
    return {}


def build_export_payload(app) -> dict:
    """只生成通过完整校验的正式文件。"""
    if not app._resize_stages():
        raise ValueError("阶段数量无效或已取消调整。")
    app._sync_all()
    errors = contract.validate(app)
    if errors:
        raise ValueError("\n".join(message for _, message in errors))
    return {"format": CONFIG_FILE_FORMAT, "version": CONFIG_FILE_VERSION,
            "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "event": contract.event_data(app)}


def read_import_payload(path: Path) -> tuple[bool, object]:
    """读取并校验导入文件，返回 (成功, payload 或错误信息)。"""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"无法读取配置文件：{exc}"
    if not isinstance(raw, dict):
        return False, "配置文件格式错误（顶层不是对象）。"
    fmt = raw.get("format")
    if fmt != CONFIG_FILE_FORMAT:
        return False, f"不是本系统的赛事配置文件（format={fmt!r}）。"
    ver = raw.get("version")
    if ver not in (None, 1, 2, 3, CONFIG_FILE_VERSION):
        return False, f"配置文件版本不兼容（version={ver}）。"
    if ver in (3, CONFIG_FILE_VERSION):
        try:
            return True, contract.to_editor(raw)
        except (ValueError, TypeError, KeyError) as exc:
            return False, str(exc)
    if raw.get("ui_options") is not None and not isinstance(raw["ui_options"], dict):
        return False, "ui_options 必须是对象。"
    uo_check = raw.get("ui_options") or {}
    stages_check = uo_check.get("_stages", [])
    if not isinstance(stages_check, list) or any(not isinstance(v, dict) for v in stages_check):
        return False, "阶段配置必须是对象列表。"
    if not isinstance(raw.get("ui_options"), dict) and "rule_set" not in raw:
        return False, "配置文件缺少有效内容。"
    # v8 兼容：旧文件的 basics 是单个 dict（全局共用），归一化回填到第 1 阶段
    basics = raw.get("basics")
    uo = raw.get("ui_options")
    if isinstance(basics, dict) and isinstance(uo, dict):
        stages = uo.get("_stages")
        if isinstance(stages, list) and stages and isinstance(stages[0], dict):
            for code in BASIC_CODES:
                if code in basics and not str(stages[0].get(code, "")).strip():
                    stages[0][code] = str(basics[code])
    ok2, roster_msg = roster.from_import(raw)
    if not ok2:
        return False, str(roster_msg)
    return True, raw


class ConfigApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        T.apply_theme(self.root)
        self.root.title("赛事配置 · 社区版 · 设置、保存草稿与导出配置文件")
        fit_window(self.root)

        self.TEMPLATES = TEMPLATES
        self.section_states = {}
        self._removed_stages = []
        self._stage_undo_count = None
        self.stage_notice = tk.StringVar(value="")
        self.selected_stage = 0
        self.scroll_positions = {}
        self.save_state = tk.StringVar(value="已载入配置")
        self._saved_at = ""
        self._last_save_error = ""
        saved_file = load_editor_file()
        self._loaded_label = "已载入配置" if saved_file else "新建配置"
        self.migration_notice = saved_file.get("_migration_notice", "")
        self.tpl_key = tk.StringVar(value=saved_file.get("tpl_key") or saved_file.get("rule_key") or R.DEFAULT_RULE_KEY)
        self.event_name = tk.StringVar(value=saved_file.get("event_name") or "")
        self.status = tk.StringVar(value="")
        # v9：基础记分数值不再放全局 StringVar，而是随每阶段配置存在 stage_configs 中

        # 参赛名单：启动时从 config/participants.json 回读
        self.roster_data = saved_file.get("participants") if "participants" in saved_file else roster.load()
        self.roster_preview = tk.StringVar(value=roster.preview(self.roster_data, limit=None))
        inferred_count = len(self.roster_data.get("units", [])) if self.roster_data else ""
        self.participant_count = tk.StringVar(value=str(inferred_count or saved_file.get("participant_count") or ""))
        self.referee_names = tk.StringVar(value=saved_file.get("referee_names") or "")

        saved_options = load_ui_options()
        defaults = _default_option_values()

        # 全局选项变量（赛事性质 / 弃权 / 退赛）
        self.option_vars: dict[str, tuple[str, object]] = {}
        for code in GLOBAL_CODES:
            self.option_vars[code] = self._make_var(code, saved_options.get(code, defaults.get(code, "")))
        if self.roster_data and self.roster_data.get("mode") in ("solo", "team"):
            self._set_option("tournament_mode", "团体赛（以队伍为单位参赛）" if self.roster_data["mode"] == "team" else "单人赛（个人独立参赛）")
        self._normalize_end_decider()
        self.option_vars["tournament_mode"][1].trace_add("write", self._normalize_end_decider)

        # 阶段配置 + 每阶段独立变量
        raw_count = saved_options.get("_stage_count", "1" if saved_file else "")
        n0 = stage_count_from_saved(raw_count)
        self.stage_count = tk.StringVar(value=str(raw_count))
        self.stage_configs: list[dict] = []
        self.stage_vars: list[dict[str, tuple[str, object]]] = []
        saved_stages = saved_options.get("_stages")
        saved_list = saved_stages if isinstance(saved_stages, list) else []
        sources = [saved_list[idx] if idx < len(saved_list) and isinstance(saved_list[idx], dict) else (saved_options if idx == 0 else {}) for idx in range(n0)]
        sources = D.migrate_final_fields(sources, D.participant_count(self))
        if len(sources) != n0:
            self.migration_notice = "旧版隐藏的淘汰决赛已拆分为独立阶段，请核对设置。"
            self.stage_count.set(str(len(sources)))
        n0 = len(sources)
        for idx in range(n0):
            src = sources[idx]
            cfg = _blank_stage_config(defaults)
            for code in STAGE_CODES:
                if code in src:
                    cfg[code] = _coerce_legacy_option(code, src.get(code, ""))
            self._migrate_stage(cfg, src)
            games = src.get("games")
            cfg["games"] = self._sanitize_games(games)
            self.stage_configs.append(cfg)
        self._rebuild_stage_vars()

        self.stages = stages_for(self)
        self.current = 0
        self.completed: set[str] = set()
        self._visited_steps = set()
        self._summary_reviewed = None
        self._validation_checked = False
        self._validation_scope = None
        self.validation_errors = []
        self._validation_focus = None
        self._progress_traces = []
        self._build_ui()
        self._install_progress_traces()
        self.on_template_change()
        self._refresh_status()
        self._show_stage(0)
        self._saved_state = self._state_token()
        self._update_save_state()
        self.root.protocol("WM_DELETE_WINDOW", self._close)
        self.root.bind("<Return>", self._finish_input)
        self.root.bind("<Button-1>", self._blank_click, add="+")
        self.root.bind("<Control-s>", lambda e: self._shortcut(self._save))
        self.root.bind("<Control-o>", lambda e: self._shortcut(self._import_file))
        center_window(self.root)

    # ---------- 变量构造 ----------
    @staticmethod
    def _make_var(code: str, value):
        it = BY_CODE[code]
        val = "" if value is None else str(value)
        if it["type"] == "多选":
            return ("multi", tk.StringVar(value=val))
        if it["type"] == "数值":
            return ("entry", tk.StringVar(value=val))
        return ("combo", tk.StringVar(value=val))

    @staticmethod
    def _sanitize_games(games) -> list[dict]:
        out = []
        if not isinstance(games, list):
            return out
        for g in games:
            if not isinstance(g, dict):
                continue
            t = str(g.get("type", "")).strip()
            if not t:
                continue
            # v9：对局只保留类型；旧配置里的 count 字段被忽略
            out.append({"type": t})
        return out

    def _rebuild_stage_vars(self) -> None:
        self.stage_vars = []
        for cfg in self.stage_configs:
            vars_map = {}
            for code in STAGE_CODES:
                vars_map[code] = self._make_var(code, cfg.get(code, ""))
            self.stage_vars.append(vars_map)
        self._normalize_grouping_methods()
        if hasattr(self, "_progress_traces"):
            self._install_progress_traces()

    # ---------- 参赛名单 ----------
    def _event_mode_value(self) -> str:
        return str(self.opt_value("tournament_mode") or "")

    def _import_roster(self) -> None:
        from tkinter import filedialog
        path = filedialog.askopenfilename(
            title="导入参赛名单",
            filetypes=[("名单表格", "*.xlsx *.xlsm *.csv"), ("所有文件", "*.*")],
         parent=self.root)
        if not path:
            return
        ok, result = roster.parse_file(path)
        if not ok:
            messagebox.showerror("名单不可识别", str(result), parent=self.root)
            return
        if self.roster_data and not messagebox.askyesno(
                "替换参赛名单", "当前名单：" + roster.brief(self.roster_data) +
                "\n新名单：" + roster.brief(result) +
                "\n\n替换后将按新名单更新赛事性质与参赛数量。是否继续？", parent=self.root):
            return
        self.roster_data = result
        detected_mode = "团体赛（以队伍为单位参赛）" if result["mode"] == "team" else "单人赛（个人独立参赛）"
        self._set_option("tournament_mode", detected_mode)
        self.roster_preview.set(roster.preview(result, limit=None))
        self.participant_count.set(str(len(result.get("units", []))))
        messagebox.showinfo(
            "名单导入成功",
            "已自动识别赛事性质：" + detected_mode + "\n" + roster.brief(result) +
            "\n\n请核对预览内容；名单会随草稿或最终配置一起保存。" +
            ("\n\n待完善信息：\n" + "\n".join(result["warnings"]) if result.get("warnings") else ""),
         parent=self.root)
        self._refresh_page()

    def _clear_roster(self) -> None:
        if not self.roster_data:
            messagebox.showinfo("无需清除", "当前没有已导入的参赛名单。", parent=self.root)
            return
        if not messagebox.askyesno(
                "清除参赛名单", "确定清除当前已导入的参赛名单吗？", icon="warning", parent=self.root):
            return
        ok, msg = True, "当前编辑中的名单已清除；保存草稿或导出后生效。"
        self.roster_data = None
        self.roster_preview.set(roster.preview(None))
        messagebox.showinfo("已清除", msg, parent=self.root) if ok else messagebox.showwarning("清除提示", msg, parent=self.root)
        self._refresh_page()

    # ---------- 选项读写 ----------
    def opt_value(self, code: str):
        if code in self.option_vars:
            kind, obj = self.option_vars[code]
        else:
            return self._stage_value(code)
        if kind == "multi":
            return [x for x in str(obj.get()).split("||") if x]
        if kind == "multi_vars":
            return [c for c, bv in obj if bv.get()]
        if code == "end_confirm_count":
            return D.confirmation_value(self, obj.get())
        return obj.get()

    def _stage_value(self, code: str, stage_idx: int = 0):
        """从阶段配置取值（阶段页外调用默认第 1 阶段）。"""
        cfg = self.stage_configs[stage_idx] if stage_idx < len(self.stage_configs) else {}
        v = cfg.get(code, "")
        if isinstance(v, str) and "||" in v:
            return v.split("||")
        return v

    def _set_option(self, code: str, value) -> None:
        """设置全局选项（阶段选项请用 _set_stage_option）。"""
        value = _coerce_legacy_option(code, value)
        if code == "match_end_decider" and value and "单人赛" in self._event_mode_value():
            value = "由裁判判定"
        if code == "end_confirm_count":
            value = D.confirmation_value(self, value)
        kind, obj = self.option_vars[code]
        if kind == "multi":
            obj.set("||".join(value) if isinstance(value, list) else str(value or ""))
        elif kind == "multi_vars":
            want = set(value) if isinstance(value, list) else set(str(value or "").split("||"))
            for c, bv in obj:
                bv.set(c in want)
        else:
            obj.set("" if value is None else str(value))

    def _normalize_end_decider(self, *_):
        if "单人赛" in self._event_mode_value():
            self.option_vars["match_end_decider"][1].set("由裁判判定")
        self._normalize_grouping_methods()

    def _normalize_grouping_methods(self):
        for index, variables in enumerate(getattr(self, "stage_vars", [])):
            var = variables["grouping_method"][1]
            value = D.grouping_method(var.get(), self._event_mode_value())
            if var.get() != value:
                var.set(value)
            self.stage_configs[index]["grouping_method"] = value

    def referee_list(self):
        return [name.strip() for name in re.split(r"[\n,，、;；]+", self.referee_names.get()) if name.strip()]

    def _finish_input(self, event=None):
        if event is not None and event.widget.winfo_class() == "Text":
            return
        if self.current == 0 and not self._resize_stages():
            return "break"
        self._sync_all()
        page = self.stage_holder.winfo_children()[0]
        page._update_feedback() if self.current == 1 else self._update_progress()
        self.root.focus_set()
        return "break"

    def _blank_click(self, event):
        if event.widget.winfo_class() in ("TFrame", "Frame", "TLabel", "Label", "TLabelframe", "Labelframe", "Canvas", "Tk"):
            self._finish_input(event)

    def _set_stage_option(self, idx: int, code: str, value) -> None:
        if not 0 <= idx < len(self.stage_vars):
            return
        if code == "grouping_method":
            value = D.grouping_method(value, self._event_mode_value())
        kind, obj = self.stage_vars[idx][code]
        if kind == "multi":
            obj.set("||".join(value) if isinstance(value, list) else str(value or ""))
        elif kind == "multi_vars":
            want = set(value) if isinstance(value, list) else set(str(value or "").split("||"))
            for c, bv in obj:
                bv.set(c in want)
        else:
            obj.set("" if value is None else str(value))

    # ---------- 阶段变量同步 ----------
    def _sync_all(self) -> None:
        """把控件当前值写回阶段配置（对局编排由按钮直接改配置）。"""
        for idx, cfg in enumerate(self.stage_configs):
            if idx >= len(self.stage_vars):
                continue
            for code in STAGE_CODES:
                kind, obj = self.stage_vars[idx][code]
                if kind == "multi":
                    cfg[code] = str(obj.get())
                elif kind == "multi_vars":
                    cfg[code] = "||".join(c for c, bv in obj if bv.get())
                else:
                    cfg[code] = str(obj.get())
            cfg.setdefault("games", [])

    def _resize_stages(self) -> bool:
        self._sync_all()
        try:
            n = int(self.stage_count.get())
            if not 1 <= n <= 16:
                raise ValueError
        except (TypeError, ValueError):
            self.status.set("阶段数量有误：请输入 1～16 的整数。")
            return False
        old = len(self.stage_configs)
        if n == old:
            return True
        if n < old:
            self._stage_undo_count = max(old, self._stage_undo_count or old)
            self._removed_stages = self.stage_configs[n:] + self._removed_stages
            self.stage_configs = self.stage_configs[:n]
            self.stage_notice.set("已暂存移除阶段的设置，可撤销本次减少。")
        while len(self.stage_configs) < n:
            self.stage_configs.append(self._removed_stages.pop(0) if self._removed_stages else _blank_stage_config())
        self._rebuild_stage_vars()
        self.selected_stage = min(self.selected_stage, n - 1)
        if not self._removed_stages:
            self._stage_undo_count = None
            self.stage_notice.set("")
        self.completed.discard("stage")
        return True

    def _on_stage_count_change(self) -> None:
        if self._resize_stages():
            # FocusOut 不重建当前输入框，避免丢失焦点；切页时更新阶段区域。
            self.status.set("阶段数量：%s" % self.stage_count.get())
            self._update_progress()

    def _undo_stage_reduction(self):
        if self._stage_undo_count is None:
            return
        self.stage_count.set(str(self._stage_undo_count))
        self._resize_stages()
        self._refresh_page()
        self.status.set("已恢复移除的阶段及其设置。")

    def _add_round_robin_followup(self):
        self._sync_all()
        if len(self.stage_configs) != 1 or self.stage_configs[0].get("stage_type") != D.RR or self.stage_configs[0].get("round_robin_final") != "出线后再比赛":
            return
        self.stage_count.set("2")
        if not self._resize_stages():
            return
        self._set_stage_option(0, "round_robin_final", "")
        self._show_stage(self.stages.index("stage"))
        self.status.set("已增加阶段2；请填写阶段1出线名额，并选择阶段2的赛制与计分设置。")

    @staticmethod
    def _migrate_stage(cfg, src):
        if "ranking_method" not in src:
            simple = str(src.get("tie_breaking_rules.simple", "" )).startswith("启用")
            intl = str(src.get("tie_breaking_rules.intl", "")).startswith("启用")
            if intl or simple:
                cfg["ranking_method"] = O.choices(BY_CODE["ranking_method"])[0 if intl and not simple else 1]
        old_reset = str(cfg.get("grand_final_reset", ""))
        if old_reset in ("胜者组冠军赢1场即夺冠", "败者组冠军需连赢2场（Bracket Reset）"):
            cfg["grand_final_reset"] = O.choices(BY_CODE["grand_final_reset"])[0]

    def _state_token(self):
        return json.dumps({"name": self.event_name.get(), "count": self.stage_count.get(), "participant_count": self.participant_count.get(),
                           "template": self.tpl_key.get(), "referee_names": self.referee_names.get(), "options": self._collect_options(),
                           "participants": self.roster_data}, ensure_ascii=False, sort_keys=True)

    def _confirm_discard(self):
        return self._state_token() == self._saved_state or messagebox.askyesno(
            "尚未保存的修改", "当前修改尚未保存草稿或导出。是否放弃这些修改？", parent=self.root)

    def _close(self):
        if self._state_token() == self._saved_state:
            self.root.destroy()
            return
        choice = ask_save_changes(self.root)
        if choice == "discard" or (choice == "save" and self._save()):
            self.root.destroy()

    @staticmethod
    def _shortcut(action):
        action()
        return "break"

    def _update_save_state(self):
        if not hasattr(self, "_saved_state"):
            return
        dirty = self._state_token() != self._saved_state
        self.save_state.set("● 有未保存的修改" if dirty else ("✓ 草稿已保存 " + self._saved_at if self._saved_at else "✓ " + self._loaded_label))
        self.root.title(("* " if dirty else "") + "赛事配置 · 社区版 · 设置、保存草稿与导出配置文件")

    def _remember_scroll(self):
        for page in self.stage_holder.winfo_children():
            if hasattr(page, "remember_scroll"):
                page.remember_scroll()

    def _edit_stage(self, index):
        self._remember_scroll()
        self.selected_stage = index
        self._show_stage(self.stages.index("stage"))

    def _scoring_preview(self, i):
        cfg = self.stage_configs[i]
        try:
            if "追分制" in cfg["scoring_scheme"]:
                step = int(cfg["base_step"])
                return "逐局累计目标：" + " / ".join(str(step * (k + 1)) for k in range(len(cfg.get("games", [])))) + " 分；比分跨局继承。"
            return "每局从 0:0 开始，目标 %s 分；%s。" % (contract.target_points(cfg), cfg["best_of_sets"])
        except (ValueError, KeyError):
            return "填写有效分数后显示计分示例。"

    def _collect_options(self) -> dict:
        self._sync_all()
        out = {}
        for code in GLOBAL_CODES:
            out[code] = self.opt_value(code)
        out["_stage_count"] = self.stage_count.get().strip()
        out["_stages"] = [dict(cfg) for cfg in self.stage_configs]
        return out

    # ---------- 界面 ----------
    def _build_ui(self) -> None:
        # 页头：标题 + 步骤提示，之间用细分隔线分区
        head = ttk.Frame(self.root, padding=(18, 12, 18, 8))
        head.pack(fill="x")
        title_row = ttk.Frame(head)
        title_row.pack(fill="x")
        ttk.Label(title_row, text="配置赛事 · 生成配置文件",
                  font=T.FONT_TITLE).pack(side="left")
        ttk.Label(title_row, textvariable=self.save_state, foreground=T.INK_SUB).pack(side="right")
        ttk.Label(head,
                  text="按 ① 赛事类型 → ② 赛制阶段 → ③ 运行与异常 → ④ 配置总览 的顺序填写，可随时保存草稿。",
                  foreground=T.INK_SUB).pack(anchor="w", pady=(5, 0))
        ttk.Separator(self.root, orient="horizontal").pack(fill="x", padx=18)

        self.progress = ttk.Frame(self.root, padding=(14, 10))
        self.progress.pack(fill="x")

        self.stage_holder = ttk.Frame(self.root)
        # 先为固定操作栏分配空间，剩余空间再交给滚动内容，避免矮屏挤掉按钮。
        footer = ttk.Frame(self.root)
        footer.pack(side="bottom", fill="x")
        ttk.Separator(footer, orient="horizontal").pack(fill="x", padx=18)
        bottom = ttk.Frame(footer, padding=(14, 10))
        bottom.pack(fill="x")
        # 主操作（上一步/下一步）在左，文件类操作在右，符合“推进流程 → 处理文件”的直觉顺序
        self.prev_btn = ttk.Button(bottom, text="上一步", command=self._prev,
                                   style="Quiet.TButton")
        self.prev_btn.pack(side="left", padx=(0, 8))
        self.next_btn = ttk.Button(bottom, text="下一步 →", command=self._next,
                                   style="Accent.TButton")
        self.next_btn.pack(side="left", padx=(0, 8))
        self.save_btn = ttk.Button(bottom, text="保存草稿", command=self._save)
        self.save_btn.pack(side="left", padx=(0, 8))
        self.export_btn = ttk.Button(bottom, text="校验并导出", command=self._export_file,
                                     style="Quiet.TButton")
        self.export_btn.pack(side="right", padx=(8, 0))
        ttk.Button(bottom, text="关闭", command=self._close).pack(side="right", padx=(0, 8))
        files = ttk.Menubutton(bottom, text="文件 ▾")
        menu = tk.Menu(files, tearoff=False)
        menu.add_command(label="导入配置…   Ctrl+O", command=self._import_file)
        menu.add_command(label="保存草稿     Ctrl+S", command=self._save)
        menu.add_separator()
        menu.add_command(label="清空设置…", command=self._reset_defaults)
        files.configure(menu=menu)
        files.pack(side="right", padx=(0, 8))
        status_bar = ttk.Frame(footer, padding=(18, 6))
        status_bar.pack(fill="x")
        ttk.Label(status_bar, textvariable=self.status, foreground=T.INK_SUB).pack(anchor="w")
        self.stage_holder.pack(fill="both", expand=True, padx=14, pady=(4, 6))

    def _draw_progress(self) -> None:
        for w in list(self.progress.winfo_children()):
            w.destroy()
        self.progress_buttons = {}
        n = len(self.stages)
        for i, key in enumerate(self.stages):
            cell = ttk.Frame(self.progress)
            cell.pack(side="left", expand=True, fill="x")
            button = tk.Button(cell, font=T.FONT_STEP,
                               command=lambda idx=i: self._jump_to_step(idx),
                               relief="raised", borderwidth=1, padx=8, pady=9,
                               cursor="hand2", activebackground=T.ACCENT_SOFT)
            button.pack(fill="x", padx=4)
            self.progress_buttons[key] = button
            if i < n - 1:
                tk.Label(self.progress, text="›", font=("Microsoft YaHei UI", 18),
                         foreground="#C3CEDA").pack(side="left", pady=(6, 0))
        self._update_progress()

    def _install_progress_traces(self):
        for var, trace in self._progress_traces:
            var.trace_remove("write", trace)
        variables = [self.event_name, self.participant_count, self.stage_count, self.referee_names]
        variables += [var for _, var in self.option_vars.values()]
        variables += [var for stage in self.stage_vars for _, var in stage.values()]
        self._progress_traces = [(var, var.trace_add("write", self._update_progress)) for var in variables]

    def _update_progress(self, *_):
        if not hasattr(self, "progress_buttons"):
            return
        self._sync_all()
        errors = contract.validate(self, details=True)
        self.validation_errors = errors
        invalid = {issue[0] for issue in errors}
        self.completed = {key for key in self._visited_steps if key != "confirm" and key not in invalid}
        if "type" in invalid:
            self.completed.discard("stage")
        token = self._state_token()
        self._update_save_state()
        if self._summary_reviewed != token:
            self._summary_reviewed = None
        if not errors and self._summary_reviewed == token:
            self.completed.add("confirm")
        for i, key in enumerate(self.stages):
            done, active = key in self.completed, i == self.current
            state = "✓ 已完成" if done else ("填写中" if active else "待填写")
            color = T.SUCCESS if done else (T.ACCENT if active else T.MUTED)
            problems = len(errors) if key == "confirm" else sum(issue[0] == key for issue in errors)
            failed = self._validation_checked and problems > 0 and (self._validation_scope is None or key in self._validation_scope)
            if failed:
                state, color = f"！{problems} 项问题", T.ERROR
            self.progress_buttons[key].config(
                text=f"{i + 1}. {title_of(self, key)}\n{state}" + (" · 当前" if active else ""),
                fg=color, disabledforeground=color,
                bg=T.ERROR_SOFT if failed else (T.SUCCESS_SOFT if done else T.BAR),
                state="normal", cursor="hand2", relief="sunken" if active else "raised")
        self.export_btn.configure(state="disabled" if self._validation_checked and errors else "normal")
        for page in self.stage_holder.winfo_children():
            if hasattr(page, "apply_validation"):
                page.apply_validation([issue for issue in errors if self._validation_scope is None or issue[0] in self._validation_scope] if self._validation_checked else [])
        if self._validation_focus is not None and self._validation_focus not in errors:
            self._validation_focus = None
            self.status.set("该问题已修正；其他问题请到配置总览查看。" if errors else "全部校验通过，请到配置总览核对后导出。")

    def _jump_to_step(self, idx):
        if not self._resize_stages() and self.stages[idx] != "confirm":
            self._focus_page_error("type")
            return
        self._update_progress()
        if idx > 0 and self.stages[idx] != "confirm":
            error = self._validate_stage("type")
            if error:
                self._focus_page_error("type")
                return
        self._show_stage(idx)

    def _show_stage(self, idx: int, remember=True) -> None:
        if remember:
            self._remember_scroll()
        self._validation_focus = None
        self.current = idx
        self._visited_steps.add(self.stages[idx])
        self._sync_all()
        if self.stages[idx] == "confirm":
            self._validation_checked = True
            self._validation_scope = None
            self.validation_errors = contract.validate(self, details=True)
        if self.stages[idx] == "confirm" and not contract.validate(self):
            self._summary_reviewed = self._state_token()
        for w in list(self.stage_holder.winfo_children()):
            w.destroy()
        key = self.stages[idx]
        page = WizardFrame(self.stage_holder, self, key)
        page.pack(fill="both", expand=True)
        page.restore_scroll()
        self._update_progress()
        self._draw_progress()
        self.prev_btn.config(state="normal" if idx > 0 else "disabled")
        last = idx == len(self.stages) - 1
        self.next_btn.config(state="disabled" if last else "normal", style="Quiet.TButton" if last else "Accent.TButton")
        self.export_btn.config(style="Accent.TButton" if last else "Quiet.TButton")
        self.save_btn.config(state="normal")
        self.status.set("步骤 %d/%d：%s" % (idx + 1, len(self.stages), title_of(self, key)) + (" · " + self.migration_notice if self.migration_notice else ""))
        if key == "confirm":
            self.status.set("校验未通过：共 %d 项问题，请点击「前往修改」。" % len(self.validation_errors) if self.validation_errors else "校验通过：请核对配置后导出。")

    def _show_validation_issue(self, issue):
        page_key, _, index, section = issue
        if index is not None and section is not None:
            self.section_states[(index, section)] = True
        if page_key == "stage" and index is not None:
            self.selected_stage = index
        self._show_stage(self.stages.index(page_key))
        page = self.stage_holder.winfo_children()[0]
        page.defer(lambda: page.scroll_to_issue(issue))
        self._validation_focus = issue
        self.status.set(issue[1])

    def _focus_page_error(self, key):
        self._validation_checked = True
        if self._validation_scope is not None or "confirm" not in self._visited_steps:
            self._validation_scope = {key}
        issue = next((issue for issue in contract.validate(self, details=True) if issue[0] == key), None)
        if issue:
            self._show_validation_issue(issue)
        self._update_progress()

    def _refresh_page(self) -> None:
        """当前页重绘（渐进披露：控件变化后展开后续项）。"""
        self._sync_all()
        self._remember_scroll()
        for w in list(self.stage_holder.winfo_children()):
            w.destroy()
        key = self.stages[self.current]
        page = WizardFrame(self.stage_holder, self, key)
        page.pack(fill="both", expand=True)
        page.restore_scroll()
        self._update_progress()

    # ---------- 校验 ----------
    def _validate_stage(self, key: str):
        return next((message for page, message in contract.validate(self) if page == key), None)

    def _next(self) -> None:
        if not self._resize_stages():
            self._focus_page_error("type")
            return
        if self.current == 0:
            error = self._validate_stage("type")
            if error:
                self._focus_page_error("type")
                return
        # 阶段页允许先填已确定的内容；进入第四页完整校验，导出前再次校验。
        self._sync_all()
        self._show_stage(min(self.current + 1, len(self.stages) - 1))

    def _prev(self) -> None:
        if not self._resize_stages():
            self._focus_page_error("type")
            return
        if self.current > 0:
            self._sync_all()
            self._show_stage(self.current - 1)

    def _reset_defaults(self) -> None:
        if not messagebox.askyesno("清空设置", "将清除当前赛事名称、名单和全部阶段设置，恢复空白状态。是否继续？", parent=self.root):
            return
        self.event_name.set("")
        self.participant_count.set("")
        self.referee_names.set("")
        self.roster_data = None
        self.roster_preview.set(roster.preview(None))
        self._removed_stages = []
        self._stage_undo_count = None
        self.stage_notice.set("")
        self.selected_stage = 0
        self.scroll_positions.clear()
        self.section_states.clear()
        self.on_template_change()
        defaults = _default_option_values()
        for code in GLOBAL_CODES:
            self._set_option(code, defaults[code])
        self.stage_count.set("")
        self.stage_configs = [_blank_stage_config(defaults)]
        self._rebuild_stage_vars()
        self.stages = stages_for(self)
        self.completed.clear()
        self._visited_steps.clear()
        self._summary_reviewed = None
        self._validation_checked = False
        self._validation_scope = None
        self._show_stage(0, remember=False)
        self.status.set("所有设置已清空，请逐项选择。")

    def on_template_change(self, *_args) -> None:
        """模板只作为规则集基底；基础数值已按阶段独立，不再回填全局控件。"""
        return

    # ---------- 保存 ----------
    def _refresh_status(self) -> None:
        self.status.set("草稿保存在本机；「校验并导出」生成交给比赛管理程序的文件。")

    def _save(self, notify_error=True) -> bool:
        if self.stage_count.get().strip() and not self._resize_stages():
            self._focus_page_error("type")
            return False
        payload = {"format": "赛事配置草稿", "version": 1,
                   "event_name": self.event_name.get(), "participant_count": self.participant_count.get(), "tpl_key": self.tpl_key.get(),
                   "ui_options": self._collect_options(), "referee_names": self.referee_names.get(), "participants": roster.for_export(self.roster_data)}
        try:
            drafts.write_draft(draft_path(), payload)
        except (OSError, ValueError) as exc:
            self._last_save_error = str(exc)
            self.status.set("草稿保存失败，请重试保存：" + str(exc))
            if notify_error:
                messagebox.showerror("草稿保存失败", str(exc), parent=self.root)
            return False
        self._saved_state = self._state_token()
        self._saved_at = datetime.now().strftime("%H:%M:%S")
        self._last_save_error = ""
        self._update_save_state()
        self.status.set("草稿已保存：%s；完成后请校验并导出。" % draft_path())
        return True

    def _export_file(self) -> None:
        from tkinter import filedialog
        self._resize_stages()
        self._sync_all()
        self._validation_checked = True
        self._validation_scope = None
        errors = contract.validate(self, details=True)
        if errors:
            self._show_stage(self.stages.index("confirm"))
            return
        self._update_progress()
        try:
            payload = build_export_payload(self)
        except ValueError as exc:
            self.status.set("校验未通过：%s" % exc)
            return
        name = self.event_name.get().strip()
        safe = "".join(ch for ch in name if ch not in '\\/:*?"<>|').strip() or "赛事"
        path = filedialog.asksaveasfilename(title="导出赛事配置", defaultextension=".json",
            filetypes=[("JSON 配置文件", "*.json")], initialfile=f"赛事配置_{safe}.json", parent=self.root)
        if not path:
            return
        if Path(path).suffix.lower() == ".eventdraft" or Path(path).resolve() in (draft_path().resolve(), file_store.CONFIG_PATH.with_name("event.draft.json").resolve()):
            messagebox.showwarning("请选择其他文件名", "草稿使用 .eventdraft 专用格式，请为正式配置选择 JSON 文件名。", parent=self.root)
            return
        try:
            contract.write_json(Path(path), payload)
        except (OSError, ValueError) as exc:
            messagebox.showerror("导出失败", str(exc), parent=self.root)
            return
        # 同时保存编辑草稿，重新打开可继续修改；草稿写入失败不影响已导出文件。
        if not self._save(notify_error=False):
            messagebox.showwarning("配置已导出，草稿未保存", f"正式配置已生成：{path}\n\n本机草稿保存失败：{self._last_save_error}\n请保留当前窗口，点击「保存草稿」重试。", parent=self.root)
            return
        messagebox.showinfo("配置已导出", f"已通过完整校验：{path}\n本机草稿已同步保存。\n\n此文件为第 {CONFIG_FILE_VERSION} 版赛事配置，请交给支持该版本的比赛管理程序。", parent=self.root)

    def _import_file(self) -> None:
        from tkinter import filedialog
        path = filedialog.askopenfilename(
            title="导入赛事配置文件",
            filetypes=[("JSON 配置文件", "*.json"), ("所有文件", "*.*")],
         parent=self.root)
        if not path:
            return
        ok, raw = read_import_payload(Path(path))
        if not ok:
            messagebox.showerror("导入失败", str(raw), parent=self.root)
            return

        if not self._confirm_discard():
            return
        _rok, imported_roster = roster.from_import(raw)
        self.roster_data = imported_roster
        self.roster_preview.set(roster.preview(imported_roster, limit=None))
        inferred_count = len(imported_roster.get("units", [])) if imported_roster else ""
        self.participant_count.set(str(inferred_count or raw.get("participant_count") or ""))
        self.referee_names.set(str(raw.get("referee_names") or ""))

        self.event_name.set(str(raw.get("event_name") or ""))
        tpl_key = str(raw.get("tpl_key") or "")
        if tpl_key in TEMPLATES:
            self.tpl_key.set(tpl_key)
        # 基础记分数值按阶段存在 _stages 中；v8 旧格式已在 read_import_payload 里归一化

        saved = raw.get("ui_options") or {}
        defaults = _default_option_values()
        for code in GLOBAL_CODES:
            self._set_option(code, _coerce_legacy_option(
                code, saved.get(code, defaults.get(code, ""))))

        n = stage_count_from_saved(saved.get("_stage_count", "1"))
        self.stage_count.set(str(n))
        saved_stages = saved.get("_stages")
        saved_list = saved_stages if isinstance(saved_stages, list) else []
        self.stage_configs = []
        defaults = _default_option_values()
        sources = [saved_list[idx] if idx < len(saved_list) and isinstance(saved_list[idx], dict) else (saved if idx == 0 else {}) for idx in range(n)]
        sources = D.migrate_final_fields(sources, D.participant_count(self))
        self.migration_notice = raw.get("_migration_notice", "")
        if len(sources) != n:
            self.migration_notice = "旧版隐藏的淘汰决赛已拆分为独立阶段，请核对设置。"
        n = len(sources)
        self.stage_count.set(str(n))
        for idx in range(n):
            src = sources[idx]
            cfg = _blank_stage_config(defaults)
            for code in STAGE_CODES:
                if code in src:
                    cfg[code] = _coerce_legacy_option(code, src.get(code, ""))
            self._migrate_stage(cfg, src)
            cfg["games"] = self._sanitize_games(src.get("games"))
            self.stage_configs.append(cfg)
        self._rebuild_stage_vars()
        self._removed_stages = []
        self._stage_undo_count = None
        self.stage_notice.set("")
        self.selected_stage = 0
        self.scroll_positions.clear()
        self.section_states.clear()

        self.stages = stages_for(self)
        self.completed.clear()
        self._visited_steps.clear()
        self._summary_reviewed = None
        self._validation_checked = False
        self._validation_scope = None
        self._show_stage(0, remember=False)
        messagebox.showinfo(
            "导入成功",
            f"已导入赛事配置：{self.event_name.get() or '（未填名称）'}\n\n"
            "请逐页核对；可保存草稿，完成后点「校验并导出」。" + ("\n\n" + self.migration_notice if self.migration_notice else ""),
         parent=self.root)


def main() -> None:
    root = tk.Tk()
    ConfigApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
