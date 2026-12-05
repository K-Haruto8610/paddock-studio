"""v4 A2: Pyro fits (A1's fit_svi and stopping rule; nothing re-implemented).

  python -I scripts/v4/a2_fits.py list
  python -I scripts/v4/a2_fits.py run JOB [JOB ...]      -> outputs/v4/a2_fit_<JOB>.pt  (skipped when the file exists: resumable)

Jobs
  null_<P1|P2>_<S0..S3>   per-period null model (cfg drop_jockey: horse effect + state/context/ability part), in-period scales, seed 0
  full_<P1|P2>_<S0..S3>   per-period full A1 model, one init (seed 0), reference only (the judged C1 statistic is the EB estimator)
  pubt_<S0..S3>_s<42|7>   public-system t model (all rows before 20250601), seed 42 / 7  (C2)
  pubo_<S1..S3>_s<42|7>   public-system ordinal-logit model (+/-0.2 s band labels), seed 42 / 7  (C2)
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
import policy_signal as ps  # noqa: E402

OUT = ps.OUT
CLASSES = ps.CLASSES


def all_jobs():
    jobs = [f'null_{p}_{c}' for p in ('P1', 'P2') for c in CLASSES]
    jobs += [f'full_{p}_{c}' for p in ('P1', 'P2') for c in CLASSES]
    jobs += [f'pubt_{c}_s{s}' for c in CLASSES for s in (42, 7)]
    jobs += [f'pubo_{c}_s{s}' for c in CLASSES[1:] for s in (42, 7)]
    return jobs


def fit_path(job):
    return OUT / f'a2_fit_{job}.pt'


def period_rows(per, cls):
    t = pd.read_pickle(OUT / f'a2_table_{per}.pkl')
    ps.al.check(t.columns)
    return t[t.seg_cat == cls].reset_index(drop=True), t.attrs['meta']


def public_rows(cls):
    t, meta = ps.load_table(cls)    # rows before 20250601 only; al.check inside
    return t, meta


def run(job, cap=20000, batch=8192):
    path = fit_path(job)
    if path.exists():
        print('skip', job, flush=True)
        return
    kind = job.split('_')[0]
    logf = open(OUT / 'logs' / f'a2_fit_{job}.log', 'a', encoding='utf-8')

    def log(s):
        logf.write(s + '\n')
        logf.flush()
    t0 = time.time()
    if kind in ('null', 'full'):
        _, per, cls = job.split('_')
        df, meta = period_rows(per, cls)
        scales = ps.prepare_scales(df, cls, meta['max_source_date'])
        cfg = {'lik': 't', 'rank': 10}
        if kind == 'null':
            cfg['drop_jockey'] = True
        seed = 0
        extra = {'period': per, 'rows': int(len(df)), 'max_source_date': meta['max_source_date'], 'fit_end': {'P1': '20240101', 'P2': '20250601'}[per],
                 'kind': kind}
    else:
        parts = job.split('_')
        cls, seed = parts[1], int(parts[2][1:])
        df, meta = public_rows(cls)
        scales = ps.prepare_scales(df, cls, meta.get('max_source_date'))
        cfg = {'lik': 't' if kind == 'pubt' else 'ordinal', 'rank': 10}
        extra = {'rows': int(len(df)), 'max_source_date': meta.get('max_source_date'), 'fit_end': ps.FIT_END, 'kind': kind}
    ids = ps.build_ids(df)
    D = ps.make_design(df, scales, ids)
    T = ps.to_device(D)
    log(f'== {job} rows {len(df)} P {T["P"]} J {T["J"]} K {T["K"]} seed {seed} cfg {cfg}')
    fit = ps.fit_svi(T, cfg, seed=seed, cap=cap, batch=batch, log=log)
    extra['seconds_total'] = round(time.time() - t0, 1)
    ps.save_fit(fit, scales, path, extra)
    log('done')
    print('done', job, fit['steps'], fit['stop'], fit['seconds'], flush=True)


def main():
    sys.stdout.reconfigure(encoding='utf-8')
    if sys.argv[1] == 'list':
        print('\n'.join(all_jobs()))
        return
    assert sys.argv[1] == 'run'
    for j in sys.argv[2:]:
        assert j in all_jobs(), j
        run(j)


if __name__ == '__main__':
    main()
