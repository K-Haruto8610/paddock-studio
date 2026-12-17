"""Photograph standalone GI sign proposals without inventing entries or conditions."""
import argparse
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_asset as workshop
from asset_library import catalog
from check_prepared_race import check_dyes
from check_trackside import labels
from prepare_race import write
from race_pack import KEYS
from race_setup import MASTER, ROOT
from study_racecourse import photograph
import trackside

REVIEW = Path(__file__).resolve().parent / "race_review"
G1 = REVIEW / "g1"


def study(root, race, number, colours, options):
    key = KEYS[number]
    folder = root.joinpath(*catalog.split_key(key))
    folder.mkdir(parents=True)
    workshop.reset()
    name, venue = race["name"], race["venue"]
    if number == "13":
        col = trackside.make_finish_post(venue=venue, race=name, colours=colours)
        labels(col, [venue, *name])
    else:
        col = trackside.make_banners(venue=venue + "競馬場", race=name, colours=colours)
        labels(col, [venue + "競馬場", name])
    col["study_master_id"] = race["id"]
    col["race_colour"], col["venue_colour"] = colours["race"], colours["venue"]
    info = workshop.save_collection(folder, key, col)
    linked = workshop.verify_link(folder, info)
    check_dyes(linked, key, colours)
    photograph(folder, linked, number, options)
    info.update({"study_master_id": race["id"], "race": name, "venue": venue,
                 "colours": colours, "preview.jpg": catalog.digest(folder / "preview.jpg")})
    write(folder / "asset.json", info)
    catalog.check_asset(root, key)


def inspect(target, race, palette):
    """Allow an interrupted run to resume without overwriting a previously saved pair."""
    record = {"name": race["name"], "venue": race["venue"], "signs": {}}
    for number in ("13", "22"):
        key = KEYS[number]
        item = catalog.check_asset(target, key)
        if (item["study_master_id"] != race["id"] or item["race"] != race["name"]
                or item["venue"] != race["venue"]
                or item["colours"] != palette[catalog.split_key(key)[0]]):
            raise ValueError(f"{target} {key}: use a new output folder for changed inputs")
        record["signs"][number] = {"asset": catalog.approval_id(item), "model": item["model.blend"],
                                   "preview": item["preview.jpg"], "colours": item["colours"]}
    return record


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--samples", type=int, required=True)
    parser.add_argument("--width", type=int, required=True)
    parser.add_argument("--device", choices=["CPU", "OPTIX"], required=True)
    parser.set_defaults(view=None)
    options = parser.parse_args(argv)
    if options.width <= 0 or options.samples <= 0 or bpy.app.version[:2] != (5, 3):
        parser.error("expected positive resolution and samples, Blender 5.3")
    master = catalog.read(ROOT / MASTER)
    approved = catalog.read(REVIEW / "colours" / "approvals.json")["variants"]
    done = {catalog.read(REVIEW / "races" / rid / "race.json")["binding"]["race"]["master_id"]
            for rid in approved}
    palettes = catalog.read(G1 / "palettes.json")
    races = {r["id"]: r for r in master["races"] if r["id"] not in done}
    if races.keys() != palettes.keys():
        raise ValueError("palette list does not match remaining master races")
    catalog.ready(catalog.LIBRARY, [KEYS["13"], KEYS["22"]])
    out = options.out.resolve()
    out.mkdir(exist_ok=True, parents=True)
    records = {}
    for mid, race in races.items():
        target = out / mid
        print("STUDY", mid, race["name"], race["venue"], flush=True)
        if not target.exists():
            with TemporaryDirectory(dir=out) as stage:
                root = Path(stage) / "signs"
                for number in ("13", "22"):
                    colours = palettes[mid][catalog.split_key(KEYS[number])[0]]
                    study(root, race, number, colours, options)
                workshop.reset()
                write(root / "approvals.json", {})
                root.rename(target)
        records[mid] = inspect(target, race, palettes[mid])
        print("VERIFIED", mid, flush=True)
    write(out / "studies.json", records)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:])
