import json,sys
from pathlib import Path
import pymysql
from owner_silks import attach_silks
sys.path.insert(0,'C:/Users/jouza/Downloads/keiba-yosou/mykeiba')
from backend.config import settings
races=json.loads(Path("public/data/forecasts.json").read_text(encoding="utf8"))["races"]
with pymysql.connect(**settings.pymysql_kwargs,cursorclass=pymysql.cursors.DictCursor) as db:
    with db.cursor() as q:
        q.execute("START TRANSACTION READ ONLY")
    print(attach_silks(races,db))
mapping={f"{r['id']}/{h['number']}/{h['name']}":{k:h[k] for k in ("ownerCode","silkLabel") if k in h}
         for r in races for h in r["horses"] if "ownerCode" in h or "silkLabel" in h}
Path("app/raceSilks.json").write_text(json.dumps(mapping,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
