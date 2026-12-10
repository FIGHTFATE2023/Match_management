"""赛事最终名次称谓：淘汰赛用冠军/四强等中文称谓，循环赛保留数字名次。"""
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from flask import Flask
from openpyxl import load_workbook

from test_event_runtime import ROOT, configuration, planning, stage_options
import test_knockout_standings as kos
from event_runtime import EventService
from event_runtime.ranking import placement_label
from event_runtime.web import create_blueprint


class PlacementLabelTests(unittest.TestCase):
    def test_elimination_titles(self):
        expected = {1: '冠军', 2: '亚军', 3: '季军', 4: '四强', 5: '八强',
                    8: '八强', 9: '十六强', 16: '十六强', 17: '三十二强', 33: '第33名'}
        for rank, label in expected.items():
            with self.subTest(rank=rank):
                self.assertEqual(placement_label(rank, True), label)
        self.assertEqual(placement_label(None, True), '')
        self.assertEqual(placement_label('x', True), '')

    def test_round_robin_keeps_no_title(self):
        for rank in (1, 2, 3, 4, 9):
            self.assertEqual(placement_label(rank, False), '')
            self.assertEqual(placement_label(rank), '')


class FinalPlacementViewTests(unittest.TestCase):
    create = kos.KnockoutStandingsTests.create
    view = kos.KnockoutStandingsTests.view
    publish = kos.KnockoutStandingsTests.publish
    finish = kos.KnockoutStandingsTests.finish
    finish_stage = kos.KnockoutStandingsTests.finish_stage
    html = kos.KnockoutStandingsTests.html

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = EventService(Path(self.temp.name) / 'labels.db')
        self.app = Flask(__name__, template_folder=str(ROOT / 'frontend/templates'))
        self.app.secret_key = 'label-test'
        self.app.testing = True
        self.app.register_blueprint(create_blueprint(self.service, lambda: None))
        self.client = self.app.test_client()

    def confirm(self):
        self.service.command(self.eid, 'confirm_end', {}, person_id=self.ref)
        self.assertEqual(self.view()['state'], 'finalized')

    def test_elimination_final_uses_titles(self):
        self.create(stage_options(configuration(count=8, kinds=(planning.SE,))))
        self.finish_stage()
        self.confirm()
        view = self.view()
        self.assertTrue(view['final']['knockout_named'])
        labels = view['final']['placement_labels']
        self.assertEqual(len(labels), len(view['final']['placements']))
        self.assertEqual(labels[0], '冠军')
        self.assertEqual(labels[1], '亚军')
        html = self.html()
        # 冠军称谓后可跟奖牌 SVG，只校验称谓与标签起点，不锁定闭合结构
        self.assertRegex(html, r'<span class="place-label">冠军(?:<|</span>)')
        self.assertIn('placements is-named', html)
        self.assertNotIn('<li value="1">', html)

    def test_round_robin_final_keeps_numbers(self):
        self.create(configuration(count=4, kinds=(planning.RR,)))
        self.finish_stage()
        self.confirm()
        view = self.view()
        self.assertFalse(view['final']['knockout_named'])
        self.assertTrue(all(not label for label in view['final']['placement_labels']))
        html = self.html()
        self.assertIn('<li value="1">', html)
        self.assertNotIn('place-label', html)

    def test_export_uses_same_titles(self):
        self.create(stage_options(configuration(count=4, kinds=(planning.SE,))))
        self.finish_stage()
        self.confirm()
        _, content = self.service.export_records(self.eid, admin=True)
        with zipfile.ZipFile(io.BytesIO(content)) as bundle:
            book = load_workbook(io.BytesIO(bundle.read('比赛记录.xlsx')))
        sheet = book['最终名次']
        self.assertEqual(sheet['A2'].value, '冠军')
        self.assertEqual(sheet['A3'].value, '亚军')
        self.assertEqual(sheet['B2'].value, self.view()['names'][self.view()['final']['placements'][0]['entry']])

    def test_multi_stage_final_follows_deciding_stage(self):
        config = stage_options(configuration(count=4, kinds=(planning.RR, planning.SE)), advancement_count=4)
        self.create(config)
        self.finish_stage(0)
        self.publish(1)
        self.finish_stage(1)
        self.confirm()
        view = self.view()
        self.assertTrue(view['final']['knockout_named'])
        self.assertRegex(self.html(), r'<span class="place-label">冠军(?:<|</span>)')


if __name__ == '__main__':
    unittest.main()
