"""Gold felt fans sewn on a padded crown. Front is -Y and the ground is Z=0."""
from math import tau

import bpy
import numpy as np

from flora import _closed_shell
from tree_stock import stock
from wool import _collection, _felt, _fibres, _link, _surface


# Local position of the base of the blade, clockwise opening direction in
# degrees, cut size and sewing layer. Arrange the two faces independently.
_FRONT = (
    (-1.42, 2.13, -93, .98, 0), (1.44, 2.16, 88, .98, 0),
    (-.94, 1.80, -141, .92, 0), (.91, 1.78, 148, .94, 0),
    (-.97, 2.93, -41, .97, 0), (.98, 2.88, 49, .98, 0),
    (.09, 3.36, 9, 1.04, 1), (-1.09, 2.19, -75, 1.02, 1),
    (.82, 2.18, 81, 1.03, 1), (-.38, 2.52, -26, 1.06, 1),
    (.45, 2.76, 28, 1.06, 2), (-.39, 1.77, -39, 1.05, 2),
    (.19, 1.97, 31, 1.08, 3),
    (-.48, 3.06, -18, .77, -.18), (.025, 2.31, -15, .78, -.18),
)
_BACK = (
    (-1.38, 2.20, -77, 1., 0), (1.40, 2.21, 92, 1.04, 0),
    (-.98, 1.82, -145, .96, 0), (.83, 1.78, 152, .97, 0),
    (-.99, 2.91, -48, .94, 0), (1., 2.75, 56, 1., 0),
    (-.23, 3.24, -22, 1.11, 1), (.42, 3.16, 22, 1.08, 1),
    (-.94, 2.16, -106, .99, 1), (.93, 2.30, 77, 1.04, 1),
    (-.41, 2.48, -44, 1.10, 2), (.40, 2.36, 31, 1.06, 2),
    (.05, 1.98, 9, .95, 3), (.36, 1.84, 101, .90, 2),
)
_RIM = (
    (-.12, 2.24, -144, .88, 0), (.07, 2.15, 65, .90, 0),
    (.05, 2.74, -32, .95, 0), (-.05, 2.36, -30, .73, 1),
    (.02, 3.27, 7, 1.02, 0),
)
# The upper pillow and two lower shoulders are joined under a single cover.
_PADS = {
    "A": ((-.05, 2.73, .96, 1.16, .99), (-.87, 2.32, .81, .86, .91),
          (.84, 2.30, .87, .88, .92)),
    "B": ((.21, 2.72, .99, 1.17, .95), (-.90, 2.24, .86, .83, 1.),
          (.88, 2.36, .76, .88, .89)),
    "C": ((-.26, 2.72, .93, 1.17, .96), (-.87, 2.40, .74, .89, .90),
          (.77, 2.29, 1., .88, .96)),
}


def _height2(x, z, pads):
    """Squared distance to the cloth in the direction of either face."""
    fields = [(1 - ((x-cx)/w)**2 - ((z-cz)/h)**2) * depth**2
              for cx, cz, w, h, depth in pads]
    return np.logaddexp.reduce(6.*np.array(fields), axis=0) / 6.


def _pillow(col, pads, mat):
    a = np.arange(144)[None, :] * tau / 144
    b = np.linspace(-tau/4, tau/4, 89)[:, None]
    dx, dy, dz = np.cos(a)*np.cos(b), np.sin(a)*np.cos(b), np.sin(b)
    lo, hi = 0., 2.2
    for _ in range(23):
        r = .5*(lo+hi)
        inside = _height2(r*dx, 2.55 + r*dz, pads) > (r*dy)**2
        lo, hi = np.where(inside, r, lo), np.where(inside, hi, r)
    xyz = np.stack((r*dx, r*dy, 2.55+r*dz), axis=-1)
    return _closed_shell(col, col.name + ".Cushion", xyz, mat)


def _fans(pads, row, side, rng, on_rim):
    x, z, angle, scale, layer = row
    theta = np.radians(angle)
    wave = rng.uniform(-.055, .055)
    curl = rng.uniform(.035, .066)
    twist = rng.uniform(-.09, .09)

    def surface(u, v):
        # A heart-shaped notch between two round lobes, shallow scallops
        # and a narrow petiole cut from the same sheet as the fan.
        t = np.maximum(v, 0.)
        a = u * 1.31
        rim = (.606 - .137*np.exp(-(u/.093)**2)
               - .022*np.exp(-((np.abs(u)-.46)/.088)**2)
               - .049*u**18 + wave*u)
        s = .037*u*(1-t)**2 + rim*np.sin(a)*t**1.63
        h = rim*t*(np.cos(a) + .22*(1-t)*np.sin(a)**2) + .236*np.minimum(v, 0.)
        px = x + scale*(s*np.cos(theta) + h*np.sin(theta))
        pz = z + scale*(h*np.cos(theta) - s*np.sin(theta))
        # Follow the padded surface near the centre. The rim is free to
        # curl outwards where the pad falls away beneath an overhang.
        if on_rim and z > 3.:
            # Wrap the upper pair over the dome. A vertical tangent sheet
            # would leave a gap near the summit when seen in profile.
            cx, cz, w, height, _ = pads[0]
            phi = np.arcsin((z-cz)/height) + (pz-z)
            ux, uz = side*w*np.cos(phi), height*np.sin(phi)
            lo, hi = 0., 2.
            for _ in range(18):
                r = (lo + hi)*.5
                inside = _height2(cx+ux*r, cz+uz*r, pads) > px**2
                lo, hi = np.where(inside, r, lo), np.where(inside, hi, r)
            r += .062 + curl*t*t + twist*s + .115*np.minimum(v, 0.)**3
            return np.stack((cx+ux*r, -px, cz+uz*r), axis=-1)
        if on_rim:
            profiles = []
            for cx, cz, w, height, depth in pads:
                d = 1 - ((pz-cz)/height)**2 - (px/depth)**2
                length = np.where(d > .4, np.sqrt(np.maximum(d, 0.)), .63 + .78*(d-.40))
                profiles.append(side*cx + w*length)
            base = np.logaddexp.reduce(7.*np.array(profiles), axis=0) / 7.
        else:
            # Tuck the ends of the lower stalks back into the cushion.
            tuck = np.maximum(-v, 0.)**3
            pz = pz + np.maximum(1.71-pz, 0.)*tuck
            d = _height2(px, pz, pads)
            base = np.where(d > .42, np.sqrt(np.maximum(d, 0.)), .648 + .63*(d-.42))
            base = np.maximum(base, .06)
            base = base*(1-tuck) + tuck*np.sqrt(np.maximum(d, 0.))
        relief = (.041 + .063*layer + curl*t*t + twist*s
                  + .011*np.sin(8*a + .5)*t**1.4)
        depth = base + relief + (.09 + .063*layer)*np.minimum(v, 0.)**3
        if on_rim:
            return np.stack((side*depth, -px, pz), axis=-1)
        return np.stack((px, side*depth, pz), axis=-1)
    return surface


def _cut(surface, side, on_rim):
    """Close the cut edge with a rounded turn between the two faces."""
    u = np.linspace(-1, 1, 73)[None, :]
    v = np.r_[np.linspace(-1, 0, 6), np.linspace(.05, 1., 20)][:, None]
    p = surface(u, v)
    rows, cols, _ = p.shape
    grid = np.arange(rows*cols).reshape(rows, cols)
    boundary = np.r_[grid[0, :-1], grid[:-1, -1], grid[-1, :0:-1], grid[:0:-1, 0]]
    faces = np.stack((grid[:-1, :-1], grid[:-1, 1:], grid[1:, 1:], grid[1:, :-1]), -1).reshape(-1, 4)
    count = len(grid.ravel())
    verts = p.reshape(-1, 3)
    axis = np.array((side, 0., 0.) if on_rim else (0., side, 0.))
    rings = [verts + .026*axis, verts - .026*axis]
    panels = [faces, faces[:, ::-1] + count]
    rim = verts[boundary]
    diff = np.roll(rim, -1, 0) - np.roll(rim, 1, 0)
    outward = np.cross(diff, -axis*side)
    outward /= np.linalg.norm(outward, axis=1, keepdims=True)
    prev = boundary
    for k in range(3):
        if k == 2:
            ids = boundary + count
        else:
            ids = np.arange(len(rim)) + 2*count + k*len(rim)
            rings.append(rim + (.016 if k == 0 else -.016)*axis + .008*outward)
        panels.append(np.stack((np.roll(prev, -1), prev, ids, np.roll(ids, -1)), axis=-1))
        prev = ids
    quads = np.vstack(panels)
    return np.vstack(rings), quads if side < 0 else quads[:, ::-1]


def _veins(surface, side, on_rim):
    """Running stitches following the curve of the face, sunk at each end."""
    a = np.linspace(-.78, .78, 6)[:, None, None]
    t = np.linspace(0, 1, 7)[None, None, :]
    v = np.linspace(.235, .855, 7)[None, :, None] + .071*t
    paths = surface(a, v)
    paths[..., 0 if on_rim else 1] += side*(.017 + .017*np.sin(np.pi*t)**.7)
    return paths.reshape(-1, 7, 3)


def _flock(col, mesh, mat, rng):
    p, n = _surface(mesh, rng, 3900)
    strand = np.linspace(-.20, 1., 3)[None, :, None]
    tip = n * rng.uniform(.004, .013, (len(p), 1)) + rng.normal(0, .005, p.shape)
    hair = p[:, None] + strand*tip[:, None]
    hair[:, 1] += rng.normal(0, .001, p.shape)
    _fibres(col, mesh.name + ".Nap", mat, hair, [.0015, .0010, .00025])


def _build(variant, seed):
    col = _collection("Ginkgo.Felt." + variant)
    rng = np.random.default_rng(seed)
    stock(col, left_z=1.20, right_z=1.20)
    pads = _PADS[variant]
    col['pad_centres'] = [(x, 0., z) for x, z, *_ in pads]
    backing = _felt(col.name + ".Amber", (.489, .230, .015))
    shell = _pillow(col, pads, backing)
    col.objects[shell.name]["crown_core"] = True
    col.objects[shell.name]["crown_group"] = 1
    _flock(col, shell, backing, rng)
    thread = _felt(col.name + ".Silk", (.307, .112, .008))
    leaf = _felt(col.name + ".Marigold", (.555, .265, .008))
    vertices, faces, stitches = [], [], []
    count = 0
    for side, rows in ((-1, _FRONT), (1, _BACK), (-1, _RIM), (1, _RIM)):
        for row in rows:
            if variant != "A" and rows is not _RIM:
                x, z, angle, size, layer = row
                shift = .18 if variant == "B" else -.22
                row = (x + shift*np.clip(z-2.4, 0., 1.), z + .5*shift*x,
                       angle + rng.uniform(-14., 14.), size*rng.uniform(.91, 1.07), layer)
            surface = _fans(pads, row, side, rng, rows is _RIM)
            xyz, quads = _cut(surface, side, rows is _RIM)
            vertices.append(xyz)
            faces.append(quads + count)
            count += len(xyz)
            stitches.append(_veins(surface, side, rows is _RIM))
    mesh = bpy.data.meshes.new(col.name + ".Fans")
    mesh.from_pydata(np.vstack(vertices).tolist(), [], np.vstack(faces).tolist())
    mesh.update()
    mesh.polygons.foreach_set("use_smooth", np.ones(len(mesh.polygons), bool))
    obj = _link(col, mesh, leaf)
    obj["crown_group"] = 1
    _flock(col, mesh, leaf, rng)
    _fibres(col, col.name + ".Embroidery", thread, np.vstack(stitches),
            [.003, .005, .0065, .0065, .0065, .005, .003])
    return col


def build_ginkgo():
    return _build("A", 1911)


def build_ginkgo_b():
    return _build("B", 1912)


def build_ginkgo_c():
    return _build("C", 1913)
