"""Prepare five linked Blender props from a declared race, before shooting."""
import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_asset as workshop
from asset_library import catalog
from check_trackside import labels, opening
import grandstands
import race_pack
from study_racecourse import photograph
import trackside


def build(number, race, colours):
    name, venue, metres = race["race"], race["venue"], race["metres"]
    if number == "11":
        cards = list(map(tuple, race["cards"]))
        col = trackside.make_start_gate(cards=cards)
        bpy.context.view_layer.update()
        opening(col, cards)
        labels(col, [str(n) for n, _ in cards] * 2)
    elif number == "12":
        col = trackside.distance_signs_for_race(metres)
        labels(col, ["2", "4", f"START {metres}m"] * 2)
    elif number == "13":
        col = trackside.make_finish_post(venue=venue, race=name, colours=colours)
        labels(col, [venue, *name])
    elif number == "16":
        col = grandstands.infield_for_race(race["surface"], metres,
                                          race["weather"] or "未定", race["going"] or "未定")
        if col.get("display") != race_pack.display(race):
            raise ValueError("wrong LED display")
        print("LED", col["display"], flush=True)
    elif number == "22":
        col = trackside.make_banners(venue=venue + "競馬場", race=name, colours=colours)
        labels(col, [venue + "競馬場", name])
    else:
        raise ValueError(number)
    return col


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def prepare(options, race_id):
    folder, binding, sources = race_pack.resolve(options.out, race_id)
    versions = race_pack.colour_versions(folder, binding, options.colours)
    prepare_version(options, folder, binding, sources)
    for target, version in versions.values():
        prepare_version(options, target, version, sources)


def prepare_version(options, target, binding, sources):
    if target.exists():
        race_pack.verify(target, binding)
        print("REUSED", target, flush=True)
        return
    race = binding["race"]
    race_id = race["race_id"]
    print("RACE", race_id, race["venue"], race["race"], race_pack.display(race), flush=True)
    target.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=target.parent) as stage:
        root = Path(stage) / "pack"
        assets = {}
        for number, key in race_pack.KEYS.items():
            colours = binding.get("colours", {}).get(key)
            if "colours" in binding and colours is None:
                continue
            folder = root.joinpath(*catalog.split_key(key))
            folder.mkdir(parents=True)
            workshop.reset()
            col = build(number, race, colours)
            col["race_id"], col["race_digest"] = race_id, target.name
            if colours:
                col["race_colour"], col["venue_colour"] = colours["race"], colours["venue"]
            info = workshop.save_collection(folder, key, col)
            info["race_digest"] = target.name
            if colours:
                info["colours"] = colours
            linked = workshop.verify_link(folder, info)
            if linked.get("race_digest") != target.name:
                raise ValueError(f"{key}: missing race binding")
            photograph(folder, linked, number, options)
            info["preview.jpg"] = catalog.digest(folder / "preview.jpg")
            write(folder / "asset.json", info)
            assets[key] = catalog.approval_id(catalog.check_asset(root, key))
            print("VERIFIED", number, key, assets[key], flush=True)
        workshop.reset()
        write(root / "race.json", {"binding": binding, "digest": target.name,
                                   "sources": sources, "assets": assets})
        write(root / "approvals.json", {})
        race_pack.verify(root, binding)
        current, inputs, _ = race_pack.resolve(options.out, race_id)
        if "colours" in binding:
            sign, = binding["colours"]
            current = race_pack.colour_versions(current, inputs, options.colours)[sign][0]
        if target != current:
            raise ValueError(f"{race_id}: inputs changed during preparation")
        root.rename(target)
    print("PREPARED", target, flush=True)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--race-id", required=True, action="append")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--colours", type=Path, help="JSON of finish_post / banners colours by race ID")
    parser.add_argument("--width", type=int, default=1536)
    parser.add_argument("--samples", type=int, default=24)
    parser.add_argument("--device", choices=["CPU", "OPTIX"], default="OPTIX")
    options = parser.parse_args(argv)
    if options.width <= 0 or options.samples <= 0:
        parser.error("width and samples must be positive")
    options.view = None
    if bpy.app.version[:2] != (5, 3):
        raise ValueError(catalog.RENDERER)
    for race_id in options.race_id:
        prepare(options, race_id)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:])
