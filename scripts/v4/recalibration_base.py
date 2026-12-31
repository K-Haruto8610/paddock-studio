"""時系列比較の基準入力と未採点の全試行を保存する。docs/recalibration-prereg.md 参照。"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import pickle
import sys

# 各ワーカーと学習済み方策の読み込みを同じ CPU 条件にする。
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
for name in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[name] = "1"
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]

import numpy as np
import pandas as pd
import simulator as sm
import regime_card as rc
from regime_replay import Draw, subset

PLAN = "fa237c692c06208e1a15c0f518829a77bc9d1658"
DIAGNOSTIC_PLAN = "a79dd43a3fbabc61b8763d9c127afea55e1f6ae8"
WINDOWS = ("sel", "rep")
N, K, SEED = 128, 128, 42
DISTANCES = (1200, 1400, 1600, 1800, 2000)
MODEL = HERE.parents[1] / "models/regime/regime-model.json"
S0 = ["RACE_CODE", "UMABAN"] + sm.STATIC
B2 = ["fig_pre_ctx", "b_fast", "figure_sd"]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with Path(path).open("rb") as fh:
        return hashlib.file_digest(fh, "sha256").hexdigest()


def write_json(path, data):
    value = json.dumps(data, ensure_ascii=False, allow_nan=False, indent=2)
    with path.open("x", encoding="utf-8") as fh:
        fh.write(value + "\n")


def save(path, data):
    with path.open("xb") as fh:
        pickle.dump(data, fh, protocol=5)
    return digest(path)


def assets_hashes(assets):
    paths = ["v4/" + s for s in ("transitions.pkl", "runs.pkl", "races.pkl", "figure_b2.pkl",
                                  "schema.json", "c/ability.pkl", "c/overseas_first.pkl", "c/calib_s42.json")]
    for w in WINDOWS:
        paths.append(f"v3/v20_{w}_seed42.pkl")
        paths.extend(f"v4/c/policy_{w}_{s}_s42.pt" for s in sm.cc.CLASSES)
    return {s: digest(assets / s) for s in paths}


def set_assets(assets):
    require(assets.name == "outputs", "use the saved outputs directory")
    sm.cc.ROOT = assets.parent
    sm.cc.OUT4 = sm.om.OUT = assets / "v4"
    sm.cc.OUT = assets / "v4/c"
    require(sm.ps.DEV.type == "cpu", "CPU only")


def reason(code, sim, runners, starters, v2):
    """事前登録された適格性のみ。成績の値・誤差は選別に使わない。"""
    r = sim.races.loc[code]
    if code not in v2:
        return "no P2"
    if r.distance not in DISTANCES or r.surface not in (0, 1):
        return "surface or distance"
    key = r.venue, r.track, r.distance
    if key not in sim.tmpl:
        return "course"
    pts = sim.tmpl[key]["points"]
    corners = sm.corner_of(dict(points=pts))
    if 4 not in corners or pts[1][0] not in corners.values():
        return "corner layout"
    std = sim.pace._std(r)
    if std is None or len(std) != len(sm.lead_marks(r.distance)) or not np.isfinite(std).all():
        return "course standard"
    refs = sim.races
    before = (refs.date < str(rc.REF_END)) & (refs.surface == r.surface) & (refs.distance == r.distance)
    if refs.loc[before, "early3"].count() < rc.MIN_REF:
        return "reference group"
    if code not in starters or code not in runners:
        return "missing field"
    runs, s0, p2 = runners[code], starters[code], v2[code]
    nums = set(runs.UMABAN)
    if not (len(nums) == r.field == len(runs) == len(s0) == len(p2) and nums == set(s0.UMABAN) == set(p2.UMABAN)):
        return "incomplete field"
    # 履歴にない角や初出走の過去走は現行の方策と同じ欠測のまま扱う。
    mandatory = [k for k in S0 if not k.startswith("past_")] + ["past_first_n"]
    if s0[mandatory].isna().any().any() or not np.isfinite(p2.last3).all():
        return "pre-race inputs"
    if not runs.normal.eq(True).all() or not np.isfinite(runs.last3).all():
        return "completion or final section"
    for c in corners:
        if runs[[f"c{c}_order", f"r{c}", f"g{c}", f"l{c}"]].isna().any().any():
            return "corner observation"
    if not (isinstance(r.lead, np.ndarray) and len(r.lead) == len(std)
            and np.isfinite(r.lead).all() and np.isfinite(r.early3)):
        return "clock availability"
    return None


def ids_hash(codes):
    return hashlib.sha256("".join(codes).encode("ascii")).hexdigest()


def select(sim, runners, starters, v2, expected):
    codes = sm.window_codes(sim, sim.window)
    require(len(codes) == len(set(codes)), "duplicate races")
    eligible, excluded = [], {}
    for code in sorted(set(codes) | set(v2)):
        require(len(code) == 16 and code.isascii() and code.isdigit(), "race ID")
        why = reason(code, sim, runners, starters, v2) if code in codes else "outside window_codes"
        if why:
            excluded[code] = why
        else:
            eligible.append(code)
    eligible.sort(key=lambda c: (ids_hash([c]), c))
    require(len(eligible) >= N, f"{sim.window}: only {len(eligible)} eligible")
    selected = eligible[:N]
    excluded.update(dict.fromkeys(eligible[N:], "after hash cutoff"))
    actual = ids_hash(selected)
    require(actual == expected, f"{sim.window}: IDs {actual} != independent selection {expected}")
    return dict(codes=selected, ids_sha256=actual, eligible=len(eligible), excluded=excluded)


def card(sim, code, starts, runs):
    """予測器には事前列だけを渡す。過去走の末日を各馬について記録する。"""
    r = sim.races.loc[code, ["date", *sm.tr.RACE_COLS]].copy()
    r.attrs.clear()
    require(r.date == code[:8] and starts.date.eq(r.date).all() and runs.date.eq(r.date).all(), f"{code}: date")
    f = starts.sort_values("UMABAN").reset_index(drop=True)
    actual = runs.set_index("UMABAN").loc[f.UMABAN]
    for col in sm.tr.RACE_COLS:
        require(f[col].eq(r[col]).all(), f"{code}: race {col}")
    for col, key in sm.tr.RUN_COLS.items():
        raw = actual[key].to_numpy()
        # transitions.assemble は float64 列を float32 に変換して保存する。
        saved = raw.astype(np.float32) if raw.dtype == np.float64 else raw
        require(np.array_equal(f[col].to_numpy(), saved), f"{code}: field {col}")
    key = pd.MultiIndex.from_arrays([f.RACE_CODE, f.UMABAN])
    ab = sim.ab.loc[key]
    require(ab.date.eq(r.date).all(), f"{code}: B2 date")
    f = f[S0].copy()
    f.attrs.clear()
    for col in B2:
        f[col] = ab[col].to_numpy()
    f["n_obs"] = sim.n_obs.loc[key].to_numpy()
    require(np.isfinite(f[B2 + ["n_obs"]]).all().all(), f"{code}: B2")
    f["previous_distance"] = actual.previous_distance.to_numpy()
    previous = actual.previous_date
    require(previous.isna().eq(actual.previous_distance.isna()).all()
            and previous.dropna().lt(r.date).all(), f"{code}: history")
    f.attrs["race"] = r
    # 直近走と同様に、過去の前後差の累計も馬別・区分別に前日までに絞ってから渡す。
    pgm = sim.pgm.loc[(sim.pgm.date < r.date) & sim.pgm.horse.isin(f.horse)]
    pgm = pgm.groupby(["horse", "seg_cat"]).tail(1).copy()
    overseas = sim.overseas_first
    overseas = overseas[(overseas < r.date) & overseas.index.isin(f.horse)].copy()
    lo, hi, ref = rc.cuts(sim.races, r)
    scale = sim.pace_scale(r)
    std600 = sm.time_at(sim.pace._std(r), float(r.distance), 600.)
    row = dict(field=f, pgm=pgm, overseas=overseas, cuts=(lo, hi), scale=scale, std600=std600)
    past_dates = [*previous.dropna(), *pgm.date, *overseas]
    meta = dict(nums=f.UMABAN.tolist(), before=r.date, policy_before=sim.fit_end, p2_before=sim.fit_end,
                calibration_through="20250831", prior_through=max(past_dates, default=None),
                previous_dates=previous.astype(object).where(previous.notna(), None).tolist(),
                draw_reference=ref, distance=int(r.distance), surface=int(r.surface))
    return row, meta


def group(frame):
    require(not frame.duplicated(["RACE_CODE", "UMABAN"]).any(), "duplicate field key")
    return dict(iter(frame.groupby("RACE_CODE", sort=False)))


def prepare(assets, out, expected):
    set_assets(assets)
    hashes = assets_hashes(assets)
    w, cutoff, _ = sm.om.load_widths()
    require(str(cutoff) == "20250601", "B5 cutoff")
    model = json.loads(MODEL.read_bytes())
    races = pd.read_pickle(assets / "v4/races.pkl")
    runs = pd.read_pickle(assets / "v4/runs.pkl")
    require(races.index.is_unique and not runs.duplicated(["horse", "date"]).any(), "race or horse-day duplicate")
    # c_card.previous_distances と同じ直近走。各馬1日1走を検査した上で当日を含めない。
    runs = runs.sort_values(["horse", "date"])
    prev = runs.groupby("horse", sort=False)[["date", "RACE_CODE"]].shift()
    runs["previous_date"] = prev.date
    runs["previous_distance"] = prev.RACE_CODE.map(races.distance)
    t = sm.cc.load_transitions()  # allowlist.check
    require(not sm.cc.al.check(t.columns)["listed_but_absent"], "transition schema")
    ab = sm.cc.ability_table()
    require(str(ab.attrs["fit_end"]) == "20250601", "B2 cutoff")
    t = sm.cc.policy_table(t=t, ab=ab)
    runners = group(runs[runs.date.between("20250601", "20251231")])
    starters = group(t[t.seg_cat.eq("S0") & t.date.between("20250601", "20251231")])
    manifest = dict(plan=PLAN, assets=hashes, regime_sha256=digest(MODEL), seed=SEED, K=K,
                    command=sys.argv, cpu=True, windows={},
                    sources=dict(S0=S0, B2=B2, n_obs="figure_b2.n_obs_before_p_public",
                                 previous_distance="previous race strictly before date",
                                 race=["date", *sm.tr.RACE_COLS], late_prior="v20.last3 mean"))
    for window in WINDOWS:
        print(window, "loading policies", flush=True)
        p2 = pd.read_pickle(assets / f"v3/v20_{window}_seed{SEED}.pkl")
        window_dates = sm.cc.WINDOWS[window]
        require(p2.RACE_CODE.str[:8].between(window_dates["start"], window_dates["end"]).all(), "P2 dates")
        sim = sm.Sim(window, SEED, t=t, races=races)
        require(sim.calib["window"] == "sel" and sim.calib["seed"] == SEED, "calibration")
        for cls, policy in sim.pol.items():
            x = policy.extra
            require(policy.cls == cls and x["window"] == window and x["fit_end"] == sim.fit_end
                    and x["date_max"] < sim.fit_end, f"{window}: {cls} policy")
        m = select(sim, runners, starters, group(p2), expected[window])
        m["policy_through"] = {k: p.extra["date_max"] for k, p in sim.pol.items()}
        m["races"], cards = {}, {}
        for code in m["codes"]:
            cards[code], m["races"][code] = card(sim, code, starters[code], runners[code])
        m["horses"] = sum(len(v["nums"]) for v in m["races"].values())
        # 必要な状態のみ直列化。未来の遷移や採点用の表をワーカーに持ち込まない。
        sim.t = sim.races = sim.pgm = sim.ab = sim.n_obs = sim.overseas_first = None
        sim.late_prior = sim.late_prior.loc[m["codes"]].copy()
        require(np.isfinite(sim.late_prior).all(), f"{window}: missing P2")
        sim.calib = {}
        directory = out / window
        directory.mkdir()
        data = dict(sim=sim, cards=cards, widths=w, model=model)
        m["inputs_sha256"] = save(directory / "inputs.pkl", data)
        manifest["windows"][window] = m
        print(window, m["eligible"], "eligible,", N, "fixed,", m["horses"], "horses", flush=True)
    write_json(out / "manifest.json", manifest)
    return manifest


def display_issues(rj, sub, m):
    """公開用形式で拒否される全値を記録。判定は clip_race の丸め後、値は丸め前も保持。"""
    issues = []

    def inspect(key, value, raw, lo, hi, num=None, corner=None):
        require(np.isfinite(raw) and np.isfinite(value), f"{sub['code']}: display {key}")
        if not lo <= value <= hi:
            issues.append(dict(key=key, horse=num, corner=corner, raw=float(raw), display=value))

    corners = sm.corner_of(sub)
    lengths = {c: sm.om.seconds_to_lengths(sub["gap"][kind][m], c, rule="nearest")
               for c, kind in corners.items()}
    finish = sub["T"][m]
    gaps = sm.om.finish_seconds_to_lengths(finish - finish.min())
    for i, num in enumerate(sub["nums"].tolist()):
        row = rj["horses"][str(num)]
        for pos in row["positions"]:
            c = pos["corner"]
            inspect("corner_gap", pos["gap"], lengths[c][i], 0., 60., num, c)
        require(row["last3"] == row["last3Free"], "last3 mismatch")
        inspect("last3", row["last3"], sub["last3"][m, i], 28., 50., num)
        inspect("finish_gap", row["finish"]["gap"], gaps[i], 0., 80., num)
    inspect("pace", rj["pace"]["early"], np.median(sub["P"]), -10., 10.)
    try:
        sm.clip_race(rj)
    except ValueError as exc:
        key = {
            "代表走の角の馬身差が表示範囲外です": "corner_gap",
            "代表走の上がりが表示範囲外です": "last3",
            "代表走の着差が表示範囲外です": "finish_gap",
            "前半ペースの中央値が表示範囲外です": "pace",
        }.get(str(exc))
        if key is None:
            raise
        require(any(issue["key"] == key for issue in issues), f"clip_race and display audit disagree: {key}")
    else:
        require(not issues, "clip_race and display audit disagree")
    return issues


def check_prediction(code, res, draw, scale, h, std600):
    """全標識・全試行、実現した形とその代表を独立に再構成する。"""
    nums = draw.field.UMABAN.to_numpy()
    lo, hi = draw.field.lo.iloc[0], draw.field.hi.iloc[0]
    require(res is not None and res["code"] == code and res["K"] == K
            and np.array_equal(res["nums"], nums), f"{code}: missing run or horse")
    marks, lead = res["marks"], res["lead"]
    require(np.array_equal(marks, np.arange(200, res["D"] + 1, 200))
            and lead.shape == (K, len(marks)), f"{code}: marks")
    for gap in [*res["gap"].values(), *res["mark_gap"].values()]:
        require(gap.shape == (K, len(nums)) and np.isfinite(gap).all()
                and np.all(gap.min(1) == 0), f"{code}: time gaps")
    times = lead[:, :, None] + np.stack([res["mark_gap"][p] for p in marks], 1)
    require(np.isfinite(times).all() and (times[:, 0] > 0).all() and (np.diff(times, axis=1) > 0).all()
            and np.array_equal(res["T"], times[:, -1])
            and np.array_equal(res["last3"], times[:, -1] - times[:, -4])
            and np.array_equal(res["P"], lead[:, 2] - std600), f"{code}: trial clocks")
    first = res["gap"][res["points"][1][0]].argmin(1)
    ids = first * 3 + np.where(lead[:, 2] < lo, 0, np.where(lead[:, 2] > hi, 2, 1))
    count = np.bincount(ids, minlength=len(nums) * 3).reshape(len(nums), 3)
    prior = draw.probabilities(draw.field.set_index("UMABAN"))
    require(np.array_equal(ids, draw.ids) and count.sum() == K and abs(draw.prob.sum() - 1) <= 1e-9
            and np.allclose(draw.prob, (count + prior) / (K + 1), rtol=0, atol=1e-12),
            f"{code}: shape probabilities or counts")
    # regime_replay.summarize と同じ確率順・同じ群内代表。公開用範囲の監査だけは
    # 全実現形で独立に行う。範囲外でも元の標本は変更せず、公開可能とは扱わない。
    top, audit = [], []
    for rank, idx in enumerate(np.argsort(-draw.prob.ravel(), kind="stable"), 1):
        ix = np.flatnonzero(ids == idx)
        leader = int(nums[idx // 3])
        probability = float(draw.prob.flat[idx])
        if not len(ix):
            if rank <= 3:
                # 再登録した表示診断。推定確率に残った事前の分と実現本数を区別し、
                # 代表が存在しない表示枠はそのまま保存する。別の形で補わない。
                require(probability == prior.flat[idx] / (K + 1), f"{code}: non-prior empty shape")
                top.append(None)
                audit.append(dict(rank=rank, cell=int(idx), leader=leader, sample=None, count=0,
                                  probability=probability, issues=[]))
            continue
        sub = subset(res, ix)
        m = sm.medoid(sub)
        sample = int(ix[m])
        rj = sm.race_json(sub, k=m, h=h, scale=scale)
        require(ids[sample] == idx and rj["horses"][str(leader)]["positions"][0]["rank"] == 1
                and rj["v4"]["runShown"] == m, f"{code}: representative")
        if rank <= 3:
            top.append(sample)
        audit.append(dict(rank=rank, cell=int(idx), leader=leader, sample=sample, count=len(ix),
                          probability=probability, issues=display_issues(rj, sub, m)))
    require(len(top) == 3 and sum(row["count"] for row in audit) == K, f"{code}: representative counts")
    return top, audit


def predict(sim, code, card_data, model):
    """regime_card._generate と同じ発走前の変換。乱数列だけは登録どおり開催ID単位。"""
    field = card_data["field"]
    sim.pgm = card_data["pgm"]
    sim.overseas_first = card_data["overseas"]
    f = field.copy()
    f["change"] = ((f.distance - f.previous_distance) / 400).where(f.previous_distance.notna(), 0)
    f["speed"] = 1 - f.past_first_rank.fillna(.5)
    f["prior"] = f.past_lead_rate.fillna(.1)
    f["pressure"] = f.prior.sum()
    f["gate"] = f.waku / 8
    f["size"] = f.field / 18
    f["lo"], f["hi"] = card_data["cuts"]
    draw = Draw(f, model)
    rng = np.random.default_rng([SEED, int(code)])
    res = sim.simulate(code, K=K, field=field, rng=rng, regime=draw)
    scale, std600 = card_data["scale"], card_data["std600"]
    representatives, audit = check_prediction(code, res, draw, scale, sim.h, std600)
    return dict(res=res, prob=draw.prob, ids=draw.ids, cuts=card_data["cuts"], scale=scale,
                std600=std600, h=sim.h, representatives=representatives, display=audit)


def _init(path, configure):
    global _bundle, _configure
    with path.open("rb") as fh:
        _bundle = pickle.load(fh)
    _configure = configure
    sm.om._W = _bundle["widths"]


def _run(task):
    code, variant = task
    sim = _bundle["sim"]
    if _configure is not None:
        _configure(sim, variant)
    return predict(sim, code, _bundle["cards"][code], _bundle["model"])


def generate(out, window, variants, workers, configure):
    """configure(sim, variant) は各レース前に毎回同じ基準値から設定すること。"""
    m = json.loads((out / "manifest.json").read_bytes())["windows"][window]
    codes = m["codes"]
    path = out / window / "inputs.pkl"
    require(len(codes) == len(set(codes)) == N and ids_hash(codes) == m["ids_sha256"]
            and digest(path) == m["inputs_sha256"], f"{window}: inputs changed")
    require(variants and len(set(variants)) == len(variants) and workers >= 1, "variants or workers")
    result = {}
    with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(path, configure)) as pool:
        for variant in variants:
            require(variant.isalnum() and (variant == "base") == (configure is None), "variant")
            dest = out / window / f"{variant}.pkl"
            require(not dest.exists(), f"output exists: {dest}")
            records = {}
            tasks = [(code, variant) for code in codes]
            for code, record in zip(codes, pool.map(_run, tasks), strict=True):
                require(record["res"]["code"] == code
                        and record["res"]["nums"].tolist() == m["races"][code]["nums"], f"{code}: pairing")
                records[code] = record
                if len(records) % 32 == 0:
                    print(window, variant, len(records), "/", N, flush=True)
            result[variant] = save(dest, records)
            write_json(out / window / f"{variant}-display.json",
                       {code: record["display"] for code, record in records.items()})
            del records
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, required=True)
    parser.add_argument("--resume-manifest", help="未生成の両窓の入力を確認してから予測を開始する場合の SHA256")
    for window in WINDOWS:
        parser.add_argument(f"--{window}-ids", required=True, help="SHA256 of concatenated IDs in selection order")
    args = parser.parse_args()
    assets, out = args.assets.resolve(), args.out.resolve()
    require(args.workers >= 1 and not out.is_relative_to(assets), "worker count or output path")
    expected = dict(sel=args.sel_ids, rep=args.rep_ids)
    if args.resume_manifest:
        set_assets(assets)
        require(digest(out / "manifest.json") == args.resume_manifest, "changed manifest")
        m = json.loads((out / "manifest.json").read_bytes())
        require(m["plan"] == PLAN and m["K"] == K and m["seed"] == SEED, "different plan")
        require(assets_hashes(assets) == m["assets"] and digest(MODEL) == m["regime_sha256"], "assets changed")
        for w in WINDOWS:
            row = m["windows"][w]
            require(ids_hash(row["codes"]) == expected[w] and digest(out / w / "inputs.pkl") == row["inputs_sha256"]
                    and not (out / w / "base.pkl").exists(), f"{w}: cannot restart")
    else:
        out.mkdir(parents=True, exist_ok=False)
        m = prepare(assets, out, expected)
    hashes = {w: generate(out, w, ("base",), args.workers, None) for w in WINDOWS}
    require(assets_hashes(assets) == m["assets"] and digest(MODEL) == m["regime_sha256"], "assets changed")
    write_json(out / "baseline.json", dict(plan=PLAN, diagnostic_plan=DIAGNOSTIC_PLAN,
                                          manifest_sha256=digest(out / "manifest.json"), predictions=hashes))
    print("Unscored baseline saved", json.dumps(hashes), flush=True)


if __name__ == "__main__":
    main()
