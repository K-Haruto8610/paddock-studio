"""Issue #28, 2026-12-16. Recheck the four saved Sprinters S films without rendering.

Port of D:/PaddockTests/SPR1200/recheck.py (original in reference/recheck.py.txt).
Only the input checks and camera projection from sprmix.py are needed here.
See docs/video-polish.md for input layout, source hashes and verification limits.
"""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import cv2 as cv
import numpy as np

# These values identify this particular production, not defaults for new races.
FORMS = ("normal", "A", "B", "C")
RACE = "2026092706040911"
HORSES, FPS, SPEED, GOAL = 16, 60, 2, 4236
FRAMES = GOAL // SPEED + 1
CUTS = (0, 600, 1200, FRAMES - 1)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    try:
        return json.loads(path.read_bytes())
    except ValueError as exc:
        raise ValueError(f"{path}: {exc}") from exc


def check_inputs(form, audit, plan, saved, coords, ids):
    require(audit["form"] == form and audit["frames"] == FRAMES and audit["fps"] == FPS
            and audit["speed"] == SPEED and audit["sourceEnd"] == GOAL, "audit timeline or form")
    require(audit["overlap"] == [], "audit overlap")
    require(plan["race"]["id"] == saved["race"] == coords["race"] == RACE, "race")
    require(plan["variant"] == saved["scenario"] == coords["scenario"], "scenario")
    require(plan["plan"] and plan["plan"] == saved["plan"], "plan.json vs complete-plan.json")
    require(plan["source"]["paceSha256"] == saved["paceSha256"] == coords["paceSha256"],
            "paceSha256")
    require(plan["start"] == 0 and plan["goal"] == coords["goalFrame"] == GOAL
            and plan["speed"] == coords["speed"] == 1 and plan["fps"] == coords["fps"] == FPS,
            "source timeline")
    require(len(ids) == len(plan["race"]["horses"]) == HORSES, "identity count")
    for n, (ref, horse) in enumerate(zip(ids, plan["race"]["horses"], strict=True), 1):
        require(ref["number"] == n and all(ref[key] for key in ("name", "ownerCode", "silkLabel")),
                f"identity.json horse {n}")
        for key, value in ref.items():
            require(horse[key] == value, f"horse {n} {key}: {horse[key]!r} != {value!r}")


def check_coords(coords, web, expected):
    require(len(coords["frames"]) == len(web) == expected == coords["lastFrame"] + 1 > GOAL,
            "source frame count")
    for k, (frame, src) in enumerate(zip(coords["frames"], web, strict=True)):
        require(frame["frame"] == k and len(frame["field"]) == len(src["field"]) == HORSES,
                f"source frame {k}: index or horse count")
        for n, (h, j) in enumerate(zip(frame["field"], src["field"], strict=True), 1):
            require(h["n"] == j["n"] == n, f"source frame {k}: horse {n}")
            for key in ("at", "gap", "lane"):
                if not math.isfinite(h[key]) or h[key] != j[key]:
                    raise ValueError(f"source frame {k}, horse {n}, {key}: {h[key]} != {j[key]}")


def pose_ranges(poses):
    require(len(poses) == FRAMES and all(len(row) == HORSES for row in poses), "poses shape")
    ranges = []
    for n, track in enumerate(zip(*poses, strict=True), 1):
        ticks = np.array([p["pose"] for p in track])
        updates = ticks == np.arange(FRAMES)
        require(ticks.dtype.kind in "iu" and ticks[0] == 0 and
                np.array_equal(ticks, np.maximum.accumulate(np.where(updates, ticks, -1))),
                f"horse {n}: pose index")
        counts = np.convolve(updates, np.ones(FPS, int), "valid")
        lo, hi = int(counts.min()), int(counts.max())
        require(10 <= lo <= hi <= 12, f"horse {n}: {lo}..{hi} pose changes per {FPS} frames")
        ranges.append([lo, hi])
    return ranges


def project(camera, field):
    # Preserve sprmix.camera's operation order for exact float64 equality.
    direction = np.array(camera["dir"], dtype=float)
    direction /= np.linalg.norm(direction)
    right = np.cross(direction, camera["up"])
    right /= np.linalg.norm(right)
    down = np.cross(direction, right)
    matrix = np.stack((right, down, direction), axis=1)
    lens = 540 / math.tan(math.radians(camera["fov"] / 2))
    points = np.array([h["p"] for h in field])
    v = (points - camera["eye"]) @ matrix
    return v[..., :2] * lens / np.maximum(.01, v[..., 2:]) + [960, 540]


def check_frame(k, camera, field, poses, row, render, shadow):
    require(camera["k"] == row["k"] == k and camera["source"] == SPEED * k, f"frame {k}: time")
    require(render == shadow and render[3][1] == [], f"frame {k}: render/shadow or collisions")
    require(len(render[2]) == len(field) == len(poses) == HORSES, f"frame {k}: horse count")
    leader = min(field, key=lambda h: h["gap"])["n"]
    require(row["hit"] == 0 and row["leader"] == leader, f"frame {k}: overlap or leader")
    for n, (horse, src, pose) in enumerate(zip(render[2], field, poses, strict=True), 1):
        x, y, z = src["p"]
        require(src["n"] == pose["n"] == n and horse[3] == pose["phase"]
                and np.array_equal(np.float32([x, -z, y]), horse[0]),
                f"frame {k}, horse {n}: number, phase or position")
    require(np.array_equal(project(camera, field), row["xy"]), f"frame {k}: projection")
    return leader


def check_hash(path, expected):
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    require(actual == expected, f"{path}: SHA-256 {actual} != {expected}")


def decode(path):
    video = cv.VideoCapture(str(path))
    cuts = []
    try:
        require(video.isOpened() and video.get(cv.CAP_PROP_FPS) == FPS
                and video.get(cv.CAP_PROP_FRAME_COUNT) == FRAMES, f"{path}: metadata")
        for k in range(FRAMES):
            ok, image = video.read()
            require(ok and image.shape == (1080, 1920, 3), f"{path}: decode frame {k}")
            if k in CUTS:
                cuts.append(cv.resize(image, (512, 288), interpolation=cv.INTER_AREA))
        require(not video.read()[0], f"{path}: trailing frames")
    finally:
        video.release()
    sheet = np.vstack([np.hstack(cuts[:2]), np.hstack(cuts[2:])])
    ok, jpeg = cv.imencode(".jpg", sheet)
    require(ok and jpeg.size, f"{path}: review JPEG")
    return jpeg.tobytes()


def recheck(form, work, records, ids):
    w, out = work / form, records / form
    audit = read(out / "polish-check/audit.json")
    coords = read(out / "coords.json")
    plan = read(w / "complete-plan.json")
    check_inputs(form, audit, plan, read(out / "plan.json"), coords, ids)
    web = read(w / "web.json")
    check_coords(coords, web, audit["inputs"]["frames"])
    cameras, poses, rows = (read(w / name) for name in
                            ("web-camera.json", "poses.json", "composition.json"))
    require(len(cameras) == len(rows) == FRAMES, "camera/composition frame count")
    ranges = pose_ranges(poses)
    require(ranges == audit["inputs"]["poses"], "audit pose ranges")
    leaders = []
    for k, (cam, pose, row) in enumerate(zip(cameras, poses, rows, strict=True)):
        name = f"{k:04}.json"
        leader = check_frame(k, cam, web[SPEED * k]["field"], pose, row,
                             read(w / "render" / name), read(w / "shadow" / name))
        if not leaders or leaders[-1][1] != leader:
            leaders.append([k, leader])
    require(leaders == audit["inputs"]["leaders"], f"leaders: {leaders} != {audit['inputs']['leaders']}")
    movies = list(out.glob("*-polish.mp4"))
    require(len(movies) == 1, f"{out}: expected one *-polish.mp4, found {len(movies)}")
    path = movies[0]
    check_hash(path, audit["sha256"])
    check_hash(w / (path.stem + "-clean.mp4"), audit["cleanSha256"])
    result = dict(form=form, frames=len(rows), sourceFrames=len(web), horses=HORSES,
                  poseRange=[min(r[0] for r in ranges), max(r[1] for r in ranges)],
                  leaders=leaders, sha256=audit["sha256"], cleanSha256=audit["cleanSha256"])
    return result, decode(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, type=Path, help="SPR1200/work (incl. fabric)")
    parser.add_argument("--records", required=True, type=Path, help="regen-20261216")
    parser.add_argument("--review-dir", type=Path, help="save JPEG sheets in a NEW directory")
    parser.add_argument("forms", nargs="+", choices=FORMS, help="all four forms, exactly once")
    args = parser.parse_args()
    if sorted(args.forms) != sorted(FORMS):
        parser.error("specify normal A B C exactly once each")
    ids = read(args.work / "fabric/identity.json")
    results, sheets = [], {}
    for form in args.forms:
        try:
            result, sheets[form] = recheck(form, args.work, args.records, ids)
        except (OSError, ValueError, KeyError, IndexError, TypeError, ArithmeticError, cv.error) as exc:
            raise ValueError(f"{form}: {exc}") from exc
        results.append(result)
    if args.review_dir:
        args.review_dir.mkdir()
        for form, data in sheets.items():
            with (args.review_dir / f"review-{form}.jpg").open("xb") as stream:
                stream.write(data)
    print(json.dumps(results))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as error:
        sys.exit(f"recheck failed: {error}")
