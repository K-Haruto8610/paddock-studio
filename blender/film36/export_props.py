"""Export just the approved JF assets, with a released gate and updated LED lamps.

Blender 5.3 -b --factory-startup -P blender/film36/export_props.py -- SOURCE OUTPUT [PLAN]
Use AS35/export, AS36/props and the saved JF1600/work prediction folder.
Omit PLAN only to regenerate the gate clearance mesh on its own.
"""
from hashlib import sha256
from math import radians
from pathlib import Path
import json
import sys

import bpy
import numpy as np
from mathutils import Matrix

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE/'library_src'))
from export_ue_courses import Palette, Piece, dump, write_abc
import race_pack
from check_trackside import opening
from grandstands import _led_row


RACE = '2026121309050411'
COURSE = 'hanshin-outer-1600'


def read(path):
    return json.loads(path.read_bytes())


def load_asset(folder, key):
    folder = folder.joinpath(*key.split('@'))
    label = read(folder/'asset.json')['collection']
    with bpy.data.libraries.load(str(folder/'model.blend'), link=False) as (_, dest):
        dest.collections = [label]
    asset, = dest.collections
    bpy.context.scene.collection.children.link(asset)
    bpy.context.view_layer.update()
    return asset


def light_lamps(asset, text):
    class Lenses:
        def part(self, name, pigment, xyz, make, *args):
            lamp = asset.children['Infield.Board'].objects[name]
            mesh = make(name, *args)
            mesh.materials.append(lamp.data.materials[0])
            lamp.data = mesh
    _led_row(Lenses(), '2', 2.471, .020, 2.581, text, .06225)


def gate_clearance(source, out, course, *, sets=None):
    """Open only the short inner rail section intersected by the left wheel."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    base = read(source/(course+'.json'))
    rail, = [m for m in base['meshes'] if m['group'] == 'Course.Rails']
    route = read((sets or HERE.parents[1]/'work/AS34-courses')/course/'route.json')
    x, y, z, dx, dy = route['route'][0]
    path = source/(rail['name']+'.abc')
    bpy.ops.wm.alembic_import(filepath=str(path), as_background_job=False, set_frame_range=False)
    obj, = bpy.context.scene.objects
    m = obj.data
    v = np.empty((len(m.vertices), 3), np.float32)
    m.vertices.foreach_get('co',v.ravel())
    coords = v[:,[0,2,1]] * [1,1,-1]
    offsets = coords*.01 - [x,-y,z]
    lateral = offsets @ np.array([dx,-dy,0.])
    travel = offsets @ np.array([dy,dx,0.])
    faces = np.empty((len(m.polygons),3),np.int32)
    m.loops.foreach_get('vertex_index',faces.ravel())
    uv = np.empty((len(m.loops),2),np.float32)
    m.uv_layers[0].data.foreach_get('uv',uv.ravel())
    dyes = (np.floor(32*uv[:,0])+np.floor(32-32*uv[:,1])*32).astype(np.int32)[::3]
    smooth = np.empty(len(faces),bool)
    m.polygons.foreach_get('use_smooth',smooth)
    # Two cross sections and a single inclined support inside the gate.
    near = (np.abs(travel)<2.1) & (np.abs(lateral)<.8)
    cut = np.any(near[faces],axis=1)
    posts = cut & (dyes == 24)
    legs, remap = np.unique(faces[posts].ravel(), return_inverse=True)
    edge = np.intersect1d(faces[cut],faces[~cut])
    # Chukyo's closest supports stand at +/-4 m. They can stay in place.
    expected = (24,0,96) if course=='chukyo-dirt-1800' else (24,16,100)
    if sets is None and (len(edge),len(legs),sum(cut)) != expected:
        raise ValueError(('unexpected rail topology',len(edge),len(legs),sum(cut)))
    if sets is not None and not cut.any():
        # The mesh may keep unused vertices where the starting chute meets
        # the home straight. Only vertices referenced by triangles matter.
        refs = np.unique(faces.ravel())
        distance = float(np.min(np.abs(travel[refs[np.abs(lateral[refs]) < .8]])))
        if distance < 2.1:
            raise ValueError('unclipped rail')
        dump(out/'clearance.json',dict(name=rail['name'], replaces=rail['name'],
            lo=rail['lo'],hi=rail['hi'],min_clearance_m=distance))
        return
    # Alembic reads back as Z-up. write_abc uses the engine axis order.
    pos = [v]
    tris, pigment, flags = [faces[~cut]], [dyes[~cut]], [smooth[~cut]]
    n = len(v)
    for sign in (-1,1):
        ring = edge[travel[edge]*sign > 0]
        # At a junction on the Nakayama inner track the adjacent ribbon
        # already clips one of the twelve perimeter vertices.
        if len(ring) not in ((11,12) if sets is not None else (12,)):
            raise ValueError('broken cross section')
        centre = v[ring].mean(0)
        if sign < 0:
            ring = ring[::-1]
        cap = np.column_stack([np.full(len(ring),n),ring,np.roll(ring,-1)])
        if not len(legs):
            pos.append(centre[None,:])
            tris.append(cap)
            pigment.append(np.full(len(ring),23))
            flags.append(np.zeros(len(ring),bool))
            n += 1
            continue
        top = legs[offsets[legs,2]>.75]
        if len(top)!=8:
            raise ValueError('support was clipped')
        replacement = v[legs]+(centre-v[top].mean(0))
        pos.extend((centre[None,:], replacement))
        tris.extend((cap,remap.reshape(-1,3)+n+1))
        pigment.extend((np.full(len(ring),23),dyes[posts]))
        flags.extend((np.zeros(len(ring),bool),smooth[posts]))
        n += 17
    v = np.concatenate(pos)
    used, faces = np.unique(np.concatenate(tris).ravel(),return_inverse=True)
    v = np.ascontiguousarray(v[used])
    coords = v[:,[0,2,1]] * [1,1,-1]
    offsets = coords*.01 - [x,-y,z]
    lane = offsets @ np.array([dx,-dy,0.])
    along = offsets @ np.array([dy,dx,0.])
    distance = float(np.min(np.abs(along[np.abs(lane)<.8])))
    if distance < 2.1:
        raise ValueError('gate rail intersection')
    arrays = v, faces.reshape(-1,3).astype(np.int32), np.concatenate(pigment), np.concatenate(flags)
    h = sha256()
    for a in arrays:
        h.update(a)
    prefix = 'SM_CC_Rails_' if course=='chukyo-dirt-1800' else 'SM_JF_Rails_'
    name = ('SM_Race_Rails_' if sets is not None else prefix)+h.hexdigest()[:14]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    write_abc(out,name,arrays)
    dump(out/'clearance.json',dict(name=name, replaces=rail['name'],
         lo=coords.min(0).tolist(),hi=coords.max(0).tolist(),min_clearance_m=distance))
    print('GATE CLEARANCE',name,distance,'m',len(v),len(faces)//3,flush=True)


def main(source, out, web):
    out.mkdir(parents=True, exist_ok=True)
    base = read(source/(COURSE+'.json'))
    folder, binding, _ = race_pack.resolve(HERE.parents[1]/'work/AS30-races', RACE)
    race_pack.verify(folder, binding, required=race_pack.KEYS.values())
    variants = race_pack.colour_versions(folder, binding, HERE/'race_review/colours.json')
    for key, (path, version) in variants.items():
        race_pack.verify(path, version, required=[key])
    race = binding['race']
    plan = read(web/'complete-plan.json')
    if (plan['race']['id'] != RACE or race['metres'] != 1600 or race['surface'] != '芝'
            or plan['race']['name'] != race['race'] or plan['conditions']['weather'] != 'cloudy'
            or plan['conditions']['going'] != 1 or race['meeting']['courseDay'] != plan['conditions']['courseDay']
            or [list((h['number'],h['gate'])) for h in plan['race']['horses']] != race['cards']):
        raise ValueError('race or entries differ')
    field = read(web/'web.json')[0]['field']
    lanes = np.asarray([h['lane'] for h in field])
    if (len(field) != 18 or any(h['n'] != n or h['at'] != 0 for h, (n, _) in zip(field, race['cards']))
            or not np.allclose(np.diff(lanes), 1.36)):
        raise ValueError('start positions')
    slots = {}
    for role, prefix in (('Gate','SM_Gate_Study_Module_'), ('Post','SM_Slot_13_'),
                         ('Banner','SM_Slot_22_'), ('LED','SM_Slot_16_')):
        slots[role], = [part for part in base['meshes'] if part['name'].startswith(prefix)]
    if [len(p['transforms']) for p in slots.values()] != [4,1,4,1]:
        raise ValueError('missing anchors')
    palette = Palette(out)
    palette.items = read(source/'palette.json')
    count = len(palette.items)
    route = read(HERE.parents[1]/'work/AS34-courses'/COURSE/'route.json')
    if route['left'] or route['distance'] != race['metres']:
        raise ValueError('wrong course')
    x, y, z, nx, ny = route['route'][0]
    gate_tr = list(slots['Gate']['transforms'][0])
    gate_tr[:3] = [100*(x+lanes.mean()*nx),-100*(y+lanes.mean()*ny),100*z]
    gate_tr[7] = (lanes[1]-lanes[0]) / 1.44
    # Gate local X follows the outward direction and the forward axis is +Y in UE.
    qz, qw = gate_tr[5:7]
    along = np.asarray([qw*qw-qz*qz, 2*qw*qz, 0.])
    cells = gate_tr[:3] + (np.arange(18)-8.5)[:,None] * (144*gate_tr[7]) * along
    actual = np.array([h['p'] for h in field])[:, [0,2,1]] * 100
    error = float(np.linalg.norm(cells[:,:2]-actual[:,:2],axis=1).max())
    if error > .01:
        raise ValueError(('gate placement mismatch', error))
    items = []
    for role, number in [('Gate','11'),('Post','13'),('Banner','22'),('LED','16')]:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        key = race_pack.KEYS[number]
        sub = variants[key][0] if key in variants else folder
        asset = load_asset(sub, key)
        if role == 'Gate':
            opening(asset, [tuple(p) for p in race['cards']])
            pivots = [o for o in asset.all_objects if 'outward_degrees' in o and 'Front' in o.name]
            if len(pivots) != 36:
                raise ValueError('incorrect gate door count')
            for pin in pivots:
                pin.rotation_euler.z = radians(pin['outward_degrees'])
        if role == 'LED':
            light_lamps(asset, '曇  良')
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        exclude = ('DisplayBase','Infield.Base')
        objects = [o for c in asset.children if not c.name.startswith(exclude) for o in c.all_objects
                   if not (role == 'LED' and o.type == 'CURVES' and '.Fluff' in o.name)]
        print(role, len(objects), [c.name for c in asset.children], flush=True)
        zero = Matrix.Translation((0.,0.,-.196)) if role == 'LED' else Matrix.Identity(4)
        part = Piece(palette, role)
        part.collect(objects,zero,graph)
        arrays = part.finish()
        v, tri, dyes, _ = arrays
        h = sha256()
        for a in arrays:
            h.update(a)
        coords = v[:, [0,2,1]] * [1, 1, -1]
        name = 'SM_JF_'+role+'_'+h.hexdigest()[:14]
        tr = [gate_tr] if role == 'Gate' else slots[role]['transforms']
        items.append(dict(name=name, role=role, source=key, version=sub.name,
                          replaces=slots[role]['name'], count=len(slots[role]['transforms']),
                          transforms=tr, lo=coords.min(0).tolist(), hi=coords.max(0).tolist(),
                          triangles=len(tri), vertices=len(v), materials=np.unique(dyes).tolist()))
        print(role, len(tri), items[-1]['lo'], items[-1]['hi'], flush=True)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        write_abc(out, name, arrays)
    dump(out/'palette.json',palette.items)
    dump(out/'equipment.json',dict(id=RACE,course=COURSE,items=items,original_dyes=count,
         race=race['race'],cards=race['cards'],display='芝 1600m / 曇  良',max_gate_error_cm=error,
         model_sha256=base['model_sha256'],route_sha256=base['route_sha256']))
    print('EXPORTED',len(items),len(palette.items),'dyes',error,'cm',flush=True)


if __name__ == '__main__':
    args = [Path(x).resolve() for x in sys.argv[sys.argv.index('--')+1:]]
    if len(args) == 3:
        main(*args)
    gate_clearance(*args[:2],COURSE)
