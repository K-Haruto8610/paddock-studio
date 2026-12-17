"""Collate the two Cycles views of each linked G1 set for offline comparison."""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil

import asset_catalog as catalog
from race_setup import MASTER, ROOT

GALLERY = ROOT / "blender/course_sets"


def inventory(rows):
    master = catalog.read(ROOT / MASTER)["races"]
    if len(rows) != 17 or len({r["id"] for r in rows}) != 17:
        raise ValueError("expected 17 distinct routes")
    if Counter(row["code"] for row in rows) != {"05":4, "06":3, "07":2, "08":5, "09":3}:
        raise ValueError("unexpected venues")
    names = [(r["id"], r["name"], r["venue"], r["distance"], r["surface"]) for r in master]
    actual = [(r["id"], r["name"], d["venue"], d["distance"], d["surface"])
              for d in rows for r in d["races"]]
    if len(names) != 24 or Counter(actual) != Counter(names):
        raise ValueError("master mismatch")
    for row in rows:
        if (len(row["path"])*10 != row["distance"]+10
                or not all(0 < x < 1000 and 0 < y < 1000/1.64 for x, y in row["path"])):
            raise ValueError("camera path: " + row["id"])


def export(root, gallery):
    rows = []
    for path in root.glob("*/view.json"):
        record = catalog.read(path)
        folder = path.parent
        if folder.name != record["id"]:
            raise ValueError(path)
        for name, key in (("model.blend", "model"), ("route.json", "route"),
                          ("preview.jpg", "preview"), ("start.jpg", "start")):
            if catalog.digest(folder / name) != record[key+"_sha256"]:
                raise ValueError(folder / name)
        rows.append(record)
    rows.sort(key=lambda d:(d["code"], d["kind"] == "dirt", d["distance"]))
    inventory(rows)
    photos = gallery/"renders"
    photos.mkdir(exist_ok=True, parents=True)
    for row in rows:
        for photo, suffix in (("preview", ""), ("start", "-start")):
            shutil.copyfile(root/row["id"]/(photo+".jpg"), photos/(row["id"]+suffix+".jpg"))
    labels = ",\n".join(json.dumps(row, ensure_ascii=False, separators=(",",":")) for row in rows)
    (gallery/"courses.js").write_text("const courses = [\n"+labels+"\n];\n", encoding="utf8")
    print(f"{len(rows)} routes, {len(rows)*2} photos, {sum(len(r['races']) for r in rows)} races")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("--gallery", type=Path, default=GALLERY)
    args = parser.parse_args()
    export(args.root, args.gallery)
