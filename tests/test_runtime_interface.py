"""身份首页、功能入口和未发布阵容的服务端可见性回归。"""
import tempfile
import unittest
from pathlib import Path
from flask import Flask, session
from test_event_runtime import ROOT, configuration
from event_runtime import EventService
from event_runtime.web import create_blueprint


class RuntimeInterfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / 'ui.db')
        self.eid = self.service.import_config(configuration(count=2, team=True), True)['event_id']
        self.stage = self.service.view(self.eid, admin=True)['stages'][0]['id']
        self.admin('prepare_stage', stage_id=self.stage)
        self.app = Flask(__name__, template_folder=str(ROOT / 'frontend/templates'))
        self.app.secret_key = 'ui-test'
        self.app.testing = True
        self.app.register_blueprint(create_blueprint(self.service, lambda: {'username':'admin','display_name':'管理员'} if session.get('test_admin') else None))
        self.client = self.app.test_client()
        self.base = '/events/' + self.eid

    def admin(self, action, **payload):
        return self.service.command(self.eid, action, payload, admin=True)

    def login(self, name):
        self.client.get(self.base + '/login')
        with self.client.session_transaction() as state:
            csrf = state['event_csrf']
        response = self.client.post(self.base + '/login', data={'csrf': csrf, 'name': name, 'pin': '1234'})
        self.assertEqual(response.status_code, 303)
        return csrf

    def test_all_published_ready_matches_are_on_each_referee_desk_without_assignment(self):
        from test_event_runtime import planning, stage_options
        config = stage_options(configuration(count=4, kinds=(planning.RR, planning.SE)), advancement_count=4)
        eid = self.service.import_config(config, True)['event_id']
        self.base = '/events/' + eid
        first = self.service.view(eid, admin=True)['stages'][0]
        self.service.command(eid, 'prepare_stage', {'stage_id':first['id']}, admin=True)
        self.login('裁判甲')
        self.assertNotIn('class="panel referee-match"', self.client.get(self.base+'/referee').get_data(as_text=True))
        self.service.command(eid, 'publish_stage', {'stage_id':first['id']}, admin=True)

        def check_desks(stage):
            ready = [m for m in stage['matches'] if m['state']=='ready']
            for name in ('裁判甲','裁判乙'):
                self.login(name)
                html = self.client.get(self.base+'/referee').get_data(as_text=True)
                self.assertEqual(html.count('class="panel referee-match"'), len(ready))
                for match in ready:
                    self.assertIn('id="match-'+match['id']+'"', html)
                    self.assertFalse(match['referee_id'])
                    self.assertIn('id="court-'+match['projects'][0]['id']+'"', html)
            with self.client.session_transaction() as state:
                state['test_admin'] = True
            admin_html = self.client.get('/admin/competitions/'+eid).get_data(as_text=True)
            self.assertNotIn('组织者移交裁判', admin_html)
            self.assertNotIn('/commands/transfer', admin_html)
            return ready

        first = self.service.view(eid, admin=True)['stages'][0]
        check_desks(first)
        order = {entry['id']:i for i,entry in enumerate(self.service.view(eid, admin=True)['entries'])}
        for match in first['matches']:
            self.service.command(eid, 'walkover', {'match_id':match['id'],
                'winner':min((match['entry_a'],match['entry_b']), key=order.get),'reason':'测试裁定'}, admin=True)
        second = self.service.view(eid, admin=True)['stages'][1]
        self.assertEqual(second['state'], 'active')
        ready = check_desks(second)
        referee = self.service.login(eid, '裁判乙', '1234')
        result = self.service.command(eid, 'start_project', {'project_id':ready[0]['projects'][0]['id'],
            'court':'2号场'}, person_id=referee)
        self.assertTrue(result['set_id'])
        self.assertEqual(self.service.view(eid, referee)['referee_active'][0]['project']['court'], '2号场')

    def test_draw_statistics_follow_stage_scoring_and_game_count(self):
        from test_event_runtime import planning, stage_options
        cases = [
            (2, '独立计分制（每局独立胜负）', True),
            (3, '独立计分制（每局独立胜负）', False),
            (2, '追分制（多局累计总分定胜负）', False),
        ]
        with self.client.session_transaction() as state:
            state['test_admin'] = True
        for count, scheme, expected in cases:
            with self.subTest(count=count, scheme=scheme):
                config = stage_options(configuration(count=2, team=True, kinds=(planning.RR,)),
                    games=[{'type':'无限制单打'}] * count, scoring_scheme=scheme,
                    ranking_method='国际级联（总积分→相互战绩→净胜局→净胜分→抽签）',
                    team_tie_policy='允许平局（仅循环赛）', points_draw=1, **{'team_player_rules.max_appearances':0})
                eid = self.service.import_config(config, True)['event_id']
                stage_id = self.service.view(eid, admin=True)['stages'][0]['id']
                for action in ('prepare_stage', 'publish_stage'):
                    self.service.command(eid, action, {'stage_id':stage_id}, admin=True)
                stage = self.service.view(eid, admin=True)['stages'][0]
                self.assertEqual(stage['show_draws'], expected)
                html = self.client.get('/admin/competitions/' + eid).get_data(as_text=True)
                self.assertEqual('<th>平</th>' in html, expected)
                self.assertEqual('循环赛平局积分' in html, expected)
                match = stage['matches'][0]
                self.service.command(eid, 'walkover', {'match_id':match['id'], 'winner':match['entry_a'], 'reason':'测试裁定'}, admin=True)
                self.base = '/events/' + eid
                self.login('观众甲')
                html = self.client.get(self.base + '/standings').get_data(as_text=True)
                self.assertEqual('<th>平</th>' in html, expected)

    def test_manual_draw_choices_wait_for_qualification_and_save_pairings(self):
        from werkzeug.datastructures import MultiDict
        from test_event_runtime import planning, stage_options
        config = stage_options(configuration(count=4, kinds=(planning.RR, planning.SE)),
            index=1, draw_method='组织者手动安排')
        eid = self.service.import_config(config, True)['event_id']
        stages = self.service.view(eid, admin=True)['stages']
        manage = '/admin/competitions/' + eid
        with self.client.session_transaction() as state:
            state['test_admin'] = True
        html = self.client.get(manage).get_data(as_text=True)
        next_stage = html.split('id="stage-' + stages[1]['id'] + '"', 1)[1]
        self.assertIn('请先完成上一阶段并解决同分排名', next_stage)
        self.assertNotIn('name="slot_entry"', next_stage)
        self.assertNotIn('name="slots"', html)
        for action in ('prepare_stage', 'publish_stage'):
            self.service.command(eid, action, {'stage_id':stages[0]['id']}, admin=True)
        first = self.service.view(eid, admin=True)['stages'][0]
        for match in first['matches']:
            self.service.command(eid, 'walkover', {'match_id':match['id'], 'winner':match['entry_a'], 'reason':'测试裁定'}, admin=True)
        first = self.service.view(eid, admin=True)['stages'][0]
        if first['state'] == 'awaiting_draw':
            self.service.command(eid, 'resolve_ties', {'stage_id':first['id'], 'order':first['entries']}, admin=True)
        view = self.service.view(eid, admin=True)
        qualified = view['stages'][0]['results']['qualified']
        candidates = view['stages'][1]['preparation_entries']
        self.assertEqual([entry['id'] for entry in candidates], qualified)
        self.assertTrue(all(entry['source'].startswith('A组第') for entry in candidates))
        html = self.client.get(manage).get_data(as_text=True)
        planner = html.split('data-draw-planner', 1)[1].split('</form>', 1)[0]
        self.assertEqual(planner.count('name="slot_entry"'), 4)
        self.assertIn('第1场', planner)
        self.assertIn('第2场', planner)
        self.assertIn('轮空', planner)
        for entry in view['entries']:
            self.assertEqual('value="' + entry['id'] + '"' in planner, entry['id'] in qualified)
        with self.client.session_transaction() as state:
            csrf = state['event_admin_csrf']
        def submit(choices, request_id):
            return self.client.post(manage + '/commands/prepare_stage', data=MultiDict([
                ('csrf', csrf), ('request_id', request_id), ('stage_id', stages[1]['id']),
                *[('slot_entry', choice) for choice in choices]]))
        submit([qualified[0], '', qualified[1], '__bye__'], 'incomplete-draw')
        self.assertEqual(self.service.view(eid, admin=True)['stages'][1]['state'], 'pending')
        submit([qualified[0], qualified[0], qualified[1], '__bye__'], 'duplicate-draw')
        self.assertEqual(self.service.view(eid, admin=True)['stages'][1]['state'], 'pending')
        response = submit([qualified[0], '__bye__', qualified[1], '__bye__'], 'valid-draw')
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.location.endswith('#stage-' + stages[1]['id']))
        saved = self.service.view(eid, admin=True)['stages'][1]
        self.assertEqual(saved['draw']['slots'], [qualified[0], None, qualified[1], None])
        self.assertEqual(saved['state'], 'prepared')
        self.service.command(eid, 'rollback_stage', {'stage_id':stages[0]['id'], 'reason':'测试回退', 'acknowledge':True}, admin=True)
        html = self.client.get(manage).get_data(as_text=True)
        self.assertNotIn('name="slot_entry"', html)

    def test_prepared_stage_keeps_editable_plan_beside_publish(self):
        from test_event_runtime import planning, stage_options
        config = stage_options(configuration(count=4, kinds=(planning.SE,)), draw_method='组织者手动安排')
        eid = self.service.import_config(config, True)['event_id']
        view = self.service.view(eid, admin=True)
        stage_id = view['stages'][0]['id']
        entries = [entry['id'] for entry in view['entries']]
        self.service.command(eid, 'prepare_stage', {'stage_id': stage_id, 'slots': entries}, admin=True)
        self.assertEqual(self.service.view(eid, admin=True)['stages'][0]['state'], 'prepared')
        with self.client.session_transaction() as state:
            state['test_admin'] = True
        html = self.client.get('/admin/competitions/' + eid).get_data(as_text=True)
        # 发布前同时保留可修改的编排表单与发布按钮
        self.assertIn('调整本阶段编排', html)
        self.assertIn('保存调整后的编排', html)
        self.assertIn('发布本阶段赛程', html)
        planner = html.split('data-draw-planner', 1)[1].split('</form>', 1)[0]
        self.assertEqual(planner.count('name="slot_entry"'), 4)
        self.assertEqual(planner.count(' selected>'), 4)
        self.service.command(eid, 'publish_stage', {'stage_id': stage_id}, admin=True)
        html = self.client.get('/admin/competitions/' + eid).get_data(as_text=True)
        self.assertNotIn('name="slot_entry"', html)
        self.assertNotIn('发布本阶段赛程', html)

    def test_unpublished_stage_and_opponent_drafts_are_hidden_in_api(self):
        self.assertEqual(self.client.get(self.base + '/api').status_code, 401)
        self.login('观众甲')
        self.assertEqual(self.client.get(self.base + '/api').json['stages'][0]['matches'], [])
        self.admin('publish_stage', stage_id=self.stage)
        view = self.service.view(self.eid, admin=True)
        match = view['stages'][0]['matches'][0]
        entries = {entry['id']: entry for entry in view['entries']}
        for side in ('a', 'b'):
            entry = entries[match['entry_' + side]]
            self.admin('save_lineup', match_id=match['id'], entry_id=entry['id'], assignments={'1': [entry['captain']]})
        self.login(entries[match['entry_a']]['captain'])
        project = self.client.get(self.base + '/api').json['stages'][0]['matches'][0]['projects'][0]
        self.assertTrue(project['lineup_a'])
        self.assertEqual(project['lineup_b'], [])
        self.admin('publish_lineup', match_id=match['id'], entry_id=match['entry_b'])
        self.assertEqual(self.client.get(self.base + '/api').json['stages'][0]['matches'][0]['projects'][0]['lineup_b'], [])
        self.admin('publish_lineup', match_id=match['id'], entry_id=match['entry_a'])
        self.assertTrue(self.client.get(self.base + '/api').json['stages'][0]['matches'][0]['projects'][0]['lineup_b'])

    def test_home_roles_and_function_pages(self):
        login_html = self.client.get(self.base + '/login').get_data(as_text=True)
        self.assertIn('返回赛事列表', login_html)
        self.admin('publish_stage', stage_id=self.stage)
        self.login('观众乙')
        html = self.client.get(self.base).get_data(as_text=True)
        self.assertNotIn('>赛事列表</a>', html)
        self.assertIn('运行回归 · 比赛管理系统', html)
        self.assertIn('队1乙', html)
        self.assertIn('队2乙', html)
        self.assertNotIn('>裁判台</a>', html)
        self.login('队1甲')
        html = self.client.get(self.base).get_data(as_text=True)
        self.assertIn('队1 · 队长', html)
        self.assertIn('data-team-home', html)
        self.assertNotIn('id="runtime-update"', html)
        self.assertIn('队1乙', html)
        self.assertNotIn('队2乙', html)
        self.assertIn('保存出场安排', html)
        self.assertNotIn('生成并保存本阶段编排', html)
        self.login('队1乙')
        html = self.client.get(self.base).get_data(as_text=True)
        self.assertIn('队1 · 队员', html)
        self.assertNotIn('保存出场安排', html)
        for page in ('home', 'schedule', 'guess', 'standings'):
            self.assertEqual(self.client.get(self.base + '/' + page).status_code, 200)
        self.assertEqual(self.client.get(self.base + '/referee').status_code, 403)
        self.assertNotIn('class="matches"', self.client.get(self.base + '/standings').get_data(as_text=True))
        csrf = self.login('裁判甲')
        html = self.client.get(self.base + '/referee').get_data(as_text=True)
        self.assertIn('确认开始', html)
        self.assertIn('场地序号', html)
        self.assertNotIn('接管本场并保存场地', html)
        match = self.service.view(self.eid, admin=True)['stages'][0]['matches'][0]
        response = self.client.post(self.base + '/commands/claim', data={'csrf': csrf, 'request_id': 'claim-ui', 'match_id': match['id'], 'court': '1号场', 'return_page': 'referee'})
        self.assertIn('/referee#match-', response.location)
        with self.client.session_transaction() as state:
            state['test_admin'] = True
            state['event_person_mode'] = False
        self.assertNotIn('操作与回退归档', self.client.get(self.base).get_data(as_text=True))
        self.assertIn('操作与回退归档', self.client.get('/admin/competitions/' + self.eid).get_data(as_text=True))

    def test_lineup_feedback_lists_players_and_retains_submitted_choices(self):
        from html.parser import HTMLParser
        from test_event_runtime import stage_options
        class Choices(HTMLParser):
            def __init__(self):
                super().__init__(); self.current = None; self.values = {}; self.alert = False; self.in_card = False
            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == 'select': self.current = attrs.get('name')
                if tag == 'option' and self.current and 'selected' in attrs:
                    self.values.setdefault(self.current, []).append(attrs['value'])
            def handle_endtag(self, tag):
                if tag == 'select': self.current = None
        config = configuration(count=2, team=True)
        for unit in config['event']['participants']['units']:
            unit['all_members'].extend([{'name':unit['name']+'戊','gender':'男'}, {'name':unit['name']+'己','gender':'女'}])
        config = stage_options(config, games=[{'type':'无限制单打'}]*5, **{'team_player_rules.max_appearances':1})
        eid = self.service.import_config(config, True)['event_id']
        stage = self.service.view(eid, admin=True)['stages'][0]['id']
        self.service.command(eid, 'prepare_stage', {'stage_id':stage}, admin=True)
        self.service.command(eid, 'publish_stage', {'stage_id':stage}, admin=True)
        view = self.service.view(eid, admin=True)
        match = view['stages'][0]['matches'][0]
        entry = next(e for e in view['entries'] if e['id']==match['entry_a'])
        names = [m['name'] for m in entry['members']]
        saved = {str(i+1):[name] for i,name in enumerate(names[:5])}
        self.service.command(eid, 'save_lineup', {'match_id':match['id'],'entry_id':entry['id'],'assignments':saved}, admin=True)
        self.base='/events/'+eid
        csrf=self.login(entry['captain'])
        invalid={'1':[names[0]],'2':[names[0]],'3':[names[1]],'4':[names[1]],'5':[names[5]]}
        payload={'match_id':match['id'],'entry_id':entry['id'],'assignments':invalid}
        response=self.client.post(self.base+'/commands/save_lineup',json={'csrf':csrf,'request_id':'invalid-json','payload':payload})
        self.assertEqual(response.status_code,409)
        self.assertEqual(len(response.json['issues']),2)
        for name in names[:2]: self.assertIn(name+'：本场已安排2次',response.json['error'])
        self.assertIn('最多1次',response.json['error'])
        self.assertIn('第1、2项',response.json['error'])
        form={'csrf':csrf,'request_id':'invalid-form','match_id':match['id'],'entry_id':entry['id'],'return_page':'home'}
        form.update({'lineup_'+number:value for number,value in invalid.items()})
        response=self.client.post(self.base+'/commands/save_lineup',data=form)
        self.assertEqual(response.status_code,409)
        html=response.get_data(as_text=True)
        card=html.index('data-lineup-card')
        self.assertLess(card,html.index(names[0]+'：本场已安排2次'))
        self.assertLess(html.index(names[0]+'：本场已安排2次'),html.index('class="panel-head"',card))
        self.assertIn('本次填写已保留',html)
        selected=Choices(); selected.feed(html)
        for number,value in invalid.items(): self.assertEqual(selected.values['lineup_'+number],value)
        persisted=self.service.view(eid,admin=True)['stages'][0]['matches'][0]['projects']
        self.assertEqual([p['lineup_a'] for p in persisted],list(saved.values()))
        corrected={**invalid,'2':[names[2]],'4':[names[3]]}
        response=self.client.post(self.base+'/commands/save_lineup',json={'csrf':csrf,'request_id':'corrected','payload':{**payload,'assignments':corrected}})
        self.assertEqual(response.status_code,200)
        persisted=self.service.view(eid,admin=True)['stages'][0]['matches'][0]['projects']
        self.assertEqual([p['lineup_a'] for p in persisted],list(corrected.values()))

    def test_published_lineup_is_readonly_until_captain_retracts_it(self):
        from event_runtime.errors import EventError
        self.admin('publish_stage',stage_id=self.stage)
        view=self.service.view(self.eid,admin=True)
        match=view['stages'][0]['matches'][0]
        entries={e['id']:e for e in view['entries']}
        own=entries[match['entry_a']]
        other=entries[match['entry_b']]
        for entry in (own,other):
            self.admin('save_lineup',match_id=match['id'],entry_id=entry['id'],assignments={'1':[entry['captain']]})
        self.admin('publish_lineup',match_id=match['id'],entry_id=other['id'])
        csrf=self.login(own['captain'])
        count=0
        def submit(action,**extra):
            nonlocal count
            count+=1
            return self.client.post(self.base+'/commands/'+action,json={'csrf':csrf,'request_id':'publication-'+str(count),
                'payload':{'match_id':match['id'],'entry_id':own['id'],**extra}})
        self.assertEqual(submit('publish_lineup').status_code,200)
        html=self.client.get(self.base).get_data(as_text=True)
        self.assertNotIn('保存出场安排',html)
        self.assertNotIn('name="lineup_1"',html)
        self.assertIn('撤回本队发布',html)
        self.assertIn('data-lineup-form',html)
        response=submit('save_lineup',assignments={'1':[own['captain']]})
        self.assertEqual(response.status_code,409)
        self.assertIn('先撤回本队发布',response.json['error'])
        for name in (other['captain'],next(m['name'] for m in own['members'] if m['name']!=own['captain'])):
            outsider=self.service.login(self.eid,name,'1234')
            with self.assertRaises(EventError) as caught:
                self.service.command(self.eid,'unpublish_lineup',{'match_id':match['id'],'entry_id':own['id']},person_id=outsider)
            self.assertEqual(caught.exception.status,403)
        self.assertEqual(submit('unpublish_lineup').status_code,200)
        latest=self.service.view(self.eid,admin=True)['stages'][0]['matches'][0]
        self.assertEqual(latest['published'],[other['id']])
        self.assertEqual(latest['projects'][0]['lineup_a'],[own['captain']])
        self.assertEqual(latest['projects'][0]['lineup_b'],[other['captain']])
        html=self.client.get(self.base).get_data(as_text=True)
        self.assertIn('保存出场安排',html)
        self.assertIn('name="lineup_1"',html)
        self.assertNotIn('撤回本队发布',html)
        replacement=next(m['name'] for m in own['members'] if m['name']!=own['captain'])
        self.assertEqual(submit('save_lineup',assignments={'1':[replacement]}).status_code,200)
        self.assertEqual(submit('publish_lineup').status_code,200)
        self.assertNotIn('name="lineup_1"',self.client.get(self.base).get_data(as_text=True))
        self.assertIn('unpublish_lineup',[record['action'] for record in self.service.audit_records(self.eid)])

    def test_schedule_categories_follow_all_configured_stages(self):
        import re
        from test_event_runtime import planning, stage_options
        config = stage_options(
            configuration(count=4, team=True, kinds=(planning.RR, planning.SE)),
            games=[{'type':'混合双打'}, {'type':'男子单打'}],
            team_tie_policy='加赛指定项目', team_tiebreak_event='女子单打',
            **{'team_player_rules.max_appearances':0})
        config = stage_options(config, index=1,
            games=[{'type':'女子双打'}, {'type':'混合双打'}, {'type':'无限制单打'}],
            **{'team_player_rules.max_appearances':0})
        expected = ['混合双打', '男子单打', '女子单打', '女子双打', '无限制单打']

        def assert_categories(eid, categories):
            view = self.service.view(eid, admin=True)
            self.assertEqual(view['schedule_kinds'], categories)
            self.base = '/events/' + eid
            self.login('观众甲')
            html = self.client.get(self.base + '/schedule').get_data(as_text=True)
            category_group = html.split('data-filter="event"', 1)[1].split('</div>', 1)[0]
            self.assertEqual(re.findall(r'<input[^>]*value="([^"]+)"', category_group), categories)
            return view

        eid = self.service.import_config(config, True)['event_id']
        view = assert_categories(eid, expected)
        self.assertTrue(all(not stage['matches'] for stage in view['stages']))
        first_stage = view['stages'][0]['id']
        for action in ('prepare_stage', 'publish_stage'):
            self.service.command(eid, action, {'stage_id':first_stage}, admin=True)
        view = assert_categories(eid, expected)
        self.assertTrue(view['stages'][0]['matches'])
        self.assertFalse(view['stages'][1]['matches'])

        # 另一场单人赛只显示自身项目，不继承团体赛或加赛的类别。
        solo_id = self.service.import_config(configuration(count=4), True)['event_id']
        assert_categories(solo_id, ['无限制单打'])

    def test_schedule_releases_each_match_and_only_hides_retracted_match(self):
        from test_event_runtime import planning, stage_options
        config = stage_options(configuration(count=6, team=True, kinds=(planning.RR,)),
            grouping_method='指定组数', group_count=2, group_assignment='组织者手动分组')
        eid = self.service.import_config(config, True)['event_id']
        view = self.service.view(eid, admin=True)
        entries = {entry['name']:entry for entry in view['entries']}
        stage = view['stages'][0]['id']
        members = {'A':['队1','队2','队3'], 'B':['队4','队5','队6']}
        self.service.command(eid, 'prepare_stage', {'stage_id':stage,
            'groups':{key:[entries[name]['id'] for name in names] for key,names in members.items()}}, admin=True)
        self.service.command(eid, 'publish_stage', {'stage_id':stage}, admin=True)
        matches = self.service.view(eid, admin=True)['stages'][0]['matches']
        missing = []
        for match in matches:
            for entry_id in (match['entry_a'], match['entry_b']):
                entry = next(entry for entry in entries.values() if entry['id'] == entry_id)
                self.service.command(eid, 'save_lineup', {'match_id':match['id'], 'entry_id':entry_id,
                    'assignments':{'1':[entry['members'][1]['name']]}}, admin=True)
                if entry['name'] == '队5' or (entry['name'] == '队3' and entries['队2']['id'] in (match['entry_a'], match['entry_b'])):
                    missing.append((match, entry_id))
                else:
                    self.service.command(eid, 'publish_lineup', {'match_id':match['id'], 'entry_id':entry_id}, admin=True)
        self.base = '/events/' + eid
        csrf = self.login('队1甲')

        def schedule():
            response = self.client.get(self.base + '/schedule')
            self.assertEqual(response.status_code, 200)
            return response.get_data(as_text=True)

        def projected():
            return self.client.get(self.base + '/api').json['stages'][0]

        html = schedule()
        self.assertEqual(html.count('data-schedule-group data-group='), 2)
        self.assertEqual(html.count('class="group-publications"'), 2)
        self.assertEqual(html.count('data-schedule-match '), 3)
        self.assertEqual(html.count('等待发布 · 2/3队'), 2)
        self.assertIn('1/2场已发布', html)
        self.assertIn('0/2场已发布', html)
        self.assertNotIn('本阶段赛程尚未发布', html)
        self.assertEqual(len(projected()['schedule_matches']), 3)
        for group, expected in zip(projected()['schedule_groups'], (2,1)):
            self.assertFalse(group['complete'])
            self.assertEqual(len(group['matches']), expected)
        self.assertNotIn('队5乙', html)
        for number in (1,2,3,4,6): self.assertIn('队%d乙' % number, html)

        def publish(item):
            match, entry_id = item
            self.service.command(eid, 'publish_lineup', {'match_id':match['id'], 'entry_id':entry_id}, admin=True)

        publish(missing[0])
        html = schedule()
        self.assertEqual(html.count('data-schedule-match '), 4)
        self.assertEqual(html.count('class="group-publications"'), 1)
        self.assertNotIn('发布完成 ·', html)
        self.assertEqual(html.count('class="badge group-waiting"'), 1)
        for number in range(1,4): self.assertIn('队%d乙' % number, html)
        self.assertNotIn('队5乙', html)
        groups = projected()['schedule_groups']
        self.assertTrue(groups[0]['complete']); self.assertFalse(groups[1]['complete'])
        self.assertEqual(len(groups[0]['matches']), 3); self.assertEqual(len(groups[1]['matches']), 1)
        self.assertEqual(len(projected()['schedule_matches']), 4)

        own_match = next(match for match in matches if entries['队1']['id'] in (match['entry_a'], match['entry_b']))
        before_retraction = next(match for match in self.service.view(eid,admin=True)['stages'][0]['matches'] if match['id'] == own_match['id'])
        response = self.client.post(self.base + '/commands/unpublish_lineup', json={'csrf':csrf,
            'request_id':'retract-group', 'payload':{'match_id':own_match['id'], 'entry_id':entries['队1']['id']}})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(schedule().count('data-schedule-match '), 3)
        self.assertNotIn(own_match['id'], {m['id'] for m in projected()['schedule_matches']})
        self.assertEqual(len(projected()['schedule_matches']), 3)
        saved = next(match for match in self.service.view(eid,admin=True)['stages'][0]['matches'] if match['id'] == own_match['id'])
        self.assertEqual(saved['projects'][0]['lineup_a'], before_retraction['projects'][0]['lineup_a'])
        self.assertEqual(saved['projects'][0]['lineup_b'], before_retraction['projects'][0]['lineup_b'])

        publish((own_match, entries['队1']['id']))
        for item in missing[1:]: publish(item)
        html = schedule()
        self.assertEqual(html.count('data-schedule-match '), 6)
        self.assertNotIn('class="group-publications"', html)
        self.assertEqual(html.count(' data-group-toggle'), 2)
        self.assertIn('aria-controls="filter-extra" aria-label="展开高级筛选"', html)
        self.assertIn('id="filter-extra" hidden', html)
        self.assertNotIn('发布完成 ·', html)
        self.assertNotIn('class="badge group-waiting"', html)
        self.assertNotIn('id="runtime-update"', html)
        self.assertIn('data-filter="team"', html); self.assertIn('data-filter="event"', html)
        self.login('观众甲')
        self.assertEqual(schedule().count('data-schedule-match '), 6)

    def test_group_withdrawal_preserves_started_games_and_other_groups(self):
        from test_event_runtime import planning, stage_options
        from event_runtime.errors import EventError
        config = stage_options(configuration(count=6, team=True, kinds=(planning.RR,)),
            grouping_method='指定组数', group_count=2, group_assignment='组织者手动分组',
            games=[{'type':'无限制单打'}]*3, scoring_scheme='追分制（多局累计总分定胜负）',
            base_step=3, switch_offset=2, guess_step=2,
            **{'team_player_rules.max_appearances':0, 'team_player_rules.order_change_by':'由队长修改'})
        eid = self.service.import_config(config, True)['event_id']
        view = self.service.view(eid, admin=True)
        entries = {entry['name']:entry for entry in view['entries']}
        stage = view['stages'][0]['id']

        def command(action, **payload):
            return self.service.command(eid, action, payload, admin=True)

        command('prepare_stage', stage_id=stage, groups={
            'A':[entries['队%d' % i]['id'] for i in range(1,4)],
            'B':[entries['队%d' % i]['id'] for i in range(4,7)]})
        command('publish_stage', stage_id=stage)
        matches = self.service.view(eid, admin=True)['stages'][0]['matches']
        by_id = {entry['id']:entry for entry in entries.values()}
        for match in matches:
            for entry_id in (match['entry_a'], match['entry_b']):
                command('save_lineup', match_id=match['id'], entry_id=entry_id,
                    assignments={str(i):[by_id[entry_id]['captain']] for i in range(1,4)})
                command('publish_lineup', match_id=match['id'], entry_id=entry_id)
        ref = self.service.login(eid, '裁判甲', '1234')

        def referee(action, **payload):
            return self.service.command(eid, action, payload, person_id=ref)

        completed, running, waiting = [match for match in matches if match['bracket'] == 'A']
        referee('claim', match_id=completed['id'], court='1号场')
        for project in completed['projects']:
            sid = referee('start_project', project_id=project['id'])['set_id']
            for _ in range(3):
                referee('add_point', set_id=sid, side='a')
            referee('finish_set', set_id=sid)
        referee('claim', match_id=running['id'], court='2号场')
        sid = referee('start_project', project_id=running['projects'][0]['id'])['set_id']
        for _ in range(3):
            referee('add_point', set_id=sid, side='a')
        referee('finish_set', set_id=sid)
        active_sid = referee('start_project', project_id=running['projects'][1]['id'])['set_id']
        referee('add_point', set_id=active_sid, side='b')
        own = by_id[running['entry_a']]
        self.base = '/events/' + eid
        csrf = self.login(own['captain'])

        def projected():
            return self.client.get(self.base + '/api').json['stages'][0]['schedule_groups']

        before = projected()
        self.assertTrue(all(group['complete'] for group in before))
        response = self.client.post(self.base + '/commands/unpublish_lineup', json={
            'csrf':csrf, 'request_id':'withdraw-started-group',
            'payload':{'match_id':running['id'], 'entry_id':own['id']}})
        self.assertEqual(response.status_code, 200)
        after = projected()
        self.assertFalse(after[0]['complete'])
        self.assertEqual(after[1], before[1])
        self.assertEqual({match['id'] for match in after[0]['matches']}, {completed['id'], running['id'], waiting['id']})
        protected = next(match for match in after[0]['matches'] if match['id'] == running['id'])
        self.assertEqual([p['state'] for p in protected['projects']], ['finished','running'])
        self.assertTrue(all(p['lineups_public'] for p in protected['projects']))
        html = self.client.get(self.base + '/schedule').get_data(as_text=True)
        self.assertEqual(html.count('data-schedule-match '), 6)
        self.assertIn('data-match-id="' + completed['id'] + '"', html)
        self.assertIn('data-match-id="' + waiting['id'] + '"', html)
        self.assertIn('class="group-publications"', html)
        self.assertIn('正在进行的对局保留', html)

        captain = self.service.login(eid, own['captain'], '1234')
        payload = {'match_id':running['id'], 'entry_id':own['id']}
        replacement = own['members'][1]['name']
        # 即使管理员也不能改动已结束/进行中的项目。
        for sequence in ('1', '2'):
            for identity in ({'person_id':captain}, {'admin':True}):
                with self.assertRaisesRegex(EventError, '已经开赛'):
                    self.service.command(eid, 'save_lineup', {**payload,
                        'assignments':{'3':[replacement], sequence:[replacement]}}, **identity)
        self.service.command(eid, 'save_lineup', {**payload,
            'assignments':{'3':[replacement]}}, person_id=captain)
        self.assertEqual(projected(), after)
        self.assertNotIn(replacement, self.client.get(self.base + '/schedule').get_data(as_text=True))
        # 撤回发布不妨碍裁判继续记录当前小局，未开赛项目仍不得启动。
        referee('add_point', set_id=active_sid, side='a')
        with self.assertRaises(EventError):
            referee('start_project', project_id=running['projects'][2]['id'])
        self.service.command(eid, 'publish_lineup', payload, person_id=captain)
        restored = projected()
        self.assertTrue(all(group['complete'] for group in restored))
        self.assertEqual(restored[1], before[1])
        self.assertEqual(len(restored[0]['matches']), 3)
        latest = next(match for match in restored[0]['matches'] if match['id'] == running['id'])
        self.assertEqual([p['lineup_a'] for p in latest['projects']],
            [[own['captain']], [own['captain']], [replacement]])
        self.assertEqual(latest['projects'][0], protected['projects'][0])
        self.assertEqual(latest['projects'][1]['sets'][0]['score_a'], 4)
        finished_before = next(match for match in before[0]['matches'] if match['id'] == completed['id'])
        finished_after = next(match for match in restored[0]['matches'] if match['id'] == completed['id'])
        self.assertEqual(finished_after, finished_before)
        self.login('观众甲')
        self.assertEqual(projected(), restored)

    def test_schedule_adapts_to_configured_modes_and_group_sizes(self):
        from test_event_runtime import planning, stage_options
        cases = [
            (True, 5, planning.RR, {'grouping_method':'指定组数', 'group_count':2}),
            (True, 8, planning.RR, {'grouping_method':'指定每组队伍数量（自动计算组数）', 'players_per_group':3}),
            (True, 12, planning.RR, {'grouping_method':'指定组数', 'group_count':6}),
            (False, 12, planning.RR, {'grouping_method':'指定组数', 'group_count':6}),
            (False, 7, planning.RR, {'grouping_method':'指定每组人数（自动计算组数）', 'players_per_group':3}),
            (True, 4, planning.RR, {'grouping_method':'指定组数', 'group_count':1}),
            (False, 4, planning.SE, {}),
            (True, 4, planning.DE, {}),
        ]
        for team, count, kind, settings in cases:
            with self.subTest(team=team, count=count, kind=kind, settings=settings):
                config = stage_options(configuration(count=count, team=team, kinds=(kind,)),
                    **({'group_assignment':'随机均匀分组'} if kind == planning.RR else {}), **settings)
                eid = self.service.import_config(config, True)['event_id']
                stage_id = self.service.view(eid, admin=True)['stages'][0]['id']
                for action in ('prepare_stage', 'publish_stage'):
                    self.service.command(eid, action, {'stage_id':stage_id}, admin=True)
                view = self.service.view(eid, admin=True)
                stage = view['stages'][0]
                self.assertEqual(view['is_team_event'], team)
                self.base = '/events/' + eid
                self.login('观众甲')
                html = self.client.get(self.base + '/schedule').get_data(as_text=True)
                self.assertIn('搜索队员姓名、队伍或类别' if team else '搜索选手姓名或类别', html)
                if kind != planning.RR:
                    self.assertEqual(stage['schedule_groups'], [])
                    self.assertEqual(view['schedule_group_filters'], [])
                    self.assertEqual(len(stage['schedule_matches']), len(stage['matches']))
                    self.assertEqual(html.count('data-schedule-match '), len(stage['matches']))
                    continue
                rules = stage['rules']
                expected_count = rules['group_count'] if rules['grouping_method'] == '指定组数' else (count + rules['players_per_group'] - 1) // rules['players_per_group']
                self.assertEqual(len(stage['schedule_groups']), expected_count)
                self.assertEqual(len(view['schedule_group_filters']), expected_count if expected_count > 1 else 0)
                self.assertEqual('id="group-filter-row" hidden' in html, expected_count == 1)
                self.assertIn('class="panel-head sticky-group"', html)
                self.assertIn('aria-label="返回顶部"', html)
                self.assertEqual(html.count('data-schedule-group data-group='), expected_count)
                for group in stage['schedule_groups']:
                    members = stage['groups'][group['key']]
                    self.assertEqual([entry['id'] for entry in group['teams']], members)
                    self.assertEqual(group['match_count'], len(members) * (len(members)-1) // 2)
                    self.assertTrue(all(entry['total'] == len(members)-1 for entry in group['teams']))
                    self.assertEqual(group['complete'], not team)
                    self.assertEqual(len(group['matches']), 0 if team else group['match_count'])
                    for match in group['matches']:
                        self.assertEqual(match['bracket_label'], group['label'])
                        self.assertEqual(match['group_id'], group['id'])
                if not team:
                    self.assertNotIn('场已发布', html)
                    self.assertNotIn('待完成发布', html)
                    self.assertIn('人参赛', html)
                else:
                    self.assertNotIn('data-schedule-match ', html)

    def test_group_progress_keeps_published_results_and_exempts_adjudicated_matches(self):
        from test_event_runtime import planning
        eid = self.service.import_config(configuration(count=3, team=True, kinds=(planning.RR,)), True)['event_id']
        stage_id = self.service.view(eid, admin=True)['stages'][0]['id']
        for action in ('prepare_stage', 'publish_stage'):
            self.service.command(eid, action, {'stage_id':stage_id}, admin=True)
        stage = self.service.view(eid, admin=True)['stages'][0]
        entries = {entry['id']:entry for entry in self.service.view(eid, admin=True)['entries']}
        finished, adjudicated, pending = stage['matches']
        for entry_id in (finished['entry_a'], finished['entry_b']):
            self.service.command(eid, 'save_lineup', {'match_id':finished['id'], 'entry_id':entry_id,
                'assignments':{'1':[entries[entry_id]['captain']]}}, admin=True)
            self.service.command(eid, 'publish_lineup', {'match_id':finished['id'], 'entry_id':entry_id}, admin=True)
        # 已发布后结束、未发布即裁定结束，分别保留发布数和标记无需发布。
        for match in (finished, adjudicated):
            self.service.command(eid, 'walkover', {'match_id':match['id'], 'winner':match['entry_a'], 'reason':'测试裁定'}, admin=True)
        group = self.service.view(eid, admin=True)['stages'][0]['schedule_groups'][0]
        self.assertFalse(group['complete'])
        for entry in group['teams']:
            self.assertEqual(entry['total'], 2)
            self.assertEqual(entry['published'], int(entry['id'] in (finished['entry_a'], finished['entry_b'])))
            self.assertEqual(entry['exempt'], int(entry['id'] in (adjudicated['entry_a'], adjudicated['entry_b'])))
        for entry_id in (pending['entry_a'], pending['entry_b']):
            self.service.command(eid, 'save_lineup', {'match_id':pending['id'], 'entry_id':entry_id,
                'assignments':{'1':[entries[entry_id]['captain']]}}, admin=True)
            self.service.command(eid, 'publish_lineup', {'match_id':pending['id'], 'entry_id':entry_id}, admin=True)
        group = self.service.view(eid, admin=True)['stages'][0]['schedule_groups'][0]
        self.assertTrue(group['complete'])
        self.assertEqual(len(group['matches']), 3)
        self.base = '/events/' + eid
        self.login('观众甲')
        html = self.client.get(self.base + '/schedule').get_data(as_text=True)
        self.assertNotIn('安排已就绪', html)
        self.assertNotIn('class="badge group-waiting"', html)
        self.assertNotIn('class="group-publications"', html)
        self.assertNotIn('0/0场已发布', html)

    def test_lineup_controls_use_the_configured_project_rules(self):
        from test_event_runtime import options, stage_options
        from event_core.execution import project_slots
        kinds = options.GAME_TYPES + [options.GAME_TYPES[0]]
        config = stage_options(configuration(count=2, team=True),
            games=[{'type':kind} for kind in kinds], team_tie_policy='加赛指定项目',
            team_tiebreak_event='无限制双打', **{'team_player_rules.max_appearances':0})
        eid = self.service.import_config(config, True)['event_id']
        stage_id = self.service.view(eid, admin=True)['stages'][0]['id']
        for action in ('prepare_stage', 'publish_stage'):
            self.service.command(eid, action, {'stage_id':stage_id}, admin=True)
        projects = self.service.view(eid, admin=True)['stages'][0]['matches'][0]['projects']
        self.assertEqual([project['kind'] for project in projects], kinds + ['无限制双打'])
        self.base = '/events/' + eid
        self.login('队1甲')
        html = self.client.get(self.base).get_data(as_text=True)
        import re
        lineup_forms = re.findall(r'<form\b[^>]*data-lineup-form[^>]*>.*?</form>', html, re.S)
        self.assertEqual(len(lineup_forms), 3)  # 阶段统一设置、逐场保存、逐场发布。
        for project in projects:
            expected = len(project_slots(project['kind']))
            self.assertEqual(project['lineup_size'], expected)
            for form in (f for f in lineup_forms if '<select' in f):
                self.assertEqual(form.count('name="lineup_%s"' % project['sequence']), expected)

    def test_group_filters_distinguish_stages_and_hide_unpublished_groups(self):
        from test_event_runtime import planning, stage_options
        config = stage_options(configuration(count=4, kinds=(planning.RR,planning.RR)),
            grouping_method='指定组数', group_count=2, group_assignment='随机均匀分组')
        config = stage_options(config, index=1, grouping_method='指定组数', group_count=1, group_assignment='全体同组')
        eid = self.service.import_config(config, True)['event_id']
        stages = self.service.view(eid, admin=True)['stages']
        self.base = '/events/' + eid
        self.login('观众甲')
        for action in ('prepare_stage','publish_stage'):
            self.service.command(eid,action,{'stage_id':stages[0]['id']},admin=True)
        first = self.service.view(eid,admin=True)['stages'][0]
        for match in first['matches']:
            self.service.command(eid,'walkover',{'match_id':match['id'],'winner':match['entry_a'],'reason':'测试裁定'},admin=True)
        self.service.command(eid,'prepare_stage',{'stage_id':stages[1]['id']},admin=True)
        filters = self.client.get(self.base+'/api').json['schedule_group_filters']
        self.assertEqual([group['label'] for group in filters],['A组','B组'])
        self.service.command(eid,'publish_stage',{'stage_id':stages[1]['id']},admin=True)
        view = self.client.get(self.base+'/api').json
        filters = view['schedule_group_filters']
        self.assertEqual([group['label'] for group in filters],['阶段1 · A组','阶段1 · B组','阶段2 · A组'])
        self.assertEqual(len({group['id'] for group in filters}),3)
        html = self.client.get(self.base+'/schedule').get_data(as_text=True)
        for group in filters: self.assertIn('value="'+group['id']+'"',html)
