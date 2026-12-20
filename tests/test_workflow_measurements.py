"""Synthetic JRA measurement fragments. No network access."""
from datetime import datetime
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from jra_measurements import parse_measurements

AT = datetime.fromisoformat('2026-12-20T13:45:00+09:00')
DAY = '12月20日（日曜）'
VALUE = '<div class="cushion">9.0</div>'
WATER = ('<div class="turf"><span class="mg" data-condition="hard">12.7</span>'
         '<span class="m4c">13.7</span></div>'
         '<div class="dirt"><span class="mg">0.0</span><span class="m4c">6.8</span></div>')


def unit(clock, fields):
    return f'<div class="unit"><div class="time">{DAY}{clock}</div>{fields}</div>'


def section(rows):
    return f'<div id="rcB" title="阪神">{rows}</div>'


C = unit('7時30分', VALUE)
M = unit('5時30分', WATER)


class MeasurementTest(unittest.TestCase):
    def test_by_venue_day_and_measurement_time(self):
        other = '<div id="rcA" title="中山">' + C + '</div>'
        yesterday = C.replace(DAY, '12月19日（土曜）')
        update = unit('10時00分', VALUE.replace('9.0', '8.7'))
        note = '<ul class="note_list moist_caution"><li>注記：雨量0.0mm</li></ul>'
        result = parse_measurements(other + section(update + yesterday + C),
                                    section(M + unit('13時45分', WATER + note)), '阪神', AT)
        self.assertEqual(result, {
            'turfCushion': {'measuredAt': '2026-12-20T10:00:00+09:00', 'value': 8.7},
            'moisturePercent': {'measuredAt': '2026-12-20T13:45:00+09:00',
                                'turf': {'goal': 12.7, 'corner4': 13.7},
                                'dirt': {'goal': 0.0, 'corner4': 6.8}, 'note': '注記：雨量0.0mm'}})

    def test_missing_or_mixed_venues(self):
        for bad in ('', '<div>', section(C).replace('阪神', '阪神外'), section(C) * 2,
                    section(C).replace('rcB', 'rcC'), section(C) + '<div id="rcB" title="中山"/>'):
            with self.subTest(html=bad), self.assertRaises(ValueError):
                parse_measurements(bad, section(M), '阪神', AT)

    def test_no_other_day_or_future_time(self):
        for bad in (M.replace(DAY, '12月19日（土曜）'), M.replace('日曜', '金曜'), M + M,
                    M.replace('5時', '25時'), M.replace('30分', '60分'), M.replace(DAY, ''),
                    M + unit('13時46分', WATER)):
            with self.subTest(html=bad), self.assertRaises(ValueError):
                parse_measurements(section(C), section(bad), '阪神', AT)
        with self.assertRaises(ValueError):
            parse_measurements(section(C), section(M), '阪神', AT.replace(tzinfo=None))

    def test_never_reuse_an_earlier_value_for_a_broken_update(self):
        for broken in ('', VALUE * 2, VALUE.replace('9.0', '0'), VALUE.replace('9.0', 'NaN')):
            with self.subTest(value=broken), self.assertRaises(ValueError):
                parse_measurements(section(C + unit('10時00分', broken)), section(M), '阪神', AT)
        for bad in (M.replace('turf', 'dirt'), M.replace('mg', 'm4c', 1), M.replace('6.8', '101'),
                    M.replace('12.7', '-1'), M.replace('13.7', '未測定')):
            with self.subTest(html=bad), self.assertRaises(ValueError):
                parse_measurements(section(C), section(bad), '阪神', AT)
