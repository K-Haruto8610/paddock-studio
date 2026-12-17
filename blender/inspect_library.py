"""Material and joint inspection of v1 samples only. No forecast, race, picking or motion."""
import argparse
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asset_library import _instance, _link, catalog
from build_asset import light, reset, setup_studio


def swatch(scene):
    models = {}
    for name in ("pine", "broadleaf", "hedge", "rail", "turf", "horse"):
        key = name + "@v1"
        item = catalog.check_asset(catalog.LIBRARY, key)
        models[name] = _link(catalog.LIBRARY / name / "v1", item["collection"])

    def put(name, x, y, yaw=0, size=1):
        _instance(scene.collection, models[name], (x, y, 0), yaw, size)

    # Inspect the joint in the foreground, not just the centre of a single tile.
    tile = models["turf"]["pitch_m"]
    for col in range(-2, 3):
        for row in range(-1, 3):
            put("turf", col * tile, row * tile)
    for col in range(-1, 2):
        put("rail", (col + .38) * models["rail"]["pitch_m"], .45)
    for col in range(-2, 3):
        put("hedge", (col + .25) * models["hedge"]["pitch_m"], 1.66)
    for name, x in (("pine", -5.98), ("broadleaf", -2.60), ("pine", 2.34), ("broadleaf", 5.64)):
        put(name, x, 3.62)
    put("horse", .17, -1.29, -.32, .76)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=["OPTIX", "CPU"], required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    dest = args.output.resolve()
    if dest.exists() or dest.suffix.lower() != ".jpg":
        raise ValueError("provide a new .jpg path")
    reset()
    scene = bpy.context.scene
    setup_studio(scene, args.device)
    swatch(scene)
    light(scene, Vector((0, 0, 1.35)), 6)
    bpy.ops.object.light_add(type="SUN", rotation=(.48, -.72, -.32))
    sun = bpy.context.object.data
    sun.energy, sun.angle, sun.color = 1.65, .28, (1, .91, .79)
    # Daylight-coloured card behind the samples.
    bpy.ops.mesh.primitive_plane_add(size=50, location=(0, 10, 7), rotation=(1.57079633, 0, 0))
    mat = bpy.data.materials.new("Sky card")
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = (.434, .698, .88, 1)
    bpy.context.object.data.materials.append(mat)
    bpy.ops.object.camera_add(location=(2.5, -14.4, 4.06))
    cam = bpy.context.object
    cam.rotation_euler = (Vector((0., .8, 1.64)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
    cam.data.lens = 55
    cam.data.dof.use_dof = False
    scene.camera = cam
    scene.render.resolution_x, scene.render.resolution_y = 1600, 920
    scene.render.filepath = str(dest)
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    main()
