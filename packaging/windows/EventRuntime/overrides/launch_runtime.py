"""Packaged service controller and private child-process entry point."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser

from app_paths import RESOURCE_ROOT, data_directory, configure_logging

sys.path.insert(0, str(RESOURCE_ROOT / "backend"))
import tunnel


def process_command(*arguments):
    if getattr(sys, "frozen", False):
        return [sys.executable, *arguments]
    return [sys.executable, str(Path(__file__).resolve()), *arguments]


def serve(args, folder):
    """Serve with Waitress; stop on a private marker or controller exit."""
    os.environ["EVENT_DATA_DIR"] = str(folder)
    configure_logging(folder, "backend.log")
    from waitress import create_server
    from app import app
    server = create_server(app, host=args.host, port=args.port, threads=8,
                           expose_tracebacks=False, ident="EventRuntime")
    worker = threading.Thread(target=server.run, name="waitress", daemon=True)
    parent = None
    if args.parent_pid and os.name == "nt":
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        parent = kernel.OpenProcess(0x100000, False, args.parent_pid)
        if not parent:
            server.close()
            server.task_dispatcher.shutdown()
            return 1
    worker.start()
    try:
        while worker.is_alive():
            if args.stop_file and args.stop_file.exists():
                break
            if parent and ctypes.windll.kernel32.WaitForSingleObject(ctypes.c_void_p(parent), 0) != 258:
                break
            time.sleep(0.25)
    finally:
        server.close()
        server.task_dispatcher.shutdown(cancel_pending=True, timeout=5)
        worker.join(timeout=2)
        if parent:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(parent))
    return 0


class RuntimeSession:
    def __init__(self, port, folder, public, provider="cloudflare", url="", emit=None, host="0.0.0.0"):
        self.port, self.folder, self.public = port, folder, public
        self.provider, self.url, self.host = provider, url, host
        self.emit = emit or (lambda *event: None)
        self.cancel = threading.Event()
        self.server = None
        self.connection = None
        self.local_url = f"http://127.0.0.1:{port}/events/"
        self.public_url = ""
        self.reused = False
        self.stop_file = folder / "control" / (uuid.uuid4().hex + ".stop")
        self.stop_file.parent.mkdir(parents=True, exist_ok=True)

    def start_server(self):
        if tunnel.http_alive(self.port):
            self.reused = True
            return
        if tunnel.port_in_use(self.port):
            raise RuntimeError(f"端口 {self.port} 被其他程序占用，请修改端口后重试。")
        env = dict(os.environ, EVENT_DATA_DIR=str(self.folder), PORT=str(self.port))
        self.server = subprocess.Popen(process_command("--serve", "--port", str(self.port),
            "--host", self.host, "--stop-file", str(self.stop_file), "--parent-pid", str(os.getpid())),
            env=env, cwd=str(self.folder), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if self.cancel.is_set():
                raise InterruptedError()
            if tunnel.http_alive(self.port):
                return
            if self.server.poll() is not None:
                raise RuntimeError("本地服务启动失败，请查看数据目录 logs/backend.log。")
            self.cancel.wait(0.2)
        raise RuntimeError("等待本地服务启动超时，请查看 logs/backend.log。")

    def start_tunnel(self):
        if self.provider == "ngrok":
            binary = self.folder / "tools/ngrok.exe"
            config = self.folder / "ngrok.yml"
            if not binary.is_file() or not config.is_file():
                raise RuntimeError("使用 ngrok 前，请将 ngrok.exe 放入数据目录 tools/，并配置数据目录中的 ngrok.yml。")
            command = [str(binary), "http", f"http://127.0.0.1:{self.port}", "--config", str(config),
                       "--log=stdout", "--log-format=json", "--inspect=false"]
            if self.url:
                command += ["--url", self.url]
            parser = tunnel.parse_ngrok
        else:
            binary = RESOURCE_ROOT / "vendor/cloudflared.exe"
            if not binary.is_file():
                binary = RESOURCE_ROOT.parent / "vendor/cloudflared.exe"
            if not binary.is_file():
                raise RuntimeError("缺少随发行包提供的 vendor/cloudflared.exe，请完整解压程序。")
            command = [str(binary), "tunnel", "--no-autoupdate", "--loglevel", "info", "--protocol", "http2",
                       "--url", f"http://127.0.0.1:{self.port}"]
            parser = tunnel.parse_cloudflared
        self.connection = tunnel.Tunnel(command, parser, cancel_event=self.cancel)
        self.public_url = self.connection.start(timeout=60)
        (self.folder / "public-url.txt").write_text(self.public_url, encoding="utf-8")
        self.emit("public", self.public_url)

    def run(self):
        try:
            self.emit("state", "正在启动本地服务…")
            self.start_server()
            self.emit("local", self.local_url, self.reused)
            if self.public and not self.cancel.is_set():
                self.emit("state", "本机服务可用，正在连接公网隧道…")
                try:
                    self.start_tunnel()
                except InterruptedError:
                    raise
                except Exception as exc:
                    traceback.print_exc()
                    if self.connection:
                        self.connection.close()
                        self.connection = None
                    self.emit("warning", f"本机服务可用；公网连接失败：{exc}\n可停止后重新启动重试。")
            while not self.cancel.wait(0.5):
                if self.server and self.server.poll() is not None:
                    raise RuntimeError("本地服务已退出，请查看 logs/backend.log。")
                if self.connection and self.connection.proc and self.connection.proc.poll() is not None:
                    self.public_url = ""
                    self.emit("public", "")
                    self.emit("warning", "公网隧道已断开，本机服务仍可使用；停止后重新启动可重连。")
                    self.connection.close()
                    self.connection = None
        except InterruptedError:
            pass
        except Exception as exc:
            traceback.print_exc()
            self.emit("error", str(exc))
        finally:
            self.close()
            self.emit("stopped")

    def close(self):
        if self.connection:
            self.connection.close()
            self.connection = None
        if self.server and self.server.poll() is None:
            self.stop_file.touch()
            try:
                self.server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                tunnel.stop(self.server)
        self.stop_file.unlink(missing_ok=True)
        address_file = self.folder / "public-url.txt"
        if self.public_url and address_file.exists() and address_file.read_text(encoding="utf-8") == self.public_url:
            address_file.unlink(missing_ok=True)


class RuntimeWindow:
    def __init__(self, args, folder):
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk = tk, ttk
        self.args, self.folder = args, folder
        self.root = tk.Tk()
        self.root.title("EventRuntime · 社区版 · 赛事运行中心 2.0.2-community")
        height = min(680, max(580, self.root.winfo_screenheight() - 100))
        self.root.geometry(f"800x{height}")
        self.root.minsize(760, min(620, height))
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=("Microsoft YaHei UI", 10))
        style.configure("TButton", padding=(12, 7))
        style.configure("Primary.TButton", foreground="white", background="#1565c0")
        style.map("Primary.TButton", background=[("active", "#0d47a1"), ("disabled", "#aab9ca")])
        self.events = queue.Queue()
        self.session = None
        self.worker = None
        self.closing = False
        self.failed = False
        self.status = tk.StringVar(value="准备启动")
        self.local = tk.StringVar(value="")
        self.public_url = tk.StringVar(value="")
        self.port = tk.StringVar(value=str(args.port))
        self.public = tk.BooleanVar(value=not args.local_only)
        self.provider = tk.StringVar(value=args.tunnel)
        self.fixed_url = tk.StringVar(value=args.url)
        files = ttk.Frame(self.root, padding=(22, 8, 22, 16))
        files.pack(side="bottom", fill="x")
        body = ttk.Frame(self.root, padding=22)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="赛事运行中心", font=("Microsoft YaHei UI", 20, "bold")).pack(anchor="w")
        ttk.Label(body, text="启动赛事服务、管理公网入口，比赛操作继续在浏览器中完成。", foreground="#526275").pack(anchor="w", pady=(5, 14))
        self.settings = ttk.LabelFrame(body, text="启动设置", padding=12)
        self.settings.pack(fill="x")
        row = ttk.Frame(self.settings)
        row.pack(fill="x")
        ttk.Label(row, text="端口").pack(side="left")
        self.port_entry = ttk.Entry(row, textvariable=self.port, width=9)
        self.port_entry.pack(side="left", padx=(8, 18))
        self.public_check = ttk.Checkbutton(row, text="启用公网访问", variable=self.public)
        self.public_check.pack(side="left")
        self.provider_box = ttk.Combobox(row, textvariable=self.provider, state="readonly", width=13, values=("cloudflare", "ngrok"))
        self.provider_box.pack(side="right")
        self.provider_box.bind("<<ComboboxSelected>>", lambda e: self.toggle_provider())
        url_row = ttk.Frame(self.settings)
        url_row.pack(fill="x", pady=(10, 0))
        ttk.Label(url_row, text="ngrok 固定网址（可选）").pack(side="left")
        self.url_entry = ttk.Entry(url_row, textvariable=self.fixed_url)
        self.url_entry.pack(side="left", fill="x", expand=True, padx=(8, 0))
        self.url_row = url_row
        self.toggle_provider()
        self.status_label = ttk.Label(body, textvariable=self.status, foreground="#1565c0", wraplength=710, justify="left")
        self.status_label.pack(fill="x", pady=15)
        addresses = ttk.LabelFrame(body, text="访问地址", padding=12)
        addresses.pack(fill="x")
        for title, variable in (("本机", self.local), ("公网", self.public_url)):
            line = ttk.Frame(addresses)
            line.pack(fill="x", pady=5)
            ttk.Label(line, text=title, width=5).pack(side="left")
            ttk.Entry(line, textvariable=variable, state="readonly").pack(side="left", fill="x", expand=True)
            ttk.Button(line, text="复制", command=lambda v=variable: self.copy_address(v)).pack(side="right", padx=(8, 0))
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=14)
        self.start_button = ttk.Button(actions, text="启动服务", style="Primary.TButton", command=self.start)
        self.start_button.pack(side="left")
        self.stop_button = ttk.Button(actions, text="停止服务", command=self.stop, state="disabled")
        self.stop_button.pack(side="left", padx=8)
        self.open_button = ttk.Button(actions, text="打开赛事后台", command=self.open_admin, state="disabled")
        self.open_button.pack(side="right")
        ttk.Label(body, text="Cloudflare 临时网址在重新建立隧道后可能变化。公网访问期间请保持电脑开机联网。", foreground="#526275", wraplength=710).pack(anchor="w")
        ttk.Label(body, text="数据目录：" + str(folder), foreground="#526275", wraplength=710).pack(anchor="w", pady=(12, 5))
        ttk.Button(files, text="打开数据目录", command=lambda: os.startfile(str(folder))).pack(side="left")
        ttk.Button(files, text="查看日志", command=lambda: os.startfile(str(folder / "logs"))).pack(side="left", padx=8)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.after(100, self.drain)
        if not args.no_auto_start:
            self.root.after(250, self.start)

    def toggle_provider(self):
        if self.provider.get() == "ngrok":
            self.url_row.pack(fill="x", pady=(10, 0))
        else:
            self.url_row.pack_forget()

    def set_controls(self, busy):
        self.start_button.configure(state="disabled" if busy else "normal")
        self.stop_button.configure(state="normal" if busy else "disabled")
        for control in (self.port_entry, self.public_check, self.url_entry):
            control.configure(state="disabled" if busy else "normal")
        self.provider_box.configure(state="disabled" if busy else "readonly")

    def start(self):
        if self.worker and self.worker.is_alive():
            return
        try:
            port = int(self.port.get())
            if not 1 <= port <= 65535:
                raise ValueError()
        except ValueError:
            self.status.set("请输入 1 至 65535 的端口号。")
            self.port_entry.focus_set()
            return
        self.failed = False
        self.local.set("")
        self.public_url.set("")
        self.status_label.configure(foreground="#1565c0")
        self.set_controls(True)
        self.session = RuntimeSession(port, self.folder, self.public.get(), self.provider.get(), self.fixed_url.get().strip(),
                                      emit=lambda *event: self.events.put(event), host=self.args.host)
        self.worker = threading.Thread(target=self.session.run, name="runtime-controller", daemon=True)
        self.worker.start()

    def stop(self):
        if self.session:
            self.status.set("正在停止连接与本窗口启动的服务…")
            self.stop_button.configure(state="disabled")
            self.session.cancel.set()

    def quit(self):
        if self.worker and self.worker.is_alive():
            self.closing = True
            self.stop()
        else:
            self.root.destroy()

    def copy_address(self, variable):
        value = variable.get()
        if value:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)

    def open_admin(self):
        if self.local.get():
            webbrowser.open(self.local.get().replace("/events/", "/admin/"))

    def drain(self):
        while not self.events.empty():
            event = self.events.get_nowait()
            kind = event[0]
            if kind == "local":
                self.local.set(event[1])
                self.open_button.configure(state="normal")
                self.status.set("已复用现有赛事服务；停止时保留原服务。" if event[2] else "本机赛事服务已就绪。")
            elif kind == "public":
                self.public_url.set(event[1])
                if event[1]:
                    self.status.set("公网隧道已连接；请使用外部网络打开公网地址确认。")
            elif kind in ("state", "warning", "error"):
                self.status.set(event[1])
                self.status_label.configure(foreground="#b3261e" if kind in ("warning", "error") else "#1565c0")
                if kind == "error":
                    self.failed = True
            elif kind == "stopped":
                self.set_controls(False)
                self.open_button.configure(state="disabled")
                self.local.set("")
                self.public_url.set("")
                if not self.failed:
                    self.status.set("服务已停止。已有赛事数据保留，可重新启动。")
                if self.closing:
                    self.root.destroy()
                    return
        self.root.after(100, self.drain)


def main():
    parser = argparse.ArgumentParser(description="EventRuntime 2.0.2-community")
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--local-only", action="store_true")
    parser.add_argument("--tunnel", choices=("cloudflare", "ngrok"), default="cloudflare")
    parser.add_argument("--url", default="")
    parser.add_argument("--no-auto-start", action="store_true")
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--host", default="0.0.0.0", help=argparse.SUPPRESS)
    parser.add_argument("--stop-file", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--parent-pid", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--smoke-test", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Invalid port")
    folder = data_directory("Runtime")
    os.environ["EVENT_DATA_DIR"] = str(folder)
    configure_logging(folder, "controller.log")
    if args.serve:
        return serve(args, folder)
    if args.smoke_test:
        from packaged_smoke import verify_runtime
        return verify_runtime(args, folder)
    window = RuntimeWindow(args, folder)
    window.root.mainloop()
    return 0


if __name__ == "__main__":
    # Ensure smoke-mode imports share the same controller definitions.
    sys.modules.setdefault("launch_runtime", sys.modules[__name__])
    try:
        raise SystemExit(main())
    except Exception:
        traceback.print_exc()
        if "--serve" not in sys.argv and "--smoke-test" not in sys.argv:
            import tkinter.messagebox as messagebox
            messagebox.showerror("EventRuntime 启动失败", "请查看数据目录 logs/ 中的日志。\n\n" + traceback.format_exc())
        raise SystemExit(1)
