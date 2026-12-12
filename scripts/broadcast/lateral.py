"""T4 追加指示（Issue #5、2026-12-11）：模式図の丸の縦位置が馬の横位置（内・外）を表すかの検証。

  py -3.10 -I scripts/broadcast/lateral.py dist <RACE_CODE> ...       1. 既存の追跡（detections.csv.gz）から縦座標の分布 → docs/laps-broadcast/lateral-step1-tables.md
  py -3.10 -I scripts/broadcast/lateral.py stability <RACE_CODE> ...  1. 進行方向で向きを直した「外らしさ」の安定性と発走直後の枠順との一致 → lateral-step1-oriented-tables.md

縦座標 y_px は schematic.py track の字形の一致の最大点（整数の画素、丸の中心）。新しい追跡はしない。
ラップ・横位置はレース結果である。当該レースの特徴量・public/data・予想の生成経路に入れてはならない。
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding='utf-8')
import schematic as sc  # noqa: E402

DOCS = ROOT / 'docs' / 'laps-broadcast'
MIN_SCORE = 0.8
DISC_D = 2 * sc.BASE_LAYOUT['disc_radius_px']


def race_stats(code):
    v = sc.set_layout(code)
    meta = sc.race_meta(code)
    d = pd.read_csv(sc.work(code) / 'detections.csv.gz')
    d = d[d.score >= MIN_SCORE].copy()
    fps = json.loads((sc.work(code) / 'clock_raw.json').read_text(encoding='utf-8'))['fps']
    lo, hi = sc.LAYOUT['rear_pin_x']
    d['pinned'] = (d.x_px < lo) | (d.x_px > hi)
    y0, y1 = np.percentile(d.y_px, [0.5, 99.5])
    top = float((d.y_px <= y0 + 2).mean())
    bot = float((d.y_px >= y1 - 2).mean())
    # 時間の振る舞い：同じ馬の連続フレームの |Δy|
    dy = []
    for n, g in d.sort_values('frame').groupby('number'):
        f, y = g.frame.to_numpy(), g.y_px.to_numpy()
        ok = np.diff(f) == 1
        dy.append(np.abs(np.diff(y))[ok])
    dy = np.concatenate(dy) if dy else np.array([])
    # 1 秒の中央値に均した y：馬の中の揺れと馬どうしの差
    d['sec'] = (d.frame / fps).astype(int)
    s = d[~d.pinned].groupby(['number', 'sec']).y_px.median().reset_index()
    per = s.groupby('number').y_px
    within = float(np.sqrt((per.var(ddof=0)).mean()))
    between = float(per.mean().std(ddof=0))
    # 10 秒後・30 秒後の y の相関（同じ馬、均した値）
    ac = {}
    for lag in (10, 30):
        a = s.merge(s.assign(sec=s.sec - lag), on=['number', 'sec'], suffixes=('', '_lag'))
        ac[lag] = float(np.corrcoef(a.y_px, a.y_px_lag)[0, 1]) if len(a) > 20 else np.nan
    # 1 秒ごとに馬の上下の順位が 10 秒でどれだけ入れ替わるか（Kendall τ）
    from scipy.stats import kendalltau
    taus = []
    piv = s.pivot(index='sec', columns='number', values='y_px')
    for t in piv.index:
        if t + 10 in piv.index:
            a, b = piv.loc[t], piv.loc[t + 10]
            m = a.notna() & b.notna()
            if m.sum() >= 6:
                taus.append(kendalltau(a[m], b[m])[0])
    pin = d[d.pinned]
    return {'race_code': code, 'race': meta['race'], 'variant': v['variant'], 'field': meta['field'], 'n': int(len(d)),
            'y_p0_5': float(y0), 'y_p99_5': float(y1), 'span_px': float(y1 - y0), 'span_discs': float((y1 - y0) / DISC_D),
            'share_top_end': top, 'share_bottom_end': bot, 'distinct_y': int(d.y_px.nunique()),
            'dy0': float((dy == 0).mean()), 'dy1_2': float(((dy >= 1) & (dy <= 2)).mean()),
            'dy3_10': float(((dy >= 3) & (dy <= 10)).mean()), 'dy_gt10': float((dy > 10).mean()),
            'within_sd_px': within, 'between_sd_px': between, 'ac10': ac[10], 'ac30': ac[30],
            'tau10_median': float(np.median(taus)) if taus else np.nan,
            'pinned_n': int(len(pin)), 'pinned_y_sd_px': float(pin.y_px.std()) if len(pin) > 5 else np.nan,
            'pinned_y_iqr_px': float(np.subtract(*np.percentile(pin.y_px, [75, 25]))) if len(pin) > 5 else np.nan,
            'unpinned_y_iqr_px': float(np.subtract(*np.percentile(d[~d.pinned].y_px, [75, 25]))),
            'pinned_share_at_ends': float(((pin.y_px <= y0 + 2) | (pin.y_px >= y1 - 2)).mean()) if len(pin) else np.nan,
            'hist': np.histogram(d.y_px, bins=np.arange(870, 1070, 4))[0].tolist()}


LEFT_TRACKS = set(range(11, 17)) | {23, 25, 27}     # 左回り（芝 11〜16、ダート 23・25・27）


def flips(d, jump_px=150, min_share=3):
    """模式図が 180° 回転する時刻（中継のカメラが進行方向の逆から映す画に切り替わる）。多くの馬の x が同時に大きく跳ぶフレーム。"""
    hits = []
    for n, g in d.sort_values('frame').groupby('number'):
        f, x = g.frame.to_numpy(), g.x_px.to_numpy()
        ok = (np.diff(f) <= 45) & (np.abs(np.diff(x)) > jump_px)
        hits += list(f[1:][ok])
    hits = np.sort(np.array(hits))
    nh = d.number.nunique()
    ev = []
    for f in hits:
        if ((hits >= f) & (hits < f + 30)).sum() >= max(min_share, nh // 3) and (not ev or f - ev[-1] > 60):
            ev.append(int(f))
    return ev


def orient(code, d, tol=6, smooth_sec=1.0):
    """フレームごとの進行方向（+1 = 画面の右へ、−1 = 左へ）。先頭の丸は進行方向の端に固定されるので、
    最も右の丸が右の固定位置にあれば右へ、最も左の丸が左の固定位置にあれば左へ。両方・どちらでもないフレームは前後から埋め、
    smooth_sec の多数決でならす。標識線（後ろへ流れる）の動きとの一致を確かめに出す。"""
    g = d.groupby('frame').x_px
    mx, mn = g.max(), g.min()
    # 先頭の固定位置はレースの最頻値から（2 月のフェブラリーS は 707／1346 で、11 月の画面の 716／1375 と違った）。
    # 後端の張り付き（rear_pin_x の外）より内側の最頻値
    lo, hi = sc.LAYOUT['rear_pin_x']
    fr = float(mx[mx < hi - 20].round().mode().iloc[0])
    fl = float(mn[mn > lo + 20].round().mode().iloc[0])
    right = (mx - fr).abs() <= tol
    left = (mn - fl).abs() <= tol
    lab = pd.Series(np.where(right & ~left, 1, np.where(left & ~right, -1, 0)), index=mx.index)
    lab = lab.replace(0, np.nan).ffill().bfill().fillna(0)
    fps = json.loads((sc.work(code) / 'clock_raw.json').read_text(encoding='utf-8'))['fps']
    w = max(1, int(round(smooth_sec * fps)))
    lab = np.sign(lab.rolling(w, center=True, min_periods=1).mean()).replace(0, np.nan).ffill().bfill().fillna(0).astype(int)
    ch = lab.index[1:][np.diff(lab.to_numpy()) != 0]
    segs, start = [], int(lab.index[0])
    for f in list(ch) + [int(lab.index[-1]) + 1]:
        segs.append({'from_frame': start, 'to_frame': int(f), 'dir': int(lab.loc[start])})
        start = int(f)
    # 標識線の動きとの一致（右へ進むとき標識は左へ流れる）
    tr = json.loads((sc.work(code) / 'markers.json').read_text(encoding='utf-8'))
    agree = []
    for m in tr:
        if len(m['frames']) > 5:
            dm = -int(np.sign(np.polyfit(m['frames'], m['x'], 1)[0]))
            fs = [f for f in m['frames'] if f in lab.index]
            if fs:
                agree.append(int(np.sign(lab.loc[fs].mean())) == dm)
    dirn = lab.reindex(d.frame).to_numpy()
    return dirn, {'segments': segs, 'marker_agree': int(sum(agree)), 'marker_n': len(agree), 'front_pins_x': [fl, fr]}


def lateral_frame(code, rule='left_of_travel_is_inside_on_left_turn'):
    """検出ごとの「外らしさ」out_px：フレームの中央値からの縦のずれに、進行方向と周回方向の符号を掛けたもの（正 = 外）。
    規則（2026-12-11、JC で見つけた形）：左回りでは進行方向の左が内（画面の右へ進むとき内が上）。右回りはその逆と置き、
    発走直後の枠番との順位相関で確かめる。"""
    sc.set_layout(code)
    meta = sc.race_meta(code)
    d = pd.read_csv(sc.work(code) / 'detections.csv.gz')
    d = d[d.score >= MIN_SCORE].copy()
    lo, hi = sc.LAYOUT['rear_pin_x']
    d['pinned'] = (d.x_px < lo) | (d.x_px > hi)
    d['dir'], segs = orient(code, d)
    d['res'] = d.y_px - d.groupby('frame').y_px.transform('median')
    turn = 1 if meta['track_code'] in LEFT_TRACKS else -1
    d['out_px'] = d.res * d.dir * turn
    fps = json.loads((sc.work(code) / 'clock_raw.json').read_text(encoding='utf-8'))['fps']
    d['sec'] = (d.frame / fps).astype(int)
    return d, segs, meta, turn, fps


def race_stability(code):
    from scipy.stats import kendalltau
    d, segs, meta, turn, fps = lateral_frame(code)
    u = d[~d.pinned]
    s = u.groupby(['number', 'sec']).out_px.median().reset_index()
    per = s.groupby('number').out_px
    ac = {}
    for lag in (10, 30, 60):
        a = s.merge(s.assign(sec=s.sec - lag), on=['number', 'sec'], suffixes=('', '_l'))
        ac[lag] = float(np.corrcoef(a.out_px, a.out_px_l)[0, 1]) if len(a) > 20 else np.nan
    # 発走直後：模式図に最初に半数以上が出た秒から 10 秒の、馬番（= 枠の並び）と外らしさの順位相関
    piv = s.pivot(index='sec', columns='number', values='out_px')
    cnt = piv.notna().sum(1)
    first = cnt[cnt >= max(6, meta['field'] // 2)].index
    taus = []
    if len(first):
        for t in range(first[0], first[0] + 10):
            if t in piv.index:
                r = piv.loc[t].dropna()
                if len(r) >= max(6, meta['field'] // 2):
                    taus.append(float(kendalltau(r.index, r.values)[0]))
    return {'race_code': code, 'race': meta['race'], 'turn': 'L' if turn > 0 else 'R', 'variant': sc.LAYOUT['variant'],
            'n_flips': len(segs['segments']) - 1, 'segments': segs['segments'],
            'marker_agree': f"{segs['marker_agree']}/{segs['marker_n']}",
            'within_sd_px': float(np.sqrt(per.var(ddof=0).mean())), 'between_sd_px': float(per.mean().std(ddof=0)),
            'ac10': ac[10], 'ac30': ac[30], 'ac60': ac[60], 'start_sec': int(first[0]) if len(first) else None,
            'start_tau_median': float(np.median(taus)) if taus else np.nan, 'start_tau_min': float(min(taus)) if taus else np.nan,
            'start_n_sec': len(taus)}


def cmd_stability(codes):
    rows = [race_stability(c) for c in codes]
    (sc.work('lateral') / 'stability.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    f = lambda x, k=2: '—' if x is None or (isinstance(x, float) and np.isnan(x)) else f'{x:.{k}f}'  # noqa: E731
    L = ['# 模式図の縦位置：進行方向で向きを直した「外らしさ」（`scripts/broadcast/lateral.py stability` の出力）\n',
         '外らしさ = （丸の y − そのフレームの中央値）× 進行方向（画面の右 +1／左 −1）× 周回（左回り +1／右回り −1）。正 = 外。'
         '後端の張り付きは除く。1 秒の中央値に均してから集計。発走直後 τ = 模式図に半数以上が最初に出た秒から 10 秒の、'
         '馬番と外らしさの Kendall τ（毎秒の中央値・最小）。\n',
         '| レース | 周回 | 配置 | 回転 | 標識線と一致 | 馬の中 SD | 馬どうし SD | 相関 10 秒 | 30 秒 | 60 秒 | 発走直後 τ 中央値 | 最小 | 秒数 |',
         '|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for r in rows:
        L.append(f"| {r['race']} | {r['turn']} | {r['variant']} | {r['n_flips']} | {r['marker_agree']} | {f(r['within_sd_px'], 1)} | "
                 f"{f(r['between_sd_px'], 1)} | {f(r['ac10'])} | {f(r['ac30'])} | {f(r['ac60'])} | {f(r['start_tau_median'])} | "
                 f"{f(r['start_tau_min'])} | {r['start_n_sec']} |")
    out = DOCS / 'lateral-step1-oriented-tables.md'
    out.write_text('\n'.join(L) + '\n', encoding='utf-8')
    print(out)


def cmd_dist(codes):
    rows = [race_stats(c) for c in codes]
    (sc.work('lateral') / 'dist.json').write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding='utf-8')
    f = lambda x, k=2: '—' if x is None or (isinstance(x, float) and np.isnan(x)) else f'{x:.{k}f}'  # noqa: E731
    L = ['# 模式図の縦位置の分布（`scripts/broadcast/lateral.py dist` の出力）\n',
         f'検出は字形の一致の点 ≥ {MIN_SCORE}。y は丸の中心の画素（整数）。丸の直径 {DISC_D} px。'
         '「端」= そのレースの 0.5% 点・99.5% 点から 2 px 以内。張り付き = 交差の x が `rear_pin_x` の外（後端）。\n',
         '## 1. 範囲と時間の振る舞い\n',
         '| レース | 配置 | 頭数 | 検出 | y 0.5%–99.5% | 幅 px（丸） | 上端 | 下端 | y の値の数 | Δy=0 | 1–2 | 3–10 | >10 | 馬の中 SD | 馬どうし SD | 相関 10 秒 | 30 秒 | τ 10 秒 |',
         '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for r in rows:
        L.append(f"| {r['race']} | {r['variant']} | {r['field']} | {r['n']} | {r['y_p0_5']:.0f}–{r['y_p99_5']:.0f} | "
                 f"{r['span_px']:.0f}（{r['span_discs']:.1f}） | {r['share_top_end']:.1%} | {r['share_bottom_end']:.1%} | {r['distinct_y']} | "
                 f"{r['dy0']:.1%} | {r['dy1_2']:.1%} | {r['dy3_10']:.1%} | {r['dy_gt10']:.2%} | {f(r['within_sd_px'], 1)} | "
                 f"{f(r['between_sd_px'], 1)} | {f(r['ac10'])} | {f(r['ac30'])} | {f(r['tau10_median'])} |")
    L += ['', '## 2. 後端に張り付いた馬の縦位置\n',
          '| レース | 張り付きの検出 | y の SD px | y の IQR px（張り付き） | IQR（それ以外） | 端にいる割合 |', '|---|---|---|---|---|---|']
    for r in rows:
        L.append(f"| {r['race']} | {r['pinned_n']} | {f(r['pinned_y_sd_px'], 1)} | {f(r['pinned_y_iqr_px'], 1)} | "
                 f"{f(r['unpinned_y_iqr_px'], 1)} | {f(r['pinned_share_at_ends'] * 100 if r['pinned_n'] else np.nan, 1)}% |")
    L += ['', '## 3. y の度数（4 px ごと、870〜1066）\n', '| レース | 度数 |', '|---|---|']
    for r in rows:
        L.append(f"| {r['race']} | {' '.join(str(x) for x in r['hist'])} |")
    out = DOCS / 'lateral-step1-tables.md'
    out.write_text('\n'.join(L) + '\n', encoding='utf-8')
    print(out)


if __name__ == '__main__':
    {'dist': cmd_dist, 'stability': cmd_stability}[sys.argv[1]](sys.argv[2:])
