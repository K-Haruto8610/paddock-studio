"""発走前の直接確率を検証。保存済みの全試行だけを使い、予測固定後に実測を開く。"""
import argparse
import importlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if Path.cwd().resolve() != ROOT:
    raise RuntimeError("提出版のルートで実行してください")
sys.path.insert(0, "tests")
sys.path.insert(0, "scripts/v4")
import check_recalibration_archive as archive
from check_recalibration_archive import checked_json, checked_pickle, require
from check_readpace_signal import BASE, MANIFEST
from check_slow_prior import save
import numpy as np
import readpace_direct as direct

PLAN = "3d7d4e017853cc22b43f02ab9bfcb42f2af743d8"
METHOD = "dad2d803ff46d7172e53b9ef1b1a7ba25a75db1a"
FIT = "feb51cb7e8030913fc549e78684619aa234752c1"
INDEX = "ccc742859493bc0305d31a647f25ce4dcc48f7ba00c9c70062f4685bc6d35e2b"
MODEL = "62b93d6fb99e0b506d10156302b7e05b2b95c594ef8acd358c734cfb79af5464"
GROUPS = {"sel": ("sel",), "rep": ("known", "held", "year")}
SOURCES = ("scripts/v4", "tests/check_readpace_direct.py", "tests/check_readpace_signal.py",
           "tests/check_slow_prior.py", "tests/check_recalibration_archive.py", "docs/readpace-*.md")


def check_version(revision):
    tracked = archive.submitted_files()
    require(re.fullmatch("[0-9a-f]{40}", revision) and set(SOURCES[1:-1]) <= tracked
            and "scripts/v4/readpace_direct.py" in tracked, "実行版")
    for cmd in (["merge-base", "--is-ancestor", PLAN, revision],
                ["merge-base", "--is-ancestor", revision, "HEAD"],
                ["diff", "--quiet", PLAN, revision, "--", "docs/readpace-*.md"],
                ["diff", "--quiet", revision, "HEAD", "--", *SOURCES]):
        subprocess.run(["git", *cmd], check=True)


def from_trials(record, field, signal, code, pace):
    """中央値による区分と、各試行での S の本数を別々に集計。"""
    res = record["res"]
    require(res["code"] == signal["code"] == code and res["K"] == 128
            and field.UMABAN.tolist() == signal["nums"] == res["nums"].tolist()
            and field.horse.tolist() == signal["horses"] == list(res["horses"])
            and field.jockey.tolist() == signal["jockeys"], "試行数・馬・騎手の不一致")
    p = signal["p_s"]
    require(0 <= p <= 1 and signal["threshold_s"] == direct.THRESHOLD
            and signal["flag_s"] is (p >= direct.THRESHOLD), "予告")
    lead, offsets = res["lead600"], res["P"]
    std, bands = record["std600"], record["scale"]["bands"]
    require(lead.shape == offsets.shape == (128,) and np.isfinite(lead).all() and np.isfinite(std)
            and np.array_equal(lead, res["lead"][:, 2]) and np.array_equal(lead - std, offsets)
            and np.isfinite(bands).all() and len(bands) == 2 and bands[0] < bands[1], "前半時計と境界")
    return dict(p_s=p, flag_s=signal["flag_s"], q=sum(pace(x, bands) == "S" for x in offsets) / 128,
                median=pace(np.median(offsets), bands), std=std, bands=bands, nums=signal["nums"],
                horses=signal["horses"], distance=res["D"])


def predictions(db, rm, run, source, names):
    base = checked_json(run / "baseline.json", BASE)
    m = checked_json(run / "manifest.json", MANIFEST)
    index = checked_json(source / "index.json", INDEX)
    model = checked_json(source / "model.json", MODEL)
    require(base["base"] == db.BASE and base["manifest_sha256"] == index["manifest"] == MANIFEST
            and index["revision"] == FIT and index["baseline"] == BASE and index["before"] == "20250601"
            and model["alert"]["threshold_s"] == direct.THRESHOLD and index["proofs"]["model.json"] == MODEL
            and m["seed"] == 42 and m["K"] == rm.K == 128, "推定版・基準・入力の不一致")
    locked, rows = {}, {}
    for g in names:
        w = m["windows"][g]
        db.check_group(run, g, w)
        files = dict(inputs=w["inputs_sha256"], trials=base["predictions"][g]["sustain"],
                     display=base["display"][g], ids=w["ids_sha256"])
        folder = run / g
        cards = checked_pickle(folder / "inputs.pkl", files["inputs"])["cards"]
        records = checked_pickle(folder / "sustain.pkl", files["trials"])
        display = checked_json(folder / "sustain-display.json", files["display"])
        require(list(records) == list(display) == list(cards) == w["codes"] and
                index["inputs"][g] == files["inputs"], "対象の順序・版")
        rows[g] = {}
        for c, record in records.items():
            signal = checked_json(source / "races" / (c + ".json"), index["files"][c])
            card = cards[c]
            require(record["scale"] == card["scale"] and record["std600"] == card["std600"]
                    and record["display"] == display[c] and sum(i["count"] for i in display[c]) == 128,
                    "尺度または表示")
            rows[g][c] = from_trials(record, card["field"], signal, c, rm._pace)
        locked[g] = files
        del records
    return locked, rows, m


def score(db, rm, assets, m, group, rows):
    """固定した群の全予測のみを、別の確定成績に照合する。"""
    if group == "year":
        root = Path(os.environ["SL_YEAR_DIR"]) / "actual/outputs/v4"
        hashes = m["windows"][group]["actual_sha256"]
    else:
        root = assets / "v4"
        hashes = {f: m["assets"]["v4/" + f] for f in ("races.pkl", "runs.pkl")}
    races = checked_pickle(root / "races.pkl", hashes["races.pkl"])
    runs = checked_pickle(root / "runs.pkl", hashes["runs.pkl"])
    by_code = db.rb.group(runs[runs.RACE_CODE.isin(rows)])
    require(races.index.is_unique and by_code.keys() == rows.keys(), "実績の対象")
    labels = {}
    for c, row in rows.items():
        race = races.loc[c]
        r = by_code[c].sort_values("UMABAN")
        require(race.date == c[:8] and race.field == len(r) and race.distance == row["distance"]
                and r.date.eq(c[:8]).all() and r.normal.eq(True).fillna(False).all()
                and r.UMABAN.tolist() == row["nums"] and r.horse.astype(str).tolist() == row["horses"]
                and abs(float(race.early3) - race.lead[2]) < 1.e-9, "実績と出走馬・600mの不一致")
        labels[c] = rm._pace(float(race.early3) - float(row["std"]), row["bands"])
    return dict(horses=sum(len(r["nums"]) for r in rows.values()), actual_sha256=hashes,
                **direct.aggregate(rows, labels, rm._inference))


def stage(db, rm, run, source, assets, stage_name, sel_sha, replay_sha):
    out = run / "direct"
    lockfile = out / (stage_name + "-lock.json")
    report = out / (stage_name + ".json")
    if stage_name == "rep":
        sel = checked_json(out / "sel.json", sel_sha)
        release = checked_json(out / "sel-lock.json", sel["lock_sha256"])
        require(list(sel["groups"]) == ["sel"] and release["stage"] == "sel"
                and release["plan"] == PLAN and release["revision"] == sel["revision"], "選定結果")
        check_version(sel["revision"])
    if replay_sha:
        expected = checked_json(report, replay_sha)
        revision = expected["revision"]
    else:
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
        require(not report.exists() and not lockfile.exists(), "保存済み")
    check_version(revision)
    names = GROUPS[stage_name]
    files, rows, manifest = predictions(db, rm, run, source, names)
    frozen = dict(stage=stage_name, revision=revision, plan=PLAN, method=METHOD, fit=FIT, signal=INDEX,
                  model=MODEL, baseline=BASE, manifest=MANIFEST, groups=files, sel_sha256=sel_sha)
    if replay_sha:
        digest = expected["lock_sha256"]
    else:
        out.mkdir(exist_ok=True)
        digest = save(lockfile, frozen)
    require(checked_json(lockfile, digest) == frozen, "固定記録が不一致")
    print(stage_name, "lock", digest, flush=True)
    # この位置まで実績表を開かない。rep は3群をまとめて固定する。
    db.check_assets(assets, manifest)
    scores = {g: score(db, rm, assets, manifest, g, rows[g]) for g in names}
    result = dict(revision=revision, lock_sha256=digest, groups=scores)
    check_version(revision)
    require(archive.digest(lockfile) == digest, "固定記録が変化")
    if replay_sha:
        require(result == expected, "再採点の結果が不一致")
        print(stage_name, "replayed", replay_sha)
    else:
        print(stage_name, "report", save(report, result))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", choices=tuple(GROUPS))
    parser.add_argument("--sel-sha256")
    parser.add_argument("--rep-sha256")
    args = parser.parse_args()
    require(sys.flags.isolated and sys.dont_write_bytecode and __debug__, "python -I -B が必要")
    require(bool(args.sel_sha256) == (args.record != "sel") and bool(args.rep_sha256) == (not args.record),
            "保存時は rep にだけ sel のハッシュ、再現時は両方のハッシュが必要")
    run, inputs, assets = (Path(os.environ[k]).resolve(strict=True)
                           for k in ("RP_RUN_DIR", "RP_INPUT_DIR", "RC_ASSETS_DIR"))
    require(not (run / "direct").resolve().is_relative_to(ROOT), "制作機の保存場所")
    with TemporaryDirectory(prefix="rp-direct-") as td:
        stub = Path(td) / "backend"
        stub.mkdir()
        (stub / "__init__.py").touch()
        shutil.copyfile(archive.__file__, stub / "config.py")
        os.environ["KEIBA_SOURCE"] = td
        sys.addaudithook(archive.no_network)
        db = importlib.import_module("slow_base")
        rm = importlib.import_module("recalibration_metrics")
        db.rb.set_assets(assets)
        for module in (db, rm, direct, db.rb, db.sm):
            require(Path(module.__file__).resolve() == ROOT / "scripts/v4" / (module.__name__ + ".py"),
                    "提出版以外の実装")
        if args.record:
            stage(db, rm, run, inputs / "signal", assets, args.record, args.sel_sha256, None)
        else:
            stage(db, rm, run, inputs / "signal", assets, "sel", None, args.sel_sha256)
            stage(db, rm, run, inputs / "signal", assets, "rep", args.sel_sha256, args.rep_sha256)


if __name__ == "__main__":
    main()
