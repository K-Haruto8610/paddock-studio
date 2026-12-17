"""Reusable Cycles plush horse. No lights, race, frame, external texture or rider.

Build from the native Blender shell, keeping the one-piece body's vertex order,
mouth attributes, head pivot, tack and both saddle UV grids. Dimensions in m.
Neutral example dye is coat 01. Number and silks need the actual race's inputs.

For a pose, rotate horse_head and horse_leg_HL/HR/FL/FR about local Y.
The Blender angle is minus the app's angle (app/horseRig.ts). Motion control is
native Geometry Nodes, with no installed script or per-frame rebuild required.
Use separate editable overrides for independent horses. A collection instance
by itself shares the source's pose. For livery, Horse.Silks uses the blanket UV
and Horse.Number the side-panel UV. Drive its alpha with the number artwork.
The Dye node on each material supplies the placeholder colour.
"""
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

SOURCE = Path(__file__).resolve().parents[1] / 'horse.blend'
PIVOTS = ((-.82, .43), (-.82, -.43), (.64, .43), (.64, -.43))
SEED = 721060
COAT = 'b8773c'
PILE = .038  # app/horseFabric.ts velour


def _linear(hex_rgb):
    s = np.asarray(list(bytes.fromhex(hex_rgb))) / 255
    return (*np.where(s < .04045, s / 12.92, ((s + .055) / 1.055) ** 2.4), 1.)


def _f32(a):
    return np.ascontiguousarray(a, dtype=np.float32).ravel()


def _unit(a):
    return a / np.maximum(1.e-9, np.linalg.norm(a, axis=-1, keepdims=True))


def _smooth(a, low, high):
    t = np.clip((a - low) / (high - low), 0., 1.)
    return t * t * (3 - 2 * t)


def _material(role, color, roughness, sheen, grain=0):
    mat = bpy.data.materials.new('Horse.' + role)
    mat['role'] = role
    mat.use_nodes = True
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new
    bsdf = nodes['Principled BSDF']
    mat.diffuse_color = _linear(color)
    bsdf.inputs['Roughness'].default_value = roughness
    bsdf.inputs['Sheen Weight'].default_value = sheen
    bsdf.inputs['Sheen Roughness'].default_value = .43
    bsdf.inputs['Sheen Tint'].default_value = tuple(np.array(_linear(color)) ** .48)
    bsdf.inputs['Specular IOR Level'].default_value = .16 if roughness > .85 else .43
    dye = nodes.new('ShaderNodeRGB')
    dye.label = dye.name = 'Dye'
    dye.location = (-780, 300)
    dye.outputs[0].default_value = mat.diffuse_color
    link(dye.outputs[0], bsdf.inputs['Base Color'])
    if grain:
        coord = nodes.new('ShaderNodeTexCoord')
        coord.location = (-1200, -100)
        noise = nodes.new('ShaderNodeTexNoise')
        noise.location = (-920, -100)
        link(coord.outputs['Generated'], noise.inputs['Vector'])
        noise.inputs['Scale'].default_value = grain
        noise.inputs['Detail'].default_value = 2.
        bump = nodes.new('ShaderNodeBump')
        bump.location = (-330, -250)
        bump.inputs['Strength'].default_value = .4
        bump.inputs['Distance'].default_value = .008
        link(noise.outputs['Fac'], bump.inputs['Height'])
        link(bump.outputs[0], bsdf.inputs['Normal'])
        tint = nodes.new('ShaderNodeMixRGB')
        tint.location = (-320, 290)
        tint.blend_type = 'MULTIPLY'
        tint.inputs[0].default_value = .62
        link(noise.outputs['Fac'], tint.inputs[2])
        link(dye.outputs[0], tint.inputs[1])
        link(tint.outputs[0], bsdf.inputs['Base Color'])
    return mat


def _curves(col, name, points, radius, mat):
    """One native Curves datablock per region. POINT interpolation tapers each tip."""
    count, steps, _ = points.shape
    curves = bpy.data.hair_curves.new(name)
    curves.add_curves([steps] * count)
    curves.attributes.new('radius', 'FLOAT', 'POINT').data.foreach_set(
        'value', _f32(np.broadcast_to(radius, (count, steps))))
    curves.position_data.foreach_set('vector', _f32(points))
    curves.materials.append(mat)
    curves.update_tag()
    ob = bpy.data.objects.new(name, curves)
    col.objects.link(ob)
    return ob


def _resample(xyz, count):
    along = np.r_[0., np.cumsum(np.linalg.norm(np.diff(xyz, axis=0), axis=1))]
    return np.stack([np.interp(np.linspace(0., along[-1], count), along, axis) for axis in xyz.T], axis=1)


def _base(col, hooded):
    # Append only the chosen head and its matching mane guides.
    omitted = {'horse_mane_guides'} if hooded else {'horse_menko', 'horse_mane_guides_menko'}
    prior = set(bpy.data.libraries)
    with bpy.data.libraries.load(str(SOURCE), link=False) as (src, dst):
        dst.objects = [name for name in src.objects if (name.startswith('horse_')
                       and name not in omitted) or name == 'seamguide_mouth']
    parts = {ob.name: ob for ob in dst.objects}
    # Blender leaves an empty Library ID after Append. Do not keep the path or
    # delete any existing link in the caller's scene.
    for lib in set(bpy.data.libraries) - prior:
        if lib.users_id:
            raise ValueError(f'Unexpected external dependency {lib.name}')
        bpy.data.libraries.remove(lib)
    for ob in parts.values():
        col.objects.link(ob)
        ob.hide_viewport = ob.hide_render = False
        if 'guide' in ob.name or ob.name.endswith('_spine'):
            ob.hide_viewport = ob.hide_render = True
        elif ob.type == 'MESH':
            ob.data.polygons.foreach_set('use_smooth', np.ones(len(ob.data.polygons), dtype=bool))
            sub = ob.modifiers.new('Soft edge', 'SUBSURF')
            sub.levels = sub.render_levels = 2
    bpy.context.view_layer.update()
    return parts


def _xyz(ob):
    return np.array([ob.matrix_world @ v.co for v in ob.data.vertices])


def _dress(parts):
    body = parts['horse_body']
    body.data.materials[0] = _material('Velour', COAT, .92, .63, 390)
    body.data.materials[1] = _material('Hooves', '2a2220', .96, .39, 320)
    hooded = 'horse_menko' in parts
    ear = _material('Ears', 'b8343c' if hooded else COAT, .94, .61, 82)
    bead = _material('Beads', '100907', .145, 0)
    nose = _material('Nostrils', '28110e', .94, .16, 34)
    tack = _material('Leather', '321d16', .39, .04, 205)
    cloth = _material('Silks', '213862', .93, .46, 230)
    print_mat = _material('Number', 'f8ecd9', .96, .39, 190)
    # Leave a blank overlay until supplied with the actual number/name artwork.
    print_mat.node_tree.nodes['Principled BSDF'].inputs['Alpha'].default_value = 0.
    for name, ob in parts.items():
        if ob.type != 'MESH' or ob.hide_render or ob == body:
            continue
        if name.startswith('horse_ear_'):
            mat = ear
        elif name == 'horse_menko':
            mat = _material('Hood', 'b8343c', .94, .49, 205)
        elif name.startswith(('horse_eye_', 'horse_nostril_')):
            mat = bead if name.startswith('horse_eye_') else nose
            ob.location.y += np.sign(ob.location.y) * .018
        elif name.startswith('horse_bridle_'):
            mat = tack
        elif name.startswith('horse_saddle'):
            mat = cloth if name == 'horse_saddle' else print_mat
            p = _xyz(ob)
            p[:, 1:] += _unit(p[:, 1:] - (0, 1.22)) * (PILE + .012 - .025)
            ob.data.vertices.foreach_set('co', _f32(p))
            if name == 'horse_saddle':
                hem = ob.modifiers.new('Folded cloth', 'SOLIDIFY')
                hem.offset = 0.
                hem.thickness = .01
        else:
            raise ValueError(name)
        ob.data.materials[0] = mat
        ob.data.update()
    bpy.context.view_layer.update()


def _parting(roots, mouth):
    x, y, z = roots.T
    distance = np.abs(y)
    for xx, yy in PIVOTS:
        d = np.abs(z - .55) + 4 * np.maximum(0, np.hypot(x - xx, y - yy) - .31)
        distance = np.minimum(distance, d)
    m = (x > 1.8) & (z > 1.25) & (z < 1.6)
    distance[m] = np.minimum(distance[m], np.linalg.norm(
        roots[m, None, :] - mouth[None, :, :], axis=-1).min(axis=1))
    return distance


def _bridle(parts, tree):
    # Conform the original strap cross-sections (menko.py) to the face.
    # Compress the fur below them so it cannot poke through the noseband.
    guides = []
    for name, ob in parts.items():
        if not name.startswith('horse_bridle_'):
            continue
        joint = '_joint_' in name
        p = _xyz(ob)
        rows = p.reshape((-1, len(p) if joint else 8, 3))
        centres = rows.mean(axis=1)
        nearest = [tree.find_nearest(Vector(q)) for q in centres]
        normal = np.array([hit[1][:] for hit in nearest])
        surface = np.array([hit[0][:] for hit in nearest])
        shift = surface + normal * (.025 if joint else .021) - centres
        if 'horse_menko' in parts:
            cover = np.array([a.value for a in ob.data.attributes['_cover'].data])
            shift += normal * .026 * cover.reshape(len(rows), -1).mean(axis=1)[:, None]
        rows += shift[:, None, :]
        ob.data.vertices.foreach_set('co', _f32(p - ob.matrix_world.translation[:]))
        ob.data.update()
        if joint:
            continue
        if name.endswith('_noseband'):
            surface = np.vstack((surface, surface[0]))
        guides.extend(_resample(surface, 400))
    index = KDTree(len(guides))
    for i, p in enumerate(guides):
        index.insert(p, i)
    index.balance()
    return index


def _surface(mesh, count, rng):
    mesh.calc_loop_triangles()
    tris = np.array([t.vertices[:] for t in mesh.loop_triangles])
    p = np.array([v.co[:] for v in mesh.vertices])
    n = np.array([v.normal[:] for v in mesh.vertices])
    a, b, c = p[tris].transpose(1, 0, 2)
    areas = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    indices = tris[rng.choice(len(areas), count, p=areas / areas.sum())]
    weights = rng.dirichlet(np.ones(3), len(indices))[:, :, None]
    roots = np.sum(p[indices] * weights, axis=1)
    normals = _unit(np.sum(n[indices] * weights, axis=1))
    return roots, normals


def _ear_pile(col, parts, mat, rng):
    for name in ('horse_ear_L', 'horse_ear_R'):
        ear = parts[name].evaluated_get(bpy.context.evaluated_depsgraph_get())
        roots, normals = _surface(ear.data, 6600, rng)
        direction = _unit(normals + rng.normal(0., .3, roots.shape) + (0, 0, .43))
        tips = roots + direction * rng.uniform(.009, .016, (len(roots), 1))
        points = np.stack((roots - normals * .001, (roots + tips) / 2, tips), axis=1)
        pile = _curves(col, name + '_pile', points, (.0021, .0016, .0005), mat)
        pile.parent = parts[name]


def _pile(col, body, mouth, bridle, rng, hood):
    # Sample the subdivided skin, not its cage. Fibres lie down in patches with a
    # slight backwards comb, shortened along seams, under the cloth and on socks.
    roots, normals = _surface(body, 269000, rng)
    x, y, z = roots.T
    keep = (z > .264) & ~((x > -1.18) & (x < -.12) & (z > 1.115))
    roots, normals = roots[keep], normals[keep]
    x, y, z = roots.T
    n_hairs = len(roots)
    part = _smooth(_parting(roots, mouth), .005, .034)
    # Shorter around the stitched nostrils and the rim of each bead.
    for xx, zz, width in [(1.225, 2.2168, .12), (1.968, 1.757, .045)]:
        part *= _smooth(np.hypot(x - xx, z - zz), width * .62, width * 1.32)
    near = (x > .05) & (z > 1.)
    gaps = np.array([bridle.find(p)[2] for p in roots[near]])
    part[near] *= .14 + .86 * _smooth(gaps, .046, .077)
    if hood:
        covered = np.array([hood.find_nearest(p, .025)[0] is not None for p in roots[near]])
        part[near] *= np.where(covered, .05, 1.)
    part *= .45 + .55 * _smooth(z, .27, .36)
    length = PILE * (.12 + .88 * part) * rng.uniform(.46, .92, n_hairs)
    waves = np.sin(roots * 24 + np.cos(roots[:, [1, 2, 0]] * 16))
    comb = rng.normal(0, .31, size=roots.shape) + (-.42, .04, -.77) + .31 * waves
    comb -= np.sum(comb * normals, axis=1, keepdims=True) * normals
    tips = _unit(.95 * normals + comb) * length[:, None]
    points = np.stack((roots - normals * .002, roots + tips * .48 + normals * length[:, None] * .18,
                       roots + tips), axis=1)
    radii = rng.uniform(.0018, .0036, (n_hairs, 1)) * (1., .72, .12)
    return _curves(col, 'horse_pile', points, radii, _material('Nap', COAT, .94, .52))


def _hair(col, parts, rng):
    mane = parts['horse_mane_guides_menko' if 'horse_menko' in parts else 'horse_mane_guides']
    ids = np.array([a.value for a in mane.data.attributes['_strand'].data])
    p = _xyz(mane)
    locks = np.array([_resample(p[ids == i], 12) for i in np.unique(ids)])
    hairs = np.repeat(locks, 21, axis=0)
    t = np.linspace(0, 1, 12)[None, :, None]
    size = (len(hairs), 1, 3)
    hairs += rng.normal(0, .02, size) + rng.normal(0, .046, size) * t
    hairs += .008 * np.sin(t * rng.uniform(5, 18, size) + rng.uniform(0, 6.28, size))
    radii = rng.uniform(.0032, .0068, (len(hairs), 1)) * (1 - t[0, :, 0] ** 4 * .94)
    mat = _material('Mane', '251e1b', .49, .32)
    _curves(col, 'horse_mane', hairs, radii, mat)
    spine = _resample(_xyz(parts['horse_tail_spine']), 17)
    tangent = _unit(np.gradient(spine, axis=0))
    across = np.cross(tangent, (0., 1., 0.))
    count = 1750
    t = np.linspace(0, 1, len(spine))[None, :, None]
    size = (count, 1, 1)
    width = .028 + .098 * np.sin(t * 2.35) ** .65
    phi = rng.uniform(-np.pi, np.pi, size) + .35 * t
    radial = width * rng.uniform(0, 1, size) ** .49
    turb = rng.uniform(0, 1, size)
    curls = .026 * np.sin(t * rng.uniform(7, 16, size) + 29 * turb)
    tail = spine + (radial * np.sin(phi) + curls) * across + (0., 1., 0.) * radial * np.cos(phi)
    tail += rng.normal(0, .057, (count, 1, 3)) * t ** 2 + .007 * np.sin(29*t + 20 * turb)
    tail[:, 0, 0] += .085
    radii = rng.uniform(.0033, .0056, (count, 1)) * (1 - t[0, :, 0] ** 5 * .88)
    _curves(col, 'horse_tail', tail, radii, mat)


def _stitches(col, name, lines, mat, pitch, radius):
    dashes = []
    for path, normal in lines:
        length = np.linalg.norm(np.diff(path, axis=0), axis=1).sum()
        count = int(length / pitch)
        # Sink the two ends under the fabric and arch the yarn between them.
        for i in range(0, count):
            s = (i + np.array([.02, .18, .49, .81, .94])) / count
            a = s * (len(path) - 1)
            samples = np.arange(len(path))
            point = np.stack([np.interp(a, samples, row) for row in path.T], axis=1)
            axis = np.stack([np.interp(a, samples, row) for row in normal.T], axis=1)
            dashes.append(point + axis * np.array([-.4, .85, 1.35, .85, -.4])[:, None] * radius)
    return _curves(col, name, np.array(dashes), radius, mat)


def _hem(col, cloth):
    # The drape is a 10 × 24 grid. Sew the turned edge independently of any
    # printed race number, just inside the boundary.
    p = _xyz(cloth).reshape((25, 11, 3))
    paths = []
    for rows in (p, p.transpose(1, 0, 2)):
        for edge, inside in ((0, 1), (-1, -2)):
            path = _resample(rows[edge] * .75 + rows[inside] * .25, 200)
            axis = _unit((path - (0, 0, 1.22)) * (0, 1, 1))
            paths.append((path + axis * .0055, axis))
    _stitches(col, 'horse_hem', paths, _material('Hem', 'a6b8c4', .94, .36), .047, .0036)


def _hood_stitches(col, head, hood):
    # Follow the elliptical eye openings and the crown on the outer layer.
    lines = []
    for side in (-1., 1.):
        ring = []
        for t in np.linspace(0., 2 * np.pi, 150):
            origin = (1.2246 + 1.05 * .25 * np.cos(t), side * 1.1, 2.2168 + .25 * np.sin(t))
            hit = hood.ray_cast(origin, (0., -side, 0.), 1.1)
            if hit[0] is None:
                raise ValueError('Eye rim does not follow the hood')
            ring.append(hit)
        lines.append(ring)
    crown = []
    for angle in np.linspace(.15, 2.55, 200):
        v = Vector((np.cos(angle), 0., np.sin(angle)))
        hit = hood.ray_cast(Vector((1., 0., 2.05)) + 2. * v, -v, 2.)
        if hit[0] is not None:
            crown.append(hit)
    lines.append(crown)
    paths = [(np.array([v[0][:] for v in line]), np.array([v[1][:] for v in line])) for line in lines]
    thread = _material('HoodThread', 'c64f54', .95, .32)
    stitches = _stitches(col, 'horse_hood_seams', paths, thread, .037, .0036)
    stitches.parent = head
    stitches.matrix_parent_inverse = head.matrix_world.inverted()


def _seams(col, body, mouth, tree):
    # The centre seam is the intersection of the z-up shell with its y=0 plane.
    pos = np.array([v.co[:] for v in body.vertices])
    edges = np.array([e.vertices[:] for e in body.edges])
    section = (pos[:, 1] > 0)
    cuts = edges[section[edges[:, 0]] != section[edges[:, 1]]]
    a, b = pos[cuts].transpose(1, 0, 2)
    points = a + (b - a) * (a[:, 1] / (a - b)[:, 1])[:, None]
    # Follow each crossing edge via the adjacent quad, including the inward neck.
    adjacency = {}
    for face in body.polygons:
        crossings = [tuple(sorted((a, b))) for a, b in face.edge_keys if section[a] != section[b]]
        if crossings:
            i, j = crossings
            adjacency.setdefault(i, []).append(j)
            adjacency.setdefault(j, []).append(i)
    loc = {tuple(sorted(edge)): point for edge, point in zip(cuts, points)}
    key = next(iter(loc))
    contour = []
    while key in loc:
        contour.append(loc.pop(key))
        key = next((j for j in adjacency[key] if j in loc), None)
    if loc:
        raise ValueError('Unexpected second centre seam')
    paths = [np.vstack((contour, contour[0])), mouth]
    for x, y in PIVOTS:
        ring = []
        for t in np.linspace(0, 2 * np.pi, 100):
            origin = (x, y, .55)
            hit = tree.ray_cast(origin, (np.cos(t), np.sin(t), 0.), .325)[0]
            if hit is not None:
                ring.append(hit[:])
            else:
                if len(ring) > 1:
                    paths.append(np.array(ring))
                ring = []
        if len(ring) > 1:
            paths.append(np.array(ring))
    lines = []
    for path in paths:
        count = int(np.linalg.norm(np.diff(path, axis=0), axis=1).sum() / .012)
        if count < 6:
            continue
        probes = [tree.find_nearest(Vector(co)) for co in _resample(path, count)]
        lines.append((np.array([p[0][:] for p in probes]), np.array([p[1][:] for p in probes])))
    _stitches(col, 'horse_seams', lines, _material('Thread', '64371f', .95, .38), .043, .0065)


def _weights(ob):
    """Rest-space weights from app/horseRig.ts. Use one value per fibre."""
    domain = 'CURVE' if ob.type == 'CURVES' else 'POINT'
    if domain == 'CURVE':
        # All splines in each of these objects share their point count.
        p = np.empty((len(ob.data.position_data), 3), dtype=np.float32)
        ob.data.position_data.foreach_get('vector', p.ravel())
        points = p.reshape((len(ob.data.curves), -1, 3))
        p = points[:, 0, :] if ob.name == 'horse_pile' else points.mean(axis=1)
    else:
        p = _xyz(ob)
    x, y, z = p.T
    neck = _smooth((x - .55 + z - 1.6) / np.sqrt(2.), 0., .25) * _smooth(z, .95, 1.15)
    height = 1. - _smooth(z, .3, .95)
    weights = [neck] + [height * (1. - _smooth(np.hypot(x - xx, y - yy), .3, .42)) for xx, yy in PIVOTS]
    for i, w in enumerate(weights):
        ob.data.attributes.new(f'pose_{i}', 'FLOAT', domain).data.foreach_set('value', _f32(w))


def _rig(col, head):
    """Weighted Y rotations around five shared pivots, evaluated in object space."""
    controls = [head]
    for label, (x, y) in zip(('HL', 'HR', 'FL', 'FR'), PIVOTS, strict=True):
        ctrl = bpy.data.objects.new('horse_leg_' + label, None)
        col.objects.link(ctrl)
        ctrl.empty_display_size = .16
        ctrl.location = (x, y, .95)
        controls.append(ctrl)
    group = bpy.data.node_groups.new('Horse.Pose', 'GeometryNodeTree')
    for direction in ('INPUT', 'OUTPUT'):
        group.interface.new_socket(name='Geometry', in_out=direction, socket_type='NodeSocketGeometry')
    link = group.links.new

    def node(kind, x, y):
        n = group.nodes.new(kind)
        n.location = (x, y)
        return n

    data = node('NodeGroupInput', -180, 350)
    position = node('GeometryNodeInputPosition', -180, 50).outputs[0]
    for i, ctrl in enumerate(controls):
        ctrl.lock_location = ctrl.lock_scale = (True, True, True)
        ctrl.lock_rotation = (True, False, True)
        x = i * 350
        src = node('GeometryNodeObjectInfo', x, -1190)
        src.transform_space = 'RELATIVE'
        src.inputs['Object'].default_value = ctrl
        rot = node('FunctionNodeRotationToEuler', x, -1030)
        link(src.outputs['Rotation'], rot.inputs[0])
        sep = node('ShaderNodeSeparateXYZ', x, -795)
        link(rot.outputs[0], sep.inputs[0])
        attr = node('GeometryNodeInputNamedAttribute', x + 160, -795)
        attr.data_type = 'FLOAT'
        attr.inputs['Name'].default_value = f'pose_{i}'
        weighted = node('ShaderNodeMath', x, -480)
        weighted.operation = 'MULTIPLY'
        link(sep.outputs['Y'], weighted.inputs[0])
        link(attr.outputs['Attribute'], weighted.inputs[1])
        turn = node('ShaderNodeVectorRotate', x, 50)
        turn.label = ctrl.name
        turn.rotation_type = 'Y_AXIS'
        turn.inputs['Center'].default_value = ctrl.location
        link(position, turn.inputs['Vector'])
        link(weighted.outputs[0], turn.inputs['Angle'])
        position = turn.outputs['Vector']
    move = node('GeometryNodeSetPosition', 1760, 350)
    link(data.outputs['Geometry'], move.inputs['Geometry'])
    link(position, move.inputs['Position'])
    link(move.outputs[0], node('NodeGroupOutput', 1990, 350).inputs['Geometry'])
    for name in ('horse_body', 'horse_pile', 'horse_seams', 'horse_mane'):
        ob = col.objects[name]
        _weights(ob)
        ob.modifiers.new('Pose', 'NODES').node_group = group


def _build(hooded):
    col = bpy.data.collections.new('hooded' if hooded else 'horse')
    bpy.context.scene.collection.children.link(col)
    parts = _base(col, hooded)
    _dress(parts)
    rng = np.random.default_rng(SEED)
    graph = bpy.context.evaluated_depsgraph_get()
    hood = None
    if hooded:
        cap = parts['horse_menko'].evaluated_get(graph)
        hood = BVHTree.FromPolygons(_xyz(cap), [p.vertices for p in cap.data.polygons])
    ob = parts['horse_body'].evaluated_get(graph)
    mouth = np.array([v.co[:3] for v in parts['seamguide_mouth'].data.splines[0].points])
    bpy.data.objects.remove(parts.pop('seamguide_mouth'), do_unlink=True)
    tree = BVHTree.FromPolygons([v.co for v in ob.data.vertices], [p.vertices for p in ob.data.polygons])
    bridle = _bridle(parts, tree)
    pile = _pile(col, ob.data, mouth, bridle, rng, hood)
    _seams(col, ob.data, mouth, tree)
    _hem(col, parts['horse_saddle'])
    _hair(col, parts, rng)
    if hooded:
        _hood_stitches(col, parts['horse_head'], hood)
    _ear_pile(col, parts, (parts['horse_menko'] if hooded else pile).data.materials[0], rng)
    _rig(col, parts['horse_head'])
    col['front'] = '+X'
    col['seed'] = SEED
    return col


def build_horse():
    """Create one unposed horse in the active scene, facing +X (Z up)."""
    return _build(False)


def build_hooded():
    """Same body with the fitted racing hood, covered ears and shorter mane."""
    return _build(True)
