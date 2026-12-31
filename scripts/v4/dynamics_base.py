"""同時更新の基準を3群に分けて固定する。docs/dynamics-method-prereg.md を参照。"""
import argparse
import json
from pathlib import Path
import pickle
import shutil
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recalibration_base as rb
from recalibration_base import require, digest, sm, pd, np

METHOD = "7203eafca091421e7bf529a5a0f7918e432e6b64"
PREVIOUS = "545f0900aef6db4b0165d87716d8a51c8fb7a3ebd8dfc9f23565e9f12e9c35fb"
GROUPS = {
    "sel": ("sel", 128, 1660, "f16dacb9ff8df47278c0e80d74ad449b2632de9507feffe9bab5e85f5b5b90b5"),
    "known": ("rep", 128, 1721, "038e8f6caf223fbd8d027506f46ae219b2ddc17d22d04e871726d8543224486b"),
    "held": ("rep", 87, 1155, "7815f65eedbf2333ff65e537e5dc6ca43e8f63d00de2217441b9de4bc705ef9e"),
}


def read(path, sha):
    require(digest(path) == sha, f"hash mismatch: {path.name}")
    return json.loads(path.read_bytes())


def check_group(out, name, m):
    """照合は選んだ群だけで行う。実測表・予測値を開かない。"""
    window, n, horses, ids = GROUPS[name]
    codes = m["codes"]
    require(len(set(codes)) == len(codes) == n and set(m["races"]) == set(codes)
            and rb.ids_hash(codes) == m["ids_sha256"] == ids and m["horses"] == horses, f"{name}: cohort")
    path = out / name / "inputs.pkl"
    require(digest(path) == m["inputs_sha256"], f"{name}: inputs")
    with path.open("rb") as f:
        bundle = pickle.load(f)
    sim, cards = bundle["sim"], bundle["cards"]
    require(sim.window == window and sim.seed == rb.SEED and list(cards) == codes
            and list(sim.late_prior.index) == codes and np.isfinite(sim.late_prior).all(), f"{name}: model")
    require(all(getattr(sim, k) is None for k in ("t", "races", "pgm", "ab", "n_obs", "overseas_first")),
            f"{name}: unexpected table")
    require(sum(len(cards[c]["field"]) for c in codes) == horses, f"{name}: horse count")
    # rb.card は S0 の figure_sd を B2 の同名列で置換し、列順を保つ。
    require(set(rb.S0) & set(rb.B2) == {"figure_sd"}, "unexpected overlapping fields")
    fields = rb.S0 + [k for k in rb.B2 if k != "figure_sd"] + ["n_obs", "previous_distance"]
    for c in codes:
        row, meta = cards[c], m["races"][c]
        field = row["field"]
        require(field.RACE_CODE.eq(c).all() and list(field.UMABAN) == meta["nums"] == sorted(set(meta["nums"]))
                and list(field.columns) == fields
                and list(field.attrs["race"].index) == ["date", *sm.tr.RACE_COLS], f"{name}: fields")
        require(meta["before"] == c[:8] and meta["policy_before"] == meta["p2_before"] == sim.fit_end
                and sim.fit_end <= c[:8] and (meta["prior_through"] is None or meta["prior_through"] < c[:8])
                and all(d is None or d < c[:8] for d in meta["previous_dates"])
                and row["pgm"].date.lt(c[:8]).all() and row["overseas"].lt(c[:8]).all(), f"{name}: date")


def held_inputs(assets, target, known):
    """前回と同じカード生成。rep のハッシュ順で前回見送った全戦だけを取り出す。"""
    races, runs = (pd.read_pickle(assets / f"v4/{s}.pkl") for s in ("races", "runs"))
    require(races.index.is_unique and not runs.duplicated(["horse", "date"]).any(), "duplicate")
    runs = runs.sort_values(["horse", "date"])
    prev = runs.groupby("horse", sort=False)[["date", "RACE_CODE"]].shift()
    runs["previous_date"] = prev.date
    runs["previous_distance"] = prev.RACE_CODE.map(races.distance)
    t, ab = sm.cc.load_transitions(), sm.cc.ability_table()
    require(not sm.cc.al.check(t.columns)["listed_but_absent"] and str(ab.attrs["fit_end"]) == "20250601",
            "transition schema or B2 cutoff")
    t = sm.cc.policy_table(t=t, ab=ab)
    sim = sm.Sim("rep", rb.SEED, t=t, races=races)
    require(sim.calib["window"] == "sel" and sim.calib["seed"] == rb.SEED, "calibration")
    for cls, policy in sim.pol.items():
        x = policy.extra
        require(policy.cls == cls and x["window"] == "rep" and x["fit_end"] == sim.fit_end
                and x["date_max"] == known["policy_through"][cls] < sim.fit_end, "policy")
    p2 = pd.read_pickle(assets / "v3/v20_rep_seed42.pkl")
    require(p2.RACE_CODE.str[:8].between("20250901", "20251231").all(), "P2 dates")
    runners = rb.group(runs[runs.date.between("20250901", "20251231")])
    starters = rb.group(t[t.seg_cat.eq("S0") & t.date.between("20250901", "20251231")])
    original = rb.select(sim, runners, starters, rb.group(p2), known["ids_sha256"])
    require(all(known[k] == v for k, v in original.items()), "rep eligibility")
    held = [c for c, why in known["excluded"].items() if why == "after hash cutoff"]
    codes = sorted(held, key=lambda c: (rb.ids_hash([c]), c))
    require(len(codes) == GROUPS["held"][1] and rb.ids_hash(codes) == GROUPS["held"][3], "held selection")
    excluded = {c: why for c, why in known["excluded"].items() if why != "after hash cutoff"}
    excluded.update(dict.fromkeys(known["codes"], "previously selected"))
    m = dict(codes=codes, ids_sha256=rb.ids_hash(codes), policy_through=known["policy_through"],
             eligible=known["eligible"], excluded=excluded, races={})
    cards = {}
    # rb.card は S0 の figure_sd を B2 の同名列で置換し、列順を保つ。
    require(set(rb.S0) & set(rb.B2) == {"figure_sd"}, "unexpected overlapping fields")
    fields = rb.S0 + [k for k in rb.B2 if k != "figure_sd"] + ["n_obs", "previous_distance"]
    for c in codes:
        cards[c], m["races"][c] = rb.card(sim, c, starters[c], runners[c])
    m["horses"] = sum(len(row["nums"]) for row in m["races"].values())
    sim.t = sim.races = sim.pgm = sim.ab = sim.n_obs = sim.overseas_first = None
    sim.late_prior = sim.late_prior.loc[codes].copy()
    sim.calib = {}
    widths, cutoff, _ = sm.om.load_widths()
    require(str(cutoff) == "20250601", "B5 cutoff")
    bundle = dict(sim=sim, cards=cards, widths=widths, model=json.loads(rb.MODEL.read_bytes()))
    m["inputs_sha256"] = rb.save(target / "inputs.pkl", bundle)
    return m


def check_assets(assets, m):
    require(m["assets"] == rb.assets_hashes(assets) and digest(rb.MODEL) == m["regime_sha256"]
            and m["cpu"] and m["seed"] == rb.SEED and m["K"] == rb.K, "assets or protocol")


def prepare(assets, out, previous):
    lock = read(previous / "baseline.json", PREVIOUS)
    m = read(previous / "manifest.json", lock["manifest_sha256"])
    check_assets(assets, m)
    out.mkdir(parents=True, exist_ok=False)
    m.update(plan=METHOD, previous_sha256=PREVIOUS, command=sys.argv)
    windows = m["windows"]
    windows["known"] = windows.pop("rep")
    for name, (w, _, _, _) in GROUPS.items():
        dest = out / name
        dest.mkdir()
        if name == "held":
            windows[name] = held_inputs(assets, dest, windows["known"])
        else:
            for file in ("inputs.pkl", "base.pkl", "base-display.json"):
                shutil.copyfile(previous / w / file, dest / file)
            require(digest(dest / "base.pkl") == lock["predictions"][w]["base"], "previous predictions")
        check_group(out, name, windows[name])
    require(len({c for row in windows.values() for c in row["codes"]}) == 343, "overlap")
    rb.write_json(out / "manifest.json", m)
    print("Fixed inputs", digest(out / "manifest.json"), flush=True)


def generate(out, group, variants, workers, configure):
    """各群を順に実行。rb.N は旧生成器の親プロセスでの件数検査だけに用いる。"""
    m = json.loads((out / "manifest.json").read_bytes())["windows"][group]
    check_group(out, group, m)
    with patch.object(rb, "N", GROUPS[group][1]):
        return rb.generate(out, group, variants, workers, configure)


def baseline(assets, out, previous, expected, plan, workers):
    m = read(out / "manifest.json", expected)
    require(m["plan"] == METHOD and m["previous_sha256"] == PREVIOUS, "method")
    check_assets(assets, m)
    lock = read(previous / "baseline.json", PREVIOUS)
    predictions = {}
    for name in ("sel", "known"):
        check_group(out, name, m["windows"][name])
        row = lock["predictions"][GROUPS[name][0]]
        require(digest(out / name / "base.pkl") == row["base"], f"{name}: predictions")
        predictions[name] = row
    predictions["held"] = generate(out, "held", ("base",), workers, None)
    check_assets(assets, m)
    require(digest(out / "manifest.json") == expected, "manifest changed")
    rb.write_json(out / "baseline.json", dict(plan=plan, method=METHOD, manifest_sha256=expected,
                  predictions=predictions, display={g: digest(out / g / "base-display.json") for g in GROUPS}))
    print("Unscored baseline", digest(out / "baseline.json"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("assets", "out", "previous"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--manifest-sha256")
    p.add_argument("--plan")
    p.add_argument("--workers", type=int)
    args = p.parse_args()
    assets, out, previous = args.assets.resolve(), args.out.resolve(), args.previous.resolve()
    require(not out.is_relative_to(assets) and not out.is_relative_to(previous), "separate output")
    root = HERE.parents[1]
    subprocess.run(["git", "diff", "--quiet", METHOD, "--", "scripts/v4", "docs/dynamics-method-prereg.md",
                    ":(exclude)scripts/v4/dynamics*.py"], cwd=root, check=True)
    rb.set_assets(assets)
    if args.manifest_sha256 is None:
        require(args.workers is None and args.plan is None, "prepare only")
        prepare(assets, out, previous)
    else:
        require(args.plan and len(args.plan) == 40 and all(c in "0123456789abcdef" for c in args.plan)
                and args.workers and args.workers > 0, "plan and workers required")
        subprocess.run(["git", "merge-base", "--is-ancestor", args.plan, "HEAD"], cwd=root, check=True)
        subprocess.run(["git", "diff", "--quiet", args.plan, "--", "docs/dynamics-prereg.md"], cwd=root, check=True)
        require((root / "docs/dynamics-prereg.md").is_file(), "plan missing")
        baseline(assets, out, previous, args.manifest_sha256, args.plan, args.workers)


if __name__ == "__main__":
    main()
