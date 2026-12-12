"""Research-only leader × pace prior. Outcomes label training rows only."""
import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from scipy.optimize import minimize, minimize_scalar
from scipy.special import expit, softmax


def sample_table(root):
    races = pd.read_pickle(root/"races.pkl")
    runs = pd.read_pickle(root/"runs.pkl").sort_values(["horse","date"])
    runs["first"] = runs[["r1","r2","r3","r4"]].bfill(axis=1).iloc[:,0]
    runs = runs.join(races[["distance","surface","venue","field","early3"]],on="RACE_CODE")
    runs["change"] = runs.groupby("horse").distance.diff().fillna(0)/400
    t = pd.read_pickle(root/"transitions.pkl")
    f = t.loc[t.seg_no.eq(0),["RACE_CODE","UMABAN","past_first_rank","past_lead_rate"]]
    d = runs.merge(f,on=["RACE_CODE","UMABAN"],validate="1:1")
    d = d[d.date.astype(int)<20260101].sort_values(["RACE_CODE","UMABAN"]).copy()
    # Freeze cuts before calibration and reporting. Fall back to surface-distance.
    ref = races[races.date.astype(int)<20250101].dropna(subset=["early3"])
    for keys in [["surface","distance"],["venue","surface","distance"]]:
        g = ref.groupby(keys).early3
        cuts = g.quantile([.33,.67]).unstack()
        if len(keys)==3:
            cuts = cuts[g.count()>=100]
        m = d[keys].join(cuts,on=keys)
        for name,q in [("lo",.33),("hi",.67)]:
            d[name] = m[q].fillna(d[name]) if name in d else m[q]
    d = d.dropna(subset=["early3","lo","hi"])
    g = d.groupby("RACE_CODE")
    d = d[(g.horse.transform("size")==d.field)&g["first"].transform("min").notna()].copy()
    g = d.groupby("RACE_CODE")
    lead = d["first"].eq(g["first"].transform("min"))
    d["y"] = lead/lead.groupby(d.RACE_CODE).transform("sum")
    d["bin"] = np.where(d.early3<d.lo,0,np.where(d.early3>d.hi,2,1))
    d["speed"] = 1-d.past_first_rank.fillna(.5)
    d["prior"] = d.past_lead_rate.fillna(.1)
    d["pressure"] = d.groupby("RACE_CODE").prior.transform("sum")
    d["gate"] = d.waku/8
    d["size"] = d.field/18
    return d


def features(d):
    x=d[["speed","prior","gate","change","size"]].to_numpy(float)
    x[:,-1]*=x[:,0]
    z=d[["speed","prior","pressure","size","change","surface"]].to_numpy(float)
    return x,z


def fit(train):
    x,z=features(train)
    ids=pd.factorize(train.RACE_CODE)[0]
    y=train.y.to_numpy()
    def loss(w):
        a=np.exp(np.clip(x@w,-50,50))
        p=a/np.bincount(ids,weights=a)[ids]
        return -y@np.log(p)+.5*w@w, x.T@(p-y)+w
    leader=minimize(loss,np.zeros(x.shape[1]),jac=True,method="L-BFGS-B")
    idx=y>0
    bins=train.bin.to_numpy()[idx]
    def obj(w):
        p=ordered(z[idx],w)
        return -y[idx]@np.log(p[np.arange(len(bins)),bins].clip(1e-12))+.5*w@w
    pace=minimize(obj,np.zeros(z.shape[1]+2),method="L-BFGS-B")
    if not (leader.success and pace.success):
        raise RuntimeError((leader.message,pace.message))
    return leader.x,pace.x


def ordered(z,w):
    a=w[-2]-z@w[:-2]
    lo,hi=expit(a),expit(a+np.exp(w[-1]))
    return np.column_stack([lo,hi-lo,1-hi])


def tables(d,model):
    x,z=features(d)
    logit=x@model[0]
    conditional=ordered(z,model[1])
    for code,ix in d.groupby("RACE_CODE").indices.items():
        race=d.iloc[ix]
        expected=np.zeros((len(ix),3))
        expected[:,int(race.bin.iloc[0])]=race.y
        yield code,race,logit[ix],conditional[ix],expected


def predict(logit,conditional,temp):
    return softmax(logit/temp)[:,None]*conditional


def evaluate(root):
    d=sample_table(root)
    dates=d.date.astype(int)
    model=fit(d[dates<20250101])
    cal=list(tables(d[(dates>=20250101)&(dates<20250901)],model))
    def loss(t):
        return -np.mean([(y*np.log(predict(l,p,t).clip(1e-12))).sum() for _,_,l,p,y in cal])
    temp=minimize_scalar(loss,bounds=(.25,4),method="bounded").x
    scores=[]
    for code,r,l,p,y in tables(d[dates>=20250901],model):
        pred=predict(l,p,temp)
        independent=pred.sum(0)[None,:]*pred.sum(1)[:,None]
        for name,q in [("joint",pred),("independent",independent)]:
            scores.append((code,name,-(y*np.log(q.clip(1e-12))).sum(),((y-q)**2).sum()))
    report=pd.DataFrame(scores,columns=["race","model","loss","brier"])
    report.to_csv("outputs/regime-eval.csv",index=False)
    print("temperature",temp,"races",report.race.nunique(),report.groupby("model")[["loss","brier"]].mean())
    Path("outputs/regime-model.json").write_text(json.dumps(dict(leader=model[0].tolist(),pace=model[1].tolist(),temperature=temp)))
    return d,model,temp


if __name__=="__main__":
    evaluate(Path(sys.argv[1]))
