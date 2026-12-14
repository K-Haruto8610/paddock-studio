"""Produce experimental, separate scenarios from the archived pre-race card."""
import json
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from regime_replay import sm,Draw,save_replays

root=Path(sys.argv[1]).resolve()
code="2026121309050411"
sm.cc.ROOT=root.parent
sm.cc.OUT4=sm.om.OUT=root/"v4"
sm.cc.OUT=root/"v4/c"
sim=sm.Sim("pub",42)
card=pd.read_pickle(root/"jffields.pkl")[code]
prior=json.loads((root/"jfprior.json").read_text(encoding="utf8"))["races"][code]
sim.late_prior=pd.Series({code:np.mean([h["last3"] for h in prior["horses"].values()])})
f=card.copy()
races=pd.read_pickle(root/"v4/races.pkl")
past=pd.read_pickle(root/"v4/runs.pkl")
past=past[past.date.astype(int)<20261212].sort_values("date").drop_duplicates("horse",keep="last")
prev=past.join(races[["distance"]],on="RACE_CODE").set_index("horse").distance
f["change"]=((f.distance-f.horse.map(prev))/400).fillna(0)
f["speed"]=1-f.past_first_rank.fillna(.5)
f["prior"]=f.past_lead_rate.fillna(.1)
f["pressure"]=f.prior.sum()
f["gate"]=f.waku/8
f["size"]=f.field/18
ref=races[(races.date.astype(int)<20250101)&(races.surface==0)&(races.distance==1600)]
local=ref[ref.venue==9]
f["lo"],f["hi"]=(local if local.early3.count()>=100 else ref).early3.quantile([.33,.67])
model=json.loads(Path("outputs/regime-model.json").read_text())
draw=Draw(f,model)
res=sim.simulate(code,field=card,K=1000,rng=np.random.default_rng(42),regime=draw)
clocks=np.array([sm.time_at(t,1600,600) for t in res["lead"]])
assert np.array_equal(np.where(clocks<f.lo.iloc[0],0,np.where(clocks>f.hi.iloc[0],2,1)),draw.ids%3)
save_replays(code,res,draw,scale=sim.pace_scale(res["race"]),h=sim.h)
folder=Path("outputs/regimes")/code
index=json.loads((folder/"index.json").read_text())
for item in index["top"]:
    replay=json.loads((folder/item["file"]).read_text())
    item["data"]=replay
    assert replay["horses"][str(item["horse"])]["positions"][0]["rank"]==1
index.pop("tail")
index["cuts"]=[float(f.lo.iloc[0]),float(f.hi.iloc[0])]
Path("app/jfRegimes.json").write_text(json.dumps(index,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf8")
