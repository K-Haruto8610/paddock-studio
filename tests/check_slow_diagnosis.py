"""前回の sustain 全走を隔離再生し、先頭600mを発走前事前と走行内の秒差に分解する。"""
import argparse
from concurrent.futures import ProcessPoolExecutor
import importlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import MethodType
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BASE = "d12c24f12965eb19fd6ecfb88e72d0fd74e500a7"
LOCK = "c55ad6d6b2ed6e82ff6bcc004d096f47dbf967fcdc3ffcaf3b1953c476859aba"
SEL = "a84873aecf49dea2ae79eb8795e08a53105569de95f9f0398309401afad56734"
REP = "135c17582f92819b737f6b4e37bd06349c3dd66220f638f0129c54dbdb4633ad"
STAGES = ("start", "nominal", "conversion", "opening", "policy", "rivals",
          "reserve", "acceleration", "outside", "following")
DELTA = (0., .45, -.35, .85, .5, -.25)


def load(tmp):
    global fit, archive, np, require
    os.environ["KEIBA_SOURCE"] = str(tmp)
    sys.path[:0] = [str(tmp / "tests"), str(tmp / "scripts/v4")]
    archive = importlib.import_module("check_recalibration_archive")
    sys.addaudithook(archive.no_network)
    fit = importlib.import_module("dynamics_fit")
    require, np = archive.require, fit.db.np
    require(Path(fit.sm.__file__).resolve() == tmp / "scripts/v4/simulator.py", "基準の版が不一致")


def setup(tmp, inputs):
    load(tmp)
    fit.rb._init(inputs, None)
    sim = fit.rb._bundle["sim"]

    class Observe(fit.sm.Motion):
        def step(self, target, urge, aim_lane, curvature, context):
            nominal, hint, seg, tick = context
            x, energy, lane = self.x, self.reserve, self.lane
            event = super().step(target, urge, aim_lane, curvature)
            if tick == 0:
                require(self.ground is None and self.excess_only, "馬場負荷または消耗の指定が違う")
                acc["hint"] = hint.copy()
            active = x < 600.
            if not active.any():
                return event
            advance = event["advance"]
            crossed = active & (self.x >= 600.)
            acc["cross"][crossed] = tick + (600. - x[crossed]) / advance[crossed]
            dist = np.minimum(self.x[active], 600.) - x[active]
            # 標識をまたぐ刻みでも、その刻みの始点の巡航区間が適用される。
            base = nominal[active]
            adjusted = 600. / (600. / base + np.clip(hint[active.nonzero()[0]], -4., 4.))
            opening = np.where(seg[active] == 0, target[active], adjusted)
            action = event["action"][active]
            aim = target[active] + np.asarray(DELTA)[action]
            excess = np.maximum(0., 1. - energy[active] - fit.sm.BASE_EFFORT * x[active] / self.distance)
            tired = aim - 1.4 * excess ** 2
            wanted = event["wantedSpeed"][active]
            ratio = 1. + abs(curvature[active]) * fit.sm.SLOT_M * (lane[active] + self.lane[active]) / 2.
            rates = np.asarray([base, adjusted, opening, target[active], aim, tired,
                                wanted, wanted / ratio, advance[active]])
            require(np.isfinite(rates).all() and (rates > 0).all(), "速度が不正")
            times = dist / rates
            acc["times"][:, active] += times
            acc["dist"][active] += dist
            acc["actions"][action, *active.nonzero()] += times[4] - times[3]
            acc["duel"][active] |= action == 1
            return event

    line = "event = motion.step(np.clip(target, 10., 22.), urge, aim_lane, bend)"
    added = line[:-1] + ", (nominal, pace_hint, seg, tick_now))"
    sim.simulate = MethodType(fit.rc._method(fit.sm.Sim.simulate, line, added, Motion=Observe), sim)


def replay(code):
    global acc
    bundle = fit.rb._bundle
    sim = bundle["sim"]
    shape = (fit.rb.K, len(bundle["cards"][code]["field"]))
    acc = dict(dist=np.zeros(shape), cross=np.full(shape, np.nan), duel=np.zeros(shape, bool),
               times=np.zeros((9, *shape)), actions=np.zeros((len(DELTA), *shape)))
    require("dynamics" not in vars(sim), "前走の指定が残っている")
    sim.dynamics = "sustain"
    record = fit.rb._run((code, "sustain"))
    require("dynamics" not in vars(sim), "指定未消費")
    res = record["res"]
    c = sim.pace.c[int(res["race"].surface)]
    acc["center"] = c["c0"] + c["c1"] * res["pe"]
    return record, acc


def measure(record, data, saved, race, runs):
    archive.same_sample(fit.rc, record, saved, "sustain")
    row = fit.dm.measure(saved, race, runs)
    res, std, bands = saved["res"], saved["std600"], saved["scale"]["bands"]
    obs, center, hint = float(race.early3) - std, data["center"], data["hint"]
    k = np.arange(fit.rb.K)
    leader = data["cross"].argmin(1)  # 同時計なら馬番の小さい方
    t = data["times"][:, k, leader]
    duels = data["duel"][k, leader]
    actions = data["actions"][:, k, leader]
    # 抽選値を発馬・巡航区間の段まで持ち越す。速度換算の段で実際の反映量に置き換える。
    p = np.vstack([hint, hint - 1., t[0] + hint - std, t[1:] - std])
    parts = np.diff(np.median(p, axis=1))
    errors = dict(distance_m=data["dist"] - 600., integrated_s=data["times"][-1] - data["cross"],
                  first_s=data["cross"][k, leader] - res["lead600"], actions_s=actions.sum(0) - (t[4] - t[3]),
                  sum_s=np.diff(p, axis=0).sum(0) + hint - res["P"],
                  median_s=parts.sum() + np.median(hint) - np.median(res["P"]))
    err = {key: float(np.abs(v).max()) for key, v in errors.items()}
    require(all(v <= 1e-7 for v in err.values()), f"距離・秒数の不一致 {err}")
    actual, predicted = row["actual"], row["predicted"]
    prelim = [fit.rc.rm._pace(x, bands) for x in (center, np.median(hint))]
    laps = np.median(np.diff(res["lead"][:, :3], axis=1, prepend=0.), axis=0) - np.diff(race.lead[:3], prepend=0.)
    v = dict(obs_edge=obs - bands[1], pred_edge=np.median(res["P"]) - bands[1],
             slow_rate=np.mean([fit.rc.rm._pace(x, bands) == "S" for x in res["P"]]),
             early_error=np.median(res["P"]) - obs, center=center - obs, draw=np.median(hint) - center,
             motion=np.median(res["P"]) - np.median(hint), length4=row["metrics"]["length_mae4"],
             last3=row["metrics"]["last3_bias"])
    v.update(zip(("lap1", "lap2", "lap3"), laps, strict=True))
    v.update(zip(STAGES, parts, strict=True))
    v.update(zip(fit.sm.ACTIONS, actions.mean(axis=1), strict=True))
    require(np.isfinite(list(v.values())).all(), "非有限の測定値")
    return dict(actual=actual, pred=predicted, steps=[*prelim, predicted], metrics=v,
                duels=duels, response=actions.sum(0), errors=err)


def summarize(rows):
    if not rows:
        return None
    mean = {k: float(np.mean([r["metrics"][k] for r in rows])) for k in rows[0]["metrics"]}
    steps = np.array([r["steps"] for r in rows]) == "S"
    # 競りの有無で残る本数は違う。該当試行がある各戦で先に平均してから戦ごとに等重み。
    subsets = []
    for flag in (False, True):
        trials = [r["response"][r["duels"] == flag] for r in rows]
        values = [x.mean() for x in trials if len(x)]
        subsets.append(dict(duel=flag, races=len(values), trials=sum(map(len, trials)),
                            response=float(np.mean(values)) if values else None))
    return dict(n=len(rows), slow=steps.sum(0).tolist(), lost=(steps[:, :-1] & ~steps[:, 1:]).sum(0).tolist(),
                gained=(~steps[:, :-1] & steps[:, 1:]).sum(0).tolist(), mean=mean, by_duel=subsets)


def diagnose(group, tmp, run, manifest, report, races, runs, workers):
    m = manifest["windows"][group]
    fit.db.check_group(run, group, m)
    path = run / group
    lock = archive.checked_json(path / "predictions.json", report["predictions_sha256"])
    require(lock["group"] == group and lock["ids_sha256"] == m["ids_sha256"] and report["selected"] == "sustain"
            and lock["baseline_sha256"] == LOCK and lock["switches"] == fit.sm.DYNAMICS, "選定・入力の不一致")
    saved = archive.checked_pickle(path / "sustain.pkl", lock["sha256"]["sustain.pkl"])
    actual = fit.rb.group(runs[runs.RACE_CODE.isin(m["codes"])])
    require(list(saved) == m["codes"] and set(actual) == set(saved) and sum(map(len, actual.values())) == m["horses"],
            "保存結果と実測の対象不一致")
    rows = []
    with ProcessPoolExecutor(max_workers=workers, initializer=setup, initargs=(tmp, path / "inputs.pkl")) as pool:
        for code, (record, data) in zip(saved, pool.map(replay, saved), strict=True):
            rows.append(measure(record, data, saved[code], races.loc[code], actual[code]))
    matrix = [[sum(r["actual"] == a and r["pred"] == b for r in rows) for b in "HMS"] for a in "HMS"]
    summary = {"all": summarize(rows)}
    for name, act, pred in (("miss", True, False), ("hit", True, True),
                            ("false", False, True), ("other", False, False)):
        summary[name] = summarize([r for r in rows if (r["actual"] == "S") == act and (r["pred"] == "S") == pred])
    return dict(matrix=matrix, deficit=sum(matrix[2]) - sum(r[2] for r in matrix), groups=summary,
                errors={k: max(r["errors"][k] for r in rows) for k in rows[0]["errors"]})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, required=True)
    args = parser.parse_args()
    run = Path(os.environ["DY_RUN_DIR"]).resolve(strict=True)
    assets = Path(os.environ["RC_ASSETS_DIR"]).resolve(strict=True)
    with TemporaryDirectory(prefix="slow-ledger-") as folder:
        tmp = Path(folder).resolve()
        raw = subprocess.check_output(["git", "archive", "--format=zip", BASE, "scripts", "models/pace/report.json",
                                       "models/regime/regime-model.json", "app/alignmentData.ts",
                                       "tests/check_recalibration_archive.py"], cwd=ROOT)
        with ZipFile(io.BytesIO(raw)) as z:
            z.extractall(tmp)
        stub = tmp / "backend"
        stub.mkdir()
        (stub / "__init__.py").touch()
        shutil.copyfile(tmp / "tests/check_recalibration_archive.py", stub / "config.py")
        load(tmp)
        fit.rb.set_assets(assets)
        base = archive.checked_json(run / "baseline.json", LOCK)
        manifest = archive.checked_json(run / "manifest.json", base["manifest_sha256"])
        sel = archive.checked_json(run / "selection.json", SEL)
        rep = archive.checked_json(run / "comparison.json", REP)
        require(rep["baseline_sha256"] == sel["baseline_sha256"] == LOCK and rep["selection_sha256"] == SEL
                and rep["selected"] == sel["selected"] == "sustain" and set(rep["groups"]) == {"known", "held"},
                "選定・比較対象が不一致")
        require(manifest["K"] == 128 and manifest["seed"] == 42 and args.workers > 0, "本数・シード・並列数")
        runs, races = [archive.checked_pickle(assets / path, manifest["assets"][path])
                       for path in ("v4/runs.pkl", "v4/races.pkl")]
        for group, report in {"sel": sel, **rep["groups"]}.items():
            result = diagnose(group, tmp, run, manifest, report, races, runs, args.workers)
            print(json.dumps({group: result}, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
