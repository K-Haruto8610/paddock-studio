"""Paired P7-A review on the fixed 273 races, no writes to publishing caches."""
import sys
import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.stats import kendalltau
import simulator as sm
import c_eval as ev

root, candidate = map(Path,sys.argv[1:3])
sm.cc.ROOT = root.parent
sm.cc.OUT4 = sm.om.OUT = root/"v4"
sm.cc.OUT = root/"v4/c"
actual = ev.v4_runs()
base = set(pd.read_pickle(root/"v3/v20_rep_seed42.pkl").RACE_CODE)
for seed in (42,7):
    sim = sm.Sim("rep",seed)
    configs = [sim.calib,json.loads((candidate/f"calib_s{seed}.json").read_text())]
    rows = []
    for j,code in enumerate(sm.window_codes(sim,"rep")):
        if code not in base:
            continue
        a = actual[actual.RACE_CODE==code]
        for label,cfg in zip(["current","extended"],configs):
            sim.noise,sim.m2_k,sim.rho_scale = cfg["noise"],cfg["m2_k"],cfg["rho_scale"]
            r=sim.simulate(code,K=200,rng=np.random.default_rng([seed,j]))
            n=len(r["nums"])
            k=int(np.ceil(.8*n))-1
            y=a.set_index("UMABAN").reindex(r["nums"])
            m=sm.medoid(r)
            for c,key in sm.corner_of(r).items():
                obs=ev.actual_lengths(a,code,c).reindex(r["nums"]).dropna()
                if len(obs)<n*.8:
                    continue
                gaps=r["gap"][key]
                assert np.isfinite(gaps).all() and gaps.min()>=0
                rows.append([code,label,c,np.sort(obs)[min(k,len(obs)-1)],np.median(ev.l80_lengths(gaps,c,k)),
                             kendalltau(y[f"r{c}"],gaps[m],nan_policy="omit").statistic,
                             kendalltau(y.fin.where(y.normal),r["T"][m],nan_policy="omit").statistic])
    df=pd.DataFrame(rows,columns=["race","variant","corner","obs","sim","tau","finish"])
    df.to_csv(f"outputs/p7-review-{seed}.csv",index=False)
    for name,g in df.groupby(["variant","corner"]):
        print(seed,name,len(g),g.sim.median()/g.obs.median(),g.tau.mean(),g.finish.mean(),flush=True)
