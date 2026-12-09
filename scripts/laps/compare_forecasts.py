"""T1 作業 5：取り込んだ公式各馬ラップと、公開済み予想の区間通過・上がりの比較（検証だけ。予想・モデルには何も戻さない）。

  python -I scripts/laps/compare_forecasts.py [--ref origin/main]

  ジャパンC（2026112905050812）  v2.0 の公開予想：各角の先頭からの馬身差（1 馬身 = 0.2 秒、pace_model.LENGTHS_PER_SECOND）、
                                 上がり3F、ゴールの馬身差、ペース（前半3F − コースの標準）。
  チャンピオンズC（2026120607040211）  v4（+P2）の公開予想：各馬の 200m 通過（表示の 1 本の走り＝medoid の累積時刻 split200）、
                                 上がり3F（サンプルの中央値）、ペース。先頭馬パイロマンサー（4 番）の区間を基準に、
                                 予想と実際の差を「先頭の時計の差」と「先頭からの差の差」に分ける。

公開予想は git の --ref（既定 origin/main：CC は ad59fe3 の v4+P2、JC は 003ee51/a1c31fc の v2.0）の public/data/pace_forecasts.json から読む。
出力：docs/laps-official/forecast-check-2026-12-09.md と同じ場所の CSV。
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import official as of  # noqa: E402

sys.stdout.reconfigure(encoding='utf-8')
DOCS = ROOT / 'docs' / 'laps-official'
JC, CC = '2026112905050812', '2026120607040211'
SEC_PER_LENGTH = 0.2          # pace_model.LENGTHS_PER_SECOND = 5（v2.0 の公開の換算）
JC_CORNERS = {1: 450.0, 2: 734.0, 3: 1472.0, 4: 1800.0}   # v4 のコースの型（東京芝2400、206 レース・share 1.0）。v2.0 は位置を持たない
NORM_END = '20250601'


def published(ref):
    s = subprocess.run(['git', 'show', f'{ref}:public/data/pace_forecasts.json'], cwd=ROOT, capture_output=True, check=True).stdout
    return json.loads(s.decode('utf-8'))


def laps(code):
    d = json.loads((of.OUT / f'{code}.json').read_text(encoding='utf-8'))
    D = d['distance']
    marks = D - 200.0 * np.arange(len(d['official_leader_splits_200m']))[::-1]
    cum = {h['number']: np.cumsum(h['segments_200m_sec']) for h in d['horses']}
    return d, marks, cum


def at(marks, cum, x):
    return float(np.interp(x, np.r_[0.0, marks], np.r_[0.0, cum]))


def course_norm(code):
    """pace_model.course_norm の近似：同じ場・トラック・距離の、2025-06-01 より前のレースの前半3F（ZENHAN_3F）の中央値。"""
    r, _ = of.race_info(code)
    with of.db() as c, c.cursor() as q:
        q.execute("""SELECT ZENHAN_3F FROM race_shosai WHERE KEIBAJO_CODE=%s AND TRACK_CODE=%s AND KYORI=%s
                     AND CONCAT(KAISAI_NEN,KAISAI_GAPPI) < %s AND KAISAI_NEN >= '2020'""",
                  (r['KEIBAJO_CODE'], r['TRACK_CODE'], r['KYORI'], NORM_END))
        v = [int(x['ZENHAN_3F']) / 10 for x in q.fetchall() if str(x['ZENHAN_3F']).strip().isdigit() and 300 <= int(x['ZENHAN_3F']) <= 450]
    return float(np.median(v)), len(v)


def f(x, n=2, sign=True):
    return 'NA' if x is None or (isinstance(x, float) and np.isnan(x)) else (f'{x:+.{n}f}' if sign else f'{x:.{n}f}')


# ------------------------------------------------------------------------------------------------ ジャパンC（v2.0）
def japan_cup(pub):
    d, marks, cum = laps(JC)
    fr = pub['races'][JC]
    names = {h['number']: h['horse'] for h in d['horses']}
    act = {h['number']: h for h in d['horses']}
    lead_at = {c: min(at(marks, cum[n], x) for n in cum) for c, x in JC_CORNERS.items()}
    rows = []
    win = min(of.to_sec(h['total_time']) for h in d['horses'])
    for n, h in sorted(fr['horses'].items(), key=lambda kv: int(kv[0])):
        n = int(n)
        if n not in act:
            continue
        a = act[n]
        row = dict(number=n, horse=names[n], finish=a['finish'], pred_finish_rank=h['finish']['rank'])
        for p in h['positions']:
            c = p['corner']
            row[f'c{c}_pred_s'] = round(p['gap'] * SEC_PER_LENGTH, 2)
            row[f'c{c}_act_s'] = round(at(marks, cum[n], JC_CORNERS[c]) - lead_at[c], 2)
            row[f'c{c}_pred_rank'] = p['rank']
        row['last3_pred'] = h['last3']
        row['last3_act'] = a['last_3f_sec']
        row['last3_err'] = round(h['last3'] - a['last_3f_sec'], 2)
        row['finish_gap_pred_s'] = round(h['finish']['gap'] * SEC_PER_LENGTH, 2)
        row['finish_gap_act_s'] = round(of.to_sec(a['total_time']) - win, 2)
        rows.append(row)
    t = pd.DataFrame(rows).sort_values('finish')
    norm, nn = course_norm(JC)
    lead3 = round(sum(d['official_leader_splits_200m'][:3]), 1)
    summary = dict(pace_pred=fr['pace'], early3_act=lead3, norm=norm, norm_n=nn, early_act=round(lead3 - norm, 2),
                   lead_at=lead_at)
    for c in JC_CORNERS:
        e = t[f'c{c}_pred_s'] - t[f'c{c}_act_s']
        summary[f'c{c}'] = dict(mean=float(e.mean()), mae=float(e.abs().mean()),
                                r=float(np.corrcoef(t[f'c{c}_pred_s'], t[f'c{c}_act_s'])[0, 1]),
                                act_spread=float(t[f'c{c}_act_s'].max()), pred_spread=float(t[f'c{c}_pred_s'].max()))
    summary['last3'] = dict(mean=float(t.last3_err.mean()), mae=float(t.last3_err.abs().mean()),
                            r=float(np.corrcoef(t.last3_pred, t.last3_act)[0, 1]),
                            pred_sd=float(t.last3_pred.std()), act_sd=float(t.last3_act.std()))
    return t, summary


# ------------------------------------------------------------------------------------------------ チャンピオンズC（v4 + P2）
def champions_cup(pub, pilot=4):
    d, marks, cum = laps(CC)
    fr = pub['races'][CC]
    names = {h['number']: h['horse'] for h in d['horses']}
    act = {h['number']: h for h in d['horses']}
    pred = {int(n): np.array(h['v4']['split200']) for n, h in fr['horses'].items()}
    assert list(fr['v4']['marks']) == list(marks), (fr['v4']['marks'], marks)
    nums = sorted(set(pred) & set(cum))
    P = np.array([pred[n] for n in nums])
    A = np.array([cum[n] for n in nums])
    plead, alead = P.min(0), A.min(0)              # 先頭の時計（各標識での最小の累積時刻）
    i_pilot = nums.index(pilot)
    seg = lambda c: np.diff(np.r_[0.0, c])
    # 先頭の区間（予想の先頭・予想のパイロマンサー・実際のパイロマンサー = 実際の先頭・公式ハロン）
    lead = pd.DataFrame({
        'mark_m': marks.astype(int),
        'official_halon': d['official_leader_splits_200m'],
        'act_pilot_seg': seg(A[i_pilot]).round(2),
        'pred_leader_seg': seg(plead).round(2),
        'pred_pilot_seg': seg(P[i_pilot]).round(2),
        'act_pilot_cum': A[i_pilot].round(2),
        'pred_leader_cum': plead.round(2),
        'pred_pilot_cum': P[i_pilot].round(2),
    })
    lead['pred_leader_minus_act_seg'] = (lead.pred_leader_seg - lead.act_pilot_seg).round(2)
    lead['pred_leader_minus_act_cum'] = (lead.pred_leader_cum - lead.act_pilot_cum).round(2)
    # 各馬：予想の累積 − 実際の累積 = （予想の先頭 − 実際のパイロマンサー） + （予想の先頭からの差 − 実際のパイロマンサーからの差）
    rows = []
    for k, n in enumerate(nums):
        a = act[n]
        h = fr['horses'][str(n)]
        row = dict(number=n, horse=names[n], finish=a['finish'], pred_finish_rank=h['finish']['rank'])
        for j, m in enumerate(marks):
            row[f'err_{int(m)}'] = round(P[k, j] - A[k, j], 2)
            row[f'rel_err_{int(m)}'] = round((P[k, j] - plead[j]) - (A[k, j] - A[i_pilot, j]), 2)
        l3_medoid = P[k, -1] - P[k, -4]
        row.update(last3_pub=h['last3'], last3_medoid=round(l3_medoid, 2), last3_act=a['last_3f_sec'],
                   last3_err_pub=round(h['last3'] - a['last_3f_sec'], 2), last3_err_medoid=round(l3_medoid - a['last_3f_sec'], 2))
        ps, as_ = seg(P[k]), seg(A[k])
        for j in (-3, -2, -1):
            row[f'seg_err_{int(marks[j])}'] = round(ps[j] - as_[j], 2)
        rows.append(row)
    t = pd.DataFrame(rows).sort_values('finish')
    norm, nn = course_norm(CC)
    lead3 = round(sum(d['official_leader_splits_200m'][:3]), 1)
    summary = dict(pace_pred=fr['pace'], runP=fr['v4']['runP'], early3_act=lead3, norm=norm, norm_n=nn,
                   early_act=round(lead3 - norm, 2), pred_lead_1000=float(plead[4]), act_lead_1000=float(alead[4]),
                   pred_lead_num=[int(nums[i]) for i in P.argmin(0)], act_lead_num=[int(nums[i]) for i in A.argmin(0)])
    summary['last3_pub_mean'] = float(t.last3_err_pub.mean())
    summary['last3_medoid_mean'] = float(t.last3_err_medoid.mean())
    # 上がりの偏り（全頭平均）を区間に割る：最後の 3 区間の（予想 − 実際）の平均
    summary['last3_by_seg'] = {int(marks[j]): float(t[f'seg_err_{int(marks[j])}'].mean()) for j in (-3, -2, -1)}
    # 1200m 地点の累積差を、先頭の時計の差と先頭からの差の差に分ける（全頭平均）
    j1200 = list(marks).index(1200.0)
    summary['split_at'] = {int(m): dict(total=float(t[f'err_{int(m)}'].mean()),
                                        leader=float(plead[j] - A[i_pilot, j]),
                                        relative=float(t[f'rel_err_{int(m)}'].mean())) for j, m in enumerate(marks)}
    # 最後の 600m の内訳：先頭の 600m の差（予想の先頭 − 実際のパイロマンサー）と、各馬の先頭からの差の変化の差
    summary['last600'] = dict(
        leader=float((plead[-1] - plead[j1200]) - (A[i_pilot, -1] - A[i_pilot, j1200])),
        relative=float(np.mean([((P[k, -1] - plead[-1]) - (P[k, j1200] - plead[j1200]))
                                - ((A[k, -1] - A[i_pilot, -1]) - (A[k, j1200] - A[i_pilot, j1200])) for k in range(len(nums))])))
    return t, lead, summary


def report(jc, cc, ref):
    jt, js = jc
    ct, cl, cs = cc
    L = []
    w = L.append
    w('# 公式各馬ラップと公開予想の比較（T1 作業5、2026-12-09）')
    w('')
    w(f'生成：`python -I scripts/laps/compare_forecasts.py --ref {ref}`。公開予想は `{ref}:public/data/pace_forecasts.json`、'
      'ラップは `data/laps-official/`（公式 PDF からの取り込み、照合済み）。検証だけで、予想・モデル・public/data には何も戻していない。')
    w('')
    w('## チャンピオンズC（2026-12-06、中京ダ1800・重）× v4（+P2）')
    w('')
    w('予想の区間通過は、公開の表示に使った 1 本の走り（medoid、1,000 本中の run '
      f'{ct.attrs.get("run", "")}）の各馬の 200m 累積時刻 `v4.split200`。上がり3F の公開値はサンプルの中央値で、medoid の区間とは別物なので両方を示す。')
    w('')
    w('### ペース：H と読んで 1000m 61.0 の中だるみ')
    w('')
    w(f'- 公開のペース：{cs["pace_pred"]["label"]}（前半3F − 標準 {cs["pace_pred"]["early"]:+.2f} 秒、v4 の P 事前 {cs["pace_pred"]["v4"]["prior"]:+.2f}、表示した走りの P {cs["runP"]:+.2f}）')
    w(f'- 実際：先頭の前半3F {cs["early3_act"]:.1f} 秒（標準 {cs["norm"]:.1f} 秒 = 同コースの 2025-06-01 より前 {cs["norm_n"]} レースの中央値、近似）→ {cs["early_act"]:+.2f} 秒。'
      f'1000m 通過は予想の先頭 {cs["pred_lead_1000"]:.2f} 秒に対し実際 {cs["act_lead_1000"]:.1f} 秒')
    w(f'- 予想の先頭（各標識で累積最小の馬番）：{cs["pred_lead_num"]}、実際：{cs["act_lead_num"]}')
    w('')
    w('先頭の区間（秒）。実際の先頭はパイロマンサー（4 番）がゴールまで。公式ハロンはパイロマンサーの区間と一致する。')
    w('')
    w('| 標識 | 公式ハロン | 実際 4番 | 予想の先頭 | 予想 4番 | 予想の先頭 − 実際（区間） | 同（累積） |')
    w('|---|---|---|---|---|---|---|')
    for _, r in cl.iterrows():
        w(f'| {int(r.mark_m)} | {r.official_halon:.1f} | {r.act_pilot_seg:.1f} | {r.pred_leader_seg:.2f} | {r.pred_pilot_seg:.2f} | '
          f'{r.pred_leader_minus_act_seg:+.2f} | {r.pred_leader_minus_act_cum:+.2f} |')
    w('')
    w('### 累積の差の分解（全頭平均、予想 − 実際）')
    w('')
    w('各標識で「予想の累積 − 実際の累積」を、先頭の時計の差（予想の先頭 − 実際のパイロマンサー）と、先頭からの差の差'
      '（予想の先頭からの差 − 実際のパイロマンサーからの差）に分けた。')
    w('')
    w('| 標識 | 全頭平均の差 | 先頭の時計 | 先頭からの差 |')
    w('|---|---|---|---|')
    for m, v in cs['split_at'].items():
        w(f'| {m} | {v["total"]:+.2f} | {v["leader"]:+.2f} | {v["relative"]:+.2f} |')
    w('')
    w('### 上がりの偏り')
    w('')
    w(f'- 公開の上がり3F（中央値）− 実際：全頭平均 {cs["last3_pub_mean"]:+.2f} 秒。medoid の区間から計算した上がり − 実際：{cs["last3_medoid_mean"]:+.2f} 秒')
    w('- 最後の 3 区間の（予想 − 実際）全頭平均（medoid）：' +
      '、'.join(f'{m - 200}–{m}m {v:+.2f}' for m, v in cs['last3_by_seg'].items()))
    w(f'- 最後の 600m の差（medoid、全頭平均 {cs["last600"]["leader"] + cs["last600"]["relative"]:+.2f}）= 先頭の 600m の差 {cs["last600"]["leader"]:+.2f}'
      f' + 先頭からの差の開き方の差 {cs["last600"]["relative"]:+.2f}')
    w('')
    w('### 各馬（秒、予想 − 実際）')
    w('')
    ms = [c for c in ct.columns if c.startswith('err_')]
    w('| 着 | 馬番 | 馬名 | 予想着 | ' + ' | '.join(c[4:] for c in ms) + ' | 上がり 公開 | 上がり medoid | 上がり 実際 |')
    w('|' + '---|' * (4 + len(ms) + 3))
    for _, r in ct.iterrows():
        w(f'| {r.finish} | {r.number} | {r.horse} | {r.pred_finish_rank} | ' + ' | '.join(f'{r[c]:+.2f}' for c in ms) +
          f' | {r.last3_pub:.1f} | {r.last3_medoid:.2f} | {r.last3_act:.1f} |')
    w('')
    w('## ジャパンC（2026-11-29、東京芝2400・良）× v2.0')
    w('')
    w('v2.0 は 200m ごとの通過を持たないので、各角の「先頭からの馬身差」（1 馬身 = 0.2 秒で秒に換算）と上がり3F・ゴール差を比べる。'
      '角の位置は v4 のコースの型（東京芝2400：1角 450m、2角 734m、3角 1472m、4角 1800m）で、実際の先頭からの差はその位置の'
      '各馬の累積時刻（200m 標識の間は線形補間）− 全頭の最小。')
    w('')
    w(f'- ペース：公開 {js["pace_pred"]["label"]}（{js["pace_pred"]["early"]:+.2f} 秒）、実際 先頭の前半3F {js["early3_act"]:.1f} 秒'
      f'（標準 {js["norm"]:.1f} 秒、{js["norm_n"]} レースの中央値の近似）→ {js["early_act"]:+.2f} 秒')
    w('')
    w('| 角 | 予想 − 実際（平均） | MAE | 相関 r | 実際の最後方差 | 予想の最後方差 |')
    w('|---|---|---|---|---|---|')
    for c in (1, 2, 3, 4):
        s = js[f'c{c}']
        w(f'| {c} | {s["mean"]:+.2f} | {s["mae"]:.2f} | {s["r"]:+.2f} | {s["act_spread"]:.2f} | {s["pred_spread"]:.2f} |')
    w('')
    s = js['last3']
    w(f'上がり3F：予想 − 実際 平均 {s["mean"]:+.2f} 秒、MAE {s["mae"]:.2f}、相関 r {s["r"]:+.2f}（予想の SD {s["pred_sd"]:.2f}、実際 {s["act_sd"]:.2f}）')
    w('')
    w('| 着 | 馬番 | 馬名 | 予想着 | 1角 予/実 | 2角 予/実 | 3角 予/実 | 4角 予/実 | 上がり 予/実 | ゴール差 予/実 |')
    w('|---|---|---|---|---|---|---|---|---|---|')
    for _, r in jt.iterrows():
        cells = ' | '.join(f'{r[f"c{c}_pred_s"]:.2f}/{r[f"c{c}_act_s"]:.2f}' for c in (1, 2, 3, 4))
        w(f'| {r.finish} | {r.number} | {r.horse} | {r.pred_finish_rank} | {cells} | {r.last3_pred:.1f}/{r.last3_act:.1f} | '
          f'{r.finish_gap_pred_s:.2f}/{r.finish_gap_act_s:.2f} |')
    w('')
    return '\n'.join(L) + '\n'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--ref', default='origin/main')
    a = ap.parse_args()
    pub = published(a.ref)
    jc = japan_cup(pub)
    cc = champions_cup(pub)
    cc[0].attrs['run'] = pub['races'][CC]['v4']['runShown']
    DOCS.mkdir(parents=True, exist_ok=True)
    jc[0].to_csv(DOCS / 'forecast-check-japan-cup-v20.csv', index=False, encoding='utf-8')
    cc[0].to_csv(DOCS / 'forecast-check-champions-cup-v4.csv', index=False, encoding='utf-8')
    cc[1].to_csv(DOCS / 'forecast-check-champions-cup-v4-leader.csv', index=False, encoding='utf-8')
    md = report(jc, cc, a.ref)
    (DOCS / 'forecast-check-2026-12-09.md').write_text(md, encoding='utf-8')
    print(md)


if __name__ == '__main__':
    main()
