"""Shoot a forecast with approved Cycles actors, one pose at a time.

blender -b --factory-startup --python-exit-code 1 -P blender/film36/horse.py -- \
    D:/PaddockTests/JF1600 D:/AS36/frames.json D:/AS36/horse-final --samples 6 --indices 0 270 565

All coordinates in pose reports use the saved web plan's Y-up metre system.
"""
import argparse
import json
import math
from pathlib import Path
import sys
import time

import bpy
from mathutils import Quaternion, Vector
import numpy as np

BLENDER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BLENDER))
sys.path.insert(0, str(BLENDER / "racefilm"))
sys.path.insert(0, str(BLENDER.parent / "scripts/video_polish"))
from asset_library import Shoot
from course_weather import Weather
from horse_data import check_artwork, coat_palette, numbers
from plush_actor import HorseActor
from racefilm.clock import RATE, RUNOUT, sources


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def xyz(p):
    return Vector((p[0], -p[2], p[1]))


def web(v):
    return [v.x, v.z, -v.y]


def configure(settings, samples, width):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    pref = bpy.context.preferences.addons["cycles"].preferences
    pref.compute_device_type = "OPTIX"
    pref.refresh_devices()
    for device in pref.devices:
        device.use = device.type == "OPTIX"
    if not any(d.use for d in pref.devices):
        raise RuntimeError("OptiX required for this shot")
    c, r = scene.cycles, scene.render
    c.device = "GPU"
    c.samples = samples
    c.use_adaptive_sampling = False
    c.use_denoising = True
    c.denoiser = "OPTIX"
    c.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    c.max_bounces, c.diffuse_bounces, c.glossy_bounces = 2, 1, 1
    c.transparent_max_bounces = 8
    c.sample_clamp_indirect = 2
    c.use_animated_seed = False
    r.use_persistent_data = True
    r.resolution_percentage = 100
    r.resolution_x, r.resolution_y = width, width * 9 // 16
    r.fps, r.fps_base = 12, 1
    r.film_transparent = True
    r.image_settings.file_format = "PNG"
    r.image_settings.color_mode = "RGBA"
    r.image_settings.color_depth = "8"
    r.image_settings.compression = 17
    r.use_compositing = r.use_sequencer = False
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "None"
    scene.view_settings.exposure = .51
    camera = bpy.data.objects.new("Field Camera", bpy.data.cameras.new("Tracking"))
    scene.collection.objects.link(camera)
    scene.camera = camera
    camera.data.sensor_fit = "VERTICAL"
    camera.data.sensor_height = 24
    direction = settings["source_conditions"]["sun"]["blender_xyz"]
    weather = Weather(scene, settings["conditions"]["weather"], sun_direction=direction)
    # A broad overhead source lifts individual strands while keeping the
    # directional race-day sun and its angle consistent with the field.
    fill = bpy.data.lights.new("Sky bounce", "SUN")
    fill.energy = 5.25
    fill.angle = 1.04
    fill.color = (1.0, .965, .90)
    fill.use_shadow = True
    lamp = bpy.data.objects.new(fill.name, fill)
    lamp.rotation_euler = Vector((-.48, -.28, .86)).to_track_quat("Z", "Y").to_euler()
    scene.collection.objects.link(lamp)
    return scene, Shoot(["horse@v1", "hooded@v1"], weather=weather)


def bind(work, scene, shoot):
    race = read(work / "complete-plan.json")["race"]
    horses = race["horses"]
    db = read(work / "db.json")
    cloth = read(work / "cloth.json")
    palette = read(work / "palette.json")
    coats = coat_palette()
    expected = numbers(horses)
    job_path = work.parent / "job.json"
    job = read(job_path) if job_path.exists() else None
    if job is not None and job['race_id'] != race['id']:
        raise ValueError('Horse projection does not match the selected race')
    actors = {}
    for horse, rec, art in zip(horses, db, cloth, strict=True):
        n = horse["number"]
        # The historical Hanshin report did not store the image hashes.
        if job is not None:
            check_artwork(work, horse, rec)
        if not (rec["n"] == n == art["n"] and horse["name"] == rec["name"]
                and horse["silkLabel"] == rec["silks"]
                and palette[str(n)] == coats[rec["db_coat"]]
                and (not horse["coatCode"] or horse["coatCode"] == rec["db_coat"])
                and horse["blinker"] == ("menko" in art)):
            raise ValueError((n, rec, art))
        key = "hooded@v1" if horse["blinker"] else "horse@v1"
        actors[n] = HorseActor(
            shoot, key, scene.collection, name=f'{n:02} {horse["name"]}',
            blinker=horse["blinker"], hood=("#" + art["menko"]) if "menko" in art else None,
            coat="#" + palette[str(n)], mane="#29272a",
            silks=work / f"cloth{n}.png", number=work / f"print{n}.png")
        actors[n].root.rotation_mode = 'QUATERNION'
        # The steeper starting panels need one extra percent of room as the
        # horse gathers. Keep the two historical productions unchanged.
        actors[n].gather = .01 if job is not None else 0.
    if list(actors) != expected:
        raise ValueError("Entry order changed")
    return actors


def check_timing(plan, frames):
    """A gate sequence includes the forecast finish and two seconds at 2x."""
    if frames[0]['src'] < 0:
        wanted = sources(plan['goal'])
        if ((plan['fps'], plan['speed'], plan['start']) != (RATE, 1, 0)
                or plan['end'] < plan['goal'] + 2 * RUNOUT):
            raise ValueError('The saved plan cannot cover the post-finish sequence')
    elif plan['race']['id'] == '2026121309050411' and plan['goal'] == 5648:
        # AS36 is also the original race-only segment of the approved AS37.
        wanted = [*range(0, 5641, 10), 5648]
    else:
        raise ValueError('Missing gate sequence')
    if [f['src'] for f in frames] != wanted:
        raise ValueError('Missing or reordered race poses')


# Determine the bottom of the actual rotating toe instead of treating it as a point.
PIVOTS = np.array([(-.82, .43, .95), (-.82, -.43, .95),
                   (.64, .43, .95), (.64, -.43, .95)])


def toe_samples(actor):
    mesh = actor.parts["horse_body"].data
    vertices = np.array([v.co[:] for v in mesh.vertices])
    return [vertices[(vertices[:, 2] < .3) & (np.linalg.norm(vertices[:, :2] - p[:2], axis=1) < .30)] - p
            for p in PIVOTS]


def room(field):
    # Preserve the centre line and shorten only the transverse fabric axis
    # when the neighbouring horse enters the yielding part of the hull.
    roots = np.array([h["p"] for h in field])[:, ::2]
    q = np.array([h["q"] for h in field])
    direction = np.column_stack((1 - 2*(q[:, 1]**2 + q[:, 2]**2), 2*(q[:, 0]*q[:, 2]-q[:, 1]*q[:, 3])))
    direction /= np.linalg.norm(direction, axis=1, keepdims=True)
    tangent = direction[:, None, :] + direction[None, :, :]
    tangent /= np.maximum(1e-9, np.linalg.norm(tangent, axis=2, keepdims=True))
    delta = roots[:, None, :] - roots[None, :, :]
    dx = np.abs((delta * tangent).sum(axis=2))
    dy = np.abs(delta[:, :, 0] * tangent[:, :, 1] - delta[:, :, 1] * tangent[:, :, 0])
    span = np.interp(dx, [0., .65, 1., 1.45, 1.75, 2.1, 2.32, 2.72],
                     [1.228, 1.211, 1.189, 1.134, 1.058, .964, .820, 0.])
    squeeze = np.where((dx >= 2.72) | (np.eye(len(field)) == 1), 1., dy / np.maximum(span, 1e-6))
    for actor, factor in zip(field, squeeze.min(axis=1), strict=True):
        actor["_width"] = float(min(1., factor))


def stage(frame, has_queue):
    """Keep the shoulders inside the side bars on the first stride."""
    room(frame['field'])
    if has_queue and frame["src"] == 0:
        for h in frame['field']:
            h["_width"] = min(h["_width"], .95)
    return frame["src"] // 10 if frame["src"] < 0 else frame["i"]


def pose(actor, h, samples, index):
    n, k = h["n"], h["k"]
    # The web stride is the clock. Linger at landing and at full suspension,
    # and move quickly through the return. Each actor has its own phase.
    raw = h["phase"] + (.61803398875 * n) % 1
    phase = raw - .050 * math.sin(4 * math.pi * (raw - .37))
    phi = phase * math.tau
    load = max(0., math.cos(phi - .20 * math.tau))**6 + max(0., math.cos(phi - .56 * math.tau))**6
    air = max(0., math.cos(phi - .87 * math.tau))**3
    a = phi - np.array([.2, .3, .52, .62]) * math.tau
    angles = np.array([-.07, -.07, .07, .07]) - (.64 + .07*k) * np.tanh((2.15 + .73*np.cos(a)) * np.sin(a))
    nod = -(0.11 + .082*k) * math.cos(phi - (.19 + .13*k)*math.tau) - .20*k
    pitch = (.092 + .022*k) * math.cos(phi - 1.23) - .048*k
    roll = .043 * math.sin(phi - .17) + .006*math.sin(1.091*index + n*3.95)
    height = 1. + .024 * air - (.057 + .012*k) * load
    if index < 0:
        # The gate is still closed. Four planted feet, small independent
        # breaths and nods, then the body gathers over the hocks to launch.
        t = index / 12
        breath = math.sin((3.1+.05*n)*t+2.32*n)
        ready = max(0., 1. + 2*t)**2
        air = 0.
        angles = np.array([-.05,-.05,.05,.05])
        pitch = .008*breath - .018*ready
        roll = .004*math.sin(4.5*t+n)
        height = 1. + .009*breath - .059*ready
        nod = .035 + .072*math.sin((5.+.09*n)*t + 1.8*n) - .112*ready
    actor.pose(nod=nod, legs=angles)
    width = height ** -.5
    scale = np.array((width, width * h["_width"], height)) * .68
    # Shorten the crouched plush in its stall so that its muzzle stays
    # behind the closed grille. The forecast anchor and heading stay fixed.
    if index < 0:
        scale[0] *= .94 - actor.gather * ready
    rock = Quaternion((0, 1, 0), -pitch) @ Quaternion((1, 0, 0), roll)
    lean = np.array(rock.to_matrix()) * scale
    tips = []
    for p, cloud, angle in zip(PIVOTS, samples, angles, strict=True):
        turn = np.array(Quaternion((0, 1, 0), -angle).to_matrix())
        points = cloud @ turn.T + p
        tips.append(points[(points @ lean[2]).argmin()])
    tip_z = np.array(tips) @ lean[2]
    hop = (.146 + .036*k) * air
    correction = hop - min(tip_z) - .023
    up = Vector((0, 0, correction))
    q = h["q"]
    facing = Quaternion((q[3], q[0], -q[2], q[1])).normalized()
    origin = xyz(h["p"])
    actor.root.location = origin
    actor.root.rotation_quaternion = facing @ rock
    actor.root.scale = scale
    # The replay anchor stays fixed. Only the body moves relative to its root.
    actor.collection.instance_offset = -(np.linalg.solve(lean, up))
    neck = Vector((.55, 0., 1.6))
    def point(v):
        local = Vector(lean @ np.array(v)) + up
        return web(origin + facing @ local)

    def face(v):
        return point(Quaternion((0, 1, 0), -nod) @ (Vector(v) - neck) + neck)
    return dict(n=n, p=h["p"], q=q, k=k, phase=h["phase"], posePhase=phase,
                squeeze=h["_width"], nod=nod, angles=angles.tolist(), body=point((-.10, 0., 1.24)),
                haunch=point((-.80, 0., 1.26)), head=face((1.19, 0., 2.14)),
                nose=face((2., 0., 1.72)), legs=[point(v) for v in PIVOTS],
                feet=[point(v) for v in tips], lift=(tip_z + correction + .02).tolist())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("frames", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--indices", type=int, nargs="+")
    parser.add_argument("--samples", type=int, required=True)
    parser.add_argument("--width", type=int, default=1920)
    parser.add_argument("--pose-only", action="store_true")
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    start = time.monotonic()
    frames = read(args.frames)
    args.output.mkdir(exist_ok=True, parents=True)
    scene, shoot = configure(read(args.source / "inputs/settings.json"), args.samples, args.width)
    camera = scene.camera
    actors = bind(args.source / "work", scene, shoot)
    samples = toe_samples(next(iter(actors.values())))
    print("AS36 loaded", len(actors), round(time.monotonic() - start, 3), flush=True)
    for i in args.indices if args.indices else range(len(frames)):
        tick = time.monotonic()
        f = frames[i]
        if i != f["i"] or [h["n"] for h in f["field"]] != list(actors):
            raise ValueError(i)
        camera.location = xyz(f["eye"])
        camera.data.lens = 12 / math.tan(math.radians(f["fov"] / 2))
        camera.rotation_euler = (xyz(f["target"]) - camera.location).to_track_quat("-Z", "Y").to_euler()
        camera.data.dof.use_dof = False
        tick_index = stage(f, frames[0]["src"] < 0)
        field = [pose(actors[h["n"]], h, samples, tick_index) for h in f["field"]]
        report = args.output / f"{i:04}.json"
        report.write_text(json.dumps(dict(i=i, src=f["src"], field=field)), encoding="utf8")
        if not args.pose_only:
            path = args.output / f"{i:04}.png"
            scene.render.filepath = str(path)
            bpy.ops.render.render(write_still=True)
        print("AS36 frame", i, round(time.monotonic() - tick, 3),
              round(time.monotonic() - start, 3), flush=True)


if __name__ == "__main__":
    main()
