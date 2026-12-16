"""作業ツリーと PR の起点検査。origin も一時ディレクトリ内の Git のみを使う。"""

import importlib.util
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import textwrap
import unittest


ROOT = Path(__file__).resolve().parents[1]
PREFLIGHT = ROOT / "scripts/agent-preflight.sh"
WORKFLOW = ROOT / ".github/workflows/agent-discipline.yml"
# Windows の PATH 上の bash は WSL の場合がある。Git 付属の bash で検査する。
# git は cmd\\git.exe（PowerShell）にも mingw64\\bin\\git.exe（Git Bash）にも解決されるので、規律 CLI と同じ関数で導入先を探す。
if os.name == "nt":
    _spec = importlib.util.spec_from_file_location("agent_discipline", ROOT / "scripts/agent_discipline.py")
    _discipline = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_discipline)
    BASH = _discipline.git_root(shutil.which("git")) / "bin/bash.exe"
else:
    BASH = "bash"


class AgentPreflightTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.origin = root / "origin"
        self.work = root / "work"
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_ALLOW_PROTOCOL="file",
            GIT_AUTHOR_NAME="Test", GIT_AUTHOR_EMAIL="test@example.invalid",
            GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.invalid",
        )
        self.git("init", "-b", "main", "origin", cwd=root)
        self.git("commit", "--allow-empty", "-m", "base", cwd=self.origin)
        self.git("clone", "--no-local", "origin", "work", cwd=root)
        self.git("switch", "-c", "topic")

    def git(self, *args, cwd=None):
        result = subprocess.run(["git", *args], cwd=cwd or self.work, env=self.env,
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def bash(self, *args, **env):
        return subprocess.run([BASH, *args], cwd=self.work, env=self.env | env,
                              capture_output=True, text=True, encoding="utf-8")

    def preflight(self, *args):
        return self.bash(PREFLIGHT.as_posix(), *args)

    def check_pr(self, head):
        # 判定を Python に複製せず、CI の freshness ジョブの run 本文をそのまま実行する。
        job = WORKFLOW.read_text(encoding="utf-8").split("\n  freshness:\n", 1)[1]
        self.assertIn("github.event_name == 'pull_request' && github.base_ref == 'main'", job)
        self.assertIn("ref: ${{ github.event.pull_request.head.sha }}", job)
        self.assertIn("fetch-depth: 0", job)
        self.assertIn("PR_HEAD: ${{ github.event.pull_request.head.sha }}", job)
        block = re.search(r"^        run: \|\n((?:          .*\n)+)", job, re.MULTILINE)
        self.assertIsNotNone(block)
        return self.bash("-c", textwrap.dedent(block[1]), PR_HEAD=head)

    def test_branch_at_main_and_ahead(self):
        at_main = self.preflight()
        self.assertEqual(at_main.returncode, 0, at_main.stderr)
        self.git("commit", "--allow-empty", "-m", "topic")
        ahead = self.preflight()
        self.assertEqual(ahead.returncode, 0, ahead.stderr)
        self.assertIn("branch=topic", ahead.stdout)
        self.assertIn("HEAD=" + self.git("rev-parse", "HEAD"), ahead.stdout)

    def test_forbidden_contexts(self):
        self.assertNotEqual(self.preflight("--skip").returncode, 0)
        self.git("switch", "main")
        main = self.preflight()
        self.assertNotEqual(main.returncode, 0)
        self.assertIn("main", main.stderr)
        self.git("switch", "--detach")
        detached = self.preflight()
        self.assertNotEqual(detached.returncode, 0)
        self.assertIn("detached HEAD", detached.stderr)

    def test_stale_tree_updates_tracking_ref_and_stops(self):
        self.git("commit", "--allow-empty", "-m", "topic")
        self.git("commit", "--allow-empty", "-m", "advance", cwd=self.origin)
        latest = self.git("rev-parse", "main", cwd=self.origin)
        self.assertNotEqual(self.git("rev-parse", "origin/main"), latest)
        stale = self.preflight()
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn(latest, stale.stderr)
        self.assertEqual(self.git("rev-parse", "origin/main"), latest)
        self.git("merge", "--no-edit", "origin/main")
        merged = self.preflight()
        self.assertEqual(merged.returncode, 0, merged.stderr)

    def test_fetch_failure_does_not_reuse_cached_main(self):
        self.git("remote", "set-url", "origin", "../missing")
        self.assertEqual(self.git("rev-parse", "origin/main"), self.git("rev-parse", "HEAD"))
        failed = self.preflight()
        self.assertNotEqual(failed.returncode, 0)
        self.assertIn("git fetch", failed.stderr)
        self.assertNotEqual(self.check_pr(self.git("rev-parse", "HEAD")).returncode, 0)

    def test_missing_remote_main(self):
        self.git("branch", "-m", "other", cwd=self.origin)
        self.assertNotEqual(self.preflight().returncode, 0)
        self.assertNotEqual(self.check_pr(self.git("rev-parse", "HEAD")).returncode, 0)

    def test_pr_checks_actual_head_against_latest_main(self):
        self.git("commit", "--allow-empty", "-m", "topic")
        pr_head = self.git("rev-parse", "HEAD")
        self.git("switch", "--detach", pr_head)
        fresh = self.check_pr(pr_head)
        self.assertEqual(fresh.returncode, 0, fresh.stderr)
        self.git("commit", "--allow-empty", "-m", "advance", cwd=self.origin)
        stale = self.check_pr(pr_head)
        self.assertNotEqual(stale.returncode, 0)
        self.assertIn(self.git("rev-parse", "main", cwd=self.origin), stale.stdout)
        # 合成マージをチェックアウトしても、元の PR の先端では通過しない。
        self.git("merge", "--no-edit", "origin/main")
        self.assertNotEqual(self.check_pr(pr_head).returncode, 0)
        updated = self.check_pr(self.git("rev-parse", "HEAD"))
        self.assertEqual(updated.returncode, 0, updated.stderr)
