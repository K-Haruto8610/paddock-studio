"""Finish a gate-to-runout film and verify its two versions against the pose clock."""
import argparse
import hashlib
from html import escape
from pathlib import Path
from string import Template
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from film_delivery import check_images, compose_pair, finish_movies, stream_encoder
from film38.sequence import read, require, schedule, markers, INTRO, START, RATE, HOLD, GATE, RUNOUT

TITLE = 'Champions-Cup-2026'


def image_pair(root, k):
    return compose_pair(root, root, k, waiting_poses=GATE)


def expression(pts):
    # FFmpeg consumes a stream of 12 poses per second. Shift subsequent
    # presentation timestamps once per non-standard hold, including the goal.
    expr=f'{HOLD}*N'
    for i,(a,b) in enumerate(zip(pts,pts[1:]),1):
        delta=b-a-HOLD
        if delta:
            expr+=f'{delta:+}*gte(N,{i})'
    return expr


def player(marks, stem, card, variant, left):
    buttons='\n'.join(f'<button data-k="{k}">{escape(name)}</button>' for name,k in marks.items())
    template=Template(Path(__file__).with_name('index.html').read_text(encoding='utf8'))
    day=card['date']
    fields=dict(stem=stem, race=card['race'], date=f'{day[:4]}.{day[4:6]}.{day[6:]}',
                venue=card['venue'], round=f"{int(card['race_id'][-2:])}R", variant=variant,
                surface=card['surface'], metres=f"{card['metres']:,}m", turn='左回り' if left else '右回り',
                runners=str(len(card['cards'])), weather=card['weather'], going=card['going'])
    return template.substitute({k:escape(v) for k,v in fields.items()}).replace('<!-- CHAPTERS -->',buttons)


def publication(root, plan):
    if not (root/'job.json').is_file():
        require(plan['race']['id']=='2026120607040211','Missing job.json')
        card=dict(race_id=plan['race']['id'],date='20261206',venue='中京',race='チャンピオンズカップ',
                  surface='ダート',metres=1800,cards=plan['race']['horses'],weather='曇',going='重')
        return TITLE,card,True
    job,card=read(root/'job.json'),read(root/'inputs/race.json')
    require(job['race_id']==plan['race']['id']==card['race_id'] and job['variant']==plan['variant']
            and job['variant_key'] in ('normal','A','B','C') and len(card['race_id'])==16
            and card['race_id'].isdigit(),'Film identity')
    return job['race_id']+'-'+job['variant_key'],card,job['left']


def check(root):
    plan=read(root/'work/complete-plan.json')
    rows=read(root/'frames.json')
    ticket=read(root/'direction.json')
    require(ticket['frames_sha256']==hashlib.sha256((root/'frames.json').read_bytes()).hexdigest(),'Stale cameras')
    pts,finish=schedule(plan,rows)
    marks=markers(plan,rows,pts)
    chart=read(root/'overlay.json')
    stem,card,left=publication(root,plan)
    require(pts==chart['pts'] and chart['chapters']==marks and chart['direction']==('right' if left else 'left'),'Diagram timing')
    require(ticket['frame_count']==finish+RUNOUT==pts[-1]+HOLD and marks['決勝線']==finish,'End timing')
    if stem==TITLE:
        require(len(rows)==695,'Expected Chukyo 2026')
    else:
        require(ticket['race_id']==card['race_id'] and ticket['variant']==plan['variant']
                and ticket['pose_count']==len(rows),'Wrong shoot')
        for key,value in ticket['sources'].items():
            require(hashlib.sha256((root/key).read_bytes()).hexdigest()==value,('Changed source',key))
    for folder,first,size in [('intro',0,INTRO),('clean',0,len(rows)),('inset',GATE,len(rows))]:
        check_images(root / folder, first, size)
    for row in rows:
        name=f"{row['i']:04}.png"
        clean=root/'clean'/name
        if stem!=TITLE:
            report=read(clean.with_suffix('.json'))
            require(report['src']==row['src'] and not report['inset_pixels'] and
                    report['actor_pixels']>0 and report['occluded']<1, ('Review image',name))
        for source in [root/d/name for d in ('plates','horse-final')]+[root/'depth'/clean.with_suffix('.hdr').name]:
            require(clean.stat().st_mtime_ns>=source.stat().st_mtime_ns,('Recompose',name,source))
    return rows,pts,finish,marks


def deliver(root, ffmpeg):
    rows, pts, finish, marks = check(root)
    plan=read(root/'work/complete-plan.json')
    stem,card,left=publication(root,plan)
    title=f"{card['race']} {card['date'][:4]} ｜ {plan['variant']}"
    total = finish + RUNOUT
    keys = ','.join(f'{k/RATE:.6f}' for k in marks.values())

    def writer(path):
        return stream_encoder(ffmpeg, path, expression(pts), total, keys, title)

    finish_movies(root, stem, pts, lambda k: image_pair(root, k), writer if ffmpeg else None,
                  frame_count=total, launch=START, last_source=rows[-1]['src'],
                  page=player(marks,stem,card,plan['variant'],left),
                  metadata=dict(waiting_poses=GATE, goal_frame=finish, runout_frames=RUNOUT, chapters=marks))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--ffmpeg',type=Path)
    mode.add_argument('--verify-only',action='store_true')
    args=p.parse_args()
    deliver(args.root,args.ffmpeg)
