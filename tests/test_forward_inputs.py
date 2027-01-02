"""K6 の入力契約。合成データだけで検査し、制作機の DB・保存ファイルは開かない。"""
from contextlib import redirect_stderr
from importlib import import_module
from io import StringIO
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

V4 = Path(__file__).resolve().parents[1] / 'scripts/v4'
sys.path.insert(0, str(V4))
# 制作機の接続先はこの試験では読み込まない。K8 と同じく検査対象のツリーから読み込む。
fi = import_module('forward_inputs')
if Path(fi.__file__).resolve() != V4 / 'forward_inputs.py':
    raise RuntimeError('検査対象のツリーと異なる入力コード')


def card(day='20261213'):
    q = pd.DataFrame(dict(
        RACE_CODE=day+'06050101', UMABAN=[1, 3, 4, 5], horse=['a', 'b', 'c', 'd'], date=day,
        jockey=['01', '02', '03', '04'], trainer=['11', '12', '13', '14'], starter=1, minarai=0,
        jockey_changed=False, blinker=0, age=3., weight=55., sex=1., rating_pre=0., waku=1.,
        bw_prior=[460., 470., 480., 490.], fig_pre_ctx=[1., 2., 3., 4.], figure_sd=.5, pace_expected=-.1,
        field=4., surface=0, cls=2., distance=1200., track=17, venue=6, going=1.))
    for col in fi.HIST:
        q[col] = np.float32(0 if col == 'past_first_n' else np.nan)
    return q


def history(q):
    # 出馬表と同じ日付の別競走にも極端な値を入れ、昨日までで切った結果と比較する。
    q = q.assign(starter=True, normal=True, fin=[1., 2., 3., 4.], last3=34., finish_gap=1.,
                 Fadj_p_public=[3., 4., 6., 7.], rho_p_public=0., c1_order=np.nan, c2_order=np.nan,
                 c3_order=[0., 1., 2., 3.], t600=35.)
    r = q.drop_duplicates('RACE_CODE').set_index('RACE_CODE')[fi.RACE]
    return q.drop(columns=fi.RACE), r


class ForwardInputs(unittest.TestCase):
    def test_required_options_and_dates(self):
        args = ['--tables', 't', '--start', '20261128', '--end', '2026-12-27', '--out', 'p']
        with patch.object(fi, 'manifest') as load, redirect_stderr(StringIO()):
            for i in range(0, len(args), 2):
                with self.assertRaises(SystemExit):
                    fi.main(args[:i] + args[i+2:])
            with self.assertRaises(SystemExit):
                fi.main(args[:3]+['2026-02-29']+args[4:])
            load.assert_not_called()
        with self.assertRaises(ValueError):
            fi.generate(Path('t'), '20261202', '20261201')

    def test_no_current_outcomes_in_sql(self):
        select = fi.CARD_SQL.upper()
        for col in ['KAKUTEI_CHAKUJUN', 'SOHA_TIME', 'KOHAN_3F', 'CORNER', 'BATAIJU',
                    'ZENHAN_3F', 'ODDS', 'NINKI', 'HARAIMODOSHI']:
            self.assertNotIn(col, select)
        self.assertIn("IN ('1','2','3') THEN 0", select)
        self.assertIn("IN ('','0','4','5','6','7') THEN 1", select)
        self.assertIn('CONCAT(R.KAISAI_NEN,R.KAISAI_GAPPI) BETWEEN %S AND %S', select)

    def test_short_small_cancelled_and_straight(self):
        q = card().assign(distance=1100.)
        cancelled = q.iloc[:1].assign(UMABAN=2, horse='other', starter=0)
        straight = q.assign(RACE_CODE='2026121306050102', track=10)
        dropped = q.assign(RACE_CODE='2026121306050103', field=0.)
        z = fi.select_card(pd.concat([q, cancelled, straight, dropped], ignore_index=True))
        self.assertEqual(z.loc[z.starter.eq(1), 'UMABAN'].tolist(), [1, 3, 4, 5])
        self.assertEqual(z.distance.tolist(), [1100.]*5)
        for bad in [q.assign(field=5.), q.assign(starter=2), q.assign(horse='same'), q.assign(going=0)]:
            with self.assertRaises(ValueError):
                fi.select_card(bad)

    def test_all_columns_original_numbers_and_day_cut(self):
        q = card()
        fam = q[['horse']].assign(sire='1', bms='2')
        u, r = history(card('20261212'))
        same, rs = history(q.assign(RACE_CODE='2026121306050102'))
        same['Fadj_p_public'] = 1e6
        x = fi.assemble(q, u, r, fam)
        y = fi.assemble(q.assign(fin=99., c3_order=-999.), pd.concat([u, same]),
                        pd.concat([r, rs]), fam)
        pd.testing.assert_frame_equal(x, y, check_exact=True)
        self.assertEqual(list(x), fi.KEY+fi.strength.columns('first'))
        self.assertEqual(x.shape, (4, 89))
        self.assertEqual(x.UMABAN.tolist(), [1, 3, 4, 5])
        self.assertEqual(x.gate.tolist(), [.25, .75, 1., 1.25])
        self.assertEqual(x.F1.tolist(), [-2., -1., 1., 2.])

    def test_s0_absent_restored_from_past_only(self):
        q = card()
        u, r = history(card('20261212'))
        u = pd.concat([u, q])
        r = r.assign(date='20261212')
        keys = fi.KEY + ['date']
        stored = {'runs.pkl': q[keys+['horse', 'rating_pre', 'bw_prior']],
                  'ability.pkl': q[keys+['fig_pre_ctx', 'figure_sd']],
                  'pace_expect.pkl': pd.DataFrame({'pe_public': [-.1]}, index=[q.RACE_CODE.iat[0]]),
                  'transitions.pkl': q.loc[:2, keys+['horse', 'pace_expected']+fi.HIST].assign(
                      seg_no=0, seg_cat='S0', pace_expected=np.float32(-.1))}
        meta = dict(fit_end=fi.CUT, pace_expected={'fit_end': {'public': fi.CUT}}, widths={})
        raw = q.drop(columns=['fig_pre_ctx', 'figure_sd', 'rating_pre', 'bw_prior', 'pace_expected']+fi.HIST)
        with patch.object(pd, 'read_pickle', side_effect=lambda p: stored[p.name]), patch.object(
                Path, 'read_bytes', return_value=json.dumps(dict(transitions_meta=meta)).encode()), patch.object(
                fi, 's0', return_value=q.loc[[3], fi.HIST]) as rebuild:
            out = fi.stored(Path('fake'), raw, u, r)
        past, _, missing, _ = rebuild.call_args.args
        self.assertTrue(past.date.lt('20261213').all())
        self.assertEqual(missing.UMABAN.tolist(), [5])
        self.assertEqual(len(out), 4)
        self.assertTrue(out.past_first_n.eq(0).all())
        self.assertTrue(out.pace_expected.eq(np.float32(-.1)).all())

    def test_complete_and_hash_required(self):
        record = dict(through='20261227', before='20261228', sources=fi.SOURCES,
                      files={k: 'digest' for k in fi.FILES})
        with patch.object(Path, 'read_bytes', return_value=json.dumps(record).encode()), patch.object(
                fi, 'digest', return_value='digest') as sha:
            self.assertEqual(fi.manifest(Path('fake'), '20261227'), record)
            with self.assertRaises(ValueError):
                fi.manifest(Path('fake'), '20261228')
            sha.return_value = 'wrong'
            with self.assertRaises(ValueError):
                fi.manifest(Path('fake'), '20261227')
        with patch.object(Path, 'read_bytes', side_effect=FileNotFoundError), self.assertRaises(FileNotFoundError):
            fi.manifest(Path('fake'), '20261227')


if __name__ == '__main__':
    unittest.main()
