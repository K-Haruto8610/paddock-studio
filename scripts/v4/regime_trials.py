"""AI の展開別予想と同じ抽選を非公開で保存し、勝ち馬と展開で絞って数える。"""
from collections import Counter, defaultdict
import hashlib
from itertools import combinations
import json
import math
from numbers import Integral
import re

SCHEMA = 'paddock.regime-trials/v1'
PACES = ('fast', 'medium', 'slow')
FILES = ('forecasts.json', 'pace_forecasts.json')


def _order(nums, values):
    # 本体の dist_summary と同じく、同値ならシミュレーターの列順を保つ。
    return [nums[i] for i in sorted(range(len(nums)), key=values.__getitem__)]


def capture(res, ids, cells, forecast, *, corners, names):
    """regime_card の res と draw.ids だけを使う。各配列の行 k が同じ試行。"""
    nums = list(map(int, res['nums']))
    marks = list(map(float, res['marks']))
    arrays = (res['lead'], res['T'], *res['mark_gap'].values(), *res['gap'].values(), *res['lane'].values())
    if (len(ids) != forecast['samples'] or len(ids) != res['K'] or any(len(a) != len(ids) for a in arrays)
            or set(res['mark_gap']) != set(marks)
            or any(not isinstance(i, Integral) or not 0 <= i < len(cells) for i in ids)):
        raise ValueError('展開の抽選数・試行数または通過地点が一致しません')
    data = dict(schema=SCHEMA, race=res['code'], nums=nums, names=names, corners=sorted(corners),
                marks=marks, cells=cells, trials=[], **{k: forecast[k] for k in ('samples', 'seed', 'cuts')})
    if 'trackSummary' in res:
        data['trackSummary'] = res['trackSummary']
    for k, idx in enumerate(ids):
        horse, pace = divmod(int(idx), len(PACES))
        positions = []
        for c in data['corners']:
            key = corners[c]
            gap = list(map(float, res['gap'][key][k]))
            positions.append(dict(order=_order(nums, gap), gap=gap, lane=list(map(float, res['lane'][key][k]))))
        splits = [[float(t + gap) for gap in res['mark_gap'][x][k]]
                  for x, t in zip(marks, res['lead'][k], strict=True)]
        times = list(map(float, res['T'][k]))
        data['trials'].append(dict(sample=k, shape=f'{nums[horse]}-{PACES[pace]}', early3=float(res['lead'][k][2]),
                                   corners=positions, marks=[_order(nums, row) for row in splits], splits=splits,
                                   times=times, finish=_order(nums, times)))
    _validate_rows(data)
    data['sha256'] = _digest(data)
    return data


def _digest(data):
    # 生成時の試行とメタデータを固定。予想ファイル2件のハッシュは後で別に照合する。
    body = {k: v for k, v in data.items() if k not in ('files', 'sha256')}
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _hashes(files):
    return {name: hashlib.sha256(files[name]).hexdigest() for name in FILES}


def write(data, directory, files):
    """公開形式の2ファイルと対応を固定。公開・what-if の探索先には入れない。"""
    validate(data)
    directory.mkdir(parents=True, exist_ok=True)
    body = json.dumps(dict(data, files=_hashes(files)), ensure_ascii=False, allow_nan=False, separators=(',', ':'))
    (directory / (data['race'] + '.json')).write_text(body, encoding='utf-8')


def verify_files(data, files):
    if data['files'] != _hashes(files):
        raise ValueError('展開試行の保存元と予想ファイルが異なります')


def _finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def validate(data):
    _validate_rows(data)
    if data.get('sha256') != _digest(data):
        raise ValueError('生成時の展開試行と内容が一致しません')


def _validate_rows(data):
    if data.get('schema') != SCHEMA:
        raise ValueError('AI本体の展開試行を指定してください')
    nums, marks, corners = data['nums'], data['marks'], data['corners']
    cells, trials = data['cells'], data['trials']
    if 'trackSummary' in data:
        track = data['trackSummary']
        if 'motionVersion' in track and (type(track['motionVersion']) is not int or track['motionVersion'] != 1):
            raise ValueError('馬場負荷の走行方式が不正です')
        if (not all(re.fullmatch('[0-9a-f]{64}', track[k]) for k in ('inputSHA256', 'estimateSHA256'))
                or set(track['horses']) != set(map(str, nums))
                or any(not all(_finite(h[k]) for k in ('effectSec', 'accelerationLossSec', 'fatigue'))
                       or not 0 <= h['fatigue'] <= 1 or h['accelerationLossSec'] < 0
                       for h in track['horses'].values())):
            raise ValueError('馬場データの版・馬番・負荷が不正です')
    lo, hi = data['cuts']
    if (not re.fullmatch('[0-9]{16}', data['race'])
            or type(data['seed']) is not int or type(data['samples']) is not int
            or not trials or data['samples'] != len(trials)
            or len(nums) < 3 or len(set(nums)) != len(nums) or any(type(n) is not int or n <= 0 for n in nums)
            or set(data['names']) != set(map(str, nums))
            or any(not isinstance(name, str) or not name.strip() for name in data['names'].values())
            or not corners or corners != sorted(set(corners))
            or any(type(c) is not int or c not in range(1, 5) for c in corners)
            or len(marks) < 3 or not all(map(_finite, marks)) or not 0 < marks[0] <= 200
            or any(b - a != 200 for a, b in zip(marks, marks[1:]))
            or not _finite(lo) or not _finite(hi) or not 0 < lo < hi):
        raise ValueError('展開試行の形式・出走馬・本数・通過地点・区分が不正です')
    expected = {f'{n}-{pace}' for n in nums for pace in PACES}
    counts = {f"{c['horse']}-{c['pace']}": c['samples'] for c in cells}
    if (len(cells) != len(expected) or set(counts) != expected or any(type(c['horse']) is not int for c in cells)
            or any(type(k) is not int or k < 0 for k in counts.values())
            or any(not _finite(c['probability']) or not 0 <= c['probability'] <= 1 for c in cells)
            or abs(math.fsum(c['probability'] for c in cells) - 1) > 1e-12):
        raise ValueError('展開の全組・確率・標本数が不正です')

    def row(values):
        return len(values) == len(nums) and all(_finite(v) and v >= 0 for v in values)

    def ordered(order, values):
        return row(values) and all(type(n) is int for n in order) and order == _order(nums, values)

    for k, run in enumerate(trials):
        split = run['splits']
        early = run['early3']
        if (type(run['sample']) is not int or run['sample'] != k or len(run['corners']) != len(corners)
                or len(split) != len(marks) or len(run['marks']) != len(marks)
                or not all(ordered(o, t) for o, t in zip(run['marks'], split))
                or not ordered(run['finish'], run['times']) or run['times'] != split[-1]
                or not _finite(early) or early != min(split[2])):
            raise ValueError(f'試行 {k} の通過順・時計・着順が一致しません')
        for pos in run['corners']:
            if not ordered(pos['order'], pos['gap']) or min(pos['gap']) != 0 or not row(pos['lane']):
                raise ValueError(f'試行 {k} の角の順位・秒差・内外が不正です')
        pace = 'fast' if early < lo else ('slow' if early > hi else 'medium')
        if run['shape'] != f"{run['corners'][0]['order'][0]}-{pace}":
            raise ValueError(f'試行 {k} の初角先頭・前半時計が展開と一致しません')
    if Counter(t['shape'] for t in trials) != Counter(counts):
        raise ValueError('展開別の標本数と試行の内訳が一致しません')


def _rate(count, total):
    return count / total if total else None


class Summaries:
    """全展開・全勝ち馬の反復照会では検査と索引作成を一度だけ行う。"""
    def __init__(self, data):
        validate(data)
        self.data = data
        self.prob = {f"{c['horse']}-{c['pace']}": c['probability'] for c in data['cells']}
        self.groups = defaultdict(list)
        for run in data['trials']:
            finish = run['finish']
            for shape in (None, run['shape']):
                for winner in (None, finish[0]):
                    self.groups[shape, winner].append(finish)

    def summarize(self, *, shape=None, winner=None):
        nums = self.data['nums']
        if shape is not None and shape not in self.prob:
            raise ValueError(f'展開がありません: {shape}')
        if winner is not None and (type(winner) is not int or winner not in nums):
            raise ValueError(f'出走馬にいません: {winner}')
        finishes = self.groups[shape, winner]
        size, base = len(finishes), len(self.groups[shape, None])
        ranks = {n: [0] * len(nums) for n in nums}
        together = {k: Counter() for k in (2, 3, 5)}
        for order in finishes:
            for i, n in enumerate(order):
                ranks[n][i] += 1
            for k, counts in together.items():
                counts.update(combinations(sorted(order[:k]), 2))

        def top(count):
            return dict(count=count, probability=_rate(count, size))

        horses = [dict(number=n, counts=row, probabilities=[_rate(c, size) for c in row],
                       **{f'top{k}': top(sum(row[:k])) for k in together}) for n, row in ranks.items()]
        pairs = [dict(numbers=list(pair), **{f'top{k}': top(counts[pair]) for k, counts in together.items()})
                 for pair in combinations(sorted(nums), 2)]
        return dict(race=self.data['race'], total=self.data['samples'], shape=shape, winner=winner,
                    shapeSamples=base, shapeProbability=1.0 if shape is None else self.prob[shape],
                    samples=size, winnerProbability=_rate(size, base) if winner is not None else None,
                    horses=horses, pairs=pairs)


def summarize(data, *, shape=None, winner=None):
    return Summaries(data).summarize(shape=shape, winner=winner)
