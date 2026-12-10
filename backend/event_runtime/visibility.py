"""公开对阵的发布条件，赛程和竞猜共用。"""
from .store import decode

RESOLVED = frozenset(("finished", "bye", "not_required", "void"))


def arrangements_complete(match):
    if match["state"] in RESOLVED:
        return True
    published = match.get("published", decode(match.get("publications_json"), []))
    return all(entry and entry in published for entry in (match["entry_a"], match["entry_b"]))
