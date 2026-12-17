"""Offline rider-colour and field checks, no Blender or DB credentials required."""
from copy import deepcopy
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'blender/racefilm'))
from horse_data import bind_entries, check_artwork, coat_palette, match_plan


class HorseDataTest(unittest.TestCase):
    def setUp(self):
        horse = dict(number=2, name='テスト', gate=2, ownerCode='001', blinker=True,
                     silkLabel='青、赤襷', coatCode='02')
        self.race = dict(id='test', name='試走', distance=3200, venueCode='08',
                         trackCode=18, horses=[horse, dict(horse, number=4, name='シロ', coatCode='')])
        row = dict(DATA_KUBUN='5', IJO_KUBUN_CODE='0', RACE_CODE='test', UMABAN='02', WAKUBAN='2',
                   BAMEI='テスト', KYORI='3200', KEIBAJO_CODE='08', TRACK_CODE='18', BANUSHI_CODE='001',
                   FUKUSHOKU_HYOJI='青，赤襷', MOSHOKU_CODE='02', master_coat='02', BLINKER_SHIYO_KUBUN='1')
        self.rows = [row, dict(row, UMABAN='03', IJO_KUBUN_CODE='1'),
                     dict(row, UMABAN='04', BAMEI='シロ', MOSHOKU_CODE='11', master_coat='11')]

    def test_scratch_keeps_numbers_and_authoritative_coats(self):
        match_plan(self.race, deepcopy(self.race))
        actors, records = bind_entries(self.race, self.rows)
        self.assertEqual([r['n'] for r in records], [2, 4])
        self.assertEqual([coat_palette()[h['coatCode']] for h in actors], ['845330', 'f1e8d9'])
        self.assertEqual(records[1]['web_coat'], '')
        self.assertEqual(self.race['horses'][1]['coatCode'], '')

    def test_registration_mismatch_never_borrows_another_entry(self):
        for key, bad in [('master_coat', '01'), ('MOSHOKU_CODE', '04'), ('UMABAN', '02'),
                         ('BLINKER_SHIYO_KUBUN', '0'), ('FUKUSHOKU_HYOJI', '緑'), ('IJO_KUBUN_CODE', '2')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                bind_entries(self.race, [*self.rows[:2], dict(self.rows[2], **{key: bad})])

    def test_changed_forecast_is_rejected(self):
        for key, other in [('number', 2), ('ownerCode', '003'), ('blinker', False), ('gate', 4)]:
            plan = deepcopy(self.race)
            plan['horses'][1][key] = other
            with self.subTest(key=key), self.assertRaises(ValueError):
                match_plan(self.race, plan)

    def test_corrupted_number_or_silks_detected_before_render(self):
        _, records = bind_entries(self.race, self.rows)
        horse = self.race['horses'][1]
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            for key in ('cloth', 'print'):
                data = key.encode()
                (work / f'{key}4.png').write_bytes(data)
                records[1][key + '_sha256'] = hashlib.sha256(data).hexdigest()
            check_artwork(work, horse, records[1])
            for key in ('cloth', 'print'):
                path = work / f'{key}4.png'
                path.write_bytes(b'different')
                with self.subTest(key=key), self.assertRaises(ValueError):
                    check_artwork(work, horse, records[1])
                path.write_bytes(key.encode())
