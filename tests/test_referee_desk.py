"""裁判台事务与页面回归；所有计分均在临时数据库执行。"""
import re
import sqlite3
import tempfile
import unittest
import uuid
from contextlib import closing
from pathlib import Path
from flask import Flask, render_template
from test_event_runtime import ROOT, configuration, stage_options, options, fields, planning
from event_runtime import EventService
from event_runtime.errors import EventError
from event_runtime.web import create_blueprint


class RefereeDeskTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'referee.db'; self.service=EventService(self.path)
        self.app=Flask(__name__,template_folder=str(ROOT/'frontend/templates'))
        self.app.secret_key='referee-test'; self.app.testing=True
        self.app.register_blueprint(create_blueprint(self.service,lambda:None))
        self.client=self.app.test_client()

    def create(self,chase=True,bo=None):
        config=stage_options(configuration(count=2,team=True,kinds=(planning.RR,)),games=[{'type':'无限制双打'}]*2,
            team_tie_policy='允许平局（仅循环赛）', **{'team_player_rules.max_appearances':0})
        if chase:
            config=stage_options(config,scoring_scheme='追分制（多局累计总分定胜负）',base_step=3,switch_offset=2,guess_step=2)
        if bo: config=stage_options(config,best_of_sets=bo)
        self.eid=self.service.import_config(config,True)['event_id']; self.base='/events/'+self.eid
        stage=self.service.view(self.eid,admin=True)['stages'][0]
        for action in ('prepare_stage','publish_stage'): self.service.command(self.eid,action,{'stage_id':stage['id']},admin=True)
        view=self.service.view(self.eid,admin=True); self.match=view['stages'][0]['matches'][0]
        entries={entry['id']:entry for entry in view['entries']}
        for entry_id in (self.match['entry_a'],self.match['entry_b']):
            self.service.command(self.eid,'save_lineup',{'match_id':self.match['id'],'entry_id':entry_id,
                'assignments':{str(i):[member['name'] for member in entries[entry_id]['members'][:2]] for i in (1,2)}},admin=True)
            self.service.command(self.eid,'publish_lineup',{'match_id':self.match['id'],'entry_id':entry_id},admin=True)
        self.ref=self.service.login(self.eid,'裁判甲','1234')
        self.client.get(self.base+'/login')
        with self.client.session_transaction() as state: self.csrf=state['event_csrf']
        self.assertEqual(self.client.post(self.base+'/login',data={'csrf':self.csrf,'name':'裁判甲','pin':'1234'}).status_code,303)
        return [project['id'] for project in self.match['projects']]

    def command(self,action,**payload): return self.service.command(self.eid,action,payload,person_id=self.ref)
    def post(self,action,**payload):
        return self.client.post(self.base+'/commands/'+action,json={'csrf':self.csrf,'request_id':uuid.uuid4().hex,'payload':payload})
    def view(self): return self.service.view(self.eid,self.ref)
    def html(self): return self.client.get(self.base+'/referee').get_data(as_text=True)

    def test_player_wins_count_finished_independent_sets_for_both_doubles_partners(self):
        first,_=self.create(chase=False)
        sid=self.command('start_project',project_id=first,court='1')['set_id']
        self.command('add_point',set_id=sid,side='a')
        self.assertEqual(self.view()['player_standings'],[])
        for _ in range(10):self.command('add_point',set_id=sid,side='a')
        self.command('finish_set',set_id=sid)
        view=self.view();project=view['stages'][0]['matches'][0]['projects'][0]
        stats={row['name']:row for row in view['player_standings']}
        self.assertTrue(view['player_set_stats']);self.assertFalse(view['player_mixed_scoring'])
        for side in ('a','b'):
            for name in project['lineup_'+side]:
                self.assertEqual((stats[name]['wins'],stats[name]['set_games'],stats[name]['games']),(int(side=='a'),1,1))

    def test_chase_player_table_retains_participation_only(self):
        first,_=self.create(chase=True)
        sid=self.command('start_project',project_id=first,court='1')['set_id']
        for _ in range(3):self.command('add_point',set_id=sid,side='a')
        self.command('finish_set',set_id=sid)
        view=self.view();self.assertFalse(view['player_set_stats'])
        self.assertTrue(all(row['games']==1 and row['set_games']==row['wins']==0 for row in view['player_standings']))
        html=self.client.get(self.base+'/standings').get_data(as_text=True)
        self.assertIn('<th>参与局数</th>',html);self.assertNotIn('<th>获胜/参与</th>',html)

    def test_chase_start_is_atomic_per_project_and_active_desk_is_first(self):
        first,second=self.create()
        initial=self.html()
        self.assertNotIn('本阶段规则',initial); self.assertNotIn('class="group-grid"',initial)
        self.assertNotIn('接管本场并保存场地',initial)
        self.assertEqual(initial.count('/commands/start_project'),1)
        self.assertEqual(self.post('start_project',project_id=first,court='').status_code,400)
        self.assertEqual(self.post('start_project',project_id=second,court='2').status_code,409)
        self.assertEqual(self.view()['stages'][0]['matches'][0]['state'],'ready')
        started=self.post('start_project',project_id=first,court='1号场')
        self.assertEqual(started.status_code,200); sid=started.json['set_id']
        html=self.html(); self.assertLess(html.index('id="referee-active"'),html.index('id="runtime-hero"'))
        self.assertIn('data-referee-set="'+sid+'"',html)
        self.assertIn('class="referee-score-button side-a"',html)
        self.assertIn('场地：1号场',html); self.assertNotIn('id="runtime-update"',html)
        self.assertNotIn('/commands/start_project',html)
        self.assertIn('取消比赛',html)
        self.assertIn('已完成对调', (ROOT/'frontend/static/events/referee.js').read_text(encoding='utf-8'))
        self.assertEqual(self.post('start_project',project_id=second,court='2号场').status_code,409)
        for _ in range(3): self.command('add_point',set_id=sid,side='a')
        self.command('finish_set',set_id=sid)
        self.assertEqual(self.html().count('/commands/start_project'),1)
        sid2=self.command('start_project',project_id=second,court='2号场')['set_id']
        active=self.view()['referee_active'][0]
        self.assertEqual(active['project']['court'],'2号场')
        self.assertEqual((active['score']['start_a'],active['score']['score_a']),(3,3))
        self.assertEqual(self.view()['schedule_live'][0]['project']['court'],'2号场')
        self.assertEqual(self.view()['schedule_live'][0]['project']['referee'],'裁判甲')

    def test_independent_projects_can_be_chosen_out_of_order_with_own_court(self):
        first,second=self.create(chase=False)
        self.assertEqual(self.html().count('/commands/start_project'),2)
        sid=self.command('start_project',project_id=second,court='B场')['set_id']
        with self.assertRaises(EventError): self.command('start_project',project_id=first,court='A场')
        for _ in range(11): self.command('add_point',set_id=sid,side='a')
        self.command('finish_set',set_id=sid)
        self.assertEqual(self.view()['stages'][0]['matches'][0]['projects'][0]['state'],'pending')
        self.command('start_project',project_id=first,court='A场')
        self.assertEqual(self.view()['referee_active'][0]['project']['court'],'A场')

    def test_cancel_requires_owner_version_and_confirmation_and_archives_points(self):
        first,second=self.create()
        sid=self.command('start_project',project_id=first,court='误开场')['set_id']
        self.command('add_point',set_id=sid,side='b')
        self.assertEqual(self.post('cancel_set',set_id=sid,acknowledge=True).status_code,400)
        self.assertEqual(self.post('cancel_set',set_id=sid,set_version=0,acknowledge=True).status_code,409)
        self.assertEqual(self.post('cancel_set',set_id=sid,set_version=1).status_code,400)
        outsider=self.service.login(self.eid,'裁判乙','1234')
        with self.assertRaises(EventError) as caught:
            self.service.command(self.eid,'cancel_set',{'set_id':sid,'acknowledge':True},person_id=outsider)
        self.assertEqual(caught.exception.status,403)
        self.assertEqual(self.post('cancel_set',set_id=sid,set_version=1,acknowledge=True).status_code,200)
        view=self.view(); match=view['stages'][0]['matches'][0]
        self.assertEqual(match['state'],'ready'); self.assertEqual(match['projects'][0]['state'],'pending')
        self.assertEqual(match['projects'][0]['sets'],[]); self.assertEqual(view['referee_active'],[])
        self.assertEqual(len(match['published']),2); self.assertTrue(match['projects'][0]['lineup_a'])
        archive=next(record['payload'] for record in self.service.audit_records(self.eid) if record['action']=='cancel_set_archive')
        self.assertEqual(archive['set']['score_b'],1); self.assertEqual(archive['points'][0]['side'],'b')
        retry=self.command('start_project',project_id=first,court='正确场')['set_id']
        self.assertNotEqual(sid,retry)
        self.assertEqual(self.view()['referee_active'][0]['score']['score_b'],0)

    def test_cancel_later_chase_segment_and_bo_set_preserves_finished_scores(self):
        first,second=self.create()
        sid=self.command('start_project',project_id=first,court='1')['set_id']
        for _ in range(3): self.command('add_point',set_id=sid,side='a')
        self.command('finish_set',set_id=sid)
        sid2=self.command('start_project',project_id=second,court='2')['set_id']
        self.command('add_point',set_id=sid2,side='b')
        self.command('cancel_set',set_id=sid2,acknowledge=True)
        sid3=self.command('start_project',project_id=second,court='3')['set_id']
        self.assertEqual(self.view()['referee_active'][0]['score']['start_a'],3)
        with self.assertRaises(EventError): self.command('cancel_set',set_id=sid,acknowledge=True)
        bo=options.choices(fields.BY_CODE['best_of_sets'])[1]
        first,_=self.create(chase=False,bo=bo)
        sid=self.command('start_project',project_id=first,court='BO场')['set_id']
        for _ in range(11): self.command('add_point',set_id=sid,side='a')
        sid2=self.command('finish_set',set_id=sid)['set_id']
        self.command('add_point',set_id=sid2,side='b'); self.command('cancel_set',set_id=sid2,acknowledge=True)
        project=self.view()['stages'][0]['matches'][0]['projects'][0]
        self.assertEqual(len(project['sets']),1); self.assertEqual(project['sets'][0]['score_a'],11)
        self.assertEqual(project['start_number'],2); self.assertTrue(project['can_start'])
        sid3=self.command('start_project',project_id=first,court='BO新场')['set_id']
        self.assertEqual(self.view()['referee_active'][0]['score']['number'],2)
        self.assertNotEqual(sid2,sid3)

    def test_switch_confirmation_undo_and_reload_follow_configured_threshold(self):
        first,_=self.create()
        sid=self.command('start_project',project_id=first,court='1')['set_id']
        self.command('add_point',set_id=sid,side='a')
        self.assertIn('data-switch-due="false"',self.html())
        self.command('add_point',set_id=sid,side='a')
        self.assertIn('data-switch-due="true"',self.html())
        self.command('mark_switched',set_id=sid)
        self.assertIn('referee-score-buttons is-swapped',self.html())
        self.command('add_point',set_id=sid,side='b'); self.command('undo_point',set_id=sid)
        self.assertIn('referee-score-buttons is-swapped',self.html())
        self.command('undo_point',set_id=sid)
        html=self.html(); self.assertNotIn('referee-score-buttons is-swapped',html)
        self.assertIn('data-switch-due="false"',html)

    def test_store_migration_retains_running_legacy_match(self):
        first,_=self.create()
        self.command('claim',match_id=self.match['id'],court='旧场地')
        sid=self.command('start_project',project_id=first)['set_id']
        self.command('add_point',set_id=sid,side='a')
        with closing(sqlite3.connect(self.path)) as conn:
            with conn:
                conn.execute('ALTER TABLE er_projects DROP COLUMN court_input')
                conn.execute('ALTER TABLE er_projects DROP COLUMN referee_id')
        self.service=EventService(self.path)
        active=self.view()['referee_active'][0]
        self.assertEqual(active['project']['court'],'旧场地')
        self.assertEqual(active['score']['score_a'],1)
        self.command('add_point',set_id=sid,side='b')

    def test_walkover_records_reason_and_court_in_one_step(self):
        self.create()
        match = self.view()['stages'][0]['matches'][0]
        html = self.html()
        self.assertNotIn('登记本场执裁', html)
        self.assertIn('登记裁定结果', html)
        self.assertEqual(html.count('/commands/walkover'), 1)
        response = self.post('walkover', match_id=match['id'], winner=match['entry_a'], court='弃权场地', reason='客队迟到15分钟')
        self.assertEqual(response.status_code, 200)
        finished = self.view()['stages'][0]['matches'][0]
        self.assertEqual(finished['state'], 'finished')
        self.assertEqual(finished['court_input'], '弃权场地')
        self.assertEqual(finished['result_reason'], '客队迟到15分钟')
        self.assertEqual(finished['referee_id'], self.ref)
        schedule = self.view()['stages'][0]['schedule_matches'][0]
        self.assertEqual(schedule['result_reason'], '客队迟到15分钟')
        schedule_html = self.client.get(self.base + '/schedule').get_data(as_text=True)
        self.assertIn('裁定原因：客队迟到15分钟', schedule_html)
        with self.app.test_request_context(self.base):
            match_html = render_template('events/_match.html', event=self.view(), match=finished,
                                         stage=self.view()['stages'][0])
        self.assertIn('裁定原因：客队迟到15分钟', match_html)

    def test_player_standings_show_team_and_share_doubles_points(self):
        first, _ = self.create()
        sid = self.command('start_project', project_id=first, court='1')['set_id']
        self.command('add_point', set_id=sid, side='b')
        for _ in range(3):
            self.command('add_point', set_id=sid, side='a')
        self.command('finish_set', set_id=sid)
        view = self.service.view(self.eid)
        match = view['stages'][0]['schedule_matches'][0]
        standings = {row['name']: row for row in view['player_standings']}
        for side, points in (('a', 3), ('b', 1)):
            for member in match['projects'][0]['lineup_' + side]:
                self.assertEqual(standings[member]['team'], view['names'][match['entry_' + side]])
                self.assertEqual(standings[member]['points'], points)
                self.assertEqual(standings[member]['games'], 1)
        with self.app.test_request_context(self.base):
            html = render_template('events/_guesses.html', event=view)
        self.assertIn('<th>队伍</th>', html)
        self.assertNotIn('<th>组别</th>', html)
        self.assertNotIn('<span class="muted">双打两人共享本小局得分</span>', html)
        self.assertIn('增量得分，双打两人共享本小局得分；', html)
        for row in standings.values():
            self.assertIn('<td>' + row['team'] + '</td>', html)

    def test_started_walkover_preserves_completed_scores_and_voids_pending_project(self):
        first, second = self.create()
        sid = self.command('start_project', project_id=first, court='1号场')['set_id']
        self.command('add_point', set_id=sid, side='b')
        for _ in range(3):
            self.command('add_point', set_id=sid, side='a')
        self.command('finish_set', set_id=sid)
        before = self.view()
        match = before['stages'][0]['matches'][0]
        self.assertIn('后续比赛无法继续：弃权或迟到判负', self.html())
        self.assertTrue(match['can_adjudicate'])
        outsider = self.service.login(self.eid, '裁判乙', '1234')
        self.assertFalse(self.service.view(self.eid, outsider)['stages'][0]['matches'][0]['can_adjudicate'])
        with self.assertRaises(EventError) as caught:
            self.service.command(self.eid, 'walkover', {'match_id':match['id'], 'winner':match['entry_b'],
                'reason':'主队无法继续'}, person_id=outsider)
        self.assertEqual(caught.exception.status, 403)
        payload = {'match_id':match['id'], 'winner':match['entry_b'], 'reason':'主队无法继续'}
        result = self.service.command(self.eid, 'walkover', payload, person_id=self.ref, request_id='late-forfeit')
        self.assertEqual(result, self.service.command(self.eid, 'walkover', payload, person_id=self.ref, request_id='late-forfeit'))
        after = self.view()
        finished = after['stages'][0]['matches'][0]
        self.assertEqual(finished['winner'], match['entry_b'])
        self.assertEqual(finished['result_reason'], '主队无法继续')
        self.assertEqual(finished['court_input'], '1号场')
        self.assertEqual(finished['projects'][0]['sets'], match['projects'][0]['sets'])
        self.assertEqual([project['state'] for project in finished['projects']], ['finished', 'void'])
        self.assertEqual((finished['stats']['points_a'], finished['stats']['points_b']), (3, 1))
        self.assertEqual(before['player_standings'], after['player_standings'])
        winner_row = next(row for row in after['stages'][0]['standings'][0]['rows'] if row['entry'] == match['entry_b'])
        self.assertEqual((winner_row['wins'], winner_row['scored'], winner_row['conceded']), (1, 1, 3))
        with self.assertRaises(EventError):
            self.command('start_project', project_id=second, court='2')
        schedule = self.client.get(self.base + '/schedule').get_data(as_text=True)
        self.assertIn('裁定原因：主队无法继续', schedule)
        self.assertIn('已作废', schedule)

    def test_started_walkover_voids_active_set_but_keeps_finished_bo_set(self):
        bo = options.choices(fields.BY_CODE['best_of_sets'])[1]
        first, _ = self.create(chase=False, bo=bo)
        sid = self.command('start_project', project_id=first, court='BO场')['set_id']
        for _ in range(11):
            self.command('add_point', set_id=sid, side='a')
        sid2 = self.command('finish_set', set_id=sid)['set_id']
        self.command('add_point', set_id=sid2, side='b')
        before = self.view()['player_standings']
        self.command('walkover', match_id=self.match['id'], winner=self.match['entry_b'], reason='受伤无法继续')
        view = self.view()
        match = view['stages'][0]['matches'][0]
        self.assertEqual([score['state'] for score in match['projects'][0]['sets']], ['finished', 'void'])
        self.assertEqual(match['projects'][0]['sets'][1]['rallies'][0]['side'], 'b')
        self.assertEqual([project['state'] for project in match['projects']], ['void', 'void'])
        self.assertEqual((match['stats']['sets_a'], match['stats']['points_a'], match['stats']['points_b']), (1, 11, 0))
        self.assertEqual(view['player_standings'], before)
        self.assertEqual(view['referee_active'], [])
        with self.assertRaises(EventError):
            self.command('add_point', set_id=sid2, side='b')

    def test_navigation_shows_shared_or_per_stage_scoring_mechanisms(self):
        self.create()
        view = self.view()
        with self.app.test_request_context(self.base):
            html = render_template('events/_nav.html', event=view, page='referee')
        self.assertIn('团体赛 · 1阶段 · 追分制', html)
        view['stages'].append({**view['stages'][0], 'ordinal':1,
            'rules':{**view['stages'][0]['rules'], 'scoring_scheme':'独立计分制（每局独立胜负）'}})
        with self.app.test_request_context(self.base):
            html = render_template('events/_nav.html', event=view, page='referee')
        self.assertIn('团体赛 · 2阶段 · 阶段1：追分制 · 阶段2：独立计分制', html)

    def test_per_project_referee_change_preserves_previous_owner_and_cancel_is_idempotent(self):
        first,second=self.create()
        sid=self.command('start_project',project_id=first,court='1')['set_id']
        for _ in range(3): self.command('add_point',set_id=sid,side='a')
        self.command('finish_set',set_id=sid)
        other=self.service.login(self.eid,'裁判乙','1234')
        sid2=self.service.command(self.eid,'start_project',{'project_id':second,'court':'2'},person_id=other)['set_id']
        self.assertEqual(self.view()['referee_active'],[])
        view=self.service.view(self.eid,other)
        self.assertEqual(view['referee_active'][0]['score']['id'],sid2)
        self.assertEqual(view['stages'][0]['matches'][0]['projects'][0]['referee'],'裁判甲')
        with self.assertRaises(EventError): self.command('add_point',set_id=sid2,side='a')
        payload={'set_id':sid2,'set_version':0,'acknowledge':True}
        result=self.service.command(self.eid,'cancel_set',payload,person_id=other,request_id='cancel-once')
        self.assertEqual(self.service.command(self.eid,'cancel_set',payload,person_id=other,request_id='cancel-once'),result)
        self.assertEqual(sum(record['action']=='cancel_set_archive' for record in self.service.audit_records(self.eid)),1)
        self.command('claim',match_id=self.match['id'],court='原有接管场地')
        with self.assertRaises(EventError) as caught:
            self.service.command(self.eid,'start_project',{'project_id':second,'court':'其他场地'},person_id=other)
        self.assertEqual(caught.exception.status,403)
        self.assertFalse(self.service.view(self.eid,other)['stages'][0]['matches'][0]['projects'][1]['start_available'])
        self.service.command(self.eid,'transfer',{'match_id':self.match['id'],'person_id':other},admin=True)
        self.assertTrue(self.service.view(self.eid,other)['stages'][0]['matches'][0]['projects'][1]['can_start'])
