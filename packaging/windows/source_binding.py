"""Generate a runtime hook binding this executable to its exact source ZIP."""
import hashlib
from pathlib import Path
import sys


def write_binding(app):
    digest = hashlib.sha256((app / "SourceCode.zip").read_bytes()).hexdigest()
    (app / "community_source_binding.py").write_text(
        "# Generated from SourceCode.zip before PyInstaller runs.\nimport sys\n"
        f"sys._community_source_sha256 = {digest!r}\n", encoding="utf-8")


if __name__ == "__main__":
    write_binding(Path(sys.argv[1]).resolve())
