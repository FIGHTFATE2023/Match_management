"""同阶段统一阵容发布：只在临时数据库创建团体赛事。"""
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

from flask import Flask
from test_event_runtime import ROOT, configuration, stage_options, planning
from event_runtime import EventService
from event_runtime.errors import EventError
from event_runtime.web import create_blueprint


class DeterministicShuffle:
    """固定编排抽签为名单原顺序，避免随机打乱造成的偶发断言失败。"""

    def shuffle(self, items):
        pass


class BulkLineupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / 'bulk.db')
        config = stage_options(configuration(count=4, team=True, kinds=(planning.RR, planning.SE)),
                               advancement_count=4, games=[{'type': '男子双打'}, {'type': '混合双打'}, {'type': '女子单打'}],
                               **{'team_player_rules.max_appearances': 0})
        self.eid = self.service.import_config(config, True)['event_id']
        self.stage = self.view()['stages'][0]['id']
        # 「全体同组」循环赛会随机打乱名单；固定顺序后「队2」必然同时出现在 A/B 两侧，
        # 否则有 1/4 概率三场全在 A 侧，使 test_all_matches_both_sides 的两侧断言偶发失败。
        with mock.patch('event_runtime.planning.SystemRandom', DeterministicShuffle):
            self.service.command(self.eid, 'prepare_stage', {'stage_id': self.stage}, admin=True)
            self.service.command(self.eid, 'publish_stage', {'stage_id': self.stage}, admin=True)
        self.entry = next(e for e in self.view()['entries'] if e['name'] == '队2')
        self.captain = self.service.login(self.eid, self.entry['captain'], '1234')
        self.source = self.own()[0]
        self.app = Flask(__name__, template_folder=str(ROOT / 'frontend/templates'))
        self.app.secret_key = 'isolated-bulk-test'
        self.app.testing = True
        self.app.register_blueprint(create_blueprint(self.service, lambda: None))
        self.client = self.app.test_client()
        self.base = '/events/' + self.eid
        self.client.get(self.base + '/login')
        with self.client.session_transaction() as state:
            csrf = state['event_csrf']
        self.client.post(self.base + '/login', data={'csrf': csrf, 'name': self.entry['captain'], 'pin': '1234'})

    def view(self):
        return self.service.view(self.eid, admin=True)

    def own(self):
        return [m for m in self.view()['stages'][0]['matches'] if self.entry['id'] in (m['entry_a'], m['entry_b'])]

    def assignments(self, entry=None, alternate=False):
        members = (entry or self.entry)['members']
        men = [m['name'] for m in members if m['gender'] == '男']
        women = [m['name'] for m in members if m['gender'] == '女']
        return {'1': men, '2': [men[1 if alternate else 0], women[1 if alternate else 0]],
                '3': [women[0 if alternate else 1]]}

    def command(self, assignments=None, **extra):
        payload = {'match_id': self.source['id'], 'entry_id': self.entry['id'], **extra}
        if assignments is not None:
            payload['assignments'] = assignments
        return self.service.command(self.eid, 'publish_lineup_all', payload, person_id=self.captain, request_id='bulk-test')

    def raw(self):
        with self.service.store.connection() as conn:
            return {t: [tuple(r) for r in conn.execute('SELECT * FROM ' + t + ' ORDER BY rowid')]
                    for t in ('er_projects', 'er_matches', 'er_stages', 'er_events', 'er_commands', 'er_audit')}

    def test_all_matches_both_sides_and_idempotent_retry(self):
        before = self.view()
        assignments = self.assignments()
        result = self.command(assignments)
        self.assertEqual(result['published_count'], 3)
        self.assertEqual(result['skipped_count'], 0)
        self.assertEqual(result['revision'], before['revision'] + 1)
        self.assertEqual(self.command(assignments), result)
        sides = set()
        for match in self.own():
            side = 'a' if match['entry_a'] == self.entry['id'] else 'b'
            sides.add(side)
            self.assertIn(self.entry['id'], match['published'])
            self.assertEqual([p['lineup_' + side] for p in match['projects']], list(assignments.values()))
            self.assertTrue(all(not p['lineup_' + ('b' if side == 'a' else 'a')] for p in match['projects']))
        self.assertEqual(sides, {'a', 'b'})
        self.assertEqual(before['stages'][1], self.view()['stages'][1])

    def test_published_template_and_individualized_match_are_retained(self):
        protected = self.own()[1]
        for match, alternate in ((self.source, False), (protected, True)):
            payload = {'match_id': match['id'], 'entry_id': self.entry['id']}
            self.service.command(self.eid, 'save_lineup', {**payload, 'assignments': self.assignments(alternate=alternate)}, person_id=self.captain)
            self.service.command(self.eid, 'publish_lineup', payload, person_id=self.captain)
        before = self.own()[1]
        result = self.command()
        self.assertEqual((result['published_count'], result['skipped_count']), (1, 2))
        after = self.own()[1]
        for key in ('projects', 'published', 'state', 'stats'):
            self.assertEqual(before[key], after[key])

    def test_started_match_is_untouched_even_after_retraction(self):
        protected = self.own()[1]
        entries = {e['id']: e for e in self.view()['entries']}
        for eid in (protected['entry_a'], protected['entry_b']):
            payload = {'match_id': protected['id'], 'entry_id': eid}
            self.service.command(self.eid, 'save_lineup', {**payload, 'assignments': self.assignments(entries[eid])}, admin=True)
            self.service.command(self.eid, 'publish_lineup', payload, admin=True)
        referee = self.service.login(self.eid, '裁判甲', '1234')
        self.service.command(self.eid, 'start_project', {'project_id': protected['projects'][0]['id'], 'court': '测试'}, person_id=referee)
        self.service.command(self.eid, 'unpublish_lineup', {'match_id': protected['id'], 'entry_id': self.entry['id']}, person_id=self.captain)
        before = self.own()[1]
        result = self.command(self.assignments(alternate=True))
        self.assertEqual((result['published_count'], result['skipped_count']), (2, 1))
        self.assertEqual(before, self.own()[1])

    def test_failure_on_later_match_rolls_back_every_write(self):
        target = self.own()[-1]['projects'][0]['id']
        with self.service.store.connection(write=True) as conn:
            conn.execute("UPDATE er_projects SET kind='女子单打' WHERE id=?", (target,))
        before = self.raw()
        with self.assertRaises(EventError):
            self.command(self.assignments())
        self.assertEqual(before, self.raw())

    def test_unauthorized_and_invalid_members_leave_all_matches_unchanged(self):
        referee = self.service.login(self.eid, '裁判甲', '1234')
        outsider = self.service.login(self.eid, '队1甲', '1234')
        before = self.raw()
        for pid in (referee, outsider):
            with self.assertRaises(EventError):
                self.service.command(self.eid, 'publish_lineup_all', {'match_id': self.source['id'], 'entry_id': self.entry['id'],
                                     'assignments': self.assignments()}, person_id=pid)
        bad = self.assignments(); bad['3'] = ['队1丙']
        with self.assertRaises(EventError):
            self.command(bad)
        bad = self.assignments(); bad['3'] = [self.entry['captain']]
        with self.assertRaises(EventError):
            self.command(bad)
        self.assertEqual(before, self.raw())

    def test_form_button_submits_unsaved_choices_and_shows_count(self):
        html = self.client.get(self.base).get_data(as_text=True)
        self.assertEqual(html.count('统一设置本阶段阵容'), 1)
        self.assertIn('统一发布 3 场', html)
        self.assertIn('action="' + self.base + '/commands/publish_lineup_all"', html)
        self.assertLess(html.index('统一设置本阶段阵容'), html.index('id="match-'))
        self.assertIn('仅发布本场', html)
        with self.client.session_transaction() as state:
            csrf = state['event_csrf']
        data = {'csrf': csrf, 'request_id': 'bulk-form', 'stage_id': self.stage, 'entry_id': self.entry['id'],
                **{'lineup_' + k: v for k, v in self.assignments().items()}}
        response = self.client.post(self.base + '/commands/publish_lineup_all', data=data,
                                    headers={'X-Requested-With': 'XMLHttpRequest'})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['published_count'], 3)
        html = self.client.get(self.base).get_data(as_text=True)
        self.assertNotIn('统一设置本阶段阵容', html)
        self.assertNotIn('name="lineup_1"', html)

    def test_stage_form_failure_retains_choices_and_rolls_back(self):
        with self.client.session_transaction() as state:
            csrf = state['event_csrf']
        choices = self.assignments(); choices['3'] = [self.entry['captain']]
        before = self.raw()
        response = self.client.post(self.base + '/commands/publish_lineup_all', data={
            'csrf': csrf, 'request_id': 'bad-stage-form', 'stage_id': self.stage, 'entry_id': self.entry['id'],
            **{'lineup_' + k: v for k, v in choices.items()}})
        self.assertEqual(response.status_code, 409)
        html = response.get_data(as_text=True)
        self.assertIn('本次填写已保留', html)
        self.assertIn('id="bulk-editor-' + self.stage + '" open', html)
        self.assertEqual(before, self.raw())

    def test_stage_editor_rejects_incomplete_assignments(self):
        before = self.raw()
        with self.assertRaises(EventError):
            self.service.command(self.eid, 'publish_lineup_all', {'stage_id': self.stage, 'entry_id': self.entry['id'],
                                 'assignments': {'1': self.assignments()['1']}}, person_id=self.captain)
        self.assertEqual(before, self.raw())

    def test_only_captain_has_stage_editor(self):
        for name in ('队2乙', '裁判甲', '观众甲'):
            pid = self.service.login(self.eid, name, '1234')
            with self.client.session_transaction() as state:
                state['event_identity'] = {'event_id': self.eid, 'person_id': pid,
                                          'stamp': self.service.session_stamp(self.eid, pid)}
            html = self.client.get(self.base).get_data(as_text=True)
            self.assertNotIn('统一设置本阶段阵容', html)

    def test_appearance_limit_failure_keeps_entire_batch_unpublished(self):
        with self.service.store.connection(write=True) as conn:
            rules = json.loads(conn.execute('SELECT rules_json FROM er_stages WHERE id=?', (self.stage,)).fetchone()[0])
            rules['team_player_rules.max_appearances'] = 1
            conn.execute('UPDATE er_stages SET rules_json=? WHERE id=?', (json.dumps(rules), self.stage))
        before = self.raw()
        with self.assertRaises(EventError):
            self.command(self.assignments())
        self.assertEqual(before, self.raw())

    def test_personal_events_reject_batch_command(self):
        eid = self.service.import_config(configuration(count=2), True)['event_id']
        before = self.raw()
        with self.assertRaises(EventError):
            self.service.command(eid, 'publish_lineup_all', {'match_id': self.source['id'], 'entry_id': self.entry['id']}, admin=True)
        self.assertEqual(before, self.raw())


if __name__ == '__main__':
    unittest.main()
