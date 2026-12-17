"""Felt plants for Cycles. The pile is stored as actual loops with a finer nap.

Blender coordinates are in metres, +Z up. No dependencies on the race, the
stage, the lighting, or the scene's random state. Keep the curves with their
backings when instancing a collection.
"""
from math import tau

import bpy
import numpy as np
from mathutils.kdtree import KDTree

from wool import _collection, _felt, _fibres, _link, _surface


def _closed_shell(col, name, rings, mat):
    """Revolve from base to tip. Shared vertices across the wrap and at poles."""
    verts = np.vstack((rings[0, 0], rings[1:-1].reshape(-1, 3), rings[-1, 0]))
    n = rings.shape[1]
    rows = np.arange(1, len(verts) - 1).reshape(-1, n)
    sides = np.roll(rows, -1, axis=1)
    faces = [(0, b, a) for a, b in zip(rows[0], sides[0])]
    faces.extend(zip(rows[:-1].ravel(), sides[:-1].ravel(), sides[1:].ravel(), rows[1:].ravel()))
    faces.extend((a, b, len(verts) - 1) for a, b in zip(rows[-1], sides[-1]))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts.tolist(), [], faces)
    mesh.update()
    mesh.polygons.foreach_set("use_smooth", np.ones(len(faces), bool))
    _link(col, mesh, mat)
    return mesh


def _locks(mesh, rng, size):
    # Distribute fairly even clumps on the *actual* surface. A random spray
    # of roots can expose the backing on a curved lip, even at high density.
    root, normal = _surface(mesh, rng, 32 / (size * size))
    tree = KDTree(len(root))
    for i, xyz in enumerate(root):
        tree.insert(xyz, i)
    tree.balance()
    blocked = root[:, 2] < .25 * size
    keep = []
    for i in rng.permutation(len(root)):
        if not blocked[i]:
            keep.append(i)
            for _, j, _ in tree.find_range(root[i], .459 * size):
                blocked[j] = True
    return root[keep], normal[keep]


def _fleece(col, mesh, mat, rng, size):
    """A lock is a tuft of similarly directed, twisted, overlapping loops.

    Every U-shaped fibre goes back into the backing. Thick loops carry the
    silhouette at broadcast scale, thin frizz breaks up the rim in close-ups.
    """
    root, normal = _locks(mesh, rng, size)
    tangent = np.cross(normal, rng.standard_normal(root.shape))
    tangent /= np.linalg.norm(tangent, axis=1, keepdims=True)
    across = np.cross(normal, tangent)
    loft = rng.uniform(.70, 1.15, (len(root), 1, 1)) * size
    for label, strands, steps, thickness, frizz in (
        ("Boucle", 12, 8, .121, .043),
        ("Nap", 16, 7, .017, .099),
    ):
        # A shared inclination in each lock, plus independent waviness.
        count = len(root) * strands
        shape = (count, 1, 1)
        u = np.linspace(0, 1, steps)[None, :, None]
        h = np.sin(np.pi * u)
        phase = rng.uniform(0, tau, shape) + tau * u
        spread = rng.uniform(-.5, .5, shape)
        x = (u - .5) * rng.uniform(.60, 1.33, shape) + rng.uniform(-.20, .20, shape)
        y = spread + rng.uniform(.06, .23, shape) * np.sin(phase)
        z = h * (.99 - .75 * spread**2 + rng.uniform(-.13, .14, shape)) - .12
        jitter = rng.normal(0, frizz, (count, steps, 3)) * h
        basis = np.stack((tangent, across, normal), axis=1)
        neck = .25 + .75 * np.sqrt(h)
        delta = np.concatenate((neck * x, neck * y, z), axis=2) + jitter
        pts = root[:, None, None] + loft[:, None] * (
            delta.reshape(len(root), strands, steps, 3) @ basis[:, None]
        )
        radii = size * thickness * rng.uniform(.64, 1.27, (count, 1))
        pts[..., 2] = np.maximum(radii.reshape(len(root), strands, 1), pts[..., 2])
        _fibres(col, f"{mesh.name}.{label}", mat, pts.reshape(count, steps, 3), radii)


def _wrapped_stem(col, mat, rng, name, start, end, r0, r1, visible_height):
    """Tapered felt on a local frame with one wrap every 0.127 m."""
    direction = np.subtract(end, start)
    length = np.linalg.norm(direction)
    axis = direction / length
    across = np.cross([0, 1, 0], axis)
    across /= np.linalg.norm(across)
    a = np.arange(96)[None, :] * tau / 96
    z = np.r_[0., 0., .003, .01, np.linspace(.02, length, 206), length][:, None]
    r = r0 + (r1 - r0) * (z / length)**(.83 if r0 > .5 else 1.25)
    groove = .005 * (.5 + .5 * np.cos(tau * z / .127 - a))**5
    r = r - groove * np.sin(np.pi * z / length)**.25
    r[[0, -1]] = 0.
    local = np.stack(np.broadcast_arrays(r * np.cos(a), r * np.sin(a), z), -1)
    body = start + local @ np.stack((across, np.cross(axis, across), axis))
    mesh = _closed_shell(col, name, body, mat)
    root, normal = _surface(mesh, rng, 18000)
    visible = (root[:, 2] > .012) & (root[:, 2] < visible_height)
    root, normal = root[visible], normal[visible]
    t = np.linspace(0, 1, 4)[None, :, None]
    delta = normal * rng.uniform(.004, .018, (len(root), 1)) + rng.normal(0, .012, root.shape)
    hairs = root[:, None] + (t - .12) * delta[:, None] + rng.normal(0, .002, (len(root), 4, 3))
    hairs[:, :, 2] = np.maximum(.002, hairs[:, :, 2])
    _fibres(col, name + ".Nap", mat, hairs, [.0019, .0014, .0012, .0003])


def _trunk(col, rng, core_radius, tip_scale, height, visible_height):
    """STYLE_GUIDE root and upper girth, excluding the nap."""
    mat = _felt(col.name + ".Chestnut", (.235, .091, .043))
    root = .018 + 1.25 * core_radius * 1.35
    tip = .018 + 1.25 * core_radius * tip_scale
    _wrapped_stem(col, mat, rng, col.name + ".Stem", (0., 0., 0.), (0., 0., height), root, tip, visible_height)
    return mat


def _profile(points):
    """Piecewise cubic Bezier section. The final vertex is a single pole."""
    p = np.array(points)
    t = np.linspace(0, 1, 24, endpoint=False)[:, None]
    basis = np.hstack(((1.-t)**3, 3*t*(1.-t)**2, 3*t**2*(1.-t), t**3))
    sections = [basis @ p[i:i+4] for i in range(0, len(p)-1, 3)]
    return np.vstack([*sections, p[-1]]).T[:, :, None]


def _tier(col, mat, rng, name, low, high, width, lobes):
    # An overhanging scalloped hem throws a shadow onto the skirt below.
    a = np.arange(144)[None, :] * tau / 144
    shape, t = _profile([
        (0., .095), (.5, .095), (.73, -.026), (.883, .015),
        (.970, .042), (1.024, .094), (.971, .213),
        (.629, .654), (.268, 1.), (0., 1.),
    ])
    scallop = .79 * np.cos(lobes * a + 1.4*t) + .21 * np.sin((lobes + 3) * a)
    r = width * shape * (1 + .057 * shape * scallop + .012 * np.sin(11 * a + 4*t))
    z = low + (high - low) * t - width * .115 * shape**2 * scallop
    ring = np.stack((r * np.cos(a), r * np.sin(a), z), -1)
    mesh = _closed_shell(col, "Pine." + name, ring, mat)
    _fleece(col, mesh, mat, rng, .091)


def build_pine():
    """Three-tier evergreen. A 3.6 m specimen, origin at the foot."""
    col = _collection("Pine")
    rng = np.random.default_rng(1701)
    _trunk(col, rng, .22, .12, 1.825, 1.14)
    wool = _felt("Pine.Spruce", (.014, .082, .061))
    for tier in (("Lower", .835, 1.99, 1.025, 8),
                 ("Middle", 1.655, 2.73, .855, 7),
                 ("Top", 2.505, 3.53, .567, 6)):
        _tier(col, wool, rng, *tier)
    return col


def build_hedge():
    """Repeat along local X. The end returns are buried in the next unit's pile."""
    col = _collection("Hedge")
    pitch = col["pitch_m"] = 3.4
    rng = np.random.default_rng(1702)
    wool = _felt("Hedge.Moss", (.087, .144, .047))
    # The undulations along the length match both value and slope at the join.
    a = np.arange(96)[None, :] * tau / 96
    x = np.linspace(-pitch/2, pitch/2, 151)
    cap = np.linspace(0, tau / 4, 9)[1:]
    x = np.r_[x[0] - .064*np.sin(cap[::-1]), x, x[-1] + .064*np.sin(cap)][:, None]
    taper = np.r_[np.cos(cap[::-1]), np.ones(151), np.cos(cap)][:, None]
    u = x / pitch * tau
    r = .448 * taper / (np.cos(a)**4 + np.sin(a)**4)**.25
    r *= 1. + .026 * np.sin(7*u + 2*a) + .022 * np.sin(5*u - 3*a)
    y = r * np.cos(a)
    z = .478 + r * np.sin(a) + .028*np.cos(4*u) * (np.sin(a)+1)/2 * taper
    mesh = _closed_shell(col, "Hedge.Boxwood", np.stack(np.broadcast_arrays(x, y, z), -1), wool)
    _fleece(col, mesh, wool, rng, .094)
    return col


def build_broadleaf():
    """Three-lobed leafy prototype, for material and branch studies only."""
    col = _collection("Broadleaf")
    rng = np.random.default_rng(1703)
    bark = _trunk(col, rng, .32, .82, 2.69, 1.91)
    for direction, label in ((-1, "Left"), (1, "Right")):
        _wrapped_stem(col, bark, rng, "Broadleaf." + label + "Branch",
                      (0., 0., .89), (direction * 1.16, -.31, 1.99), .245, .156, 1.89)
    wool = _felt("Broadleaf.Spring", (.141, .302, .061))
    a = np.arange(128)[None, :] * tau / 128
    b = np.linspace(-tau / 4, tau / 4, 65)[:, None]
    # Three pieces meet with some compression, hiding the upper trunk.
    for label, pos, radii, phase in (
        ("Left", (-.826, -.06, 2.38), (.89, .93, .816), 1.0),
        ("Right", (.874, -.15, 2.413), (.873, .93, .82), 2.1),
        ("Top", (-.065, .118, 3.09), (1.026, 1.038, .978), 4.7),
    ):
        r = np.cos(b) * (1 - .054 * np.sin(b) + .024 * np.cos(b)*np.sin(5*a + b + phase))
        xy = np.stack(np.broadcast_arrays(r*np.cos(a), r*np.sin(a), np.sin(b)), -1)
        mesh = _closed_shell(col, "Broadleaf." + label, pos + xy * radii, wool)
        _fleece(col, mesh, wool, rng, .118)
    return col
