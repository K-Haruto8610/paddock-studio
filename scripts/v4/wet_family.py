"""父・母父別に、前日以前の他馬の良と道悪の成績差を縮約する。"""
from datetime import datetime
import re

import numpy as np
import pandas as pd


def _read_masters(cursor, ids):
    # 成績集計や更新日時は使わない。名前は説明用で、照合キーは登録番号だけ。
    out = {}
    for start in range(0, len(ids), 3000):
        batch = ids[start:start + 3000]
        cursor.execute("""SELECT KETTO_TOROKU_BANGO,
            KETTO1_HANSHOKU_TOROKU_BANGO, KETTO1_BAMEI,
            KETTO5_HANSHOKU_TOROKU_BANGO, KETTO5_BAMEI
            FROM kyosoba_master2 WHERE KETTO_TOROKU_BANGO IN %s""", (batch,))
        for horse, s, sn, ds, dsn in cursor.fetchall():
            if horse in out:
                raise ValueError(f'競走馬マスターの重複 {horse}')
            if any(not isinstance(v, str) or not re.fullmatch('[0-9]{10}', v) for v in (s, ds)):
                raise ValueError(f'父または母父の登録番号が不正 {horse}')
            if not (sn and sn.strip() and dsn and dsn.strip()):
                raise ValueError(f'父または母父の名前が未収録 {horse}')
            # 国外登録馬等の全桁0は照合対象外。他の全桁0と同じ家系にはしない。
            out[horse] = dict(sire=None if s == '0000000000' else s, sireName=sn.strip(),
                              damSire=None if ds == '0000000000' else ds, damSireName=dsn.strip())
    if set(ids) != set(out):
        raise ValueError(f'競走馬マスターの登録番号が不一致 {sorted(set(ids) ^ set(out))[:10]}')
    return out


def load_pedigree(horse_ids, pymysql_kwargs):
    """競走馬の血統登録番号の集合をキーにする。取得できない馬を無言で除外しない。"""
    import pymysql
    ids = set(horse_ids)
    if not ids or not all(isinstance(h, str) and re.fullmatch('[0-9]{10}', h) for h in ids):
        raise ValueError('競走馬の血統登録番号を確認してください')
    with pymysql.connect(**pymysql_kwargs) as db:
        with db.cursor() as cursor:
            return _read_masters(cursor, sorted(ids))


def _paired(use, cutoff):
    """同一馬の湿乾差を一頭一件にする。所属する芝・ダートは呼び出し側で限定。"""
    if not isinstance(cutoff, str) or not re.fullmatch('[0-9]{8}', cutoff):
        raise ValueError('血統推定の履歴締切が不正')
    datetime.strptime(cutoff, '%Y%m%d')
    if use.empty:
        return pd.DataFrame(columns=['weight', 'value'], dtype=float)
    if (not use.date.str.fullmatch('[0-9]{8}', na=False).all()
            or not use.RACE_CODE.str.fullmatch('[0-9]{16}', na=False).all()
            or not use.date.eq(use.RACE_CODE.str[:8]).all()):
        raise ValueError('血統推定の開催IDと日付が不一致')
    x = use.loc[use.date <= cutoff, ['RACE_CODE', 'horse', 'wet', 'diff']]
    if x.empty:
        return pd.DataFrame(columns=['weight', 'value'], dtype=float)
    if (x.isna().any().any() or x.duplicated(['RACE_CODE', 'horse']).any()
            or not pd.api.types.is_bool_dtype(x.wet)
            or not np.isfinite(x['diff'].to_numpy(float)).all()):
        raise ValueError('血統推定で成績の欠損、重複または不正値を検出')
    grouped = x.groupby(['horse', 'wet'])['diff']
    med = grouped.median().unstack().reindex(columns=[False, True]).dropna()
    n = grouped.size().unstack().loc[med.index].min(axis=1)
    weight = n / (n + 2.)
    delta = (med[True] - med[False]).clip(-1., 1.)
    return pd.DataFrame(dict(weight=weight, value=delta * weight))


def family_signals(use, targets, pedigree, cutoff):
    """馬ごとに自分を除いた他馬の系統別湿乾差を返す。正は道悪で遅くなる方向。"""
    ids = list(targets)
    if not ids or len(set(ids)) != len(ids):
        raise ValueError('血統推定の対象馬が空か重複')
    paired = _paired(use, cutoff)
    info = {h: {} for h in ids}
    for group in ('sire', 'damSire'):
        def parent(h):
            key = pedigree[h][group]
            if key is None or key == '0000000000':
                return None
            if not isinstance(key, str) or not key.strip():
                raise ValueError(f'血統照合キーが不正 {h} {group}')
            return key

        # 同系統の集計から、本人分があれば分子と分母の両方から取り除く。
        table = paired.assign(line=[parent(h) for h in paired.index])
        totals = table.groupby('line').agg(n=('value', 'size'), w=('weight', 'sum'), v=('value', 'sum'))
        for h in ids:
            key = parent(h)
            n, est = 0, 0.
            if key is not None and key in totals.index:
                n = int(totals.at[key, 'n'])
                w, v = totals.at[key, 'w'], totals.at[key, 'v']
                if h in paired.index:
                    n -= 1
                    w -= paired.at[h, 'weight']
                    v -= paired.at[h, 'value']
                if n:
                    est = float(np.clip(v / (w + 6.), -.5, .5))
            info[h].update({group: key, group + 'Name': pedigree[h].get(group + 'Name'),
                            group + 'N': n, group + 'Prior': est})
    for rec in info.values():
        denom = 2 * (rec['sireN'] > 0) + (rec['damSireN'] > 0)
        rec['familyPrior'] = (2 * rec['sirePrior'] + rec['damSirePrior']) / denom if denom else 0.
    return info
