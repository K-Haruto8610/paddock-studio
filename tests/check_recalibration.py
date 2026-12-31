"""研究用の係数切替と式の試験を提出ツリーで独立実行。外部通信と DB は使わない。"""
import os
from pathlib import Path
import subprocess
import sys
from types import ModuleType
import unittest

ROOT = Path(__file__).resolve().parents[1]


def offline(event, args):
    if event in ("socket.connect", "socket.getaddrinfo"):
        raise RuntimeError(f"合成検査での外部通信 {event}")


def main():
    if not sys.flags.isolated or ROOT != Path.cwd().resolve() or sys.argv[1:]:
        raise RuntimeError("提出版のルートで python -I -B tests/check_recalibration.py を実行してください")
    subprocess.run(["git", "diff", "--quiet", "HEAD", "--"], check=True)
    tracked = set(subprocess.check_output(["git", "ls-tree", "-rz", "--name-only", "HEAD"],
                                          text=True, encoding="utf-8").split("\0"))
    os.environ["KEIBA_SOURCE"] = str(ROOT / "tests")
    fake = ModuleType("backend.config")
    fake.settings = object()
    sys.modules["backend.config"] = fake
    sys.addaudithook(offline)
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_recalibration_*.py")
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
            rel = path.relative_to(ROOT).as_posix()
            if (module.__name__, name) in {("torch.ops", "_ops.py"), ("torch.classes", "_classes.py")} and not path.exists():
                continue
            if rel not in tracked:
                raise RuntimeError(f"提出版にないモジュール {rel}")
            local.add(rel)
        elif not any(path.is_relative_to(root) for root in roots):
            raise RuntimeError(f"実行環境外のモジュール {path}")
    required = {"scripts/v4/simulator.py", "scripts/v4/recalibration_base.py", "tests/check_recalibration.py"}
    for topic in ("metrics", "fit"):
        required.update({f"scripts/v4/recalibration_{topic}.py", f"tests/test_recalibration_{topic}.py"})
    if required - local:
        raise RuntimeError(f"読み込み漏れ {sorted(required - local)}")
    print("合成検査の対象モジュール", len(local))


if __name__ == "__main__":
    main()
