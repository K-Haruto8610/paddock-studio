"""同時更新版の研究用測定式。予想を固定してから実績と組にして使う。

docs/recalibration-prereg.md の順序・母数・乱数を固定する。
measure は開催ごとの全試行を測る。aggregate は同じ開催・馬番・参照値を
照合してから選定用の8組または報告用の1組だけを基準と比較する。
"""
import hashlib
import json

import numpy as np

import c_eval
import simulator as sm

CANDIDATES = ('urge05', 'urge15', 'reserve05', 'reserve15', 'm205', 'm215', 'd205', 'd215')
K = 128
RACES = 128
BANDS = (0., .05, .1, .2, 1.)
METRICS = ('crps', 'lap_mae', 'lead600_mae', 'tau_first', 'tau4', 'length_mae_first',
           'length_mae4', 'coverage_first', 'coverage4', 'coverage_last3', 'logloss')


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _array(values, shape, name):
    x = np.asarray(values, dtype=float)
    _require(x.shape == shape and np.isfinite(x).all(), f'{name} の形または値が不正')
    return x


def _crps(x, y):
    """区間ごとの経験分布。昇順の第 i 項は手前 i 個との差に正、後ろ K-1-i 個との差に負で寄与。"""
    k = len(x)
    spread = (2 * np.arange(k) - k + 1) @ np.sort(x, axis=0) / k**2
    return np.abs(x - y).mean(axis=0) - spread


def _coverage(samples, actual):
    lo, hi = np.quantile(samples, [.25, .75], axis=0)
    return float(((lo <= actual) & (actual <= hi)).mean())


def _corner(res, runs, c, key):
    n = len(runs)
    gap = _array(res['gap'][key], (K, n), key)
    _require((gap >= 0).all() and (gap.min(1) == 0).all(), f'{key} の先頭秒差が不正')
    # 同じ秒差では馬番が小さい方を先とし、実測の表記順も一意な順位であることを確認。
    # 両列に同順位がないので Kendall τ-b は全ペアの符号の積の平均に等しい。
    ranks = np.argsort(np.argsort(gap, axis=1, kind='stable'), axis=1) + 1
    actual = runs[f'c{c}_order'].to_numpy(float) + 1
    _require(np.array_equal(np.sort(actual), np.arange(1, n + 1)), f'{key} の実測順位が不正')
    i, j = np.triu_indices(n, k=1)
    tau = float((np.sign(ranks[:, i] - ranks[:, j]) * np.sign(actual[i] - actual[j])).mean())
    k80 = int(np.ceil(.8 * n)) - 1
    # l80_lengths は seconds_to_lengths(..., rule='nearest') と同じ隣接秒差の変換。
    lengths = c_eval.l80_lengths(gap, c, k80)
    observed = c_eval.actual_lengths(runs, res['code'], c).to_numpy(float)
    _require(np.isfinite(observed).all() and np.isfinite(lengths).all(), f'{key} の馬身が不正')
    error = abs(float(np.median(lengths) - np.sort(observed)[k80]))
    lane = _array(res['lane'][key], (K, n), key)
    _require(((lane >= 0) & (lane < n) & (lane == np.floor(lane))).all(), f'{key} の進路が不正')
    counts = np.bincount(lane.astype(int).ravel(), minlength=18).tolist()
    return tau, error, _coverage(ranks, actual), counts, [actual.tolist(), observed.tolist()]


def _regime(record, runs, first, gap, early, early_obs):
    n = len(runs)
    lo, hi = _array(record['cuts'], (2,), '時計区分')
    _require(lo <= hi, '時計区分の境界が逆転')
    ids = 3 * gap.argmin(axis=1) + np.where(early < lo, 0, np.where(early > hi, 2, 1))
    _require(np.array_equal(ids, record['ids']), '試行の形と先頭・時計が不一致')
    p = _array(record['prob'], (n, 3), '展開確率')
    counts = np.bincount(ids, minlength=3 * n).reshape(n, 3)
    _require((p > 0).all() and (p <= 1).all() and abs(p.sum() - 1) <= 1e-9
             and ((K + 1) * p >= counts - 1e-9).all(), '展開確率または本数が不正')
    # 登録した関数の返す集合で等分する。併走の記号 ab も累積数に含むので、
    # 通常は表記上の先頭1頭。馬身差ゼロの全馬を先頭とする定義とは異なる。
    c, leaders = c_eval.lead_sets(runs, record['res']['code'])
    _require(c == first and leaders and leaders.issubset(set(runs.UMABAN)), '初角または先頭集合が不正')
    truth = np.zeros_like(p)
    col = 0 if early_obs < lo else 2 if early_obs > hi else 1
    truth[runs.UMABAN.isin(leaders).to_numpy(), col] = 1. / len(leaders)
    band = np.searchsorted(BANDS[1:-1], p.ravel(), side='right')
    totals = np.stack([np.bincount(band, weights=w, minlength=len(BANDS)-1)
                       for w in (None, p.ravel(), truth.ravel())], axis=1)
    return float(-(truth * np.log(p)).sum()), totals.tolist(), sorted(map(int, leaders))


def _pace(p, bands):
    lo, hi = bands
    return 'H' if p <= lo else 'S' if p >= hi else 'M'


def measure(record, race, runs):
    """1戦の検証用生データと races.loc[code]、当該全馬の runs から測る。"""
    res = record['res']
    code = res['code']
    n = len(runs)
    nums = np.asarray(res['nums'])
    _require(race.name == code and str(race.date) == code[:8] and runs.RACE_CODE.eq(code).all()
             and runs.date.eq(code[:8]).all(), f'{code} の開催情報が不一致')
    runs = runs.sort_values('UMABAN')
    _require(n == race.field and 3 <= n <= 18 and runs.normal.eq(True).fillna(False).all()
             and runs.UMABAN.is_unique and np.array_equal(nums, runs.UMABAN.to_numpy())
             and np.array_equal(res['horses'], runs.horse.astype(str).to_numpy()), f'{code} の出走馬が不一致')
    _require(res['K'] == K and res['D'] == race.distance and race.distance in (1200, 1400, 1600, 1800, 2000)
             and np.array_equal(res['marks'], sm.lead_marks(race.distance)), f'{code} の本数または標識が不正')
    m = len(res['marks'])
    pred = _array(res['lead'], (K, m), '先頭時計')
    obs = _array(race.lead, (m,), '先頭実測')
    x, y = np.diff(pred, axis=1, prepend=0.), np.diff(obs, prepend=0.)
    _require((x > 0).all() and (y > 0).all(), f'{code} の時計が増加しない')
    early = _array(res['lead600'], (K,), '前半時計')
    early_obs = float(race.early3)
    std = float(record['std600'])
    pace = _array(res['P'], (K,), 'P')
    _require(np.array_equal(early, pred[:, 2]) and abs(early_obs - obs[2]) < 1e-9
             and np.allclose(early - std, pace, atol=1e-9, rtol=0), f'{code} の600m通過時刻が不一致')
    bands = _array(record['scale']['bands'], (2,), 'H/M/S')
    _require(bands[0] <= bands[1], 'H/M/S の境界が逆転')
    last = _array(res['last3'], (K, n), '上がり')
    last_obs = _array(runs.last3, (n,), '上がり実測')
    _require((last > 0).all() and (last_obs > 0).all(), '上がりの秒数が不正')
    metrics = dict(crps=float(_crps(x, y).mean()), lap_mae=float(np.abs(np.median(x, axis=0) - y).mean()),
                   lead600_mae=abs(float(np.median(early)) - early_obs), coverage_last3=_coverage(last, last_obs))
    corners = sm.corner_of(res)
    first = min(corners)
    _require(corners[first] == res['points'][1][0] and 4 in corners, f'{code} の観測角が不正')
    lanes, observations = {}, []
    for c, label, suffix in ((first, 'first', '_first'), (4, 'fourth', '4')):
        t, length, coverage, lanes[label], actual = _corner(res, runs, c, corners[c])
        metrics['tau' + suffix] = t
        metrics['length_mae' + suffix] = length
        metrics['coverage' + suffix] = coverage
        observations.append(actual)
    loss, totals, leaders = _regime(record, runs, first, res['gap'][corners[first]], early, early_obs)
    metrics['logloss'] = loss
    # 予想ごとに実績の行順が違っても馬番で対応させ、比較に使う共通の物差しと測定対象を照合。
    common = [code, nums.tolist(), list(res['horses']), first, obs.tolist(), early_obs, last_obs.tolist(),
              observations, leaders, std, bands.tolist(), list(map(float, record['cuts']))]
    pairing = hashlib.sha256(json.dumps(common, allow_nan=False).encode()).hexdigest()
    return dict(code=code, horses=n, pairing=pairing, metrics=metrics, lanes=lanes, calibration=totals,
                actual=_pace(early_obs - std, bands), predicted=_pace(np.median(pace), bands))


def _inference(delta, dates):
    """差は候補−基準。日付を塊にして抽出し、日内のレース数を保った平均差を比較。"""
    days, inverse, counts = np.unique(dates, return_inverse=True, return_counts=True)
    daily = np.zeros((len(days), delta.shape[1]))
    np.add.at(daily, inverse, delta)
    indices = np.random.default_rng(31415).integers(len(days), size=(2000, len(days)))
    draws = daily[indices].sum(axis=1) / counts[indices].sum(axis=1)[:, None]
    ci = np.quantile(draws, [.025, .975], axis=0).T
    signs = np.random.default_rng(27182).choice([-1, 1], size=(9999, len(days)))
    # 符号反転は同じ日の全候補で共通。レース数は固定なので総和のまま比較できる。
    maxima = (signs[:, :, None] * -daily).sum(axis=1).max(axis=1)
    p = ((maxima[:, None] >= -daily.sum(axis=0)).sum(axis=0) + 1) / 10000
    return ci, p


def _summarize(rows):
    out = dict(metrics={key: float(np.mean([r['metrics'][key] for r in rows])) for key in METRICS})
    out['lanes'] = {k: np.sum([r['lanes'][k] for r in rows], axis=0).tolist() for k in ('first', 'fourth')}
    out['hms'] = {k: {b: sum(r[k] == b for r in rows) / len(rows) for b in 'HMS'} for k in ('predicted', 'actual')}
    out['hms']['gap'] = {b: out['hms']['predicted'][b] - out['hms']['actual'][b] for b in 'HMS'}
    totals = np.sum([r['calibration'] for r in rows], axis=0)
    out['calibration'] = [
        dict(lo=lo, hi=hi, count=int(n), predicted=float(p / n) if n else None, observed=float(y / n) if n else None)
        for lo, hi, (n, p, y) in zip(BANDS[:-1], BANDS[1:], totals, strict=True)]
    return out


def aggregate(scores):
    """scores[係数名][開催ID] = measure(...)。単独候補の報告期間で再選定はしない。"""
    codes = sorted(scores['base'])
    _require(len(codes) == RACES and all(len(c) == 16 and c.isascii() and c.isdigit() for c in codes),
             '対象件数または開催IDが不正')
    dates = [code[:8] for code in codes]
    windows = [w for w in ('sel', 'rep') if sm.cc.WINDOWS[w]['start'] <= dates[0]
               and dates[-1] <= sm.cc.WINDOWS[w]['end']]
    _require(len(windows) == 1, '期間の混在または対象日が不正')
    window = windows[0]
    names = [v for v in CANDIDATES if v in scores]
    _require(set(scores) == {'base', *names} and len(names) == (len(CANDIDATES) if window == 'sel' else 1),
             f'{window} の候補数または候補名が不正')
    variants = {}
    for name in ['base', *names]:
        _require(scores[name].keys() == scores['base'].keys(), f'{name} の開催IDが不一致')
        rows = [scores[name][c] for c in codes]
        for c, r in zip(codes, rows):
            _require(r['code'] == c and r['pairing'] == scores['base'][c]['pairing']
                     and r['horses'] == scores['base'][c]['horses'], f'{name} {c} 比較対象の不一致')
        variants[name] = data = _summarize(rows)
        data['delta'] = {k: data['metrics'][k] - variants['base']['metrics'][k] for k in METRICS}
        data.update(crps_ci95=None, p=None)
    delta = np.array([[scores[name][c]['metrics']['crps'] - scores['base'][c]['metrics']['crps']
                       for name in names] for c in codes])
    ci, p = _inference(delta, dates)
    for j, name in enumerate(names):
        variants[name].update(crps_ci95=ci[j].tolist(), p=float(p[j]))
    winner = min(names, key=lambda name: variants[name]['metrics']['crps'])
    result = dict(window=window, races=len(codes), horses=sum(scores['base'][c]['horses'] for c in codes),
                  days=len(set(dates)), selected=winner, variants=variants)
    json.dumps(result, allow_nan=False)
    return result
