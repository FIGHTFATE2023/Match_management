"""自动淘汰签位发布与阶段衔接，全部使用临时数据库。"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from flask import Flask, session
import test_event_runtime as runtime
from test_event_runtime import ROOT, configuration, stage_options, planning
from event_runtime import EventService
from event_runtime.errors import EventError
from event_runtime.web import create_blueprint


class AutomaticPublicationTests(unittest.TestCase):
    create = runtime.RuntimeTests.create
    view = runtime.RuntimeTests.view
    admin = runtime.RuntimeTests.admin
    referee = runtime.RuntimeTests.referee
    finish = runtime.RuntimeTests.finish

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'auto.db'
        self.service = EventService(self.path)

    def begin(self, config):
        self.create(config)
        stage = self.view()['stages'][0]
        response = self.admin('prepare_stage', stage_id=stage['id'])
        if not response.get('auto_published'):
            self.admin('publish_stage', stage_id=stage['id'])
        return self.view()['stages'][0]

    def settle(self, matches):
        order = {entry['id']:i for i,entry in enumerate(self.view()['entries'])}
        for match in matches:
            winner = min((match['entry_a'],match['entry_b']), key=order.get)
            self.admin('walkover', match_id=match['id'], winner=winner, reason='测试裁定')

    def management_html(self):
        app = Flask(__name__, template_folder=str(ROOT / 'frontend/templates'))
        app.secret_key = 'automatic-test'
        app.testing = True
        app.register_blueprint(create_blueprint(self.service, lambda: {'username':'admin'} if session.get('test_admin') else None))
        client = app.test_client()
        with client.session_transaction() as state:
            state['test_admin'] = True
        return client.get('/admin/competitions/' + self.event).get_data(as_text=True)

    def test_automatic_first_stage_publishes_once_without_reshuffling(self):
        for kind in (planning.SE, planning.DE):
            with self.subTest(kind=kind):
                self.create(configuration(count=4, kinds=(kind,)))
                stage_id = self.view()['stages'][0]['id']
                response = self.admin('prepare_stage', stage_id=stage_id)
                self.assertTrue(response['auto_published'])
                stage = self.view()['stages'][0]
                self.assertEqual(stage['state'], 'active')
                self.assertTrue(stage['draw']['auto_published'])
                self.assertEqual(len([m for m in stage['matches'] if m['state']=='ready']), 2)
                self.assertNotIn('发布本阶段赛程', self.management_html())
                self.admin('publish_stage', stage_id=stage_id)  # 旧页面重复发布不重新生成签位
                self.admin('advance_stages')
                self.assertEqual(self.view()['stages'][0], stage)
                with self.assertRaises(EventError):
                    self.admin('prepare_stage', stage_id=stage_id)

    def test_manual_and_round_robin_keep_explicit_publication(self):
        for kind in (planning.SE, planning.RR):
            with self.subTest(kind=kind):
                config = configuration(count=4, kinds=(kind,))
                if kind == planning.SE:
                    config = stage_options(config, draw_method='组织者手动安排')
                self.create(config)
                stage = self.view()['stages'][0]
                entries = [e['id'] for e in self.view()['entries']]
                self.admin('prepare_stage', stage_id=stage['id'], slots=entries)
                self.assertEqual(self.view()['stages'][0]['state'], 'prepared')
                self.assertIn('发布本阶段赛程', self.management_html())
                self.admin('publish_stage', stage_id=stage['id'])
                self.assertEqual(self.view()['stages'][0]['state'], 'active')

    def test_qualifiers_trigger_random_and_seeded_draws_for_both_knockouts(self):
        for kind in (planning.SE, planning.DE):
            for method in ('随机抽签', planning.SEED_ADJACENT, planning.SEED_CROSS):
                with self.subTest(kind=kind, method=method):
                    config = stage_options(configuration(count=4, kinds=(planning.RR,kind)), advancement_count=4)
                    config = stage_options(config, index=1, draw_method=method)
                    first = self.begin(config)
                    self.settle(first['matches'][:-1])
                    self.assertEqual(self.view()['stages'][1]['state'], 'pending')
                    self.settle(first['matches'][-1:])
                    first, second = self.view()['stages']
                    self.assertEqual(first['state'], 'finished')
                    self.assertEqual(second['state'], 'active')
                    self.assertCountEqual(second['entries'], first['results']['qualified'])
                    self.assertTrue(second['matches'])
                    public = self.service.view(self.event)['stages'][1]
                    self.assertEqual(len(public['schedule_matches']), len(second['matches']))
                    self.assertFalse(any(p['sets'] for m in second['matches'] for p in m['projects']))
                    if method in planning.SEEDED_METHODS:
                        seeds = planning.seed_order_from_result(second['entries'], first['results'])
                        self.assertEqual(second['draw']['slots'], planning.seeded_positions(seeds, method, 4))

    def test_two_group_cross_pairs_and_bronze_are_published_automatically(self):
        config = stage_options(configuration(count=4, kinds=(planning.RR,planning.SE)),
            grouping_method='指定组数', group_count=2, group_assignment='随机均匀分组')
        config = stage_options(config, index=1, draw_method='两组交叉入签（A1对B2、B1对A2）', third_place_match='增设三、四名决赛')
        first = self.begin(config)
        self.settle(first['matches'])
        first, second = self.view()['stages']
        self.assertEqual(second['state'], 'active')
        origins = first['results']['origins']
        ready = [m for m in second['matches'] if m['state']=='ready']
        self.assertEqual(len(ready), 2)
        for match in ready:
            a, b = origins[match['entry_a']], origins[match['entry_b']]
            self.assertNotEqual(a['group'], b['group'])
            self.assertEqual({a['rank'], b['rank']}, {1,2})
        self.assertTrue(any(m['purpose']=='bronze' for m in second['matches']))

    def test_ties_block_auto_draw_until_resolved(self):
        first = self.begin(configuration(count=3, kinds=(planning.RR,planning.SE)))
        entries = first['entries']
        beats = dict(zip(entries, entries[1:]+entries[:1]))
        for match in first['matches']:
            a, b = match['entry_a'], match['entry_b']
            self.admin('walkover', match_id=match['id'], winner=a if beats[a]==b else b, reason='循环同分测试')
        first, second = self.view()['stages']
        self.assertEqual(first['state'], 'awaiting_draw')
        self.assertEqual(second['state'], 'pending')
        self.admin('resolve_ties', stage_id=first['id'], order=entries)
        self.assertEqual(self.view()['stages'][1]['state'], 'active')

    def test_auto_failure_preserves_final_score_and_rolls_back_partial_draw(self):
        first = self.begin(stage_options(configuration(count=4, kinds=(planning.RR,planning.SE)), advancement_count=4))
        self.settle(first['matches'][:-1])
        from event_runtime.lifecycle import prepare_stage
        def fail_after_insertion(conn, event, actor, payload):
            prepare_stage(conn, event, actor, payload)
            raise EventError('模拟签位约束失败')
        with patch('event_runtime.progress.prepare_stage', side_effect=fail_after_insertion):
            self.finish(first['matches'][-1])
            view = self.view()
            self.assertEqual(view['stages'][0]['state'], 'finished')
            last = view['stages'][0]['matches'][-1]
            self.assertEqual(last['state'], 'finished')
            self.assertEqual(last['projects'][0]['sets'][0]['score_a'], 11)
            second = view['stages'][1]
            self.assertEqual(second['state'], 'pending')
            self.assertEqual(second['matches'], [])
            self.assertIn('模拟签位约束失败', second['draw']['automatic_error'])
            self.assertIn('自动编排未发布', self.management_html())
            self.admin('advance_stages')
            failures = [a for a in self.service.audit_records(self.event) if a['action']=='auto_publish_stage_failed']
            self.assertEqual(len(failures), 1)
        self.admin('advance_stages')
        second = self.view()['stages'][1]
        self.assertEqual(second['state'], 'active')
        self.assertNotIn('automatic_error', second['draw'])

    def test_existing_prepared_draw_is_published_without_rearrangement(self):
        self.create(configuration(count=4, kinds=(planning.RR,planning.SE)))
        first = self.view()['stages'][0]
        # 模拟升级前已完成前阶段、后台已核对保存的自动签位。
        with patch('event_runtime.planning.automatic_knockout', return_value=False):
            self.admin('prepare_stage', stage_id=first['id'])
            self.admin('publish_stage', stage_id=first['id'])
            self.settle(self.view()['stages'][0]['matches'])
            second = self.view()['stages'][1]
            self.admin('prepare_stage', stage_id=second['id'])
        old = self.view()['stages'][1]
        self.assertEqual(old['state'], 'prepared')
        for _ in range(2):
            self.view()
            self.management_html()
        self.assertEqual(self.view()['stages'][1], old)  # GET 不推进或写库
        self.admin('advance_stages')
        current = self.view()['stages'][1]
        self.assertEqual(current['state'], 'active')
        self.assertEqual(current['draw']['slots'], old['draw']['slots'])
        self.assertEqual([m['id'] for m in current['matches']], [m['id'] for m in old['matches']])
        self.admin('advance_stages')
        self.assertEqual(self.view()['stages'][1], current)

    def test_manual_second_stage_waits_and_rollback_stays_pending(self):
        config = stage_options(configuration(count=4, kinds=(planning.RR,planning.SE)), index=1, draw_method='组织者手动安排')
        first = self.begin(config)
        self.settle(first['matches'])
        self.assertEqual(self.view()['stages'][1]['state'], 'pending')
        self.assertEqual(self.view()['stages'][1]['matches'], [])
        self.create(configuration(count=4, kinds=(planning.RR,planning.SE)))
        first = self.view()['stages'][0]
        self.admin('prepare_stage', stage_id=first['id'])
        self.admin('publish_stage', stage_id=first['id'])
        self.settle(self.view()['stages'][0]['matches'])
        second = self.view()['stages'][1]
        self.assertEqual(second['state'], 'active')
        self.admin('rollback_stage', stage_id=second['id'], reason='重新核对签位', acknowledge=True)
        self.assertEqual(self.view()['stages'][1]['state'], 'pending')
        self.assertEqual(self.view()['stages'][1]['matches'], [])


if __name__ == '__main__':
    unittest.main()
