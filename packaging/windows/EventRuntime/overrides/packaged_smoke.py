"""Integration verification executed inside the frozen program with isolated data."""
import io
import hashlib
import json
import sqlite3
import sys
import threading
import time
import urllib.request
import zipfile

from app_paths import RESOURCE_ROOT
from launch_runtime import RuntimeSession
import tunnel


def verify_runtime(args, folder):
    events = []
    session = RuntimeSession(args.port, folder, False, host="127.0.0.1", emit=lambda *e: events.append(e))
    worker = threading.Thread(target=session.run, daemon=True)
    worker.start()
    report = {"frozen": bool(getattr(sys, "frozen", False)), "data_directory": str(folder)}
    try:
        deadline = time.monotonic() + 30
        while not tunnel.http_alive(args.port):
            assert worker.is_alive(), events
            assert time.monotonic() < deadline, events
            time.sleep(0.15)
        assert session.server is not None
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        statuses = {}
        for path in ("/events/", "/admin/login", "/static/events/runtime.css", "/static/ui-foundations.css",
                     "/static/community-license.txt", "/community-source"):
            with opener.open(f"http://127.0.0.1:{args.port}" + path, timeout=8) as response:
                assert response.status == 200
                payload = response.read()
                assert payload
                if path == "/static/community-license.txt":
                    assert b"LicenseRef-MMCL-1.0" in payload
                if path == "/community-source":
                    from pathlib import Path
                    assert hashlib.sha256(payload).hexdigest() == sys._community_source_sha256
                    assert payload == (Path(sys.executable).parent / "SourceCode.zip").read_bytes()
                    with zipfile.ZipFile(io.BytesIO(payload)) as bundle:
                        license_name = next(n for n in bundle.namelist() if n.endswith('/source/LICENSE'))
                        assert b"LicenseRef-MMCL-1.0" in bundle.read(license_name)
                statuses[path] = response.status
        report["http_statuses"] = statuses
        from event_runtime import EventService
        service = EventService(folder / "match.db")
        assert service.list_events() == []
        demos = list((RESOURCE_ROOT / "examples/configs").glob("*.json"))
        assert len(demos) == 2
        ids = []
        for demo in demos:
            event = service.import_config(json.loads(demo.read_text(encoding="utf-8")), True)["event_id"]
            ids.append(event)
            service.command(event, "cancel_event", {"reason": "Packaging verification"}, admin=True)
            _, content = service.export_records(event, admin=True, file_format="html")
            assert b"<!DOCTYPE html>" in content or b"<!doctype html>" in content
            assert b"pin_hash" not in content
            _, archive = service.export_records(event, admin=True)
            with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
                assert len(bundle.namelist()) == 3
        report["demo_imports_and_exports"] = len(ids)
        key = (folder / "secret_key.txt").read_bytes()
        reuse = RuntimeSession(args.port, folder, False)
        reuse.start_server()
        assert reuse.reused and reuse.server is None
        reuse.close()
        assert tunnel.http_alive(args.port)
        report["reused_service_preserved"] = True
    finally:
        session.cancel.set()
        worker.join(20)
        assert not worker.is_alive(), "Controller failed to stop"
        assert session.server is None or session.server.poll() is not None, "Child left running"
    assert not tunnel.port_in_use(args.port), "Port was not released"
    restart = RuntimeSession(args.port, folder, False, host="127.0.0.1")
    try:
        restart.start_server()
        assert (folder / "secret_key.txt").read_bytes() == key
        with sqlite3.connect(folder / "match.db") as db:
            assert db.execute("SELECT COUNT(*) FROM er_events").fetchone()[0] == len(ids)
        report["restart_persistence"] = True
    finally:
        restart.close()
    assert not tunnel.port_in_use(args.port)
    report.update(ok=True, child_exit=True, port_released=True)
    args.smoke_test.parent.mkdir(parents=True, exist_ok=True)
    args.smoke_test.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0
