"""Check a self-contained Blender asset release. Never builds or approves models."""
import argparse
import hashlib
import json
import math
import re
from datetime import date
from pathlib import Path

LIBRARY = Path(__file__).resolve().parents[2] / "blender" / "library"
WEATHER = LIBRARY.parent / "weather_data"
RENDERER = "Blender 5.3 Cycles"
REPEATING = {"rail", "hedge", "turf", "flowers"}
# Only versions exercised by HorseActor's binding test may enter a shoot.
HORSE_VERSIONS = {"horse": {"v1"}, "hooded": {"v1"}}


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def split_key(key):
    if not re.fullmatch(r"[a-z][a-z0-9_-]*@v[1-9][0-9]*", key):
        raise ValueError(f"{key}: use an explicit id@vN")
    return key.split("@")


def read(path):
    data = json.loads(path.read_bytes())
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected an object")
    return data


def check_asset(root, key):
    folder = root.joinpath(*split_key(key))
    path = folder / "asset.json"
    item = read(path)
    if (item.get("key") != key or item.get("renderer") != RENDERER
            or item.get("collection") != "PS." + key):
        raise ValueError(f"{key}: wrong identity or renderer")
    if type(item.get("objects")) is not int or item["objects"] < 1:
        raise ValueError(f"{key}: invalid object count")
    materials = item.get("materials")
    if not isinstance(materials, list) or not materials or not all(
            isinstance(m, str) and m.strip() for m in materials):
        raise ValueError(f"{key}: missing materials")
    if folder.parent.name in REPEATING or "pitch_m" in item:
        pitch = item.get("pitch_m")
        if type(pitch) not in (float, int) or not math.isfinite(pitch) or pitch <= 0:
            raise ValueError(f"{key}: invalid pitch_m")
    size = item.get("dimensions_m")
    if not isinstance(size, list) or len(size) != 3 or not all(
            type(v) in (float, int) and math.isfinite(v) and v > 0 for v in size):
        raise ValueError(f"{key}: invalid dimensions")
    for name in ("model.blend", "preview.jpg"):
        file = folder / name
        if (path.resolve() != path.absolute() or file.resolve() != file.absolute() or not file.stat().st_size
                or item.get(name) != digest(file)):
            raise ValueError(f"{key}: missing or changed {name}")
    return item


def approval_id(item):
    # Independent of line endings on the artist's PC and the CI machine.
    raw = json.dumps(item, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def check_approval(item, approvals):
    key = item["key"]
    decision = approvals.get(key)
    if not isinstance(decision, dict) or decision.get("digest") != approval_id(item):
        raise ValueError(f"{key}: owner approval missing or stale")
    if not isinstance(decision.get("record"), str) or not decision["record"].strip():
        raise ValueError(f"{key}: missing owner decision record")
    date.fromisoformat(decision.get("date", ""))


def decisions(root):
    approvals = read(root / "approvals.json")
    held = read(root / "holds.json") if (root / "holds.json").exists() else {}
    if approvals.keys() & held.keys():
        raise ValueError("a release cannot be both approved and on hold")
    return approvals, held


def weather_item(root):
    looks = read(root / "looks.json")
    # Hash text without making the release depend on checkout line endings.
    source = (root.parent / "course_weather.py").read_text(encoding="utf-8")
    files = ["rain.f32", "snow.f32", *(f"inspection/{code}.jpg" for code in looks)]
    return {"key": "weather@v1", "renderer": RENDERER, "looks": looks,
            "source": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "files": {name: digest(root / name) for name in files}}


def check_weather(root, code=None):
    item = weather_item(root)
    if code is not None and code not in item["looks"]:
        raise ValueError(f"unknown weather: {code}")
    check_approval(item, read(root / "approval.json"))
    return item


def ready(root, keys):
    if not keys or len(keys) != len(set(keys)):
        raise ValueError("supply a nonempty, unique list of asset versions")
    approvals, held = decisions(root)
    items = {}
    for key in keys:
        if key in held:
            raise ValueError(f"{key}: on hold, see {held[key]['record']}")
        name, version = split_key(key)
        if name in HORSE_VERSIONS and version not in HORSE_VERSIONS[name]:
            raise ValueError(f"{key}: HorseActor has no binding for this version")
        item = check_asset(root, key)
        check_approval(item, approvals)
        items[key] = item
    return items


def check(root):
    approvals, held = decisions(root)
    keys = {f"{p.parent.name}@{p.name}" for p in root.glob("*/*") if p.is_dir()}
    if not keys or (approvals.keys() | held.keys()) - keys:
        raise ValueError("empty inventory or decisions for missing assets")
    for key in sorted(keys):
        item = check_asset(root, key)
        if key in approvals:
            check_approval(item, approvals)
        if key in held:
            check_approval(item, held)
        status = "approved" if key in approvals else "held" if key in held else "candidate"
        print(key, status, approval_id(item))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("ready").add_argument("keys", nargs="+")
    args = parser.parse_args()
    try:
        if args.cmd == "check":
            check(LIBRARY)
            item = check_weather(WEATHER)
            print(item["key"], "approved", approval_id(item), *item["looks"])
        else:
            for key, item in ready(LIBRARY, args.keys).items():
                print(key, approval_id(item))
    except (ValueError, OSError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
