"""登録済みの区間履歴を前日までで作成・検算する。外部接続と DB は使用しない。"""
import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, "scripts/v4")
import check_recalibration_archive as archive
import allowlist
import readpace_history as h
from readpace_history import require

SOURCES = {
    "annual": "2a283e4a7180a89f1c8f9e91b4785cabbc0a6e0771daeaa8ad7bca0e55f4d53f",
    "flat": "42eae0c0e860eaabbf5e981cce9e28800a8b4320979c8cc67ee1b20981014d59",
    "cards": "0f1f973717fa5c9aeb40491cd7140a33f86f12b10bea2d9cb70a2efec1e75d78",
    "manifest": "417c8c1875ce485c9ec4c68594e06d24017f2ac2d1000063debfc5012b0a1e3b",
    "inputs": "679940356b5b6af06b8641961f53cdde7806a6c2e893fc9c76d196243967fd83",
}
PLAN_PATH = "docs/readpace-history-prereg.md"
CODE = ("scripts/v4/readpace_history.py", "scripts/v4/allowlist.py", "tests/check_readpace_history.py",
        "tests/test_readpace_history.py", "tests/check_recalibration_archive.py")
COLUMNS = ["RACE_CODE", "UMABAN", "horse", "jockey", "distance", "surface"]


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT).decode().strip()


def check_version(revision):
    tracked = archive.submitted_files()
    require(set(CODE) <= tracked and PLAN_PATH in tracked and re.fullmatch("[0-9a-f]{40}", revision), "提出版")
    git("merge-base", "--is-ancestor", h.PLAN, revision)
    git("merge-base", "--is-ancestor", revision, "HEAD")
    git("diff", "--quiet", h.PLAN, "--", PLAN_PATH)
    git("diff", "--quiet", revision, "--", *CODE)
    for module, path in zip((h, allowlist, archive), (CODE[0], CODE[1], CODE[-1]), strict=True):
        require(Path(module.__file__).resolve() == ROOT / path, "モジュールの所在")


def field_of(code, card, row, raw):
    race = card["race"]
    require(re.fullmatch("[0-9]{16}", code) and card["raceId"] == code == raw["raceId"]
            and race["date"] == code[:8] and race["distance"] == raw["distance_m"], "競走・日付・距離")
    surface = int(int(race["trackCode"]) >= 23)
    excluded = {x["number"]: x["code"] for x in row["excluded"]}
    require(len(excluded) == len(row["excluded"]) and set(excluded.values()) <= {"1", "2", "3", "4"}, "除外")
    starters = [x["number"] for x in card["horses"]]
    stopped = {n for n, kind in excluded.items() if kind == "4"}
    require(sorted(set(starters)) == starters and set(starters) & excluded.keys() == stopped, "出馬表の中止馬")
    field = [h.Entry(code, x["number"], x["horseId"], x["jockey"], race["distance"], surface)
             for x in card["horses"] if x["number"] not in stopped]
    require([e.number for e in field] == row["numbers"] and len(field) == row["count"] > 0
            and len(set(e.horse for e in field)) == len(set(e.jockey for e in field)) == len(field)
            and all(re.fullmatch("[0-9]{10}", e.horse) and re.fullmatch("[0-9]{5}", e.jockey)
                    for e in field), "馬番・血統登録番号・騎手")
    fingerprint = "".join(f"{e.number}:{e.horse}\n" for e in field)
    runs = sorted(raw["data"]["runners"], key=lambda r: r["number"])
    require(sha256(fingerprint.encode("ascii")).hexdigest() == row["identity_sha256"]
            and [(r["number"], r["horseId"]) for r in runs] == [(e.number, e.horse) for e in field]
            and not raw["data"]["missing_numbers"], "保存版との不一致")
    return field, {r["number"]: [{k: s[k] for k in ("end_m", "lap_s", "position", "zone")}
                                 for s in r["segments"]] for r in runs}


def inputs():
    records = Path(os.environ["RP_RECORDS_DIR"])
    year = Path(os.environ["SL_YEAR_DIR"])
    require(archive.digest(records / "flat2026/index.html") == SOURCES["annual"], "年間一覧")
    flat = archive.checked_json(Path(os.environ["RP_FLAT"]), SOURCES["flat"])
    cards = archive.checked_json(Path(os.environ["RP_CARDS"]), SOURCES["cards"])
    manifest = archive.checked_json(year / "manifest.json", SOURCES["manifest"])
    targets = manifest["codes"]
    require(flat["year"] == 2026 and flat["version"] == 2 and flat["sha256"] == SOURCES["annual"]
            and len(flat["races"]) == 266 and len(set(flat["pending_ids"])) == 4
            and len(set(targets)) == len(targets) == 205 and manifest["inputs_sha256"] == SOURCES["inputs"],
            "登録対象数または版")
    entries, segments = {}, {}
    missing = Counter()
    for row in flat["races"]:
        code, relative = row["rid"], Path(row["path"])
        require(code not in entries and re.fullmatch(r"v[0-9]{4}\.json", relative.name)
                and relative.parts == ("work", "netkeiba", "records", code, relative.name), "重複または保存版")
        raw = archive.checked_json(records / code / relative.name, row["sha256"])
        entries[code], segments[code] = field_of(code, cards[code], row, raw)
        for number, cells in segments[code].items():
            for s in cells:
                if s["lap_s"] is None:
                    missing[code, number] += 1
    require(sum(map(len, entries.values())) == 3833 and sum(missing.values()) == 5
            and len(missing) == len({k[0] for k in missing}) == 2, "履歴の頭数または欠測")
    require(len(cards) == 270 and set(cards) == set(entries) | set(flat["pending_ids"])
            and set(targets) <= set(entries) and sum(len(entries[c]) for c in targets) == 2962, "対象集合")
    allowlist.check([*COLUMNS, "date"])
    bundle = archive.checked_pickle(year / "inputs.pkl", SOURCES["inputs"])
    require(list(bundle["cards"]) == targets, "対象順")
    for c in targets:
        field = bundle["cards"][c]["field"]
        require(list(field.columns) == manifest["input_fields"] and field.attrs["race"].date == c[:8]
                and manifest["races"][c]["before"] == c[:8]
                and [h.Entry(*v) for v in field[COLUMNS].itertuples(index=False, name=None)] == entries[c],
                "予測入力と履歴の対応")
    return entries, segments, targets


def reference(runners):
    """同着順位・相手との変化を生の区間から別式で求める。"""
    clocks, obs = {}, {}
    for n, cells in runners.items():
        laps = [s["lap_s"] for s in cells[:3]]
        clocks[n] = [round(10 * sum(laps[:k])) if None not in laps[:k] else None for k in range(1, 4)]
    opening = sorted(t[0] for t in clocks.values() if t[0] is not None)
    front = [t[1] for t in clocks.values() if t[1] is not None]
    for n, (t, u, v) in clocks.items():
        a = b = y = None
        if t is not None and len(opening) > 1:
            ranks = [i for i, value in enumerate(opening, 1) if value == t]
            a = 1 - 2 * (sum(ranks) / len(ranks) - 1) / (len(opening) - 1)
        if u is not None and len(front) > 1:
            choices = []
            for j, (_, other, _) in clocks.items():
                if j == n or other is None or max(u, other) - min(front) > 3:
                    continue
                lateral = abs(runners[n][1]["position"] - runners[j][1]["position"])
                if abs(u - other) <= 1 and lateral <= 2:
                    choices.append((abs(u - other), lateral, j))
            b = int(bool(choices))
            if b:
                j = sorted(choices)[0][-1]
                if v is not None and clocks[j][2] is not None:
                    gap = v - clocks[j][2]
                    lag = n if gap > 0 else j
                    before, after = [("内", "中", "外").index(s["zone"]) for s in runners[lag][1:3]]
                    direction = 1 if gap > 0 else -1
                    lost = (gap - u + clocks[j][1]) * direction
                    y = direction if abs(gap) >= 2 and lost >= 2 and after <= before else 0
        obs[n] = (a, b, y)
    return obs


def verify(entries, segments, targets, result, details):
    """全対象を前日で切断して毎回引き直す。出典・項目・重み・数値を照合する。"""
    by_race = {code: reference(runs) for code, runs in segments.items()}
    used = set()
    counts = Counter()
    for key in ('start', 'pressure', 'yield_score', 'horse_only', 'jockey_only', 'both', 'neither', 'races_with_history'):
        counts[key] = 0
    for c in targets:
        sources = [e for d in sorted(entries) if d[:8] < c[:8] for e in entries[d]]
        row, any_history = result[c], False
        require(row["code"] == c and row["nums"] == [r.number for r in entries[c]]
                and row["horses"] == [r.horse for r in entries[c]]
                and row["jockeys"] == [r.jockey for r in entries[c]], "出走馬")
        for i, current in enumerate(entries[c]):
            observed = []
            for k, (key, size, penalty) in enumerate((("start", "n_start", 2), ("pressure", "n_pressure", 2),
                                                       ("yield_score", "n_yield", 5))):
                values, ids = [], []
                for e in sources:
                    if k == 2:
                        if e.jockey != current.jockey or e.horse == current.horse:
                            continue
                    elif e.horse != current.horse:
                        continue
                    v = by_race[e.code][e.number][k]
                    if v is None:
                        continue
                    w = 0.5 ** ((e.surface != current.surface) + (abs(e.distance - current.distance) > 400))
                    values.append(w * v)
                    ids.append([e.code, e.number, w])
                    used.add((e.code, e.number))
                total = sum(item[2] for item in ids)
                audit = details[c][key][i]
                require(audit["used"] == ids and audit["n"] == len(ids) == row[size][i]
                        and audit["through"] == (ids[-1][0][:8] if ids else "")
                        and abs(total - audit["weight"]) <= 1e-10
                        and abs(sum(values) / (penalty + total) - row[key][i]) <= 1e-10, "前日までの再集計")
                observed.append(bool(ids))
                counts[key] += bool(ids)
            own, rider = any(observed[:2]), observed[2]
            counts[("neither", "horse_only", "jockey_only", "both")[int(own) + 2 * int(rider)]] += 1
            any_history |= own or rider
        counts["races_with_history"] += any_history
    return dict(source_races=len(entries), source_runs=sum(map(len, entries.values())),
                used_races=len({c for c, n in used}), used_runs=len(used), target_races=len(targets),
                target_runs=sum(len(entries[c]) for c in targets), **counts)


def save(path, obj):
    raw = (json.dumps(obj, allow_nan=False, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    with path.open("xb") as stream:
        stream.write(raw)
    return sha256(raw).hexdigest()


def generate(out, revision):
    check_version(revision)
    entries, segments, targets = inputs()
    result, details = h.history(entries, segments, targets)
    summary = verify(entries, segments, targets, result, details)
    check_version(revision)
    out.mkdir(parents=True, exist_ok=False)
    (out / "races").mkdir()
    files = {c: save(out / "races" / (c + ".json"), result[c]) for c in targets}
    index = dict(revision=revision, plan=h.PLAN, files=files, sources=SOURCES,
                 audit_sha256=save(out / "audit.json", details), summary=summary)
    digest = save(out / "index.json", index)
    print("history", digest, json.dumps(summary, allow_nan=False))
    return digest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--record", action="store_true")
    group.add_argument("--index-sha256")
    args = p.parse_args()
    require(Path.cwd().resolve() == ROOT and sys.flags.isolated and sys.dont_write_bytecode and __debug__,
            "提出版のルートで python -I -B")
    out = (Path(os.environ["RP_INPUT_DIR"]) / "history").resolve()
    require(not out.is_relative_to(ROOT), "個別履歴は制作機の提出ツリー外に限る")
    with TemporaryDirectory(prefix="rp-history-") as temp:
        stub = Path(temp) / "backend"
        stub.mkdir()
        (stub / "__init__.py").touch()
        shutil.copyfile(archive.__file__, stub / "config.py")
        os.environ["KEIBA_SOURCE"] = temp
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
        sys.addaudithook(archive.no_network)
        if args.record:
            generate(out, git("rev-parse", "HEAD"))
        else:
            index = archive.checked_json(out / "index.json", args.index_sha256)
            require(archive.digest(out / "audit.json") == index["audit_sha256"], "検算用履歴")
            for c, digest in index["files"].items():
                require(re.fullmatch("[0-9]{16}", c) and archive.digest(out / "races" / (c + ".json")) == digest,
                        "予測用履歴")
            require(generate(Path(temp) / "again", index["revision"]) == args.index_sha256, "履歴の再現不一致")


if __name__ == "__main__":
    main()
