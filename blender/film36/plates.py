"""Perspective colour and camera depth passes. Use a dedicated copy of AS35."""
from pathlib import Path
import os
import sys
import math
import traceback

here = Path(__file__).resolve().parent
sys.path[:0] = [str(here), str(here.parent/'ue_courses')]
import transfer as t
import unreal as ue

root, V, R = t.base, t.V, t.R
key = 'hanshin-outer-1600'


def dress(expected,*,season=None):
    import props
    t.exports = root/'props'
    props.install(root, t)
    if season is not None:
        from racefilm.daylight import palette
        if all(season[k]['leaf'] for k in ('zelkova','enkianthus')):
            t.textile(t.palette_image(palette(t.read(t.exports/'palette.json'),season)))
            return
    t.exports = root/'winter'
    dyes = t.read(t.exports/'palette.json')
    equipment_dyes = t.read(root/'props/palette.json')
    if [a['name'] for a in dyes[:len(equipment_dyes)]] != [a['name'] for a in equipment_dyes]:
        raise ValueError('Re-export the winter set after binding JF signage')
    if season is not None:
        dyes = palette(dyes,season)
    felt = t.textile(t.palette_image(dyes))
    models = {k:t.mesh(item) for k,item in t.read(t.exports/'winter.json').items()}
    count = 0
    for a in t.actors.get_all_level_actors():
        label = a.get_actor_label()
        if label.startswith('PS_SM_Zelkova_') and (season is None or not season['zelkova']['leaf']):
            group = ('Fan','Spire','Maple','Fan')[count%4]
        elif label.startswith('PS_SM_Garden_Hedge_Enkianthus') and (season is None or not season['enkianthus']['leaf']):
            group = 'TwigHedge'
        else:
            continue
        mesh = a.static_mesh_component
        def size(obj):
            box = obj.get_bounding_box()
            return box.max-box.min
        old, new = size(mesh.get_editor_property('static_mesh')), size(models[group])
        scl = a.get_actor_scale3d()
        mesh.set_static_mesh(models[group])
        mesh.set_material(0, felt)
        if group == 'TwigHedge':
            a.set_actor_scale3d(V(scl.x*old.x/new.x,scl.y*old.y/new.y,scl.z*old.z/new.z))
        else:
            a.set_actor_scale3d(scl*(old.z/new.z))
        count += 1
    t.note('winter',count)
    if (expected is not None and count != expected) or not count:
        raise ValueError(count)


def lens(f):
    x,z,y = f['eye']
    X,Z,Y = f['target']
    dx,dy,dz = X-x,Y-y,Z-z
    r = R(roll=0,pitch=math.degrees(math.atan2(dz, math.hypot(dx,dy))),
          yaw=math.degrees(math.atan2(dy,dx)))
    angle = math.degrees(2*math.atan(math.tan(math.radians(f['fov']/2))*16/9))
    return V(100*x,100*y,100*z),r,angle


def expose(rows, indices, actor, depth, *, destination=None, blockers=None):
    comp = actor.capture_component2d
    fmt = ue.TextureRenderTargetFormat
    lib = ue.RenderingLibrary
    target = lib.create_render_target2d(actor,16,16,fmt.RTF_RGBA16F if depth else fmt.RTF_RGBA8)
    if not depth:
        t.props(target,target_gamma=2.2)
    lib.resize_render_target2d(target,1920,1080)
    sources = ue.SceneCaptureSource
    t.props(comp,capture_every_frame=False,capture_on_movement=False, texture_target=target,
            projection_type=ue.CameraProjectionMode.PERSPECTIVE,
            capture_source=sources.SCS_SCENE_DEPTH if depth else sources.SCS_FINAL_COLOR_LDR,
            max_view_distance_override=220000.)
    if not depth:
        t.capture._post(comp,ue)
    dest = root if destination is None else destination
    folder, suffix = (dest/'depth','hdr') if depth else (dest/'plates','png')
    hidden = hanshin_blockers(rows) if blockers is None else blockers
    t.note('camera side', {k:len(v) for k,v in hidden.items()})
    previous = None
    try:
        for j,i in enumerate([indices[0]]+indices):
            if rows[i]['cut'] != previous:
                previous = rows[i]['cut']
                comp.clear_hidden_components()
                for blocker in hidden.get(previous,[]):
                    comp.hide_actor_components(blocker, False)
            if j == 1:
                ue.SystemLibrary.execute_console_command(actor,'Editor.AsyncAssetCompilationFinishAll')
            pos, rot, angle = lens(rows[i])
            actor.set_actor_location_and_rotation(pos,rot,False,True)
            t.props(comp, fov_angle=angle)
            comp.capture_scene()
            tmp = folder/f'wip_{i:04d}.{suffix}'
            lib.export_render_target(actor,target,folder.as_posix(),tmp.name)
            if not tmp.exists() or tmp.stat().st_size < 2048:
                raise RuntimeError(f'capture {tmp}')
            if j:
                tmp.replace(folder/f'{i:04d}.{suffix}')
                if j%10==0 or j==1 or j==len(indices):
                    t.note('depth' if depth else 'colour',i,j,len(indices))
    finally:
        lib.release_render_target2d(target)


def hanshin_blockers(rows):
    # Treat the set as a cutaway on shots photographed from the stands.
    # Keep all the far-side planting, markers and rails in the shot.
    hidden = {k:[] for k in (1,11,14,19)}
    path = {k:[(r['eye'][0],r['eye'][2]) for r in rows if r['cut']==k] for k in hidden}
    for a in t.actors.get_all_level_actors():
        label = a.get_actor_label()
        if label.startswith(('PS_SM_Stand_Hanshin_', 'PS_SM_Visitors_', 'PS_SM_Facilities_Hanshin_')):
            hidden[1].append(a)
        if label.startswith(('PS_SM_Zelkova_', 'PS_SM_PS_pine_', 'PS_SM_PS_broadleaf_')):
            p = a.get_actor_location()
            for k in (11,14,19):
                if any(math.hypot(p.x*.01-x,p.y*.01-y) < 26. for x,y in path[k]):
                    hidden[k].append(a)
    return hidden


def run():
    t.note('version',ue.SystemLibrary.get_engine_version(),t.mode)
    if not t.level.load_level(t.name_for(key)):
        raise RuntimeError(key)
    if t.mode=='install':
        dress(109)
    if t.mode in ('install','clearance'):
        import props
        props.clear_gate(root, t)
    objects = {a.get_actor_label():a for a in t.actors.get_all_level_actors()}
    if t.mode!='preview' and 'AS36_Gate_00' not in objects:
        raise ValueError('missing JF equipment')
    light = objects['Studio_Daylight']
    light.set_actor_rotation(R(roll=0,pitch=-10.94,yaw=39.400596), True)
    sun = light.get_component_by_class(ue.DirectionalLightComponent)
    sun.set_intensity(6.4)
    sun.set_light_color(t.C(1,.969,.947,1))
    t.props(sun,dynamic_shadow_distance_movable_light=53000.,dynamic_shadow_cascades=4,
            shadow_bias=.36, light_source_angle=8.)
    ue.SystemLibrary.execute_console_command(light,'Editor.AsyncAssetCompilationFinishAll')
    if t.mode in ('install','clearance'):
        if not t.level.save_current_level():
            raise ValueError('save')
        t.note('saved')
    rows = t.read(root/'frames.json')
    ix = [int(x) for x in os.environ.get('FILM36_FRAMES','').split()] or list(range(len(rows)))
    if not all(rows[i]['i']==i for i in ix):
        raise ValueError(ix)
    for depth in [True, False]:
        actor = t.actors.spawn_actor_from_class(ue.SceneCapture2D, V(), R(), transient=True)
        ue.SystemLibrary.execute_console_command(actor,'Editor.AsyncAssetCompilationFinishAll')
        expose(rows,ix,actor,depth)
        t.actors.destroy_actor(actor)
    t.note('END',len(ix))


if __name__ == '__main__':
    try:
        run()
    except Exception:
        t.note(traceback.format_exc())
        raise
    finally:
        t.log.close()
