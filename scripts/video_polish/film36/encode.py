"""Finishing and frame-by-frame decode checks for the 2x race delivery."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import time

import cv2 as cv
import numpy as np

cv.setNumThreads(1)
W, H = 1920, 1080
INSET = np.s_[808:1056,1336:1896]
TITLE = 'Hanshin-JF-2026-A'


def read(path):
    return json.loads(path.read_bytes())


def layout(root, index):
    clean = cv.imread(str(root/'clean'/f'{index:04}.png'))
    badge = cv.imread(str(root/'inset'/f'{index:04}.png'),cv.IMREAD_UNCHANGED)
    if clean is None or badge is None or clean.shape!=(H,W,3) or badge.shape!=(248,560,4):
        raise ValueError(index)
    # Preserve original full-frame RGB before drawing the field positions.
    alpha = badge[:,:,3].astype('f')/255
    program = clean.copy()
    program[INSET] = cv.blendLinear(clean[INSET],badge[:,:,:3],1.-alpha,alpha)
    return clean, program


def path_for(root, preview, suffix):
    return root/(('Test-'+str(preview)) if preview else TITLE+suffix)


def encode(root, ffmpeg, preview, only, wait):
    n = preview or 566
    # A pose lasts five 60 Hz frames. At the end the last hold is shortened
    # so the instant at source index 5648 lands on delivery index 2824.
    filt = ('scale=out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int,'
            "format=yuv420p,settb=expr=1/60,setpts='if(eq(N,565),2824,5*N)',"
            'fps=fps=60:round=near')
    profiles = [(1,'')] if preview or only else [(0,'-clean'),(1,'')]
    processes=[]
    start = time.monotonic()
    try:
        for mode,suffix in profiles:
            path = path_for(root,preview,suffix)
            cmd = [str(ffmpeg),'-hide_banner','-loglevel','error','-nostdin','-y',
                   '-f','rawvideo','-framerate','12','-pixel_format','bgr24','-video_size','1920x1080',
                   '-i','pipe:0','-an','-filter_threads','2','-vf',filt,
                   '-frames:v',str(n*5 if preview else 2825),'-c:v','libx264','-preset','veryfast',
                   '-crf','15','-threads','4','-g','120','-colorspace','bt709','-color_primaries','bt709',
                   '-color_trc','bt709','-movflags','+faststart',
                   '-metadata','title=阪神ジュベナイルフィリーズ 2026 ｜ 事前予想・展開A',
                   str(path.with_suffix('.partial.mp4'))]
            processes.append((mode,path,subprocess.Popen(cmd,stdin=subprocess.PIPE)))
        for i in range(n):
            if wait:
                stop = time.monotonic()+1800
                while not (root/'clean'/f'{i:04}.png').is_file():
                    time.sleep(.6)
                    if time.monotonic()>stop:
                        raise TimeoutError(i)
            frames = layout(root,i)
            for mode,path,process in processes:
                process.stdin.write(memoryview(frames[mode]))
            if i%25==0 or i==n-1:
                print(i,n,round(time.monotonic()-start,2),flush=True)
        for _,_,process in processes:
            process.stdin.close()
        for _,path,process in processes:
            if process.wait()!=0:
                raise RuntimeError(path)
            path.with_suffix('.partial.mp4').replace(path.with_suffix('.mp4'))
    finally:
        for _,_,process in processes:
            if process.poll() is None:
                process.terminate()
                process.wait()


def thumbnail(im):
    return cv.resize(im,(240,135),interpolation=cv.INTER_AREA)


def verify(root, preview, only):
    n = preview or 566
    report={}
    timings=read(root/'frames.json')
    indices=np.repeat(np.arange(n), [5]*n if preview else [5]*564+[4,1])
    if not preview and (len(indices)!=2825 or timings[indices[-1]]['src']!=5648):
        raise ValueError('End time')
    for mode,suffix in ([(1,'')] if preview or only else [(0,'-clean'),(1,'')]):
        path=path_for(root,preview,suffix).with_suffix('.mp4')
        stream=cv.VideoCapture(str(path))
        if not stream.isOpened() or stream.get(cv.CAP_PROP_FPS)!=60:
            raise ValueError(path)
        prev=-1
        peak = [0.,0]
        errors=[]
        for k,index in enumerate(indices):
            ok,img=stream.read()
            if not ok or img.shape!=(H,W,3):
                raise ValueError((path,k))
            if prev!=index:
                target=layout(root,index)[mode]
                thumb=thumbnail(target)
                wipe=cv.resize(target[INSET],(140,62),interpolation=cv.INTER_AREA)
                prev=index
            dif = cv.absdiff(thumbnail(img),thumb)
            detail = cv.absdiff(cv.resize(img[INSET],(140,62),interpolation=cv.INTER_AREA),wipe)
            err=max(float(dif.mean()),float(detail.mean()))
            errors.append(err)
            if err>peak[0]:
                peak=[err,k]
            if err>6.0:
                raise ValueError((path,k,'Unexpected content',err))
        if stream.read()[0]:
            raise ValueError('Additional video frame')
        stream.release()
        with path.open('rb') as fp:
            sha = hashlib.file_digest(fp,'sha256').hexdigest()
        report[path.name]=dict(sha256=sha,bytes=path.stat().st_size,frames=len(indices),poses=n,
                               rate=60,seconds=len(indices)/60,final_src=timings[-1 if not preview else n-1]['src'],
                               peak_error=peak,mean_error=float(np.mean(errors)))
        print(path.name,report[path.name],flush=True)
    name = 'test-checks.json' if preview else 'playback.json'
    (root/name).write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')


def main():
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('--ffmpeg',type=Path)
    p.add_argument('--preview',type=int)
    p.add_argument('--only-program',action='store_true')
    p.add_argument('--verify-only',action='store_true')
    p.add_argument('--follow',action='store_true')
    args=p.parse_args()
    if not args.verify_only:
        ffmpeg=args.ffmpeg or shutil.which('ffmpeg')
        if not ffmpeg:
            p.error('set --ffmpeg')
        encode(args.root,ffmpeg,args.preview,args.only_program,args.follow)
    verify(args.root,args.preview,args.only_program)


if __name__=='__main__':
    main()
