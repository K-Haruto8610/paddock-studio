"""Finish the left-handed Champions Cup and verify decoded frames against the pose clock."""
from concurrent.futures import ThreadPoolExecutor
import argparse
from pathlib import Path
import json
import hashlib
import sys

import cv2 as cv
import numpy as np

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from film37.encode import stream_encoder, streams, verify_stream, WIDTH, HEIGHT, INSET
from film38.sequence import read, require, schedule, markers, INTRO, START, RATE, HOLD, GATE, RUNOUT

TITLE='Champions-Cup-2026'


def image_pair(root,k):
    name=f'{k:04d}.png' if k<INTRO else f'{k-INTRO:04d}.png'
    path=root/('intro' if k<INTRO else 'clean')/name
    clean=cv.imread(str(path))
    require(clean is not None and clean.shape==(HEIGHT,WIDTH,3),path)
    if k<INTRO+GATE:
        return clean,clean
    hud=cv.imread(str(root/'inset'/name),cv.IMREAD_UNCHANGED)
    require(hud is not None and hud.shape==(248,560,4) and hud[:,:,3].any(),name)
    alpha=hud[:,:,3].astype('f')/255
    result=clean.copy()
    result[INSET]=cv.blendLinear(clean[INSET],hud[:,:,:3],1.-alpha,alpha)
    return result,clean


def expression(pts):
    # FFmpeg consumes a stream of 12 poses per second. Shift subsequent
    # presentation timestamps once per non-standard hold, including the goal.
    expr=f'{HOLD}*N'
    for i,(a,b) in enumerate(zip(pts,pts[1:]),1):
        delta=b-a-HOLD
        if delta:
            expr+=f'{delta:+}*gte(N,{i})'
    return expr


def player(marks):
    buttons='\n'.join(f'<button data-k="{k}">{name}</button>' for name,k in marks.items())
    return Path(__file__).with_name('index.html').read_text(encoding='utf8').replace('<!-- CHAPTERS -->',buttons)


def check(root):
    plan=read(root/'work/complete-plan.json')
    rows=read(root/'frames.json')
    ticket=read(root/'direction.json')
    require(ticket['frames_sha256']==hashlib.sha256((root/'frames.json').read_bytes()).hexdigest(),'Stale cameras')
    pts,finish=schedule(plan,rows)
    marks=markers(plan,rows,pts)
    chart=read(root/'overlay.json')
    require(pts==chart['pts'] and chart['chapters']==marks and chart['direction']=='right','Diagram timing')
    require(ticket['frame_count']==finish+RUNOUT==pts[-1]+HOLD and marks['決勝線']==finish,'End timing')
    require(plan['race']['id']=='2026120607040211' and len(rows)==695,'Expected Chukyo 2026')
    for folder,first,size in [('intro',0,INTRO),('clean',0,len(rows)),('inset',GATE,len(rows))]:
        names=sorted(p.name for p in (root/folder).glob('[0-9][0-9][0-9][0-9].png'))
        require(names==[f'{i:04}.png' for i in range(first,size)],folder)
    for row in rows:
        name=f"{row['i']:04}.png"
        clean=root/'clean'/name
        for source in [root/d/name for d in ('plates','horse-final')]+[root/'depth'/clean.with_suffix('.hdr').name]:
            require(clean.stat().st_mtime_ns>=source.stat().st_mtime_ns,('Recompose',name,source))
    return rows,pts,finish,marks


def deliver(root,ffmpeg):
    cv.setNumThreads(1)
    rows,pts,finish,marks=check(root)
    total=finish+RUNOUT
    paths=[root/(TITLE+suffix+'.mp4') for suffix in ('','-clean')]
    working=[p.with_suffix('.partial.mp4') for p in paths] if ffmpeg else paths
    keys=','.join(f'{k/RATE:.6f}' for k in marks.values())
    def writer(path):
        return stream_encoder(ffmpeg,path,expression(pts),total,keys,'チャンピオンズカップ 2026 ｜ モデル予想')
    refs=streams(pts,working,lambda k:image_pair(root,k),writer if ffmpeg else None)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda p,r:verify_stream(p,pts,r,total,START,rows[-1]['src']),working,refs))
    report={}
    for path,(data,_) in zip(paths,results,strict=True):
        report[path.name]=dict(data,waiting_poses=GATE,goal_frame=finish,runout_frames=RUNOUT,chapters=marks)
        print(path.name,report[path.name],flush=True)
    page=player(marks)
    if ffmpeg:
        if not cv.imwrite(str(root/'poster.jpg'),results[0][1],[cv.IMWRITE_JPEG_QUALITY,96]):
            raise OSError('poster')
        for src,dst in zip(working,paths,strict=True):
            src.replace(dst)
        (root/'index.html').write_text(page,encoding='utf8')
    else:
        require((root/'index.html').read_text(encoding='utf8')==page,'Player differs')
    (root/'playback.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--ffmpeg',type=Path)
    mode.add_argument('--verify-only',action='store_true')
    args=p.parse_args()
    deliver(args.root,args.ffmpeg)
