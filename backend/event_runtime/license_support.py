"""Serve a reviewed, immutable source snapshot for this process."""
import hashlib
import io
import json
from pathlib import Path
import sys
import zipfile

from flask import abort, send_file

from event_core.source_release import SourceReleaseError, read_source_files, source_archive


def create_source_download(root=None):
    """Capture at registration; never publish new files on an HTTP request."""
    content = None
    source_files = None
    try:
        if getattr(sys, "frozen", False):
            archive = Path(sys.executable).resolve().parent / "SourceCode.zip"
            resources = Path(getattr(sys, "_MEIPASS", archive.parent / "_internal"))
            metadata = json.loads((resources / "community-source.json").read_text(encoding="utf-8"))
            if not isinstance(metadata, dict):
                raise SourceReleaseError("Invalid source metadata")
            content = archive.read_bytes()
            expected = getattr(sys, "_community_source_sha256", None)
            if not expected or hashlib.sha256(content).hexdigest() != expected or expected != metadata["archive_sha256"]:
                raise SourceReleaseError("Source archive hash mismatch")
            with zipfile.ZipFile(io.BytesIO(content)) as bundle:
                if bundle.testzip() is not None:
                    raise SourceReleaseError("Invalid source archive")
        else:
            root = Path(root or Path(__file__).resolve().parents[2]).resolve()
            source_files = read_source_files(root)
            content = source_archive(root, source_files).getvalue()
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        content = None

    def download():
        if content is None:
            abort(503, description="本版本源码包缺失或校验失败，请联系程序提供者补齐匹配的源码包并重启。")
        if source_files is not None:
            try:
                if read_source_files(root) != source_files:
                    raise SourceReleaseError("Source changed after startup")
            except (OSError, ValueError):
                abort(503, description="源码已在服务启动后变更，请重启服务以生成匹配的本版本源码。")
        return send_file(io.BytesIO(content), mimetype="application/zip", as_attachment=True,
                         download_name="MatchManagement-Community-source.zip", max_age=0)

    return download
