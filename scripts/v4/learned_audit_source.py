"""登録版の原表を直接対応付ける。年度別対照の開封は段階2に限る。"""
from hashlib import sha256
import json
import pickle
from types import SimpleNamespace

from learned_env import sm
from learned_audit_common import require, TOL
import numpy as np


FLAT = "42eae0c0e860eaabbf5e981cce9e28800a8b4320979c8cc67ee1b20981014d59"
INDEX = "417c8c1875ce485c9ec4c68594e06d24017f2ac2d1000063debfc5012b0a1e3b"
CARDS = "679940356b5b6af06b8641961f53cdde7806a6c2e893fc9c76d196243967fd83"
RACES = "56d45dc5717278858c606b9dfd5337a006ac4efbe3e23c78daba1191345a9f16"
RUNS = "c07136c951ee93cbb1aa47aa10d1ae83f57ff98864110fa07ebe518dfdb4d17c"
WIDTHS = "0692bccd7f399f5483f23cf0bfb91113eedf7355fd71e718368245e4433fb54c"
IDS = "8803ab659978bd52a3221386891fb015628fbdaac615131ee262f371fd7fa5eb"
SYMBOL_COLUMNS = ("ab", "none", "comma", "dash", "eq")
CONTROL = {
    42: "76e0c8d622f6eb29b08b911a29f83867c8c2579fc939cb6070c47ec6bfd188cd",
    43: "deb6db566cfd095a3a51e825ee13fdf4c55b432fb7ebb01f2c4ee718c26bef22",
    44: "f7c56d4a62f625e61d6ac41d3a43a6f419fb74f36ebd3025c5328feb4bd2d955",
    45: "c042f4234febff96ec05560c651057ea310549cbac041058c2d0a4bdf931cab5",
}


def frozen(path, expected):
    blob = path.read_bytes()
    require(sha256(blob).hexdigest() == expected, "登録した原表の版")
    return blob


def check_widths(schema, saved):
    """版を確認済みの定義ファイルから、実際に使用する角別の幅まで対応させる。"""
    require(tuple(sm.om.SEP_COL[s] for s in sm.om.SEPS) == SYMBOL_COLUMNS, "角通過表の記号の列順")
    meta = schema["transitions_meta"]
    values = {int(c): {key: float(v) for key, v in row["seconds"].items()}
              for c, row in meta["widths"].items()}
    require(str(meta["fit_end"]) == "20250601" and set(values) == {1, 2, 3, 4}
            and values == saved and all(np.isfinite(row[key]) for row in values.values() for key in sm.om.SEPS),
            "定義と入力の角別・記号別の秒幅")


def official_early(lead, early3):
    """累積との整合を確かめる。境界では公式の前半600mを丸めずに使う。"""
    require(abs(lead[2] - early3) <= TOL, "先頭累積と前半600mの不一致")
    return float(early3)


def control(root, seed, codes):
    path = root / "work/locality/data" / f"year-intent-control-{seed}.pkl"
    refs = pickle.loads(frozen(path, CONTROL[seed]))
    require(set(refs) == set(codes), "対照の対象")
    return refs


def _read_card(root, code, bundle, meta, source):
    card = bundle["cards"][code]
    f = card["field"].sort_values("UMABAN").reset_index(drop=True)
    r = f.attrs["race"]
    prior = [x for x in meta["previous_dates"] if x is not None]
    prior.extend(card["pgm"].date)
    prior.extend(card["overseas"].tolist())
    require(r.date == code[:8] == meta["before"] and r.date > max(prior) == meta["prior_through"]
            and meta["policy_before"] == meta["p2_before"] == "20260101"
            and meta["calibration_through"] == "20250831" and meta["draw_reference"]["before"] == "20250101",
            "履歴・基礎推定の期限")
    n, m = len(f), int(r.distance // 200)
    require(6 <= m <= 10 and r.distance == 200 * m == meta["distance"]
            and r.surface == meta["surface"] and int(r.surface) in (0, 1)
            and len(f) == r.field == source["count"] and f.RACE_CODE.eq(code).all()
            and f.UMABAN.is_unique and f.horse.is_unique, "競走・馬")
    nums = list(map(int, f.UMABAN))
    horses = f.horse.astype(str).tolist()
    identity = "".join(f"{a}:{b}\n" for a, b in zip(nums, horses, strict=True)).encode("ascii")
    require(sha256(identity).hexdigest() == meta["identity_sha256"] == source["identity_sha256"]
            and nums == meta["nums"] == source["numbers"], "馬番・血統登録番号")
    annual = json.loads(frozen(root / source["path"], source["sha256"]))
    rows = sorted(annual["data"]["runners"], key=lambda h: h["number"])
    require(annual["raceId"] == code and annual["distance_m"] == 200 * m
            and [x["number"] for x in rows] == nums and [x["horseId"] for x in rows] == horses,
            "年間版の競走と馬")
    seg = [x["segments"] for x in rows]
    require(all([s["end_m"] for s in row] == list(range(200, 200 * (m + 1), 200)) for row in seg),
            "標識の対応")

    def column(key):
        return np.array([[s[key] for s in row] for row in seg], float).T

    lap, position, distance = (column(k) for k in ("lap_s", "position", "distance_m"))
    missing = np.isnan(lap)
    ok = lap[~missing]
    require(np.isfinite(ok).all() and (ok > 0).all() and np.max(abs(10 * ok - np.rint(10 * ok))) <= TOL
            and not missing[:-3].any() and (missing[-3:] == missing[-1]).all()
            and len(ok) == source["available"]["laps"] and np.isfinite(position).all()
            and (position == np.rint(position)).all() and np.isfinite(distance).all() and (distance > 0).all(),
            "観測済み区間と末尾欠測")
    sim = bundle["sim"]
    std = np.array(sim.pace._std(r), float)
    require(std.shape == (m,) and np.isfinite(std).all() and (np.diff(std, prepend=0) > 0).all()
            and abs(card["std600"] - std[2]) <= TOL, "標準時計")
    tmpl = sim.tmpl[r.venue, r.track, r.distance]
    corners = {int(p[1]): name for name, _ in tmpl["points"] for p in name.split("+") if p.startswith("c")}
    return SimpleNamespace(code=code, f=f, r=r, card=card, nums=nums, horses=horses, template=tmpl,
                           corners=corners, n=n, m=m, lap=lap, position=position, distance=distance,
                           std=std, step=np.diff(std, prepend=0.), runners=rows)


def first_observed(observed, corners, points):
    require(bool(observed), "表記順のある角")
    first = observed[0]
    require(first < 4 and 4 in observed and set(observed) == set(corners)
            and corners[first] != corners[4] and corners[first] == points[1][0], "初角と観測点")
    return first


def _attach_jv(a, race, row, refs, stage):
    x = row.sort_values("UMABAN")
    require(race.date == a.code[:8] and x.date.eq(race.date).all() and x.normal.all()
            and x.UMABAN.tolist() == a.nums and x.horse.astype(str).tolist() == a.horses
            and all(race[k] == a.r[k] for k in a.r.index), "JVの競走と馬")
    observed = [c for c in range(1, 5) if x[f"c{c}_order"].notna().any()]
    first = first_observed(observed, a.corners, a.template["points"])
    a.first = first
    a.orders = {c: x[f"c{c}_order"].to_numpy(float) for c in observed}
    require(all(sorted(o) == list(range(a.n)) for o in a.orders.values()), "角の全頭表記順")
    if stage == 1:
        return
    a.lead = np.asarray(race.lead, float)
    require(a.lead.shape == (a.m,) and np.isfinite(a.lead).all()
            and np.all(np.diff(a.lead, prepend=0.) > 0), "公式先頭時計")
    a.early3 = official_early(a.lead, race.early3)
    a.fin, a.goal, a.last = (x[k].to_numpy(float) for k in ("fin", "soha", "last3"))
    a.passage = a.goal - a.last
    require((a.fin == 1).sum() == 1 and ((1 <= a.fin) & (a.fin <= a.n)).all()
            and np.max(abs(a.passage - x.t600.to_numpy(float))) <= TOL
            and np.max(abs(a.goal - np.array([r["jv_time_s"] for r in a.runners]))) <= TOL
            and np.max(abs(a.last - np.array([r["jv_last3_s"] for r in a.runners]))) <= TOL,
            "JVの走破秒と上がり、勝者")
    a.groups, a.symbols = {}, {}
    for c in (first, 4):
        a.groups[c] = a.orders[c] - x[f"l{c}"].to_numpy(float)
        a.symbols[c] = x[[f"c{c}_{k}" for k in SYMBOL_COLUMNS]].to_numpy(float)
        require(np.isfinite(a.groups[c]).all() and np.array_equal(a.symbols[c].sum(1), a.orders[c]),
                "通過表の併走と記号")
    same = refs[(refs.surface == race.surface) & (refs.distance == race.distance)]
    local = same[same.venue == race.venue].early3.dropna()
    times = local if len(local) >= 100 else same.early3.dropna()
    require(len(times) >= 100 and np.max(abs(np.quantile(times, [.33, .67]) - a.card["cuts"])) <= TOL,
            "時計区分の境界")


def source(root, stage):
    path = root / "work/slow/input-2026"
    m = json.loads(frozen(path / "manifest.json", INDEX))
    flat = json.loads(frozen(path.parent / "flat-manifest.json", FLAT))
    saved = {r["rid"]: r for r in flat["races"]}
    b = pickle.loads(frozen(path / "inputs.pkl", CARDS))
    sim = b["sim"]
    require(set(m["codes"]) == set(b["cards"]) and len(set(m["codes"])) == len(m["codes"]) == 205
            and sha256("".join(m["codes"]).encode("ascii")).hexdigest() == IDS
            and all(getattr(sim, k) is None for k in ("t", "races", "ab", "pgm", "overseas_first", "n_obs"))
            and m["model_before"] == sim.fit_end == "20260101"
            and all(m[k] == "20250601" for k in ("clock_before", "B2_before", "pace_expected_before"))
            and set(m["policy_through"].values()) == {"20251228"}, "登録した対象と学習期限")
    annual = {}
    for code in sorted(m["codes"]):
        f = b["cards"][code]["field"]
        require(list(f.columns) == m["input_fields"] and set(f.attrs) == {"race"}, "発走前の許可列")
        annual[code] = _read_card(root, code, b, m["races"][code], saved[code])
    train = [a for a in annual.values() if a.code[:8] < "20260701"]
    test = [a for a in annual.values() if a.code[:8] >= "20260701"]
    for part, expect in ((train, (52, 111, 1624, 12885, 11456, 11261)),
                         (test, (46, 94, 1338, 10512, 9269, 9171))):
        totals = (len({a.code[:8] for a in part}), len(part), sum(a.n for a in part),
                  sum(a.n * a.m for a in part), sum(a.n * (a.n - 1) // 2 for a in part),
                  sum(np.isfinite(a.lap[1:]).sum() for a in part))
        require(totals == expect, "半期の分母")
    jv = path / "actual/outputs/v4"
    races = pickle.loads(frozen(jv / "races.pkl", RACES))
    runs = pickle.loads(frozen(jv / "runs.pkl", RUNS))
    check_widths(json.loads(frozen(jv / "schema.json", WIDTHS)), b["widths"])
    by_code = dict(iter(runs.groupby("RACE_CODE")))
    require(set(by_code) == set(annual) and races.index.is_unique, "JV対象の集合")
    refs = races[races.date < "20250101"]
    seen = set().union(*(set(a.horses) for a in train))
    for a in test:
        _attach_jv(a, races.loc[a.code], by_code[a.code], refs, stage)
        a.seen = np.array([h in seen for h in a.horses])
    require(sum((~a.seen).sum() for a in test) == 538 and sum(a.first == 3 for a in test) == 61,
            "既走経験と初角の内訳")
    return b, train, test
