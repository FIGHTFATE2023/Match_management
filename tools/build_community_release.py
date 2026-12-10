"""Prepare an explicit, versioned Windows source snapshot; never scan live data."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from event_core.source_release import MANIFEST, PREFIX, read_source_files, source_archive


def reject_unlisted_files(source, approved):
    for path in source.rglob("*"):
        relative = path.relative_to(source)
        if "__pycache__" in relative.parts:
            continue
        if path.is_symlink() or (path.is_file() and relative.as_posix() not in approved):
            raise ValueError("Unreviewed file in staged source: " + relative.as_posix())


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def prepare(target, cloudflared=None):
    files = read_source_files(ROOT)
    inventory = json.loads(files[MANIFEST])
    support = ROOT / "packaging/windows"
    build_files = ["requirements-build.txt", "build-environment.lock.txt", "Cloudflare-LICENSE.txt",
                   "version_info.txt", "package_release.py", "source_binding.py", "verify_executables.py", "verify_release_archives.py"]
    target.mkdir(parents=True, exist_ok=True)
    for name in build_files:
        (target / name).write_bytes(files["packaging/windows/" + name])
    readme = ("# 2.0.2-community 本地发行版\n\n"
              "Python 3.11（含 Tk）创建 .build-env 并安装 requirements-build.txt。\n"
              "运行 .build-env/Scripts/python.exe -m PyInstaller --noconfirm --distpath EventConfigurator/dist --workpath EventConfigurator/build EventConfigurator/EventConfigurator.spec，\n"
              "源码包重建时先运行 python source_binding.py EventConfigurator 和 python source_binding.py EventRuntime，再编译两个 EXE，最后执行 python package_release.py。\n"
              "源码包在构建前生成，不得构建后直接修改源码。更新应重新执行准备、构建、打包与验证。\n"
              "使用 verify_executables.py 与 verify_release_archives.py 验证。发行 ZIP 在 releases/。\n"
              "source_commit 为 null 表示没有声称归档等同某个 Git 提交；准确来源以源码归档和 SHA-256 为准。\n")
    (target / "README.md").write_text(readme, encoding="utf-8")
    summaries = []
    for name in ("EventConfigurator", "EventRuntime"):
        app = target / name
        source = app / "source"
        source.mkdir(parents=True, exist_ok=True)
        # Inventory entries are the only files that may enter the source snapshot.
        for path, data in files.items():
            dest = source / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        overrides = "packaging/windows/" + name + "/overrides/"
        added = []
        for path, data in files.items():
            if path.startswith(overrides):
                relative = path.removeprefix(overrides)
                dest = source / relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                added.append(relative)
        manifest = dict(inventory, source_commit=None, packaging_adaptations_included=True,
                        files=sorted(set(inventory["files"]) | set(added)))
        write_json(source / MANIFEST, manifest)
        reject_unlisted_files(source, set(manifest["files"]) | {MANIFEST})
        for filename in (name + ".spec", "distribution-readme.md"):
            (app / filename).write_bytes(files["packaging/windows/" + name + "/" + filename])
        if name == "EventRuntime":
            vendor = app / "vendor"
            vendor.mkdir(exist_ok=True)
            client = Path(cloudflared or ROOT / "packaging/2.0.1/EventRuntime/vendor/cloudflared.exe")
            if not client.is_file():
                raise FileNotFoundError("Provide the official cloudflared.exe with --cloudflared before preparing.")
            if hashlib.sha256(client.read_bytes()).hexdigest() != "4d2490e74082c5d48dbfedaf92576fa5bd1702379ab88eb7faa0cfbe8dc891b6":
                raise ValueError("Unexpected cloudflared binary; verify and review the vendor version/hash first")
            shutil.copy2(client, vendor / "cloudflared.exe")
        source_bytes = read_source_files(source)
        content = io.BytesIO()
        with zipfile.ZipFile(source_archive(source, source_bytes)) as original, zipfile.ZipFile(content, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in original.namelist():
                archive.writestr(name + "/source/" + path.removeprefix(PREFIX), original.read(path))
            archive.write(app / (name + ".spec"), name + "/" + name + ".spec")
            for filename in ("requirements-build.txt", "build-environment.lock.txt", "version_info.txt", "source_binding.py"):
                archive.write(target / filename, filename)
            archive.writestr("BUILD.md", readme + ("\nCopy the distributed _internal/vendor/cloudflared.exe to EventRuntime/vendor/cloudflared.exe before rebuilding.\n" if name == "EventRuntime" else ""))
        data = content.getvalue()
        (app / "SourceCode.zip").write_bytes(data)
        snapshot = json.loads(zipfile.ZipFile(io.BytesIO(data)).read(name + "/source/SOURCE_SNAPSHOT.json"))
        metadata = {"version": inventory["version"], "application": name,
                    "base_commit": inventory.get("base_commit"), "source_commit": None,
                    "archive_sha256": hashlib.sha256(data).hexdigest(),
                    "source_snapshot_sha256": snapshot["source_snapshot_sha256"],
                    "source_files": snapshot["files"],
                    "spec_sha256": hashlib.sha256((app / (name + ".spec")).read_bytes()).hexdigest()}
        if name == "EventRuntime":
            metadata["vendor_sha256"] = hashlib.sha256((app / "vendor/cloudflared.exe").read_bytes()).hexdigest()
        write_json(app / "community-source.json", metadata)
        subprocess.run([sys.executable, str(target / "source_binding.py"), str(app)], check=True)
        summaries.append({k: v for k, v in metadata.items() if k != "source_files"})
    write_json(target / "manifest.json", {"version": inventory["version"], "publication_status": "local-unreleased",
                                         "applications": summaries})
    print(json.dumps({"directory": str(target), "applications": summaries}, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--python", type=Path, help="Existing Python 3.11 build environment")
    parser.add_argument("--cloudflared", type=Path, help="Official Cloudflare client; see packaging/windows/README.md")
    args = parser.parse_args()
    target = ROOT / "packaging/2.0.2"
    prepare(target, args.cloudflared)
    if not args.prepare_only:
        python = (args.python or target / ".build-env/Scripts/python.exe").resolve()
        if not python.is_file():
            parser.error("Prepared source. Create the build environment or supply --python.")
        for name in ("EventConfigurator", "EventRuntime"):
            subprocess.run([str(python), "-m", "PyInstaller", "--noconfirm", "--distpath", str(target/name/"dist"),
                            "--workpath", str(target/name/"build"), str(target/name/(name+".spec"))], check=True)
        subprocess.run([str(python), str(target / "package_release.py")], check=True)


if __name__ == "__main__":
    main()
