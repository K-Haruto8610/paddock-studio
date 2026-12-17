"""Create a reusable course collection and photograph it only after a fresh reload."""
import argparse
import json
import math
import os
from pathlib import Path
import shutil
import sys
import time

import bpy
import numpy as np
from mathutils import Vector
from bpy_extras.object_utils import world_to_camera_view

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / "library_src")]
import course_ground
import course_rails
import course_venues
from asset_library import catalog
from build_asset import setup_studio, light
from inspect_textiles import linen
from study_racecourse import gpu_slot
from course_link import link_course


def write(path, document):
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def assemble(src, folder):
    d = catalog.read(src)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    parent = bpy.data.collections.new('PS.course.'+d['id'])
    bpy.context.scene.collection.children.link(parent)
    parent.asset_mark()
    parent.asset_data.description = d['venue'] + ' ' + d['plan']
    for key in ('id', 'slug', 'venue', 'kind', 'distance', 'left', 'width', 'elevationScale'):
        parent[key] = d[key]
    parent['master_ids'] = ','.join(r['id'] for r in d['races'])
    parent['route_sha256'] = catalog.digest(src)
    corners = course_venues.base_extent(d)
    ext = course_ground.build(parent, d, corners)
    course_rails.build(parent, d)
    course_venues.build(parent, d)
    # Frame the raised stand as well as the pillow rim. No camera or lamps in the asset.
    margin = [[x, y, z] for x, y in corners for z in (0., 64.)]
    if not np.isfinite(ext).all() or np.max(np.abs(ext[:, 2])) > 100:
        raise ValueError("ground height out of bounds")
    frame = np.vstack([ext[::8], margin])
    bpy.context.view_layer.update()
    folder.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(src, folder/'route.json')
    name = parent.name
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(folder/'model.blend'), compress=True, relative_remap=True)
    info = dict(id=d['id'], collection=name, objects=len(parent.all_objects),
                model_sha256=catalog.digest(folder/'model.blend'), route_sha256=catalog.digest(src),
                assets=sorted({Path(bpy.path.abspath(lib.filepath)).parent.parent.name for lib in bpy.data.libraries}),
                floor=d['ground'].low, frame=frame.round(3).tolist())
    write(folder/'set.json', info)


def studio(info, width, samples, device):
    scene = bpy.context.scene
    setup_studio(scene, device)
    scene.cycles.samples = samples
    scene.cycles.use_adaptive_sampling = False
    scene.cycles.seed = 340
    scene.cycles.max_bounces = 3
    scene.render.resolution_x = width
    scene.render.resolution_y = round(width/1.64)
    scene.render.threads_mode = 'FIXED'
    scene.render.threads = min(12, os.cpu_count() or 4)
    scene.render.image_settings.quality = 98
    scene.world.node_tree.nodes['Background'].inputs['Strength'].default_value = .60
    scene.view_settings.exposure = -.81
    view = Vector((.15, 1., 1.16)).normalized().to_track_quat('Z', 'Y')
    pts = [view.inverted() @ Vector(p) for p in info['frame']]
    lo = Vector([min(p[i] for p in pts) for i in range(3)])
    hi = Vector([max(p[i] for p in pts) for i in range(3)])
    centre = view @ ((lo+hi)*.5)
    extent = max((hi.x-lo.x)*1.065, (hi.y-lo.y)*1.64*1.12)
    cam = bpy.data.cameras.new("Overview")
    scene.camera = camera = bpy.data.objects.new("Overview", cam)
    scene.collection.objects.link(camera)
    cam.type, cam.ortho_scale, cam.clip_end = 'ORTHO', extent, extent*6.
    camera.rotation_euler = view.to_euler()
    camera.location = centre + view @ Vector((0, 0, extent*2))
    bpy.ops.mesh.primitive_plane_add(size=50, location=(0, 0, info['floor']-.12), rotation=(0, 0, .07))
    fabric = linen(wall=False, portrait=True)
    for n in fabric.node_tree.nodes:
        if n.type == 'BUMP':
            n.inputs["Distance"].default_value *= extent / 16.
    floor = bpy.context.object
    floor.scale = (extent/10.,)*3
    floor.data.materials.append(fabric)
    lamps = light(scene, centre, extent)
    for key, x, y, z, power, size, rgb in [
            ('Day', .63, .39, .89, 38, .53, (1, .91, .78)),
            ('Window', -.8, .4, .5, 9, .9, (.80, .90, 1)),
            ('Rim', .28, -.58, .72, 17, .49, (1, .85, .75))]:
        lamp = lamps[key]
        lamp.location = centre+Vector((x, y, z))*extent
        lamp.rotation_euler = (centre-lamp.location).to_track_quat('-Z', 'Y').to_euler()
        lamp.data.energy, lamp.data.size, lamp.data.color = power*extent**2, size*extent, rgb
    bpy.context.view_layer.update()
    return scene


def photograph(folder, options):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    d, info = catalog.read(folder/'route.json'), catalog.read(folder/'set.json')
    course = link_course(folder.parent, d['id'], preview=True)
    scene = studio(info, options.width, options.samples, options.device)
    image = folder/'preview.jpg'
    scene.render.filepath = str(image)
    with gpu_slot():
        bpy.ops.render.render(write_still=True)
    # Project the actual 3D route into the review camera. Keep the guide out of the scene.
    path = []
    for x, y, z, u, v in d['route'][::5]:
        p = world_to_camera_view(scene, scene.camera, Vector((x+u*d['width']/2, y+v*d['width']/2, z)))
        if not (0 < p.x < 1 and 0 < p.y < 1):
            raise ValueError('route cropped in overview')
        path.append([round(p.x*1000, 2), round((1-p.y)*1000/1.64, 2)])
    fields = ('id','venue','slug','code','elevationScale','kind','distance','races','left','surface','first','source')
    doc = {k:d[k] for k in fields}
    doc.update(path=path, samples=options.samples, width=options.width, preview_sha256=catalog.digest(image),
               model_sha256=info['model_sha256'], route_sha256=info['route_sha256'])
    centre, forward, out = course.sample(0, d['width']/2)
    direction = (forward*.93 - out*.48 + Vector((0, 0, .86))).normalized()
    scene.camera.rotation_euler = direction.to_track_quat('Z', 'Y').to_euler()
    scene.camera.location = centre + forward*4 + direction*135
    scene.camera.data.ortho_scale = d['width']*1.98
    scene.render.resolution_x = min(options.width, 1312)
    scene.render.resolution_y = round(scene.render.resolution_x/1.64)
    photo = folder/'start.jpg'
    scene.render.filepath = str(photo)
    with gpu_slot():
        bpy.ops.render.render(write_still=True)
    doc.update(start_sha256=catalog.digest(photo))
    write(folder/'view.json',doc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--paths', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--width', type=int, default=1640)
    parser.add_argument('--samples', type=int, default=16)
    parser.add_argument('--device', choices=['CPU','OPTIX'], default='OPTIX')
    parser.add_argument('--mode', choices=['build','render','both'], default='both')
    parser.add_argument('ids', nargs='*')
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    if bpy.app.version[:2] != (5,3):
        raise ValueError(catalog.RENDERER)
    for key in args.ids or sorted(p.stem for p in args.paths.glob('*.json')):
        folder = args.out.resolve()/key
        start = time.monotonic()
        print('BEGIN',key,flush=True)
        if args.mode != 'render':
            assemble((args.paths/(key+'.json')).resolve(), folder)
            print('BUILT',key,round(time.monotonic()-start,1),flush=True)
        if args.mode != 'build':
            photograph(folder, args)
        print('DONE',key,round(time.monotonic()-start,1),flush=True)


if __name__ == '__main__':
    main()
