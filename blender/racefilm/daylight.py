"""Set the approved studio's textiles, sun and cutaway actors for a race."""
from pathlib import Path
import math


def palette(dyes, season):
    """Keep material IDs and the textile noise; change the season's thread colours."""
    z = season['zelkova']
    h = season['enkianthus']
    a = season['azalea']
    for dye in dyes:
        name = dye['name']
        if name.startswith('Keyaki.'):
            dye['rgb'] = z['main'] if name.endswith('Moss') else z['patch']
        if name.startswith('Enkianthus.'):
            dye['rgb'] = h['main'] if name.endswith('Inner') else h['patch']
        if name.startswith('Azalea.') and not name.endswith('Moss'):
            dye['rgb'] = [u+(v-u)*a['bloom'] for u,v in zip(a['main'],dye['rgb'])]
    return dyes


def lighting(t, sun, settings):
    """Calibrate the Web look table to the cloudy studio's direct and diffuse fill."""
    table = t.read(Path(__file__).resolve().parents[1]/'weather_data/looks.json')
    look = table[settings['conditions']['weather']]
    # UE's daylight provides the studio's diffuse fill as well as the direct
    # light. Limit only the direct term to avoid blowing out pale felt.
    def gain(row):
        return .67*row['skyLight']+.33*row['sunLight']
    sun.set_intensity(6.4*gain(look)/gain(table['cloudy']))
    grey = look['grey']-table['cloudy']['grey']
    sun.set_light_color(t.C(1,.969+grey*.04,.947+grey*.08,1))
    t.props(sun, light_source_angle=8.+5.*(table['cloudy']['shadow']-look['shadow']))
    t.note('weather',settings['conditions'],'sun',settings['source_conditions']['sun'])


def blockers(rows, scene):
    by_cut = {}
    for r in rows:
        by_cut.setdefault(r['cut'],[]).append(r['eye'])
    hidden = {k:[] for k in by_cut}
    stand, = [a for k,a in scene.items() if k.startswith('PS_SM_Stand_')]
    p = stand.get_actor_location()
    box = stand.static_mesh_component.get_editor_property('static_mesh').get_bounding_box()
    half = .005*(box.max.x-box.min.x)*stand.get_actor_scale3d().x
    for label,actor in scene.items():
        if label.startswith(('PS_SM_Zelkova_','PS_SM_PS_pine_','PS_SM_PS_broadleaf_','PS_SM_Fuchu_')):
            at = actor.get_actor_location()
            for k,eyes in by_cut.items():
                if any(math.hypot(at.x*.01-x,at.y*.01-y)<26 for x,z,y in eyes):
                    hidden[k].append(actor)
        if label.startswith(('PS_SM_Stand_', 'PS_SM_Facilities_', 'PS_SM_Visitors_')):
            for k,eyes in by_cut.items():
                if any(abs(x-p.x*.01)<half+40 and y>p.y*.01-60 for x,z,y in eyes):
                    hidden[k].append(actor)
    return hidden
