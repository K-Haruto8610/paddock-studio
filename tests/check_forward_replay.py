"""K6 制作機の検査。K3 extra の保存入力なら完全一致、作り直した入力なら確率の差を記録。"""
import argparse
from contextlib import nullcontext
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import time

import numpy as np
import pandas as pd

sys.path.insert(0, 'scripts/v4')
import forward_replay as fr  # noqa: E402
from forward_q5e import strength, first  # noqa: E402


KEY = ['RACE_CODE', 'UMABAN']
X = strength.columns('first')
SEEDS = first.SEEDS
TOL = 1e-9
Q3_LEDGER = '194365af414689344ff8e6fcac175d891e90bcd488fcd479ddea05ab1f554fb7'
Q5E_LEDGER = 'c15985f8ec8f055647e75300aa92b32c735df94eaeafa72c2a5a273ebb684362'
K10_INPUT = '040ff6444f58a7914b9587c80ade314930af84045ba29b6930e0768f29194014'


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def lock(path, digest):
    check(sha(path) == digest, path)
    return path


def ledger(path, digest):
    lines = lock(path, digest).read_text('utf8').splitlines()
    out = {k: h for h, k in (row.split('  ', 1) for row in lines)}
    check(len(lines) == len(out), path)
    return out


def save(path, data):
    with path.open('x', encoding='utf8', newline='\n') as f:
        json.dump(data, f, indent=2, allow_nan=False, ensure_ascii=False)
        f.write('\n')


def read_json(path):
    return json.loads(path.read_text('utf8'))


def check_features(new, old, report):
    """馬単位で照合。許容差は絶対値のみ。予想には新しい行をそのまま渡す。"""
    pd.testing.assert_frame_equal(new[KEY], old[KEY], check_exact=True, check_dtype=False, check_column_type=False)
    a, b = new[X].to_numpy(float), old[X].to_numpy(float)
    check(not np.isinf(a).any() and not np.isinf(b).any(), '無限大')
    mask = np.isnan(a) != np.isnan(b)
    diff = np.nan_to_num(abs(a - b), nan=0.)
    failures = []
    for i, j in np.argwhere(mask | (diff > TOL)):
        failures.append(dict(code=new.RACE_CODE.iat[i], number=int(new.UMABAN.iat[i]), column=X[j],
                             old=None if np.isnan(b[i, j]) else float(b[i, j]),
                             new=None if np.isnan(a[i, j]) else float(a[i, j])))
    stats = {k: dict(count=int(np.count_nonzero(d)), max_abs=float(d.max()),
                     missing_mismatch=int(m.sum())) for k, d, m in zip(X, diff.T, mask.T)}
    save(report, dict(columns=stats, failures=failures))
    check(not failures, f'入力の欠測または絶対差 1e-9 超 {len(failures)} 件 {report}')
    return {k: s for k, s in stats.items() if s['count']}


def prepare(work, dest, rebuilt):
    base = ledger(work / 'ability/q3score/sha256.txt', Q3_LEDGER)
    ref = work / 'ability/q3score/features.pkl'
    x = pd.read_pickle(lock(ref, base['q3score/features.pkl']))
    check(not {'fin', 'c4_order', 'first', 'odds', 'pop'} & set(x) and x.date.lt('20270101').all(), 'K4 入力')
    x = x.loc[x.batch.eq('extra')].sort_values(KEY).reset_index(drop=True)
    check(len(x) == 4324 and x.RACE_CODE.nunique() == 305 and x.loc[x.straight, 'RACE_CODE'].nunique() == 3
          and not x.duplicated(KEY).any() and not (x.straight & ~x.old).any(), 'extra 集合')
    live = x.loc[~x.old, KEY + X].reset_index(drop=True)
    check(live.RACE_CODE.nunique() == 274 and len(live) == 3896, '新表の集合')
    history = read_json(lock(work / 'stakes-review/input-sha.json', K10_INPUT))
    tables = {k: h for k, h in history.items() if 'outputs' in k}
    tables['legacy/figure_b2.pkl'] = '1bd9aa1a2997dfeabd2567290e4faa3c9df5bd1a0b6032ab84b127b4ea3525af'
    info = dict(archive=sha(ref), tables=tables, replaced=0, changed_features={})
    if rebuilt is not None:
        z, src = fr.read_inputs(rebuilt)
        check(list(z) == KEY + X and z.RACE_CODE.str[:8].lt('20270101').all(), '再作成の入力範囲')
        z = z.loc[z.RACE_CODE.isin(live.RACE_CODE)].sort_values(KEY).reset_index(drop=True)
        changed = check_features(z, live, dest.parent / 'input-differences.json')
        info.update(replaced=len(z), rebuilt=src['inputs'], rebuilt_features=src['features'], changed_features=changed)
        tables.update({'refreshed/' + k: v for k, v in src['tables'].items()})
        # K3 の乱数枠に必要な旧 31 戦（直線 3 戦を含む）だけは既存入力を残す。
        x = pd.concat([x.loc[x.old, KEY + X + ['straight']], z.assign(straight=False)], ignore_index=True)
    x = x[KEY + X + ['straight']].sort_values(KEY).reset_index(drop=True)
    dest.mkdir()
    x.to_pickle(dest / 'features.pkl')
    save(dest / 'inputs.json', dict(**info, features=sha(dest / 'features.pkl'),
                                    races=x.RACE_CODE.nunique(), rows=len(x)))
    return info


class Differences:
    """確率は系列を混ぜずに比較する。超過した競走は列・系列ごとの最大絶対差を残す。"""
    def __init__(self, exact):
        self.exact = exact
        self.maximum = {}
        self.counts = {}
        self.over = {}
        self.probabilities = set()

    def add(self, codes, seed, column, new, old, *, probability=False):
        check(new.shape == old.shape and len(new) == len(codes), (seed, column, '形状'))
        check(np.isfinite(new).all() and np.isfinite(old).all(), (seed, column, '非有限'))
        delta = abs(new.astype(float, copy=False) - old)
        peak = delta.reshape(len(codes), -1).max(axis=1)
        self.maximum[column] = max(self.maximum.get(column, 0.), float(peak.max()))
        self.counts[column] = self.counts.get(column, 0) + int(np.count_nonzero(delta))
        if probability:
            self.probabilities.add(column)
        if self.exact:
            check(not peak.any(), (seed, column, '保存入力で不一致', float(peak.max())))
        for i in np.flatnonzero(peak > TOL):
            values = self.over.setdefault(codes[i], {}).setdefault(str(seed), {})
            values[column] = max(values.get(column, 0.), float(peak[i]))

    def result(self):
        over_prob = sorted(code for code, by_seed in self.over.items()
                           if any(self.probabilities.intersection(cols) for cols in by_seed.values()))
        return dict(max_abs=self.maximum, difference_counts=self.counts, over_tolerance=self.over,
                    probability_max_abs={k: self.maximum[k] for k in sorted(self.probabilities)},
                    probability_exceeded=over_prob, probabilities_within_tolerance=not over_prob)


def positions(diff, codes, seed, stage, a, b):
    """K3 と同じ 0 始まり順位による前・中・後ろ。各順位の出現確率も別記。"""
    n = a.shape[2]
    for k, name in enumerate(('front', 'middle', 'back')):
        diff.add(codes, seed, stage + '_' + name, (3 * a // n == k).mean(axis=1),
                 (3 * b // n == k).mean(axis=1), probability=True)
    for k in range(n):
        diff.add(codes, seed, stage + '_rank_probability', (a == k).mean(axis=1),
                 (b == k).mean(axis=1), probability=True)


def verify(work, dest, *, exact):
    folder = work / 'corner4/q5escore'
    old = ledger(folder / 'sha256.txt', Q5E_LEDGER)

    def source(name):
        return lock(folder / name, old['q5escore/' + name])

    check(sum(k.startswith('q5escore/extra_') for k in old) == 136, 'extra 台帳')
    common = pd.read_pickle(source('extra_common.pkl'))
    manifest = read_json(dest / 'predictions.json')
    check(manifest['fixed'] == fr.FIXED['Q5e'] and manifest['name'] == 'Q5e'
          and manifest['seeds'] == list(SEEDS), '固定記録')

    def result(name):
        return lock(dest / name, manifest['files'][name])

    totals = dict(common=0, draw=0, redraw=0)
    subjects, straight = [], []
    byte_equal = 0
    diff = Differences(exact)
    for n, g in sorted(common.items()):
        take = g['take']
        codes = g['codes'][take]
        subjects.extend(codes.tolist())
        straight.extend(g['codes'][~take].tolist())
        with np.load(result(f'common/n{n}.npz'), allow_pickle=False) as got:
            check(set(got.files) == set(g), '共通表の列')
            for k, v in g.items():
                a = got[k]
                if k in ('codes', 'nums', 'take'):
                    check(np.array_equal(a, v), ('共通表', n, k))
                elif k == 'x':
                    check(np.allclose(a, v, rtol=0., atol=0. if exact else TOL, equal_nan=True), ('入力', n))
                else:
                    diff.add(codes, 'common', 'common_' + k, a, v, probability=k == 'c')
                totals['common'] += v.size
    check(manifest['races'] == subjects and manifest['straight'] == straight
          and len(subjects) == 302 and len(straight) == 3, '競走の順序')
    for seed in SEEDS:
        r = read_json(source(f'extra_{seed}.json'))
        check(r['common'] == sha(folder / 'extra_common.pkl') and r['seed'] == seed and r['races'] == 302
              and r['rows'] == 4274 and len(r['files']) == 2 * len(common), '系列')
        for f, h in r['files'].items():
            path = source(f'extra_{seed}/{f}')
            check(h == sha(path), '系列別ファイル')
            out = result(f's{seed}/{f}')
            byte_equal += int(sha(out) == h)
            if f.endswith('.npy'):
                a = np.load(out, allow_pickle=False)
                check(np.array_equal(a, np.load(path, allow_pickle=False)), (seed, f, '引き直し乱数'))
                totals['redraw'] += a.size
                continue
            g = common[int(Path(f).stem[1:])]
            codes = g['codes'][g['take']]
            with np.load(out, allow_pickle=False) as got, np.load(path, allow_pickle=False) as orig:
                check(set(got.files) == set(orig.files), '抽選の列')
                for k in got.files:
                    a, b = got[k], orig[k]
                    diff.add(codes, seed, k, a, b, probability=k in ('p', 'prob', 'top3'))
                    if k in ('first', 'c4'):
                        positions(diff, codes, seed, k, a, b)
                    totals['draw'] += a.size
    check(len(manifest['files']) == 143 and (not exact or byte_equal == 130), '予想の保存ファイル')
    return dict(races=302, rows=4274, straight=3, fields=len(common), seeds=5, arrays=totals,
                byte_identical=byte_equal, reference_seed_files=130, predictions=sha(dest/'predictions.json'),
                prediction_seconds=manifest['seconds'], **diff.result())


def run(work, out, rebuilt, threads):
    start = time.perf_counter()
    out.mkdir()
    dest, inp = out / 'predictions', out / 'inputs'
    info = prepare(work, inp, rebuilt)
    start_predict = time.perf_counter()
    fr.replay(inputs=inp, out=dest, name='Q5e', fixed=work / 'corner4/q5e/fixed.json',
              fixed_sha256=fr.FIXED['Q5e'], threads=threads)
    start_verify = time.perf_counter()
    output = verify(work, dest, exact=rebuilt is None)
    output.update(replaced=info['replaced'], changed_features=info['changed_features'],
                  total_seconds=time.perf_counter() - start, verify_seconds=time.perf_counter() - start_verify,
                  prepare_seconds=start_predict - start, driver=sha(Path(__file__)))
    save(out / 'verification.json', output)
    print(json.dumps(output, ensure_ascii=False, allow_nan=False), flush=True)


def main(argv=None):
    cmd = argparse.ArgumentParser(description=__doc__)
    cmd.add_argument('--work', type=Path, required=True)
    cmd.add_argument('--out', type=Path, help='新規出力先。省略時は検査後に一時フォルダーを削除')
    cmd.add_argument('--rebuilt', type=Path, help='新しい入力の出力先。省略時は K4 保存入力の完全一致を検査')
    cmd.add_argument('--threads', type=int, required=True)
    args = cmd.parse_args(argv)
    transient = args.out is None
    with tempfile.TemporaryDirectory(dir='.') if transient else nullcontext() as tmp:
        run(args.work, Path(tmp) / 'check' if transient else args.out, args.rebuilt, args.threads)


if __name__ == '__main__':
    main()
