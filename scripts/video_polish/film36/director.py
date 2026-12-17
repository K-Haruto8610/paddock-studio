"""Prepare the Hanshin JF A projection from the saved replay and the approved course.

Run from the repository root with Blender -b --factory-startup --python-exit-code 1
-P scripts/video_polish/film36/director.py -- D:/PaddockTests/JF1600/work
../work/AS34-courses D:/AS36

Web coordinates are in metres, Y up. In Blender the same point is (x, -z, y).
The two engines read one shared frame list. The route and field never depend on
rendered pixels. Validate the retained frames with direction_check.py.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "blender"))
from course_link import link_course


# Move a tracking rig parallel to its image plane, then set the optical zoom.
# Offsets refer to the 1920x1080 output sensor. Positive Y moves the subject down.
# 10–26 and 1–4 are the retained shot identifiers, in playback order.
FRAMING = {
    10: (0, 0, 1.),
    11: (-225, -25, .97),
    12: (0, 0, 1.),
    13: (0, -42, 1.),
    14: (-30, -100, 1.),
    15: (-50, -153, .91),
    16: (40, -45, 1.),
    17: (-285, -90, .96),
    18: (0, 0, 1.),
    19: (65, 0, .96),
    20: (-310, -18, .94),
    21: (85, -28, .96),
    22: (0, -135, .91),
    23: (55, -76, .96),
    24: (0, 0, 1.),
    25: (-200, -5, .93),
    26: (-75, -16, .91),
    1: (140, -35, .89),
    2: (60, -110, .98),
    3: (-42, -175, .89),
    4: (0, 0, 1.),
}
# These three shots originally tracked only the middle or the rear of the field.
# Instead, frame the two horses contesting the lead. Values are the weight of
# saddle no. 1 relative to no. 7, then the forward/outward/vertical dolly offsets.
DUEL = {
    17: (.50, 10., 20., 7.),
    20: (.25, 20., 24., 14.),
    25: (.75, 24., 10., 10.),
}


def normalize(v):
    return v / np.linalg.norm(v)


def adjust(frame):
    cut = frame["cut"]
    eye = np.asarray(frame["eye"])
    aim = np.asarray(frame["target"])
    if cut in DUEL:
        t, ahead, offset, height = DUEL[cut]
        duo = np.asarray([frame["field"][k]["p"] for k in (0, 6)])
        aim = t * duo[0] + (1-t) * duo[1] + [0, .85, 0]
        q = frame["field"][6]["q"]
        angle = np.arctan2(2*q[1]*q[3], 1-2*q[1]**2)
        run = np.array([np.cos(angle), 0, -np.sin(angle)])
        out = np.array([run[2], 0, -run[0]])
        eye = aim + ahead*run + offset*out + np.array([0, height, 0])
    delta = aim - eye
    front = normalize(delta)
    right = normalize(np.cross(front, [0, 1, 0]))
    down = np.cross(front, right)
    dx, dy, zoom = FRAMING[cut]
    half = np.tan(np.radians(frame["fov"]) / 2) / zoom
    shift = -(dx*right + dy*down) * np.linalg.norm(delta) * half / 540.
    frame.update(eye=(eye+shift).tolist(), target=(aim+shift).tolist(),
                 fov=float(np.degrees(2*np.arctan(half))), focus=float(np.linalg.norm(delta)))


def conform(course, horse):
    # Sample at the exact source X and Z, not interpolated XY from a rounded
    # 2m route sample. Retain the source hoof clearance above the fabric.
    x, y, z = horse["p"]
    hit, _, _, _ = course._road.ray_cast((x, -z, y+100), (0, 0, -1))
    if hit is None:
        raise ValueError(("road surface missing", horse))
    return dict(horse, p=[x, hit.z + .02, z])


# The three abreast approach the bend only about a metre apart. Orbit the
# original rig around no. 7, preserving the focal distance and the angle of
# view. Values are the pose interval [start, stop), then azimuth, elevation
# and lead placement relative to the optical centre, in pixels.
PARALLEL = {
    15: (148, 175, (10, 29, -190, 60), (3, 15, -55, 50)),
    16: (175, 210, (1, 33, -125, 180), (11, 24, -210, 155)),
    17: (210, 238, (60, 71, -200, 41), (21, 56, -116, 77)),
}


def separate_front_row(frame):
    start, stop, first, last = PARALLEL[frame["cut"]]
    if not start <= frame["i"] < stop:
        raise ValueError(("parallel lead interval", frame["i"]))
    w = (frame["i"] - start) / (stop - start - 1)
    w = w*w*(3-2*w)
    az, elev, dx, dy = np.array(first)*(1-w) + np.array(last)*w
    a, b = np.radians([az, elev])
    lead = frame["field"][6]
    q = lead["q"]
    yaw = np.arctan2(2*q[1]*q[3], 1-2*q[1]**2)
    run = np.array([np.cos(yaw), 0, -np.sin(yaw)])
    side = np.array([run[2], 0, -run[0]])
    up = np.array([0, 1, 0])
    front = -(np.cos(b)*(np.cos(a)*run + np.sin(a)*side) + np.sin(b)*up)
    right = normalize(np.cross(front, up))
    down = np.cross(front, right)
    focus = frame["focus"]
    shift = (dx*right + dy*down)*focus/540*np.tan(np.radians(frame["fov"])/2)
    center = np.array(lead["p"]) + up*.84 - shift
    frame.update(eye=(center - front*focus).tolist(), target=center.tolist())


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("sets", type=Path)
    cli.add_argument("out", type=Path)
    args = cli.parse_args(sys.argv[sys.argv.index("--")+1:])
    plan = json.loads((args.source / "complete-plan.json").read_bytes())
    web = json.loads((args.source / "web.json").read_bytes())
    cams = json.loads((args.source / "fixedcam.json").read_bytes())
    if (plan["race"]["id"] != "2026121309050411" or plan["variant"] != "展開A_7番先頭_ハイ"
            or plan["fps"] != 60 or plan["speed"] != 1 or plan["goal"] != 5648
            or not len(web) == len(cams) == plan["end"] + 1):
        raise ValueError("Use the saved JF A 60fps full-length plan and fixed camera track")
    course = link_course(args.sets, "hanshin-outer-1600")
    frames, delta = [], []
    # 2x, twelve photographed poses per delivered second. The short last
    # interval includes precisely the leader's first finish-line frame.
    for i, src in enumerate([*range(0, plan["goal"], 10), plan["goal"]]):
        old = web[src]
        if [h["n"] for h in old["field"]] != list(range(1, 19)):
            raise ValueError(("entry order", src))
        horses = [conform(course, h) for h in old["field"]]
        delta.extend(a["p"][1] - b["p"][1] for a, b in zip(horses, old["field"], strict=True))
        frame = dict(old, **cams[src], i=i, src=src, field=horses)
        adjust(frame)
        if frame["cut"] in PARALLEL:
            separate_front_row(frame)
        frames.append(frame)
    args.out.mkdir(parents=True, exist_ok=True)
    path = args.out / "frames.json"
    data = json.dumps(frames, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("Different timeline exists. Supply an unused output directory.")
    else:
        path.write_bytes(data)
    print("frames", len(frames), "delta", min(delta), max(delta))


if __name__ == "__main__":
    main()
