"""Run built EXEs from an unrelated directory with isolated, persistent test data."""
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parent
verification = root / "verification"
verification.mkdir(exist_ok=True)
names = sys.argv[1:] or ["EventConfigurator", "EventRuntime"]
for name in names:
    exe = root / name / "dist" / name / (name + ".exe")
    assert exe.is_file(), exe
    report = verification / (name + ".json")
    report.unlink(missing_ok=True)
    env = dict(os.environ)
    for key in ("PYTHONHOME", "PYTHONPATH", "TCL_LIBRARY", "TK_LIBRARY"):
        env.pop(key, None)
    runs = verification / "runs"
    runs.mkdir(exist_ok=True)
    env["EVENT_DATA_DIR"] = tempfile.mkdtemp(prefix=name + "-", dir=runs)
    command = [str(exe), "--smoke-test", str(report)]
    if name == "EventRuntime":
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        command += ["--port", str(port)]
    with tempfile.TemporaryDirectory(prefix="event-frozen-cwd-") as directory:
        result = subprocess.run(command, cwd=directory, env=env, timeout=120)
    assert result.returncode == 0, (name, result.returncode, env["EVENT_DATA_DIR"])
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["ok"] and data["frozen"], data
    print(name, json.dumps(data, ensure_ascii=False), flush=True)
