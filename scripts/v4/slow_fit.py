"""sustain と選定10案を固定して採点。評価3群は全群の予測固定後にだけ採点する。"""
import argparse
import json
import os
from pathlib import Path
import pickle
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import slow_base as db
from slow_base import rb, require, digest, sm, pd
import slow_metrics as dm
import recalibration_fit as rc
import slow_prior as sp

PLAN = "300a4910d99e3c862b5de375a40a5cdf92e97147"
BASELINE = "5e857f2f57753c74a2907e7833e20dcf0a2094afd0655262d16ccd72288b84f6"
PRIOR = "187db557edbcc5905c60571008a09324a96ea91b4f11d319b16f6c8665cda4ad"
REPORTING = ("known", "held", "year")
SWITCHES = {name: list(values) for name, values in sm.SLOW.items()}
# 比較処理や報告だけを後で足しても、登録・走行・測定のコードは同一のものに限定。
SOURCES = ("scripts/v4", "app/alignmentData.ts", "docs/slow-prereg.md", "docs/slow-method-prereg.md",
           ":(exclude)scripts/v4/slow_eval.py", ":(exclude)scripts/v4/slow_volume.py")


def _prior():
    return sp.load_prior(Path(os.environ["SL_PRIOR_DIR"]) / "model.json", PRIOR)


def configure(sim, variant):
    """基準を含む各走で sustain を明示。前走の設定や他の研究用の差し替えを拒否する。"""
    require(variant in (dm.CONTROL, *dm.CANDIDATES)
            and not {"dynamics", "slow", "slow_prior", "simulate", "_rc_original"} & vars(sim).keys(),
            "mixed settings")
    if variant != dm.CONTROL:
        if sm.SLOW[variant][0] is not None:
            sim.slow_prior = _prior()
        sim.slow = variant
    sim.dynamics = dm.CONTROL


def _check_revision(revision):
    require(len(revision) == 40 and all(c in "0123456789abcdef" for c in revision), "invalid revision")
    rc._git("merge-base", "--is-ancestor", revision, "HEAD")
    rc._git("diff", "--quiet", revision, "--", *SOURCES)


def _settings(out, group, baseline_sha256, selection_sha256):
    require(group in db.GROUPS and tuple(sm.SLOW) == dm.CANDIDATES, "group or variants")
    if group == "sel":
        require(selection_sha256 is None, "selection not expected")
        return dm.CANDIDATES
    require(selection_sha256 is not None, "frozen selection required")
    selected = db.read(out / "selection.json", selection_sha256)
    require(selected["group"] == "sel" and selected["plan"] == PLAN and selected["method"] == db.METHOD
            and selected["baseline_sha256"] == baseline_sha256 and selected["selected"] in dm.SELECTABLE
            and selected["selected"] == selected["ranking"][0] and selected["switches"] == SWITCHES
            and selected["prior_sha256"] == PRIOR,
            "wrong selection")
    _check_revision(selected["generation_revision"])
    return (selected["selected"],)


def _inputs(assets, out, group, baseline_sha256):
    require(baseline_sha256 == BASELINE, "wrong baseline")
    _prior()
    rb.set_assets(assets)
    base = db.read(out / "baseline.json", baseline_sha256)
    m = db.read(out / "manifest.json", base["manifest_sha256"])
    require(not out.is_relative_to(assets) and base["plan"] == PLAN and base["method"] == m["plan"] == db.METHOD
            and base["base"] == db.BASE and m["K"] == 128 and m["seed"] == 42, "wrong protocol")
    db.check_assets(assets, m)
    w = m["windows"][group]
    db.check_group(out, group, w)
    require(digest(out / group / "sustain.pkl") == base["predictions"][group][dm.CONTROL]
            and digest(out / group / "sustain-display.json") == base["display"][group], "changed baseline")
    return w


def _hashes(out, group, names):
    return {k: digest(f) for k, f in rc._paths(out, group, names).items()}


def freeze(*, assets, out, group, baseline_sha256, selection_sha256, workers):
    """1群の全案を保存。実績に突き合わせず、全予測の識別子を返す。"""
    path = out / group / "predictions.json"
    require(not path.exists() and workers >= 1, "already frozen or invalid worker count")
    variants = _settings(out, group, baseline_sha256, selection_sha256)
    revision = rc._git("rev-parse", "HEAD").decode().strip()
    _check_revision(revision)
    for sha, document in ((PLAN, "docs/slow-prereg.md"), (db.METHOD, "docs/slow-method-prereg.md")):
        rc._git("merge-base", "--is-ancestor", sha, revision)
        rc._git("diff", "--quiet", sha, "--", document)
    w = _inputs(assets, out, group, baseline_sha256)
    generated = db.generate(out, group, variants, workers, configure)
    hashes = _hashes(out, group, (dm.CONTROL, *variants))
    require(all(hashes[v + ".pkl"] == generated[v] for v in variants), "generated files changed")
    _check_revision(revision)
    rb.write_json(path, dict(group=group, revision=revision, baseline_sha256=baseline_sha256,
                             selection_sha256=selection_sha256, ids_sha256=w["ids_sha256"], plan=PLAN,
                             method=db.METHOD, switches=SWITCHES, prior_sha256=PRIOR, sha256=hashes))
    sha = digest(path)
    print(group, "predictions frozen", sha, flush=True)
    return sha


def _locked(out, group, locks):
    # 既知2群と別年のどれを採点する場合も、3群の全ファイルを先に確認する。
    required = ("sel",) if group == "sel" else REPORTING
    require(group in required and set(locks) == set(required), "incomplete prediction locks")
    checked = {g: db.read(out / g / "predictions.json", locks[g]) for g in required}
    lock = checked[group]
    variants = _settings(out, group, lock["baseline_sha256"], lock["selection_sha256"])
    names = (dm.CONTROL, *variants)
    for g, other in checked.items():
        require(other["group"] == g and other["ids_sha256"] == db.GROUPS[g][3]
                and other["plan"] == PLAN and other["method"] == db.METHOD and other["switches"] == SWITCHES
                and other["prior_sha256"] == PRIOR
                and other["baseline_sha256"] == lock["baseline_sha256"]
                and other["selection_sha256"] == lock["selection_sha256"]
                and other["sha256"] == _hashes(out, g, names), "inconsistent predictions")
        _check_revision(other["revision"])
    return lock, names


def _score_assets(assets, group, w):
    """別年の実績は全評価群の固定確認後に初めて開く。"""
    if group != "year":
        return assets
    actual = Path(os.environ["SL_YEAR_DIR"]) / "actual" / "outputs"
    for name in ("races.pkl", "runs.pkl"):
        require(digest(actual / "v4" / name) == w["actual_sha256"][name], f"year: {name}")
    require(digest(actual / "v4/schema.json") == digest(assets / "v4/schema.json"), "year: ruler")
    return actual


def score_frozen(*, assets, out, group, locks, work, workers):
    """新しい検査用ディレクトリで再採点。走行の追加、候補やレースの選び直しはしない。"""
    require(workers >= 1 and not work.exists(), "invalid workers or work directory")
    lock, names = _locked(out, group, locks)
    w = _inputs(assets, out, group, lock["baseline_sha256"])
    assets = _score_assets(assets, group, w)
    codes = w["codes"]
    # sanity の基準時計には 2025-06-01 より前のレースを含める。
    races = pd.read_pickle(assets / "v4/races.pkl")
    races = races[(races.date < "20250601") | races.index.isin(codes)]
    runs = pd.read_pickle(assets / "v4/runs.pkl")
    runs = runs[runs.RACE_CODE.isin(codes)]
    groups = rb.group(runs)
    require(set(groups) == set(codes) and len(runs) == w["horses"], "wrong scoring field")
    work.mkdir(parents=True, exist_ok=False)
    scores, display = {}, {}
    for v in names:
        with (out / group / (v + ".pkl")).open("rb") as fp:
            records = pickle.load(fp)
        audits = json.loads((out / group / (v + "-display.json")).read_bytes())
        require(list(records) == list(audits) == codes, f"{v}: ID order")
        for c, r in records.items():
            require(r["res"]["code"] == c and r["res"]["nums"].tolist() == w["races"][c]["nums"]
                    and r["display"] == audits[c] and sum(x["count"] for x in audits[c]) == rb.K,
                    f"{v} {c}: display or field")
        display[v] = rc.display_summary(audits)
        scores[v] = {c: dm.measure(records[c], races.loc[c], groups[c]) for c in codes}
        rc._sanity_inputs(work, v, records)
        del records
        print(group, v, "measured", flush=True)
    with patch.object(rb, "N", db.GROUPS[group][1]):
        checks = rc._sanity(work, names, races, runs, w["horses"], assets, workers)
    result = dm.aggregate(group, scores, display, None if group == "sel" else names[1])
    for v in names:
        result["variants"][v]["sanity"] = checks[v]
    result.update(plan=PLAN, method=db.METHOD, switches=SWITCHES, prior_sha256=PRIOR, ids_sha256=w["ids_sha256"],
                  baseline_sha256=lock["baseline_sha256"], selection_sha256=lock["selection_sha256"],
                  predictions_sha256=locks[group], generation_revision=lock["revision"], seed=rb.SEED, K=rb.K)
    require(result["horses"] == w["horses"] and lock["sha256"] == _hashes(out, group, names),
            "changed during scoring")
    rb.write_json(work / "scores.json", scores)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("assets", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--workers", type=int, required=True)
    p.add_argument("--baseline-sha256", required=True)
    p.add_argument("--resume-sha256", help="予測固定後に採点のみ再開する場合の sel/predictions.json の SHA-256")
    args = p.parse_args()
    assets, out = args.assets.resolve(), args.out.resolve()
    dest = out / "selection.json"
    require(not dest.exists(), "already selected")
    sha = args.resume_sha256
    if sha is None:
        sha = freeze(assets=assets, out=out, group="sel", baseline_sha256=args.baseline_sha256,
                     selection_sha256=None, workers=args.workers)
    lock = db.read(out / "sel/predictions.json", sha)
    require(lock["baseline_sha256"] == args.baseline_sha256, "wrong baseline")
    work = out / "sel" / ("sanity-" + rc._git("rev-parse", "--short=12", "HEAD").decode().strip())
    result = score_frozen(assets=assets, out=out, group="sel", locks={"sel": sha}, work=work, workers=args.workers)
    rb.write_json(dest, result)
    print("selected", result["selected"], "sha256", digest(dest), flush=True)


if __name__ == "__main__":
    main()
