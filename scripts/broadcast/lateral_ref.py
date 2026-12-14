"""T4 縦位置＝横位置の検証 手順2（Issue #5、2026-12-11 の追加指示）：レース映像そのものからの横位置の参照と、模式図との突き合わせ。
手順は docs/laps-broadcast/lateral-step2-prereg.md（事前登録）。

  python -I scripts/broadcast/lateral_ref.py card <RACE_CODE> ...        出馬表（馬番・枠・帽子の色・馬名・騎手・服色）。DB に繋がる python で
  python -I scripts/broadcast/lateral_ref.py sheet <RACE_CODE> ...     候補の時刻（レースの時計で 2 秒ごと）の縮小一覧
  python -I scripts/broadcast/lateral_ref.py crop <RACE_CODE> <秒> [x0 y0 x1 y1]   原寸の切り出し（秒 = レースの時計）
  python -I scripts/broadcast/lateral_ref.py validate <RACE_CODE> ...  記録が手順書の規則に合うか（読み手が提出の前に通す）
  python -I scripts/broadcast/lateral_ref.py score <RACE_CODE> ...     読み取りの内外の組（手順書 v2・v3、data/laps-broadcast/lateral-ref/<CODE>.json）と模式図の比較
  python -I scripts/broadcast/lateral_ref.py readers <RACE_CODE> ...   二重読み（<CODE>.json と <CODE>.reader-B.json）の読み手どうしの一致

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
sys.path.insert(0, str(HERE))
import lateral_rules as rules  # noqa: E402
from lateral_rules import LEFT_TRACKS, RIGHT_TRACKS  # noqa: E402

ROOT = HERE.parent.parent
sys.stdout.reconfigure(encoding='utf-8')
RACES = ROOT / 'data' / 'laps-broadcast' / 'races.json'
REF = ROOT / 'data' / 'laps-broadcast' / 'lateral-ref'
WORK = ROOT / 'outputs' / 'broadcast' / 'lateral-ref'
BAND_Y = 830            # これより下を黒く塗る（模式図の丸の中心は y 874〜1064、半径 21）
STEP_SEC = 2.0          # 候補の間隔（レースの時計）
START_SEC = 3.0
CAP = {1: '白', 2: '黒', 3: '赤', 4: '青', 5: '黄', 6: '緑', 7: '橙', 8: '桃'}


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


# ------------------------------------------------------------------------------------------------ 規則の確認
def valid(path):
    """規則に合う記録だけを返す。反していれば止める（数えてから直さない）。"""
    code = path.name.split('.')[0]
    card = WORK / code / 'card.json'
    bad = rules.check(path, {code: race(code)}, json.loads(card.read_text(encoding='utf-8')) if card.exists() else None)
    if bad:
        raise SystemExit(f'{path.name} が手順書の規則に合わない：\n  ' + '\n  '.join(bad))
    return json.loads(path.read_text(encoding='utf-8'))


def cmd_validate(codes):
    for code in codes:
        for p in sorted(REF.glob(f'{code}*.json')):
            if p.name not in rules.PILOTS:
                valid(p)
                print(p.name, 'OK')


# ------------------------------------------------------------------------------------------------ score
def schematic_at(d, t_video, fps, half=0.25):
    """その映像時刻の前後 half 秒の検出から、馬ごとの外らしさ（中央値）と張り付きの有無。"""
    lo, hi = int((t_video - half) * fps), int((t_video + half) * fps)
    g = d[(d.frame >= lo) & (d.frame <= hi)].groupby('number')
    return g.out_px.median(), g.pinned.max()


def cmd_score(codes):
    """手順書 v2：読み取りの組（内・外）ごとに、模式図の外らしさの差（外 − 内）の符号が正なら一致（0 は 0.5）。"""
    import numpy as np
    import pandas as pd
    sys.path.insert(0, str(HERE))
    import lateral as lt
    rows, frames = [], []
    for code in codes:
        p = REF / f'{code}.json'
        if not p.exists():
            print(f'{code}: 読み取りが無い')
            continue
        ref = valid(p)
        side = rules.turn_of(race(code)['track_code'])
        m = meas(code)
        t0, lag = m['t0']['t0_video_sec'], m['t0']['display_lag_median_sec']
        d, segs, meta, turn, fps = lt.lateral_frame(code)
        for fr in ref['frames']:
            out, pin = schematic_at(d, t0 + fr['race_sec'] + lag, fps)
            for q in fr['pairs']:
                inner, outer, confidence = rules.resolve(fr, q, side, ref['protocol'])
                oi, oo = out.get(inner, np.nan), out.get(outer, np.nan)
                diff = oo - oi
                rows.append({'race_code': code, 'race_sec': fr['race_sec'], 'shot': fr['shot'], 'camera': fr.get('camera'),
                             'inner': inner, 'outer': outer, 'basis': q['basis'], 'confidence': confidence,
                             'out_inner': float(oi), 'out_outer': float(oo), 'diff_px': float(diff),
                             'pinned': bool(pin.get(inner, False) or pin.get(outer, False)),
                             'agree': np.nan if np.isnan(diff) else (1.0 if diff > 0 else (0.5 if diff == 0 else 0.0))})
            frames.append({'race_code': code, 'race_sec': fr['race_sec'], 'shot': fr['shot'], 'camera': fr.get('camera'),
                           'n_identified': len(fr.get('identified', [])), 'n_pairs': len(fr.get('pairs', [])), 'field': meta['field']})
    r, f = pd.DataFrame(rows), pd.DataFrame(frames)
    res = summarize(r, f)
    WORK.mkdir(parents=True, exist_ok=True)
    r.to_csv(WORK / 'score_rows.csv', index=False)
    (WORK / 'score.json').write_text(json.dumps(res, ensure_ascii=False, indent=1, default=float), encoding='utf-8')
    print(json.dumps(res['pooled'], ensure_ascii=False, indent=1))
    return r, f, res


def summarize(r, f, n_boot=2000, n_perm=2000, seed=0):
    import numpy as np
    import pandas as pd
    rng = np.random.default_rng(seed)
    v = r[r.agree.notna()]
    by_code = {c: g.agree.to_numpy() for c, g in v.groupby('race_code')}
    codes = list(by_code)
    boots = [np.mean(np.concatenate([by_code[c] for c in rng.choice(codes, len(codes))])) for _ in range(n_boot)] if codes else []
    # 置換の帰無：フレームの中で、模式図の外らしさを読み取りに出てくる馬の間で入れ替える
    null = []
    fr = [g for _, g in v.groupby(['race_code', 'race_sec'])]
    for _ in range(n_perm):
        xs = []
        for g in fr:
            nums = sorted(set(g.inner) | set(g.outer))
            base = {**dict(zip(g.inner, g.out_inner)), **dict(zip(g.outer, g.out_outer))}
            vals = dict(zip(nums, rng.permutation(np.array([base[n] for n in nums]))))
            dd = np.array([vals[o] - vals[i] for i, o in zip(g.inner, g.outer)])
            xs += list(np.where(dd > 0, 1.0, np.where(dd == 0, 0.5, 0.0)))
        null.append(np.mean(xs) if xs else np.nan)

    def agg(g):
        return {'pairs': int(len(g)), 'agree': float(g.agree.mean()) if len(g) else None}
    pooled = {'races': int(r.race_code.nunique()) if len(r) else 0, 'frames': int(len(f)), 'pairs_read': int(len(r)),
              'pairs_with_schematic': int(len(v)), 'agree_pooled': float(v.agree.mean()) if len(v) else None,
              'agree_ci95': [float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))] if boots else None,
              'agree_high_only': agg(v[v.confidence == 'high'])['agree'],
              'null_agree_median': float(np.nanmedian(null)) if null else None,
              'null_agree_p95': float(np.nanpercentile(null, 95)) if null else None,
              'identified_share_median': float((f.n_identified / f.field).median()) if len(f) else None}
    return {'pooled': pooled,
            'by_race': {c: agg(g) | {'frames': int((f.race_code == c).sum())} for c, g in v.groupby('race_code')},
            'by_basis': {b: agg(g) for b, g in v.groupby('basis')},
            'by_camera': {b: agg(g) for b, g in v.groupby('camera')},
            'by_shot': {b: agg(g) for b, g in v.groupby('shot')},
            'by_confidence': {b: agg(g) for b, g in v.groupby('confidence')},
            'pinned': agg(v[v.pinned]), 'not_pinned': agg(v[~v.pinned])}


def cmd_readers(codes):
    """二重読み：<CODE>.json（読み手 A）と <CODE>.reader-B.json（読み手 B、A が選んだフレームの時刻だけを渡して読ませる）。
    同じフレーム（1 秒以内）で両方が書いた同じ 2 頭の組について、内外の向きが同じ割合。"""
    out = {}
    for code in codes:
        pb = REF / f'{code}.reader-B.json'
        if not pb.exists():
            continue
        a, b = valid(REF / f'{code}.json'), valid(pb)
        side = rules.turn_of(race(code)['track_code'])
        same, n, only_a, only_b = 0, 0, 0, 0
        for fa in a['frames']:
            fb = min(b['frames'], key=lambda x: abs(x['race_sec'] - fa['race_sec']), default=None)
            if fb is None or abs(fb['race_sec'] - fa['race_sec']) > 1.0:
                continue
            pa, pb_ = ({frozenset(r[:2]): r[0] for r in (rules.resolve(fr, q, side, d['protocol']) for q in fr['pairs'])} for fr, d in ((fa, a), (fb, b)))
            for k in set(pa) & set(pb_):
                n += 1
                same += pa[k] == pb_[k]
            only_a += len(set(pa) - set(pb_))
            only_b += len(set(pb_) - set(pa))
        out[code] = {'common_pairs': n, 'same_direction': same, 'agree': same / n if n else None, 'only_a': only_a, 'only_b': only_b}
    tot = sum(v['common_pairs'] for v in out.values())
    res = {'by_race': out, 'pooled_common_pairs': tot,
           'pooled_agree': sum(v['same_direction'] for v in out.values()) / tot if tot else None}
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / 'readers.json').write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding='utf-8')
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    cmd, rest = sys.argv[1], sys.argv[2:]
    {'card': cmd_card, 'sheet': cmd_sheet, 'crop': cmd_crop, 'validate': cmd_validate, 'score': cmd_score, 'readers': cmd_readers}[cmd](rest)
