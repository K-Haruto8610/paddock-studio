"""Add the five-second establishing shots and new field inset to an approved race."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

import cv2 as cv
import numpy as np


WIDTH, HEIGHT = 1920, 1080
RATE, POSE_RATE = 60, 12
HOLD = RATE // POSE_RATE
INTRO = 5 * POSE_RATE
START = INTRO * HOLD
INSET = np.s_[808:1056, 1336:1896]
TITLE = 'Hanshin-JF-2026-A'
MOVIES = (TITLE + '.mp4', TITLE + '-clean.mp4')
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
            or info['right_inset_xywh'] != [1336, 808, 560, 248]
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
        if sorted(p.name for p in folder.glob('[0-9][0-9][0-9][0-9].png')) != [f'{i:04}.png' for i in range(n)]:
            raise ValueError(f'Expected {n} numbered images in {folder}')
    return pts, markers


def layout(root, race, i):
    path = root / 'intro' / f'{i:04}.png' if i < INTRO else race / 'clean' / f'{i-INTRO:04}.png'
    clean = cv.imread(str(path))
    if clean is None or clean.shape != (HEIGHT, WIDTH, 3):
        raise ValueError(path)
    if i < INTRO:
        return clean, clean
    path = root / 'inset' / path.name
    marker = cv.imread(str(path), cv.IMREAD_UNCHANGED)
    if marker is None or marker.shape != (248, 560, 4) or not marker[:, :, 3].any():
        raise ValueError(path)
    alpha = marker[:, :, 3].astype('f') / 255
    program = clean.copy()
    program[INSET] = cv.blendLinear(clean[INSET], marker[:, :, :3], 1 - alpha, alpha)
    return program, clean


def encoder(ffmpeg, path, pts):
    # Only the final pose breaks the 5-frame cadence inherited from the race plate.
    expr = f"if(eq(N,{len(pts)-1}),{pts[-1]},{HOLD}*N)"
    return stream_encoder(ffmpeg,path,expr,pts[-1]+1,'5','阪神ジュベナイルフィリーズ 2026 ｜ 事前予想・展開A')


def stream_encoder(ffmpeg, path, expression, frame_count, keys, title):
    filt = ('scale=out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int,format=yuv420p,'
            f"settb=expr=1/{RATE},setpts='{expression}',"
            f'fps=fps={RATE}:round=near')
    cmd = [str(ffmpeg), '-hide_banner', '-loglevel', 'error', '-nostdin', '-y',
           '-f', 'rawvideo', '-framerate', str(POSE_RATE), '-pixel_format', 'bgr24',
           '-video_size', f'{WIDTH}x{HEIGHT}', '-i', 'pipe:0', '-an', '-filter_threads', '2',
           '-vf', filt, '-frames:v', str(frame_count), '-c:v', 'libx264', '-preset', 'veryfast',
           '-crf', '15', '-threads', '6', '-g', '120', '-force_key_frames', keys,
           '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
           '-movflags', '+faststart', '-metadata', 'title='+title,
           str(path)]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


def sample(img):
    return (cv.resize(img, (240, 135), interpolation=cv.INTER_AREA),
            cv.resize(img[INSET], (140, 62), interpolation=cv.INTER_AREA))


def prepare(root, race, pts, ffmpeg, paths):
    return streams(pts,paths,lambda i:layout(root,race,i),
                   (lambda path:encoder(ffmpeg,path,pts)) if ffmpeg else None)


def streams(pts,paths,read_pair,open_writer):
    """Read each original PNG once and retain the two sets of verification thumbnails."""
    refs = [[], []]
    writers = []
    started = time.monotonic()
    try:
        if open_writer:
            for path in paths:
                writers.append(open_writer(path))
        with ThreadPoolExecutor(max_workers=3) as pool:
            images = pool.map(read_pair, range(len(pts)), buffersize=4)
            for i, pair in enumerate(images):
                for writer, img in zip(writers, pair):
                    writer.stdin.write(memoryview(img))
                for target, img in zip(refs, pair, strict=True):
                    target.append(sample(img))
                if i % 50 == 0 or i + 1 == len(pts):
                    print('Poses', i + 1, '/', len(pts), round(time.monotonic() - started, 2), flush=True)
        for writer in writers:
            writer.stdin.close()
        for writer, path in zip(writers, paths):
            if writer.wait():
                raise RuntimeError(path)
    finally:
        for writer in writers:
            if writer.poll() is None:
                writer.terminate()
                writer.wait()
    return refs


def verify(path, pts, refs):
    return verify_stream(path,pts,refs,pts[-1]+1,START,2*(pts[-1]-START))


def verify_stream(path,pts,refs,frame_count,launch,last_source):
    cap = cv.VideoCapture(str(path), cv.CAP_FFMPEG, [cv.CAP_PROP_N_THREADS, 4])
    errors = []
    pose = 0
    try:
        if not cap.isOpened() or cap.get(cv.CAP_PROP_FPS) != RATE:
            raise ValueError(path)
        for k in range(frame_count):
            if pose + 1 < len(pts) and k == pts[pose + 1]:
                pose += 1
            ok, img = cap.read()
            if (not ok or img.shape != (HEIGHT, WIDTH, 3)
                    or cap.get(cv.CAP_PROP_PTS) != k
                    or abs(cap.get(cv.CAP_PROP_POS_MSEC) - 1000 * k / RATE) > 0.01):
                raise ValueError((path, k, 'Invalid frame or presentation time'))
            if not k:
                poster = img
            err = max(float(cv.absdiff(a, b).mean()) for a, b in zip(sample(img), refs[pose], strict=True))
            if err > 6:
                raise ValueError((path, k, 'Unexpected content', err))
            errors.append(err)
        if cap.read()[0]:
            raise ValueError((path, 'Additional video frame'))
    finally:
        cap.release()
    with path.open('rb') as fp:
        sha = hashlib.file_digest(fp, 'sha256').hexdigest()
    report = dict(sha256=sha, bytes=path.stat().st_size, frames=len(errors), poses=len(pts),
                  intro_poses=INTRO, start_frame=launch, race_frames=len(errors)-launch,
                  rate=RATE, seconds=len(errors)/RATE, final_src=last_source,
                  pts_checked=len(errors), peak_error=[max(errors), int(np.argmax(errors))],
                  mean_error=float(np.mean(errors)))
    return report, poster


def finish(root, race, ffmpeg):
    cv.setNumThreads(1)
    pts, markers = check_inputs(root, race)
    paths = [root / name for name in MOVIES]
    working = [p.with_suffix('.partial.mp4') for p in paths] if ffmpeg else paths
    refs = prepare(root, race, pts, ffmpeg, working)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda path, buf: verify(path, pts, buf), working, refs))
    report = {}
    for name, (checked, _) in zip(MOVIES, results, strict=True):
        report[name] = dict(checked, chapters=markers)
        print(name, report[name], flush=True)
    if ffmpeg:
        if not cv.imwrite(str(root / 'poster.jpg'), results[0][1], [cv.IMWRITE_JPEG_QUALITY, 96]):
            raise OSError('Cannot save the opening poster')
        shutil.copyfile(PAGE, root / 'index.html')
        for src, dest in zip(working, paths, strict=True):
            src.replace(dest)
    elif PAGE.read_text(encoding='utf8') != (root / 'index.html').read_text(encoding='utf8'):
        raise ValueError('Different player page')
    (root / 'playback.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf8')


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
