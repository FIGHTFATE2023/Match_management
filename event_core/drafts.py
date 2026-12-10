"""编辑草稿的专用二进制容器；正式交付仍使用校验后的UTF-8 JSON。"""
import json
import zlib
from pathlib import Path

MAGIC = b"EVENT-DRAFT\x00\x01\n"
MAX_DRAFT_BYTES = 16 * 1024 * 1024


def write_draft(path, payload):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if len(data) > MAX_DRAFT_BYTES:
        raise ValueError("草稿内容超过16MB。")
    content = MAGIC + zlib.compress(data)
    if len(content) > MAX_DRAFT_BYTES:
        raise ValueError("草稿文件超过16MB。")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_bytes(content)
    temp.replace(path)


def read_draft(path):
    with Path(path).open("rb") as stream:
        data = stream.read(MAX_DRAFT_BYTES + 1)
    if len(data) > MAX_DRAFT_BYTES or not data.startswith(MAGIC):
        raise ValueError("不是可识别的赛事编辑草稿。")
    try:
        inflater = zlib.decompressobj()
        raw = inflater.decompress(data[len(MAGIC):], MAX_DRAFT_BYTES + 1)
        if len(raw) > MAX_DRAFT_BYTES or not inflater.eof:
            raise ValueError("草稿损坏或内容过大。")
        payload = json.loads(raw.decode("utf-8"))
    except (zlib.error, UnicodeError, ValueError) as exc:
        raise ValueError("草稿不可识别：" + str(exc)) from exc
    if not isinstance(payload, dict) or payload.get("format") != "赛事配置草稿" or payload.get("version") != 1:
        raise ValueError("草稿格式或版本不支持。")
    return payload
