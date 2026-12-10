"""主系统离线网页的权限、计分与独立导出回归；只写临时数据库。"""
import hashlib
import importlib.util
import io
from pathlib import Path
import unittest
import zipfile

import test_event_records as fixtures
from test_event_runtime import ROOT, configuration, stage_options
from event_runtime.errors import EventError


class OfflineRecordTests(unittest.TestCase):
    setUp = fixtures.EventRecordTests.setUp
    view = fixtures.EventRecordTests.view
    publish = fixtures.EventRecordTests.publish
    finish = fixtures.EventRecordTests.finish
    finish_stage = fixtures.EventRecordTests.finish_stage
    finalize = fixtures.EventRecordTests.finalize
    login_admin = fixtures.EventRecordTests.login_admin

    def test_html_routes_are_admin_only_and_ended_only(self):
        url = self.base + '/export/html'
        self.assertEqual(self.client.get(url).status_code, 303)
        with self.assertRaises(EventError):
            self.service.export_records(self.eid, file_format='html')
        self.login_admin()
        self.assertEqual(self.client.get(url).status_code, 409)
        self.finalize()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'text/html')
        self.assertIn('attachment', response.headers['Content-Disposition'])
        self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
        self.assertIn('导出离线网页', self.client.get('/admin/competitions').get_data(as_text=True))

    def test_html_in_zip_and_escaped_names_no_credentials(self):
        self.finalize()
        with self.service.store.connection(write=True) as conn:
            conn.execute('UPDATE er_entries SET name=? WHERE id=(SELECT id FROM er_entries WHERE event_id=? LIMIT 1)',
                         ('<script>bad()</script>', self.eid))
        _, content = self.service.export_records(self.eid, admin=True)
        with zipfile.ZipFile(io.BytesIO(content)) as bundle:
            self.assertEqual(set(bundle.namelist()), {'比赛记录.html', '比赛记录.xlsx', '比赛明细.json'})
            html = bundle.read('比赛记录.html').decode('utf-8')
        for fragment in ('&lt;script&gt;bad()&lt;/script&gt;', '冠军', '独立计分制', '获胜/参与', 'class="champion-inline"'):
            self.assertIn(fragment, html)
        for fragment in ('pin_hash', 'pbkdf2:', '<script>', '/static/', 'href="http', 'src="http', '四组队长'):
            self.assertNotIn(fragment, html)

    def test_bo3_rallies_preserve_undo_without_counting_it(self):
        config = stage_options(configuration(count=2), best_of_sets='三局两胜 BO3')
        self.eid = self.service.import_config(config, True)['event_id']
        self.ref = self.service.login(self.eid, '裁判甲', '1234')
        self.finalize()
        with self.service.store.connection(write=True) as conn:
            sid = conn.execute('SELECT id FROM er_sets ORDER BY rowid LIMIT 1').fetchone()[0]
            conn.execute("INSERT INTO er_points VALUES ('undone-export-test',?,100,'b',1,'test-time')", (sid,))
        _, content = self.service.export_records(self.eid, admin=True, file_format='html')
        html = content.decode('utf-8')
        self.assertIn('三局两胜 BO3', html)
        self.assertEqual(html.count('class="archive-set"'), 2)
        self.assertEqual(html.count('class="rally-cell has-point"'), 22)
        self.assertIn('2 : 0', html)
        self.assertIn('第 2 小局', html)
        self.assertIn('已撤回（不计分）', html)
        self.assertIn('23 条逐分记录（有效 22 条）', html)
        self.assertNotIn('逐分流水与已保存比分不一致', html)

    def test_cancelled_event_has_no_champion(self):
        self.service.command(self.eid, 'cancel_event', {'reason': '测试取消'}, admin=True)
        _, content = self.service.export_records(self.eid, admin=True, file_format='html')
        html = content.decode('utf-8')
        self.assertIn('赛事已取消：测试取消', html)
        self.assertNotIn('class="champion-inline"', html)

    def test_standalone_export_reads_only_and_preserves_source(self):
        self.finalize()
        spec = importlib.util.spec_from_file_location('main_system_export', ROOT / 'backend/export_records.py')
        cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cli)
        source = self.service.store.database_path()
        before = hashlib.sha256(source.read_bytes()).digest()
        output = Path(self.temp.name) / 'archive.html'
        cli.export_records(source, self.eid, output)
        self.assertEqual(before, hashlib.sha256(source.read_bytes()).digest())
        self.assertIn('赛事最终名次', output.read_text(encoding='utf-8'))
        missing = source.parent / 'missing.db'
        with self.assertRaises(Exception):
            cli.export_records(missing, self.eid, output)
        self.assertFalse(missing.exists())


if __name__ == '__main__':
    unittest.main()
