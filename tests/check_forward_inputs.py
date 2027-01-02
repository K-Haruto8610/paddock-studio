"""制作機用。保存入力と K3、各開催日の前日で切った原表からの独立再計算を照合する。"""
import argparse
from importlib import import_module
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time

import numpy as np
import pandas as pd

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path[:0] = [str(SCRIPTS / 'v4'), str(SCRIPTS)]


def local(name, parent=SCRIPTS / 'v4'):
    # K8 の推定器や DB 接続は制作機用。読んだコードが検収対象のツリーにあることを確認する。
    module = import_module(name)
    if Path(module.__file__).resolve() != parent / (name + '.py'):
        raise ValueError(f'検査対象のツリーと異なるファイル {name}')
    return module


fi, rt = local('forward_inputs'), local('refresh_tables')
COLUMNS, HIST, RACE, KEY = fi.COLUMNS, fi.HIST, fi.RACE, fi.KEY
CUT, FROZEN, SOURCES = rt.CUT, rt.FROZEN, rt.SOURCES
require, digest = rt.require, rt.digest

K3_LEDGER = '194365af414689344ff8e6fcac175d891e90bcd488fcd479ddea05ab1f554fb7'
TOL = 1e-9


def prior_weight(cursor, card, impute):
    """D より前の実測だけを取得。直近の有効値がなければ固定中央値。"""
    data = local('data')
    day = card.date.iat[0]
    cursor.execute("""SELECT u.KETTO_TOROKU_BANGO, CONCAT(r.KAISAI_NEN,r.KAISAI_GAPPI), u.BATAIJU
        FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE)
        WHERE r.KAISAI_NEN BETWEEN '2020' AND %s AND CONCAT(r.KAISAI_NEN,r.KAISAI_GAPPI) < %s
        AND r.KEIBAJO_CODE BETWEEN '01' AND '10' AND r.TRACK_CODE BETWEEN '10' AND '29'
        AND u.KETTO_TOROKU_BANGO IN %s ORDER BY r.RACE_CODE,u.UMABAN""",
                   (day[:4], day, card.horse.tolist()))
    history = pd.DataFrame(cursor.fetchall(), columns=['KETTO_TOROKU_BANGO', 'date', 'BATAIJU'])
    require(history.date.lt(day).all() and card.date.eq(day).all(), '馬体重の締切')
    blank = pd.DataFrame({'KETTO_TOROKU_BANGO': card.horse, 'date': day, 'BATAIJU': ''})
    prior, _ = data.body_weight_prior(pd.concat([history, blank], ignore_index=True))
    values = prior.reindex(pd.MultiIndex.from_arrays([card.horse, card.date])).to_numpy(float, copy=True)
    for i in np.flatnonzero(np.isnan(values)):
        key = f'{int(card.age.iat[i])}-{int(card.sex.iat[i])}'
        values[i] = impute['impute_median_by_age_sex'].get(key, impute['impute_overall_median'])
    return values


def ratings(raw, card):
    """確定済みの過去走だけでレーティングを求め、当日の仮着順を作らない。"""
    ri = local('rating_index', SCRIPTS)
    require(raw.date.lt(card.date.min()).all(), 'レーティングの締切')
    src = raw[KEY + ['date', 'KETTO_TOROKU_BANGO', 'KAKUTEI_CHAKUJUN']].copy()
    src['normal'] = raw.IJO_KUBUN_CODE.fillna('0').str.strip().isin(ri.NORMAL_IJO)
    _, state = ri.ratings(src, return_state=True)
    return [ri.rating_of(state, h) for h in card.horse]


def pace_model(u, r):
    """K8 と同じく未保存のペース推定器のみ、固定締切で復元する。"""
    pe = local('pace_expect')
    source = pe.load_source(u.loc[u.date < CUT], r.loc[r.date < CUT])
    return pe.fit_at(source, CUT, '00000000').model


def by_day(card, prior, races, ages, model, pace, widths):
    """D の時計・通過・着順は空欄のまま。B2 の公開 p の事前分布・共変量のみを使う。"""
    pe = local('pace_expect')
    fb = local('figure_b2')
    day = card.date.iat[0]
    require(card.date.eq(day).all() and prior.date.lt(day).all() and races.date.lt(day).all(),
            '同日以降の履歴')
    q = card.reset_index(drop=True).copy()
    q[HIST] = fi.s0(prior, races, q, widths)
    old = prior.loc[prior.horse.isin(q.horse)]
    blank = q[KEY+['horse', 'date', 'age', 'rating_pre']].assign(normal=False)
    both = pd.concat([old, blank], ignore_index=True)
    new = q.drop_duplicates('RACE_CODE').set_index('RACE_CODE')
    all_races = pd.concat([races, new[RACE+['date']].assign(complete=False, early3=np.nan)])
    source = pe.load_source(both, all_races)
    features = pe.build_features(source, CUT, '00000000')
    pred = pace.predict(features.loc[new.index, pe.pm.PACE_FEATURES])
    q['pace_expected'] = q.RACE_CODE.map(pd.Series(pred, index=new.index)).astype(np.float32)
    age = pd.concat([ages, new[['ageg', 'RACE_BANGO']]])
    data = fb.Data(both, all_races, age)
    obs = (data.t.early3 - model.scales.norm(data.t)).to_numpy(float)[data.rpos]
    x, z = fb.covariates(data, model.thr, obs)
    y = both.Fadj_p_public.to_numpy(float)[data.orig]
    idx = np.argsort(data.orig)[len(old):]
    require(np.isnan(obs[idx]).all() and np.isnan(y[idx]).all(), '対象日の観測値が混入')
    out = fb.kalman_b2(data, y, x, z, model.prms['p'], model.kept)
    q['figure_sd'] = out['figure_sd'][idx]
    q['fig_pre_ctx'] = out['figure_pre'][idx] + out['nofeat_ctx'][idx]
    return q.loc[q.starter.eq(1)].reset_index(drop=True)


def truncated(root, day, model, pace):
    """対象日以降を捨てた走表・レース表・B2・F0 から再計算する。"""
    schema = json.loads((root / 'v4/schema.json').read_bytes())
    impute = schema['data_meta']['body_weight']
    widths = {int(k): v for k, v in schema['transitions_meta']['widths'].items()}
    require(model.scales.cut == impute['impute_fit_end'] == schema['transitions_meta']['fit_end'] == CUT,
            '公開系の締切')
    u, r, raw = fi.load_history(root, day)
    require(all(table.date.max() < day for table in [u, r, raw]), '打ち切り失敗')
    if pace is None:
        pace = pace_model(u, r)
    with fi.connect() as db, db.cursor() as cursor:
        card = fi.read_card(cursor, day, day)
        fam = fi.pedigree(cursor, sorted(set(u.loc[u.normal & u.fin.notna(), 'horse']) | set(card.horse)))
        card['rating_pre'] = ratings(raw, card)
        ages = raw.drop_duplicates('RACE_CODE').set_index('RACE_CODE')[['ageg', 'RACE_BANGO']]
        q = by_day(card, u, r, ages.loc[r.index], model, pace, widths)
        q['bw_prior'] = prior_weight(cursor, q, impute)
    return fi.assemble(q, u, r, fam), pace, dict(runs=u.date.max(), races=r.date.max(), raw=raw.date.max())


def compare(ref, got, path):
    a, b = [z.set_index(KEY)[COLUMNS].sort_index() for z in (ref, got)]
    require(len(a) and a.index.is_unique and b.index.is_unique and a.index.tolist() == b.index.tolist(),
            '比較対象のキー不一致')
    x, y = a.to_numpy(float), b.to_numpy(float)
    require(not np.isinf(x).any() and not np.isinf(y).any(), '無限大')
    missing = np.isnan(x) != np.isnan(y)
    delta = np.abs(x-y)
    over = (delta > TOL) | missing
    changed = (delta > 0) | missing
    detail = {}
    with path.open('x', encoding='utf8') as log:
        for j, col in enumerate(COLUMNS):
            if not changed[:, j].any():
                continue
            detail[col] = dict(changed=int(changed[:, j].sum()), max=float(np.nanmax(delta[:, j], initial=0)),
                               over=int(over[:, j].sum()), missing=int(missing[:, j].sum()))
            for i in np.flatnonzero(changed[:, j]):
                code, num = a.index[i]
                row = dict(RACE_CODE=code, UMABAN=int(num), column=col, over=bool(over[i, j]),
                           reference=None if np.isnan(x[i, j]) else float(x[i, j]),
                           test=None if np.isnan(y[i, j]) else float(y[i, j]))
                print(json.dumps(row, allow_nan=False), file=log)
    return dict(races=a.index.get_level_values(0).nunique(), rows=len(a), cells=a.size,
                changed=int(changed.sum()), missing=int(missing.sum()), over=int(over.sum()), columns=detail)


def reference(folder):
    ledger = folder / 'sha256.txt'
    require(digest(ledger) == K3_LEDGER, 'K3 台帳の SHA-256 不一致')
    files = {n: h for h, n in (line.split('  ', 1) for line in ledger.read_text(encoding='utf8').splitlines())}
    require(digest(folder / 'features.pkl') == files['q3score/features.pkl'], 'K3 入力の SHA-256 不一致')
    z = pd.read_pickle(folder / 'features.pkl')
    a = z.loc[~z.old]
    require(len(a) == 3896 and a.RACE_CODE.nunique() == 274 and not a.straight.any()
            and a.loc[a.N, 'RACE_CODE'].nunique() == 270 and a.loc[a.S, 'RACE_CODE'].nunique() == 28
            and a.loc[a.S & a.N, 'RACE_CODE'].nunique() == 24 and (a.S | a.N).all(), 'K3 の対象')
    return a


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tables', required=True, type=Path)
    parser.add_argument('--inputs', required=True, type=Path)
    parser.add_argument('--days', nargs='+', type=rt.check_tables.target_day, required=True)
    parser.add_argument('--reference', type=Path, help='2026 年の検収時のみ K3 の q3score を指定')
    parser.add_argument('--out', type=Path, help='明細を残す場合のみ、新しいフォルダーを指定')
    args = parser.parse_args(argv)
    if args.out is None:
        with TemporaryDirectory(dir='.') as tmp:
            args.out = Path(tmp) / 'check'
            return run(args)
    return run(args)


def run(args):
    started = time.monotonic()
    saved = json.loads((args.inputs / 'inputs.json').read_bytes())
    tables = fi.manifest(args.tables, saved['end'])
    require(saved['tables'] == tables['files'] and saved['complete'] == digest(args.tables / 'complete.json')
            and saved['features'] == digest(args.inputs / 'features.pkl'), '入力または表の台帳不一致')
    x = pd.read_pickle(args.inputs / 'features.pkl')
    require(list(x) == KEY + COLUMNS and saved['races'] == x.RACE_CODE.nunique() and saved['rows'] == len(x),
            '保存入力に異常')
    require(len(set(args.days)) == len(args.days) and set(args.days) <= set(saved['dates']), '検査対象日')
    args.out.mkdir(parents=True, exist_ok=False)
    checks = {}
    if args.reference:
        ref = reference(args.reference)
        checks['k3'] = compare(ref, x[x.RACE_CODE.isin(ref.RACE_CODE)], args.out / 'k3.jsonl')
        print('K3', checks['k3'], flush=True)
    for name in ('b2_models.pkl', 'b2_kept_buckets.json'):
        require(digest(FROZEN / name) == SOURCES[name], 'B2 係数不一致')
    model = rt.frozen_pack()['models']['public']
    pace = None
    for day in sorted(args.days):
        now = time.monotonic()
        y, pace, before = truncated(args.tables, day, model, pace)
        check = compare(x.loc[x.RACE_CODE.str.startswith(day)], y, args.out / (day + '.jsonl'))
        checks[day] = dict(**check, last=before, elapsed=round(time.monotonic()-now, 3))
        print(day, checks[day], flush=True)
    report = dict(tolerance=TOL, features=saved['features'], elapsed=round(time.monotonic()-started, 3),
                  checks=checks, code=digest(Path(__file__)))
    (args.out / 'check.json').write_text(json.dumps(report, indent=2, allow_nan=False) + '\n', encoding='utf8')
    print('elapsed', report['elapsed'], flush=True)
    require(not any(v['over'] for v in checks.values()), '欠測差または許容差を超える差あり。明細を参照')


if __name__ == '__main__':
    main()
