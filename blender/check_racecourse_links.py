"""Inspect the approved collections in memory under clear and rainy skies.

Blender -b --factory-startup --python-exit-code 1 -P blender/check_racecourse_links.py
"""
from collections import Counter
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asset_library import Shoot, _condition_tree, catalog
from course_weather import Weather
from racecourse_views import STUDIES


KEYS = [name + "@v1" for name, _, _ in STUDIES.values()]


def check(ok, message):
    if not ok:
        raise ValueError(message)


def signature(root):
    """Capture the original hierarchy and shaders independently of local copies."""
    def material(slot):
        mat = slot.material
        shader = mat.node_tree.nodes["Principled BSDF"]
        return slot.link, mat.name, len(mat.node_tree.nodes), shader.inputs["Roughness"].default_value

    return [(group.name, tuple(group.instance_offset), dict(group.items()),
             [(obj.name, obj.parent and obj.parent.name, obj.matrix_basis.copy(),
               tuple(map(material, obj.material_slots))) for obj in group.objects])
            for group in [root, *root.children_recursive]]


def check_rain(original, local):
    check(not local.library, original.name)
    copies = dict(zip(original.all_objects, local.all_objects, strict=True))
    for src, dst in zip([original, *original.children_recursive], [local, *local.children_recursive], strict=True):
        check(src.instance_offset == dst.instance_offset and dict(src.items()) == dict(dst.items()), src.name)
        check([copies[obj] for obj in src.objects] == list(dst.objects), src.name)
    for src, dst in copies.items():
        check(dst.data == src.data and not dst.library, src.name)
        check(dst.parent == copies.get(src.parent) and dst.matrix_parent_inverse == src.matrix_parent_inverse
              and dst.matrix_basis == src.matrix_basis, src.name)
        for old, new in zip(src.material_slots, dst.material_slots, strict=True):
            check(new.link == "OBJECT" and old.material != new.material and not new.material.library, src.name)
    if original.name == "PS.start_gate@v1":
        hinges = [o for o in local.all_objects if "outward_degrees" in o]
        check(len(hinges) == 16 and all(o.children for o in hinges), "Detached starting gate hinges")


def main():
    reference = {}
    for code in ("clear", "rain"):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        scene = bpy.context.scene
        scene.render.engine = "CYCLES"
        weather = Weather(scene, code, sun_direction=(-.76, -.54, 1.))
        shoot = Shoot(KEYS, weather=weather)
        originals = {c.name: c for c in bpy.data.collections if c.library and c.name.startswith("PS.")}
        expected = {}
        for index, key in enumerate(KEYS):
            original = originals["PS." + key]
            model = shoot.models[key]
            if code == "clear":
                check(model == original, key)
                reference[key] = signature(original)
            else:
                check_rain(original, model)
                check(reference[key] == signature(original), f"{key} source mutated")
            count = catalog.check_asset(catalog.LIBRARY, key)["objects"]
            check(len(model.all_objects) == count, key)
            parent = shoot.place(key, scene.collection, location=(index*200., 0., 0.), yaw=0., scale=1.)
            expected[parent] = count
            print(code, key, count, len(model.children_recursive), flush=True)
        bpy.context.view_layer.update()
        actual = Counter(o.parent.original for o in bpy.context.evaluated_depsgraph_get().object_instances
                         if o.is_instance)
        check(actual == expected, f"{code} incomplete instances")

    # No snow coverage has been specified for the new releases.
    snow = Weather(scene, "snow", sun_direction=(-.76, -.54, 1.))
    for key in KEYS:
        try:
            _condition_tree(snow, key, originals["PS." + key])
        except ValueError as exc:
            if "check winter compatibility" not in str(exc):
                raise
        else:
            raise ValueError(f"Unexpected snow coverage for {key}")
    print("RACECOURSE LINKS VERIFIED", len(KEYS), sum(expected.values()))


if __name__ == "__main__":
    main()
