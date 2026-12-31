"""選定した1案を3群で比較。予測の固定と、その検収後の採点を別に起動する。"""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import slow_fit as df


def selection_name(out, baseline, selection):
    selected = df.db.read(out / "selection.json", selection)
    df.require(selected["baseline_sha256"] == baseline == df.BASELINE, "選定時の基準が不一致")
    lock, _ = df._locked(out, "sel", {"sel": selected["predictions_sha256"]})
    df.require(lock["revision"] == selected["generation_revision"] and lock["baseline_sha256"] == baseline,
               "選定時の生成版が不一致")
    name, = df._settings(out, "year", baseline, selection)
    return name


def check_reporting(out, baseline, selection, sha):
    frozen = df.db.read(out / "reporting.json", sha)
    df.require(frozen["baseline_sha256"] == baseline and frozen["selection_sha256"] == selection
               and frozen["selected"] == selection_name(out, baseline, selection)
               and set(frozen["locks"]) == set(df.REPORTING), "3群の基準・選定版が不一致")
    df._check_revision(frozen["revision"])
    df.rc._git("diff", "--quiet", frozen["revision"], "--", "scripts/v4/slow_eval.py")
    # _locked は評価群全ての固定ファイルと選定版を照合する。
    lock, names = df._locked(out, "year", frozen["locks"])
    df.require(lock["baseline_sha256"] == baseline and lock["selection_sha256"] == selection
               and names == (df.dm.CONTROL, frozen["selected"]), "予測固定の対応不一致")
    return frozen


def freeze(assets, out, baseline, selection, workers):
    dest = out / "reporting.json"
    df.require(not dest.exists(), "3群は固定済み")
    selected = selection_name(out, baseline, selection)
    revision = df.rc._git("rev-parse", "HEAD").decode().strip()
    locks = {}
    for group in df.REPORTING:
        locks[group] = df.freeze(assets=assets, out=out, group=group, baseline_sha256=baseline,
                                 selection_sha256=selection, workers=workers)
    df._locked(out, "year", locks)
    df.rb.write_json(dest, dict(selected=selected, revision=revision, baseline_sha256=baseline,
                                selection_sha256=selection, locks=locks))
    print("reporting", df.digest(dest), flush=True)


def compare(assets, out, baseline, selection, workers, sha):
    # この処理は予測器を起動しない。固定した3群の検収後に呼ぶ。
    frozen = check_reporting(out, baseline, selection, sha)
    revision = df.rc._git("rev-parse", "HEAD").decode().strip()
    results = {}
    for group in df.REPORTING:
        work = out / group / ("sanity-" + revision[:12])
        report = df.score_frozen(assets=assets, out=out, group=group, locks=frozen["locks"], work=work, workers=workers)
        df.require(report["selected"] == frozen["selected"] and report["selection_sha256"] == selection
                   and report["predictions_sha256"] == frozen["locks"][group], "選定版または固定予測が不一致")
        results[group] = report
    check_reporting(out, baseline, selection, sha)
    dest = out / "comparison.json"
    df.rb.write_json(dest, dict(selected=frozen["selected"], baseline_sha256=baseline, reporting_sha256=sha,
                                selection_sha256=selection, revision=revision, groups=results))
    print("comparison", df.digest(dest), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("assets", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--workers", type=int, required=True)
    p.add_argument("--stage", choices=("freeze", "score"), required=True)
    p.add_argument("--baseline-sha256", required=True)
    p.add_argument("--selection-sha256", required=True)
    p.add_argument("--reporting-sha256", help="採点時だけ、検収した3群の reporting.json の SHA-256")
    args = p.parse_args()
    assets, out = args.assets.resolve(strict=True), args.out.resolve(strict=True)
    df.require(not (out / "comparison.json").exists() and args.workers > 0, "採点済み、または並列数が不正")
    df.rc._git("diff", "--quiet", "HEAD", "--", "scripts/v4/slow_eval.py")
    df.require((args.stage == "freeze") == (args.reporting_sha256 is None), "3群の固定と採点を分けてください")
    if args.stage == "freeze":
        freeze(assets, out, args.baseline_sha256, args.selection_sha256, args.workers)
    else:
        compare(assets, out, args.baseline_sha256, args.selection_sha256, args.workers, args.reporting_sha256)


if __name__ == "__main__":
    main()
