"""Bind the Champions Cup runners to the production silks, number and coat.

Run from paddock-assets with the project Python and Node dependencies:
python -B blender/film38/horse_materials.py D:/AS38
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
RACE = '2026120607040211'


def read(path):
    return json.loads(path.read_bytes())


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf8')


def entries():
    sys.path.insert(0, os.environ.get('KEIBA_SOURCE','C:/Users/jouza/Downloads/keiba-yosou/mykeiba'))
    from backend.config import settings
    races = read(ROOT/'public/data/forecasts.json')['races']
    race, = [x for x in races if x['id']==RACE]
    registered = read(ROOT/'app/raceSilks.json')
    with pymysql.connect(**settings.pymysql_kwargs, cursorclass=pymysql.cursors.DictCursor) as db, db.cursor() as cur:
        cur.execute("""
            SELECT r.RACE_CODE,r.KEIBAJO_CODE,r.KYORI,r.TRACK_CODE,
                   u.UMABAN,u.WAKUBAN,u.BAMEI,u.MOSHOKU_CODE,u.BLINKER_SHIYO_KUBUN,
                   u.BANUSHI_CODE,u.FUKUSHOKU_HYOJI,m.MOSHOKU_CODE AS master_coat
              FROM race_shosai r JOIN umagoto_race_joho u USING(RACE_CODE)
              LEFT JOIN kyosoba_master2 m USING(KETTO_TOROKU_BANGO)
             WHERE r.RACE_CODE=%s ORDER BY u.UMABAN""",(RACE,))
        output = []
        for i,(h,row) in enumerate(zip(race['horses'],cur.fetchall(),strict=True),1):
            if not (h.get('ownerCode') or h.get('silkLabel')):
                h.update(registered[f"{RACE}/{i}/{h['name']}"])
            checks = dict(number=i==int(row['UMABAN'])==h['number'], gate=int(row['WAKUBAN'])==h['gate'],
                          name=row['BAMEI'].strip()==h['name'],id=row['RACE_CODE']==RACE,
                          distance=int(row['KYORI'])==race['distance']==1800,
                          venue=row['KEIBAJO_CODE']==race['venueCode']=='07',
                          track=int(row['TRACK_CODE'])==race['trackCode'],
                          owner=row['BANUSHI_CODE'].strip()==h['ownerCode'],
                          silks=row['FUKUSHOKU_HYOJI'].strip().replace('，','、')==h['silkLabel'],
                          coat=row['master_coat']==row['MOSHOKU_CODE']==h['coatCode'],
                          hood=row['BLINKER_SHIYO_KUBUN']==str(int(h['blinker'])))
            if not all(checks.values()):
                raise ValueError((i,checks,row))
            output.append(dict(n=i,name=h['name'],db_coat=row['master_coat'],web_coat=h['coatCode'],
                               silks=h['silkLabel'],owner=h['ownerCode'],checks=checks))
    if len(output)!=16:
        raise ValueError(len(output))
    return race['horses'],output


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
    p.add_argument('--chrome',type=Path,default=Path('C:/Program Files/Google/Chrome/Application/chrome.exe'))
    args = p.parse_args()
    root = args.root.resolve()
    work = root/'work'
    work.mkdir(exist_ok=True,parents=True)
    if (work/'complete-plan.json').exists() and read(work/'complete-plan.json')['race']['id']!=RACE:
        raise ValueError('Wrong work directory')
    horses,records = entries()
    print('Matched all runners against race entries, horse master and registered silks.',flush=True)
    palette,hoods = {},[]
    for horse,row in zip(horses,cloth(horses,root,args.chrome),strict=True):
        n = horse['number']
        if row['n']!=n or ('menko' in row)!=horse['blinker']:
            raise ValueError(row['n'])
        palette[str(n)] = row.pop('colour')
        for key in ('cloth','print'):
            raw = base64.b64decode(row.pop(key).removeprefix('data:image/png;base64,'),validate=True)
            if not raw.startswith(b'\x89PNG') or len(raw)<100:
                raise ValueError((n,key))
            (work/f'{key}{n}.png').write_bytes(raw)
            records[n-1][key+'_sha256']=hashlib.sha256(raw).hexdigest()
        hoods.append(row)
    dump(work/'palette.json',palette)
    dump(work/'db.json',records)
    dump(work/'cloth.json',hoods)
    print('Bound',len(hoods),'cloths; hooded runners:',[h for h in hoods if 'menko' in h])


if __name__=='__main__':
    main()
