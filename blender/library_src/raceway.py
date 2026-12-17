"""Tabletop track sections and a small-scale course. All paths are local in metres.
The display oval is an art-direction model, not geodata for running a race.
"""
import math

import bpy
import numpy as np

from wool import _collection, _felt, _fibres, _link, _surface

PI = math.pi
TAU = math.tau


def piece(root, label):
    child = bpy.data.collections.new(label)
    root.children.link(child)
    return child


def material(label, rgb, grain=1.):
    mat = _felt(label, rgb)
    for n in mat.node_tree.nodes:
        if n.type == 'TEX_NOISE':
            n.inputs['Scale'].default_value /= grain
        if n.type == 'BUMP':
            n.inputs['Distance'].default_value = .0042 * grain
    return mat


def array(*args):
    return np.stack(np.broadcast_arrays(*args), -1)


def norm(x):
    return x / np.linalg.norm(x, axis=-1, keepdims=True)


def path_sample(p, at):
    s = np.r_[0., np.linalg.norm(np.diff(p, axis=0), axis=1).cumsum()]
    return array(*(np.interp(at * s[-1], s, col) for col in p.T))


def mesh_obj(col, name, vertices, faces, mat):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices.reshape(-1, 3).tolist(), [], faces)
    mesh.update()
    mesh.polygons.foreach_set('use_smooth', np.ones(len(faces), bool))
    return _link(col, mesh, mat)


def fabric(col, name, coords, mat, *, wrap=False, caps=False, closed=False):
    rows = np.arange(np.prod(coords.shape[:-1])).reshape(coords.shape[:2])
    if closed:
        rows = np.vstack((rows, rows[:1]))
    if wrap:
        rows = np.c_[rows, rows[:, 0]]
    faces = np.stack([rows[:-1, :-1], rows[:-1, 1:], rows[1:, 1:], rows[1:, :-1]], -1)
    faces = faces.reshape(-1, 4).tolist()
    if caps:
        faces.extend([rows[0, -2::-1].tolist(), rows[-1, :-1].tolist()])
    return mesh_obj(col, name, coords, faces, mat)


def tint(obj, values):
    # Dark seams, compressed tracks and blade direction are bound to the mesh.
    d = obj.data.attributes.new('Nap', 'FLOAT', 'POINT')
    d.data.foreach_set('value', np.ascontiguousarray(values, dtype=np.float32).ravel())
    mat = obj.data.materials[0]
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    if nodes.get('PileGradient') is not None:
        return
    attr = nodes.new('ShaderNodeAttribute')
    attr.attribute_name = 'Nap'
    mix = nodes.new('ShaderNodeMixRGB')
    mix.name = 'PileGradient'
    mix.blend_type = 'MULTIPLY'
    mix.inputs[0].default_value = 1
    target = nodes['Principled BSDF'].inputs['Base Color']
    links.new(target.links[0].from_socket, mix.inputs[1])
    links.new(attr.outputs['Fac'], mix.inputs[2])
    links.new(mix.outputs[0], target)


def brush(col, obj, mat, rng, count, size, lay=(.65, .14, 0), curl=False, prints=()):
    m = obj.data
    roots, n = _surface(m, rng, count/sum(p.area for p in m.polygons))
    keep = n[:, 2] > -.39
    if prints:
        press = hoof(roots[:, 0], roots[:, 1], prints)
        keep &= rng.random(len(roots)) > np.clip(press*1.26, 0, .96)
    roots, n = roots[keep], n[keep]
    trend = np.asarray(lay) + rng.normal(size=roots.shape)*.72
    trend -= np.sum(trend*n, axis=1, keepdims=True)*n
    t = np.linspace(0., 1., 6 if curl else 4)[None, :, None]
    h = (np.sin(PI*t)**.78 if curl else (.5+t*.43)*np.sin(t*2.15))
    paths = roots[:, None] + size * (h*n[:, None]*rng.uniform(.48, 1.25, (len(roots), 1, 1)) +
                                         trend[:, None]*t + rng.normal(0, .079, (len(roots), len(t[0]), 3)))
    paths[:, 0] = roots - .12*size*n
    _fibres(col, obj.name+'.Pile', mat, paths, size*np.linspace(.122, .031, len(t[0])))


def stitch(col, name, mat, pts, pitch, radius):
    n = max(1, round(np.linalg.norm(np.diff(pts, axis=0), axis=1).sum()/pitch))
    t = np.linspace(.03, .73, 6)
    path = path_sample(pts, (np.arange(n)[:, None]+t)/n)
    path[:, :, 2] += radius*np.array([-.85, .34, .77, .82, .4, -.8])
    _fibres(col, name, mat, path, radius*np.array([.67, 1., 1., 1., 1., .64]))


def tube(col, name, mat, p, radius, *, closed=False, sides=16, tape=False):
    p = np.asarray(p, float)
    tangent = norm(np.roll(p, -1, 0)-np.roll(p, 1, 0) if closed else np.gradient(p, axis=0))
    axis = (0, 0, 1)
    if np.abs(tangent[:, 2]).max() >= .975:
        axis = (1, 0, 0) if np.abs(tangent[:, 0]).max() < .975 else (0, 1, 0)
    u = norm(np.cross(tangent, axis))
    v = np.cross(tangent, u)
    a = np.linspace(0, TAU, sides, endpoint=False)[None, :, None]
    ring = np.cos(a)*u[:, None] + np.sin(a)*v[:, None]
    if tape:
        s = np.r_[0, np.linalg.norm(np.diff(p, axis=0), axis=1).cumsum()][:, None, None]
        ring *= 1 - .037*(.5+.5*np.cos(s*TAU/(radius*3.4) - a))**6
    r = np.asarray(radius).reshape(-1, 1, 1)
    return fabric(col, name, p[:, None]+r*ring, mat, wrap=True, caps=not closed, closed=closed)


def ellipsoid(col, label, mat, centre, radius, *, lobes=0., res=14, seed=1.):
    a = np.linspace(0, TAU, res*2, endpoint=False)[None, :]
    b = np.linspace(-PI/2+.021, PI/2-.021, res)[:, None]
    r = 1 + lobes*(np.sin(a*5+seed)*np.cos(4*b) + .45*np.cos(9*a-3*b) + .32*np.sin(6*b+seed))
    pts = array(np.cos(a)*np.cos(b), np.sin(a)*np.cos(b), np.sin(b))*r[..., None]
    return fabric(col, label, centre+pts*radius, mat, wrap=True, caps=True)


def rail(col, line, r, count, side, *, closed=False, dense=True, seed=231):
    rng = np.random.default_rng(seed)
    white = material(col.name+'.Ivory', (.87, .786, .605), max(.26, r*7))
    leg = material(col.name+'.Mint', (.212, .427, .225), max(.26, r*7))
    length = np.linalg.norm(np.diff(line, axis=0), axis=1).sum()
    p = path_sample(line, np.linspace(0, 1, int(length/r*(4 if dense else .74)), endpoint=not closed))
    tube(col, 'Cotton binding', white, p, r, closed=closed, sides=24 if dense else 12, tape=dense)
    if not closed:
        for end in (p[0], p[-1]):
            ellipsoid(col, 'Round cap', white, end, (r*1.04,)*3)
    t = np.linspace(.004 if not closed else 0., .996 if not closed else 1., count, endpoint=not closed)
    top = path_sample(line, t)
    direction = norm(path_sample(line, np.minimum(1., t+.001)) - path_sample(line, np.maximum(0., t-.001)))
    across = np.cross(direction, (0, 0, 1))
    # Round, angled fabric sleeves are swept out to the far side of the track.
    for k, (xyz, out) in enumerate(zip(top, across)):
        foot = xyz+side*r*3.*out-(0, 0, r*8.8)
        tube(col, 'Jade post', leg, np.linspace(foot, xyz, 4), r*np.array([.55, .61, .59, .7]), sides=12)
        if dense:
            tube(col, 'Sleeve seam', white, xyz + np.linspace(-.30, .30, 3)[:, None]*direction[k]*r, r*1.056)
    if dense:
        stitch(col, 'Topstitch', white, p+np.array((0, 0, r*.99)), r*.84, r*.044)
        # Flyaway fibres along the tube, varied in length and direction.
        v = np.gradient(p, axis=0)
        j = rng.integers(0, len(p), int(length/r*75))
        ang = rng.uniform(0, TAU, len(j))[:, None]
        off = norm(np.cross(v[j], (0, 0, 1))) * np.cos(ang)+np.sin(ang)*(0, 0, 1)
        start = p[j]+r*.985*off
        stop = start+r*(rng.normal(0, .085, start.shape)+off*.087)
        _fibres(col, 'Cotton down', white, np.stack((start, .5*(start+stop)+rng.normal(0, r*.026, start.shape), stop), 1),
                r*np.array([.015, .012, .003]))


def tuft(col, mat, pos, dims, rng, strands=750):
    obj = ellipsoid(col, 'Boa tuft', mat, np.array(pos), dims, lobes=.087, res=13, seed=rng.uniform(0, TAU))
    brush(col, obj, mat, rng, strands, dims[2]*.28, (.1, 0., 0.), True)


def greens(root):
    return [material(root.name + '.Jade', c, .58) for c in
            ((.055, .15, .045), (.215, .353, .046), (.124, .235, .032), (.346, .445, .06))]


def hoof(x, y, prints):
    pressed = np.zeros_like(x)
    for cx, cy, theta, scale in prints:
        a, b = x-cx, y-cy
        u = (np.cos(theta)*a-np.sin(theta)*b)/scale
        v = (np.sin(theta)*a+np.cos(theta)*b)/scale
        dist = np.hypot(u, v*.91)
        arc = np.clip((v+.73)*5, 0, 1)
        stamp = np.exp(-((dist-.82)/.225)**2)*arc+.31*np.exp(-(dist/.65)**4)*arc
        pressed = np.maximum(pressed, stamp)
    return pressed


def build_dirt():
    """Adjacent pile samples with shallow, truly depressed hoofmarks."""
    root = _collection('Dirt studies')
    rng = np.random.default_rng(24014)
    # Cross-sections curl over the two outer edges, and meet at the grass seam.
    for idx, (label, base, nap, prints) in enumerate([
            ('Dry', (.57, .305, .124), (.6, .33, .14),
             [(-1., -2.75, .17, .255), (-1.62, -.18, -.24, .233), (-1., 2.23, .14, .245)]),
            ('Damp', (.218, .096, .042), (.254, .11, .054),
             [(1.19, -2.85, .11, .258), (1.43, -.58, -.27, .242), (1., 1.46, -.05, .226), (1.42, 3.41, .08, .23)])]):
        col = piece(root, label)
        mat, hair = material(label+' felt', base, .73), material(label+' brushed fibres', nap, .76)
        x, y = np.meshgrid(np.linspace(*((-2.34, -.03) if idx == 0 else (.03, 2.34)), 195),
                           np.linspace(-4.1, 4.1, 473))
        corner = np.clip((np.abs(y)-3.79)/.31, 0, 1)
        x -= np.sign(x)*.28*(1-np.sqrt(1-corner**2))*np.clip((abs(x)-1.67)/.67, 0, 1)
        marks = hoof(x, y, prints)
        stripe = np.sin(51*x+.4*np.sin(2.1*y+.78*x))+.45*np.cos(137*x+y)
        z = -.071*marks + rng.normal(0, .0052, x.shape)+stripe*(.002 if idx else .006)
        z -= .059*(np.clip((abs(y)-4.)/.10, 0, 1)**3 + np.clip((abs(x)-2.24)/.1, 0, 1)**4)
        obj = fabric(col, label+'.Track', array(x, y, z), mat)
        tint(obj, np.clip(1.0-.48*marks+stripe*(.026 if idx else .074), .22, 1.3))
        brush(col, obj, hair, rng, 240000, .026 if idx else .028, (.09, .96, 0), prints=prints)
        edge_y = np.r_[y[:, 0], y[-1, 1:], y[-2::-1, -1], y[0, -2:0:-1]]
        edge_x = np.r_[x[:, 0], x[-1, 1:], x[-2::-1, -1], x[0, -2:0:-1]]
        edge_z = np.r_[z[:, 0], z[-1, 1:], z[-2::-1, -1], z[0, -2:0:-1]]
        edge = array(edge_x, edge_y, edge_z)
        side = np.stack([edge, array(edge_x, edge_y, -.139), array(.997*edge_x, .998*edge_y, -.17)])
        lip = fabric(col, 'Wrapped lip', side, hair, wrap=True)
        brush(col, lip, hair, rng, 16500, .015)
        fabric(col, 'Backing', array(.997*x[::-1, :], .998*y[::-1, :], -.17), hair)
    verge = piece(root, 'Verge')
    green = greens(root)
    for x0 in (0., -2.29):
        m = fabric(verge, 'Verge', array(np.linspace(x0-.064, x0+.064, 7)[None, :],
                                      np.linspace(-4.1, 4.1, 100)[:, None], .006), green[3])
        brush(verge, m, green[3], rng, 15400, .024)
    for j in range(50):
        tuft(verge, green[rng.integers(3)], (-2.247, -4.+.163*j, .04), (.115, .154, rng.uniform(.06, .14)), rng, 230)
    tube(verge, 'Raised divider', green[3], [[0, -4.095, -.081], [0, 4.095, -.081]], .084)
    bar = np.array([[-2.233, -4.0, .553], [-2.233, 4.0, .553]])
    rail(piece(root, 'Outer rail'), bar, .066, 9, 0)
    return root


def build_banked_turn():
    """Sweeping turn, inclined across the course and rising into a straight."""
    rng = np.random.default_rng(28017)
    root = _collection('Inclined bend')
    bank = piece(root, 'Cambered turf')
    base = material('Meadow', (.216, .312, .041), 1.04)
    blades = material('Grass tips', (.19, .276, .051), .76)
    edge = material('Hem of turf', (.166, .253, .043), .9)
    chalk = material('Worn fibres', (.413, .328, .142), .8)
    grass = greens(root)

    def locus(t, q):
        angle = np.clip(t, -PI/2, PI/2)
        x = -(4.55-q)*np.cos(angle)+np.abs(t-angle)*5.45
        x += (.65+5.81*np.clip((q+2.48)/4.83, 0, 1)**1.15)*np.clip((-t-1.)/.66, 0, 1)**2
        y = (5.48-q)*np.sin(angle)
        rise = .76*np.clip((t+.2)/2.51, 0, 1)**3.3
        z = rise + (.264-.102*q)*np.cos(.86*angle)**2 + .036
        return array(x, y, z)

    t, q = np.meshgrid(np.linspace(-1.66, 2.31, 450), np.linspace(-2.58, 2.36, 160), indexing='ij')
    # Turn over the cut felt at the outer edge and round both exposed ends.
    end = .66*(1-np.sqrt(1-np.clip((abs(q+.11)-1.68)/.79, 0., 1.)**2))
    t += end/5.45*(np.clip((-t-1.4)/.26, 0, 1)-np.clip((t-2.05)/.26, 0, 1))
    points = locus(t, q)
    rim = np.clip((abs(q+.11)-2.27)/.2, 0, 1)
    wear = np.exp(-((q-1.46+.04*np.sin(t*5))/.129)**2)
    points[:, :, 2] += rng.normal(0, .0055, t.shape) - .137*rim**3-.017*wear
    shade = .91+.49*np.tanh(2.7*np.cos(q*6+.065*np.sin(4*t)))+.106*np.cos(q*62+t*4)
    top = fabric(bank, 'Mown strips', points, base)
    tint(top, shade-.25*rim-.215*wear)
    brush(bank, top, blades, rng, 192000, .032, (.2, .85, 0))
    # A scuffed trail just inside the fence, sparse at the ends.
    i, j = np.nonzero(wear*rng.uniform(0., 1., q.shape) > .055)
    roots = points[i, j]
    tufts = np.repeat(roots, 11, 0)+rng.normal(0, (.023, .024, .006), (len(roots)*11, 3))
    _fibres(bank, 'Scuff along inner rail', chalk,
            np.stack([tufts, tufts+[0., .012, .024], tufts+[.003, .033, .025]], 1), [.004, .004, .001])
    border = np.concatenate((points[0, :], points[1:, -1], points[-1, -2::-1], points[-2:0:-1, 0]))
    bottom = border.copy()
    bottom[:, 2] = -.16
    flank = fabric(bank, 'Bank', np.stack([bottom, border]), edge, wrap=True)
    brush(bank, flank, edge, rng, 141000, .031, (.6, .16, .1))
    mesh_obj(bank, 'Backing', bottom, [list(reversed(range(len(bottom))))], edge)
    outer = piece(root, 'Outer rail')
    inner = piece(root, 'Inner rail')
    for i, (a, b, count) in enumerate([(-1.613, 1.262, 22), (1.34, 2.282, 7)]):
        rail(outer, locus(np.linspace(a, b, 390), -1.985)+(0, 0, .613), .076, count, -1, seed=i)
    rail(inner, locus(np.linspace(-1.618, 2.26, 380), 1.885)+(0, 0, .59), .071, 19, 1)
    hedge = piece(root, 'Outside hedge')
    for xyz in locus(np.linspace(.03, 1.302, 33), -2.31):
        tuft(hedge, grass[rng.choice([0, 1, 2])], xyz + (0, 0, .1), (.28, .239, rng.uniform(.13, .305)), rng, 1350)
    return root


def spline(points, *, cycle=False, steps=19):
    q = np.asarray(points, float)
    p = np.vstack([q[-1], q, q[:2]] if cycle else [q[0], q, q[-1]])
    a, b, c, d = (p[i:i+len(p)-3, None] for i in range(4))
    t = (np.arange(steps)/steps)[None, :, None]
    xy = b + .5*t*(c-a+t*(2*a-5*b+4*c-d+t*(3*(b-c)+d-a)))
    s = xy.reshape(-1, 2)
    return s if cycle else np.vstack([s, q[-1]])


def pad(col, label, xy, mat, z, radius, height):
    # Cross-section, in local normal coordinates, of the rounded stitched rim.
    tangent = norm(np.roll(xy, -1, axis=0)-np.roll(xy, 1, axis=0))
    inward = np.c_[-tangent[:, 1], tangent[:, 0]]

    def outline(h, offset):
        return np.c_[xy + inward*offset, np.full(len(xy), h)]
    sections = [outline(z-height, radius), outline(z-height*.92, radius*.42),
                outline(z-height*.71, .0), outline(z-height*.41, .0),
                outline(z-height*.13, radius*.35), outline(z, radius), outline(z, radius*1.1)]
    plinth = fabric(col, label, np.stack(sections), mat, wrap=True, caps=True)
    plinth.data.polygons[-1].use_smooth = False
    plinth.data.polygons[-2].use_smooth = False
    return plinth, outline(z, radius*1.67)


def build_starting_chute():
    root = _collection('Junction')
    rng = np.random.default_rng(28026)
    forest = material('Forest wool', (.035, .087, .018), 1.06)
    thread = material('Ochre thread', (.55, .41, .134), .6)
    field = piece(root, 'Dark field')
    outer = spline([(-3., -5.), (0., -5.018), (3.22, -4.98), (4.23, -4.6), (4.74, -3.39),
                    (4.85, -.3), (5.18, .71), (6.34, 2.05), (6.59, 2.94), (6.49, 4.3),
                    (6.12, 4.77), (4., 4.92), (1.91, 4.59), (-1., 4.18), (-3.64, 4.88),
                    (-4.95, 5.06), (-5.95, 4.81), (-6.16, 3.95), (-5.37, 1.01),
                    (-5.19, -1.73), (-5.11, -3.65), (-4.63, -4.57)], cycle=True)
    base, line = pad(field, 'Stitched field', outer, forest, 0, .068, .165)
    brush(field, base, forest, rng, 336000, .045)
    stitch(field, 'Running stitch', thread, np.vstack([line, line[0]]), .208, .013)
    turf = piece(root, 'Apron')
    left = spline([(-1.82, -4.997), (-1.82, -2.18), (-2.26, -.64), (-4.22, 2.67), (-5.75, 4.76)])
    right = spline([(1.03, -5.), (1.05, -2.29), (1.39, -.42), (2.34, .96),
                    (3.6, 1.89), (5.19, 2.33), (6.49, 2.35)])
    fork = spline([(6.25, 4.42), (4.45, 4.29), (2.91, 3.88), (1.52, 3.28),
                   (.27, 2.33), (-.42, 1.31), (-.72, .81), (-1.02, .761), (-1.31, 1.),
                   (-1.95, 1.97), (-3.25, 3.83), (-4.35, 5.01)])
    spring = material('New growth', (.335, .464, .035), .67)
    nap = material('Turf highlights', (.291, .409, .021), .58)
    track, _ = pad(turf, 'Joined fairway', np.vstack([right, fork, left[::-1]]), spring, .036, .016, .085)
    brush(turf, track, nap, rng, 255000, .032, (.04, .96, 0))
    # Fine brushed strands follow both directions of travel.
    for path, other, n in ((right, fork[115::-1], 29), (left, fork[:128:-1], 21)):
        a = path_sample(path, np.linspace(.45, 1., 160))
        b = path_sample(other, np.linspace(.0, 1., 160))
        t = rng.uniform(.03, .97, (n, 1, 1))
        sweep = a[None]*t + b[None]*(1-t)
        tube_z = .043+.003*rng.normal(size=(n, len(a)))
        _fibres(turf, 'Bent grass', nap, np.dstack([sweep, tube_z]), [.012])
    for name, path, n, side in [('Left', left, 18, -1), ('Right', right, 19, 1), ('Fork', fork, 23, 1)]:
        rail(piece(root, name), np.c_[path, np.full(len(path), .348)], .041, n, side)
    hedge = piece(root, 'Hedge beyond junction')
    green = greens(root)
    for xyz in spline([(-3.15, 4.39), (-1.14, 3.67), (.77, 3.89), (2.17, 4.47), (3.96, 4.62)], steps=4):
        shade = green[rng.choice([0, 0, 2])]
        for angle in np.arange(4)*PI/2:
            pos = np.r_[xyz + .195*np.array([math.cos(angle), math.sin(angle)]), .205]
            tuft(hedge, shade, pos, (.272, .247, rng.uniform(.18, .354)), rng, 990)
    return root


def oval(r, h, half=3.38):
    angle = np.linspace(-PI/2, PI/2, 122)
    side = array(half+r*np.cos(angle), r*np.sin(angle), h)
    return np.vstack([side, side * (-1, -1, 1), side[0]])


def miniature_stand(parent):
    """Place a self-contained copy of the 09 building on the backstretch."""
    from grandstands import build_hanshin_stand
    stand = build_hanshin_stand(display=False)
    parent.children.link(stand)
    bpy.context.scene.collection.children.unlink(stand)
    stand.name = 'Miniature.Hanshin'
    scale = np.array([.086, .046, .070])
    offset = np.array([0., 4.114, -.070*1.166])
    for ob in stand.all_objects:
        ratio = scale.copy()
        if ob.users_collection[0].name.endswith('Clubhouse'):
            ratio[1] = .033
        ob.location = offset + ratio * np.array(ob.location)
        ob.scale = ratio
    for c in stand.children:
        c.instance_offset = scale * np.array(c.instance_offset) + offset
        c.asset_clear()


def woods(root, rng, green, pink):
    trunk = material('Chestnut', (.207, .081, .023), .32)
    lemon = material('Lemon', (.592, .516, .098), .35)
    pine = material('Bottle green', (.022, .089, .022), .29)
    palette = [green[2], lemon, pine, green[3], green[0]]
    edge = piece(root, 'Miniature.Woodland')

    def tree(x, y, size, shade):
        z = size * .46
        tube(edge, 'Stock', trunk, [[x, y, 0], [x, y, .106*size], [x, y, z]],
             size*np.array([.112, .081, .047]), sides=8)
        a0 = rng.uniform(0, TAU)
        for j in range(6):
            a = a0 + j*TAU/5
            r = 0 if j == 5 else .185
            xyz = np.array([x, y, z])+size*np.array([r*np.cos(a), r*np.sin(a), .23 if j == 5 else rng.uniform(-.05, .063)])
            tuft(edge, shade, xyz, size*np.array([.203, .197, .215]), rng, 342)

    # Curved outer gardens leave the long sides open for viewing.
    for side in (1, -1):
        for j, (x, y) in enumerate([(6.36, 1.72), (6.17, 2.31), (5.83, 2.98),
                                    (5.31, 3.62), (4.56, 3.84), (4.42, 4.31),
                                    (5.16, 4.22), (5.73, 3.61), (6.04, 3.17),
                                    (6.42, 2.64), (6.65, 2.08), (6.54, 1.29)]):
            tree(side*x, y, rng.uniform(.62, .963), palette[(j+side)%5])
        for j, (x, y) in enumerate([(6.41, -1.81), (5.98, -2.57), (5.34, -3.29), (4.72, -3.83)]):
            tree(side*x, y, rng.uniform(.77, 1.), palette[(j*2+1+side)%5])
        for x, y in [(4., 3.42), (4.49, -4.02), (6.47, -1.53)]:
            for j in range(5):
                a = j*2.35
                tuft(edge, pink, (x*side+.2*np.cos(a), y+.096*np.sin(a), .132), (.124, .11, .136), rng, 120)
    for j, x in enumerate(np.linspace(-3.93, 3.93, 11)):
        tree(x, -4.287+.011*x*x, rng.uniform(.84, 1.075), palette[(j*3)%5])
        if j % 2:
            tuft(edge, green[2], (x-.36, -4.26, .153), (.2, .19, .23), rng, 290)
    for x in np.r_[np.arange(-3.84, -.24, .256), np.arange(.24, 3.85, .256)]:
        tuft(edge, green[rng.integers(0, 3)], (x, 3.527, .082), (.131, .118, .127), rng, 128)


def miniature_finish(root, rng, green):
    col = piece(root, 'Miniature.Finish')
    red = material('Camellia', (.52, .019, .021), .25)
    ivory = material('Tape', (.863, .763, .528), .25)
    gold = material('Oat', (.594, .335, .022), .25)
    stripe = array(np.array([[-.053, .053]]), np.array([[1.25], [3.467]]), .047)
    fabric(col, 'Line', stripe, ivory)
    for side in (-1, 1):
        x = side*1.617
        for j in range(4):
            z = .02+j*.083
            tube(col, 'Pole', red if j % 2 == 0 else ivory, [[x, 1.163, z], [x, 1.163, z+.083]], .044)
        ellipsoid(col, 'Plate', ivory, (x, 1.163, .394), (.089, .045, .115))
        ellipsoid(col, 'Leafy bed', green[0], (.593*side, 1.278, .074), (.38, .202, .121), lobes=.05)
        for j in range(3):
            for k in range(3):
                tuft(col, red if (j+k)%3 else ivory, ((.42+.17*j)*side, 1.143+.142*k, .204),
                     (.111, .115, .114), rng, 225)
    t = np.linspace(0, PI, 49)
    for j, colour in enumerate([green[1], ivory, red, gold]):
        r = .194-.043*j
        arc = array(r*np.cos(t), 1.23-j*.009, .44+r*np.sin(t))
        path = np.vstack([[r*.62, 1.23-j*.009, .028], arc, [-r*.62, 1.23-j*.009, .028]])
        tube(col, 'Winner arch', colour, path, .036-j*.002, sides=11)


def build_racecourse():
    """Illustrative course, main track and inner dirt loop on one soft play mat."""
    root = _collection('Miniature racecourse')
    rng = np.random.default_rng(28010)
    green = greens(root)
    binding = material('Olive binding', (.177, .204, .011), .46)
    ochre = material('Stitches', (.79, .63, .268), .34)
    pink = material('Sakura', (.79, .208, .192), .31)
    grass = material('Chartreuse', (.25, .323, .004), .28)
    turf = material('Ryegrass', (.104, .17, .004), .23)
    sand = material('Dirt oval', (.532, .234, .061), .29)
    for mat in (grass, binding, turf, sand):
        mat.node_tree.nodes['Principled BSDF'].inputs['Sheen Weight'].default_value = .04
        for n in mat.node_tree.nodes:
            if n.type == 'VALTORGB':
                for stop, delta in zip(n.color_ramp.elements, [.88, 1.1]):
                    stop.color = (*(np.array(mat.diffuse_color[:3])*delta), 1.)
    mat = piece(root, 'Miniature.Mat')
    outer = spline([(0, -4.89), (3.61, -4.866), (5.33, -4.255), (6.55, -2.94),
                    (7.04, -1.33), (7.098, .98), (6.788, 3.228), (5.8, 4.807),
                    (4.081, 5.237), (0, 5.247), (-4.081, 5.237), (-5.8, 4.807),
                    (-6.788, 3.228), (-7.098, .98), (-7.04, -1.33), (-6.55, -2.94),
                    (-5.33, -4.255), (-3.61, -4.866)], cycle=True)
    board, seam = pad(mat, 'Felt mat', outer, binding, 0., .091, .216)
    brush(mat, board, binding, rng, 206000, .023)
    stitch(mat, 'Running stitch', ochre, np.vstack([seam, seam[0]]), .079, .009)
    lawn = piece(root, 'Miniature.Infield')
    middle, _ = pad(lawn, 'Inside grass', oval(1.89, 0)[:-1, :2], grass, .029, .021, .064)
    brush(lawn, middle, grass, rng, 94300, .014)
    track = piece(root, 'Miniature.Surface')
    for j, (ra, rb) in enumerate([(1.872, 2.339)]+[(2.339+.204*j, 2.339+.204*(j+1)) for j in range(5)]):
        dye = sand if j == 0 else (grass if j % 2 == 0 else turf)
        strips = np.stack([oval(r, z)[:-1] for r, z in [(rb, .021), ((ra+rb)/2, .032), (ra, .021)]])
        m = fabric(track, 'Dirt' if j == 0 else 'Stripe', strips, dye, wrap=True)
        brush(track, m, dye, rng, 30300, .016, (.92, .06, 0))
    for r in (1.866, 2.337, 3.369):
        rail(piece(root, 'Miniature.Railing'), oval(r, .168), .0182, 114, 1, closed=True, dense=False)
    miniature_stand(root)
    woods(root, rng, green, pink)
    miniature_finish(root, rng, green)
    return root
