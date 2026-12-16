"""Check a self-contained Blender asset release. Never builds or approves models."""
import argparse
import hashlib
import json
import math
import re
from datetime import date
from pathlib import Path

LIBRARY = Path(__file__).resolve().parents[2] / "blender" / "library"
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


def ready(root, keys):
    if not keys or len(keys) != len(set(keys)):
        raise ValueError("supply a nonempty, unique list of asset versions")
    approvals = read(root / "approvals.json")
    items = {}
    for key in keys:
        name, version = split_key(key)
        if name in HORSE_VERSIONS and version not in HORSE_VERSIONS[name]:
            raise ValueError(f"{key}: HorseActor has no binding for this version")
        item = check_asset(root, key)
        check_approval(item, approvals)
        items[key] = item
    return items


def check(root):
    approvals = read(root / "approvals.json")
    keys = {f"{p.parent.name}@{p.name}" for p in root.glob("*/*") if p.is_dir()}
    if not keys or approvals.keys() - keys:
        raise ValueError("empty inventory or approvals for missing assets")
    for key in sorted(keys):
        item = check_asset(root, key)
        if key in approvals:
            check_approval(item, approvals)
        print(key, "approved" if key in approvals else "candidate", approval_id(item))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check")
    sub.add_parser("ready").add_argument("keys", nargs="+")
    args = parser.parse_args()
    try:
        if args.cmd == "check":
            check(LIBRARY)
        else:
            for key, item in ready(LIBRARY, args.keys).items():
                print(key, approval_id(item))
    except (ValueError, OSError, TypeError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
