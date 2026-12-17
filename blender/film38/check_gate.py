"""Check the 16 actual door panels against the captured UE scene depth."""
import argparse
import json
from pathlib import Path
import sys

import numpy as np
import cv2 as cv

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts/video_polish'))
from film36.compose import camera, read


def inspect(root):
    rows = read(root/'frames.json')
    entry = read(root/'work/web.json')[0]['field']
    parts = read(root/'props/equipment.json')
    gate = parts['items'][0]
    job = read(root/'job.json') if (root/'job.json').exists() else None
    if ((job is None and len(entry)!=16) or (job and job['race_id']!=parts['id'])
            or gate['role']!='Gate' or gate['name']==parts['closed']['name']
            or [h['n'] for h in entry]!=[x[0] for x in parts['cards']]):
        raise ValueError('Expected two gate states and a matching stall for every entrant')
    a,b = np.asarray(read(root/'work/route.json')[:2])
    run = b[:3]-a[:3]
    run /= np.linalg.norm(run)
    out = a[3:]-a[:3]
    up = np.cross(run,-out)
    if up[1]<0:
        up = -up
    # An off-centre point on the knee pad of each lane's front leaf. The
    # camera strikes the pad when closed and sees the stall floor when open.
    pitch,depth,_ = gate['transforms'][0][7:]
    points = np.asarray([h['p'] for h in entry]) + run*(1.32*depth) + up*.53 + out*(.115*pitch)
    result = []
    for i in (0,35,36):
        row = rows[i]
        if row['i']!=i or (row['src']<0)!=(i<36):
            raise ValueError(('gate timing',i))
        project,_ = camera(row)
        xy,z = project(points)
        x,y = np.rint(xy).astype(int).T
        field = cv.imread(str(root/'depth'/f'{i:04d}.hdr'), cv.IMREAD_UNCHANGED)
        if (field is None or field.shape!=(1080,1920,3) or np.min(x)<0 or np.min(y)<0
                or np.max(x)>=1920 or np.max(y)>=1080):
            raise ValueError(('missing gate depth',i))
        delta = field[y,x,2]*.01-z
        if not np.all(delta<0 if i<36 else delta>0):
            raise ValueError(('door state',i,delta))
        result.append(dict(i=i,doors='closed' if i<36 else 'open',count=len(delta),
                           offset_m=[float(delta.min()),float(delta.max())]))
    return result


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    print(json.dumps(inspect(parser.parse_args().root),indent=2))
