"""Reload prepared props and check them against current race data in a fresh scene."""
import argparse
from collections import Counter
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asset_library import Shoot
from check_racecourse_links import check, check_cover
from race_pack import KEYS, display, resolve


def check_race(base, race_id, *, preview=True):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    folder, binding, _ = resolve(base, race_id)
    race = binding["race"]
    # Include one ordinary release to check mixed library and pack loading.
    keys = [*KEYS.values(), "winter@v1"]
    shoot = Shoot(keys, race_id=race_id, prepared=base, sun_direction=(-.76, -.54, 1.),
                  preview=preview)
    code = shoot.weather.code if shoot.weather else None
    check(code == race["weather_code"] and race == shoot.race, race_id)
    expected = {
        "11": [str(n) for n, _ in race["cards"]] * 2,
        "12": ["2", "4", f"START {race['metres']}m"] * 2,
        "13": [race["venue"], *race["race"]],
        "22": [race["venue"] + "競馬場", race["race"]],
    }
    for number, strings in expected.items():
        objects = shoot.models[KEYS[number]].all_objects
        check(Counter(o["text"] for o in objects if "text" in o) == Counter(strings), number)
    gate = shoot.models[KEYS["11"]]
    stalls = [s for s in gate.children if "horse_no" in s]
    check([[int(s["horse_no"]), s["frame_no"]] for s in stalls] == race["cards"], "gate")
    check(all(sum(o.type == "EMPTY" and bool(o.children) for o in s.all_objects) == 4
              for s in stalls), "hinges")
    check(shoot.models[KEYS["16"]]["display"] == display(race), "LED")
    cover = shoot.weather.look["snowCover"] if shoot.weather else 0
    counts = {}
    for index, key in enumerate(keys):
        model = shoot.models[key]
        check_cover(model, cover)
        if key != "winter@v1":
            check(model["race_id"] == race_id and model["race_digest"] == folder.name, key)
        else:
            check("race_id" not in model, key)
        obj = shoot.place(key, scene.collection, location=(index * 100., 0., 0.), yaw=0., scale=1.)
        counts[obj] = len(model.all_objects)
    bpy.context.view_layer.update()
    actual = Counter(o.parent.original for o in bpy.context.evaluated_depsgraph_get().object_instances
                     if o.is_instance)
    check(counts == actual, "missing or detached parts")
    print("CHECKED", race_id, race["venue"], race["race"], len(stalls),
          display(race), code, "cover", cover, "objects", sum(counts.values()), flush=True)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--race-id", required=True, action="append")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--production", action="store_true")
    options = parser.parse_args(argv)
    for race_id in options.race_id:
        check_race(options.out, race_id, preview=not options.production)
    check(not {"trackside", "grandstands", "build_asset"}.intersection(sys.modules),
          "shoot imported modelling code")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:])
