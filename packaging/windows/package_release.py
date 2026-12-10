"""Assemble portable folders and ZIPs without including runtime or test data."""
from pathlib import Path
from datetime import datetime, timezone, timedelta
import hashlib
import importlib.metadata
import json
import shutil
import sys
import zipfile

root = Path(__file__).resolve().parent
sys.path.insert(0, str(root / "EventRuntime/source"))
from event_core.source_release import read_source_files

def verify_inputs(app, name):
    metadata = json.loads((app / "community-source.json").read_text(encoding="utf-8"))
    actual = {path: hashlib.sha256(data).hexdigest() for path, data in read_source_files(app / "source").items()}
    for path in (app / "source").rglob("*"):
        relative = path.relative_to(app / "source")
        if "__pycache__" not in relative.parts and (path.is_symlink() or (path.is_file() and relative.as_posix() not in actual)):
            raise ValueError("Unreviewed staged source file: " + relative.as_posix())
    if actual != metadata["source_files"]:
        raise ValueError("Source changed since preparation: " + name)
    if hashlib.sha256((app / "SourceCode.zip").read_bytes()).hexdigest() != metadata["archive_sha256"]:
        raise ValueError("Source archive changed: " + name)
    if hashlib.sha256((app / (name + ".spec")).read_bytes()).hexdigest() != metadata["spec_sha256"]:
        raise ValueError("Build specification changed: " + name)
    if name == "EventRuntime" and hashlib.sha256((app / "vendor/cloudflared.exe").read_bytes()).hexdigest() != metadata["vendor_sha256"]:
        raise ValueError("Vendor executable changed")
    embedded = app / "dist" / name / "_internal/community-source.json"
    if embedded.read_bytes() != (app / "community-source.json").read_bytes():
        raise ValueError("Executable resources do not match source preparation: " + name)
    with zipfile.ZipFile(app / "SourceCode.zip") as archive:
        for filename in ("requirements-build.txt", "build-environment.lock.txt", "version_info.txt", "source_binding.py"):
            if archive.read(filename) != (root / filename).read_bytes():
                raise ValueError("Build input changed: " + filename)
    return metadata
if "--verify-inputs-only" in sys.argv:
    for name in ("EventConfigurator", "EventRuntime"):
        verify_inputs(root / name, name)
    print("Both source snapshots and build inputs match.")
    sys.exit(0)
releases = root / "releases"
releases.mkdir(exist_ok=True)
artifacts = []
for name in ("EventConfigurator", "EventRuntime"):
    app = root / name
    dist = app / "dist" / name
    metadata = verify_inputs(app, name)
    assert (dist / (name + ".exe")).is_file()
    assert not (dist / "data").exists(), "Never ship user data"
    shutil.copy2(app / "source/LICENSE", dist / "LICENSE")
    shutil.copy2(app / "distribution-readme.md", dist / "README.md")
    licenses = dist / "licenses"
    licenses.mkdir(exist_ok=True)
    shutil.copy2(Path(sys.base_prefix) / "LICENSE_PYTHON.txt", licenses / "Python-LICENSE.txt")
    packages = ["pyinstaller", "openpyxl", "et-xmlfile"]
    if name == "EventRuntime":
        packages += ["flask", "werkzeug", "jinja2", "markupsafe", "click", "itsdangerous", "blinker", "waitress"]
        shutil.copy2(root / "Cloudflare-LICENSE.txt", licenses / "Cloudflare-LICENSE.txt")
    notice = ["# Third-party components", "", "Python " + sys.version.split()[0], ""]
    for package in packages:
        info = importlib.metadata.distribution(package)
        notice.append(f"- {info.metadata['Name']} {info.version}")
        for item in info.files or ():
            if any(token in item.name.lower() for token in ("license", "copying", "notice")) and ".dist-info" in str(item):
                source = info.locate_file(item)
                if source.is_file():
                    shutil.copy2(source, licenses / (package + "-" + item.name))
    if name == "EventRuntime":
        notice += ["- cloudflared 2026.10.1 (Apache-2.0)", "  https://github.com/cloudflare/cloudflared/tree/2026.10.1"]
    notice += ["", "Project community edition: LicenseRef-MMCL-1.0. Noncommercial; see LICENSE and SourceCode.zip.",
               "Previously published AGPL releases keep their original permissions. See LICENSING.md.",
               "PyInstaller bootloader includes its distribution exception; see its bundled license.",
               "Tcl/Tk runtime license files are distributed with the bundled runtime where provided."]
    (dist / "THIRD_PARTY_NOTICES.md").write_text("\n".join(notice) + "\n", encoding="utf-8")
    for document in ("LICENSING.md", "COMMERCIAL_LICENSE.md", "CONTRIBUTING.md"):
        shutil.copy2(app / "source" / document, dist / document)
    shutil.copy2(app / "SourceCode.zip", dist / "SourceCode.zip")
    archive = releases / (name + "-2.0.2-community-win64.zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
        for p in sorted(dist.rglob("*")):
            if p.is_file():
                relative = p.relative_to(dist)
                assert not set(relative.parts) & {"data", ".local", "verification"}, relative
                assert p.suffix not in (".db", ".eventdraft"), p
                bundle.write(p, name + "/" + relative.as_posix())
    artifacts.append({"application": name, "source_archive_sha256": metadata["archive_sha256"], "source_snapshot_sha256": metadata["source_snapshot_sha256"], "exe": str((dist / (name + ".exe")).relative_to(root)),
        "zip": str(archive.relative_to(root)), "zip_bytes": archive.stat().st_size,
        "zip_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "exe_sha256": hashlib.sha256((dist / (name + ".exe")).read_bytes()).hexdigest()})
report = {"version": "2.0.2-community", "edition": "Community", "license": "LicenseRef-MMCL-1.0", "platform": "Windows x64", "created_at": datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds"),
          "base_commit": "76314c404536caf8de61f0e0aea626b20d866210", "source_commit": None, "publication_status": "local-unreleased", "packaging_adaptations_included": True, "artifacts": artifacts}
(releases / "release-manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(report, ensure_ascii=False, indent=2))
