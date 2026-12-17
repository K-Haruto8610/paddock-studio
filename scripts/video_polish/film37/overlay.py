"""Render horizontal diagrams against the original 1x forecast and race clock."""
from pathlib import Path
import argparse
import hashlib
import json
import math
import sys

from PIL import Image, ImageDraw
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from field_inset import Inset, W, H, read, require, inside_on_right, label


def web_route(course):
    # Course files are Blender (X, -Z, up) with a two-component outward unit normal.
    return [[x,y,-v,x+ox,y,-v-ov] for x,v,y,ox,ov in course['route']]


def directions(sets):
    result = {}
    for path in sorted(sets.glob('*/route.json')):
        course = read(path)
        right = inside_on_right(web_route(course),course['distance'],course['step'])
        require(right == (not course['left']), f"Unexpected direction for {path}")
        result[course['id']] = 'left' if right else 'right'
    require(len(result)==17, 'Expected all approved course sets')
    return result


def comparison(guide, sets, path):
    # For comparison only, put the same field on a left-handed route of the same length.
    tokyo = read(sets/'tokyo-turf-1600/route.json')
    require(guide.length==tokyo['distance'] and guide.inner_right, 'Expected Hanshin JF')
    src = next(j for j,(head,_) in enumerate(guide.rows) if head>=guide.length-350)
    example = Inset.from_rows(guide.length,guide.fps,guide.horses,guide.rows[:src+1],
                              web_route(tokyo),tokyo['step'])
    require(not example.inner_right, 'Expected left-handed Tokyo')
    for a,b in zip(guide.layouts,example.layouts):
        require(all(b[0][n]==(W-x,y) for n,(x,y) in a[0].items()),'Asymmetric chart')
    panel = Image.new('RGB',(2*W+84,H+124),'#f5f2ea')
    d = ImageDraw.Draw(panel)
    for k,(name,card) in enumerate([('右回り　阪神　｜　左へ進む',guide.render(src)),
                                    ('左回り　東京　｜　右へ進む',example.render(src))]):
        x = 28+(W+28)*k
        label(d,x/2,16,name,11,'#113a38',True,'l')
        panel.paste(card,(x,62),card)
    label(d,14,(H+91)/2,'内ラチ側は上、外側は下。向きの比較用に、どちらにも阪神JFの同じ隊列を表示しています。',9,'#325655',True,'l')
    panel.save(path)


def render(root,race,work,pitch,sets,example):
    require(root.resolve()!=race.resolve(),'Use a fresh folder')
    ticket = read(race/'direction.json')
    data = (race/'frames.json').read_bytes()
    require(hashlib.sha256(data).hexdigest()==ticket['frames_sha256'],'Race frames changed')
    for filename,digest in ticket['input_sha256'].items():
        require(hashlib.sha256((work/filename).read_bytes()).hexdigest()==digest,filename)
    frames = json.loads(data)
    sides = directions(sets)
    guide = Inset(work,pitch)
    motion = 'left' if guide.inner_right else 'right'
    require(motion==sides[ticket['course_key']] and guide.fps==ticket['source_fps'],'Route or clock mismatch')
    require(len(frames)==ticket['pose_count'] and frames[0]['src']==0 and frames[-1]['src']==len(guide.rows)-1,
            'Race endpoints or pose count differ')
    out = root/'inset'
    out.mkdir(exist_ok=True,parents=True)
    minimum, peak, previous = W, 0, None
    for i,f in enumerate(frames):
        j = f['src']
        head,group = guide.rows[j]
        require(i==f['i'] and group=={h['n']:(head-h['at'],h['lane']) for h in f['field']},
                f'Mismatched runners at pose {i}')
        pos,_,_,_,anchors = guide.layouts[j]
        require(set(pos)==set(group) and all(18<=x<=W-18 and 84<=y<=H-18 for x,y in pos.values()),
                f'Clipped label at pose {i}')
        minimum = min(minimum,min(math.dist(pos[a],pos[b]) for a in pos for b in pos if a<b))
        if previous:
            peak = max(peak,max(math.dist(pos[n],previous[n]) for n in pos))
        previous = pos
        lead = min(group,key=lambda n:group[n][0])
        edge = min if guide.inner_right else max
        require(anchors[lead][0]==edge(x for x,y in anchors.values()),'Wrong leading edge')
        guide.render(j).save(out/f'{i:04d}.png',compress_level=1)
    report = dict(directions=sides,course=ticket['course_key'],movement=motion,inner='top',
                  poses=len(frames),runners=len(guide.horses),minimum_spacing=minimum,max_step=peak)
    if example:
        comparison(guide,sets,example)
    (root/'overlay.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(report)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    for name in ('race','work','sets'):
        p.add_argument('--'+name,type=Path,required=True)
    p.add_argument('--pitch',type=float,required=True)
    p.add_argument('--example',type=Path)
    render(**vars(p.parse_args()))
