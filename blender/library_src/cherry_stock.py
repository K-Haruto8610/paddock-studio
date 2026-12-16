"""Hand-sewn felt trunk and padded root toes from the close-up cherry study."""
from math import tau

import numpy as np

from flora import _closed_shell
from wool import _felt, _fibres, _surface


def _pile(col, mat, mesh, rng):
    pts, normal = _surface(mesh, rng, 15700)
    t = np.linspace(-.14, 1., 4)[None, :, None]
    comb = normal * rng.uniform(.003, .009, (len(pts), 1)) + rng.normal(0., .008, pts.shape)
    comb[:, 2] += .006
    hair = pts[:, None] + t*comb[:, None] + rng.normal(0., .001, (len(pts), 4, 3))
    hair[:, :, 2] = np.maximum(hair[:, :, 2], .002)
    _fibres(col, mesh.name+".Felt", mat, hair, [.0013, .0012, .00095, .00038])


def _waist(z):
    return .284 + .242*np.exp(-z/.478) + .007*np.sin(3.13*z)


def lining(points):
    """Run the underside of each shoulder a little farther down its branch."""
    x, y, z = points.transpose(2, 0, 1)
    fit = np.exp(-((np.abs(x)-.727)**2 + y*y + (z-1.535)**2)/.055)
    return points - .117 * fit[..., None] * np.stack((np.sign(x), np.zeros_like(x),
                                                      np.ones_like(x)), -1)


def _root(col, name, angle, length, width, bend, mat, floss, rng):
    direction = np.array([np.cos(angle), np.sin(angle), 0.])
    sideways = np.array([-np.sin(angle), np.cos(angle), 0.])

    def cloth(t, a):
        # One broad haunch at the trunk and a much smaller rolled end.
        axial = .225 + (length - .225)*t
        r = width*(.99 - .57*t) * np.sqrt(np.maximum(0., 1.-np.maximum(0., (t-.824)/.176)**2))
        cross = r*np.cos(a)
        z = r*(.965+.965*np.sin(a))
        z += .003 + .035*np.exp(-t*8) + .071*np.maximum(0., (t-.824)/.176)**2
        return (axial[..., None]*direction
                + (cross+bend*t**2)[..., None]*sideways
                + z[..., None]*np.array([0., 0., 1.]))

    a = np.arange(80)[None, :]*tau/80
    t = np.linspace(0., 1., 91)[:, None]
    points = cloth(t, a)
    points[0, :, :] = .216*direction + [0., 0., .16]
    mesh = _closed_shell(col, name, points, mat)
    _pile(col, mat, mesh, rng)
    # Follow the actual fabric/trunk join, then blanket-stitch the outer edges.
    def join(a):
        lo, hi = np.zeros_like(a), .66
        for _ in range(16):
            t = (lo + hi)/2
            p = cloth(t, a)
            inside = np.linalg.norm(p[..., :2], axis=-1) < _waist(p[..., 2])
            lo, hi = np.where(inside, t, lo), np.where(inside, hi, t)
        return t

    edge = np.linspace(-.72, np.pi+.72, 85)
    _fibres(col, name+".Join", floss, cloth(join(edge), edge)[None], .0075)
    u = np.linspace(0., 1., 9)[None, :]
    lift = np.sin(u*np.pi)
    paths = []
    a = np.linspace(-.6, np.pi+.6, 15)[:, None] + .05*u
    paths.append(cloth(join(a)+.104*(u-.28), a) + ((.024*lift-.016)[..., None] * direction))
    for sign in (-1., 1.):
        t = np.linspace(.36, .968, 10)[:, None] + .017*u
        a = (1.-sign)*np.pi/2 + sign*(.56-.51*u)
        paths.append(cloth(t, a) + sign*(.021*lift-.010)[..., None]*sideways)
    _fibres(col, name+".Stitch", floss, np.vstack(paths), .007)


def _limb(col, sign, mat, floss, rng):
    name = col.name + ".Limb." + ("Right" if sign > 0 else "Left")
    # A diagonal tube tailored to the trunk. Its lower ring is hidden in the felt.
    def shell(t, a):
        x = .256 + .616*t
        r = .138 - .028*t
        z = 1.067 + .612*t + r*1.41*np.sin(a)*sign
        return np.stack(np.broadcast_arrays(sign*x, r*np.cos(a), z), -1)

    a = np.arange(80)[None, :]*tau/80
    t = np.linspace(0., 1., 69)[:, None]
    xyz = shell(t, a)
    xyz[0, :] = [.25*sign, 0., 1.061]
    xyz[-1, :] = [.88*sign, 0., 1.687]
    mesh = _closed_shell(col, name, xyz, mat)
    _pile(col, mat, mesh, rng)
    # A thread traces the contact ellipse, even where the trunk tapers.
    a = np.linspace(0., tau, 120)
    lo, hi = 0., .3
    for _ in range(16):
        t = (lo+hi)/2
        p = shell(t, a)
        inside = np.linalg.norm(p[..., :2], axis=-1) < _waist(p[..., 2])
        lo, hi = np.where(inside, t, lo), np.where(inside, hi, t)
    _fibres(col, name+".Seam", floss, p[None], .008)


def stock(col):
    rng = np.random.default_rng(6071)
    mat = _felt(col.name + ".Chestnut", (.205, .092, .046))
    floss = _felt(col.name + ".Umber", (.076, .026, .012))
    a = np.arange(100)[None, :]*tau/100
    z = np.r_[0., 0., .005, .017, np.linspace(.031, 2.36, 141), 2.38][:, None]
    r = _waist(z)
    r[:4, 0] = [0., .434, .475, .502]
    r[-1] = 0.
    xyz = np.stack(np.broadcast_arrays(r*np.cos(a), r*np.sin(a), z), -1)
    mesh = _closed_shell(col, col.name + ".Stem", xyz, mat)
    _pile(col, mat, mesh, rng)
    for i, spec in enumerate(((-1.485, .956, .258, .086), (-.19, .864, .200, .084),
                              (-2.79, .903, .198, .009), (1.69, .793, .207, -.042))):
        _root(col, col.name + ".Root" + str(i+1), *spec, mat, floss, rng)
    for sign in (-1, 1):
        _limb(col, sign, mat, floss, rng)
    return mat
