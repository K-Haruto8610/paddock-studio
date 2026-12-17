"""Compose JF 2026 forecast A from its own camera, depth, actor and pose files."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import math
import time
import sys

import cv2 as cv
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from field_inset import LegacyInset as Inset, W, H, PAD

WIDTH, HEIGHT = 1920, 1080
cv.setNumThreads(1)
CIRCLE = np.arange(36)*math.tau/36
C, S = np.cos(CIRCLE)[:, None], np.sin(CIRCLE)[:, None]
UP = np.array([0.,1.,0.])
LIGHT = np.array([-.75868,.18978,-.6232])
TONE = np.uint8(12+238*(np.arange(256)/255)**.84)
COAT = np.uint8(np.interp(np.arange(256), [0,35,70,125,210,255], [0,28,69,135,220,255]))


def read(path):
    return json.loads(path.read_bytes())


def camera(frame):
    eye = np.array(frame['eye'])
    front = np.array(frame['target']) - eye
    front /= np.linalg.norm(front)
    right = np.cross(front,UP)
    right /= np.linalg.norm(right)
    down = np.cross(front,right)
    rot = np.stack([right,down,front]).T
    focal = 540 / math.tan(math.radians(frame['fov']/2))

    def project(points):
        camera_xyz = (np.asarray(points) - eye) @ rot
        uv = camera_xyz[...,:2]*focal / np.maximum(.05,camera_xyz[...,2:]) + [960,540]
        return uv, camera_xyz[...,2]
    return project, focal


def blur(mask, radius):
    # Large out-of-focus regions can be filtered at quarter resolution.
    if radius <= 4:
        return cv.GaussianBlur(mask,(0,0),max(.5,radius))
    small = cv.resize(mask,None,fx=.5,fy=.5,interpolation=cv.INTER_AREA)
    return cv.resize(cv.GaussianBlur(small,(0,0),radius/2),mask.shape[1::-1])


def plate(path, depth, focus):
    raw = cv.imread(str(path),cv.IMREAD_COLOR)
    if raw is None or raw.shape!=(HEIGHT,WIDTH,3) or raw.mean()<12:
        raise ValueError(f'Bad colour pass {path}')
    # The course is lit by a low December key under a diffuse cloudy sky.
    # Leave the coloured wool, the rails and the signs distinct from the turf.
    toned = cv.LUT(raw, TONE)
    b,g,r = cv.split(toned)
    green = cv.min(cv.subtract(g,b),cv.addWeighted(g,2.,r,-2.,27.))
    weight = cv.GaussianBlur(cv.convertScaleAbs(green,alpha=5.),(5,5),0)
    grass = cv.transform(toned,np.float32([[.58,.34,.07,13],[.03,.68,.08,34],[.03,.15,.60,16]]))
    toned = cv.blendLinear(toned,grass,1.-weight.astype('f')/255,weight.astype('f')/255)
    toned = blur(toned,.66)
    coc = np.clip((np.abs(1.-focus/np.maximum(depth,.2))-.053)*2.3,0.,1.)
    coc = blur(coc,4)
    return cv.blendLinear(toned,blur(toned,6.9),1.-coc,coc), green


def contact(frame, field, depth):
    return contact_pass(frame,field,depth,LIGHT,frame['i']<3)


def contact_pass(frame,field,depth,light,at_gate):
    project, focal = camera(frame)
    focus = frame['focus']
    unit = focal / focus
    cast, ao, feet = np.zeros((3,540,960),np.uint8)
    proxy = np.full((540,960),999.,np.float32)
    marks = []

    def poly(mask, xyz, value):
        xy,d = project(xyz)
        cv.fillConvexPoly(mask,cv.convexHull(np.int32(np.rint(xy*.5))),value,cv.LINE_AA)

    horses = sorted(field,key=lambda h:float(project(h['p'])[1]), reverse=True)
    for h in horses:
        p = np.array(h['p'])
        p[1] -= .02
        coords = np.array([h['body'], h['haunch'], h['head'], h['nose'], *h['legs'], *h['feet']])
        forward = coords[2]-coords[1]
        forward[1] = 0.
        forward /= np.linalg.norm(forward)
        side = np.cross(forward, UP)
        xy,d = project(coords)
        if d.min()<=0:
            continue
        scale = focal/d[0]
        # Project a soft, low-elevation shadow of head, trunk and legs
        # along the same world-space key as the course.
        for k, r, high, wide in [(0,.94,.51,.51),(2,.53,.55,.48),(3,.32,.32,.42),
                                  *((j,.14,.27,.15) for j in range(4,12))]:
            xyz = coords[k] + r*C*forward + wide*S*side
            lift = np.concatenate([xyz+high*S*UP,xyz-high*S*UP,xyz+high*C*UP,xyz-high*C*UP])
            projected = lift - np.maximum(0.,lift[:,1:2]-p[1])*light/light[1]
            poly(cast,projected,255)
        poly(ao, p + 1.10*C*forward+.50*S*side,195)
        for tip,lift in zip(coords[8:],h['lift'],strict=True):
            ground = tip.copy()
            ground[1] -= lift
            poly(feet,ground+.24*C*forward+.189*S*side,round(255*max(0.,1.-lift/.245)))
            if lift < .05:
                marks.append((project(ground)[0],scale,h['n']))
        # Use overlapping depth proxies for the silhouette. Resolve only surfaces
        # between the horses and lens. Leave horses' mutual occlusion to Cycles.
        for k, r in enumerate((1.12,.84,.84,.58,.44,.44,.44,.44,.32,.32,.32,.32)):
            center = tuple(np.int32(np.rint(xy[k]*.5)))
            radius = max(2,round(r*focal/d[k]*.5))
            cv.circle(proxy,center,radius,float(d[k] - (.40 if k<8 else .2)),-1)
    # Local contact and wide sky shadow have independent penumbras.
    shade = cv.addWeighted(blur(cast,max(3.,unit*.18)),.125,
                           blur(ao,max(2.,unit*.155)),.435,0.)
    shade = cv.addWeighted(shade,1.,blur(feet,max(1.,unit*.042)),.58,0.)
    shade = cv.resize(shade,(WIDTH,HEIGHT))
    proxy = cv.resize(proxy,(WIDTH,HEIGHT),interpolation=cv.INTER_NEAREST)
    # Depth is in cm before decoding, with 8-bit RGBE mantissas. Do not
    # clip the toes against the turf where the two depth fields coincide.
    diff = proxy-depth
    front = (proxy<900.) & (diff > np.maximum(.48,depth*.008))
    if at_gate:
        front &= (diff>1.25)
    mask = cv.GaussianBlur(front.astype('f'),(5,5),.75)
    return shade,mask,marks


def turf_tips(rgb, marks, visible):
    """Short foreground blades at hooves in contact with turf."""
    for (x,y),scale,n in marks:
        if 0<=x<WIDTH and 0<=y<HEIGHT:
            for k in range(11):
                delta = (k-5)*.024*scale
                h = scale*(.014+.016*math.sin(7*n+k*1.4)**2)
                x0,y0 = round(x+delta),round(y+h*.35)
                if 0<=x0<WIDTH and 0<=y0<HEIGHT and visible[y0,x0]>.33:
                    cv.line(rgb,(x0,y0),(x0-1,round(y-h)),(62,114+7*(k%4),88),1,cv.LINE_AA)


def blend(frame, root, source, output):
    i = frame['i']
    name = f'{i:04d}'
    path = root/'plates'/f'{name}.png'
    prop = read(source/f'{name}.json')
    if prop['src']!=frame['src'] or [h['p'] for h in frame['field']]!=[h['p'] for h in prop['field']]:
        raise ValueError(f'Different source frame at {i}')
    actor = cv.imread(str(source/f'{name}.png'),cv.IMREAD_UNCHANGED)
    if actor is None or actor.shape!=(HEIGHT,WIDTH,4) or actor[:,:,3].max()==0:
        raise ValueError(f'Missing horse pass at {i}')
    raw = cv.imread(str(root/'depth'/f'{name}.hdr'),cv.IMREAD_UNCHANGED)
    if raw is None or raw.shape!=(HEIGHT,WIDTH,3):
        raise ValueError(f'Missing depth pass at {i}')
    depth = raw[:,:,2]*.01
    depth[depth<=0] = 1200.
    tile, green = plate(path,depth,frame['focus'])
    shade,front,marks = contact(frame,prop['field'],depth)
    # On low tracking shots the ground in front of a lifted toe is closer
    # to the camera. The grass plane cannot cut a hole in a shadow.
    if i>1:
        front *= cv.GaussianBlur((green<12).astype('f'),(3,3),.58)
    a = actor[:,:,3].astype('f')/255.
    visible = a*(1.-front)
    occlusion = 1.-visible.sum()/a.sum()
    back = (1.-visible)*(1.-shade.astype('f')/255*(1.-front))
    # Premultiply in the display space of the two already tonemapped passes.
    horse = cv.LUT(actor[:,:,:3],COAT)
    rgb = cv.add(cv.multiply(tile,cv.merge([back]*3),dtype=cv.CV_8U),
                 cv.multiply(horse,cv.merge([visible]*3),dtype=cv.CV_8U))
    turf_tips(rgb, marks, visible)
    tmp = output/f'{name}.part.png'
    if not cv.imwrite(str(tmp),rgb,[cv.IMWRITE_PNG_COMPRESSION,1]):
        raise RuntimeError(tmp)
    tmp.replace(output/f'{name}.png')
    return dict(i=i,src=prop['src'],occluded_fraction=float(occlusion),actor_pixels=int(a.sum()),
                colour_mean=float(rgb.mean()),focus=round(frame['focus'],2))


def inset(work, root, frames):
    out = root/'inset'
    out.mkdir(exist_ok=True)
    guide = Inset(work,.25)
    if not guide.inner_right or guide.fps!=60 or len(guide.rows)!=5649:
        raise ValueError('Unexpected race')
    for f in frames:
        i = f['i']
        j = f['src']
        lead, group = guide.rows[j]
        if any(group[h['n']]!=(lead-h['at'],h['lane']) for h in f['field']):
            raise ValueError(f'Wipe differs from camera at {i}')
        guide.render(j).save(out/f'{i:04d}.png',compress_level=1)
    print('Inset',len(frames),WIDTH-W-PAD,HEIGHT-H-PAD)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('--work',type=Path)
    p.add_argument('--indices',type=int,nargs='+')
    p.add_argument('--proof',action='store_true')
    p.add_argument('--follow',action='store_true')
    p.add_argument('--workers',type=int,required=True)
    a=p.parse_args()
    root = a.root
    frames=read(root/'frames.json')
    if len(frames)!=566 or [f['src'] for f in frames]!=list(range(0,5641,10))+[5648]:
        raise ValueError('Unexpected timeline')
    if a.work:
        inset(a.work,root,frames)
        return
    selected = a.indices or list(range(len(frames)))
    source = root/('horseproof' if a.proof else 'horse-final')
    output = root/('preview' if a.proof else 'clean')
    output.mkdir(exist_ok=True)
    report = output/('mix-'+str(selected[0])+'.json')
    start = time.monotonic()

    def make(i):
        if a.follow:
            deadline = time.monotonic()+1800
            nxt=source/f'{min(i+1,565):04d}.json'
            while not nxt.exists() or not (source/f'{i:04d}.png').exists() or not (root/'plates'/f'{i:04d}.png').exists():
                if time.monotonic()>deadline:
                    raise TimeoutError(i)
                time.sleep(.5)
            if i==565:
                time.sleep(1)
        return blend(frames[i],root,source,output)

    records=[]
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        for j,rec in enumerate(pool.map(make,selected)):
            if j%10==0 or j==len(selected)-1:
                print(rec,round(time.monotonic()-start,1),flush=True)
            records.append(rec)
    report.write_text(json.dumps(records,indent=2)+'\n',encoding='utf8')


if __name__=='__main__':
    main()
