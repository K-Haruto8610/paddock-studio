"""Test closed and open starting gate triangles against all body shells."""
import argparse
from hashlib import sha256
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Quaternion
from mathutils.bvhtree import BVHTree
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'film36'))
import check_horses as check

shot = check.shot
from racefilm.clock import GATE


def gate(base, item):
    """Read the Alembic exported to UE, then apply the same sloping-track placement."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    path = base / 'props' / (item['name'] + '.abc')
    bpy.ops.wm.alembic_import(filepath=str(path), as_background_job=False, set_frame_range=False)
    obj, = bpy.context.scene.objects
    vertices = check.vertices(obj.data)[:, [0,2,1]]*[1,1,-1]
    if not (np.allclose(vertices.min(axis=0),item['lo']) and np.allclose(vertices.max(axis=0),item['hi'])):
        raise ValueError('Alembic does not match the selected gate')
    transform, = item["transforms"]
    first,second = shot.read(base/'work/route.json')[:2]
    dx,dy,dz = [second[i]-first[i] for i in (0,2,1)]
    tilt = math.atan2(dz,math.hypot(dx,dy))
    z,w = transform[5:7]
    s,c = math.sin(tilt/2),math.cos(tilt/2)
    matrix = np.array(Quaternion((w*c,w*s,z*s,z*c)).normalized().to_matrix())
    world = ((vertices*transform[7:]) @ matrix.T + transform[:3]) * [.01,-.01,.01]
    triangles = np.empty((len(obj.data.polygons),3),np.int32)
    obj.data.loops.foreach_get('vertex_index',triangles.ravel())
    return BVHTree.FromPolygons(world,triangles,all_triangles=True)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('base',type=Path)
    base = p.parse_args(sys.argv[sys.argv.index('--')+1:]).base
    props = shot.read(base/'props/equipment.json')
    frames = shot.read(base/'frames.json')
    plan = shot.read(base/'work/complete-plan.json')
    shot.check_timing(plan, frames)
    if props['id'] != plan['race']['id'] or frames[0]['src'] >= 0:
        raise ValueError('Choose the race directory with the approved release timing')
    opened, = [item for item in props['items'] if item['role']=='Gate']
    versions = [props['closed'],opened]
    grilles = [gate(base,item) for item in versions]
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = 'CYCLES'
    actors = shot.bind(base/'work',scene,shot.Shoot(["horse@v1","hooded@v1"]))
    shells = {n:check.Shell(a) for n,a in actors.items()}
    samples = shot.toe_samples(next(iter(actors.values())))
    conflicts = []
    for i,frame in enumerate(frames[:GATE+3]):
        state = int(frame['src']>=0)
        if frame['i']!=i or [h['n'] for h in frame['field']]!=list(actors):
            raise ValueError('Inconsistent runners')
        tick = shot.stage(frame, True)
        for h in frame['field']:
            n = h['n']
            pose = shot.pose(actors[n],h,samples,tick)
            body = shells[n].points(actors[n],pose)
            hits = grilles[state].overlap(BVHTree.FromPolygons(body,shells[n].faces))
            if hits:
                conflicts.append((i,n,len(hits)))
    report = dict(actors=len(actors),closed=GATE,opening=3,
                  frames_sha256=sha256((base/'frames.json').read_bytes()).hexdigest(),
                  script_sha256=sha256(Path(shot.__file__).read_bytes()).hexdigest(),
                  gates=[a['name'] for a in versions],intersections=conflicts)
    (base/'horse-gate.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    if conflicts:
        raise ValueError(f'Gate touches body at {conflicts[:10]}')
    print('Checked',(GATE+3)*len(actors),'horse bodies against the sloped gate meshes')


if __name__ == '__main__':
    main()
