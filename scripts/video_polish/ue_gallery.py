"""Pair the approved Blender studies with the two UE camera readbacks per course.

Run after all 17 courses have been rendered. The PNGs remain in the capture
directory; this exports JPEG copies only. No exposure, rescaling or cropping.
"""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from asset_catalog import digest, read
from course_gallery import GALLERY, inventory

REVIEW = GALLERY.parent / "ue_review"
VIEWS = (("Overview", "preview", ""), ("Start", "start", "-start"))


def approved_courses():
    script = (GALLERY / "courses.js").read_text(encoding="utf8").strip()
    rows = json.loads(script.removeprefix("const courses = ").removesuffix(";"))
    inventory(rows)
    ledger = read(GALLERY / "approvals.json")
    if (ledger["renderer"] != "Blender 5.3 Cycles" or not ledger["record"].strip()
            or list(ledger["courses"]) != [row["id"] for row in rows]):
        raise ValueError("Blender owner record and review order must agree")
    for row in rows:
        key = row["id"]
        recorded = ledger["courses"][key]
        for item in ("model", "route", "preview", "start"):
            field = item + "_sha256"
            if recorded[field] != row[field]:
                raise ValueError(f"{key}: approval differs from source {field}")
        for _, name, suffix in VIEWS:
            file = GALLERY / "renders" / (key + suffix + ".jpg")
            if digest(file) != row[name + "_sha256"]:
                raise ValueError(f"approval differs from {file}")
    return rows


def dimensions(spec, scale):
    return spec["width"] * scale, spec["height"] * scale


def check_capture(report, key):
    if report["id"] != key:
        raise ValueError(f"{key}: camera report identifies {report['id']}")
    if type(report["scale"]) is not int or report["scale"] not in (1, 2, 3):
        raise ValueError(f"{key}: invalid camera scale")
    if [spec["label"] for spec in report["cameras"]] != [v[0] for v in VIEWS]:
        raise ValueError(f"{key}: incorrect camera labels or order")


def check_frame(rgb, path):
    if all(lo == hi for lo, hi in rgb.getextrema()):
        raise ValueError(f"{path}: empty render")
    # During a cold start the first capture can have a fully black course
    # even though the linen background and shadows are present.
    if sum(rgb.convert('L').histogram()[:8]) > rgb.width * rgb.height // 4:
        raise ValueError(f"{path}: black geometry, check initial material load")


def convert(png, jpeg, expected):
    from PIL import Image

    with Image.open(png) as im:
        if im.format != "PNG" or im.size != expected or im.mode not in ("RGB", "RGBA"):
            raise ValueError(f"{png}: {im.format} {im.size} {im.mode}, expected RGB(A) PNG {expected}")
        rgb = im.convert("RGB")
        check_frame(rgb, png)
        rgb.save(jpeg, quality=97, subsampling=0)
    return {"capture_sha256": digest(png), "jpeg_sha256": digest(jpeg)}


def export(root, gallery):
    from PIL import Image

    rows = approved_courses()
    gallery.mkdir(exist_ok=True, parents=True)
    records = {}
    with TemporaryDirectory(dir=gallery) as scratch:
        tmp = Path(scratch)
        for row in rows:
            key = row["id"]
            report = read(root / (key + "-cameras.json"))
            check_capture(report, key)
            views = {}
            for spec, (_, slot, suffix) in zip(report["cameras"], VIEWS, strict=True):
                basename = key + suffix
                ref = GALLERY / "renders" / (basename + ".jpg")
                with Image.open(ref) as source:
                    if source.size != dimensions(spec, 1):
                        raise ValueError(f"{ref}: camera framing dimensions differ")
                png = root / (basename + ".png")
                jpeg = tmp / (basename + ".jpg")
                views[slot] = convert(png, jpeg, dimensions(spec, report["scale"]))
                views[slot]["blender_sha256"] = row[slot + "_sha256"]
            records[key] = {"camera_report": report, "views": views}
        summary = {"renderer": "Unreal Engine 5.9", "courses": records}
        if len({v["jpeg_sha256"] for r in records.values() for v in r["views"].values()}) != len(rows)*2:
            raise ValueError("duplicate UE views; check the capture and level selection")
        target = gallery / "renders"
        target.mkdir(exist_ok=True)
        for jpeg in tmp.glob("*.jpg"):
            jpeg.replace(target / jpeg.name)
        (gallery / "review.json").write_text(
            json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf8"
        )
    print(f"{len(records)} courses, {len(records)*2} comparison pairs in {gallery}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Directory containing UE PNGs and -cameras.json reports")
    parser.add_argument("--gallery", type=Path, default=REVIEW)
    args = parser.parse_args()
    export(args.root, args.gallery)
