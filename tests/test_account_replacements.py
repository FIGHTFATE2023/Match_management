"""选手替换跨账号、赛程、已完赛记录及榜单的一致性；仅使用临时赛事。"""
import json
import unittest
import test_admin_navigation as fixtures
from test_event_runtime import configuration, stage_options, planning
from event_runtime.replacements import reconcile_event


class AccountReplacementTests(unittest.TestCase):
    setUp = fixtures.AdminNavigationTests.setUp
    token = fixtures.AdminNavigationTests.token
    login_admin = fixtures.AdminNavigationTests.login_admin
    login_elsewhere = fixtures.AdminNavigationTests.login_elsewhere

    def create(self, bo3=False, team=False):
        cfg = configuration(count=3, team=team, kinds=(planning.RR,))
        if team:
            cfg = stage_options(cfg, games=[{'type':'无限制单打'}] * 3, **{'team_player_rules.max_appearances':0})
        if bo3:
            cfg = stage_options(cfg, best_of_sets='三局两胜 BO3')
        self.eid = self.service.import_config(cfg, True)['event_id']
        self.front = '/events/' + self.eid
        stage = self.view()['stages'][0]['id']
        for action in ('prepare_stage', 'publish_stage'):
            self.service.command(self.eid, action, {'stage_id': stage}, admin=True)
        self.ref = self.service.login(self.eid, '裁判甲', '1234')
        self.login_admin()
        return self.view()['stages'][0]['matches'][0]

    def view(self):
        return self.service.view(self.eid, admin=True)

    def replace(self, name, new_name):
        person = next(p for p in self.view()['people'] if p['name'] == name)
        response = self.client.post('/admin/accounts/' + person['id'] + '/replace', data={
            'csrf': self.token(True), 'name': new_name, 'roles': person['roles'], 'entry_id': person['entry_id'], 'pin': ''})
        self.assertEqual(response.status_code, 303)
        return person

    def finish_set(self, sid, side='a'):
        for _ in range(11):
            self.service.command(self.eid, 'add_point', {'set_id': sid, 'side': side}, person_id=self.ref)
        return self.service.command(self.eid, 'finish_set', {'set_id': sid}, person_id=self.ref)

    def start(self, match):
        return self.service.command(self.eid, 'start_project', {'project_id': match['projects'][0]['id'], 'court': '测试'}, person_id=self.ref)['set_id']

    def test_solo_finished_history_pending_successor_rank_and_home(self):
        match = self.create()
        original = self.view()['names'][match['entry_a']]
        sid = self.start(match); self.finish_set(sid)
        self.replace(original, '张三')
        view = self.view()
        done = next(m for m in view['stages'][0]['schedule_matches'] if m['id'] == match['id'])
        self.assertEqual(done['label_a'], '张三（' + original + '）')
        self.assertEqual(done['projects'][0]['label_a'], '张三（' + original + '）')
        pending = next(m for m in view['stages'][0]['matches'] if m['state'] == 'ready' and match['entry_a'] in (m['entry_a'], m['entry_b']))
        side = 'a' if pending['entry_a'] == match['entry_a'] else 'b'
        self.assertEqual(pending['label_' + side], '张三')
        self.assertEqual(pending['projects'][0]['lineup_' + side], ['张三'])
        with self.service.store.connection() as conn:
            self.assertEqual(json.loads(conn.execute('SELECT lineup_a_json FROM er_projects WHERE id=?', (match['projects'][0]['id'],)).fetchone()[0]), [original])
        new_client = self.login_elsewhere('张三', '1234')
        home = new_client.get(self.front + '/home').get_data(as_text=True)
        self.assertIn('你接替了参赛选手「' + original + '」', home)
        self.assertIn('张三（' + original + '）', home)
        sid = self.start(pending); self.finish_set(sid, side)
        rows = [p for p in self.view()['player_standings'] if p['name'].startswith('张三')]
        self.assertEqual(len(rows), 1); self.assertEqual(rows[0]['points'], 22)
        self.replace('张三', '李四')
        self.assertEqual(next(r for r in self.view()['player_standings'] if r['name'].startswith('李四'))['points'], 22)

    def test_running_bo3_preserves_completed_set_and_transfers_next_set(self):
        match = self.create(bo3=True)
        original = self.view()['names'][match['entry_a']]
        sid = self.start(match); result = self.finish_set(sid)
        next_sid = result['set_id']
        self.replace(original, '接替选手')
        project = next(m for m in self.view()['stages'][0]['matches'] if m['id'] == match['id'])['projects'][0]
        self.assertEqual(project['lineup_a'], ['接替选手'])
        self.assertEqual(project['sets'][0]['label_a'], '接替选手（' + original + '）')
        self.assertEqual(project['sets'][1]['label_a'], '接替选手')
        self.finish_set(next_sid)
        row = next(r for r in self.view()['player_standings'] if r['name'].startswith('接替选手'))
        self.assertEqual((row['points'], row['games'], row['wins']), (22, 2, 2))

    def test_team_completed_project_stays_original_and_later_assignment_is_legal(self):
        match = self.create(team=True)
        entries = {e['id']: e for e in self.view()['entries']}
        for m in self.view()['stages'][0]['matches']:
            for eid in (m['entry_a'], m['entry_b']):
                p = {'match_id': m['id'], 'entry_id': eid}
                self.service.command(self.eid, 'save_lineup', {**p, 'assignments': {str(p['sequence']):[entries[eid]['captain']] for p in m['projects']}}, admin=True)
                self.service.command(self.eid, 'publish_lineup', p, admin=True)
        original = entries[match['entry_a']]['captain']
        sid = self.start(match); self.finish_set(sid)
        self.replace(original, '新队长')
        view = self.view()
        done = next(m for m in view['stages'][0]['schedule_matches'] if m['id'] == match['id'])
        self.assertEqual(done['projects'][0]['display_lineup_a'], ['新队长（' + original + '）'])
        pending = next(m for m in view['stages'][0]['matches'] if m['state'] == 'ready' and match['entry_a'] in (m['entry_a'], m['entry_b']))
        next_sid = self.service.command(self.eid, 'start_project', {'project_id':match['projects'][1]['id'], 'court':'测试'}, person_id=self.ref)['set_id']
        self.finish_set(next_sid)
        self.start(pending)

    def test_old_audit_only_replacement_can_be_reconciled(self):
        match = self.create()
        original = self.view()['names'][match['entry_a']]
        person = next(p for p in self.view()['people'] if p['entry_id'] == match['entry_a'])
        with self.service.store.connection(write=True) as conn:
            conn.execute('UPDATE er_people SET name=? WHERE id=?', ('旧版本替换', person['id']))
            from event_runtime.store import audit
            audit(conn, self.eid, 'admin', 'account_replace', {'person_id': person['id'], 'from': original, 'to': '旧版本替换', 'roles': ['player']})
            reconcile_event(conn, self.eid)
        view = self.view()
        self.assertEqual(view['names'][match['entry_a']], '旧版本替换（' + original + '）')
        self.assertEqual(next(m for m in view['stages'][0]['matches'] if m['id'] == match['id'])['projects'][0]['lineup_a'], ['旧版本替换'])


if __name__ == '__main__':
    unittest.main()
