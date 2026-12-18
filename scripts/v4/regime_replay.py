"""Generate top-three replay JSONs on a held-out race, without modifying public data."""
import json
import sys
from pathlib import Path
import numpy as np
import simulator as sm
from regime import sample_table,features,predict,ordered


def first3_end(distance):
    return distance-200*(int(np.ceil(distance/200))-3)


class Draw:
    def __init__(self,field,model):
        self.field,self.model = field,model

    def probabilities(self,f):
        x,z=features(f)
        return predict(x@self.model["leader"],ordered(z,np.array(self.model["pace"])),self.model["temperature"])

    def __call__(self,pace,race,pe,k,rng,late,nums):
        f=self.field.set_index("UMABAN").loc[nums]
        self.prob=self.probabilities(f)
        self.ids=rng.choice(self.prob.size,k,p=self.prob.ravel())
        # Draw the class before simulating any horses. Preserve the sampled clock/pace pairing.
        lo,hi=float(f.lo.iloc[0]),float(f.hi.iloc[0])
        lead=np.empty((k,len(sm.lead_marks(race.distance))))
        p=np.empty(k)
        todo=np.arange(k)
        for _ in range(10):
            pool,signals=pace.lead(race,pe,max(k,1000),rng,True,le=late)
            # races.early3 is the sum of the first three posts. On 1700 m etc. the first one is 100 m long, so it ends at 500 m, not 600 m.
            early=np.array([sm.time_at(row,race.distance,first3_end(race.distance)) for row in pool])
            labels=np.where(early<lo,0,np.where(early>hi,2,1))
            done=[]
            for bucket in range(3):
                need=todo[self.ids[todo]%3==bucket]
                have=np.flatnonzero(labels==bucket)[:len(need)]
                take=need[:len(have)]
                lead[take],p[take]=pool[have],signals[have]
                done.extend(take)
            todo=np.setdiff1d(todo,done)
            if not len(todo):
                return lead,p,self.ids//3
        raise RuntimeError(f"unsupported clock draws: {len(todo)}/{k}")


def subset(r,ix):
    sub=dict(r,K=len(ix))
    for key in ("gap","mark_gap","lane"):
        sub[key]={name:values[ix] for name,values in r[key].items()}
    for key in ("lead","P","T","last3","t600"):
        sub[key]=r[key][ix]
    return sub


def main():
    root=Path(sys.argv[1]).resolve()
    code=sys.argv[2]
    if not ("20250901"<=code[:8]<"20260101" and len(code)==16 and code.isdigit()):
        raise ValueError("Choose a reporting race")
    sm.cc.ROOT=root.parent
    sm.cc.OUT4=sm.om.OUT=root/"v4"
    sm.cc.OUT=root/"v4/c"
    d=sample_table(root/"v4")
    draw=Draw(d[d.RACE_CODE==code],json.loads(Path("outputs/regime-model.json").read_text()))
    sim=sm.Sim("rep",42)
    r=sim.simulate(code,K=1000,rng=np.random.default_rng(42),regime=draw)

    save_replays(code,r,draw,scale=sim.pace_scale(r["race"]),h=sim.h)


def summarize(r,draw,*,scale,h,K):
    """Shapes (3角先頭 × 前半の時計区分) by probability. The top three carry the medoid run of their own samples (race JSON)."""
    assert (np.argmin(next(iter(r["gap"].values())),axis=1)==draw.ids//3).all()
    assert all(np.isfinite(g).all() and g.min()>=0 for g in r["gap"].values())
    items,files=[],{}
    for idx in np.argsort(-draw.prob.ravel(),kind="stable"):
        horse=int(r["nums"][idx//3])
        pace=["fast","medium","slow"][idx%3]
        ix=np.flatnonzero(draw.ids==idx)
        row=dict(horse=horse,pace=pace,probability=float(draw.prob.ravel()[idx]),samples=len(ix))
        if len(items)<3 and len(ix):
            sub=subset(r,ix)
            m=sm.medoid(sub)
            row.update(file=f"{horse}-{pace}.json",sample=int(ix[m]))
            files[row["file"]]=sm.clip_race(sm.race_json(sub,k=m,h=h,scale=scale))
        items.append(row)
    assert np.isclose(sum(i["probability"] for i in items),1) and sum(i["samples"] for i in items)==K
    return items,files


def save_replays(code,r,draw,*,scale,h):
    dst=Path("outputs/regimes")/code
    dst.mkdir(parents=True,exist_ok=True)
    def save(name,value):
        (dst/name).write_text(json.dumps(value,allow_nan=False,ensure_ascii=False,indent=1),encoding="utf8")
    save("overall.json",sm.race_json(r,h=h,scale=scale))
    items,files=summarize(r,draw,scale=scale,h=h,K=1000)
    for name,value in files.items():
        save(name,value)
    summary=dict(race=code,seed=42,top=items[:3],other=sum(i["probability"] for i in items[3:]),tail=items[3:])
    save("index.json",summary)
    print(summary["top"],summary["other"])


if __name__=="__main__":
    main()
