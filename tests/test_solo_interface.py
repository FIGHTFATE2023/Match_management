"""个人赛界面按参赛选手呈现，不复用团队排阵交互；仅使用临时赛事。"""
import re
import tempfile
import unittest
from pathlib import Path

from flask import Flask
from test_event_runtime import ROOT, configuration, stage_options, planning
from event_runtime import EventService
from event_runtime.web import create_blueprint, my_team


class SoloInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / 'solo.db')
        self.app = Flask(__name__, template_folder=str(ROOT / 'frontend/templates'))
        self.app.secret_key = 'solo-interface-test'
        self.app.testing = True
        self.app.register_blueprint(create_blueprint(self.service, lambda: None))
        self.client = self.app.test_client()

    def create(self, count=4, team=False, kind=planning.RR, publish=True):
        config = configuration(count=count, team=team, kinds=(kind,))
        if kind == planning.RR:
            config = stage_options(config, grouping_method='指定组数', group_count=1, group_assignment='随机均匀分组')
        self.eid = self.service.import_config(config, True)['event_id']
        self.base = '/events/' + self.eid
        self.stage = self.view()['stages'][0]['id']
        self.service.command(self.eid, 'prepare_stage', {'stage_id': self.stage}, admin=True)
        if publish: self.service.command(self.eid, 'publish_stage', {'stage_id': self.stage}, admin=True)
        return self.view()

    def view(self): return self.service.view(self.eid, admin=True)

    def login(self, name):
        self.client.get(self.base + '/login')
        with self.client.session_transaction() as state: csrf = state['event_csrf']
        self.assertEqual(self.client.post(self.base + '/login', data={'csrf': csrf, 'name': name, 'pin': '1234'}).status_code, 303)

    def html(self, page='home'):
        response = self.client.get(self.base + '/' + page)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def test_solo_home_identifies_player_and_lists_only_their_own_matches(self):
        view = self.create()
        self.login('选手1')
        html = self.html()
        self.assertIn('class="identity-summary">参赛选手</p>', html)
        self.assertIn('我的比赛', html)
        self.assertNotIn('data-team-home', html)
        for text in ('本队成员', '本队出场安排', '本队已发布', '待队长发布', '队员', '队长', 'id="my-team"'):
            self.assertNotIn(text, html)
        player = next(e['id'] for e in view['entries'] if e['name'] == '选手1')
        expected = {m['id'] for m in view['stages'][0]['matches'] if player in (m['entry_a'],m['entry_b'])}
        self.assertEqual(set(re.findall('id="personal-match-([a-f0-9]+)"', html)), expected)
        self.assertEqual(len(expected), 3)
        actor_view = self.client.get(self.base + '/api').json
        self.assertIsNone(my_team(actor_view))

    def test_solo_schedule_guess_and_referee_display_each_side_once(self):
        self.create()
        self.login('选手1')
        for page in ('home', 'schedule'):
            html = self.html(page)
            sides = re.findall(r'<div class="score-card-side[^\"]*"[^>]*>(.*?)</div>', html, re.S)
            self.assertTrue(sides)
            self.assertTrue(all('<small>' not in side for side in sides))
            self.assertNotIn('阵容待', html)
            self.assertNotIn('人员安排发布', html)
            if page == 'schedule':
                self.assertIn('data-stage-toggle', html)
                self.assertIn('aria-controls="schedule-stage-body-' + self.stage + '"', html)
                self.assertIn('id="schedule-stage-body-' + self.stage + '" data-stage-body', html)
        guess = self.html('guess')
        choices = re.findall(r'<button[^>]+class="guess-choice"[^>]*>(.*?)</button>', guess, re.S)
        self.assertTrue(choices)
        self.assertTrue(all('<small>' not in choice for choice in choices))
        self.login('裁判甲')
        referee = self.html('referee')
        self.assertNotIn('保存本项人员', referee)
        self.assertNotIn('双方阵容发布', referee)
        self.assertNotIn('客队', referee)

    def test_solo_live_scores_and_completed_match_remain_visible_without_lineup_actions(self):
        view = self.create(count=2)
        match = view['stages'][0]['matches'][0]
        ref = self.service.login(self.eid, '裁判甲', '1234')
        result = self.service.command(self.eid, 'start_project', {'project_id':match['projects'][0]['id'], 'court':'2号场'}, person_id=ref)
        self.service.command(self.eid, 'add_point', {'set_id':result['set_id'], 'side':'a'}, person_id=ref)
        self.login('选手1')
        html = self.html()
        self.assertIn('2号场', html)
        self.assertIn('data-score-center', html)
        self.assertIn('正在进行中', html)
        self.login('裁判甲')
        referee = self.html('referee')
        controls = re.findall(r'<button[^>]+data-referee-add[^>]*>(.*?)</button>', referee, re.S)
        self.assertEqual(len(controls), 2)
        self.assertTrue(all('referee-team' not in control for control in controls))
        for _ in range(10): self.service.command(self.eid, 'add_point', {'set_id':result['set_id'], 'side':'a'}, person_id=ref)
        self.service.command(self.eid, 'finish_set', {'set_id':result['set_id']}, person_id=ref)
        self.login('选手1')
        html = self.html()
        self.assertIn('已结束', html)
        self.assertIn('胜方：', html)
        self.assertNotIn('本队', html)

    def test_unpublished_schedule_and_byes_use_solo_messages(self):
        self.create(publish=False)
        self.login('选手1')
        self.assertIn('你的赛程尚未发布', self.html())
        self.assertNotIn('队长', self.html())
        view = self.create(count=3, kind=planning.SE)
        bye = next(m for m in view['stages'][0]['matches'] if m['state']=='bye')
        name = view['names'][bye['winner']]
        self.login(name)
        self.assertIn('轮空晋级', self.html())

    def test_finished_bo3_displays_series_result_and_each_numbered_set(self):
        config=stage_options(configuration(count=2), best_of_sets='三局两胜 BO3', points_per_set='21分制')
        self.eid=self.service.import_config(config,True)['event_id'];self.base='/events/'+self.eid
        stage=self.view()['stages'][0]
        self.service.command(self.eid,'prepare_stage',{'stage_id':stage['id']},admin=True)
        match=self.view()['stages'][0]['matches'][0]
        project=match['projects'][0]
        ref=self.service.login(self.eid,'裁判甲','1234')
        result=self.service.command(self.eid,'start_project',{'project_id':project['id'],'court':'1号场'},person_id=ref)
        self.login('选手1')
        wins_a=0
        for index,(a,b) in enumerate(((21,10),(14,21),(21,9)),1):
            sid=result['set_id']
            for side,points in ([('b',b),('a',a)] if a>b else [('a',a),('b',b)]):
                for _ in range(points):self.service.command(self.eid,'add_point',{'set_id':sid,'side':side},person_id=ref)
            if b>a:
                live=self.html('schedule')
                center=re.search(r'data-score-center>(.*?)</div>',live,re.S).group(1)
                self.assertRegex(center,r'14\s*<span>:</span>\s*21')
                self.assertIn('第2小局',center)
            result=self.service.command(self.eid,'finish_set',{'set_id':sid},person_id=ref)
            wins_a+=int(a>b)
            stats={row['name']:row for row in self.view()['player_standings']}
            self.assertEqual(stats[match['label_a']]['wins'],wins_a)
            self.assertEqual(stats[match['label_b']]['wins'],index-wins_a)
            self.assertTrue(all(row['set_games']==row['games']==index for row in stats.values()))
        for page in ('home','schedule'):
            html=self.html(page)
            center=re.search(r'data-score-center>(.*?)</div>',html,re.S).group(1)
            self.assertRegex(center,r'2\s*<span>:</span>\s*1')
            self.assertIn('BO3 比分',center);self.assertNotIn('21',center)
            self.assertNotIn('本局目标',html)
            records=re.findall(r'<div class="score-record-head">(.*?)</div>',html,re.S)
            self.assertEqual(len(records),3)
            for index,(record,score) in enumerate(zip(records,('21 : 10','14 : 21','21 : 9')),1):
                self.assertIn('第%d小局'%index,record);self.assertIn(score,record)
        standings=self.html('standings')
        self.assertIn('<th>获胜/参与</th>',standings)
        self.assertIn('<td>2/3</td>',standings);self.assertIn('<td>1/3</td>',standings)

    def test_solo_directory_does_not_render_one_person_teams(self):
        self.create()
        self.login('观众测试')
        html = self.html()
        self.assertNotIn('member-list', html)
        self.assertNotIn('队长', html)
        self.assertIn('参赛选手', html)

    def test_team_roster_lineup_actions_and_team_score_labels_are_preserved(self):
        view = self.create(count=2, team=True)
        self.login('队1甲')
        html = self.html()
        self.assertIn('队1 · 队长', html)
        self.assertIn('本队成员', html)
        self.assertIn('本队出场安排', html)
        self.assertIn('保存出场安排', html)
        match = view['stages'][0]['matches'][0]
        for entry in view['entries']:
            self.service.command(self.eid, 'save_lineup', {'match_id':match['id'], 'entry_id':entry['id'], 'assignments':{'1':[entry['captain']]}}, admin=True)
            self.service.command(self.eid, 'publish_lineup', {'match_id':match['id'], 'entry_id':entry['id']}, admin=True)
        html = self.html('schedule')
        self.assertIn('<small>队1</small>', html)
        self.assertIn('<small>队2</small>', html)
