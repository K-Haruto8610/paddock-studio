"""Link a verified course, or explicitly preview a new build, in a fresh Blender scene."""
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from math import isfinite
from pathlib import Path

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

from asset_library import _link, catalog

APPROVALS = Path(__file__).resolve().parent / "course_sets" / "approvals.json"


def _resolve(root, key):
    """Resolve an exact course ID or a standard GⅠ master ID, never a year-specific entry."""
    found = []
    for path in Path(root).resolve().glob("*/route.json"):
        data = catalog.read(path)
        if key == path.parent.name or any(key == race["id"] for race in data["races"]):
            found.append((path.parent, data))
    if len(found) != 1:
        raise ValueError(f"{key}: expected one course, found {len(found)}")
    folder, route = found[0]
    info = catalog.read(folder / "set.json")
    if not (folder.name == info["id"] == route["id"]
            and info["collection"] == "PS.course." + folder.name):
        raise ValueError(f"{folder}: inconsistent course identity")
    for filename, field in (("route.json", "route_sha256"), ("model.blend", "model_sha256")):
        if catalog.digest(folder / filename) != info[field]:
            raise ValueError(f"{folder}: changed {filename}")
    if route["step"] <= 0 or (len(route["route"]) - 1) * route["step"] != route["distance"]:
        raise ValueError(f"{folder}: incomplete path")
    return folder, info, route


def _check_approval(folder, info):
    """Bind the production link to the specific Blender model and its review pair."""
    ledger = catalog.read(APPROVALS)
    date.fromisoformat(ledger["date"])
    if ledger["renderer"] != catalog.RENDERER or not ledger["record"].strip():
        raise ValueError("missing Blender owner decision")
    recorded = ledger["courses"].get(folder.name)
    expected = {
        "set_sha256": catalog.digest(folder / "set.json"),
        "model_sha256": info["model_sha256"],
        "route_sha256": info["route_sha256"],
        "preview_sha256": catalog.digest(folder / "preview.jpg"),
        "start_sha256": catalog.digest(folder / "start.jpg"),
    }
    if not recorded or recorded != expected:
        raise ValueError(f"{folder}: course owner approval missing or stale")


def _check_libraries(model, info):
    """Nested links resolve against the course file, not the destination scene."""
    keys = set()
    for lib in bpy.data.libraries:
        if lib == model.library:
            continue
        path = Path(bpy.path.abspath(lib.filepath, library=lib.parent)).resolve()
        if lib.is_missing or not path.is_file():
            raise ValueError(f"missing linked library: {path}")
        if path.parent.parent.parent != catalog.LIBRARY or path.name != "model.blend":
            raise ValueError(f"expected a versioned asset from {catalog.LIBRARY}, got {path}")
        if path.parent.parent.name not in info["assets"]:
            raise ValueError(f"unlisted dependency: {path}")
        keys.add(path.parent.parent.name + "@" + path.parent.name)
    catalog.ready(catalog.LIBRARY, sorted(keys))
    for item in bpy.data.user_map():
        if item.library and item.is_missing:
            raise ValueError(f"missing linked data: {item.name_full}")
    return tuple(sorted(keys))


@dataclass(frozen=True)
class Course:
    collection: bpy.types.Collection
    source: bpy.types.Collection
    route: dict
    dependencies: tuple

    def sample(self, travel, lane=0):
        """Return position, horizontal heading and outward vectors in Blender metres.

        Interpolate the exported 2 m samples. Positive lanes go outwards on both
        left- and right-handed courses. The post is included in the valid range.
        """
        if not 0 <= travel <= self.route["distance"] or not isfinite(lane):
            raise ValueError("travel outside route or invalid lane")
        rows = self.route["route"]
        index = travel / self.route["step"]
        i = min(int(index), len(rows) - 2)
        x, y, z, nx, ny = (a + (b - a) * (index - i)
                           for a, b in zip(rows[i], rows[i + 1], strict=True))
        outward = Vector((nx, ny, 0)).normalized()
        forward = Vector((-outward.y, outward.x, 0))
        if not self.route["left"]:
            forward.negate()
        return Vector((x, y, z)) + lane * outward, forward, outward

    @cached_property
    def _road(self):
        # Lazily index the actual panel faces, without fibres, trees, signs or horses.
        surfaces = self.collection.children["Courses • racing surfaces"]
        vertices, faces = [], []
        for obj in surfaces.objects:
            if obj.type != 'MESH' or '.Strip.' not in obj.name:
                continue
            base = len(vertices)
            mesh = obj.data
            matrix = obj.matrix_world
            vertices.extend(matrix @ v.co for v in mesh.vertices)
            mesh.calc_loop_triangles()
            faces.extend(tuple(base + i for i in tri.vertices) for tri in mesh.loop_triangles)
        return BVHTree.FromPolygons(vertices, faces, all_triangles=True)

    def on_surface(self, travel, lane):
        """Sample the top ribbon for hoof contact without changing the XY race line."""
        pos, forward, outward = self.sample(travel, lane)
        hit, normal, _, _ = self._road.ray_cast((pos.x, pos.y, pos.z+100), (0, 0, -1))
        if hit is None:
            raise ValueError(f"position outside the course surface: {travel}m / lane {lane}m")
        pos.z = hit.z
        return pos, forward, outward, normal


def link_course(root, key, *, preview=False, exclude=()):
    """Load the course first, before race-specific assets; exclude direct children by name.

    No model generation, placement shifts, scene clearing, or automatic approval.
    """
    if type(preview) is not bool:
        raise TypeError("preview must be a boolean")
    if bpy.app.version[:2] != (5, 3):
        raise ValueError(f"expected {catalog.RENDERER}")
    if bpy.data.libraries:
        raise ValueError("link the course first in a fresh scene; reuse the returned Course")
    folder, info, route = _resolve(root, key)
    if not preview:
        _check_approval(folder, info)
    model = _link(folder, info["collection"])
    if (len(model.all_objects) != info["objects"] or model.get("id") != info["id"]
            or model.get("route_sha256") != info["route_sha256"]
            or model.get("master_ids") != ",".join(race["id"] for race in route["races"])):
        raise ValueError(f"{folder}: linked collection does not match the saved course")
    deps = _check_libraries(model, info)
    chosen = model
    if exclude:
        removed = set(exclude)
        missing = removed.difference(child.name for child in model.children)
        if missing:
            raise ValueError(f"unknown direct children: {sorted(missing)}")
        chosen = bpy.data.collections.new(model.name + (".Preview" if preview else ".Shoot"))
        for obj in model.objects:
            chosen.objects.link(obj)
        for child in model.children:
            if child.name not in removed:
                chosen.children.link(child)
        if not chosen.all_objects:
            raise ValueError("excluded the entire course")
    bpy.context.scene.collection.children.link(chosen)
    return Course(chosen, model, route, deps)
