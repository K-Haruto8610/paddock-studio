"""Light chestnut felt, combed nap and hand-stitched roots for the cherry."""
from math import tau

import numpy as np

from cherry_stock import _waist
from flora import _closed_shell
from wool import _felt, _fibres, _surface


def _pile(col, mat, mesh, rng):
    # Long fibres lie across one another close to the cloth. A few lifted
    # tips break the outline, without turning the stem into another boa.
    pts, normal = _surface(mesh, rng, 12800)
    comb = rng.normal(0., 1., pts.shape)
    comb[:, 2] += .51
    comb -= normal * (comb*normal).sum(axis=1, keepdims=True)
    comb /= np.linalg.norm(comb, axis=1, keepdims=True)
    length = rng.uniform(.011, .036, (len(pts), 1))
    curl = np.cross(normal, comb)*rng.normal(0., .0036, length.shape)
    t = np.linspace(0., 1., 5)[None, :, None]
    arch = np.sin(t*np.pi)
    lift = rng.uniform(.003, .011, length.shape)[:, None]
    hair = pts[:, None] + t*(comb*length)[:, None] + arch*curl[:, None]
    hair += normal[:, None]*(lift*(.68*arch+.77*t)-.0025)
    hair += arch*rng.normal(0., .0014, hair.shape)
    hair[:, :, 2] = np.maximum(hair[:, :, 2], .002)
    _fibres(col, mesh.name+".Felt", mat, hair, [.0012, .0013, .00112, .00086, .00034])


def _spacing(rng, low, high, count):
    """Distribute needle holes with a small variation in each stitch length."""
    step = np.cumsum(np.r_[0., rng.uniform(.72, 1.24, count-1)])
    return (low + (high-low)*step/step[-1])[:, None]


def _root(col, name, angle, length, width, bend, mat, floss, rng):
    direction = np.array([np.cos(angle), np.sin(angle), 0.])
    sideways = np.array([-np.sin(angle), np.cos(angle), 0.])

    def cloth(t, a):
        # Keep the sole in contact with the ground up to the rounded toe.
        axial = .225 + (length - .225)*t
        r = width*(.965 - .48*t + .032*np.sin(np.pi*t))
        cap = r*np.sqrt(np.maximum(0., 1.-np.maximum(0., (t-.812)/.188)**2))
        cross = cap*np.cos(a)
        z = .895*(r + cap*np.sin(a)) + .003 + .035*np.exp(-t*8)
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
    a = _spacing(rng, -.6, np.pi+.6, 13)
    a = a + rng.uniform(-.06, .13, a.shape)*u
    radial = np.cos(a)[..., None]*sideways + np.sin(a)[..., None]*[0., 0., 1.]
    paths.append(cloth(join(a)+.091*(u-.25), a) + (.029*lift-.012)[..., None]*radial)
    for sign in (-1., 1.):
        t = _spacing(rng, .39, .962, 8)
        t = t + rng.uniform(-.014, .026, t.shape)*u
        start = rng.uniform(.07, .24, (len(t), 1))
        end = rng.uniform(-.46, -.31, (len(t), 1))
        a = (1.-sign)*np.pi/2 + sign*(start*(1.-u) + end*u)
        paths.append(cloth(t, a) + sign*(.031*lift-.014)[..., None]*sideways)
    _fibres(col, name+".Stitch", floss, np.vstack(paths), .0084)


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
    u = np.linspace(0., 1., 9)[None, :]
    holes = _spacing(rng, .07, tau-.16, 18)
    angle = holes + rng.uniform(-.08, .17, holes.shape)*u
    start = np.interp(holes, a, t)
    travel = rng.uniform(.061, .092, holes.shape)*(u-.32)
    normal = np.stack((-np.sin(angle), np.cos(angle), sign*np.sin(angle)), -1)
    paths = shell(start+travel, angle) + (.025*np.sin(np.pi*u)-.012)[..., None]*normal
    _fibres(col, name+".Stitch", floss, paths, .008)


def stock(col):
    rng = np.random.default_rng(6071)
    mat = _felt(col.name + ".Chestnut", (.251, .122, .071))
    # Mix pale and dark filaments independently of the larger mottled dye.
    nodes, link = mat.node_tree.nodes, mat.node_tree.links.new
    shader = nodes["Principled BSDF"]
    shader.inputs["Sheen Weight"].default_value = .18
    strand = nodes.new("ShaderNodeHairInfo")
    strand.location = (-1020, 680)
    tint = nodes.new("ShaderNodeValToRGB")
    tint.location = (-760, 680)
    for stop, level in zip(tint.color_ramp.elements, (.52, 1.50)):
        stop.color = (level, level, level, 1.)
    mix = nodes.new("ShaderNodeMixRGB")
    mix.blend_type = 'MULTIPLY'
    mix.location = (-220, 460)
    link(strand.outputs["Random"], tint.inputs[0])
    link(strand.outputs["Is Strand"], mix.inputs[0])
    link(shader.inputs["Base Color"].links[0].from_socket, mix.inputs[1])
    link(tint.outputs["Color"], mix.inputs[2])
    link(mix.outputs[0], shader.inputs["Base Color"])
    floss = _felt(col.name + ".Umber", (.101, .048, .027))
    a = np.arange(100)[None, :]*tau/100
    z = np.r_[0., 0., .005, .017, np.linspace(.031, 2.36, 141), 2.38][:, None]
    r = _waist(z)
    r[:4, 0] = [0., .434, .475, .502]
    r[-1] = 0.
    xyz = np.stack(np.broadcast_arrays(r*np.cos(a), r*np.sin(a), z), -1)
    mesh = _closed_shell(col, col.name + ".Stem", xyz, mat)
    _pile(col, mat, mesh, rng)
    for i, spec in enumerate(((-1.485, 1.048, .261, .099), (-.19, .864, .200, .084),
                              (-2.79, .903, .198, .009), (1.69, .793, .207, -.042))):
        _root(col, col.name + ".Root" + str(i+1), *spec, mat, floss, rng)
    for sign in (-1, 1):
        _limb(col, sign, mat, floss, rng)
    return mat
