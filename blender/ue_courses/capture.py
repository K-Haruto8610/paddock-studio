"""Exact orthographic review cameras for the Blender 5.3 to UE 5.9 course transfer.

The framing convention is defined in ../build_courses.py. Blender metres become
Unreal centimetres, with the Y axis negated. Both views have zero roll.

Standalone projection check in a disposable Blender process:
blender -b --factory-startup --python-exit-code 1 -P blender/ue_courses/capture.py -- ROOT
"""
from math import atan2, degrees, dist, hypot
from pathlib import Path
import json
import os
import struct


def _unit(p):
    s = hypot(*p)
    return tuple(x/s for x in p)


def _offset(p, v, d):
    return tuple(a + b*d for a, b in zip(p, v))


def _dot(p, q):
    return sum(x*y for x, y in zip(p, q))


def _axes(v):
    x, y, z = v
    right = _unit((-y, x, 0))
    up = (-z*right[1], z*right[0], hypot(x,y))
    return right, up, v


def _spec(label, target, direction, span, setback, width):
    pos = _offset(target, direction, setback)
    x, y, z = direction
    return dict(label=label, position_cm=[100*pos[0], -100*pos[1], 100*pos[2]],
                yaw=degrees(atan2(y, -x)), pitch=degrees(atan2(-z, hypot(x,y))),
                ortho_width_cm=span*100, far_cm=100*(setback+2*span),
                width=width, height=round(width/1.64))


def cameras(folder):
    """Rebuild AS34 framing offline and check the original route projections."""
    info, route, view = (json.loads((Path(folder)/name).read_text(encoding='utf8'))
                         for name in ('set.json', 'route.json', 'view.json'))
    if not (info['id'] == route['id'] == view['id'] == Path(folder).name):
        raise ValueError('mismatched camera input')
    axes = _axes(_unit((.15, 1., 1.16)))
    limits = []
    for axis in axes:
        coordinates = [_dot(p, axis) for p in info['frame']]
        limits.append((min(coordinates), max(coordinates)))
    mid = [(lo+hi)*.5 for lo, hi in limits]
    target = tuple(_dot(column, mid) for column in zip(*axes))
    sx, sy, _ = (hi-lo for lo, hi in limits)
    span = max(sx*1.065, sy*1.64*1.12)
    full = _spec('Overview', target, axes[2], span, 2*span, view['width'])
    lane = route['width']/2
    errors = []
    for row, expected in zip(route['route'][::5], view['path'], strict=True):
        x, y, z, u, v = row
        p = (x+lane*u, y+lane*v, z)
        pixel = ((.5+(_dot(p, axes[0])-mid[0])/span)*1000,
                 (.5/1.64-(_dot(p, axes[1])-mid[1])/span)*1000)
        errors.append(dist(pixel, expected)*view['width']/1000)
    full['max_projection_error_px'] = max(errors)
    if max(errors) > .1:
        raise ValueError(f'camera does not match AS34 projection: {max(errors)} px')

    x, y, z, u, v = route['route'][0]
    u, v = _unit((u,v))
    forward = (-v,u,0) if route['left'] else (v,-u,0)
    direction = _unit((forward[0]*.93-.48*u, forward[1]*.93-.48*v, .86))
    target = _offset((x+u*lane,y+v*lane,z), forward, 4)
    start = _spec('Start', target, direction, route['width']*1.98, 135, min(view['width'],1312))
    return full, start


def _set(obj, **values):
    for key, value in values.items():
        obj.set_editor_property(key, value)
    return obj


def _post(component, ue):
    pp = component.get_editor_property('post_process_settings')
    for key, value in {'auto_exposure_method':ue.AutoExposureMethod.AEM_MANUAL,
                       'auto_exposure_apply_physical_camera_exposure':False,
                       'auto_exposure_bias':float(os.environ.get('AS35_EV','0')),
                       'bloom_intensity':0., 'vignette_intensity':0.,
                       'motion_blur_amount':0.}.items():
        pp.set_editor_property('override_'+key, True)
        pp.set_editor_property(key, value)
    _set(component, post_process_settings=pp, post_process_blend_weight=1.)


def add_cameras(folder):
    """Place two persistent CameraActors. Save the level before render()."""
    import unreal as ue
    actors = ue.get_editor_subsystem(ue.EditorActorSubsystem)
    specs = cameras(folder)
    for spec in specs:
        label = 'AS35_'+spec['label']
        actor = actors.spawn_actor_from_class(ue.CameraActor, ue.Vector(*spec['position_cm']),
                    ue.Rotator(roll=0., yaw=spec['yaw'], pitch=spec['pitch']))
        actor.set_actor_label(label)
        c = actor.get_component_by_class(ue.CameraComponent)
        _set(c, projection_mode=ue.CameraProjectionMode.ORTHOGRAPHIC,
             ortho_width=spec['ortho_width_cm'], constrain_aspect_ratio=True,
             aspect_ratio=spec['width']/spec['height'], auto_calculate_ortho_planes=False,
             update_ortho_planes=False, ortho_near_clip_plane=0., ortho_far_clip_plane=spec['far_cm'])
        _post(c,ue)
    return specs


def render(cameras, out, key):
    """Blocking PNG readback, then dispose of the temporary target and capture."""
    import unreal as ue
    actors = ue.get_editor_subsystem(ue.EditorActorSubsystem)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    size = int(os.environ.get('AS35_SS','1'))
    if size not in (1,2,3):
        raise ValueError('AS35_SS must be 1, 2 or 3')
    for spec, suffix in zip(cameras, ('', '-start'), strict=True):
        path = out / (key+suffix+'.png')
        width, height = spec['width']*size, spec['height']*size
        capture = actors.spawn_actor_from_class(ue.SceneCapture2D, ue.Vector(*spec['position_cm']),
                  ue.Rotator(roll=0., yaw=spec['yaw'], pitch=spec['pitch']), transient=True)
        target = None
        try:
            # UE 5.9 AsyncCompilationHelpers registers this command for the
            # aggregate AssetCompilingManager (meshes, textures and shaders).
            ue.SystemLibrary.execute_console_command(capture, 'Editor.AsyncAssetCompilationFinishAll')
            component = capture.capture_component2d
            _set(component, capture_every_frame=False, capture_on_movement=False,
                 projection_type=ue.CameraProjectionMode.ORTHOGRAPHIC,
                 ortho_width=spec['ortho_width_cm'], auto_calculate_ortho_planes=False,
                 update_ortho_planes=False, max_view_distance_override=spec['far_cm'],
                 capture_source=ue.SceneCaptureSource.SCS_FINAL_COLOR_LDR)
            _post(component,ue)
            # An editor property edit on a >2048 texture triggers an interactive
            # size prompt. Configure gamma first and allocate the full target once.
            target = ue.RenderingLibrary.create_render_target2d(capture, 16, 16,
                                                                ue.TextureRenderTargetFormat.RTF_RGBA8)
            _set(target, target_gamma=2.2)
            ue.RenderingLibrary.resize_render_target2d(target, width, height)
            _set(component, texture_target=target)
            tmp = path.with_suffix('.writing.png')
            if suffix == '':
                # On a cold editor the first frame can sample the dye table
                # before residency. Block on a disposable readback just once
                # per level, before taking the image used in the comparison.
                component.capture_scene()
                ue.RenderingLibrary.export_render_target(capture, target, out.as_posix(), tmp.name)
                tmp.unlink()
                ue.SystemLibrary.execute_console_command(capture, 'Editor.AsyncAssetCompilationFinishAll')
            component.capture_scene()
            ue.RenderingLibrary.export_render_target(capture, target, out.as_posix(), tmp.name)
            with tmp.open('rb') as stream:
                header = stream.read(24)
            if header[:8] != b'\x89PNG\r\n\x1a\n' or struct.unpack('>II',header[16:24]) != (width,height):
                raise ValueError(f'incorrect PNG {tmp}')
            tmp.replace(path)
            ue.log(f'AS35 saved {path} {width}x{height}')
        finally:
            actors.destroy_actor(capture)
            if target:
                ue.RenderingLibrary.release_render_target2d(target)
    report = dict(id=key, cameras=cameras, scale=size, ev=float(os.environ.get('AS35_EV','0')))
    (out / (key+'-cameras.json')).write_text(json.dumps(report, indent=2)+'\n', encoding='utf8')
    return report


def check_views(root):
    """Compare computed parameters against actual AS34 cameras before UE render.

    The 5 x 3 grid spans the whole frame, exercising both projected axes and scale.
    This is a coordinate check. Pixel appearance is reviewed separately.
    """
    import sys
    from math import cos, radians, sin
    import bpy
    from bpy_extras.object_utils import world_to_camera_view
    from mathutils import Vector

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from build_courses import studio
    from course_link import Course

    errors = []
    for view in sorted(Path(root).glob('*/view.json')):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        folder = view.parent
        d, info = (json.loads((folder/name).read_text(encoding='utf8'))
                   for name in ('route.json', 'set.json'))
        scene = studio(info, 1640, 14, 'CPU')
        cam = scene.camera
        for spec in cameras(folder):
            if spec['label'] == 'Start':
                centre, forward, out = Course(None, None, d, None).sample(0, d['width']/2)
                direction = (forward*.93 - out*.48 + Vector((0, 0, .86))).normalized()
                cam.rotation_euler = direction.to_track_quat('Z', 'Y').to_euler()
                cam.location = centre + forward*4 + direction*135
                cam.data.ortho_scale = d['width']*1.98
                scene.render.resolution_x, scene.render.resolution_y = 1312, 800
                bpy.context.view_layer.update()
            rotation = cam.rotation_euler.to_matrix()
            pitch, yaw = radians(spec['pitch']), radians(spec['yaw'])
            right = Vector((-sin(yaw), cos(yaw), 0.))
            up = Vector((-sin(pitch)*cos(yaw), -sin(pitch)*sin(yaw), cos(pitch)))
            origin = Vector(spec['position_cm'])
            worst = 0.
            for u in (-.5, -.25, 0., .25, .5):
                for v in (-.3, 0., .3):
                    p = cam.location + rotation @ (Vector((u,v,-1.))*cam.data.ortho_scale)
                    ref = world_to_camera_view(scene, cam, p)
                    ray = Vector((p.x, -p.y, p.z))*100. - origin
                    ex = ray.dot(right)/spec['ortho_width_cm'] - (ref.x-.5)
                    ey = ray.dot(up)/spec['ortho_width_cm'] - (ref.y-.5)/1.64
                    worst = max(worst, hypot(ex,ey)*spec['width'])
            if worst > .1:
                raise ValueError(f"{view} {spec['label']}: {worst} pixel error")
            print(folder.name, spec['label'], 'max error (px)', worst)
            errors.append(worst)
    if len(errors) != 34:
        raise ValueError(f'expected 34 views, got {len(errors)}')
    print('CHECKED', len(errors), 'views, max projection error (px)', max(errors))


if __name__ == '__main__':
    import sys
    folder, = sys.argv[sys.argv.index('--')+1:]
    check_views(folder)
