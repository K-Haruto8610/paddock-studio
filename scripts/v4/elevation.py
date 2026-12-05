"""v4：コースの高低（docs/race-simulator-v4-design.md 6.1 の可用表と座標の変換）。読み取りだけ。

  python -I scripts/v4/elevation.py     -> 可用表と座標の変換の検査を表示

出所は app/courseData.ts の COURSE_DATA[venue].profiles[kind]：（ゴールまでの残り距離 m、相対の高さ m）の折れ線で、JRA の
高低断面図から読み取ったもの。ゴールを 0 とした座標なので、アプリと同じ規則（app/trackGeometry.ts の
height(distance) = profile(lap − mod(distance, lap))）でレース上の位置（スタートからの距離 x）に直す：
    残り距離 r(x) = mod(D − x, lap)、 高さ h(x) = profile(r(x))（折れ線の線形補間）
引込線の発走と内→外・外→内の周回は、v3 S0（courses.race_course）と同じく最終周のコースで近似する。アプリは外回りの高さを
内回りの高さと混ぜて描くが（描画の都合）、ここでは各コースの断面図をそのまま使う。
可用でない組み合わせ（6.1 の表の「未取得」と直線コース）は勾配を NaN にし、可用フラグ 0 とする（「平坦」とは区別する）。
"""
import json
import re
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import courses as cs  # noqa: E402

ROOT = HERE.parents[1]


@lru_cache(maxsize=None)
def profiles():
    """{(venue 'NN', kind): (r array, h array)}：kind は courses.kind_of の名前（turf / outer / dirt）。"""
    s = (ROOT / 'app' / 'courseData.ts').read_text(encoding='utf-8')
    m = re.search(r'export const COURSE_DATA[^=]*=(\{.*\});?\s*$', s, re.S)
    data = json.loads(m.group(1).rstrip(';'))
    out = {}
    for v, d in data.items():
        for kind, pts in d.get('profiles', {}).items():
            a = np.array(pts, float)
            out[(v, kind)] = (a[:, 0], a[:, 1])
    return out


def available(venue, kind):
    return (f'{int(venue):02d}', kind) in profiles()


def heights(venue, kind, distance, x):
    """スタートからの距離 x（配列）での高さ（m）。可用でなければ NaN。"""
    key = (f'{int(venue):02d}', kind)
    x = np.asarray(x, float)
    if key not in profiles():
        return np.full(x.shape, np.nan)
    r, h = profiles()[key]
    lap = r[-1]
    rem = np.mod(distance - x, lap)
    return np.interp(rem, r, h)


def mean_gradient(venue, track, distance, x0, x1):
    """区間 [x0, x1] の平均勾配（(h(x1) − h(x0)) / (x1 − x0)、m/m）と可用フラグ。"""
    kind = cs.kind_of(venue, track)
    if kind == 'straight' or not available(venue, kind):
        return np.full(np.shape(x0), np.nan), 0
    h0 = heights(venue, kind, distance, x0)
    h1 = heights(venue, kind, distance, x1)
    return (h1 - h0) / (np.asarray(x1, float) - np.asarray(x0, float)), 1


def check():
    """ゴールを 0 とした座標での照合：変換後の高さが、断面図の各点（残り距離 r）で h(D − r) = profile(r) になるか
    （複数の距離 D、1 周を超える D を含む）。あわせて最後の 600m の上り・下りの量を表示する（断面図との目視の照合用）。"""
    rows, ok = [], True
    for (v, kind), (r, h) in sorted(profiles().items()):
        lap = r[-1]
        for D in (1200.0, 1600.0, 2000.0, 2400.0, 3000.0, 3600.0):
            knots = r[r < min(lap, D)]
            got = heights(v, kind, D, D - knots)
            ok &= bool(np.allclose(got, np.interp(knots, r, h)))
        x = np.linspace(0, 600, 601)
        last = heights(v, kind, 2000.0, 2000.0 - 600 + x)
        rows.append((v, kind, lap, float(last[-1] - last[0]), float(np.max(last) - np.min(last)), cs.SPECS[v][kind][0]))
    return ok, rows


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    ok, rows = check()
    print('変換の照合（h(D − r) = profile(r)）:', 'OK' if ok else 'NG')
    print('場 コース 周長(断面図) 周長(courses.SPECS) 最後の600mの高低差(終点−始点) 最後の600mの最高−最低')
    for v, kind, lap, net, span, spec in rows:
        print(f'{v} {cs.SPECS[v]["name"]} {kind:5s} {lap:7.1f} {spec:7.1f} {net:+6.2f} m {span:5.2f} m')
    have = {(v, k) for v, k in profiles()}
    print('可用:', sorted(have))
