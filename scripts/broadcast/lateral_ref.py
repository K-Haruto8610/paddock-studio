"""T4 縦位置＝横位置の検証 手順2（Issue #5、2026-12-11 の追加指示）：レース映像そのものからの横位置の参照と、模式図との突き合わせ。
手順は docs/laps-broadcast/lateral-step2-prereg.md（事前登録）。

  python -I scripts/broadcast/lateral_ref.py card <RACE_CODE> ...        出馬表（馬番・枠・帽子の色・馬名・騎手・服色）。DB に繋がる python で
  py -3.10 -I scripts/broadcast/lateral_ref.py sheet <RACE_CODE> ...     候補の時刻（レースの時計で 2 秒ごと）の縮小一覧
  py -3.10 -I scripts/broadcast/lateral_ref.py crop <RACE_CODE> <秒> [x0 y0 x1 y1]   原寸の切り出し（秒 = レースの時計）
  py -3.10 -I scripts/broadcast/lateral_ref.py score <RACE_CODE> ...     読み取り（data/laps-broadcast/lateral-ref/<CODE>.json）と模式図の比較

**盲検**：一覧と切り出しは、画面の下（y ≥ 830、1080p。模式図・先頭 3 頭の表示・標識の文字がある帯）を必ず黒く塗る。読み取る人は
模式図の追跡結果（outputs/broadcast/<CODE>/ の detections 等、data/laps-broadcast/<CODE>.json、docs/laps-broadcast/）を開かない。
出馬表には着順・角の順位を入れない。

出力：一覧・切り出し・出馬表は outputs/broadcast/lateral-ref/<CODE>/（git 外）。読み取りの記録は data/laps-broadcast/lateral-ref/<CODE>.json。
横位置はレース結果である。当該レースの特徴量・public/data・予想の生成経路に入れてはならない。
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.stdout.reconfigure(encoding='utf-8')
RACES = ROOT / 'data' / 'laps-broadcast' / 'races.json'
REF = ROOT / 'data' / 'laps-broadcast' / 'lateral-ref'
WORK = ROOT / 'outputs' / 'broadcast' / 'lateral-ref'
BAND_Y = 830            # これより下を黒く塗る（模式図の丸の中心は y 874〜1064、半径 21）
STEP_SEC = 2.0          # 候補の間隔（レースの時計）
START_SEC = 3.0
CAP = {1: '白', 2: '黒', 3: '赤', 4: '青', 5: '黄', 6: '緑', 7: '橙', 8: '桃'}
CLEAR_HW = 1.0          # はっきりした組：読み取りの横位置の差が 1 馬幅以上
TAU_MIN_N = 3


def race(code):
    for e in json.loads(RACES.read_text(encoding='utf-8'))['races']:
        if e['race_code'] == code:
            return e
    raise SystemExit(f'{code}: races.json に無い')


def meas(code):
    return json.loads((ROOT / 'data' / 'laps-broadcast' / f'{code}.json').read_text(encoding='utf-8'))


# ------------------------------------------------------------------------------------------------ card（DB）
def cmd_card(codes):
    sys.path.insert(0, str(ROOT / 'scripts'))
    from build_forecasts import settings
    import pymysql
    c = pymysql.connect(**settings.pymysql_kwargs, cursorclass=pymysql.cursors.DictCursor)
    for code in codes:
        e = race(code)
        with c.cursor() as q:
            q.execute('SELECT UMABAN, WAKUBAN, BAMEI, KISHUMEI_RYAKUSHO, FUKUSHOKU_HYOJI FROM umagoto_race_joho WHERE RACE_CODE=%s', (code,))
            db = {int(r['UMABAN']): r for r in q.fetchall()}
        rows = []
        for h in e['horses']:
            r = db[h['number']]
            assert int(r['WAKUBAN']) == h['waku'], (code, h['number'])
            rows.append({'number': h['number'], 'waku': h['waku'], 'cap': CAP[h['waku']], 'horse': h['horse'],
                         'jockey': r['KISHUMEI_RYAKUSHO'].strip(), 'silks': r['FUKUSHOKU_HYOJI'].strip()})
        turn = '左回り' if e['track_code'] in LEFT_TRACKS else ('右回り' if e['track_code'] in RIGHT_TRACKS else '直線')
        out = WORK / code
        out.mkdir(parents=True, exist_ok=True)
        (out / 'card.json').write_text(json.dumps({'race_code': code, 'race': e['race'], 'course': e['course'], 'turn': turn,
                                                   'field': e['field'], 'horses': rows}, ensure_ascii=False, indent=1), encoding='utf-8')
        L = [f"# {e['race']}　{e['course']}　{turn}　{e['field']} 頭\n",
             '帽子の色は枠の色（1 白・2 黒・3 赤・4 青・5 黄・6 緑・7 橙・8 桃）。服色は騎手の勝負服（胴・袖の色と模様）。\n',
             '| 馬番 | 枠 | 帽子 | 馬名 | 騎手 | 服色 |', '|---|---|---|---|---|---|']
        L += [f"| {r['number']} | {r['waku']} | {r['cap']} | {r['horse']} | {r['jockey']} | {r['silks']} |" for r in rows]
        (out / 'card.md').write_text('\n'.join(L) + '\n', encoding='utf-8')
        print(out / 'card.md')
    c.close()


LEFT_TRACKS = set(range(11, 17)) | {23, 25, 27}
RIGHT_TRACKS = set(range(17, 23)) | {24, 26, 28}


# ------------------------------------------------------------------------------------------------ frames（cv2）
def _video(code):
    import cv2
    sys.path.insert(0, str(HERE))
    import schematic as sc
    cap = cv2.VideoCapture(str(sc.video_path(code)))
    return cap, cap.get(cv2.CAP_PROP_FPS)


def _frame_at(cap, fps, t_video):
    import cv2
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t_video * fps)))
    ok, f = cap.read()
    if not ok:
        raise SystemExit(f'フレームが読めない: {t_video:.2f} 秒')
    f[BAND_Y:] = 0
    return f


def candidates(code):
    m = meas(code)
    t0, lag = m['t0']['t0_video_sec'], m['t0']['display_lag_median_sec']
    end = m['read_rate']['visible_sec'][1] - t0 - lag - 0.5      # その時刻の状態を模式図が表示している範囲
    out, s = [], START_SEC
    while s <= end:
        out.append(round(s, 1))
        s += STEP_SEC
    return out, t0


def cmd_sheet(codes):
    import cv2
    import numpy as np
    for code in codes:
        cap, fps = _video(code)
        secs, t0 = candidates(code)
        out = WORK / code
        out.mkdir(parents=True, exist_ok=True)
        tw, th = 640, int(round(640 * BAND_Y / 1920))
        for k in range(0, len(secs), 9):
            sheet = np.zeros((3 * th, 3 * tw, 3), np.uint8)
            for i, s in enumerate(secs[k:k + 9]):
                f = _frame_at(cap, fps, t0 + s)[:BAND_Y]
                tile = cv2.resize(f, (tw, th), interpolation=cv2.INTER_AREA)
                cv2.rectangle(tile, (0, 0), (150, 44), (0, 0, 0), -1)
                cv2.putText(tile, f'{s:.0f}s', (6, 34), cv2.FONT_HERSHEY_SIMPLEX, 1.1, (255, 255, 255), 2)
                r, c = divmod(i, 3)
                sheet[r * th:(r + 1) * th, c * tw:(c + 1) * tw] = tile
            p = out / f'sheet_{k // 9 + 1:02d}.jpg'
            cv2.imwrite(str(p), sheet, [cv2.IMWRITE_JPEG_QUALITY, 85])
            print(p, f'{secs[k]:.0f}〜{secs[min(k + 8, len(secs) - 1)]:.0f} 秒')
        cap.release()


def cmd_crop(args):
    import cv2
    code, s = args[0], float(args[1])
    box = [int(x) for x in args[2:6]] if len(args) >= 6 else [0, 0, 1920, BAND_Y]
    x0, y0, x1, y1 = box[0], box[1], box[2], min(box[3], BAND_Y)
    m = meas(code)
    cap, fps = _video(code)
    f = _frame_at(cap, fps, m['t0']['t0_video_sec'] + s)[y0:y1, x0:x1]
    if f.shape[1] < 900:                                  # 小さい切り出しは拡大して読みやすく
        k = 900 / f.shape[1]
        f = cv2.resize(f, (900, int(f.shape[0] * k)), interpolation=cv2.INTER_CUBIC)
    out = WORK / code
    out.mkdir(parents=True, exist_ok=True)
    p = out / f'crop_{s:06.1f}_{x0}_{y0}_{x1}_{y1}.jpg'
    cv2.imwrite(str(p), f, [cv2.IMWRITE_JPEG_QUALITY, 92])
    print(p)


# ------------------------------------------------------------------------------------------------ score
def schematic_at(d, t_video, fps, half=0.25):
    """その映像時刻の前後 half 秒の検出から、馬ごとの外らしさ（中央値）と張り付きの有無。"""
    lo, hi = int((t_video - half) * fps), int((t_video + half) * fps)
    g = d[(d.frame >= lo) & (d.frame <= hi)].groupby('number')
    return g.out_px.median(), g.pinned.max()


def cmd_score(codes):
    import numpy as np
    import pandas as pd
    from scipy.stats import kendalltau
    sys.path.insert(0, str(HERE))
    import lateral as lt
    rows, frames = [], []
    for code in codes:
        p = REF / f'{code}.json'
        if not p.exists():
            print(f'{code}: 読み取りが無い')
            continue
        ref = json.loads(p.read_text(encoding='utf-8'))
        m = meas(code)
        t0, lag = m['t0']['t0_video_sec'], m['t0']['display_lag_median_sec']
        d, segs, meta, turn, fps = lt.lateral_frame(code)
        for fr in ref['frames']:
            out, pin = schematic_at(d, t0 + fr['race_sec'] + lag, fps)
            hs = [h for h in fr['horses'] if h.get('lateral_hw') is not None]
            for h in hs:
                rows.append({'race_code': code, 'race_sec': fr['race_sec'], 'shot': fr['shot'], 'number': h['number'],
                             'id_basis': h['id_basis'], 'confidence': h.get('confidence'), 'lateral_hw': float(h['lateral_hw']),
                             'out_px': float(out.get(h['number'], np.nan)), 'pinned': bool(pin.get(h['number'], False)),
                             'reader': ref.get('reader')})
            frames.append({'race_code': code, 'race_sec': fr['race_sec'], 'shot': fr['shot'], 'n_identified': len(hs),
                           'n_unidentified': fr.get('unidentified_visible'), 'field': meta['field']})
    r = pd.DataFrame(rows)
    f = pd.DataFrame(frames)
    res = summarize(r, f, kendalltau)
    WORK.mkdir(parents=True, exist_ok=True)
    r.to_csv(WORK / 'score_rows.csv', index=False)
    (WORK / 'score.json').write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    print(json.dumps(res['pooled'], ensure_ascii=False, indent=1))
    return r, f, res


def pairs(g):
    import numpy as np
    out = []
    v = g[g.out_px.notna()].reset_index(drop=True)
    for i in range(len(v)):
        for j in range(i + 1, len(v)):
            dl = v.lateral_hw[j] - v.lateral_hw[i]
            if abs(dl) >= CLEAR_HW:
                do = v.out_px[j] - v.out_px[i]
                out.append(1.0 if np.sign(do) == np.sign(dl) else (0.5 if do == 0 else 0.0))
    return out


def summarize(r, f, kendalltau, n_perm=2000, seed=0):
    import numpy as np
    rng = np.random.default_rng(seed)
    per_frame, agree_by_race = [], {}
    for (code, s), g in r.groupby(['race_code', 'race_sec']):
        v = g[g.out_px.notna()]
        tau = float(kendalltau(v.lateral_hw, v.out_px)[0]) if len(v) >= TAU_MIN_N and v.lateral_hw.nunique() > 1 else np.nan
        pr = pairs(g)
        per_frame.append({'race_code': code, 'race_sec': s, 'shot': g.shot.iloc[0], 'n': len(v), 'tau': tau, 'clear_pairs': len(pr),
                          'agree': float(np.mean(pr)) if pr else np.nan})
        agree_by_race.setdefault(code, []).extend(pr)
    pf = __import__('pandas').DataFrame(per_frame)
    allp = [x for v in agree_by_race.values() for x in v]
    codes = [c for c, v in agree_by_race.items() if v]
    boots = []
    for _ in range(2000):
        pick = rng.choice(codes, len(codes))
        xs = [x for c in pick for x in agree_by_race[c]]
        boots.append(np.mean(xs))
    # 置換の帰無：フレームの中で模式図の値を馬の間で入れ替える
    null = []
    groups = [g for _, g in r[r.out_px.notna()].groupby(['race_code', 'race_sec'])]
    for _ in range(n_perm):
        xs = []
        for g in groups:
            gg = g.copy()
            gg['out_px'] = rng.permutation(gg.out_px.to_numpy())
            xs += pairs(gg)
        null.append(np.mean(xs) if xs else np.nan)
    ok = r.out_px.notna()
    slope = float(np.polyfit(r.lateral_hw[ok], r.out_px[ok], 1)[0]) if ok.sum() > 3 else np.nan
    pooled = {'races': int(r.race_code.nunique()), 'frames': int(len(pf)), 'horses_read': int(len(r)),
              'horses_with_schematic': int(ok.sum()), 'clear_pairs': len(allp),
              'agree_pooled': float(np.mean(allp)) if allp else np.nan,
              'agree_ci95': [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))] if allp else None,
              'null_agree_median': float(np.nanmedian(null)), 'null_agree_p95': float(np.nanpercentile(null, 95)),
              'tau_median': float(pf.tau.median()), 'tau_q1': float(pf.tau.quantile(.25)), 'tau_q3': float(pf.tau.quantile(.75)),
              'slope_px_per_hw': slope,
              'identified_share_median': float((f.n_identified / f.field).median()) if len(f) else np.nan}
    by_race = {c: {'clear_pairs': len(v), 'agree': float(np.mean(v)) if v else np.nan,
                   'tau_median': float(pf[pf.race_code == c].tau.median()),
                   'frames': int((pf.race_code == c).sum()),
                   'ever_identified': int(r[r.race_code == c].number.nunique()),
                   'field': int(f[f.race_code == c].field.iloc[0])} for c, v in agree_by_race.items()}
    by_shot = {s: {'frames': int(len(g)), 'tau_median': float(g.tau.median()),
                   'agree': float(np.average(g.agree.dropna(), weights=g.clear_pairs[g.agree.notna()])) if g.clear_pairs.sum() else np.nan,
                   'clear_pairs': int(g.clear_pairs.sum())} for s, g in pf.groupby('shot')}
    return {'pooled': pooled, 'by_race': by_race, 'by_shot': by_shot, 'per_frame': per_frame}


if __name__ == '__main__':
    cmd, rest = sys.argv[1], sys.argv[2:]
    {'card': cmd_card, 'sheet': cmd_sheet, 'crop': cmd_crop, 'score': cmd_score}[cmd](rest)
