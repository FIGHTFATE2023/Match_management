"""赛程导航标识跟随正在计分的小局；只操作临时赛事。"""
import re
import unittest
import test_bulk_lineup as fixtures


class NavLiveTests(unittest.TestCase):
    view = fixtures.BulkLineupTests.view
    own = fixtures.BulkLineupTests.own
    assignments = fixtures.BulkLineupTests.assignments

    def setUp(self):
        fixtures.BulkLineupTests.setUp(self)
        for entry in self.view()['entries']:
            self.service.command(self.eid, 'publish_lineup_all', {
                'stage_id': self.stage, 'entry_id': entry['id'], 'assignments': self.assignments(entry)}, admin=True)
        self.ref = self.service.login(self.eid, '裁判甲', '1234')

    def start(self, project, referee=None):
        return self.service.command(self.eid, 'start_project', {'project_id': project['id'], 'court': '测试'},
                                    person_id=referee or self.ref)['set_id']

    def finish(self, sid, referee=None):
        for _ in range(11):
            self.service.command(self.eid, 'add_point', {'set_id': sid, 'side': 'a'}, person_id=referee or self.ref)
        self.service.command(self.eid, 'finish_set', {'set_id': sid}, person_id=referee or self.ref)

    def assert_dot(self, active):
        for page in ('home', 'schedule', 'standings'):
            response = self.client.get(self.base + '/' + page)
            self.assertEqual(response.status_code, 200)
            dot = re.search(r'<span class="live-dot" data-schedule-live[^>]*>', response.get_data(as_text=True)).group()
            self.assertEqual(' hidden' not in dot, active, page)
            self.assertIn('events/nav-live.js', response.get_data(as_text=True))

    def test_start_finish_and_next_project_update_indicator(self):
        self.assert_dot(False)
        sid = self.start(self.source['projects'][0])
        self.assert_dot(True)
        self.finish(sid)
        self.assertEqual(next(m for m in self.own() if m['id'] == self.source['id'])['state'], 'running')
        self.assert_dot(False)  # 整场未结束，但场上已没有正在计分的小局。
        sid = self.start(self.source['projects'][1])
        self.assert_dot(True)
        self.finish(sid)
        self.assert_dot(False)

    def test_another_live_court_keeps_indicator_visible(self):
        sid = self.start(self.source['projects'][0])
        other_ref = self.service.login(self.eid, '裁判乙', '1234')
        other_match = self.own()[1]
        other_sid = self.start(other_match['projects'][0], other_ref)
        self.finish(sid)
        self.assert_dot(True)
        self.finish(other_sid, other_ref)
        self.assert_dot(False)


if __name__ == '__main__':
    unittest.main()
