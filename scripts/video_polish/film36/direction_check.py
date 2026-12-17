"""Validate the edited shooting timeline and write both screen-coordinate tracks.

python -B scripts/video_polish/film36/direction_check.py D:/PaddockTests/JF1600 ../work/AS34-courses D:/AS36
"""
import argparse
from hashlib import sha256
from itertools import groupby
import json
from pathlib import Path
import sys

import numpy as np

BASE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(BASE / "scripts/video_polish"))
from check_framing import check

KEY = "hanshin-outer-1600"
RACE = "2026121309050411"
ORDER = list(range(1, 19))
CUTS = [
    ("発馬機を斜め前から捉え、18頭の発走を追う", [1, 7]),
    ("向正面で各枠から内へ寄る馬群を俯瞰する", [7]),
    ("先手を取った7番と内の1番に近づく", [7, 1]),
    ("後方斜め上から馬群の長さを見せる", [7]),
    ("外から隊列を追って先行集団へ振る", [7]),
    ("正面から①⑦⑭の並走を大きく映す", [7, 14, 1]),
    ("コーナーへの進入を前方の高い位置から追う", [7, 14, 1]),
    ("外回りのカーブで並走する3頭を斜め上から捉える", [7, 14, 1]),
    ("7番と内を進む1番を斜め上から捉える", [7, 1]),
    ("俯瞰へ移り、外回りの弧と隊列を見せる", [7]),
    ("第4コーナーへ向けて先頭を前から追う", [7]),
    ("外側から直線へ向かう馬群を追う", [7]),
    ("正面直線へ入る前の先頭に並走する", [7]),
    ("直線入口で先頭と後続との間隔を見せる", [7]),
    ("1番が7番をかわす瞬間を真上に近い角度で追う", [7, 1]),
    ("抜け出した1番を前方から追う", [1, 7]),
    ("後方から直線の全体を見せる", [1]),
    ("残り200mに向けて前から先頭を捉える", [1]),
    ("直線の坂と先頭を追う", [1]),
    ("脚と番号を読み取れる距離で1番に並走する", [1]),
    ("決勝線で先頭馬を待ち、到達の最初のコマまで映す", [1]),
]


def read(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def require(test, *message):
    if not test:
        raise ValueError(message)


def unit(v):
    return v / np.linalg.norm(v)


def project(frame, points):
    eye = np.asarray(frame["eye"])
    forward = unit(np.asarray(frame["target"]) - eye)
    right = unit(np.cross(forward, [0, 1, 0]))
    down = np.cross(forward, right)
    q = (np.asarray(points) - eye) @ np.stack([right, down, forward], axis=-1)
    require(np.isfinite(q).all() and np.min(q[..., 2]) > 0, frame["i"], "behind camera")
    focal = 540 / np.tan(np.radians(frame["fov"]) / 2)
    return q[..., :2] * focal / q[..., 2:] + [960, 540]


def leader(field):
    return max(field, key=lambda h: h["at"])["n"]


def screen_tracks(out, frames):
    rows = []
    height = []
    footprint = []
    for i, frame in enumerate(frames):
        require(frame["i"] == i, "missing frame", i)
        data = frame["field"]
        points = np.array([h["p"] for h in data])
        xy = project(frame, points)
        n = leader(data)
        rows.append(dict(k=i, leader=n, xy=np.round(xy, 6).tolist(), src=frame["src"]))
        # A conservative projection guide, independent of rendering. This cannot
        # replace the matte/wipe or camera-depth check at final compositing.
        torso = project(frame, points + [0, .8, 0])
        top = project(frame, points + [0, 1.75, 0])
        size = xy[:, 1] - top[:, 1]
        height.append([*torso[n-1], top[n-1, 1], xy[n-1, 1]])
        near_x = (torso[:, 0] + .78*size > 1336) & (torso[:, 0] - .78*size < 1896)
        near_y = (xy[:, 1] + .25*size > 808) & (top[:, 1] < 1056)
        if (near_x & near_y).any():
            footprint.append([i, (np.flatnonzero(near_x & near_y)+1).tolist()])
    expanded = [dict(rows[(k*2)//10 if k < 2824 else 565], k=k) for k in range(2825)]
    for path, sample, count in (("composition-566.json", rows, 566),
                                 ("composition.json", expanded, 2825)):
        outside = check(sample, 1920, 1080, count)
        require(not outside, path, outside)
        (out / path).write_text(json.dumps(sample, separators=(",", ":")) + "\n", encoding="utf8")
    h = np.array(height)
    return {
        "pose_count": len(rows), "output_count": len(expanded), "leader_anchor_outside": 0,
        "anchor_reference": "Web p at the centre of the four feet, adjusted vertically onto the panel",
        "torso_x_pixels": [float(h[:, 0].min()), float(h[:, 0].max())],
        "head_to_foot_y_pixels": [float(h[:, 2].min()), float(h[:, 3].max())],
        "projected_guide_over_wipe": footprint,
        "guide_only": "1.75m height approximation. Final visibility also needs the actual rendered matte.",
    }


def check_source(src, sets, out, frames):
    work = src / "work"
    plan = read(work / "complete-plan.json")
    race = plan["race"]
    require(race["id"] == RACE and plan["variant"] == "展開A_7番先頭_ハイ", "plan mismatch")
    require((race["distance"], plan["start"], plan["fps"], plan["speed"]) == (1600, 0, 60, 1),
            "timeline")
    original = read(work / "web.json")
    require(len(original) == plan["end"] + 1, "web.json length")
    route = read(sets / KEY / "route.json")
    source = np.asarray(read(work / "route.json"))[:6401:8]
    points = np.asarray(route["route"])
    err = np.abs(points[:, :3] - source[:, [0, 2, 1]] * [1, -1, 1])
    require(points.shape == (801, 5) and err.max() < 1e-6, "different route")
    crossings = {}
    lead_changes = []
    for j, state in enumerate(original):
        field = state["field"]
        require([h["n"] for h in field] == ORDER, "entry order", j)
        require(abs(state["seconds"] - j/60) < 1e-7, "source time", j)
        for h in field:
            if h["at"] >= race["distance"]:
                crossings.setdefault(h["n"], j)
        if j and leader(field) != leader(original[j-1]["field"]):
            lead_changes.append([j, leader(original[j-1]["field"]), leader(field)])
    require(set(crossings) == set(ORDER) and min(crossings.values()) == plan["goal"] == 5648,
            "finish", crossings)
    indices = [*range(0, plan["goal"], 10), plan["goal"]]
    require(indices == [f["src"] for f in frames], "sampling")
    dy = []
    for i, frame in enumerate(frames):
        previous = original[indices[i]]
        for k in ("seconds", "travel"):
            require(frame[k] == previous[k], "global clock", i, k)
        for a, b in zip(frame["field"], previous["field"], strict=True):
            require(all(a[k] == b[k] for k in b if k != "p"), "motion", i, b["n"])
            require(a["p"][::2] == b["p"][::2], "plan view", i, b["n"])
            dy.append(a["p"][1] - b["p"][1])
    # Confirm the timing of each transition from first distinct leader onwards.
    changes = []
    for f, g in zip(frames, frames[1:]):
        a, b = leader(f["field"]), leader(g["field"])
        if a != b:
            changes.append([g["src"], a, b])
    require(len(changes) == len(lead_changes), "missed change", changes)
    for (j, a, b), (s, x, y) in zip(lead_changes, changes, strict=True):
        require(a == x and b == y and j <= s < j + 10, "first sample", j, s)
    summary = {
        "web_frames": len(original), "all_horses_at_native_rate": len(original) * 18,
        "checked_positions": len(dy), "max_abs_horizontal_delta_m": 0,
        "delta_vertical_m": [min(dy), max(dy)], "route_samples": len(err),
        "max_route_component_error_m": float(err.max()),
        "first_crossing_source_by_number": crossings, "source_lead_changes_including_tie": lead_changes,
        "sampled_lead_changes_including_tie": changes,
        "first_finish_source": min(crossings.values()), "last_finish_source": max(crossings.values()),
        "finish_output": 2824,
    }
    summary.update(screen_tracks(out, frames))
    return plan, summary


def shot_record(src, sets, out, frames, plan, checks):
    work = src / "work"
    race = plan["race"]
    cards = [[h["number"], h["gate"]] for h in race["horses"]]
    settings = read(src / "inputs" / "settings.json")
    weather = settings["source_conditions"]
    calendar = read(BASE / "public/data/race_conditions.json")
    meeting = calendar["races"][RACE]
    require(plan["conditions"] == settings["conditions"] == read(work / "web-plan.json")["conditions"],
            "shooting conditions")
    require(plan["conditions"]["weather"] == weather["weather"] == "cloudy" and
            plan["conditions"]["going"] == weather["going"] == 1 and
            plan["conditions"]["postTime"] == meeting["postTime"] == "15:40" and
            plan["conditions"]["courseDay"] == meeting["meeting"]["courseDay"] == 4 and
            meeting["meeting"]["course"] == "A", "weather source")
    require(meeting.get("weather") in (None, 2) and meeting.get("going") in (None, 1),
            "compare updated official conditions")
    equipment = read(out / "props/equipment.json")
    require(equipment["cards"] == cards and equipment["id"] == RACE and equipment["course"] == KEY,
            "course or gate assignments")
    archive = sets.parent / "AS30-races" / RACE
    approvals = read(BASE / "blender/library/approvals.json")
    models = read(sets / KEY / "set.json")
    release = read(BASE / "blender/ue_review/approvals.json")
    approved = release["courses"][KEY]
    level = read(BASE / "blender/ue_review/levels.json")[KEY]
    require(approved["umap_sha256"] == level["umap_sha256"], "level")
    for k in ("route_sha256", "model_sha256"):
        require(level[k] == models[k] == equipment[k], "course mismatch", k)
    require(digest(sets / KEY / "route.json") == models["route_sha256"], "route revision")
    colours = read(BASE / "blender/race_review/colours.json")[RACE]
    assigned = []
    for entry in equipment["items"]:
        key = entry["source"]
        pack = archive / entry["version"] / "race.json"
        manifest = read(pack)
        binding = manifest["binding"]
        require(manifest["digest"] == entry["version"] and
                binding["race"]["cards"] == cards and binding["race"]["race_id"] == RACE and
                binding["templates"][key] == approvals[key]["digest"], "wrong equipment", key)
        if key.split("@")[0] in colours:
            require(binding["colours"][key] == colours[key.split("@")[0]], "colour", key)
        assigned.append(dict(source=key, role=entry["role"], race_json_sha256=digest(pack),
                             version=manifest["digest"], asset_digest=manifest["assets"][key],
                             mesh=entry["name"]))
    require(set(row["role"] for row in assigned) == {"Banner", "Post", "Gate", "LED"},
            "equipment")
    stock = [name + "@v1" for name in models["assets"]]
    stock.extend(["horse@v1", "hooded@v1", "winter@v1"])
    shots = []
    groups = groupby(frames, key=lambda f: f["cut"])
    for (cut, group), (action, stars) in zip(groups, CUTS, strict=True):
        chunk = list(group)
        left, right = chunk[0]["i"], chunk[-1]["i"] + 1
        require(all(leader(row["field"]) in stars for row in chunk), "leader", cut)
        shots.append(dict(cut=cut, poses=[left, right], output=[left*5, min(2825, right*5)],
                          event=action, focus_horses=stars))
    require([row["cut"] for row in shots] == [*range(10, 27), 1, 2, 3, 4], "cut order")
    return {
        "race_id": RACE, "race": race["name"], "date": race["date"], "variant": plan["variant"],
        "speed": 2, "size": [1920, 1080], "output_fps": 60, "source_fps": 60,
        "pose_count": checks["pose_count"], "frame_count": checks["output_count"],
        "time": "元60fpsを10コマごとに抽出。1姿勢を5コマ保持し、最後の2姿勢は4コマ、1コマ。"
                "最終コマは等速5648で、先頭馬の決勝線への初回到達に一致する。",
        "right_inset_xywh": [1336, 808, 560, 248],
        "input_sha256": {k: digest(work / k) for k in
                         ("complete-plan.json", "web.json", "route.json", "fixedcam.json", "db.json")},
        "frames_sha256": digest(out / "frames.json"),
        "course_key": KEY, "ue_reference": approved, "ue_revision": release["revision"],
        "course": "承認版を撮影用に複製。開催ごとの設備と12月の植栽を適用する。",
        "models": {key: approvals[key] for key in stock}, "equipment": assigned,
        "colours": colours,
        "cast": [{"number": h["number"], "name": h["name"], "gate": h["gate"],
                  "actor": "hooded@v1" if h["blinker"] else "horse@v1",
                  "silks": h["silkLabel"], "coat": db["db_coat"]}
                 for h, db in zip(race["horses"], read(work / "db.json"), strict=True)],
        "local_conditions": meeting, "source_generated_at": calendar["generatedAt"],
        "adopted": plan["conditions"], "source_conditions": weather,
        "conditions_note": "発走前のオーナー提供値を使う。12月12日のローカル記録には天候・馬場状態なし。"
                           "風速と模型の北は保存版の仮定を引き継ぐ。",
        "camera": "WebのY上、メートル単位。垂直画角は度。Blender座標は(x,−z,y)、UEは100(x,z,y)。"
                  "右下の固定図と先頭を考慮して旧版の構図を調整。カット15〜17は①⑦⑭の並走、20・25は①と⑦を追う。",
        "output_directory": str(out.resolve()),
        "intervals": "開始を含み終了を含まない。posesは12姿勢/秒、outputは60fps。",
        "shots": shots,
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("sets", type=Path)
    cli.add_argument("out", type=Path)
    args = cli.parse_args()
    frames = read(args.out / "frames.json")
    plan, checks = check_source(args.source, args.sets, args.out, frames)
    ticket = shot_record(args.source, args.sets, args.out, frames, plan, checks)
    save(args.out / "direction-checks.json", checks)
    save(args.out / "direction.json", ticket)
    print(f'{len(ticket["shots"])} shots, {len(ticket["cast"])} entries, '
          f'{checks["checked_positions"]} positions, '
          f'{checks["pose_count"]} poses, {checks["output_count"]} frames, '
          f'finish {checks["first_finish_source"]}→{checks["finish_output"]}, '
          f'projected leader anchors outside={checks["leader_anchor_outside"]}')


if __name__ == "__main__":
    main()
