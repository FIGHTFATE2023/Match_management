"""Separate packaged resources from persistent application data."""
import os
from pathlib import Path
import sys

RESOURCE_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
APP_HOME = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent


def data_directory(application):
    explicit = os.environ.get("EVENT_DATA_DIR")
    candidates = [Path(explicit).expanduser()] if explicit else [
        APP_HOME / "data",
        Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local/share"))) / "MatchManagement" / application,
    ]
    error = None
    for folder in candidates:
        try:
            folder.mkdir(parents=True, exist_ok=True)
            probe = folder / (".write-check-" + str(os.getpid()))
            probe.write_text("", encoding="utf-8")
            probe.unlink()
            return folder.resolve()
        except OSError as exc:
            error = exc
    raise OSError(f"Cannot write application data: {error}")


def configure_logging(folder, filename):
    logs = folder / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    stream = (logs / filename).open("a", encoding="utf-8", buffering=1)
    sys.stdout = stream
    sys.stderr = stream
    return stream
