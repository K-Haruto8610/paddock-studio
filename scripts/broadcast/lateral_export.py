"""Attach relative lateral observations at each crossing. Never used for forecasting."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from lateral import lateral_frame, MIN_SCORE, sc


def attach(race):
    code = race["race_code"]
    if not (sc.work(code)/"detections.csv.gz").is_file():
        return False
    d, _, meta, _, fps = lateral_frame(code)
    if int(meta["track_code"]) == 10:
        return False  # no turn convention on a straight course
    d = d[(d.dir != 0) & ~d.pinned].sort_values("score").drop_duplicates(["frame","number"],keep="last")
    d["rank"] = d.groupby("frame").out_px.rank(method="min")
    d["count"] = d.groupby("frame").number.transform("size")
    start = race["t0"]["t0_video_sec"]
    for horse in race["horses"]:
        obs = d[d.number == horse["number"]].sort_values("frame").set_index("frame")
        values = []
        for t in horse["passing_sec"]:
            frame = None if t is None else round((start+t)*fps)
            if frame is None or frame not in obs.index or obs.at[frame,"count"] < 2:
                values.append(None)
                continue
            r = obs.loc[frame]
            values.append([float(r.out_px), int(r["rank"]), int(r["count"])])
        horse["lateral"] = values
    race["lateral_method"] = dict(version=1, columns=["out_px","rank_from_inside","visible_count"],
        positive="outside relative to frame median",ties="min",min_score=MIN_SCORE,
        frame="nearest crossing frame; no delay correction",resolution="relative pixels only; exclude pinned; frontal views less reliable")
    return True


if __name__ == "__main__":
    for path in sorted(sc.OUT_DATA.glob("20*.json")):
        race = json.loads(path.read_text(encoding="utf8"))
        if race.get("lateral_method",{}).get("version")==1:
            continue
        if not attach(race):
            print("skip",path.stem)
            continue
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(race,ensure_ascii=False,indent=1,allow_nan=False),encoding="utf8")
        tmp.replace(path)
        print(path.stem)
