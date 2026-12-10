"""比赛说明由本赛事配置生成，所有身份都能阅读且不泄露阵容。"""
import tempfile
import unittest
from pathlib import Path
from flask import Flask
from test_event_runtime import ROOT, configuration, stage_options, planning
from event_runtime import EventService
from event_runtime.web import create_blueprint


class EventGuideTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / 'guide.db')
        games = [{'type': x} for x in ('男子单打', '女子单打', '男子双打', '混合双打', '无限制双打')]
        cfg = stage_options(configuration(count=12, team=True, kinds=(planning.RR, planning.SE)),
                            group_count=4, group_assignment='随机均匀分组', advancement_count=2, games=games,
                            scoring_scheme='追分制（多局累计总分定胜负）', base_step=10, switch_offset=6, guess_step=10,
                            **{'team_player_rules.max_appearances': 2})
        cfg = stage_options(cfg, index=1, draw_size=8,
                            games=[{'type': '无限制单打'}] + games[1:],
                            scoring_scheme='追分制（多局累计总分定胜负）', base_step=10, switch_offset=6, guess_step=10,
                            third_place_match='不设决赛（半决赛负者并列季军）',
                            **{'team_player_rules.max_appearances': 2})
        self.eid = self.service.import_config(cfg, True)['event_id']
        stage = self.service.view(self.eid, admin=True)['stages'][0]['id']
        for action in ('prepare_stage', 'publish_stage'):
            self.service.command(self.eid, action, {'stage_id': stage}, admin=True)
        self.app = Flask(__name__, template_folder=str(ROOT / 'frontend/templates'))
        self.app.secret_key = 'guide-test'; self.app.testing = True
        self.app.register_blueprint(create_blueprint(self.service, lambda: None))
        self.client = self.app.test_client()

    def login(self, name):
        base = '/events/' + self.eid
        self.client.get(base + '/login')
        with self.client.session_transaction() as state:
            csrf = state['event_csrf']
        self.client.post(base + '/login', data={'csrf': csrf, 'name': name, 'pin': '1234'})

    def test_each_role_has_same_guide_in_home_position(self):
        guides = []
        for name in ('队1甲', '队1乙', '裁判甲', '说明观众'):
            self.login(name)
            response = self.client.get('/events/' + self.eid + '/home')
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
            self.assertEqual(html.count('id="event-guide"'), 1)
            self.assertLess(html.index('id="runtime-hero"'), html.index('id="event-guide"'))
            if name.startswith('队1'):
                self.assertLess(html.index('id="my-team"'), html.index('id="event-guide"'))
                self.assertLess(html.index('id="home-focus"'), html.index('id="my-team"'))
            guides.append(self.client.get('/events/' + self.eid + '/api').json['guide'])
        self.assertTrue(all(guide == guides[0] for guide in guides))
        guide = guides[0]
        self.assertIn('12 支队伍', guide['overview'])
        first, second = guide['stages']
        self.assertIn('4 组，每组 3 支队伍', first['arrangements'])
        self.assertIn('每组前 2 名', first['arrangements'])
        self.assertIn('共 8 个晋级名额', first['arrangements'])
        self.assertIn('10 / 20 / 30 / 40 / 50', first['scoring'])
        self.assertEqual(first['games'][0], '男子单打')
        self.assertEqual(second['games'][0], '无限制单打')
        self.assertIn('8 签位', second['arrangements'])
        self.assertIn('半决赛负者并列季军', second['arrangements'])
        details = dict(first['details'])
        self.assertIn('6 / 16 / 26 / 36 / 46', details['换边分值'])
        self.assertIn('最多 2 次', details['出场次数'])
        self.assertNotIn('队1甲', str(guide))

    def test_personal_independent_scoring_has_its_own_description(self):
        cfg = stage_options(configuration(count=2), best_of_sets='三局两胜 BO3', points_per_set='21分制', switch_offset=11)
        eid = self.service.import_config(cfg, True)['event_id']
        guide = self.service.view(eid, admin=True)['guide']
        self.assertIn('个人赛', guide['overview'])
        self.assertIn('2 名选手', guide['overview'])
        self.assertIn('21 分', guide['stages'][0]['scoring'])
        self.assertIn('三局两胜 BO3', guide['stages'][0]['scoring'])
        self.assertNotIn('追分', guide['stages'][0]['scoring'])
        self.assertNotIn('出场次数', dict(guide['stages'][0]['details']))
        self.assertIn('整场最终胜者',dict(guide['stages'][0]['details'])['比赛竞猜'])
        self.assertIn('首个小局开赛后锁定',dict(guide['stages'][0]['details'])['比赛竞猜'])


if __name__ == '__main__':
    unittest.main()
