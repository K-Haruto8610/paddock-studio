"""Reusable rail runs, replaceable start assembly and embroidered distance markers.

The local frame is x = Web x, y = -Web z, z = Web height, in metres.
Rails are clipped against actual ribbons, not circles fitted to the course.
"""
from math import atan2, ceil, pi, tau
from pathlib import Path
import sys

import bpy
from mathutils.kdtree import KDTree
import numpy as np

HERE = Path(__file__).resolve().parent
for folder in (HERE / "library_src", HERE.parent / "scripts" / "video_polish"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import asset_catalog as catalog
from course_ground import aprons
from trackside import distance_signs_for_race
from trackside_fabric import Fabric


def _group(parent, name):
    sub = bpy.data.collections.new(name)
    parent.children.link(sub)
    return sub


def _object(parent, name, mesh=None):
    item = bpy.data.objects.new(name, mesh)
    parent.objects.link(item)
    return item


def _anchor(parent, name, row, lane, left, *, face_start=False):
    x, y, z, u, v = row
    empty = _object(parent, name)
    empty.location = (x + u * lane, y + v * lane, z)
    # Boards run parallel to the rail. The gate opens along local -Y.
    angle = atan2(v, u) + (pi / 2 if left else -pi / 2)
    empty.rotation_euler.z = angle + (pi / 2 if face_start else 0.)
    empty["lane_m"] = lane
    return empty


def _instance(parent, anchor, collection, x_offset):
    inst = _object(parent, collection.name)
    inst.instance_type = "COLLECTION"
    inst.instance_collection = collection
    inst.parent = anchor
    inst.location.x = x_offset
    return inst


def _gate(parent, data):
    # Use four unnumbered copies of the detachable four-bay v1 unit in the
    # study. Keep the origin on the start plane, irrespective of gate width.
    card = catalog.ready(catalog.LIBRARY, ["start_gate@v1"])["start_gate@v1"]
    path = catalog.LIBRARY / "start_gate" / "v1" / "model.blend"
    with bpy.data.libraries.load(str(path), link=False) as (_, dest):
        dest.collections = [card["collection"]]
    module, = dest.collections
    for owner in (module, *module.children_recursive):
        for part in tuple(owner.children):
            if part.name.startswith(("DisplayBase", "Bib.")):
                owner.children.unlink(part)
        for key in ("horse_no", "frame_no"):
            if key in owner:
                del owner[key]
    module.name = "Gate.Study.Module"
    module.asset_clear()
    parent = _group(parent, "Start.Gate.Study")
    root = _anchor(parent, "Start.Gate", data["route"][0], data["width"] / 2,
                   data["left"], face_start=True)
    root["preview_only"] = True
    root["replace_with"] = "start_gate@v1"
    root["course_width_m"] = data["width"]
    root["outward_local_x"] = -1 if data["left"] else 1
    pitch = 7.34  # includes two tyres at either end of the module
    for i in range(4):
        inst = _instance(parent, root, module, 0.)
        scale = min(1., (data["width"] - 1.2) / (4 * pitch))
        inst.location.x = (i - 1.5) * pitch * scale
        inst.scale.x = scale


def _at_remaining(track, metres):
    points = np.asarray(track["points"])
    idx = -metres / track["lap"] * len(points)
    a = int(np.floor(idx))
    row = points[a] + (idx - a) * (points[a + 1] - points[a])
    row[3:] /= np.linalg.norm(row[3:])
    return row


def _markers(parent, data):
    parent = _group(parent, "Course.Markers")
    # The distance variant of 12 supplies the current start sign and the
    # actual sewn templates for markers 2 and 4. Reuse their bodies.
    parts = distance_signs_for_race(data["distance"])
    bpy.context.scene.collection.children.unlink(parts)
    groups = {c.name.split(".")[0] if c.name.startswith("Start") else c.name: c
              for c in parts.children}
    sign = _anchor(parent, "Start.Sign", data["route"][0], data["width"] + 5., data["left"])
    sign["distance_m"] = data["distance"]
    if "ground" in data:
        sign.location.z = data["ground"](*sign.location.xy)
    _instance(parent, sign, groups["Start"], -345 * .0069)
    track = data["tracks"][data["kind"]]
    cloth = Fabric("Marker.Stitch", .0069, 202612)
    bpy.context.scene.collection.children.unlink(cloth.root)
    body = groups["Distance.4"]
    ink = next(o.data.materials[0] for o in body.objects if o.get("text") == "4")
    fleet = np.array(data["route"])
    half = data["width"] * .5
    centre = fleet[:, :2] + half * fleet[:, 3:]
    for m in range(200, ceil(track["lap"]), 200):
        at = _at_remaining(track, m)
        # The opening outer leg at Nakayama overlaps a portion of the inner
        # course. Keep the final-lap station but set its post back far enough
        # to clear *both* passages of the field.
        lane = -1.6
        while np.min(np.linalg.norm(centre - (at[:2] + lane * at[3:]), axis=1)) < half + 1.4:
            lane -= .5
            if lane < -data["width"] * 2:
                raise ValueError(f'{data["id"]}: no clear position for {m} m marker')
        root = _anchor(parent, f"Remaining.{m}m", at, lane, data["left"])
        if "ground" in data:
            root.location.z = data["ground"](*root.location.xy)
        root["remaining_m"] = m
        n = str(m // 100)
        if m <= 400:
            pole = groups["Distance." + n]
        else:
            pole = bpy.data.collections.new("Distance." + n)
            for ob in body.objects:
                if not ob.get("text"):
                    pole.objects.link(ob)
            for side in (-1, 1):
                cloth.satin_label(pole, ink, n, (-105, side * 45, 657),
                                  118 if len(n) == 1 else 164, 145,
                                  font="arialbd.ttf", pitch=1.68, loft=7., back=side > 0)
        _instance(parent, root, pole, (480 if m == 200 else 105) * .0069)


def _finish(parent, data, ivory):
    width = data["width"]
    row = np.array(data["route"][-1])
    u, v = row[3:]
    points = [row[:3] + (u * lane - v * d, v * lane + u * d, .075)
              for lane, d in ((0, -.35), (width, -.35), (width, .35), (0, .35))]
    mesh = bpy.data.meshes.new("Finish.Ribbon")
    mesh.from_pydata(points, [], [(0, 1, 2, 3)])
    mesh.materials.append(ivory)
    ob = _object(parent, mesh.name, mesh)
    ob["distance_m"] = data["distance"]


class _Ribbon:
    """Index the horizontal centre of a road strip for clipping rails."""
    def __init__(self, name, points, width):
        self.name = name
        self.samples = np.asarray(points)
        self.width = width
        self.closed = name != "start"
        self.center = self.samples[:, :2] + self.samples[:, 3:] * (self.width / 2)
        self.tree = KDTree(len(self.center))
        for i, (x, y) in enumerate(self.center):
            self.tree.insert((x, y, 0.), i)
        self.tree.balance()

    def outside(self, xy, tolerance):
        # The nearest sample is at most half a step away along a ribbon.
        # Use its transverse projection only, not that tangential residual.
        idx = np.array([self.tree.find((x, y, 0.))[1] for x, y in xy])
        delta = xy - self.center[idx]
        spread = np.abs((delta * self.samples[idx, 3:]).sum(axis=1))
        keep = spread > self.width / 2 + tolerance
        if not self.closed:
            for end, neighbour in ((0, 1), (len(self.center) - 1, -2)):
                away = self.center[end] - self.center[neighbour]
                keep |= (idx == end) & (delta @ away > 0)
        return keep


def _tubes(parent, name, mat, rings, segments, smooth=True):
    sides = rings.shape[1]
    faces = np.arange(rings.shape[0] * sides).reshape(-1, sides)
    a, b = (faces[chain] for chain in segments)
    quads = np.stack((a, np.roll(a, -1, 1), np.roll(b, -1, 1), b), axis=-1)
    start, end = set(segments[0]), set(segments[1])
    polygons = quads.reshape((-1, 4)).tolist()
    polygons.extend(faces[n, ::-1].tolist() for n in sorted(start - end))
    polygons.extend(faces[n].tolist() for n in sorted(end - start))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(rings.reshape((-1, 3)).tolist(), [], polygons, shade_flat=not smooth)
    mesh.materials.append(mat)
    mesh.update()
    return _object(parent, name, mesh)


def _rail(parent, data, roads, index, outer, ivory, jade):
    ribbon = roads[index]
    name = ribbon.name + (".Outside" if outer else ".Inside")
    row = ribbon.samples
    coords, out = row[:, :3].copy(), row[:, 3:]
    if outer:
        coords[:, :2] += out * ribbon.width
    keep = np.ones(len(row), dtype=bool)
    for i, other in enumerate(roads):
        if i != index:
            # Shared straight sections belong only to the higher-priority
            # ribbon. Both rails stop before they would cross another course.
            keep &= other.outside(coords[:, :2], .45 if i < index else -.45)
    valid = keep & np.roll(keep, -1)
    if not ribbon.closed:
        valid[-1] = False
    # Remove isolated slivers where digitised outlines nearly coincide.
    valid &= np.roll(valid, -1) | np.roll(valid, 1)
    a = np.flatnonzero(valid)
    if not len(a):
        return
    b = (a + 1) % len(row)
    centre = coords.copy()
    centre[:, 2] += 1.1
    # Local ring basis is (left of travel, up). Keep the same winding on
    # right-handed and left-handed tracks.
    normal = np.column_stack((out, np.zeros(len(out)))) * (-1 if data["left"] else 1)
    phi = np.arange(12) * tau / 12
    wrap = normal[:, None] * np.cos(phi)[None, :, None]
    wrap[:, :, 2] += np.sin(phi)
    tube = _tubes(parent, "Rail." + name, ivory, centre[:, None] + .218 * wrap, (a, b))
    tube["source"] = "rail@v1"
    tube["segments"] = len(a)

    # Support the ends of every open run. The stem leans in from a foot
    # half a metre clear of the running surface, as on the 8 m v1 repeat.
    endpoints = np.logical_xor(valid, np.roll(valid, 1))
    every = np.arange(len(row)) % 4 == 0
    selected = endpoints | (every & valid)
    p = coords[selected]
    foot = p.copy()
    foot[:, :2] += out[selected] * (.55 if outer else -.55)
    foot[:, 2] -= .28
    if "ground" in data:
        floor = data["ground"](*foot[:, :2].T)
        foot[:, 2] = np.minimum(foot[:, 2], floor - .12)
    top = p + (0., 0., 1.06)
    axis = top - foot
    axis /= np.linalg.norm(axis, axis=1)[:, None]
    horiz = np.column_stack((out[selected, 1], -out[selected, 0], np.zeros(len(p))))
    angle = np.arange(8) * tau / 8
    shape = (horiz[:, None] * np.cos(angle)[None, :, None]
             + np.cross(axis, horiz)[:, None] * np.sin(angle)[None, :, None])
    levels = np.stack((foot, top), axis=1)
    poles = levels[:, :, None] + shape[:, None] * .11
    lo = np.arange(len(p)) * 2
    ob = _tubes(parent, "Supports." + name, jade, poles.reshape((-1, 8, 3)), (lo, lo+1))
    ob["count"] = len(lo)


def build(parent, data):
    """Build a single set in an otherwise fresh scene, without race data."""
    railset = _group(parent, "Course.Rails")
    cards = catalog.ready(catalog.LIBRARY, ["rail@v1"])
    src = catalog.LIBRARY / "rail" / "v1" / "model.blend"
    with bpy.data.libraries.load(str(src), link=False) as (_, dest):
        dest.materials = ["Rail.Ivory", "Rail.Jade"]
    ivory, jade = dest.materials
    railset["pitch_m"] = cards["rail@v1"]["pitch_m"]
    # Clip against the actual pocket including its apron behind the gate.
    roads = [_Ribbon(*strip) for strip in aprons(data)]
    for index in range(len(roads)):
        for outer in (False, True):
            _rail(railset, data, roads, index, outer, ivory, jade)
    _finish(parent, data, ivory)
    _gate(parent, data)
    _markers(parent, data)
