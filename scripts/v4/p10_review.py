"""P10 stage 1 on frozen diagnostics. Run from the repository root."""
from pathlib import Path
import sys
import pandas as pd
import numpy as np
import courses

root=Path(sys.argv[1])
t=pd.read_pickle(root/"transitions.pkl").drop_duplicates(["RACE_CODE","seg_no"])
t["end"]=t.distance-t.dist_remaining+t.seg_len
r=pd.read_pickle(root/"races.pkl")
features=t[t.seg_to.str.contains("c4")].set_index("RACE_CODE").copy()
features["straight"]=[courses.SPECS[f"{int(v):02d}"][k][1] for v,k in zip(features.venue,features.kind)]
c3=t[t.seg_to.str.contains("c3")].set_index("RACE_CODE")
features["length"]=features.end-c3.end
features["curve"]=t.join(c3.end.rename("start"),on="RACE_CODE").query("end>start and seg_to!='goal'").groupby("RACE_CODE").seg_max_curv.max()
features["points"]=features.seg_no+1
s0=t[t.seg_no==0].set_index("RACE_CODE")
def ratios(g):
    return g[["L_det","L_sim"]].median()/g.L_obs.median()
def difference(g):
    return ratios(g[g.major])-ratios(g[~g.major])

for seed in (42,7):
    bins={}
    for period in ("sel","rep"):
        d=pd.read_csv(root/f"c/diagnose_{period}_s{seed}_rows.csv",dtype={"race":str}).set_index("race")
        d["major"]=d.index.str[8:10].isin(["05","06","08","09"])
        q=d[d.corner==4].join(features[["straight","length","curve","points"]]).copy()
        q["change"]=q.L_obs-d[d.corner==3].L_obs
        print(period,seed,"A det/sim main-local",difference(q).round(3).tolist(),"c4-c3 local/main",q.groupby("major").change.median().round(3).tolist())
        for col in ("straight","length","curve","points","n"):
            if period=="sel":
                bins[col]=[-np.inf,*sorted(set(q[col].quantile([1/3,2/3]))),np.inf]
            groups=q[col] if col=="points" else pd.cut(q[col],bins[col])
            pairs=[(len(g),difference(g).L_sim) for _,g in q.groupby(groups,observed=True) if g.major.nunique()==2]
            if pairs:
                w,v=zip(*pairs)
                print(col,sum(w),round(np.average(np.abs(v),weights=w),3))
        b=d[(d.corner==2)&d.first_point].join(s0[["venue","seg_len","seg_max_curv"]])
        print("B",len(b),ratios(b).round(3).tolist(),"c1 present",int(pd.to_numeric(r.loc[b.index,"corner1"],errors="coerce").eq(1).sum()))
        for name,g in b.groupby(["venue","distance"]):
            print(*name,len(g),round(g.seg_len.mean()),*ratios(g).round(3))
        first=d[d.first_point & d.corner.isin([1,2])].join(s0[["seg_len","seg_max_curv"]])
        for name,g in first.groupby([pd.cut(first.seg_len,[0,300,500,700,np.inf]),first.corner==2],observed=True):
            print(str(name[0]),bool(name[1]),len(g),*ratios(g).round(3))
