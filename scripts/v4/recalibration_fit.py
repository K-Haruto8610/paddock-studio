"""選定窓の係数を予測・固定してから採点する研究用コマンド。

recalibration-prereg.md と recalibration-diagnostic-prereg.md を参照。
報告窓は選定結果の検収後に別担当が run_window を呼ぶ。
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from functools import cache
import inspect
import io
import json
import os
from pathlib import Path
import pickle
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import textwrap
from types import MethodType
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import recalibration_base as rb
from recalibration_base import digest, require, sm
import recalibration_metrics as rm
import numpy as np
import pandas as pd

KEYS = ("urge", "reserve", "m2_k", "d2")
BASE_SHA = "514dee2cd1c3b4382cf561a277c33d236263da44"


def coefficients(sim, variant):
    """各候補を同じ初期値から作る。前の候補の値を掛け直さない。"""
    if not hasattr(sim, "_rc_original"):
        sim._rc_original = (1.8, 1.4, float(sim.m2_k), float(sim.pace.late["d2"]))
    original = sim._rc_original
    require(np.isfinite(original).all(), "nonfinite coefficients")
    values = dict(zip(KEYS, original, strict=True))
    if variant != "base":
        i = rm.CANDIDATES.index(variant)
        key = KEYS[i // 2]
        # 登録した速度の係数は表の表記どおりの浮動小数点値を使う。
        values[key] = (.9, 2.7, .7, 2.1)[i] if i < 4 else values[key] * (.5, 1.5)[i % 2]
        require(values[key] != original[i // 2], f"{key}: no change")
    return values


def _method(fn, line, replacement, **bindings):
    """リポジトリのメソッド中の該当式1か所だけを別の名前空間で差し替える。"""
    source = textwrap.dedent(inspect.getsource(fn))
    require(sum(s.strip() == line for s in source.splitlines()) == source.count(line) == 1, line)
    scope = dict(vars(sm), **bindings)
    exec(compile(source.replace(line, replacement), sm.__file__, "exec"), scope)
    return scope[fn.__name__]


@cache
def _simulate(urge, reserve):
    step = _method(sm.Motion.step, "aim = aim - 1.4 * (1 - energy) ** 2",
                   "aim = aim - RC_RESERVE * (1 - energy) ** 2", RC_RESERVE=reserve)
    motion = type("ResearchMotion", (sm.Motion,), dict(step=step))
    return _method(sm.Sim.simulate, "target += (seg == 0) * (urge - .5) * 1.8",
                   "target += (seg == 0) * (urge - .5) * RC_URGE", Motion=motion, RC_URGE=urge)


def configure(sim, variant):
    """ワーカー内の対象インスタンスだけに適用。sm.Sim と sm.Motion は変更しない。"""
    c = coefficients(sim, variant)
    sim.m2_k = c["m2_k"]
    sim.pace.late["d2"] = c["d2"]
    sim.simulate = MethodType(_simulate(c["urge"], c["reserve"]), sim)


def _display(rows):
    """rows は (開催ID, 形) の列。値の数・形数・重複しない競走数を区別する。"""
    empty = [(code, r) for code, r in rows if r["count"] == 0]
    outside = [(code, r) for code, r in rows if r["issues"]]
    require(all(r["sample"] is None and not r["issues"] for _, r in empty), "empty shape has values")
    result = dict(shapes=len(rows), races=len({code for code, _ in rows}))
    for label, affected in (("empty", empty), ("range", outside), ("failed", empty + outside)):
        result[label + "_shapes"] = len(affected)
        result[label + "_races"] = len({code for code, _ in affected})
    raw = {k: [] for k in ("corner_gap", "finish_gap", "last3", "pace")}
    for _, r in outside:
        for issue in r["issues"]:
            raw[issue["key"]].append(issue["raw"])
    result["reasons"] = {k: dict(count=len(v), min=min(v, default=None), max=max(v, default=None))
                         for k, v in raw.items()}
    return result


def display_summary(audits):
    rows = [(code, r) for code, race in audits.items() for r in race]
    for race in audits.values():
        require([r["rank"] for r in race if r["rank"] <= 3] == [1, 2, 3], "top-three slots")
    return dict(all=_display([(code, r) for code, r in rows if r["count"] > 0]),
                top3=_display([(code, r) for code, r in rows if r["rank"] <= 3]))


def _git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def _read(path, expected):
    require(digest(path) == expected, f"hash mismatch: {path.name}")
    return json.loads(path.read_bytes())


def _validate(out, assets, window, baseline_sha256, selection_sha256):
    """指定した窓の基準だけを検証。実績から指標を計算するのは予測固定後。"""
    require(window in rb.WINDOWS and not out.is_relative_to(assets), "invalid window or output")
    rb.set_assets(assets)
    baseline = _read(out / "baseline.json", baseline_sha256)
    m = _read(out / "manifest.json", baseline["manifest_sha256"])
    require(baseline["plan"] == m["plan"] == rb.PLAN and baseline["diagnostic_plan"] == rb.DIAGNOSTIC_PLAN
            and m["K"] == rb.K == rm.K and m["seed"] == rb.SEED and m["cpu"], "wrong protocol")
    require(m["assets"] == rb.assets_hashes(assets) and m["regime_sha256"] == digest(rb.MODEL), "changed assets")
    w = m["windows"][window]
    codes = w["codes"]
    require(len(codes) == len(set(codes)) == rb.N == rm.RACES and rb.ids_hash(codes) == w["ids_sha256"]
            and set(codes) == set(w["races"]) and all(w["races"][c]["before"] == c[:8] for c in codes),
            "wrong race set")
    path = out / window
    require(digest(path / "base.pkl") == baseline["predictions"][window]["base"] and
            digest(path / "inputs.pkl") == w["inputs_sha256"], "changed baseline or inputs")
    with (path / "inputs.pkl").open("rb") as fp:
        sim = pickle.load(fp)["sim"]
    require(sim.window == window and sim.seed == rb.SEED, "wrong model")
    if window == "sel":
        require(selection_sha256 is None, "no selection expected")
        variants = rm.CANDIDATES
    else:
        selected = _read(out / "selection.json", selection_sha256)
        require(selected["window"] == "sel" and selected["baseline_sha256"] == baseline_sha256
                and selected["selected"] in rm.CANDIDATES, "selection not fixed")
        variants = (selected["selected"],)
    values = {name: coefficients(sim, name) for name in ("base", *variants)}
    if window == "rep":
        require(all(values[v] == selected["coefficients"][v] for v in values), "coefficients differ")
    return w, values


def _sanity_inputs(directory, name, records):
    """既存の sanity コマンドに渡す表。gl80 は間引かず全標本から求める。"""
    frames, dist = [], {}
    for code, record in records.items():
        r = record["res"]
        frames.append(sm.per_horse(r))
        k80 = int(np.ceil(.8 * len(r["nums"]))) - 1
        gl80 = {c: float(np.median(rm.c_eval.l80_lengths(r["gap"][key], c, k80)))
                for c, key in sm.corner_of(r).items()}
        dist[code] = dict(nums=r["nums"], summary=sm.dist_summary(r, record["h"]), P=r["P"], gl80=gl80)
    rb.save(directory / f"{name}.pkl", pd.concat(frames, ignore_index=True))
    rb.save(directory / f"{name}_dist.pkl", dist)


def _sanity(directory, names, races, runs, horses, assets, workers):
    """一時展開のため既存の outputs や正規の c_eval に変更を加えない。"""
    with TemporaryDirectory(prefix="rc-sanity-") as folder:
        source = Path(folder)
        archive = _git("archive", "--format=zip", "HEAD", "scripts", "models/pace/report.json")
        with ZipFile(io.BytesIO(archive)) as z:
            z.extractall(source)
        target = source / "outputs/v4"
        target.mkdir(parents=True)
        races.to_pickle(target / "races.pkl")
        runs.to_pickle(target / "runs.pkl")
        shutil.copyfile(assets / "v4/schema.json", target / "schema.json")

        def check(name):
            cmd = [sys.executable, "-I", "-B", "-X", "utf8", "scripts/v4/c_eval.py", "sanity", "--name", name]
            with (directory / (name + ".log")).open("xb") as log:
                subprocess.run(cmd, cwd=source, env=dict(os.environ, V4_C_OUT=str(directory.resolve())),
                               stdout=log, stderr=subprocess.STDOUT, check=True)
            result = json.loads((directory / f"sanity_{name}.json").read_bytes())
            require(result["name"] == name and result["races"] == rb.N and result["horses"] == horses
                    and result["nan_rows"] == result["negative_gap"] == 0, f"{name}: sanity")
            return {k: result[k] for k in ("races", "horses", "nan_rows", "negative_gap")}

        with ThreadPoolExecutor(max_workers=min(4, workers)) as pool:
            return dict(zip(names, pool.map(check, names), strict=True))


def _paths(out, window, values):
    return {name: out / window / name for v in values for name in (v + ".pkl", v + "-display.json")}


def score_frozen(*, assets, out, window, predictions_sha256, work, workers):
    """凍結記録と全標本を再照合し、別の空き場所 work へ検査結果を新規保存する。"""
    path = out / window / "predictions.json"
    lock = _read(path, predictions_sha256)
    baseline = lock["baseline_sha256"]
    selection = lock["selection_sha256"]
    w, values = _validate(out, assets, window, baseline, selection)
    require(lock["window"] == window and lock["coefficients"] == values and workers >= 1, "incorrect lock")
    files = _paths(out, window, values)
    require(lock["sha256"] == {k: digest(f) for k, f in files.items()}, "predictions changed")
    codes = w["codes"]
    # sanity 側の基準時計には 2025-06-01 より前のレースも必要。
    races = pd.read_pickle(assets / "v4/races.pkl")
    races = races[(races.date < "20250601") | races.index.isin(codes)]
    runs = pd.read_pickle(assets / "v4/runs.pkl")
    runs = runs[runs.RACE_CODE.isin(codes)]
    groups = rb.group(runs)
    require(set(groups) == set(codes) and len(runs) == w["horses"], "wrong scoring field")
    work.mkdir(parents=True, exist_ok=False)
    scores, display = {}, {}
    for v in values:
        with files[v + ".pkl"].open("rb") as fp:
            records = pickle.load(fp)
        audits = json.loads(files[v + "-display.json"].read_bytes())
        require(list(records) == list(audits) == codes, f"{v}: ID order")
        for c, r in records.items():
            require(r["res"]["code"] == c and r["res"]["nums"].tolist() == w["races"][c]["nums"]
                    and r["display"] == audits[c] and sum(x["count"] for x in audits[c]) == rb.K,
                    f"{v} {c}: display or field")
        display[v] = display_summary(audits)
        scores[v] = {c: rm.measure(records[c], races.loc[c], groups[c]) for c in codes}
        _sanity_inputs(work, v, records)
        del records
        print(window, v, "measured", flush=True)
    checks = _sanity(work, list(values), races, runs, w["horses"], assets, workers)
    result = rm.aggregate(scores)
    for v in values:
        result["variants"][v].update(display=display[v], sanity=checks[v])
    result.update(coefficients=values, baseline_sha256=baseline, selection_sha256=selection,
                  predictions_sha256=predictions_sha256, generation_revision=lock["revision"],
                  plan=rb.PLAN, diagnostic_plan=rb.DIAGNOSTIC_PLAN, seed=rb.SEED, K=rb.K)
    require(result["window"] == window and result["horses"] == w["horses"], "scoring summary")
    require(lock["sha256"] == {k: digest(f) for k, f in files.items()}, "changed while scoring")
    rb.write_json(work / "scores.json", scores)
    return result


def run_window(*, assets, out, workers, window, baseline_sha256, selection_sha256, resume_sha256):
    """選定8候補または凍結した1候補を実行。採点再開時は予測の再抽選禁止。"""
    filename = out / {"sel": "selection.json", "rep": "comparison.json"}[window]
    require(not filename.exists() and workers >= 1, "existing scores or invalid worker count")
    revision = _git("rev-parse", "HEAD").decode().strip()
    _git("diff", "--quiet", "HEAD", "--", "scripts")
    _git("diff", "--quiet", BASE_SHA, "HEAD", "--", "scripts/v4/simulator.py",
         "scripts/v4/recalibration_base.py", "scripts/v4/recalibration_metrics.py")
    w, values = _validate(out, assets, window, baseline_sha256, selection_sha256)
    lockfile = out / window / "predictions.json"
    if resume_sha256 is None:
        require(not lockfile.exists(), "already generated")
        variants = tuple(v for v in values if v != "base")
        generated = rb.generate(out, window, variants, workers, configure)
        hashes = {k: digest(f) for k, f in _paths(out, window, values).items()}
        require(all(hashes[v + ".pkl"] == generated[v] for v in variants), "generated files changed")
        rb.write_json(lockfile, dict(window=window, revision=revision, baseline_sha256=baseline_sha256,
                                    selection_sha256=selection_sha256, coefficients=values, sha256=hashes))
        resume_sha256 = digest(lockfile)
    lock = _read(lockfile, resume_sha256)
    require(lock["baseline_sha256"] == baseline_sha256 and lock["selection_sha256"] == selection_sha256,
            "incorrect frozen inputs")
    print(window, "all predictions frozen", resume_sha256, flush=True)
    work = out / window / ("sanity-" + revision[:12])
    result = score_frozen(assets=assets, out=out, window=window, predictions_sha256=resume_sha256,
                          work=work, workers=workers)
    result.update(revision=revision, ids_sha256=w["ids_sha256"])
    _validate(out, assets, window, baseline_sha256, selection_sha256)
    rb.write_json(filename, result)
    print(window, "saved", filename.name, digest(filename), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--workers", type=int, required=True)
    parser.add_argument("--baseline-sha256", required=True)
    parser.add_argument("--resume-sha256", help="採点を再開する場合の sel/predictions.json の SHA-256")
    args = parser.parse_args()
    run_window(assets=args.assets.resolve(), out=args.out.resolve(), workers=args.workers, window="sel",
               baseline_sha256=args.baseline_sha256, selection_sha256=None, resume_sha256=args.resume_sha256)


if __name__ == "__main__":
    main()
