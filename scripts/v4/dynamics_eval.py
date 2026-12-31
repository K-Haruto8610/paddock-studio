"""選定済み1案の比較。既知・未抽出の全予測が揃った後にだけ採点する。"""
import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import dynamics_fit as df

REPORTING = ("known", "held")


def compare(assets, out, baseline, selection, workers, resume):
    dest = out / "comparison.json"
    df.require(not dest.exists() and workers > 0, "結果が既に存在するか並列数が不正")
    selected = df.db.read(out / "selection.json", selection)
    df.require(selected["baseline_sha256"] == baseline, "選定時の基準が不一致")
    # 選定時の全ファイルと生成版を再照合してから先へ進む。
    df._locked(out, "sel", {"sel": selected["predictions_sha256"]})
    df.rc._git("diff", "--quiet", "HEAD", "--", "scripts/v4/dynamics_eval.py")
    locks = {}
    for group in REPORTING:
        if group in resume:
            lock = df.db.read(out / group / "predictions.json", resume[group])
            df.require(lock["selection_sha256"] == selection and lock["baseline_sha256"] == baseline,
                       "再開時の固定版が不一致")
            locks[group] = resume[group]
        else:
            locks[group] = df.freeze(assets=assets, out=out, group=group, baseline_sha256=baseline,
                                     selection_sha256=selection, workers=workers)

    # score_frozen も毎回、両群の全ファイルのハッシュを検査する。
    results = {}
    revision = df.rc._git("rev-parse", "HEAD").decode().strip()
    for group in REPORTING:
        work = out / group / ("sanity-" + revision[:12])
        results[group] = df.score_frozen(assets=assets, out=out, group=group,
                                         locks=locks, work=work, workers=workers)
        df.require(results[group]["selected"] == selected["selected"]
                   and results[group]["selection_sha256"] == selection, "選定版が不一致")
    df.db.read(out / "selection.json", selection)
    df.rb.write_json(dest, dict(selected=selected["selected"], baseline_sha256=baseline,
                                selection_sha256=selection, revision=revision, groups=results))
    print("comparison", df.digest(dest), flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("assets", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    p.add_argument("--workers", type=int, required=True)
    p.add_argument("--baseline-sha256", required=True)
    p.add_argument("--selection-sha256", required=True)
    p.add_argument("--resume-known", help="固定できた既知群の predictions.json の SHA-256")
    p.add_argument("--resume-held", help="両群固定後の採点のみ再開時の未抽出群の SHA-256")
    args = p.parse_args()
    df.require(not args.resume_held or args.resume_known, "未抽出群だけの再開は不可")
    resume = {g: getattr(args, "resume_" + g) for g in REPORTING if getattr(args, "resume_" + g)}
    compare(args.assets.resolve(strict=True), args.out.resolve(strict=True),
            args.baseline_sha256, args.selection_sha256, args.workers, resume)


if __name__ == "__main__":
    main()
