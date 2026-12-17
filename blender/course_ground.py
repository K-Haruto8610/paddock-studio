"""Continuous felt ground, bank profiles and turf for the reusable G1 sets."""
import math
import numpy as np
from mathutils.kdtree import KDTree

from library_src import raceway as rw
from asset_library import catalog, _instance, _link


def ribbon(p, lanes):
    p = np.asarray(p)
    v = np.repeat(p[:, None, :3], len(lanes), axis=1)
    v[:, :, :2] += np.asarray(lanes)[None, :, None] * p[:, None, 3:]
    return v


def aprons(data):
    """Loop underneath the running line, including the actual pockets and the gate back."""
    out = []
    if data['chute']:
        p = np.array(data['chute']['points'])
        tangent = p[0, [4, 3]] * ([1, -1] if not data['left'] else [-1, 1])
        ext = np.tile(p[0], (6, 1))
        ext[:, :2] -= np.arange(12, 0, -2)[:, None] * tangent
        out.append(('start', np.vstack([ext, p]), data['width']))
    for k in sorted(data['tracks'], key=lambda k: k != data['kind']):
        t = data['tracks'][k]
        out.append((k, np.array(t['points']), t['width']))
    return out


def blur(a, n):
    """Box filter without wrapping opposite edges of the field."""
    for axis in (0, 1):
        pad = [(0, 0), (0, 0)]
        pad[axis] = (n+1, n)
        x = np.cumsum(np.pad(a, pad, mode='edge'), axis=axis)
        a = (np.take(x, np.arange(2*n+1, x.shape[axis]), axis=axis) -
             np.take(x, np.arange(x.shape[axis]-2*n-1), axis=axis)) / (2*n+1)
    return a


class Field:
    """A smooth underside of the track. A separate function for planting and props."""
    def __init__(self, strips, step=2.5):
        self.step = step
        dots = np.vstack([ribbon(p, np.arange(-2, w+3, 1.)).reshape(-1, 3) for _, p, w in strips])
        self.origin = dots[:, :2].min(0)-200
        ij = np.rint((dots[:, :2]-self.origin)/step).astype(int)
        grid = np.full(ij.max(0)+80, 1.e4)
        np.minimum.at(grid, tuple(ij.T), dots[:, 2])
        known = grid < 1.e4
        # Extrapolate broadly first, then let the nearest ribbon take precedence.
        h = np.where(known, grid, 0.)
        live = known * 1.
        for n in (1, 3, 8, 20, 50):
            ext = np.divide(blur(h, n), np.maximum(blur(live, n), 1.e-6))
            live = (blur(live, n) > .001) * 1.
            h = np.where(known, h, ext)
            known = live > 0
        field = blur(blur(h, 4), 3)
        field = np.minimum(field, grid)
        self.heights = np.minimum(blur(field, 1), grid)-.52
        self.low = float(dots[:, 2].min()) - 12

    def __call__(self, x, y):
        x = np.clip((np.asarray(x)-self.origin[0])/self.step, 0, self.heights.shape[0]-1.01)
        y = np.clip((np.asarray(y)-self.origin[1])/self.step, 0, self.heights.shape[1]-1.01)
        i, j = x.astype(int), y.astype(int)
        a, b = x-i, y-j
        h = self.heights
        z = ((1-a) * ((1-b)*h[i, j]+b*h[i, j+1]) + a * ((1-b)*h[i+1, j]+b*h[i+1, j+1]))
        return float(z) if np.ndim(z) == 0 else z


def cloth(name, colour, size=12.):
    m = rw.material(name, colour, size)
    tree = m.node_tree
    bsdf = tree.nodes['Principled BSDF']
    bsdf.inputs['Sheen Weight'].default_value = .07
    for n in m.node_tree.nodes:
        if n.type == 'TEX_NOISE' and n.inputs['Scale'].default_value > 1:
            n.inputs['Scale'].default_value = 6.2
            fine = n
        if n.type == 'BUMP':
            n.inputs['Distance'].default_value = .085
    # Keep the short pile visible in the starting-gate view as well as the overall weave.
    dye = tree.nodes.new('ShaderNodeValToRGB')
    dye.location = (-470, -450)
    dark, light = dye.color_ramp.elements
    dark.position, light.position = .28, .72
    dark.color, light.color = (.72,.74,.7,1.), (1.22,1.19,1.12,1.)
    mix = tree.nodes.new('ShaderNodeMixRGB')
    mix.location = (-215, 200)
    mix.blend_type = 'MULTIPLY'
    mix.inputs[0].default_value = 1
    base = bsdf.inputs['Base Color']
    tree.links.new(base.links[0].from_socket, mix.inputs[1])
    tree.links.new(fine.outputs['Fac'], dye.inputs[0])
    tree.links.new(dye.outputs['Color'], mix.inputs[2])
    tree.links.new(mix.outputs[0], base)
    return m


def hull(samples, corners):
    """Offset the support polygon, easing its corners like the rim on model 10."""
    a = np.arange(1024)*math.tau/1024
    dirs = np.stack([np.cos(a), np.sin(a)], -1)
    # Include the entire footprint of the stand and the open pockets.
    rim = np.vstack([samples[(samples @ dirs.T).argmax(0)] + dirs*66,
                     corners[(corners @ dirs.T).argmax(0)] + dirs*29])
    points = rim[(rim @ dirs.T).argmax(0)]
    for _ in range(8):
        points = sum(np.roll(points, i, 0) for i in range(-13, 14))/27
    points = rw.path_sample(np.vstack([points, points[0]]), np.arange(832)/832)
    for _ in range(3):
        points = sum(np.roll(points, i, 0) for i in range(-8, 9))/17
    n = rw.norm(np.roll(points, -1, 0) - np.roll(points, 1, 0))
    return points, n[:, [1, 0]] * [1, -1]


def board(parent, data, tracks, corners, rng):
    field = data['ground'] = Field(tracks)
    samples = np.vstack([ribbon(p, [w])[:, 0, :2] for k, p, w in tracks])
    rim, n = hull(samples, np.array(corners)[:, :2])
    border = rw.piece(parent, 'Field • stitched binding')
    moss = cloth('Felt • moss', (.185, .261, .028), 11)
    lawn = cloth('Felt • meadow', (.254, .345, .043), 6.5)
    trim = cloth('Felt • bronze green', (.122, .166, .018), 9)
    seam = cloth('Thread • unbleached flax', (.89, .735, .374))
    b = rim - n*18
    centre = b.mean(0)
    # Radial rows. Each row goes counter-clockwise around the ground.
    xy = centre + np.linspace(.00001, 1., 220)[:, None, None]*(b-centre)
    top = np.dstack([xy, field(xy[..., 0], xy[..., 1])])
    base = rw.fabric(border, 'Felt meadow', top[::-1], lawn, wrap=True)
    rw.brush(border, base, lawn, rng, 90000, .235)
    lip = []
    for inset, lift in [(18, 0), (13, .33), (8, .48), (5, .42), (3, 0),
                        (1.4, -.94), (.4, -2.25), (0, -4.0)]:
        xy = rim - n*inset
        lip.append(np.c_[xy, field(*xy.T)+lift])
    for inset, lift in [(.2, 3.8), (1, 1.85), (2.75, .55), (5, .08)]:
        lip.append(np.c_[rim-inset*n, np.full(len(n), field.low+lift)])
    rw.fabric(border, 'Cushioned edge', np.array(lip)[::-1], moss, wrap=True)
    rw.fabric(border, 'Backing', np.stack([lip[-1], np.mean(lip[-1], axis=0)[None]+.0001*(lip[-1]-np.mean(lip[-1], axis=0))]), trim, wrap=True)
    rw.stitch(border, 'Binding • running stitch', seam, np.vstack([lip[2], lip[2][0]]), 5.25, .46)
    rw.tube(border, 'Braided edge', trim, lip[0], .62, closed=True, sides=8)
    return rim, n, samples, np.vstack(lip)


def press_below(q, grid, heights):
    # Avoid an auxiliary ribbon showing through the active course at a junction.
    pts = q.reshape(-1, 3)
    for v in pts:
        _, i, distance = grid.find((v[0], v[1], 0))
        if distance < 6.:
            z = heights[i]
            limit = z-.065+max(distance-2.15, 0)**2*.20
            v[2] = min(v[2], limit)


def turf_start(data, q):
    # Tokyo dirt 1600 crosses from grass to sand. Cut each stripe where it reaches
    # the outer edge of the actual dirt loop, not at a fixed nominal distance.
    dirt = data['tracks']['dirt']
    mid = ribbon(dirt['points'], [dirt['width']/2])[:, 0, :]
    centre = KDTree(len(mid))
    for i, (x, y, _) in enumerate(mid):
        centre.insert((x, y, 0), i)
    centre.balance()
    outside = np.array([centre.find((x, y, 0))[2] > dirt['width']/2
                        for x, y, _ in q.reshape(-1, 3)]).reshape(q.shape[:2])
    return outside


def tracks(parent, data, strips, rng):
    surfaces = rw.piece(parent, 'Courses • racing surfaces')
    under = cloth('Pressed edging', (.113, .162, .018))
    mats = {
        'turf': [cloth('Rye • sun', (.278, .415, .022), 6.), cloth('Rye • shade', (.101, .215, .014), 6.)],
        'other': [cloth('Rye • meadow', (.245, .351, .051), 7.), cloth('Rye • moss', (.162, .246, .041), 7.)],
        'dirt': [cloth('Amber sand', (.449, .198, .085), 8.), cloth('Amber sand • brushed', (.504, .235, .104), 8.)]
    }
    previous = []
    for key, p, width in strips:
        active = key in (data['kind'], 'start') or key == data['first']
        dirt = (data['kind'] if key == 'start' else key) == 'dirt'
        dye = mats['dirt' if dirt else ('turf' if active else 'other')]
        columns = np.linspace(0., width, 21)
        q = ribbon(p, columns)
        for grid in previous:
            press_below(q, *grid)
        shadow = KDTree(q.shape[0]*q.shape[1])
        for index, (x, y, _) in enumerate(q.reshape(-1, 3)):
            shadow.insert((x, y, 0), index)
        shadow.balance()
        previous.append((shadow, q.reshape(-1, 3)[:, 2].copy()))
        # Along-track face orientation keeps upward normals for either hand.
        if not data['left']:
            q = q[::-1]
        wrap = key != 'start'
        if wrap:
            q = np.concatenate([q, q[:1]])
        else:
            q[:, :, 2] += .005
        cross = turf_start(data, q) if key == 'start' and dirt and data['code']=='05' else None
        for i in range(5):
            track = q[:, i*4:i*4+5, :]
            mat = dye[i%2]
            panel = rw.fabric(surfaces, f'{key}.Strip.{i+1}', track, mat)
            if cross is not None:
                panel.data.materials.append(mats['turf'][i%2])
                panel.data.polygons.foreach_set('material_index',
                    cross[:-1, i*4:i*4+4].astype(np.int32).ravel())
            else:
                rw.brush(surfaces, panel, mat, rng, int(15*len(track)), .092 if dirt else .137)
        for x in (q[:, 0], q[:, -1]):
            low = x.copy()
            low[:, 2] = np.minimum(x[:, 2]-.06, data['ground'](*x[:, :2].T)-.2)
            rw.fabric(surfaces, key+'.Skirt', np.stack([x, low]), under)
        if not wrap:
            for x in (q[0], q[-1]):
                low = x.copy()
                low[:, 2] = np.minimum(x[:, 2]-.06, data['ground'](*x[:, :2].T)-.2)
                rw.fabric(surfaces, 'Pocket.Skirt', np.stack([x, low]), under)


def woods(parent, data, rim, n, corners, rng):
    # Use the approved collections directly. Keep the perimeter separate for season changes.
    border = rw.piece(parent, 'Orchard • replace by season')
    keys = ['pine@v1', 'broadleaf@v1', 'zelkova@v1']
    trees = []
    for k, m in catalog.ready(catalog.LIBRARY, keys).items():
        base = _link(catalog.LIBRARY.joinpath(*catalog.split_key(k)), m['collection'])
        if k == 'zelkova@v1':
            trees.extend((child, 4.4) for child in base.children)
        else:
            trees.append((base, m['dimensions_m'][2]))
    edge = np.vstack([rim, rim[:1]])
    step = np.linalg.norm(np.diff(edge, axis=0), axis=1).sum()/len(rim)
    lo, hi = corners.min(0), corners.max(0)
    # Two staggered lines of woodland broken by the grandstand. Low shrubs in little drifts.
    bud = [cloth('Tuft • '+name, dye, 3.) for name, dye in [
        ('camellia', (.726, .167, .126)), ('butter', (.584, .493, .084)),
        ('tea', (.157, .292, .035)), ('leaf', (.295, .396, .046))]]
    for row, distance in enumerate([31, 47]):
        i = 0 if not row else 3
        while i < len(rim):
            x, y = rim[i] - n[i]*(distance+rng.uniform(-3, 3))
            i += max(1, int(round(rng.uniform(18, 27)/step)))
            if lo[0]-20 < x < hi[0]+20 and lo[1]-30 < y < hi[1]+35:
                continue
            if row and rng.random() < .17:
                continue
            z = data['ground'](x, y)
            tree, height = trees[rng.integers(len(trees))]
            scale = rng.uniform(20, 38)/height * (.68 if row else 1.)
            _instance(border, tree, (x, y, z-.45), rng.uniform(0, math.tau), scale)
            if row and rng.random() < .42:
                for j in range(3):
                    sx, sy = np.array([x, y]) + rng.normal(0., 3, 2) + [7., 1.]
                    rw.tuft(border, bud[(i//2) % 4], (sx, sy, data['ground'](sx, sy)+3.8),
                            (5.6, 4.5, 4.5), rng, 372)


def build(parent, data, corners):
    rng = np.random.default_rng(3400+int(data['code']))
    strips = aprons(data)
    corners = np.asarray(corners)[:, :2]
    rim, n, samples, support = board(parent, data, strips, corners, rng)
    tracks(parent, data, strips, rng)
    woods(parent, data, rim, n, corners, rng)
    return support
