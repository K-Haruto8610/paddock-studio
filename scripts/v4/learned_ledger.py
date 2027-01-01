"""移管研究の一方向の固定記録。入出力・版が変わった場合は新しい場所でやり直す。"""
import ast
from hashlib import file_digest, sha256
from importlib.metadata import version
import json
import math
import os
from pathlib import Path
import pickle
import re
import subprocess
import sys
import traceback

HERE = Path(__file__).resolve().parent
TREE = HERE.parents[1]
BASE = "9070e0760e4038349acede201d8aea2e5612203a"
PLAN = "02506b7115fa4ea1edb6b9335755f7a9fb23011c"
PREREG = "docs/learned-transfer-prereg.md"
REPORT = "docs/learned-transfer.md"
CLI = ["-I", "-B", "-X", "utf8", "scripts/v4/learned_transfer.py"]
SEEDS = (42, 43, 44, 45)
K = 128
# 中間の model, run, conditional も書き直せない。CLI から単独では開始できない。
STEPS = {
    "check": ("inputs.json", "checks.json"),
    "model": ("models.pkl",),
    "fit": ("train-consistency.json", "sample.json"),
    "run": ("run-consistency.json",),
    "conditional": ("ranges.json",),
    "generate": ("sanity.json",),
    "stage1": ("race1.json", "stage1.json"),
    "audit1": ("audit1.json",),
    "stage2": ("race2.json", "stage2.json"),
    "audit2": ("audit2.json", "report.md"),
}
COMMAND = dict.fromkeys(STEPS)
for step in STEPS:
    COMMAND[step] = {"model": "fit", "run": "generate", "conditional": "generate"}.get(step, step)
ACTIONS = tuple(dict.fromkeys(COMMAND.values()))
HASH = re.compile("[0-9a-f]{64}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def child_frames(text):
    """子や unittest の traceback 本文のうち提出コードの場所だけを残す。"""
    return [(Path(name).name, int(line)) for name, line in re.findall(r'File "([^"]+)", line (\d+)', text)]


def problem(exc):
    frames = [(Path(f.filename).name, f.lineno) for f in traceback.extract_tb(exc.__traceback__)]
    if exc.__cause__ is not None:
        frames.extend(child_frames(str(exc.__cause__)))
    frames.extend(getattr(exc, "source_frames", []))
    trace = []
    for name, line in frames:
        if not re.fullmatch(r"(?:(?:test_)?learned_[a-z0-9_]+|c_eval|simulator|recalibration_base)\.py", name):
            continue
        path = HERE / name
        if not path.is_file():
            continue
        row = dict(module=name, line=line)
        # エラー値を文字列から取り除く方式は用いない。提出コードの静的な検査名だけを読む。
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not getattr(node, "lineno", 0) <= line <= (getattr(node, "end_lineno", None) or 0):
                continue
            if isinstance(node, ast.FunctionDef):
                row["function"] = node.name
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id in ("require", "match", "ValueError", "RuntimeError", "PermissionError")
                    and node.args and isinstance(node.args[-1], ast.Constant)
                    and isinstance(node.args[-1].value, str)):
                label = node.args[-1].value
                if not re.search(r"[/\\]|\d{8}", label):
                    row["check"] = label
        trace.append(row)
    return dict(kind=type(exc).__name__, trace=trace)


def git(*args):
    p = subprocess.run(["git", "--no-optional-locks", *args], cwd=TREE,
                       stdin=subprocess.DEVNULL, capture_output=True, check=True)
    return p.stdout.decode("utf-8").rstrip("\r\n")


def source():
    """#58 に登録と新規研究コード、集計報告を加えただけの Git 作業場所に限る。"""
    head = git("rev-parse", "--verify", "HEAD")
    require(Path(git("rev-parse", "--show-toplevel")).resolve() == TREE
            and git("rev-parse", PLAN + "^") == BASE
            and git("diff", "--name-status", BASE, PLAN) == "A\t" + PREREG
            and git("rev-parse", head + ":" + PREREG) == "3722b89893fa00438c7c610041d220f38717a994",
            "事前登録版")
    git("merge-base", "--is-ancestor", PLAN, head)
    diff = git("diff", "--no-renames", "--name-status", PLAN, head).splitlines()
    require(diff and all(d == "A\t" + REPORT or re.fullmatch(
        r"A\tscripts/v4/(?:test_)?learned_[a-z0-9_]+\.py", d) for d in diff), "研究以外の変更")
    require(not git("status", "--porcelain", "--untracked-files=all"), "未固定の作業差分")
    modules = {d.split("\t")[1] for d in diff if d.endswith(".py")}
    required = {"learned_" + n for n in ("env", "data", "model", "motion", "run", "check", "ledger", "sanity",
                                          "transfer", "score", "report", "independent")}
    tests = {"test_learned_" + n for n in ("model", "run", "transfer", "score", "report", "independent", "tables")}
    require({"scripts/v4/" + n + ".py" for n in required | tests} <= modules, "実装または検査不足")
    # Git 管理外の、同じ名前の Python モジュールが先に解決されるのを拒む。
    local = git("ls-files", "-z", "--", "scripts", "models").split("\0")
    tracked = set(local)
    for p in (TREE / "scripts").rglob("*.py"):
        require(p.relative_to(TREE).as_posix() in tracked and p.resolve() == p, "提出外のモジュール")
    alignment = "app/alignmentData.ts"
    require((TREE / alignment).resolve(strict=True) == TREE / alignment
            and git("rev-parse", head + ":" + alignment) == git("rev-parse", BASE + ":" + alignment),
            "コース線形の由来")
    return dict(head=head, plan=PLAN, base=BASE, prereg=git("rev-parse", PLAN + ":" + PREREG),
                alignment=git("rev-parse", head + ":" + alignment),
                scripts=git("rev-parse", head + ":scripts"), models=git("rev-parse", head + ":models"),
                requirements=git("rev-parse", head + ":requirements.txt"))


def environment():
    require(sys.version_info[:2] == (3, 14) and sys.flags.isolated and sys.flags.dont_write_bytecode
            and sys.flags.utf8_mode and not sys.flags.optimize, "Python 3.14 -I -B -X utf8")
    # 研究で読み込むライブラリに限定。画像・PDF・動画環境を検査の前提にしない。
    needed = {"numpy", "pandas", "scipy", "lightgbm", "scikit-learn", "pyro-ppl", "PyMySQL"}
    packages = {}
    for line in (TREE / "requirements.txt").read_text(encoding="utf-8").splitlines():
        entry = line.split("#", 1)[0].strip()
        if entry:
            name, pin = entry.split("==")
            if name not in needed:
                continue
            packages[name] = version(name)
            require(packages[name] == pin, "固定パッケージ " + name)
    require(set(packages) == needed, "版の指定漏れ")
    packages["torch"] = version("torch")
    require(packages["torch"].split("+")[0] == "2.15.0", "torch の版")
    config = {name: os.environ[name] for name in ("CUDA_VISIBLE_DEVICES", "OMP_NUM_THREADS",
                                                "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS")}
    require(config.pop("CUDA_VISIBLE_DEVICES") == "-1" and set(config.values()) == {"1"}, "CPU・スレッド")
    return dict(python=sys.version, platform=sys.platform, packages=packages, device="cpu",
                threads=config, K=K, seeds=list(SEEDS), streams=[1, 2, 3], dtype="float64")


def digest(path):
    with path.open("rb") as f:
        return file_digest(f, "sha256").hexdigest()


def locked_bytes(path, expected):
    data = path.read_bytes()
    require(sha256(data).hexdigest() == expected, "固定した出力・入力と不一致")
    return data


def _distinct(items):
    obj = dict(items)
    require(len(obj) == len(items), "JSON の重複キー")
    return obj


def _invalid(_):
    raise ValueError("非有限の JSON 値")


def _number(token):
    value = float(token)
    require(math.isfinite(value), "非有限の JSON 数値")
    return value


def decode(data):
    return json.loads(data, object_pairs_hook=_distinct, parse_constant=_invalid, parse_float=_number)


def encoded(obj):
    return (json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True,
                       separators=(",", ":")) + "\n").encode("utf-8")


def save(path, raw):
    require(raw, "空の出力")
    with path.open("xb") as f:
        require(f.write(raw) == len(raw), "保存できません")
    return sha256(raw).hexdigest()


def save_json(path, obj):
    require(isinstance(obj, dict) and obj, "空の結果")
    return save(path, encoded(obj))


def save_pickle(path, obj):
    return save(path, pickle.dumps(obj, protocol=5))


def split_codes(manifest):
    codes = manifest["codes"]
    train = sorted(c for c in codes if c[:8] < "20260701")
    run = sorted(c for c in codes if c[:8] >= "20260701")
    require(len(set(codes)) == len(codes) == 205 and len(train) == 111 and len(run) == 94
            and all(re.fullmatch(r"2026[0-9]{12}", c) for c in codes), "登録対象")
    return train, run


def trial_name(code, seed, arm):
    require(re.fullmatch(r"2026[0-9]{12}", code) and type(seed) is int and seed in SEEDS, "予測の鍵")
    if code[:8] < "20260701":
        require(arm in ("B", "C") and seed == 42, "上半期の方式・系列")
        return f"train/{code}-{seed}-{arm}.pkl"
    if arm == "conditional":
        return f"conditional/{code}-{seed}.pkl"
    require(arm in ("A", "B", "C"), "方式")
    return f"run/{code}-{seed}-{arm}.pkl"


def jobs(train, run, phase):
    if phase == "fit":
        return [(c, 42, a) for c in train for a in ("B", "C")]
    if phase == "run":
        return [(c, s, a) for c in run for s in SEEDS for a in ("A", "B", "C")]
    if phase == "conditional":
        return [(c, s, "conditional") for c in run for s in SEEDS]
    return []


def lock_name(step):
    return step + ".lock.json"


class Book:
    """各段階の固定目録を前の SHA-256 に結ぶ。最終目録は提出報告の入力から照合する。"""

    def __init__(self, out, revision, manifest):
        self.out = out
        self.revision = revision
        self.train, self.run = split_codes(manifest)
        self.files = {}
        self.locks = {}
        self.last = None

    def names(self, step):
        return set(STEPS[step]) | {trial_name(*job) for job in jobs(self.train, self.run, step)}

    def _entry(self, step, files):
        require(set(files) == self.names(step) and all(HASH.fullmatch(h) for h in files.values()),
                "固定対象の重複・不足または余分な出力")
        return dict(step=step, argv=CLI + [COMMAND[step]], revision=self.revision,
                    previous=self.last, files=files)

    def _register(self, step, files, fingerprint):
        self.files.update(files)
        self.locks[step] = self.last = fingerprint

    def commit(self, step, files):
        require(len(self.locks) < len(STEPS) and tuple(STEPS)[len(self.locks)] == step, "固定の順序")
        entry = self._entry(step, files)
        for name, expected in files.items():
            require(digest(self.out / name) == expected, "保存内容の改変")
        raw = encoded(entry)
        # 次工程の識別子がない段階でも、直前の目録自体の偶発的な破損を検出する。
        obj = dict(entry, checksum=sha256(raw).hexdigest())
        fingerprint = save_json(self.out / lock_name(step), obj)
        self._register(step, files, fingerprint)

    def restore(self, through):
        require(not self.locks and through in STEPS, "開始段階")
        for step in STEPS:
            raw = (self.out / lock_name(step)).read_bytes()
            obj = decode(raw)
            entry = self._entry(step, obj["files"])
            expected = encoded(dict(entry, checksum=sha256(encoded(entry)).hexdigest()))
            require(raw == expected, "固定の版・親・対象・識別子が不一致")
            self._register(step, entry["files"], sha256(raw).hexdigest())
            if step == through:
                break
        self.verify()

    def verify(self):
        expected = {**self.files, **{lock_name(k): v for k, v in self.locks.items()}}
        actual = set()
        for p in self.out.rglob("*"):
            require(not p.is_symlink() and not p.is_junction(), "保存場所のリンク")
            if p.is_file():
                actual.add(p.relative_to(self.out).as_posix())
            else:
                require(p.is_dir() and p.parent == self.out and p.name in ("train", "run", "conditional"),
                        "想定外の出力先")
        require(actual == expected.keys(), "前の実行の未固定ファイル・欠落")
        require(all(digest(self.out / name) == h for name, h in expected.items()), "固定後の変更")

    def read(self, name):
        return locked_bytes(self.out / name, self.files[name])

    def json(self, name):
        require(name.endswith(".json"), "JSON のみ")
        return decode(self.read(name))

    def unpickle(self, name):
        require(name.endswith(".pkl"), "pickle のみ")
        return pickle.loads(self.read(name))
