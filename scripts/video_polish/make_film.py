"""Prepare, shoot or revise a saved race without selecting a race-specific script."""
import argparse
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from racefilm.clock import GATE, INTRO, sources

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from production_memory import has_headroom

REPO = HERE.parents[1]
SOURCE = HERE/'racefilm/source.mjs'
BLENDER = REPO/'blender'
FROZEN = ('job.json','inputs/entries.json','inputs/forecast.json','inputs/settings.json',
          'inputs/race.json','work/complete-plan.json','work/web.json','work/route.json')


def read(path):
    return json.loads(path.read_bytes())


def freeze(previous, dest):
    """For a revision reuse only immutable inputs. Do not inherit geometry caches or movies."""
    ticket = read(previous/'direction.json')
    job = read(previous/'job.json')
    if (ticket['race_id'],ticket['variant']) != (job['race_id'],job['variant']):
        raise ValueError('Different shoot and saved plan')
    for name in FROZEN:
        path = previous/name
        if sha256(path.read_bytes()).hexdigest() != ticket['sources'][name]:
            raise ValueError(f'Input changed since this shoot: {path}')
    for name in FROZEN:
        target = dest/name
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(previous/name,target)
    if 'camera.json' in ticket['sources']:
        camera = previous/'camera.json'
        if sha256(camera.read_bytes()).hexdigest()!=ticket['sources']['camera.json']:
            raise ValueError('Edited camera settings on the original shoot')
        return read(camera)
    return {}


def proof_poses(ticket, goal):
    arrival = sources(goal).index(goal)
    selected = {0,GATE-1,GATE,GATE+1,arrival-1,arrival,arrival+6,ticket['pose_count']-1}
    for shot in ticket['shots']:
        selected.add((shot['start']+shot['stop'])//2)
        selected.update(shot['changes'])
    return sorted(selected)


def executable(explicit):
    if explicit:
        return explicit.resolve(strict=True)
    exe=shutil.which('ffmpeg')
    if exe:
        return Path(exe)
    # This workstation also keeps a bundled Windows binary with the local exports.
    library=REPO.parent/'paddock-studio/outputs/video-polish'
    files=sorted(library.glob('*/*/work/lib/imageio_ffmpeg/binaries/ffmpeg*.exe'))
    if len(files)!=1:
        raise ValueError('Specify --ffmpeg PATH or install FFmpeg on PATH')
    return files[0]


def verify_contact_sheet(root, indices):
    from PIL import Image
    from film38.encode import image_pair
    shots=[0,INTRO//2,*(INTRO+i for i in indices)]
    sheet=Image.new('RGB',(1440,270*((len(shots)+2)//3)), '#172723')
    for j,k in enumerate(shots):
        frame=image_pair(root,k)[0]
        tile=Image.fromarray(frame[:,:,::-1]).resize((480,270),Image.Resampling.LANCZOS)
        sheet.paste(tile,(480*(j%3),270*(j//3)))
    sheet.save(root/'preview.jpg',quality=95,subsampling=0)


def run(args):
    env=dict(os.environ,PADDOCK_PYTHON=sys.executable,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    def invoke(*cmd):
        print('>',*cmd,flush=True)
        subprocess.run([str(c) for c in cmd],check=True,cwd=REPO,env=env)

    pace=['--pace',args.pace.resolve()] if args.pace else []
    if args.list:
        invoke('node',SOURCE,'--list',args.sets.resolve(),*pace)
        return
    if args.verify:
        root=args.verify.resolve(strict=True)
        if not (root/'job.json').is_file():
            raise ValueError('Expected a racefilm project')
        invoke(sys.executable,'-B',HERE/'film38/encode.py',root,'--verify-only')
        return
    root=(args.out or Path('D:/PaddockFilms')/datetime.now().strftime('%Y%m%d-%H%M%S-%f')).resolve()
    root.mkdir(parents=True,exist_ok=False)
    print('清書用の保存先',root,flush=True)
    tmp=root/'temp'
    tmp.mkdir()
    env.update(TEMP=str(tmp), TMP=str(tmp))
    def py(path,*params):
        invoke(sys.executable,'-B',path,root,*params)

    def blend(path,*params):
        invoke(args.blender,'-b','--factory-startup','--python-exit-code','1','-P',path,'--',root,*params)

    def stage(action,*params):
        py(BLENDER/'racefilm/stage.py',action,'--archive',args.archive.resolve(),
           '--blender',args.blender,*params)

    if args.revise:
        zoom=freeze(args.revise.resolve(strict=True),root)
    else:
        invoke('node',SOURCE,root,args.race,args.variant,args.sets.resolve(),*pace)
        zoom={}
    zoom.update({label:float(value) for label,value in args.zoom})
    if zoom:
        (root/'camera.json').write_text(json.dumps(zoom,ensure_ascii=False,allow_nan=False),encoding='utf8')
    job=read(root/'job.json')
    plan=read(root/'work/complete-plan.json')
    blend(HERE/'racefilm/director.py')
    ticket=read(root/'direction.json')
    for shot in ticket['shots']:
        if shot['requested_zoom']!=1:
            print('カメラ倍率',shot['cut'],shot['kind'],'指定',shot['requested_zoom'],
                  '適用',shot['applied_zoom'],flush=True)
    selected=proof_poses(ticket,plan['goal'])
    print(job['race_id'],job['variant'],job['course_key'],ticket['frame_count'],'frames',flush=True)
    stage('plan')
    py(HERE/'film38/sequence.py')
    if args.until=='plan':
        print(root/'direction.json')
        return
    preview=args.until=='preview'
    ffmpeg=None if preview else executable(args.ffmpeg)
    py(BLENDER/'film38/horse_materials.py','--from-plan')
    stage('prepare')
    blend(BLENDER/'film38/horse_gate.py')
    frames=root/'frames.json'
    actor=root/'horse-final'
    checks=[frames,'--out',root/'horse-contacts.json','--evaluated',*selected]
    blend(BLENDER/'film36/check_horses.py',*checks)
    indices=['--indices',*selected] if preview else []
    stage('shoot',*indices)
    stage('intro')
    poses=selected
    if preview and plan['race']['surface']=='ダート':
        # Dirt imprints need contact reports from the previous eleven poses.
        poses=sorted({j for i in selected for j in range(max(0,i-11),i+1)})
    blend(BLENDER/'film36/horse.py',frames,actor,'--samples',6,*(['--indices',*poses] if preview else []))
    if not preview:
        blend(BLENDER/'film36/check_horses.py',*checks,'--reports',actor)
    workers = 8 if has_headroom() else 2
    py(HERE/'film38/compose.py','--workers',workers,*indices)
    verify_contact_sheet(root,selected)
    print(root/'preview.jpg',flush=True)
    if not preview:
        py(HERE/'film38/encode.py','--ffmpeg',ffmpeg)
        print(root/'index.html')


def parse(argv):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('race',nargs='?')
    p.add_argument('variant',nargs='?')
    mode=p.add_mutually_exclusive_group()
    mode.add_argument('--list',action='store_true')
    mode.add_argument('--revise',type=Path,metavar='ORIGINAL')
    mode.add_argument('--verify',type=Path,metavar='FILM')
    p.add_argument('--out',type=Path,help='New directory. Never overwrites a previous film.')
    p.add_argument('--until',choices=['plan','preview','full'],default='full')
    p.add_argument('--zoom',nargs=2,action='append',default=[],metavar=('SHOT','FACTOR'))
    p.add_argument('--pace',type=Path)
    p.add_argument('--sets',type=Path,default=REPO.parent/'work/AS34-courses')
    p.add_argument('--archive',type=Path,default=Path('D:/AS35'))
    p.add_argument('--ffmpeg',type=Path)
    p.add_argument('--blender',type=Path,default=Path('C:/Program Files/Blender Foundation/Blender 5.3/blender.exe'))
    a=p.parse_args(argv)
    if a.list or a.revise or a.verify:
        if a.race or a.variant or (a.pace and not a.list):
            p.error('Pass a race and variant only for a new shoot')
    elif not a.race or not a.variant:
        p.error('Specify a race name and a saved variant, or --list')
    if (a.list or a.verify) and (a.out or a.zoom or a.until!='full'):
        p.error('These options require a new shoot or a revision')
    a.blender=a.blender.resolve()
    return a


if __name__=='__main__':
    run(parse(sys.argv[1:]))
