"""冠军庆祝只跟随冻结结果，关闭偏好按赛事/人员/结果隔离。"""
import json
import tempfile
import unittest
from pathlib import Path
from flask import Flask
from test_event_runtime import ROOT, configuration
from event_runtime import EventService
from event_runtime.errors import EventError
from event_runtime.web import create_blueprint


class ChampionCelebrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.service=EventService(Path(self.temp.name)/'champion.db')
        self.app=Flask(__name__,template_folder=str(ROOT/'frontend/templates'))
        self.app.secret_key='champion-test'; self.app.testing=True
        self.app.register_blueprint(create_blueprint(self.service,lambda:None))
        self.client=self.app.test_client()

    def create(self,team=False,**overrides):
        self.eid=self.service.import_config(configuration(count=2,team=team,**overrides),True)['event_id']
        self.base='/events/'+self.eid
        self.ref=self.service.login(self.eid,'裁判甲','1234')
        return self.prepare(team)

    def prepare(self,team=False):
        stage=self.service.view(self.eid,admin=True)['stages'][0]
        for action in ('prepare_stage','publish_stage'):
            self.service.command(self.eid,action,{'stage_id':stage['id']},admin=True)
        view=self.service.view(self.eid,admin=True); match=view['stages'][0]['matches'][0]
        if team:
            entries={entry['id']:entry for entry in view['entries']}
            for eid in (match['entry_a'],match['entry_b']):
                self.service.command(self.eid,'save_lineup',{'match_id':match['id'],'entry_id':eid,'assignments':{'1':[entries[eid]['captain']]}},admin=True)
                self.service.command(self.eid,'publish_lineup',{'match_id':match['id'],'entry_id':eid},admin=True)
        return match

    def finish(self,match):
        sid=self.service.command(self.eid,'start_project',{'project_id':match['projects'][0]['id'],'court':'测试'},person_id=self.ref)['set_id']
        for _ in range(11): self.service.command(self.eid,'add_point',{'set_id':sid,'side':'a'},person_id=self.ref)
        self.service.command(self.eid,'finish_set',{'set_id':sid},person_id=self.ref)

    def confirm(self,person=None):
        return self.service.command(self.eid,'confirm_end',person_id=person or self.ref)

    def login(self,name='观众甲'):
        self.client.get(self.base+'/login')
        with self.client.session_transaction() as state: self.csrf=state['event_csrf']
        self.client.post(self.base+'/login',data={'csrf':self.csrf,'name':name,'pin':'1234'})

    def state(self): return self.client.get(self.base+'/celebration').json
    def dismiss(self,result): return self.client.post(self.base+'/celebration/dismiss',json={'csrf':self.csrf,'result':result})

    def test_champion_is_hidden_until_all_required_confirmations_and_is_global(self):
        match=self.create(end_confirm_count='2'); self.login()
        self.assertFalse(self.state()['finalized']); self.assertEqual(self.state()['champions'],[])
        self.finish(match); self.assertFalse(self.state()['finalized'])
        self.confirm(); self.assertFalse(self.state()['finalized'])
        other=self.service.login(self.eid,'裁判乙','1234'); self.confirm(other)
        state=self.state(); self.assertTrue(state['finalized']); self.assertFalse(state['dismissed'])
        self.assertFalse(state['is_team']); self.assertEqual(state['champions'][0]['id'],match['entry_a'])
        self.assertIn('2 位裁判确认完成',state['settlement'])
        for page in ('home','schedule','standings','guess'):
            html=self.client.get(self.base+'/'+page).get_data(as_text=True)
            self.assertIn('id="champion-dialog"',html)
            self.assertIn('champion.js',html)
        self.assertIn('重看冠军庆祝',self.client.get(self.base+'/standings').get_data(as_text=True))

    def test_team_roster_is_public_for_champion_only_and_text_follows_configuration(self):
        match=self.create(team=True,match_end_decider='由队长判定',end_confirm_count='2',guess_enabled='不开设比赛竞猜')
        self.finish(match)
        view=self.service.view(self.eid,admin=True); entries={e['id']:e for e in view['entries']}
        for eid in (match['entry_a'],match['entry_b']):
            captain=self.service.login(self.eid,entries[eid]['captain'],'1234'); self.confirm(captain)
        self.login(entries[match['entry_b']]['captain']); state=self.state()
        self.assertTrue(state['is_team'])
        self.assertEqual(state['champions'][0]['members'],[m['name'] for m in entries[match['entry_a']]['members']])
        self.assertIn('2 位队长确认完成',state['settlement']); self.assertNotIn('竞猜',state['settlement'])
        api=self.client.get(self.base+'/api').json
        self.assertEqual(next(e for e in api['entries'] if e['id']==match['entry_a'])['members'],[])
        self.assertEqual(api['celebration'],state)

    def test_dismiss_requires_login_csrf_and_current_result_and_keeps_frozen_scores(self):
        match=self.create(); self.finish(match); self.confirm()
        self.assertEqual(self.client.get(self.base+'/celebration').status_code,401)
        self.login(); current=self.state(); before=self.service.view(self.eid,admin=True)
        self.assertEqual(self.client.post(self.base+'/celebration/dismiss',json={'result':current['result']}).status_code,403)
        self.assertEqual(self.dismiss('wrong').status_code,400)
        self.assertEqual(self.dismiss('0'*64).status_code,409)
        self.assertEqual(self.dismiss(current['result']).status_code,200)
        self.assertEqual(self.dismiss(current['result']).status_code,200)
        self.assertTrue(self.state()['dismissed'])
        after=self.service.view(self.eid,admin=True)
        self.assertEqual(after['revision'],before['revision']); self.assertEqual(after['final'],before['final'])
        self.assertEqual(after['stages'],before['stages'])
        viewer=self.service.login(self.eid,'观众乙','1234')
        self.assertFalse(self.service.celebration(self.eid,viewer)['dismissed'])
        other=self.service.import_config(configuration(count=2),True)['event_id']
        with self.assertRaises(EventError) as caught:
            self.service.dismiss_celebration(other,viewer,current['result'])
        self.assertEqual(caught.exception.status,401)

    def test_rollback_clears_celebration_and_new_frozen_result_can_show_again(self):
        match=self.create(); self.finish(match); self.confirm(); self.login()
        previous=self.state(); self.assertEqual(self.dismiss(previous['result']).status_code,200)
        stage=self.service.view(self.eid,admin=True)['stages'][0]
        self.service.command(self.eid,'rollback_stage',{'stage_id':stage['id'],'reason':'测试回退','acknowledge':True},admin=True)
        self.assertFalse(self.state()['finalized']); self.assertEqual(self.state()['champions'],[])
        self.assertEqual(self.dismiss(previous['result']).status_code,409)
        match=self.prepare(); self.finish(match); self.confirm()
        current=self.state(); self.assertNotEqual(current['result'],previous['result']); self.assertFalse(current['dismissed'])

    def test_parallel_champions_are_taken_from_the_frozen_snapshot(self):
        from event_runtime import celebration
        from event_runtime.context import event_context
        match=self.create(); self.finish(match); self.confirm()
        with self.service.store.connection() as conn:
            event=event_context(conn,self.eid); final=json.loads(event['final_json'])
            final['placements']=[{'entry':eid,'rank':1} for eid in (match['entry_a'],match['entry_b'])]
            event['final_json']=json.dumps(final)
            state=celebration.state(conn,event)
        self.assertEqual({e['id'] for e in state['champions']},{match['entry_a'],match['entry_b']})

    def test_cancelled_event_never_announces_a_champion(self):
        self.create(); self.login()
        self.service.command(self.eid,'cancel_event',{'reason':'测试取消'},admin=True)
        self.assertFalse(self.state()['finalized']); self.assertEqual(self.state()['champions'],[])
