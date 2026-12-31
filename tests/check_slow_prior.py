"""候補 A の学習、係数と診断用予測の固定、外挿期間の再検査。"""
import argparse
from collections import Counter
import hashlib
import importlib
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

for variable in ("MKL_NUM_THREADS", "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
    os.environ[variable] = "1"

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if Path.cwd().resolve() != ROOT:
    raise RuntimeError("提出版のルートから実行してください")
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, "scripts/v4")
import slow_prior as sp
from slow_prior import START, SPLIT, END, require
import check_recalibration_archive as archive

CHUNKS = ["20200105", "20200905", "20210509", "20220115", "20220919", "20230527", "20240127", "20240929"]
INPUT = ["RACE_CODE", "UMABAN", "horse", "date", "field", "surface", "distance", "cls",
         "pace_expected", "past_first_rank", "past_first_n"]
PRED = ["raw", "line", "basic", "full"]


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))
        f.write("\n")
    return archive.digest(path)


def source(assets):
    """発走前の説明変数を選び、成績表とキーを突合する。"""
    import allowlist
    names = ("races", "runs", "pace_expect", "transitions")
    paths = {k: assets / "v4" / (k + ".pkl") for k in names}
    hashes = {k: archive.digest(v) for k, v in paths.items()}
    races, runs, pe, transitions = (pd.read_pickle(paths[k]) for k in names)
    require(not allowlist.check(transitions.columns)["listed_but_absent"], "遷移表の許可列")
    allowlist.check(INPUT)
    require(pe.attrs["fit_end"]["public"] == END and pe.attrs["chunk_starts"]["public"] == CHUNKS
            and pe.attrs["chunks"] == len(CHUNKS) and CHUNKS[1] < START, "時系列の8分割")
    r = races.loc[races.date < END]
    x = runs.loc[runs.date < END, ["RACE_CODE", "UMABAN", "horse", "date"]]
    t = transitions.loc[(transitions.date < END) & transitions.seg_cat.eq("S0"), INPUT]
    require(r.index.is_unique and pe.index.is_unique and r.index.str[:8].equals(pd.Index(r.date))
            and set(r.index) <= set(pe.index) and r.date.eq(pe.loc[r.index, "date"]).all(), "競走のキー・日付")
    require(not x.duplicated(["horse", "date"]).any(), "同日重複")
    for df in (x, t):
        require(df.RACE_CODE.str[:8].eq(df.date).all() and df.RACE_CODE.isin(r.index).all()
                and not df.duplicated(["RACE_CODE", "UMABAN"]).any()
                and not df.duplicated(["RACE_CODE", "horse"]).any(), "重複または日付")
    # 過去走の最大日を当該走の前までに限定し、S0 の観測数も過去走数以下に限る。
    x = x.sort_values(["horse", "date"]).copy()
    by_horse = x.groupby("horse", sort=False)
    x["previous"] = by_horse.date.shift()
    x["past_n"] = by_horse.cumcount()
    x = x.sort_values(["RACE_CODE", "UMABAN"])
    t = t.sort_values(["RACE_CODE", "UMABAN"])
    return hashes, r, x, pe, t


def prepare(assets):
    hashes, r, x, pe, t = source(assets)
    gx = x.groupby("RACE_CODE", sort=False).indices
    gt = t.groupby("RACE_CODE", sort=False).indices
    numbers = t.UMABAN.to_numpy()
    horses = t.horse.to_numpy()
    counts = t.past_first_n.to_numpy(float)
    ranks = t.past_first_rank.to_numpy(float)
    info = t[["field", "surface", "distance", "cls", "pace_expected"]].to_numpy(float)
    actual_num = x.UMABAN.to_numpy()
    actual_horse = x.horse.to_numpy()
    past_n, previous = x.past_n.to_numpy(), x.previous.to_numpy()
    eligible, excluded, rows = {}, {}, []
    chunks = np.asarray(CHUNKS)
    for row in r.loc[r.date >= START].sort_index().itertuples():
        c, n, d, sf = row.Index, row.field, row.distance, row.surface
        if sf not in (0, 1) or d not in sp.DISTANCES:
            excluded[c] = "surface/distance"
            continue
        if not row.complete:
            excluded[c] = "incomplete"
            continue
        if row.lead is None or (np.isscalar(row.lead) and pd.isna(row.lead)):
            excluded[c] = "no lead"
            continue
        lead = np.asarray(row.lead, dtype=float)
        require(lead.shape == (d // 200,) and np.isfinite(lead).all() and (np.diff(lead, prepend=0.) > 0).all(),
                f"{c} 標識列")
        j = gx[c]
        require(len(j) == n and (actual_num[j] > 0).all(), f"{c} 実績の頭数・馬番")
        ix = gt.get(c, [])
        actual = dict(zip(actual_num[j], actual_horse[j], strict=True))
        require(all(actual.get(number) == horse for number, horse in zip(numbers[ix], horses[ix], strict=True)),
                f"{c} 別馬")
        if len(ix) != n:
            excluded[c] = "missing S0"
            continue
        require(np.array_equal(numbers[ix], actual_num[j]) and np.array_equal(horses[ix], actual_horse[j])
                and (counts[ix] <= past_n[j]).all(), f"{c} 馬番・登録番号・履歴")
        dates = [v for v in previous[j] if pd.notna(v)]
        k = np.searchsorted(chunks, row.date, side="right") - 1
        p = float(np.float32(pe.at[c, "pe_public"]))
        require(1 <= k < len(chunks) and chunks[k] <= row.date and all(v < row.date for v in dates)
                and np.isfinite(p) and (info[ix] == [n, sf, d, row.cls, p]).all(), f"{c} 情報時点・事前値")
        a = sp.features(n, d, row.cls, p, counts[ix], ranks[ix])
        eligible[c] = dict(date=row.date, nums=numbers[ix].tolist(), n=int(n), pe_before=str(chunks[k]),
                           latest_prior=max(dates, default=None))
        rows.append((c, int(sf), p, *a))
    require(eligible and len(eligible) + len(excluded) == (r.date >= START).sum(), "対象の重複・漏れ")
    frame = pd.DataFrame(rows, columns=["code", "surface", "p", *sp.COLUMNS]).set_index("code")
    return r, frame, dict(assets=hashes, eligible=eligible, excluded=excluded, plan=sp.PLAN)


def target(races, codes, norms):
    result = []
    for r in races.loc[codes].itertuples():
        ref = norms[0].get((r.venue, r.track, r.distance))
        if ref is None:
            ref = norms[1].get((r.surface, r.distance))
        require(ref is not None and np.isfinite(ref[2]), "標準時計")
        result.append(r.lead[2] - ref[2])
    return np.array(result, dtype=float)


def fit(races, frame, before, norms):
    train = frame.loc[frame.index.str[:8] < before]
    output = {}
    for k in (0, 1):
        sub = train.loc[train.surface == k]
        y = target(races, sub.index, norms)
        p = sub.p.to_numpy(float)
        x = sub[sp.COLUMNS].to_numpy(float)
        output[str(k)] = dict(full=sp.estimate(p, x, y), basic=sp.estimate(p, x[:, :3], y))
    return output


def predict(frame, model):
    estimates = []
    for k in (0, 1):
        sub = frame.loc[(frame.index.str[:8] >= SPLIT) & (frame.surface == k)]
        p, x = sub.p.to_numpy(float), sub[sp.COLUMNS].to_numpy(float)
        base, extra = sp.components(model[str(k)]["full"], p, x)
        base2, basic = sp.components(model[str(k)]["basic"], p, x[:, :3])
        require(len(sub) > 0 and np.allclose(base, base2, rtol=0, atol=1e-12), "一次式の一致")
        estimates.append(pd.DataFrame(dict(raw=p, line=base, basic=base2 + basic, full=base + extra), index=sub.index))
    return pd.concat(estimates, verify_integrity=True).sort_index()


def score(y, predictions):
    error = predictions - np.asarray(y)[:, None]
    require(np.isfinite(error).all(), "外挿対象の不正な値")
    mse = np.mean(error ** 2, axis=0)
    return dict(n=len(y), bias=error.mean(axis=0).tolist(), mae=np.abs(error).mean(axis=0).tolist(),
                rmse=np.sqrt(mse).tolist(), explained=(1. - mse / mse[1]).tolist() if mse[1] else None,
                improves_line=bool(mse[3] < mse[1]), improves_basic=bool(mse[3] < mse[2]))


def study(assets, out):
    # transitions は DB 接続を拒む設定を準備した後で読み込む。参照先も提出版に限定する。
    tracked = archive.submitted_files()
    tr = importlib.import_module("transitions")
    for module, rel in ((tr, "scripts/v4/transitions.py"), (tr.pm, "scripts/pace_model.py")):
        require(rel in tracked and Path(module.__file__).resolve() == ROOT / rel, f"参照先が不一致 {rel}")
    r, frame, cohort = prepare(assets)
    out.mkdir(exist_ok=False)
    files = {"cohort.json": save(out / "cohort.json", cohort)}
    norms = tr.mark_norms(r, SPLIT)
    diagnostic = fit(r, frame, SPLIT, norms)
    final = fit(r, frame, END, tr.mark_norms(r, END))
    yhat = predict(frame, diagnostic)
    model = dict(plan=sp.PLAN, start=START, before=END, columns=sp.COLUMNS, ridge=sp.RIDGE,
                 cohort=files["cohort.json"], surfaces={k: value["full"] for k, value in final.items()})
    files["model.json"] = save(out / "model.json", model)
    files["diagnostic.json"] = save(out / "diagnostic.json", dict(before=SPLIT, diagnostic=diagnostic,
                                                               final=final, predictions=yhat.to_dict("index")))
    frozen = save(out / "frozen.json", dict(sha256=files, plan=sp.PLAN))
    print("frozen", frozen, "model", files["model.json"], flush=True)
    # 凍結した予測を読み直してから診断期間を採点する。
    sp.load_prior(out / "model.json", files["model.json"])
    stored = archive.checked_json(out / "diagnostic.json", files["diagnostic.json"])
    observed = frame.loc[frame.index.str[:8] >= SPLIT]
    require(sorted(stored["predictions"]) == observed.index.tolist(), "診断用の対応")
    pred = pd.DataFrame.from_dict(stored["predictions"], orient="index").loc[observed.index, PRED]
    scores = {}
    for key, subset in (("all", observed), ("turf", observed[observed.surface == 0]),
                        ("dirt", observed[observed.surface == 1])):
        scores[key] = score(target(r, subset.index, norms), pred.loc[subset.index].to_numpy(float))
    results = dict(plan=sp.PLAN, frozen_sha256=frozen, model_sha256=files["model.json"], order=PRED,
                   exclusions=Counter(cohort["excluded"].values()), scores=scores,
                   training={k: sum(v["full"]["n"] for v in val.values())
                             for k, val in (("diagnostic", diagnostic), ("final", final))})
    sha = save(out / "report.json", results)
    print("report", sha, json.dumps(results, allow_nan=False))
    return sha


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--record", action="store_true")
    mode.add_argument("--report-sha256")
    args = parser.parse_args()
    assets = Path(os.environ["RC_ASSETS_DIR"]).resolve(strict=True)
    out = Path(os.environ["SL_PRIOR_DIR"]).resolve()
    with TemporaryDirectory(prefix="sl-prior-") as td:
        root = Path(td)
        stub = root / "backend"
        stub.mkdir()
        (stub / "__init__.py").touch()
        shutil.copyfile(archive.__file__, stub / "config.py")
        os.environ["KEIBA_SOURCE"] = str(root)
        sys.addaudithook(archive.no_network)
        if args.record:
            study(assets, out)
        else:
            summary = archive.checked_json(out / "report.json", args.report_sha256)
            frozen = archive.checked_json(out / "frozen.json", summary["frozen_sha256"])
            for name in ("cohort.json", "model.json", "diagnostic.json"):
                require(archive.digest(out / name) == frozen["sha256"][name], name)
            require(study(assets, root / "again") == args.report_sha256, "診断の再現不一致")


if __name__ == "__main__":
    main()
