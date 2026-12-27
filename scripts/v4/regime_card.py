"""展開別予想（レジーム）を出馬表のレースに付ける。2026-12-15 のオーナー決定「今後の予想全体に適用」（Issue #28、質問 21 の回答）。

阪神JFの試験版（regime_jf.py）と同じ作りを、レースから決まる値だけで行う：
  ・初角先頭の馬と前半の時計区分（速い・中間・遅い）の同時確率を、凍結したモデル（models/regime/regime-model.json：2025 年より前で学習、
    2025-01〜08 で温度を較正。scripts/v4/regime.py の出力）で出す
  ・時計区分の境界は、2025 年より前の同じ芝・ダート、同じ距離の全クラスのレースの前半（races.early3）の 33%・67% 点。
    同じ競馬場で 100 レース以上あればその場だけ、無ければ全場（regime.sample_table と同じ決め方）。全場でも 100 未満なら止める
  ・前走からの距離の変化は、レースの日より前の走だけから取る
  ・K 本を、確率どおりに引いた形ごとに走らせ（先頭と時計区分を先に決める）、確率の上位 3 つに各形の代表の 1 本（medoid）を付ける
上位 3 つのどれかに標本が 1 本も無ければ止める。呼ぶ側（simulator.publish）が公開形式の展開別予想と非公開の全試行を別々に保存する。
"""
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd

import simulator as sm
from regime_replay import Draw, first3_end, summarize

REF_END = 20250101
MIN_REF = 100


def cuts(races, race):
    """前半の時計区分の境界（秒）と、どのレースから取ったか。"""
    ref = races[(races.date.astype(int) < REF_END) & (races.surface == int(race.surface)) & (races.distance == float(race.distance))]
    local = ref[ref.venue == int(race.venue)]
    use, basis = (local, 'venue') if local.early3.count() >= MIN_REF else (ref, 'allVenues')
    if use.early3.count() < MIN_REF:
        raise ValueError(f'時計区分の基準のレースが {use.early3.count()} 件しかない（{MIN_REF} 件以上要る）')
    lo, hi = use.early3.quantile([.33, .67])
    return float(lo), float(hi), {'basis': basis, 'races': int(use.early3.count()), 'before': str(REF_END)}


def regimes(sim, code, field, model_path, *, K, seed, names):
    """本体の展開別予想と、同じ走りの全試行。比較版の再現・条件付き抽選は保存しない。"""
    from regime_trials import capture
    forecast, cells, res, ids = _generate(sim, code, field, model_path, K=K, seed=seed, leader=None)
    if res['code'] != code or list(map(int, res['nums'])) != list(map(int, field.UMABAN)):
        raise ValueError(f'{code}：展開試行と計算入力で開催ID・馬番が異なります')
    return forecast, capture(res, ids, cells, forecast, corners=sm.corner_of(res), names=names)


class TaharaDraw(Draw):
    def __init__(self, field, model, leader):
        super().__init__(field, model)
        self.leader = leader

    def probabilities(self, f):
        from tahara_pair import condition
        return np.asarray(condition(super().probabilities(f), list(map(int, f.index)), self.leader))


def generate(sim, code, field, model_path, *, K, seed, leader):
    """抽選の前にだけ分布を切り替え、採点用の全組も返す。公開JSONの形式は変えない。"""
    forecast, cells, _, _ = _generate(sim, code, field, model_path, K=K, seed=seed, leader=leader)
    return forecast, cells


def _generate(sim, code, field, model_path, *, K, seed, leader):
    race = field.attrs['race']
    if str(race.date) != code[:8]:
        raise ValueError(f'{code}：出馬表の日付 {race.date} がレースの日と違う')
    raw = Path(model_path).read_bytes()
    model = json.loads(raw)
    f = field.copy()
    races = pd.read_pickle(sm.cc.OUT4 / 'races.pkl')
    f['change'] = ((f.distance - f.previous_distance) / 400).where(f.previous_distance.notna(), 0)  # 初出走
    f['speed'] = 1 - f.past_first_rank.fillna(.5)
    f['prior'] = f.past_lead_rate.fillna(.1)
    f['pressure'] = f.prior.sum()
    f['gate'] = f.waku / 8
    f['size'] = f.field / 18
    lo, hi, ref = cuts(races, race)
    f['lo'], f['hi'] = lo, hi
    draw = Draw(f, model) if leader is None else TaharaDraw(f, model, leader)
    res = sim.simulate(code, field=field, K=K, rng=np.random.default_rng(seed), regime=draw)
    D = float(race.distance)
    clocks = np.array([sm.time_at(t, D, first3_end(D)) for t in res['lead']])
    if not np.array_equal(np.where(clocks < lo, 0, np.where(clocks > hi, 2, 1)), draw.ids % 3):
        raise RuntimeError(f'{code}：走らせた前半の時計が引いた区分と合わない')
    items, files = summarize(res, draw, scale=sim.pace_scale(race), h=sim.h, K=K)
    cells = [{k: item[k] for k in ('horse', 'pace', 'probability', 'samples')} for item in items]
    top = items[:3]
    if len(files) != 3 or any('file' not in i for i in top):
        raise RuntimeError(f'{code}：上位 3 つの形のどれかに標本が無い {top}')
    for i in top:
        data = files[i.pop('file')]
        if data['horses'][str(i['horse'])]['positions'][0]['rank'] != 1:
            raise RuntimeError(f"{code}：形 {i['horse']}-{i['pace']} の代表で {i['horse']} 番が最初の角の先頭でない")
        i['race'] = data
    forecast = {'top': top, 'other': float(sum(i['probability'] for i in items[3:])), 'cuts': [lo, hi], 'cutsFrom': ref,
                'samples': K, 'seed': seed, 'model': {'path': Path(model_path).as_posix(), 'sha256': hashlib.sha256(raw).hexdigest()}}
    return forecast, cells, res, draw.ids
