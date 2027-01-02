"""K6 固定版。1 回の predict が K3 の 1 期間に相当する。実績は受け取らない。"""
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

if __package__:
    from . import chain_corner4 as q5, chain_corner4_e as ensemble, chain_corner4_n as draws
    from . import chain_first as first, chain_goal as goal, chain_strength as strength, chain_strength_q4 as q4
else:
    import chain_corner4 as q5
    import chain_corner4_e as ensemble
    import chain_corner4_n as draws
    import chain_first as first
    import chain_goal as goal
    import chain_strength as strength
    import chain_strength_q4 as q4


_KEY = ['RACE_CODE', 'UMABAN']
_COLUMNS = {**{k: strength.columns(k) for k in ('first', 'direct')},
            **{k: q5.columns(k) for k in ('c4', 'goal')}}
_SEEDS = first.SEEDS
_END = {'Q5e': '20241231', 'Q5e-27': '20261227'}


@dataclass(frozen=True)
class _Frozen:
    name: str
    models: dict
    k1: float
    k4: float
    g1: float
    g2: float


def _checked(path, digest):
    data = path.read_bytes()
    actual = sha256(data).hexdigest()
    if actual != digest:
        raise ValueError(f'SHA-256 不一致 {path}: {actual} != {digest}')
    return data.decode('utf-8')


def _model_paths(name, folder, record):
    """旧版の 2 つの保存先は corner4 基準。新版は固定記録と同じ場所の models。"""
    if name == 'Q5e':
        if (record['q4_root'], record['q5_root']) != ('../ability', 'q5cv/models'):
            raise ValueError('Q5e の保存先が不一致')
        groups = [(folder.parent / record['q4_root'], record['q4_models'],
                   'cv/models/{}_f3_s{}.txt', ('first', 'direct')),
                  (folder.parent / record['q5_root'], record['q5_models'],
                   '{}_f3_s{}.txt', ('c4', 'goal'))]
    else:
        if record['trees'] != {key: 200 for key in record['models']}:
            raise ValueError('Q5e-27 の木の本数が不一致')
        groups = [(folder / 'models', record['models'], '{}_s{}.txt', _COLUMNS)]
    for root, hashes, pattern, stages in groups:
        names = {pattern.format(k, s): (k, s) for k in stages for s in _SEEDS}
        if set(hashes) != set(names):
            raise ValueError(f'{name} の学習物の一覧が不一致')
        for key, (stage, seed) in names.items():
            yield stage, seed, root / key, hashes[key]


def load_frozen(name, fixed_path, fixed_sha256):
    """Q5e または Q5e-27 を明示し、固定報告の SHA-256 から固定記録と 20 本を照合する。"""
    if name not in _END:
        raise ValueError(f'未登録の学習物 {name}')
    path = Path(fixed_path)
    f = json.loads(_checked(path, fixed_sha256))
    expected = dict(selected=name, seeds=list(_SEEDS), columns=_COLUMNS,
                    k1=1., k4=.95, g1=1.32, g2=1.08, pivot=.1,
                    draws=[draws.DRAWS, 1], min_draws=draws.MIN_DRAWS,
                    rng='default_rng(seed) per period', grouping='field asc, RACE_CODE asc, UMABAN asc',
                    order=['normal_first', 'normal_c4', 'gumbel_goal'], max_iter=2000, tolerance=1e-10,
                    training_start='20210701', training_end=_END[name])
    for key, value in expected.items():
        if f[key] != value or isinstance(f[key], bool):
            raise ValueError(f'{name} の固定記録が不一致 {key}')
    if not 0 < 8 * f['training_races'] <= f['training_rows'] <= 18 * f['training_races']:
        raise ValueError('学習戦数または頭数が不正')

    import lightgbm as lgb
    if lgb.__version__ != '4.6.0':
        raise ValueError('LightGBM の版が不一致')
    models = {k: {} for k in _COLUMNS}
    for stage, seed, file, digest in _model_paths(name, path.parent, f):
        text = _checked(file, digest)
        model = lgb.Booster(model_str=text)
        if (model.num_trees() != 200 or model.feature_name() != _COLUMNS[stage]
                or f'[seed: {seed}]' not in text.splitlines()):
            raise ValueError(f'木・列順・系列が不一致 {file}')
        models[stage][seed] = model
    return _Frozen(name, models, f['k1'], f['k4'], f['g1'], f['g2'])


def _inputs(frame):
    cols = _KEY + _COLUMNS['first']
    if frame.empty or list(frame) not in (cols, cols + ['straight']):
        raise ValueError('キーと発走前の 87 列を固定順で指定する')
    # K2 の過去走、K4 の H4 は未観測のまま渡す。K10 では取消後の馬番が飛びうる。
    optional = {*first.PLUS[:6], 'rider_switch', *first.GROUPS[3], *first.GROUPS[4], *strength.GROUPS[4]}
    if (frame[[k for k in cols if k not in optional]].isna().any().any()
            or np.isinf(frame[_COLUMNS['first']].to_numpy(float)).any()
            or not pd.api.types.is_string_dtype(frame.RACE_CODE)
            or not frame.RACE_CODE.str.fullmatch('[0-9]{16}').all()
            or not pd.api.types.is_integer_dtype(frame.UMABAN) or not frame.UMABAN.between(1, 18).all()
            or frame.duplicated(_KEY).any() or not frame.field.between(2, 18).all()):
        raise ValueError('発走前の必須値・競走コード・馬番・頭数が不正')
    if 'straight' in frame and (not pd.api.types.is_bool_dtype(frame.straight)
                                or frame.straight.isna().any() or frame.straight.all()):
        raise ValueError('直線区分が不正または角のある競走がない')
    by = frame.groupby('RACE_CODE')
    common = ['distance', 'surface', 'cls', 'going'] + (['straight'] if 'straight' in frame else [])
    if (not by.UMABAN.transform('size').eq(frame.field).all()
            or not by[common].nunique().eq(1).all().all()):
        raise ValueError('競走内の頭数・条件が不一致')
    return frame.sort_values(_KEY)


def _goal_grid(model, x, threads):
    """馬、最初の角の順位、4 角の順位の順。入力の末尾 2 列は 0 始まり順位 / 頭数。"""
    r, n, width = x.shape
    a = np.empty((r, n, n, n, width + 2))
    a[..., :width] = x[:, :, None, None, :]
    a[..., width] = np.arange(n)[:, None] / n
    a[..., width + 1] = np.arange(n) / n
    scores = model.predict(a.reshape(-1, width + 2), raw_score=True, num_threads=threads)
    return scores.reshape(r, n, n, n)


def _simulate(frozen, seed, x, corners, c, noise, threads):
    n = x.shape[1]
    table = _goal_grid(frozen.models['goal'][seed], x, threads)
    run = ensemble.simulate(*corners, table, c, frozen.k1, frozen.k4, noise)
    for key in ('first', 'c4', 'finish'):
        if not (np.sort(run[key], axis=-1) == np.arange(n)).all():
            raise ValueError(f'{key} の抽選が順位の置換でない')
    p = goal._probability(goal._probability(run['prob']).mean(axis=1))
    top3 = (run['finish'] < 3).mean(axis=1)
    if (not np.all(abs(p - c) < 1e-10) or not np.all(run['err'] < 1e-10)
            or not np.all(run['steps'] <= 2000) or not np.all(top3.sum(axis=1) == min(3, n))):
        raise ValueError('勝率の調整または 3 着内確率の和が不正')
    return dict(**run, goal=table, p=p, c=c, top3=top3, rank=run['finish'].mean(axis=1))


def predict(model, frame, *, threads):
    """load_frozen の戻り値と、1 期間分の DataFrame (RACE_CODE, UMABAN, 発走前 87 列) を渡す。

    K6 は角のある競走のみ。K3 の再現に限り末尾の真偽列 straight で直線の乱数枠を残せる。
    頭数・競走コード・馬番の昇順で抽選し、直線を除いて {系列: {頭数 n: 次の辞書}} を返す。
    R はその頭数の対象戦数。順位は 0 始まり。馬の軸は nums の順。

    (R,) codes 競走コード、steps 調整回数、err 最大残差
    (R,n) nums 馬番、p 平均勝率、c 目標勝率、rank 平均着順、top3 3 着内確率、adjustment 調整量
    (R,512,n) first 最初の角、c4 4 角、finish 着順、prob 各組の調整後勝率、redraw 引き直し用正規乱数
    (R,n,n,n) goal 馬・最初の角の順位・4 角の順位ごとのゴールの生点数
    """
    if (isinstance(threads, (bool, np.bool_)) or not isinstance(threads, (int, np.integer))
            or not 1 <= threads <= 20):
        raise ValueError('並列数が不正')
    rows = _inputs(frame)
    result = {s: {} for s in _SEEDS}
    rng = {s: np.random.default_rng(s) for s in _SEEDS}
    masks = {}
    for size, t in rows.groupby('field', sort=True):
        n = int(size)
        r = len(t) // n
        take = ~t.straight.to_numpy(bool)[::n] if 'straight' in t else np.ones(r, dtype=bool)
        masks[n] = take
        if take.any():
            x = t[_COLUMNS['first']].to_numpy(float).reshape(r, n, 87)[take]
            base = np.ascontiguousarray(x.reshape(-1, 87))
            raw = [model.models['direct'][s].predict(base, raw_score=True, num_threads=threads)
                   for s in _SEEDS]
            c = q4.target(q4.baseline(np.stack(raw).reshape(len(_SEEDS), len(x), n)), model.g1, model.g2)
            corners = ensemble.predict_corners(model.models['first'], model.models['c4'], x, threads=threads)
        for s in _SEEDS:
            noises = draws.noise(rng[s], r, n)
            if not take.any():
                continue
            # 乱数を頭数ごとに全戦分引いた後、ゴールの 89 列の展開だけを 40 戦ずつに分ける。
            if not take.all():
                noises = tuple(z[take] for z in noises)
            parts = []
            for start in range(0, len(x), 40):
                sl = slice(start, start + 40)
                parts.append(_simulate(model, s, x[sl], tuple(a[sl] for a in corners), c[sl],
                                       tuple(z[sl] for z in noises), threads))
            group = {key: np.concatenate([p[key] for p in parts]) for key in parts[0]}
            group['codes'] = t.RACE_CODE.to_numpy()[::n][take]
            group['nums'] = t.UMABAN.to_numpy().reshape(r, n)[take]
            result[s][n] = group
    # K3 と同じく全頭数の通常抽選に続けて、実際の最初の角を渡す検査用の乱数だけ用意する。
    for s in _SEEDS:
        for n, take in masks.items():
            z = rng[s].standard_normal((len(take), draws.DRAWS, n))
            if take.any():
                result[s][n]['redraw'] = z[take]
    return result
