"""Explicit source inventories and deterministic archives, without directory scans."""
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import zipfile

MANIFEST = "source-manifest.json"
PREFIX = "MatchManagement-Community/"
PRIVATE_PARTS = {".git", ".local", ".venv", "venv", "__pycache__", "node_modules", "data", "dist", "build"}


class SourceReleaseError(ValueError):
    """A reviewed source snapshot could not be safely constructed."""


def safe_source_path(root, name):
    if not isinstance(name, str) or not name or "\\" in name or ":" in name:
        raise SourceReleaseError("Invalid source path")
    relative = PurePosixPath(name)
    if relative.is_absolute() or relative.as_posix() != name or ".." in relative.parts:
        raise SourceReleaseError("Source path must be canonical and relative")
    if (set(p.lower() for p in relative.parts) & PRIVATE_PARTS
            or any(p.lower().startswith(".env") or p.endswith((".", " ")) for p in relative.parts)
            or relative.suffix.lower() in {".db", ".sqlite", ".sqlite3", ".eventdraft", ".pyc", ".log"}):
        raise SourceReleaseError("Private runtime file in source inventory")
    path = root.joinpath(*relative.parts)
    for item in [path, *path.parents]:
        if item == root or not item.is_relative_to(root):
            break
        if item.is_symlink() or getattr(item.lstat(), "st_file_attributes", 0) & 0x400:
            raise SourceReleaseError("Linked source paths are not allowed")
    if not path.resolve().is_relative_to(root) or not path.is_file():
        raise SourceReleaseError("Missing source file")
    return path


def read_source_files(root):
    root = Path(root).resolve()
    raw = safe_source_path(root, MANIFEST).read_bytes()
    manifest = json.loads(raw)
    if not isinstance(manifest, dict):
        raise SourceReleaseError("Invalid source inventory")
    names = manifest.get("files")
    if manifest.get("schema") != 1 or not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
        raise SourceReleaseError("Invalid source inventory")
    if len(names) != len(set(names)) or MANIFEST in names or "SOURCE_SNAPSHOT.json" in names:
        raise SourceReleaseError("Duplicate or reserved source path")
    return {MANIFEST: raw, **{name: safe_source_path(root, name).read_bytes() for name in sorted(names)}}


def source_archive(root, files=None):
    files = read_source_files(root) if files is None else files
    manifest = json.loads(files[MANIFEST])
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}
    snapshot = {"schema": 1, "version": manifest["version"], "license": "LicenseRef-MMCL-1.0",
                "base_commit": manifest.get("base_commit"), "source_commit": manifest.get("source_commit"),
                "files": hashes,
                "source_snapshot_sha256": hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()}
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w", zipfile.ZIP_DEFLATED) as archive:
        entries = {**files, "SOURCE_SNAPSHOT.json": (json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n").encode()}
        for name, data in sorted(entries.items()):
            entry = zipfile.ZipInfo(PREFIX + name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, data)
    content.seek(0)
    return content
