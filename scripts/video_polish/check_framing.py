"""Check the projected leader's anchor in every output frame, not whole-body visibility."""
import argparse
import json
import math
from pathlib import Path


def check(rows, width, height, frames):
    if min(width, height, frames) <= 0 or not isinstance(rows, list) or len(rows) != frames:
        raise ValueError("invalid output size or frame count")
    outside = []
    for k, row in enumerate(rows):
        if not isinstance(row, dict) or type(row.get("k")) is not int or row["k"] != k:
            raise ValueError(f"missing or out-of-order frame {k}")
        points, leader = row.get("xy"), row.get("leader")
        if not isinstance(points, list) or type(leader) is not int or not 1 <= leader <= len(points):
            raise ValueError(f"frame {k}: invalid leader")
        if len(points) != len(rows[0]["xy"]):
            raise ValueError(f"frame {k}: field size changed")
        for point in points:
            if not isinstance(point, list) or len(point) != 2 or not all(
                    type(v) in (float, int) and math.isfinite(v) for v in point):
                raise ValueError(f"frame {k}: invalid projection")
        x, y = points[leader - 1]
        if not (0 <= x < width and 0 <= y < height):
            outside.append(k)
    return outside


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("width", "height", "frames"):
        parser.add_argument("--" + name, required=True, type=int)
    parser.add_argument("records", nargs="+", type=Path)
    args = parser.parse_args()
    failed = False
    for path in args.records:
        try:
            missed = check(json.loads(path.read_bytes()), args.width, args.height, args.frames)
            print(f"{path}: outside={len(missed)}/{args.frames}", f"first={missed[0]} last={missed[-1]}" if missed else "")
            failed |= bool(missed)
        except (OSError, ValueError) as exc:
            print(f"{path}: {exc}")
            failed = True
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
