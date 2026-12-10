"""导出与删除回归：比赛和删除操作均只发生在临时数据库中。"""
import io
import json
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path

from flask import Flask
from openpyxl import load_workbook
from test_event_runtime import ROOT, configuration, planning
from test_knockout_standings import KnockoutStandingsTests
from event_runtime import EventService, admin_auth
from event_runtime.errors import EventError
from event_runtime.store import audit
from event_runtime.web import create_blueprint


class EventRecordTests(unittest.TestCase):
    view = KnockoutStandingsTests.view
    publish = KnockoutStandingsTests.publish
    finish = KnockoutStandingsTests.finish
    finish_stage = KnockoutStandingsTests.finish_stage

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / 'records.db')
        self.eid = self.service.import_config(configuration(count=2), True)['event_id']
        self.ref = self.service.login(self.eid, '裁判甲', '1234')
        admin_auth.ensure_admin_table(self.service.store)
        self.app = Flask(__name__, template_folder=str(ROOT / 'frontend/templates'))
        self.app.secret_key = 'records-test'
        self.app.testing = True
        self.app.register_blueprint(create_blueprint(self.service, lambda: admin_auth.current_admin(self.service.store)))
        self.client = self.app.test_client()
        self.base = '/admin/competitions/' + self.eid

    def login_admin(self):
        self.client.get('/admin/login')
        with self.client.session_transaction() as state:
            csrf = state['event_admin_csrf']
        self.client.post('/admin/login', data={'csrf': csrf, 'username': 'admin', 'password': 'admin123'})
        with self.client.session_transaction() as state:
            return state['event_admin_csrf']

    def finalize(self):
        self.publish(0)
        self.finish_stage()
        self.service.command(self.eid, 'confirm_end', {}, person_id=self.ref)
        self.assertEqual(self.view()['state'], 'finalized')

    def payload(self):
        view = self.view()
        return {'confirm_name': view['name'], 'expected_revision': view['revision']}

    def test_export_finished_records_including_scores_and_safe_credentials(self):
        self.finalize()
        with self.service.store.connection(write=True) as conn:
            audit(conn, self.eid, 'admin', 'test_archive', {'pin': 'never-export-this', 'data': {'pin_hash': 'secret-hash'}})
            conn.execute('UPDATE er_entries SET name=? WHERE event_id=? AND rowid=(SELECT MIN(rowid) FROM er_entries WHERE event_id=?)', ('=1+1', self.eid, self.eid))
        original = self.view()
        name, content = self.service.export_records(self.eid, admin=True)
        with zipfile.ZipFile(io.BytesIO(content)) as bundle:
            record = json.loads(bundle.read('比赛明细.json'))
            book = load_workbook(io.BytesIO(bundle.read('比赛记录.xlsx')))
        self.assertEqual(record['event']['id'], self.eid)
        self.assertEqual(record['event']['final']['placements'], original['final']['placements'])
        self.assertEqual(len(record['sets']), 1)
        self.assertEqual(len(record['points']), 11)
        self.assertEqual(record['projects'][0]['lineup_a'], original['stages'][0]['matches'][0]['projects'][0]['lineup_a'])
        text = json.dumps(record)
        for secret in ('pin_hash', 'never-export-this', 'secret-hash', 'pbkdf2:', 'scrypt:'):
            self.assertNotIn(secret, text)
        self.assertEqual(book['逐分记录'].max_row, 12)
        self.assertTrue(any(c.value == '=1+1' and c.data_type == 's' for row in book['参赛名单'] for c in row))
        self.assertEqual(original['revision'], self.view()['revision'])
        self.assertIn('阶段积分', book.sheetnames)
        self.assertEqual(book['选手积分']['F1'].value,'获胜/参与')
        self.assertEqual({book['选手积分'].cell(i,6).value for i in (2,3)},{'1/1','0/1'})
        self.assertTrue(record['player_set_stats'])

    def test_admin_routes_state_gates_and_export_headers(self):
        self.assertEqual(self.client.get(self.base + '/export').status_code, 303)
        self.assertEqual(self.client.get(self.base + '/delete').status_code, 303)
        self.login_admin()
        html = self.client.get('/admin/').get_data(as_text=True)
        self.assertNotIn('查看前台', html)
        self.assertNotIn('导出比赛记录', html)
        self.assertIn('删除比赛', html)
        self.assertEqual(self.client.get(self.base + '/export').status_code, 409)
        deletion_page = self.client.get(self.base + '/delete')
        self.assertEqual(deletion_page.status_code, 200)
        self.assertIn('本赛事尚未结束', deletion_page.get_data(as_text=True))
        self.assertNotIn('导出比赛记录', deletion_page.get_data(as_text=True))
        self.finalize()
        for path in ('/admin/', '/admin/competitions'):
            html = self.client.get(path).get_data(as_text=True)
            self.assertIn('导出比赛记录', html)
            self.assertIn('删除比赛', html)
        response = self.client.get(self.base + '/export')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, 'application/zip')
        self.assertIn('attachment', response.headers['Content-Disposition'])
        self.assertEqual(response.headers['Cache-Control'], 'private, no-store')
        self.assertEqual(self.client.get(self.base + '/delete').status_code, 200)
        self.assertEqual(self.view()['state'], 'finalized')  # GET 删除页面不删除数据。

    def test_delete_is_isolated_atomic_and_archived(self):
        other = self.service.import_config(configuration(count=2), True)['event_id']
        self.service.activate(self.eid)
        self.finalize()
        original = self.payload()
        self.service.delete_event(self.eid, original, admin=True)
        self.assertEqual(self.service.active_id(), other)
        self.assertEqual(len(self.service.list_events()), 1)
        with self.service.store.connection() as conn:
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
            for table in ('events', 'stages', 'entries', 'people', 'matches', 'confirmations', 'guesses', 'commands', 'celebration_dismissals'):
                column = 'id' if table == 'events' else 'event_id'
                self.assertEqual(conn.execute('SELECT COUNT(*) FROM er_' + table + ' WHERE ' + column + '=?', (self.eid,)).fetchone()[0], 0)
            archive = conn.execute('SELECT payload_json FROM er_audit WHERE event_id=? AND action=?', (self.eid, 'delete_event_archive')).fetchone()
            self.assertEqual(len(json.loads(archive[0])['data']['points']), 11)
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM er_projects').fetchone()[0], 0)
        with self.assertRaises(EventError):
            self.service.revision(self.eid)
        self.assertEqual(self.service.view(other, admin=True)['state'], 'preparing')

    def test_delete_rejects_unauthorized_wrong_name_and_stale_revision(self):
        with self.assertRaises(EventError): self.service.export_records(self.eid)
        with self.assertRaises(EventError): self.service.delete_event(self.eid, self.payload())
        self.finalize()
        for payload in ({**self.payload(), 'confirm_name': '另一场比赛'}, {**self.payload(), 'expected_revision': -1}, {'confirm_name': self.view()['name']}):
            with self.assertRaises(EventError): self.service.delete_event(self.eid, payload, admin=True)
        self.assertEqual(self.view()['state'], 'finalized')

    def test_unfinished_events_can_be_deleted_in_each_preparation_state(self):
        for state in ('preparing', 'prepared', 'awaiting_confirmation'):
            with self.subTest(state=state):
                kinds = (planning.RR,) if state == 'prepared' else (planning.SE,)
                self.eid = self.service.import_config(configuration(count=2, kinds=kinds), True)['event_id']
                self.ref = self.service.login(self.eid, '裁判甲', '1234')
                if state == 'prepared':
                    self.service.command(self.eid, 'prepare_stage', {'stage_id': self.view()['stages'][0]['id']}, admin=True)
                elif state == 'awaiting_confirmation':
                    self.publish(0)
                    self.finish_stage()
                self.assertEqual(self.view()['state'] if state != 'prepared' else self.view()['stages'][0]['state'], state)
                self.service.delete_event(self.eid, self.payload(), admin=True)
                with self.assertRaises(EventError): self.service.revision(self.eid)

    def test_running_event_with_live_scores_can_be_deleted_and_archived(self):
        self.publish(0)
        match = self.view()['stages'][0]['matches'][0]
        result = self.service.command(self.eid, 'start_project', {'project_id': match['projects'][0]['id'], 'court': '测试场地'}, person_id=self.ref)
        self.service.command(self.eid, 'add_point', {'set_id': result['set_id'], 'side': 'a'}, person_id=self.ref)
        self.assertEqual(self.view()['state'], 'running')
        self.service.delete_event(self.eid, self.payload(), admin=True)
        with self.service.store.connection() as conn:
            self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM er_sets').fetchone()[0], 0)
            archive = conn.execute("SELECT payload_json FROM er_audit WHERE action='delete_event_archive'").fetchone()
            data = json.loads(archive[0])['data']
            self.assertEqual(data['sets'][0]['state'], 'running')
            self.assertEqual(data['sets'][0]['score_a'], 1)
            self.assertEqual(len(data['points']), 1)

    def test_delete_post_requires_csrf_and_name_and_removes_only_on_submit(self):
        self.finalize()
        csrf = self.login_admin()
        self.assertEqual(self.client.post(self.base + '/delete', data=self.payload(), headers={'X-Requested-With': 'XMLHttpRequest'}).status_code, 403)
        response = self.client.post(self.base + '/delete', data={**self.payload(), 'csrf': csrf})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.location, '/admin/competitions')
        self.assertEqual(self.service.list_events(), [])
        self.assertIsNone(self.service.active_id())

    def test_failed_delete_rolls_back_archive_and_all_changes(self):
        self.finalize()
        with self.service.store.connection(write=True) as conn:
            conn.execute("CREATE TRIGGER stop_test_delete BEFORE DELETE ON er_people BEGIN SELECT RAISE(ABORT,'test failure'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.service.delete_event(self.eid, self.payload(), admin=True)
        self.assertEqual(self.view()['state'], 'finalized')
        with self.service.store.connection() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM er_points').fetchone()[0], 11)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM er_audit WHERE action='delete_event_archive'").fetchone()[0], 0)

    def test_cancelled_event_can_export_and_delete_without_final_champion(self):
        self.service.command(self.eid, 'cancel_event', {'reason': '临时取消'}, admin=True)
        name, content = self.service.export_records(self.eid, admin=True)
        self.assertTrue(content.startswith(b'PK'))
        self.service.delete_event(self.eid, self.payload(), admin=True)
        self.assertEqual(self.service.list_events(), [])
