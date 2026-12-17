"""Build, reload, verify and photograph racecourse collections in a separate studio.
Run from Blender with -- --out <new directory> --width 1536 --samples 32 09 10 ...
"""

import argparse
import json
import math
import os
from contextlib import contextmanager, nullcontext
from pathlib import Path
import sys
import tempfile
import time

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_asset as workshop
from asset_library import catalog
from inspect_textiles import linen
from racecourse_views import FRAMING, STUDIES


@contextmanager
def gpu_slot():
    """The workshop and artists can submit studies concurrently on one Windows GPU."""
    if os.name != 'nt':
        yield
        return
    import msvcrt
    with (Path(tempfile.gettempdir()) / "paddock-studio-cycles.lock").open('a+b') as f:
        f.seek(0)
        deadline = time.monotonic() + 1200
        while True:
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(.5)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)


def studio(col, number, scene, centre, size, scale, direction):
    """Keep floor, stepped display, sky and light sources out of saved models."""
    floor = centre.z - size.z / 2 - .00045 * scale
    cloth = linen(wall=False, portrait=True)
    wall = linen(wall=True, portrait=False)
    for mat in (cloth, wall):
        for node in mat.node_tree.nodes:
            if node.type == 'BUMP':
                node.inputs["Distance"].default_value *= scale / 9
                node.inputs["Strength"].default_value *= .6
    if number == '25':
        mix = next(n for n in wall.node_tree.nodes if n.type == 'MIX_RGB')
        mix.inputs[1].default_value = (.26, .44, .69, 1)
        mix.inputs[2].default_value = (.43, .62, .85, 1)

    def panel(pos, rotation, mat):
        bpy.ops.mesh.primitive_plane_add(size=100, location=pos, rotation=rotation)
        obj = bpy.context.object
        obj.scale = (scale / 9,) * 3
        obj.data.materials.append(mat)

    panel((centre.x, centre.y, floor), (0, 0, .06), cloth)
    rear = centre.y + size.y / 2 + scale * .42
    if abs(direction.x) < .5 and direction.z < .5:
        panel((centre.x, rear, floor), (math.pi/2, 0, 0), wall)
    if 'shelf_y' in col:
        y, z = col['shelf_y'], col['shelf_z']
        # A small vertical bevel at the break keeps the linen continuous.
        bpy.ops.mesh.primitive_cube_add(size=2, location=(centre.x, (rear+y)/2, (floor+z)/2))
        shelf = bpy.context.object
        shelf.scale = (scale / 9,) * 3
        for v in shelf.data.vertices:
            v.co.x *= 20
            v.co.y *= (rear-y)*4.5 / scale
            v.co.z *= (z-floor)*4.5 / scale
        bevel = shelf.modifiers.new("Cloth fold", 'BEVEL')
        bevel.width = .04
        bevel.segments = 6
        shelf.data.materials.append(cloth)

    # Local weather copies can already own the names Window and Rim.
    lamps = workshop.light(scene, centre, scale)
    for name, offset, energy, radius, color in [
        ("Day", (-.82, -.48, 1.06), 46, .80, (1, .91, .78)),
        ("Window", (.46, -.88, .46), 11, .89, (1, .965, .91)),
        ("Rim", (-.35, .39, .82), 19, .50, (1, .85, .69)),
    ]:
        lamp = lamps[name]
        lamp.location = centre + Vector(offset) * scale
        lamp.rotation_euler = (centre - lamp.location).to_track_quat('-Z', 'Y').to_euler()
        lamp.data.energy = energy * scale**2
        lamp.data.size = radius * scale
        lamp.data.color = color
    scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value = .82
    scene.view_settings.exposure = -.34 if number in ('10', '14', '17') else .13


def photograph(folder, col, number, options):
    scene = bpy.context.scene
    workshop.setup_studio(scene, options.device)
    scene.cycles.samples = options.samples
    scene.cycles.seed = 65
    if number in ('11', '12', '13', '22'):
        scene.cycles_curves.shape = 'THICK'
    scene.cycles.use_adaptive_sampling = False
    scene.render.resolution_x = options.width
    scene.render.resolution_y = round(options.width/1.5)
    scene.render.threads_mode = 'FIXED'
    scene.render.threads = min(os.cpu_count() or 4, 10)
    scene.render.image_settings.quality = 98
    centre, size, points = workshop.bounds(col)
    direction = Vector(options.view or STUDIES[number][2]).normalized()
    view = (-direction).to_track_quat('-Z', 'Y')
    local = [view.inverted() @ (p-centre) for p in points]
    xmin, xmax = min(p.x for p in local), max(p.x for p in local)
    ymin, ymax = min(p.y for p in local), max(p.y for p in local)
    fill, shift = FRAMING[number]
    scale = max((xmax-xmin)/fill, 1.5*(ymax-ymin)/min(fill, .984 - 2*abs(shift)))
    cam = bpy.data.cameras.new("Study")
    camera = bpy.data.objects.new("Study", cam)
    scene.collection.objects.link(camera)
    scene.camera = camera
    cam.type = 'ORTHO'
    cam.ortho_scale = scale
    cam.clip_end = scale * 10
    cam.dof.use_dof = False
    camera.rotation_euler = view.to_euler()
    camera.location = centre + view @ Vector(((xmax+xmin)/2, (ymax+ymin)/2+shift*scale/1.5, scale*3))
    if number == '14':
        # The approved swatch has a close, oblique view along the hoofprints.
        cam.type = 'PERSP'
        cam.lens = 62
        camera.location = centre + Vector((-.17, -2.48, -.092)) + direction * 10.37
    if number == '17':
        cam.ortho_scale = 10.08
        camera.location = Vector((-2.70, -.30, .623)) + direction*scale*3
    if number == '25':
        cam.ortho_scale = 13.6
        camera.location = Vector((0, 0, 2.25)) + direction*scale*3
    studio(col, number, scene, centre, size, scale, direction)
    scene.render.filepath = str(folder/'preview.jpg')
    with (gpu_slot() if options.device == "OPTIX" else nullcontext()):
        bpy.ops.render.render(write_still=True)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--width', type=int, required=True)
    parser.add_argument('--samples', type=int, required=True)
    parser.add_argument('--device', choices=['CPU', 'OPTIX'], default='OPTIX')
    parser.add_argument('--view', type=float, nargs=3)
    parser.add_argument('studies', nargs='+', choices=STUDIES)
    options = parser.parse_args(argv)
    if bpy.app.version[:2] != (5, 3):
        raise ValueError(catalog.RENDERER)
    for number in options.studies:
        name = STUDIES[number][0]
        root = options.out.resolve()
        key = name + '@v1'
        folder = root / name / 'v1'
        folder.mkdir(parents=True, exist_ok=False)
        info = workshop.save(folder, key)
        col = workshop.verify_link(folder, info)
        photograph(folder, col, number, options)
        info['preview.jpg'] = catalog.digest(folder/'preview.jpg')
        (folder/'asset.json').write_text(json.dumps(info, indent=2)+'\n', encoding='utf8')
        catalog.check_asset(root, key)
        print("VERIFIED", number, key, info['objects'], info['dimensions_m'], flush=True)


if __name__ == '__main__':
    main(sys.argv[sys.argv.index('--')+1:])
