"""Build a separate What-If index from an archived, pre-race card and P2 prior."""
from pathlib import Path
import sys
import json
import numpy as np
import pandas as pd
import simulator as sm
from whatif_index import write_index

root, card, fields, prior, dest = map(Path, sys.argv[1:])
sm.cc.ROOT = root.resolve().parent
sm.cc.OUT4 = sm.om.OUT = root/"v4"
sm.cc.OUT = root/"v4/c"
sim = sm.Sim("pub",42)
cards=json.loads(card.read_text(encoding="utf8"))["races"]
f=pd.read_pickle(fields)
p=json.loads(prior.read_text(encoding="utf8"))["races"]
sim.late_prior=pd.Series({c:np.mean([h["last3"] for h in race["horses"].values()]) for c,race in p.items()})
for j,race in enumerate(cards):
    code=race["id"]
    if code not in sim.late_prior or not np.isfinite(sim.late_prior[code]):
        raise ValueError("Missing P2 prior")
    result=sim.simulate(code,K=1000,field=f[code],rng=np.random.default_rng([42,j]))
    if sorted(result["nums"].tolist())!=sorted(h["number"] for h in race["horses"]):
        raise ValueError("Card mismatch")
    write_index(result,dest)
    print(code,len(result["nums"]))
