"""発走前のS確率の作成と再現検査。既存のJV資産と4群の固定した入力だけを使う。"""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace

for variable in ("MKL_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[variable] = "1"
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if Path.cwd().resolve() != ROOT:
    raise RuntimeError("提出版のルートで実行してください")
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, "scripts/v4")
import check_recalibration_archive as archive
import check_slow_prior as prior
import readpace_signal as rs
from readpace_signal import require, START, SPLIT, END

BASE = "5e857f2f57753c74a2907e7833e20dcf0a2094afd0655262d16ccd72288b84f6"
MANIFEST = "5910b1d5a6e092d1a11d83add670d643edfff5d08da85ed42cabd19a77f8aea7"
COHORT = "2a0c5c08ee5fe17a26eace641e9c32463995a73378840412bbd3a4ad3f5a41a7"
PLAN = "docs/readpace-s-prereg.md"
SOURCES = [PLAN, "scripts/v4/readpace_signal.py", "tests/check_readpace_signal.py",
           "tests/check_slow_prior.py", "scripts/v4/slow_prior.py", "scripts/v4/slow_base.py",
           "scripts/v4/transitions.py", "scripts/v4/allowlist.py", "scripts/v4/recalibration_metrics.py"]


def check_version(revision):
    tracked = archive.submitted_files()
    require(set(SOURCES) <= tracked and len(revision) == 40 and all(c in "0123456789abcdef" for c in revision),
            "提出ファイル・実行版")
    for args in (["merge-base", "--is-ancestor", rs.PLAN, revision],
                 ["merge-base", "--is-ancestor", revision, "HEAD"],
                 ["diff", "--quiet", rs.PLAN, revision, "--", PLAN],
                 ["diff", "--quiet", revision, "HEAD", "--", *SOURCES]):
        subprocess.run(["git", *args], check=True)
    return tracked


def labels(db, rm, races, s0, codes):
    """本試験より前の主推定期間の尺度。Sim のうち時計と区分だけを使う。"""
    early = races.loc[races.date < SPLIT]
    ruler = db.sm.Sim.__new__(db.sm.Sim)
    ruler.races = early
    ruler.t = s0.loc[s0.date < SPLIT, ["date", "seg_cat", "RACE_CODE", "pace_expected"]]
    ruler.fit_end = SPLIT
    ruler.pace = db.sm.PaceModel(early, ruler.t, SPLIT)
    scales = {gi: ruler.pace_scale(SimpleNamespace(cls=7 if gi else 4)) for gi in (True, False)}
    bands, count = ruler.gi_bands()
    require(count and all(np.isfinite(row["bands"]).all() for row in scales.values())
            and scales[True]["bands"] == bands, "ラベル用の帯")
    y = []
    for race in races.loc[codes].itertuples():
        std = ruler.pace._std(race)
        require(std is not None and np.isfinite(std[2])
                and abs(float(race.early3) - race.lead[2]) < 1.e-9, f"{race.Index} 前半600m")
        delta = float(race.early3) - float(std[2])
        y.append(rm._pace(delta, scales[race.cls == 7]["bands"]) == "S")
    return np.array(y, float), dict(before=SPLIT, last=early.date.max(), last_s0=ruler.t.date.max(),
                                   gi=count, gi_bands=bands, all_bands=scales[False]["bands"],
                                   transform={str(k): v for k, v in ruler.pace.c.items()})


def identities(field):
    require(field.horse.str.fullmatch(r"[0-9]{10}").all() and field.jockey.str.fullmatch(r"[0-9]{5}").all()
            and field[["horse", "jockey"]].notna().all().all()
            and not field.duplicated(["horse", "RACE_CODE"]).any(), "馬と騎手のID")


def prepare(db, rm, assets):
    """前回の適格戦と同一かを検査し、必要な騎乗歴・枠とコース条件を突合する。"""
    races, old, cohort = prior.prepare(assets)
    raw = json.dumps(cohort, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":")) + "\n"
    require(hashlib.sha256(raw.encode()).hexdigest() == COHORT and len(old) == 10998
            and (old.index.str[:8] < SPLIT).sum() == 7481, "前回の適格戦・使用資産")
    t = pd.read_pickle(assets / "v4/transitions.pkl")
    s0 = t.loc[t.seg_cat.eq("S0") & t.date.lt(END), [*rs.FIELD, "date", "seg_cat", "d_gap"]]
    del t
    cards = s0.loc[s0.RACE_CODE.isin(old.index)].sort_values(["date", "RACE_CODE", "UMABAN"]).reset_index(drop=True)
    require(len(cards) == 153254 and not cards.duplicated(["date", "horse"]).any(), "騎乗・同日重複")
    identities(cards)
    runs = pd.read_pickle(assets / "v4/runs.pkl")
    keys = ["RACE_CODE", "UMABAN", "horse", "date", "jockey", "waku"]
    riders = runs.loc[runs.RACE_CODE.isin(old.index), keys].sort_values(["date", "RACE_CODE", "UMABAN"])
    require(len(riders) == len(cards) and all(np.array_equal(cards[k], riders[k]) for k in keys),
            "騎乗との突合")
    races_by_horse = races.loc[cards.RACE_CODE]
    for name in ["field", "distance", "surface", "venue", "going", "cls"]:
        require(np.array_equal(cards[name].to_numpy(float), races_by_horse[name].to_numpy(float), equal_nan=True),
                f"競走条件 {name}")
    j, frozen = rs.jockey_history(cards)
    codes, x = rs.features(cards[rs.FIELD], j)
    require(codes.tolist() == old.index.tolist(), "学習対象の順")
    y, scale = labels(db, rm, races, s0, codes)
    for code, horses in cards.groupby("RACE_CODE", sort=False).horse:
        meta = cohort["eligible"][code]
        meta["horses"] = horses.tolist()
        if meta["latest_prior"] is None:
            del meta["latest_prior"]
    return codes, x, y, frozen, scale, cohort


def prediction_inputs(db, group, folder, baseline, manifest):
    window = manifest["windows"][group]
    db.check_group(folder, group, window)
    bundle = archive.checked_pickle(folder / group / "inputs.pkl", window["inputs_sha256"])
    records = archive.checked_pickle(folder / group / "sustain.pkl", baseline["predictions"][group]["sustain"])
    fields = []
    sim = bundle["sim"]
    require(list(records) == window["codes"] and sim.pace.info["before"] == sim.fit_end, "基準と対象")
    for code, card in bundle["cards"].items():
        meta = window["races"][code]
        record = records[code]
        src = card["field"]
        race = src.attrs["race"]
        require(race.date == code[:8] and all(src[k].eq(race[k]).all() or
                (k == "going" and pd.isna(race[k]) and src[k].isna().all()) for k in db.sm.tr.RACE_COLS)
                and record["scale"] == card["scale"] and record["std600"] == card["std600"] == db.sm.time_at(sim.pace._std(race), race.distance, 600.)
                and record["res"]["nums"].tolist() == meta["nums"]
                and list(record["res"]["horses"]) == src.horse.tolist()
                and all(t == 0 or (d is not None and d < race.date)
                        for t, d in zip(src.past_first_n, meta["previous_dates"], strict=True)), "予測対象の照合")
        f = src[rs.FIELD].copy()
        f.attrs.clear()
        fields.append(f)
    field = pd.concat(fields, ignore_index=True)
    identities(field)
    return field


def study(assets, folder, out, revision):
    tracked = check_version(revision)
    db = importlib.import_module("slow_base")
    rm = importlib.import_module("recalibration_metrics")
    for module in (db, rm, rs, db.sm, db.sm.tr, db.sm.cc.al):
        rel = "scripts/v4/" + module.__name__ + ".py"
        require(rel in tracked and Path(module.__file__).resolve() == ROOT / rel, "提出版以外の読込")
    db.sm.cc.al.check([*rs.FIELD, "date", "seg_cat", "d_gap"])
    db.rb.set_assets(assets)
    base = archive.checked_json(folder / "baseline.json", BASE)
    m = archive.checked_json(folder / "manifest.json", MANIFEST)
    require(base["manifest_sha256"] == MANIFEST, "目録")
    db.check_assets(assets, m)
    codes, x, y, jockeys, scale, cohort = prepare(db, rm, assets)
    print("過去走と先頭時計を照合", len(codes), flush=True)
    # すべての対象を学習前に検査。係数に渡すのは2025年6月1日未満の適格戦だけ。
    cards = {g: prediction_inputs(db, g, folder, base, m) for g in db.GROUPS}
    targets = pd.concat(cards.values(), ignore_index=True)
    require(not targets.assign(day=targets.RACE_CODE.str[:8]).duplicated(["horse", "day"]).any()
            and targets.RACE_CODE.str[:8].min() >= END and len(targets) == 7498, "4群の時点と頭数")
    model = rs.estimate(x, y, codes)
    out.mkdir(exist_ok=False)
    (out / "races").mkdir()
    proofs = {name + ".json": prior.save(out / (name + ".json"), data) for name, data in
              (("cohort", cohort), ("scale", scale), ("jockeys", jockeys), ("model", model))}
    files, inputs = {}, {}
    for group, frame in cards.items():
        frozen = [jockeys[j]["J"] if j in jockeys else 0. for j in frame.jockey]
        ids, predictors = rs.features(frame, frozen)
        window = m["windows"][group]
        require(ids.tolist() == window["codes"], "予測対象の順")
        inputs[group] = window["inputs_sha256"]
        for (code, race), values in zip(frame.groupby("RACE_CODE", sort=False), rs.forecast(predictors, model), strict=True):
            require(code not in files, "対象重複")
            data = dict(code=code, nums=race.UMABAN.tolist(), horses=race.horse.tolist(), jockeys=race.jockey.tolist(),
                        **values)
            files[code] = prior.save(out / "races" / (code + ".json"), data)
    require(len(files) == 548, "対象競走数")
    index = dict(revision=revision, plan=rs.PLAN, files=files, proofs=proofs, inputs=inputs, baseline=BASE,
                 manifest=MANIFEST, previous_cohort=COHORT, split=SPLIT, before=END, start=START,
                 features=rs.FIELD, history="d_gap")
    return prior.save(out / "index.json", index)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--index-sha256")
    args = parser.parse_args()
    require(sys.flags.isolated and sys.dont_write_bytecode and __debug__, "python -I -B が必要")
    assets, folder = (Path(os.environ[k]).resolve(strict=True) for k in ("RC_ASSETS_DIR", "SL_RUN_DIR"))
    out = Path(os.environ["RP_INPUT_DIR"]).resolve() / "signal"
    require(not any(out.is_relative_to(d) for d in (ROOT, assets, folder)), "保存場所")
    with TemporaryDirectory(prefix="rp-signal-") as td:
        root = Path(td)
        stub = root / "backend"
        stub.mkdir()
        (stub / "__init__.py").touch()
        shutil.copyfile(archive.__file__, stub / "config.py")
        os.environ["KEIBA_SOURCE"] = str(root)
        sys.addaudithook(archive.no_network)
        if args.record:
            out.parent.mkdir(exist_ok=True, parents=True)
            revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
            sha = study(assets, folder, out, revision)
            print("index", sha, "revision", revision)
        else:
            index = archive.checked_json(out / "index.json", args.index_sha256)
            for name, sha in index["proofs"].items():
                require(archive.digest(out / name) == sha, name)
            for code, sha in index["files"].items():
                require(archive.digest(out / "races" / (code + ".json")) == sha, "保存予測")
            require(study(assets, folder, root / "again", index["revision"]) == args.index_sha256,
                    "S推定の再現不一致")
            print("再現", args.index_sha256, "全戦", len(index["files"]))


if __name__ == "__main__":
    main()
