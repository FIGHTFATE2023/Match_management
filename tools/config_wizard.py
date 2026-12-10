"""赛事配置向导：四页导航、阶段分区折叠和条件显隐。

各阶段可以独立编辑；仅隐藏当前赛制不适用的参数。
正式文件完整性由导出入口统一校验，草稿可以不完整。
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk, messagebox

import config_options as O
import roster_bridge as _roster
import config_dependencies as D
import option_descriptions as S
import ui_theme as T
from ui_interactions import center_window


def block_wheel_changes(widget, scroll=None):
    """在控件类绑定之前拦截滚轮，防止下拉框/步进框意外改值。"""
    def wheel(event):
        if scroll is not None:
            scroll(event)
        return "break"
    for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        widget.bind(sequence, wheel)

from event_core.fields import *  # noqa: F401,F403

# ---------- 对局编排编辑框 ----------
class GameEditDialog(tk.Toplevel):
    """添加/修改一条对局：只选对局类型，顺序由列表位置决定。"""

    def __init__(self, parent, initial: dict | None = None, game_types=None):
        super().__init__(parent)
        self.title("编辑对局")
        self.resizable(False, False)
        self.result: dict | None = None
        initial = initial or {}
        tk.Label(self, text="对局类型：").grid(row=0, column=0, sticky="w", padx=10, pady=(12, 6))
        self.type_var = tk.StringVar(
            value=initial.get("type") or "")
        self.game_types = list(O.GAME_TYPES if game_types is None else game_types)
        combo = ttk.Combobox(self, textvariable=self.type_var, values=self.game_types,
                             state="readonly", width=22)
        combo.grid(row=0, column=1, padx=10, pady=(12, 6))
        block_wheel_changes(combo)
        tk.Label(self, text="顺序由列表中的上下位置决定，可用「上移/下移」调整；\n"
                            "不设置场次数量，同一对局需打多场时重复添加即可。",
                 foreground="#777777", justify="left").grid(
            row=1, column=0, columnspan=2, sticky="w", padx=10, pady=(0, 8))
        bf = ttk.Frame(self)
        bf.grid(row=2, column=0, columnspan=2, pady=(4, 12))
        ttk.Button(bf, text="确定", command=self._ok).pack(side="left", padx=8)
        ttk.Button(bf, text="取消", command=self.destroy).pack(side="left", padx=8)
        self.transient(parent)
        self.bind("<Return>", lambda event: self._ok())
        self.bind("<Escape>", lambda event: self.destroy())
        center_window(self, parent)
        self.grab_set()

    def _ok(self):
        if self.type_var.get() not in self.game_types:
            self.title("请选择对局类型后确定")
            return
        self.result = {"type": self.type_var.get()}
        self.destroy()


# ---------- 页面 ----------
class WizardFrame(ttk.Frame):
    """一个可滚动的向导页。"""

    def __init__(self, parent, app, stage_key: str):
        super().__init__(parent)
        self.app = app
        self.stage_key = stage_key
        self.meaning_updates = {}
        self.badges = {}
        self.badge_details = {}
        self.context_labels = {}
        self.number_labels = {}
        self.stage_items = {}
        self.stage_sections = {}
        self.section_buttons = {}
        self.section_links = {}
        self.outcome_labels = {}
        self.scoring_labels = {}
        self.game_lists = {}
        self.deleted_games = {}
        self.stage_blocks = {}
        self.sticky_stage_index = None
        self.validation_targets = {}
        self.summary_stage_boxes = {}
        self.summary_validation_box = None
        self.validation_links = []
        self._validation_signature = None
        if not getattr(app, "_validation_styles_configured", False):
            style = ttk.Style(self)
            style.configure("ValidationError.TLabelframe.Label", foreground=T.ERROR)
            for kind in ("TEntry", "TSpinbox", "TCombobox"):
                style.configure("ValidationError." + kind, foreground=T.ERROR)
                style.map("ValidationError." + kind, foreground=[("readonly", T.ERROR), ("!disabled", T.ERROR)])
            app._validation_styles_configured = True
        self._build()

    def _register_validation_target(self, index, code, widget, reader=None):
        options = widget.keys()
        target = {"widget": widget, "reader": reader,
                  "text": str(widget.cget("text")) if "text" in options else None,
                  "style": widget.cget("style") if "style" in options else None,
                  "foreground": widget.cget("foreground") if "foreground" in options else None}
        key = (index, code)
        self.validation_targets[key] = [t for t in self.validation_targets.get(key, []) if t["widget"].winfo_exists()] + [target]

    def apply_validation(self, errors):
        summary = base_key(self.stage_key) == "confirm"
        relevant = [issue for issue in errors if summary or issue[0] == base_key(self.stage_key)]
        if not summary:
            self.page_error.configure(text=("！%d 项待修正：%s" % (len(relevant), relevant[0][1])) if relevant else "")
            if relevant:
                if hasattr(self, "stage_selector"):
                    self.page_error.pack(anchor="w", before=self.stage_selector.master)
                else:
                    self.page_error.pack(anchor="w")
            else:
                self.page_error.pack_forget()
        failed_fields = {(issue[2], code) for issue in relevant for code in issue.fields}
        for key, targets in self.validation_targets.items():
            if key[0] is not None and key[0] >= len(self.app.stage_configs):
                continue
            failed = key in failed_fields
            for target in targets:
                widget = target["widget"]
                if not widget.winfo_exists():
                    continue
                if target["text"] is not None:
                    text = target["reader"]() if target["reader"] else target["text"]
                    widget.configure(text=("！" if failed else "") + text)
                if widget.winfo_class() == "TLabelframe":
                    widget.configure(style="ValidationError.TLabelframe" if failed else target["style"])
                elif widget.winfo_class() in ("TEntry", "TSpinbox", "TCombobox"):
                    widget.configure(style="ValidationError." + widget.winfo_class() if failed else target["style"])
                elif target["foreground"] is not None:
                    widget.configure(foreground=T.ERROR if failed else target["foreground"])
        failed_stages = {issue[2] for issue in relevant if issue[0] == "stage"}
        for i, box in {**self.stage_blocks, **self.summary_stage_boxes}.items():
            text = str(box.cget("text")).removeprefix("！")
            box.configure(text=("！" if i in failed_stages else "") + text,
                          style="ValidationError.TLabelframe" if i in failed_stages else "TLabelframe")
        failed_sections = {(issue[2], issue[3]) for issue in relevant}
        for key, badge in self.badges.items():
            text = str(badge.cget("text")).removeprefix("！")
            badge.configure(text=("！" if key in failed_sections else "") + text)
        if self.stage_blocks:
            self._update_sticky_header()
        if self.summary_validation_box is not None:
            self._render_validation_result(relevant)

    def _render_validation_result(self, errors):
        signature = tuple((tuple(issue), issue.fields) for issue in errors)
        if signature == self._validation_signature:
            return
        self._validation_signature = signature
        for widget in self.summary_validation_box.winfo_children():
            widget.destroy()
        self.validation_links = []
        self.validation_result_label = ttk.Label(self.summary_validation_box,
            text="！校验未通过：共 %d 项问题，修正后才能导出。" % len(errors) if errors else "✓ 校验通过，可以导出配置文件。",
            foreground=T.ERROR if errors else T.SUCCESS, wraplength=800)
        self.validation_result_label.pack(anchor="w", pady=4)
        for issue in errors:
            row = ttk.Frame(self.summary_validation_box)
            row.pack(fill="x", pady=3)
            link = ttk.Button(row, text="前往修改", command=lambda item=issue: self.app._show_validation_issue(item))
            link.pack(side="right", padx=(8, 0))
            self.validation_links.append(link)
            ttk.Label(row, text="！%s：%s" % (title_of(self.app, issue[0]), issue[1]),
                      foreground=T.ERROR, wraplength=650, justify="left").pack(side="left", fill="x", expand=True)

    def scroll_to_issue(self, issue):
        _, _, index, section = issue
        if index is not None and self.stage_key == "stage":
            self.select_stage(index)
        targets = [target["widget"] for code in issue.fields
                   for target in self.validation_targets.get((index, code), []) if target["widget"].winfo_exists()]
        controls = [w for w in targets if w.winfo_class() in ("TEntry", "TCombobox", "TSpinbox", "Text", "Listbox")]
        widget = (controls or targets)[0] if targets else self.stage_sections.get(index, {}).get(section)
        if widget is None:
            self.canvas.yview_moveto(0)
            return
        self.update_idletasks()
        bounds = self.canvas.bbox(self.canvas_window)
        y = widget.winfo_rooty() - self.inner.winfo_rooty()
        inset = self.sticky_header.winfo_reqheight() + 8 if self.stage_blocks else 8
        self.canvas.yview_moveto(max(0, y - inset) / max(1, bounds[3] - bounds[1]))
        widget.focus_set()

    def _scroll_key(self):
        return (self.stage_key, getattr(self, "displayed_stage", self.app.selected_stage) if self.stage_key == "stage" else None)

    def remember_scroll(self):
        self.app.scroll_positions[self._scroll_key()] = self.canvas.yview()[0]

    def restore_scroll(self):
        if self.winfo_exists():
            self.update_idletasks()
            self.canvas.yview_moveto(self.app.scroll_positions.get(self._scroll_key(), 0))

    def _watch(self, owner, var, callback):
        trace = var.trace_add("write", callback)
        owner.bind("<Destroy>", lambda e: var.trace_remove("write", trace) if e.widget == owner else None, add="+")

    def defer(self, callback):
        task = self.after_idle(callback)
        self.bind("<Destroy>", lambda e: self.after_cancel(task) if e.widget == self else None, add="+")

    def _update_feedback(self, *_):
        import config_contract as contract
        self.app._sync_all()
        self._apply_stage_visibility()
        for i, rows in self.stage_items.items():
            for code in ("placement_source", "placement_format", "placement_seeding", "team_tie_policy", "draw_method", "avoidance_rules.knockout"):
                rows[code].winfo_children()[0].configure(values=item_choices(self.app, i, code))
        errors = contract.validate(self.app, details=True)
        for (i, section), badge in list(self.badges.items()):
            if not badge.winfo_exists():
                continue
            failed = [message for _, message, idx, sec in errors if idx == i and sec == section]
            ready = D.stage_context(self.app, i)["available"] is not None
            if section in ("topology", "outcome") and not ready:
                failed.append("参赛规模待确认")
            badge.config(text="待完善" if failed else "✓ 已完成", foreground=T.WARN if failed else T.SUCCESS)
            self.badge_details[(i, section)].config(text="；".join(failed))
        for i, label in self.context_labels.items():
            if label.winfo_exists():
                label.config(text=D.context_text(self.app, i))
                self.number_labels[i].config(text=D.number_summary(self.app, i))
        for i, label in self.outcome_labels.items():
            label.config(text=D.outcome_text(self.app, i))
        for i, label in self.scoring_labels.items():
            label.config(text=self.app._scoring_preview(i))
        if self.section_links:
            for section, button in self.section_links.items():
                button.configure(state="normal" if section_open(self.app, self.app.selected_stage, section) else "disabled")
        for update in list(self.meaning_updates.values()):
            update()
        self.app._update_progress()

    def _build(self) -> None:
        head = ttk.Frame(self, padding=(18, 12, 18, 10))
        head.pack(fill="x")
        ttk.Label(head, text="步骤 %d / 4 · %s" % (self.app.stages.index(self.stage_key) + 1, title_of(self.app, self.stage_key)),
                  font=T.FONT_TITLE).pack(anchor="w")
        ttk.Label(head, text=subtitle_of(self.stage_key),
                  foreground=T.INK_SUB).pack(anchor="w", pady=(5, 0))
        self.page_error = ttk.Label(head, text="", foreground=T.ERROR, wraplength=800)
        self.page_head = head
        ttk.Separator(self, orient="horizontal").pack(fill="x", padx=18)

        canvas = tk.Canvas(self, highlightthickness=0, background=T.SURFACE)
        scroll = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas, padding=(18, 8))
        window = canvas.create_window((0, 0), window=inner, anchor="nw")
        self.canvas = canvas
        self.inner = inner
        self.canvas_window = window
        self.scrollbar = scroll
        self.sticky_header = ttk.Frame(canvas, padding=(18, 7), relief="solid", borderwidth=1)
        self.sticky_label = ttk.Label(self.sticky_header, foreground=T.ACCENT, font=("Microsoft YaHei UI", 11, "normal"))
        self.sticky_label.pack(anchor="w")
        inner.bind("<Configure>", self._inner_configured)
        canvas.bind("<Configure>", self._canvas_configured)
        canvas.configure(yscrollcommand=self._canvas_scrolled)
        canvas.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        def wheel(event):
            if self.winfo_exists() and str(event.widget).startswith(str(self)):
                self._scroll_page(event)
        binding = self.app.root.bind("<MouseWheel>", wheel, add="+")
        self.bind("<Destroy>", lambda e: self.app.root.unbind("<MouseWheel>", binding)
                  if e.widget == self else None, add="+")

        key = base_key(self.stage_key)
        if key == "type":
            self._build_type()
        elif key == "stage":
            self._build_stage_page()
        elif key == "operations":
            self._build_operations()
        elif key == "confirm":
            self._build_summary()

    def _inner_configured(self, _event=None):
        self.canvas.configure(scrollregion=self.canvas.bbox(self.canvas_window))
        self._update_sticky_header()

    def _canvas_configured(self, event):
        self.canvas.itemconfigure(self.canvas_window, width=event.width)
        self._update_sticky_header()

    def _canvas_scrolled(self, first, last):
        self.scrollbar.set(first, last)
        self._update_sticky_header()

    def _update_sticky_header(self):
        """仅覆盖当前滚过顶部的阶段标题，不改变滚动区域或重建输入控件。"""
        top = self.canvas.canvasy(0)
        blocks = [(i, box, self.stage_holders[i].winfo_y() + box.winfo_y())
                  for i, box in self.stage_blocks.items() if self.stage_holders[i].winfo_manager() == "pack"]
        current = next(((i, box) for i, box, y in reversed(blocks)
                        if y < top < y + box.winfo_height()), None)
        if current is None:
            self.sticky_header.place_forget()
            self.sticky_stage_index = None
            return
        i, box = current
        self.sticky_stage_index = i
        self.sticky_label.configure(text=box.cget("text"),
            foreground=T.ERROR if box.cget("style") == "ValidationError.TLabelframe" else T.ACCENT)
        next_top = next((y for j, _, y in blocks if j > i), None)
        height = self.sticky_header.winfo_reqheight()
        y = min(0, next_top - top - height) if next_top is not None else 0
        self.sticky_header.place(x=0, y=int(y), relwidth=1)
        self.sticky_header.lift()

    def _scroll_page(self, event):
        number = getattr(event, "num", None)
        delta = getattr(event, "delta", 0)
        step = -1 if number == 4 else (1 if number == 5 else (-1 if delta > 0 else (1 if delta < 0 else 0)))
        if step:
            amount = max(1, abs(int(delta / 120))) if delta else 1
            self.canvas.yview_scroll(step * amount, "units")

    # ----- 第①页 赛事类型 -----
    def _build_type(self) -> None:
        box = ttk.LabelFrame(self.inner, text="赛事名称与性质（第 1 步）", padding=10)
        box.pack(fill="x", pady=4)
        row = ttk.Frame(box)
        row.pack(fill="x")
        name_label = ttk.Label(row, text="赛事名称：")
        name_label.grid(row=0, column=0, sticky="w", padx=(0, 6), pady=5)
        name_entry = ttk.Entry(row, textvariable=self.app.event_name, width=40)
        name_entry.grid(row=0, column=1, sticky="w", pady=5)
        self._register_validation_target(None, "event_name", name_label)
        self._register_validation_target(None, "event_name", name_entry)
        self._build_roster(box)
        it = BY_CODE["tournament_mode"]
        self._render_item(box, it, self.app.option_vars,
                          refresh_cb=self._refresh_type_reveal)

        # 只重绘「第 2 步」容器，不动赛事名称与性质窗格
        self.type_reveal = ttk.Frame(self.inner)
        self.type_reveal.pack(fill="x")
        self._build_type_reveal()

    def _build_type_reveal(self) -> None:
        for w in list(self.type_reveal.winfo_children()):
            w.destroy()
        participants = ttk.LabelFrame(self.type_reveal, text="参赛规模与名单", padding=10)
        participants.pack(fill="x", pady=6)
        self._register_validation_target(None, "roster", participants)
        quantity = ttk.Frame(participants)
        quantity.pack(fill="x", pady=6)
        quantity_label = ttk.Label(quantity, text="参赛队伍数量：" if is_group(self.app) else ("参赛选手数量：" if "单人赛" in self.app._event_mode_value() else "参赛数量（待识别类型）："))
        quantity_label.pack(side="left")
        self._register_validation_target(None, "participant_count", quantity_label)
        self.quantity_input = ttk.Entry(quantity, textvariable=self.app.participant_count, width=10,
                                        state="readonly" if self.app.roster_data else "normal")
        self.quantity_input.pack(side="left", padx=6)
        self._register_validation_target(None, "participant_count", self.quantity_input)
        ttk.Label(quantity, text="已从名单自动识别" if self.app.roster_data else "未导入名单时手动填写，导入后自动识别", foreground=T.ACCENT).pack(side="left")
        self._roster_details(participants)

        structure = ttk.LabelFrame(self.type_reveal, text="赛事结构", padding=10)
        structure.pack(fill="x", pady=6)
        self._register_validation_target(None, "stage_count", structure)
        structure_row = ttk.Frame(structure)
        structure_row.pack(fill="x")
        ttk.Label(structure_row, text="阶段数量：").pack(side="left")
        count = ttk.Spinbox(structure_row, textvariable=self.app.stage_count, from_=1, to=16, width=6,
                            command=self.app._on_stage_count_change)
        block_wheel_changes(count, self._scroll_page)
        count.pack(side="left", padx=6)
        self._register_validation_target(None, "stage_count", count)
        count.bind("<FocusOut>", lambda e: self.app._on_stage_count_change())
        count.bind("<Return>", lambda e: self.app._on_stage_count_change())
        ttk.Label(structure_row, text="最后一个阶段负责最终名次；只有一个阶段时直接配置冠亚季军。", foreground="#777777").pack(side="left")
        notice = ttk.Frame(structure)
        notice.pack(fill="x", pady=(5, 0))
        ttk.Label(notice, textvariable=self.app.stage_notice, foreground=T.WARN).pack(side="left")
        undo = ttk.Button(notice, text="撤销减少阶段", command=self.app._undo_stage_reduction)
        def update_undo(*_):
            if self.app.stage_notice.get():
                undo.pack(side="left", padx=8)
            else:
                undo.pack_forget()
        self._watch(notice, self.app.stage_notice, update_undo)
        update_undo()

        referees = ttk.LabelFrame(self.type_reveal, text="裁判设置", padding=10)
        referees.pack(fill="x", pady=6)
        self._render_item(self.type_reveal, BY_CODE["guess_enabled"], self.app.option_vars)
        self._render_item(referees, BY_CODE["referee_source"], self.app.option_vars,
                          refresh_cb=self._refresh_type_reveal)
        if self.app.opt_value("referee_source") == "单独设置裁判":
            referee_box = ttk.LabelFrame(referees, text="独立裁判名单（每行一个姓名）", padding=8)
            referee_box.pack(fill="x", pady=6)
            self._register_validation_target(None, "referee_names", referee_box)
            editor = tk.Text(referee_box, height=5, wrap="word", font=("Microsoft YaHei UI", 10))
            editor.pack(fill="x")
            editor.insert("1.0", self.app.referee_names.get())
            self.referee_editor = editor
            def edited(event=None):
                if editor.edit_modified():
                    self.app.referee_names.set(editor.get("1.0", "end-1c"))
                    editor.edit_modified(False)
            editor.bind("<<Modified>>", edited)
            editor.edit_modified(False)
            ttk.Label(referee_box, text="名单随配置导出，仅此名单中的人员担任裁判。", foreground="#777777").pack(anchor="w")

    def _refresh_type_reveal(self) -> None:
        self.app._sync_all()
        self._build_type_reveal()
        self.app._update_progress()

    def _build_roster(self, parent) -> None:
        ttk.Label(parent, text="参赛名单（可选，外部表格导入）：",
                  font=("Microsoft YaHei UI", 10, "bold")).pack(anchor="w", pady=(8, 2))
        ttk.Label(parent, text="导入后按表格内容自动确定单人赛或团体赛，并识别参赛人数或队伍数。"
                  "无法识别的文件不会覆盖当前设置；名单随草稿或最终配置一起保存。",
                  foreground="#666666", wraplength=830, justify="left").pack(anchor="w")
        btns = ttk.Frame(parent)
        btns.pack(fill="x", pady=4)
        ttk.Button(btns, text="导入参赛名单…", command=self.app._import_roster).pack(
            side="left", padx=(0, 8))
        ttk.Button(btns, text="清除名单", command=self.app._clear_roster).pack(side="left")

    def _roster_details(self, parent):
        panel = ttk.Frame(parent)
        panel.pack(fill="x", pady=(4, 0))
        ttk.Label(panel, text=roster_brief(self.app.roster_data), foreground=T.INK_SUB).pack(anchor="w")
        if not self.app.roster_data:
            return
        detail = ttk.Frame(panel)
        def toggle():
            if detail.winfo_manager():
                detail.pack_forget()
                button.configure(text="查看完整名单 ▾")
            else:
                detail.pack(fill="x", pady=5)
                button.configure(text="收起完整名单 ▴")
        button = ttk.Button(panel, text="查看完整名单 ▾", command=toggle)
        button.pack(anchor="w", pady=(4, 0))
        preview = tk.Text(detail, height=8, wrap="word", font=T.FONT_BODY)
        scrollbar = ttk.Scrollbar(detail, orient="vertical", command=preview.yview)
        preview.configure(yscrollcommand=scrollbar.set)
        preview.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        preview.insert("1.0", self.app.roster_preview.get())
        preview.config(state="disabled")

    # ----- 第②页 赛制阶段 -----
    def _build_stage_page(self) -> None:
        selector = ttk.Frame(self.page_head)
        selector.pack(fill="x", pady=(6, 0))
        ttk.Label(selector, text="编辑赛事阶段：").pack(side="left")
        self.stage_selector = ttk.Combobox(selector, state="readonly", width=42,
            values=["阶段 %d / %d · %s" % (i + 1, len(self.app.stage_configs), "最终名次" if D.is_final(self.app, i) else "晋级") for i in range(len(self.app.stage_configs))])
        self.stage_selector.pack(side="left", padx=6)
        self.stage_selector.bind("<<ComboboxSelected>>", lambda e: self.select_stage(self.stage_selector.current()))
        block_wheel_changes(self.stage_selector, self._scroll_page)
        ttk.Label(selector, text="切换时保留设置和滚动位置", foreground=T.INK_SUB).pack(side="left")
        shortcuts = ttk.Frame(self.page_head)
        shortcuts.pack(fill="x", pady=(6, 0))
        shortcut_titles = {"stage_type": "① 赛制", "topology": "② 分组与签表", "outcome": "③ 晋级与名次",
                           "games": "④ 对局编排", "scoring": "⑤ 计分规则"}
        for section, title in STAGE_SECTIONS:
            button = ttk.Button(shortcuts, text=shortcut_titles[section], command=lambda key=section: self.jump_to_section(key))
            button.pack(side="left", padx=(0, 6))
            self.section_links[section] = button
        # 每个阶段一个独立容器，联动时只重建发生变化的那个（及其后续）容器
        self.stage_holders: dict[int, ttk.Frame] = {}
        for i in range(len(self.app.stage_configs)):
            holder = ttk.Frame(self.inner)
            self.stage_holders[i] = holder
            self._build_stage_block(i, holder)
        self.select_stage(min(self.app.selected_stage, len(self.stage_holders) - 1), remember=False)
        for variables in self.app.stage_vars:
            for _, var in variables.values():
                self._watch(self, var, self._update_feedback)
        self._watch(self, self.app.participant_count, self._update_feedback)
        for code in ("tournament_mode", "guess_enabled", "walkover", "retirement"):
            self._watch(self, self.app.option_vars[code][1], self._update_feedback)
        self._update_feedback()

    def select_stage(self, index, remember=True):
        if index not in self.stage_holders:
            return
        if remember:
            self.remember_scroll()
        for holder in self.stage_holders.values():
            holder.pack_forget()
        self.app.selected_stage = index
        self.displayed_stage = index
        self.stage_selector.current(index)
        self.stage_holders[index].pack(fill="x", pady=2)
        self.restore_scroll()
        for section, button in self.section_links.items():
            button.configure(text=("③ 最终名次" if D.is_final(self.app, index) else "③ 晋级与排名") if section == "outcome" else button.cget("text"),
                             state="normal" if section_open(self.app, index, section) else "disabled")

    def jump_to_section(self, section):
        index = self.app.selected_stage
        if not section_open(self.app, index, section):
            return
        if not self.app.section_states.get((index, section), True):
            self.section_buttons[(index, section)].invoke()
        self.update_idletasks()
        shell = self.stage_sections[index][section]
        bounds = self.canvas.bbox(self.canvas_window)
        y = shell.winfo_rooty() - self.inner.winfo_rooty() - self.sticky_header.winfo_reqheight() - 8
        self.canvas.yview_moveto(max(0, y) / max(1, bounds[3] - bounds[1]))
        self.section_buttons[(index, section)].focus_set()

    @staticmethod
    def _visible(widget, visible, later=()):
        packed = bool(widget.pack_info()) if widget.winfo_manager() == "pack" else False
        if visible and not packed:
            next_widget = next((w for w in later if w.winfo_manager() == "pack"), None)
            options = {"fill": "x", "pady": 3}
            if next_widget is not None:
                options["before"] = next_widget
            widget.pack(**options)
        elif not visible and packed:
            widget.pack_forget()

    def _apply_stage_visibility(self):
        for i, sections in self.stage_sections.items():
            ordered = list(sections.items())
            for position, (section, widget) in enumerate(ordered):
                self._visible(widget, section_open(self.app, i, section),
                              [w for _, w in ordered[position + 1:]])
            rows = list(self.stage_items[i].items())
            for position, (code, widget) in enumerate(rows):
                self._visible(widget, stage_item_visible(self.app, i, code),
                              [w for _, w in rows[position + 1:] if w.master is widget.master])

    def _refresh_stage(self, i: int) -> None:
        """只更新显隐、说明和列表，保留输入控件及其焦点。"""
        if not self.winfo_exists():
            return
        self.app._sync_all()
        for j, listbox in self.game_lists.items():
            games = self.app.stage_configs[j].get("games", [])
            listbox.configure(height=max(1, len(games)))
            selected = listbox.curselection()
            listbox.delete(0, "end")
            for k, game in enumerate(games, 1):
                listbox.insert("end", "%d. %s" % (k, game.get("type", "?")))
            if not games:
                listbox.insert("end", "（尚未添加对局）")
            if selected and games:
                listbox.selection_set(min(selected[0], len(games) - 1))
        self._update_feedback()

    def _build_stage_block(self, i: int, parent) -> None:
        n = len(self.app.stage_configs)
        label = "阶段 %d / %d · %s" % (i + 1, n, "最终名次阶段" if D.is_final(self.app, i) else "晋级阶段")
        box = ttk.LabelFrame(parent, text=label, padding=10)
        box.pack(fill="x", pady=6)
        self.stage_blocks[i] = box
        self.number_labels[i] = ttk.Label(box, foreground=T.ACCENT, font=("Microsoft YaHei UI", 12, "normal"), wraplength=800)
        self.number_labels[i].pack(anchor="w", pady=5)
        self.context_labels[i] = ttk.Label(box, foreground=T.ACCENT, wraplength=800)
        self.context_labels[i].pack(anchor="w", pady=5)
        self.stage_items[i], self.stage_sections[i] = {}, {}
        codes_by_section = {
            "stage_type": ("stage_type",),
            "topology": ("grouping_method", "group_count", "players_per_group", "group_assignment", "draw_size", "draw_method", "grand_final_reset", "avoidance_rules.knockout", "placement_source", "placement_format", "placement_seeding"),
            "outcome": ("round_robin_final", "cross_group_ranking", "ranking_method") + POINT_CODES + ("advancement_count", "knockout_finish", "knockout_qualifiers", "third_place_match"),
            "scoring": ("scoring_scheme", "best_of_sets", "points_per_set", "custom_points", "deuce_and_cap", "deuce_and_cap_n", "team_match_termination", "guess_rule") + BASIC_CODES + ("switch_scope", "team_tie_policy", "team_tiebreak_event"),
        }
        for section, title in STAGE_SECTIONS:
            if section == "outcome":
                title = "③ 最终名次" if D.is_final(self.app, i) else "③ 晋级与排名"
            shell = ttk.Frame(box)
            shell.pack(fill="x", pady=4)
            self.stage_sections[i][section] = shell
            key = (i, section)
            opened = self.app.section_states.get(key, True)
            button = ttk.Button(shell, text=("▼ " if opened else "▶ ") + title,
                                style="Section.TButton")
            button.pack(anchor="w", fill="x")
            self.section_buttons[key] = button
            badge = ttk.Label(shell, text="待完善", style="Badge.TLabel")
            badge.pack(anchor="w", padx=8)
            self.badges[key] = badge
            detail = ttk.Label(shell, foreground=T.WARN, wraplength=760, justify="left")
            detail.pack(anchor="w", padx=8)
            self.badge_details[key] = detail
            body = ttk.Frame(shell, padding=8)
            if opened:
                body.pack(fill="x")
            def toggle(k=key, panel=body, btn=button, text=title):
                show = not self.app.section_states.get(k, True)
                self.app.section_states[k] = show
                btn.config(text=("▼ " if show else "▶ ") + text)
                panel.pack(fill="x") if show else panel.pack_forget()
            button.config(command=toggle)
            if section == "games":
                self._build_games(body, i)
                for code in LINEUP_CODES:
                    self.stage_items[i][code] = self._render_item(body, BY_CODE[code], self.app.stage_vars[i], refresh_cb=lambda idx=i: self._refresh_stage(idx))
            else:
                if section == "outcome":
                    self.outcome_labels[i] = ttk.Label(body, foreground=T.ACCENT, wraplength=760)
                    self.outcome_labels[i].pack(anchor="w", pady=4)
                for code in codes_by_section[section]:
                    self.stage_items[i][code] = self._render_item(body, BY_CODE[code], self.app.stage_vars[i], refresh_cb=lambda idx=i: self._refresh_stage(idx))
                if section == "scoring":
                    self.scoring_labels[i] = ttk.Label(body, foreground=T.ACCENT, wraplength=760)
                    self.scoring_labels[i].pack(anchor="w", pady=5)

    def _build_games(self, parent, i: int) -> None:
        """对局编排：列表 + 添加/修改/删除/上移/下移。"""
        cfg = self.app.stage_configs[i]
        games = cfg.setdefault("games", [])
        caption = ttk.Label(parent, text="本阶段进行的对局（按列表顺序出场；需打多场时重复添加同一类型）：", foreground="#555555")
        caption.pack(anchor="w", pady=(0, 4))
        self._register_validation_target(i, "games", caption)
        listbox = tk.Listbox(parent, height=max(1, len(games)),
                             font=("Microsoft YaHei UI", 10))
        listbox.pack(fill="x", pady=2)
        self.game_lists[i] = listbox
        self._register_validation_target(i, "games", listbox)
        for k, g in enumerate(games, 1):
            listbox.insert("end", "  %d. %s" % (k, g.get("type", "?")))
        if not games:
            listbox.insert("end", "  （尚未添加对局）")

        def _selected():
            sel = listbox.curselection()
            return sel[0] if sel else None

        def _refresh():
            self._refresh_stage(i)

        def _add():
            allowed = O.GAME_TYPES if is_group(self.app) else [value for value in O.GAME_TYPES if "单打" in value]
            dlg = GameEditDialog(parent, game_types=allowed)
            self.wait_window(dlg)
            if dlg.result:
                cfg.setdefault("games", []).append(dict(dlg.result))
                self.app._sync_all()
                _refresh()

        def _edit():
            idx = _selected()
            if idx is None or not games:
                self.app.status.set("请先选中一条要修改的对局。")
                return
            allowed = O.GAME_TYPES if is_group(self.app) else [value for value in O.GAME_TYPES if "单打" in value]
            dlg = GameEditDialog(parent, games[idx], game_types=allowed)
            self.wait_window(dlg)
            if dlg.result:
                games[idx] = dict(dlg.result)
                self.app._sync_all()
                _refresh()

        def _delete():
            idx = _selected()
            if idx is None or not games:
                self.app.status.set("请先选中一条要删除的对局。")
                return
            self.deleted_games.setdefault(i, []).append((idx, games.pop(idx)))
            self.app._sync_all()
            _refresh()
            self.app.status.set("已删除对局，可点击「撤销删除」恢复。")

        def _undo_delete():
            deleted = self.deleted_games.get(i, [])
            if not deleted:
                self.app.status.set("当前没有可撤销的对局删除。")
                return
            idx, game = deleted.pop()
            games.insert(min(idx, len(games)), game)
            _refresh()
            listbox.selection_clear(0, "end")
            listbox.selection_set(min(idx, len(games) - 1))
            self.app.status.set("已恢复删除的对局。")

        def _move(delta: int):
            idx = _selected()
            if idx is None or not games:
                return
            j = idx + delta
            if not 0 <= j < len(games):
                return
            games[idx], games[j] = games[j], games[idx]
            self.app._sync_all()
            _refresh()

        bf = ttk.Frame(parent)
        bf.pack(fill="x", pady=(6, 4))
        # 编辑类操作用主色，排序类用次级色，两组之间用竖线分隔，降低视觉噪音
        edit_group = ttk.Frame(bf)
        edit_group.pack(side="left")
        for text, cmd in (("添加对局", _add), ("修改对局", _edit),
                          ("删除对局", _delete), ("撤销删除", _undo_delete)):
            style = "Accent.TButton" if text == "添加对局" else "TButton"
            ttk.Button(edit_group, text=text, command=cmd, style=style).pack(
                side="left", padx=(0, 6))
        ttk.Separator(bf, orient="vertical").pack(side="left", padx=10, fill="y")
        order_group = ttk.Frame(bf)
        order_group.pack(side="left")
        for text, cmd in (("上移", lambda: _move(-1)), ("下移", lambda: _move(1))):
            ttk.Button(order_group, text=text, command=cmd,
                       style="Quiet.TButton").pack(side="left", padx=(0, 6))

    # ----- 第③页 运行与异常 -----
    def _build_operations(self) -> None:
        end = ttk.LabelFrame(self.inner, text="赛事结束确认", padding=8)
        end.pack(fill="x", pady=6)
        if is_group(self.app):
            self._render_item(end, BY_CODE["match_end_decider"], self.app.option_vars)
        else:
            fixed = ttk.LabelFrame(end, text="整场赛事结束确认方式", padding=8)
            fixed.pack(fill="x", pady=5)
            self._register_validation_target(None, "match_end_decider", fixed)
            ttk.Label(fixed, text="由裁判判定（单人赛固定）", foreground=T.ACCENT).pack(anchor="w")
            ttk.Label(fixed, text="单人赛没有队长角色，整场赛事结束由裁判确认。", foreground="#777777").pack(anchor="w")
        self.confirmation_row = self._render_item(end, BY_CODE["end_confirm_count"], self.app.option_vars)
        self.confirmation_combo = self.confirmation_row.winfo_children()[0]
        self.confirmation_info = ttk.Label(end, foreground=T.ACCENT, wraplength=760)
        self.confirmation_info.pack(anchor="w", pady=4)
        def update_pool(*_):
            total = D.confirmation_pool(self.app)
            values = [str(i) for i in range(1, total)] + ["全体"] if total else ["1"]
            self.confirmation_combo.config(values=values)
            variable = self.app.option_vars["end_confirm_count"][1]
            normalized = D.confirmation_value(self.app, variable.get())
            if normalized != variable.get():
                variable.set(normalized)
            role = "队长" if self.app.opt_value("match_end_decider") == "由队长判定" else "裁判"
            self.confirmation_info.config(text=(f"可确认的{role}共 {total} 人，人数范围 1～{total}；全体指这 {total} 人。" if total else "尚不能确定裁判总数：请导入含全部队员的名单，或单独设置裁判；目前可选 1 人确认。"))
        for code in ("match_end_decider", "referee_source"):
            self._watch(self, self.app.option_vars[code][1], update_pool)
        self._watch(self, self.app.option_vars["end_confirm_count"][1], update_pool)
        self._watch(self, self.app.referee_names, update_pool)
        self._watch(self, self.app.participant_count, update_pool)
        update_pool()
        exceptions = ttk.LabelFrame(self.inner, text="弃权、迟到与退赛处理", padding=8)
        exceptions.pack(fill="x", pady=6)
        self._render_item(exceptions, BY_CODE["walkover"], self.app.option_vars,
                          refresh_cb=self._refresh_ops_reveal)
        self.ops_reveal = ttk.Frame(exceptions)
        self.ops_reveal.pack(fill="x")
        self._build_ops_reveal()

    def _build_ops_reveal(self) -> None:
        for w in list(self.ops_reveal.winfo_children()):
            w.destroy()
        if not item_visible(self.app, "retirement"):
            ttk.Label(self.ops_reveal, text="▲ 选定赛前弃权/迟到判负的处理方式后展开本项。",
                      foreground="#9A9A9A").pack(anchor="w", pady=4)
        for code in ("retirement",) + O.NEW_GLOBAL_CODES:
            if item_visible(self.app, code):
                self._render_item(self.ops_reveal, BY_CODE[code], self.app.option_vars,
                                  refresh_cb=self._refresh_ops_reveal if code == "retirement" else None)

    def _refresh_ops_reveal(self) -> None:
        self.app._sync_all()
        self._build_ops_reveal()
        self.app._update_progress()

    # ----- 第④页 总览 -----
    def _build_summary(self) -> None:
        self.summary_validation_box = ttk.LabelFrame(self.inner, text="配置校验结果", padding=8)
        self.summary_validation_box.pack(fill="x", pady=(0, 10))
        def line(parent, index, code, reader):
            label = ttk.Label(parent, text=reader(), wraplength=820, justify="left")
            label.pack(anchor="w", pady=2)
            self._register_validation_target(index, code, label, reader)
            return label
        def card(title, command, action="修改设置"):
            box = ttk.LabelFrame(self.inner, text=title, padding=10)
            box.pack(fill="x", pady=5)
            ttk.Button(box, text=action, command=command).pack(anchor="e")
            return box
        basic = card("赛事基本信息", lambda: self.app._show_stage(0))
        line(basic, None, "event_name", lambda: "赛事名称：" + (self.app.event_name.get().strip() or "（未填）"))
        line(basic, None, "stage_count", lambda: "阶段数量：%s（实际配置 %d 个阶段）" % (self.app.stage_count.get() or "（未填）", len(self.app.stage_configs)))
        line(basic, None, "participant_count", lambda: "参赛规模：%s %s" % (self.app.participant_count.get() or "待确认", "队" if is_group(self.app) else "人"))
        line(basic, None, "roster", lambda: roster_brief(self.app.roster_data))
        operations = card("运行与异常处理", lambda: self.app._show_stage(2))

        # 基础记分数值已下沉到各阶段，随阶段配置一并汇总（见下方各阶段区块）

        # 全局选项
        for code in GLOBAL_CODES:
            if not item_visible(self.app, code):
                continue
            line(basic if code in ("tournament_mode", "referee_source", "guess_enabled") else operations,
                 None, code, lambda c=code: "%s：%s" % (BY_CODE[c]["name"], self.app.opt_value(c) or "（未选）"))
        if self.app.opt_value("referee_source") == "单独设置裁判":
            line(basic, None, "referee_names", lambda: "独立裁判名单：" + ("、".join(self.app.referee_list()) or "（未填）"))

        # 各阶段
        for i in range(len(self.app.stage_configs)):
            cfg = self.app.stage_configs[i]
            box = ttk.LabelFrame(self.inner, text="阶段 %d / %d · %s" % (i + 1, len(self.app.stage_configs), "最终名次" if D.is_final(self.app, i) else "晋级"),
                                 padding=8)
            box.pack(fill="x", pady=5)
            self.summary_stage_boxes[i] = box
            ttk.Button(box, text="修改本阶段", command=lambda index=i: self.app._edit_stage(index)).pack(anchor="e")
            line(box, i, "stage_type", lambda index=i: "赛制：" + (self.app.stage_configs[index].get("stage_type") or "（未选）"))
            ttk.Label(box, text=D.outcome_text(self.app, i), wraplength=820, foreground=T.ACCENT).pack(anchor="w", pady=3)
            ttk.Label(box, text=self.app._scoring_preview(i), wraplength=820).pack(anchor="w", pady=3)
            def games_text(index=i):
                games = self.app.stage_configs[index].get("games")
                glines = ["%d. %s" % (k, g.get("type", "?") if isinstance(g, dict) else "（无效）")
                          for k, g in enumerate(games, 1)] if isinstance(games, list) else []
                return "对局编排：" + ("；".join(glines) if glines else "（未设置）")
            line(box, i, "games", games_text)
            details = ttk.Frame(box)
            def toggle_rules(panel=details, index=i):
                if panel.winfo_manager():
                    panel.pack_forget()
                    self.summary_rule_buttons[index].configure(text="展开完整规则 ▾")
                else:
                    panel.pack(fill="x", pady=5)
                    self.summary_rule_buttons[index].configure(text="收起完整规则 ▴")
            if not hasattr(self, "summary_rule_buttons"):
                self.summary_rule_buttons = {}
            button = ttk.Button(box, text="展开完整规则 ▾", command=toggle_rules)
            button.pack(anchor="w", pady=4)
            self.summary_rule_buttons[i] = button
            for code in STAGE_CODES:
                if code == "stage_type":
                    continue
                if not stage_item_visible(self.app, i, code):
                    continue
                def value_text(index=i, c=code):
                    val = self.app.stage_configs[index].get(c, "")
                    val = "、".join(val) if isinstance(val, list) else str(val or "（未选）").replace("||", "、")
                    return "%s：%s" % (BY_CODE[c]["name"], val)
                line(details, i, code, value_text)

        if self.app.roster_data:
            roster_box = ttk.LabelFrame(self.inner, text="完整参赛名单（核对信息）", padding=8)
            roster_box.pack(fill="x", pady=8)
            self._roster_details(roster_box)

        ttk.Label(self.inner, text="↑ 校验通过并核对后，点「校验并导出」生成 JSON 文件；存在问题时导出按钮不可用。",
                  foreground=T.SUCCESS, font=("Microsoft YaHei UI", 10, "bold")
                  ).pack(anchor="w", pady=(10, 4))

    # ----- 通用控件渲染 -----
    def _render_item(self, parent, it: dict, vars_map: dict,
                     refresh_cb=None) -> None:
        code = it["code"]
        index = next((i for i, variables in enumerate(self.app.stage_vars) if variables is vars_map), None)
        if code == "players_per_group":
            it = dict(it, name="每组队伍数量" if is_group(self.app) else "每组人数")
        elif code == "advancement_count":
            it = dict(it, name="每组出线队伍数量" if is_group(self.app) else "每组出线人数")
        elif code == "knockout_qualifiers":
            it = dict(it, name="本阶段晋级队伍数量" if is_group(self.app) else "本阶段晋级人数")
        box = ttk.LabelFrame(parent, text=it["name"], padding=6)
        box.pack(fill="x", pady=3)
        self._register_validation_target(index, code, box)

        kind, var = vars_map[code]
        hint = None
        ch = item_choices(self.app, index, code) if it.get("options") else []
        if kind == "combo":
            combo = ttk.Combobox(box, textvariable=var, values=ch, state="readonly", width=56)
            self._register_validation_target(index, code, combo)
            block_wheel_changes(combo, self._scroll_page)
            combo.pack(fill="x")
            if code == "tournament_mode" and self.app.roster_data:
                combo.config(state="disabled")
                ttk.Label(box, text="赛事性质已由名单自动确定；清除名单后可手动选择。", foreground=T.ACCENT).pack(anchor="w", pady=3)
            if refresh_cb:
                def selected(*_):
                    if code == "round_robin_final" and var.get() == "出线后再比赛":
                        self.app.root.after_idle(self.app._add_round_robin_followup)
                    else:
                        self.app.root.after_idle(refresh_cb)
                combo.bind("<<ComboboxSelected>>", selected)
        elif kind == "multi":
            holder = ttk.Frame(box)
            holder.pack(fill="x")
            selected = set(str(var.get()).split("||")) if var.get() else set()
            pairs = []
            for c in ch:
                bv = tk.BooleanVar(value=(c in selected))
                pairs.append((c, bv))
                ttk.Checkbutton(holder, text=c, variable=bv).pack(anchor="w")
            def _sync(p=pairs, v=var):
                v.set("||".join(c for c, bv in p if bv.get()))
            for _c, bv in pairs:
                bv.trace_add("write", lambda *_a, s=_sync: s())
            vars_map[code] = ("multi_vars", pairs)
        elif kind == "multi_vars":
            holder = ttk.Frame(box)
            holder.pack(fill="x")
            for c, bv in var:
                ttk.Checkbutton(holder, text=c, variable=bv).pack(anchor="w")
        elif kind == "entry":
            row = ttk.Frame(box)
            row.pack(fill="x")
            if code in ("draw_size", "knockout_qualifiers"):
                control = ttk.Spinbox(row, textvariable=var, values=tuple(str(1 << power) for power in range(1, 64)),
                                      state="readonly", width=12, font=("Microsoft YaHei UI", 11, "normal"))
                block_wheel_changes(control, self._scroll_page)
            else:
                control = ttk.Entry(row, textvariable=var, width=12, font=("Microsoft YaHei UI", 11, "normal"))
            control.pack(side="left")
            self._register_validation_target(index, code, control)
            hint = ttk.Label(row, foreground="#888888")
            hint.pack(side="left")

        explanation = ttk.Label(box, foreground="#777777", wraplength=760, justify="left")
        explanation.pack(fill="x", anchor="w", pady=(5, 0))
        index = next((i for i, variables in enumerate(self.app.stage_vars) if variables is vars_map), None)
        def update(*_):
            if explanation.winfo_exists():
                explanation.config(text="当前选择说明：" + S.meaning(it, var.get(), self.app, index))
                if hint is not None:
                    valid = D.is_power_of_two(var.get()) if code in ("draw_size", "knockout_qualifiers") else D.number_valid(code, var.get())
                    hint.config(text="" if valid else "  （" + "；".join(ch) + "）")
        self.meaning_updates[str(explanation)] = update
        box.bind("<Destroy>", lambda e: self.meaning_updates.pop(str(explanation), None) if e.widget == box else None, add="+")
        self._watch(box, var, update)
        update()
        return box
