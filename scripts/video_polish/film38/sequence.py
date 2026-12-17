"""Presentation times (60 Hz) for the approved opening, gate, race and follow-through."""
import argparse
from pathlib import Path
import json
import math
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from field_inset import Inset, load, read, require, W, H
from film_delivery import RATE, HOLD, INTRO, POSE_RATE

GATE = 3 * POSE_RATE
START = (INTRO+GATE)*HOLD
RUNOUT = 2*RATE


def schedule(plan,frames):
    require((plan['fps'],plan['speed'],plan['start'])==(RATE,1,0),'Expected the native forecast')
    goal=plan['goal']
    require(plan['end']==goal+2*RUNOUT,'Incomplete post-finish samples')
    # Reserve the exact crossing as a pose. Avoid an extra one-frame pose
    # immediately before it if the native clock is off the ten-tick grid.
    end_regular=(goal+HOLD)//(2*HOLD)*2*HOLD
    source=[*range(-2*HOLD*GATE,end_regular,2*HOLD),*range(goal,plan['end'],2*HOLD)]
    # The first free stride is sampled four native ticks later, after the
    # haunches have passed both leaves of the stall. The next beat is unchanged.
    source[GATE+1]=14
    require([f['src'] for f in frames]==source and [f['i'] for f in frames]==list(range(len(frames))),
            'Missing gate or race poses')
    pts=[*range(0,INTRO*HOLD,HOLD),*(START+(j+1)//2 for j in source)]
    finish=START+(goal+1)//2
    require(pts[INTRO]==300 and pts[INTRO+GATE]==START and pts[-1]+HOLD==finish+RUNOUT,
            'Missing source times')
    require(all(a<b for a,b in zip(pts,pts[1:])),'Invalid presentation times')
    return pts,finish


def markers(plan,frames,pts):
    marks={'場内':0,'発走3秒前':pts[INTRO],'発走':START}
    for m in (1400,1000,600,400,200,100,0):
        idx=next(i for i,f in enumerate(frames) if max(h['at'] for h in f['field'])>=plan['race']['distance']-m)
        marks[f'残り{m:,}m' if m else '決勝線']=pts[INTRO+idx]
    return marks


class HomeStraight(Inset):
    labels_below=True


def diagrams(root):
    work=root/'work'
    frames=read(root/'frames.json')
    plan=read(work/'complete-plan.json')
    pts,finish=schedule(plan,frames)
    race=plan['race']
    require(race['id']=='2026120607040211' and race['distance']==1800 and len(race['horses'])==16,'Chukyo race mismatch')
    pitch=.25
    length,fps,horses,rows,route=load(work,pitch)
    data=read(work/'web.json')
    require(len(data)==plan['end']+1,'Expected full follow-through')
    for j in range(len(rows),len(data)):
        f=data[j]
        lead=max(h['at'] for h in f['field'])
        group={h['n']:(lead-h['at'],h['lane']) for h in f['field']}
        require(lead>=length and set(group)==set(horses) and abs(f['seconds']-j/fps)<1e-7,j)
        rows.append((lead,group))
    guide=HomeStraight.from_rows(length,fps,horses,rows,route,pitch)
    require(not guide.inner_right,'Expect left-handed course')
    folder=root/'inset'
    folder.mkdir(exist_ok=True)
    closest=W
    for f in frames[GATE:]:
        i,j=f['i'],f['src']
        head,group=guide.rows[j]
        require({h['n']:(head-h['at'],h['lane']) for h in f['field']}==group,('Field differs at',i))
        pos,span,x0,dx,anchors=guide.layouts[j]
        require(dx<0 and set(pos)==set(group) and all(18<=x<=W-18 and 84<=y<=H-18 for x,y in pos.values()),
                f'Incorrect direction or clipped numbers at {i}')
        lead=min(group,key=lambda n:group[n][0])
        require(anchors[lead][0]==max(x for x,y in anchors.values()),'Leader is not on the right')
        require(all(anchors[a][1]<=anchors[b][1] for a in pos for b in pos if group[a][1]<=group[b][1]),
                'Inside must be up')
        closest=min(closest,min(math.dist(pos[a],pos[b]) for a in pos for b in pos if a<b))
        guide.render(j).save(folder/f'{i:04d}.png',compress_level=1)
    report={'direction':'right','inside':'top','labels':len(horses),'min_sep':closest,
            'diagrams':len(frames)-GATE,'finish':finish,'count':pts[-1]+HOLD,
            'chapters':markers(plan,frames,pts),'pts':pts}
    (root/'overlay.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print({k:v for k,v in report.items() if k!='pts'})


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    diagrams(p.parse_args().root)
