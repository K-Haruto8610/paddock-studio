"""Export the 16-runner Champions Cup equipment in both pre-start and running states."""
import sys
from pathlib import Path
from math import radians
from hashlib import sha256
import numpy as np
import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from film36.export_props import (HERE, Palette, Piece, dump, write_abc, race_pack, opening,
                                 load_asset, read, gate_clearance)

RACE = '2026120607040211'
COURSE = 'chukyo-dirt-1800'


def position_stalls(asset, cards, released, left):
    # Front faces +Y after conversion. With the track turning left, stall
    # numbers increase along -X. Translate the labels rather than mirroring them.
    opening(asset, [tuple(p) for p in cards])
    stalls = [c for c in asset.children if 'horse_no' in c]
    for i,stall in enumerate(stalls if left else []):
        for board in [c for c in stall.children if c.name.startswith('Bib.')]:
            shift = 1.44*(len(stalls)-1-2*i)
            for o in board.all_objects:
                if o.parent:
                    raise ValueError('unexpected gate label hierarchy')
                o.location.x += shift
    pins = [o for o in asset.all_objects if 'outward_degrees' in o and 'Front' in o.name]
    if len(pins)!=2*len(cards):
        raise ValueError('incorrect gate door count')
    for pin in pins:
        pin.rotation_euler.z = radians(pin['outward_degrees']) if released else 0.


def export(source, out, web, *, job=None):
    """Share geometry conversion with the production command; keep AS38 input checks."""
    out.mkdir(parents=True, exist_ok=True)
    if job is not None:
        from racefilm.rig import bind
        course, race_id, sets = job['course_key'], job['race_id'], Path(job['sets'])
        race, asset_for = bind(web.parent,job)
    else:
        course, race_id, sets = COURSE,RACE,HERE.parents[1]/'work/AS34-courses'
        folder, binding, _ = race_pack.resolve(HERE.parents[1]/'work/AS30-races', RACE)
        race_pack.verify(folder, binding, required=race_pack.KEYS.values())
        variants = race_pack.colour_versions(folder,binding,HERE/'race_review/colours.json')
        for key, (sub, version) in variants.items():
            race_pack.verify(sub,version,required=[key])
        race, plan = binding['race'], read(web/'complete-plan.json')
        if (plan['race']['id']!=RACE or race['metres']!=1800 or race['surface']!='ダート'
                or plan['race']['name']!=race['race'] or plan['conditions']['weather']!=race['weather_code']
                or race['weather']!='曇' or race['going']!='重' or plan['conditions']['going']!=3
                or race['meeting']['courseDay']!=plan['conditions']['courseDay']
                or [[h['number'],h['gate']] for h in plan['race']['horses']]!=race['cards']):
            raise ValueError('race or entries differ')
        def asset_for(number,key):
            sub = variants[key][0] if key in variants else folder
            return load_asset(sub,key),sub.name
    base = read(source/(course+'.json'))
    field = read(web/'web.json')[0]['field']
    lanes = np.asarray([h['lane'] for h in field])
    n = len(race['cards'])
    if (len(field)!=n or n<2 or (job is None and n!=16) or lanes[1]<=lanes[0]
            or any(h['n']!=no or h['at']!=0 for h,(no,_) in zip(field,race['cards']))
            or not np.allclose(np.diff(lanes),lanes[1]-lanes[0])):
        raise ValueError('start positions')
    slots = {}
    for role,prefix in (('Gate','SM_Gate_Study_Module_'),('Post','SM_Slot_13_'),
                        ('Banner','SM_Slot_22_'),('LED','SM_Slot_16_')):
        slots[role], = [p for p in base['meshes'] if p['name'].startswith(prefix)]
    if [len(p['transforms']) for p in slots.values()] != [4,1,4,1]:
        raise ValueError('missing anchors')
    palette = Palette(out)
    palette.items = read(source/'palette.json')
    count = len(palette.items)
    route = read(sets/course/'route.json')
    left = route['left']
    if (left != (True if job is None else job['left']) or route['distance']!=race['metres']
            or route['surface']!=race['surface'] or route['venue']!=race['venue']
            or race['master_id'] not in [e['id'] for e in route['races']]):
        raise ValueError('wrong course')
    x,y,z,nx,ny = route['route'][0]
    gate_tr = list(slots['Gate']['transforms'][0])
    gate_tr[:3] = [100*(x+lanes.mean()*nx),-100*(y+lanes.mean()*ny),100*z]
    gate_tr[7] = (lanes[1]-lanes[0])/1.44
    # Leave room in front of the stationary plush horses' noses.
    gate_tr[8] = 1.25
    qz,qw = gate_tr[5:7]
    lateral = np.array([qw*qw-qz*qz,2*qw*qz,0.])
    order = (np.arange(n)-(n-1)*.5)*(-1 if left else 1)
    cells = gate_tr[:3] + order[:,None]*(144*gate_tr[7])*lateral
    actual = np.array([h['p'] for h in field])[:,[0,2,1]]*100
    error = float(np.linalg.norm(cells[:,:2]-actual[:,:2],axis=1).max())
    if error>.01:
        raise ValueError(('gate placement mismatch', error))
    items = []
    display = race_pack.display(race)
    for role,number,released in [('Gate','11',True),('Gate','11',False),('Post','13',False),
                                 ('Banner','22',False),('LED','16',False)]:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        key = race_pack.KEYS[number]
        asset,version = asset_for(number,key)
        if role == 'Gate':
            position_stalls(asset,race['cards'],released,left)
        if role == 'LED' and asset['display'] != display:
            raise ValueError(('board',asset['display']))
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        exclude = ('DisplayBase','Infield.Base')
        objects = [o for c in asset.children if not c.name.startswith(exclude) for o in c.all_objects
                   if not (role=='LED' and o.type=='CURVES' and '.Fluff' in o.name)]
        zero = Matrix.Translation((0.,0.,-.196)) if role=='LED' else Matrix.Identity(4)
        part = Piece(palette,role)
        part.collect(objects,zero,graph)
        arrays = part.finish()
        v,tri,dyes,_ = arrays
        h = sha256()
        for a in arrays:
            h.update(a)
        coords = v[:,[0,2,1]]*[1,1,-1]
        name = ('SM_CC_' if job is None else 'SM_Race_')+role+'_'+h.hexdigest()[:14]
        tr = [gate_tr] if role=='Gate' else slots[role]['transforms']
        mesh = dict(name=name,role=role,source=key,version=version,
                    replaces=slots[role]['name'],count=len(slots[role]['transforms']),
                    transforms=tr,lo=coords.min(0).tolist(),hi=coords.max(0).tolist(),
                    triangles=len(tri),vertices=len(v),materials=np.unique(dyes).tolist())
        if role=='Gate' and not released:
            closed = mesh
        else:
            items.append(mesh)
        print(name,len(tri),mesh['lo'],mesh['hi'],flush=True)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        write_abc(out,name,arrays)
    dump(out/'palette.json',palette.items)
    dump(out/'equipment.json',dict(id=race_id,course=course,items=items,closed=closed,original_dyes=count,
         race=race['race'],cards=race['cards'],display=display,max_gate_error_cm=error,
         model_sha256=base['model_sha256'],route_sha256=base['route_sha256']))
    print('EXPORTED',len(items),len(palette.items),'dyes',error,'cm',flush=True)
    gate_clearance(source,out,course,sets=sets if job is not None else None)


if __name__ == '__main__':
    export(*(Path(x).resolve() for x in sys.argv[sys.argv.index('--')+1:]))
