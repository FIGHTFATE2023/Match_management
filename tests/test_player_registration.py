"""后台补录：临时赛事覆盖入组补赛、结果保留、队伍名单及失败回滚。"""
import json
import unittest
from unittest import mock

import test_admin_navigation as fixtures
from test_event_runtime import configuration, stage_options, planning


class PlayerRegistrationTests(unittest.TestCase):
    setUp = fixtures.AdminNavigationTests.setUp
    token = fixtures.AdminNavigationTests.token
    login_admin = fixtures.AdminNavigationTests.login_admin
    login_elsewhere = fixtures.AdminNavigationTests.login_elsewhere

    def create(self, prepared=False, pending=False, knockout=False, participant_refs=False, games=None):
        cfg = configuration(count=4, kinds=(planning.SE if knockout else planning.RR,))
        if not knockout:
            cfg = stage_options(cfg, group_count=2, group_assignment='随机均匀分组')
        if games:
            cfg = stage_options(cfg, games=games)
        if participant_refs:
            cfg['event']['referee_source'] = '由参赛选手作为裁判'
            cfg['event'].pop('referees', None)
        self.eid = self.service.import_config(cfg, True)['event_id']
        self.front = '/events/' + self.eid
        stage = self.view()['stages'][0]
        if not pending:
            self.service.command(self.eid, 'prepare_stage', {'stage_id':stage['id']}, admin=True)
            if not prepared:
                self.service.command(self.eid, 'publish_stage', {'stage_id':stage['id']}, admin=True)
        self.login_admin()
        return self.view()['stages'][0]

    def view(self):
        return self.service.view(self.eid, admin=True)

    def add(self, name='新增选手', group='', **extra):
        return self.client.post('/admin/accounts/new', data={'csrf':self.token(True), 'event_id':self.eid,
            'name':name, 'roles':['player'], 'pin':'5678', 'gender':'女', 'group':group, **extra})

    def tables(self):
        with self.service.store.connection() as conn:
            return {table:[tuple(r) for r in conn.execute('SELECT * FROM '+table+' ORDER BY rowid')]
                    for table in ('er_entries','er_people','er_matches','er_projects','er_sets','er_points','er_stages','er_events','er_audit')}

    def test_active_group_appends_fixtures_and_preserves_finished_scores(self):
        stage = self.create()
        original_match = stage['matches'][0]
        ref = self.service.login(self.eid, '裁判甲', '1234')
        sid = self.service.command(self.eid, 'start_project', {'project_id':original_match['projects'][0]['id'],'court':'1'}, person_id=ref)['set_id']
        for _ in range(11):
            self.service.command(self.eid, 'add_point', {'set_id':sid,'side':'a'}, person_id=ref)
        self.service.command(self.eid, 'finish_set', {'set_id':sid}, person_id=ref)
        before = self.tables()
        group = original_match['bracket']
        response = self.add(group=stage['id']+':'+group)
        self.assertEqual(response.status_code, 303)
        view = self.view(); updated = view['stages'][0]
        person = next(p for p in view['people'] if p['name']=='新增选手')
        self.assertIn(person['entry_id'], updated['groups'][group])
        new_matches = [m for m in updated['matches'] if person['entry_id'] in (m['entry_a'],m['entry_b'])]
        self.assertEqual(len(new_matches), 2)
        self.assertEqual({m['entry_b'] for m in new_matches}, set(stage['groups'][group]))
        self.assertTrue(all(m['state']=='ready' and m['bracket']==group and m['lineups_public'] for m in new_matches))
        self.assertTrue(all(m['projects'][0]['lineup_a']==['新增选手'] for m in new_matches))
        after = self.tables()
        for table in ('er_matches','er_projects','er_sets','er_points'):
            self.assertEqual(after[table][:len(before[table])],before[table], table)
        with self.service.store.connection() as conn:
            event=conn.execute('SELECT config_json,roster_json FROM er_events WHERE id=?',(self.eid,)).fetchone()
            self.assertEqual(json.loads(event['config_json'])['participant_count'],5)
            self.assertEqual(len(json.loads(event['roster_json'])['units']),5)
        client=self.login_elsewhere('新增选手','5678')
        self.assertIn('新增选手',client.get('/events/'+self.eid+'/home').get_data(as_text=True))
        sid=self.service.command(self.eid,'start_project',{'project_id':new_matches[0]['projects'][0]['id'],'court':'2'},person_id=ref)['set_id']
        for _ in range(11):
            self.service.command(self.eid,'add_point',{'set_id':sid,'side':'a'},person_id=ref)
        self.service.command(self.eid,'finish_set',{'set_id':sid},person_id=ref)
        self.assertEqual(next(r for r in self.view()['player_standings'] if r['name']=='新增选手')['points'],11)

    def test_pending_roster_and_prepared_group_accept_player(self):
        self.create(pending=True,participant_refs=True)
        self.assertEqual(self.add().status_code,303)
        self.assertEqual(len(self.view()['entries']),5)
        self.assertEqual(self.view()['stages'][0]['matches'],[])
        self.assertIn('referee',next(p for p in self.view()['people'] if p['name']=='新增选手')['roles'])
        stage=self.create(prepared=True)
        self.assertEqual(self.add(group=stage['id']+':A').status_code,303)
        self.assertEqual(self.view()['stages'][0]['state'],'prepared')
        self.service.command(self.eid,'publish_stage',{'stage_id':stage['id']},admin=True)
        self.assertEqual(len(self.view()['stages'][0]['schedule_matches']),4)

    def test_invalid_group_duplicate_and_capacity_failure_roll_back(self):
        stage=self.create()
        for group in ('',stage['id']+':Z','foreign:A'):
            before=self.tables()
            self.assertEqual(self.add(group=group).status_code,400)
            self.assertEqual(self.tables(),before)
        before=self.tables()
        with mock.patch('event_runtime.registration.MAX_FIXTURES',2):
            self.assertEqual(self.add(group=stage['id']+':A').status_code,400)
        self.assertEqual(self.tables(),before)
        self.assertEqual(self.add(group=stage['id']+':A').status_code,303)
        before=self.tables()
        self.assertEqual(self.add(group=stage['id']+':A').status_code,400)
        self.assertEqual(self.tables(),before)

    def test_knockout_and_closed_stage_reject(self):
        stage=self.create(knockout=True)
        before=self.tables()
        self.assertEqual(self.add(group=stage['id']+':A').status_code,400)
        self.assertEqual(self.tables(),before)
        stage=self.create()
        with self.service.store.connection(write=True) as conn:
            conn.execute("UPDATE er_stages SET state='finished' WHERE id=?",(stage['id'],))
        before=self.tables()
        self.assertEqual(self.add(group=stage['id']+':A').status_code,400)
        self.assertEqual(self.tables(),before)

    def test_gender_validation_prevents_unplayable_fixtures(self):
        stage=self.create(games=[{'type':'女子单打'}])
        before=self.tables()
        for gender in ('男','', '错误'):
            self.assertEqual(self.add(group=stage['id']+':A',gender=gender).status_code,400)
            self.assertEqual(self.tables(),before)
        self.assertEqual(self.add(group=stage['id']+':A',gender='女').status_code,303)
    def test_team_member_gender_roster_and_login_are_synced(self):
        self.login_admin()
        entry=self.view()['entries'][0]
        self.assertEqual(self.add(entry_id=entry['id']).status_code,303)
        view=self.view()
        self.assertIn({'name':'新增选手','gender':'女'},next(e for e in view['entries'] if e['id']==entry['id'])['members'])
        with self.service.store.connection() as conn:
            roster=json.loads(conn.execute('SELECT roster_json FROM er_events WHERE id=?',(self.eid,)).fetchone()[0])
            unit=next(u for u in roster['units'] if u['name']==entry['name'])
            self.assertIn({'name':'新增选手','gender':'女'},unit['all_members'])
        self.assertEqual(self.login_elsewhere('新增选手','5678').get('/events/'+self.eid+'/home').status_code,200)


if __name__=='__main__':
    unittest.main()
