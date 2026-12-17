"""Shoot the December Chukyo set, including the gate removal before the return lap."""
import math
import os
from pathlib import Path
import sys
import traceback

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from film36 import plates, props
from film36.plates import t, ue, root, R, V

job = t.read(root/'job.json') if os.environ.get('PADDOCK_RACEFILM')=='1' else None
KEY = job['course_key'] if job else 'chukyo-dirt-1800'


def align_gate(actor, equipment):
    """On this section of the home straight the ground rises by 0.123 m/m."""
    first,second = t.read(root/'work/route.json')[:2]
    dx,dy,dz = [second[i]-first[i] for i in (0,2,1)]
    tilt = math.atan2(dz,math.hypot(dx,dy))
    tr = equipment['items'][0]['transforms'][0]
    z,w = tr[5:7]
    s,c = math.sin(tilt/2),math.cos(tilt/2)
    # Apply the slope about the gate's transverse X axis, after the AO bake.
    rotation = ue.Quat(w*s,z*s,z*c,w*c).rotator()
    actor.set_actor_rotation(rotation,True)
    front = actor.get_actor_right_vector()
    # Gate +Y is tangent to the stall line; the first route step is
    # a secant, which need not coincide exactly on a curved chute.
    normal = [first[i+3]-first[i] for i in (0,2)]
    if job:
        side = 1 if job['left'] else -1
        if max(abs(front.x-side*normal[1]*math.cos(tilt)),
               abs(front.y+side*normal[0]*math.cos(tilt)),abs(front.z-math.sin(tilt)))>.0001:
            raise ValueError(('wrong gate tangent',front))
    elif max(abs(front.x-dx/math.hypot(dx,dy,dz)),
             abs(front.y-dy/math.hypot(dx,dy,dz)),abs(front.z-math.sin(tilt)))>.0001:
        raise ValueError(('wrong gate direction',front))
    t.note('local +Y follows track',front,'grade degrees',math.degrees(tilt))


def blockers(rows, scene):
    # Remove only objects close to the camera on the same side as the lens.
    path = {}
    for row in rows:
        path.setdefault(row['cut'],[]).append(row['eye'])
    hidden = {k:[] for k in path}
    for label,a in scene.items():
        if label.startswith(('PS_SM_Zelkova_', 'PS_SM_PS_pine_', 'PS_SM_PS_broadleaf_')):
            p = a.get_actor_location()
            for k,eyes in path.items():
                if any(math.hypot(p.x*.01-x,p.y*.01-y)<26. for x,z,y in eyes):
                    hidden[k].append(a)
        if label.startswith(('PS_SM_Stand_Chukyo_', 'PS_SM_Facilities_Chukyo_', 'PS_SM_Visitors_')):
            for k,eyes in path.items():
                if any(30<x<345 and y>174 for x,z,y in eyes):
                    hidden[k].append(a)
    return hidden


def main():
    t.note('Version',ue.SystemLibrary.get_engine_version(),t.mode)
    if t.ids!=[KEY] or not t.level.load_level(t.name_for(KEY)):
        raise RuntimeError(KEY)
    if Path(ue.Paths.convert_relative_path_to_full(ue.Paths.project_dir())).resolve()!=root/'Paddock':
        raise ValueError('Use the dedicated Chukyo shoot')
    t.exports = root/'props'
    equipment = t.read(t.exports/'equipment.json')
    ground = t.read(t.exports/'ground.json')
    clearance = t.read(t.exports/'clearance.json')
    settings = t.read(root/'inputs/settings.json')
    if (equipment['course']!=KEY or (not job and len(equipment['cards'])!=16)
            or job and (job['race_id']!=equipment['id']
                        or t.read(root/'inputs/race.json')['cards']!=equipment['cards'])):
        raise ValueError('Shot and equipment differ')
    if t.mode=='install':
        if job:
            plates.dress(None,season=settings['season'])
        else:
            plates.dress(107)
        props.clear_gate(root,t)
        t.exports = root/'props'
        t.mesh(equipment['closed'])
        t.field_material(ground['clear'],t.load('/Game/Textiles/M_Felt'))
    scene = {a.get_actor_label():a for a in t.actors.get_all_level_actors()}
    align_gate(scene['AS36_Gate_00'],equipment)
    light = scene['Studio_Daylight']
    x,z,y = settings['source_conditions']['sun']['web_xyz']
    angle = R(roll=0,pitch=-math.degrees(math.asin(z)),yaw=math.degrees(math.atan2(-y,-x)))
    light.set_actor_rotation(angle,True)
    sun = light.get_component_by_class(ue.DirectionalLightComponent)
    sun.set_intensity(6.4)
    sun.set_light_color(t.C(1,.969,.947,1))
    t.props(sun,dynamic_shadow_distance_movable_light=53000.,dynamic_shadow_cascades=4,
            shadow_bias=.36, light_source_angle=8.)
    if job:
        from racefilm import daylight
        daylight.lighting(t,sun,settings)
    ue.SystemLibrary.execute_console_command(light,'Editor.AsyncAssetCompilationFinishAll')
    if t.mode=='install' and not t.level.save_current_level():
        raise RuntimeError('save failed')
    intro = os.environ['PADDOCK_INTRO']=='1'
    if intro:
        # The open arches extend beyond the virtual tabletop when seen at
        # spectator level. Stand a linen backdrop behind the miniature for
        # these shots only, preserving the existing daylight on the track.
        centre = V(19000,30500,4800)
        if job:
            stand, = [a for k,a in scene.items() if k.startswith('PS_SM_Stand_')]
            p = stand.get_actor_location()
            centre = V(p.x,p.y+8000,p.z+4800)
        backdrop = t.actors.spawn_actor_from_class(ue.StaticMeshActor,centre,R(),transient=True)
        backdrop.set_actor_scale3d(V(770,1,230))
        cloth = backdrop.static_mesh_component
        cloth.set_static_mesh(t.load('/Engine/BasicShapes/Cube'))
        cloth.set_material(0,scene['Studio_Linen'].static_mesh_component.get_material(0))
        cloth.set_cast_shadow(False)
    dest = root/'intro-work' if intro else root
    rows = t.read(dest/'frames.json')
    for folder in ('plates','depth'):
        (dest/folder).mkdir(exist_ok=True)
    ix = [int(x) for x in os.environ.get('FILM36_FRAMES','').split()] or list(range(len(rows)))
    if not all(rows[i]['i']==i for i in ix):
        raise ValueError(ix)
    gate = scene['AS36_Gate_00'].static_mesh_component
    rail, = [a.static_mesh_component for label,a in scene.items()
             if label.startswith('PS_'+clearance['replaces']+'_')]
    def mesh(key):
        return t.load('/Game/CourseMeshes/'+key)
    if rail.get_editor_property('static_mesh').get_name()!=clearance['name']:
        raise ValueError('gate clearance')
    hidden = {} if intro else (daylight.blockers(rows,scene) if job else blockers(rows,scene))
    remove = 151
    if job and not intro:
        remove = next(row['i'] for row in rows if row['i']>36
                      and min(h['at'] for h in row['field'])>=180.)
    phases = [('stand',ix)] if intro else [('closed',[i for i in ix if i<36]),
                                           ('released',[i for i in ix if 36<=i<remove]),
                                           ('clear',[i for i in ix if i>=remove])]
    for phase,indices in phases:
        if not indices:
            continue
        if phase=='clear':
            gate.set_static_mesh(None)
            rail.set_static_mesh(mesh(clearance['replaces']))
            mat = t.load('/Game/Textiles/MI_Field_'+ground['clear'])
            for label,a in scene.items():
                if any(label.startswith('PS_'+name+'_') for name in ground['meshes']):
                    a.static_mesh_component.set_material(0,mat)
        else:
            item = equipment['closed'] if phase in ('stand','closed') else equipment['items'][0]
            gate.set_static_mesh(mesh(item['name']))
        t.note('phase',phase,indices[0],indices[-1])
        for depth in [True,False]:
            actor = t.actors.spawn_actor_from_class(ue.SceneCapture2D,V(),R(),transient=True)
            ue.SystemLibrary.execute_console_command(actor,'Editor.AsyncAssetCompilationFinishAll')
            plates.expose(rows,indices,actor,depth,destination=dest,blockers=hidden)
            t.actors.destroy_actor(actor)
    t.note('END',len(ix))


if __name__=='__main__':
    try:
        main()
    except Exception:
        t.note(traceback.format_exc())
        raise
    finally:
        t.log.close()
