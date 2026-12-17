"""Compose, encode and verify the inset and clean versions of a race film."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

import cv2 as cv
import numpy as np

from field_inset import W, H, PAD


WIDTH, HEIGHT = 1920, 1080
RATE, POSE_RATE = 60, 12
HOLD = RATE // POSE_RATE
INTRO = 5 * POSE_RATE
LEFT, TOP = WIDTH - PAD - W, HEIGHT - PAD - H
INSET = np.s_[TOP:TOP + H, LEFT:LEFT + W]
INSET_XYWH = [LEFT, TOP, W, H]


def check_images(folder, first, stop):
    names = sorted(p.name for p in folder.glob('[0-9][0-9][0-9][0-9].png'))
    if names != [f'{i:04}.png' for i in range(first, stop)]:
        raise ValueError(f'Expected images {first} to {stop - 1} in {folder}')


def compose_pair(root, race, i, waiting_poses):
    """Return (with inset, clean). Waiting poses share the race image numbering."""
    path = root / 'intro' / f'{i:04}.png' if i < INTRO else race / 'clean' / f'{i-INTRO:04}.png'
    clean = cv.imread(str(path))
    if clean is None or clean.shape != (HEIGHT, WIDTH, 3):
        raise ValueError(path)
    if i < INTRO + waiting_poses:
        return clean, clean
    path = root / 'inset' / path.name
    marker = cv.imread(str(path), cv.IMREAD_UNCHANGED)
    if marker is None or marker.shape != (H, W, 4) or not marker[:, :, 3].any():
        raise ValueError(path)
    alpha = marker[:, :, 3].astype('f') / 255
    program = clean.copy()
    program[INSET] = cv.blendLinear(clean[INSET], marker[:, :, :3], 1 - alpha, alpha)
    return program, clean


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
           '-movflags', '+faststart', '-metadata', 'title=' + title,
           str(path)]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE)


def sample(img):
    return (cv.resize(img, (240, 135), interpolation=cv.INTER_AREA),
            cv.resize(img[INSET], (140, 62), interpolation=cv.INTER_AREA))


def streams(pts, paths, read_pair, open_writer):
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


def verify_stream(path, pts, refs, frame_count, launch, last_source):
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


def finish_movies(root, basename, pts, read_pair, open_writer, *, frame_count, launch,
                  last_source, page: Path | str, metadata):
    """Verify both streams before replacing either movie. A missing writer means verify only."""
    cv.setNumThreads(1)
    paths = [root / (basename + suffix) for suffix in ('.mp4', '-clean.mp4')]
    working = [p.with_suffix('.partial.mp4') for p in paths] if open_writer else paths
    refs = streams(pts, working, read_pair, open_writer)

    def verify(path, buf):
        return verify_stream(path, pts, buf, frame_count, launch, last_source)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(verify, working, refs))
    report = {}
    for path, (checked, _) in zip(paths, results, strict=True):
        report[path.name] = dict(checked, **metadata)
        print(path.name, report[path.name], flush=True)

    index = root / 'index.html'
    if open_writer:
        if not cv.imwrite(str(root / 'poster.jpg'), results[0][1], [cv.IMWRITE_JPEG_QUALITY, 96]):
            raise OSError('Cannot save the opening poster')
        # Static pages retain their original bytes. Generated pages use native newlines.
        if isinstance(page, Path):
            shutil.copyfile(page, index)
        else:
            index.write_text(page, encoding='utf8')
        for src, dest in zip(working, paths, strict=True):
            src.replace(dest)
    else:
        expected = page.read_text(encoding='utf8') if isinstance(page, Path) else page
        if index.read_text(encoding='utf8') != expected:
            raise ValueError('Different player page')
    (root / 'playback.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
