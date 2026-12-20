"""Combine venue colour and depth passes with the moving Cycles field."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import math
from pathlib import Path
import time
import json
import sys

import cv2 as cv
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from film36.compose import read, camera, plate, COAT, contact_pass, turf_tips, WIDTH, HEIGHT, UP
from film_delivery import INSET
from film38.sequence import schedule, GATE

SHAPE = (HEIGHT,WIDTH)
cv.setNumThreads(1)


def read_pose(folder, frame):
    report = read(folder/f"{frame['i']:04}.json")
    if (report['src']!=frame['src'] or len(report['field'])!=len(frame['field'])
            or any(any(h[k]!=p[k] for k in ('n','p','q','k','phase'))
                   for h,p in zip(frame['field'],report['field'],strict=True))):
        raise ValueError(('Horse pass no longer matches the race',frame['i']))
    return report['field']


def imprints(image, frame, depth, frames, actors):
    """A shallow nap change in the damp felt at past hoof contacts, in world space."""
    i=frame['i']
    if i<=GATE:
        return image
    project, focal = camera(frame)
    centres=[]
    widths=[]
    fades=[]
    for j in range(max(GATE,i-11),i):
        age=(frame['src']-frames[j]['src'])/60.
        if age>=2:
            continue
        for h in read_pose(actors,frames[j]):
            forward = np.subtract(h['head'],h['haunch'])
            forward /= np.linalg.norm(forward)
            across=np.cross(forward,UP)
            for tip,lift in zip(h['feet'],h['lift'],strict=True):
                if lift>.033:
                    continue
                p=np.asarray(tip)-UP*lift
                centres.append(p)
                widths.append((forward*.165,across*.111))
                fades.append((1-age/2.)*(1-max(0.,lift)*15))
    if not centres:
        return image
    centres=np.asarray(centres)
    xy,d=project(centres)
    keep=((d>2)&(d<focal*.22)&(xy[:,0]>0)&(xy[:,0]<WIDTH)&(xy[:,1]>0)&(xy[:,1]<HEIGHT))
    if not keep.any():
        return image
    # Foreshortened elliptical prints. Cover only the surface a hoof actually touched.
    phi=np.arange(12)*math.tau/12
    uv=np.stack([np.cos(phi),np.sin(phi)],axis=-1)
    footprints=centres[keep,None,:]+uv@np.asarray(widths)[keep]
    edges,_=project(footprints)
    mask=np.zeros(SHAPE,np.uint8)
    for (x,y),z,amount,ring in zip(xy[keep],d[keep],np.asarray(fades)[keep],edges,strict=True):
        if abs(float(depth[int(y),int(x)])-z)>max(.75,.025*z):
            continue
        cv.fillConvexPoly(mask,np.int32(np.rint(ring*4)),round(45*amount),cv.LINE_AA,shift=2)
    mask=cv.GaussianBlur(mask,(5,5),1.1)
    return cv.subtract(image,cv.merge([mask]*3))


def composite(root,frames,i,light,surface):
    f=frames[i]
    stem=f'{i:04}'
    actors=root/'horse-final'
    field=read_pose(actors,f)
    raw=cv.imread(str(root/'depth'/(stem+'.hdr')),cv.IMREAD_UNCHANGED)
    actor=cv.imread(str(actors/(stem+'.png')),cv.IMREAD_UNCHANGED)
    if raw is None or raw.shape!=(*SHAPE,3) or actor is None or actor.shape!=(*SHAPE,4):
        raise ValueError(('Bad image at pose',i))
    depth=raw[:,:,2]*.01
    depth[depth<=0]=1200.
    tile,green=plate(root/'plates'/(stem+'.png'),depth,f['focus'])
    if surface=='ダート':
        tile=imprints(tile,f,depth,frames,actors)
    shade,front,marks=contact_pass(f,field,depth,light,0<=f['src']<30)
    # Sand-coloured felt under a lifted foot must not clip the leg. Keep the
    # depth test on gate bars, posts, greenery, banners and the white rail.
    if f['src']>=30 and surface=='芝':
        front*=cv.GaussianBlur((green<12).astype('f'),(3,3),.58)
    elif f['src']>=30:
        b,g,r=cv.split(tile)
        dirt=(r>g)&(g>b)&(cv.subtract(r,b)>16)
        front*=cv.GaussianBlur((~dirt).astype('f'),(3,3),.58)
    a=actor[:,:,3].astype('f')/255
    if a.sum()<=0:
        raise ValueError(('Missing horse pass',i))
    visible=a*(1.-front)
    back=(1.-visible)*(1.-shade.astype('f')/255*(1.-front))
    horse=cv.LUT(actor[:,:,:3],COAT)
    rgb=cv.add(cv.multiply(tile,cv.merge([back]*3),dtype=cv.CV_8U),
               cv.multiply(horse,cv.merge([visible]*3),dtype=cv.CV_8U))
    if surface=='芝':
        turf_tips(rgb,marks,visible)
    tmp=root/'clean'/(stem+'.part.png')
    if not cv.imwrite(str(tmp),rgb,[cv.IMWRITE_PNG_COMPRESSION,1]):
        raise OSError(tmp)
    tmp.replace(root/'clean'/(stem+'.png'))
    report=dict(i=i,src=f['src'],cut=f['cut'],occluded=float(1-visible.sum()/a.sum()),
                actor_pixels=int(a.sum()),inset_pixels=int(np.count_nonzero(a[INSET])) if i>=GATE else 0,
                sky_fraction=float(np.mean(depth>1000)),mean=float(rgb.mean()))
    (root/'clean'/(stem+'.json')).write_text(json.dumps(report),encoding='utf8')
    return report


def ready(root,i):
    files=[root/k/f'{i:04}.{ext}' for k,ext in [('horse-final','png'),('horse-final','json'),('depth','hdr'),('plates','png')]]
    return all(p.exists() and p.stat().st_size>2048 for p in files)


def run(root,indices,workers,follow):
    frames=read(root/'frames.json')
    plan=read(root/'work/complete-plan.json')
    schedule(plan,frames)
    surface=plan['race']['surface']
    if surface not in ('芝','ダート') or any(len(f['field'])!=len(plan['race']['horses']) for f in frames):
        raise ValueError('Unknown surface or incomplete field')
    light=np.asarray(read(root/'inputs/settings.json')['source_conditions']['sun']['web_xyz'])
    if light[1]<=0 or abs(np.linalg.norm(light)-1)>.00001:
        raise ValueError('Check lighting')
    (root/'clean').mkdir(exist_ok=True)
    selected=indices or list(range(len(frames)))
    def process(i):
        if follow:
            deadline=time.monotonic()+3600
            while not ready(root,i) or (i>GATE and any(not (root/'horse-final'/f'{j:04}.json').exists()
                                                        for j in range(max(GATE,i-11),i))):
                if time.monotonic()>deadline:
                    raise TimeoutError(i)
                time.sleep(.6)
            if time.time()-(root/'horse-final'/f'{i:04}.png').stat().st_mtime<.5:
                time.sleep(.6)
        return composite(root,frames,i,light,surface)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        # Keep every worker fed without queuing the entire film.
        for j,report in enumerate(pool.map(process,selected,buffersize=max(4,workers))):
            if j%10==0 or j==len(selected)-1 or indices:
                print(report,flush=True)


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('root',type=Path)
    cli.add_argument('--workers',type=int,required=True)
    cli.add_argument('--indices',type=int,nargs='+')
    cli.add_argument('--follow',action='store_true')
    run(**vars(cli.parse_args()))
