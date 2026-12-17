"""Capture two 2.5 s camera moves on a private copy of the dressed Hanshin JF level."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import math
from pathlib import Path
import sys

import cv2 as cv
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]/'scripts/video_polish/film36'))
from compose import HEIGHT, WIDTH, plate

# Web coordinates (x, up, z) in metres and vertical angle in degrees.
# Each camera and its aim move in 3D. The second favours the lit half of slot 16.
CUTS = (
    ('stand', (-205, 39, 121), (-163, 8, 226), 35, (-177, 29, 133), (-149, 7, 226), 35),
    ('led', (-55, 27.5, 211), (-45.8, 9.8, 157), 26.5, (-45.5, 26.8, 204), (-45.8, 9.75, 157), 29),
)
POSES_PER_CUT = 30


def cameras(cuts=CUTS):
    rows = []
    for k, (subject, start, aim, lens, end, to, angle) in enumerate(cuts):
        for j in range(POSES_PER_CUT):
            u = j/(POSES_PER_CUT-1)
            # Constant glide through the middle, slightly eased at the cut.
            t = u - .4*math.sin(math.tau*u)/math.tau
            eye = np.add(start, np.subtract(end, start)*t).tolist()
            target = np.add(aim, np.subtract(to, aim)*t).tolist()
            rows.append(dict(i=len(rows), cut=100+k, subject=subject, eye=eye, target=target,
                             fov=lens+(angle-lens)*t, focus=math.dist(eye,target)))
    return rows


def render_one(root, out, frame):
    name = f"{frame['i']:04d}"
    raw = cv.imread(str(root/'depth'/f'{name}.hdr'), cv.IMREAD_UNCHANGED)
    if raw is None or raw.shape != (HEIGHT,WIDTH,3):
        raise ValueError('Missing depth '+name)
    depth = raw[:,:,2]*.01
    # Sky is unlit in the miniature studio. It must stay outside both shots.
    if not np.all((depth>0.) & (depth<600.)):
        raise ValueError('Camera sees outside the set at '+name)
    rgb, _ = plate(root/'plates'/f'{name}.png',depth,frame['focus'])
    if frame['subject']=='led':
        # Increase the luminosity of the actual orange diodes, retaining
        # their gaps. Reject any shot with clipped or unlit legends.
        b,g,r = cv.split(rgb)
        active = (r>105) & (g<r*.66) & (b<r*.34)
        y,x = np.where(active)
        if len(x)<15000 or x.min()<80 or x.max()>=WIDTH-80 or y.min()<40 or y.max()>=HEIGHT-40:
            raise ValueError('Check LED readability '+name)
        hot = cv.GaussianBlur(active.astype('f'), (0,0), 1.3)
        halo = cv.GaussianBlur(hot, (0,0), 7.)
        rgb = cv.add(rgb, np.uint8((hot+.28*halo)[:,:,None]*[3,36,54]))
    output = out/f'{name}.png'
    if not cv.imwrite(str(output),rgb,[cv.IMWRITE_PNG_COMPRESSION,1]):
        raise RuntimeError(output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=['plan','finish'])
    parser.add_argument('root',type=Path)
    parser.add_argument('--out',type=Path)
    args = parser.parse_args()
    root = args.root.resolve()
    frames = root/'frames.json'
    rows = cameras()
    if not (root/'Paddock/Paddock.uproject').is_file():
        raise ValueError('Copy the dedicated JF shoot into a new directory')
    if args.mode=='plan':
        if frames.exists() and len(json.loads(frames.read_bytes())) != len(rows):
            raise ValueError('Do not overwrite the race cameras')
        frames.write_text(json.dumps(rows,indent=2)+'\n',encoding='utf8')
        print('Planned',len(rows),'poses for UE in',root)
        return
    if args.out is None or json.loads(frames.read_bytes())!=rows:
        raise ValueError('Expected matching camera plan and --out')
    out = args.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    if out in (root/'plates',root/'depth') or any(p.stem not in {f"{r['i']:04d}" for r in rows}
                                                for p in out.glob('*.png')):
        raise ValueError('Use a separate output directory')
    with ThreadPoolExecutor(max_workers=2) as workers:
        list(workers.map(lambda f: render_one(root,out,f),rows))
    print('Intro',len(rows),'poses at 12/s,',WIDTH,'x',HEIGHT,out)


if __name__=='__main__':
    main()
