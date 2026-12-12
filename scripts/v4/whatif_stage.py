"""Stage matching What-If files without modifying public/data."""
import json
from pathlib import Path
import sys
import shutil

src=Path(sys.argv[1])
target=Path("public/what-if")
target.mkdir(exist_ok=True)
cards=json.loads(Path("public/data/forecasts.json").read_text(encoding="utf8"))["races"]
# 既に登録済みのレースは残す（1 レースずつ足せるように）。公開データから消えたレースだけ外す
listed={r["id"]:{str(h["number"]):h["name"] for h in r["horses"]} for r in cards}
manifest_path=Path("app/whatIfRaces.json")
manifest=json.loads(manifest_path.read_text(encoding="utf8")) if manifest_path.is_file() else {}
manifest={c:n for c,n in manifest.items() if listed.get(c)==n and (target/(c+".json")).is_file()}
added=0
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
    added+=1
    shutil.copyfile(f,target/f.name)
if not added:
    raise ValueError("No matching races")
manifest_path.write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
