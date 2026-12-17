"""Export a checked Blender course to static Alembic pieces and UE centimetre instances.

Blender 5.3, --root <course library> --out <empty or compatible folder> [ids...].
The UV lookup table is append-only. Run one exporter at a time per output folder.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys
from time import monotonic

import bpy
from mathutils import Matrix
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from course_link import link_course, catalog


def dump(path, data):
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)+'\n', encoding='utf8')
    tmp.replace(path)


def transform(matrix):
    # Reflected Y basis conjugates the rotation. Scale and the order of axes
    # stay unchanged. Collection origins are removed in the source mesh.
    p, q, s = matrix.decompose()
    if min(s) <= 0 or max(abs(v) for row in matrix - Matrix.LocRotScale(p, q, s) for v in row) > .0001:
        raise ValueError('unexpected sheared or mirrored course instance')
    return [100*p.x, -100*p.y, 100*p.z, -q.x, q.y, -q.z, q.w, *s]


class Palette:
    def __init__(self, out):
        self.path = out/'palette.json'
        self.items = json.loads(self.path.read_text(encoding='utf8')) if self.path.exists() else []
        self.cache = {}

    def __call__(self, mat):
        if not mat:
            raise ValueError('missing material')
        if mat not in self.cache:
            rgb = [round(float(c), 7) for c in mat.diffuse_color[:3]]
            if not all(0 <= c <= 1 for c in rgb):
                raise ValueError((mat.name, rgb))
            entry = dict(name=mat.name, rgb=rgb)
            if entry not in self.items:
                self.items.append(entry)
            if len(self.items) > 1024:
                raise ValueError('palette overflow')
            self.cache[mat] = self.items.index(entry)
        return self.cache[mat]


def strands(hair, name, tree, detailed):
    """Convert curve paths to tapered ribbons. Keep sewn lettering and seams.
    Sample the pile in source order with deterministic spacing. Repeated trees
    share their actual stems, lobes and an identical subset of microfibres.
    """
    n = len(hair.curves)
    offsets = np.empty(n+1, np.int32)
    hair.curve_offset_data.foreach_get('value', offsets)
    steps = np.diff(offsets)
    coords = np.empty((len(hair.points), 3), np.float32)
    radius = np.empty(len(hair.points), np.float32)
    hair.position_data.foreach_get('vector', coords.ravel())
    hair.attributes['radius'].data.foreach_get('value', radius)
    boa = detailed and name.startswith('Boa tuft') and '.Pile' in name
    ring = 4 if boa else 3 if tree and detailed and ('.Curls' in name or '.Boucle' in name) else 0
    if boa:
        pitch = 1
    elif tree and detailed:
        pitch = (40 if '.Nap' in name else 14 if '.Boucle' in name else
                 10 if '.Silk' in name else 4 if '.Curls' in name else
                 35 if '.Fluff' in name else 1)
    elif tree:
        pitch = (360 if '.Nap' in name else 96 if '.Boucle' in name else
                 110 if '.Silk' in name else 45 if '.Curls' in name else
                 145 if '.Fluff' in name else 1)
    else:
        pitch = 48 if '.Nap' in name else 8 if '.Pile' in name else 1
    for width in np.unique(steps):
        if width < 2:
            raise ValueError('invalid fibre')
        roots = offsets[:-1][steps == width][::pitch]
        ix = roots[:, None] + np.arange(width)
        v = coords[ix]
        tang = np.gradient(v, axis=1)
        # Pick a transverse direction near the middle of each lock. Cross
        # products preserve taper on both rising and level sections.
        ax = np.array([.29, -.57, .77]) if pitch > 1 else np.array([.25, -.80, .55])
        side = np.cross(tang, ax)
        side /= np.maximum(np.linalg.norm(side, axis=-1, keepdims=True), 1e-12)
        if ring:
            # The near bushes expose the sides of each loop. Use a closed
            # cross-section and keep the radius and taper of every source path.
            tangent = tang / np.maximum(np.linalg.norm(tang, axis=-1, keepdims=True), 1.e-12)
            up = np.cross(tangent, side)
            angles = np.arange(ring)[None, None, :, None]*np.pi*2/ring
            tube = side[:, :, None]*np.cos(angles) + up[:, :, None]*np.sin(angles)
            verts = v[:, :, None]+tube*radius[ix, None, None]*(1.08 if boa else 1.28)
            ids = np.arange(len(roots)*width*ring).reshape(len(roots),width,ring)
            edge = ids[:, :-1].ravel()
            next_edge = np.roll(ids[:, :-1], -1, axis=2).ravel()
            tri = np.vstack([np.stack([edge,next_edge,edge+ring],1),
                             np.stack([next_edge,next_edge+ring,edge+ring],1)])
            yield verts.reshape(-1,3), tri
            continue
        side *= radius[ix, None] * (1.8 if pitch > 1 else 1.15)
        verts = np.stack([v-side, v+side], axis=2).reshape(-1, 3)
        a = (np.arange(len(roots))[:, None]*width + np.arange(width-1))*2
        tri = a[..., None, None]+np.array([[0, 1, 3], [0, 3, 2]])
        yield verts, tri.reshape(-1, 3)


def solid_arrays(m):
    m.calc_loop_triangles()
    v = np.empty((len(m.vertices), 3), np.float32)
    f = np.empty((len(m.loop_triangles), 3), np.int32)
    idx = np.empty(len(f), np.int32)
    smooth = np.empty(len(f), bool)
    m.vertices.foreach_get('co', v.ravel())
    m.loop_triangles.foreach_get('vertices', f.ravel())
    m.loop_triangles.foreach_get('material_index', idx)
    m.loop_triangles.foreach_get('use_smooth', smooth)
    return v, f, idx, smooth


def lod(arrays, cell):
    # Cluster the vertices of small repeated solids in their own local space.
    # The main course, gates and all individual text meshes keep the source faces.
    v, f, idx, smooth = arrays
    if len(v) < 10:
        return arrays
    grid = np.rint((v - v.min(0))/cell).astype(np.int64)
    stride = grid.max(0) + 1
    _, remap = np.unique((grid[:, 0]*stride[1]+grid[:, 1])*stride[2]+grid[:, 2], return_inverse=True)
    freq = np.bincount(remap)
    points = np.stack([np.bincount(remap, axis)/freq for axis in v.T], axis=1)
    tri = remap[f]
    use = np.all(tri != np.roll(tri, 1, axis=1), axis=1)
    if np.sum(use) < 4:
        return arrays
    return points, tri[use], idx[use], smooth[use]


class Piece:
    def __init__(self, palette, source, detailed=False):
        self.palette = palette
        self.tree = source.startswith(('PS.pine@', 'PS.broadleaf@', 'Zelkova.'))
        self.source = source
        self.detailed = detailed
        self.vertices, self.triangles, self.materials, self.smooth = [], [], [], []
        self.index = 0
        self.parts = 0

    def append(self, matrix, vertices, faces, colours, smooth):
        if not len(faces):
            return
        m = np.asarray(matrix)
        points = vertices @ m[:3, :3].T + m[:3, 3]
        self.vertices.append(np.ascontiguousarray(points[:, [0,2,1]]*[100,-100,-100], np.float32))
        self.triangles.append(np.asarray(faces+self.index, np.int32))
        self.materials.append(np.broadcast_to(colours, (len(faces),)))
        self.smooth.append(np.broadcast_to(smooth, (len(faces),)))
        self.index += len(vertices)

    def mesh(self, m, matrix):
        arrays = solid_arrays(m)
        if self.tree and len(arrays[1]) >= 900:
            arrays = lod(arrays, .032 if self.detailed else .084)
        elif self.source.startswith('Visitors.') and len(arrays[1]) >= 500:
            arrays = lod(arrays, .042)
        v, f, idx, smooth = arrays
        dyes = np.array([self.palette(mat) for mat in m.materials])
        self.append(matrix, v, f, dyes[idx], smooth)

    def collect(self, objects, root, graph):
        for obj in objects:
            if obj.hide_render:
                continue
            matrix = root @ obj.matrix_world
            if obj.instance_collection:
                source = obj.instance_collection
                self.collect(source.all_objects, matrix @ Matrix.Translation(-source.instance_offset), graph)
            elif obj.type == 'EMPTY':
                continue
            elif obj.type == 'CURVES':
                dye = self.palette(obj.active_material)
                for v, f in strands(obj.data, obj.name, self.tree, self.detailed):
                    self.append(matrix, v, f, dye, True)
            elif obj.type == 'MESH' and not obj.modifiers:
                self.mesh(obj.data, matrix)
            elif obj.type in ('CURVE', 'MESH'):
                eval_obj = obj.evaluated_get(graph)
                try:
                    self.mesh(eval_obj.to_mesh(), matrix)
                finally:
                    eval_obj.to_mesh_clear()
            else:
                raise ValueError((obj.name, obj.type))
            self.parts += 1

    def finish(self):
        v, f = np.concatenate(self.vertices), np.concatenate(self.triangles)
        ix = np.concatenate(self.materials).astype(np.int32)
        smooth = np.concatenate(self.smooth)
        if not np.isfinite(v).all() or f.min() < 0 or f.max() >= len(v):
            raise ValueError('invalid geometry')
        return v, f, ix, smooth


def write_abc(out, name, arrays):
    v, f, ix, smooth = arrays
    # Alembic writes Y-up, so the engine sees (x,-y,z) in centimetres.
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(len(v))
    mesh.vertices.foreach_set('co', v.ravel())
    mesh.loops.add(f.size)
    mesh.loops.foreach_set('vertex_index', f.ravel())
    mesh.polygons.add(len(f))
    mesh.polygons.foreach_set('loop_start', np.arange(0, f.size, 3, dtype=np.int32))
    mesh.polygons.foreach_set('use_smooth', smooth)
    mesh.update(calc_edges=True)
    lookup = np.stack([(ix%32+.5)/32, 1.-(ix//32+.5)/32], -1)
    mesh.uv_layers.new().data.foreach_set('uv', np.repeat(lookup.astype('f'), 3, axis=0).ravel())
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    target = out/(name+'.abc')
    tmp = out/(name+'.tmp.abc')
    try:
        success = bpy.ops.wm.alembic_export(filepath=str(tmp), start=0, end=0, uvs=True,
                                            normals=True, flatten=True, as_background_job=False)
        if 'FINISHED' not in success or not tmp.stat().st_size:
            raise ValueError('export failed: '+name)
        tmp.replace(target)
    finally:
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(mesh)


def export(folder, key, out):
    t0 = monotonic()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = link_course(folder, key)
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    palette = Palette(out)
    records, writes = [], {}
    start = np.asarray(scene.collection.all_objects['Start.Gate'].matrix_world.translation)[:2]
    # The finish ribbon lives at the root, alongside the named layer collections.
    for col in [*scene.collection.children, scene.collection]:
        root = col == scene.collection
        family = 'Finish' if root else col.name.split(' •')[0]
        layer = list(col.objects if root else col.all_objects)
        nearest = set()
        if family == 'Orchard':
            trees = [(float(np.linalg.norm(np.asarray(o.matrix_world.translation)[:2]-start)), o)
                     for o in layer if o.instance_collection]
            nearest = {o for d, o in sorted(trees,key=lambda x:x[0])[:9] if d <= 48}
        sources = {}
        for o in layer:
            if o.hide_render:
                continue
            if o.instance_collection:
                sources.setdefault((o.instance_collection, o in nearest), []).append(transform(o.matrix_world))
        # Batch the fixed meshes of this layer under one identity transform.
        fixed = [o for o in layer if o.type != 'EMPTY']
        if fixed:
            sources[None, family == 'Orchard'] = [transform(Matrix.Identity(4))]
        for (src, detailed), mappings in sources.items():
            label = src.name if src else family
            obj = Piece(palette, label, detailed)
            if detailed:
                label += '_Close'
            if src:
                obj.collect(src.all_objects, Matrix.Translation(-src.instance_offset), graph)
            else:
                obj.collect(fixed, Matrix.Identity(4), graph)
            arrays = obj.finish()
            h = sha256()
            for arr in arrays:
                h.update(arr)
            name = 'SM_'+re.sub('[^A-Za-z0-9_]', '_', label)+'_'+h.hexdigest()[:14]
            v, triangles, ix, smooth = arrays
            if not (out/(name+'.abc')).exists():
                writes[name] = arrays
            coords = v[:, [0,2,1]] * [1, 1, -1]
            records.append(dict(name=name, group=family, transforms=mappings,
                                materials=np.unique(ix).tolist(), triangles=len(triangles),
                                vertices=len(v), objects=obj.parts, lo=coords.min(0).tolist(),
                                hi=coords.max(0).tolist()))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    dump(palette.path, palette.items)
    for name, arrays in writes.items():
        write_abc(out, name, arrays)
    record = catalog.read(folder/key/'set.json')
    dump(out/(key+'.json'), dict(id=key, meshes=records,
                                    model_sha256=record['model_sha256'], route_sha256=record['route_sha256']))
    print('EXPORTED', key, len(records), 'assets', len(writes), 'new', len(palette.items), 'dyes',
          sum(r['triangles'] for r in records), 'triangles',
          sum(r['triangles']*len(r['transforms']) for r in records), 'placed triangles',
          round(monotonic()-t0,2), 's', flush=True)


def check_anchors(route, meshes):
    """Check the UE start plane, direction and finish ribbon against the actual race path."""
    pts = np.asarray(route['route'])[[0, -1]]
    centres = pts[:, :3].copy()
    centres[:, :2] += pts[:, 3:]*route['width']*.5
    centres[1, 2] += .075  # the finish tape is raised above the race surface
    centres *= [100, -100, 100]
    gate, = [r for r in meshes if r['group'] == 'Start.Gate.Study']
    finish, = [r for r in meshes if r['group'] == 'Finish']
    modules = np.asarray(gate['transforms'])
    if modules.shape != (4, 10) or finish['transforms'] != [transform(Matrix.Identity(4))]:
        raise ValueError('invalid gate or finish placement')
    placed = np.stack([modules[:, :3].mean(0), np.mean([finish['lo'], finish['hi']], axis=0)])
    # Local -Y in Blender maps to +Y in UE. Rotate that axis for each module.
    x, y, z, w = modules[:, 3:7].T
    heading = np.stack([2*(x*y-z*w), 1-2*(x*x+z*z), 2*(y*z+w*x)], axis=1)
    expected = np.r_[pts[0, [4, 3]], 0.] * (-1 if route['left'] else 1)
    residual = float(np.max(np.abs(placed-centres)))
    if residual > .01 or not np.allclose(heading, expected, atol=1.e-6):
        raise ValueError('race anchor mismatch for '+route['id'])
    print('ANCHORS', route['id'], 'max_error_cm', residual, flush=True)


def verify(root, out, keys):
    """Round-trip every referenced Alembic, including the per-corner dye indices."""
    palette = Palette(out).items
    shared = {}
    instances = 0
    for key in keys:
        info = catalog.read(out/(key+'.json'))
        if (info['id'] != key or not info['meshes']
                or catalog.digest(root/key/'model.blend') != info['model_sha256']
                or catalog.digest(root/key/'route.json') != info['route_sha256']):
            raise ValueError(f'{key}: wrong source')
        check_anchors(catalog.read(root/key/'route.json'), info['meshes'])
        for item in info['meshes']:
            t = np.asarray(item['transforms'], float)
            if (t.ndim != 2 or t.shape[1] != 10 or not len(t) or not np.isfinite(t).all()
                    or not np.allclose(np.linalg.norm(t[:, 3:7], axis=1), 1.)
                    or np.min(t[:, 7:]) <= 0):
                raise ValueError(f'{key}: invalid transform for {item["name"]}')
            instances += len(t)
            first = shared.setdefault(item['name'], item)
            for field in ('vertices', 'triangles', 'materials', 'lo', 'hi'):
                if item[field] != first[field]:
                    raise ValueError(f'{key}: inconsistent shared {field}')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for name, item in sorted(shared.items()):
        path = out/(name+'.abc')
        bpy.ops.wm.alembic_import(filepath=str(path), as_background_job=False, set_frame_range=False)
        obj, = bpy.context.scene.objects
        mesh = obj.data
        if len(mesh.vertices) != item['vertices'] or len(mesh.polygons) != item['triangles']:
            raise ValueError(name+': topology mismatch')
        v = np.empty((len(mesh.vertices), 3), np.float32)
        mesh.vertices.foreach_get('co', v.ravel())
        # Blender imported Y-up back into Z-up. Check UE local bounds in centimetres.
        p = v[:, [0, 2, 1]]*[1, 1, -1]
        for a, field in ((p.min(0), 'lo'), (p.max(0), 'hi')):
            if not np.allclose(a, item[field], rtol=1e-6, atol=.01):
                raise ValueError(name+': bounds mismatch')
        uv = np.empty((len(mesh.loops), 2), np.float32)
        mesh.uv_layers[0].data.foreach_get('uv', uv.ravel())
        if not np.allclose((uv*32)%1, .5):
            raise ValueError(name+': UV outside cell centre')
        cells = np.floor(uv[:, 0]*32)+np.floor(32.-uv[:, 1]*32)*32
        if (not np.all(cells.reshape(-1, 3) == cells[::3, None])
                or np.unique(cells).tolist() != item['materials']
                or cells.min() < 0 or cells.max() >= len(palette)):
            raise ValueError(name+': invalid dye assignment')
        bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(mesh)
        print('CHECKED', name, item['triangles'], catalog.digest(path), flush=True)
    for path in sorted(out.glob('*.abc')):
        if path.stem not in shared:
            print('UNUSED_IN_SELECTION', path.name, flush=True)
    print('VERIFIED', len(keys), 'courses', len(shared), 'ABC', instances, 'placements',
          sum(r['triangles'] for r in shared.values()), 'shared triangles', len(palette), 'dyes', flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--verify', action='store_true', help='Check existing exports without rewriting them')
    parser.add_argument('ids', nargs='*')
    args = parser.parse_args(sys.argv[sys.argv.index('--')+1:])
    keys = args.ids or sorted(p.parent.name for p in args.root.glob('*/set.json'))
    if not keys or len(set(keys)) != len(keys):
        raise ValueError('expected a non-empty list of unique course IDs')
    if args.verify:
        verify(args.root.resolve(), args.out.resolve(), keys)
    else:
        args.out.mkdir(parents=True, exist_ok=True)
        for key in keys:
            export(args.root.resolve(), key, args.out.resolve())
