"""Bake a linear contact texture from the exported instance bounds and transforms.

Run with the paddock venv: python contact.py EXPORT [kyoto-outer-1600 ...]
Apply to Field and Courses only. Sample at (AbsoluteWorldPosition.xy+66000)/132000,
with sRGB disabled and clamped UVs. Mesh coordinates and the atlas domain are cm.
"""
import argparse
from collections import Counter
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image


SIZE = 2048
DOMAIN = 66000.
PITCH = 2*DOMAIN/SIZE
CENTRES = ((np.arange(SIZE, dtype=np.float32)+.5)*PITCH - DOMAIN)


def kind(mesh):
    group, name = mesh['group'], mesh['name']
    if group == 'Start.Gate.Study':
        return 'gate'
    if group == 'Course.Equipment' and name.startswith('SM_Slot_'):
        return 'slot'
    if group == 'Orchard' and name.startswith(('SM_Zelkova_', 'SM_PS_')):
        return 'tree'
    if group.startswith('Facilities.'):
        if name.startswith('SM_Stand_'):
            return 'stand'
        if name.startswith('SM_Visitors_'):
            return 'crowd'
        if name.startswith('SM_Fuchu_GreatTree_'):
            return 'tree'
        if name.startswith(('SM_Pompoms_', 'SM_Garden_')):
            return 'bush'
    # Skip whole-field batches containing disjoint objects and the racing strips.
    return None


def footprint(atlas, role, lo, hi, transform):
    x, y, _, qx, qy, z, w, sx, sy, _ = transform
    if abs(qx)+abs(qy) > 1.e-5 or abs(z*z+w*w-1) > 1.e-5:
        raise ValueError('expected a normalized rotation around UE Z')
    a, b = (hi[0]-lo[0])*sx*.5, (hi[1]-lo[1])*sy*.5
    if min(a,b) <= 0:
        raise ValueError('degenerate footprint')
    u, v = (hi[0]+lo[0])*sx*.5, (hi[1]+lo[1])*sy*.5
    cos, sin = w*w-z*z, 2*z*w
    cx, cy = x+u*cos-v*sin, y+u*sin+v*cos
    margin = {'stand':3200., 'gate':780., 'tree':2.5*max(a,b),
              'crowd':255., 'slot':900., 'bush':1.5*max(a,b)}[role]
    rx = abs(a*cos)+abs(b*sin)+margin
    ry = abs(a*sin)+abs(b*cos)+margin
    xa, xb = np.searchsorted(CENTRES, [cx-rx,cx+rx])
    ya, yb = np.searchsorted(CENTRES, [cy-ry,cy+ry])
    if xa >= xb or ya >= yb:
        raise ValueError('instance outside atlas')
    dx, dy = CENTRES[None, xa:xb]-cx, CENTRES[ya:yb, None]-cy
    # Rotate texel centres back onto the principal axes of this object.
    p = dx*cos+dy*sin
    q = dy*cos-dx*sin
    if role == 'tree':
        canopy = .32*np.exp(-.69*((p/a)**2+(q/b)**2))
        stem = .29*np.exp(-.5*((p+u)**2+(q+v)**2)/(.25*min(a,b))**2)
        dark = canopy+stem
    elif role in ('crowd','bush'):
        spread = .88 if role == 'crowd' else .79
        dark = .40*np.exp(-.5*((p/a)**2+(q/b)**2)/spread**2)
    else:
        # Tight contact under flat feet and a wider penumbra along the edges.
        soft = {'stand':710., 'gate':153., 'slot':215.}[role]
        core = np.maximum(np.abs(p)-a*.94,0.)**2 + np.maximum(np.abs(q)-b*.89,0.)**2
        dark = .16*np.exp(-.5*core/soft**2) + .29*np.exp(-.5*core/(soft*.4)**2)
    # The four modules form one gate. Take the union, not their product, in
    # overlapping footprints to avoid dark seams and over-blackened foliage.
    buf = atlas[ya:yb, xa:xb]
    np.maximum(buf, dark, out=buf)


def bake(src):
    info = json.loads(src.read_text(encoding='utf-8'))
    if info['id'] != src.stem:
        raise ValueError(src)
    atlas = np.zeros((SIZE,SIZE), dtype=np.float32)
    counts = Counter()
    for mesh in info['meshes']:
        role = kind(mesh)
        if role:
            for t in mesh['transforms']:
                footprint(atlas, role, mesh['lo'], mesh['hi'], t)
                counts[role] += 1
    if (counts['gate'] != 4 or counts['stand'] != 1 or counts['slot'] != 6 or
            not min(counts['tree'],counts['crowd'],counts['bush'])):
        raise ValueError((src, counts))
    grey = np.rint((1-atlas)*255).astype(np.uint8)
    path = src.with_name('AO_'+src.stem.replace('-','_')+'.png')
    tmp = path.with_suffix('.part')
    Image.fromarray(grey).convert('RGB').save(tmp, format='PNG', compress_level=2)
    tmp.replace(path)
    print(path.name, dict(counts), 'range', int(grey.min()), int(grey.max()), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('export', type=Path)
    parser.add_argument('ids',nargs='*')
    args = parser.parse_args()
    keys = args.ids or sorted(p.stem for p in args.export.glob('*-*.json'))
    if not args.ids and len(keys) != 17:
        raise ValueError(f'expected 17 course manifests, got {len(keys)}')
    for key in keys:
        bake(args.export/(key+'.json'))


if __name__ == '__main__':
    main()
