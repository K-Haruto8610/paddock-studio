"""Independent follow-up measurements. Inputs are local caches, predictions are never overwritten."""
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd

root, logs=map(Path,sys.argv[1:3])
for seed in (42,7):
    for stage in ("S1","S2"):
        checks={v["step"]:v for line in (logs/f"policy_sel_s{seed}.log").read_text(encoding="utf8").splitlines()
                if line.startswith(stage+" ") for v in [json.loads(line[3:])]}
        for step in (95000,100000):
            a,b=checks[step-5000],checks[step]
            diff=abs(b["elbo"]-a["elbo"])/16384
            print(seed,stage,step,round(diff,5),b["tau_rel"],b["alpha_rho"],diff<.01 and b["tau_rel"]<.01 and b["alpha_rho"]>.99)

r=pd.read_pickle(root/"races.pkl")
u=pd.read_pickle(root/"runs.pkl")
profiles=json.loads(Path("data/external/course-elevation/profiles.json").read_text())
names="none sapporo hakodate fukushima niigata tokyo nakayama chukyo kyoto hanshin kokura".split()
def rise(venue,kind):
    kind="inner" if venue==4 and kind=="turf" else kind
    p=profiles.get(names[int(venue)]+"."+kind)
    if p:
        x,y=np.array(p).T
        return y[0]-np.interp(600,x,y)
    return np.nan
r["rise"]=[rise(v,k) for v,k in zip(r.venue,r.kind)]
r["last"]=u[u.normal].groupby("RACE_CODE").last3.mean()
a=r.dropna(subset=["rise","last","field"]).copy()
train=a.date.astype(int)<20250101
x=pd.get_dummies(a.distance,dtype=float).to_numpy()
for cols in [["field","surface"],["field","surface","rise"]]:
    mat=np.column_stack([x,a[cols]])
    pred=mat[~train]@np.linalg.lstsq(mat[train],a["last"][train],rcond=None)[0]
    print("height",len(pred),round(abs(pred-a["last"][~train]).mean(),5))
rows=[]
for file in Path("data/laps-broadcast").glob("20*.json"):
    race=json.loads(file.read_text(encoding="utf8"))
    for h in race["horses"]:
        pos=[(v[1]-1)/(v[2]-1) for dist,v in zip(race["posts_from_start_m"],h.get("lateral",[])) if dist<=600 and v]
        if pos:
            rows.append((file.stem,h["number"],np.median(pos)>=2/3))
df=pd.DataFrame(rows,columns=["RACE_CODE","UMABAN","outside"])
f=pd.read_pickle(root/"figure.pkl").sort_values(["horse","date"])
f["res"]=f.Fadj_c_public-f.figure_pre_c_public
f["following"]=f.groupby("horse").res.shift(-1)
q=f.loc[f.date.astype(int)<20250101,"res"].quantile(.05)
d=df.merge(f,on=["RACE_CODE","UMABAN"],validate="1:1")
print("lateral",len(df),len(d))
print(d[d.res<=q].groupby("outside").following.agg(["count","mean","std"]))
