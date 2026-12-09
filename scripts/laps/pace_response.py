"""T3（Issue #4 設計変更版）：各馬ラップのレース間の表と、レース内の出だし・最終 200m の記述。判定はしない（保留）。

  python -I scripts/laps/pace_response.py     -> docs/laps-official/pace-response-table.md, pace-response-races.csv, pace-response-horses.csv

data/laps-official/index.json の全レースを読む。取り込みが増えたら再実行するだけで表が伸びる。

定義（2026-12-09 に固定。レースが増えても変えない。変えるなら別に起案する）
  緩みの指標      先頭（公式ハロン）の 600〜1200m の時間（累積の差。200m の倍数でない距離は標識の間を線形補間）
  終盤 600m       各馬の最後の 3 区間の和（＝区間からの上がり3F）。全頭の平均・SD・中央値
  崩れた馬（終盤）  終盤 600m が全頭の中央値より 1.5 秒以上遅い馬
  出だし          各馬の 0〜400m（最初の 2 区間の和。端数区間のある距離は 400m 地点の累積を補間）
  最終 200m の崩れ  最後の区間が全頭の中央値より 1.0 秒以上遅い馬
  条件のまとまり   （芝/ダート、距離、馬場）。条件の違うレース同士は比べない：表では条件ごとに並べ、同じ条件のレース数を出す
ラップはレース結果。ここでの記述をモデルや予想に入れない。脚質のラベルは使わない。
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.stdout.reconfigure(encoding='utf-8')
DATA = ROOT / 'data' / 'laps-official'
DOCS = ROOT / 'docs' / 'laps-official'
COLLAPSE_600 = 1.5
COLLAPSE_200 = 1.0


def to_sec(s):
    if ':' in str(s):
        m, x = str(s).split(':')
        return int(m) * 60 + float(x)
    return float(s)


def cum_at(D, segs, x):
    n = len(segs)
    marks = D - 200.0 * np.arange(n)[::-1]
    return float(np.interp(x, np.r_[0.0, marks], np.r_[0.0, np.cumsum(segs)]))


def load():
    idx = json.loads((DATA / 'index.json').read_text(encoding='utf-8'))
    return [json.loads((DATA / r['file']).read_text(encoding='utf-8')) for r in idx['races']]


def tables(races):
    R, H = [], []
    for d in races:
        D = d['distance']
        lead = d['official_leader_splits_200m']
        last600 = np.array([sum(h['segments_200m_sec'][-3:]) for h in d['horses']])
        last200 = np.array([h['segments_200m_sec'][-1] for h in d['horses']])
        open400 = np.array([cum_at(D, h['segments_200m_sec'], 400.0) for h in d['horses']])
        med600, med200 = float(np.median(last600)), float(np.median(last200))
        fastest_open = int(np.argmin(open400))
        cond = f"{d['surface']}{D}m・{d['going']}"
        R.append(dict(
            race_code=d['race_code'], date=d['date'], race=d['race'], condition=cond, surface=d['surface'], distance=D,
            going=d['going'], field=len(d['horses']),
            lead_600_1200=round(cum_at(D, lead, 1200.0) - cum_at(D, lead, 600.0), 2),
            lead_first_600=round(cum_at(D, lead, 600.0), 2),
            lead_last_600=round(sum(lead[-3:]), 2),
            last600_mean=round(float(last600.mean()), 2), last600_sd=round(float(last600.std(ddof=1)), 2),
            last600_median=round(med600, 2),
            collapsed_600=int((last600 >= med600 + COLLAPSE_600).sum()),
            collapsed_200=int((last200 >= med200 + COLLAPSE_200).sum()),
            fastest_open_number=d['horses'][fastest_open]['number'], fastest_open_horse=d['horses'][fastest_open]['horse'],
            fastest_open_400=round(float(open400[fastest_open]), 2),
            fastest_open_last600=round(float(last600[fastest_open]), 2),
            fastest_open_last600_rank=int((last600 < last600[fastest_open]).sum() + 1),
            fastest_open_finish=d['horses'][fastest_open]['finish'],
        ))
        for i, h in enumerate(d['horses']):
            H.append(dict(race_code=d['race_code'], date=d['date'], condition=cond, finish=h['finish'], number=h['number'],
                          horse=h['horse'], open400=round(float(open400[i]), 2),
                          open400_rank=int((open400 < open400[i]).sum() + 1),
                          last600=round(float(last600[i]), 2), last600_minus_median=round(float(last600[i] - med600), 2),
                          last200=round(float(last200[i]), 2), last200_minus_median=round(float(last200[i] - med200), 2),
                          collapsed_600=bool(last600[i] >= med600 + COLLAPSE_600),
                          collapsed_200=bool(last200[i] >= med200 + COLLAPSE_200)))
    r = pd.DataFrame(R).sort_values(['surface', 'distance', 'going', 'date'])
    r['same_condition_races'] = r.groupby('condition').race_code.transform('count')
    return r, pd.DataFrame(H)


def report(r, h):
    L = []
    w = L.append
    w('# 区間ペース応答：レース間の表（T3 / Issue #4、蓄積中・判定保留）')
    w('')
    w('`python -I scripts/laps/pace_response.py` で `data/laps-official/` の全レースから作り直す。定義はスクリプト冒頭（2026-12-09 固定）。')
    w('**判定（信号あり/なし）は、同じ条件のレースが複数たまるまでしない。** 下の表は記述だけで、条件の違うレース同士を比べない。')
    w('')
    w(f'取り込み済み {len(r)} レース。同じ条件（芝/ダ・距離・馬場）で 2 レース以上あるまとまり：'
      f'{int((r.groupby("condition").size() >= 2).sum())}。')
    w('')
    w('## レース間の表（条件ごと）')
    w('')
    w('| 条件 | 同条件数 | 日付 | レース | 頭数 | 先頭 600–1200m | 先頭 前半600m | 先頭 最後600m | 終盤600m 平均 | SD | 中央値 | 崩れ（600m、中央値+1.5秒） | 崩れ（最終200m、中央値+1.0秒） |')
    w('|---|---|---|---|---|---|---|---|---|---|---|---|---|')
    for _, x in r.iterrows():
        w(f'| {x.condition} | {x.same_condition_races} | {x.date} | {x.race} | {x.field} | {x.lead_600_1200:.1f} | {x.lead_first_600:.1f} | '
          f'{x.lead_last_600:.1f} | {x.last600_mean:.2f} | {x.last600_sd:.2f} | {x.last600_median:.1f} | {x.collapsed_600} | {x.collapsed_200} |')
    w('')
    w('## レース内：出だし最速の馬の終盤')
    w('')
    w('| 日付 | レース | 出だし最速（0–400m） | 秒 | 終盤600m | 終盤600m の順位 | 着順 |')
    w('|---|---|---|---|---|---|---|')
    for _, x in r.iterrows():
        w(f'| {x.date} | {x.race} | {x.fastest_open_number} {x.fastest_open_horse} | {x.fastest_open_400:.1f} | '
          f'{x.fastest_open_last600:.1f} | {x.fastest_open_last600_rank}/{x.field} | {x.fastest_open_finish} |')
    w('')
    w('## レース内：終盤・最終 200m で崩れた馬')
    w('')
    w('| 日付 | 着 | 馬番 | 馬名 | 出だし400m（順位） | 終盤600m（中央値差） | 最終200m（中央値差） | 600m崩れ | 200m崩れ |')
    w('|---|---|---|---|---|---|---|---|---|')
    for _, x in h[h.collapsed_600 | h.collapsed_200].sort_values(['date', 'finish']).iterrows():
        w(f'| {x.date} | {x.finish} | {x.number} | {x.horse} | {x.open400:.1f}（{x.open400_rank}） | {x.last600:.1f}（{x.last600_minus_median:+.1f}） | '
          f'{x.last200:.1f}（{x.last200_minus_median:+.1f}） | {"○" if x.collapsed_600 else ""} | {"○" if x.collapsed_200 else ""} |')
    w('')
    w('## 注記')
    w('')
    w('- 中盤（600〜1200m）の各馬の区間はレース内では見ない（隊列が一塊で動き、馬間のバラツキが終盤より 1 桁小さい：'
      'references/laps-official/pace-response-first-cut.md）。')
    w('- 先頭の区間は公式ハロン（JRA の公式記録）。各馬の区間と最高速度はトラッキングに基づく参考値。')
    w('- 脚質のラベルはラップに無いので、脚質別の切り分けはしない。')
    w('- SD は標本 SD（n−1）。Muse の先行測定（JC 1.48 / CC 0.88）は母 SD で、同じデータでこの表は 1.52 / 0.91。')
    return '\n'.join(L) + '\n'


def main():
    r, h = tables(load())
    DOCS.mkdir(parents=True, exist_ok=True)
    r.to_csv(DOCS / 'pace-response-races.csv', index=False, encoding='utf-8')
    h.to_csv(DOCS / 'pace-response-horses.csv', index=False, encoding='utf-8')
    md = report(r, h)
    (DOCS / 'pace-response-table.md').write_text(md, encoding='utf-8')
    print(md)


if __name__ == '__main__':
    main()
