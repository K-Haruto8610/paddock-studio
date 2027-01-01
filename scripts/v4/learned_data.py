"""登録版の入力を照合する。発走前、指定半期の区間観測、採点専用の JV の順に分離。"""
from collections import Counter
from datetime import datetime
import hashlib
import json
from pathlib import Path
import pickle
import re

from learned_env import sm, rb, ce
import numpy as np


# docs/learned-transfer-prereg.md。pickle は指定したバイト列の照合後にだけ解く。
FLAT_SHA = "42eae0c0e860eaabbf5e981cce9e28800a8b4320979c8cc67ee1b20981014d59"
MANIFEST_SHA = "417c8c1875ce485c9ec4c68594e06d24017f2ac2d1000063debfc5012b0a1e3b"
INPUTS_SHA = "679940356b5b6af06b8641961f53cdde7806a6c2e893fc9c76d196243967fd83"
SCHEMA_SHA = "0692bccd7f399f5483f23cf0bfb91113eedf7355fd71e718368245e4433fb54c"
JV_SHA = {
    "races.pkl": "56d45dc5717278858c606b9dfd5337a006ac4efbe3e23c78daba1191345a9f16",
    "runs.pkl": "c07136c951ee93cbb1aa47aa10d1ae83f57ff98864110fa07ebe518dfdb4d17c",
}
IDS_SHA = "8803ab659978bd52a3221386891fb015628fbdaac615131ee262f371fd7fa5eb"
HALF = "20260701"
SOURCE = Path("work/slow/input-2026")
JV_DIR = SOURCE / "actual/outputs/v4"
FIELDS = rb.S0 + ["fig_pre_ctx", "b_fast", "n_obs", "previous_distance"]
CARD_KEYS = {"field", "pgm", "overseas", "cuts", "scale", "std600"}
require = rb.require


def _bytes(path, expected):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected, f"{path.name} の版が不一致")
    return raw


def _distinct(items):
    result = dict(items)
    require(len(result) == len(items), "JSON 内のキーが重複")
    return result


def _read(path, expected):
    return json.loads(_bytes(path, expected), object_pairs_hook=_distinct)


def _indexes(root):
    require(root.is_absolute(), "制作ルートは絶対パス")
    m = _read(root / SOURCE / "manifest.json", MANIFEST_SHA)
    flat = _read(root / SOURCE.parent / "flat-manifest.json", FLAT_SHA)
    saved = {x["rid"]: x for x in flat["races"]}
    codes = m["codes"]
    require(flat["year"] == 2026 and flat["version"] == 2
            and len(saved) == len(flat["races"]) == 266
            and sum(x["count"] for x in saved.values()) == 3833
            and len(set(flat["pending_ids"])) == 4
            and not set(flat["pending_ids"]).intersection(saved)
            and m["excluded_pending"] == flat["pending_ids"], "年間版・収録範囲")
    require(len(codes) == len(set(codes)) == m["n"] == 205
            and codes == sorted(codes, key=lambda c: (rb.ids_hash([c]), c))
            and rb.ids_hash(codes) == m["ids_sha256"] == IDS_SHA
            and set(codes).isdisjoint(m["excluded"]) and set(codes) | set(m["excluded"]) == set(saved)
            and Counter(m["excluded"].values()) == m["reasons"] == {
                "distance": 49, "non-completion": 10, "final section": 2}
            and list(m["races"]) == codes and m["horses"] == 2962 and m["days"] == 98, "対象と除外")
    require(m["inputs_sha256"] == INPUTS_SHA and m["actual_sha256"] == JV_SHA
            and m["sources_sha256"]["paddock-studio/outputs/v4/schema.json"] == SCHEMA_SHA
            and m["sources_sha256"]["work/slow/flat-manifest.json"] == FLAT_SHA
            and m["sources_sha256"][flat["index"]] == flat["sha256"], "原資料との対応")
    return m, flat, saved


def _ids(nums, horses):
    require(nums == sorted(set(nums)) and all(1 <= n <= 18 and int(n) == n for n in nums)
            and len(horses) == len(set(horses)) == len(nums)
            and all(re.fullmatch("[0-9]{10}", h) for h in horses), "馬番・血統登録番号")
    text = "".join(f"{int(n)}:{h}\n" for n, h in zip(nums, horses, strict=True))
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _day(day):
    require(isinstance(day, str) and re.fullmatch("[0-9]{8}", day), "日付形式")
    return datetime.strptime(day, "%Y%m%d").date()


def _before(days, day):
    target = _day(day)
    require(all(_day(d) < target for d in set(days)), "対象日以後の記録")


def field_for(card, code):
    """許可列を選んで捨てる前に、余分な列・属性も拒否する。"""
    require(set(card) == CARD_KEYS and re.fullmatch("[0-9]{16}", code)
            and "20260104" <= code[:8] <= "20261220", "カードの列または ID")
    raw = card["field"]
    require(list(raw.columns) == FIELDS and set(raw.attrs) == {"race"}, "発走前許可列")
    f = raw.sort_values("UMABAN").reset_index(drop=True)
    race = f.attrs["race"]
    require(not race.attrs and list(race.index) == ["date", *sm.tr.RACE_COLS]
            and race.date == code[:8] and race.distance in rb.DISTANCES and race.surface in (0, 1)
            and len(f) == race.field and len(f) >= 3, f"{code} 競走属性")
    mandatory = [k for k in rb.S0 if not k.startswith("past_")] + ["past_first_n", *rb.B2, "n_obs"]
    require(not f[mandatory].isna().any().any() and f.RACE_CODE.eq(code).all()
            and f.pace_expected.nunique() == 1 and all(f[k].eq(race[k]).all() for k in sm.tr.RACE_COLS),
            f"{code} 必須列・競走条件")
    require(not np.isinf(f.select_dtypes(include="number").to_numpy(float)).any()
            and np.isfinite(f[[*rb.B2, "n_obs", "pace_expected", "rating_pre"]].to_numpy(float)).all()
            and f.n_obs.ge(0).all() and f.n_obs.eq(f.n_obs.astype(int)).all(), f"{code} 発走前値")
    _ids(f.UMABAN.tolist(), f.horse.tolist())
    return f


def _check_card(code, card, meta, row, sim):
    f = field_for(card, code)
    r = f.attrs["race"]
    require(len(f) == row["count"] and f.UMABAN.tolist() == meta["nums"] == row["numbers"]
            and _ids(meta["nums"], f.horse.tolist()) == meta["identity_sha256"] == row["identity_sha256"]
            and meta["distance"] == r.distance and meta["surface"] == r.surface
            and meta["source"] in ("season-2026", "season-2026-v4"), f"{code} 出典・識別子")
    require(meta["before"] == r.date and meta["policy_before"] == meta["p2_before"] == sim.fit_end <= r.date
            and meta["calibration_through"] == "20250831", f"{code} 日付")
    pgm, ov = card["pgm"], card["overseas"]
    require(list(pgm.columns) == ["horse", "seg_cat", "date", "csum", "cnt"]
            and not pgm.duplicated(["horse", "seg_cat"]).any() and ov.index.is_unique
            and not pgm.isna().any().any() and np.isfinite(pgm[["csum", "cnt"]].to_numpy(float)).all()
            and pgm.cnt.gt(0).all() and set(pgm.horse) <= set(f.horse) and set(ov.index) <= set(f.horse),
            f"{code} 過去の前後差と海外初走")
    dates = meta["previous_dates"]
    require(f.previous_distance.isna().tolist() == [v is None for v in dates]
            and f.previous_distance.dropna().gt(0).all(), f"{code} 前走日と距離")
    past = [v for v in dates if v is not None] + pgm.date.tolist() + ov.tolist()
    _before(past, r.date)
    require(past and max(past) == meta["prior_through"], f"{code} 過去走最終日")
    ref, scale = meta["draw_reference"], card["scale"]
    lo, hi = card["cuts"]
    require(ref["before"] == str(rb.rc.REF_END) == "20250101" and ref["basis"] in ("venue", "allVenues")
            and ref["races"] >= rb.rc.MIN_REF and set(scale) == {"basis", "bands"}
            and scale["basis"] == ("gi" if int(r.cls) == 7 else "all")
            and np.isfinite([lo, hi, *scale["bands"], card["std600"]]).all()
            and lo < hi and len(scale["bands"]) == 2 and scale["bands"][0] < scale["bands"][1],
            f"{code} 時計境界・尺度")
    std = np.asarray(sim.pace._std(r), float)
    require(std.shape == (int(r.distance // 200),) and np.isfinite(std).all()
            and np.all(np.diff(std, prepend=0.) > 0) and abs(std[2] - card["std600"]) <= 1e-10,
            f"{code} コース標準")
    tm = sim.tmpl[r.venue, r.track, r.distance]
    points = tm["points"]
    require(len(points) == len(tm["seg"]) + 1 and points[0][1] == 0 and points[-1][1] == r.distance
            and np.all(np.diff([p for _, p in points]) > 0), f"{code} 観測点")
    return f


def _check_basis(m, b):
    require(set(b) == {"cards", "model", "widths", "sim"}
            and list(b["cards"]) == m["codes"] and m["input_fields"] == FIELDS, "予測表の範囲")
    sm.cc.al.check(rb.S0)
    s = b["sim"]
    require(all(getattr(s, k) is None for k in ("t", "ab", "pgm", "races", "overseas_first", "n_obs"))
            and s.calib == {} and list(s.late_prior.index) == m["codes"]
            and np.isfinite(s.late_prior.to_numpy(float)).all() and s.pace.late is not None, "採点表の混入・P2")
    require(m["window"] == s.window == "pub" and m["seed"] == s.seed == 42
            and m["before"] == m["model_before"] == s.fit_end == s.pace.info["before"] == "20260101"
            and m["clock_before"] == m["B2_before"] == m["pace_expected_before"] == "20250601"
            and m["calibration_through"] == "20250831" and m["P2"] == "2.0", "学習・較正の時点")
    require(set(s.pol) == set(m["policy_through"]) == set(sm.cc.CLASSES), "方策の区分")
    for name, pol in s.pol.items():
        require(name == pol.cls and pol.extra["window"] == s.window and pol.extra["fit_end"] == s.fit_end
                and pol.extra["date_max"] == m["policy_through"][name] == "20251228", "方策の最終日")
    # 事前の学習・温度較正時点は保存監査とこの版で固定。再推定しない。
    require(b["model"] == json.loads(rb.MODEL.read_bytes()), "展開事前の版")


def _cohort(m, fields):
    halves = [[c for c in m["codes"] if (c[:8] < HALF) == train] for train in (True, False)]
    for codes, expected in zip(halves, ((52, 111, 1624, 12885, 11456), (46, 94, 1338, 10512, 9269)), strict=True):
        n = [len(fields[c]) for c in codes]
        segments = sum(len(fields[c]) * (m["races"][c]["distance"] // 200) for c in codes)
        totals = len({c[:8] for c in codes}), len(codes), sum(n), segments, sum(k * (k - 1) // 2 for k in n)
        require(totals == expected, f"半期の対象件数 {totals} != {expected}")
    seen = {h for c in halves[0] for h in fields[c].horse}
    require(sum(h not in seen for c in halves[1] for h in fields[c].horse) == 538, "学習期の未出走頭数")


def inputs(root):
    """実績表を開かない。B5 は保存済みの規定幅の定義だけを照合する。"""
    m, _, saved = _indexes(root)
    bundle = pickle.loads(_bytes(root / SOURCE / "inputs.pkl", INPUTS_SHA))
    _check_basis(m, bundle)
    fields = {}
    for code, card in bundle["cards"].items():
        f = _check_card(code, card, m["races"][code], saved[code], bundle["sim"])
        fields[code] = card["field"] = f
    _cohort(m, fields)
    schema = root / JV_DIR / "schema.json"
    require(rb.digest(schema) == SCHEMA_SHA, "B5 の定義版")
    widths, end, _ = sm.om.load_widths(schema)
    require(widths == bundle["widths"] and str(end) == "20250601" and set(widths) == {1, 2, 3, 4}
            and all(np.isfinite(sm.om.width_vector(c, w=widths)).all() for c in widths), "B5 の幅・期限")
    sm.om._W = bundle["widths"]
    return m, bundle


def _annual(root, code, row, f):
    path = Path(row["path"])
    require(path.parent == Path("work/netkeiba/records") / code and re.fullmatch(r"v[0-9]{4}\.json", path.name),
            f"{code} 保存版の位置")
    rec = _read(root / path, row["sha256"])
    require(rec["raceId"] == code and rec["netkeibaId"] == code[:4] + code[8:] and rec["format"] == 1
            and rec["distance_m"] == f.attrs["race"].distance and rec["data"]["missing_numbers"] == [],
            f"{code} 年間保存版")
    runners = sorted(rec["data"]["runners"], key=lambda h: h["number"])
    nums = [h["number"] for h in runners]
    horses = [h["horseId"] for h in runners]
    require(nums == f.UMABAN.tolist() == row["numbers"] and horses == f.horse.tolist()
            and _ids(nums, horses) == row["identity_sha256"], f"{code} 年間保存馬")
    return runners


def _segments(runners, m):
    """転記から時刻・位置・距離の三表だけを取り出す。合計と JV は参照しない。"""
    n = len(runners)
    lap = np.empty((m, n))
    position = np.empty((m, n), dtype=int)
    distance = np.empty((m, n))
    for i, runner in enumerate(runners):
        segments = runner["segments"]
        require(len(segments) == m, "区間数")
        for j, seg in enumerate(segments):
            require(seg["end_m"] == (j + 1) * 200, "区間終点")
            t, p, d = seg["lap_s"], seg["position"], seg["distance_m"]
            require(type(p) is int and type(d) in (float, int) and np.isfinite(d) and d > 0, "横位置・実走距離")
            require(t is None or (type(t) in (int, float) and np.isfinite(t) and t > 0
                                  and abs(10 * t - round(10 * t)) <= 1e-10), "区間時計")
            lap[j, i] = np.nan if t is None else t
            position[j, i], distance[j, i] = p, d
    return dict(lap=lap, position=position, distance=distance)


def actual(root, manifest, bundle, codes):
    """照合用索引から指定された半期の競走だけを開く。1頭分の末尾以外の欠けは許可しない。"""
    m, _, saved = _indexes(root)
    codes = list(codes)
    require(m == manifest and len(codes) == len(set(codes)) and codes, "観測の指定と目録")
    train = codes[0][:8] < HALF
    expected = {c for c in m["codes"] if (c[:8] < HALF) == train}
    require(set(codes) == expected, "半期の競走が不一致")
    results = {}
    missing = totals = 0
    for code in codes:
        f = field_for(bundle["cards"][code], code)
        row = saved[code]
        runners = _annual(root, code, row, f)
        obs = _segments(runners, m["races"][code]["distance"] // 200)
        na = np.isnan(obs["lap"])
        require(not na[:-3].any() and np.all(na[-3:] == na[-1])
                and int((~na).sum()) == row["available"]["laps"]
                and obs["position"].size == row["available"]["positions"]
                and obs["distance"].size == row["available"]["distances"], f"{code} 観測件数と末尾欠測")
        missing += int(na.sum())
        totals += int((~na[1:]).sum())
        results[code] = obs
    require((missing, totals) == ((0, 11261) if train else (3, 9171)), "欠測・教師の件数")
    return results


def _corner(x, corner):
    order = x[f"c{corner}_order"].to_numpy(float)
    lane = x[f"l{corner}"].to_numpy(float)
    counts = x[[f"c{corner}_{sm.om.SEP_COL[s]}" for s in sm.om.SEPS]].to_numpy(float)
    require(sorted(order) == list(range(len(x))) and np.isfinite(lane).all()
            and np.all((lane >= 0) & (lane <= order) & (lane == np.floor(lane)))
            and np.all(np.isfinite(counts) & (counts >= 0) & (counts == np.floor(counts)))
            and np.array_equal(counts.sum(1), order)
            and np.isfinite(x[[f"r{corner}", f"g{corner}"]].to_numpy(float)).all(), "JV の角通過表")
    ix = np.argsort(order)
    require(np.all(np.diff(counts[ix], axis=0) >= 0)
            and np.all((lane[ix][1:] == 0) | (np.diff(lane[ix]) == 1)), "通過表記号・群内位置")


def _jv_race(code, r, x, card, runners, sim):
    f = field_for(card, code)
    attrs = f.attrs["race"]
    require(all(attrs[k] == r[k] for k in attrs.index) and x.date.eq(code[:8]).all()
            and x.normal.eq(True).all(), f"{code} JV の日付・競走条件")
    for k in ("UMABAN", "horse", "jockey", "waku", "weight", "age", "sex", "minarai", "blinker"):
        require(x[k].tolist() == f[k].tolist(), f"{code} JV の馬対応 {k}")
    lead = np.asarray(r.lead, float)
    require(lead.shape == (int(r.distance // 200),) and np.isfinite(lead).all()
            and np.all(np.diff(lead, prepend=0.) > 0) and abs(lead[2] - r.early3) <= 1e-10,
            f"{code} JV の先頭時計")
    require(np.isfinite(x[["soha", "last3", "t600", "fin"]].to_numpy(float)).all()
            and x.last3.between(28, 50).all() and x.soha.gt(x.last3).all()
            and np.allclose(x.soha - x.last3, x.t600, rtol=0, atol=1e-10)
            and x.fin.between(1, len(x)).all() and x.fin.eq(x.fin.astype(int)).all(), f"{code} JV の実績")
    for name, key in (("jv_time_s", "soha"), ("jv_last3_s", "last3")):
        require(np.allclose([h[name] for h in runners], x[key], rtol=0, atol=1e-10), f"{code} {name}")
    points = sim.tmpl[r.venue, r.track, r.distance]["points"]
    observed = [c for c in (1, 2, 3, 4) if x[f"c{c}_order"].notna().any()]
    corners = sm.corner_of(dict(points=points))
    require(set(corners) == set(observed) and 4 in corners and corners[observed[0]] == points[1][0],
            f"{code} JV の観測角と予測観測点")
    for corner in observed:
        _corner(x, corner)
    if code[:8] >= HALF:
        require(observed[0] != 4 and x.fin.eq(1).sum() == 1, f"{code} 初角または勝者")


def jv(root, manifest, bundle):
    """両予測を固定後、検査・採点時にのみ呼ぶ。予測用の辞書に表を戻さない。"""
    m, flat, saved = _indexes(root)
    require(m == manifest and m["JV"]["through"] == "20261220", "JV 照合の対象")
    require(rb.digest(root / flat["index"]) == flat["sha256"], "年間索引の版")
    races, runs = (pickle.loads(_bytes(root / JV_DIR / k, digest)) for k, digest in JV_SHA.items())
    groups = rb.group(runs)
    refs = races[races.date < "20250601"]
    require(races.index.is_unique and len(refs) == 18033 and len(races) == 18033 + len(m["codes"])
            and set(races.index) == set(refs.index) | set(m["codes"]) and len(runs) == m["horses"]
            and set(groups) == set(m["codes"]), "JV の基準群と対象")
    for code in m["codes"]:
        card = bundle["cards"][code]
        f = field_for(card, code)
        runners = _annual(root, code, saved[code], f)
        x = groups[code].sort_values("UMABAN")
        r = races.loc[code]
        _jv_race(code, r, x, card, runners, bundle["sim"])
        lo, hi, ref = rb.rc.cuts(refs, r)
        require(ref == m["races"][code]["draw_reference"]
                and np.allclose([lo, hi], card["cuts"], rtol=0, atol=1e-10), f"{code} 時計境界と参照群")
    return races, runs
