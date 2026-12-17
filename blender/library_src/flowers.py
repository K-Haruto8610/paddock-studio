"""A straight, banked section of the finish bed in app/goalBoard.ts.

Centred on the footprint. X runs along the rail and Y points into the infield.
Geometry and the two rows of undyed wool match the 8-row Web layout.
"""
from math import tau

import bmesh
import bpy
import numpy as np

from wool import _collection, _felt, _fibres, _link, _surface


def _mesh(col, name, material, bm):
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.update()
    mesh.polygons.foreach_set("use_smooth", np.ones(len(mesh.polygons), bool))
    _link(col, mesh, material)
    return mesh


def _base(col, rng):
    green = _felt("Flowers.Felt", (.027, .091, .036))
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1)
    for v in bm.verts:
        x, y, z = v.co
        v.co = (x * (col["pitch_m"] - .001), y * 2.55, (z + .5) * (.12 + 1.13 * (y + .5)))
    bmesh.ops.bevel(bm, geom=list(bm.edges), offset=.026, segments=5, affect='EDGES')
    mesh = _mesh(col, "Flowers.Bed", green, bm)
    root, normal = _surface(mesh, rng, 6200)
    keep = (root[:, 2] > .014) & (normal[:, 2] < .7)
    root, normal = root[keep], normal[keep]
    tip = normal * rng.uniform(.004, .010, (len(root), 1)) + rng.normal(0, .005, root.shape)
    fibres = root[:, None] + np.array([-.1, .5, 1.])[None, :, None] * tip[:, None]
    fibres[:, 1] += rng.normal(0, .002, root.shape)
    _fibres(col, "Flowers.BedNap", green, fibres, [.002, .0015, .0005])


def _unit(v):
    return v / np.linalg.norm(v, axis=-1, keepdims=True)


def _bouquets(col, rng, wool, centres):
    # Seven layers, each a ribbon of six parallel turns. Alternate the axis of the
    # turns and roll a little with each wrap. Every end curls back into the core.
    n = len(centres)
    centres = np.asarray(centres)
    radii = rng.uniform(.150, .159, (n, 1, 1, 1))
    squash = np.array([1., 1., .92])
    bm = bmesh.new()
    for pos, radius in zip(centres, radii.ravel()):
        ball = bmesh.ops.create_icosphere(bm, subdivisions=3, radius=radius * .94)
        for v in ball["verts"]:
            v.co = pos + np.array(v.co) * squash
    _mesh(col, wool.name + ".Cores", wool, bm)

    # Distribute the wrap planes over a half turn to avoid showing the bare core.
    pivot = _unit(rng.normal(size=(n, 1, 1, 3)))
    ref = _unit(np.cross(pivot, rng.normal(size=pivot.shape)))
    angles = (np.arange(7) * 3 % 7)[None, :, None, None] * np.pi / 7
    axis = np.cos(angles) * ref + np.sin(angles) * np.cross(pivot, ref)
    axis = _unit(axis + rng.normal(0., .044, axis.shape))
    side = _unit(np.cross(axis, rng.normal(size=axis.shape)))
    across = np.cross(axis, side)
    a = np.linspace(0., tau, 33)[None, None, :, None]
    rings = np.cos(a) * side + np.sin(a) * across
    drift = np.linspace(-.035, .035, len(a[0, 0]))[None, None, :, None]
    shift = np.tile(np.linspace(-.30, .30, 6), 7)[None, :, None, None]
    normal = _unit(rings.repeat(6, axis=1) + (shift + drift) * axis.repeat(6, axis=1))
    height = 1. + np.linspace(-.012, .043, 7).repeat(6)[None, :, None, None]
    loft = height * np.minimum(1., .81 + 1.35 * np.sin(a / 2))
    cord = centres[:, None, None] + normal * radii * loft * squash
    _fibres(col, wool.name + ".Turns", wool, cord.reshape(-1, 33, 3), .0108)

    # Sprout tapered wool fibres from the actual windings, including the silhouette.
    sample = np.arange(n)[:, None]
    idx = rng.integers(cord.shape[1], size=(n, 1250))
    step = rng.integers(2, 30, size=idx.shape)
    loc = cord[sample, idx, step]
    direction = normal[sample, idx, step]
    loc += rng.uniform(0., 1., idx.shape + (1,)) * (cord[sample, idx, step+1] - loc)
    delta = direction * rng.uniform(.012, .021, idx.shape + (1,)) + rng.normal(0., .009, loc.shape)
    hair = loc[:, :, None] + np.linspace(0., 1., 4)[None, None, :, None] * delta[:, :, None]
    hair[:, :, 1:] += rng.normal(0., .0024, hair[:, :, 1:].shape)
    _fibres(col, wool.name + ".Fuzz", wool, hair.reshape(-1, 4, 3), [.0022, .002, .0014, .0004])


def build_flowers():
    col = _collection("Flowers")
    col["pitch_m"] = 3.1
    rng = np.random.default_rng(1804)
    _base(col, rng)
    dyes = {"Rose": (.47, .01, .033), "Wine": (.29, .005, .023), "Ecru": (.85, .752, .572)}
    centres = {name: [] for name in dyes}
    for row in range(8):
        t = (row + .5) / 8
        for i in range(10):
            colour = "Ecru" if row % 4 == 3 else "Rose" if (row * 10 + i) % 3 else "Wine"
            centres[colour].append(((i - 4.5) * .31, (t - .5) * 2.55, .2 + 1.13*t))
    for name, dye in dyes.items():
        _bouquets(col, rng, _felt("Flowers." + name, dye), centres[name])
    return col
