"""Short, flared felt trunks for the two handmade trees in the December reference."""
from math import tau

import numpy as np

from flora import _closed_shell
from wool import _felt, _fibres, _surface


def _pile(col, mat, shell, rng):
    roots, normals = _surface(shell, rng, 11000)
    outside = (roots[:, 2] > .005) & (roots[:, 2] < 1.84)
    roots, normals = roots[outside], normals[outside]
    t = np.array([-.11, .35, .76, 1.])[None, :, None]
    length = rng.uniform(.005, .019, (len(roots), 1))
    direction = normals * length + rng.normal(0., .007, roots.shape)
    direction[:, 2] += .007
    paths = roots[:, None] + direction[:, None]*t
    paths[:, 1:] += rng.normal(0., .0018, paths[:, 1:].shape)
    paths[:, :, 2] = np.maximum(paths[:, :, 2], .003)
    _fibres(col, shell.name + ".Velvet", mat, paths, [.0018, .0018, .00125, .00045])


def stock(col, *, left_z=1.16, right_z=1.16):
    """The shoulder pieces enter both the trunk and the wool behind the canopy."""
    rng = np.random.default_rng(9146)
    dye = _felt(col.name + ".Cocoa", (.147, .056, .027))
    a = np.arange(96)[None, :] * tau / 96
    z = np.r_[0., 0., .006, .015, .025, np.linspace(.035, 2.39, 167), 2.40][:, None]
    # A rolled lower edge widens into the foot. The seam runs up the back.
    r = .305 + .40 * np.exp(-z/.184) + .010*np.sin(4.8*z)
    r[:4, 0] = [0., .600, .636, .656]
    r[-1] = 0.
    r = r * (1 + .016*np.sin(5*a+.5*z) + .007*np.cos(3*a) - .026*np.exp(-52*(1-np.sin(a))))
    xyz = np.stack(np.broadcast_arrays(r*np.cos(a), r*np.sin(a), z), -1)
    shell = _closed_shell(col, col.name + ".Stem", xyz, dye)
    _pile(col, dye, shell, rng)
    for sign, label, z0 in ((-1, "Left", left_z), (1, "Right", right_z)):
        t = np.r_[0., np.linspace(.006, .98, 60), .995, 1.][:, None]
        base = np.array((.25*sign, 0., z0))
        span = (.92*sign, -.036, 2.02) - base
        axis = span / np.linalg.norm(span)
        u = np.cross(axis, [0., 1., 0.])
        u /= np.linalg.norm(u)
        v = np.cross(axis, u)
        centre = base + t[..., None] * span
        ring = np.cos(a)[..., None] * u + np.sin(a)[..., None] * v
        # A sleeve cut flush against the vertical trunk. A perpendicular
        # cut here would leave a flat end sticking out below the fork.
        ring -= ring[..., :1] * (axis / axis[0])
        radius = .153 - .041*t
        radius[[0, -1]] = 0.
        xyz = centre + radius[..., None] * ring
        shell = _closed_shell(col, col.name + ".Limb." + label, xyz, dye)
        _pile(col, dye, shell, rng)
    return dye
