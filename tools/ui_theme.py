"""赛事配置器界面主题：统一配色、字体与控件外观。

本模块只负责“外观”，不触碰业务校验、配置读写与控件层级。
语义色（信息/成功/错误）与既有界面契约保持一致，避免影响
依赖这些颜色的回归断言与用户已习惯的视觉含义。
"""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

# 语义色：与既有界面/测试契约一致，勿随意改动。
ACCENT = "#1565C0"        # 主蓝：信息、焦点、链接
ACCENT_DARK = "#0D47A1"   # 深蓝：标题、强调
ACCENT_SOFT = "#E8F1FC"   # 浅蓝底：悬停、当前步骤
SUCCESS = "#2E7D32"       # 成功绿
SUCCESS_SOFT = "#EAF5EA"  # 浅绿底
ERROR = "#B3261E"         # 错误红
ERROR_SOFT = "#FCE8E6"    # 浅红底
WARN = "#A33A2B"          # 待完善（暗红）

# 中性色
INK = "#1F2933"      # 主文字
INK_SUB = "#52606D"  # 次级文字
MUTED = "#777777"    # 辅助文字（沿用既有值）
LINE = "#D9E2EC"     # 边框
BAR = "#F0F0F0"      # 工具条底／待填写态（沿用既有值）
SURFACE = "#FFFFFF"  # 卡片/页面底

FONT_FAMILY = "Microsoft YaHei UI"


def font(size: int = 10, weight: str = "normal"):
    return (FONT_FAMILY, size, weight)


FONT_BODY = font(10)
FONT_SMALL = font(9)
FONT_TITLE = font(16, "bold")
FONT_SUBTITLE = font(10)
FONT_STEP = font(10)
FONT_SECTION = font(10, "bold")
FONT_BADGE = font(9)

_applied: set[int] = set()


def apply_theme(root):
    """在 root 上应用统一主题；同一 root 多次调用幂等。"""
    if id(root) in _applied:
        return
    _applied.add(id(root))
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    style.configure(".", font=FONT_BODY, foreground=INK, background=SURFACE,
                    fieldbackground=SURFACE, bordercolor=LINE,
                    troughcolor=BAR, selectbackground=ACCENT,
                    selectforeground="#FFFFFF", insertcolor=INK)

    style.configure("TFrame", background=SURFACE)
    style.configure("TLabel", background=SURFACE, foreground=INK)
    style.configure("TLabelframe", background=SURFACE, bordercolor=LINE,
                    relief="groove", borderwidth=1)
    style.configure("TLabelframe.Label", background=SURFACE, foreground=ACCENT_DARK,
                    font=FONT_SECTION)

    style.configure("TButton", font=FONT_BODY, padding=(10, 5), background=SURFACE,
                    foreground=INK, borderwidth=1, relief="raised")
    style.map("TButton", background=[("active", ACCENT_SOFT), ("pressed", "#D6E6F7")],
              foreground=[("disabled", MUTED)])

    style.configure("TEntry", padding=(6, 4), fieldbackground=SURFACE,
                    foreground=INK, bordercolor=LINE, relief="solid")
    style.map("TEntry", bordercolor=[("focus", ACCENT)])

    style.configure("TCombobox", padding=(6, 4), fieldbackground=SURFACE,
                    foreground=INK, bordercolor=LINE, arrowcolor=ACCENT,
                    relief="solid")
    style.map("TCombobox", fieldbackground=[("readonly", BAR)],
              bordercolor=[("focus", ACCENT)])

    style.configure("TSpinbox", padding=(6, 4), fieldbackground=SURFACE,
                    foreground=INK, bordercolor=LINE, arrowcolor=ACCENT,
                    relief="solid")
    style.map("TSpinbox", bordercolor=[("focus", ACCENT)])

    style.configure("TCheckbutton", background=SURFACE, foreground=INK,
                    focuscolor=SURFACE)
    style.map("TCheckbutton", background=[("active", SURFACE)])

    style.configure("TScrollbar", background=BAR, troughcolor=SURFACE,
                    bordercolor=LINE, arrowcolor=ACCENT, relief="flat")

    # 命名样式：供页头、工具条、主操作按钮、分区折叠等使用。
    style.configure("Head.TFrame", background=SURFACE)
    style.configure("Toolbar.TFrame", background=BAR)
    style.configure("Title.TLabel", background=SURFACE, foreground=INK, font=FONT_TITLE)
    style.configure("Sub.TLabel", background=SURFACE, foreground=INK_SUB, font=FONT_SUBTITLE)
    style.configure("Hint.TLabel", background=SURFACE, foreground=MUTED, font=FONT_SMALL)
    style.configure("Info.TLabel", background=SURFACE, foreground=ACCENT, font=FONT_BODY)
    style.configure("Step.TButton", font=FONT_STEP, padding=(8, 8))
    style.configure("Badge.TLabel", background=SURFACE, foreground=MUTED, font=FONT_BADGE)

    style.configure("Accent.TButton", font=FONT_BODY, padding=(12, 6),
                    background=ACCENT, foreground="#FFFFFF", borderwidth=0, relief="flat")
    style.map("Accent.TButton",
              background=[("active", ACCENT_DARK), ("disabled", "#9FB4CC")],
              foreground=[("disabled", "#E8EEF5")])

    style.configure("Quiet.TButton", font=FONT_BODY, padding=(10, 5),
                    background=SURFACE, foreground=INK_SUB, borderwidth=1, relief="flat")
    style.map("Quiet.TButton", background=[("active", BAR)],
              foreground=[("disabled", MUTED)])

    style.configure("Section.TButton", font=FONT_SECTION, padding=(6, 4),
                    background=SURFACE, foreground=ACCENT_DARK, borderwidth=0,
                    relief="flat", anchor="w")
    style.map("Section.TButton", background=[("active", ACCENT_SOFT)])

    return style
