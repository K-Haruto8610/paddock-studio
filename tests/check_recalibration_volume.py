"""基準の128本で上位3枠に表示障害があった部分集合だけを1,000本で再検査する。

RC_RUN_DIR の未採点基準を使用。実績の採点や係数の選定には使わない。
"""
import argparse
import importlib
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_recalibration_archive as archive
from check_recalibration_archive import require


def check_window(fit, out, w, manifest, baseline):
    rb = fit.rb
    root = out / w
    window = manifest["windows"][w]
    bundle = archive.checked_pickle(root / "inputs.pkl", window["inputs_sha256"])
    saved = archive.checked_pickle(root / "base.pkl", baseline["predictions"][w]["base"])
    codes = window["codes"]
    require(len(codes) == len(set(codes)) == rb.N and rb.ids_hash(codes) == window["ids_sha256"]
            and codes == sorted(codes, key=lambda c: (rb.ids_hash([c]), c))
            and list(saved) == list(bundle["cards"]) == codes, "基準の対象または順序が不一致")
    sim = bundle["sim"]
    require(sim.window == w and sim.seed == rb.SEED and "simulate" not in vars(sim)
            and bundle["widths"] == rb.sm.om.widths(), "基準の方策または馬身尺度が不一致")

    targets = []
    for code, record in saved.items():
        r, shapes = record["res"], record["display"]
        require(r["code"] == code and r["K"] == 128 and r["nums"].tolist() == window["races"][code]["nums"]
                and [a["rank"] for a in shapes[:3]] == [1, 2, 3]
                and sum(a["count"] for a in shapes) == 128, "基準のレース、出走馬または本数が不一致")
        if any(a["count"] == 0 or a["issues"] for a in shapes[:3]):
            targets.append(code)

    targets = targets[:8]
    audits = {"128": {c: saved[c]["display"] for c in targets}, "1000": {}}
    result = {}
    # 別プロセスで本数だけを切り替え、同じ予測関数内で毎回 [42, int(code)] から開始。
    try:
        rb.K = 1000
        for code in targets:
            record = rb.predict(sim, code, bundle["cards"][code], bundle["model"])
            r = record["res"]
            require(r["K"] == rb.K and r["nums"].tolist() == window["races"][code]["nums"],
                    "1,000本で出走馬か本数が不一致")
            audits["1000"][code] = record["display"]
    finally:
        rb.K = 128

    for key, data in audits.items():
        top = fit.display_summary(data)["top3"]
        require(top["races"] == len(targets) and top["shapes"] == 3 * len(targets), "分母が不一致")
        result[key] = top
        print(w, key, "戦数", top["races"], "表示枠数", top["shapes"],
              "未成立", top["empty_races"], top["empty_shapes"],
              "範囲外", top["range_races"], top["range_shapes"],
              "和集合", top["failed_races"], top["failed_shapes"], flush=True)
    return result, {k: {c: rows[:3] for c, rows in items.items()} for k, items in audits.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-sha256", required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", action="store_true", help="未作成のときだけ診断を保存")
    mode.add_argument("--volume-sha256", help="保存済みの診断と照合")
    args = parser.parse_args()
    require(Path.cwd().resolve() == archive.ROOT and sys.flags.isolated and sys.dont_write_bytecode and __debug__,
            "提出版のルートで python -I -B tests/check_recalibration_volume.py を実行してください")
    out, assets = (Path(os.environ[k]).resolve(strict=True) for k in ("RC_RUN_DIR", "RC_ASSETS_DIR"))
    files = archive.submitted_files()
    baseline = archive.checked_json(out / "baseline.json", args.baseline_sha256)
    manifest = archive.checked_json(out / "manifest.json", baseline["manifest_sha256"])
    summary, detail = out / "volume.json", out / "volume-details.json"
    if args.record:
        require(not (summary.exists() or detail.exists() or out.is_relative_to(assets)), "保存先が不正")
    else:
        expected = archive.checked_json(summary, args.volume_sha256)
        expected_details = archive.checked_json(detail, expected["details_sha256"])

    with TemporaryDirectory(prefix="rc-volume-") as folder:
        stub = Path(folder) / "backend/config.py"
        stub.parent.mkdir()
        (stub.parent / "__init__.py").touch()
        shutil.copyfile(archive.__file__, stub)
        os.environ["KEIBA_SOURCE"] = folder
        sys.addaudithook(archive.no_network)
        sys.path.insert(0, str(archive.V4))
        fit = importlib.import_module("recalibration_fit")
        rb = fit.rb
        archive.check_modules(files, stub)
        rb.set_assets(assets)
        require(baseline["plan"] == manifest["plan"] == rb.PLAN
                and baseline["diagnostic_plan"] == rb.DIAGNOSTIC_PLAN
                and manifest["K"] == rb.K == 128 and manifest["seed"] == rb.SEED == 42
                and manifest["cpu"] and rb.assets_hashes(assets) == manifest["assets"]
                and rb.digest(rb.MODEL) == manifest["regime_sha256"], "登録と基準の照合に失敗")
        windows, details = {}, {}
        for w in ("sel", "rep"):
            windows[w], details[w] = check_window(fit, out, w, manifest, baseline)
        archive.check_modules(files, stub)
        result = dict(baseline_sha256=args.baseline_sha256, diagnostic_plan=rb.DIAGNOSTIC_PLAN, windows=windows)
        if args.record:
            rb.write_json(detail, details)
            result["details_sha256"] = rb.digest(detail)
            rb.write_json(summary, result)
            print("volume.json", rb.digest(summary))
        else:
            result["details_sha256"] = rb.digest(detail)
            require(expected == result and expected_details == details, "保存版と再実行結果が不一致")
            print("PASS: 保存した全対象・全表示枠と再検査結果が一致")


if __name__ == "__main__":
    main()
