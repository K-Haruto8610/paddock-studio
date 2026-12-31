"""選定済みの1候補だけを報告期間で比較。全予測を固定してから採点する。"""
import argparse
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import recalibration_fit as fit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, required=True)
    parser.add_argument("--baseline-sha256", required=True)
    parser.add_argument("--selection-sha256", required=True)
    parser.add_argument("--resume-sha256", help="採点のみ再開する場合の rep/predictions.json の SHA-256")
    args = parser.parse_args()

    out = args.out.resolve()
    path = out / "selection.json"
    fit.require(fit.digest(path) == args.selection_sha256, "selection changed")
    selection = json.loads(path.read_bytes())
    # 選定に使った測定式・候補の切替と同じ実装を使い、比較時には候補を選び直さない。
    revision = selection["revision"]
    subprocess.run(["git", "merge-base", "--is-ancestor", revision, "HEAD"], cwd=fit.ROOT, check=True)
    subprocess.run(["git", "diff", "--quiet", revision, "HEAD", "--", "scripts/v4/recalibration_fit.py"],
                   cwd=fit.ROOT, check=True)
    fit.run_window(assets=args.assets.resolve(), out=out, workers=args.workers, window="rep",
                   baseline_sha256=args.baseline_sha256, selection_sha256=args.selection_sha256,
                   resume_sha256=args.resume_sha256)


if __name__ == "__main__":
    main()
