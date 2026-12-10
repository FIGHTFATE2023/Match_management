"""主系统只读导出：python backend/export_records.py [--event-id 编号]。"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import sqlite3

from event_runtime import EventService
from event_runtime.errors import EventError
from event_runtime.store import Store

ROOT = Path(__file__).resolve().parent.parent
CHINA = timezone(timedelta(hours=8))


class ReadOnlyStore(Store):
    @contextmanager
    def connection(self, write=False):
        if write:
            raise ValueError('导出程序禁止写数据库')
        conn = sqlite3.connect(self.database_path().resolve().as_uri() + '?mode=ro', uri=True, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA query_only=ON')
        try:
            yield conn
        finally:
            conn.close()


def export_records(source, event_id=None, output=None, title=None, photos_dir=None):
    source = Path(source).resolve()
    service = EventService(source, initialize=False)
    service.store = ReadOnlyStore(source)
    event_id = event_id or service.active_id()
    if not event_id:
        raise ValueError('没有当前赛事，请用 --event-id 指定赛事编号')
    name, content = service.export_records(event_id, admin=True, file_format='html', title=title, photos_dir=photos_dir)
    filename = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name).strip(' .')[:100] or '赛事'
    output = Path(output).resolve() if output else ROOT / '导出记录' / f'{filename}_比赛记录_{datetime.now(CHINA):%Y%m%d_%H%M%S}.html'
    if output.suffix.lower() != '.html' or output == source:
        raise ValueError('输出必须为独立的 .html 网页文件')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(content)
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, default=Path(os.environ.get('EVENT_DATA_DIR', ROOT / '.local')) / 'match.db')
    parser.add_argument('--event-id', help='赛事编号；默认导出当前激活赛事，赛事须已结束或取消')
    parser.add_argument('--output', type=Path, help='输出 HTML 路径')
    parser.add_argument('--title', help='自定义网页标题')
    parser.add_argument('--photos-dir', type=Path, help='合影文件夹，图片嵌入网页')
    args = parser.parse_args()
    try:
        print(f'已导出：{export_records(args.db, args.event_id, args.output, args.title, args.photos_dir)}')
    except (OSError, sqlite3.Error, EventError, ValueError) as exc:
        parser.exit(1, f'导出失败：{exc}\n')


if __name__ == '__main__':
    main()
