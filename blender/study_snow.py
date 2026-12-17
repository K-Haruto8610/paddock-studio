"""Inspect snow on linked racecourse studies, with the approved studio and no airborne flakes.

Blender -b --factory-startup --python-exit-code 1 -P blender/study_snow.py --
    --out <directory> --width 1020 --samples 16 --device OPTIX --weather lightsnow snow
"""
import argparse
import json
from pathlib import Path
import sys

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_asset
from asset_library import Shoot, catalog
from check_racecourse_links import check_cover
from course_weather import Weather
from racecourse_views import STUDIES
from study_racecourse import photograph


def capture(folder, number, code, options):
    build_asset.reset()
    scene = bpy.context.scene
    key = STUDIES[number][0] + "@v1"
    source = catalog.check_asset(catalog.LIBRARY, key)
    weather = Weather(scene, code, sun_direction=(-.76, -.54, 1.))
    shoot = Shoot([key], weather=weather)
    model = shoot.models[key]
    count = len(check_cover(model, weather.look["snowCover"]))
    if len(model.all_objects) != source["objects"]:
        raise ValueError(f"{code} {key} has missing or extra parts")

    # The scene contains only the weather rig. Remove it before instancing the model.
    # photograph() replaces the sky, adds the same lamps and locks the GPU for OptiX.
    for obj in list(scene.collection.objects):
        scene.collection.objects.unlink(obj)
    scene.view_layers[0].use_pass_mist = False
    shoot.place(key, scene.collection, location=(0., 0., 0.), yaw=0., scale=1.)
    photograph(folder, model, number, options)
    path = (folder / "preview.jpg").rename(folder / (number + ".jpg"))
    image = bpy.data.images.load(str(path), check_existing=False)
    if tuple(image.size) != (options.width, round(options.width / 1.5)):
        raise ValueError(f"{path}: invalid render dimensions")
    bpy.data.images.remove(image)
    print("STUDY", code, number, key, count, "snow materials", path, flush=True)
    return {"key": key, "objects": source["objects"], "snow_materials": count,
            "model_sha256": source["model.blend"], "file": path.name, "sha256": catalog.digest(path)}


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--device", choices=["CPU", "OPTIX"], required=True)
    parser.add_argument("--width", type=int, required=True)
    parser.add_argument("--samples", type=int, required=True)
    parser.add_argument("--weather", nargs="+", choices=("lightsnow", "snow"), required=True)
    parser.add_argument("--studies", nargs="+", choices=STUDIES, default=list(STUDIES))
    parser.set_defaults(view=None)
    options = parser.parse_args(argv)
    if options.width <= 0 or options.samples <= 0:
        parser.error("width and samples must be positive")
    if len(set(options.weather)) != len(options.weather) or len(set(options.studies)) != len(options.studies):
        parser.error("choose each weather and study only once")
    root = options.out.resolve()
    for code in options.weather:
        folder = root / code
        folder.mkdir(exist_ok=False, parents=True)
        look = catalog.check_weather(catalog.WEATHER, code)["looks"][code]
        photos = {num: capture(folder, num, code, options) for num in options.studies}
        manifest = {"renderer": catalog.RENDERER, "device": options.device, "samples": options.samples,
                    "width": options.width, "height": round(options.width / 1.5), "weather": code,
                    "snowCover": look["snowCover"], "falling_particles": False,
                    "studio": "study_racecourse", "studies": photos}
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:])
