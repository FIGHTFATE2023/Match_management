"""跨页面的小局类型标识及卡片配色一致性；仅使用临时赛事。"""
import re
import tempfile
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path
from flask import Flask,session
from test_event_runtime import ROOT,configuration,stage_options,planning,options
from event_core.execution import project_slots
from event_runtime import EventService
from event_runtime.web import create_blueprint


class Badges(HTMLParser):
    def __init__(self):
        super().__init__();self.stack=[];self.badges=[]
    def handle_starttag(self,tag,attributes):
        attrs=dict(attributes)
        if 'game-event' in attrs.get('class','').split():
            parent=next((a for _,a in reversed(self.stack) if set(a.get('class','').split()) & {'game-card','project','referee-scoring'}),{})
            self.badges.append((attrs,parent))
        if tag not in {'input','br','hr','img','meta','link','source','wbr'}:self.stack.append((tag,attrs))
    def handle_endtag(self,tag):
        for index in range(len(self.stack)-1,-1,-1):
            if self.stack[index][0]==tag:
                del self.stack[index:];break


class GameTypeBadgeTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.service=EventService(Path(self.temp.name)/'badges.db')
        self.app=Flask(__name__,template_folder=str(ROOT/'frontend/templates'))
        self.app.secret_key='game-types-test';self.app.testing=True
        self.app.register_blueprint(create_blueprint(self.service,lambda:{'username':'admin','display_name':'管理员'} if session.get('test_admin') else None))
        self.client=self.app.test_client()

    def create(self,config):
        self.eid=self.service.import_config(config,True)['event_id'];self.base='/events/'+self.eid
        stage=self.service.view(self.eid,admin=True)['stages'][0]
        for action in ('prepare_stage','publish_stage'):self.service.command(self.eid,action,{'stage_id':stage['id']},admin=True)
        return self.service.view(self.eid,admin=True)

    def login(self,name):
        self.client.get(self.base+'/login')
        with self.client.session_transaction() as state:csrf=state['event_csrf']
        self.assertEqual(self.client.post(self.base+'/login',data={'csrf':csrf,'name':name,'pin':'1234'}).status_code,303)

    def check(self,url,colors):
        response=self.client.get(url);self.assertEqual(response.status_code,200)
        parsed=Badges();parsed.feed(response.get_data(as_text=True))
        self.assertTrue(parsed.badges)
        seen=Counter()
        for badge,parent in parsed.badges:
            kind=badge['data-game-kind'];seen[kind]+=1
            self.assertIn('--game-color:'+colors[kind],badge['style'])
            if parent:self.assertIn('--game-color:'+colors[kind],parent.get('style',''))
        self.assertEqual(set(seen),set(colors))
        return response.get_data(as_text=True)

    def test_solo_home_uses_same_badge_as_schedule(self):
        view=self.create(configuration(count=2));colors=view['schedule_colors']
        self.login('选手1')
        html=self.check(self.base+'/home',colors)
        self.assertIn('panel-head game-card-head',html)
        self.check(self.base+'/schedule',colors)

    def test_all_seven_types_share_colors_in_lineups_schedule_guess_and_referee(self):
        config=stage_options(configuration(count=2,team=True,kinds=(planning.RR,)),
            games=[{'type':kind} for kind in options.GAME_TYPES],**{'team_player_rules.max_appearances':0})
        view=self.create(config);colors=view['schedule_colors']
        self.assertEqual(len(set(colors.values())),len(options.GAME_TYPES))
        match=view['stages'][0]['matches'][0]
        for entry in view['entries']:
            assignments={}
            for project in match['projects']:
                chosen=[]
                for gender in project_slots(project['kind']):
                    member=next(m for m in entry['members'] if m['name'] not in chosen and (not gender or m['gender']==gender))
                    chosen.append(member['name'])
                assignments[str(project['sequence'])]=chosen
            self.service.command(self.eid,'save_lineup',{'match_id':match['id'],'entry_id':entry['id'],'assignments':assignments},admin=True)
            self.service.command(self.eid,'publish_lineup',{'match_id':match['id'],'entry_id':entry['id']},admin=True)
        self.login('队1甲');self.check(self.base+'/home',colors)
        self.check(self.base+'/schedule',colors);self.check(self.base+'/guess',colors)
        self.login('裁判甲');self.check(self.base+'/referee',colors)
        ref=self.service.login(self.eid,'裁判甲','1234')
        self.service.command(self.eid,'start_project',{'project_id':match['projects'][0]['id'],'court':'1号场'},person_id=ref)
        self.check(self.base+'/referee',colors);self.check(self.base+'/schedule',colors)
        with self.client.session_transaction() as state:state['test_admin']=True
        self.check('/admin/competitions/'+self.eid,colors)


if __name__=='__main__':unittest.main()
