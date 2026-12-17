"""Photograph the Champions Cup model forecast, from the gate to two seconds past the line.

Blender 5.3: director.py -- D:/AS38 ../work/AS34-courses
The saved source uses Web metres (X, up, Z). Only Y is conformed to the racing panel.
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

COURSE = 'chukyo-dirt-1800'
RACE = '2026120607040211'
START = 36
GOAL = 6353
ORDER = list(range(1, 17))
UP = np.array([0., 1., 0.])

# Start index counted from the launch frame, reference horse (0 = centre of stalls),
# vertical FOV, then opening and closing rig marks. Marks are azimuth from the
# tangent, elevation, focus distance, subject X/Y in the 1920 x 1080 frame.
# Orbit on the outside of the left-handed circuit so the field travels screen right.
SHOTS = [
    (-36, 0, 23, (13, 19, 56, 940, 532), (4, 18, 42, 962, 509), '閉じた16枠を正面に捉えながら接近'),
    (0, 0, 23, (4, 18, 42, 962, 509), (23, 29, 48, 1000, 428), '開扉から各馬の出脚へ移動'),
    (18, 13, 24, (76, 61, 61, 1070, 623), (58, 49, 54, 1220, 572), '正面の坂で13番が外から先行'),
    (44, 13, 21, (40, 35, 47, 1080, 605), (30, 29, 42, 1040, 542), '内の4番と外の13番を前から追う'),
    (70, 13, 17, (85, 16, 27, 1150, 446), (97, 13, 26, 1190, 450), '先頭の13番と追う4番を横から捉える'),
    (92, 13, 24, (75, 40, 74, 1370, 486), (72, 48, 79, 1440, 547), '1コーナーへ馬群が縦に伸びる'),
    (125, 13, 17, (18, 27, 42, 1070, 628), (10, 21, 39, 1000, 624), '1コーナーの内ラチに沿って逃げる13番'),
    (155, 13, 17, (80, 14, 23, 1080, 456), (63, 21, 26, 1180, 473), '4番と差を保つ先頭に並走'),
    (181, 13, 23, (101, 57, 90, 1520, 368), (83, 51, 93, 1510, 471), '2コーナーで長くなる隊列を俯瞰'),
    (217, 13, 18, (51, 25, 46, 1260, 561), (35, 19, 42, 1140, 577), '向正面で先行3頭の間隔を見せる'),
    (245, 13, 17, (91, 14, 24, 1070, 443), (82, 13, 20, 1006, 438), '向正面の上り坂で13番の脚に寄る'),
    (272, 13, 21, (116, 41, 78, 1494, 314), (95, 34, 79, 1480, 345), '外の後方から先頭までの距離を見せる'),
    (304, 13, 16, (14, 23, 44, 1075, 605), (24, 18, 38, 1110, 628), '正面から13番と4番、16番を追う'),
    (334, 13, 24, (79, 47, 70, 1450, 466), (62, 56, 75, 1510, 523), '3コーナーへ下りながら差を詰める後続'),
    (370, 13, 17, (88, 18, 28, 1220, 429), (68, 23, 33, 1300, 479), '先行集団がコーナーに入る'),
    (398, 13, 19, (33, 28, 53, 1200, 610), (21, 30, 54, 1180, 644), '外へ持ち出す10番と先頭の距離を見せる'),
    (429, 13, 21, (78, 49, 69, 1450, 422), (94, 57, 74, 1480, 340), '4コーナーを高く巡り馬群を俯瞰'),
    (462, 13, 17, (66, 18, 31, 1225, 498), (81, 15, 33, 1250, 420), '先頭の13番から内の4番へ並走'),
    (492, 13, 21, (121, 37, 56, 1410, 302), (108, 44, 52, 1390, 342), '直線入口を後方から捉え10番の追い上げを見る'),
    (517, 13, 19, (54, 28, 38, 1280, 560), (43, 27, 34, 1220, 521), '坂を上る10番が16番と4番に迫る'),
    (541, 13, 17, (88, 26, 35, 1270, 345), (79, 31, 30, 1150, 351), '10番が4番を抜いて2番手へ'),
    (562, 13, 17, (54, 53, 29, 1080, 320), (73, 47, 28, 973, 316), '残り200m標識を過ぎて外の10番が13番をかわす'),
    (590, 10, 17, (30, 23, 43, 1180, 625), (21, 22, 38, 1100, 607), '前から捉え直して後続の仕掛けを見せる'),
    (607, 10, 15, (82, 15, 24, 1024, 455), (94, 13, 21, 972, 432), '抜け出した10番の勝負服と足運びに寄る'),
    (623, 10, 19, (91, 28, 49, 1170, 625), (108, 31, 57, 1376, 585), '紅いアーチを背に決勝線に入る先頭と後続を追う'),
    (642, 10, 20, (113, 47, 62, 1260, 340), (101, 52, 69, 1410, 370), '1着の10番と後続が通過した先まで追走'),
]


def read(path):
    return json.loads(path.read_bytes())


def unit(v):
    return v / np.linalg.norm(v)


def clock():
    # Use the first tested gate-clear pose after opening, then rejoin the
    # original clock at tick 20. No source position is interpolated or moved.
    return [*range(-360, 1, 10), 14, *range(20, 6350, 10), *range(GOAL, GOAL+240, 10)]


def source(root):
    plan = read(root/'work/complete-plan.json')
    web = read(root/'work/web.json')
    if (plan['race']['id'] != RACE or plan['goal'] != GOAL or plan['speed'] != 1
            or plan['fps'] != 60 or len(web) != GOAL+241):
        raise ValueError('Use the full race forecast and post-line coordinates')
    frames = []
    for i,j in enumerate(clock()):
        row = web[max(0,j)]
        if [h['n'] for h in row['field']] != ORDER:
            raise ValueError(('order',j))
        frames.append(dict(row,i=i,src=j,field=[dict(h) for h in row['field']]))
    return frames


def seat(course,frames):
    heights = []
    for frame in frames:
        for h in frame['field']:
            x,y,z = h['p']
            hit,_,_,_ = course._road.ray_cast((x,-z,y+100),(0,0,-1))
            if hit is None:
                raise ValueError(('road surface missing',frame['i'],h))
            heights.append(hit.z+.02-y)
            h['p'] = [x,hit.z+.02,z]
    print('Height adjustments',min(heights),max(heights))


def axis(horse):
    x,y,z,w = horse['q']
    return unit(np.array([1.-2.*(y*y+z*z),0.,2.*(x*z-y*w)]))


def cameras(frames):
    for k,(start,n,fov,a,b,name) in enumerate(SHOTS):
        end = SHOTS[k+1][0]+START if k+1<len(SHOTS) else len(frames)
        rows = frames[start+START:end]
        for i,row in enumerate(rows):
            t = i/(len(rows)-1)
            t = .6*t + .4*t*t*(3-2*t)
            az,el,dist,x,y = np.asarray(a)*(1.-t)+np.asarray(b)*t
            az,el = np.radians([az,el])
            field = row['field']
            path = axis(field[n-1])
            outer = np.cross(path,UP)
            if n:
                aim = np.asarray(field[n-1]['p'])+UP*.9
            else:
                aim = (np.asarray(field[0]['p']) + np.asarray(field[-1]['p']))*.5 + UP*1.4
            sight = -(np.cos(el)*(np.cos(az)*path+np.sin(az)*outer)+np.sin(el)*UP)
            right = unit(np.cross(sight,UP))
            down = np.cross(sight,right)
            pixel = dist*np.tan(np.radians(fov/2))/540
            target = aim - ((x-960)*right+(y-540)*down)*pixel
            row.update(eye=(target-sight*dist).tolist(),target=target.tolist(),
                       cut=k+100,focus=float(dist),fov=fov)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('root',type=Path)
    cli.add_argument('sets',type=Path)
    cli.add_argument('--stage',type=Path,help='Write a candidate beside the active camera track')
    args = cli.parse_args(sys.argv[sys.argv.index('--')+1:])
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]/'blender'))
    from course_link import link_course
    course = link_course(args.sets,COURSE)
    frames = source(args.root)
    seat(course,frames)
    cameras(frames)
    path = args.stage or args.root/'frames.json'
    data = json.dumps(frames,separators=(',',':'),allow_nan=False).encode('utf-8')
    if path.exists() and path.read_bytes()!=data:
        raise ValueError('Use a new directory for changed cameras')
    else:
        path.write_bytes(data)
    print('Saved',len(frames),path)


if __name__=='__main__':
    main()
