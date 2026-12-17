"""Add the five-second establishing shots and new field inset to an approved race."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from film_delivery import (HEIGHT, HOLD, INSET_XYWH, INTRO, RATE, WIDTH,
                           check_images, compose_pair, finish_movies, stream_encoder)


START = INTRO * HOLD
TITLE = 'Hanshin-JF-2026-A'
PAGE = Path(__file__).with_name('index.html')


def timeline(rows, goal):
    """Return the delivery PTS of every distinct pose, including the goal pose."""
    if [r['i'] for r in rows] != list(range(len(rows))):
        raise ValueError('Non-consecutive race pose indices')
    sources = [r['src'] for r in rows]
    if sources != [*range(0, 2 * goal, 2 * HOLD), 2 * goal]:
        raise ValueError('Race timing differs from the 2x source or lacks the finish')
    return [*range(0, START, HOLD), *(START + j // 2 for j in sources)]


def chapters(rows, pts):
    distances = [max(h['at'] for h in row['field']) for row in rows]
    if distances[0] != 0 or distances[-2] >= 1600 or distances[-1] < 1600:
        raise ValueError('Check the start or finish of the 1600 m race')
    markers = {'冒頭': 0, '発走': START}
    for d in (1200, 800, 600, 400, 200, 100):
        pose = next(i for i, at in enumerate(distances) if at >= 1600 - d)
        markers[f'残り{d:,}m'] = pts[INTRO + pose]
    return markers


def check_inputs(root, race):
    if root.resolve() == race.resolve():
        raise ValueError('Use a separate output directory to preserve the approved version')
    info = json.loads((race / 'direction.json').read_bytes())
    data = (race / 'frames.json').read_bytes()
    if (info['race_id'] != '2026121309050411' or info['variant'].split('_')[0] != '展開A'
            or info['size'] != [WIDTH, HEIGHT] or info['speed'] != 2
            or info['source_fps'] != RATE or info['output_fps'] != RATE
            or info['right_inset_xywh'] != INSET_XYWH
            or info['frames_sha256'] != hashlib.sha256(data).hexdigest()):
        raise ValueError('Expected the original Hanshin JF A shooting record and matching poses')
    rows = json.loads(data)
    pts = timeline(rows, info['frame_count'] - 1)
    markers = chapters(rows, pts)
    page = PAGE.read_text(encoding='utf8')
    buttons = re.findall(r'<button data-k="(\d+)">([^<]+)</button>', page)
    if [(s, int(k)) for k, s in buttons] != list(markers.items()):
        raise ValueError(('Player and actual timeline differ', markers))
    for folder, n in ((root / 'intro', INTRO), (race / 'clean', len(rows)), (root / 'inset', len(rows))):
        check_images(folder, 0, n)
    return pts, markers


def layout(root, race, i):
    return compose_pair(root, race, i, waiting_poses=0)


def finish(root, race, ffmpeg):
    pts, markers = check_inputs(root, race)
    total = pts[-1] + 1

    def writer(path):
        # Only the final pose breaks the five-frame cadence.
        expr = f"if(eq(N,{len(pts)-1}),{pts[-1]},{HOLD}*N)"
        return stream_encoder(ffmpeg, path, expr, total, '5', '阪神ジュベナイルフィリーズ 2026 ｜ 事前予想・展開A')

    finish_movies(root, TITLE, pts, lambda i: layout(root, race, i), writer if ffmpeg else None,
                  frame_count=total, launch=START, last_source=2 * (pts[-1] - START),
                  page=PAGE, metadata=dict(chapters=markers))


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    p.add_argument('--race', type=Path, required=True)
    p.add_argument('--ffmpeg', type=Path)
    p.add_argument('--verify-only', action='store_true')
    a = p.parse_args()
    binary = a.ffmpeg or shutil.which('ffmpeg')
    if not a.verify_only and not binary:
        p.error('Set --ffmpeg')
    finish(a.root, a.race, None if a.verify_only else binary)
