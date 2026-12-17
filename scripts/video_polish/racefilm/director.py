"""Build a shot list from the actual pace changes. Run via Blender after source.mjs."""
import json
from pathlib import Path
import sys

import numpy as np

BASE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(BASE / 'scripts/video_polish'))
from check_framing import check
from film36.direction_check import digest, project, require, save
from film38.director import UP, axis, read, seat, unit
from racefilm.clock import GATE, HOLD, INTRO, RATE, RUNOUT, START, sources


# FOV, starting and ending (azimuth from tangent, elevation, distance, screen x, y).
# Mirror only the rig, not the rendered horse or lettering.
RIGS = {
    '待機': (24, (14, 20, 57, 960, 519), (5, 18, 46, 960, 485)),
    '発走': (24, (5, 18, 46, 960, 485), (23, 29, 54, 960, 420)),
    '俯瞰': (23, (76, 56, 85, 1325, 449), (62, 44, 78, 1290, 425)),
    '先行': (19, (42, 28, 44, 1160, 538), (24, 24, 47, 1100, 489)),
    '並走': (17, (85, 18, 26, 1130, 442), (97, 16, 25, 1100, 451)),
    '追走': (22, (110, 46, 74, 1380, 357), (94, 40, 70, 1370, 338)),
    '正面': (18, (14, 22, 46, 1040, 572), (27, 25, 44, 1100, 560)),
    '接戦': (19, (74, 37, 40, 1060, 424), (90, 29, 34, 1090, 427)),
    '先頭交代': (19, (61, 45, 44, 1040, 425), (87, 37, 38, 1100, 410)),
    '決勝線': (21, (94, 34, 62, 1230, 555), (103, 36, 59, 1340, 538)),
    '通過後': (21, (109, 46, 74, 1330, 380), (98, 51, 86, 1390, 374)),
}


def order(frame):
    return sorted(frame['field'], key=lambda h: (-h['at'], h['n']))


def edit(frames, finish):
    """Reserve the finish and protect overtakes from cuts; one rig per scene."""
    first = [order(f)[0]['n'] for f in frames]
    changes = [i for i in range(GATE+2, finish+1) if first[i] != first[i-1]]
    lo, hi = GATE + 18, finish - 14
    # Choose a regular cadence in output time and move cuts off the passing beat.
    bounds = [0, GATE, lo]
    n = max(1, round((hi-lo)/28))
    for k in range(1, n):
        centre = round(lo + (hi-lo)*k/n)
        choices = range(centre-6, centre+7)
        def cost(i):
            return abs(centre-i) + 4*sum(max(0, 7-abs(i-j)) for j in changes)
        bounds.append(min(choices, key=cost))
    bounds.extend([hi, finish+7, len(frames)])
    cycle = ['俯瞰', '先行', '並走', '追走', '正面', '接戦']
    for k, (a,b) in enumerate(zip(bounds,bounds[1:])):
        middle = order(frames[(a+b)//2])
        passes = [j for j in changes if a<=j<b]
        if k < 2:
            name = ['待機','発走'][k]
        elif a >= hi:
            name = '決勝線' if a < finish else '通過後'
        else:
            name = '先頭交代' if passes else cycle[(k-2) % len(cycle)]
        focus = [middle[0]['n']]
        if passes:
            focus = list(dict.fromkeys([first[passes[0]-1], *(first[i] for i in passes)]))
        elif name == '接戦' and middle[0]['at']-middle[1]['at']<8:
            focus.append(middle[1]['n'])
        yield dict(start=a, stop=b, kind=name, numbers=focus if k>=2 else [],
                   changes=passes, cut=100+k)


def bounds_for(frame):
    field = frame['field']
    p = np.array([h['p'] for h in field])
    tangent = np.array([axis(h) for h in field])
    side = np.cross(tangent, UP)
    # Include a margin for the nose, feet, tail and fabric. Alpha is tested again at delivery.
    profile = [(-1.65,.88),(-1.2,-.08),(1.2,-.08),(1.63,.73),(1.44,1.82),(.60,2.19)]
    return np.stack([p+tangent*x+UP*y+side*z for x,y in profile for z in (-.57,.57)],axis=1)


def camera(f, shot, left, t, scale, lift):
    fov, a, b = RIGS[shot['kind']]
    t = .6*t+.4*t*t*(3-2*t)
    az, el, dist, x, y = np.array(a)*(1-t)+np.array(b)*t
    if not left:
        az, x = -az, 1920-x
    dist *= scale
    az, el = np.radians([az, el])
    group = [h for h in f['field'] if not shot['numbers'] or h['n'] in shot['numbers']]
    aim = np.mean([h['p'] for h in group], axis=0) + UP*(.93 if shot['numbers'] else 1.4)
    path = unit(np.mean([axis(h) for h in group], axis=0))
    sight = -(np.cos(el)*(np.cos(az)*path+np.sin(az)*np.cross(path,UP))+np.sin(el)*UP)
    right = unit(np.cross(sight, UP))
    down = np.cross(sight, right)
    target = aim - ((x-960)*right + (y-lift-540)*down)*dist*np.tan(np.radians(fov/2))/540
    f.update(eye=(target-sight*dist).tolist(),target=target.tolist(),
             cut=shot['cut'],focus=float(dist),fov=fov)


def fits(f, hull, shot, post):
    try:
        px = project(f, hull)
        if post is not None:
            arch = project(f,post)
            if np.any(arch<18) or np.any(arch>=[1902,1062]):
                return False
    except ValueError:
        return False
    low, high = px.min(axis=1), px.max(axis=1)
    featured = {order(f)[0]['n'], *shot['numbers']}
    for h, a, b in zip(f['field'],low,high,strict=True):
        if f['i']<=GATE or h['n'] in featured or shot['kind']=='通過後':
            if np.any(a<12) or np.any(b>=[1908,1068]):
                return False
        if f['i']>=GATE and a[0]<1905 and b[0]>1326 and a[1]<1066 and b[1]>798:
            return False
    return True


def direct(frames, goal, left, finish_rail, zoom=None):
    finish = next(f['i'] for f in frames if f['src']==goal)
    shots = list(edit(frames,finish))
    zoom = zoom or {}
    known = {s['kind'] for s in shots} | {str(s['cut']) for s in shots}
    require(not set(zoom)-known and all(np.isfinite(v) and v>0 for v in zoom.values()),
            'Invalid camera adjustment',zoom,sorted(known))
    # The post is on the inside of the rail. Its actual mesh is checked at installation.
    post = np.array(finish_rail[:3]) + np.array([[0,0,0],[0,11,0]])
    for shot in shots:
        group = frames[shot['start']:shot['stop']]
        hulls = [bounds_for(f) for f in group]
        factor = zoom.get(str(shot['cut']), zoom.get(shot['kind'], 1.))
        # Establish a safe reference for the whole take before applying any zoom.
        def place(scale,lift):
            for j,(f,hull) in enumerate(zip(group,hulls,strict=True)):
                camera(f,shot,left,j/(len(group)-1),scale,lift)
                if not fits(f, hull, shot, post if f['i']==finish else None):
                    return False
            return True

        for scale, lift in [(1,0),(1,85),(1.15,110),(1.35,120),(1.7,110),(2.1,120),(2.8,120),(4,130)]:
            if place(scale,lift):
                break
        else:
            raise ValueError(('Reframe this shot',shot))
        if factor!=1:
            # A failed adjustment must never turn a push-in into a pull-back.
            for amount in (1,.75,.5,.25,.125):
                achieved=1+(factor-1)*amount
                if place(scale/achieved,lift):
                    break
            else:
                raise ValueError(('Zoom clips the subject or overlaps the inset',shot['cut'],factor))
        else:
            achieved=1.
        shot.update(scale=scale/achieved,lift=lift,requested_zoom=factor,applied_zoom=achieved)
    return shots


def project_track(frames, count):
    live = []
    for i in range(GATE,len(frames)):
        f = frames[i]
        points = project(f, [h['p'] for h in f['field']])
        number = order(f)[0]['n']
        slot = next(j+1 for j,h in enumerate(f['field']) if h['n']==number)
        end = (frames[i+1]['src']+1)//2 if i+1<len(frames) else count-START
        require(len(live)==(f['src']+1)//2,'Timeline discontinuity',i)
        row = dict(src=f['src'],leader=slot,number=number,xy=points.round(6).tolist())
        live.extend(dict(row,k=k) for k in range(len(live),end))
    require(not check(live,1920,1080,count-START),'Off-screen leader')
    return live


def make_frames(plan, web):
    race, goal = plan['race'], plan['goal']
    nums = [h['number'] for h in race['horses']]
    require(plan['speed']==1 and plan['fps']==RATE and plan['start']==0 and
            len(web)==plan['end']+1 and plan['end']>=goal+2*RUNOUT,'Missing samples')
    require(1<len(set(nums))==len(nums)<=18,'Invalid starting field')
    crossings = {}
    for j,row in enumerate(web):
        require([h['n'] for h in row['field']]==nums and abs(row['seconds']-j/RATE)<1e-7,
                'Source order or clock',j)
        for h in row['field']:
            if h['at']>=race['distance']:
                crossings.setdefault(h['n'],j)
    require(set(crossings)==set(nums) and min(crossings.values())==goal,'Crossings',crossings)
    result = []
    for i,j in enumerate(sources(goal)):
        row = web[max(j,0)]
        result.append(dict(row,i=i,src=j,field=[dict(h) for h in row['field']]))
    return result,crossings


def prepare(root):
    sys.path.insert(0,str(BASE/'blender'))
    from course_link import link_course
    job = read(root/'job.json')
    course_key = job['course_key']
    course = link_course(Path(job['sets']), course_key)
    route = read(Path(job['sets'])/course_key/'route.json')
    work = root/'work'
    plan = read(work/'complete-plan.json')
    race,goal = plan['race'],plan['goal']
    require(job['race_id']==race['id'] and job['variant']==plan['variant'] and
            job['left']==route['left'] and route['distance']==race['distance'],'Wrong race/course')
    points = np.array(read(work/'route.json'))
    path = points[:4*race['distance']+1:round(route['step']*4),[0,2,1]]*[1,-1,1]
    require(np.allclose(path,np.array(route['route'])[:,:3],atol=1e-5,rtol=0),'Course alignment')
    web = read(work/'web.json')
    frames,crossings = make_frames(plan,web)
    seat(course,frames)
    for row in frames:
        src=web[max(0,row['src'])]
        for h,g in zip(row['field'],src['field'],strict=True):
            require(h['p'][::2]==g['p'][::2],'Horizontal motion changed',h['n'])
    changes=root/'camera.json'
    shots = direct(frames,goal,route['left'],points[4*race['distance']],
                   read(changes) if changes.exists() else {})
    count = START+(goal+1)//2+RUNOUT
    live = project_track(frames,count)
    for path,data in ((root/'frames.json',frames),(root/'composition.json',live)):
        raw = json.dumps(data,separators=(',',':'),allow_nan=False).encode('utf-8')
        if path.exists() and raw!=path.read_bytes():
            raise ValueError(f'Use a new shoot folder for different cameras: {path}')
        path.write_bytes(raw)
    files = ['job.json','inputs/race.json','inputs/entries.json','inputs/forecast.json',
             'work/complete-plan.json','work/web.json','work/route.json',
             'inputs/settings.json','frames.json','composition.json']
    if changes.exists():
        files.append('camera.json')
    report = dict(race_id=race['id'],course_key=course_key,variant=plan['variant'],
                  frame_count=count,launch=START,finish=count-RUNOUT,pose_count=len(frames),
                  intro_poses=INTRO,frames_sha256=digest(root/'frames.json'),crossings=crossings,
                  sources={name:digest(root/name) for name in files},shots=shots)
    save(root/'direction.json',report)
    print(race['name'],plan['variant'],len(shots),'shots',len(frames),'poses',count,'frames')


if __name__=='__main__':
    prepare(Path(sys.argv[sys.argv.index('--')+1]).resolve())
