"""通常の1,000本で代表走を点検する。成績表は読み込まない。"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import importlib
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "scripts/v4")]
import check_recalibration_archive as archive
from check_recalibration_archive import require

K = 1000


def start_worker(out, hashes):
    global df, sources, bundles
    sys.addaudithook(archive.no_network)
    df = importlib.import_module("dynamics_fit")
    sources = {g: (out / g / "inputs.pkl", sha) for g, sha in hashes.items()}
    bundles = {}
    # 子プロセス内だけ本数を変更。predict と check_prediction の双方で使う。
    df.rb.K = K


def regenerate(task):
    group, code, name = task
    if group not in bundles:
        bundles[group] = archive.checked_pickle(*sources[group])
    bundle = bundles[group]
    sim, card = bundle["sim"], bundle["cards"][code]
    df.sm.om._W = bundle["widths"]
    require("dynamics" not in vars(sim) and "simulate" not in vars(sim), "前走の設定が残っている")
    if name != "base":
        df.configure(sim, name)
    rec = df.rb.predict(sim, code, card, bundle["model"])
    res = rec["res"]
    require(res["K"] == K and res["nums"].tolist() == card["field"].UMABAN.tolist()
            and "dynamics" not in vars(sim), "出走馬、本数または候補の不一致")
    return rec["display"]


def failed(rows):
    return any(not r["count"] or r["issues"] for r in rows[:3])


def check(df, out, args):
    base = archive.checked_json(out / "baseline.json", args.baseline_sha256)
    sel = archive.checked_json(out / "selection.json", args.selection_sha256)
    rep = archive.checked_json(out / "comparison.json", args.comparison_sha256)
    require(rep["baseline_sha256"] == sel["baseline_sha256"] == args.baseline_sha256
            and rep["selection_sha256"] == args.selection_sha256
            and sel["selected"] == rep["selected"] == sel["ranking"][0] in df.dm.SELECTABLE
            and set(rep["groups"]) == {"known", "held"}, "基準・選定と比較の不一致")
    df._check_revision(rep["revision"])
    manifest = archive.checked_json(out / "manifest.json", base["manifest_sha256"])
    require(df.rb.K == manifest["K"] == 128 and df.rb.SEED == manifest["seed"] == 42, "抽選設定")
    hashes, targets, all_rows, tasks = {}, {}, {}, []
    locks = {g: v["predictions_sha256"] for g, v in rep["groups"].items()}
    names = ("base", sel["selected"])
    for group, report in {"sel": sel, **rep["groups"]}.items():
        lock, _ = df._locked(out, group, locks if group != "sel" else {"sel": sel["predictions_sha256"]})
        require(lock["baseline_sha256"] == args.baseline_sha256 and report["selected"] == names[1]
                and lock["selection_sha256"] == (None if group == "sel" else args.selection_sha256),
                "測定群の版が不一致")
        row = manifest["windows"][group]
        df.db.check_group(out, group, row)
        hashes[group] = row["inputs_sha256"]
        audits = {}
        for name in names:
            filename = name + "-display.json"
            audit = archive.checked_json(out / group / filename, lock["sha256"][filename])
            require(list(audit) == row["codes"] and all(sum(x["count"] for x in a) == 128 for a in audit.values())
                    and df.rc.display_summary(audit) == report["variants"][name]["display"], "128本の記録が不一致")
            audits[name] = audit
        targets[group] = [c for c in row["codes"] if group == "held" or any(failed(a[c]) for a in audits.values())]
        all_rows[group] = {"128": {n: {c: audits[n][c] for c in targets[group]} for n in names},
                           "1000": {n: {} for n in names}}
        tasks.extend((group, c, n) for c in targets[group] for n in names)

    require(len(targets["held"]) == 87, "未抽出の対象数が不正")
    print("対象戦数", {g: len(v) for g, v in targets.items()}, flush=True)
    with ProcessPoolExecutor(max_workers=args.workers, initializer=start_worker, initargs=(out, hashes)) as pool:
        for i, ((group, code, name), rows) in enumerate(zip(tasks, pool.map(regenerate, tasks), strict=True), 1):
            all_rows[group]["1000"][name][code] = rows
            if i % 20 == 0 or i == len(tasks):
                print(i, "/", len(tasks), flush=True)

    result = dict(baseline_sha256=args.baseline_sha256, selection_sha256=args.selection_sha256,
                  comparison_sha256=args.comparison_sha256, selected=names[1], groups={})
    for g, samples in all_rows.items():
        summary = result["groups"][g] = {}
        for k, variants in samples.items():
            summary[k] = {}
            for n, audit in variants.items():
                require(list(audit) == targets[g] and all(sum(x["count"] for x in a) == int(k)
                        for a in audit.values()), "対象または本数の不一致")
                item = summary[k][n] = df.rc.display_summary(audit)
                top = item["top3"]
                require(top["races"] == item["all"]["races"] == len(targets[g])
                        and top["shapes"] == 3 * len(targets[g]), "分母の不一致")
                print(g, k, n, "上位の未成立・範囲外・合計の戦数",
                      top["empty_races"], top["range_races"], top["failed_races"], flush=True)
    return result, all_rows


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("baseline", "selection", "comparison"):
        p.add_argument("--" + key + "-sha256", required=True)
    p.add_argument("--workers", type=int, required=True)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--volume-sha256")
    args = p.parse_args()
    require(Path.cwd().resolve() == ROOT and sys.flags.isolated and sys.dont_write_bytecode
            and __debug__ and args.workers > 0, "提出ルートで -I -B、並列数は正")
    files = archive.submitted_files()
    out = Path(os.environ["DY_RUN_DIR"]).resolve(strict=True)
    dest, details = out / "volume.json", out / "volume-details.json"
    if args.record:
        require(not dest.exists() and not details.exists(), "保存済み")
    else:
        saved = archive.checked_json(dest, args.volume_sha256)
        original = archive.checked_json(details, saved["details_sha256"])
    with TemporaryDirectory(prefix="dy-volume-") as folder:
        stub = Path(folder).resolve() / "backend/config.py"
        stub.parent.mkdir()
        (stub.parent / "__init__.py").touch()
        shutil.copyfile(archive.__file__, stub)
        os.environ["KEIBA_SOURCE"] = str(stub.parents[1])
        sys.addaudithook(archive.no_network)
        df = importlib.import_module("dynamics_fit")
        archive.check_modules(files, stub)
        result, rows = check(df, out, args)
        archive.check_modules(files, stub)
        if args.record:
            df.rb.write_json(details, rows)
        result["details_sha256"] = archive.digest(details)
        if args.record:
            df.rb.write_json(dest, result)
        else:
            require(saved == result and original == json.loads(json.dumps(rows, allow_nan=False)), "再生成が不一致")
        print("volume", archive.digest(dest))


if __name__ == "__main__":
    main()
