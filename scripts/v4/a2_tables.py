"""v4 A2 step 1: in-period transition tables (design 6.2 in-period estimation).

  python -I scripts/v4/a2_tables.py            -> outputs/v4/a2_table_P1.pkl, a2_table_P2.pkl, a2_scales_check.json

For each period (P1 = [20200101, 20240101), P2 = [20240101, 20250601)) every scale-dependent column is rebuilt from that period's
data only:  E2 symbol widths (scripts/v4/transitions.e2_widths on the period's races), mark norms and the IQR standardisation of the
actual pace (transitions.mark_norms on the period's races), pace_expected (pace_expect.pkl pe_P1 / pe_P2), figure_pre / figure_sd
(figure.pkl figure_*_p_P1 / _P2, the pace-only correction variant 'p'), the effort proxy (gap_start of the horse's earlier runs, measured
with the period's widths).  Past-run columns (past_*) are scale-free and may use earlier runs.  Standardisation, missing fill, spline
knots and tercile boundaries are made later by policy_signal.prepare_scales on the period's rows.
"""
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import transitions as tr  # noqa: E402
import allowlist as al  # noqa: E402

OUT = HERE.parents[1] / 'outputs' / 'v4'
PERIODS = {'P1': ('20200101', '20240101'), 'P2': ('20240101', '20250601')}   # [lo, hi)


def period_scales(runs, races, per):
    lo, hi = PERIODS[per]
    r_in = races[(races.date >= lo) & (races.date < hi)]
    widths = tr.e2_widths(runs, r_in, hi)
    norms = tr.mark_norms(r_in, hi)
    return widths, norms, r_in


def build_period_table(per, runs=None, races=None, pe=None, fig=None, log=print):
    runs = pd.read_pickle(OUT / 'runs.pkl') if runs is None else runs
    races = pd.read_pickle(OUT / 'races.pkl') if races is None else races
    pe = pd.read_pickle(OUT / 'pace_expect.pkl') if pe is None else pe
    fig = pd.read_pickle(OUT / 'figure.pkl') if fig is None else fig
    lo, hi = PERIODS[per]
    t0 = time.time()
    widths, norms, r_in = period_scales(runs, races, per)
    # rows for every race before hi: the period's own races plus (for P2) earlier races, which only serve as history
    # (effort proxy, past-run columns); the earlier races are measured with THIS period's widths
    codes = races.index[races.date < hi]
    t, rs, info = tr.build_rows(runs, races, widths, norms, races_subset=codes)
    first = t[t.seg_cat == 'S0'].set_index('run')[['first_rank_end', 'first_gap_end']]
    hist = tr.history(rs, first)
    assert str(fig.attrs['max_source_date']) == str(runs.date.max())
    f = fig[['RACE_CODE', 'UMABAN', f'figure_pre_p_{per}', f'figure_sd_p_{per}']].rename(
        columns={f'figure_pre_p_{per}': 'figure_pre_p_public', f'figure_sd_p_{per}': 'figure_sd_p_public'})
    pace = pe[f'pe_{per}']
    table = tr.assemble(t, rs, races, hist, pace, f)
    table = table[(table.date >= lo) & (table.date < hi)].reset_index(drop=True)
    al.check(table.columns)
    meta = {'period': per, 'lo': lo, 'hi': hi, 'rows': int(len(table)), 'rows_by_cat': table.groupby('seg_cat').size().to_dict(),
            'races': int(table.RACE_CODE.nunique()), 'rides': int(table.ride_id.nunique()),
            'max_source_date': str(table.date.max()), 'min_date': str(table.date.min()),
            'e2_rows_races': {c: {'rows': w['rows'], 'races': w['races']} for c, w in widths.items()},
            'e2_widths': {c: w['seconds'] for c, w in widths.items()},
            'mark_norm_races': int(((r_in.lead.notna()) & (r_in.date < hi)).sum()),
            'pace_expected_share_rows': float(table.pace_expected.notna().mean()),
            'figure_pre_share_rows': float(table.figure_pre.notna().mean()), 'seconds': round(time.time() - t0, 1)}
    log(f'[{per}] table rows {len(table)} in {meta["seconds"]} s')
    return table, meta, widths, norms


def scale_checks(runs, races, pe, fig, widths_by, norms_by):
    """P1 rows never use P2-derived scales and vice versa: (1) the scale inputs (E2 widths, mark norms) are bit-identical when every
    race outside the period is replaced by random data (runs' symbol counts, t600, races' lead / early3); (2) pace_expected has a value
    only inside its period; (3) the stored figure parameters were fitted with the period's own base window."""
    rng = np.random.default_rng(0)
    out = {}
    for per, (lo, hi) in PERIODS.items():
        outside = ((races.date < lo) | (races.date >= hi))
        r2 = races.copy()
        k = outside.to_numpy()
        r2.loc[k, 'early3'] = rng.uniform(30, 42, k.sum())
        r2['lead'] = [np.asarray(v) + rng.normal(0, 3, len(v)) if (o and isinstance(v, np.ndarray)) else v for v, o in zip(races.lead, k)]
        run_out = runs.RACE_CODE.map(outside).fillna(True).to_numpy()
        ru2 = runs.copy()
        for c in (1, 2, 3, 4):
            for s in ('ab', 'none', 'comma', 'dash', 'eq'):
                col = f'c{c}_{s}'
                ru2.loc[run_out, col] = rng.integers(0, 3, run_out.sum())
            ru2.loc[run_out, f'c{c}_order'] = rng.integers(0, 14, run_out.sum())
        ru2.loc[run_out, 't600'] = rng.uniform(30, 42, run_out.sum())
        w2, n2, _ = period_scales(ru2, r2, per)
        w1, n1 = widths_by[per], norms_by[per]
        same_w = all(w1[c]['seconds'] == w2[c]['seconds'] for c in w1)
        same_n = True
        for a, b in zip(n1, n2):
            if set(a) != set(b):
                same_n = False
                continue
            for key in a:
                av, bv = a[key], b[key]
                av = av if isinstance(av, tuple) else (av,)
                bv = bv if isinstance(bv, tuple) else (bv,)
                for x, y in zip(av, bv):
                    same_n &= bool(np.array_equal(np.asarray(x), np.asarray(y), equal_nan=True))
        p = pe[f'pe_{per}']
        d = pe.date[p.notna()]
        out[per] = {'e2_widths_identical_when_outside_period_randomised': bool(same_w),
                    'mark_norms_identical_when_outside_period_randomised': bool(same_n),
                    'pace_expected_values_min_date': str(d.min()), 'pace_expected_values_max_date': str(d.max()),
                    'pace_expected_values_inside_period_only': bool(d.min() >= lo and d.max() < hi),
                    'figure_base_start_fit_end': {'base_start': fig.attrs['base_start'][per], 'fit_end': fig.attrs['fit_end'][per]},
                    'period': [lo, hi]}
    return out


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    runs = pd.read_pickle(OUT / 'runs.pkl')
    races = pd.read_pickle(OUT / 'races.pkl')
    pe = pd.read_pickle(OUT / 'pace_expect.pkl')
    fig = pd.read_pickle(OUT / 'figure.pkl')
    metas, widths_by, norms_by = {}, {}, {}
    for per in PERIODS:
        table, meta, widths, norms = build_period_table(per, runs, races, pe, fig)
        table.attrs['meta'] = {'period': per, 'max_source_date': meta['max_source_date']}
        table.to_pickle(OUT / f'a2_table_{per}.pkl')
        metas[per], widths_by[per], norms_by[per] = meta, widths, norms
        # how much the in-period scales differ from the public ones (descriptive)
    pub = pd.read_pickle(OUT / 'transitions.pkl', )
    chk = scale_checks(runs, races, pe, fig, widths_by, norms_by)
    for per in PERIODS:
        t = pd.read_pickle(OUT / f'a2_table_{per}.pkl')
        m = t.merge(pub[['RACE_CODE', 'UMABAN', 'seg_no', 'gap_start', 'pace_actual_z']], on=['RACE_CODE', 'UMABAN', 'seg_no'], suffixes=('', '_public'))
        chk[per]['descriptive_vs_public'] = {'rows_joined': int(len(m)),
                                             'corr_gap_start': float(m.gap_start.corr(m.gap_start_public)),
                                             'corr_pace_actual_z': float(m.pace_actual_z.corr(m.pace_actual_z_public)),
                                             'share_gap_start_changed': float((m.gap_start != m.gap_start_public).mean())}
    (OUT / 'a2_scales_check.json').write_text(json.dumps({'meta': metas, 'checks': chk}, ensure_ascii=False, indent=1, default=str), encoding='utf-8')
    print(json.dumps(chk, ensure_ascii=False, indent=1, default=str))


if __name__ == '__main__':
    main()
