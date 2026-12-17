"""Presentation times (60 Hz) for the approved opening, gate, race and follow-through."""
import argparse
from pathlib import Path
import json
import math
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from field_inset import Inset, load, read, require, W, H
from racefilm.clock import RATE, HOLD, INTRO, GATE, START, RUNOUT, sources


def schedule(plan,frames):
    require((plan['fps'],plan['speed'],plan['start'])==(RATE,1,0),'Expected the native forecast')
    goal=plan['goal']
    require(plan['end']>=goal+2*RUNOUT,'Incomplete post-finish samples')
    source=sources(goal)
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
    checkpoints = reversed(range(600, plan['race']['distance'], 400))
    for m in (*checkpoints,400,200,100,0):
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
    if (root/'job.json').is_file():
        job=read(root/'job.json')
        require(job['race_id']==race['id'] and job['variant']==plan['variant'],'Wrong diagram inputs')
        left=job['left']
    else:
        require(race['id']=='2026120607040211' and race['distance']==1800 and len(race['horses'])==16,'Chukyo race mismatch')
        left=True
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
    require(guide.inner_right is not left,'Course and diagram disagree')
    folder=root/'inset'
    folder.mkdir(exist_ok=True)
    closest=W
    for f in frames[GATE:]:
        i,j=f['i'],f['src']
        head,group=guide.rows[j]
        require({h['n']:(head-h['at'],h['lane']) for h in f['field']}==group,('Field differs at',i))
        pos,span,x0,dx,anchors=guide.layouts[j]
        require((dx<0 if left else dx>0) and set(pos)==set(group) and all(18<=x<=W-18 and 84<=y<=H-18 for x,y in pos.values()),
                f'Incorrect direction or clipped numbers at {i}')
        lead=min(group,key=lambda n:group[n][0])
        edge=max if left else min
        require(anchors[lead][0]==edge(x for x,y in anchors.values()),'Leader is on the wrong side')
        require(all(anchors[a][1]<=anchors[b][1] for a in pos for b in pos if group[a][1]<=group[b][1]),
                'Inside must be up')
        closest=min(closest,min(math.dist(pos[a],pos[b]) for a in pos for b in pos if a<b))
        guide.render(j).save(folder/f'{i:04d}.png',compress_level=1)
    report={'direction':'right' if left else 'left','inside':'top','labels':len(horses),'min_sep':closest,
            'diagrams':len(frames)-GATE,'finish':finish,'count':pts[-1]+HOLD,
            'chapters':markers(plan,frames,pts),'pts':pts}
    (root/'overlay.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print({k:v for k,v in report.items() if k!='pts'})


if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    diagrams(p.parse_args().root)
