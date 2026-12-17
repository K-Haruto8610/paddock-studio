"""Trackside textile planting. Each child can also be instanced on its own.

Dimensions are in metres. Local +Z is upright. All lint, pile, cut leaves and
embroidery are geometry, including the backs of the trees.
"""
from math import pi, tau

import bpy
import numpy as np
from mathutils import Vector

from flora import _closed_shell, _locks, _profile
from wool import _collection, _felt, _fibres, _surface


def _unit(v):
    return v / np.maximum(1.e-12, np.linalg.norm(v, axis=-1, keepdims=True))


def _display(root, name, offset):
    col = bpy.data.collections.new(name)
    root.children.link(col)
    col.instance_offset = offset
    return col


def _place(root):
    # Actual offsets only serve the catalogue shot. Blender subtracts the
    # instance offset when a single variety is placed in another scene.
    for col in root.children:
        for obj in col.objects:
            obj.location += Vector(col.instance_offset)
    return root


def _shelf(root, front, height):
    root["shelf_y"] = front
    root["shelf_z"] = height


def _lint(col, mesh, mat, rng, density, length):
    base, n = _surface(mesh, rng, density)
    if not len(base):
        return
    v = n * rng.uniform(.24, .81, (len(base), 1)) + rng.normal(0, .42, base.shape)
    path = (np.linspace(-.12, 1, 4)[None, :, None] * v[:, None]
            + rng.normal(0, .10, (len(base), 4, 3)))
    pts = base[:, None] + length * path
    pts[..., 2] = np.maximum(length * .105, pts[..., 2])
    _fibres(col, mesh.name + ".Fluff", mat, pts, length*np.array([.104, .094, .067, .017]))


def _pile(col, mesh, mat, rng, size, grade=1):
    """Short boucle in locks, from a curved fleece backing to loose wisps."""
    root, n = _locks(mesh, rng, size)
    tangent = _unit(np.cross(n, rng.normal(size=n.shape)))
    frame = np.stack((tangent, np.cross(n, tangent), n), axis=1)
    loft = rng.uniform(.70, 1.22, (len(root), 1, 1, 1)) * size
    for name, strands, steps, gauge, jitter in (
        ("Curls", 5 + grade, 7, .142, .038),
        ("Silk", 2 + 2*grade, 6, .025, .087),
    ):
        count = len(root)*strands
        s = (count, 1, 1)
        u = np.linspace(0, 1, steps)[None, :, None]
        hoop = np.sin(pi*u)
        theta = tau*u + rng.uniform(0, tau, s)
        spread = rng.uniform(-.48, .48, s)
        x = (u-.5)*rng.uniform(.58, 1.33, s) + rng.uniform(-.26, .26, s)
        y = spread + rng.uniform(.08, .24, s)*np.sin(theta)
        z = hoop * (1 - .78*spread**2 + rng.uniform(-.14, .12, s)) - .12
        neck = .27 + .73*np.sqrt(hoop)
        d = np.concatenate((neck*x, neck*y, z), axis=2)
        d += rng.normal(0, jitter, (count, steps, 3))*hoop
        pts = root[:, None, None] + loft*(d.reshape(len(root), strands, steps, 3) @ frame[:, None])
        radii = size * gauge * rng.uniform(.70, 1.24, (count, 1))
        pts = pts.reshape(count, steps, 3)
        pts[..., 2] = np.maximum(radii, pts[..., 2])
        _fibres(col, mesh.name + "." + name, mat, pts, radii)


def _spline(anchors, t):
    """Padded centreline through the hand-placed branch junctions."""
    pts = np.array([anchors[0], *anchors, anchors[-1]])
    i = np.minimum(np.floor(t).astype(int), len(anchors)-2)
    a, b, c, d = (pts[i+k] for k in range(4))
    u = (t-i)[:, None]
    return b + .5*u*((c-a)+u*(2*a-5*b+4*c-d + u*(3*b-a-3*c+d)))


class Bark:
    def __init__(self, rng, brown=(.165, .065, .028), gold=(.57, .292, .102)):
        self.rng = rng
        self.wool = _felt("Saddle felt", brown)
        self.thread = _felt("Waxed flax", gold)
        self.trim = _felt("Turned seam", np.array(brown)*.50)

    def branch(self, col, anchors, stitch=None, name="Bough", nap=1, base=False):
        # Each control point carries x, y, z, radius. Preserve the local frame
        # on long bends, so the seam follows the same side of the felt.
        n = 8 if nap else 5
        steps = n*(len(anchors)-1)
        p = _spline(anchors, np.linspace(0, len(anchors)-1, steps+1))
        if base:
            p[:, 2] = np.maximum(.0, p[:, 2])
        axis = _unit(np.gradient(p[:, :3], axis=0))
        if base:
            axis[0] = [0, 0, 1]
        facing = np.broadcast_to([0, 1, 0], axis.shape)
        if np.abs(axis[:, 1]).max() > .955:
            facing = np.broadcast_to([1, 0, 0], axis.shape)
        u = _unit(np.cross(facing, axis))
        v = np.cross(axis, u)
        spokes = 40 if stitch else (16 if nap else 9)
        a = np.arange(spokes)[None, :]*tau/spokes
        r = p[:, 3, None]
        travel = np.linspace(0, 1, len(p))[:, None]
        radius = r*(1 + .016*np.sin(4*a+5*travel) + .009*np.sin(7*a-3*travel))
        if stitch:
            phi = stitch[0]+(stitch[1]-stitch[0])*travel
            groove = np.exp(-.5*(r*np.sin(a-phi)/.020)**2)
            radius -= np.minimum(.009, .075*r)*groove
        d = u[:, None]*np.cos(a)[..., None] + v[:, None]*np.sin(a)[..., None]
        rings = p[:, None, :3] + radius[..., None]*d
        if base:
            rings[..., 2] = np.maximum(0., rings[..., 2])
        ends = np.array([p[0, :3], p[-1, :3]])[:, None] + np.zeros((2, spokes, 3))
        mesh = _closed_shell(col, name, np.vstack([ends[:1], rings, ends[1:]]), self.wool)
        if nap:
            _lint(col, mesh, self.wool, self.rng, nap*2200, .033)
        if not stitch:
            return
        line = p[:, :3] + r*(u*np.cos(phi) + v*np.sin(phi))
        distance = np.r_[0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))]
        def trace(q):
            return np.stack([np.interp(q, distance, x) for x in line.T], axis=-1)
        if distance[-1] < .10:
            return
        edge = trace(np.linspace(.02, distance[-1]-.02, len(line)))
        edge[:, 2] = np.maximum(.012, edge[:, 2])
        _fibres(col, name+".Piping", self.trim, edge[None], .0095)
        pos = np.arange(.045, distance[-1]-.02, .097)
        q = pos[:, None] + np.linspace(-.029, .029, 5) + self.rng.normal(0, .003, (len(pos), 1))
        loops = trace(q)
        out = _unit(loops - np.stack([np.interp(q, distance, x) for x in p[:, :3].T], axis=-1))
        loops += out*np.array([-.023, .008, .012, .008, -.023])[None, :, None]
        loops[..., 2] = np.maximum(.009, loops[..., 2])
        _fibres(col, name+".Stitches", self.thread, loops, [.006, .009, .009, .009, .006])

    def foot(self, col, scale=1., x=0., y=0., count=5, reach=1.):
        for i in range(count):
            a = i*tau/count - 1.21 + self.rng.uniform(-.085, .085)
            s = reach*self.rng.uniform(.93, 1.07)
            def knot(r, z, w):
                return x+s*scale*r*np.cos(a), y+s*scale*r*np.sin(a), scale*z, scale*w
            self.branch(col, [knot(.13, .47, .225), knot(.35, .25, .227),
                              knot(.66, .146, .153), knot(.911, .099, .104),
                              knot(.98, .076, .017)], name="Root", base=True)

    def fork(self, col, h=2.45, scale=1., lean=0., twist=0., width=1.18):
        self.foot(col, scale)
        self.branch(col, [(0, 0, 0, .49*scale), (0, 0, .13, .53*scale),
                          (0, 0, .5, .408*scale), (lean*.52, 0, .54*h, .34*scale),
                          (lean, 0, .78*h, .318*scale), (lean*1.32, 0, h, .207*scale)],
                    stitch=(-2.1+twist, -1.25+twist), name="Trunk", base=True)
        for side in (-1, 1):
            self.branch(col, [(lean*.57, .02, .47*h, .235*scale),
                              (lean+.36*side, -.122, .623*h, .192*scale),
                              (lean+.76*width*side, -.083, .80*h, .15*scale),
                              (lean+width*side, .13*side, .995*h, .10*scale)],
                        stitch=(-1.91, -1.29), name="Fork")


def _cushion(col, mat, rng, centre, radius, size, name="Crown", grade=1,
             rough=.048, exponent=1., tilt=0.):
    """A sewn cushion with uneven lobes, optionally squared for clipped hedges."""
    a = np.arange(80)[None, :]*tau/80
    t = np.linspace(-pi/2, pi/2, 42)[:, None]
    def rounded(x):
        return np.sign(x) * np.abs(x)**exponent
    x, y, z = (rounded(q) for q in (np.cos(t)*np.cos(a), np.cos(t)*np.sin(a), np.sin(t)))
    p, q, s = rng.uniform(0, tau, 3)
    warp = 1 + rough*(.69*np.sin(5*a+p-2*t)*np.cos(t)**2
                      + .51*np.cos(10*t+q+1.5*x) + .50*np.cos(7*x+3*y+5*z+s)
                      + .37*np.sin(12*y+7*x-8*z+p))
    xyz = np.stack(np.broadcast_arrays(x, y, z), -1)*radius*warp[..., None]
    xyz[..., 2] += xyz[..., 0]*tilt
    xyz += centre
    xyz[..., 2] = np.maximum(.012, xyz[..., 2])
    mesh = _closed_shell(col, name, xyz, mat)
    _pile(col, mesh, mat, rng, size, grade)
    return mesh


def build_zelkova():
    root = _collection("Zelkova")
    rng = np.random.default_rng(1828)
    bark = Bark(rng)
    leaf = [_felt("Keyaki."+label, np.array(colour)*.53) for label, colour in (
        ("Tea", (.285, .404, .061)), ("Bud", (.327, .462, .078)), ("Moss", (.252, .376, .049)))]
    profiles = [
        ((-.59, .16, 3.08, 1.16, 1.185), (.68, .085, 2.76, 1.04, .875),
         (.03, -.53, 2.51, .796, .74)),
        ((-.92, .14, 2.59, .90, .82), (.49, .07, 3.00, 1.32, 1.215),
         (-.13, -.50, 2.57, .835, .76)),
        ((-.94, .015, 2.67, .917, .875), (.817, .12, 2.78, 1.035, .978),
         (.066, -.41, 2.47, .907, .711)),
    ]
    for i, lobes in enumerate(profiles):
        col = _display(root, ("Zelkova.Left", "Zelkova.Right", "Zelkova.Low")[i], ((i-1)*4.25, 0, 0))
        bark.fork(col, lean=(.032, -.062, -.023)[i], twist=(-.12, .37, -.30)[i])
        for j, (x, y, z, w, h) in enumerate(lobes):
            _cushion(col, leaf[(1, 0, 2)[j]], rng, (x, y, z+.037), (w, w*.84, h*.955), .135,
                     rough=.068, tilt=-.085*np.sign(x))
    return _place(root)


def _canopy(col, mat, rng, name, profile, base, height, width, pile, lobes,
            scallops, drift=0., lean=0., depth=.91):
    # A turned-under lip lifts between the stitched facets of each skirt.
    a = np.arange(96)[None, :]*tau/96
    r, t = _profile(profile)
    wave = .80*np.cos(lobes*a+1.8*t) + .20*np.sin((lobes+3)*a)
    lobe = .023*np.sin(5*a+11*t) + .018*np.sin(8*a+6*t)
    rad = width*r*(1 + scallops*.63*r*wave + lobe)
    z = base + height*t - width*scallops*r**2*wave
    x = drift*(1-t)+lean*t + rad*np.cos(a)
    y = depth*rad*np.sin(a)
    mesh = _closed_shell(col, name, np.stack((x, y, z), -1), mat)
    _pile(col, mesh, mat, rng, pile, grade=1)


def build_evergreens():
    root = _collection("Evergreens")
    rng = np.random.default_rng(1928)
    bark = Bark(rng)
    _shelf(root, .30, 4.45)
    camphor = _felt("Camphor.Leaf", (.047, .084, .017))
    pine = _felt("Pine.Needles", (.037, .079, .069))
    bodies = [
        [(0., .14), (.41, .083), (.8, -.048), (.915, .07),
         (1.079, .24), (.939, .413), (.817, .561),
         (.658, .68), (.529, 1.), (0., 1.)],
        [(0., .056), (.36, .102), (.66, -.037), (.93, .021),
         (1.115, .083), (.825, .173), (.734, .367),
         (.621, .609), (.73, 1.), (0., 1.)],
        [(0., .128), (.36, .083), (.80, -.057), (.956, .049),
         (1.155, .149), (.765, .475), (.645, .576),
         (.42, .775), (.269, 1.), (0., 1.)],
    ]
    for i, profile in enumerate(bodies):
        col = _display(root, ("Camphor.Round", "Camphor.Bell", "Camphor.Delta")[i],
                       ((i-1)*4.37, 2.65, 4.45))
        bark.fork(col, h=1.62, scale=(.942, .79, .866)[i], twist=-.41, width=.825)
        _canopy(col, camphor, rng, "Broadleaf", profile, 1.174, 3.20, (2.04, 1.41, 1.51)[i],
                (.153, .146, .146)[i], 10, (.058, .06, .053)[i])
    skirt = [(0., .13), (.326, .111), (.839, -.073), (.967, .054),
             (1.04, .104), (.923, .172), (.803, .248),
             (.462, .489), (.219, 1.), (0., 1.)]
    # Low-to-high. Deliberately uneven eaves on the left specimen.
    for i, tiers in enumerate((
            [(1.63, 2.17, 2.43, 0.), (2.72, 1.93, 2.26, -.55), (4.01, 1.12, 1.164, .0)],
            [(1.64, 2.32, 2.30, 0.), (3.39, 1.36, 1.27, 0.)])):
        col = _display(root, ("Pine.Three", "Pine.Two")[i], ((i-.5)*5.57, -2.71, 0))
        bark.fork(col, h=1.93, scale=1.07, twist=-.44, width=.824)
        for j, (z, h, w, drift) in enumerate(tiers):
            _canopy(col, pine, rng, "Pine.Tier", skirt, z, h, w, .130, 12,
                    .068, drift=drift, depth=.803)
    return _place(root)


class Applique:
    """Cut-felt petals and leaves. Batch like colours into one closed mesh."""
    def __init__(self, col, name, rng):
        self.col, self.name, self.rng = col, name, rng
        self.pieces = {}
        self.lines = {}

    def piece(self, mat, rings):
        self.pieces.setdefault(mat, []).append(rings)

    def line(self, mat, points, width):
        self.lines.setdefault((mat, len(points), width), []).append(points)

    def sew(self, fuzz=0.):
        from wool import _link
        for mat, patches in self.pieces.items():
            verts, faces = [], []
            for rings in patches:
                i = len(verts)
                n = rings.shape[1]
                verts.extend(np.vstack([rings[0, 0], rings[1:-1].reshape(-1, 3), rings[-1, 0]]))
                rows = np.arange(i+1, len(verts)-1).reshape(-1, n)
                next_row = np.roll(rows, -1, axis=1)
                faces.extend(zip([i]*n, next_row[0], rows[0]))
                faces.extend(zip(rows[:-1].ravel(), next_row[:-1].ravel(), next_row[1:].ravel(), rows[1:].ravel()))
                faces.extend(zip(rows[-1], next_row[-1], [len(verts)-1]*n))
            mesh = bpy.data.meshes.new(self.name+"."+mat.name)
            mesh.from_pydata(np.array(verts).tolist(), [], faces)
            mesh.update()
            mesh.polygons.foreach_set("use_smooth", np.ones(len(faces), bool))
            _link(self.col, mesh, mat)
            if fuzz:
                _lint(self.col, mesh, mat, self.rng, fuzz, .011)
        for (mat, steps, width), points in self.lines.items():
            _fibres(self.col, self.name+"."+mat.name, mat, np.array(points), width)

    def oval(self, mat, origin, axis, facing, length, width, height, point=.0, curl=.09):
        # Frame starts on one pole, wraps across the width, then the thickness.
        along = _unit(axis)
        across = _unit(np.cross(facing, along))
        out = np.cross(along, across)
        a = np.arange(10)[None, :]*tau/10
        t = np.linspace(0., pi, 10)[:, None]
        u = .5-.5*np.cos(t)
        w = np.sin(t)*np.cos(a)
        f = length*u
        g = width*(.77+.322*u)*w*np.sin(t)**point
        h = height*np.sin(t)*np.sin(a) + length*(curl*u**2 + .064*w**2 + .031*np.sin(3*u)*w)
        self.piece(mat, origin+along*f[..., None] + across*g[..., None] + out*h[..., None])
        return out

    def flower(self, dyes, place, normal, radius, embroider=False):
        petal, nectar, thread = dyes
        v = _unit(np.cross(self.rng.normal(size=3), normal))
        u = np.cross(v, normal)
        for j in range(5):
            a = j*tau/5+self.rng.uniform(-.07, .07)
            radial = u*np.cos(a)+v*np.sin(a)
            p = place+.04*radius*radial
            axis = radial+self.rng.normal(.0, .085)*normal
            out = self.oval(petal, p, axis, normal, radius*self.rng.uniform(.91, 1.13),
                            .344*radius, .082*radius)
            for side in (-1, 1):
                tip = place+radius*(.295*radial+.16*out+.102*side*np.cross(normal, radial))
                self.line(thread, [place, (place+tip)*.5+.103*radius*out, tip], radius*.012)
                self.oval(nectar, tip, normal, radial, .076*radius, .031*radius, .029*radius)
            if embroider:
                for step in (.42, .64):
                    q = p+radius*(radial*step+out*.12)
                    self.line(thread, [q-out*.086*radius, q+radial*.083*radius,
                                       q+.13*radius*radial-.076*radius*out], .011*radius)
        self.oval(nectar, place-.04*radius*normal, normal, u, .24*radius, .17*radius, .144*radius)


def _rosette_positions(rng, ring, count, phase, sizes):
    # Azalea domes are compressed against the soil at the back of the hem.
    for i in range(count):
        theta = i*tau/count + phase + rng.normal(0, .081)
        x = np.sin(theta)*np.sin(ring)
        y = -np.cos(theta)*np.sin(ring)
        z = np.cos(ring)
        normal = _unit(np.array([x, y, z])/sizes)
        yield np.array([x, y, z])*sizes + normal*.095 + (0, 0, .215), normal


def _red_hedge(col, rng):
    core = _felt("Enkianthus.Inner", (.207, .005, .006))
    leaves = [_felt("Enkianthus.Tip", dye) for dye in
              ((.48, .017, .012), (.666, .035, .017), (.338, .007, .023), (.565, .009, .048))]
    thread = _felt("Enkianthus.Vein", (.92, .184, .061))
    hedge = _cushion(col, core, rng, (0, 0, .414), (.94, .395, .36), .076, "Hedge", 0, .020, .42)
    roots, normals = _locks(hedge, rng, .295)
    batch = Applique(col, "Enkianthus", rng)
    for p, n in zip(roots, normals):
        if p[2] < .17 or n[2] < -.4:
            continue
        u = _unit(np.cross(n, rng.normal(size=3)))
        v = np.cross(n, u)
        for i in range(5):
            theta = tau*i/5
            tangent = np.cos(theta)*u+np.sin(theta)*v
            direction = _unit(tangent + n*rng.uniform(.28, .98))
            if p[2] < .24:
                direction[2] = max(direction[2], -.36)
            length = rng.uniform(.195, .269)
            base = p+.041*n
            out = batch.oval(rng.choice(leaves), base, direction, n, length, length*.252, .011, .92, .055)
            if i % 2 == 0:
                d = direction*length
                batch.line(thread, [base, base+d*.22+out*.012, base+d*.52+out*.018,
                                    base+d*.82+out*.011], .0027)
    batch.sew(1350)


def build_shrubs():
    root = _collection("Shrubs")
    rng = np.random.default_rng(2028)
    _shelf(root, .0, 1.20)
    green = _felt("Azalea.Moss", (.078, .113, .006))
    dark = _felt("Ilex.Leaf", (.039, .076, .008))
    nectar = _felt("Pollen", (.963, .525, .052))
    thread = _felt("Stamen", (.940, .730, .207))
    flowers = [_felt("Azalea."+name, colour) for name, colour in (
        ("Rose", (.612, .039, .115)), ("Ivory", (.785, .699, .541)),
        ("Coral", (.577, .052, .024)), ("Carmine", (.319, .005, .087)))]
    for i, name in enumerate(("Rose", "Ivory", "Coral")):
        col = _display(root, "Azalea."+name, ((i-1)*2.29, 1.33, 1.20))
        r = (.913, .793, 1.113)
        # A shallow bottom disc and a generous dome, both knitted in one pass.
        shape, t = _profile([(0., .038), (.63, .038), (.90, .008), (.98, .093),
                             (1., .142), (1., .186), (1., .215),
                             (1., .830), (.554, 1.328), (0., 1.328)])
        a = np.arange(64)[None, :]*tau/64
        rad = shape*(1+.018*np.cos(7*a+8*t))
        xyz = np.stack(np.broadcast_arrays(rad*r[0]*np.cos(a), rad*r[1]*np.sin(a), t), -1)
        mesh = _closed_shell(col, "Azalea.Dome", xyz, green)
        _pile(col, mesh, green, rng, .097, grade=2)
        batch = Applique(col, "Flowers", rng)
        for ring, count, phase in [(1.38, 8, .04), (.914, 7, .365), (.43, 4, -.15)]:
            for p, n in _rosette_positions(rng, ring, count, phase, r):
                batch.flower((flowers[i], nectar, thread), p, n, rng.uniform(.182, .239), True)
        batch.sew(2400)
    for i, name in enumerate(("Flowering", "Enkianthus", "Ilex")):
        col = _display(root, "Hedge."+name, ((i-1)*2.38, -.93, 0))
        if i == 1:
            _red_hedge(col, rng)
            continue
        mat = green if i == 0 else dark
        _cushion(col, mat, rng, (0, 0, .420), (1., .418, .375), .116 if i else .092,
                 "Hedge", 1, .034, .359)
        if not i:
            batch = Applique(col, "Flowers", rng)
            for side in (-1, 1):
                for x, z in zip([-.872, -.631, -.426, -.199, .087, .339, .600, .836],
                                [.576, .246, .708, .413, .231, .666, .336, .548]):
                    batch.flower((flowers[3], nectar, thread), (x, .510*side, z),
                                 np.array([.0, side, .0]), rng.uniform(.104, .146))
            for x in np.linspace(-.69, .722, 5):
                batch.flower((flowers[3], nectar, thread), (x, .021, .836), np.array([0., 0., 1.]), .111)
            batch.sew(2200)
    return _place(root)


def _whip(batch, mat, start, end, width, tip=.017):
    start, end = np.asarray(start), np.asarray(end)
    rng = batch.rng
    d = _unit(end-start)
    u = _unit(np.cross(rng.normal(size=3), d))
    v = np.cross(d, u)
    t = np.linspace(0, 1, 7)[:, None]
    a = np.arange(8)[None, :]*tau/8
    path = start+(end-start)*t + rng.normal(0, .063*np.linalg.norm(start-end), 3)*np.sin(pi*t)
    radius = width*(1-t) + tip*t
    rings = path[:, None] + radius[..., None]*(np.cos(a)[..., None]*u+np.sin(a)[..., None]*v)
    batch.piece(mat, np.vstack((np.tile(start-.003*d, (1, 8, 1)), rings, np.tile(end+.006*d, (1, 8, 1)))))


def _spray(batch, bark, start, end, gauge=.034, buds=True):
    # Three alternating side shoots and a pair of raised terminal buds.
    rng = batch.rng
    a, b = np.array(start), np.array(end)
    d = b-a
    _whip(batch, bark.wool, a, b, gauge, gauge*.39)
    for i, t in enumerate((.24, .59, .79)):
        p = a+t*d
        v = np.array([-d[2], .0, d[0]]) * (-1 if i % 2 else 1)
        tip = p + d*rng.uniform(.17, .42) + v*rng.uniform(.14, .36)
        tip[1] += rng.uniform(-.15, .15)
        tip[2] += rng.uniform(.04, .09)
        _whip(batch, bark.wool, p, tip, gauge*.61, gauge*.31)
        if buds:
            batch.oval(bark.trim, tip, tip-p, np.array([0, -1., .03]), .055, .026, .021, .14, .016)


def _winter_frame(col, bark, species, leafy=False):
    """First forks are species-specific. From there, vary depth and twig rhythm."""
    if species == "Fan":
        trunk = [(0, 0, .3), (.02, .18, .32), (0, .84, .224), (.216, 1.60, .156),
                 (.36, 2.42, .097), (.44, 3.43, .038)]
        limbs = [
            [(0, .84), (-.44, 1.55), (-1.07, 1.86), (-1.84, 1.99)],
            [(-.44, 1.55), (-.88, 2.10), (-1.34, 2.39), (-1.63, 2.92)],
            [(.216, 1.60), (-.221, 2.14), (-.503, 2.70), (-.88, 3.23)],
            [(.36, 2.42), (.15, 2.91), (.21, 3.25)],
            [(.216, 1.60), (.79, 1.91), (1.30, 1.77), (1.82, 1.95)],
            [(.216, 1.60), (.77, 2.25), (1.18, 2.41), (1.54, 2.87)],
            [(.36, 2.42), (.73, 2.87), (.99, 3.22)],
            [(-.88, 2.10), (-1.30, 2.24), (-1.82, 2.46)],
        ]
    elif species == "Spire":
        trunk = [(0, 0, .236), (0, .168, .26), (.02, 1.15, .17), (.046, 2.10, .139),
                 (0, 2.90, .10), (-.029, 3.54, .057), (.044, 4.145 if not leafy else 3.79, .023)]
        limbs = []
        for i in range(5):
            for sign in (-1, 1):
                z = 1.055+i*.529 + .153*(sign > 0)
                w = (1-.131*i)*sign*(1.15 if leafy else .74)
                limbs.append([(0, z), (.51*w, z+.278), (.78*w, z+.489),
                              (w, z+.59 if i != 4 else z+.397)])
    else:
        trunk = [(0, 0, .24), (-.085, .25, .193), (-.29, 1.08, .127),
                 (-.19, 1.76, .08), (.03, 2.10, .041)]
        limbs = [
            [(-.29, 1.08), (-.748, 1.34), (-1.28, 1.24), (-1.898, 1.248)],
            [(-.748, 1.34), (-1.045, 1.797), (-1.423, 1.844), (-1.925, 1.903)],
            [(-.19, 1.76), (-.583, 2.183), (-.91, 2.223), (-1.413, 2.211)],
            [(-.19, 1.76), (.03, 2.10), (.175, 2.676), (.421, 2.85)],
            [(.03, 2.10), (.628, 2.196), (1.025, 2.332)],
            [(0, 0), (.257, .83), (.54, 1.156), (.940, 1.299), (1.25, 1.744), (1.725, 1.83)],
            [(.257, .83), (.225, 1.434), (.039, 1.72), (-.239, 1.78)],
            [(0, 0), (.406, .294), (.822, .83), (1.206, 1.08), (1.861, 1.054)],
            [(.940, 1.299), (1.42, 1.44), (1.874, 1.473)],
            [(.54, 1.156), (.628, 1.72), (.957, 2.026)],
        ]
    rng = bark.rng
    bark.foot(col, .82 if species == "Fan" else .708)
    bark.branch(col, [(x, 0, z, r) for x, z, r in trunk],
                stitch=(-1.957, -1.263), name="Trunk", base=True)
    batch = Applique(col, "Twigs", rng)
    depth = {p[:2]: .0 for p in trunk}
    ends = []
    for i, path in enumerate(limbs):
        z = path[0][1]
        radius = (.16 if species != "Spire" else .127) * (1.-min(z*.22, .66))
        anchors = []
        for j, (x, z) in enumerate(path):
            y = depth.setdefault((x, z), (.184 if i%2 else -.22)*j/len(path))
            r = radius + (.038-radius)*j/(len(path)-1)
            anchors.append((x, y, z, r))
        bark.branch(col, anchors, stitch=(-1.6, -1.17) if radius > .12 else None,
                    nap=.54, base=not path[0][1])
        end = np.array(anchors[-1][:3])
        before = np.array(anchors[-2][:3])
        ends.append(end)
        for j, p in enumerate((before, end)):
            d = _unit(end-before)
            if species == "Spire":
                axis = _unit(np.array([d[0], .0, 1.22]))
            else:
                axis = d
            delta = .531 if species == "Fan" else (.441 if species == "Spire" else .524)
            tip = p + delta*axis
            tip[1] += rng.uniform(-.348, .348)
            tip[2] += .14
            if j == 0:
                tip[0] = p[0] + .26*(tip[0]-p[0])
                tip[2] += .179
            if not leafy:
                _spray(batch, bark, p, tip)
        if not leafy:
            tip = end + np.array([.343*np.sign(end[0]), rng.uniform(-.3, .3), .505])
            _spray(batch, bark, end, tip, .027)
    if not leafy:
        top = np.array((trunk[-1][0], 0., trunk[-1][1]))
        _spray(batch, bark, top, top+(.053, .147, .512), .031)
    batch.sew(690)
    return ends


def _winter_laterals(col, bark, species):
    # Older spreaders turn down at the edge of the fan. The multi-stem maple
    # carries flatter shelves and long, mostly horizontal side shoots.
    rng = np.random.default_rng(2414 if species == "Fan" else 2415)
    batch = Applique(col, "SideShoots", rng)
    if species == "Fan":
        paths = [
            [(-.44, -.07, 1.55), (-1.11, -.142, 1.621), (-1.714, .012, 1.511), (-2.44, -.104, 1.345)],
            [(-1.714, .012, 1.511), (-2.087, .19, 1.751), (-2.44, .20, 1.744)],
            [(-1.34, .084, 2.39), (-1.602, -.14, 2.779), (-2.166, -.21, 2.954)],
            [(-1.82, .136, 2.46), (-2.194, .028, 2.570), (-2.509, .008, 2.562)],
            [(-.503, -.11, 2.7), (-.661, -.228, 2.985), (-1.318, -.107, 3.155)],
            [(-.221, -.055, 2.14), (-.065, .048, 2.553), (-.219, .192, 2.918)],
            [(.790, -.062, 1.91), (1.260, -.214, 2.143), (1.934, -.05, 2.468)],
            [(.77, .041, 2.25), (1.062, .118, 2.721), (1.621, .302, 3.041)],
            [(.73, -.066, 2.87), (.904, .036, 3.166), (1.53, -.186, 3.517)],
            [(.15, .093, 2.91), (.012, .144, 3.288), (-.141, .223, 3.718)],
        ]
    else:
        paths = [
            [(-.29, 0., 1.08), (-.836, .216, 1.17), (-1.460, .22, 1.010), (-2.26, .13, .970)],
            [(-1.28, -.079, 1.24), (-1.699, -.176, 1.548), (-2.192, -.249, 1.651)],
            [(-1.045, .037, 1.797), (-1.523, .049, 2.015), (-2.118, -.048, 2.086)],
            [(-.583, -.097, 2.183), (-.76, -.066, 2.489), (-1.527, -.218, 2.507)],
            [(.175, .056, 2.676), (-.180, .085, 2.795), (-.862, .111, 2.840)],
            [(.628, -.06, 2.196), (1.064, .03, 2.396), (1.64, .185, 2.478)],
            [(1.25, .121, 1.744), (1.688, .042, 1.987), (2.155, .129, 2.114)],
            [(1.42, -.125, 1.44), (1.899, -.201, 1.523), (2.254, -.254, 1.672)],
            [(1.206, .104, 1.08), (1.676, .132, 1.043), (2.268, .069, .981)],
        ]
    for path in paths:
        # Attach each first cut to the closest actual limb centre in 3D.
        start = np.asarray(path[0])
        near = [obj for obj in col.objects if obj.type == "MESH"]
        point = min((v.co for ob in near for v in ob.data.vertices), key=lambda q: (q-Vector(start)).length_squared)
        path[0] = tuple(point)
        for i, (a, b) in enumerate(zip(path, path[1:])):
            a, b = np.asarray(a), np.asarray(b)
            if i == len(path)-2:
                _spray(batch, bark, a, b, gauge=.036)
                _spray(batch, bark, a, .73*b+.27*a+np.array((.0, .184, .252)), gauge=.024)
            else:
                _whip(batch, bark.wool, a, b, .064, .036)
                q = a*.468+b*.532
                _spray(batch, bark, q, q+np.array((.211*np.sign(a[0]), -.147, .217)), gauge=.023)
    batch.sew(950)


def build_winter():
    root = _collection("Winter")
    rng = np.random.default_rng(2428)
    bark = Bark(rng, (.114, .049, .021))
    _shelf(root, -.36, 1.71)
    for species, x in (("Fan", -3.92), ("Spire", -.116), ("Maple", 3.68)):
        col = _display(root, "Winter."+species, (x, 1.32, 1.71))
        _winter_frame(col, bark, species)
        if species in ("Fan", "Maple"):
            _winter_laterals(col, bark, species)

    col = _display(root, "Winter.TwigHedge", (-2.827, -1.271, 0))
    batch = Applique(col, "Winter.Shoots", rng)
    for x in np.linspace(-1.959, 1.959, 6):
        for y in (-.200, .20):
            x += rng.uniform(-.061, .061)
            bark.branch(col, [(x, y, 0, .101), (x, y, .169, .083), (x-.045, y, .45, .061)],
                        name="Hedge.Base", base=True)
            for i in (-1, 0, 1):
                p = np.array((x, y, .128))
                q = np.array((x+i*.231, y+.084*i, .705))
                _whip(batch, bark.wool, p, q, .078, .042)
                # Opposite forks keep the hedge open at ground level and
                # interlace all the way up, not just at the clipped tips.
                offset = rng.choice((-1, 1)) * rng.uniform(.186, .307)
                turn = np.array((offset, rng.uniform(-.101, .101), rng.uniform(.389, .550)))
                junction = .73*p+.27*q
                lower = junction+turn
                _whip(batch, bark.wool, junction, lower, .050, .037)
                _spray(batch, bark, lower, lower+turn*.778+(.0, .0, .145), .041)
                for j in (-1, 1):
                    t = q + (i*.133+j*.192, rng.uniform(-.25, .25), rng.uniform(.578, .818))
                    _spray(batch, bark, q, t, .045)
    batch.sew(560)
    col = _display(root, "Winter.Box", (2.729, -1.27, 0))
    for x in np.linspace(-1.903, 1.903, 4):
        bark.branch(col, [(x, 0, 0, .140), (x, 0, .17, .119), (x-.033, 0, .607, .082)],
                    name="Hedge.Trunk", base=True)
    dark = _felt("Overwintering", (.042, .063, .022))
    _cushion(col, dark, rng, (0, 0, .884), (2.454, .434, .473), .205, "Hedge", 2, .048, .284)
    return _place(root)


def _leaf(batch, shade, vein, base, normal, direction, size, fan=False):
    from maple import _outline
    # Cut a complete, gently cupped slab. Both faces have returned edges.
    normal = _unit(normal)
    right = _unit(np.cross(normal, direction))
    up = np.cross(right, normal)
    angle = np.linspace(-1.325, 1.325, 59)
    if fan:
        r = 1.-.178*np.exp(-(angle/.101)**2) + .021*np.cos(13*angle) + .016*np.sin(18*angle)
        xy = np.vstack(([.044, -.065], np.stack((r*np.cos(angle), r*np.sin(angle)), -1),
                        [.044, .065], [.009, .0]))
        origin = np.array([.433, 0.])
        rays = [(a, .855) for a in np.linspace(-1.153, 1.153, 8)]
    else:
        xy = _outline()
        origin = np.array([.079, 0.])
        rays = zip(np.deg2rad(np.arange(-114, 115, 38)), (.36, .58, .72, .83, .72, .58, .36))
    def bend(x, y, z):
        # Convexity and the fold along the main vein determine the shadow
        # under every leaf, including the rear canopy.
        h = -.156*(x*x+y*y) + .094*np.abs(y) + .069*x*y + .022*np.sin(8*y+2*x)
        return base + size*(x[..., None]*up+y[..., None]*right+(z+h)[..., None]*normal)
    frac = np.array([0, .46, .845, .968, 1., .968, .845, .46, 0])[:, None, None]
    depth = np.array([-.044, -.044, -.043, -.036, 0., .036, .043, .044, .044])[:, None]
    q = origin + frac*(xy-origin)
    batch.piece(shade, bend(q[..., 0], q[..., 1], depth))
    for a, length in rays:
        rr = np.linspace(.048, length, 9)
        trace = bend(rr*np.cos(a), rr*np.sin(a), .045)
        batch.line(vein, trace, .0077 if fan else .0042)


def _ginkgo_leaves(col, bark, autumn):
    rng = bark.rng
    ends = _winter_frame(col, bark, "Spire", leafy=True)
    batch = Applique(col, "Fans", rng)
    shades = [_felt("Fan.Green", c) for c in
              ((.041, .099, .013), (.079, .154, .020), (.028, .074, .011))]
    if autumn:
        shades = [_felt("Fan.Turning", c) for c in
                  ((.078, .116, .008), (.543, .212, .001), (.597, .283, .002))]
    vein = _felt("Fan.Silk", (.63, .366, .035) if autumn else (.358, .331, .043))
    for side in (-1, 1):
        # Alternate the green/gold rhythm across the front. Leave the terminal
        # sprays exposed on the changing tree.
        layout = [(-1.215, 1.241), (-.465, 1.53), (.693, 1.419), (1.244, 1.791),
                  (-1.324, 1.94), (-.218, 2.165), (.670, 2.12),
                  (-.802, 2.577), (.371, 2.778), (.934, 2.608),
                  (-.433, 3.275), (.391, 3.330), (-.061, 3.766)]
        if not autumn:
            layout.extend([(-1.145, 2.913), (1.181, 2.149), (.288, 1.702), (.72, 3.106),
                           (-.595, 1.958), (-.771, 3.067), (.114, 2.613), (.252, 3.349),
                           (-1.111, 2.329), (.653, 3.107)])
        for i, (x, z) in enumerate(layout):
            if autumn and side == 1 and i%3:
                continue
            s = rng.uniform(.446, .633) if autumn else rng.uniform(.554, .672)
            if i == 12:
                s = .564
            pos = np.array([x, side*rng.uniform(.437, .759), z])
            pos += rng.normal(0., (.082, .091, .045))
            facing = np.array([x*.25, side, rng.uniform(.095, .533)])
            d = np.array([.417*x+rng.uniform(-.423, .394), .086*side, 1.])
            shade = shades[(i+bool(side>0))%3 if not autumn else (0,1,1,0,1,0,1,1,0,0,2,0,0)[i]]
            _leaf(batch, shade, vein, pos, facing, d, s, fan=True)
            at = min(ends+[np.array((.0, .0, z-.39))], key=lambda p: np.linalg.norm(p-pos+(.0, .0, .338)))
            foot = pos-.193*_unit(d)
            _whip(batch, bark.wool, at, foot, .033, .019)
            _whip(batch, vein, foot, pos+.051*_unit(d), .016, .013)
    batch.sew(1770)
    if autumn:
        _autumn_fans(col, bark, ends, shades, vein)


def _autumn_fans(col, bark, ends, shades, vein):
    # Give the lower crown another layer, with staggered gold and olive fans.
    # This separate seed only varies the late-season flush.
    rng = np.random.default_rng(21328)
    batch = Applique(col, "Autumn.Layer", rng)
    for side in (-1, 1):
        for x, z, index in [(-.886, 1.253, 2), (-.651, 1.782, 0), (.41, 1.566, 1),
                            (1.128, 1.889, 0), (-1.115, 2.277, 0), (.467, 2.206, 2),
                            (-.201, 2.598, 0), (-.484, 3.034, 1), (.572, 3.295, 0)]:
            s = rng.uniform(.478, .592)
            p = np.array((x, side*rng.uniform(.80, .969), z))
            p += rng.normal(.0, (.042, .098, .05))
            n = np.array([x*.19, side, rng.uniform(.06, .30)])
            d = np.array([x*.19+rng.uniform(-.33, .33), .041*side, 1.])
            _leaf(batch, shades[index], vein, p, n, d, s, fan=True)
            foot = p-.162*_unit(d)
            at = min(ends, key=lambda q: np.linalg.norm(q-foot))
            _whip(batch, bark.wool, at, foot, .031, .014)
            _whip(batch, vein, foot, p+.036*_unit(d), .014, .011)
    for i, p in enumerate(ends):
        if i > 1:
            q = p + (.412*np.sign(p[0]), .0, .254)
            _whip(batch, bark.wool, p, q, .027, .015)
            _whip(batch, bark.wool, .46*p+.54*q, q+(-.118*np.sign(p[0]), .05, .182), .023, .013)
    batch.sew(1590)


def _maple_leaves(col, bark, autumn):
    rng = bark.rng
    ends = _winter_frame(col, bark, "Maple", leafy=True)
    batch = Applique(col, "Momiji", rng)
    if autumn:
        palette = [(.40, .014, .018), (.54, .022, .008), (.37, .058, .013),
                   (.107, .164, .014), (.175, .227, .021)]
    else:
        palette = [(.085, .147, .013), (.063, .115, .014), (.139, .212, .021),
                   (.131, .209, .015), (.227, .310, .024)]
    dyes = [_felt("Maple.Leaf", c) for c in palette]
    light = _felt("Maple.Vein", (.469, .368, .043))
    heat = _felt("Maple.Fire", (.681, .134, .031))
    shelves = [(-1.27, 1.40, 1.189, 3), (1.242, 1.486, 1.152, 0),
               (-.994, 2.354, 1.095, 1), (.900, 2.448, 1.113, 2),
               (.155, 3.296, 1.059, 0)]
    for j, (x, z, span, primary) in enumerate(shelves):
        centre = np.array((x, .022, z))
        attach = min(ends, key=lambda p: np.linalg.norm(p-centre))
        _whip(batch, bark.wool, attach, centre, .045, .029)
        for r, count in ((.86, 17), (.552, 11), (.245, 6), (.068, 3)):
            for i in range(count):
                a = tau*i/count+rng.uniform(-.149, .148)
                location = centre + (r*span*np.cos(a), r*span*.794*np.sin(a), .29-.381*r**2)
                location += rng.normal(0, (.068, .057, .043))
                base = location - np.array((.0, .0, .027))
                face = np.array([r*np.cos(a), r*np.sin(a), .87])
                direction = np.array([np.cos(a+.038), np.sin(a+.038), -.368])
                direction[:2] += rng.normal(0, .176, 2)
                if autumn:
                    pick = primary if rng.random() < .65 else rng.integers(0, 3)
                    if j in (0, 2) and rng.random() < .40:
                        pick = rng.integers(3, 5)
                else:
                    pick = rng.integers(5)
                size = .45*rng.uniform(.5 if r < .40 else .786, 1.)
                _whip(batch, bark.wool, centre, location, .018, .012)
                _leaf(batch, dyes[pick], heat if autumn and pick < 3 else light,
                      base, face, direction, size)
    batch.sew(820)


def _turning_zelkova(col, bark, autumn):
    rng = bark.rng
    bark.fork(col, 2.255, .887, .035, twist=.42)
    for sign in (-1, 1):
        bark.branch(col, [(0, 0, 1.069, .186), (.671*sign, -.069, 1.566, .128),
                          (1.436*sign, .051, 1.588, .086), (1.945*sign, .102, 1.779, .037)])
    if autumn:
        palette = [(.205, .237, .036), (.263, .286, .039), (.481, .227, .012),
                   (.528, .144, .026), (.571, .097, .019)]
    else:
        palette = [(.343, .415, .105), (.463, .536, .152), (.498, .566, .178),
                   (.571, .607, .247), (.515, .562, .199)]
    shades = [_felt("Foliage", c) for c in palette]
    positions = [(-1.587, .041, 1.903, .906, .703, .549, 0),
                 (1.474, .127, 1.960, .870, .759, .637, 1),
                 (-.741, .249, 2.79, 1.171, .921, .693, 1),
                 (.479, .159, 2.582, 1.417, .98, .757, 0),
                 (-.033, .118, 3.341, 1.128, .814, .646, 2),
                 (1.216, -.236, 2.691, .837, .777, .659, 2),
                 (-1.265, -.356, 2.502, .795, .689, .556, 3),
                 (.097, -.591, 2.472, .918, .811, .632, 0),
                 (.653, .218, 3.28, .620, .622, .544, 4)]
    for x, y, z, w, d, h, index in positions:
        _cushion(col, shades[index], rng, (x, y, z), (w, d, h), .145,
                 rough=.085, tilt=-.131*np.sign(x))
    if not autumn:
        flowers = Applique(col, "LastFlowers", rng)
        dyes = (_felt("Blush", (.859, .319, .362)), _felt("Pollen", (.883, .463, .053)),
                _felt("Stamen", (.902, .631, .257)))
        for side in (-1, 1):
            for x, z in ((-1.892, 2.273), (-.881, 2.529), (.446, 3.352), (1.924, 2.114)):
                bulge = []
                for a, b, c, w, d, h, index in positions:
                    q = 1.-((x-a)/w)**2-((z-c+.131*np.sign(a)*(x-a))/h)**2
                    if q > 0:
                        bulge.append(side*b + d*np.sqrt(q))
                y = .139 + max(bulge)
                flowers.flower(dyes, np.array([x, side*y, z]), _unit(np.array([x*.219, side, .284])), .255)
        flowers.sew(2180)


def build_seasonal():
    root = _collection("ChangingLeaves")
    rng = np.random.default_rng(2128)
    bark = Bark(rng)
    _shelf(root, 0., 4.785)
    for autumn in (False, True):
        for x, kind, builder in ((-4.688, "Zelkova" if autumn else "Cherry", _turning_zelkova),
                                 (.027, "Ginkgo", _ginkgo_leaves), (4.667, "Maple", _maple_leaves)):
            col = _display(root, kind+(".Autumn" if autumn else ".Green"),
                           (x, -1.762 if autumn else 1.792, 0. if autumn else 4.785))
            builder(col, bark, autumn)
    return _place(root)


def _landmark_tree(col, rng):
    bark = Bark(rng, (.112, .052, .023), (.454, .245, .118))
    # Roots run well beyond the fork. Each low end is softly flattened into
    # the turf. Vary the angle of the seam with the twist in each buttress.
    for i in range(8):
        a = tau*i/8 - 1.58 + rng.uniform(-.108, .108)
        reach = rng.uniform(1.89, 2.38) if i%4 == 0 else rng.uniform(2.514, 3.354)
        profile = []
        for radius, height, width in ((.281, .96, .504), (.742, .58, .487), (1.161, .326, .351),
                                      (reach*.789, .158, .216), (reach*.955, .045, .083), (reach, .028, .036)):
            phi = a + .142*np.sin(radius*2.4)
            profile.append((.333+radius*np.cos(phi), .697*radius*np.sin(phi), height, width))
        bark.branch(col, profile, stitch=(-1.37, -.621), base=True, nap=.78, name="Buttress")
    bark.branch(col, [(.278, 0, 0, 1.093), (.246, 0, .266, 1.158), (.325, 0, .786, 1.027),
                      (.312, 0, 1.133, .821), (-.221, 0, 1.637, .601), (-.81, -.083, 2.319, .461),
                      (-1.114, .146, 3.617, .271)], stitch=(-1.340, -2.154), name="Heart", base=True)
    # Forks of differing ages descend into the central saddle.
    paths = [
        [(.3, .032, .180, .943), (-.03, .139, 1.137, .849),
         (-.749, .068, 1.987, .661), (-1.564, .142, 2.466, .456), (-2.651, .102, 3.051, .277),
         (-3.571, .106, 3.347, .131)],
        [(.566, -.117, .293, .898), (1.02, -.056, 1.056, .748),
         (1.716, -.013, 1.93, .562), (2.38, -.282, 2.552, .451), (3.358, -.164, 2.907, .269),
         (4.185, -.087, 3.297, .132)],
        [(-.15, -.225, .526, .584), (-.264, -.481, 1.56, .527), (-.555, -.398, 2.436, .399),
         (-1.025, .112, 3.998, .324), (-1.626, .28, 4.931, .145)],
        [(-1.246, .046, 2.156, .294), (-2.376, .052, 2.436, .245),
         (-3.041, .036, 2.71, .141), (-4.047, -.146, 2.679, .095), (-4.719, 0., 2.941, .036)],
        [(1.875, -.046, 2.22, .324), (2.636, .052, 2.886, .216),
         (2.717, -.102, 3.545, .168), (2.208, .043, 4.197, .060)],
        [(-2.10, .111, 2.572, .254), (-2.661, .074, 3.353, .189),
         (-2.536, .073, 4.135, .137), (-1.738, .0, 4.534, .069)],
    ]
    for i, path in enumerate(paths):
        bark.branch(col, path, stitch=(-1.87+.267*i, -1.57), name="Leader", base=(i < 2))
    olive = [_felt("Landmark."+name, c) for name, c in (
        ("Moss", (.089, .118, .013)), ("Light", (.132, .175, .022)),
        ("Forest", (.051, .092, .021)), ("Olive", (.102, .147, .014)),
        ("Shade", (.046, .078, .017)))]
    pillows = [
        (-4.804, .043, 3.177, 1.469, 1.051, .901, .135, 1),
        (-3.640, .477, 3.239, 1.575, 1.387, 1.053, .081, 0),
        (-2.802, -.416, 3.773, 1.664, 1.334, 1.029, .101, 2),
        (-1.799, .735, 4.189, 1.824, 1.751, 1.349, .122, 1),
        (-1.421, .352, 4.939, 1.629, 1.299, 1.017, .079, 3),
        (.627, .357, 4.119, 2.183, 1.819, 1.365, .056, 2),
        (.903, -.293, 5.184, 2.394, 1.643, 1.165, -.013, 0),
        (2.572, .442, 4.362, 1.861, 1.547, 1.119, -.114, 0),
        (3.588, -.044, 3.503, 1.668, 1.313, .947, -.102, 4),
        (4.774, .217, 3.416, 1.414, 1.215, .989, -.078, 2),
        (-.342, -.938, 3.344, 1.796, 1.161, .844, .045, 1),
    ]
    for x, y, z, w, d, h, tilt, dye in pillows:
        _cushion(col, olive[dye], rng, (x, y, z), (w, d, h), .165,
                 rough=.085, tilt=tilt)


def _landmark_bank(col, rng):
    # The foreground drops gently towards the rail. The tree stands at Z=0.
    from wool import _link
    moss = _felt("Sward", (.146, .223, .027))
    straw = _felt("Clippings", (.205, .310, .046))
    n = 96
    def slope(y):
        return np.minimum(y+1.217, 0.)*.336
    verts = [(x, y, slope(y)-.012) for y in np.linspace(-9., 5.5, n) for x in (-7.62, 7.62)]
    faces = [(i, i+1, i+3, i+2) for i in range(0, 2*n-2, 2)]
    mesh = bpy.data.meshes.new("Lawn")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    _link(col, mesh, moss)
    for mat in (straw, moss):
        x, y = rng.uniform([-7.1, -8.8], [7.1, 4.6], (66000, 2)).T
        pts = np.stack([x, y, slope(y)-.017], -1)
        u = np.linspace(.0, 1., 5)[None, :]
        phase = rng.uniform(0, tau, (len(pts), 1)) + .24*np.cos(x[:, None]+y[:, None])
        d = np.stack(np.broadcast_arrays(.044*u*np.cos(phase), .045*u*np.sin(phase),
                                         rng.uniform(.022, .053, (len(pts), 1))*np.sin(pi*u)), -1)
        _fibres(col, "Clipped", mat, pts[:, None]+d, rng.uniform(.004, .009, (len(pts), 1)))

    evergreen = _felt("Boundary hedge", (.091, .128, .014))
    _cushion(col, evergreen, rng, (.0, 3.19, .172), (7.15, .326, .221), .128, "Hedge", 0, .025, .298)
    from course import _sleeve
    ivory = _felt("Rail.Ivory", (.74, .673, .512))
    post = _felt("Rail.Green", (.126, .238, .103))
    def level(x):
        y = -5.16-.061*x
        return x, y, slope(y)+1.052
    _sleeve(col, "Rail.Wrap", ivory, level(-7.09), level(7.09),
            [(0., .097), (.002, .105), (.998, .105), (1., .097)], 6, rng)
    for x in np.arange(-5.91, 6.70, 2.93):
        x, y, z = level(x)
        _sleeve(col, "Rail.Post", post, (x-.245, y+.325, slope(y+.325)-.027), (x, y, z),
                [(0., .071), (.041, .094), (.899, .085), (.931, .096), (1., .101)], 3, rng)


def _landmark_distance(col, rng):
    # Low folded felt ridges behind the boundary hedge, and a single cloud.
    horizon = (_felt("Far hills", (.109, .204, .179)), _felt("Hills", (.074, .150, .124)))
    for i, (x, z, w) in enumerate(((-5.918, .331, 2.909), (-2.673, .431, 2.077),
                                    (3.871, .341, 3.643), (6.328, .489, 2.366))):
        a = np.arange(56)[None, :]*tau/56
        t = np.linspace(-pi/2, pi/2, 28)[:, None]
        xyz = np.stack(np.broadcast_arrays(x+w*np.cos(a)*np.cos(t), 4.353+.255*np.sin(a)*np.cos(t)+i*.22,
                                           (.542+z)*np.sin(t)+.048*np.sin(8*a)*np.cos(t)-.018), -1)
        mesh = _closed_shell(col, "Ridge", xyz, horizon[i%2])
        _lint(col, mesh, horizon[i%2], rng, 905, .031)
    cloud = _felt("Cloud", (.822, .841, .906))
    for x, z, w, h in ((5.23, 5.7, .439, .154), (5.56, 5.86, .387, .342),
                       (5.941, 5.765, .371, .251), (6.243, 5.672, .357, .109)):
        _cushion(col, cloud, rng, (x, 4.294, z), (w, .275, h), .088, "Wisp", 0, .038)


def build_landmark():
    root = _collection("Landmark")
    rng = np.random.default_rng(2528)
    for label, fn in (("GreatTree", _landmark_tree), ("BankAndRail", _landmark_bank),
                      ("DistantScenery", _landmark_distance)):
        fn(_display(root, "Landmark."+label, (0, 0, 0)), rng)
    return _place(root)
