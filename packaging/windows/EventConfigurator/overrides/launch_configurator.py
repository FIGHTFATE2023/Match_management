"""Frozen desktop entry point. Build from the versioned workspace only."""
import argparse
import json
from pathlib import Path
import sys
import traceback

from app_paths import RESOURCE_ROOT, data_directory, configure_logging


def main():
    parser = argparse.ArgumentParser(description="Event Configurator 2.0.2-community")
    parser.add_argument("--smoke-test", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    folder = data_directory("Configurator")
    configure_logging(folder, "configurator.log")
    sys.path.insert(0, str(RESOURCE_ROOT / "tools"))
    import tkinter as tk
    import configure_event as editor
    if args.smoke_test:
        root = tk.Tk()
        root.withdraw()
        app = editor.ConfigApp(root)
        app.event_name.set("Frozen configurator verification")
        assert app._save()
        root.destroy()
        root = tk.Tk()
        root.withdraw()
        reopened = editor.ConfigApp(root)
        assert reopened.event_name.get() == "Frozen configurator verification"
        examples = list((RESOURCE_ROOT / "examples/configs").glob("*.json"))
        assert len(examples) == 2
        for sample in examples:
            ok, details = editor.read_import_payload(sample)
            assert ok, details
        from unittest import mock
        from tkinter import filedialog
        export = folder / "verification-export.json"
        with mock.patch.object(filedialog, "askopenfilename", return_value=str(examples[0])), \
             mock.patch.object(filedialog, "asksaveasfilename", return_value=str(export)), \
             mock.patch.object(editor.messagebox, "showinfo"):
            reopened._import_file()
            reopened._export_file()
        assert export.is_file()
        assert json.loads(export.read_text(encoding="utf-8"))["version"] == 4
        root.destroy()
        args.smoke_test.parent.mkdir(parents=True, exist_ok=True)
        args.smoke_test.write_text(json.dumps({"ok": True, "frozen": bool(getattr(sys, "frozen", False)),
            "data_directory": str(folder), "resource_directory": str(RESOURCE_ROOT),
            "draft_reopened": True, "json_export": True, "demo_configs": len(examples)}, indent=2), encoding="utf-8")
        return 0
    editor.main()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        if "--smoke-test" not in sys.argv:
            import tkinter.messagebox as messagebox
            messagebox.showerror("EventConfigurator 启动失败", "请查看程序数据目录 logs/configurator.log。\n\n" + traceback.format_exc())
        raise SystemExit(1)
