"""Three hand-shaped yellow ginkgo crowns. Front is -Y, foot at (0,0,0)."""
from math import tau

import numpy as np

from flora import _closed_shell, _locks, _trunk, _wrapped_stem
from wool import _collection, _felt, _fibres


# Loft one continuous fabric shell over broad pads. Each pad specifies centre,
# half widths, and the offset in X for a metre of rise. The individual skews
# pull the outlines away from spherical clusters on both sides of the tree.
_PADS = {
    "A": (
        ((-.26, .10, 2.68), (.48, .61, .98), -.14),
        ((-.10, .04, 2.29), (.72, .79, .72), -.05),
        ((-.53, .12, 1.91), (.44, .65, .50), .03),
        (( .66, -.16, 1.80), (.63, .82, .72), -.22),
    ),
    "B": (
        (( .12, .13, 2.74), (.53, .68, .87), .17),
        ((-.12, .03, 2.38), (.70, .83, .80), .07),
        ((-.59, -.18, 1.83), (.57, .75, .69), .22),
        (( .60, .05, 1.91), (.46, .68, .48), -.13),
    ),
    "C": (
        ((-.20, -.15, 2.91), (.60, .64, .76), .04),
        (( .19, .02, 2.18), (.65, .94, .72), -.20),
        ((-.42, -.18, 1.93), (.50, .76, .61), .30),
        (( .56, .22, 1.66), (.79, .75, .69), -.04),
    ),
}


def _shell(pads):
    # The smooth exterior is the unit isosurface of the sum of inverse
    # powers of the ellipsoidal radii. Project a sphere from inside the join.
    a = np.arange(144)[None, :] * tau / 144
    b = np.linspace(-tau / 4, tau / 4, 97)[:, None]
    directions = np.stack(np.broadcast_arrays(
        np.cos(b)*np.cos(a), np.cos(b)*np.sin(a), np.sin(b)), -1)
    pivot = np.array([0., 0., 2.11])
    low, high = np.zeros_like(directions[..., :1]), np.full_like(directions[..., :1], 2.3)
    for _ in range(23):
        d = (low + high) / 2
        p = pivot + d * directions
        field = np.zeros_like(d)
        for centre, radii, lean in pads:
            delta = p - centre
            delta[..., 0] -= lean * delta[..., 2]
            r2 = np.sum((delta / radii)**2, axis=-1, keepdims=True)
            field += r2**-4
        inside = field > 1
        low, high = np.where(inside, d, low), np.where(inside, high, d)
    # Low, irregular ripples from tension across the cloth, below the loops.
    drape = (.012 * np.cos(6*a - b) + .008 * np.sin(9*a + 5*b)) * np.cos(b)**2
    return pivot + directions * (d + drape[..., None])


def _purl(col, mesh, mat, rng):
    """Lay a tuft in each direction, with parallel curls and softer stray fibres."""
    pitch = .129
    root, normal = _locks(mesh, rng, pitch)
    tangent = np.cross(normal, rng.standard_normal(normal.shape))
    tangent /= np.linalg.norm(tangent, axis=1, keepdims=True)
    basis = np.stack((tangent, np.cross(normal, tangent), normal), axis=1)
    loft = pitch * rng.uniform(.78, 1.12, (len(root), 1, 1, 1))
    for label, count, steps, radius, fuzz in (
        ("Curl", 14, 11, .110, .022),
        ("Fringe", 25, 9, .018, .080),
    ):
        # Each curl rises from the backing in a narrow tuft, sweeps over
        # in an arch then returns with a half-twist. Round off the shoulders.
        t = np.linspace(0, 1, steps)[None, :]
        h = np.sin(np.pi * t)**.72
        n = len(root) * count
        spread = rng.uniform(-.47, .47, (n, 1))
        twist = rng.uniform(.10, .25, (n, 1))
        x = (.11 - .35 * np.cos(np.pi * t)) * (.22 + .78*h)
        x = x + rng.uniform(-.18, .18, (n, 1)) * h
        y = spread * (.23 + .77*h) - twist * np.sin(tau*t)
        z = h * (.99 - 1.45 * spread**2 + rng.uniform(-.06, .05, (n, 1))) - .10
        delta = np.stack((x, y, z), axis=-1)
        delta += rng.normal(0, fuzz, delta.shape) * h[..., None]
        points = root[:, None, None] + loft * (delta.reshape(-1, count, steps, 3) @ basis[:, None])
        _fibres(col, mesh.name + "." + label, mat, points.reshape(n, steps, 3),
                pitch * radius * rng.uniform(.72, 1.23, (n, 1)))


def _build(variant, seed, fork):
    col = _collection("Ginkgo." + variant)
    col["pad_centres"] = [list(centre) for centre, _, _ in _PADS[variant]]
    rng = np.random.default_rng(seed)
    bark = _trunk(col, rng, .27, .12, 3.02, 1.78)
    joint = (np.sign(fork[0]) * .23, 0., 1.27)
    _wrapped_stem(col, bark, rng, col.name + ".Branch", joint, fork,
                  .108, .078, 1.62)
    # raceSeason.ts ginkgo at the end of the colour turn, main and patch.
    dyes = np.array([[220, 180, 58], [232, 205, 92]]) / 255
    # A longer path through the dyed yarn deepens the colour at the roots.
    main, patch = (((dyes + .055) / 1.055)**2.4)**1.6
    felt = _felt(col.name + ".Gold", main)
    ramp = next(n for n in felt.node_tree.nodes if n.type == 'VALTORGB').color_ramp
    ramp.elements[0].color = (*(.65 * main), 1)
    ramp.elements[1].color = (*(1.02 * patch), 1)
    mesh = _closed_shell(col, col.name + ".Crown", _shell(_PADS[variant]), felt)
    _purl(col, mesh, felt, rng)
    return col


def build_ginkgo():
    """A. Narrow tip to the left, lower right pad weighted downwards."""
    return _build("A", 1811, (-.70, .09, 1.80))


def build_ginkgo_b():
    """B. Rounded high shoulder on the right and a long, hanging left hem."""
    return _build("B", 1812, (.78, .04, 1.78))


def build_ginkgo_c():
    """C. Cinched left shoulder opening into a wide low skirt to the right."""
    return _build("C", 1813, (-.61, -.12, 1.73))
