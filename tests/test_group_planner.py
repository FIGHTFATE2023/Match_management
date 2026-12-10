"""发布前分组位置交换，仅使用临时赛事。"""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask, session
from test_event_runtime import ROOT, configuration, planning, stage_options
from event_runtime import EventService
from event_runtime.errors import EventError
from event_runtime.web import create_blueprint


class GroupPlannerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / 'groups.db')
        self.app = Flask(__name__, template_folder=str(ROOT / 'frontend/templates'))
        self.app.secret_key = 'group-planner-test'
        self.app.testing = True
        self.app.register_blueprint(create_blueprint(self.service, lambda: {'id': 'admin'} if session.get('test_admin') else None))
        self.client = self.app.test_client()

    def create(self, count=8, team=False, groups=2, assignment='随机均匀分组'):
        config = stage_options(configuration(count=count, team=team, kinds=(planning.RR,)),
                               grouping_method='指定组数', group_count=groups, group_assignment=assignment)
        self.eid = self.service.import_config(config, True)['event_id']
        stage = self.view()['stages'][0]
        payload = {'stage_id': stage['id']}
        if assignment.startswith('种子'):
            payload['seeds'] = [entry['id'] for entry in self.view()['entries']]
        self.service.command(self.eid, 'prepare_stage', payload, admin=True)
        return self.view()['stages'][0]

    def view(self): return self.service.view(self.eid, admin=True)

    def save(self, groups, **extra):
        view = self.view()
        payload = {'stage_id': view['stages'][0]['id'], 'groups': groups,
                   'keep_groups': 'yes', 'expected_revision': view['revision'], **extra}
        return self.service.command(self.eid, 'prepare_stage', payload, admin=True)

    def test_cross_group_swap_preserves_every_other_position_and_rebuilds_correct_opponents(self):
        stage = self.create(count=10, groups=3)
        groups = copy.deepcopy(stage['groups'])
        a, b = list(groups)[:2]
        groups[a][0], groups[b][-1] = groups[b][-1], groups[a][0]
        with patch.object(planning.SystemRandom, 'shuffle', side_effect=AssertionError('Unexpected reshuffle')):
            self.save(groups)
        saved = self.view()['stages'][0]
        self.assertEqual(saved['groups'], groups)
        self.assertEqual(saved['state'], 'prepared')
        self.assertEqual([len(g) for g in saved['groups'].values()], [len(g) for g in stage['groups'].values()])
        for match in saved['matches']:
            self.assertIn(match['entry_a'], groups[match['bracket']])
            self.assertIn(match['entry_b'], groups[match['bracket']])

    def test_same_group_swap_and_team_mode(self):
        stage = self.create(count=6, groups=2, team=True)
        groups = copy.deepcopy(stage['groups'])
        groups['A'][0], groups['A'][1] = groups['A'][1], groups['A'][0]
        self.save(groups)
        self.assertEqual(self.view()['stages'][0]['groups'], groups)
        self.save(groups)
        self.assertEqual(self.view()['stages'][0]['groups'], groups)

    def test_seeded_layout_changes_preserve_seed_metadata(self):
        stage = self.create(assignment='种子蛇形分组（种子名单运行端录入）')
        groups = copy.deepcopy(stage['groups'])
        groups['A'][0], groups['B'][0] = groups['B'][0], groups['A'][0]
        self.save(groups)
        saved = self.view()['stages'][0]
        self.assertEqual(saved['groups'], groups)
        self.assertEqual(saved['draw']['seeds'], stage['draw']['seeds'])

    def test_invalid_groups_and_stale_page_do_not_overwrite_saved_layout(self):
        stage = self.create()
        duplicate = copy.deepcopy(stage['groups']); duplicate['B'][0] = duplicate['A'][0]
        missing = copy.deepcopy(stage['groups']); missing['A'].pop()
        unknown = copy.deepcopy(stage['groups']); unknown['A'][0] = 'another-event-entry'
        extra = copy.deepcopy(stage['groups']); extra['C'] = []
        for groups in (duplicate, missing, unknown, extra, {'A': 'invalid'}):
            with self.assertRaises(EventError): self.save(groups)
            self.assertEqual(self.view()['stages'][0]['groups'], stage['groups'])
        with self.assertRaises(EventError): self.save(stage['groups'], expected_revision=-1)
        with self.assertRaises(EventError): self.save(stage['groups'], expected_revision=None)
        self.assertEqual(self.view()['stages'][0]['matches'], stage['matches'])

    def test_published_stage_and_front_identity_cannot_swap(self):
        stage = self.create()
        person = self.service.login(self.eid, '裁判甲', '1234')
        payload = {'stage_id': stage['id'], 'groups': stage['groups'], 'keep_groups': 'yes', 'expected_revision': self.view()['revision']}
        with self.assertRaises(EventError): self.service.command(self.eid, 'prepare_stage', payload, person_id=person)
        self.service.command(self.eid, 'publish_stage', {'stage_id': stage['id']}, admin=True)
        with self.assertRaises(EventError): self.save(stage['groups'])

    def test_admin_form_combines_group_cards_and_posts_adjusted_layout(self):
        stage = self.create()
        with self.client.session_transaction() as state: state['test_admin'] = True
        base = '/admin/competitions/' + self.eid
        html = self.client.get(base).get_data(as_text=True)
        self.assertIn('data-group-planner', html)
        self.assertNotIn('class="group-grid"', html)
        self.assertIn('交换位置', html)
        self.assertNotIn('随机抽取的部分会重新抽签', html)
        actions = html.split('class="stage-plan-actions"', 1)[1].split('</div>', 1)[0]
        self.assertIn('保存调整后的编排', actions)
        self.assertIn('发布本阶段赛程', actions)
        self.assertIn('form="publish-stage-' + stage['id'] + '"', actions)
        self.assertIn('id="publish-stage-' + stage['id'] + '" hidden method="post"', html)
        with self.client.session_transaction() as state: csrf = state['event_admin_csrf']
        groups = copy.deepcopy(stage['groups'])
        groups['A'][0], groups['B'][0] = groups['B'][0], groups['A'][0]
        response = self.client.post(base + '/commands/prepare_stage', data={
            'stage_id': stage['id'], 'groups': json.dumps(groups), 'keep_groups': 'yes',
            'expected_revision': self.view()['revision'], 'csrf': csrf, 'request_id': 'swap-layout'})
        self.assertEqual(response.status_code, 303)
        self.assertEqual(self.view()['stages'][0]['groups'], groups)
