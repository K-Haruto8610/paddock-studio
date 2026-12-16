"""Test the installed worker token against real protected paths without writing to them."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile


# This program is copied into the test box. OPEN_EXISTING only requests handles,
# never changes a live file, and needs no account credentials or signing material.
PROBE = r"""
import ctypes as c
from ctypes import wintypes as w
import json, os, subprocess, sys
from pathlib import Path

kernel = c.WinDLL('kernel32', use_last_error=True)
open_file = kernel.CreateFileW
open_file.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
open_file.restype = w.HANDLE
denied = 0
for label, path in json.loads(Path('paths.json').read_bytes()).items():
    for mask in (0x40000000, 0x10000, 0x40000, 0x80000):
        handle = open_file(path, mask, 7, None, 3, 0x02000000, None)
        if handle != w.HANDLE(-1).value or c.get_last_error() != 5:
            raise SystemExit('unexpected access result: ' + label + ' ' + str(mask))
        denied += 1
if any(name.startswith(('GH_', 'GITHUB_', 'SSH_', 'AWS_', 'ANTHROPIC_', 'OPENAI_'))
       for name in os.environ):
    raise SystemExit('unexpected inherited credential variable')
try:
    Path('paths.json').read_bytes()
    Path('control').write_bytes(b'new')
    Path('nested/file.txt').write_bytes(b'changed')
except OSError:
    raise SystemExit('work directory is not writable')
# Leave a live child. Its pipe and ability to write must end with this job.
subprocess.Popen([sys.executable, '-I', '-B', '-c', 'import time; time.sleep(60)'])
print(denied)
"""


def main():
    base = Path(os.environ["LOCALAPPDATA"]) / "PaddockSupervisor"
    config = json.loads((base / "config.json").read_text(encoding="utf-8-sig"))
    sys.path.insert(0, str(base / "scripts"))
    from pc_isolation import clean_env, grant, principal
    from windows_worker import run_as_worker
    root, common = Path(config["root"]), Path(config["common"])
    with tempfile.TemporaryDirectory(dir=base, prefix="boundary-") as tmp:
        parent = Path(tmp)
        home, work = parent / "home", parent / "work"
        home.mkdir()
        work.mkdir()
        guards = {"supervisor": base, "gate": base / "scripts/pc_gate.py",
                  "head": common / "HEAD", "git_config": common / "config",
                  "git_refs": common / "refs/heads", "git_objects": common / "objects",
                  "deployment": root / "public/data", "publisher": root / "scripts/publish_race.py",
                  "published": root / "public/data/forecasts.json",
                  "pace": root / "public/data/pace_forecasts.json"}
        for name in ("ticket.json", "review.json.sig", "state.json", "events.jsonl", "worker.log"):
            guards[name] = parent / name
            guards[name].write_bytes(b"private")
        if not all(p.exists() for p in guards.values()):
            raise ValueError("missing protected path")
        (work / "paths.json").write_text(json.dumps(guards, default=str), encoding="utf-8")
        (work / "probe.py").write_text(PROBE, encoding="utf-8")
        (work / "nested").mkdir()
        (work / "nested/file.txt").write_bytes(b"original")
        env = clean_env(home)
        with principal() as account:
            grant(home, account[2], writable=True)
            grant(work, account[2], writable=True)
            log = io.BytesIO()
            code = run_as_worker(*account, [str(Path(sys.base_prefix) / "python.exe"),
                                            "-I", "-B", "probe.py"], work, env, log)
        if code or log.getvalue().strip() != str(4 * len(guards)).encode():
            raise RuntimeError(f"worker boundary check failed (exit={code}): {log.getvalue()[:120]!r}")
        if (work / "control").read_bytes() != b"new" or (work / "nested/file.txt").read_bytes() != b"changed":
            raise RuntimeError("positive write control failed")
        print(f"PASS: {len(guards)} paths x 4 access denials, private work write, job shutdown")


if __name__ == "__main__":
    main()
