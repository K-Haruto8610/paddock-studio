"""Stage matching What-If files without modifying public/data."""
import json
from pathlib import Path
import sys
import shutil

src=Path(sys.argv[1])
target=Path("public/what-if")
target.mkdir(exist_ok=True)
cards=json.loads(Path("public/data/forecasts.json").read_text(encoding="utf8"))["races"]
manifest={}
for race in cards:
    code=race["id"]
    if not code.isdigit() or len(code)!=16:
        continue
    f=src/(code+".json")
    if not f.is_file():
        continue
    d=json.loads(f.read_text(encoding="utf8"))
    names={str(h["number"]):h["name"] for h in race["horses"]}
    assert set(map(str,d["nums"]))==set(names)
    assert len(d["finish"])==1000*len(names)
    assert d["corners"] and d["ranks"]
    manifest[code]=names
    shutil.copyfile(f,target/f.name)
if not manifest:
    raise ValueError("No matching races")
Path("app/whatIfRaces.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
