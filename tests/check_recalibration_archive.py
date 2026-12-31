"""隔離した提出版で再採点し、保存した全組・全指標と照合する。

RC_RUN_DIR は保存した研究用フォルダー、RC_ASSETS_DIR は学習資産の outputs。
必ず管理下の保存版を使い、3件の SHA-256 を報告に記載した値で指定する。
"""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import pickle
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]
V4 = ROOT / "scripts/v4"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def no_network(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise RuntimeError("再採点で外部通信はできません")


class NoDatabase:
    @property
    def pymysql_kwargs(self):
        raise RuntimeError("再採点で DB 接続はできません")


# sanity は別の Python で起動する。両プロセスとも実機の DB 設定を読まない。
if __name__ == "backend.config":
    sys.addaudithook(no_network)
    settings = NoDatabase()


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def checked_json(path, sha):
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == sha, f"{path.name} の SHA-256 が不一致")
    return json.loads(raw)


def checked_pickle(path, sha):
    with path.open("rb") as f:
        require(hashlib.file_digest(f, "sha256").hexdigest() == sha, f"{path.name} の SHA-256 が不一致")
        f.seek(0)
        return pickle.load(f)


def submitted_files():
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], check=True)
    raw = subprocess.check_output(["git", "ls-tree", "-rz", "--name-only", "HEAD"])
    files = set(raw.decode("utf-8").split("\0"))
    for name in ("tests/check_recalibration_archive.py", "scripts/v4/recalibration_base.py",
                 "scripts/v4/recalibration_fit.py", "scripts/v4/recalibration_metrics.py",
                 "scripts/v4/simulator.py", "scripts/v4/c_eval.py"):
        require(name in files, f"提出版に {name} がありません")
    return files


def check_modules(files, stub):
    """提出版、Python環境と、提出版から一時展開した接続拒否設定だけを使う。"""
    require(stub.read_bytes() == Path(__file__).read_bytes(), "DB 接続拒否設定が不一致")
    require((stub.parent / "__init__.py").read_bytes() == b"", "一時パッケージが不正")
    required = {"recalibration_base", "recalibration_fit", "recalibration_metrics", "simulator", "c_eval"}
    prefixes = [Path(folder).resolve() for folder in (sys.prefix, sys.base_prefix)]
    for mod in tuple(sys.modules.values()):
        name = getattr(mod, "__name__", "")
        source = getattr(mod, "__file__", None)
        if not source or source.startswith("<"):
            continue
        path = Path(source).resolve()
        if (name, source) in {("torch.ops", "_ops.py"), ("torch.classes", "_classes.py")} and not path.exists():
            continue
        if name in required:
            require(path == V4 / (name + ".py"), f"{name} の参照先が不一致")
            required.remove(name)
        if path.is_relative_to(ROOT):
            rel = path.relative_to(ROOT).as_posix()
            require(rel in files, f"未収録のモジュール {rel}")
        elif path not in (stub, stub.parent / "__init__.py"):
            require(any(path.is_relative_to(folder) for folder in prefixes), f"実行環境外のモジュール {name}")
    require(not required, f"検査中の読み込み漏れ {sorted(required)}")
    require(Path(sys.modules["backend.config"].__file__).resolve() == stub, "DB 接続拒否設定の読み込み漏れ")


def same_sample(fit, actual, saved, field):
    """個票の中身は表示せず、全試行の位置・時刻・形・表示監査を比較する。"""
    require(type(actual) is type(saved), f"{field} の型が不一致")
    if isinstance(saved, dict):
        require(actual.keys() == saved.keys(), f"{field} の項目が不一致")
        for key in saved:
            same_sample(fit, actual[key], saved[key], f"{field}.{key}")
    elif isinstance(saved, (list, tuple)):
        for a, b in zip(actual, saved, strict=True):
            same_sample(fit, a, b, field)
    elif isinstance(saved, fit.pd.Series):
        require(actual.name == saved.name and actual.equals(saved), f"{field} の条件が不一致")
    elif isinstance(saved, fit.np.ndarray):
        require(actual.dtype == saved.dtype and fit.np.array_equal(actual, saved), f"{field} の試行が不一致")
    else:
        require(actual == saved, f"{field} の値が不一致")


def replay_display(fit, record):
    """保存した試行を形別にまとめ直し、代表の番号と公開時に拒否される項目を全件照合する。"""
    res, ids, prob = record["res"], record["ids"], record["prob"]
    require(len(ids) == res["K"] == fit.rb.K, "表示監査の試行数が不一致")
    top, audit = [], []
    for rank, cell in enumerate(fit.np.argsort(-prob.ravel(), kind="stable"), 1):
        ix = fit.np.flatnonzero(ids == cell)
        if not len(ix) and rank > 3:
            continue
        leader = int(res["nums"][cell // 3])
        sample, issues = None, []
        if len(ix):
            sub = fit.rb.subset(res, ix)
            m = fit.sm.medoid(sub)
            sample = int(ix[m])
            rj = fit.sm.race_json(sub, k=m, h=record["h"], scale=record["scale"])
            require(rj["v4"]["runShown"] == m and rj["horses"][str(leader)]["positions"][0]["rank"] == 1,
                    "群内代表と表示の先頭が不一致")
            issues = fit.rb.display_issues(rj, sub, m)
        if rank <= 3:
            top.append(sample)
        audit.append(dict(rank=rank, cell=int(cell), leader=leader, sample=sample, count=len(ix),
                          probability=float(prob.flat[cell]), issues=issues))
    require(len(top) == 3 and sum(row["count"] for row in audit) == fit.rb.K, "形の本数が不一致")
    same_sample(fit, top, record["representatives"], "上位3枠")
    same_sample(fit, audit, record["display"], "全形の表示監査")
    return sum(row["count"] > 0 for row in audit)


def replay_examples(fit, out, window, manifest, lock, variants):
    """全戦の代表を検査し、抽出順の先頭・末尾の2戦は各係数で走行自体も再生成する。"""
    directory = out / window
    bundle = checked_pickle(directory / "inputs.pkl", manifest["inputs_sha256"])
    sim, codes = bundle["sim"], manifest["codes"]
    require(list(bundle["cards"]) == codes and len(codes) == fit.rb.N, "再生成の対象不一致")
    require(bundle["widths"] == fit.sm.om.widths(), "馬身換算の尺度が不一致")
    realized = 0
    for name in variants:
        if name != "base":
            fit.configure(sim, name)
        filename = name + ".pkl"
        records = checked_pickle(directory / filename, lock["sha256"][filename])
        require(list(records) == codes, "表示監査の対象不一致")
        realized += sum(replay_display(fit, records[code]) for code in codes)
        for code in (codes[0], codes[-1]):
            fresh = fit.rb.predict(sim, code, bundle["cards"][code], bundle["model"])
            same_sample(fit, fresh, records[code], f"{window}.{name}")
        del records
    print(window, "表示監査", len(codes) * len(variants), "戦分", realized, "実現形",
          3 * len(codes) * len(variants), "上位枠", flush=True)


def verify_window(fit, args, out, assets, tmp, manifest, window, report, variants):
    selection = args.selection_sha256 if window == "rep" else None
    lock = checked_json(out / window / "predictions.json", report["predictions_sha256"])
    for data in (report, lock):
        require(data["window"] == window and data["baseline_sha256"] == args.baseline_sha256
                and data["selection_sha256"] == selection, "基準版・選定版・期間の不一致")
        rev = data["revision"]
        require(re.fullmatch("[0-9a-f]{40}", rev), "使用版の記録が不正")
        subprocess.run(["git", "merge-base", "--is-ancestor", rev, "HEAD"], check=True)
    require(set(report["variants"]) == set(variants), "候補集合が不一致")
    # score_frozen が台帳・入力・学習資産・全標本・表示監査のハッシュを照合し、
    # measure / aggregate と c_eval.py sanity を各窓で再実行する。
    actual = fit.score_frozen(assets=assets, out=out, window=window, predictions_sha256=report["predictions_sha256"],
                              work=tmp / window, workers=args.workers)
    actual.update(revision=report["revision"], ids_sha256=manifest["ids_sha256"])
    require(actual == report, f"{window} の保存値と再採点結果が不一致")
    replay_examples(fit, out, window, manifest, lock, variants)
    print(window, "再採点", len(variants), "組", actual["races"], "戦", actual["horses"], "頭",
          "再生成", 2 * len(variants) * fit.rb.K, "試行", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("baseline", "selection", "comparison"):
        parser.add_argument("--" + key + "-sha256", required=True)
    parser.add_argument("--workers", required=True, type=int)
    args = parser.parse_args()
    require(Path.cwd().resolve() == ROOT and sys.flags.isolated and sys.dont_write_bytecode and __debug__,
            "提出版のルートで python -I -B tests/check_recalibration_archive.py を実行してください")
    require(args.workers > 0, "並列数が不正")
    out, assets = (Path(os.environ[k]).resolve(strict=True) for k in ("RC_RUN_DIR", "RC_ASSETS_DIR"))
    files = submitted_files()
    baseline = checked_json(out / "baseline.json", args.baseline_sha256)
    sel = checked_json(out / "selection.json", args.selection_sha256)
    rep = checked_json(out / "comparison.json", args.comparison_sha256)
    manifest = checked_json(out / "manifest.json", baseline["manifest_sha256"])
    require(sel["selected"] == rep["selected"], "選定候補と比較候補が不一致")
    with TemporaryDirectory(prefix="rc-replay-") as folder:
        tmp = Path(folder)
        stub = tmp / "backend/config.py"
        stub.parent.mkdir()
        (stub.parent / "__init__.py").touch()
        shutil.copyfile(__file__, stub)
        os.environ["KEIBA_SOURCE"] = str(tmp)
        sys.addaudithook(no_network)
        sys.path.insert(0, str(V4))
        fit = importlib.import_module("recalibration_fit")
        check_modules(files, stub)
        verify_window(fit, args, out, assets, tmp, manifest["windows"]["sel"],
                      "sel", sel, ("base", *fit.rm.CANDIDATES))
        verify_window(fit, args, out, assets, tmp, manifest["windows"]["rep"],
                      "rep", rep, ("base", sel["selected"]))
        check_modules(files, stub)
        require(fit.rb.assets_hashes(assets) == manifest["assets"], "実行中に入力資産が変化")
    print("PASS: 選定・報告両窓の全指標、表示監査と再生成が一致")


if __name__ == "__main__":
    main()
