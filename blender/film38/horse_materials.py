"""Bind forecast runners to their production silks, number and coat.

Run from paddock-assets with the project Python and Node dependencies:
python -B blender/film38/horse_materials.py D:/AS38
python -B blender/film38/horse_materials.py ROOT --from-plan
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pymysql

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'blender/racefilm'))
from horse_data import bind_entries, match_plan

RACE = '2026120607040211'


def read(path):
    return json.loads(path.read_bytes())


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf8')


def entries(plan=None):
    sys.path.insert(0, os.environ.get('KEIBA_SOURCE','C:/Users/jouza/Downloads/keiba-yosou/mykeiba'))
    from backend.config import settings
    race_id = RACE if plan is None else plan['id']
    if plan is not None:
        race=plan
    else:
        races = read(ROOT/'public/data/forecasts.json')['races']
        race, = [x for x in races if x['id']==race_id]
        registered = read(ROOT/'app/raceSilks.json')
        for horse in race['horses']:
            if not (horse.get('ownerCode') or horse.get('silkLabel')):
                horse.update(registered[f"{race_id}/{horse['number']}/{horse['name']}"])
        if (race['distance'], race['venueCode'], len(race['horses'])) != (1800, '07', 16):
            raise ValueError('Unexpected Champions Cup field')
    with pymysql.connect(**settings.pymysql_kwargs, cursorclass=pymysql.cursors.DictCursor) as db, db.cursor() as cur:
        cur.execute("""
            SELECT r.RACE_CODE,r.KEIBAJO_CODE,r.KYORI,r.TRACK_CODE,
                   u.UMABAN,u.WAKUBAN,u.BAMEI,u.MOSHOKU_CODE,u.BLINKER_SHIYO_KUBUN,u.DATA_KUBUN,u.IJO_KUBUN_CODE,
                   u.BANUSHI_CODE,u.FUKUSHOKU_HYOJI,m.MOSHOKU_CODE AS master_coat
              FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE)
              LEFT JOIN kyosoba_master2 m USING(KETTO_TOROKU_BANGO)
             WHERE r.RACE_CODE=%s ORDER BY u.UMABAN""",(race_id,))
        return bind_entries(race,cur.fetchall())


def between(file, start, end):
    source = (ROOT/'app'/file).read_text(encoding='utf8')
    begin = source.index(start)
    return source[begin:source.index(end,begin)]


def cloth(horses,root,chrome):
    # Extract the application's own code from this checkout. The cloth UV template
    # is the approved Blender v1 512x675 asset. The number canvas is 256x192.
    pieces = [
        'const registrations = '+(ROOT/'app/silkRegistrations.json').read_text(encoding='utf8')+';',
        (ROOT/'app/silks.ts').read_text(encoding='utf8').replace("import registrations from './silkRegistrations.json';",''),
        (ROOT/'app/seededPick.ts').read_text(encoding='utf8'),
        between('horseShape.ts','export const MENKO_COLORS =',';')+';',
        between('plushHorse.ts','const coat:', '};')+'};',
        'const horses = '+json.dumps(horses,ensure_ascii=False)+';',
        """const result = horses.map(h=>{
            const d = document.createElement('canvas');
            d.width=512; d.height=675;
            const silks = silksFor(h.name,h.ownerCode,h.silkLabel);
            if (!silks || silks.label!==h.silkLabel) throw Error(h.name);
            drawSilks(d.getContext('2d'),silks,d.width,d.height);
        """,
        between('plushHorse.ts','const canvas = document.createElement(', 'const printMap = '),
        """return {n:h.number,colour:coat[h.coatCode].slice(1),
            menko:h.blinker?seededPick(h.name,MENKO_COLORS).slice(1):undefined,
            cloth:d.toDataURL(),print:canvas.toDataURL()};
            });
            document.body.textContent=JSON.stringify(result);"""
    ]
    # TypeScript exports are unnecessary in this private, standalone script.
    ts = '\n'.join(pieces).replace('export ','')
    command = """import ts from 'typescript';import fs from 'node:fs';
        process.stdout.write(ts.transpileModule(fs.readFileSync(0,'utf8'),
        {compilerOptions:{target:ts.ScriptTarget.ES2022,module:ts.ModuleKind.None}}).outputText);"""
    js = subprocess.run(['node','--input-type=module','-e',command],cwd=ROOT,input=ts,
                        capture_output=True,encoding='utf8',check=True).stdout
    temp = root/'material-build'
    temp.mkdir(exist_ok=True)
    page = temp/'cloth.html'
    page.write_text('<meta charset=utf-8><body><script>'+js.replace('</script>',r'<\/script>')+'</script></body>',encoding='utf8')
    out = subprocess.run([str(chrome),'--headless','--no-first-run','--disable-gpu','--disable-background-networking',
                          '--disable-extensions',f'--user-data-dir={temp/"profile"}','--dump-dom',page.as_uri()],
                         capture_output=True,check=True,timeout=60).stdout
    body = re.search(rb'<body>(\[.*?\])</body>',out)
    if not body:
        raise RuntimeError('Could not draw the saddle cloth canvases')
    return json.loads(body[1])


def main():
    p = argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('--from-plan',action='store_true',help='Use the stored race and entrants in work/complete-plan.json')
    p.add_argument('--chrome',type=Path,default=Path('C:/Program Files/Google/Chrome/Application/chrome.exe'))
    args = p.parse_args()
    root = args.root.resolve()
    work = root/'work'
    work.mkdir(exist_ok=True,parents=True)
    plan = read(work/'complete-plan.json')['race'] if args.from_plan else None
    if args.from_plan and (root/'job.json').exists() and read(root/'job.json')['race_id'] != plan['id']:
        raise ValueError('Job and plan races differ')
    if not args.from_plan and (work/'complete-plan.json').exists() and read(work/'complete-plan.json')['race']['id']!=RACE:
        raise ValueError('Wrong work directory')
    horses,records = entries(plan)
    if plan is not None:
        match_plan(dict(plan,horses=[dict(h,coatCode=r['web_coat']) for h,r in zip(horses,records,strict=True)]),plan)
    print('Matched all runners against race entries, horse master and registered silks.',flush=True)
    palette,hoods = {},[]
    for horse,record,row in zip(horses,records,cloth(horses,root,args.chrome),strict=True):
        n = horse['number']
        if row['n']!=n or ('menko' in row)!=horse['blinker']:
            raise ValueError(row['n'])
        palette[str(n)] = row.pop('colour')
        for key in ('cloth','print'):
            raw = base64.b64decode(row.pop(key).removeprefix('data:image/png;base64,'),validate=True)
            if not raw.startswith(b'\x89PNG') or len(raw)<100:
                raise ValueError((n,key))
            (work/f'{key}{n}.png').write_bytes(raw)
            record[key+'_sha256']=hashlib.sha256(raw).hexdigest()
        hoods.append(row)
    dump(work/'palette.json',palette)
    dump(work/'db.json',records)
    dump(work/'cloth.json',hoods)
    print('Bound',len(hoods),'cloths; hooded runners:',[h for h in hoods if 'menko' in h])


if __name__=='__main__':
    main()
