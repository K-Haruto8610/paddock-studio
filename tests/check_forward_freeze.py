"""K6 区切り②の制作機用再検査。実績を開かず、保存済みの 12 月の発走前列だけを使う。"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts/v4')
from forward_q5e import load_frozen, predict  # noqa: E402


def require(ok, message):
    if not ok:
        raise ValueError(message)


def checked(path, digest):
    require(sha256(path.read_bytes()).hexdigest() == digest, f'SHA-256 不一致 {path}')
    return path


def record(path, digest):
    return json.loads(checked(path, digest).read_text(encoding='utf-8'))


def verify_files(folder, fixed_sha):
    path = folder / 'q5e27/fixed.json'
    new = record(path, fixed_sha)
    old_path = folder.parent / 'corner4/q5e/fixed.json'
    old = record(old_path, new['old_fixed'])
    replay = record(folder / 'replay/matched.json', new['replay'])
    inputs = record(folder / 'input/inputs.json', new['inputs'])
    stats = inputs['training']
    require(replay['matched'] == 20 and replay['mismatches'] == 0 and replay['end'] < new['start']
            and replay['old_fixed'] == new['old_fixed'] and replay['input'] == new['inputs']
            and replay['driver'] == new['driver'] and not any(inputs['comparison']['differences'].values())
            and (stats['races'], stats['rows'], stats['last_day']) ==
            (new['training_races'], new['training_rows'], new['training_last_day']), '再現・固定記録')
    ledger = checked(path.parent / 'sha256.txt', new['model_ledger'])
    expected = ''.join(f'{digest}  models/{name}\n' for name, digest in sorted(new['models'].items()))
    require(ledger.read_bytes() == expected.encode('ascii') and len(new['models']) == 20, '台帳の対応')
    for stage in ('first', 'direct', 'c4', 'goal'):
        for seed in range(42, 47):
            name = f'{stage}_s{seed}.txt'
            tag = 'q4' if stage in ('first', 'direct') else 'q5'
            key = ('cv/models/' if tag == 'q4' else '') + f'{stage}_f3_s{seed}.txt'
            original = old_path.parent.parent / old[tag + '_root'] / key
            copy = folder / 'replay/models' / name
            require(checked(copy, replay['files'][name]).read_bytes() ==
                    checked(original, old[tag + '_models'][key]).read_bytes(), name)
    frame = pd.read_pickle(checked(folder / 'input/december.pkl', inputs['files']['december.pkl']))
    require(frame.RACE_CODE.str.startswith('202612').all() and
            list(frame) == ['RACE_CODE', 'UMABAN', *new['columns']['first']] and
            len(frame) == inputs['december']['rows'] and
            frame.RACE_CODE.nunique() == inputs['december']['races'], '12 月の入力範囲')
    return frame, [('Q5e', old_path, new['old_fixed']), ('Q5e-27', path, fixed_sha)]


def smoke(model, frame, threads):
    result = predict(model, frame, threads=threads)
    require(list(result) == list(range(42, 47)), '系列')
    expected = set(zip(frame.RACE_CODE, frame.UMABAN))
    summaries = []
    for seed, groups in result.items():
        seen = []
        steps = residual = prob_error = win_error = top3_error = 0
        for n, group in groups.items():
            r = len(group['codes'])
            seen.extend(zip(np.repeat(group['codes'], n), group['nums'].ravel()))
            for key in ('first', 'c4', 'finish'):
                a = group[key]
                require(a.shape == (r, 512, n) and (np.sort(a, axis=-1) == np.arange(n)).all(),
                        (seed, n, key))
            p = group['prob']
            require(p.shape == (r, 512, n) and ((p >= 0) & (p <= 1)).all()
                    and np.array_equal(p.mean(axis=1), group['p'])
                    and np.array_equal((group['finish'] < 3).mean(axis=1), group['top3']),
                    (seed, n, '確率'))
            err = abs(group['p'] - group['c']).max(axis=1)
            require(np.isfinite(err).all() and (err < 1e-10).all() and (group['err'] < 1e-10).all()
                    and (group['steps'] <= 2000).all(), (seed, n, '調整'))
            steps = max(steps, int(group['steps'].max()))
            residual = max(residual, float(err.max()))
            prob_error = max(prob_error, float(abs(p.sum(axis=-1) - 1).max()))
            win_error = max(win_error, float(abs(group['p'].sum(axis=-1) - 1).max()))
            top3_error = max(top3_error, float(abs(group['top3'].sum(axis=-1) - 3).max()))
        require(len(seen) == len(expected) and set(seen) == expected, (seed, '対象'))
        require(max(prob_error, win_error, top3_error) <= 1e-9, (seed, '確率和'))
        summaries.append(dict(seed=seed, steps=steps, residual=residual, prob_error=prob_error,
                              win_error=win_error, top3_error=top3_error))
    return summaries


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--folder', type=Path, required=True)
    parser.add_argument('--fixed-sha256', required=True)
    parser.add_argument('--threads', required=True, type=int)
    args = parser.parse_args()
    data, versions = verify_files(args.folder, args.fixed_sha256)
    report = {'races': data.RACE_CODE.nunique(), 'rows': len(data)}
    for name, path, digest in versions:
        report[name] = smoke(load_frozen(name, path, digest), data, args.threads)
    print(json.dumps(report, indent=2, allow_nan=False))
