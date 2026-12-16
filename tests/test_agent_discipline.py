"""規律 CLI の受入試験。作業用 clone、委任票、署名鍵、状態はすべて一時領域に置く。"""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


CLI = Path(__file__).resolve().parents[1] / "scripts" / "agent_discipline.py"
# 実行元の Git フックや GIT_DIR 等が一時リポジトリの外を指さないようにする。
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="file")


def invoke(cwd, *argv, check=True):
    return subprocess.run(
        argv, cwd=cwd, env=ENV, stdin=subprocess.DEVNULL, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=30, check=check,
    )


class AgentDisciplineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(cls.enterClassContext(tempfile.TemporaryDirectory(prefix="AD tests ")))
        cls.origin = cls.root / "origin"
        invoke(cls.root, "git", "init", "-q", "-b", "main", cls.origin)
        (cls.origin / "tracked.txt").write_bytes(b"original")
        invoke(cls.origin, "git", "add", "tracked.txt")
        for revision in ("previous", "current"):
            invoke(cls.origin, "git", "-c", "user.name=Test", "-c", "user.email=test@example.org",
                   "commit", "-q", "--allow-empty", "-m", revision)
        cls.base = invoke(cls.origin, "git", "rev-parse", "HEAD").stdout.strip()
        cls.previous = invoke(cls.origin, "git", "rev-parse", "HEAD^").stdout.strip()
        for name in ("alice", "bob"):
            invoke(cls.root, "ssh-keygen", "-q", "-t", "ed25519", "-N", "",
                   "-C", name, "-f", name)

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.root)))
        self.repo = self.tmp / "work"
        invoke(self.tmp, "git", "clone", "-q", "--no-hardlinks", self.origin, self.repo)
        invoke(self.repo, "git", "switch", "-q", "-c", "task")
        self.ticket_path = self.tmp / "ticket.json"
        self.state = self.tmp / "state"
        self.review = self.state / "review.json"
        self.signature = self.state / "review.json.sig"
        self.output = self.repo / "out.txt"
        self.trace = self.tmp / "trace"
        self.ticket = {
            "task": "AD-test", "base_sha": self.base,
            "worker": "alice", "reviewer": "bob",
            "worker_key": (self.root / "alice.pub").read_text(encoding="ascii").strip(),
            "reviewer_key": (self.root / "bob.pub").read_text(encoding="ascii").strip(),
            "targets": ["out.txt"], "checks": [self.check("test", 0)],
        }
        self.write_ticket()

    def write_ticket(self):
        self.ticket_path.write_text(json.dumps(self.ticket), encoding="utf-8")

    def command(self, name, code):
        # 起動の有無と順序を CLI の状態ファイルとは独立に記録する。
        script = (
            "from pathlib import Path\n"
            "import sys\n"
            "with Path(sys.argv[1]).open('a', encoding='ascii') as f:\n"
            "    print(sys.argv[2], file=f)\n" + code
        )
        return [sys.executable, "-I", "-c", script, str(self.trace), name]

    def check(self, name, status):
        return {"id": name, "argv": self.command(name, f"sys.exit({status})")}

    def cli(self, action, *extra, ok):
        if not CLI.is_file():
            raise FileNotFoundError(CLI)
        result = invoke(self.repo, sys.executable, "-I", CLI, action,
                        "--ticket", self.ticket_path, "--state-dir", self.state, *extra,
                        check=False)
        self.assertEqual(result.returncode == 0, ok,
                         f"{action} exited {result.returncode}\n{result.stdout}\n{result.stderr}")

    def start(self, *, ok, status=0):
        worker = self.command("worker", f"Path('out.txt').write_bytes(b'good')\nsys.exit({status})")
        self.cli("run", "--", *worker, ok=ok)
        if ok:
            self.assertEqual(self.output.read_bytes(), b"good")
            self.assertTrue(json.loads(self.review.read_bytes()))

    def sign(self, name):
        invoke(self.tmp, "ssh-keygen", "-Y", "sign", "-f", self.root / name,
               "-n", "paddock-review", self.review)
        self.assertTrue(self.signature.read_bytes())

    def approve(self):
        self.start(ok=True)
        self.sign("bob")
        self.cli("approve", ok=True)

    def stopped_before_worker(self):
        self.start(ok=False)
        self.assertFalse(self.trace.exists())
        self.assertFalse(self.output.exists())
        self.cli("complete", ok=False)

    def test_valid_run_needs_explicit_approval_to_complete(self):
        self.start(ok=True)
        self.assertEqual(self.trace.read_text().splitlines(), ["worker", "test"])
        self.sign("bob")
        self.cli("complete", ok=False)
        self.cli("approve", ok=True)
        self.cli("complete", ok=True)

    def test_verify_detects_change_after_completion(self):
        self.approve()
        self.cli("complete", ok=True)
        self.cli("verify", ok=True)
        self.output.write_bytes(b"evil")
        self.cli("verify", ok=False)

    def test_no_targets(self):
        self.ticket["targets"] = []
        self.write_ticket()
        self.stopped_before_worker()

    def test_missing_required_output_even_if_another_exists(self):
        self.ticket["targets"].append("missing.txt")
        self.write_ticket()
        self.start(ok=False)
        self.assertEqual(self.output.read_bytes(), b"good")
        self.cli("complete", ok=False)

    def test_missing_ticket_or_required_field_stops_before_worker(self):
        self.ticket_path.unlink()
        self.stopped_before_worker()
        for key in self.ticket:
            with self.subTest(missing=key):
                incomplete = self.ticket.copy()
                del incomplete[key]
                self.ticket_path.write_text(json.dumps(incomplete), encoding="utf-8")
                self.stopped_before_worker()

    def test_missing_required_checks_stop_before_worker(self):
        for checks in ([], [{"id": "test"}], [{"id": "test", "argv": []}],
                       [{"id": "test", "argv": [str(self.tmp / "does-not-exist")]}],
                       [{"id": "test", "argv": ["python", "-V"]}]):
            with self.subTest(checks=checks):
                self.ticket["checks"] = checks
                self.write_ticket()
                self.stopped_before_worker()

    def test_stale_base_stops_before_worker(self):
        self.ticket["base_sha"] = self.previous
        self.write_ticket()
        self.stopped_before_worker()

    def test_main_stops_before_worker(self):
        invoke(self.repo, "git", "switch", "-q", "main")
        self.stopped_before_worker()

    def test_failed_retry_cannot_use_previous_success(self):
        self.approve()
        self.output.unlink()
        self.start(ok=False, status=7)
        self.assertEqual(self.output.read_bytes(), b"good")
        self.assertEqual(self.trace.read_text().splitlines().count("worker"), 2)
        self.cli("complete", ok=False)

    def test_rejected_ticket_retry_invalidates_previous_approval(self):
        self.approve()
        self.ticket_path.unlink()
        self.start(ok=False)
        self.write_ticket()
        self.assertEqual(self.trace.read_text().splitlines(), ["worker", "test"])
        self.cli("complete", ok=False)

    def test_omitted_ticket_retry_invalidates_previous_approval(self):
        self.approve()
        result = invoke(self.repo, sys.executable, "-I", CLI, "run", "--state-dir", self.state,
                        "--", *self.command("retry", "sys.exit(0)"), check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.trace.read_text().splitlines(), ["worker", "test"])
        self.cli("complete", ok=False)

    def test_identical_retry_requires_new_signature(self):
        self.approve()
        old_signature = self.signature.read_bytes()
        self.output.unlink()
        self.start(ok=True)
        self.cli("complete", ok=False)
        self.signature.write_bytes(old_signature)
        self.cli("approve", ok=False)
        self.cli("complete", ok=False)

    def test_restoring_previous_success_files_does_not_restore_approval(self):
        self.approve()
        old = {path: path.read_bytes() for path in (self.state / "state.json", self.review, self.signature)}
        self.start(ok=False, status=4)
        for path, contents in old.items():
            path.write_bytes(contents)
        self.cli("complete", ok=False)

    def test_change_during_required_check(self):
        self.ticket["checks"][0]["argv"] = self.command("mutate", "Path('out.txt').write_bytes(b'new')")
        self.write_ticket()
        self.start(ok=False)
        self.assertEqual(self.output.read_bytes(), b"new")
        self.cli("complete", ok=False)

    def test_rejects_unsafe_or_duplicate_target_before_start(self):
        for targets in (["../out.txt"], ["out.txt", "OUT.txt"], [".git/HEAD"], [""]):
            with self.subTest(targets=targets):
                self.ticket["targets"] = targets
                self.write_ticket()
                self.stopped_before_worker()

    def test_pc_launcher_honors_fetch_failure(self):
        shell = "powershell.exe" if os.name == "nt" else "pwsh"
        if not shutil.which(shell):
            self.skipTest("PowerShell required")
        worker = self.tmp / "agent.py"
        worker.write_text("from pathlib import Path\nPath('out.txt').write_bytes(b'good')\n")
        command = (
            "& $env:GATE -Python $env:PYTHON -Ticket $env:TICKET -StateDir $env:STATE "
            "-AgentCommand @($env:PYTHON, '-I', $env:WORKER)\nexit $LASTEXITCODE"
        )
        env = ENV | dict(GATE=str(CLI.with_name("start-agent.ps1")), PYTHON=sys.executable,
                         TICKET=str(self.ticket_path), STATE=str(self.state), WORKER=str(worker))
        for fail in (False, True):
            if fail:
                self.output.unlink()
                invoke(self.repo, "git", "remote", "set-url", "origin", "../missing")
            proc = subprocess.run([shell, "-NoProfile", "-NonInteractive", "-Command", command],
                                  cwd=self.repo, env=env, capture_output=True, timeout=30)
            self.assertEqual(proc.returncode == 0, not fail, (proc.stdout, proc.stderr))
            self.assertEqual(self.output.exists(), not fail)
        self.assertEqual(self.trace.read_text().splitlines(), ["test"])

    def test_changed_output_invalidates_approval(self):
        self.approve()
        self.output.write_bytes(b"evil")  # 同じ長さでも内容が違う。
        self.cli("complete", ok=False)
        self.output.write_bytes(b"good")
        self.cli("complete", ok=False)  # 検出済みの変更を戻しても承認は復活しない。

    def test_missing_required_evidence_invalidates_approval(self):
        self.approve()
        rid = json.loads(self.review.read_bytes())["run_id"]
        log = self.state / "runs" / rid / "check-0.log"
        log.unlink()
        self.cli("complete", ok=False)

    def test_staged_only_change_invalidates_approval(self):
        self.approve()
        tracked = self.repo / "tracked.txt"
        tracked.write_bytes(b"unreviewed")
        invoke(self.repo, "git", "add", "tracked.txt")
        tracked.write_bytes(b"original")
        self.assertFalse(invoke(self.repo, "git", "diff", "HEAD", "--", "tracked.txt").stdout)
        self.assertTrue(invoke(self.repo, "git", "diff", "--cached", "--", "tracked.txt").stdout)
        self.cli("complete", ok=False)

    def test_changed_output_cannot_be_approved_with_old_review(self):
        self.start(ok=True)
        self.sign("bob")
        self.output.write_bytes(b"evil")
        self.cli("approve", ok=False)
        self.cli("complete", ok=False)

    def test_changed_requirements_invalidate_approval(self):
        self.approve()
        self.ticket["checks"].append(self.check("extra", 0))
        self.write_ticket()
        self.cli("complete", ok=False)

    def test_same_name_or_key_stops_before_worker(self):
        alice_key = self.ticket["worker_key"].rsplit(" ", 1)[0]
        for key, value in (("reviewer", "alice"), ("reviewer_key", alice_key + " bob")):
            with self.subTest(key=key):
                original = self.ticket[key]
                self.ticket[key] = value
                self.write_ticket()
                self.stopped_before_worker()
                self.ticket[key] = original

    def test_worker_signature_is_not_independent_approval(self):
        self.start(ok=True)
        self.sign("alice")
        self.cli("approve", ok=False)
        self.cli("complete", ok=False)

    def test_later_success_does_not_hide_failed_required_check(self):
        self.ticket["checks"] = [self.check("first", 7), self.check("last", 0)]
        self.write_ticket()
        self.start(ok=False)
        self.assertEqual(self.trace.read_text().splitlines(), ["worker", "first", "last"])
        self.cli("complete", ok=False)



class GitForWindowsLayoutTest(unittest.TestCase):
    """sh.exe と ssh-keygen.exe を、git.exe が cmd と mingw64\\bin のどちらに解決されても同じ導入先から探す。"""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("agent_discipline", CLI)
        cls.gate = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.gate)

    def layout(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="Git layout "))) / "Git"
        for rel in ("bin/sh.exe", "usr/bin/ssh-keygen.exe", "cmd/git.exe", "mingw64/bin/git.exe"):
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_bytes(b"")
        return root

    def test_both_git_locations_find_the_same_shell_and_ssh_keygen(self):
        root = self.layout()
        for git in ("cmd/git.exe", "mingw64/bin/git.exe"):
            with self.subTest(git=git):
                self.gate.tool.cache_clear()
                original = self.gate.tool
                try:
                    self.gate.tool = lambda name, _git=str(root / git): _git
                    self.assertEqual(Path(self.gate.git_for_windows("bin/sh.exe")), (root / "bin/sh.exe").resolve())
                    self.assertEqual(Path(self.gate.git_for_windows("usr/bin/ssh-keygen.exe")),
                                     (root / "usr/bin/ssh-keygen.exe").resolve())
                finally:
                    self.gate.tool = original

    def test_unknown_layout_or_missing_program_stops(self):
        root = self.layout()
        (root / "bin/sh.exe").unlink()
        with self.assertRaises(ValueError):
            self.gate.git_root(root / "cmd/git.exe")
        root = self.layout()
        original = self.gate.tool
        try:
            self.gate.tool = lambda name: str(root / "mingw64/bin/git.exe")
            with self.assertRaises(ValueError):
                self.gate.git_for_windows("usr/bin/missing.exe")
        finally:
            self.gate.tool = original


if __name__ == "__main__":
    unittest.main()
