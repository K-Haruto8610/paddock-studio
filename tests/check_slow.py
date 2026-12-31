"""提出版で全ての test_slow_*.py を実行する。DB・通信を使わない。"""
import os
from pathlib import Path
import subprocess
import sys
from types import ModuleType
import unittest

ROOT = Path(__file__).resolve().parents[1]


def main():
    if not sys.flags.isolated or ROOT != Path.cwd().resolve() or sys.argv[1:]:
        raise RuntimeError("提出版のルートで python -I -B tests/check_slow.py を実行してください")
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], check=True)
    tracked = set(subprocess.check_output(["git", "ls-tree", "-rz", "--name-only", "HEAD"],
                                         text=True, encoding="utf-8").split("\0"))
    sys.path.insert(0, str(ROOT / "tests"))
    from check_recalibration import offline
    sys.addaudithook(offline)
    os.environ["KEIBA_SOURCE"] = str(ROOT / "tests")
    fake = ModuleType("backend.config")
    fake.settings = object()
    sys.modules["backend.config"] = fake
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_slow_*.py")
    if unittest.defaultTestLoader.errors or not suite.countTestCases():
        raise RuntimeError(unittest.defaultTestLoader.errors or "検査がありません")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped or not result.testsRun:
        raise SystemExit("検査の失敗または省略")
    local = set()
    roots = [Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve()]
    for module in tuple(sys.modules.values()):
        name = getattr(module, "__file__", None)
        if not name or name.startswith("<"):
            continue
        path = Path(name).resolve()
        if path.is_relative_to(ROOT):
            if (module.__name__, name) in {("torch.ops", "_ops.py"), ("torch.classes", "_classes.py")} and not path.exists():
                continue
            rel = path.relative_to(ROOT).as_posix()
            if rel not in tracked:
                raise RuntimeError(f"提出版にないモジュール {rel}")
            local.add(rel)
        elif not any(path.is_relative_to(root) for root in roots):
            raise RuntimeError(f"実行環境外のモジュール {path}")
    required = {"scripts/v4/simulator.py", "scripts/v4/slow_metrics.py", "scripts/v4/slow_prior.py",
                "scripts/v4/slow_fit.py", "tests/test_slow_metrics.py"}
    required.update(f for f in tracked if f.startswith("tests/test_slow_") and f.endswith(".py"))
    if required - local:
        raise RuntimeError(f"読み込み漏れ {sorted(required - local)}")
    print("合成検査の対象モジュール", len(local))


if __name__ == "__main__":
    main()
