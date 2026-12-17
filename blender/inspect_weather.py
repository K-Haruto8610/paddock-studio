"""Studio inspection only. Hold the models, camera and race time fixed across six looks."""
import argparse
import sys
from pathlib import Path

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
from asset_library import _link, _instance, catalog
from build_asset import reset, setup_studio
from course_weather import LOOKS, Weather


PLANTINGS = {
    "evergreen": (("pine", -6., 4.2, 1.22), ("pine", -3.43, 3.6, 1.02),
                  ("pine", -1.92, 5.4, .86), ("pine", 2.3, 4.4, 1.15),
                  ("pine", 4.86, 4., .93), ("pine", 6.9, 6., .86)),
    "spring": (("cherry_b", -6.1, 3.87, 1.), ("cherry", -2.64, 4.4, .96),
               ("cherry_c", 2.55, 3.95, 1.06), ("pine", 5.56, 4.47, 1.)),
    "autumn": (("maple_b", -7.42, 5.6, .46), ("maple", -3.35, 3.76, .449),
               ("maple_c", 2.81, 4.10, .456), ("pine", 6.0, 5.45, 1.14)),
}


def stage(scene, weather, planting):
    models = {}
    trees = PLANTINGS[planting]
    for name in ("hedge", "rail", "turf", "horse", *dict.fromkeys(row[0] for row in trees)):
        key = name + "@v1"
        item = catalog.check_asset(catalog.LIBRARY, key)
        col = _link(catalog.LIBRARY / name / "v1", item["collection"])
        models[name] = weather.condition(key, col)
        if name == "horse":
            assert col == models[name]
        elif weather.look["wet"]:
            for orig, obj in zip(col.objects, models[name].objects, strict=True):
                assert orig.data == obj.data and orig.material_slots[0].material != obj.material_slots[0].material

    def put(name, x, y, yaw=0, scale=1):
        _instance(scene.collection, models[name], (x, y, 0), yaw, scale)

    for x in range(-3, 3):
        for y in range(-1, 4):
            put("turf", x * 4, y * 4)
    for x in range(-1, 2):
        put("rail", (x+.38)*8, .45)
    for x in range(-2, 3):
        put("hedge", (x+.25)*3.4, 1.66)
    for tree, x, y, size in trees:
        put(tree, x, y, x if tree == "pine" else 0., size)
    put("horse", .02, -1.40, -.32, .80)


def inspect(code, folder, device, width, planting):
    reset()
    scene = bpy.context.scene
    setup_studio(scene, device)
    weather = Weather(scene, code, sun_direction=(-.76, -.54, 1.))
    stage(scene, weather, planting)
    # One broad bounce card, fixed in all six swatches.
    fill = bpy.data.lights.new("Bounce", 'AREA')
    fill.size = 8.
    fill.energy = 355.
    obj = bpy.data.objects.new(fill.name, fill)
    scene.collection.objects.link(obj)
    obj.location = (3.8, -4.5, 4.5)
    obj.rotation_euler = (Vector((0., 0., 1.4)) - obj.location).to_track_quat('-Z', 'Y').to_euler()
    bpy.ops.object.camera_add(location=(2.5, -14.4, 3.38))
    cam = scene.camera = bpy.context.object
    cam.rotation_euler = (Vector((0., .8, 1.81)) - cam.location).to_track_quat('-Z', 'Y').to_euler()
    cam.data.lens = 53
    cam.data.dof.use_dof = False
    scene.render.resolution_x, scene.render.resolution_y = width, round(width * 9/16)
    scene.cycles.samples = 32 if width > 900 else 10
    scene.cycles.transparent_max_bounces = 16
    scene.render.filepath = str(folder / (code + ".jpg"))
    weather.update(cam, 30.)
    if weather.effect is not None:
        mesh = weather.effect.data
        first = mesh.vertices[0].co.copy()
        weather.update(cam, 30.5)
        assert mesh.vertices[0].co != first
        weather.update(cam, 30.)
        assert mesh.vertices[0].co == first
    bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device", choices=("CPU", "OPTIX"), required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--planting", choices=PLANTINGS, default="evergreen")
    parser.add_argument("--looks", nargs="+", choices=LOOKS)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    allowed = [name for name, look in LOOKS.items()
               if args.planting == "evergreen" or not look["snowCover"]]
    if args.looks is None:
        args.looks = allowed
    if not set(args.looks) <= set(allowed):
        parser.error("snowfall requires the winter-compatible evergreen planting")
    if args.width < 4 or len(set(args.looks)) != len(args.looks):
        parser.error("provide a positive image width of at least 4 px and unique weather conditions")
    folder = args.out.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    for code in args.looks:
        inspect(code, folder, args.device, args.width, args.planting)
