"""Prepare a private UE project and shoot the gate, course and opening for a race."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from film36 import props
from film38 import check_gate, opening


def read(path):
    return json.loads(path.read_bytes())


def write(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf8')


def cuts(base):
    """Camera marks in physical metres in the local frame of each venue's stand and LED."""
    def anchor(prefix,handedness):
        mesh, = [m for m in base['meshes'] if m['name'].startswith(prefix)]
        tr, = mesh['transforms']
        x,y,h,_,_,z,w = tr[:7]
        a,b = handedness*(w*w-z*z),handedness*2*z*w
        def point(dx,up,dy):
            return (x*.01+a*dx-b*dy,h*.01+up,y*.01+b*dx+a*dy)
        return point
    stand = anchor('SM_Stand_',-1)
    led = anchor('SM_Slot_16_',1)
    return (
        ('stand',stand(-50,39,-153),stand(-18,10,-27),34,
                 stand(-18,29,-130),stand(-3,9,-22),34),
        ('led',led(6,28.6,54),led(17.4,10.85,0),26.5,
               led(18,28,47),led(17.4,10.75,0),29),
    )


def project(root, archive, job):
    """Copy the approved UE package once. A partial copy cannot be used for shooting."""
    src = archive/'UE59/Paddock'
    dst = root/'Paddock'
    key = job['course_key']
    name = key.replace('-','_')+'.umap'
    sha = read(HERE/'ue_review/approvals.json')['courses'][key]['umap_sha256']
    if hashlib.sha256((src/'Content/Courses'/name).read_bytes()).hexdigest()!=sha:
        raise ValueError('Approved level mismatch')
    stamp = root/'stage.json'
    identity = dict(course=key,umap=sha,race=job['race_id'],route=job['route_sha256'])
    if stamp.exists():
        if identity!=read(stamp) or not (dst/'Paddock.uproject').is_file():
            raise ValueError('Different or incomplete UE installation')
        return
    if dst.exists():
        raise ValueError('Use a new directory for the shooting project')
    (dst/'Config').mkdir(parents=True)
    shutil.copytree(src/'Content',dst/'Content')
    shutil.copyfile(src/'Paddock.uproject',dst/'Paddock.uproject')
    shutil.copyfile(HERE/'ue_courses/DefaultEngine.ini',dst/'Config/DefaultEngine.ini')
    write(stamp,identity)


def prepare(args,job):
    root = args.root
    project(root,args.archive,job)
    source = args.archive/'export'
    tmp = root/'temp'
    tmp.mkdir(exist_ok=True)
    def blender(script,*params):
        subprocess.run([args.blender,'-b','--factory-startup','--python-exit-code','1',
                        '-P',HERE/script,'--',*params],check=True,
                       env=dict(os.environ,TEMP=str(tmp),TMP=str(tmp)))
    blender('racefilm/rig.py',root,source)
    props.prepare(root,source)
    season = read(root/'inputs/settings.json')['season']
    if any(not season[k]['leaf'] for k in ('zelkova','enkianthus')):
        blender('film36/winter.py',root/'winter')


def shoot(args, intro):
    root = args.root
    manifest = root/'installed.json'
    paths = ('job.json','inputs/settings.json','props/equipment.json','props/clearance.json',
             'props/ground.json','props/palette.json','stage.json')
    identity = {f:hashlib.sha256((root/f).read_bytes()).hexdigest() for f in paths}
    installed = manifest.exists() and read(manifest)==identity
    if not installed and intro:
        raise ValueError('Shoot the race first to install the selected equipment')
    cmd = ['pwsh','-NoProfile','-File',HERE/'film36/shoot.ps1','-Root',root,
           '-Mode','render' if installed else 'install','-RaceFilm',
           '-Job','opening' if intro else 'course','-Cache',args.archive]
    if intro:
        cmd.append('-Intro')
    elif args.indices:
        cmd += ['-Frames',' '.join(map(str,sorted(set(args.indices)|{0,35,36})))]
    subprocess.run(cmd,check=True)
    if not intro:
        write(root/'gate-check.json',check_gate.inspect(root))
        write(manifest,identity)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('action',choices=['plan','prepare','shoot','intro'])
    p.add_argument('--indices',nargs='+',type=int)
    p.add_argument('--archive',type=Path,default=Path('D:/AS35'))
    p.add_argument('--blender',type=Path,default=Path('C:/Program Files/Blender Foundation/Blender 5.3/blender.exe'))
    args = p.parse_args()
    if args.indices and (args.action!='shoot' or min(args.indices)<0):
        p.error('--indices is for nonnegative race poses only')
    args.root = root = args.root.resolve()
    args.archive = args.archive.resolve()
    job = read(root/'job.json')
    base = read(args.archive/'export'/(job['course_key']+'.json'))
    if base['route_sha256']!=job['route_sha256'] or base['id']!=job['course_key']:
        raise ValueError('Course path mismatch')
    if args.action=='plan':
        opening.prepare(root,'plan',cuts(base))
    if args.action=='prepare':
        prepare(args,job)
    if args.action=='shoot':
        shoot(args,False)
    if args.action=='intro':
        shoot(args,True)
        opening.prepare(root,'finish',cuts(base))


if __name__=='__main__':
    main()
