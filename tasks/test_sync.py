"""進捗の同期先を一時的なローカル Git に限定して CLI を検査する。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
BRANCH = "refs/heads/task-progress"


class SyncTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.production = root / "production"
        tasks = self.production / "tasks"
        tasks.mkdir(parents=True)
        self.ledger = tasks / "progress.json"
        self.remote = root / "remote.git"
        self.remote.mkdir()

        # 実機の Git 設定を引き継がず、テスト中はファイル以外の通信を禁止する。
        self.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        self.env.update(
            HOME=str(root), GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
            GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0",
            GIT_AUTHOR_NAME="Test", GIT_COMMITTER_NAME="Test",
            GIT_AUTHOR_EMAIL="test@example.invalid", GIT_COMMITTER_EMAIL="test@example.invalid",
        )
        self.git("init", "--quiet", "--bare")
        for src in (HERE / "progress.py", HERE / "progress.json", *HERE.glob("[ADV][0-9].md")):
            shutil.copyfile(src, tasks / src.name)
        code = (HERE / "progress_sync.py").read_text(encoding="utf-8")
        original = 'REMOTE = "https://github.com/K-Haruto8610/paddock-studio.git"'
        self.assertEqual(code.count(original), 1)
        local = code.replace(original, f"REMOTE = {self.remote.as_posix()!r}")
        (tasks / "progress_sync.py").write_text(local, encoding="utf-8")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.remote, env=self.env, timeout=15)

    def cli(self, *args, reject=False):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "tasks/progress.py", *args],
            cwd=self.production, env=self.env, capture_output=True, encoding="utf-8", timeout=30,
        )
        self.assertNotIn("Traceback", result.stderr)
        self.assertEqual(result.returncode != 0, reject, (args, result.stdout, result.stderr))

    def assert_published(self):
        files = self.git("ls-tree", "-r", "--name-only", BRANCH).splitlines()
        self.assertEqual(files, [b"README.md", b"tasks/progress.json"])
        self.assertEqual(self.git("show", f"{BRANCH}:tasks/progress.json"), self.ledger.read_bytes())
        identity = b"Paddock Studio Ledger <ledger@paddock.invalid>"
        authors = self.git("show", "-s", "--format=%an <%ae>%n%cn <%ce>", BRANCH)
        self.assertEqual(authors.splitlines(), [identity, identity])

    def test_push_releases_ledger_and_needs_no_personal_identity(self):
        for key in list(self.env):
            if key.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_")):
                del self.env[key]
        self.cli("sync", "--enable")
        self.assert_published()

        # 一時 Git の pre-push で、送信の時点で台帳が書き込み可能か確かめる。
        self.env["TEST_LEDGER"] = self.ledger.as_posix()
        hook = self.ledger.parent / ".progress-sync" / "hooks" / "pre-push"
        hook.parent.mkdir(exist_ok=True)
        hook.write_bytes(b'#!/bin/sh\ntest -f "$TEST_LEDGER" && test ! -e "$TEST_LEDGER.lock" '
                         b'&& echo ok > "$TEST_LEDGER.unlocked"\n')
        hook.chmod(0o755)
        self.cli("start", "D1", "--owner", "担当甲")
        self.assertTrue(self.ledger.with_suffix(".json.unlocked").is_file())
        self.assert_published()

    def test_cannot_enable_in_checkout(self):
        subprocess.run(["git", "init", "--quiet"], cwd=self.production,
                       env=self.env, check=True, timeout=15)
        self.cli("sync", "--enable", reject=True)
        self.assertFalse((self.ledger.parent / ".progress-sync").exists())
        self.assertEqual(self.git("for-each-ref"), b"")

    def test_every_update_publishes_only_the_ledger_and_summary(self):
        self.cli("sync", "--enable")
        self.assert_published()
        owner = ("--owner", "担当甲")
        artifact = self.ledger.parent / "確認資料.txt"
        artifact.write_text("同期しない資料", encoding="utf-8")
        steps = [
            ("start", "D1", *owner),
            ("note", "D1", *owner, "--next", "次は⑮を照合"),
            ("hold", "D1", *owner, "--reason", "資料待ち", "--resume", "受領後"),
            ("start", "D1", *owner, "--confirm", "受領済み"),
            ("done", "D1", *owner, "--artifact", artifact, "--version", "第1版",
             "--check", "2行確認", "--next", "D2へ"),
            ("reopen", "D1", "--reason", "再照合"),
        ]
        for step in steps:
            with self.subTest(action=step[0]):
                self.cli(*step)
                self.assert_published()
                state = json.loads(self.ledger.read_bytes())["tasks"]["D1"]["status"]
                summary = self.git("show", f"{BRANCH}:README.md").decode()
                row = next(line for line in summary.splitlines() if "[D1]" in line)
                self.assertIn("着手候補" if state == "未着手" else state, row)
        self.assertEqual(self.git("for-each-ref", "--format=%(refname)").splitlines(),
                         [BRANCH.encode()])

    def test_offline_save_retry_and_no_duplicate(self):
        self.cli("sync", "--enable")
        offline = self.remote.rename(self.remote.with_name("offline.git"))
        self.cli("sync", "--if-needed")  # 変更なしならリモート不要
        self.cli("start", "D1", "--owner", "担当乙", reject=True)
        self.assertEqual(json.loads(self.ledger.read_bytes())["tasks"]["D1"]["status"], "作業中")
        offline.rename(self.remote)
        self.cli("sync", "--if-needed")
        self.assert_published()
        head = self.git("rev-parse", BRANCH)
        self.cli("sync")
        self.assertEqual(self.git("rev-parse", BRANCH), head)

    def test_only_enabled_board_and_valid_changes(self):
        self.cli("start", "D1", "--owner", "担当甲")
        self.assertEqual(self.git("for-each-ref"), b"")
        self.cli("sync", "--enable")
        head = self.git("rev-parse", BRANCH)
        other = self.production / "other.json"
        shutil.copyfile(self.ledger, other)
        self.cli("--file", other, "note", "D1", "--owner", "担当甲", "--next", "テスト用")
        self.cli("note", "D1", "--owner", "別人", "--next", "拒否", reject=True)
        data = json.loads(self.ledger.read_bytes())
        data["tasks"]["D1"]["handoff"]["next"] = "手元で編集した記録"
        self.ledger.write_bytes(json.dumps(data, ensure_ascii=False).encode())
        self.cli("next")
        self.assertEqual(self.git("rev-parse", BRANCH), head)
        self.cli("sync", "--if-needed")
        self.assert_published()
        last = self.git("rev-parse", BRANCH)
        self.ledger.write_bytes(b'{"tasks":')
        self.cli("sync", "--if-needed", reject=True)
        self.assertEqual(self.git("rev-parse", BRANCH), last)

    def test_conflict_needs_exact_remote_commit_to_reconcile(self):
        self.cli("sync", "--enable")
        initial = self.git("rev-parse", BRANCH).decode().strip()
        self.cli("start", "D1", "--owner", "担当甲")
        base = self.git("rev-parse", BRANCH).decode().strip()
        # 別の担当が同期先だけを初期状態に戻した状況を再現する。
        other = self.git("commit-tree", f"{initial}^{{tree}}", "-p", base, "-m", "other").strip()
        self.git("update-ref", BRANCH, other.decode())
        self.cli("note", "D1", "--owner", "担当甲", "--next", "続行", reject=True)
        saved = self.ledger.read_bytes()
        local = self.git("--git-dir", self.ledger.parent / ".progress-sync", "rev-parse", BRANCH).strip()
        self.assertNotEqual(local.decode(), base)
        self.cli("sync", reject=True)
        self.cli("sync", "--reconcile", base, reject=True)
        self.assertEqual(self.git("rev-parse", BRANCH).strip(), other)
        self.cli("sync", "--reconcile", other.decode())
        self.assertEqual(self.ledger.read_bytes(), saved)
        self.assert_published()
        history = self.git("rev-list", BRANCH).splitlines()
        self.assertNotIn(history[0], (other, local))
        self.assertIn(other, history)
        self.assertIn(local, history)


if __name__ == "__main__":
    unittest.main()
