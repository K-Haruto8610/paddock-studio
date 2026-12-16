"""Offline PC supervisor tests. No account, login, network or registry access."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pc_gate as pc
import pc_isolation as isolation


class PCGateTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root, self.work = self.base / "parent", self.base / "copy"
        self.root.mkdir()
        self.work.mkdir()
        self.enterContext(patch.object(pc, "BASE", self.base))
        self.enterContext(patch.object(pc.gate, "ROOT", self.root))
        self.config = {"root": str(self.root), "common": str(self.root / ".git"),
                       "codex": str(self.base / "codex.exe"), "claude": str(self.base / "claude.exe")}

    def test_linked_worktrees_and_directory_overrides(self):
        self.assertTrue(pc.in_project(self.config, self.root / "nested"))
        self.assertFalse(pc.in_project(self.config, self.work))
        (self.work / ".git").write_text("gitdir: " + str(self.root / ".git/worktrees/abc") + "\n")
        self.assertTrue(pc.in_project(self.config, self.work / "sub"))
        for args in (["-C", str(self.work)], ["--cd=" + str(self.work)], ["--add-dir", str(self.work)]):
            self.assertIn(self.work, list(pc.paths_to_check(args)))

    def test_missing_ticket_never_starts_project_worker_or_server(self):
        with patch.object(pc, "read_json", return_value=self.config), \
                patch.object(pc, "in_project", return_value=True), patch.object(pc, "trusted_git"), \
                patch.object(pc.gate, "preflight", return_value=["preflight"]), \
                patch.object(pc.subprocess, "run") as run, patch.object(pc.subprocess, "call") as raw, \
                patch.dict(os.environ, {}, clear=True):
            for name, args in (("codex", ["exec"]), ("claude", ["-p"]), ("codex", ["app-server"])):
                with self.assertRaisesRegex(ValueError, "PADDOCK_TASK"):
                    pc.main(name, args)
            self.assertEqual(run.call_count, 3)
            raw.assert_not_called()

    def test_other_repo_passes_through_unchanged(self):
        args = ["exec", "test with spaces", "", "末尾\\"]
        with patch.object(pc, "read_json", return_value=self.config), \
                patch.object(pc, "in_project", return_value=False), \
                patch.object(pc.subprocess, "call", return_value=37) as raw:
            self.assertEqual(pc.main("codex", args), 37)
            raw.assert_called_once_with([self.config["codex"], *args])

    def test_no_control_or_deployment_outputs(self):
        for target in ("../out", ".git/HEAD", "PUBLIC/data/file", ".github/workflows/x.yml",
                       "nested/.claude/settings.json", ".env", "a./b", "NUL.txt", "test:file"):
            with self.subTest(target=target), self.assertRaises(ValueError):
                pc.safe_target(target)
        pc.safe_target("docs/ok.md")
        for bad in ("..", "foo.", "PRN", "../bad", "x/y"):
            with self.assertRaises(ValueError):
                pc.task_path(bad)

    def test_caller_cannot_choose_worker_flags_or_effort(self):
        task = pc.task_path("test")
        task.mkdir(parents=True)
        ticket = {"targets": ["result.txt"]}
        binding = {"client": "codex", "probe": False}
        pc.gate.write_json(task / "assignment.json", binding)
        runtime = pc.Runtime(task, self.config, "codex")
        cmd = runtime.command(ticket)
        self.assertIn("gpt-6.3-astra", cmd)
        self.assertIn('model_reasoning_effort="ultra"', cmd)
        self.assertIn("--ephemeral", cmd)
        self.assertIn("--ignore-user-config", cmd)
        with self.assertRaisesRegex(ValueError, "wrong client"):
            pc.Runtime(task, self.config, "claude").command(ticket)

    def test_invalid_new_ticket_cuts_off_old_review(self):
        task = pc.task_path("case")
        state = task / "state"
        state.mkdir(parents=True)
        pc.gate.record(state, {"phase": "complete", "run_id": "prior"})
        (state / "review.json").write_bytes(b"previous review")
        (task / "ticket.json").write_bytes(b"{}")
        with self.assertRaises(ValueError), redirect_stdout(io.StringIO()):
            pc.gate.main(["run", "--ticket", str(task / "ticket.json"), "--state-dir", str(state)],
                         runtime=pc.Runtime(task, self.config, "codex"))
        self.assertEqual(pc.read_json(state / "state.json")["phase"], "failed")
        self.assertFalse((state / "review.json").exists())

    def test_only_named_regular_files_collected(self):
        (self.root / "keep").write_bytes(b"unchanged")
        (self.root / "out").write_bytes(b"old")
        isolation.stage(self.root, self.work, {"keep", "out", "new"})
        before = isolation.manifest(self.work)
        (self.work / "out").write_bytes(b"new version")
        (self.work / "new").write_bytes(b"created")
        after = isolation.manifest(self.work)
        with self.assertRaisesRegex(ValueError, "outside ticket"):
            isolation.collect(self.root, self.work, before, after, {"out"})
        self.assertEqual((self.root / "out").read_bytes(), b"old")
        (self.root / "keep").write_bytes(b"concurrent edit")
        with self.assertRaisesRegex(ValueError, "parent artifact changed"):
            isolation.collect(self.root, self.work, before, after, {"out", "new"})
        (self.root / "keep").write_bytes(b"unchanged")
        changed = isolation.collect(self.root, self.work, before, after, {"out", "new"})
        self.assertEqual(changed, {"out", "new"})
        self.assertEqual((self.root / "out").read_bytes(), b"new version")
        self.assertEqual((self.root / "new").read_bytes(), b"created")

    def test_reject_hardlinks_git_and_empty_artifacts(self):
        out = self.work / "out"
        out.touch()
        with self.assertRaisesRegex(ValueError, "empty target"):
            isolation.collect(self.root, self.work, {}, isolation.manifest(self.work), {"out"})
        (self.work / ".git").mkdir()
        with self.assertRaisesRegex(ValueError, "unexpected directory"):
            isolation.manifest(self.work)
        (self.work / ".git").rmdir()
        (self.work / "other").hardlink_to(out)
        with self.assertRaisesRegex(ValueError, "hardlinked"):
            isolation.manifest(self.work)


if __name__ == "__main__":
    unittest.main()
