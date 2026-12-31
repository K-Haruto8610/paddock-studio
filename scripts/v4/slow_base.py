"""docs/slow-method-prereg.md の4群で sustain の入力と未採点の全試行を固定する。"""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dynamics_base as db
from dynamics_base import digest, np, pd, rb, read, require, sm

BASE = "d12c24f12965eb19fd6ecfb88e72d0fd74e500a7"
METHOD = "3871abed1f6eafb2941b07c3be7c274676d85698"
PREVIOUS = "c55ad6d6b2ed6e82ff6bcc004d096f47dbf967fcdc3ffcaf3b1953c476859aba"
SELECTION = "a84873aecf49dea2ae79eb8795e08a53105569de95f9f0398309401afad56734"
COMPARISON = "135c17582f92819b737f6b4e37bd06349c3dd66220f638f0129c54dbdb4633ad"
YEAR = "417c8c1875ce485c9ec4c68594e06d24017f2ac2d1000063debfc5012b0a1e3b"
GROUPS = {
    **db.GROUPS,
    "year": ("pub", 205, 2962, "8803ab659978bd52a3221386891fb015628fbdaac615131ee262f371fd7fa5eb"),
}
CUTOFF = {"sel": "20250601", "rep": "20250901", "pub": "20260101"}


def check_group(out, group, w):
    """時点、馬番、入力ハッシュのみを調べ、予測・採点表を読まない。"""
    with patch.object(db, "GROUPS", GROUPS):
        db.check_group(out, group, w)
    before = CUTOFF[GROUPS[group][0]]
    require(set(w["policy_through"]) == set(sm.cc.CLASSES)
            and max(w["policy_through"].values()) < before
            and all(r["policy_before"] == r["p2_before"] == before
                    and r["calibration_through"] == "20250831"
                    and len(r["previous_dates"]) == len(r["nums"]) for r in w["races"].values()),
            f"{group}: cutoff")
    if group == "year":
        require(w["model_code"] == BASE and w["window"] == "pub" and w["seed"] == rb.SEED
                and w["clock_before"] == w["B2_before"] == w["pace_expected_before"] == "20250601"
                and w["model_before"] == before and w["P2"] == "2.0" and w["days"] == 98,
                "year: model")


def check_assets(assets, m):
    db.check_assets(assets, m)
    # 年次入力作成時の既存モデルと時計尺度も照合。採点資料・外部資料を開かない。
    sources = m["windows"]["year"]["sources_sha256"]
    for name, sha in sources.items():
        if name.startswith("paddock-studio/"):
            require(digest(assets.parent / name.removeprefix("paddock-studio/")) == sha, f"changed: {name}")
    require(m["year_sha256"] == YEAR and m["previous_sha256"] == PREVIOUS
            and m["regime_sha256"] == sources["work/slow/tree/models/regime/regime-model.json"],
            "source or regime model")


def generate(out, group, variants, workers, configure):
    """全4群で同じ既存の生成器を使用。ワーカーには当該群の inputs.pkl だけを渡す。"""
    m = json.loads((out / "manifest.json").read_bytes())
    check_group(out, group, m["windows"][group])
    with patch.object(rb, "N", GROUPS[group][1]):
        return rb.generate(out, group, variants, workers, configure)


def configure_baseline(sim, variant):
    require(variant == "sustain" and not {"dynamics", "slow", "simulate", "_rc_original"} & vars(sim).keys(),
            "unexpected simulation configuration")
    sim.dynamics = variant


def _version(plan):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=HERE.parents[1]).decode().strip()

    require(len(plan) == 40 and all(c in "0123456789abcdef" for c in plan), "plan SHA")
    for rev, path in ((METHOD, "docs/slow-method-prereg.md"), (plan, "docs/slow-prereg.md")):
        git("merge-base", "--is-ancestor", rev, "HEAD")
        git("diff", "--quiet", rev, "--", path)
        require(git("ls-tree", rev, path), f"missing plan: {path}")
    git("merge-base", "--is-ancestor", BASE, "HEAD")
    git("diff", "--quiet", BASE, "--", "scripts", "models", "app/alignmentData.ts", ":(exclude)scripts/v4/slow*.py")
    git("diff", "--quiet", "HEAD", "--", "scripts/v4/slow_base.py")
    return git("rev-parse", "HEAD")


def _reuse(previous, out, m):
    """診断で再現した各群の保存生出力を、前回の選定・評価のロックと照合して複製する。"""
    sel = read(previous / "selection.json", SELECTION)
    rep = read(previous / "comparison.json", COMPARISON)
    require(rep["baseline_sha256"] == sel["baseline_sha256"] == PREVIOUS
            and rep["selection_sha256"] == SELECTION and rep["selected"] == sel["selected"] == "sustain"
            and set(rep["groups"]) == {"known", "held"}, "wrong previous selection")
    hashes = {}
    for group, report in {"sel": sel, **rep["groups"]}.items():
        w = m["windows"][group]
        src = previous / group
        lock = read(src / "predictions.json", report["predictions_sha256"])
        require(lock["group"] == group and lock["baseline_sha256"] == PREVIOUS
                and lock["ids_sha256"] == w["ids_sha256"] and lock["switches"] == sm.DYNAMICS
                and lock["selection_sha256"] == (None if group == "sel" else SELECTION), "prediction source")
        dest = out / group
        dest.mkdir()
        hashes[group] = {name: lock["sha256"][name] for name in ("sustain.pkl", "sustain-display.json")}
        for name, sha in {"inputs.pkl": w["inputs_sha256"], **hashes[group]}.items():
            shutil.copyfile(src / name, dest / name)
            require(digest(dest / name) == sha, f"{group}: {name}")
        check_group(out, group, w)
    return hashes


def baseline(assets, out, previous, year, plan, workers):
    revision = _version(plan)
    rb.set_assets(assets)
    lock = read(previous / "baseline.json", PREVIOUS)
    m = read(previous / "manifest.json", lock["manifest_sha256"])
    require(m["plan"] == lock["method"] == db.METHOD and set(m["windows"]) == set(db.GROUPS),
            "previous protocol")
    m.update(plan=METHOD, previous_sha256=PREVIOUS, year_sha256=YEAR, command=sys.argv)
    m["windows"]["year"] = read(year / "manifest.json", YEAR)
    require(len({c for w in m["windows"].values() for c in w["codes"]}) == 548, "cohort overlap")
    check_assets(assets, m)
    out.mkdir(parents=True, exist_ok=False)
    hashes = _reuse(previous, out, m)
    (out / "year").mkdir()
    shutil.copyfile(year / "inputs.pkl", out / "year/inputs.pkl")
    rb.write_json(out / "manifest.json", m)
    frozen = digest(out / "manifest.json")
    print("Fixed inputs", frozen, flush=True)
    result = generate(out, "year", ("sustain",), workers, configure_baseline)
    hashes["year"] = {"sustain.pkl": result["sustain"],
                      "sustain-display.json": digest(out / "year/sustain-display.json")}
    check_assets(assets, m)
    _version(plan)
    require(digest(out / "manifest.json") == frozen, "manifest changed")
    for group, w in m["windows"].items():
        check_group(out, group, w)
        for name, sha in hashes[group].items():
            require(digest(out / group / name) == sha, f"changed: {group}/{name}")
    rb.write_json(out / "baseline.json", dict(
        plan=plan, method=METHOD, revision=revision, base=BASE, manifest_sha256=frozen,
        predictions={g: {"sustain": d["sustain.pkl"]} for g, d in hashes.items()},
        display={g: d["sustain-display.json"] for g, d in hashes.items()}))
    print("Unscored baseline", digest(out / "baseline.json"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("assets", "out", "previous", "year"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--plan", required=True)
    parser.add_argument("--workers", required=True, type=int)
    args = parser.parse_args()
    out = args.out.resolve()
    paths = [p.resolve(strict=True) for p in (args.assets, args.previous, args.year)]
    require(args.workers > 0 and all(not out.is_relative_to(p) for p in paths), "workers or output path")
    baseline(paths[0], out, paths[1], paths[2], args.plan, args.workers)


if __name__ == "__main__":
    main()
