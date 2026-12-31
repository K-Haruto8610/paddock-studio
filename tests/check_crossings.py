"""事前登録の架空6頭。基準と提出版を別々に展開し、同じ検査で全試行を照合する。"""
import argparse
from base64 import b64encode
from hashlib import sha256
from importlib import import_module
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
from unittest.mock import patch
from zipfile import ZipFile

BASE = "12be83ad02bbfaf3c3ba9fcaef22ed37e6d41bf3"
PLAN = "f4923194e3c746e404afa18b792db8aded88235f"
MODEL = "models/regime/regime-model.json"
INPUTS = ("app/alignmentData.ts", "app/courseData.ts", "models/pace/report.json", MODEL,
          "tests/check_interaction.py", "tests/test_interaction.py")
CASES = [(d, v, mode) for d in (1600, 1700) for v in ("base", "sustain") for mode in ("plain", "regime")]


def run_case(distance, variant, mode):
    import numpy as np
    import pandas as pd
    # 各版のアーカイブ内の合成入力を実行時に読み、終了時に出どころを照合する。
    inputs = import_module("test_interaction")
    CODE, WIDTHS, fixture = inputs.CODE, inputs.WIDTHS, inputs.fixture
    regime_card, regime_trials, sm = inputs.regime_card, inputs.regime_trials, inputs.sm

    sim, field = fixture(distance)
    if distance == 1600:
        field.attrs["race"]["venue"] = 5
        field.attrs["race"]["track"] = 11
        for table in (sim.tmpl, sim.pace.norms[0]):
            table[5, 11, distance] = table.pop((1, 10, distance))
    if variant == "sustain":
        sim.dynamics = variant
    if Path(sm.__file__).resolve() != Path("scripts/v4/simulator.py").resolve():
        raise RuntimeError("別の版の simulator を読み込みました")

    # 本体に検査専用の引数を設けず、丸め前の通過記録と各秒の走行を読み取る。
    simulate, step = sm.Sim.simulate.__code__, sm.Motion.step.__code__
    record, steps = {}, []

    def observe(frame, event, result):
        if frame.f_code is simulate:
            values = frame.f_locals
            if event == "call":
                if record:
                    raise RuntimeError("1条件につき1回だけ走行します")
                record["rng_start"] = values["rng"].bit_generator.state
            elif event == "return" and result is not None:
                record["rng_end"] = values["rng"].bit_generator.state
                record["result"] = result
                for key in ("posts", "clocks", "lateral"):
                    record[key] = values[key]
                if mode == "regime":
                    draw = values["regime"]
                    record.update(ids=draw.ids, prob=draw.prob)
        elif frame.f_code is step and event == "return" and result is not None:
            motion = frame.f_locals["self"]
            steps.append((motion.x.copy(), motion.lane.copy(), result["outside"].copy()))

    with patch.object(sm.om, "widths", return_value=WIDTHS):
        sys.setprofile(observe)
        try:
            if mode == "plain":
                sim.simulate(CODE, K=64, field=field, rng=np.random.default_rng(42))
            else:
                end = sm.lead_marks(distance)[2]
                history = pd.DataFrame(dict(date="20240101", distance=distance, surface=0, venue=1,
                                            early3=np.linspace(end / 17. - 1., end / 17. + 2., 101)))
                with patch.object(pd, "read_pickle", return_value=history):
                    forecast, data = regime_card.regimes(sim, CODE, field, MODEL, K=64, seed=42,
                                                         names={str(n): str(n) for n in field.UMABAN})
                regime_trials.validate(data)
                record.update(forecast=forecast, trials=data)
        finally:
            sys.setprofile(None)
        r = record["result"]
        record["summary"] = sm.dist_summary(r, sim.h)
        record["display"] = sm.race_json(r, h=sim.h, scale=sim.pace_scale(r["race"]))
    if (r["code"] != CODE or r["K"] != 64 or list(r["nums"]) != list(range(1, 7))
            or record["clocks"].shape != (len(record["posts"]), 64, 6)
            or record["lateral"].shape != record["clocks"].shape
            or not np.isfinite(record["clocks"]).all() or not steps or not (steps[-1][0] == distance).all()):
        raise RuntimeError("競走・試行・通過記録が不完全です")
    record["finish"] = np.argsort(r["T"], axis=1, kind="stable")
    record["corners"] = {c: np.argsort(r["gap"][key], axis=1, kind="stable")
                         for c, key in sm.corner_of(r).items()}
    record["distance"] = distance + r["motion"]["outside"]
    record["x"], record["lane"], record["outside"] = map(np.stack, zip(*steps))

    def encode(value):
        if isinstance(value, np.ndarray) and not value.dtype.hasobject:
            return [value.dtype.str, value.shape, b64encode(value.tobytes()).decode("ascii")]
        if isinstance(value, pd.Series):
            return [value.name, value.to_dict()]
        if isinstance(value, np.generic):
            return value.item()
        raise TypeError(type(value))

    return json.dumps(record, default=encode, allow_nan=False, separators=(",", ":")).encode()


def check_sources(tracked):
    """一時展開した実装・入力とPython環境以外からの読み込みを拒否する。"""
    root = Path.cwd().resolve()
    env = (Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve())
    local = set()
    for module in tuple(sys.modules.values()):
        name = getattr(module, "__file__", None)
        if not name or name.startswith("<"):
            continue
        path = Path(name).resolve()
        if path == Path(__file__).resolve():
            continue
        if path.is_relative_to(root):
            # PyTorch の仮想モジュールは存在しない相対パスを返す。
            if (module.__name__, name) in {("torch.ops", "_ops.py"), ("torch.classes", "_classes.py")} and not path.exists():
                continue
            rel = path.relative_to(root).as_posix()
            if rel not in tracked:
                raise RuntimeError(f"展開した版にないモジュール {rel}")
            local.add(rel)
        elif not any(path.is_relative_to(prefix) for prefix in env):
            raise RuntimeError(f"実行環境外のモジュール {path}")
    required = {"tests/check_interaction.py", "tests/test_interaction.py", "scripts/v4/simulator.py",
                "scripts/v4/regime_card.py", "scripts/v4/regime_trials.py", "scripts/v4/regime_replay.py"}
    if "scripts/v4/crossings.py" in tracked:
        required.add("scripts/v4/crossings.py")
    if required - local:
        raise RuntimeError(f"読み込み漏れ {sorted(required - local)}")
    print("一時展開から読み込んだモジュール数", len(local))


def collect(directory):
    tracked = {p.as_posix() for d in ("tests", "scripts") for p in Path(d).rglob("*.py")}
    sys.path.insert(0, "tests")
    from check_interaction import NoDatabase, no_network
    sys.addaudithook(no_network)
    os.environ["KEIBA_SOURCE"] = str(Path("tests").resolve())
    config = ModuleType("backend.config")
    config.settings = NoDatabase()
    sys.modules["backend.config"] = config
    for case in CASES:
        name = "-".join(map(str, case)) + ".json"
        (directory / name).write_bytes(run_case(*case))
    check_sources(tracked)


def compare(out):
    if Path.cwd().resolve() != Path(__file__).resolve().parents[1]:
        raise RuntimeError("提出版のルートで実行してください")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    subprocess.run(["git", "merge-base", "--is-ancestor", PLAN, head], check=True)
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], check=True)
    subprocess.run(["git", "diff", "--quiet", BASE, head, "--", *INPUTS], check=True)
    subprocess.run(["git", "diff", "--quiet", PLAN, head, "--", "docs/crossings-prereg.md"], check=True)
    for name, version in (("before", BASE), ("after", head)):
        dest = out / name
        dest.mkdir()
        source = subprocess.check_output(["git", "archive", "--format=zip", version, "scripts", *INPUTS])
        with TemporaryDirectory() as tmp:
            with ZipFile(BytesIO(source)) as archive:
                archive.extractall(tmp)
            subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(Path(__file__).resolve()),
                            "--collect", str(dest)], cwd=tmp, check=True)
        print(name, version)
    for case in CASES:
        name = "-".join(map(str, case)) + ".json"
        a, b = ((out / key / name).read_bytes() for key in ("before", "after"))
        if not a or a != b:
            left, right = json.loads(a), json.loads(b)
            diff = [k for k in left.keys() | right.keys() if left.get(k) != right.get(k)]
            raise RuntimeError(f"{name} の記録が不一致 {diff} {sha256(a).hexdigest()} != {sha256(b).hexdigest()}")
        print(name, "64本 6頭", sha256(a).hexdigest())
    print("全8条件 計512本 3,072頭分 一致")


if __name__ == "__main__":
    if not sys.flags.isolated:
        raise SystemExit("python -I -B tests/check_crossings.py で実行してください")
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--save", type=Path, help="照合する両版の結果を保存する新規ディレクトリ")
    group.add_argument("--collect", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.collect:
        collect(args.collect)
    elif args.save:
        args.save.mkdir()
        compare(args.save.resolve())
    else:
        with TemporaryDirectory() as folder:
            compare(Path(folder).resolve())
