"""Low-profile cherry appliqués nestled in the soft boa, with a stitched centre.

Coordinates in metres, Z up. The backing is measured on the actual panels in
the workshop. No render-time projection, camera, texture or script is needed.
"""
from math import tau

import numpy as np
from mathutils.bvhtree import BVHTree

from flora import _closed_shell
from wool import _felt, _fibres, _surface


def _outline():
    # Rounded, almost heart-shaped tips, with an inset V and a pinched root.
    controls = np.array([
        (0., .834), (-.054, .882), (-.130, 1.009), (-.171, 1.),
        (-.276, .977), (-.382, .819), (-.365, .613),
        (-.350, .376), (-.136, .124), (0., -.021),
    ])
    t = np.linspace(0., 1., 14, endpoint=False)[:, None]
    basis = np.hstack(((1-t)**3, 3*t*(1-t)**2, 3*t*t*(1-t), t**3))
    half = np.vstack([*(basis @ controls[j:j+4] for j in (0, 3, 6)), controls[-1]])
    return np.vstack((half[:-1], half[:0:-1]*[-1, 1]))


class _Backing:
    """Bridge the gathers between panels while keeping the embroidery seated."""

    def __init__(self, col, panels):
        self.shells = [(BVHTree.FromPolygons([v.co for v in m.vertices],
                                             [p.vertices[:] for p in m.polygons]),
                        col.objects[m.name]['crown_group']) for m in panels]
        # A softened depth field keeps the fabric supple across adjoining tufts.
        grid = np.array([[self.front(x, z)[0] for x in np.linspace(-1.35, 1.35, 91)]
                         for z in np.linspace(1.95, 4.14, 74)])
        # Stiff appliqué bridges the seam valleys. Limit the rate at which
        # the tips can roll down the back of the crown.
        blur = grid.copy()
        for _ in range(24):
            for axis in (0, 1):
                a = np.take(blur, range(-1, blur.shape[axis]-1), axis=axis, mode='clip')
                b = np.take(blur, range(1, blur.shape[axis]+1), axis=axis, mode='clip')
                blur = np.minimum(blur, np.minimum(a, b)+.013)
        for _ in range(15):
            for axis in (0, 1):
                near = np.take(blur, np.arange(-1, blur.shape[axis]+1), axis=axis, mode='clip')
                blur = .5*blur + .25*(np.take(near, range(blur.shape[axis]), axis=axis)
                                     + np.take(near, range(2, blur.shape[axis]+2), axis=axis))
        self.depth = blur

    def front(self, x, z):
        hits = [(shell.ray_cast((x, -4., z), (0., 1., 0.))[0], group)
                for shell, group in self.shells]
        return min(((hit.y, group) for hit, group in hits if hit is not None), default=(0., None))

    def __call__(self, x, z):
        u = np.clip((x+1.35)/.03, 0., self.depth.shape[1]-1.001)
        v = np.clip((z-1.95)/.03, 0., self.depth.shape[0]-1.001)
        i, j = u.astype(int), v.astype(int)
        a, b = u-i, v-j
        g = self.depth
        return ((1.-b)*((1.-a)*g[j, i] + a*g[j, i+1]) +
                b*((1.-a)*g[j+1, i] + a*g[j+1, i+1]))


class _Petal:
    def __init__(self, backing, foot, angle, length, spread, roll):
        self.backing = backing
        self.foot = foot
        self.side = np.array([np.cos(angle), -np.sin(angle)])
        self.up = np.array([np.sin(angle), np.cos(angle)])
        self.length = length
        self.spread = spread
        self.roll = roll

    def depth(self, x, y, base):
        # Seat the foot below the pile and gently turn up the thinner sides.
        fold = .245*x*x + .026*y*y + .46*self.roll*x*y
        return base - .118 - self.length*fold

    def point(self, x, y, h):
        x, y, h = np.broadcast_arrays(x, y, h)
        uv = self.foot + self.length*(self.side*x[..., None]*self.spread + self.up*y[..., None])
        d = self.depth(x, y, self.backing(uv[..., 0], uv[..., 1])) - self.length*h
        return np.stack((uv[..., 0], d, uv[..., 1]), axis=-1)


def press(pts, pieces):
    """Gently comb the boa down only where it meets the felt appliqués."""
    for p in pieces:
        centre = p.point(0., .5, 0.)
        near = np.sum((pts[:, 0, 0]-centre)**2, axis=1) < .84**2
        if not np.any(near):
            continue
        xyz = pts[near]
        delta = (xyz[..., [0, 2]]-p.foot) / p.length
        x, y = delta @ p.side / p.spread, delta @ p.up
        radius = (x/(.304+.108*np.clip(y, 0., 1.)))**2 + ((y-.52)/.562)**2
        # Keep the central stitches clear. Fade pressure across the rim so
        # a few loose ringlets touch the felt and soften its cut edge.
        blend = np.clip((1.23-radius)/.72, 0., 1.)
        target = p.depth(x, y, p.backing(xyz[..., 0], xyz[..., 2])) + p.length*.029
        xyz[..., 1] += np.maximum(0., target-xyz[..., 1]) * blend*blend*(3.-2.*blend)
        pts[near] = xyz


def _nap(col, mesh, dye, rng):
    root, normal = _surface(mesh, rng, 21000)
    t = np.linspace(-.09, 1., 3)[None, :, None]
    strand = rng.normal(0., .0046, root.shape) + normal*rng.uniform(.002, .0078, (len(root), 1))
    hair = root[:, None] + strand[:, None]*t + rng.normal(0., .0011, (len(root), 3, 3))
    _fibres(col, mesh.name + '.Fuzz', dye, hair, [.00114, .00087, .00024])


def _thread(col, name, p, cloth, silk, rng, single):
    # Three twisted strands radiate from every foot. Their ends dip below
    # the face and return through the felt in a tiny French knot.
    stems, heads = [], []
    for sign in (-1., 0., 1.):
        t = np.linspace(0., 1., 36)
        side = sign * (.078 if single else .131)
        reach = (.325 if single else .445) * (1.-.21*abs(sign)) * rng.uniform(.90, 1.04)
        x = side*t**1.27
        y = .091 + (reach-.091)*t
        angle = t*tau*4
        h = .030 + .021*np.sin(np.pi*t)**.36
        for twist in (-1., 1.):
            stems.append(p.point(x + twist*.0045*np.cos(angle), y, h+twist*.0045*np.sin(angle)))
        if sign == 0.:
            holes = stems[-1][[0, -1]]
        u = np.linspace(0., 1., 45)
        radius = (.014 if single else .021) * np.sin(u*np.pi)**.72
        coil = 4.53*tau*u
        heads.append(p.point(side+radius*np.cos(coil), reach+radius*np.sin(coil),
                             .030 + .049*u))
    _fibres(col, name + '.Stamens', silk, np.array(stems), .0035)
    _fibres(col, name + '.Knots', cloth, np.array(heads), .0058)
    # Tie into the panel at the actual stitch location, including on a seam.
    anchor = p.point(0., .185, 0.)
    depth, group = p.backing.front(anchor[0], anchor[2])
    if group is None:
        raise ValueError(f'{name} has no backing')
    anchor[1] = depth + .046
    tie = np.array([holes[0], holes[0]+[0., .05, 0.], anchor-[.012, 0., 0.],
                    anchor, anchor+[.012, 0., 0.], holes[1]+[0., .05, 0.], holes[1]])
    _fibres(col, name + '.Tie', silk, tie[None], .004)
    return group


def _sew(col, name, piece, materials, rng, single):
    dye, thread, silk = materials
    outline = _outline()
    radius = np.array([0., .38, .72, .945, .992, 1., .986, .945, .83, .66, .49, .33, .17, 0.])[:, None]
    height = np.array([-.036, -.036, -.036, -.035, -.024, 0., .026, .035,
                       .039, .040, .040, .039, .039, .039])[:, None]
    body = piece.point(outline[:, 0]*radius, .47+(outline[:, 1]-.47)*radius, height)
    mesh = _closed_shell(col, name, body, dye)
    obj = col.objects[mesh.name]
    obj['petal' if single else 'blossom_petal'] = True
    obj['crown_group'] = _thread(col, name, piece, thread, silk, rng, single)
    _nap(col, mesh, dye, rng)


def _centre(col, piece, thread, silk):
    # A raised padded centre with a scalloped border of wrapped buttonhole stitch.
    root = piece.point(0., 0., 0.)
    t = np.linspace(0., tau, 173)
    radius = .035 + .010*np.cos(10*t)
    seam = np.stack((radius*np.cos(t), -.028+.013*np.sin(10*t), radius*np.sin(t)), axis=1)
    _fibres(col, 'Cherry.Heart.Rim', thread, (root+seam)[None], .008)
    t = np.linspace(0., 1., 149)
    width = .029*(1.-t)
    spiral = np.stack((width*np.cos(tau*3*t), -.034-.012*np.sin(t*np.pi/2), width*np.sin(tau*3*t)), axis=1)
    _fibres(col, 'Cherry.Heart.Silk', silk, (root+spiral)[None], .0056)
    anchor = root.copy()
    anchor[1] = piece.backing.front(root[0], root[2])[0] + .044
    tie = np.array([root+spiral[0], root+[.018, -.014, 0.], anchor-[.012, 0., 0.],
                    anchor, anchor+[.012, 0., 0.], root, root+spiral[-1]])
    _fibres(col, 'Cherry.Heart.Tie', silk, tie[None], .005)


def scatter(col, panels, seed):
    """Install the appliqués before spinning the ringlets. Leave the boa's RNG untouched."""
    rng = np.random.default_rng(seed)
    backing = _Backing(col, panels)
    felt = _felt('Cherry.PetalPink', (.814, .344, .393))
    thread = _felt('Cherry.RoseSilk', (.54, .185, .237))
    silk = _felt('Cherry.BlushSilk', (.92, .476, .478))
    for mat in (thread, silk):
        shader = mat.node_tree.nodes['Principled BSDF']
        shader.inputs['Roughness'].default_value = .35
        shader.inputs['Specular IOR Level'].default_value = .48
    materials = felt, thread, silk

    # The first profile follows the reference photograph at 224 px per metre.
    amplitude = {1901: .012, 1902: .060, 1903: .070}[seed]
    heart = np.array([.30, 3.19]) + rng.uniform(-amplitude, amplitude, 2)
    turn = rng.uniform(-2., 2.) * amplitude
    petals = []
    for i in range(5):
        angle = .253 + i*tau/5 + turn + rng.uniform(-.031, .031)
        piece = _Petal(backing, heart, angle, rng.uniform(.498, .543), 1., rng.uniform(-.21, .21))
        petals.append(piece)
    for centre, angle, length, width in [
        ((-.55, 3.21), -.992, .607, .84),
        ((-.395, 2.65), -2.322, .612, .68),
    ]:
        at = centre + rng.uniform(-amplitude, amplitude, 2)
        angle += rng.uniform(-amplitude, amplitude)*2.25
        foot = at - length*.5*np.array([np.sin(angle), np.cos(angle)])
        petals.append(_Petal(backing, foot, angle, length, width, rng.uniform(-.10, .10)))

    for i, p in enumerate(petals):
        name = f'Cherry.Blossom{i+1}' if i < 5 else f'Cherry.Petal{i-4}'
        _sew(col, name, p, materials, rng, i >= 5)
    _centre(col, petals[0], thread, silk)
    col['petals'] = 2
    col['blossoms'] = 1
    return petals
