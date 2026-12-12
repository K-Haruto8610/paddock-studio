"""放送映像の隊列模式図 → 各馬の 200m 標識の通過時刻（AGENT_TASKS T4 / Issue #5、手順1＝JC・CC での検証）。

  py -3.10 -I scripts/broadcast/schematic.py clock CODE       時計の桁の切り替わり → 映像時刻と発走の対応 t0
  py -3.10 -I scripts/broadcast/schematic.py templates CODE   disc_labels.csv の手ラベルから馬番マーカーの字形（テンプレート）を作る
  py -3.10 -I scripts/broadcast/schematic.py track CODE       全フレームでマーカーと標識線を検出 → detections.csv.gz / markers.json
  py -3.10 -I scripts/broadcast/schematic.py laps CODE        標識線とマーカーの交差 → 通過時刻・区間 → data/laps-broadcast/CODE.json
  py -3.10 -I scripts/broadcast/schematic.py evaluate CODE... 公式ラップ（data/laps-official/）との照合 → docs/laps-broadcast/validation.md

方式（2026-12-10 の観察から。手順書 1.3〜1.4 の「スケール u→d の較正」を使わない形に変えた。理由は報告書）：
- 模式図は先頭を進行方向の端に固定した窓で、馬番の丸（枠色の地に数字）が並ぶ。残り距離の標識（「1000m」の縦書きと縦線）が
  窓を前から後ろへ流れる。
- 標識線が馬の丸と重なる時刻 = その馬がその標識を通過した時刻。図の座標の単調な写像なら、スケール・パン・ズームによらず
  交差の時刻は不変なので、u→d の較正が要らない。
- 映像時刻 → レース時刻は画面右上の時計（秒の桁の切り替わり）で決める。公式の各馬ラップは使わない（評価だけに使う）。

映像は `$env:BROADCAST_VIDEO_DIR`（既定 ../broadcast-videos、リポジトリの外）に `<RACE_CODE>.mp4`。映像・フレームはコミットしない。
中間物は outputs/broadcast/<RACE_CODE>/（git 外）。

ラップはレース結果である。この経路の出力を、そのレース自身の特徴量・public/data・予想の生成経路に入れてはならない。
"""
import argparse
import csv
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from itertools import accumulate
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.stdout.reconfigure(encoding='utf-8')

BASE_LAYOUT = json.loads((HERE / 'layouts.json').read_text(encoding='utf-8'))
LAYOUT = dict(BASE_LAYOUT, variant='standard')      # set_layout(code) で映像ごとに差し替える
RACES = ROOT / 'data' / 'laps-broadcast' / 'races.json'
REF_TEMPLATES = ('2026112905050812', '2026120607040211')   # 手ラベル（disc_labels.csv）から字形を作ったレース（JC 18 頭・CC 16 頭）
LABELS = HERE / 'disc_labels.csv'
OFFICIAL = ROOT / 'data' / 'laps-official'
OUT_DATA = ROOT / 'data' / 'laps-broadcast'
DOCS = ROOT / 'docs' / 'laps-broadcast'


def video_dir():
    return Path(os.environ.get('BROADCAST_VIDEO_DIR', ROOT.parent / 'broadcast-videos'))


def video_path(code):
    for ext in ('mp4', 'mov', 'mkv', 'avi', 'm4v', 'ts', 'mts', 'webm'):
        p = video_dir() / f'{code}.{ext}'
        if p.exists():
            return p
    raise SystemExit(f'{code}: 映像が {video_dir()} に無い')


def work(code):
    d = ROOT / 'outputs' / 'broadcast' / code
    d.mkdir(parents=True, exist_ok=True)
    return d


def sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def video_meta(code):
    p = video_path(code)
    cap = cv2.VideoCapture(str(p))
    fps = cap.get(cv2.CAP_PROP_FPS)
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    meta = {'file': p.name, 'sha256': sha256(p), 'width': int(cap.get(3)), 'height': int(cap.get(4)), 'fps': fps,
            'frames': n, 'duration_sec': round(n / fps, 3)}
    cap.release()
    return meta


def iter_frames(code):
    cap = cv2.VideoCapture(str(video_path(code)))
    fps = cap.get(cv2.CAP_PROP_FPS)
    i = 0
    while True:
        ok, f = cap.read()
        if not ok:
            break
        yield i, i / fps, f
        i += 1
    cap.release()


def frame_at(code, t):
    cap = cv2.VideoCapture(str(video_path(code)))
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * fps)))
    ok, f = cap.read()
    cap.release()
    return f


def official(code):
    p = OFFICIAL / f'{code}.json'
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else None


# ------------------------------------------------------------------------------------------------ layout（映像ごとの配置）
def mirrored(L):
    """左右反転の配置（2026-12-11 確認）：右回りのコース（中山・阪神・京都）の映像では、時計が左上、コース図が左下、
    上位 3 頭の表示が右下に来て、模式図の窓・時計・後端の張り付き位置が標準（JC・CC）の左右反転になる。"""
    W = L['frame_size'][0]
    m = json.loads(json.dumps(L))
    m['band'].update(x0=W - L['band']['x1'], x1=W - L['band']['x0'])
    m['clock'].update(x0=W - L['clock']['x1'], x1=W - L['clock']['x0'])
    m['rear_pin_x'] = [W - L['rear_pin_x'][1], W - L['rear_pin_x'][0]]
    m['variant'] = 'mirrored'
    return m


def detect_variant(code, samples=40):
    """時計の数字（白い数字＋黒い縁取り）が右上と左上のどちらに出るかで決める。"""
    cap = cv2.VideoCapture(str(video_path(code)))
    n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    std, mir = 0, 0
    M = mirrored(BASE_LAYOUT)
    for k in range(1, samples):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(n * k / samples))
        ok, f = cap.read()
        if not ok:
            continue
        std += int(clock_mask(f, BASE_LAYOUT['clock']).sum())
        mir += int(clock_mask(f, M['clock']).sum())
    cap.release()
    return {'variant': 'mirrored' if mir > 2 * std else 'standard', 'clock_pixels_standard': std, 'clock_pixels_mirrored': mir}


def set_layout(code):
    global LAYOUT
    p = work(code) / 'layout.json'
    if p.exists():
        v = json.loads(p.read_text(encoding='utf-8'))
    else:
        v = detect_variant(code)
        p.write_text(json.dumps(v), encoding='utf-8')
    LAYOUT = mirrored(BASE_LAYOUT) if v['variant'] == 'mirrored' else dict(BASE_LAYOUT, variant='standard')
    return v


def race_meta(code):
    """台帳 data/laps-broadcast/races.json（scripts/broadcast/race_index.py が DB から作る）の 1 レース。"""
    for r in json.loads(RACES.read_text(encoding='utf-8'))['races']:
        if r['race_code'] == code:
            return r
    raise SystemExit(f'{code}: 台帳 {RACES.name} に無い（race_index.py に足す）')


# ------------------------------------------------------------------------------------------------ clock
def clock_mask(f, c=None):
    """時計の数字（白または黄の地に黒の縁取り）。縁取りの近くの明るい画素だけを取り、背景の白（柵・空・ロゴの透かし）を外す。"""
    c = LAYOUT['clock'] if c is None else c
    h = cv2.cvtColor(f[c['y0']:c['y1'], c['x0']:c['x1']], cv2.COLOR_BGR2HSV)
    white = (h[..., 2] > 190) & ((h[..., 1] < 70) | ((h[..., 0] > 20) & (h[..., 0] < 40)))
    black = (h[..., 2] < 70).astype(np.uint8)
    return (white & (cv2.dilate(black, np.ones((7, 7), np.uint8)) > 0)).astype(np.uint8)


def cmd_clock(a):
    code = a.code
    prev = None
    diffs, on, ext = [], [], []
    for i, t, f in iter_frames(code):
        m = clock_mask(f)
        on.append(int(m.sum()))
        cols = np.where(m.sum(0) >= 4)[0]
        ext.append(int(cols[-1] - cols[0]) if len(cols) else 0)
        diffs.append(0 if prev is None else int((m != prev).sum()))
        prev = m
    diffs = np.array(diffs)
    on = np.array(on)
    fps = video_meta(code)['fps']
    # 桁の切り替わり：差分が局所最大で、閾値を超える
    thr = 150
    ev = [i for i in range(1, len(diffs) - 1) if diffs[i] >= thr and diffs[i] >= diffs[i - 1] and diffs[i] > diffs[i + 1]]
    times = [round((i - 0.5) / fps, 4) for i in ev]   # 切り替わりは前フレームとの間
    (work(code) / 'clock_raw.json').write_text(json.dumps({'fps': fps, 'thr': float(thr), 'event_frames': ev,
                                                           'event_times': times, 'diff': diffs.tolist(),
                                                           'on': on.tolist(), 'extent': ext}), encoding='utf-8')
    print(f'{code}: 切り替わり {len(ev)} 件（閾値 {thr:.0f}）')
    print(' ', times[:40])


def fit_t0(code):
    """時計の 1 秒刻みの切り替わりから t0（映像時刻でのレース時刻 0）を決める。

    - 位相：1 秒刻みの事象（前後どちらかの間隔が 1±0.1 秒）だけを使う。分割時計（1000m 通過・ゴール）の表示・消去と背景の
      誤検出は 1 秒刻みに乗らないので外れる。
    - 整数の秒：時計が現れる時刻は映像によって違う（CC は 0 秒、JC は 1 秒で現れた。2026-12-10 目視）ので使わない。
      数字の幅が 1 桁から 2 桁に広がる切り替わり（9 → 10 秒）を 10 秒とする。
    """
    raw = json.loads((work(code) / 'clock_raw.json').read_text(encoding='utf-8'))
    ts = np.array(raw['event_times'])
    ext = np.array(raw['extent'])
    fps = raw['fps']
    regular = np.array([t for k, t in enumerate(ts) if
                        (k > 0 and abs(ts[k] - ts[k - 1] - 1) < 0.1) or (k + 1 < len(ts) and abs(ts[k + 1] - ts[k] - 1) < 0.1)])
    ang = 2 * np.pi * regular
    phase = (np.arctan2(np.sin(ang).mean(), np.cos(ang).mean()) / (2 * np.pi)) % 1
    # 秒の境界 n + phase ごとの数字の幅（中央値）
    e10 = None
    n_max = int(len(ext) / fps) - 2
    widths = {n: float(np.median(ext[int((n + phase) * fps) + 3:int((n + 1 + phase) * fps) - 2])) for n in range(n_max)}
    for n in range(1, n_max):
        if 0 < widths[n - 1] < 60 and widths[n] - widths[n - 1] >= 20 and widths[n + 1] - widths[n - 1] >= 12:
            e10 = n + phase
            break
    if e10 is None:
        # 整数の秒は決められない。位相だけ返し、整数は cmd_laps が先頭の表示の遅れで決める（lag_anchor）
        t0p = float(np.median(regular - np.round(regular - phase)))
        return {'t0_video_sec': round(t0p, 4), 'method': 'clock_digit_changes (phase only; 9→10 width jump not found)',
                'integer_found': False, 'n_events': int(len(regular)),
                'resid_sd_sec': round(float(np.std(regular - np.round(regular - phase) - t0p)), 4),
                'resid_median_abs_sec': round(float(np.median(np.abs(regular - np.round(regular - phase) - t0p))), 4)}
    k = np.round(regular - e10).astype(int) + 10
    t0s = regular - k
    t0 = float(np.median(t0s))
    return {'t0_video_sec': round(t0, 4), 'method': 'clock_digit_changes (phase: 1-s events; integer: 9→10 width jump)', 'integer_found': True,
            'ten_sec_event_video_sec': round(float(e10), 4), 'n_events': int(len(regular)),
            'resid_sd_sec': round(float(np.std(t0s)), 4), 'resid_median_abs_sec': round(float(np.median(np.abs(t0s - t0))), 4)}


# ------------------------------------------------------------------------------------------------ templates
def band(f):
    b = LAYOUT['band']
    return f[b['y0']:b['y1'], b['x0']:b['x1']]


def refine_center(f, x, y):
    r = LAYOUT['disc_radius_px']
    x0, y0 = max(0, x - 40), max(0, y - 40)
    g = cv2.medianBlur(cv2.cvtColor(f[y0:y + 40, x0:x + 40], cv2.COLOR_BGR2GRAY), 3)
    c = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT, dp=1, minDist=8, param1=120, param2=18, minRadius=r - 4, maxRadius=r + 5)
    if c is None:
        return x, y, False
    best = min(c[0], key=lambda q: (q[0] + x0 - x) ** 2 + (q[1] + y0 - y) ** 2)
    bx, by = best[0] + x0, best[1] + y0
    if (bx - x) ** 2 + (by - y) ** 2 > 12 ** 2:
        return x, y, False
    return int(round(bx)), int(round(by)), True


def cmd_templates(a):
    code = a.code
    w, h = LAYOUT['template_wh']
    rows = [r for r in csv.DictReader(open(LABELS, encoding='utf-8')) if r['race_code'] == code]
    if not rows:
        raise SystemExit(f'{code}: disc_labels.csv にラベルが無い')
    cache, temps, info = {}, {}, []
    for r in rows:
        t = float(r['t_video'])
        if t not in cache:
            cache[t] = frame_at(code, t)
        f = cache[t]
        x, y, ok = refine_center(f, int(r['x']), int(r['y']))
        crop = f[y - h // 2:y - h // 2 + h, x - w // 2:x - w // 2 + w].astype(np.float32)
        temps.setdefault(int(r['number']), []).append(crop)
        info.append({'number': int(r['number']), 't': t, 'x': x, 'y': y, 'hough': ok})
    nums = sorted(temps)
    arr = np.stack([np.mean(temps[n], axis=0) for n in nums])
    np.savez(work(code) / 'templates.npz', numbers=np.array(nums), templates=arr)
    sheet = np.hstack([cv2.resize(t.astype(np.uint8), (w * 3, h * 3), interpolation=cv2.INTER_NEAREST) for t in arr])
    cv2.imwrite(str(work(code) / 'templates.png'), sheet)
    print(f'{code}: 字形 {len(nums)} 頭 {nums}')
    for i in info:
        if not i['hough']:
            print('  円の補正なし（ラベル座標のまま）:', i)


def waku_colours(T):
    """字形（枠色の地に数字）の地の色と数字の色（2 群の k-means、多い方が地）。"""
    px = T.reshape(-1, 3).astype(np.float32)
    _, lab, cen = cv2.kmeans(px, 2, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.1), 5, cv2.KMEANS_PP_CENTERS)
    big = int(np.bincount(lab.ravel(), minlength=2).argmax())
    return cen[big], cen[1 - big]


def recolour(T, src, dst):
    """数字の形はそのまま、地と数字の色を枠の色に塗り替える（α = 地 → 数字の向きへの射影）。"""
    (bs, gs), (bt, gt) = src, dst
    d = gs - bs
    a = np.clip(((T - bs) @ d) / float(d @ d), 0, 1)[..., None]
    return (bt + a * (gt - bt)).astype(np.float32)


def cmd_templates_ref(a):
    """手ラベルの無いレースの字形：JC（18 頭）・CC（16 頭）の字形から、同じ馬番・同じ枠色のものを使う。
    無い組（15 頭立ての偶数番など）は、同じ馬番の字形の数字の形を、その枠の色（参照の同じ枠の字形の地・数字の色）に塗り替えて作る。"""
    code = a.code
    meta = race_meta(code)
    target = {h['number']: h['waku'] for h in meta['horses']}
    refs, colours = [], {}
    for rc in REF_TEMPLATES:
        z = np.load(work(rc) / 'templates.npz')
        wk = {h['number']: h['waku'] for h in race_meta(rc)['horses']}
        r = {int(n): (wk[int(n)], T.astype(np.float32)) for n, T in zip(z['numbers'], z['templates'])}
        refs.append((rc, r))
        for n, (w, T) in r.items():
            colours.setdefault(w, []).append(waku_colours(T))
    col = {w: (np.mean([c[0] for c in v], 0), np.mean([c[1] for c in v], 0)) for w, v in colours.items()}
    nums, temps, src = sorted(target), [], {}
    for n in nums:
        w = target[n]
        hit = next(((rc, r[n][1]) for rc, r in refs if n in r and r[n][0] == w), None)
        if hit:
            temps.append(hit[1])
            src[n] = f'{hit[0]}:{n}'
            continue
        rc, r = next((rc, r) for rc, r in refs if n in r)
        ws, T = r[n]
        temps.append(recolour(T, col[ws], col[w]))
        src[n] = f'recoloured {rc}:{n} waku {ws}->{w}'
    w_, h_ = LAYOUT['template_wh']
    arr = np.stack(temps)
    np.savez(work(code) / 'templates.npz', numbers=np.array(nums), templates=arr)
    (work(code) / 'templates_source.json').write_text(json.dumps(src, ensure_ascii=False, indent=1), encoding='utf-8')
    sheet = np.hstack([cv2.resize(np.clip(t, 0, 255).astype(np.uint8), (w_ * 3, h_ * 3), interpolation=cv2.INTER_NEAREST) for t in arr])
    cv2.imwrite(str(work(code) / 'templates.png'), sheet)
    print(f'{code}: 字形 {len(nums)} 頭（塗り替え {sum(1 for v in src.values() if v.startswith("recoloured"))}）')


# ------------------------------------------------------------------------------------------------ track
def peaks(res, k=5, nms=9, floor=0.3):
    dil = cv2.dilate(res, np.ones((nms, nms), np.uint8))
    ys, xs = np.where((res == dil) & (res > floor))
    if len(xs) == 0:
        return np.zeros((0, 3), np.float32)
    s = res[ys, xs]
    o = np.argsort(-s)[:k]
    return np.stack([xs[o], ys[o], s[o]], 1).astype(np.float32)


def marker_lines(f):
    """縦の細い線（残り距離の標識）の候補。返り値 [(x, count, run)]（x は画面の座標）。

    標識線は 2〜3 画素幅で、背景より 25 前後明るいだけの薄い線。馬番の丸が上に重なって途切れるので、最長の連続ではなく
    列ごとの線らしい画素の数（count）で拾い、短い断片（run が短い）だけの列は落とす。誤検出は軌跡の連結（link_lines）で落とす。
    """
    b, m = LAYOUT['band'], LAYOUT['marker_line']
    off = m['side_offset_px']
    g = cv2.cvtColor(band(f), cv2.COLOR_BGR2GRAY).astype(np.int16)
    side = np.maximum(np.maximum(np.roll(g, off, 1), np.roll(g, -off, 1)),
                      np.maximum(np.roll(g, off + 2, 1), np.roll(g, -off - 2, 1)))
    thin = (g >= m['min_level']) & (g - side >= m['min_contrast'])
    thin[:, :off + 3] = False
    thin[:, -off - 3:] = False
    cnt = thin.sum(0)
    best = np.zeros(thin.shape[1], np.int32)
    cur = np.zeros(thin.shape[1], np.int32)
    for y in range(thin.shape[0]):
        cur = np.where(thin[y], cur + 1, 0)
        best = np.maximum(best, cur)
    cols = np.where((cnt >= m['min_count_px']) & (best >= m['min_run_px']))[0]
    out = []
    if len(cols):
        for gc in np.split(cols, np.where(np.diff(cols) > 2)[0] + 1):
            w = cnt[gc].astype(float)
            out.append((float((gc * w).sum() / w.sum()) + b['x0'], int(cnt[gc].max()), int(best[gc].max())))
    return out


def cmd_lines(a):
    code = a.code
    lines = [marker_lines(f) for i, t, f in iter_frames(code)]
    np.save(work(code) / 'lines.npy', np.array(lines, dtype=object), allow_pickle=True)
    print(f'{code}: 標識線の候補のあるフレーム {sum(1 for l in lines if l)} / {len(lines)}')


def viterbi(cands, miss_cost=0.55, move_px=8.0, move_cap=4.0, miss_switch=0.6):
    """cands: フレームごとの (K,3) [x,y,score]。返り値：フレームごとの選択 index（-1 = 欠け）。"""
    n = len(cands)
    K = max((len(c) for c in cands), default=0)
    if K == 0:
        return np.full(n, -1)
    S = K + 1                                   # 最後が欠け
    xy = np.full((n, K, 2), np.nan)
    em = np.full((n, S), np.inf)
    for i, c in enumerate(cands):
        if len(c):
            xy[i, :len(c)] = c[:, :2]
            em[i, :len(c)] = 1 - c[:, 2]
        em[i, K] = miss_cost
    cost = em[0].copy()
    back = np.zeros((n, S), np.int32)
    for i in range(1, n):
        tr = np.full((S, S), np.inf)
        d = np.linalg.norm(xy[i - 1][:, None, :] - xy[i][None, :, :], axis=2)
        tr[:K, :K] = np.where(np.isnan(d), np.inf, np.minimum(d / move_px, move_cap))
        tr[:K, K] = miss_switch
        tr[K, :K] = miss_switch
        tr[K, K] = 0
        tot = cost[:, None] + tr
        back[i] = np.argmin(tot, axis=0)
        cost = tot[back[i], np.arange(S)] + em[i]
    path = np.zeros(n, np.int32)
    path[-1] = int(np.argmin(cost))
    for i in range(n - 1, 0, -1):
        path[i - 1] = back[i, path[i]]
    return np.where(path == K, -1, path)


def cmd_track(a):
    code = a.code
    z = np.load(work(code) / 'templates.npz')
    nums, temps = z['numbers'].tolist(), z['templates'].astype(np.float32)
    b = LAYOUT['band']
    w, h = LAYOUT['template_wh']
    cands = {n: [] for n in nums}
    lines = []
    fps = video_meta(code)['fps']
    for i, t, f in iter_frames(code):
        bd = band(f).astype(np.float32)
        for n, T in zip(nums, temps):
            res = cv2.matchTemplate(bd, T, cv2.TM_CCOEFF_NORMED)
            p = peaks(res)
            if len(p):
                p[:, 0] += b['x0'] + w / 2
                p[:, 1] += b['y0'] + h / 2
            cands[n].append(p)
        lines.append(marker_lines(f))
        if i % 500 == 0:
            print(f'  frame {i}', flush=True)
    np.save(work(code) / 'cands.npy', {'nums': nums, 'cands': cands, 'lines': lines, 'fps': fps}, allow_pickle=True)
    assign(code)


def assign(code, collide_px=12.0, rounds=8):
    """馬ごとの Viterbi で軌跡を選び、同じ丸を 2 頭が取ったら（collide_px 以内）点の低い方からその候補を外して選び直す。

    同じ枠色の馬（例：橙の 13 と、ほぼ隠れた 15）は、隠れた方が見えている方の丸に吸い寄せられる（2026-12-10、JC で確認）。
    """
    import pandas as pd
    d = np.load(work(code) / 'cands.npy', allow_pickle=True).item()
    nums, fps = d['nums'], d['fps']
    cands = {k: [c.copy() for c in v] for k, v in d['cands'].items()}
    n = len(next(iter(cands.values())))
    paths = {num: viterbi(cands[num]) for num in nums}
    removed = 0
    for rnd in range(rounds):
        touched = set()
        for i in range(n):
            pts = sorted(((cands[num][i][paths[num][i]], num) for num in nums if paths[num][i] >= 0),
                         key=lambda q: -q[0][2])
            kept = []
            for c, num in pts:
                if any((c[0] - k[0]) ** 2 + (c[1] - k[1]) ** 2 < collide_px ** 2 for k in kept):
                    cands[num][i] = np.delete(cands[num][i], paths[num][i], axis=0)
                    touched.add(num)
                    removed += 1
                else:
                    kept.append(c)
        if not touched:
            break
        for num in touched:
            paths[num] = viterbi(cands[num])
    rows = []
    for num in nums:
        for i in range(n):
            if paths[num][i] >= 0:
                x, y, sc = cands[num][i][paths[num][i]]
                rows.append((i, i / fps, num, float(x), float(y), float(sc)))
    df = pd.DataFrame(rows, columns=['frame', 't_video', 'number', 'x_px', 'y_px', 'score'])
    drop = []
    df.to_csv(work(code) / 'detections.csv.gz', index=False)
    lp = work(code) / 'lines.npy'
    lines = np.load(lp, allow_pickle=True).tolist() if lp.exists() else d['lines']
    tracks = link_lines(lines, fps)
    (work(code) / 'markers.json').write_text(json.dumps(tracks), encoding='utf-8')
    present = df.groupby('number').size()
    print(f'{code}: 検出 {len(df)} 点（重なりで外した候補 {removed}、{rnd + 1} 巡）、標識線の軌跡 {len(tracks)} 本')
    print('  馬番ごとの検出フレーム数:', present.to_dict())


def link_lines(lines, fps, gate_px=14, max_gap=3, min_len=8, min_move=25):
    tracks, live = [], []
    for i, ls in enumerate(lines):
        used = set()
        for tr in live:
            if i - tr['f'][-1] > max_gap:
                continue
            best = None
            for j, (x, run, ym) in enumerate(ls):
                if j in used:
                    continue
                pred = tr['x'][-1] + (tr['x'][-1] - tr['x'][-2]) / max(1, tr['f'][-1] - tr['f'][-2]) * (i - tr['f'][-1]) \
                    if len(tr['x']) > 1 else tr['x'][-1]
                dd = abs(x - pred)
                if dd < gate_px and (best is None or dd < best[0]):
                    best = (dd, j)
            if best:
                j = best[1]
                used.add(j)
                tr['f'].append(i)
                tr['x'].append(ls[j][0])
                tr['run'].append(ls[j][1])
        for j, (x, run, ym) in enumerate(ls):
            if j not in used:
                live.append({'f': [i], 'x': [x], 'run': [run]})
        done = [tr for tr in live if i - tr['f'][-1] > max_gap]
        live = [tr for tr in live if i - tr['f'][-1] <= max_gap]
        tracks += done
    tracks += live
    tracks = merge_fragments([tr for tr in tracks if len(tr['f']) >= 5], fps)
    out = []
    for tr in tracks:
        if len(tr['f']) >= min_len and abs(tr['x'][-1] - tr['x'][0]) >= min_move:
            out.append({'frames': tr['f'], 't': [round(f / fps, 4) for f in tr['f']], 'x': [round(x, 2) for x in tr['x']],
                        'run': tr['run']})
    return out


def merge_fragments(tracks, fps, max_gap_sec=0.7, tol_px=45):
    """馬番の丸に隠れて切れた同じ標識線の断片をつなぐ：同じ向きに動き、後の断片の始まりが前の断片の直線外挿から tol_px 以内。"""
    def vel(tr):
        f, x = np.array(tr['f'], float), np.array(tr['x'], float)
        return np.polyfit(f, x, 1)[0] if len(f) > 1 else 0.0
    tracks = sorted(tracks, key=lambda tr: tr['f'][0])
    merged = True
    while merged:
        merged = False
        for i, a in enumerate(tracks):
            va = vel(a)
            for j, b in enumerate(tracks):
                if j == i or b['f'][0] <= a['f'][-1]:
                    continue
                gap = b['f'][0] - a['f'][-1]
                vb = vel(b)
                if gap > max_gap_sec * fps or np.sign(va) != np.sign(vb) or abs(va) < 1:
                    continue
                k = min(len(a['f']), 10)
                c = np.polyfit(a['f'][-k:], a['x'][-k:], 1) if k > 1 else (va, a['x'][-1] - va * a['f'][-1])
                if abs(np.polyval(c, b['f'][0]) - b['x'][0]) <= tol_px:
                    a['f'] += b['f']
                    a['x'] += b['x']
                    a['run'] += b['run']
                    tracks.pop(j)
                    merged = True
                    break
            if merged:
                break
    return tracks


# ------------------------------------------------------------------------------------------------ laps
def crossing(th, xh, tm, xm, win=0.3, extrap=0.5):
    """馬 (th,xh) と標識線 (tm,xm) が重なる時刻。標識は線形に補間し、端から extrap 秒まで外挿する。
    返り値 (t, flags) または None。"""
    if len(tm) < 4 or len(th) < 3:
        return None
    lo, hi = tm[0] - extrap, tm[-1] + extrap
    sel = (th >= lo) & (th <= hi)
    if sel.sum() < 3:
        return None
    t = th[sel]
    xhs = xh[sel]

    def xm_at(tt):
        inside = np.interp(tt, tm, xm)
        a0 = np.polyfit(tm[:min(len(tm), 12)], xm[:min(len(tm), 12)], 1)
        a1 = np.polyfit(tm[-min(len(tm), 12):], xm[-min(len(tm), 12):], 1)
        return np.where(tt < tm[0], np.polyval(a0, tt), np.where(tt > tm[-1], np.polyval(a1, tt), inside))

    dlt = xhs - xm_at(t)
    sc = np.where(np.sign(dlt[:-1]) != np.sign(dlt[1:]))[0]
    if len(sc) == 0:
        return None
    k = sc[len(sc) // 2]
    t_mid = (t[k] + t[k + 1]) / 2
    near = np.abs(t - t_mid) <= win
    if near.sum() < 3:
        near = np.abs(t - t_mid) <= win * 2
    if near.sum() < 2:
        return None
    a = np.polyfit(t[near] - t_mid, dlt[near], 1)
    if a[0] == 0:
        return None
    tc = t_mid - a[1] / a[0]
    flags = []
    if tc < tm[0] or tc > tm[-1]:
        flags.append('marker_extrapolated')
    if len(sc) > 1:
        flags.append(f'multi_sign_change_{len(sc)}')
    return float(tc), flags, float(np.interp(tc, t, xhs))


LAG_BAND = (0.9, 1.9)    # 先頭の表示の遅れの許す帯（JC・CC の標識ごとの共通のずれ 1.2〜1.65 秒、検証 2026-12-10）
LAG_REF = 1.35
THIN_EARLY_M = 400       # オーナー決定（2026-12-10、Issue #5）：発走から 400m までの標識で、測れた馬が半数未満なら欠けにする
THIN_SHARE = 0.5


def cmd_laps(a):
    """標識線とマーカーの交差 → 通過時刻・区間。距離と先頭のハロン（標識の名前付け用）は台帳（DB の LAP_TIME）から。

    手順2 の規則（2026-12-10 オーナー決定）：
    - 発走から 400m までの標識で測れた馬が半数未満なら、その標識は全馬欠け（thin_early_post）。カメラ切替直後で標識線が途切れる区間
    - 発走からの区間（segments_200m_sec[0]）は表示の遅れをそのまま含むので null（start_segment）
    - 後端に張り付いた馬（先頭から窓の長さ以上離れた馬）は null（rear_pinned）
    """
    import pandas as pd
    code = a.code
    meta = race_meta(code)
    D = meta['distance']
    leader = meta['leader_splits_200m']
    first = D % 200 or 200
    posts = [first + 200 * j for j in range(len(leader) - 1)]   # 発走からの距離（ゴールは除く）
    lead_cum = list(accumulate(leader))[:-1]
    clk = fit_t0(code)
    df = pd.read_csv(work(code) / 'detections.csv.gz')
    tracks = json.loads((work(code) / 'markers.json').read_text(encoding='utf-8'))
    nums = sorted(h['number'] for h in meta['horses'])
    cross = []
    for m in tracks:
        tm, xm = np.array(m['t']), np.array(m['x'])
        res = {}
        for n in nums:
            g = df[df.number == n].sort_values('t_video')
            c = crossing(g.t_video.values, g.x_px.values, tm, xm)
            if c:
                res[n] = c
        if len(res) >= max(3, len(nums) // 3):
            cross.append((m, res))

    def name_posts(t0):
        found = {}
        for m, res in cross:
            t_first = min(v[0] for v in res.values()) - t0
            j = int(np.argmin([abs(c - t_first) for c in lead_cum]))
            if abs(lead_cum[j] - t_first) > 3.0:
                continue
            if j in found and len(found[j]['res']) >= len(res):
                continue
            found[j] = {'res': res, 'track': m, 't_first_race': t_first}
        lags = [f['t_first_race'] - lead_cum[j] for j, f in found.items()]
        return found, (float(np.median(lags)) if lags else None)

    t0 = clk['t0_video_sec']
    found, lag = name_posts(t0)
    clk['display_lag_median_sec'] = None if lag is None else round(lag, 3)
    if not clk.get('integer_found') or lag is None or not LAG_BAND[0] <= lag <= LAG_BAND[1]:
        # 整数の秒を、先頭の表示の遅れ（最初に通過した馬 − DB の先頭の累計）が JC・CC の帯に入るように選ぶ
        best = None
        for k in range(-20, 21):
            f2, lg = name_posts(t0 + k)
            if lg is None or not LAG_BAND[0] <= lg <= LAG_BAND[1]:
                continue
            sc = (len(f2), -abs(lg - LAG_REF))
            if best is None or sc > best[0]:
                best = (sc, k, f2, lg)
        if best is None:
            raise SystemExit(f'{code}: 発走の整数の秒を決められない（時計の 9→10 も、表示の遅れの帯 {LAG_BAND} も）')
        _, k, found, lag = best
        clk.update(t0_video_sec=round(t0 + k, 4), integer_found=False, method=clk['method'] + f'; integer: lag_anchor (shift {k:+d} s)',
                   display_lag_median_sec=round(lag, 3))
        t0 = t0 + k
    # 標識ごとに、張り付きを除いて測れた馬
    ok = {}
    for j in range(len(posts)):
        r = found.get(j, {}).get('res', {})
        ok[j] = {n: v for n, v in r.items() if LAYOUT['rear_pin_x'][0] < v[2] < LAYOUT['rear_pin_x'][1]}
    thin = [j for j in range(len(posts)) if posts[j] <= THIN_EARLY_M and j in found and len(ok[j]) < THIN_SHARE * len(nums)]
    horses, gaps = [], []
    for n in nums:
        passing, flags = [], []
        for j, p in enumerate(posts):
            v = found.get(j, {}).get('res', {}).get(n)
            if j in thin:
                passing.append(None)
                gaps.append({'number': n, 'post_m': p, 'reason': 'thin_early_post', 'measured': len(ok[j])})
                continue
            if v is None:
                passing.append(None)
                gaps.append({'number': n, 'post_m': p, 'reason': 'no_marker_track' if j not in found else 'no_crossing'})
                continue
            tc, fl, xc = v
            if n not in ok[j]:
                # 窓の後端に張り付いた馬（先頭から窓の長さ以上離れた馬）は図上の位置が距離を表さない
                passing.append(None)
                gaps.append({'number': n, 'post_m': p, 'reason': 'rear_pinned', 'x_px': round(xc, 1)})
                continue
            passing.append(round(tc - t0, 3))
            if fl:
                flags.append({'post_m': p, 'flags': fl, 'x_px': round(xc, 1)})
        seg = [None]       # 発走からの区間：表示の遅れを含むので使わない
        for j in range(1, len(posts)):
            seg.append(None if passing[j] is None or passing[j - 1] is None else round(passing[j] - passing[j - 1], 3))
        seg.append(None)   # ゴールの区間：模式図はゴール前に消える
        horses.append({'number': int(n), 'passing_sec': passing, 'segments_200m_sec': seg, 'flags': flags})
    meta_v = video_meta(code)
    out = {
        'race_code': code, 'race': meta['race'], 'date': meta['date'], 'course': meta['course'], 'distance': D,
        'source': 'broadcast_schematic',
        'source_note': '放送映像の隊列模式図から測った値（公式の各馬ラップではない）。data/laps-official とは出典を分けて扱うこと',
        'source_video': {k: meta_v[k] for k in ('file', 'sha256', 'width', 'height', 'fps', 'frames', 'duration_sec')},
        'source_video_url': a.url or meta['video_url'],
        'layout_version': LAYOUT['version'], 'layout_variant': LAYOUT['variant'],
        'method': 'marker_line_crossing',
        't0': clk,
        'posts_from_start_m': posts,
        'leader_splits_source': '台帳 data/laps-broadcast/races.json の leader_splits_200m（DB の LAP_TIME）。標識の名前付けだけに使う',
        'calibration': 'none（交差の時刻は図の座標の単調な写像によらない。標識ごとの表示の遅れは passing_sec に残り、区間では打ち消し合う）',
        'passing_note': 'passing_sec は時計の発走からの秒で、模式図の表示の遅れ（JC・CC で全馬共通に 1.2〜1.65 秒）を含む',
        'segment_note': ('segments_200m_sec[j] = passing_sec[j] − passing_sec[j−1]。[0]（発走から最初の標識）は表示の遅れを含むので null、'
                         '最後（ゴール）は模式図がゴール前に消えるので null'),
        'rules': {'thin_early_post': f'発走から {THIN_EARLY_M}m までの標識で測れた馬が {THIN_SHARE:.0%} 未満なら全馬 null',
                  'rear_pinned': f'交差の x が {LAYOUT["rear_pin_x"]} の外（窓の後端に張り付き）なら null'},
        'thin_posts_m': [posts[j] for j in thin],
        'horses': horses, 'gaps': gaps,
        'read_rate': read_rate(df, meta_v, nums),
        'extracted_by': 'scripts/broadcast/schematic.py', 'extracted_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }
    sys.path.insert(0, str(HERE))
    from lateral_export import attach
    attach(out)
    OUT_DATA.mkdir(parents=True, exist_ok=True)
    (OUT_DATA / f'{code}.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print(f'{code}: t0 {t0:.3f}（時計の事象 {clk["n_events"]}、SD {clk["resid_sd_sec"]}）、名前の付いた標識 {sorted(posts[j] for j in found)}'
          f'、薄い標識 {[posts[j] for j in thin]}')
    print(f'  通過時刻の欠け {len(gaps)} / {len(posts) * len(nums)}')


def read_rate(df, meta, nums):
    fr = df.groupby('frame').size()
    vis = fr[fr >= max(3, len(nums) // 3)]
    if len(vis) == 0:
        return {}
    f0, f1 = int(vis.index.min()), int(vis.index.max())
    sub = df[(df.frame >= f0) & (df.frame <= f1)]
    return {'visible_frames': [f0, f1], 'visible_sec': [round(f0 / meta['fps'], 2), round(f1 / meta['fps'], 2)],
            'detections_per_frame_mean': round(len(sub) / (f1 - f0 + 1), 2), 'runners': len(nums),
            'rate': round(len(sub) / ((f1 - f0 + 1) * len(nums)), 3)}


# ------------------------------------------------------------------------------------------------ evaluate
CRITERIA = {'sd': 0.2, 'max': 0.5, 'order': 0.9}   # オーナー決定（2026-12-09、手順書 issue-05 の決定事項）


def cmd_evaluate(a):
    """公式の各馬ラップ（data/laps-official/）との照合。表は docs/laps-broadcast/validation-tables.md に書く（生成物）。"""
    import pandas as pd
    from scipy.stats import kendalltau
    lines, allerr, allres = [], [], []
    for code in a.codes:
        b = json.loads((OUT_DATA / f'{code}.json').read_text(encoding='utf-8'))
        off = official(code)
        oh = {h['number']: h for h in off['horses']}
        posts = b['posts_from_start_m']
        P = len(posts)
        ocum = {n: list(accumulate(h['segments_200m_sec'])) for n, h in oh.items()}
        meas = {h['number']: h for h in b['horses']}
        seg_err = [[] for _ in range(P)]
        pass_err = [[] for _ in range(P)]
        horse_max = {}
        for n, h in meas.items():
            for j in range(P):
                if h['passing_sec'][j] is not None:
                    pass_err[j].append((n, h['passing_sec'][j] - ocum[n][j]))
                if j >= 1 and h['segments_200m_sec'][j] is not None:
                    e = h['segments_200m_sec'][j] - oh[n]['segments_200m_sec'][j]
                    seg_err[j].append(e)
                    horse_max[n] = max(horse_max.get(n, 0), abs(e))
        s = np.array([e for j in range(1, P) for e in seg_err[j]])
        allerr += s.tolist()
        # 分解：標識ごとの全馬共通のずれ（水準）と、それを除いた馬ごとの残差（読み取りの誤差）
        levels = [np.mean([e for _, e in pass_err[j]]) if pass_err[j] else np.nan for j in range(P)]
        res = np.array([e - levels[j] for j in range(P) for _, e in pass_err[j]])
        allres += res.tolist()
        # 最後に測れた標識での順位
        j = max(j for j in range(P) if len(pass_err[j]) >= 3)
        ns = [n for n, _ in pass_err[j]]
        rm = pd.Series({n: meas[n]['passing_sec'][j] for n in ns}).rank()
        ro = pd.Series({n: ocum[n][j] for n in ns}).rank()
        # 更新間隔：各馬の丸の x がフレーム間で 0.5 画素超動いた割合
        df = pd.read_csv(work(code) / 'detections.csv.gz')
        d = df.pivot_table(index='frame', columns='number', values='x_px').diff().abs()
        moved_any = float((d > 0.5).any(axis=1).mean())
        gaps = pd.DataFrame(b['gaps'])
        rr = b['read_rate']
        lines.append(f'## {b["race"]}（{code}、{b["course"]}）\n')
        v = b['source_video']
        lines.append(f'- 映像：`{v["file"]}`（{v["width"]}x{v["height"]}、{v["fps"]:.2f} fps、{v["duration_sec"]} 秒、SHA-256 `{v["sha256"]}`）')
        lines.append(f'- 模式図が出ている範囲：映像 {rr.get("visible_sec")} 秒。読み取り率 {rr.get("rate")}（フレームあたり {rr.get("detections_per_frame_mean")} / {rr.get("runners")} 頭）')
        lines.append(f'- 発走 t0：映像 {b["t0"]["t0_video_sec"]} 秒（時計の 1 秒刻みの切り替わり {b["t0"]["n_events"]} 件、残差の中央絶対値 {b["t0"]["resid_median_abs_sec"]} 秒）')
        lines.append(f'- 丸が前フレームから動いたフレームの割合（いずれかの馬）：{moved_any:.2f}')
        lines.append(f'- 通過時刻の欠け：{len(gaps)} / {P * len(meas)}（' + '、'.join(f'{k} {v}' for k, v in gaps.reason.value_counts().items()) + '）\n')
        lines.append('| 標識（発走から） | 通過の測定数 | 通過時刻の誤差 平均（= 全馬共通のずれ） | 馬間 SD | 区間の測定数 | 区間誤差 平均 | SD | 最大 |')
        lines.append('|---|---|---|---|---|---|---|---|')
        for j in range(P):
            pe, se = np.array([e for _, e in pass_err[j]]), np.array(seg_err[j])
            seg_cells = ('— | — | — | —（発走からの区間は表示の遅れをそのまま含むので別扱い）' if j == 0 else
                         f'{len(se)} | {fmt(se.mean() if len(se) else None)} | {fmt(se.std() if len(se) > 1 else None)} | '
                         f'{fmt(np.abs(se).max() if len(se) else None)}')
            lines.append(f'| {posts[j]} m | {len(pe)} | {fmt(pe.mean() if len(pe) else None)} | {fmt(pe.std() if len(pe) > 1 else None)} | {seg_cells} |')
        lines.append(f'\n- 区間誤差（標識 → 標識）：n={len(s)}、平均 {fmt(s.mean())}、SD {fmt(s.std())}、最大 {fmt(np.abs(s).max())} 秒')
        lines.append(f'- 分解：標識ごとの共通のずれ {fmt(np.nanmin(levels))}〜{fmt(np.nanmax(levels))} 秒（SD {fmt(np.nanstd(levels))}）。'
                     f'それを除いた馬ごとの残差 SD {fmt(res.std())}、最大 {fmt(np.abs(res).max())} 秒（n={len(res)}）')
        lines.append(f'- 最後に測れた標識（{posts[j]} m、{len(ns)} 頭）の順位：完全一致 {(rm == ro).mean():.2f}、±1 以内 {((rm - ro).abs() <= 1).mean():.2f}、'
                     f'Kendall τ {kendalltau(rm, ro)[0]:.3f}（公式は 0.1 秒単位で同着が多い）')
        lines.append('- 馬ごとの区間誤差の最大（着順順）：' + '、'.join(
            f'{n}番 {fmt(horse_max.get(n))}' for n in sorted(meas, key=lambda n: oh[n]['finish'])) + '\n')
    s, r = np.array(allerr), np.array(allres)
    head = [f'# 模式図ラップの検証表（生成物：`schematic.py evaluate`、{datetime.now():%Y-%m-%d}）\n',
            f'2 レース合計（標識 → 標識の区間）：n={len(s)}、平均 {fmt(s.mean())}、SD {fmt(s.std())}、最大 {fmt(np.abs(s).max())} 秒。'
            f'基準 SD ≤ {CRITERIA["sd"]} → {"満たす" if s.std() <= CRITERIA["sd"] else "満たさない"}、'
            f'最大 ≤ {CRITERIA["max"]} → {"満たす" if np.abs(s).max() <= CRITERIA["max"] else "満たさない"}、'
            f'ゴールの着順一致 ≥ {CRITERIA["order"]:.0%} → 評価できない（模式図がゴール前に消える）\n',
            f'共通のずれを除いた馬ごとの残差（読み取りの誤差）：SD {fmt(r.std())}、最大 {fmt(np.abs(r).max())} 秒\n']
    DOCS.mkdir(parents=True, exist_ok=True)
    (DOCS / a.out).write_text('\n'.join(head + lines) + '\n', encoding='utf-8')
    print('\n'.join(head + lines))


# ------------------------------------------------------------------------------------------------ summary（手順2 の確認）
# 最後の直線の長さ（m、JRA 公表値）。4 角の順位と比べる標識 = 発走からの距離が「距離 − 直線」に最も近い標識
STRAIGHT_M = {('東京', '芝'): 525.9, ('東京', 'ダート'): 501.6, ('中山', '芝'): 310.0, ('中山', 'ダート'): 308.0,
              ('阪神', '芝内'): 356.5, ('阪神', '芝外'): 473.6, ('阪神', 'ダート'): 352.7, ('京都', '芝内'): 328.4,
              ('京都', '芝外'): 403.7, ('京都', 'ダート'): 329.1, ('中京', '芝'): 412.5, ('中京', 'ダート'): 410.7,
              # 手順3（過去走）で足した場（JRA のコース紹介の直線の長さ）
              ('札幌', '芝'): 266.1, ('札幌', 'ダート'): 264.3, ('函館', '芝'): 262.1, ('函館', 'ダート'): 260.3,
              ('福島', '芝'): 292.0, ('福島', 'ダート'): 295.7, ('新潟', '芝内'): 358.7, ('新潟', '芝外'): 658.7,
              ('新潟', 'ダート'): 353.9, ('小倉', '芝'): 293.0, ('小倉', 'ダート'): 291.3}


def straight_m(meta):
    v, s = meta['venue'], meta['surface']
    if s == '芝' and v in ('阪神', '京都', '新潟'):
        s = '芝外' if meta['track_code'] in (12, 18) else '芝内'
    return STRAIGHT_M[(v, s)]


def cmd_summary(a):
    """手順2 の確認表 docs/laps-broadcast/<out>（生成物）。各馬の真値（公式の各馬ラップ）が無いレースでの代わりの確認：

    - 先頭の区間：各標識を最初に通過した馬の時刻の差（標識 j−1 → j）と、DB の先頭のハロン（LAP_TIME、公式記録）の差
    - 表示の遅れ：最初に通過した馬の通過時刻 − DB の先頭の累計（JC・CC では全馬共通に 1.2〜1.65 秒）
    - 最後に測れた標識（半数以上の馬が測れた最後の標識）の順位と、DB の 4 角の順位・着順の Kendall τ（参考。地点が違う）
    - 区間の値の範囲：10.0〜14.5 秒の外の区間の数
    """
    import pandas as pd
    from scipy.stats import kendalltau
    rows, lines = [], []
    lead_err_all = []
    for code in a.codes:
        b = json.loads((OUT_DATA / f'{code}.json').read_text(encoding='utf-8'))
        meta = race_meta(code)
        posts = b['posts_from_start_m']
        P, N = len(posts), len(b['horses'])
        cum = list(accumulate(meta['leader_splits_200m']))[:-1]
        firsts = [min((h['passing_sec'][j] for h in b['horses'] if h['passing_sec'][j] is not None), default=None) for j in range(P)]
        counts = [sum(h['passing_sec'][j] is not None for h in b['horses']) for j in range(P)]
        lag = [f - cum[j] if f is not None else None for j, f in enumerate(firsts)]
        lerr = []
        for j in range(1, P):
            if firsts[j] is not None and firsts[j - 1] is not None and counts[j] >= N / 2 and counts[j - 1] >= N / 2:
                lerr.append(firsts[j] - firsts[j - 1] - meta['leader_splits_200m'][j])
        lead_err_all += lerr
        segs = [x for h in b['horses'] for x in h['segments_200m_sec'] if x is not None]
        out_rng = sum(1 for x in segs if not 10.0 <= x <= 14.5)
        jl = max((j for j in range(P) if counts[j] >= N / 2), default=None)
        info = {h['number']: h for h in meta['horses']}
        tau4 = tauf = pm1 = None
        nlast = n4 = 0
        j4 = int(np.argmin([abs(p - (meta['distance'] - straight_m(meta))) for p in posts]))
        m4 = {h['number']: h['passing_sec'][j4] for h in b['horses'] if h['passing_sec'][j4] is not None}
        ks = [n for n in m4 if info[n]['corners'][3]]
        n4 = len(ks)
        if len(ks) >= 3:
            tau4 = kendalltau([m4[n] for n in ks], [info[n]['corners'][3] for n in ks])[0]
            r1 = pd.Series({n: m4[n] for n in ks}).rank()
            r2 = pd.Series({n: info[n]['corners'][3] for n in ks}).rank()
            pm1 = float(((r1 - r2).abs() <= 1).mean())
        if jl is not None:
            ms = {h['number']: h['passing_sec'][jl] for h in b['horses'] if h['passing_sec'][jl] is not None}
            nlast = len(ms)
            kf = [n for n in ms if info[n]['finish']]
            if len(kf) >= 3:
                tauf = kendalltau([ms[n] for n in kf], [info[n]['finish'] for n in kf])[0]
        g = pd.DataFrame(b['gaps'])
        reasons = g.reason.value_counts().to_dict() if len(g) else {}
        lg = [x for x in lag if x is not None]
        rows.append({'race': meta['race'], 'code': code, 'course': meta['course'], 'variant': b.get('layout_variant'), 'runners': N,
                     'posts': P, 'named': sum(1 for c in counts if c), 'thin': b.get('thin_posts_m'), 'cells': P * N,
                     'missing': len(g), 'reasons': reasons, 't0_sd': b['t0']['resid_sd_sec'], 'read_rate': b['read_rate'].get('rate'),
                     'lag_mean': np.mean(lg) if lg else None, 'lag_sd': np.std(lg) if len(lg) > 1 else None,
                     'lead_n': len(lerr), 'lead_mean': np.mean(lerr) if lerr else None, 'lead_sd': np.std(lerr) if len(lerr) > 1 else None,
                     'lead_max': np.abs(lerr).max() if lerr else None, 'segs': len(segs), 'out_range': out_rng,
                     'last_post': posts[jl] if jl is not None else None, 'nlast': nlast, 'post4': posts[j4], 'n4': n4,
                     'tau4': tau4, 'pm1_4': pm1, 'tauf': tauf})
    L = [f'# 模式図ラップ：手順2 の確認表（生成物：`schematic.py summary`、{datetime.now():%Y-%m-%d}）\n',
         '各馬の真値が無いレースの代わりの確認。先頭の区間 = 各標識を最初に通過した馬の時刻の差 − DB の先頭のハロン（公式記録）。'
         '表示の遅れ = 最初に通過した馬の通過時刻 − DB の先頭の累計。τ 4 角 = 直線の入口（距離 − 直線の長さ）に最も近い標識の通過順と DB の 4 角の順位、'
         'τ 着順 = 最後に半数以上を測れた標識の通過順と着順（どちらも地点が少し違うので参考）。\n',
         '| レース | コース | 配置 | 頭数 | 標識 | 名前の付いた標識 | 薄い標識 | 欠け / セル | 欠けの理由 | 読み取り率 | t0 SD | 表示の遅れ 平均（SD） | '
         '先頭の区間 n | 平均 | SD | 最大 | 区間の数 | 範囲外 | 直線の入口の標識（頭数） | τ 4 角 | ±1（4 角） | 最後の標識（頭数） | τ 着順 |',
         '|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|']
    for r in rows:
        L.append(f"| {r['race']} | {r['course']} | {r['variant']} | {r['runners']} | {r['posts']} | {r['named']} | {r['thin'] or '—'} | "
                 f"{r['missing']} / {r['cells']} | {'、'.join(f'{k} {v}' for k, v in r['reasons'].items())} | {r['read_rate']} | {r['t0_sd']} | "
                 f"{fmt(r['lag_mean'])}（{fmt(r['lag_sd'])}） | {r['lead_n']} | {fmt(r['lead_mean'])} | {fmt(r['lead_sd'])} | {fmt(r['lead_max'])} | "
                 f"{r['segs']} | {r['out_range']} | {r['post4']} m（{r['n4']}） | {fmt(r['tau4'])} | {fmt(r['pm1_4'])} | {r['last_post']} m（{r['nlast']}） | {fmt(r['tauf'])} |")
    e = np.array(lead_err_all)
    L.append(f'\n全レースの先頭の区間の誤差：n={len(e)}、平均 {fmt(e.mean())}、SD {fmt(e.std())}、最大 {fmt(np.abs(e).max())} 秒')
    (DOCS / a.out).write_text('\n'.join(L) + '\n', encoding='utf-8')
    pd.to_pickle(rows, work('_eval') / 'summary_rows.pkl')
    print('\n'.join(L))


def fmt(v):
    return '—' if v is None else f'{v:+.3f}' if v < 0 else f'{v:.3f}'


def main():
    p = argparse.ArgumentParser()
    sp = p.add_subparsers(dest='cmd', required=True)
    for name in ('clock', 'templates', 'templates-ref', 'track', 'lines', 'layout'):
        q = sp.add_parser(name)
        q.add_argument('code')
    q = sp.add_parser('assign')
    q.add_argument('code')
    q = sp.add_parser('laps')
    q.add_argument('code')
    q.add_argument('--url', default=None)
    q = sp.add_parser('evaluate')
    q.add_argument('codes', nargs='+')
    q.add_argument('--out', default='validation-tables.md')
    q = sp.add_parser('summary')
    q.add_argument('codes', nargs='+')
    q.add_argument('--out', default='step2-tables.md')
    a = p.parse_args()
    if getattr(a, 'code', None):
        v = set_layout(a.code)
        print(f'{a.code}: 配置 {v["variant"]}')
    {'clock': cmd_clock, 'templates': cmd_templates, 'templates-ref': cmd_templates_ref, 'track': cmd_track,
     'assign': lambda a: assign(a.code), 'lines': cmd_lines, 'layout': lambda a: None,
     'laps': cmd_laps, 'evaluate': cmd_evaluate, 'summary': cmd_summary}[a.cmd](a)


if __name__ == '__main__':
    main()
