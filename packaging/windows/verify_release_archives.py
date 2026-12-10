"""Verify ZIP integrity and portability after relocation to a different directory."""
from pathlib import Path
import hashlib
import json
import os
import socket
import subprocess
import tempfile
import zipfile

root = Path(__file__).resolve().parent
manifest = json.loads((root / "releases/release-manifest.json").read_text(encoding="utf-8"))
reports = []
for item in manifest["artifacts"]:
    archive = root / item["zip"]
    assert hashlib.sha256(archive.read_bytes()).hexdigest() == item["zip_sha256"]
    with tempfile.TemporaryDirectory(prefix="Event portable test ") as temporary:
        target = Path(temporary) / "便携程序"
        target.mkdir()
        with zipfile.ZipFile(archive) as bundle:
            assert bundle.testzip() is None
            for name in bundle.namelist():
                destination = (target / name).resolve()
                assert destination.is_relative_to(target.resolve())
                assert not set(Path(name).parts) & {"data", ".local", "verification"}
            bundle.extractall(target)
        name = item["application"]
        exe = target / name / (name + ".exe")
        assert hashlib.sha256(exe.read_bytes()).hexdigest() == item["exe_sha256"]
        env = dict(os.environ, EVENT_DATA_DIR=str(Path(temporary) / "test-data"))
        for key in ("PYTHONPATH", "PYTHONHOME", "TCL_LIBRARY", "TK_LIBRARY"):
            env.pop(key, None)
        report = Path(temporary) / "report.json"
        command = [str(exe), "--smoke-test", str(report)]
        if name == "EventRuntime":
            with socket.socket() as probe:
                probe.bind(("127.0.0.1", 0))
                port = probe.getsockname()[1]
            command += ["--port", str(port)]
        proc = subprocess.run(command, env=env, cwd=temporary, timeout=120)
        assert proc.returncode == 0, (name, proc.returncode)
        result = json.loads(report.read_text(encoding="utf-8"))
        assert result["ok"] and result["frozen"]
        reports.append({"application": name, "zip_integrity": True, "relocated_run": True, "frozen": True})
(root / "verification/portable-zips.json").write_text(json.dumps(reports, indent=2), encoding="utf-8")
print(json.dumps(reports, indent=2))
