"""Check the ten sparse conditions after whatif_eval.py."""
import sys
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import kendalltau
import simulator as sm
from whatif_index import write_index

root = Path(sys.argv[1]).resolve()
sm.cc.ROOT = root.parent
sm.cc.OUT4 = sm.om.OUT = root/"v4"
sm.cc.OUT = root/"v4/c"
sim = sm.Sim("rep",42)
actual = pd.read_pickle(root/"v4/runs.pkl").set_index(["RACE_CODE","UMABAN"])
sparse = pd.read_csv("outputs/whatif-eval.csv",dtype={"code":str}).query("matches < 50")
rows = []
for j,code in enumerate(sm.window_codes(sim,"rep")):
    if code not in set(sparse.code):
        continue
    base = sim.simulate(code,K=1000,rng=np.random.default_rng([42,j]))
    corners = sm.corner_of(base)
    c = min(corners)
    a = actual.loc[code].reindex(base["nums"])
    i = np.nanargmin(a[f"r{c}"].to_numpy())
    condition = dict(horse=int(base["nums"][i]),corner=c,metric="rank",value=1,lane=None)
    res = sim.simulate(code,K=1000,rng=np.random.default_rng([42,j,1]),condition=condition)
    assert (res["gap"][corners[c]].argmin(1)==i).all()
    row = [code]
    for r in [base,res]:
        for gaps in r["gap"].values():
            assert np.isfinite(gaps).all() and gaps.min()>=0
        m = sm.medoid(r)
        row.extend([kendalltau(a.r4,r["gap"][corners[4]][m],nan_policy="omit").statistic,
                    kendalltau(a.fin.where(a.normal),r["T"][m],nan_policy="omit").statistic])
    if not rows:
        write_index(base,Path("outputs/whatif-test"))
        write_index(res,Path("outputs/whatif-fixed"),condition)
        condition.update(corner=4,metric="gap",value=3,lane=1)
        preview = sim.simulate(code,K=200,condition=condition)
        assert np.allclose(preview["gap"][corners[4]][:,i],3*sm.om.seconds_per_length(4))
        assert (preview["lane"][corners[4]][:,i]==1).all()
    rows.append(row)
out = pd.DataFrame(rows,columns=["code","corner","finish","if_corner","if_finish"])
print(out.describe().to_string())
out.to_csv("outputs/whatif-sparse.csv",index=False)
