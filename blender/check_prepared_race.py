"""Reload prepared props and check them against current race data in a fresh scene."""
import argparse
from collections import Counter
from math import isclose
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asset_library import Shoot
from check_racecourse_links import check, check_cover
from race_pack import KEYS, colour_versions, display, resolve


def check_dyes(model, key, palette):
    """Check actual felt colour ramps, independently of the stored labels."""
    slots = ({"Forest": "race", "Medallion": "venue", "Pine": "venue"}
             if key == KEYS["13"] else {"Navy": "race", "Pine": "venue"})
    materials = {s.material for o in model.all_objects for s in o.material_slots}
    for name, role in slots.items():
        rgb = palette[role]
        linear = [(int(rgb[i:i+2], 16)/255)**2.2 for i in (1, 3, 5)]
        mat, = [m for m in materials if m.name == "Textile." + name]
        ramps = [n.color_ramp for n in mat.node_tree.nodes if n.type == "VALTORGB"]
        check(ramps, f"missing felt shading: {name}")
        for ramp in ramps:
            for stop, gain in zip(ramp.elements, (.57, 1.19), strict=True):
                check(all(isclose(c, v * gain, abs_tol=1e-6)
                          for c, v in zip(stop.color[:3], linear)), f"{key} {name} != {rgb}")
    print("DYES", key, palette, flush=True)


def check_race(base, race_id, *, preview=True, colours=None):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    folder, binding, _ = resolve(base, race_id)
    dyed = colour_versions(folder, binding, colours)
    race = binding["race"]
    # Include one ordinary release to check mixed library and pack loading.
    keys = [*KEYS.values(), "winter@v1"]
    shoot = Shoot(keys, race_id=race_id, prepared=base, sun_direction=(-.76, -.54, 1.),
                  preview=preview, colours=colours)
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
            version = dyed[key][0] if key in dyed else folder
            check(model["race_id"] == race_id and model["race_digest"] == version.name, key)
            if key in dyed:
                original = next(c for c in bpy.data.collections if c.library and c.name == "PS." + key)
                check_dyes(original, key, dyed[key][1]["colours"][key])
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
    parser.add_argument("--colours", type=Path)
    options = parser.parse_args(argv)
    for race_id in options.race_id:
        check_race(options.out, race_id, preview=not options.production, colours=options.colours)
    check(not {"trackside", "grandstands", "build_asset"}.intersection(sys.modules),
          "shoot imported modelling code")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:])
