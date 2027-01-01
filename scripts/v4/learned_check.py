"""移管研究の予測と照合。走行プロセスには発走前の入力と係数だけをロードする。"""
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from hashlib import sha256
from importlib import import_module
import multiprocessing as mp
import os
from pathlib import Path
import pickle
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from learned_env import sm, ce
import learned_data as data
import learned_model as model
import learned_run as run
from learned_sanity import SCRIPT as SANITY_SCRIPT
from learned_ledger import (HERE, TREE, K, SEEDS, child_frames, decode, digest, encoded, jobs, locked_bytes,
                            require, save_pickle, trial_name)
import numpy as np
import pandas as pd


# 登録に指定された #62 の凍結済み対照。結果表は読み込まない。
CONTROL = {
    42: "76e0c8d622f6eb29b08b911a29f83867c8c2579fc939cb6070c47ec6bfd188cd",
    43: "deb6db566cfd095a3a51e825ee13fdf4c55b432fb7ebb01f2c4ee718c26bef22",
    44: "f7c56d4a62f625e61d6ac41d3a43a6f419fb74f36ebd3025c5328feb4bd2d955",
    45: "c042f4234febff96ec05560c651057ea310549cbac041058c2d0a4bdf931cab5",
}
_ACTIVE = None


def activate(book, action):
    global _ACTIVE
    _ACTIVE = book, action


def _book(out):
    require(_ACTIVE is not None and _ACTIVE[0].out == out, "CLI で固定を確認した保存先に限る")
    return _ACTIVE[0]


def load_trial(out, code, seed, arm):
    """Q・独立再計算用。段階1の計算と監査中は下半期の条件付き以外を開かない。"""
    book = _book(out)
    name = trial_name(code, seed, arm)
    if _ACTIVE[1] in ("stage1", "audit1"):
        require(name.startswith("conditional/"), "段階1での通しの参照")
    record = book.unpickle(name)
    if arm == "conditional":
        _verify_condition_identity(record, book, code, seed)
    else:
        require((record["code"], record["seed"], record["arm"]) == (code, seed, arm), "走行と保存名")
    return record


def load_models(out):
    return _book(out).unpickle("models.pkl")


def read_json(out, name):
    return _book(out).json(name)


def tests():
    """学習物と観測を渡さず、提出版の全研究用テストを新しいプロセスで実行する。"""
    cmd = ["-I", "-B", "-X", "utf8", "-m", "unittest", "discover",
           "-s", "scripts/v4", "-p", "test_learned_*.py"]
    child = subprocess.run([sys.executable, *cmd], cwd=TREE, stdin=subprocess.DEVNULL, capture_output=True,
                           env={k: v for k, v in os.environ.items() if k not in ("LS_ROOT", "LS_OUT")})
    # 例外メッセージ、データの repr、パスを検査記録に含めない。skip も認めない。
    lines = child.stderr.decode("utf-8", errors="replace").splitlines()
    counts = [int(m[1]) for line in lines if (m := re.fullmatch(r"Ran (\d+) tests? in .+", line))]
    if child.returncode != 0 or len(counts) != 1 or counts[0] <= 0 or lines[-1] != "OK":
        error = RuntimeError("人工検査の失敗または未実施")
        error.source_frames = child_frames("\n".join(lines))
        raise error
    return dict(argv=cmd, cases=counts[0], modules=sorted(p.name for p in HERE.glob("test_learned_*.py")))


def inputs_record(manifest):
    # 凍結目録の時点と識別子を保管。馬の一覧自体は入力原本を参照する。
    fields = ("before", "model_before", "clock_before", "B2_before", "pace_expected_before",
              "calibration_through", "policy_through", "input_fields", "ids_sha256")
    races = {c: {k: meta[k] for k in ("before", "policy_before", "p2_before", "prior_through",
                                        "identity_sha256", "distance", "source", "nums")}
             for c, meta in manifest["races"].items()}
    return dict(cutoffs={k: manifest[k] for k in fields}, races=races,
                inputs=data.INPUTS_SHA, manifest=data.MANIFEST_SHA, flat=data.FLAT_SHA,
                schema=data.SCHEMA_SHA, jv=data.JV_SHA, control={str(k): v for k, v in CONTROL.items()},
                train_through=max(c[:8] for c in races if c[:8] < data.HALF),
                first_forecast=min(c[:8] for c in races if c[:8] >= data.HALF))


def _guard_open(path, mode, allowed, source):
    if isinstance(path, int):
        return
    file = Path(os.fsdecode(path)).resolve()
    # #58 の courses._alignments が読むコース線形だけを app 内の例外にする。
    # 実績・表示データの読込や追記・更新モードは認めない。
    if mode in ("x", "xb") and file.parent == allowed and file.suffix == ".pkl":
        return
    if mode in ("r", "rb", "rt") and (file == TREE / "app/alignmentData.ts"
                                     or any(file.is_relative_to(p) for p in source)
                                     or file == Path(os.devnull).resolve()):
        return
    raise PermissionError("通しの走行中に許可されていないファイルを要求")


def _init_worker(input_path, model_path, model_sha, directory):
    # spawn のため、上半期の教師も親プロセスの観測表も継承されない。
    global _BUNDLE, _MODELS, _DEST
    for k in ("LS_ROOT", "LS_OUT", "KEIBA_SOURCE", "V4_C_OUT"):
        os.environ.pop(k, None)
    _BUNDLE = pickle.loads(locked_bytes(input_path, data.INPUTS_SHA))
    _MODELS = pickle.loads(locked_bytes(model_path, model_sha))
    _DEST = directory
    sm.om._W = _BUNDLE["widths"]
    for code, card in _BUNDLE["cards"].items():
        card["field"] = data.field_for(card, code)
    source = (Path(sys.prefix).resolve(), Path(sys.base_prefix).resolve(), TREE / "scripts")

    def hook(event, args):
        if event == "open":
            _guard_open(args[0], args[1], directory, source)
        elif event in ("socket.connect", "subprocess.Popen", "os.system"):
            raise PermissionError("走行中の外部呼び出し")

    sys.addaudithook(hook)


def _sample(code):
    sample = run.check_sample(_BUNDLE, code, _MODELS)
    sample["replay"] = {}
    for arm in ("A", "B", "C"):
        record = run.simulate(_BUNDLE, code, _MODELS, 42, arm)
        reps = record["representatives"].ravel()
        k = int(reps[reps >= 0][0])
        for index in (0, k):
            trace = run.replay(_BUNDLE, _MODELS, record, index)
            require(trace and [s["second"] for s in trace] == list(range(len(trace)))
                    and set(trace[0]["horses"]) == set(record["res"]["nums"]), "試行の再生")
        sample["replay"][arm] = 2
    return sample


def _worker(job):
    code, seed, arm = job
    record = run.simulate(_BUNDLE, code, _MODELS, seed, arm)
    name = trial_name(*job)
    return name, save_pickle(_DEST / Path(name).name, record)


def _workers():
    memory = import_module("production_memory")
    require(Path(memory.__file__).resolve() == HERE.parent / "production_memory.py", "メモリ検査の読み込み元")
    return 8 if memory.has_headroom() else 1


def generate_runs(root, book, phase):
    require(phase in ("fit", "run") and run.K == K and run.SEEDS == SEEDS, "本数・系列")
    directory = book.out / ("train" if phase == "fit" else "run")
    directory.mkdir()
    args = (root / data.SOURCE / "inputs.pkl", book.out / "models.pkl", book.files["models.pkl"], directory)
    tasks = jobs(book.train, book.run, phase)
    with ProcessPoolExecutor(max_workers=_workers(), mp_context=mp.get_context("spawn"),
                             initializer=_init_worker, initargs=args) as pool:
        sample = pool.submit(_sample, book.train[0]).result() if phase == "fit" else None
        files = dict(pool.map(_worker, tasks, chunksize=1))
    require(set(files) == {trial_name(*job) for job in tasks} and len(files) == len(tasks), "走行数")
    return files, sample


def _check_roster(record, bundle, code, seed, arm):
    card = bundle["cards"][code]
    f = card["field"]
    res = record["res"]
    require((record["code"], record["seed"], record["arm"]) == (code, seed, arm)
            and res["K"] == K and res["race"].equals(f.attrs["race"])
            and res["D"] == f.attrs["race"].distance and res["nums"].tolist() == f.UMABAN.tolist()
            and res["horses"] == f.horse.astype(str).tolist()
            and res["jockeys"] == f.jockey.astype(str).tolist(), "走行と発走前カードの対応")
    for key in ("cuts", "scale", "std600"):
        run._equal(record[key], card[key], key)
    run.verify_record(record)


def verify_runs(root, book, phase, bundle, files):
    """出力から識別子と軌跡を再構成。整合検査に必要な配列だけを全期間保持する。"""
    upper = phase == "fit"
    keep = ("code", "seed", "arm", "times", "target", "brake_m", "outside_m", "parts", "ranges", "start_key")
    records = {}
    for seed in ((42,) if upper else SEEDS):
        controls = {}
        for code in (book.train if upper else book.run):
            pair = records[code if upper else (code, seed)] = {}
            for arm in (("B", "C") if upper else ("A", "B", "C")):
                name = trial_name(code, seed, arm)
                record = pickle.loads(locked_bytes(book.out / name, files[name]))
                _check_roster(record, bundle, code, seed, arm)
                if arm == "A":
                    controls[code] = record
                else:
                    pair[arm] = {k: record[k] for k in keep}
        if not upper:
            ref = root / "work/locality/data" / f"year-intent-control-{seed}.pkl"
            reference = pickle.loads(locked_bytes(ref, CONTROL[seed]))
            require(set(reference) == set(bundle["cards"]), "既存対照の年間対象")
            run.verify_control(controls, reference)
            del reference, controls
    require(len(records) == (111 if upper else 94 * 4), "整合の件数")
    return run.check_training(records)


def _condition_identity(record, code, seed, nums, horses, starts):
    """両方式に共通の次区間のキー。教師が欠けても始点の観測があれば残す。"""
    require(starts.ndim == 2 and starts.shape[1] == len(nums) == len(horses)
            and starts.dtype == bool and starts.any(), "条件付きの馬と始点")
    rows = [[code, seed, nums[i], horses[i], 200 * (int(j) + 2)] for j, i in zip(*np.nonzero(starts), strict=True)]
    row_sha = sha256(encoded(rows)).hexdigest()
    hashes = {}
    for arm in ("B", "C"):
        x = record[arm]
        require(x.shape == (K, *starts.shape) and x.dtype == np.float64 and np.isnan(x[:, ~starts]).all()
                and np.isfinite(x[:, starts]).all() and (x[:, starts] > 0).all(), "条件付きの標本と共通行")
        digest_value = sha256(encoded([code, seed, arm, row_sha]))
        digest_value.update(np.asarray(x, dtype="<f8").tobytes(order="C"))
        hashes[arm] = digest_value.hexdigest()
    return dict(code=code, seed=seed, arms=["B", "C"], nums=nums, horses=horses,
                rows_sha256=row_sha, sha256=hashes)


def _verify_condition_identity(record, book, code, seed):
    """ファイルの SHA-256 に加え、内容を指定キー・固定した発走前目録と照合する。"""
    meta = book.json("inputs.json")["races"][code]
    identity = record["identity"]
    nums, horses = identity["nums"], identity["horses"]
    rank = record["rank"]
    require(type(identity["seed"]) is int and all(type(num) is int for num in nums)
            and meta["before"] == code[:8] and nums == meta["nums"]
            and data._ids(nums, horses) == meta["identity_sha256"]
            and rank.shape == (meta["distance"] // 200 - 1, len(nums)) and not np.isinf(rank).any(),
            "条件付きの発走前目録と馬順")
    expected = _condition_identity(record, code, seed, nums, horses, np.isfinite(rank))
    require(identity == expected, "条件付きの競走・系列・方式・次区間の対応または標本の改変")


def _check_condition(record, obs, bundle, code, seed, models, common_keys):
    """標識までの観測と時点・系列・相手・標本の対応を全件検査。次の教師に触れない。"""
    lap = obs["lap"]
    m, n = lap.shape
    known = np.isfinite(lap[:-1]).cumprod(axis=0).astype(bool)
    tick = np.cumsum(np.rint(lap[:-1] * 10), axis=0)
    earlier = tick[:, None, :] < tick[:, :, None]
    nearest = np.where(earlier, tick[:, None, :], -1).max(axis=2)
    peers = earlier & (tick[:, None, :] == nearest[:, :, None])
    rank = record["rank"]
    require(rank.shape == known.shape and np.array_equal(np.isnan(rank), ~known)
            and np.array_equal(rank[known], (1 + earlier.sum(2))[known])
            and np.array_equal(record["rivals"], peers)
            and np.array_equal(record["affected"], np.broadcast_to((~known).any(1)[:, None], known.shape)),
            "観測済み始点・同時通過群")
    prep = model.prepare(bundle, code)
    draws = model.draws(bundle, code, prep, seed)
    f = prep["field"]
    require(prep["code"] == code and f.RACE_CODE.eq(code).all() and f.attrs["race"].date == code[:8]
            and f.attrs["race"].distance == m * 200 and f.equals(bundle["cards"][code]["field"])
            and models["B"]["columns"] == models["C"]["columns"][:-2] == model.COMMON
            and models["C"]["columns"][-2:] == model.RIVAL, "条件付きの入力・共通列")
    require(run._start_key(code, seed, prep, draws) == common_keys["B"] == common_keys["C"],
            "条件付きと両通しの共通抽選")
    nums = f.UMABAN.astype(int).tolist()
    horses = f.horse.astype(str).tolist()
    identity = _condition_identity(record, code, seed, nums, horses, known)
    # 各行に同じ初期の抽選表を当て、通しと共通の predict_at でも復元する。
    times = np.full((K, m, n), np.inf)
    times[:, :-1] = np.where(known, tick / 10, np.inf)
    k, j, i = np.nonzero(np.broadcast_to(known, (K, m - 1, n)))
    for arm in ("B", "C"):
        a = record[arm]
        check = model.predict_at(prep, models, arm, times, draws["noise"], k, j, i)
        require(np.allclose(a[k, j, i], check["target"], rtol=0, atol=1e-10)
                and np.array_equal(check["rank"], rank[j, i])
                and np.array_equal(check["rivals"], peers[j, i]), "条件付きと通しの同一抽選・観測")
        for name in ("outside", "clipped"):
            require(int(check[name].sum()) == K * record["ranges"][arm][name], "条件付きの件数")
    return identity


def conditions(book, bundle, obs):
    models = load_models(book.out)
    files = {}
    (book.out / "conditional").mkdir()
    for code, seed, arm in jobs(book.train, book.run, "conditional"):
        rec = model.conditional(bundle, code, dict(lap=obs[code]["lap"]), models, seed)
        keys = {a: load_trial(book.out, code, seed, a)["start_key"] for a in ("B", "C")}
        rec["identity"] = _check_condition(rec, obs[code], bundle, code, seed, models, keys)
        _verify_condition_identity(rec, book, code, seed)
        name = trial_name(code, seed, arm)
        files[name] = save_pickle(book.out / name, rec)
    return files


def _add(counts, item):
    require(set(counts) == set(item) and all(type(v) is int and v >= 0 for v in item.values()),
            "範囲外と打ち切りの集計")
    for key in counts:
        counts[key] += item[key]


def ranges(book, files):
    counts = {phase: {a: dict(outside=0, clipped=0) for a in ("B", "C")}
              for phase in ("fit", "train", "run", "conditional")}
    for arm, entry in load_models(book.out).items():
        _add(counts["fit"][arm], entry["ranges"])
    for phase, name in (("fit", "train"), ("run", "run"), ("conditional", "conditional")):
        for job in jobs(book.train, book.run, phase):
            arm = job[2]
            if arm == "A":
                continue
            path = trial_name(*job)
            if arm == "conditional":
                rec = pickle.loads(locked_bytes(book.out / path, files[path]))
                _verify_condition_identity(rec, book, job[0], job[1])
                for a in ("B", "C"):
                    _add(counts[name][a], rec["ranges"][a])
            else:
                _add(counts[name][arm], book.unpickle(path)["ranges"])
    return counts


def sanity_values(raw, name):
    result = decode(raw)
    fields = dict(races=94, horses=1338, nan_rows=0, negative_gap=0)
    require(result["name"] == name and all(type(result[k]) is int and result[k] == v for k, v in fields.items()),
            "sanity の対象数または異常")
    return {k: result[k] for k in fields}


def _sanity_inputs(book, task, name, seed, arm):
    frames, dist = [], {}
    for code in book.run:
        record = load_trial(book.out, code, seed, arm)
        r = record["res"]
        frames.append(sm.per_horse(r))
        k80 = int(np.ceil(.8 * len(r["nums"]))) - 1
        lengths = {c: float(np.median(ce.l80_lengths(r["gap"][p], c, k80)))
                   for c, p in sm.corner_of(r).items()}
        dist[code] = dict(nums=r["nums"], summary=sm.dist_summary(r, record["h"]), P=r["P"], gl80=lengths)
    frame = pd.concat(frames, ignore_index=True)
    require(len(frame) == 1338 and not frame.duplicated(["RACE_CODE", "UMABAN"]).any()
            and set(frame.RACE_CODE) == set(book.run), "sanity の対象")
    frame.to_pickle(task / f"{name}.pkl", protocol=5)
    pd.to_pickle(dist, task / f"{name}_dist.pkl", protocol=5)


def _sanity_tree(base):
    """check の起動検査と本番で同じ最小構成を使う。設定や既存の出力を複製しない。"""
    task = base / "outputs/v4/c"
    task.mkdir(parents=True)
    # #58 の diagnose_margins が import 時に読むモデル資料だけを同版から追加する。
    report = TREE / "models/pace/report.json"
    for p in [*(TREE / "scripts").rglob("*.py"), report]:
        require(p.resolve(strict=True) == p, "sanity の複製元が提出版の外")
        expected = digest(p)
        dest = base / p.relative_to(TREE)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dest)
        require(expected == digest(dest), "sanity の実行元")
    return task


def _sanity_job(base, args):
    argv = ["-I", "-B", "-X", "utf8", SANITY_SCRIPT, "sanity", *args]
    # OS・ライブラリの起動に使う値に限定し、研究の場所と外部 DB の設定を渡さない。
    allowed = {"PATH", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "TMPDIR",
               "USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOME", "LANG", "LC_ALL"}
    env = {k: v for k, v in os.environ.items() if k.upper() in allowed}
    child = subprocess.run([sys.executable, *argv], cwd=base, env=env, stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    if child.returncode != 0:
        error = RuntimeError("sanity の実行失敗")
        error.source_frames = child_frames(child.stderr.decode("utf-8", errors="replace"))
        raise error
    return argv


def sanity(root, book, races, runs):
    """隔離した同版のスクリプトだけで12群を検査。付随する成績は返さず一時領域と共に破棄。"""
    with TemporaryDirectory(dir=book.out.parent, prefix="sanity-") as tmp:
        base = Path(tmp).resolve()
        task = _sanity_tree(base)
        shared = task.parent
        schema = root / data.JV_DIR / "schema.json"
        (shared / "schema.json").write_bytes(locked_bytes(schema, data.SCHEMA_SHA))
        races[(races.date < "20250601") | races.index.isin(book.run)].to_pickle(shared / "races.pkl", protocol=5)
        runs[runs.RACE_CODE.isin(book.run)].to_pickle(shared / "runs.pkl", protocol=5)
        names = []
        for seed in SEEDS:
            for arm in ("A", "B", "C"):
                name = f"ls_{arm}_{seed}"
                _sanity_inputs(book, task, name, seed, arm)
                names.append(name)

        def execute(name):
            argv = _sanity_job(base, ["--name", name])
            report = (task / f"sanity_{name}.json").read_bytes()
            return dict(argv=argv, **sanity_values(report, name))

        with ThreadPoolExecutor(max_workers=min(2, _workers())) as pool:
            output = dict(zip(names, pool.map(execute, names), strict=True))
        require(len(output) == 12, "sanity の方式・系列")
        return output



def same(a, b):
    """全試行の列順・離散値は完全一致、連続値は絶対差 1e-10。欠測の位置も比較。"""
    require(type(a) is type(b), "再現時の型")
    if isinstance(a, dict):
        require(a.keys() == b.keys(), "再現時の項目・行")
        for key in a:
            same(a[key], b[key])
    elif isinstance(a, (tuple, list)):
        require(len(a) == len(b), "再現時の行数")
        for x, y in zip(a, b, strict=True):
            same(x, y)
    elif isinstance(a, np.ndarray):
        require(a.dtype == b.dtype and a.shape == b.shape, "再現時の配列型・形")
        if a.dtype.kind == "f":
            require(not np.isinf(a).any() and not np.isinf(b).any()
                    and np.allclose(a, b, rtol=0, atol=1e-10, equal_nan=True), "再現時の標本値")
        else:
            require(np.array_equal(a, b), "再現時の離散列")
    elif isinstance(a, pd.Series):
        require(a.equals(b) and a.name == b.name, "再現時の発走前条件")
    elif isinstance(a, (float, np.floating)):
        require(abs(a - b) <= 1e-10, "再現時の数値")
    else:
        require(a == b, "再現時の離散値")


def compare_books(previous, fresh):
    """版と個別ファイルの指紋は両側で既に検査。シリアライズ形式に依存せず全内容を比較。"""
    require(previous.files.keys() == fresh.files.keys()
            and tuple(previous.locks) == tuple(fresh.locks) and "audit2" in fresh.locks, "再現対象")
    for name in sorted(previous.files):
        if name.endswith(".pkl"):
            left, right = previous.unpickle(name), fresh.unpickle(name)
            if name.startswith("conditional/"):
                # 標本の指紋は各固定版の中で照合。再現時の連続値には登録通りの許容差を使う。
                code, seed = Path(name).stem.split("-")
                for book, record in ((previous, left), (fresh, right)):
                    _verify_condition_identity(record, book, code, int(seed))
                    del record["identity"]["sha256"]
            same(left, right)
        elif name.endswith(".json"):
            same(previous.json(name), fresh.json(name))
        else:
            require(name == "report.md" and previous.read(name) == fresh.read(name), "再現時の報告書")
