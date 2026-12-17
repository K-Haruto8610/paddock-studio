"""Inspect four saved studies in memory, exercise each hinge and rebuild alternative labels.

Blender -b --factory-startup --python-exit-code 1 -P blender/check_trackside.py -- <asset root>
No saved model, camera, image or scene file is modified.
"""

from collections import Counter
from math import radians
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_asset
import trackside


def demand(state, message):
    if not state:
        raise ValueError(message)


def labels(root, expected):
    actual = Counter(obj["text"] for obj in root.all_objects if "text" in obj)
    demand(actual == Counter(expected), f"{root.name} labels {actual} != {expected}")
    for obj in root.all_objects:
        if "text" in obj:
            demand(obj.type == 'CURVES' and len(obj.data.curves) > 0, f"Flat lettering {obj.name}")
    display = [child for child in root.children if child.get("removable")]
    demand(len(display) == 1, f"{root.name} should have one display base")
    demand(not bpy.data.libraries, f"{root.name} needs external libraries")
    demand(not [f for f in bpy.data.fonts if f.filepath and f.filepath != '<builtin>'
                and not f.packed_file], "External fonts remain")
    demand(not [o for o in root.all_objects if o.type not in {'CURVES', 'MESH', 'EMPTY'}],
           f"{root.name} includes studio objects")
    print("LABELS", root.name, dict(actual), flush=True)


def opening(root, cards):
    stalls = [child for child in root.children if 'horse_no' in child]
    actual = [(int(col["horse_no"]), col["frame_no"]) for col in stalls]
    demand(actual == cards, f"{actual} != {cards}")
    checks = []
    palette = ("Card.White", "Card.Black", "Carmine", "Card.Blue",
               "Card.Yellow", "Card.Green", "Card.Orange", "Card.Pink")
    for stall in stalls:
        patches = [child for child in stall.children if child.name.startswith('Bib.')]
        demand(len(patches) == 2, f"Front and back patches expected for {stall.name}")
        for patch in patches:
            signs = [o for o in patch.objects if o.type == 'MESH' and o.name.startswith('Patch')]
            label = [o["text"] for o in patch.objects if 'text' in o]
            demand(label == [stall["horse_no"]], f"Wrong horse number on {patch.name}")
            expected = 'Textile.'+palette[stall['frame_no']-1]
            demand(len(signs) == 1 and signs[0].active_material.name == expected,
                   f"Wrong frame colour on {patch.name}")
        pins = [ob for ob in stall.all_objects if ob.type == "EMPTY"]
        demand(len(pins) == 4, f"{stall.name} should have four hinges")
        demand(Counter(pin['outward_degrees'] for pin in pins) == {-87: 2, 87: 2},
               f"{stall.name} missing opposite swings")
        for pin in pins:
            face = -1 if "Front" in pin.name else 1
            rig = pin.users_collection[0]
            demand(all(o.parent == pin for o in rig.objects if o is not pin),
                   f"Unparented object at {pin.name}")
            parts = [ob for ob in rig.objects if ob.type == 'MESH']
            leaf = max(parts, key=lambda o: o.dimensions.z * o.dimensions.x)
            centre = sum((Vector(corner) for corner in leaf.bound_box), Vector())/8
            pos = leaf.matrix_world @ centre
            checks.append((pin, face, leaf, centre, pos, pin.matrix_world.translation, rig))
    for progress in (.25, .5, .75, 1., 0.):
        for pin, *_ in checks:
            pin.rotation_euler.z = radians(progress*pin['outward_degrees'])
        bpy.context.view_layer.update()
        for pin, face, leaf, centre, pos, axis, rig in checks:
            final = leaf.matrix_world @ centre
            demand((axis-pin.matrix_world.translation).length < 1e-6, f"Hinge moved {pin.name}")
            if progress:
                demand((final.y-pos.y)*face > 0, f"{pin.name} opened inward")
                demand(abs(final.z-pos.z) < 1e-6, f"{pin.name} changed height")
            else:
                demand((final-pos).length < 1e-5, f"Cannot close {pin.name}")
            if progress == 1.:
                demand(abs(final.x-axis.x) < abs(pos.x-axis.x)/2, f"Obstructed {pin.name}")
                for ob in rig.objects:
                    if ob.type == 'MESH':
                        for corner in ob.bound_box:
                            p = ob.matrix_world @ Vector(corner)
                            demand(abs(p.x-axis.x) < abs(pos.x-axis.x),
                                   f"Blocked at {pin.name} / {ob.name}")
    print("GATE", len(stalls), "stalls", len(checks), "independent reversible leaves", flush=True)


def saved(base):
    cases = [
        ("start_gate", list("1234")*2),
        ("distance_signs", ["2", "4", "START 1600m"]*2),
        ("finish_post", ["阪神", "桜", "花", "賞"]),
        ("banners", ["阪神競馬場", "桜花賞"]),
    ]
    for name, expected in cases:
        path = base/name/"v1"/"model.blend"
        bpy.ops.wm.open_mainfile(filepath=str(path))
        scene = bpy.context.scene
        demand(len(scene.collection.children) == 1, f"Expected one collection {path}")
        col = scene.collection.children[0]
        demand(col.name == f"PS.{name}@v1", f"Unexpected ID {col.name}")
        build_asset.describe(col)
        labels(col, expected)
        if name == "start_gate":
            opening(col, [(1, 1), (2, 2), (3, 3), (4, 4)])


def variants():
    cards = [(i+9, i) for i in range(1, 9)]
    cases = [
        (trackside.make_start_gate, dict(cards=cards), [str(i) for i in range(10, 18)]*2),
        (trackside.make_distance_signs, dict(distances=("6", "8"), start="START 2000m"),
         ["6", "8", "START 2000m"]*2),
        (trackside.make_finish_post, dict(race="宝塚記念", venue="阪神"), ["阪神", *"宝塚記念"]),
        (trackside.make_banners, dict(race="皐月賞", venue="中山競馬場"), ["中山競馬場", "皐月賞"]),
    ]
    for fn, kwargs, expected in cases:
        build_asset.reset()
        col = fn(**kwargs)
        build_asset.describe(col)
        labels(col, expected)
        if fn == trackside.make_start_gate:
            opening(col, cards)


def long_titles():
    """Inspect stitch geometry as well as the complete machine-readable labels."""
    for name, venue in (("フェブラリーステークス", "東京"), ("天皇賞（春）", "京都"),
                        ("天皇賞（秋）", "東京")):
        build_asset.reset()
        post = trackside.make_finish_post(race=name, venue=venue)
        build_asset.describe(post)
        labels(post, [venue, *name])
        for obj in post.all_objects:
            if obj.get("text") == "ー":
                demand(0 < obj.dimensions.x < obj.dimensions.z/2, "Expected vertical vowel mark")
            if obj.get("text") in ("（", "）"):
                demand(0 < obj.dimensions.z < obj.dimensions.x/2, "Expected rotated parenthesis")
    for rows in (("フェブラリー", "ステークス"), ("マイル", "チャンピオンシップ"),
                 ("朝日杯", "フューチュリティ", "ステークス")):
        build_asset.reset()
        title = "".join(rows)
        banners = trackside.make_banners(venue="東京競馬場", race=title)
        build_asset.describe(banners)
        labels(banners, ["東京競馬場", title])
        cloth, = [o for o in banners.all_objects if o.get("text") == title]
        demand(cloth["lines"].splitlines() == list(rows), "Unexpected line breaking")
        pts = np.empty((len(cloth.data.position_data), 3), np.float32)
        cloth.data.position_data.foreach_get("vector", pts.ravel())
        levels = np.sort(pts[:, 2])
        # The sewn rows must be distinct even after the ripple in the cloth.
        breaks = np.argsort(np.diff(levels))[-(len(rows)-1):]
        slices = np.split(levels, np.sort(breaks)+1)
        demand(all(b[0]-a[-1] > .01 for a, b in zip(slices, slices[1:])),
               f"Overlapping banner rows in {title}")
        demand(all(np.ptp(y) > .04 for y in slices), f"Empty banner row in {title}")
        print("BANNER", " / ".join(rows), flush=True)


if __name__ == "__main__":
    saved(Path(sys.argv[sys.argv.index("--")+1]).resolve())
    variants()
    long_titles()
    print("TRACKSIDE CHECKS FINISHED")
