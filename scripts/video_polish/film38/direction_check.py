"""Check the Chukyo edit, the gate and chase clocks, projection and cast.

python -B scripts/video_polish/film38/direction_check.py D:/AS38 ../work/AS34-courses
"""
import argparse
from itertools import groupby, product
import json
from pathlib import Path
import sys

import numpy as np

BASE = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(BASE / 'scripts/video_polish'))
from check_framing import check
from film36.direction_check import digest, leader, project, require, save
from film38.director import COURSE, GOAL, ORDER, RACE, SHOTS, START, UP, axis, clock, read

INTRO = 300
LAUNCH = INTRO + START*5
CROSS = LAUNCH + (GOAL+1)//2
END = CROSS + 120


def pts(src):
    return LAUNCH + (src+1)//2


def arch(root,frames):
    # The entire transformed post must fit when number 10 first crosses.
    # The bound includes the side sign as well as the crown of the arch.
    post, = [m for m in read(root/'props/equipment.json')['items'] if m['role']=='Post']
    transform, = post['transforms']
    x,z,y,qx,qy,q,w,s,t,u = transform
    require(qx==qy==0,'expected upright post')
    c,b = 1-2*q*q,2*q*w
    box = np.array([[(x+a*s*c-d*t*b)*.01,(y+e*u)*.01,(z+a*s*b+d*t*c)*.01]
                    for a,d,e in product(*zip(post['lo'],post['hi'],strict=True))])
    pose, = [row for row in frames if row['src']==GOAL]
    screen = project(pose,box)
    require(np.all(screen>=0) and np.all(screen<[1920,1080]),'arch clipped at finish')
    return [screen.min(axis=0).tolist(),screen.max(axis=0).tolist()]


def projections(root, frames):
    rows, live, extent, over = [], [], [], []
    for i, f in enumerate(frames):
        field = f['field']
        p = np.array([h['p'] for h in field])
        xy = project(f,p)
        first = leader(field)
        row = dict(k=i,src=f['src'],leader=first,xy=xy.round(6).tolist())
        rows.append(row)
        if i >= START:
            start = pts(f['src'])
            stop = pts(frames[i+1]['src']) if i+1<len(frames) else END
            require(start==LAUNCH+len(live),'edit gap',i)
            live.extend(dict(row,k=k-LAUNCH) for k in range(start,stop))

        # Construct a conservative tapered occupancy guide in Web metres. The
        # rendered alpha remains the final check for tail, mane and clothing.
        tangent = np.array([axis(h) for h in field])
        side = np.cross(tangent,UP)
        profile = [(-1.5,.85),(-1.15,.05),(-.96,0.),(1.03,0.),(1.50,.73),(1.30,1.72),(.62,2.05)]
        hull = np.stack([p+tangent*x+UP*y+side*z for x,y in profile for z in (-.5,.5)],axis=1)
        px = project(f,hull)
        x,y = px[...,0],px[...,1]
        exposed = (x.min(axis=1)>=0)&(x.max(axis=1)<1920)&(y.min(axis=1)>=0)&(y.max(axis=1)<1080)
        require(exposed[first-1],'lead horse clipped',i)
        if i<=START:
            require(exposed.all(),'starting stalls cropped',i)
        if f['cut']==121:
            require(exposed[9] and exposed[12],'duel cropped',i)
        wipe = (x.max(axis=1)>1336)&(x.min(axis=1)<1896)&(y.max(axis=1)>808)&(y.min(axis=1)<1056)
        if i>=START and wipe.any():
            over.append([i,(np.flatnonzero(wipe)+1).tolist()])
        extent.append(px[first-1])
    require(not over,'overlap with inset',over[:5])
    require(len(live)==3297 and live[-1]['src']==6583,'chase')
    require([r['src'] for r in live[:11]]==[0]*7+[14]*3+[20],'opening hold')
    require(all(live[i]['src']==6340 for i in range(3170,3177))
            and all(live[i]['src']==6353 for i in range(3177,3182)),'finish hold')
    for path,sample,count in [('composition-695.json',rows,695),('composition.json',live,3297)]:
        require(not check(sample,1920,1080,count),'anchor outside',path)
        (root/path).write_text(json.dumps(sample,separators=(',',':'))+'\n',encoding='utf8')
    ext = np.array(extent)
    return dict(leader_anchor_outside=0,guide_over_wipe=over,
                finish_post_bounds_xy=arch(root,frames),
                overall_leader_guide_min_xy=ext.min((0,1)).tolist(),
                overall_leader_guide_max_xy=ext.max((0,1)).tolist(),
                composition_start=LAUNCH,composition_frames=len(live),
                note='足元の基準点と馬体の外形近似。実際の毛先や馬具を含む画素は別途確認。')


def verify(root,sets,frames,plan):
    require(plan['race']['id']==RACE and plan['variant']=='モデル予想' and
            plan['plan']['mode']=='forecast' and plan['plan']['source']=='pace','forecast')
    require([plan[k] for k in ('goal','end','start','speed','fps')]==[6353,6593,0,1,60],'timing')
    work = root/'work'
    web = read(work/'web.json')
    route = read(sets/COURSE/'route.json')
    points = np.asarray(read(work/'route.json'))
    require(route['left'] and route['distance']==1800 and len(points)>=7473,'track')
    error = np.max(np.abs(np.asarray(route['route'])[:,:3] - points[:7201:8,[0,2,1]]*[1,-1,1]))
    require(error<1e-6,'different route',error)
    crossings,changes = {},[]
    require(len(web)==6594 and len(frames)==695,'frame count')
    for j,row in enumerate(web):
        field = row['field']
        require([h['n'] for h in field]==ORDER and abs(row['seconds']-j/60)<1e-7,'source',j)
        if j:
            a,b = leader(web[j-1]['field']),leader(field)
            if a!=b:
                changes.append([j,a,b])
        for h in field:
            if h['at']>=1800:
                crossings.setdefault(h['n'],j)
    require(set(crossings)==set(ORDER) and min(crossings.values())==GOAL,'finish line')
    dy = []
    seen = []
    for i,(src,f) in enumerate(zip(clock(),frames,strict=True)):
        old = web[max(src,0)]
        require(f['i']==i and f['src']==src and
                all(f[k]==old[k] for k in ('seconds','travel')),'source pose',i)
        for h,g in zip(f['field'],old['field'],strict=True):
            require(h['p'][::2]==g['p'][::2] and all(h[k]==g[k] for k in g if k!='p'),
                    'position/phase',i,h['n'])
            dy.append(h['p'][1]-g['p'][1])
        if i:
            a,b = leader(frames[i-1]['field']),leader(f['field'])
            if a!=b:
                seen.append([src,a,b])
    for (a,u,v),(b,x,y) in zip(changes,seen,strict=True):
        require(b==next(j for j in clock() if j>=a) and (u,v)==(x,y),'lead changes',changes,seen)
    require((pts(6340),pts(6353),pts(6583),END)==(3650,3657,3772,3777),'time codes')
    return dict(web_frames=len(web),pose_count=len(frames),checked_positions=len(dy),
                max_abs_horizontal_delta_m=0,delta_vertical_m=[min(dy),max(dy)],
                route_samples=901,max_route_component_error_m=float(error),
                first_crossing_source_by_number=crossings,source_lead_changes=changes,
                sampled_lead_changes=seen,first_finish_source=GOAL,last_finish_source=max(crossings.values()),
                intro_frames=INTRO,waiting_frames=180,launch_output=LAUNCH,
                finish_output=CROSS,output_count=END,chase_frames=END-CROSS,
                **projections(root,frames))


def shot_list(root,frames):
    intro = read(root/'intro-work/frames.json')
    require([r['i'] for r in intro]==list(range(60)) and
            [r['subject'] for r in intro]==['stand']*30+['led']*30,'opening')
    shots = []
    for start,label in [(0,'中京メインスタンド'),(30,'開催別電光掲示板')]:
        shots.append(dict(phase='venue',output=[start*5,(start+30)*5],event=label,
                          cameras='intro-work/frames.json',poses=[start,start+30],
                          vertical_fov=[intro[start]['fov'],intro[start+29]['fov']]))
    groups = groupby(frames,key=lambda r:r['cut'])
    for k,((cut,chunk),spec) in enumerate(zip(groups,SHOTS,strict=True)):
        group = list(chunk)
        left,right = group[0]['i'],group[-1]['i']+1
        require(k+100==cut and left==spec[0]+START,'cut',cut)
        start = pts(group[0]['src'])
        stop = pts(frames[right]['src']) if right<len(frames) else END
        focus = set(leader(r['field']) for r in group)
        if cut<=101:
            focus = set(ORDER)
        if cut in (118,119,120,121,122,123,124,125):
            focus.update([10,13])
        if cut in (103,104,109,112,117,119,120):
            focus.add(4)
        shots.append(dict(phase='gate' if cut==100 else 'race',cut=cut,output=[start,stop],
                          event=spec[-1],cameras='frames.json',poses=[left,right],
                          vertical_fov=spec[2],focus_horses=sorted(focus)))
    require(all(a['output'][1]==b['output'][0] for a,b in zip(shots,shots[1:])),'shot gap')
    return shots


def ticket(root,sets,frames,plan):
    race = plan['race']
    work = root/'work'
    cards = [[h['number'],h['gate']] for h in race['horses']]
    equipment = read(root/'props/equipment.json')
    require(equipment['id']==RACE and equipment['course']==COURSE and
            equipment['cards']==cards and equipment['display']=='ダート 1800m / 曇  重','equipment')
    settings = read(root/'inputs/settings.json')
    calendar = read(BASE/'public/data/race_conditions.json')
    meeting = calendar['races'][RACE]
    require(settings['conditions']==plan['conditions']==dict(weather='cloudy',going=3,courseDay=2,postTime='15:40')
            and meeting['weather']==2 and meeting['going']==3 and meeting['postTime']=='15:40'
            and meeting['meeting']['courseDay']==2,'conditions')
    models = read(sets/COURSE/'set.json')
    level = read(BASE/'blender/ue_review/levels.json')[COURSE]
    release = read(BASE/'blender/ue_review/approvals.json')
    approved = release['courses'][COURSE]
    require(approved['umap_sha256']==level['umap_sha256'],'level')
    for k in ('route_sha256','model_sha256'):
        require(level[k]==models[k]==equipment[k],'course version',k)
    require(digest(sets/COURSE/'route.json')==models['route_sha256'],'route hash')
    approvals = read(BASE/'blender/library/approvals.json')
    colours = read(BASE/'blender/race_review/colours.json')[RACE]
    assigned = []
    for row in equipment['items']+[equipment['closed']]:
        key = row['source']
        path = sets.parent/'AS30-races'/RACE/row['version']/'race.json'
        manifest = read(path)
        b = manifest['binding']
        require(manifest['digest']==row['version'] and b['race']['race_id']==RACE
                and b['race']['cards']==cards and b['templates'][key]==approvals[key]['digest'],
                'version',key)
        if key.split('@')[0] in colours:
            require(b['colours'][key]==colours[key.split('@')[0]],'colour',key)
        assigned.append(dict(source=key,role=row['role'],mesh=row['name'],
                             race_json_sha256=digest(path),version=manifest['digest'],
                             asset_digest=manifest['assets'][key]))
    stock = [name+'@v1' for name in models['assets']]+['horse@v1','hooded@v1','winter@v1']
    cast = []
    for h,db in zip(race['horses'],read(work/'db.json'),strict=True):
        require(h['number']==db['n'] and h['name']==db['name'] and h['silkLabel']==db['silks']
                and all(db['checks'].values()),'cloth',h['number'])
        cast.append(dict(number=h['number'],name=h['name'],gate=h['gate'],silks=h['silkLabel'],
                         coat=db['db_coat'],actor='hooded@v1' if h['blinker'] else 'horse@v1'))
    return dict(race_id=RACE,race=race['name'],date=race['date'],variant=plan['variant'],
                speed=2,size=[1920,1080],source_fps=60,output_fps=60,pose_count=len(frames),
                intro_poses=60,frame_count=END,launch=LAUNCH,finish=CROSS,
                right_inset_xywh=[1336,808,560,248],movement='right',inner='top',
                intervals='開始を含み終了を含まない。outputは全編60fps、posesは各カメラ列の12姿勢/秒。',
                time='開扉の元0を7コマ、元14を3コマ保持。元20から10コマ間隔。元6340を7コマ保持し、元6353から2秒追走。',
                input_sha256={k:digest(work/k) for k in
                              ('complete-plan.json','web.json','route.json','db.json','cloth.json')},
                frames_sha256=digest(root/'frames.json'),intro_sha256=digest(root/'intro-work/frames.json'),
                course_key=COURSE,ue_reference=approved,ue_revision=release['revision'],
                models={key:approvals[key] for key in stock},equipment=assigned,colours=colours,
                cast=cast,adopted=settings['conditions'],source_conditions=settings['source_conditions'],
                local_conditions=meeting,source_generated_at=calendar['generatedAt'],
                output_directory=str(root.resolve()),shots=shot_list(root,frames))


if __name__=='__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('sets',type=Path)
    a = p.parse_args()
    frames = read(a.root/'frames.json')
    plan = read(a.root/'work/complete-plan.json')
    checks = verify(a.root,a.sets,frames,plan)
    record = ticket(a.root,a.sets,frames,plan)
    save(a.root/'direction-checks.json',checks)
    save(a.root/'direction.json',record)
    print(len(record['shots']),'shots,',checks['checked_positions'],'positions,',
          checks['composition_frames'],'projected race frames, start',LAUNCH,'finish',CROSS,'last',END-1)
