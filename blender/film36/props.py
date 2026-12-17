"""Rebake the contact atlas with Python + Pillow, then install the JF race props in UE.

python blender/film36/props.py D:/AS36 D:/AS35/export
In the *working copy*, after loading /Game/Courses/hanshin_outer_1600:
    props.install(root, transfer)
    props.clear_gate(root, transfer)
"""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys


def read(path):
    return json.loads(path.read_bytes())


def prepare(root, exports):
    import numpy as np
    from PIL import Image

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'ue_courses'))
    import contact
    folder = root/'props'
    equipment = read(folder/'equipment.json')
    data = read(exports/(equipment['course']+'.json'))
    for field in ('model_sha256', 'route_sha256'):
        if data[field] != equipment[field]:
            raise ValueError('different course')
    dyes = read(exports/'palette.json')
    if dyes != read(folder/'palette.json')[:equipment['original_dyes']]:
        raise ValueError('dye table mismatch')
    atlas = np.zeros((contact.SIZE, contact.SIZE), dtype=np.float32)
    clear = np.zeros_like(atlas) if 'closed' in equipment else None
    counts = Counter()
    swapped = {p['replaces']:p for p in equipment['items']}
    fixed = []
    for mesh in data['meshes']:
        if mesh['group'] in ('Field','Courses'):
            fixed.append(mesh['name'])
        kind = contact.kind(mesh)
        if not kind:
            continue
        part = swapped.pop(mesh['name'], mesh)
        for tr in part['transforms']:
            contact.footprint(atlas, kind, part['lo'], part['hi'], tr)
            if clear is not None and kind!='gate':
                contact.footprint(clear, kind, part['lo'], part['hi'], tr)
            counts[kind] += 1
    if swapped or not fixed or counts['gate'] != 1 or counts['stand'] != 1 or counts['slot'] != 6:
        raise ValueError((swapped, fixed, counts))
    img = np.rint((1-atlas)*255).astype(np.uint8)
    tag = ('jf_' if clear is None else 'cc_')+sha256(img.tobytes()).hexdigest()[:12]
    Image.fromarray(img).convert('RGB').save(folder/('AO_'+tag+'.png'))
    ground = dict(name=tag,meshes=fixed)
    if clear is not None:
        clear_img = np.rint((1-clear)*255).astype(np.uint8)
        ground['clear'] = 'empty_'+sha256(clear_img.tobytes()).hexdigest()[:12]
        Image.fromarray(clear_img).convert('RGB').save(folder/('AO_'+ground['clear']+'.png'))
    (folder/'ground.json').write_text(json.dumps(ground,indent=2)+'\n',encoding='utf8')
    print('ground', tag, fixed, dict(counts))


def install(root, t):
    """Install only in a separate shooting project. Never edit the approved AS35 release."""
    import unreal as u

    root = Path(root).resolve()
    folder = root/'props'
    if Path(u.Paths.convert_relative_path_to_full(u.Paths.project_dir())).resolve() != root/'Paddock':
        raise ValueError('Use the dedicated shooting project')
    t.exports = folder
    spec = read(folder/'equipment.json')
    ground = read(folder/'ground.json')
    old, surfaces = [], []
    items = spec['items']
    scene = t.actors.get_all_level_actors()
    for p in items:
        found = [a for a in scene if a.get_actor_label().startswith('PS_'+p['replaces']+'_')]
        previous = [a for a in scene if a.get_actor_label().startswith('AS36_'+p['role']+'_')]
        if (len(found),len(previous)) not in ((p['count'],0), (0,len(p['transforms']))):
            raise ValueError((p['role'], len(found),len(previous)))
        old.extend(found+previous)
    for name in ground['meshes']:
        batch = [a for a in scene if a.get_actor_label().startswith('PS_'+name+'_')]
        if not batch:
            raise ValueError('missing surface '+name)
        surfaces.extend(batch)
    loaded = [(p,t.mesh(p)) for p in items]
    felt = t.textile(t.palette_image(read(folder/'palette.json')))
    surface = t.field_material(ground['name'], felt)
    for a in surfaces:
        a.static_mesh_component.set_material(0,surface)
    t.actors.destroy_actors(old)
    result = {}
    for part, mesh in loaded:
        role = part['role']
        for i,tr in enumerate(part['transforms']):
            label = 'AS36_'+role+'_'+format(i,'02d')
            q = u.Quat(*tr[3:7])
            actor = t.spawn(u.StaticMeshActor,label,t.V(*tr[:3]),q.rotator())
            actor.set_actor_scale3d(t.V(*tr[7:]))
            comp = actor.static_mesh_component
            comp.set_static_mesh(mesh)
            comp.set_material(0,felt)
            actor.set_folder_path('Paddock/Race/'+role)
            if comp.get_editor_property('static_mesh').get_name() != part['name']:
                raise ValueError('mesh mismatch '+label)
            result[label] = actor
    remaining = {a.get_actor_label() for a in t.actors.get_all_level_actors()}
    if not result.keys() <= remaining or any(s.startswith('PS_'+p['replaces']+'_')
                                             for s in remaining for p in items):
        raise ValueError('equipment count mismatch')
    u.SystemLibrary.execute_console_command(result['AS36_Gate_00'], 'Editor.AsyncAssetCompilationFinishAll')
    t.note('JF equipment',spec['race'],spec['display'],len(spec['cards']),list(result),ground['name'])
    return result


def clear_gate(root, t):
    """Swap the single rail mesh in the working level, preserving the race equipment."""
    import unreal as u

    root = Path(root).resolve()
    if Path(u.Paths.convert_relative_path_to_full(u.Paths.project_dir())).resolve() != root/'Paddock':
        raise ValueError('Use the dedicated shooting project')
    folder = root/'props'
    info = read(folder/'clearance.json')
    scene = {a.get_actor_label():a for a in t.actors.get_all_level_actors()}
    if 'AS36_Gate_00' not in scene:
        raise ValueError('race gate missing')
    rail, = [a for key,a in scene.items() if key.startswith('PS_'+info['replaces']+'_')]
    component = rail.static_mesh_component
    if component.get_editor_property('static_mesh').get_name() not in (info['name'],info['replaces']):
        raise ValueError('unexpected rail source')
    if info['name']==info['replaces']:
        t.note('original rail clears gate',info['min_clearance_m'])
        return
    original = t.exports
    try:
        t.exports = folder
        mesh = t.mesh(info)
    finally:
        t.exports = original
    component.set_static_mesh(mesh)
    component.set_material(0,t.load('/Game/Textiles/M_Felt'))
    u.SystemLibrary.execute_console_command(rail,'Editor.AsyncAssetCompilationFinishAll')
    if component.get_editor_property('static_mesh').get_name() != info['name']:
        raise ValueError('replacement failed')
    t.note('JF clearance', info['name'], info['min_clearance_m'])


if __name__ == '__main__':
    prepare(Path(sys.argv[1]), Path(sys.argv[2]))
