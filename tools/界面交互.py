"""配置窗口的定位与输入确认。"""


def fit_window(window, width=1040, height=800):
    """按可用工作区限制窗口大小，为标题栏和任务栏留出空间。"""
    available_width, available_height = window.winfo_screenwidth(), window.winfo_screenheight()
    try:
        import ctypes
        from ctypes import wintypes
        area = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(48, 0, ctypes.byref(area), 0):
            available_width, available_height = area.right - area.left, area.bottom - area.top
    except (AttributeError, OSError):
        pass
    width = min(width, max(640, available_width - 32))
    height = min(height, max(480, available_height - 64))
    window.geometry(f"{width}x{height}")
    window.minsize(min(860, width), min(620, height))


def ask_save_changes(parent):
    """返回 save / discard / None，取消和关闭对话框都保留编辑。"""
    import tkinter as tk
    from tkinter import ttk
    dialog = tk.Toplevel(parent)
    dialog.title("保存修改")
    dialog.resizable(False, False)
    dialog.transient(parent)
    result = None

    def choose(value):
        nonlocal result
        result = value
        dialog.destroy()

    content = ttk.Frame(dialog, padding=20)
    content.pack(fill="both", expand=True)
    ttk.Label(content, text="当前修改尚未保存，要保存草稿后关闭吗？").pack(anchor="w")
    ttk.Label(content, text="草稿可以保留未填写完整的配置。", foreground="#566579").pack(anchor="w", pady=(6, 18))
    actions = ttk.Frame(content)
    actions.pack(fill="x")
    ttk.Button(actions, text="取消", command=lambda: choose(None)).pack(side="right")
    ttk.Button(actions, text="不保存", command=lambda: choose("discard")).pack(side="right", padx=8)
    save = ttk.Button(actions, text="保存草稿并关闭", style="Accent.TButton", command=lambda: choose("save"))
    save.pack(side="right")
    dialog.protocol("WM_DELETE_WINDOW", lambda: choose(None))
    dialog.bind("<Escape>", lambda e: choose(None))
    def confirm(event):
        focused = dialog.focus_get()
        if isinstance(focused, ttk.Button):
            focused.invoke()
        else:
            choose("save")
        return "break"
    dialog.bind("<Return>", confirm)
    center_window(dialog, parent)
    dialog.grab_set()
    save.focus_set()
    parent.wait_window(dialog)
    return result


def center_window(window, parent=None):
    window.update_idletasks()
    width = max(window.winfo_width(), window.winfo_reqwidth())
    height = max(window.winfo_height(), window.winfo_reqheight())
    screen_width, screen_height = window.winfo_screenwidth(), window.winfo_screenheight()
    if parent is not None and parent.winfo_viewable():
        parent = parent.winfo_toplevel()
        x = parent.winfo_rootx() + (parent.winfo_width() - width) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - height) // 2
    else:
        x, y = (screen_width - width) // 2, (screen_height - height) // 2
    x = max(0, min(x, max(0, screen_width - width)))
    y = max(0, min(y, max(0, screen_height - height)))
    window.geometry(f"+{x}+{y}")
