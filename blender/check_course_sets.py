"""Re-open the saved courses in fresh Blender 5.3 scenes and probe their racing surfaces.

blender -b --factory-startup --python-exit-code 1 -P blender/check_course_sets.py -- \
    --root ../work/AS34-courses [tokyo-turf-1600 ...]

The default inventory is the entire standard G1 calendar. --trial is only for
the initial studies made before the replaceable equipment was split out.
"""
import argparse
from collections import Counter
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from course_link import link_course, catalog
from race_setup import MASTER, ROOT


def require(test, message):
    if not test:
        raise ValueError(message)


def instance(obj):
    require(obj.instance_type == 'COLLECTION' and obj.instance_collection
            and obj.instance_collection.all_objects, f"missing instance: {obj.name}")
    return obj.instance_collection


def anchors(course, trial):
    """Check the actual linked transforms; do not reconstruct the scene."""
    data = course.route
    root = course.collection
    objects = {o.name: o for o in root.all_objects}
    groups = {c.name: c for c in root.children}
    venue = data["slug"].title()
    for name in ("Courses • racing surfaces", "Field • stitched binding",
                 "Orchard • replace by season", "Course.Rails", "Course.Markers",
                 "Start.Gate.Study", "Facilities." + venue):
        require(groups[name].all_objects, f"empty {name}")
    instance(objects["Stand." + venue])
    require(any(o.name.startswith("Crowd.") for o in objects.values()), "missing spectators")
    if not trial:
        tags = Counter(o["replace_with"] for o in groups["Course.Equipment"].objects
                       if "replace_with" in o)
        require(tags == {"finish_post@v1": 1, "infield_board@v1": 1, "banners@v1": 4},
                f"equipment: {tags}")
    board = instance(objects["LED"])
    label = ("ダ" if data["kind"] == "dirt" else "芝") + f' {data["distance"]}m'
    require(board["display"].startswith(label + " / "), "board differs from route")
    instance(objects["Finish.Post"])
    require(len([o for o in objects.values() if o.name.startswith("Banners")
                 and o.instance_collection]) == 4, "missing banners")

    width, distance = data["width"], data["distance"]
    start, forward, outward = course.sample(0, width / 2)
    gate = objects["Start.Gate"]
    require((gate.matrix_world.translation - start).length < .001, "gate not on start plane")
    face = gate.matrix_world.to_3x3() @ Vector((0., -1., 0.))
    require(face.dot(forward) > .99999, "gate faces the wrong way")
    require(gate.get("preview_only") and gate.get("replace_with") == "start_gate@v1"
            and gate["outward_local_x"] == (-1 if data["left"] else 1), "gate options")
    require(len(gate.children) == 4, "missing gate modules")
    for module in gate.children:
        require(not any(o.get("text") for o in instance(module).all_objects),
                "gate study still contains race numbers")
    sign = objects["Start.Sign"]
    require(any(o.get("text") == f"START {distance}m"
                for o in instance(sign.children[0]).objects), "start sign differs from race")
    sign_xy = (start + outward * (width / 2 + 5.)).xy
    require((sign.matrix_world.translation.xy - sign_xy).length < .001, "start sign position")
    lap = data["tracks"][data["kind"]]["lap"]
    markers = [o for o in objects.values() if "remaining_m" in o]
    require(sorted(o["remaining_m"] for o in markers) == list(range(200, math.ceil(lap), 200)),
            "missing or duplicate distance markers")
    for marker in markers:
        numbers = [o.get("text") for o in instance(marker.children[0]).objects if o.get("text")]
        require(numbers == [str(marker["remaining_m"] // 100)] * 2, f"two faces: {marker.name}")
    finish, _, outward = course.sample(distance, width / 2)
    ribbon = objects["Finish.Ribbon"]
    corners = [ribbon.matrix_world @ v.co for v in ribbon.data.vertices]
    centre = sum(corners, Vector()) / len(corners)
    require((centre.xy - finish.xy).length < .001 and ribbon["distance_m"] == distance
            and all(abs(abs((p - centre).dot(outward)) - width / 2) < .001 for p in corners),
            "finish ribbon differs from route")
    post_xy = objects["Finish.Post"].matrix_world.translation.xy
    require((post_xy - (finish - outward * (width / 2 + 3.)).xy).length < .001, "finish post")
    rails = groups["Course.Rails"].objects
    for side in (".Inside", ".Outside"):
        require(any(o.name.endswith(side) and o.get("segments", 0) > 0 for o in rails),
                "no rail " + side)
    return groups["Courses • racing surfaces"]


def running_mesh(group, route):
    """One BVH of the actual strip triangles, so a crossing reads the top surface."""
    points, triangles, keys = [], [], []
    for obj in group.objects:
        if obj.type != "MESH" or ".Strip." not in obj.name:
            continue
        mesh = obj.data
        keys.append(obj.name.split(".Strip.")[0])
        mesh.calc_loop_triangles()
        xyz = np.empty((len(mesh.vertices), 3), dtype=np.float32)
        tris = np.empty((len(mesh.loop_triangles), 3), dtype=np.int32)
        mesh.vertices.foreach_get("co", xyz.ravel())
        mesh.loop_triangles.foreach_get("vertices", tris.ravel())
        matrix = np.asarray(obj.matrix_world)
        xyz = xyz @ matrix[:3, :3].T + matrix[:3, 3]
        require(np.isfinite(xyz).all() and len(tris), f"invalid mesh {obj.name}")
        triangles.extend((tris + len(points)).tolist())
        points.extend(xyz.tolist())
    strips = set(route["tracks"])
    if route["chute"]:
        strips.add("start")
    require(Counter(keys) == dict.fromkeys(strips, 5), f"ribbons: {Counter(keys)}")
    return BVHTree.FromPolygons(points, triangles, all_triangles=True)


def probe(course, group):
    data = course.route
    step, width = data["step"], data["width"]
    require(step == 2, "unexpected sampling pitch")
    road = np.asarray(data["route"])
    require(np.isfinite(road).all(), "non-finite route")
    require(np.allclose(np.linalg.norm(road[:, 3:], axis=1), 1.), "outward not normalised")
    heading = road[:-1, [4, 3]] * ([-1, 1] if data["left"] else [1, -1])
    require(np.all((heading * np.diff(road[:, :2], axis=0)).sum(axis=1) > 0.),
            "route direction reverses")
    surface = running_mesh(group, data)
    origin_z = float(np.max(road[:, 2])) + 100.
    # app/raceLayout.ts START_INSIDE = 1.1 * 0.68. Both edge probes use
    # that offset. The third column runs down the longitudinal centre.
    edge = 1.1 * .68
    samples = np.full((len(road), 3), np.nan)
    for i in range(len(road)):
        for j, lane in enumerate((edge, width / 2, width - edge)):
            p, _, _ = course.sample(i * step, lane)
            q, _, _, _ = surface.ray_cast((p.x, p.y, origin_z), (0., 0., -1.))
            if q is not None:
                samples[i, j] = q.z
    miss = np.argwhere(~np.isfinite(samples))
    require(not len(miss), f"uncovered probes: {len(miss)}, first (travel m, column) "
            + str([(int(i) * step, int(j)) for i, j in miss[:5]]))
    errors = samples - road[:, 2, None]
    for index in (0, len(road)//2, len(road)-1, int(np.abs(errors[:, 1]).argmax())):
        pos, _, _, normal = course.on_surface(index * step, width / 2)
        require(abs(pos.z - samples[index, 1]) < .002 and normal.z > 0.,
                f"contact height or normal at {index * step}m")
    # Report actual residuals along each lane independently of the course
    # gradient. 0.52 m is the underlay setback in course_ground.Field.
    jumps = np.diff(errors, axis=0)
    peak = np.max(np.abs(errors), axis=0)
    fmt = lambda nums: "/".join(f"{value:.4f}" for value in nums)
    print(f'{data["id"]}: {len(course.dependencies)} dependencies, {samples.size} probes, '
          f'holes=0 max|dz|={fmt(peak)}m max|change(dz)|={fmt(np.max(abs(jumps), axis=0))}m',
          flush=True)
    for label, values in (("dz", errors), ("change(dz)", jumps)):
        large = np.argwhere(np.abs(values) > .52)
        if len(large):
            i, j = np.unravel_index(np.abs(values).argmax(), values.shape)
            print(f'  REVIEW {label}: {len(large)} probes beyond 0.52m, largest '
                  f'{values[i,j]:+.4f}m at {i * step}m, column={j}', flush=True)
    return samples.size


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--trial", action="store_true")
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    ids = args.ids or sorted(p.parent.name for p in args.root.glob("*/route.json"))
    require(ids and len(ids) == len(set(ids)), "empty or duplicate course list")
    complete = not args.ids and not args.trial
    if complete:
        require(len(ids) == 17, f"expected 17 courses, found {len(ids)}")
    count = 0
    races = []
    for key in ids:
        print("Checking", key, flush=True)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        course = link_course(args.root, key, preview=True)
        bpy.context.view_layer.update()
        group = anchors(course, args.trial)
        count += probe(course, group)
        races.extend(r["id"] for r in course.route["races"])
        del group, course
    if complete:
        master = catalog.read(ROOT / MASTER)["races"]
        require(len(master) == 24 and Counter(races) == Counter(r["id"] for r in master),
                "unexpected G1 coverage")
    print(f"LINKED {len(ids)} courses, {len(races)} races, {count} surface probes", flush=True)


if __name__ == "__main__":
    main()
