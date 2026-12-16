"""Pink spring boa, with six overlapping fabric panels and loose wool ringlets."""
from math import tau

import numpy as np

from flora import _closed_shell, _locks
from wool import _collection, _felt, _fibres
from cherry_stock import lining, stock
from cherry_blossom import press, scatter


def _panel(col, mat, index, profile):
    group, centre, radii, tip, slope = profile
    a = np.arange(128)[None, :] * tau/128
    t = np.linspace(-tau/4, tau/4, 73)[:, None]
    z, r = np.sin(t), np.cos(t)
    fold = (.027*np.sin(5*a + 3*z + index) + .013*np.sin(8*a - 2*z)) * r**2
    x = r*np.cos(a)
    p = np.stack((x*(1+fold) + tip*z, r*np.sin(a)*(1+fold) + .047*z,
                  z + slope*x + fold), -1)
    p = lining(centre + p*radii)
    mesh = _closed_shell(col, f'Cherry.Panel{index}', p, mat)
    obj = col.objects[mesh.name]
    obj['crown_group'] = group
    obj['crown_core'] = True
    return mesh


def _ringlets(col, mesh, profiles, index, mat, rng, pieces):
    pitch = .166
    root, n = _locks(mesh, rng, pitch * 1.088)
    # Drop only tufts that stay buried under a neighbouring piece of cloth.
    keep = np.ones(len(root), dtype=bool)
    for j, (_, centre, radii, tip, slope) in enumerate(profiles):
        if j != index:
            keep &= np.linalg.norm((root-centre)/radii, axis=1) > .71
    root, n = root[keep], n[keep]
    across = np.cross(n, rng.normal(size=n.shape))
    across /= np.linalg.norm(across, axis=1, keepdims=True)
    frame = np.stack((across, np.cross(n, across), n), axis=1)
    locks = len(root)
    size = (locks, 1, 1)
    loft = rng.uniform(.71, 1.04, size)
    turn = rng.uniform(.75, 1.24, size) * rng.choice((-tau, tau), size)
    radius = rng.uniform(.213, .327, size)
    lean = rng.uniform(-.25, .25, size)
    # Spin a loose bundle around a narrow opening. Each return runs back
    # into the cloth under the taller curls, with a drift along the surface.
    for label, fibres, steps, width, fuzz in (
        ('Yarn', 6, 15, .087, .015),
        ('Halo', 16, 11, .012, .060),
        ('Wisps', 3, 9, .007, .082),
        ('Fleece', 5, 7, .085, .062),
    ):
        shape = (locks, fibres, 1)
        t = np.linspace(0, 1, steps)[None, None, :]
        h = np.sin(np.pi*t)**.46
        twist = rng.uniform(0, tau, shape) + 2.47*t
        spread = rng.uniform(.075, .222 if label == 'Yarn' else .301, shape)
        theta = turn * (t-.49) + rng.uniform(-.21, .21, shape)
        r = radius*(.38+.62*h) + spread*np.cos(twist)*h
        x = r*np.cos(theta) + h*lean
        y = r*np.sin(theta) + .08*np.sin(tau*t)
        z = h*(loft + .71*spread*np.sin(twist)) - .10
        if label == 'Wisps':
            # Loose flyaways curl just beyond the ends of the bundled wool.
            x += h * rng.uniform(-.14, .14, shape)
            y += h * rng.uniform(-.14, .14, shape)
            z += h * rng.uniform(.04, .14, shape)
        if label == 'Fleece':
            # A shallower nap spans the valleys between the visible ringlets.
            u = rng.uniform(0, tau, shape)
            x = .505*h*np.cos(u + 2.4*t)
            y = .505*h*np.sin(u + 2.4*t)
            z = h*rng.uniform(.24, .44, shape) - .065
        local = np.stack((x, y, z), axis=-1)
        local += h[..., None] * rng.normal(0, fuzz, local.shape)
        pts = root[:, None, None] + pitch * (local @ frame[:, None])
        press(pts, pieces)
        _fibres(col, mesh.name + '.' + label, mat, pts.reshape(-1, steps, 3),
                pitch*width*rng.uniform(.72, 1.17, (locks*fibres, 1)))


def _tree(seed, profiles):
    col = _collection('Cherry')
    col['seed'] = seed
    stock(col)
    mat = _felt('Cherry.Boa', (.823, .416, .448))
    # The lighter, open curls transmit some of the window light.
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    shader = nodes["Principled BSDF"]
    shader.inputs["Sheen Weight"].default_value = .47
    shader.inputs["Sheen Tint"].default_value = (.99, .825, .84, 1.)
    translucent = nodes.new("ShaderNodeBsdfTranslucent")
    translucent.inputs["Color"].default_value = (.95, .71, .74, 1.)
    soft = nodes.new("ShaderNodeMixShader")
    soft.inputs[0].default_value = .31
    links.new(shader.outputs[0], soft.inputs[1])
    links.new(translucent.outputs[0], soft.inputs[2])
    links.new(soft.outputs[0], nodes["Material Output"].inputs[0])
    panels = [_panel(col, mat, i, p) for i, p in enumerate(profiles)]
    pieces = scatter(col, panels, seed)
    rng = np.random.default_rng(seed)
    for i, mesh in enumerate(panels):
        _ringlets(col, mesh, profiles, i, mat, rng, pieces)
    return col


def profile_a():
    """A. A shallow dome above two shoulders and three lower puffs."""
    return (1901, (
        (1, (-.053, -.035, 3.206), (.799, 1.028, .710), -.069, -.02),
        (1, (-.074, -.135, 2.270), (.829, 1.082, .610), .06, .035),
        (2, (-.872, .031, 2.914), (.577, .898, .544), .031, .06),
        (2, (-1.026, .009, 2.024), (.665, .965, .614), .054, .075),
        (3, (.941, -.02, 2.872), (.584, .911, .566), -.043, -.16),
        (3, (1.079, .034, 1.996), (.718, .951, .652), -.141, -.077),
    ))


def profile_b():
    """B. A high right shoulder over a lower, wide, level left hem."""
    return (1902, (
        (1, (.188, -.038, 3.215), (.821, 1.091, .689), .148, .073),
        (1, (.010, -.121, 2.269), (.887, 1.063, .642), .12, -.025),
        (2, (-.767, .025, 2.740), (.653, .926, .509), .137, .125),
        (2, (-1.119, .063, 2.016), (.713, .976, .610), .135, -.034),
        (3, (.843, -.04, 3.038), (.671, .921, .635), -.129, .13),
        (3, (.920, .047, 2.086), (.754, .948, .736), -.166, .158),
    ))


def profile_c():
    """C. A wide left arch and a stepped right edge."""
    return (1903, (
        (1, (-.307, .060, 3.182), (.928, 1.049, .734), .091, -.121),
        (1, (-.058, -.155, 2.277), (.909, 1.086, .625), -.08, .04),
        (2, (-1.028, -.015, 2.947), (.583, .913, .613), .254, .27),
        (2, (-1.047, .051, 2.097), (.723, .964, .655), -.026, .12),
        (3, (.694, -.082, 2.941), (.613, .977, .558), -.121, -.026),
        (3, (.948, .088, 2.013), (.713, .925, .67), -.085, -.12),
    ))


def build_cherry():
    return _tree(*profile_a())


def build_cherry_b():
    return _tree(*profile_b())


def build_cherry_c():
    return _tree(*profile_c())
