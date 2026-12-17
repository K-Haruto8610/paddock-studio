"""Finish the left-handed Champions Cup and verify decoded frames against the pose clock."""
import argparse
import hashlib
from pathlib import Path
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
        check_images(root / folder, first, size)
    for row in rows:
        name=f"{row['i']:04}.png"
        clean=root/'clean'/name
        for source in [root/d/name for d in ('plates','horse-final')]+[root/'depth'/clean.with_suffix('.hdr').name]:
            require(clean.stat().st_mtime_ns>=source.stat().st_mtime_ns,('Recompose',name,source))
    return rows,pts,finish,marks


def deliver(root, ffmpeg):
    rows, pts, finish, marks = check(root)
    total = finish + RUNOUT
    keys = ','.join(f'{k/RATE:.6f}' for k in marks.values())

    def writer(path):
        return stream_encoder(ffmpeg, path, expression(pts), total, keys, 'チャンピオンズカップ 2026 ｜ モデル予想')

    finish_movies(root, TITLE, pts, lambda k: image_pair(root, k), writer if ffmpeg else None,
                  frame_count=total, launch=START, last_source=rows[-1]['src'], page=player(marks),
                  metadata=dict(waiting_poses=GATE, goal_frame=finish, runout_frames=RUNOUT, chapters=marks))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    mode=p.add_mutually_exclusive_group(required=True)
    mode.add_argument('--ffmpeg',type=Path)
    mode.add_argument('--verify-only',action='store_true')
    args=p.parse_args()
    deliver(args.root,args.ffmpeg)
