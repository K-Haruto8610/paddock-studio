"""Stuffed solids and sewn outlines for the racecourse furniture.

Pattern space is 3D, converted to metres at the mesh/curve boundary.
The font supplies contours at build time only. All lettering is made of
actual separate strands. There are no billboard or image textures.
"""

from math import cos, sin, pi, tau, sqrt
from pathlib import Path

import bpy
import numpy as np
from mathutils.geometry import interpolate_bezier

from wool import _collection, _felt, _fibres, _link, _surface


def group(parent, label):
    col = bpy.data.collections.new(label)
    parent.children.link(col)
    return col


def rectangle(w, h, radius, segments=9):
    """Counter-clockwise contour in the front XZ plane."""
    half = np.array((w, h)) / 2
    r = min(radius, min(half) * .999)
    arcs = []
    for i, sign in enumerate(((1, 1), (-1, 1), (-1, -1), (1, -1))):
        a = (i + np.linspace(0, 1, segments)) * (pi / 2)
        arcs.append((half-r)*sign + r*np.stack((np.cos(a), np.sin(a)), axis=1))
    return np.vstack(arcs)


def front(xz, y):
    a = np.asarray(xz)
    return np.stack((a[..., 0], np.broadcast_to(y, a.shape[:-1]), a[..., 1]), axis=-1)


def resample(path, length, closed=True):
    a = np.asarray(path, float)
    if closed:
        a = np.vstack((a, a[0]))
    d = np.r_[0., np.cumsum(np.linalg.norm(np.diff(a, axis=0), axis=1))]
    n = max(1, round(d[-1] / length))
    s = np.linspace(0., d[-1], n+1)
    return np.stack([np.interp(s, d, v) for v in a.T], axis=1)


def glyph_contours(label, font_path):
    """Sample the actual Bezier strokes. Leave no font datablock in the file."""
    path = Path(font_path)
    if not path.is_file():
        raise FileNotFoundError(path)
    font = bpy.data.fonts.load(str(path))
    data = bpy.data.curves.new("Pattern", "FONT")
    data.font = font
    data.body = label
    ob = bpy.data.objects.new("Pattern", data)
    bpy.context.scene.collection.objects.link(ob)
    bpy.ops.object.select_all(action='DESELECT')
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.convert(target='CURVE')
    loops = []
    for spline in ob.data.splines:
        ring = list(spline.bezier_points)
        raw = [
            c[:] for p, q in zip(ring, ring[1:]+ring[:1])
            for c in interpolate_bezier(p.co, p.handle_right, q.handle_left, q.co, 7)[:-1]
        ]
        loops.append(np.asarray(raw)[:, :2])
    outline = ob.data
    bpy.data.objects.remove(ob, do_unlink=True)
    bpy.data.curves.remove(outline)
    bpy.data.fonts.remove(font)
    return loops


def satin(loops, pitch, height, lean, rng):
    """Parallel threads across an arbitrary contour with counters cut out.

    Each thread starts and ends inside the felt. Even-odd intersections
    split thread lengths at holes in each glyph.
    """
    matrix = np.array([[cos(lean), -sin(lean)], [sin(lean), cos(lean)]])
    loops = [p @ matrix for p in loops]
    left = np.vstack(loops)
    right = np.vstack([np.roll(p, -1, axis=0) for p in loops])
    ax, ay = left.T
    bx, by = right.T
    paths = []
    for q in np.arange(ay.min()+pitch*.5, ay.max(), pitch):
        mask = (ay > q) != (by > q)
        hits = np.sort(ax[mask] + (bx[mask] - ax[mask])*(q-ay[mask])/(by[mask]-ay[mask]))
        for begin, end in hits.reshape(-1, 2):
            paths.append((begin, end, q))
    x0, x1, offset = np.array(paths).T[..., None]
    t = np.linspace(0, 1, 13)
    u = (1 - np.cos(t*pi)) / 2
    a = x0 + (x1-x0) * u
    b = offset + rng.normal(0, .035*pitch, a.shape)
    arc = np.minimum(height, 1+np.sqrt(x1-x0)) * np.sin(t*pi)**.68
    y = -arc - rng.uniform(.28, 1.19, (len(x0), 1))
    y[:, (0, -1)] = pitch
    return front(np.stack((a, b), axis=-1) @ matrix.T, y)


class Fabric:
    def __init__(self, name, scale, seed):
        self.root = _collection(name)
        self.scale = scale
        self.rng = np.random.default_rng(seed)
        self.materials = {}
        self.shapes = {}

    def dye(self, name, rgb, thread=False):
        if name in self.materials:
            return self.materials[name]
        linear = tuple((int(rgb[i:i+2], 16)/255)**2.2 for i in (0, 2, 4))
        mat = _felt("Textile."+name, linear)
        bsdf = mat.node_tree.nodes["Principled BSDF"]
        for node in mat.node_tree.nodes:
            if node.type == 'TEX_NOISE':
                node.inputs['Scale'].default_value = (.29 if node.inputs['Scale'].default_value > 100 else .13)/self.scale
            if node.type == 'BUMP':
                node.inputs['Distance'].default_value = self.scale * 1.38
                node.inputs['Strength'].default_value = .58
            if node.type == 'VALTORGB':
                node.color_ramp.elements[0].color = (*(np.asarray(linear)*.57), 1.)
                node.color_ramp.elements[1].color = (*(np.asarray(linear)*1.19), 1.)
        bsdf.inputs['Sheen Weight'].default_value = .23 if thread else .12
        bsdf.inputs['Roughness'].default_value = .41 if thread else .92
        bsdf.inputs['Specular IOR Level'].default_value = .32 if thread else .12
        self.materials[name] = mat
        return mat

    def mesh(self, col, name, dye, xyz, faces, fuzz=0):
        me = bpy.data.meshes.new(name)
        me.from_pydata((np.asarray(xyz)*self.scale).tolist(), [], faces)
        me.update()
        for p in me.polygons:
            p.use_smooth = len(p.vertices) <= 4
        ob = _link(col, me, dye)
        if fuzz:
            # Sparse wisps, not a second opaque shell. Local coordinates
            # and a stable seed produce identical geometry on reload.
            roots, normals = _surface(me, self.rng, fuzz / self.scale**2)
            if len(roots):
                d = self.rng.normal(size=roots.shape)
                d -= (d*normals).sum(axis=1)[:, None]*normals
                t = self.rng.uniform(.35, 2.9, size=(len(d), 1))
                tip = (d*2.35 + normals)*t
                xyz = roots[:, None, :] / self.scale + np.stack((
                    -normals*.6, tip*.38 + normals*t, tip*.78 + normals*t*.6, tip
                ), axis=1)
                if col.get("removable"):
                    xyz[..., 2] = np.maximum(xyz[..., 2], me.vertices[0].co.z/self.scale)
                self.threads(col, name+".Nap", dye, xyz, (.42, .33, .19, .045))
        return ob

    def threads(self, col, name, mat, lines, radius):
        _fibres(col, name, mat, np.asarray(lines)*self.scale, np.asarray(radius)*self.scale)

    def hem(self, col, name, mat, seam, pitch, rad, normal=(0, -1, 0), closed=True):
        pts = resample(seam, pitch, closed)
        u = np.linspace(0, pi, 8)
        c = np.stack((pts[:-1], pts[1:]), axis=1).mean(axis=1)
        v = np.diff(pts, axis=0) * self.rng.uniform(.326, .407, (len(c), 1))
        shape = c[:, None] - np.cos(u)[None, :, None] * v[:, None]
        shape += (np.sin(u)*2.18-1.13)[:, None]*np.array(normal)*rad
        shape += self.rng.normal(scale=.10*rad, size=shape.shape)
        self.threads(col, name, mat, shape, rad*(.63+.37*np.sin(u)))

    def grid(self, col, name, mat, rings, fuzz, caps=True):
        rows = np.asarray(rings)
        n, m, dim = rows.shape
        idx = np.arange(n*m).reshape(n, m)
        nxt = np.roll(idx, -1, axis=1)
        quad = np.stack((idx[:-1], nxt[:-1], nxt[1:], idx[1:]), axis=-1)
        faces = quad.reshape(-1, 4).tolist()
        if caps:
            faces.extend([idx[0, ::-1].tolist(), idx[-1].tolist()])
        return self.mesh(col, name, mat, rows.reshape(-1, dim), faces, fuzz)

    def panel(self, col, name, mat, ctr, dims, radius, roll, fuzz=.024, plane='XZ', warp=None):
        """Cushion with separate corner and edge radii, not a beveled cube."""
        w, d, h = dims
        if plane == 'XY':
            d, h = h, d
        if plane == 'YZ':
            w, d = d, w
        bevel = min(roll, d*.48, radius*.9)
        rings = []
        for side in (1, -1):
            for a in np.linspace((1+side)*pi/4, (1-side)*pi/4, 6):
                inset = (1-cos(a))*bevel
                contour = rectangle(w-2*inset, h-2*inset, radius-inset)
                offset = side*(d/2-bevel+sin(a)*bevel)
                pts = front(contour, offset)
                if plane == 'XY':
                    pts = pts[:, [0, 2, 1]]*(1, 1, -1)
                elif plane == 'YZ':
                    pts = pts[:, [1, 0, 2]]*(-1, 1, 1)
                pts += ctr
                rings.append(warp(pts) if warp else pts)
        return self.grid(col, name, mat, rings, fuzz)

    def rod(self, col, name, mat, start, end, r, fuzz=.018, edge=None):
        p0, p1 = np.array(start, float), np.array(end, float)
        axis = p1-p0
        length = np.linalg.norm(axis)
        axis /= length
        side = np.cross(axis, (0, 0, 1) if abs(axis[2]) < .9 else (0, 1, 0))
        side /= np.linalg.norm(side)
        t = np.linspace(0., tau, 32, endpoint=False)[:, None]
        radial = side*np.cos(t) + np.cross(axis, side)*np.sin(t)
        edge = min(.83*r if edge is None else edge, .92*r, length*.45)
        rings = []
        for sign in (-1, 1):
            for a in np.linspace((1-sign)*pi/4, (1+sign)*pi/4, 6):
                c = (p0+p1)/2 + sign*axis*(length/2-edge+sin(a)*edge)
                rings.append(c+radial*(r-edge+cos(a)*edge))
        return self.grid(col, name, mat, rings, fuzz)

    def bead(self, col, name, mat, centre, radii, angle=0, fuzz=0):
        a = np.linspace(0, tau, 20, endpoint=False)
        b = np.linspace(-1.515, 1.515, 14)[:, None]
        x = np.cos(a)*np.cos(b)*radii[0]
        y = np.sin(a)*np.cos(b)*radii[1]
        z = np.sin(b)*radii[2] + x*0.
        xyz = np.stack((cos(angle)*x-sin(angle)*z, y, cos(angle)*z+sin(angle)*x), -1)
        return self.grid(col, name, mat, xyz+centre, fuzz)

    def yarn(self, col, name, mat, path, radius, closed=False):
        pts = np.asarray(path, float)
        if closed:
            pts = np.vstack((pts, pts[0]))
        self.threads(col, name, mat, pts[None], radius)

    def satin_label(self, col, mat, label, centre, width, height,
                    *, font, pitch, loft, angle=-.52, warp=None, back=False):
        if not label.strip():
            raise ValueError("An embroidered label requires text")
        key = (font, label)
        if key == ("arialbd.ttf", "1"):
            # Small base serif, as on the hand-cut first gate number.
            self.shapes[key] = [np.array([(0, 0), (46, 0), (46, 17), (34, 17),
                (34, 95), (18, 95), (14, 88), (0, 82), (0, 65), (15, 69),
                (15, 17), (0, 17)], dtype=float)]
        if key not in self.shapes:
            self.shapes[key] = glyph_contours(label, Path('C:/Windows/Fonts') / font)
        xy = self.shapes[key]
        all_xy = np.vstack(xy)
        size = np.ptp(all_xy, axis=0)
        origin = (all_xy.max(axis=0)+all_xy.min(axis=0))/2
        contours = [(piece-origin)*(width, height)/size for piece in xy]
        stitches = satin(contours, pitch, loft, angle, self.rng)
        if back:
            stitches *= (-1, -1, 1)
        stitches += centre
        self.threads(col, "Satin."+label, mat, warp(stitches) if warp else stitches, pitch*.72)
        ob = col.objects[-1]
        ob['text'] = label
        return ob
