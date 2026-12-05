"""Re-run registered A2 C1/C2/C3 using the final B2 ability columns."""
import argparse
import json
import multiprocessing as mp
import shutil
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import a2_c3 as c3
import a2_fits as fits
import a2_tail as tail
import figure_b2 as b2
import policy_signal as ps
import policy_signal_a2 as c1


SOURCE = ps.OUT
WORK = SOURCE / 'b2_a_work'
STAGE = {'public': 'transitions.pkl', 'P1': 'a2_table_P1.pkl', 'P2': 'a2_table_P2.pkl'}


def setup():
    WORK.mkdir(exist_ok=True)
    (WORK / 'logs').mkdir(exist_ok=True)
    # The B registration carries forward the original false-positive check.
    shutil.copyfile(SOURCE / 'a2_fpr.json', WORK / 'a2_fpr.json')
    ps.OUT = fits.OUT = c1.OUT = tail.OUT = c3.OUT = WORK
    c3.MDIR = WORK / 'a2_c3_m'


def stage_tables():
    figure = pd.read_pickle(SOURCE / 'figure_b2.pkl')
    assert figure.attrs['fit_end'] == {name: cut for name, (_, cut) in b2.SYSTEMS.items()}
    assert figure.attrs['kept_buckets'] == b2.load_kept()
    index = figure.set_index(['RACE_CODE', 'UMABAN'])
    assert index.index.is_unique
    for system, name in STAGE.items():
        table = pd.read_pickle(SOURCE / name)
        table = table[table.date < '20250901'].copy()
        ps.al.check(table.columns)
        key = pd.MultiIndex.from_frame(table[['RACE_CODE', 'UMABAN']])
        assert key.isin(index.index).all(), name
        for column in ('figure_pre', 'figure_sd'):
            table[column] = index[f'{column}_p_{system}'].reindex(key).to_numpy()
        if system == 'public':
            max_fit_date = str(table.loc[table.date < ps.FIT_END, 'date'].max())
            table.attrs['meta'] = dict(table.attrs.get('meta', {}), max_source_date=max_fit_date)
        table.to_pickle(WORK / name)
        print('staged', system, len(table), flush=True)


def c3_worker(months):
    c3.MDIR = WORK / 'a2_c3_m'
    runs = pd.read_pickle(SOURCE / 'runs.pkl')
    races = pd.read_pickle(SOURCE / 'races.pkl')
    runs = runs[runs.date < c3.LAST_RUN2].reset_index(drop=True)
    races = races[races.date < c3.LAST_RUN2]
    import figure_index as fi
    import pace_expect as pe

    ageg = fi.load_ageg()
    c3._W.update(runs=runs, races=races, S=pe.load_source(runs, races), pe=pe, fi=fi, ageg=ageg,
                 Dfull=fi.Data(runs, races, ageg), pairs=c3.make_pairs(runs, races), figure_model=b2)
    c3.worker(months)


def publish_results():
    def read(name):
        return json.loads((WORK / name).read_text(encoding='utf-8'))

    first, second, third = (read(f'a2_c{i}.json') for i in (1, 2, 3))
    targets = {}
    for name, values in first['targets'].items():
        c3_value = third['primary']['targets'][name]['i_judged']
        conditions = {'C1': values['C1_pass'], 'C2': second['targets'][name]['C2_pass'], 'C3': bool(c3_value and c3_value['pass'])}
        targets[name] = dict(conditions, all_three=all(conditions.values()))
    matched = [name for name, values in targets.items() if values['all_three']]
    prior_signal = json.loads((SOURCE / 'a_signal.json').read_text(encoding='utf-8'))
    prior_targets = prior_signal['targets_meeting_all_three']
    a3_rules = json.loads((SOURCE / 'a3_signal.json').read_text(encoding='utf-8'))['rules']
    original_c3 = json.loads((SOURCE / 'a2_c3.json').read_text(encoding='utf-8'))['primary']
    built_months = third['primary']['months_built']
    unexpected_failures = sorted(set(original_c3['months_built']) - set(built_months))
    monthly_audit = {}
    for month in built_months:
        info = pd.read_pickle(c3.MDIR / f'{month}.pkl')['info']
        frames = info['figure_frames']
        assert all(frames[key]['rows_on_or_after_cut'] == 0 for key in ('par_and_norm_base_races', 'estimation_obs'))
        assert info['max_source_date_train'] < info['cut']
        monthly_audit[month] = {key: info[key] for key in ('cut', 'target_horses', 'max_source_date_train', 'figure_frames')}
    result = {
        'registered': ['outputs/v4/b_prereg.json A_recheck_7_6', 'outputs/v4/a_prereg.json'],
        'fit_end': {name: cut for name, (_, cut) in b2.SYSTEMS.items()} | {'C3': 'first day of each run-1 month'},
        'max_source_date': '20250831',
        'provisional_operational_choices': {
            'figure': 'replace the predictive mean and sd together, by RACE_CODE and UMABAN, in each original scale system',
            'C1_reference': 'do not refit the optional full per-period Pyro comparison',
            'C3': 'retain phase A race-level pace, mark norms and E2 leader-time references; refit B2 monthly excluding target horse runs',
            'C3_buckets': 'use the frozen B2 final structure at each cutoff, without monthly bucket selection',
        },
        'C1': first, 'C2': second, 'C3': third, 'C3_monthly_cutoff_audit': monthly_audit, 'targets': targets,
        'original_targets_meeting_all_three': prior_targets, 'targets_meeting_all_three': matched,
        'unexpected_C3_missing_months': unexpected_failures,
        'A3_carried_forward': a3_rules,
        'same_7_7_branch': bool(matched) == bool(prior_targets) if not unexpected_failures else None,
    }
    path = SOURCE / 'b2_a_recheck.json'
    path.write_text(json.dumps(result, ensure_ascii=False, indent=1, allow_nan=False), encoding='utf-8')
    print('7.6 targets:', matched, 'missing C3 months:', unexpected_failures, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('step', choices=('stage', 'fit', 'c1', 'c2', 'c3', 'collect'))
    parser.add_argument('jobs', nargs='*')
    parser.add_argument('--workers', type=int, default=1)
    args = parser.parse_args()
    setup()
    if args.step == 'stage':
        stage_tables()
    elif args.step == 'fit':
        registered_jobs = [job for job in fits.all_jobs() if not job.startswith('full_')]
        for job in args.jobs or registered_jobs:
            if job not in registered_jobs:
                parser.error(f'unregistered recheck fit: {job}')
            fits.run(job)
    elif args.step == 'c1':
        c1.prep()
        c1.c1()
    elif args.step == 'c2':
        tail.c2()
    elif args.step == 'c3':
        original = json.loads((SOURCE / 'a2_c3.json').read_text(encoding='utf-8'))['primary']
        months = args.jobs or sorted(original['months_built'] + [m['month'] for m in original['months_failed']])
        if args.workers == 1:
            c3_worker(months)
        else:
            with mp.get_context('spawn').Pool(args.workers) as pool:
                pool.map(c3_worker, [months[i::args.workers] for i in range(args.workers)])
        c3.agg_main()
    else:
        publish_results()


if __name__ == '__main__':
    main()
