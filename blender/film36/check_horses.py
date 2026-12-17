"""Check the AS36 and AS38 body poses without starting the renderer or opening UE.

blender -b --factory-startup --python-exit-code 1 -P blender/film36/check_horses.py -- \
    D:/PaddockTests/JF1600 D:/AS36/frames.json --out D:/AS36/horse-contacts.json \
    --evaluated 0 28 94 170 329 391 428 487 542 565

All poses use the linked base body, its own vertex groups and the transformations
from the horse pass. Optional --evaluated frames also use the actual subdivided
Geometry Nodes result read back from Blender. The test covers the solid body,
including its legs and muzzle. Loose fibres, silks and tack are excluded.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys

import bpy
from mathutils import Quaternion
from mathutils.bvhtree import BVHTree
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import horse as shot


def vertices(mesh):
    value = np.empty((len(mesh.vertices), 3), dtype=np.float32)
    mesh.vertices.foreach_get("co", value.ravel())
    return value.astype(np.float64)


class Shell:
    """Replay the five existing rotation weights around their own pivots."""
    def __init__(self, actor):
        mesh = actor.parts["horse_body"].data
        self.original = vertices(mesh)
        self.faces = [tuple(p.vertices) for p in mesh.polygons]
        self.rotations = []
        for i, name in enumerate(("head", "leg_HL", "leg_HR", "leg_FL", "leg_FR")):
            pivot = np.array(actor.parts["horse_" + name].location)
            weight = np.empty(len(self.original), dtype=np.float32)
            mesh.attributes[f"pose_{i}"].data.foreach_get("value", weight)
            indices = np.flatnonzero(weight)
            self.rotations.append((indices, pivot, weight[indices]))

    def points(self, actor, state):
        local = self.original.copy()
        angles = (state["nod"], *state["angles"])
        for angle, (indices, pivot, weight) in zip(angles, self.rotations, strict=True):
            theta = weight * angle
            x, _, z = (local[indices] - pivot).T
            local[indices, 0] = pivot[0] + x * np.cos(theta) - z * np.sin(theta)
            local[indices, 2] = pivot[2] + x * np.sin(theta) + z * np.cos(theta)
        return world(actor, local)


def world(actor, points):
    root = actor.root
    axes = np.array(root.rotation_quaternion.to_matrix()) * np.array(root.scale)
    return (points - np.array(actor.collection.instance_offset)) @ axes.T + np.array(root.location)


def intersections(points, axes, polygons):
    # A projected gap along any axis proves that the triangle sets are disjoint.
    # For remaining pairs test the actual 3D triangles, not a centre distance.
    low = np.array([p.min(axis=0) for p in points])
    high = np.array([p.max(axis=0) for p in points])
    separated = np.any(low[:, None, :] > high[None, :, :], axis=2)
    trees = {}
    pairs = []
    for i, j in zip(*np.nonzero(np.triu(~(separated | separated.T), 1))):
        a, b = points[i] @ axes[i], points[j] @ axes[i]
        if np.any(a.min(axis=0) > b.max(axis=0)) or np.any(b.min(axis=0) > a.max(axis=0)):
            continue
        for k in (i, j):
            if k not in trees:
                trees[k] = BVHTree.FromPolygons(points[k], polygons[k])
        hits = trees[i].overlap(trees[j])
        if hits:
            pairs.append([int(i + 1), int(j + 1), len(hits)])
    return pairs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("frames", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--evaluated", type=int, nargs="+")
    parser.add_argument("--reports", type=Path, help="Also compare each saved horse JSON to its pose")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    frames = shot.read(args.frames)
    race_id = shot.read(args.source / "work/complete-plan.json")["race"]["id"]
    sources = {"2026121309050411":list(range(0, 5641, 10)) + [5648],
               "2026120607040211":list(range(-360,1,10)) + [14]
                   + list(range(20,6341,10)) + list(range(6353,6584,10))}
    if [f["src"] for f in frames] != sources[race_id]:
        raise ValueError("Unexpected start or finish frame")
    evaluate = set(args.evaluated or ())
    if not evaluate.issubset(range(len(frames))):
        raise ValueError("Evaluated pose outside run")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    shoot = shot.Shoot(["horse@v1", "hooded@v1"])
    actors = shot.bind(args.source / "work", scene, shoot)
    shells = {n: Shell(actor) for n, actor in actors.items()}
    samples = shot.toe_samples(actors[1])
    report = {"frame_count": len(frames), "actor_count": len(actors),
              "base_vertices": [len(s.original) for s in shells.values()],
              "source_sha256": sha256(Path(shot.__file__).read_bytes()).hexdigest(),
              "frames_sha256": sha256(args.frames.read_bytes()).hexdigest(),
              "base_intersections": [], "evaluated": {}, "poses": []}
    measured = []
    widths = []
    for i, frame in enumerate(frames):
        if frame["i"] != i or [h["n"] for h in frame["field"]] != list(actors):
            raise ValueError(f"Frame or field order at {i}")
        tick_index = shot.stage(frame, frames[0]["src"] < 0)
        poses, surface, basis, feet = [], [], [], []
        for h in frame["field"]:
            n = h["n"]
            actor = actors[n]
            state = shot.pose(actor, h, samples, tick_index)
            poses.append(state)
            widths.append(state["squeeze"])
            x, y, z, w = h["q"]
            axes = np.array(Quaternion((w, x, -z, y)).normalized().to_matrix())
            body = shells[n].points(actor, state)
            basis.append(axes)
            surface.append(body)
            # In the supplied web data p is 20 mm above the contact plane.
            # The render seats the loaded hoof 3 mm into the felt.
            height = float(((body - shot.xyz(h["p"])) @ axes[:, 2]).min() + .020)
            expected = min(state["lift"])
            measured.append([height, abs(height - expected)])
            feet.append(height)
        if args.reports:
            saved = shot.read(args.reports / f"{i:04}.json")
            if saved != dict(i=i, src=frame["src"], field=poses):
                raise ValueError(f"Rendered pose report differs at {i}")
        pairs = intersections(surface, basis, [s.faces for s in shells.values()])
        report["base_intersections"].extend([i, *pair] for pair in pairs)
        report["poses"].append(dict(i=i, src=frame["src"], lowest_hoof_m=feet,
                                    width_factors=[p["squeeze"] for p in poses]))
        if i in evaluate:
            bpy.context.view_layer.update()
            graph = bpy.context.evaluated_depsgraph_get()
            meshes = [a.parts["horse_body"].evaluated_get(graph).data for a in actors.values()]
            refined = [world(a, vertices(m)) for a, m in zip(actors.values(), meshes, strict=True)]
            # The two variants share a shell and have the same subdivision settings.
            faces = {}
            polygons = []
            for actor, mesh in zip(actors.values(), meshes, strict=True):
                key = actor.root["model_key"]
                if key not in faces:
                    faces[key] = [tuple(p.vertices) for p in mesh.polygons]
                polygons.append(faces[key])
            cross = intersections(refined, basis, polygons)
            report["evaluated"][i] = dict(vertices=[len(p) for p in refined], intersections=cross)
            print(f"Evaluated {i} with {len(refined[0])} vertices per horse, crossings {cross}", flush=True)
        if i % 50 == 0:
            print(f"AS36 {i} / {len(frames)} checked", flush=True)

    depth, error = np.array(measured).T
    report["stats"] = dict(instances=len(measured), min_width=min(widths), max_width=max(widths),
                           min_height_m=float(depth.min()), max_height_m=float(depth.max()),
                           max_hoof_error_m=float(error.max()), rendered_reports=bool(args.reports))
    args.out.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    print(report["stats"])
    if (report["base_intersections"] or any(row["intersections"] for row in report["evaluated"].values())
            or not np.isfinite(measured).all() or error.max() > .00001 or depth.min() < -.00301):
        raise ValueError(f"Inspect horse contacts in {args.out}")
    print("Verified all poses and toe heights")


if __name__ == "__main__":
    main()
