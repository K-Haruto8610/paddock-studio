"""良馬場の運びと終盤のペース変化を、他馬のその後の湿乾差と対応付ける。"""
import numpy as np
import pandas as pd

if __package__:
    from . import wet_family
else:
    import wet_family

CORNERS = ['r1', 'r2', 'r3', 'r4']
FEATURES = ['styleFront', 'styleGain', 'accelSec']


def _features(use, past):
    """最初の角と4角までの変化、終盤600mでどれだけ速くなったか。全て過去走。"""
    rows = use[['RACE_CODE', 'date', 'horse', 'wet', 'diff']].copy()
    if rows.duplicated(['RACE_CODE', 'horse']).any():
        raise ValueError('同一レースで同じ馬の過去走が重複')
    ranks = use[CORNERS].astype(float)
    if ((ranks < 0) | (ranks > 1)).any(axis=None):
        raise ValueError('過去の正規化コーナー順位が0〜1の範囲外')
    # 直線や観測できない角に順位を仮定しない。4角だけの走には順位変化がない。
    first = ranks.iloc[:, :3].bfill(axis=1).iloc[:, 0]
    rows['styleFront'] = 1 - first.fillna(ranks.r4)
    rows['styleGain'] = first - ranks.r4
    pace_change = (use.soha - use.last3) * 600 / use.RACE_CODE.map(past.distance).sub(600) - use.last3
    if not np.isfinite(pace_change).all() or not np.isfinite(rows['diff']).all():
        raise ValueError('過去走の時計が非有限値')
    rows['accelSec'] = (pace_change - pace_change.groupby(rows.RACE_CODE).transform('median')).clip(-4, 4)
    return rows.sort_values(['horse', 'date', 'RACE_CODE'])


def _recent(rows):
    return rows.groupby('horse').tail(3).groupby('horse')[FEATURES]


def _fit(rows, targets):
    """説明用の良走と、差の基準となる良走は、初めて道悪を走った日で分ける。"""
    peers = rows[~rows.horse.isin(targets)]
    first_wet = peers[peers.wet].groupby('horse').date.min()
    if first_wet.empty:
        return 0, None
    cutoff = peers.horse.map(first_wet)
    before = _recent(peers[peers.date < cutoff]).median()
    wet = peers[peers.wet].groupby('horse')['diff']
    dry = peers[~peers.wet & (peers.date > cutoff)].groupby('horse')['diff']
    data = before.assign(delta=(wet.median() - dry.median()).clip(-2, 2),
                         n=pd.concat([wet.size(), dry.size()], axis=1).min(axis=1)).dropna()
    if len(data) < 30:
        return len(data), None
    x = data[FEATURES].to_numpy(float)
    y = data.delta.to_numpy(float)
    weights = (data.n / (data.n + 4)).to_numpy(float)
    center = np.average(x, axis=0, weights=weights)
    scale = np.sqrt(np.average((x-center)**2, axis=0, weights=weights))
    # 一定の列は回帰から落とし、予測でもその寄与をゼロにする。
    scale[scale < 1e-8] = np.inf
    z = np.clip((x - center) / scale, -3, 3)
    z -= np.average(z, axis=0, weights=weights)
    ztw = z.T * weights
    coeff = np.linalg.solve(ztw @ z + 40*np.eye(len(FEATURES)), ztw @ (y - np.average(y, weights=weights)))
    return len(data), (center, scale, coeff)


def _motion(sample, counts, model):
    """情報のない項は寄与なし。全馬共通の切片は馬場全体の推定と重複するため加えない。"""
    values = sample.to_numpy(float)
    n = counts.to_numpy(int)
    terms = np.zeros(len(FEATURES))
    if model is not None:
        center, scale, coeff = model
        z = np.clip((values - center) / scale, -3, 3)
        terms = np.where(n > 0, z * coeff * n / (n+2), 0.)
    style = float(terms[0] + terms[1])
    accel = float(terms[2])
    return dict(stylePrior=style, accelPrior=accel, motionPrior=style+accel, styleN=int(n[0]),
                gainN=int(n[1]), accelN=int(n[2]),
                **{k:float(v) if np.isfinite(v) else None for k, v in zip(FEATURES, values, strict=True)})


def estimate(field, use, past, *, cutoff, pedigree=None, pymysql_kwargs=None):
    """本人の比較が乏しければ、良の走りと同父・同母父の他馬からの事前推定を多く使う。"""
    targets = field.horse.astype(str).tolist()
    if (not targets or len(targets) != len(set(targets)) or not field.UMABAN.is_unique
            or (use.date > cutoff).any() or not (use.RACE_CODE.str[:8] == use.date).all()):
        raise ValueError('適性推定の対象馬または過去走の時点が不正')
    rows = _features(use, past)
    if (pedigree is None) == (pymysql_kwargs is None):
        raise ValueError('血統表または既存のDB接続設定の一方だけを指定')
    if pedigree is None:
        pedigree = wet_family.load_pedigree(sorted(set(targets).union(rows.horse)), pymysql_kwargs)
    families = wet_family.family_signals(rows, targets, pedigree, cutoff)
    peer_count, model = _fit(rows, targets)
    own = rows[rows.horse.isin(targets)]
    recent = _recent(own[~own.wet])
    medians = recent.median().reindex(targets)
    counts = recent.count().reindex(targets, fill_value=0)
    horses = {}
    for num, horse in zip(field.UMABAN, targets, strict=True):
        family = families[horse]
        motion = _motion(medians.loc[horse], counts.loc[horse], model)
        available = model is not None and motion['accelN'] > 0
        has_family = (family['sireN'] + family['damSireN']) > 0
        family_weight = (0.5 if available else 1.) if has_family else 0.
        prior = float(np.clip(family_weight*family['familyPrior'] + (1-family_weight)*motion['motionPrior'], -.5, .5))
        sample = own[own.horse == horse]
        wet, dry = sample.loc[sample.wet, 'diff'], sample.loc[~sample.wet, 'diff']
        n = min(len(wet), len(dry))
        delta = (wet.median() - dry.median()) if n else 0.
        direct = float(np.clip(delta * n / (n + 4), -.5, .5))
        sensitivity = float(np.clip(direct + 4/(n+4) * prior, -.5, .5))
        horses[str(int(num))] = dict(method='wet-fit/v1', wetN=len(wet), dryN=len(dry),
                                     direct=direct, ownWeight=n/(n+4), sensitivity=sensitivity,
                                     prior=prior, familyWeight=family_weight, peerN=peer_count,
                                     **motion, **family)
    return horses
