"""Asset workshop only. Save a standalone collection, reload it and photograph the result."""
import argparse
import importlib
import json
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "library_src")]
from asset_library import _instance, _link, catalog
from racecourse_views import STUDIES

# View direction from centre to camera, width/height of the preview.
VIEWS = {
    "cherry": ("cherry", (0, -1, .07), 1),
    "maple": ("maple", (0, -1, .07), 1.12),
    "ginkgo": ("ginkgo", (0, -1, .07), 1),
    "pine": ("flora", (0, -1, .14), 1),
    "broadleaf": ("flora", (0, -1, .14), 1),
    "hedge": ("flora", (.54, -1, .43), 1.65),
    "horse": ("plush", (.58, -1, .24), 1.23),
    "hooded": ("plush", (.58, -1, .24), 1.23),
    "rail": ("course", (.78, -1, .40), 2),
    "turf": ("course", (.53, -1, .70), 1.6),
    "flowers": ("flowers", (.44, -1, .51), 1.38),
}
for name, builder, view in STUDIES.values():
    VIEWS[name] = (builder, view, 1.5)
for species in ("cherry", "ginkgo", "maple"):
    for variant in ("b", "c"):
        VIEWS[f"{species}_{variant}"] = VIEWS[species]

TEXTILE_VERSIONS = {"cherry": "v6", "ginkgo": "v2"}


def bounds(col):
    bpy.context.view_layer.update()
    points = [o.matrix_world @ Vector(corner) for o in col.all_objects
              if o.type in {'MESH', 'CURVE', 'CURVES'} for corner in o.bound_box]
    low = Vector(tuple(map(min, zip(*points))))
    high = Vector(tuple(map(max, zip(*points))))
    return (low + high) / 2, high - low, points


def check_geometry(col):
    for obj in col.all_objects:
        data = obj.data
        if obj.type == 'MESH':
            points = np.empty((len(data.vertices), 3), dtype=np.float32)
            data.vertices.foreach_get("co", points.ravel())
            normals = np.empty((len(data.polygons), 3), dtype=np.float32)
            data.polygons.foreach_get("normal", normals.ravel())
            if not np.isfinite(normals).all() or (np.linalg.norm(normals, axis=1) == 0).any():
                raise ValueError(f"{obj.name}: invalid face normal")
        elif obj.type == 'CURVES':
            points = np.empty((len(data.position_data), 3), dtype=np.float32)
            data.position_data.foreach_get("vector", points.ravel())
            radii = np.empty(len(points), dtype=np.float32)
            data.attributes["radius"].data.foreach_get("value", radii)
            if not np.isfinite(radii).all() or (radii <= 0).any():
                raise ValueError(f"{obj.name}: invalid fibre radius")
        else:
            continue
        if not len(points) or not np.isfinite(points).all():
            raise ValueError(f"{obj.name}: missing or invalid geometry")


def describe(col):
    if any(o.type in {'LIGHT', 'CAMERA'} for o in col.all_objects):
        raise ValueError("studio equipment found in asset")
    if any(img.source == 'FILE' and not img.packed_file for img in bpy.data.images):
        raise ValueError("unpacked texture")
    if any(lib.parent or lib.is_missing for lib in bpy.data.libraries):
        raise ValueError("nested or missing library")
    check_geometry(col)
    size = bounds(col)[1]
    return {"dimensions_m": [round(v, 5) for v in size],
            "objects": len(col.all_objects),
            "materials": sorted({slot.material.name for o in col.all_objects
                                 for slot in o.material_slots if slot.material}),
            **({"pitch_m": col["pitch_m"]} if "pitch_m" in col else {})}


def reset():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.context.scene.render.engine = 'CYCLES'


def save(folder, key):
    reset()
    name, version = catalog.split_key(key)
    module = VIEWS[name][0]
    if module in TEXTILE_VERSIONS and version != "v1":
        archived = module == "cherry" and version in {"v3", "v4", "v5"}
        if version != TEXTILE_VERSIONS[module] and not archived:
            raise ValueError(f"{key}: register a builder for this release first")
        module += "_" + version
    mod = importlib.import_module(module)
    return save_collection(folder, key, getattr(mod, "build_" + name)())


def save_collection(folder, key, col):
    """Save an already built local collection, without changing its geometry."""
    if not col or col.name not in bpy.context.scene.collection.children or bpy.data.libraries:
        raise ValueError(f"{key}: expected one local root collection")
    col.name = "PS." + key
    col.asset_mark()
    col.asset_data.description = f"{key} / {catalog.RENDERER} / Z up, metres"
    info = {"key": key, "renderer": catalog.RENDERER, "collection": col.name, **describe(col)}
    centre, size, _ = bounds(col)
    for area in bpy.context.screen.areas:
        if area.type == "VIEW_3D":
            view = area.spaces.active.region_3d
            view.view_location = centre
            view.view_distance = 1.5 * max(size)
    model = folder / "model.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(model), compress=True, check_existing=False)
    return {**info, "model.blend": catalog.digest(model)}


def verify_link(folder, info):
    reset()
    col = _link(folder, info["collection"])
    dest = bpy.context.scene.collection
    first = _instance(dest, col, (0, 0, 0), 0, 1)
    spacing = info["pitch_m"] if info["key"].split("@")[0] in catalog.REPEATING else info["dimensions_m"][0]
    second = _instance(dest, col, (spacing, 0, 0), 0, 1)
    bpy.context.view_layer.update()
    for field, value in describe(col).items():
        if info[field] != value:
            raise ValueError(f"{folder}: {field} changed while reloading: {info[field]} -> {value}")
    if first.instance_collection != second.instance_collection or not col.library:
        raise ValueError("expected linked instances")
    bpy.data.objects.remove(second, do_unlink=True)
    return col


def setup_studio(scene, device):
    scene.render.engine = 'CYCLES'
    if device == "OPTIX":
        pref = bpy.context.preferences.addons["cycles"].preferences
        pref.compute_device_type = device
        pref.refresh_devices()
        for gpu in pref.devices:
            gpu.use = gpu.type == device
        if not any(gpu.use for gpu in pref.devices):
            raise ValueError("no OptiX device")
        scene.cycles.device = "GPU"
    else:
        scene.cycles.device = "CPU"
    scene.cycles.samples = 28
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 5
    scene.world = bpy.data.worlds.new("Studio")
    scene.world.node_tree.nodes["Background"].inputs["Color"].default_value = (.49, .5, .54, 1)
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = 'JPEG'
    scene.render.image_settings.quality = 97


def light(scene, centre, extent):
    lamps = {}
    for label, delta, power, radius, rgb in (
        ("Day", (-.86, -.94, 1.38), 57, .92, (1, .91, .78)),
        ("Window", (1, -.4, .52), 13, 1.2, (.80, .9, 1)),
        ("Rim", (.55, .94, .94), 52, .78, (1, .95, .8)),
    ):
        data = bpy.data.lights.new(label, 'AREA')
        data.energy = power * extent**2
        data.size = radius * extent
        data.color = rgb
        obj = bpy.data.objects.new(label, data)
        lamps[label] = obj
        scene.collection.objects.link(obj)
        obj.location = centre + Vector(delta) * extent
        obj.rotation_euler = (centre - obj.location).to_track_quat('-Z', 'Y').to_euler()
    return lamps


def photograph(folder, col, name, device):
    scene = bpy.context.scene
    setup_studio(scene, device)
    centre, size, points = bounds(col)
    _, direction, aspect = VIEWS[name]
    extent = max(size)
    light(scene, centre, extent)
    bpy.ops.mesh.primitive_plane_add(size=extent * 400, location=(0, 0, -.003 if name != "turf" else -.11))
    mat = bpy.data.materials.new("Muslin")
    neutral = (.16, .215, .235, 1) if name == "rail" else (.56, .455, .322, 1)
    mat.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = neutral
    bpy.context.object.data.materials.append(mat)
    cam = bpy.data.cameras.new("Inspection")
    obj = bpy.data.objects.new(cam.name, cam)
    scene.collection.objects.link(obj)
    scene.camera = obj
    cam.type = 'ORTHO'
    cam.dof.use_dof = False
    obj.location = centre + Vector(direction).normalized() * extent * 3
    obj.rotation_euler = (centre - obj.location).to_track_quat('-Z', 'Y').to_euler()
    inverse = obj.rotation_euler.to_matrix().transposed()
    frame = [inverse @ (p - centre) for p in points]
    cam.ortho_scale = 2.16 * max(max(abs(p.x), aspect * abs(p.y)) for p in frame)
    scene.render.resolution_x = 1280
    scene.render.resolution_y = round(1280 / aspect)
    scene.render.filepath = str(folder / "preview.jpg")
    bpy.ops.render.render(write_still=True)


def main(args):
    if bpy.app.version[:2] != (5, 3):
        raise ValueError(catalog.RENDERER)
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="cmd", required=True)
    build = commands.add_parser("build")
    build.add_argument("--device", choices=["CPU", "OPTIX"], required=True)
    build.add_argument("--out", type=Path, required=True)
    build.add_argument("keys", nargs="+")
    commands.add_parser("verify").add_argument("keys", nargs="+")
    opts = parser.parse_args(args)
    for key in opts.keys:
        parts = catalog.split_key(key)
        if opts.cmd == "verify":
            info = catalog.check_asset(catalog.LIBRARY, key)
            verify_link(catalog.LIBRARY.joinpath(*parts), info)
        else:
            root = opts.out.resolve()
            folder = root.joinpath(*parts)
            folder.mkdir(parents=True, exist_ok=False)
            info = save(folder, key)
            col = verify_link(folder, info)
            photograph(folder, col, parts[0], opts.device)
            info["preview.jpg"] = catalog.digest(folder / "preview.jpg")
            (folder / "asset.json").write_text(json.dumps(info, indent=2) + "\n", encoding="utf8")
            catalog.check_asset(root, key)
        print("VERIFIED", key, info["dimensions_m"], info["objects"], flush=True)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--") + 1:])
