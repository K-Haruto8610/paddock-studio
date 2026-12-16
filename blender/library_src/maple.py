"""Late autumn maple, cut from felt. Blender +Z up, in metres.

Use the three prototypes from app/treeShapes.json. A crown is a set of
overlapping seven-lobed leaves on curved twigs. Nothing fills the space
under the leaves, including in the backs and undersides of the shelves.
"""
import json
from math import tau
from pathlib import Path

import bpy
import numpy as np
from mathutils.kdtree import KDTree

from flora import _closed_shell
from wool import _collection, _felt, _fibres, _link, _surface


SHAPES = Path(__file__).resolve().parents[2] / 'app' / 'treeShapes.json'
LEAF = .45  # MAPLE_LEAF in app/treeModels.ts, before the 0.5 to 1.0 variation


def _unit(p):
    return p / np.linalg.norm(p, axis=-1, keepdims=True)


def _dye(name, colour):
    rgb = np.array(list(bytes.fromhex(colour))) / 255
    return _felt('Maple.' + name, ((rgb + .055) / 1.055) ** 2.4)


def _down(col, mesh, mat, rng, density, loft):
    """Short, slightly curled fibres on both faces and the rounded cut edge."""
    p, n = _surface(mesh, rng, density)
    t = np.linspace(0, 1, 3)[None, :, None]
    curl = rng.normal(0, .33, size=p.shape)
    lift = rng.uniform(.38, 1.24, (len(p), 1)) * loft
    comb = n + rng.normal(0, .92, size=p.shape)
    pts = p[:, None] + lift[:, None] * (
        (t - .08) * comb[:, None] + np.sin(np.pi * t) * curl[:, None]
    )
    rad = rng.uniform(.0014, .0030, (len(p), 1)) * [1., .74, .15]
    pts[..., 2] = np.maximum(.003, pts[..., 2])
    _fibres(col, mesh.name + '.Fuzz', mat, pts, rad)


def _stem(col, name, mat, rng, controls, r0, r1):
    """Bent tapered wrapping, with a narrow spiral indent and a fuzzy surface."""
    pts = np.array(controls)
    tangent = np.gradient(pts, axis=0)
    v = np.linspace(0., 1., 46, endpoint=False)[:, None]
    basis = np.column_stack(((1 - v)**3, 3*v*(1 - v)**2, 3*v*v*(1 - v), v**3))
    segments = [basis @ np.array([a, a + u/3, b - w/3, b])
                for a, b, u, w in zip(pts, pts[1:], tangent, tangent[1:])]
    path = np.vstack([*segments, pts[-1]])
    axis = _unit(np.gradient(path, axis=0))
    across = _unit(np.cross((0, 1, 0), axis))
    other = np.cross(axis, across)
    along = np.r_[0., np.cumsum(np.linalg.norm(np.diff(path, axis=0), axis=1))]
    t = along[:, None] / along[-1]
    a = tau * np.arange(72)[None] / 72
    radius = r0 + (r1-r0) * t**.50
    groove = (.5 + .5 * np.cos(tau * along[:, None] / .188 - a))**4
    radius = radius - .014 * groove * np.sin(np.pi * t)**.3
    ring = path[:, None] + radius[..., None] * (
        across[:, None] * np.cos(a)[..., None] + other[:, None] * np.sin(a)[..., None])
    ring[..., 2] = np.maximum(0., ring[..., 2])
    caps = np.broadcast_to(path[[0, -1], None], (2, ring.shape[1], 3))
    mesh = _closed_shell(col, name, np.vstack((caps[:1], ring, caps[1:])), mat)
    _down(col, mesh, mat, rng, 2600, .021)


def _outline():
    # Each sector runs from the valley on one side of a lobe to the next.
    # The shorter outer fingers curve back along the petiole.
    xy = []
    for angle, length in zip(range(-114, 115, 38), (.46, .72, .86, 1., .86, .72, .46)):
        a = np.deg2rad(angle)
        fwd, side = np.array([np.cos(a), np.sin(a)]), np.array([-np.sin(a), np.cos(a)])
        xy.append(.29 * fwd - .10 * side)
        for x, y in ((.55, -.136), (.87, -.086), (1., 0.), (.87, .086), (.55, .136)):
            xy.append(length * x * fwd + y * np.sqrt(length) * side)
    xy.extend([(-.21, .224), (-.20, .118), (-.19, .0), (-.20, -.118)])
    return np.array(xy)


def _shells(col, name, mat, points, n):
    """Batch closed solids with shared normal rings and a single vertex per pole."""
    count = len(points)
    rings = np.arange(1, points.shape[1]-1, dtype=np.int32).reshape(-1, n)
    adj = np.roll(rings, -1, axis=1)
    bottom = np.stack((np.zeros(n, np.int32), adj[0], rings[0]), axis=-1)
    sides = np.stack((rings[:-1], adj[:-1], adj[1:], rings[1:]), axis=-1)
    top = np.stack((rings[-1], adj[-1], np.full(n, points.shape[1]-1, np.int32)), axis=-1)
    face_index = np.concatenate((bottom.ravel(), sides.ravel(), top.ravel()))
    starts = np.r_[np.arange(n)*3, 3*n + np.arange(sides.size//4)*4, 3*n + sides.size + np.arange(n)*3]
    indices = np.arange(count, dtype=np.int32)[:, None]
    corners = face_index + indices * points.shape[1]
    polys = starts.astype(np.int32) + indices * len(face_index)
    mesh = bpy.data.meshes.new(name)
    mesh.vertices.add(points.size // 3)
    mesh.vertices.foreach_set('co', np.ascontiguousarray(points, np.float32).ravel())
    mesh.loops.add(corners.size)
    mesh.loops.foreach_set('vertex_index', corners.ravel())
    mesh.polygons.add(polys.size)
    mesh.polygons.foreach_set('loop_start', polys.ravel())
    mesh.polygons.foreach_set('use_smooth', np.ones(polys.size, bool))
    mesh.update(calc_edges=True)
    _link(col, mesh, mat)
    return mesh, rings


def _bud_forks(axes, radii, rng):
    """On long boughs grow a lateral twig and a pendant leaf at mid-span."""
    length = np.linalg.norm(np.diff(axes, axis=1), axis=2).sum(axis=1)
    fork = length > 1.42
    if not np.any(fork):
        return axes, radii, np.empty((0, 3))
    path = axes[fork]
    size = radii[fork]
    n = path.shape[1]
    t = np.linspace(0., 1., n)[None, :, None]
    def part(start):
        pos = np.linspace(start, start+.5, n) * (n-1)
        lo = np.floor(pos).astype(int)
        hi = np.ceil(pos).astype(int)
        a = pos-lo
        return (path[:, lo]*(1.-a[:, None]) + path[:, hi]*a[:, None],
                size[:, lo]*(1.-a) + size[:, hi]*a)
    first, r0 = part(0.)
    last, r1 = part(.5)
    start = last[:, :1]
    end = start + rng.uniform([-.48, -.38, -.27], [.48, .38, .17], start.shape)
    mid = .5*(start+end) + rng.uniform([-.09, -.12, .09], [.09, .12, .23], start.shape)
    twigs = (1.-t)**2*start + 2*t*(1.-t)*mid + t*t*end
    width = np.minimum(.031, r1[:, :1]*.73)*(1.-t[0, :, 0]) + .008*t[0, :, 0]
    return np.vstack((axes[~fork], first, last, twigs)), np.vstack((radii[~fork], r0, r1, width)), end[:, 0]


def _limbs(col, name, mat, axes, radii, rng):
    """Rounded overlapping ends keep a branch fork closed from both sides."""
    direction = _unit(np.gradient(axes, axis=1))
    u = np.empty_like(direction)
    up = np.eye(3)[np.argmin(np.abs(direction[:, 0]), axis=1)]
    u[:, 0] = _unit(np.cross(up, direction[:, 0]))
    for j in range(1, axes.shape[1]):
        n = direction[:, j]
        u[:, j] = _unit(u[:, j-1] - np.sum(u[:, j-1]*n, axis=1)[:, None]*n)
    v = np.cross(direction, u)
    angle = np.arange(12) * tau / 12
    offset = radii[:, :, None, None] * (u[:, :, None]*np.cos(angle)[:, None]
                                      + v[:, :, None]*np.sin(angle)[:, None])
    cap = np.array([-1, 1])[None, :, None] * direction[:, [0, -1]] * radii[:, [0, -1], None]
    tips = axes[:, [0, -1]] + cap
    bevel = axes[:, [0, -1], None] + .72*cap[:, :, None] + .68*offset[:, [0, -1]]
    skin = np.concatenate((bevel[:, :1], axes[:, :, None]+offset, bevel[:, 1:]), axis=1)
    points = np.concatenate((tips[:, :1], skin.reshape(len(axes), -1, 3), tips[:, 1:]), axis=1)
    mesh, _ = _shells(col, name, mat, points, len(angle))
    _down(col, mesh, mat, rng, 940, .018)


def _blades(col, name, mat, base, basis, sizes, rng):
    """Closed, pillowed leaves with curved tips, laid in batches by dye."""
    count = len(base)
    outline = _outline()
    # Five rings join the underside to the upper face without a normal seam.
    fraction = np.array([.50, .925, 1., .91, .48])
    height = np.array([-.048, -.038, -.004, .045, .057])
    xy = outline[None] * fraction[:, None, None]
    xy = np.vstack((np.zeros((1, 2)), xy.reshape(-1, 2), np.zeros((1, 2))))
    z = np.r_[-.049, np.repeat(height, len(outline)), .055]
    x = np.broadcast_to(xy[:, 0], (count, len(xy)))
    y = xy[:, 1] * rng.uniform(.88, 1.07, (count, 1))
    z = (z + y*y * rng.uniform(.05, .24, (count, 1)) - x*x * rng.uniform(.07, .24, (count, 1))
         + x*y * rng.uniform(-.19, .19, (count, 1)))
    local = np.stack((x, y, z), axis=-1)
    points = base[:, None] + (local * sizes[:, None, None]) @ basis
    mesh, rings = _shells(col, name, mat, points, len(outline))
    # Emboss the five long veins with fine tapered strands of matching thread.
    tip = np.arange(9, 34, 6)
    row = points[:, rings[2:, tip][::-1]]
    centre = np.broadcast_to(points[:, -1, None, None], (count, 1, 5, 3))
    veins = np.concatenate((centre, row), axis=1)
    veins[:, 1:3] += basis[:, None, None, 2] * .0027
    _fibres(col, name + '.Veins', mat, veins.transpose(0, 2, 1, 3).reshape(-1, 4, 3),
            np.repeat(sizes, 5)[:, None] * [.006, .019, .012, .002])
    _down(col, mesh, mat, rng, 465, .014)


def _stock(col, name, bark, rng, number, anchor, lean, radius):
    """Bend the three stems in different planes and brace each shelf from below."""
    x, y, z = anchor
    foot = np.array([.1 * lean, -.03, .60])
    if number == 1:
        controls = [
            (0., 0., 0.), (0., 0., .37), foot,
            (.35*lean, .02, .30*z), (.23*lean, -.044, .42*z),
            (.34*x-.18*lean, -.21, .56*z), (.61*x, -.07, .71*z),
            (.93*x, .08, .83*z), anchor,
        ]
        r0, r1 = .018 + 1.25*radius*1.35, .018 + 1.25*radius*.82
    else:
        d = np.sign(x)
        controls = [
            foot, (.21*lean + .074*d, .17*y, .30*z), (.22*lean + .39*d, .96*y, .52*z),
            (.30*x, 1.24*y, .68*z), (.58*x, 1.18*y, .72*z),
            (.85*x, .87*y, .82*z), anchor,
        ]
        r0, r1 = .212, .113
    _stem(col, name + '.Stem', bark, rng, controls, r0, r1)
    return np.asarray(controls[-4:])


def _braces(col, name, bark, stock, branches, main, rng):
    # Let the forks show below the skirt. Each join meets the centreline
    # of a stem, then runs to two adjacent ribs of the shelf.
    arms = len(branches[0])
    t = np.linspace(0., 1., 12)[:, None]
    pts, widths, sprigs = [], [], []

    def bough(src, bend, dest, a, b):
        curve = (1.-t)**2 * src + 2*t*(1.-t) * bend + t*t * dest
        pts.append(curve)
        widths.append(a*(1.-t[:, 0])+b*t[:, 0])

    for i in range(0, arms, 2):
        src = stock[1 + (i//2) % 2]
        target = branches[1][2*i+1, 3]
        centre = .51*src + .49*target
        centre[2] -= .14
        mid = src*.60 + centre*.40
        mid[2] += .19
        bough(src, mid, centre, .108, .062)
        for j in (2*i, 2*i+1):
            end = branches[1][j, 3]
            bend = .55*centre + .45*end
            bend[2] += .17 if j % 2 else -.11
            bough(centre, bend, end, .067, .037)
    # Longer horizontal forks are visible through the air below each shelf.
    # Continue their tips beneath the rim with a few individual hanging leaves.
    sign = np.sign(stock[-1, 0])
    for direction in ((-1., 1.) if main else (sign,)):
        src = stock[0]
        centre = src + [direction*1.04, -.11, .70 if main else .21]
        bough(src, src + [direction*.30, -.13, .66 if main else .34], centre, .146, .095)
        shelf = centre + [direction*(.58 if main else 1.06), .06, .85 if main else .19]
        bough(centre, centre + [direction*.50, -.03, .18], shelf, .106, .068)
        end = min(branches[1][:, 4], key=lambda p: np.linalg.norm(p-shelf))
        bough(shelf, .5*(shelf+end)+[-.06, .12, .22], end, .079, .036)
        inner = centre + [direction*.78, -.19, -.08 if main else -.26]
        bough(centre, .5*(centre+inner)+[.04, .03, .15], inner, .054, .032)
        for start in (inner, shelf):
            tip = start + [direction*.85, -.15, -.18 if main else -.48]
            bend = .5*(tip+start)+[direction*.17, -.12, .38]
            bough(start, bend, tip, .038, .020)
            for step in (.29, .54, .93):
                node = (1.-step)**2*start + 2*step*(1.-step)*bend + step*step*tip
                end = node + [direction*rng.uniform(-.05, .23), rng.uniform(-.22, .17),
                              rng.uniform(-.44, .04)]
                bough(node, .5*(node+end)+[.05, .08, .03], end, .017, .010)
                sprigs.append(end)
    axes, radii, buds = _bud_forks(np.array(pts), np.array(widths), rng)
    _limbs(col, name + '.Forks', bark, axes, radii, rng)
    return np.vstack((sprigs, buds))


def _canopy(col, number, mass, dye, bark, rng, lean, trunk_radius):
    """Aim each leaf down its part of the dome. Each petiole meets a shelf rib."""
    cx, cz, cy = mass['c']
    rx, rz, ry = mass['r']
    cy = -cy
    # Spread a side shelf forward and its opposite back so the near-ground
    # split also reads in the strict +X inspection view.
    if number != 1:
        cy += np.sign(cy) * (.72 if abs(cy) < .5 else .26)
    name = f'Maple.Shelf{number}'
    phase = rng.uniform(0, tau)
    droop = mass.get('droop', False)

    def surface(r, a):
        wave = np.sin(5*a + phase) + .49*np.cos(8*a + phase/2) + .26*np.cos(13*a)
        s = r * (1 + .064 * r * wave)
        lift = 1 - 1.33*r**2.20 + .16 * r * wave
        if number != 1:
            lift -= .42*r**3 * np.maximum(np.cos(a)*np.sign(cx), 0.)
        if droop:
            lift -= .73 * r**3 * np.maximum(-np.cos(a), 0.)
        x = cx + rx*s*np.cos(a)
        if number == 1:
            x -= .73 * r**1.5 * np.maximum(-np.cos(a), 0)
            if col['type'] == 'C':
                x += .47*(1.-r*r)
        return np.stack((x, cy + ry*s*np.sin(a), cz + rz*lift), axis=-1)

    anchor = np.array([.8*cx, .8*cy, cz + .35*rz])
    stock = _stock(col, name, bark, rng, number, anchor, lean, trunk_radius)
    # Fork short boughs twice. End each in one of the outer fans.
    arms = 8 if number == 1 else 6
    branches, widths = [], []
    t = np.linspace(0., 1., 8)[:, None]
    starts = np.tile(anchor, (arms, 1))
    angles = np.arange(arms)*tau/arms + phase
    for level, (r, thick, thin) in enumerate(((.34, .103, .056), (.67, .057, .029), (.98, .030, .011))):
        end = surface(r, angles)
        end[:, 2] -= (1. - .57 * r) * .30
        mid = .5 * (starts + end) + rng.uniform(-.083, .083, end.shape)
        mid[:, 2] += .16 if level else .035
        limbs = starts[:, None]*(1.-t)**2 + mid[:, None]*2*(1.-t)*t + end[:, None]*t*t
        branches.append(limbs)
        widths.append(np.tile(thick + (thin-thick)*t.T, (len(end), 1)))
        starts = np.repeat(end, 2, axis=0)
        angles = np.repeat(angles, 2) + np.tile([-.26, .26], len(end)) * tau / len(end)
        angles += rng.uniform(-.19, .19, len(angles)) * tau / len(angles)

    sprigs = _braces(col, name, bark, stock, branches, number == 1, rng)
    points, radii, buds = _bud_forks(np.vstack(branches), np.vstack(widths), rng)
    sprigs = np.vstack((sprigs, buds))
    _limbs(col, name + '.Boughs', bark, points, radii, rng)
    coords = points.reshape(-1, 3)
    tree = KDTree(len(coords))
    for i, p in enumerate(coords):
        tree.insert(p, i)
    tree.balance()

    count = round(rx * ry * 81)
    j = np.arange(count)
    radius = np.sqrt((j+.5)/count)
    a = phase + j * 2.3999632
    base = surface(radius, a) + rng.normal(0., [.049, .049, .082], (count, 3))
    dangle = (radius > .88) & (rng.random(count) < .28)
    base[dangle, 2] -= rng.uniform(.12, .51, dangle.sum())
    tilt = np.arctan(2.5 * rz / (rx*ry)**.5 * radius**1.2) + rng.normal(.06, .22, count)
    tilt[dangle] = rng.uniform(.98, 1.57, dangle.sum())
    theta = a + rng.normal(0., .47, count)
    limb = np.array([tree.find(p)[0][:] for p in base])
    mid = .5*(limb+base) + rng.normal(0., .041, base.shape)
    mid[:, 2] += .045
    _fibres(col, name + '.Petioles', bark, np.stack((limb, mid, base), axis=1), [.014, .013, .008])
    base = np.vstack((base, sprigs))
    tilt = np.r_[tilt, rng.uniform(.62, 1.68, len(sprigs))]
    theta = np.r_[theta, rng.uniform(-2.50, -.59, len(sprigs))]
    count = len(base)
    forward = np.column_stack((np.cos(tilt)*np.cos(theta), np.cos(tilt)*np.sin(theta), -np.sin(tilt)))
    side = np.column_stack((-np.sin(theta), np.cos(theta), np.zeros(count)))
    up = np.cross(forward, side)
    roll = rng.normal(0., .32, (count, 1))
    side = np.cos(roll)*side + np.sin(roll)*up
    basis = np.stack((forward, side, np.cross(forward, side)), axis=1)

    scale = rng.uniform(.79, 1., count)
    small = (rng.random(count) < .18) | np.r_[dangle, np.zeros(len(sprigs), bool)]
    scale[small] = rng.uniform(.50, .75, small.sum())
    col[name + '.count'] = count
    col[name + '.scale_range'] = [float(scale.min()), float(scale.max())]

    # Overlapping dye baths leave pale orange tips and pockets of deeper red.
    colour = (rng.random(count) + .12*np.sin(2.4*base[:, 0] + base[:, 1])
              + .14*np.cos(3.4*base[:, 1] + base[:, 2]))
    shade = np.digitize(colour, [.08, .30, .57, .86])
    for i, mat in enumerate(dye):
        mask = shade == i
        _blades(col, name + '.' + mat.name.split('.')[-1], mat, base[mask], basis[mask], LEAF*scale[mask], rng)


def _maple(index):
    data = json.loads(SHAPES.read_text(encoding='utf8'))['maple']
    profile = data['types'][index]
    col = _collection('Maple.' + profile['name'])
    col['type'] = profile['name']
    col['seed'] = 1805 + 7919*index
    rng = np.random.default_rng(col['seed'])
    bark = _dye('Bark', '764731')
    dyes = [_dye(name, code) for name, code in (
        ('Carmine', '9b2326'), ('Vermilion', 'b9342b'), ('Persimmon', 'cb5328'),
        ('Orange', 'd4692f'), ('Amber', 'ed9239'))]
    for j, mass in enumerate(profile['masses']):
        _canopy(col, j+1, mass, dyes, bark, rng, profile['lean'], data['radius'])
    # Flat-rooted felt runners spread from the foot to the ground.
    t = np.linspace(0, 1, 14)[None]
    a = tau*np.arange(6)[:, None]/6 + rng.uniform(.04, .30, (6, 1)) + .27*t
    reach = .17 + rng.uniform(.55, .84, (6, 1))*t
    radius = rng.uniform(.118, .15, (6, 1)) * (1.-t)**1.15 + .013
    roots = np.stack((np.cos(a)*reach, np.sin(a)*reach, radius+.24*(1.-t)**4), axis=-1)
    _limbs(col, 'Maple.Roots', bark, roots, radius, rng)
    return col


def build_maple():
    """A, a long lower shelf on the left and the crown tilted right."""
    return _maple(0)


def build_maple_b():
    """B, staggered from high left to low right."""
    return _maple(1)


def build_maple_c():
    """C, two offset right shelves with a shorter drooping left branch."""
    return _maple(2)
