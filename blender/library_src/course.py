"""Reusable sections in metres. X follows the rail, Y points away from the track."""
from math import tau

import bpy
import numpy as np

from wool import _collection, _felt, _fibres, _link, _surface


def _sleeve(col, name, mat, start, end, profile, turns, rng):
    """Stuffed cylinder with rolled edges, a spiral lap and short flyaway fibres."""
    start = np.array(start)
    axis = np.array(end) - start
    length = np.linalg.norm(axis)
    axis /= length
    u = np.cross(axis, (0, 1, 0))
    u /= np.linalg.norm(u)
    v = np.cross(axis, u)
    t = np.linspace(0, 1, max(80, turns * 90))[:, None]
    angle = np.arange(64)[None, :] * tau / 64
    radial = np.cos(angle)[..., None] * u + np.sin(angle)[..., None] * v
    fold = (.5 + .5 * np.cos(turns * tau * t - angle)) ** 16
    radius = np.interp(t, *zip(*profile)) - .004 * fold
    xyz = start + t[..., None] * length * axis + radius[..., None] * radial
    vertices = xyz.reshape(-1, 3)
    rows = np.arange(len(vertices)).reshape(-1, len(angle[0]))
    nxt = np.roll(rows, -1, axis=1)
    faces = list(zip(rows[:-1].ravel(), nxt[:-1].ravel(), nxt[1:].ravel(), rows[1:].ravel()))
    faces.extend((rows[0, ::-1], rows[-1]))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices.tolist(), [], faces)
    mesh.update()
    for poly in mesh.polygons:
        poly.use_smooth = len(poly.vertices) == 4
    _link(col, mesh, mat)
    root, normal = _surface(mesh, rng, 7800)
    tip = normal * rng.uniform(.003, .014, (len(root), 1)) + rng.normal(0, .009, root.shape)
    hair = root[:, None] + np.array([-.1, .45, 1.])[None, :, None] * tip[:, None]
    hair[:, 1] += rng.normal(0, .002, root.shape)
    _fibres(col, name + ".Nap", mat, hair, [.0016, .001, .0003])


def build_rail():
    """Straight repeat. The top runs from -4 to +4 and the post is centred."""
    rng = np.random.default_rng(814)
    col = _collection("Rail")
    col["pitch_m"] = 8.
    cloth = _felt("Rail.Ivory", (.86, .804, .667))
    green = _felt("Rail.Jade", (.092, .331, .213))
    thread = _felt("Rail.EcruThread", (.45, .33, .172))
    # End faces recede a little at the joint to avoid coincident caps.
    _sleeve(col, "Rail.Wrap", cloth, (-3.9995, 0., 1.1), (3.9995, 0., 1.1),
            [(0., .157), (.0025, .17), (.9975, .17), (1., .157)], 5, rng)
    _sleeve(col, "Rail.Post", green, (0., .55, 0.), (0., 0., 1.06),
            [(0., .076), (.025, .096), (.12, .096), (.14, .084),
             (.84, .082), (.86, .104), (1., .104)], 5, rng)
    # Topstitch each turn of the ivory tape. Thread tips tuck back under the nap.
    stitch = np.arange(130)[:, None] + np.linspace(.08, .79, 7)
    t = stitch / 130
    angle = tau * t * 5 + .082
    r = .16 + .015 * np.sin(np.linspace(0, np.pi, 7)) ** .48
    paths = np.stack((8*t - 4, -r*np.sin(angle), 1.1 + r*np.cos(angle)), axis=-1)
    _fibres(col, "Rail.Thread", thread, paths, .004)
    return col


def build_turf():
    """One square of clipped felt. The contact surface is at Z=0, not mid-tile."""
    col = _collection("Turf")
    col["pitch_m"] = 4.
    moss = _felt("Turf.Felt", (.164, .246, .04))
    grass = _felt("Turf.Fresh", (.257, .355, .068))
    shade = _felt("Turf.Moss", (.106, .195, .033))
    mesh = bpy.data.meshes.new("Turf.Backing")
    base = [(x, y, z) for z in (-.10, -.012) for x, y in ((-2,-2), (2,-2), (2,2), (-2,2))]
    mesh.from_pydata(base, [], [(3, 2, 1, 0), (4, 5, 6, 7)] +
                     [(i, (i+1)%4, (i+1)%4+4, i+4) for i in range(4)])
    mesh.update()
    _link(col, mesh, moss)
    rng = np.random.default_rng(441)
    # Clipped loops run with the nap. Periodic direction fields meet at both tile edges.
    x, y = rng.uniform(-2, 2, (2, 132000))
    t = np.linspace(0, 1, 5)[None, :]
    a = (np.sin(tau*x) + .6*np.cos(tau*y/2) +
         .4*np.sin(tau*(x+2*y)) + rng.normal(0, .86, len(x)))[:, None]
    length = rng.uniform(.012, .035, (len(x), 1))
    curl = t * length
    loft = rng.uniform(.013, .025, (len(x), 1)) * np.sin(np.pi*t) ** .8
    pts = np.stack((x[:, None]+curl*np.cos(a), y[:, None]+curl*np.sin(a), loft-.014), axis=-1)
    pts += rng.normal(0, .0016, pts.shape)
    tint = rng.random(len(x))
    for mat, mask in ((grass, tint < .42), (moss, (tint >= .42) & (tint < .82)), (shade, tint >= .82)):
        _fibres(col, mat.name + ".Loops", mat, pts[mask], rng.uniform(.002, .004, (mask.sum(), 1)))
    return col
