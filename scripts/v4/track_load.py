"""発走前だけの馬場観測と既存 v4 走表から、試行ごとの負荷を更新する（track-load-prereg）。"""
from datetime import datetime, timedelta
import hashlib
import json
import math
import re
import unicodedata

import numpy as np

if __package__:
    from . import wet_fit
else:
    import wet_fit

VERSION = 'paddock.track-estimate/v1'
GOING_CODE = {'良': 1, '稍重': 2, '重': 3, '不良': 4}
RAIN = {'晴': 0, '曇': 0, '小雨': .5, '小雪': .5, '雨': 1, '雪': 1}
BEND_RADIUS = 150.0  # m、この半径以下で曲線負荷は飽和


def _check(condition, reason):
    if not condition:
        raise ValueError(f'馬場推定の入力が不正です（{reason}）')


def _number(v, lo, hi):
    _check(type(v) in (int, float) and math.isfinite(v) and lo <= v <= hi, f'{lo}〜{hi} の数値 {v!r}')
    return v


def _local(value, day):
    at = datetime.fromisoformat(value)
    _check(at.utcoffset() == timedelta(hours=9) and at.strftime('%Y%m%d') == day, value)
    return at


def read(path, code, race, going):
    """入力の時点、元の条件記録、当該コースと全先行結果を再検査。"""
    raw = path.read_bytes()
    obs = json.loads(raw)
    snapshot = json.loads(path.with_name('conditions.json').read_bytes())
    info, cond = obs['race'], obs['conditions']
    day = code[:8]
    _check(obs['schema'] == 'paddock.track-input/v1' and obs['raceId'] == code
           and all(obs[k] == snapshot[k] for k in ('raceId', 'race', 'conditions')), '取得回・対象')
    _check(re.fullmatch('[0-9]{16}', code) and info['date'] == str(race.date) == day
           and info['venueCode'] == code[8:10] and int(code[8:10]) == race.venue
           and (info['kai'], info['nichi'], info['raceNumber']) == tuple(int(code[i:i+2]) for i in (10, 12, 14))
           and int(info['trackCode']) == race.track and info['distance'] == race.distance
           and info['surface'] == ('芝' if race.surface == 0 else 'ダート'), '日付・開催・コース')
    _check(cond['source'] == 'JRA' and going == cond['going'] and GOING_CODE[going] == race.going
           and cond['weather'] in RAIN, '天候・馬場状態')
    acquired = _local(obs['recordedAt'], day)
    snapshot_at = _local(cond['recordedAt'], day)
    _check(snapshot_at <= acquired < _local(cond['postTime'], day), '発走前の記録')
    for key in ('turfCushion', 'moisturePercent'):
        _check(_local(cond[key]['measuredAt'], day) <= snapshot_at, key)
    _number(cond['turfCushion']['value'], .01, 100)
    for surface in ('turf', 'dirt'):
        for section in ('goal', 'corner4'):
            _number(cond['moisturePercent'][surface][section], 0, 100)
    rain = obs['rain']
    _check(_local(rain['asOf'], day) <= acquired and len(rain['dailyMm']) == 7, '雨量')
    for v in rain['dailyMm']:
        _number(v, 0, 2000)
    seen = set()
    _check(isinstance(obs['prior'], list), '先行結果')
    for p in obs['prior']:
        key = p['raceId']
        _check(re.fullmatch('[0-9]{16}', key) and key[:14] == code[:14] and 0 < int(key[-2:]) < int(code[-2:])
               and key not in seen and p['final'] is True and p['surface'] == info['surface']
               and p['going'] in GOING_CODE and _local(p['postTime'], day) < _local(p['recordedAt'], day) <= acquired,
               f'先行レースの開催・確定・取得時刻 {key}')
        seen.add(key)
        _check(type(p['distance']) is int and type(p['field']) is int, '距離・頭数')
        _number(p['distance'], 1000, 3600)
        _number(p['field'], 2, 18)
        _number(p['first3'], 20, 60)
        _number(p['last3'], 20, 70)
        _number(p['winSec'], p['distance'] / 23, p['distance'] / 8)
        _check(p['winSec'] > p['first3'] and p['winSec'] > p['last3'], key)
        _group(p)
    return obs, hashlib.sha256(raw).hexdigest()


def _group(p):
    """JRA表記を v4 のクラス帯と、2歳・3歳限定・古馬混合の3群に揃える。"""
    cls, category = (unicodedata.normalize('NFKC', p[key]).replace(' ', '') for key in ('className', 'category'))
    if '新馬' in cls or '未勝利' in cls:
        level = 0
    elif m := re.search(r'([1-3])勝', cls):
        level = int(m[1])
    elif 'オープン' in cls or 'OP' in cls or 'G' in cls:
        level = 4
    else:
        raise ValueError(f'先行レースのクラス不明 {cls!r}')
    m = re.search(r'([234])歳', category)
    _check(m, f'年齢 {category!r}')
    return level, 4 if '以上' in category else int(m[1])


def _median(values, weights):
    order = np.argsort(values, kind='stable')
    return float(values[order[np.searchsorted(np.cumsum(weights[order]), weights.sum() / 2)]])


def _first600(row):
    # 奇数百 m の JRA 前半3標識は 500m。先行実測と同じく真の600mを線形補間する。
    lead = row.lead
    if lead is None:
        return np.nan
    marks = row.distance - 200 * np.arange(len(lead))[::-1]
    return float(np.interp(600, marks, lead))


def reference(p, history):
    """同開催の各先行結果を、その条件の過去時計と比較。1頭を1件として重み付けしない。"""
    cls, age = _group(p)
    d = p['distance']
    group = history[(history.distance == d) & (history.cls.clip(upper=4) == cls)]
    rec = dict(raceId=p['raceId'], referenceN=len(group))
    if group.empty:
        return dict(rec, weight=0., residualSec600=None)
    # 遠い条件を弱める。比較例が少ないほど下流の信頼度も下げる。
    w = (np.exp(-abs(group.early - p['first3']) / .8 - abs(group.field - p['field']) / 6)
         * .25 ** abs(group.going - GOING_CODE[p['going']]) * np.where(group.band == age, 1., .3)).to_numpy()
    win = _median(group.win.to_numpy(), w)
    late = _median(group.late.to_numpy(), w)
    delta = .45 * (p['winSec'] - win) * 600 / d + .55 * (p['last3'] - late)
    return dict(rec, expectedWinSec=win, expectedLast3=late, weight=float(w.sum() / (8 + w.sum())),
                residualSec600=float(np.clip(delta, -1.5, 1.5)))


def history_inputs(code, field, races, runs, prior, *, pedigree=None, pymysql_kwargs=None):
    """履歴の許可列だけを対象日より前に制限。3F/時計の比較はレース内偏差で行う。"""
    race = field.attrs['race']
    cutoff = field.attrs['inputs']['resultsThrough']
    _check(re.fullmatch('[0-9]{8}', cutoff) and cutoff < code[:8] == str(race.date), '履歴締切・対象日')
    past = races.loc[races.date.between('20200101', cutoff) & (races.surface == race.surface) & races.going.between(1, 4),
                      ['date', 'venue', 'field', 'distance', 'going', 'cls', 'lead']]
    _check(past.index.is_unique and (past.index.str[:8] == past.date).all(), '過去競走の開催日・重複')
    use = runs.loc[runs.date.between('20200101', cutoff) & runs.RACE_CODE.isin(past.index) & runs.normal & runs.fin.notna()
                   & runs.soha.notna() & runs.last3.notna(),
                   ['RACE_CODE', 'date', 'horse', 'age', 'soha', 'last3', 'fin', *wet_fit.CORNERS]].copy()
    _check((use.RACE_CODE.str[:8] == use.date).all(), '過去走の開催日')
    by = use.groupby('RACE_CODE')
    use['diff'] = (.55 * (use.last3 - by.last3.transform('median'))
                   + .45 * (use.soha - by.soha.transform('median')) * 600 / use.RACE_CODE.map(past.distance)).clip(-2, 2)
    use['wet'] = use.RACE_CODE.map(past.going) >= 2
    horses = wet_fit.estimate(field, use, past, pedigree=pedigree, cutoff=cutoff, pymysql_kwargs=pymysql_kwargs)
    ref = past[(past.venue == race.venue) & past.distance.isin([p['distance'] for p in prior])].copy()
    ref['win'] = use[use.fin == 1].groupby('RACE_CODE').soha.min().reindex(ref.index)
    ref['late'] = by.last3.median().reindex(ref.index)
    # 限定戦を分離。古馬の混じるレースは年齢上限 4 でまとめる。
    ref['band'] = by.age.max().clip(upper=4).reindex(ref.index)
    ref['early'] = [_first600(row) for row in ref.itertuples()]
    ref = ref.dropna(subset=['early', 'band', 'win', 'late', 'cls'])
    return horses, [reference(p, ref) for p in prior]


def environment(obs, refs):
    """負荷指数と、既存の馬場区分込みの時計に足す差を分離する。"""
    cond = obs['conditions']
    turf = obs['race']['surface'] == '芝'
    moist = cond['moisturePercent']['turf' if turf else 'dirt']
    corner = float(np.clip((moist['corner4'] - moist['goal']) / 8, -1, 1))
    water = np.clip(((moist['corner4'] + moist['goal']) / 2 - (14 if turf else 8)) / 8, -1, 1)
    cushion = np.clip((9.5 - cond['turfCushion']['value']) / 2, -1, 1) if turf else 0.
    rain = min(sum(mm * .5**i for i, mm in enumerate(reversed(obs['rain']['dailyMm']))) / 25, 1.)
    weather = RAIN[cond['weather']]
    physical = .18 * cushion + .14 * water + .17 * rain + .09 * weather
    baseline = .12 + .16 * (GOING_CODE[cond['going']] - 1)
    # 湿ったダートが一律に時計を要するとは限らない。共通の時計差は先行結果からのみ。
    prior = .85 * physical if turf else 0.
    weight = sum(r['weight'] for r in refs)
    seconds = sum(r['weight'] * r['residualSec600'] for r in refs if r['weight'] > 0)
    offset = (2 * prior + seconds) / (2 + weight)
    load = baseline + physical + .4 * (seconds - weight * prior) / (2 + weight)
    return dict(load=float(np.clip(load, 0, 1)), offsetSec600=float(np.clip(offset, -.75, .75)),
                moistureContrast=corner, rainIndex=rain, prior=refs)


def prepare(path, code, field, races, runs, *, pedigree=None, pymysql_kwargs=None):
    """非公開の観測値と推定値を同じ保存版に固定。公開形式 v4.inputs は変えない。"""
    inputs = field.attrs['inputs']
    _check(re.fullmatch('[0-9]{8}', inputs['resultsThrough']) and inputs['resultsThrough'] < code[:8], '履歴締切')
    obs, digest = read(path, code, field.attrs['race'], inputs['going'])
    horses, refs = history_inputs(code, field, races, runs, obs['prior'], pedigree=pedigree,
                                  pymysql_kwargs=pymysql_kwargs)
    estimate = dict(schema=VERSION, raceId=code, inputSHA256=digest, recordedAt=obs['recordedAt'],
                    resultsThrough=inputs['resultsThrough'], horses=horses, **environment(obs, refs))
    raw = json.dumps(estimate, ensure_ascii=False, indent=1, allow_nan=False).encode('utf-8')
    with path.with_name('track-estimate.json').open('xb') as out:
        out.write(raw)
    field.attrs['track'] = dict(estimate, estimateSHA256=hashlib.sha256(raw).hexdigest())


class LoadCurve:
    """当日負荷用の曲率。10mごとの旋回量から、飽和を考慮した絶対曲率を先に作る。"""

    def __init__(self, course):
        self.step = course.step
        self.distance = course.distance
        _check(self.step > 0 and self.distance > 0 and len(course.turn) * self.step == self.distance
               and np.isfinite(course.turn).all(), '旋回量・コース距離')
        self.curvature = np.minimum(np.abs(course.turn) / self.step, 1 / BEND_RADIUS)

    def mean(self, start, end):
        """区間に重なる長さで加重平均。端がセルの途中でも、直線だけなら厳密に0。"""
        _check(0 <= start < end <= self.distance, '曲率の対象区間')
        first, stop = math.floor(start / self.step), math.ceil(end / self.step)
        left = np.arange(first, stop) * self.step
        overlap = np.minimum(left + self.step, end) - np.maximum(left, start)
        return float(overlap @ self.curvature[first:stop]) / (end - start)


class LoadState:
    """(試行, 馬) の累積負荷。新しい simulate ごとに空から作る。"""

    def __init__(self, code, nums, estimate, lead, marks, first, pace):
        self.nums = list(map(str, nums))
        _check(estimate['raceId'] == code and set(estimate['horses']) == set(self.nums), '開催ID・馬番')
        self.estimate = estimate
        self.sensitivity = np.array([estimate['horses'][n]['sensitivity'] for n in self.nums])[None, :]
        self.load = estimate['load']
        self.distance = marks[-1]
        # 先頭の最初の3標識は展開抽選の条件そのもの。そこまでは消耗だけを蓄える。
        self.cut = marks[2]
        self.lead = lead + np.maximum(marks - self.cut, 0)[None, :] * estimate['offsetSec600'] / 600
        self.shift = np.zeros(len(lead))
        self.pressure = np.clip(-pace[:, None] / 2, 0, 1)
        self.debt = self.load * (1 + self.sensitivity) * (1 + .25 * self.pressure) * first / self.distance
        self.debt = np.clip(self.debt, 0, 1)
        self.loss = np.zeros_like(self.debt)
        self.effect = np.zeros_like(self.debt)

    def advance(self, previous, proposal, lane, curvature, start, end):
        """基礎方策が要求した追い上げ・踏ん張りに応じて加速を制約し、余力を次に渡す。"""
        dx = end - start
        # 各試行の新しい先頭を0秒にそろえ、区間前後の先頭差を比較する。
        proposed_lead = proposal.min(axis=1, keepdims=True)
        relative = proposal - proposed_lead
        demand = np.clip((previous - relative) * (600 / dx), 0, 1)
        bend = min(abs(curvature) * BEND_RADIUS, 1.)
        # スロットは併走群内の相対位置。外の曲線負荷を最大25%とし、絶対的な内荒れは断定しない。
        outside = 0. if lane is None else np.clip(lane / 4, 0, 1) * bend
        local = self.load
        if self.distance - start <= 600 and bend:
            local = np.clip(local + .12 * bend * self.estimate['moistureContrast'], 0, 1)
        exposure = local * (1 + self.sensitivity) * (1 + .25 * outside)
        rate = .44 * (exposure - self.load) + .16 * self.debt
        accel = .19 * demand * (exposure + self.debt)
        # 未消化の区間距離に対して1回だけ加える。区間の分割で固定加算を繰り返さない。
        scale = max(0., end - max(start, self.cut)) / 600
        correction = np.clip(rate + accel, -.6, .6) * scale
        self.loss += correction - np.clip(rate, -.6, .6) * scale
        self.effect += correction
        self.debt = np.clip(self.debt + exposure * (1 + .25 * self.pressure + .5 * demand) * dx / self.distance, 0, 1)
        # 先頭が入れ替わっても補正分の最小差を先頭時刻に戻す。各馬の絶対時刻を保持する。
        shifted = proposal + correction
        self.shift += shifted.min(axis=1) - proposed_lead[:, 0]
        return shifted

    def summary(self):
        horses = {}
        for i, n in enumerate(self.nums):
            horses[n] = dict(fatigue=float(np.median(self.debt[:, i])),
                             accelerationLossSec=float(np.median(self.loss[:, i])),
                             effectSec=float(np.median(self.effect[:, i])))
        return dict(inputSHA256=self.estimate['inputSHA256'], estimateSHA256=self.estimate['estimateSHA256'],
                    horses=horses)
