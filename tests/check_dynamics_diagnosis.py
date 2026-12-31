"""旧版を一時展開し、各馬の残り600mの収支を同じ走行から再現。研究用、DB・外部接続なし。"""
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
BASE = "eb731cda925a92b1333cc8afbf86edd28c82ac0c"
LOCK = "545f0900aef6db4b0165d87716d8a51c8fb7a3ebd8dfc9f23565e9f12e9c35fb"
STAGES = ("nominal", "prior", "pace_response", "policy", "rivals", "reserve",
          "acceleration", "outside", "following")
DELTA = (0., .45, -.35, .85, .5, -.25)


def load(tmp):
    global fit, archive, np, require
    os.environ["KEIBA_SOURCE"] = str(tmp)
    sys.path[:0] = [str(tmp / "tests"), str(tmp / "scripts/v4")]
    archive = importlib.import_module("check_recalibration_archive")
    sys.addaudithook(archive.no_network)
    fit = importlib.import_module("recalibration_fit")
    require, np = archive.require, fit.np
    require(Path(fit.sm.__file__).resolve() == tmp / "scripts/v4/simulator.py", "基準の版が不一致")


def setup(tmp, inputs):
    load(tmp)
    fit.rb._init(inputs, None)
    sim = fit.rb._bundle["sim"]
    # 測定用の引数を追加。親クラスの移動処理を変更せず、同じ時点の状態だけを読む。
    class Observe(fit.sm.Motion):
        def step(self, target, urge, aim_lane, curvature, context):
            nominal, shift, hint, seg, classes, tick = context
            x, energy, lane = self.x, self.reserve, self.lane
            event = super().step(target, urge, aim_lane, curvature)
            start = self.distance - 600.
            if not (self.x > start).any():
                return event
            require(self.ground is None, "馬場負荷の対象外")
            advance = event["advance"]
            entered = (x <= start) & (self.x > start)
            closed = (x < self.distance) & (self.x >= self.distance)
            active = (self.x > start) & (self.x > x)
            # 区間両端の通過時刻と、各刻みから積算した時間を別々に得る。
            acc["in"][entered] = tick + (start - x[entered]) / advance[entered]
            acc["out"][closed] = tick + (self.distance - x[closed]) / advance[closed]
            acc["reserve_in"][entered] = energy[entered]
            dist = self.x[active] - np.maximum(x[active], start)
            ratio = 1. + abs(curvature[active]) * fit.sm.SLOT_M * (lane[active] + self.lane[active]) / 2.
            base = nominal[active]
            late = np.where(x >= start, hint[:, None], shift)[active]
            prior = 600. / (600. / base + np.clip(late, -4., 4.))
            adjusted = 600. / (600. / base + np.clip(shift[active], -4., 4.))
            aim = target[active] + np.asarray(DELTA)[event["action"][active]]
            tired = aim - 1.4 * (1 - energy[active]) ** 2
            wanted = event["wantedSpeed"][active]
            rates = np.asarray([base, prior, adjusted, target[active], aim, tired, wanted,
                                wanted / ratio, advance[active]])
            require((rates > 0).all() and np.isfinite(rates).all(), "速度が不正")
            times = dist / rates
            acc["dist"][active] += dist
            acc["extra"][active] += dist * (ratio - 1.)
            acc["times"][:, active] += times
            last = np.array([c == "S3" for c in classes])[seg[active]]
            acc["policy_S3"][active] += last * (times[3] - times[2])
            acc["policy_slow_m"][active] += dist * (target[active] < adjusted)
            acc["policy_limit_m"][active] += dist * (adjusted - target[active] >= 1.8 - 1e-10)
            return event

    line = "event = motion.step(np.clip(target, 10., 22.), urge, aim_lane, curvature[seg])"
    added = line[:-1] + ", (nominal, shift, late_hint, seg, classes, tick_now))"
    sim.simulate = MethodType(fit._method(fit.sm.Sim.simulate, line, added, Motion=Observe), sim)


def replay(code):
    global acc
    bundle = fit.rb._bundle
    field = bundle["cards"][code]["field"]
    shape = (fit.rb.K, len(field))
    acc = {k: np.zeros(shape) for k in ("dist", "extra", "policy_S3", "policy_slow_m", "policy_limit_m")}
    acc.update({k: np.full(shape, np.nan) for k in ("in", "out", "reserve_in")})
    acc["times"] = np.zeros((len(STAGES), *shape))
    record = fit.rb._run((code, "base"))
    std = bundle["sim"].pace._std(field.attrs["race"])
    return record, acc, float(std[-1] - std[-4])


def check(record, acc, std, saved, actual):
    archive.same_sample(fit, record, saved, "base")
    res = record["res"]
    require(np.array_equal(actual.UMABAN, res["nums"]) and np.array_equal(actual.horse.astype(str), res["horses"])
            and actual.normal.eq(True).fillna(False).all(), "馬番・出走馬の対応")
    obs = actual.last3.to_numpy(float)
    t = acc["times"]
    span = acc["out"] - acc["in"]
    lo, med, hi = np.quantile(res["last3"], [.25, .5, .75], axis=0)
    stages = np.diff(t, axis=0, prepend=np.full_like(t[:1], std))
    bias = std - obs
    err = dict(distance_m=acc["dist"]-600., start_s=acc["in"]-res["t600"], goal_s=acc["out"]-res["T"],
               integrated_s=t[-1]-span, stored_s=span-res["last3"],
               total_s=bias + stages.sum(axis=0) - (res["last3"]-obs))
    errors = {key: float(np.abs(x).max()) for key, x in err.items()}
    require(all(x <= 1e-7 for x in errors.values()), f"恒等式 {errors}")
    metrics = {k: float(x.mean()) for k, x in zip(STAGES, stages, strict=True)}
    metrics.update(standard_bias=bias.mean(), observed=obs.mean(), standard=std,
                   predicted=med.mean(), median_adjustment=(med - t[-1].mean(0)).mean(),
                   bias=(med-obs).mean(), coverage=((lo <= obs) & (obs <= hi)).mean(),
                   reserve_in=acc["reserve_in"].mean(), reserve_out=res["motion"]["reserve"].mean(),
                   extra_m=acc["extra"].mean(), total_extra_m=res["motion"]["outside"].mean(),
                   restart=res["motion"]["restart"].mean(), policy_S3=acc["policy_S3"].mean(),
                   policy_slow_m=acc["policy_slow_m"].mean(), policy_limit_m=acc["policy_limit_m"].mean(),
                   obs_mps=(600. / obs).mean())
    metrics.update({k + "_mps": (600. / x).mean() for k, x in zip(STAGES, t, strict=True)})
    require(np.isfinite(list(metrics.values())).all(), "測定値が不正")
    return metrics, errors


def diagnose(window, tmp, run, manifest, frozen, runs, workers):
    m = manifest["windows"][window]
    codes = m["codes"]
    inputs = run / window / "inputs.pkl"
    require(len(codes) == len(set(codes)) == 128 and fit.rb.ids_hash(codes) == m["ids_sha256"]
            and archive.digest(inputs) == m["inputs_sha256"], "入力の不一致")
    saved = archive.checked_pickle(run / window / "base.pkl", frozen["predictions"][window]["base"])
    require(list(saved) == codes, "保存予測との対応")
    actual = fit.rb.group(runs[runs.RACE_CODE.isin(codes)])
    require(set(actual) == set(codes) and sum(map(len, actual.values())) == m["horses"], "実測の件数")
    rows, checks = [], []
    with ProcessPoolExecutor(max_workers=workers, initializer=setup, initargs=(tmp, inputs)) as pool:
        for code, (record, acc, std) in zip(codes, pool.map(replay, codes), strict=True):
            row, errors = check(record, acc, std, saved[code], actual[code].sort_values("UMABAN"))
            rows.append(row)
            checks.append(errors)
    means = {k: float(np.mean([r[k] for r in rows])) for k in rows[0]}
    maxima = {k: max(c[k] for c in checks) for k in checks[0]}
    return dict(races=len(codes), horses=m["horses"], mean=means, max_errors=maxima)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, required=True)
    args = parser.parse_args()
    run = Path(os.environ["RC_RUN_DIR"]).resolve()
    assets = Path(os.environ["RC_ASSETS_DIR"]).resolve()
    with TemporaryDirectory(prefix="dy-ledger-") as folder:
        tmp = Path(folder).resolve()
        raw = subprocess.check_output(["git", "archive", "--format=zip", BASE, "scripts",
                                       "models/pace/report.json", "tests/check_recalibration_archive.py"], cwd=ROOT)
        with ZipFile(io.BytesIO(raw)) as z:
            z.extractall(tmp)
        stub = tmp / "backend"
        stub.mkdir()
        (stub / "__init__.py").touch()
        shutil.copyfile(tmp / "tests/check_recalibration_archive.py", stub / "config.py")
        load(tmp)
        frozen = archive.checked_json(run / "baseline.json", LOCK)
        manifest = archive.checked_json(run / "manifest.json", frozen["manifest_sha256"])
        require(manifest["K"] == 128 and manifest["seed"] == 42, "本数・シード")
        runs = archive.checked_pickle(assets / "v4/runs.pkl", manifest["assets"]["v4/runs.pkl"])
        for w in ("sel", "rep"):
            result = diagnose(w, tmp, run, manifest, frozen, runs, args.workers)
            print(json.dumps({w: result}, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
