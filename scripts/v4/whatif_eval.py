"""Evaluate the stage-one filter on the v2/v4 reporting intersection."""
from pathlib import Path
import sys
import numpy as np
import pandas as pd
from scipy.stats import kendalltau
import simulator as sm

root = Path(sys.argv[1]).resolve()
sm.cc.ROOT = root.parent
sm.cc.OUT4 = sm.om.OUT = root/"v4"
sm.cc.OUT = root/"v4/c"
sim = sm.Sim("rep",42)
base = set(pd.read_pickle(root/"v3/v20_rep_seed42.pkl").RACE_CODE)
actual = pd.read_pickle(root/"v4/runs.pkl").set_index(["RACE_CODE","UMABAN"])
rows = []
for j,code in enumerate(sm.window_codes(sim,"rep")):
    if code not in base:
        continue
    res = sim.simulate(code,K=1000,rng=np.random.default_rng([42,j]))
    corners = sm.corner_of(res)
    a = actual.loc[code].reindex(res["nums"])
    for gap in res["gap"].values():
        assert np.isfinite(gap).all() and gap.min()>=0
    if 4 not in corners or a["r"+str(min(corners))].isna().all():
        rows.append([code,0])
        continue
    i = np.nanargmin(a["r"+str(min(corners))].to_numpy())
    first = res["gap"][corners[min(corners)]]
    match = np.argsort(first,kind="stable")[:,:2]
    mask = (match==i).any(1)
    row = [code,int(mask.sum())]
    if mask.sum()>=50:
        for keep in (np.ones(len(mask),bool),mask):
            gaps = {k:v[keep] for k,v in res["gap"].items()}
            m = sm.medoid({"gap":gaps})
            row.extend([kendalltau(a.r4,gaps[corners[4]][m],nan_policy="omit").statistic,
                        kendalltau(a.fin.where(a.normal),res["T"][keep][m],nan_policy="omit").statistic])
    rows.append(row)
    if len(rows)%25==0:
        print(len(rows))
out = pd.DataFrame(rows,columns=["code","matches","corner","finish","if_corner","if_finish"])
print(out.describe().to_string())
out.to_csv("outputs/whatif-eval.csv",index=False)
