"""淘汰赛展示投影及循环赛积分界面回归；仅使用临时赛事。"""
import tempfile
import unittest
from pathlib import Path
from flask import Flask
from test_event_runtime import ROOT, configuration, stage_options, planning, options, fields
from event_runtime import EventService
from event_runtime.knockout_display import build


class KnockoutStandingsTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.service=EventService(Path(self.temp.name)/'standings.db')
        self.app=Flask(__name__,template_folder=str(ROOT/'frontend/templates'))
        self.app.secret_key='knockout-test'; self.app.testing=True
        from event_runtime.web import create_blueprint
        self.app.register_blueprint(create_blueprint(self.service,lambda:None))
        self.client=self.app.test_client()

    def create(self,config):
        self.eid=self.service.import_config(config,True)['event_id']; self.base='/events/'+self.eid
        self.ref=self.service.login(self.eid,'裁判甲','1234')
        self.publish(0)
        self.client.get(self.base+'/login')
        with self.client.session_transaction() as state: csrf=state['event_csrf']
        self.client.post(self.base+'/login',data={'csrf':csrf,'name':'观众甲','pin':'1234'})

    def view(self): return self.service.view(self.eid,admin=True)
    def publish(self,index):
        stage=self.view()['stages'][index]
        if stage['state']=='active': return
        for action in ('prepare_stage','publish_stage'):
            self.service.command(self.eid,action,{'stage_id':stage['id']},admin=True)
    def html(self): return self.client.get(self.base+'/standings').get_data(as_text=True)
    def finish(self,match,side='a'):
        for project in match['projects']:
            if project['state'] != 'pending': continue
            result=self.service.command(self.eid,'start_project',{'project_id':project['id'],'court':'测试场'},person_id=self.ref)
            while result.get('set_id'):
                sid=result['set_id']
                for _ in range(11): self.service.command(self.eid,'add_point',{'set_id':sid,'side':side},person_id=self.ref)
                result=self.service.command(self.eid,'finish_set',{'set_id':sid},person_id=self.ref)
    def finish_stage(self,index=0,reset=False):
        for _ in range(100):
            stage=self.view()['stages'][index]
            if stage['state']=='awaiting_draw':
                self.service.command(self.eid,'resolve_ties',{'stage_id':stage['id'],'order':stage['entries']},admin=True)
                continue
            ready=[m for m in stage['matches'] if m['state']=='ready']
            if not ready: return stage
            match=ready[0]
            self.finish(match,'b' if reset and match['purpose']=='final' else 'a')
        self.fail('Stage failed to finish')

    def test_round_robin_table_is_preserved_before_single_elimination_cards(self):
        config=stage_options(configuration(count=4,kinds=(planning.RR,planning.SE)),advancement_count=4)
        config=stage_options(config,index=1,third_place_match='增设三、四名决赛')
        self.create(config); self.finish_stage(); self.publish(1); stage=self.finish_stage(1)
        view=self.view(); self.assertIsNone(view['stages'][0]['knockout'])
        actual=view['stages'][0]['standings'][0]['rows']
        expected=[{key:value for key,value in row.items() if key!='group_rank'} for row in view['stages'][0]['results']['group_rows']]
        self.assertEqual(actual,expected)
        html=self.html(); first=html.split('id="stage-'+view['stages'][0]['id']+'"',1)[1].split('id="stage-'+stage['id']+'"',1)[0]
        second=html.split('id="stage-'+stage['id']+'"',1)[1].split('id="player-standings"',1)[0]
        self.assertIn('A组 · 阶段积分',first)
        for text in ('已赛场次','<th>胜</th>','<th>负</th>','<th>积分</th>','净胜分','出线'): self.assertIn(text,first)
        self.assertNotIn('data-knockout-stage',first)
        self.assertIn('data-knockout-stage',second); self.assertNotIn('阶段排名',second)
        for label in ('半决赛','决赛','季军赛'): self.assertIn(label,second)
        for text in ('阶段名次','class="knockout-places"','data-placement-rank=','可横向查看各轮对阵'): self.assertNotIn(text,second)
        self.assertIn('晋级对阵',second)
        self.assertNotIn('已出线',second)
        self.assertEqual([p['rank'] for p in stage['knockout']['places']],[1,2,3,4])
        self.assertEqual(sum(len(r['matches']) for lane in stage['knockout']['lanes'] for r in lane['rounds']),len(stage['matches']))

    def test_live_elimination_has_statuses_and_no_premature_medals_then_keeps_ties(self):
        self.create(stage_options(configuration(count=4),third_place_match=options.choices(fields.BY_CODE['third_place_match'])[1]))
        match=next(m for m in self.view()['stages'][0]['matches'] if m['state']=='ready')
        self.finish(match)
        stage=self.view()['stages'][0]
        self.assertEqual(stage['knockout']['places'],[])
        self.assertIn('已淘汰',[r['label'] for r in stage['knockout']['statuses']])
        # 赛中和完赛后均只展示签表；排名数据仍用于正式结果和导出。
        self.assertNotIn('名次尚未确定',self.html()); self.assertNotIn('knockout-progress',self.html())
        self.assertNotIn('data-placement-rank=',self.html())
        stage=self.finish_stage(); places=stage['knockout']['places']
        self.assertEqual([p['rank'] for p in places],[1,2,3,3])
        self.assertEqual([p['label'] for p in places[-2:]],['并列第3名','并列第3名'])
        for text in ('阶段名次','class="knockout-places"','data-placement-rank=','可横向查看各轮对阵'): self.assertNotIn(text,self.html())
        self.assertNotIn('季军赛',[r['label'] for lane in stage['knockout']['lanes'] for r in lane['rounds']])

    def test_final_placements_add_three_distinct_medal_icons(self):
        self.create(stage_options(configuration(count=4),third_place_match='增设三、四名决赛'))
        self.finish_stage()
        self.service.command(self.eid,'confirm_end',person_id=self.ref)
        html=self.html().split('id="results-body"',1)[1].split('id="end-confirm"',1)[0]
        for label,tone in (('金牌','gold'),('银牌','silver'),('铜牌','bronze')):
            self.assertEqual(html.count('aria-label="'+label+'"'),1)
            self.assertIn('placement-medal medal-'+tone,html)
        self.assertEqual(html.count('class="placement-medal '),3)

    def test_one_known_finalist_is_displayed_before_other_semifinal_finishes(self):
        self.create(configuration(count=4))
        stage=self.view()['stages'][0]
        first,second=[m for m in stage['matches'] if m['state']=='ready']
        self.finish(first,'b')
        stage=self.view()['stages'][0]
        source=next(m for m in stage['matches'] if m['id']==first['id'])
        final=next(m for m in stage['matches'] if m['purpose']=='final')
        card=next(m for lane in stage['knockout']['lanes'] for r in lane['rounds'] for m in r['matches'] if m['id']==final['id'])
        known=next(s for s in card['sides'] if s['source_id']==first['id'])
        unknown=next(s for s in card['sides'] if s['source_id']==second['id'])
        self.assertEqual(known['entry'],source['winner'])
        self.assertEqual(known['name'],self.view()['names'][source['winner']])
        self.assertEqual(unknown['name'],'待定');self.assertIsNone(unknown['entry'])
        self.assertEqual(final['state'],'waiting')
        self.assertFalse(any(p['start_available'] for p in final['projects']))
        winner_status=next(s for s in stage['knockout']['statuses'] if s['entry']==source['winner'])
        self.assertIn('决赛',winner_status['position']);self.assertEqual(winner_status['opponent'],'待定')
        fragment=self.html().split('id="knockout-match-'+final['id']+'"',1)[1].split('</article>',1)[0]
        self.assertIn('<strong>'+known['name']+'</strong>',fragment)
        self.assertEqual(fragment.count('<strong>待定</strong>'),1)
        before=stage
        self.html();self.assertEqual(self.view()['stages'][0],before)
        self.finish(second)
        final=next(m for m in self.view()['stages'][0]['matches'] if m['purpose']=='final')
        self.assertEqual(final['state'],'ready');self.assertTrue(final['entry_a']);self.assertTrue(final['entry_b'])

    def test_double_elimination_shows_winner_and_loser_slots_independently(self):
        self.create(configuration(count=4,kinds=(planning.DE,)))
        first=next(m for m in self.view()['stages'][0]['matches'] if m['state']=='ready')
        self.finish(first)
        stage=self.view()['stages'][0]
        finished=next(m for m in stage['matches'] if m['id']==first['id'])
        dependents=[m for lane in stage['knockout']['lanes'] for r in lane['rounds'] for m in r['matches']
                    if any(s['source_id']==first['id'] for s in m['sides'])]
        outcomes=set()
        for match in dependents:
            for side in match['sides']:
                if side['source_id']!=first['id']:continue
                outcomes.add(side['outcome'])
                self.assertEqual(side['entry'],finished[side['outcome']])
                self.assertEqual(side['name'],self.view()['names'][side['entry']])
            self.assertEqual(match['state'],'waiting')
        self.assertEqual(outcomes,{'winner','loser'})

    def test_double_elimination_has_actual_lanes_and_conditional_reset(self):
        for reset in (False,True):
            with self.subTest(reset=reset):
                self.create(stage_options(configuration(count=4,kinds=(planning.DE,)),grand_final_reset=options.choices(fields.BY_CODE['grand_final_reset'])[0]))
                stage=self.finish_stage(reset=reset); display=stage['knockout']
                self.assertTrue(display['double'])
                self.assertEqual([lane['key'] for lane in display['lanes']],['W','L','F'])
                finals=display['lanes'][-1]['rounds']
                self.assertEqual([r['label'] for r in finals],['总决赛','重置赛'])
                self.assertEqual(finals[-1]['matches'][0]['state_label'],'已结束' if reset else '无需重置')
                html=self.html()
                for text in ('胜者组','败者组','总决赛','重置赛'): self.assertIn(text,html)
                self.assertIn('knockout-source',html)
                self.assertEqual(display['places'][0]['entry'],stage['results']['rows'][0]['entry'])

    def test_qualifier_only_finish_never_invents_champion_or_ranks(self):
        config=stage_options(configuration(count=8,kinds=(planning.SE,planning.SE)),knockout_finish='剩余N名即结束并全部晋级',knockout_qualifiers=4)
        self.create(config); stage=self.finish_stage()
        self.assertTrue(stage['knockout']['qualifiers_only'])
        self.assertEqual(len(stage['knockout']['places']),4)
        self.assertTrue(all(p['rank'] is None and p['label']=='已晋级' for p in stage['knockout']['places']))
        self.assertNotIn('晋级者不排序',self.html()); self.assertNotIn('冠军</span>',self.html())
        self.assertNotIn('class="knockout-places"',self.html())

    def test_bracket_sizes_and_byes_follow_draw_and_unpublished_pairs_stay_hidden(self):
        self.create(configuration(count=6))
        stage=self.view()['stages'][0]; display=stage['knockout']
        self.assertEqual(len(display['lanes'][0]['rounds']),3)
        cards=[m for lane in display['lanes'] for r in lane['rounds'] for m in r['matches']]
        self.assertEqual(len(cards),len(stage['matches']))
        self.assertTrue(any(card['state_label']=='轮空晋级' for card in cards))
        self.assertTrue(any(side['name']=='轮空' for card in cards for side in card['sides']))
        self.assertFalse(any('lineup' in side for card in cards for side in card['sides']))
        # 新阶段在发布前不向普通账号提供签表。
        self.service.command(self.eid,'rollback_stage',{'stage_id':stage['id'],'reason':'测试','acknowledge':True},admin=True)
        api=self.client.get(self.base+'/api').json['stages'][0]
        self.assertEqual(api['knockout']['lanes'],[])
        self.assertNotIn('data-bracket-node',self.html())

    def test_score_projection_respects_scoring_scheme_without_mutating_stage(self):
        import copy
        self.create(configuration(count=2))
        stage=self.view()['stages'][0]; match=stage['matches'][0]
        sid=self.service.command(self.eid,'start_project',{'project_id':match['projects'][0]['id'],'court':'测试场'},person_id=self.ref)['set_id']
        self.service.command(self.eid,'add_point',{'set_id':sid,'side':'a'},person_id=self.ref)
        stage=self.view()['stages'][0]; before=copy.deepcopy(stage)
        display=build(stage,self.view()['names'])
        game=display['lanes'][0]['rounds'][0]['matches'][0]
        self.assertEqual(game['score_label'],'小局比分')
        self.assertEqual([side['score'] for side in game['sides']],[0,0])
        stage['rules'].update(scoring_scheme='追分制（多局累计总分定胜负）',base_step=7)
        display=build(stage,self.view()['names'],team=True)
        game=display['lanes'][0]['rounds'][0]['matches'][0]
        self.assertEqual(game['score_label'],'累计比分')
        self.assertEqual([side['score'] for side in game['sides']],[1,0])
        stage['rules']=before['rules']; self.assertEqual(stage,before)
