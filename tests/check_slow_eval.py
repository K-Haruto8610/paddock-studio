"""提出版から選定・既知2群・別年の予測と全指標を再照合。入力は SL_RUN_DIR、RC_ASSETS_DIR、SL_YEAR_DIR、SL_PRIOR_DIR。"""
import argparse
import importlib
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
import check_recalibration_archive as archive
from check_recalibration_archive import require


def replay(df, out, group, row, report):
    """全形の表示を確認し、各案で抽出順の両端のレースを再生成する。"""
    directory = out / group
    bundle = archive.checked_pickle(directory / "inputs.pkl", row["inputs_sha256"])
    lock = archive.checked_json(directory / "predictions.json", report["predictions_sha256"])
    sim, codes = bundle["sim"], row["codes"]
    require(bundle["widths"] == df.sm.om.widths(), "馬身換算の尺度が不一致")
    realized = 0
    for name in report["variants"]:
        file = name + ".pkl"
        records = archive.checked_pickle(directory / file, lock["sha256"][file])
        for record in records.values():
            realized += archive.replay_display(df.rc, record)
        for code in (codes[0], codes[-1]):
            df.configure(sim, name)
            fresh = df.rb.predict(sim, code, bundle["cards"][code], bundle["model"])
            archive.same_sample(df.rc, fresh, records[code], f"{group}.{name}")
        del records
    print(group, "照合した実現形", realized, "再生成した試行", len(report["variants"]) * 2 * df.rb.K, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("baseline", "selection", "comparison"):
        parser.add_argument("--" + key + "-sha256", required=True)
    parser.add_argument("--workers", type=int, required=True)
    args = parser.parse_args()
    require(Path.cwd().resolve() == ROOT and sys.flags.isolated and sys.dont_write_bytecode
            and __debug__ and args.workers > 0, "提出ルートで -I -B、並列数は正")
    files = archive.submitted_files()
    out, assets = (Path(os.environ[k]).resolve(strict=True) for k in ("SL_RUN_DIR", "RC_ASSETS_DIR"))
    base = archive.checked_json(out / "baseline.json", args.baseline_sha256)
    manifest = archive.checked_json(out / "manifest.json", base["manifest_sha256"])
    sel = archive.checked_json(out / "selection.json", args.selection_sha256)
    rep = archive.checked_json(out / "comparison.json", args.comparison_sha256)
    require(rep["baseline_sha256"] == sel["baseline_sha256"] == args.baseline_sha256
            and rep["selection_sha256"] == args.selection_sha256 and rep["selected"] == sel["selected"]
            and set(rep["groups"]) == {"known", "held", "year"}, "選定・比較対象が不一致")
    locks = {g: r["predictions_sha256"] for g, r in rep["groups"].items()}
    with TemporaryDirectory(prefix="sl-replay-") as folder:
        tmp = Path(folder).resolve()
        stub = tmp / "backend/config.py"
        stub.parent.mkdir()
        (stub.parent / "__init__.py").touch()
        shutil.copyfile(archive.__file__, stub)
        os.environ["KEIBA_SOURCE"] = str(tmp)
        sys.addaudithook(archive.no_network)
        sys.path.insert(0, str(ROOT / "scripts/v4"))
        df = importlib.import_module("slow_fit")
        archive.check_modules(files, stub)
        ev = importlib.import_module("slow_eval")
        frozen = ev.check_reporting(out, args.baseline_sha256, args.selection_sha256, rep["reporting_sha256"])
        require(locks == frozen["locks"], "3群の固定版と結果が不一致")
        df._check_revision(rep["revision"])
        df.rc._git("diff", "--quiet", rep["revision"], "--", "scripts/v4/slow_eval.py")
        for group, report in {"sel": sel, **rep["groups"]}.items():
            require(report["baseline_sha256"] == args.baseline_sha256 and report["selected"] == sel["selected"]
                    and report["selection_sha256"] == (None if group == "sel" else args.selection_sha256),
                    "群別の基準・選定版が不一致")
            actual = df.score_frozen(assets=assets, out=out, group=group, workers=args.workers,
                                     locks=locks if group != "sel" else {"sel": sel["predictions_sha256"]},
                                     work=tmp / group)
            require(json.loads(json.dumps(actual, allow_nan=False)) == report, f"{group} 再採点が不一致")
            replay(df, out, group, manifest["windows"][group], report)
        df.db.check_assets(assets, manifest)
        archive.check_modules(files, stub)
    print("4群の入力・保存予測・再採点・表示監査と各案の両端の再生成が一致")


if __name__ == "__main__":
    main()
