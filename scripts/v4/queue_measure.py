"""Run from repo root with the v4 cache directory as argument."""
import json
import sys
from pathlib import Path
import numpy as np
import pandas as pd

cache = Path(sys.argv[1])
profiles = json.loads(Path("data/external/course-elevation/profiles.json").read_text())
ref = json.JSONDecoder().raw_decode(Path("app/courseData.ts").read_text(encoding="utf8").rsplit('"profiles":',1)[1])[0]
def curve(points):
    x,y = np.array(points).T
    assert np.all(np.diff(x)>0)
    return np.interp(np.arange(2084), x, y)

for pts in profiles.values():
    curve(pts)
error = abs(curve(ref["turf"])-curve(profiles["tokyo.turf.check"]))
print("東京芝 残り0〜2083m 平均絶対差・最大差(m)",round(error.mean(),3),round(error.max(),3))

key = "RACE_CODE"
r = pd.read_pickle(cache/"races.pkl")
u = pd.read_pickle(cache/"runs.pkl").join(r[["field","cls","distance","surface"]],on=key)
u["inside"] = u.UMABAN.astype(int)<=u.field/2
w = pd.read_csv("data/external/jma-weather/races.csv",dtype={key:str}).set_index(key)
c = pd.read_csv("data/external/jra-cushion/cushion_moisture.csv")
c = c.dropna(subset=["cushion","cushion_time"]).set_index(["date","venue_code"])
d = r[r.surface==0].join(w[["prev_wind_ms","post_time"]]).copy()
d["date"] = d.date.astype(int)
d = d.join(c[["cushion","turf_course","cushion_time"]],on=["date","venue"],validate="m:1")
d.loc[~(d.cushion_time.str.zfill(5)<d.post_time.str.zfill(5)),"cushion"]=np.nan
d["day"] = d.index.str[12:14].astype(int)
d["course"] = d.venue.astype(str)+"_"+d.kind
d["length"] = u.groupby(key).g4.max()
d["lane"] = u[u.inside].groupby(key).l4.mean()
d["rank"] = u[u.inside].groupby(key).r4.mean()-u[~u.inside].groupby(key).r4.mean()

def test(frame,target,steps):
    z = frame[[target,"date"]+sum(steps,[])].dropna()
    train = z.date.astype(int)< (20260101 if "cushion" in z else 20250101)
    assert 0 < train.sum() < len(z)
    y = z[target].to_numpy(float)
    x = np.ones((len(z),1))
    print(target,len(z)-train.sum(),end=" ")
    for cols in steps:
        for name in cols:
            v = z[name] if name in ("field","prev_wind_ms","cushion","day") else pd.get_dummies(z[name],dtype=float)
            x = np.column_stack((x,v))
        beta = np.linalg.lstsq(x[train],y[train],rcond=None)[0]
        print(round(abs(y[~train]-x[~train]@beta).mean(),6),end=" ")
    print()

base = ["venue","distance","field"]
test(d,"length",[base,["going"],["cushion"]])
test(d,"early3",[base,["prev_wind_ms"]])
for t in ["rank","lane"]:
    test(d,t,[[],["course"],["day","turf_course","cushion"]])
f = pd.read_pickle(cache/"figure.pkl")
f["resid"] = f.Fadj_c_public-f.figure_pre_c_public
h = u.merge(f[[key,"horse","resid"]],on=[key,"horse"],validate="1:1").sort_values(["horse","date"])
g = h.groupby("horse")
days = pd.to_datetime(h.date.astype(str)).groupby(h.horse).diff().dt.days
h["rest"] = pd.cut(days,[0,28,90,np.inf],right=False)
h["next"] = g.resid.shift(-1)
flags = {"休養":days>=90,"昇級代理":g.cls.diff()>0,"距離":g.distance.diff().abs()>=400,"芝ダ変更":g.surface.diff()!=0}
train = h.date.astype(int)<20250101
lo,hi = h.loc[train,"resid"].quantile([.05,.95])
print("閾値",round(lo,4),round(hi,4))
for name,mask in flags.items():
    for sign,tail in zip("負正",(h.resid<=lo,h.resid>=hi)):
        print(name,sign,end=" ")
        for flag in (~mask,mask):
            v = h.loc[flag & tail & ~train & days.notna(),"next"].dropna()
            print(len(v),round(v.mean(),5),end=" ")
        print()
test(h,"resid",[[],["rest"]])
