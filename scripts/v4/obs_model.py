"""v4 B5：観測モデル（固定。docs/race-simulator-v4-design.md 6.2・8.5、R6。学習しない）。

  python -I scripts/v4/obs_model.py        -> outputs/v4/b5_checks.json（単体検査だけ。判定はしない）

シミュレーターの出力（各地点の先頭からの秒差）を観測の形に直す変換と、その逆。
  角の秒差 → 通過順表記の記号 → 馬身      秒差を、先頭から順に並べた隣の馬との差（秒）で区切り、差を記号に直す。記号の幅は
                                           transitions.e2_widths（A0 が通過順表記を秒に直すのに使った角ごとの校正幅、公開系
                                           2025-06-01 締切、文書の 6.2）をそのまま逆に使う。幅は outputs/v4/schema.json の
                                           transitions_meta.widths（A0 が表を作ったときの値）から読む（コピーしない。
                                           `widths_from_runs` は同じ関数 transitions.e2_widths で作り直す）。
  記号 → 秒                                累積記号数 × 角ごとの校正幅（transitions.points_of と同じ式）
  記号 → 馬身                              累積記号数 × 区分の中央値（diagnose_margins.MIDDLE = {'()': 0, '': .6, ',': 1.5, '-': 3.5, '=': 6.5}。
                                           data.py が v3 の g{c} と照合した馬身と同じ値）
  ゴールの着差                             1 秒 = 5.7 馬身（実測）
  内外                                     幾何による参考だけ（予想として出さない）

秒 → 記号の規則（文書に数値の指定がない部分。未決事項として b5_checks.json に記録）：校正幅は記号の順に単調でない（角 1〜3 で '' > ','）ので
最も近い幅で記号にすると記号の意味の順序が崩れる。既定（rule='band'）は、差（秒）を角ごとの 1 馬身あたりの秒（校正幅から）で馬身にして JRA の区分
（0.3・1・2・5 馬身）で記号にする。rule='nearest' は最も近い校正幅（読み取りの完全な逆、順序は崩れる）。
"""
import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import pace_model as pm  # noqa: E402
import diagnose_margins as dm  # noqa: E402

ROOT = HERE.parents[1]
OUT = ROOT / 'outputs' / 'v4'
SEPS = ['()', '', ',', '-', '=']                       # 併走（差 0 の群）、記号なし、',', '-', '='（transitions.SEPS と同じ並び）
SEP_COL = {'()': 'ab', '': 'none', ',': 'comma', '-': 'dash', '=': 'eq'}
LENGTHS = {'()': 0.0, **pm.GAP_LENGTHS}                # = dm.MIDDLE
LENGTHS_PER_SECOND = 5.7                               # 6.2・8.5：ゴールの実測の 1 秒 ≈ 5.7 馬身
FIT_END = '20250601'


# ------------------------------------------------------------------------------------------------ 幅（角ごと、公開系）
def load_widths(path=None):
    """{角 c: {記号: 秒}}。outputs/v4/schema.json の transitions_meta.widths（A0 が使った校正幅）。(widths, fit_end, max_source_date) を返す。"""
    doc = json.loads((Path(path) if path else OUT / 'schema.json').read_text(encoding='utf-8'))['transitions_meta']
    w = {int(c): {s: float(v) for s, v in d['seconds'].items()} for c, d in doc['widths'].items()}
    return w, doc['fit_end'], doc['max_source_date']


def widths_from_runs(runs=None, races=None, fit_end=FIT_END):
    """同じ関数（transitions.e2_widths）で校正幅を作り直す。"""
    import pandas as pd
    import transitions as tr
    runs = pd.read_pickle(OUT / 'runs.pkl') if runs is None else runs
    races = pd.read_pickle(OUT / 'races.pkl') if races is None else races
    return {int(c): d['seconds'] for c, d in tr.e2_widths(runs, races, fit_end).items()}


_W, _FIT_END, _MAX_SRC = None, None, None


def widths():
    global _W, _FIT_END, _MAX_SRC
    if _W is None:
        _W, _FIT_END, _MAX_SRC = load_widths()
    return _W


def width_vector(corner, w=None):
    d = (w or widths())[int(corner)]
    return np.array([d[s] for s in SEPS], float)


BAND_EDGES = np.array([0.3, 1.0, 2.0, 5.0])   # 馬身。JRA の記号の区分（diagnose_margins.band と同じ。'()' <= 0.3 < '' < 1 <= ',' < 2 <= '-' < 5 <= '='）
DEFAULT_RULE = 'band'


def seconds_per_length(corner, w=None):
    """角ごとの 1 馬身あたりの秒：校正幅を区分の中央値（LENGTHS）に原点を通る最小二乗で当てた傾き。"""
    v, m = width_vector(corner, w), np.array([LENGTHS[s] for s in SEPS])
    return float(m @ v / (m @ m))


def thresholds(corner, w=None):
    """rule='band' の境界（秒）：JRA の区分の端（馬身）× 角ごとの 1 馬身あたりの秒。区分の順序（'()' < '' < ',' < '-' < '='）を守る。"""
    return BAND_EDGES * seconds_per_length(corner, w)


def step_to_symbol_index(step_s, corner, w=None, rule=None):
    """隣の馬との差（秒、>= 0）→ SEPS の添字。
    rule='band'（既定）：差を馬身にして JRA の区分で記号にする（記号の意味の順序を守る）。校正幅は記号 → 秒の向きにだけ使う。
    rule='nearest'：校正幅のうち最も近いもの。校正幅は記号の順に単調でない（角 1・2・3 で '' が ',' より大きい）ので、記号の
    意味の順序は崩れるが、記号 → 秒 → 記号は完全に元に戻る。"""
    step = np.asarray(step_s, float)
    if (rule or DEFAULT_RULE) == 'nearest':
        return np.argmin(np.abs(step[..., None] - width_vector(corner, w)), axis=-1)
    return np.searchsorted(thresholds(corner, w), step, side='right')


def seconds_to_symbols(gap_s, corner, w=None, rule=None):
    """1 頭 1 値の秒差（先頭からの秒、NaN は通過なし）→ 通過順表記の記号。
    戻り値 dict：order（走る順の 0 始まりの位置、NaN は通過なし。同じ秒差は与えた順）、sep（走る順の記号、先頭は None）、
    counts（形 (n, 5)：先頭から自分までの記号別の累積数。runs.pkl の c{c}_ab…c{c}_eq と同じ並び SEPS）、text（通過順表記の文字列。
    馬番は与えた順の添字 + 1）。"""
    g = np.asarray(gap_s, float)
    n = len(g)
    ok = np.flatnonzero(~np.isnan(g))
    srt = ok[np.argsort(g[ok], kind='stable')]
    counts = np.full((n, len(SEPS)), np.nan)
    order = np.full(n, np.nan)
    seps = []
    cnt = np.zeros(len(SEPS))
    for k, i in enumerate(srt):
        if k:
            j = int(step_to_symbol_index(g[i] - g[srt[k - 1]], corner, w, rule))
            cnt[j] += 1
            seps.append(SEPS[j])
        else:
            seps.append(None)
        counts[i] = cnt
        order[i] = k
    return {'order': order, 'sep': seps, 'counts': counts, 'text': symbols_to_text([(int(i) + 1, s) for i, s in zip(srt, seps)])}


def symbols_to_text(seq):
    """[(馬番, 記号)]（走る順、先頭の記号は None）→ 通過順表記。'()' は直前の馬と同じ括弧の中に入れる。"""
    units = []
    for u, s in seq:
        if s == '()' and units:
            units[-1][1].append(u)
        else:
            units.append([s or '', [u]])
    out = ''
    for s, m in units:
        out += s + (str(m[0]) if len(m) == 1 else '(' + ','.join(map(str, m)) + ')')
    return out


# ------------------------------------------------------------------------------------------------ 記号 → 秒・馬身
def symbols_to_seconds(counts, corner, w=None):
    """記号別の累積数（..., 5）→ 先頭からの秒差。NaN は NaN のまま。"""
    return np.asarray(counts, float) @ width_vector(corner, w)


def symbols_to_lengths(counts):
    return np.asarray(counts, float) @ np.array([LENGTHS[s] for s in SEPS])


def seconds_to_lengths(gap_s, corner, w=None, rule=None):
    """秒差 → 記号 → 馬身（8.5 の角の馬身差）。"""
    return symbols_to_lengths(seconds_to_symbols(gap_s, corner, w, rule)['counts'])


def text_to_counts(text, corner=None):
    """実際の通過順表記（末尾の通過していない馬を除く）→ ({馬番: 記号別の累積数}, 走る順の [(馬番, 記号)])。data.py の split_passing と
    diagnose_margins.separators（A0 が使ったもの）をそのまま使う。"""
    import data as d
    head, absent = d.split_passing(text)
    seq = dm.separators(head)
    cnt = dict.fromkeys(SEPS, 0)
    out = {}
    for u, s in seq:
        if s is not None:
            cnt[s] += 1
        out[u] = np.array([cnt[x] for x in SEPS], float)
    return out, seq, absent


# ------------------------------------------------------------------------------------------------ ゴール・内外
def finish_seconds_to_lengths(sec):
    return np.asarray(sec, float) * LENGTHS_PER_SECOND


def finish_lengths_to_seconds(length):
    return np.asarray(length, float) / LENGTHS_PER_SECOND


def lateral_reference(y, group, angle_turned=None):
    """内外：幾何による参考だけ（予想として出さない）。y = 内柵からの横位置（m）、group = 併走群の ID（同じ地点で並ぶ馬は同じ ID）。
    返すのは通過順表記の l{c} と同じ定義の群の中の位置（0 = 最内）と、angle_turned（その区間で曲がる角、ラジアン）を与えたときの
    外を回ることによる余分な距離 y × 角（courses.py の M3 と同じ幾何）。"""
    y, group = np.asarray(y, float), np.asarray(group)
    lane = np.full(len(y), np.nan)
    for gid in np.unique(group):
        m = np.flatnonzero((group == gid) & ~np.isnan(y))
        lane[m[np.argsort(y[m], kind='stable')]] = np.arange(len(m))
    extra = None if angle_turned is None else y * float(angle_turned)
    return lane, extra


# ------------------------------------------------------------------------------------------------ 単体検査
def checks(n_races=3000, seed=0):
    import pandas as pd
    sys.stdout.reconfigure(encoding='utf-8')
    runs = pd.read_pickle(OUT / 'runs.pkl')
    races = pd.read_pickle(OUT / 'races.pkl')
    tr = pd.read_pickle(OUT / 'transitions.pkl')
    w, fit_end, max_src = load_widths()
    rec = widths_from_runs(runs, races)
    res = {'fit_end': fit_end, 'max_source_date': max_src,
           'widths_source': {'file': 'outputs/v4/schema.json transitions_meta.widths (written by scripts/v4/transitions.py main, from '
                                     'transitions.e2_widths(runs, races, FIT_END): per-corner least squares of cumulative symbol counts on '
                                     't600 time gap, no intercept, races before fit_end with complete field)',
                             'seconds_per_symbol': {str(c): {(s or 'none'): v for s, v in d.items()} for c, d in w.items()},
                             'widths_monotone_in_symbol_order': {str(c): bool(np.all(np.diff(width_vector(c, w)) > 0)) for c in w},
                             'recomputed_by_transitions.e2_widths_max_abs_diff': float(max(abs(rec[c][s] - w[c][s]) for c in w for s in SEPS)),
                             'band_edges_lengths': BAND_EDGES.tolist(), 'seconds_per_label_length_by_corner': {str(c): seconds_per_length(c, w) for c in w},
                             'band_thresholds_s_by_corner': {str(c): thresholds(c, w).tolist() for c in w},
                             'default_rule': DEFAULT_RULE,
                             'lengths_per_symbol': {(s or 'none'): v for s, v in LENGTHS.items()},
                             'lengths_equal_diagnose_margins_MIDDLE': bool(LENGTHS == dm.MIDDLE),
                             'finish_lengths_per_second': LENGTHS_PER_SECOND}}
    rng = np.random.default_rng(seed)
    # 1. 合成の場：秒 → 記号 → 秒（段が校正幅そのものか）→ 記号
    res['synthetic_round_trip'] = {}
    for rule in ('band', 'nearest'):
        worst, ident, bins_n, n_fields, n_fields_ok = 0.0, 0, np.zeros(len(SEPS), int), 0, 0
        for c in (1, 2, 3, 4):
            v = width_vector(c, w)
            for _ in range(400):
                n = int(rng.integers(8, 19))
                steps = rng.exponential(rng.uniform(0.05, 0.6), n - 1) * (rng.random(n - 1) > 0.15)
                g = np.concatenate([[0.0], np.cumsum(steps)])[rng.permutation(n)]
                s = seconds_to_symbols(g, c, w, rule)
                sec = symbols_to_seconds(s['counts'], c, w)
                s2 = seconds_to_symbols(sec, c, w, rule)
                ident += int(s2['sep'] == s['sep'] and np.array_equal(s2['counts'], s['counts']))
                srt = np.argsort(s['order'])
                dstep = np.diff(sec[srt])
                sym_i = np.array([SEPS.index(x) for x in s['sep'][1:]])
                n_fields_ok += int(np.allclose(dstep, v[sym_i]))      # 各段は記号の幅そのもの（記号の区分の中心）
                worst = max(worst, float(np.abs(dstep - v[sym_i]).max()))
                bins_n += np.bincount(sym_i, minlength=len(SEPS))
                n_fields += 1
        res['synthetic_round_trip'][rule] = {
            'fields': n_fields, 'fields_with_every_step_equal_to_its_symbol_width': n_fields_ok, 'max_abs_step_error_vs_symbol_width_s': worst,
            'fields_symbols_seconds_symbols_identical': ident, 'steps_per_symbol': dict(zip([s or 'none' for s in SEPS], bins_n.tolist()))}
    # 2. 実際の通過順表記：文字列 → 記号別の累積数 → 秒（transitions.pkl と照合）→ 記号 → 文字列
    ok_races = races[races.complete & (races.date < FIT_END)]
    codes = ok_races.index.to_numpy()[rng.choice(len(ok_races), min(n_races, len(ok_races)), replace=False)]
    trk = tr[tr.seg_from.isin(['c1', 'c2', 'c3', 'c4'])].drop_duplicates(['RACE_CODE', 'UMABAN', 'seg_from']).set_index(['RACE_CODE', 'UMABAN', 'seg_from']).gap_start
    rt = {r: {'sym': 0, 'txt': 0} for r in ('band', 'nearest')}
    n_cmp = n_cnt = n_corner = n_trcmp = 0
    md_tr, bad = 0.0, []
    for code in codes:
        r = races.loc[code]
        x = runs[runs.RACE_CODE == code].set_index('UMABAN')
        for k in (1, 2, 3, 4):
            cstr = str(r[f'corner{k}']).strip()
            if cstr not in ('1', '2', '3', '4') or not str(r[f'passing{k}']).strip():
                continue
            c = int(cstr)
            try:
                cnts, seq, absent = text_to_counts(r[f'passing{k}'])
            except ValueError:
                continue
            if not seq or {u for u, _ in seq} | absent != set(x.index.astype(int)):
                continue
            n_corner += 1
            if k == [kk for kk in (1, 2, 3, 4) if str(r[f'corner{kk}']).strip() == cstr][-1]:   # runs.pkl は同じ角を 2 回通る場合は後の通過
                for u, v in cnts.items():
                    n_cmp += 1
                    n_cnt += int(np.array_equal(x.loc[u, [f'c{c}_{SEP_COL[s]}' for s in SEPS]].to_numpy(float), v))
                    key = (code, u, f'c{c}')
                    if key in trk.index:
                        n_trcmp += 1
                        md_tr = max(md_tr, abs(float(symbols_to_seconds(v, c, w)) - float(trk.loc[key])))
            order = [u for u, _ in seq]
            sec = np.full(max(order), np.nan)
            for u, v in cnts.items():
                sec[u - 1] = float(symbols_to_seconds(v, c, w))
            for rule in rt:
                s2 = seconds_to_symbols(sec, c, w, rule)
                items = sorted((int(s2['order'][i]), i + 1, s2['sep'][int(s2['order'][i])]) for i in range(len(sec)) if not np.isnan(s2['order'][i]))
                back = [(u, sp) for _, u, sp in items]
                rt[rule]['sym'] += int(back == seq)
                rt[rule]['txt'] += int(symbols_to_text(back) == symbols_to_text(seq))
    res['real_passing_strings'] = {
        'races_sampled': int(len(codes)), 'corner_strings_used': n_corner,
        'horse_counts_compared_with_runs_pkl': n_cmp, 'horse_counts_identical_to_runs_pkl': n_cnt,
        'horse_seconds_compared_with_transitions_pkl_gap_start': n_trcmp, 'max_abs_diff_seconds_vs_transitions_pkl': md_tr,
        'corner_strings_symbols_to_seconds_to_symbols_identical': {r: v['sym'] for r, v in rt.items()},
        'corner_strings_text_round_trip_identical': {r: v['txt'] for r, v in rt.items()},
        'note': 'transitions.pkl gap_start rows exist for corner points that are not merged with the 600m point and whose rank_start is observed'}
    # 3. 着差
    a = np.array([0.0, 0.1, 1.0, 2.5])
    res['finish_margin'] = {'lengths_per_second': LENGTHS_PER_SECOND, 'seconds_to_lengths_example': finish_seconds_to_lengths(a).tolist(),
                            'round_trip_max_abs': float(np.abs(finish_lengths_to_seconds(finish_seconds_to_lengths(a)) - a).max())}
    # 4. 内外（幾何の参考）
    lane, extra = lateral_reference([1.0, 3.0, 2.0, 5.0], [0, 0, 0, 1], angle_turned=np.pi / 2)
    res['lateral_reference_example'] = {'lane': lane.tolist(), 'extra_distance_m_for_quarter_turn': extra.tolist()}
    res['open_points'] = [
        'seconds -> symbol rule is not specified in the design. The E2 widths are NOT monotone in the symbol order in corners 1-3 (none > comma), so a nearest-width inverse '
        'reorders the meaning of the symbols. Default rule band: step in seconds / (corner seconds-per-length from the widths) compared with the JRA band edges '
        '(0.3, 1, 2, 5 lengths). Alternative nearest: exact inverse of the reading, loses symbol order. Neither affects symbol -> seconds (the A0 direction) or B4',
        'symbol -> lengths uses the JRA band middles (dm.MIDDLE, 0/0.6/1.5/3.5/6.5), the same lengths data.py reconciled with v3 g{c}; the design says only seconds -> symbol -> lengths',
        'steps are quantised unit by unit, so a cumulative gap accumulates rounding: seconds -> symbols -> seconds reproduces the symbol-bin centres (calibrated widths), not the input seconds']
    (OUT / 'b5_checks.json').write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    return res


if __name__ == '__main__':
    print(json.dumps(checks(), ensure_ascii=False, indent=1, default=float))
