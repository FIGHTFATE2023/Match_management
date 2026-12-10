"""竞猜卡片、配置派生小局、选择撤回及顶部实时赛况；只使用临时数据库。"""
import tempfile
import re
import unittest
import uuid
from pathlib import Path
from flask import Flask
from test_event_runtime import ROOT, configuration, stage_options, planning, options, fields
from event_runtime import EventService
from event_runtime.config import bo_count
from event_runtime.errors import EventError
from event_runtime.web import create_blueprint


class GuessPageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name)/'guess.db')
        self.app = Flask(__name__,template_folder=str(ROOT/'frontend/templates'))
        self.app.secret_key = 'guess-page-test'
        self.app.testing = True
        self.app.register_blueprint(create_blueprint(self.service,lambda:None))
        self.client = self.app.test_client()

    def create(self, config):
        self.eid = self.service.import_config(config,True)['event_id']
        self.base = '/events/'+self.eid
        stage = self.service.view(self.eid,admin=True)['stages'][0]
        for action in ('prepare_stage','publish_stage'):
            self.service.command(self.eid,action,{'stage_id':stage['id']},admin=True)
        return self.service.view(self.eid,admin=True)

    def login(self, name='观众测试'):
        self.client.get(self.base+'/login')
        with self.client.session_transaction() as state: self.csrf=state['event_csrf']
        self.assertEqual(self.client.post(self.base+'/login',data={'csrf':self.csrf,'name':name,'pin':'1234'}).status_code,303)

    def post(self, action, payload):
        return self.client.post(self.base+'/commands/'+action,json={'csrf':self.csrf,'request_id':uuid.uuid4().hex,'payload':payload})

    def test_flat_choices_full_public_draw_and_leaderboard_only_on_standings(self):
        config=stage_options(configuration(count=6,team=True,kinds=(planning.RR,)),grouping_method='指定组数',group_count=2,group_assignment='随机均匀分组')
        view=self.create(config)
        entries={entry['id']:entry for entry in view['entries']}
        self.login('队1甲')
        hidden=self.client.get(self.base+'/guess').get_data(as_text=True)
        self.assertNotIn('data-kind="set"',hidden)
        for match in view['stages'][0]['matches']:
            for entry_id in (match['entry_a'],match['entry_b']):
                self.service.command(self.eid,'save_lineup',{'match_id':match['id'],'entry_id':entry_id,'assignments':{'1':[entries[entry_id]['captain']]}},admin=True)
                self.service.command(self.eid,'publish_lineup',{'match_id':match['id'],'entry_id':entry_id},admin=True)
        html=self.client.get(self.base+'/guess').get_data(as_text=True)
        self.assertEqual(html.count('data-kind="set"'),6)
        self.assertEqual(html.count('class="guess-choice champion-choice"'),6)
        self.assertNotIn('竞猜积分榜',html)
        self.assertNotIn('class="group-grid"',html)
        self.assertNotIn('本阶段规则',html)
        self.assertNotIn('保存竞猜',html)
        self.assertNotIn('id="runtime-update"',html)
        for kind in ('group','team','event'): self.assertIn('data-filter="'+kind+'"',html)
        self.assertIn('data-guess-cancel',html)
        self.assertIn('竞猜积分榜',self.client.get(self.base+'/standings').get_data(as_text=True))
        other=next(match for match in view['stages'][0]['matches'] if entries[match['entry_a']]['name']!='队1' and entries[match['entry_b']]['name']!='队1')
        payload={'kind':'set','project_id':other['projects'][0]['id'],'number':1,'pick':other['entry_a']}
        self.assertEqual(self.post('save_guess',payload).status_code,200)
        self.assertEqual(self.post('cancel_guess',{key:value for key,value in payload.items() if key!='pick'}).status_code,200)

    def test_cancel_is_owned_and_locks_with_the_same_rules_as_selection(self):
        best_of=options.choices(fields.BY_CODE['best_of_sets'])[1]
        view=self.create(stage_options(configuration(count=2),best_of_sets=best_of))
        match=view['stages'][0]['matches'][0]; project=match['projects'][0]
        self.login()
        champion={'kind':'champion','pick':match['entry_a']}
        first={'kind':'project','project_id':project['id'],'pick':match['entry_a']}
        for payload in (champion,first): self.assertEqual(self.post('save_guess',payload).status_code,200)
        other=self.service.login(self.eid,'另一位观众','1234')
        self.service.command(self.eid,'save_guess',first,person_id=other)
        self.assertEqual(self.post('cancel_guess',{'kind':'project','project_id':project['id']}).json['pick'],None)
        self.assertEqual(len(self.client.get(self.base+'/api').json['guessing']['records']),1)
        self.assertEqual(len(self.service.view(self.eid,other)['guessing']['records']),1)
        self.assertEqual(self.post('save_guess',first).status_code,200)
        referee=self.service.login(self.eid,'裁判甲','1234')
        self.service.command(self.eid,'claim',{'match_id':match['id'],'court':'测试场'},person_id=referee)
        self.service.command(self.eid,'start_project',{'project_id':project['id']},person_id=referee)
        for payload in ({'kind':'champion'},{'kind':'project','project_id':project['id']}):
            self.assertEqual(self.post('cancel_guess',payload).status_code,409)
        self.assertEqual(self.post('save_guess',first).status_code,409)
        future={**first,'kind':'set','number':2}
        self.assertEqual(self.post('save_guess',future).status_code,400)
        self.assertEqual(self.post('cancel_guess',{'kind':'set','project_id':project['id'],'number':2}).status_code,400)
        html=self.client.get(self.base+'/guess').get_data(as_text=True)
        self.assertIn('竞猜已锁定',html)
        self.assertEqual(html.count('data-kind="project"'),1)
        self.assertNotIn('data-kind="set"',html)

    def test_unit_counts_and_thresholds_follow_each_scoring_configuration(self):
        for best_of in options.choices(fields.BY_CODE['best_of_sets']):
            with self.subTest(best_of=best_of):
                view=self.create(stage_options(configuration(count=2),best_of_sets=best_of))
                units=view['stages'][0]['schedule_matches'][0]['projects'][0]['guess_units']
                self.assertEqual(len(units),1)
                self.assertEqual([unit['number'] for unit in units],list(range(1,len(units)+1)))
                self.assertEqual(units[0]['kind'],'project' if bo_count(view['stages'][0]['rules'])>1 else 'set')
        config=stage_options(configuration(count=2,team=True),games=[{'type':'无限制双打'}]*3,
            scoring_scheme='追分制（多局累计总分定胜负）',base_step=7,switch_offset=3,guess_step=5,
            **{'team_player_rules.max_appearances':0})
        view=self.create(config)
        match=view['stages'][0]['matches'][0]
        entries={entry['id']:entry for entry in view['entries']}
        for entry_id in (match['entry_a'],match['entry_b']):
            names=[member['name'] for member in entries[entry_id]['members'][:2]]
            self.service.command(self.eid,'save_lineup',{'match_id':match['id'],'entry_id':entry_id,'assignments':{str(i):names for i in range(1,4)}},admin=True)
            self.service.command(self.eid,'publish_lineup',{'match_id':match['id'],'entry_id':entry_id},admin=True)
        self.login()
        html=self.client.get(self.base+'/guess').get_data(as_text=True)
        self.assertEqual(html.count('data-kind="set"'),3)
        self.assertIn('率先获得5分',html)
        self.assertNotIn('十五分',html)

    def test_live_zone_precedes_all_groups_and_updates_on_finish(self):
        config=stage_options(configuration(count=4,kinds=(planning.RR,)),grouping_method='指定组数',group_count=2,group_assignment='随机均匀分组')
        view=self.create(config); match=view['stages'][0]['matches'][-1]; project=match['projects'][0]
        referee=self.service.login(self.eid,'裁判甲','1234')
        self.service.command(self.eid,'claim',{'match_id':match['id'],'court':'测试2号场'},person_id=referee)
        started=self.service.command(self.eid,'start_project',{'project_id':project['id']},person_id=referee)
        self.login()
        api=self.client.get(self.base+'/api').json
        self.assertEqual(len(api['schedule_live']),1)
        self.assertEqual(api['schedule_live'][0]['project']['id'],project['id'])
        html=self.client.get(self.base+'/schedule').get_data(as_text=True)
        self.assertLess(html.index('id="live-zone"'),html.index('data-schedule-stage'))
        self.assertLess(html.index('class="panel filter-panel"'),html.index('id="live-zone"'))
        self.assertIn('data-live-game',html)
        self.assertIn('测试2号场',html)
        for _ in range(11): self.service.command(self.eid,'add_point',{'set_id':started['set_id'],'side':'a'},person_id=referee)
        self.service.command(self.eid,'finish_set',{'set_id':started['set_id']},person_id=referee)
        self.assertEqual(self.client.get(self.base+'/api').json['schedule_live'],[])

    def test_chase_score_card_deducts_inherited_points_and_excludes_undo(self):
        config=stage_options(configuration(count=2,team=True),games=[{'type':'无限制双打'}]*2,
            scoring_scheme='追分制（多局累计总分定胜负）',base_step=3,switch_offset=2,guess_step=2,
            **{'team_player_rules.max_appearances':0})
        view=self.create(config); match=view['stages'][0]['matches'][0]
        entries={entry['id']:entry for entry in view['entries']}
        for entry_id in (match['entry_a'],match['entry_b']):
            self.service.command(self.eid,'save_lineup',{'match_id':match['id'],'entry_id':entry_id,
                'assignments':{str(i):[member['name'] for member in entries[entry_id]['members'][:2]] for i in (1,2)}},admin=True)
            self.service.command(self.eid,'publish_lineup',{'match_id':match['id'],'entry_id':entry_id},admin=True)
        referee=self.service.login(self.eid,'裁判甲','1234')
        def command(action,**payload):
            return self.service.command(self.eid,action,payload,person_id=referee)
        command('claim',match_id=match['id'],court='测试场')
        sid=command('start_project',project_id=match['projects'][0]['id'])['set_id']
        for side in ('b','a','a','a'): command('add_point',set_id=sid,side=side)
        command('finish_set',set_id=sid)
        sid=command('start_project',project_id=match['projects'][1]['id'])['set_id']
        for side in ('b','a','b'): command('add_point',set_id=sid,side=side)
        command('undo_point',set_id=sid)
        command('add_point',set_id=sid,side='a')
        self.login()
        live=self.client.get(self.base+'/api').json['schedule_live'][0]['project']
        display=live['score_display']; score=display['current']
        self.assertTrue(display['chase'])
        self.assertEqual(display['target'],6)
        self.assertEqual((score['start_a'],score['start_b'],score['score_a'],score['score_b']),(3,1,5,2))
        self.assertEqual((score['gain_a'],score['gain_b']),(2,1))
        self.assertEqual(score['rallies'],[
            {'side':'b','score_a':3,'score_b':2},
            {'side':'a','score_a':4,'score_b':2},
            {'side':'a','score_a':5,'score_b':2}])
        html=self.client.get(self.base+'/schedule').get_data(as_text=True)
        card=html.split('id="live-zone"',1)[1].split('</section>',1)[0]
        self.assertLess(card.index('data-score-side="a"'),card.index('data-score-center'))
        self.assertLess(card.index('data-score-center'),card.index('data-score-side="b"'))
        for side,gain in (('a',2),('b',1)):
            raw_names=' / '.join(member['name'] for member in entries[match['entry_'+side]]['members'][:2])
            names='<br>'.join(member['name'] for member in entries[match['entry_'+side]]['members'][:2])
            self.assertRegex(card,re.escape('<div class="score-player-line"><strong>'+names+'</strong>')+r'<span[^>]*data-local-gain="'+side+r'"[^>]*>\+'+str(gain)+r'</span></div>')
            self.assertEqual(card.count('data-local-gain="'+side+'"'),1)
            self.assertIn(raw_names+'本局共同得分：'+str(gain),card)
        self.assertNotIn('本局 +',card)
        self.assertNotIn('score-record-result',card)
        self.assertIn('style="--game-color:#8dcacb"',card)
        self.assertNotIn('第2小局 · 正在进行中',card)
        self.assertIn('game-state is-live',card)
        self.assertIn('本局目标 6 分 · 承接 3 : 1 · 本局得分 2 : 1',card)
        self.assertIn('class="game-state is-live">正在进行中',card)
        self.assertEqual(card.count('class="has-point"'),3)

    def test_multi_game_collapse_finished_guess_and_chase_standings(self):
        config=stage_options(configuration(count=6,team=True,kinds=(planning.RR,)),games=[{'type':'无限制双打'}]*2,
            grouping_method='指定组数',group_count=2,group_assignment='随机均匀分组',
            scoring_scheme='追分制（多局累计总分定胜负）',base_step=3,switch_offset=2,guess_step=2,
            **{'team_player_rules.max_appearances':0})
        view=self.create(config); match=view['stages'][0]['matches'][0]
        entries={entry['id']:entry for entry in view['entries']}
        for item in view['stages'][0]['matches']:
            for entry_id in (item['entry_a'],item['entry_b']):
                self.service.command(self.eid,'save_lineup',{'match_id':item['id'],'entry_id':entry_id,
                    'assignments':{str(i):[member['name'] for member in entries[entry_id]['members'][:2]] for i in (1,2)}},admin=True)
                self.service.command(self.eid,'publish_lineup',{'match_id':item['id'],'entry_id':entry_id},admin=True)
        referee=self.service.login(self.eid,'裁判甲','1234')
        self.service.command(self.eid,'claim',{'match_id':match['id'],'court':'测试场'},person_id=referee)
        for index,project in enumerate(match['projects']):
            sid=self.service.command(self.eid,'start_project',{'project_id':project['id'],'court':'测试场'},person_id=referee)['set_id']
            for _ in range(3 * (index + 1)): self.service.command(self.eid,'add_point',{'set_id':sid,'side':'a' if index == 0 else 'b'},person_id=referee)
            self.service.command(self.eid,'finish_set',{'set_id':sid},person_id=referee)
        self.login()
        schedule_html=self.client.get(self.base+'/schedule').get_data(as_text=True)
        guess_html=self.client.get(self.base+'/guess').get_data(as_text=True)
        standings_html=self.client.get(self.base+'/standings').get_data(as_text=True)
        self.assertIn('data-match-toggle',schedule_html); self.assertIn('data-match-body',schedule_html)
        self.assertIn('data-match-toggle',guess_html); self.assertIn('data-match-body',guess_html)
        self.assertNotIn('class="schedule-score"',guess_html)
        self.assertNotIn('净胜小局',standings_html)
        self.assertIn('净胜分',standings_html)
        self.assertNotIn('class="group-grid"',standings_html)
        rows=self.service.view(self.eid,referee)['stages'][0]['standings']
        played=[row for group in rows for row in group['rows'] if row['played']]
        self.assertEqual(len(played),2)
        self.assertEqual(sorted(row['net_points'] for row in played),[-3,3])

    def test_independent_score_card_retains_all_sets_without_chase_gains(self):
        view=self.create(stage_options(configuration(count=2),best_of_sets=options.choices(fields.BY_CODE['best_of_sets'])[1]))
        match=view['stages'][0]['matches'][0]; project=match['projects'][0]
        referee=self.service.login(self.eid,'裁判甲','1234')
        def command(action,**payload):
            return self.service.command(self.eid,action,payload,person_id=referee)
        command('claim',match_id=match['id'],court='测试场')
        sid=command('start_project',project_id=project['id'])['set_id']
        command('add_point',set_id=sid,side='b')
        for _ in range(11): command('add_point',set_id=sid,side='a')
        sid=command('finish_set',set_id=sid)['set_id']
        self.login()
        live=self.client.get(self.base+'/api').json['schedule_live'][0]['project']
        display=live['score_display']
        self.assertFalse(display['chase'])
        self.assertEqual((display['wins_a'],display['wins_b']),(1,0))
        self.assertEqual(len(live['sets']),2)
        self.assertEqual((display['current']['score_a'],display['current']['score_b']),(0,0))
        html=self.client.get(self.base+'/schedule').get_data(as_text=True)
        card=html.split('id="live-zone"',1)[1].split('</section>',1)[0]
        self.assertNotIn('data-local-gain',html)
        self.assertIn('小局比分 1 : 0',card)
        for number in (1,2): self.assertIn('data-score-record="'+str(number)+'"',card)
        self.assertEqual(card.count('class="has-point"'),12)
        self.assertIn('class="score-record-result">11 : 1',card)
        for _ in range(11): command('add_point',set_id=sid,side='a')
        command('finish_set',set_id=sid)
        self.assertEqual(self.client.get(self.base+'/api').json['schedule_live'],[])
        html=self.client.get(self.base+'/schedule').get_data(as_text=True)
        self.assertIn('class="game-state is-done">已结束',html)
        self.assertEqual(html.count('data-score-record='),2)
        self.assertIn('score-card-side  is-winner',html)

    def test_project_colors_preserve_originals_and_cover_configured_types(self):
        from event_runtime.presentation import game_colors
        kinds=list(options.GAME_TYPES)
        colors=game_colors(kinds)
        self.assertEqual(set(colors),set(kinds))
        self.assertEqual(len(set(colors.values())),len(kinds))
        self.assertEqual(colors['混合双打'],'#8ec5ff')
        self.assertEqual(colors['男子双打'],'#9ce0b2')
        self.assertEqual(colors['男子单打'],'#f0cf85')
        self.assertEqual(game_colors(list(reversed(kinds))),colors)
        expanded=game_colors(kinds+['新增项目甲','新增项目乙'])
        self.assertEqual(len(set(expanded.values())),len(expanded))
        self.assertEqual({kind:expanded[kind] for kind in kinds},colors)

    def test_bo_guess_waits_for_final_winner_and_settles_once_after_comeback(self):
        view=self.create(stage_options(configuration(count=2),best_of_sets='三局两胜 BO3'))
        match=view['stages'][0]['matches'][0];project=match['projects'][0]
        self.login()
        payload={'kind':'project','project_id':project['id'],'pick':match['entry_a']}
        self.assertEqual(self.post('save_guess',payload).status_code,200)
        for name in ('观众乙','观众丙'):
            person=self.service.login(self.eid,name,'1234')
            self.service.command(self.eid,'save_guess',{**payload,'pick':match['entry_b']},person_id=person)
        self.assertEqual(self.post('save_guess',{**payload,'kind':'set','number':1}).status_code,400)
        html=self.client.get(self.base+'/guess').get_data(as_text=True)
        self.assertEqual(html.count('data-kind="project"'),1)
        self.assertIn('预测整场最终胜者',html)
        self.assertNotIn('预测本局胜方',html)
        referee=self.service.login(self.eid,'裁判甲','1234')
        def command(action,**kw):return self.service.command(self.eid,action,kw,person_id=referee)
        sid=command('start_project',project_id=project['id'],court='1')['set_id']
        for index,side in enumerate(('a','b','b')):
            for _ in range(11):command('add_point',set_id=sid,side=side)
            outcome=command('finish_set',set_id=sid)
            records=self.service.view(self.eid,admin=True)['guessing']['records']
            self.assertEqual(len(records),3)
            if index<2:
                self.assertTrue(all(r['status']=='pending' and r['gain']==0 for r in records))
                self.assertEqual(self.post('cancel_guess',payload).status_code,409)
                page=self.client.get(self.base+'/guess').get_data(as_text=True)
                self.assertEqual(page.count('data-kind="project"'),1)
                self.assertIn('等待最终赛果',page)
                schedule=self.client.get(self.base+'/schedule').get_data(as_text=True)
                self.assertIn('data-predict-strip',schedule,'overall pool remains visible in later sets')
                sid=outcome['set_id']
        final=self.service.view(self.eid,admin=True)['guessing']
        self.assertTrue(all(r['status']=='settled' for r in final['records']))
        self.assertEqual(sorted(r['gain'] for r in final['records']),[0,1.5,1.5])
        self.assertEqual(sum(r['hits'] for r in final['leaderboard']),2)
        self.assertEqual(sum(r['score'] for r in final['leaderboard']),3)
        self.assertEqual(self.service.view(self.eid,admin=True)['guessing'],final,'repeated views never award extra points')

    def test_bo_guess_adjudication_follows_exception_policy_and_has_one_card(self):
        policies=options.choices(fields.BY_CODE['guess_exception_policy'])
        for policy in policies:
            with self.subTest(policy=policy):
                view=self.create(stage_options(configuration(count=2,guess_exception_policy=policy),best_of_sets='三局两胜 BO3'))
                match=view['stages'][0]['matches'][0];project=match['projects'][0]
                self.login()
                self.assertEqual(self.post('save_guess',{'kind':'project','project_id':project['id'],'pick':match['entry_b']}).status_code,200)
                referee=self.service.login(self.eid,'裁判甲','1234')
                self.service.command(self.eid,'start_project',{'project_id':project['id'],'court':'1'},person_id=referee)
                self.service.command(self.eid,'walkover',{'match_id':match['id'],'winner':match['entry_b'],'court':'1','reason':'伤退'},person_id=referee)
                record=self.service.view(self.eid,admin=True)['guessing']['records'][0]
                self.assertEqual(record['status'],'settled' if policy.startswith('按裁定') else 'void')
                self.assertEqual(record['gain'],1 if policy.startswith('按裁定') else 0)
                self.assertEqual(record['returned'],0 if policy.startswith('按裁定') else 1)
                html=self.client.get(self.base+'/guess').get_data(as_text=True)
                self.assertEqual(html.count('data-kind="project"'),1)
                self.assertNotIn('data-kind="set"',html)
                self.assertNotIn('class="schedule-score"',html,'unfinished zero points are not a final set result')

    def test_legacy_bo_records_are_preserved_and_not_reused_as_final_predictions(self):
        from event_runtime.store import identifier
        view=self.create(stage_options(configuration(count=2),best_of_sets='三局两胜 BO3'))
        match=view['stages'][0]['matches'][0];project=match['projects'][0];self.login()
        person=self.service.login(self.eid,'观众测试','1234')
        with self.service.store.connection(write=True) as conn:
            conn.execute('INSERT INTO er_guesses(id,event_id,person_id,kind,ref,pick,stake) VALUES(?,?,?,?,?,?,1)',
                         (identifier(),self.eid,person,'set',project['id']+':1',match['entry_a']))
        self.assertEqual(self.post('save_guess',{'kind':'project','project_id':project['id'],'pick':match['entry_b']}).status_code,200)
        records=self.service.view(self.eid,person)['guessing']['records']
        self.assertEqual({r['kind'] for r in records},{'set','project'})
        unit=self.service.view(self.eid,person)['stages'][0]['schedule_matches'][0]['projects'][0]['guess_units'][0]
        self.assertEqual(unit['pick'],match['entry_b'])
        self.assertEqual((unit['a_stake'],unit['b_stake']),(0,1),'legacy set picks are not merged into the overall pool')

    def test_unreleased_group_and_disabled_guesses_reject_direct_requests(self):
        view=self.create(configuration(count=2,team=True)); match=view['stages'][0]['matches'][0]
        self.login()
        payload={'kind':'set','project_id':match['projects'][0]['id'],'number':1,'pick':match['entry_a']}
        self.assertEqual(self.post('save_guess',payload).status_code,409)
        self.assertEqual(self.post('cancel_guess',{key:value for key,value in payload.items() if key!='pick'}).status_code,409)
        self.create(configuration(count=2,guess_enabled='不开设比赛竞猜'))
        self.login()
        self.assertEqual(self.post('save_guess',{'kind':'champion','pick':self.service.view(self.eid,admin=True)['entries'][0]['id']}).status_code,403)
        self.assertEqual(self.post('cancel_guess',{'kind':'champion'}).status_code,403)
