import unittest
import test_referee_desk as fixtures
from event_runtime import EventService
from event_runtime.errors import EventError
from event_runtime import live


class RefereeBreakTests(unittest.TestCase):
    create = fixtures.RefereeDeskTests.create
    command = fixtures.RefereeDeskTests.command
    post = fixtures.RefereeDeskTests.post
    view = fixtures.RefereeDeskTests.view
    html = fixtures.RefereeDeskTests.html

    def setUp(self):
        fixtures.RefereeDeskTests.setUp(self)
        project, _ = self.create(chase=False)
        self.sid = self.command('start_project', project_id=project, court='1')['set_id']
        self.command('add_point', set_id=self.sid, side='a')

    def score(self):
        return self.view()['referee_active'][0]['score']

    def test_rest_freezes_score_mutations_and_survives_reload(self):
        before = self.score()
        result = self.command('start_break', set_id=self.sid, set_version=before['version'])
        paused = result['score_set']
        self.assertTrue(paused['break_started_at'])
        self.assertEqual(paused['version'], before['version'] + 1)
        self.assertEqual(live.matchup_for(self.view(), '1')['break_started_at'], paused['break_started_at'])
        for action in ('add_point', 'undo_point', 'mark_switched', 'finish_set', 'cancel_set'):
            with self.subTest(action=action), self.assertRaisesRegex(EventError, '比分已冻结'):
                self.command(action, set_id=self.sid, side='b', set_version=paused['version'])
        html = self.html()
        self.assertIn('data-break-started-at="' + str(paused['break_started_at']), html)
        self.assertIn('结束休息', html)
        reloaded = EventService(self.path).view(self.eid, self.ref)['referee_active'][0]['score']
        self.assertEqual(reloaded['break_started_at'], paused['break_started_at'])
        self.assertEqual((reloaded['score_a'], reloaded['score_b']), (1, 0))
        resumed = self.command('end_break', set_id=self.sid, set_version=paused['version'])['score_set']
        self.assertIsNone(resumed['break_started_at'])
        self.assertIsNone(live.matchup_for(self.view(), '1')['break_started_at'])
        self.command('add_point', set_id=self.sid, side='b', set_version=resumed['version'])
        self.assertEqual((self.score()['score_a'], self.score()['score_b']), (1, 1))

    def test_route_versions_permissions_and_idempotency(self):
        score = self.score()
        self.assertEqual(self.post('start_break', set_id=self.sid).status_code, 400)
        result = self.service.command(self.eid, 'start_break', {'set_id':self.sid, 'set_version':score['version']}, person_id=self.ref, request_id='rest-once')
        duplicate = self.service.command(self.eid, 'start_break', {'set_id':self.sid, 'set_version':score['version']}, person_id=self.ref, request_id='rest-once')
        self.assertEqual(result, duplicate)
        self.assertEqual(self.post('add_point', set_id=self.sid, set_version=score['version'], side='b').status_code, 409)
        other = self.service.login(self.eid, '裁判乙', '1234')
        with self.assertRaises(EventError):
            self.service.command(self.eid, 'end_break', {'set_id':self.sid}, person_id=other)
        paused = self.score()
        response = self.post('end_break', set_id=self.sid, set_version=paused['version'])
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.get_json()['score_set']['break_started_at'])


if __name__ == '__main__':
    unittest.main()
