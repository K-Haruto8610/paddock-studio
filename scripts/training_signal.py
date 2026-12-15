"""T2（Issue #9）調教シグナル測定：最終追いの平常時からの乖離は、能力の列が知っている以上に発揮度を予告するか。

  python -I scripts/training_signal.py      -> outputs/training-signal/（signals.pkl, result.json）と docs/training-signal-t2.md

定義：docs/archive/agent-tasks-2026-12-15.md の T2 節（Muse の事前登録）と docs/training-signal-t2-prereg.md（実装上の解釈、結果の前に固定）。
DB は読み取り専用。public / v2.0 / v4 の公開経路には触らない。調教はレース前日までの記録だけ、ベースラインは対象日より前だけ。
オッズ・人気・払戻・マイニング予想は使わない。
"""
import json
import sys
import time
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.stdout.reconfigure(encoding='utf-8')

V4 = ROOT / 'outputs' / 'v4'
OUT = ROOT / 'outputs' / 'training-signal'
DOC = ROOT / 'docs' / 'training-signal-t2.md'
LO, HI = 45.0, 90.0
FINAL_WINDOW = 7
BASE_WINDOW = 180
MIN_BASE = 5
PERIODS = {'select': ('20250601', '20250831'), 'report': ('20250901', '20251231')}
CANDS = ['W1', 'W2', 'W3', 'W4']
N_BOOT, N_PERM, N_BOOT_PERM = 2000, 200, 500
SEED = 20261209


def ordinal(s):
    s = np.asarray(s, dtype=str)
    return np.array([date(int(x[:4]), int(x[4:6]), int(x[6:8])).toordinal() for x in s])


def num(s, scale=10.0):
    v = pd.to_numeric(pd.Series(s, dtype='str').str.strip(), errors='coerce')
    return (v / scale).where(v > 0)


# ------------------------------------------------------------------------------------------------ データ
def load_runs():
    f = pd.read_pickle(V4 / 'figure_b2.pkl')[['RACE_CODE', 'UMABAN', 'horse', 'date', 'rho_p_public', 'figure_pre_p_public',
                                              'nofeat_ctx_p_public']]
    r = pd.read_pickle(V4 / 'runs.pkl')[['RACE_CODE', 'UMABAN', 'rating_pre']]
    races = pd.read_pickle(V4 / 'races.pkl')[['cls']]
    d = f.merge(r, on=['RACE_CODE', 'UMABAN'], how='left')
    d['cls'] = races.cls.reindex(d.RACE_CODE).to_numpy()
    d = d.rename(columns={'rho_p_public': 'rho'})
    d['expected'] = d.figure_pre_p_public + d.nofeat_ctx_p_public
    d['day'] = ordinal(d.date)
    return d.drop(columns=['figure_pre_p_public', 'nofeat_ctx_p_public'])


def load_training(horses):
    import pymysql
    from build_forecasts import settings
    c = pymysql.connect(**settings.pymysql_kwargs)
    with c.cursor() as q:
        q.execute("""SELECT KETTO_TOROKU_BANGO,CHOKYO_NENGAPPI,TRACEN_KUBUN,TIME_GOKEI_4FURLONG,LAP_TIME_4FURLONG,LAP_TIME_3FURLONG,
                     LAP_TIME_2FURLONG,LAP_TIME_1FURLONG FROM hanro_chokyo""")
        h = pd.DataFrame(q.fetchall(), columns=['horse', 'date', 'tracen', 't4', 'l4', 'l3', 'l2', 'l1'])
        q.execute("""SELECT KETTO_TOROKU_BANGO,CHOKYO_NENGAPPI,TRACEN_KUBUN,TIME_GOKEI_4FURLONG FROM woodchip_chokyo""")
        w = pd.DataFrame(q.fetchall(), columns=['horse', 'date', 'tracen', 't4'])
    c.close()
    raw = {'hanro_rows': len(h), 'wood_rows': len(w)}
    h = h[h.horse.isin(horses)].copy()
    w = w[w.horse.isin(horses)].copy()
    for t in (h, w):
        t['t4'] = num(t.t4)
        t['day'] = ordinal(t.date)
    for k in ('l4', 'l3', 'l2', 'l1'):
        h[k] = num(h[k])
    laps_ok = h[['l4', 'l3', 'l2', 'l1']].notna().all(axis=1)
    h['q'] = (h.l1 - h.t4 / 4).where(laps_ok)
    raw['hanro_out_of_range_share'] = float((~h.t4.between(LO, HI)).mean())
    raw['wood_out_of_range_share'] = float((~w.t4.between(LO, HI)).mean())
    return h, w, raw


def representatives(t, with_q=False):
    """同じ馬・同じ日・同じ種別の代表：4F 合計が 45〜90 秒のセッションの最速（その行の q とトレセンを持つ）。"""
    ok = t[t.t4.between(LO, HI)].sort_values(['horse', 'day', 't4'])
    rep = ok.drop_duplicates(['horse', 'day'], keep='first')
    cols = ['horse', 'day', 'tracen', 't4'] + (['q'] if with_q else [])
    return rep[cols].reset_index(drop=True)


# ------------------------------------------------------------------------------------------------ 信号
def type_signal(runs, rep, with_q):
    """runs（horse, day）ごとに、その種別の W（速さ乖離）と、坂路なら W3。"""
    out_w = np.full(len(runs), np.nan)
    out_q = np.full(len(runs), np.nan)
    g = {h: x for h, x in rep.groupby('horse', sort=False)}
    for h, idx in runs.groupby('horse', sort=False).indices.items():
        x = g.get(h)
        if x is None:
            continue
        days = x.day.to_numpy()
        trc = x.tracen.to_numpy()
        t4 = x.t4.to_numpy()
        q = x.q.to_numpy() if with_q else None
        for i in idx:
            D = runs.day.iat[i]
            j = np.searchsorted(days, D) - 1          # 前日以前の最後の代表
            if j < 0 or days[j] < D - FINAL_WINDOW:
                continue
            lo = np.searchsorted(days, D - BASE_WINDOW)
            sel = np.arange(lo, j)                     # 最終追いの日（j）を除く、180 日前〜最終追いの前
            sel = sel[trc[sel] == trc[j]]
            if len(sel) >= MIN_BASE:
                out_w[i] = np.median(t4[sel]) - t4[j]
            if with_q and not np.isnan(q[j]):
                qs = q[sel]
                qs = qs[~np.isnan(qs)]
                if len(qs) >= MIN_BASE:
                    out_q[i] = np.median(qs) - q[j]
    return out_w, out_q


def volume_signal(runs, h, w):
    """W4：直近 14 日の調教日数 − 15〜182 日前の 14 日区画（12 個）の調教日数の中央値。"""
    allday = pd.concat([h[['horse', 'day']], w[['horse', 'day']]]).drop_duplicates()
    g = {k: np.sort(x.day.to_numpy()) for k, x in allday.groupby('horse', sort=False)}
    out = np.full(len(runs), np.nan)
    for hh, idx in runs.groupby('horse', sort=False).indices.items():
        days = g.get(hh)
        if days is None:
            continue
        for i in idx:
            D = runs.day.iat[i]
            edges = D - 14 * np.arange(0, 14)          # D, D-14, ..., D-182
            cnt = np.searchsorted(days, edges[:-1]) - np.searchsorted(days, edges[1:])   # 区画 k = [D-14(k+1), D-14k)
            recent, blocks = cnt[0], cnt[1:13]
            if blocks.sum() >= MIN_BASE:
                out[i] = recent - np.median(blocks)
    return out


# ------------------------------------------------------------------------------------------------ 統計
def resid(y, X):
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return y - X @ beta


class Period:
    def __init__(self, d, cand):
        m = d[cand].notna() & d.rho.notna() & d.expected.notna() & d.rating_pre.notna()
        x = d[m]
        self.n, self.races = int(m.sum()), int(x.RACE_CODE.nunique())
        self.X = np.c_[np.ones(len(x)), x.expected.to_numpy(), x.rating_pre.to_numpy()]
        self.W = x[cand].to_numpy(float)
        self.ey = resid(x.rho.to_numpy(float), self.X)
        codes, self.race_idx = np.unique(x.RACE_CODE.to_numpy(), return_inverse=True)
        self.nr = len(codes)
        self.pinv = np.linalg.pinv(self.X)
        order = np.argsort(self.race_idx, kind='stable')
        self.order = order
        self.bounds = np.r_[0, np.cumsum(np.bincount(self.race_idx, minlength=self.nr))]

    def r(self, W=None):
        ex = (self.W if W is None else W)
        ex = ex - self.X @ (self.pinv @ ex)
        return float(np.corrcoef(ex, self.ey)[0, 1]), ex

    def race_sums(self, ex):
        ey = self.ey
        cols = [np.ones_like(ex), ex, ey, ex * ex, ey * ey, ex * ey]
        return np.stack([np.bincount(self.race_idx, weights=c, minlength=self.nr) for c in cols], 1)

    def boot(self, ex, n, rng):
        S = self.race_sums(ex)
        Wt = rng.multinomial(self.nr, np.full(self.nr, 1 / self.nr), size=n).astype(float)
        T = Wt @ S
        N, sx, sy, sxx, syy, sxy = T.T
        cov = sxy / N - sx * sy / N ** 2
        vx = sxx / N - (sx / N) ** 2
        vy = syy / N - (sy / N) ** 2
        return cov / np.sqrt(vx * vy)

    def permuted_W(self, rng):
        """同じレースの中で W を入れ替える。"""
        key = rng.random(len(self.W))
        perm = np.lexsort((key, self.race_idx))       # レース順、レース内は乱数順
        W = np.empty_like(self.W)
        W[self.order] = self.W[perm]
        return W


def measure(d):
    res = {}
    P = {(c, p): Period(d[d.date.between(*PERIODS[p])], c) for c in CANDS for p in PERIODS}
    rng = np.random.default_rng(SEED)
    for (c, p), x in P.items():
        r, ex = x.r()
        b = x.boot(ex, N_BOOT, rng)
        res[(c, p)] = dict(n=x.n, races=x.races, r=r, ci=[float(np.percentile(b, 2.5)), float(np.percentile(b, 97.5))])
    # 置換
    perm_r = {k: [] for k in P}
    perm_pass = {c: 0 for c in CANDS}
    any_pass = 0
    for it in range(N_PERM):
        passed = {}
        for c in CANDS:
            sig = []
            for p in PERIODS:
                x = P[(c, p)]
                r, ex = x.r(x.permuted_W(rng))
                perm_r[(c, p)].append(r)
                b = x.boot(ex, N_BOOT_PERM, rng)
                lo, hi = np.percentile(b, [2.5, 97.5])
                sig.append((np.sign(r), lo > 0 or hi < 0))
            passed[c] = sig[0][0] == sig[1][0] and sig[0][1] and sig[1][1]
            perm_pass[c] += passed[c]
        any_pass += any(passed.values())
        if (it + 1) % 50 == 0:
            print(f'  置換 {it + 1}/{N_PERM}', flush=True)
    thr_max = {p: float(np.percentile(np.max([np.abs(perm_r[(c, p)]) for c in CANDS], 0), 95)) for p in PERIODS}
    out = {'per_candidate': {}, 'max_stat_threshold': thr_max, 'fpr_any': any_pass / N_PERM}
    for c in CANDS:
        e = {}
        for p in PERIODS:
            x = res[(c, p)]
            pr = np.abs(perm_r[(c, p)])
            e[p] = dict(x, perm_p95_abs=float(np.percentile(pr, 95)), perm_mean=float(np.mean(perm_r[(c, p)])),
                        exceeds_max_threshold=abs(x['r']) > thr_max[p])
        main = (np.sign(e['select']['r']) == np.sign(e['report']['r'])
                and all(not (e[p]['ci'][0] <= 0 <= e[p]['ci'][1]) for p in PERIODS))
        survive = bool(main and all(e[p]['exceeds_max_threshold'] for p in PERIODS))
        out['per_candidate'][c] = dict(periods=e, main_test=bool(main), fpr=perm_pass[c] / N_PERM, survive=survive)
    out['verdict'] = '信号あり' if any(v['survive'] for v in out['per_candidate'].values()) else '信号なし'
    return out


# ------------------------------------------------------------------------------------------------ 被覆
def coverage(d):
    d = d.copy()
    d['year'] = d.date.str[:4]
    s, w = d.W1.notna(), d.W2.notna()
    d['kind'] = np.select([s & w, s & ~w, ~s & w], ['両方', '坂路のみ', 'ウッドのみ'], 'なし')
    def tab(g):
        t = pd.crosstab(g, d.kind, normalize='index').reindex(columns=['坂路のみ', 'ウッドのみ', '両方', 'なし'], fill_value=0)
        t['W3'] = d.groupby(g).W3.apply(lambda x: x.notna().mean())
        t['W4'] = d.groupby(g).W4.apply(lambda x: x.notna().mean())
        t['runs'] = d.groupby(g).size()
        return t
    by_year = tab(d.year)
    by_cls = tab(d.cls.map(lambda c: {0: '新馬・未勝利', 1: '1勝', 2: '2勝', 3: '3勝', 4: 'OP・L', 5: 'GⅢ', 6: 'GⅡ', 7: 'GⅠ'}.get(c, '不明')))
    gi = d[(d.cls == 7) & d.date.between('20250601', '20251231')]
    gi_tab = gi.groupby(['date', 'RACE_CODE']).agg(runs=('UMABAN', 'size'), W1=('W1', lambda x: x.notna().sum()),
                                                  W2=('W2', lambda x: x.notna().sum()), W3=('W3', lambda x: x.notna().sum()),
                                                  W4=('W4', lambda x: x.notna().sum()), any_W12=('kind', lambda x: (x != 'なし').sum()),
                                                  rho=('rho', lambda x: x.notna().sum())).reset_index()
    return by_year, by_cls, gi_tab


def race_names(codes):
    import pymysql
    from build_forecasts import settings
    c = pymysql.connect(**settings.pymysql_kwargs)
    with c.cursor() as q:
        q.execute('SELECT RACE_CODE,KYOSOMEI_HONDAI FROM race_shosai WHERE RACE_CODE IN (' + ','.join(['%s'] * len(codes)) + ')', list(codes))
        m = {a: b.strip() for a, b in q.fetchall()}
    c.close()
    return m


# ------------------------------------------------------------------------------------------------ 報告
def pct(x):
    return f'{100 * x:.1f}%'


def write_doc(meta, res, cov):
    by_year, by_cls, gi = cov
    L = []
    w = L.append
    w('# T2 調教シグナル測定（Issue #9）— 結果')
    w('')
    w(f'生成：`python -I scripts/training_signal.py`（{meta["generated"]}）。定義：docs/archive/agent-tasks-2026-12-15.md の T2 節と '
      '[docs/training-signal-t2-prereg.md](training-signal-t2-prereg.md)（実装上の解釈、結果の前に固定）。')
    w('')
    w(f'## 判定：**{res["verdict"]}**')
    w('')
    w('| 候補 | 期間 | 走 | レース | 偏相関 r | 95% 区間（レース単位ブートストラップ） | 置換の平均 r | 置換 |r| の95%点 | 最大統計量の閾値 | 主検定 | 偽陽性率 | 生存 |')
    w('|---|---|---|---|---|---|---|---|---|---|---|---|')
    for c in CANDS:
        e = res['per_candidate'][c]
        for p in PERIODS:
            x = e['periods'][p]
            w(f'| {c} | {"選択 2025-06〜08" if p == "select" else "報告 2025-09〜12"} | {x["n"]:,} | {x["races"]:,} | {x["r"]:+.4f} | '
              f'[{x["ci"][0]:+.4f}, {x["ci"][1]:+.4f}] | {x["perm_mean"]:+.4f} | {x["perm_p95_abs"]:.4f} | {res["max_stat_threshold"][p]:.4f} | '
              f'{"通過" if e["main_test"] else "不通過"} | {pct(e["fpr"])} | {"○" if e["survive"] else "×"} |')
    w('')
    w(f'4 候補のどれかが置換データで主検定を通る割合（全体の偽陽性率）：{pct(res["fpr_any"])}（置換 {N_PERM} 回、各ブートストラップ {N_BOOT_PERM} 回）。')
    w('')
    w('読み方：')
    w('')
    w('- 主検定（両期間で同符号、かつ両期間の区間が 0 を含まない）を通った候補は無い。W1 は報告期間だけ区間が 0 をわずかに外れる（負）が、'
      '選択期間は ±0.02 の中で 0。W2・W3 は両期間とも 0 を含む。')
    w('- W4 は選択期間で区間が 0 を外れる（負）が、同じレースの中で入れ替えた置換でも平均 r がほぼ同じ値になる（置換の平均 r の列）。'
      'つまり W4 と発揮度の関係はレース単位（そのレースに出る馬の調教量の水準とそのレースの発揮度の水準）で、馬ごとの信号ではない。'
      '置換データでも主検定を通る割合（偽陽性率）が高いのはこのため。最大統計量の閾値はこの W4 の置換分布で決まっている。')
    w('- 停止条件（AGENT_TASKS T2「止め条件」）により、定義を変えた再測定はしない。')
    w('')
    w('候補：W1 坂路の速さ乖離、W2 ウッドの速さ乖離（どちらもベースライン中央値 − 最終追いの 4F 合計、正 = 普段より速い）、'
      'W3 坂路の終いの質の乖離（正 = 普段より最後の 1F が良い）、W4 量の乖離（直近 14 日の調教日数 − 平常）。'
      '偏相関は期待 figure（figure_pre + xθ + z·b_pre）と rating_pre を統制。')
    w('')
    w('## 対象と欠け')
    w('')
    for p in PERIODS:
        m = meta['periods'][p]
        w(f'- {"選択" if p == "select" else "報告"}期間：出走 {m["runs"]:,}（{m["races"]:,} レース）。figure が計算できない（発揮度が欠ける）走 '
          f'{m["rho_missing"]:,}（{pct(m["rho_missing_share"])}）、rating_pre が欠ける走 {m["rating_missing"]:,}。')
    w(f'- 調教の行：坂路 {meta["training"]["hanro_rows"]:,}、ウッド {meta["training"]["wood_rows"]:,}（DB 全体）。対象馬の行のうち 4F 合計が 45〜90 秒の範囲外：'
      f'坂路 {pct(meta["training"]["hanro_out_of_range_share"])}、ウッド {pct(meta["training"]["wood_out_of_range_share"])}。')
    w('')
    w('## 被覆（figure_b2 の全出走、2020-01〜2026-11）')
    w('')
    w('W1（坂路）・W2（ウッド）が定義できる出走の割合。W3・W4 は定義できる割合。ウッドのデータは 2021-07-27 から。')
    w('')
    for name, t in (('年別', by_year), ('クラス別', by_cls)):
        w(f'### {name}')
        w('')
        w('| | 出走 | 坂路のみ | ウッドのみ | 両方 | なし | W3 | W4 |')
        w('|---|---|---|---|---|---|---|---|')
        for k, r in t.iterrows():
            w(f'| {k} | {int(r.runs):,} | {pct(r["坂路のみ"])} | {pct(r["ウッドのみ"])} | {pct(r["両方"])} | {pct(r["なし"])} | {pct(r.W3)} | {pct(r.W4)} |')
        w('')
    w('### GⅠ（2025-06〜12、レースごと）')
    w('')
    w('| 日付 | レース | 出走 | W1 | W2 | W1かW2 | W3 | W4 | 発揮度あり |')
    w('|---|---|---|---|---|---|---|---|---|')
    for _, r in gi.iterrows():
        w(f'| {r.date} | {r["name"]} | {r.runs} | {r.W1} | {r.W2} | {r.any_W12} | {r.W3} | {r.W4} | {r.rho} |')
    w('')
    w('## 規律の確認')
    w('')
    w('- 調教は対象レース日の前日以前（1〜7 日前の最終追い、180 日前〜前日のベースライン、1〜182 日前の量）だけ。当日の調教は使っていない。')
    w('- 信号の構築に対象レースの結果を使っていない（発揮度は目的変数としてだけ使う）。オッズ・人気・払戻・マイニング予想は読んでいない。')
    w('- public / v2.0 / v4 の公開経路には触っていない。モデルへの統合はしない（信号ありでも別途起案）。')
    return '\n'.join(L) + '\n'


def main():
    t0 = time.time()
    OUT.mkdir(parents=True, exist_ok=True)
    d = load_runs()
    print(f'出走 {len(d):,}', flush=True)
    h, w, raw = load_training(set(d.horse))
    print(f'調教 坂路 {len(h):,} / ウッド {len(w):,}（対象馬）  {time.time() - t0:.0f}s', flush=True)
    d = d.sort_values(['horse', 'day']).reset_index(drop=True)
    d['W1'], d['W3'] = type_signal(d, representatives(h, True), True)
    print(f'W1/W3 {time.time() - t0:.0f}s', flush=True)
    d['W2'], _ = type_signal(d, representatives(w, False), False)
    print(f'W2 {time.time() - t0:.0f}s', flush=True)
    d['W4'] = volume_signal(d, h, w)
    print(f'W4 {time.time() - t0:.0f}s', flush=True)
    d.to_pickle(OUT / 'signals.pkl')
    meta = {'generated': time.strftime('%Y-%m-%d %H:%M'), 'training': raw, 'periods': {}}
    for p, (a, b) in PERIODS.items():
        x = d[d.date.between(a, b)]
        meta['periods'][p] = dict(runs=len(x), races=int(x.RACE_CODE.nunique()), rho_missing=int(x.rho.isna().sum()),
                                  rho_missing_share=float(x.rho.isna().mean()), rating_missing=int(x.rating_pre.isna().sum()))
    res = measure(d)
    print(f'測定 {time.time() - t0:.0f}s', flush=True)
    cov = coverage(d)
    names = race_names(list(cov[2].RACE_CODE))
    cov[2]['name'] = cov[2].RACE_CODE.map(names)
    (OUT / 'result.json').write_text(json.dumps(dict(meta=meta, result=res), ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    doc = write_doc(meta, res, cov)
    DOC.write_text(doc, encoding='utf-8')
    print(doc)


if __name__ == '__main__':
    main()
