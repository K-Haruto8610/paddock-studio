"""引き渡しの検査（状態表の識別子、再実行の一覧と import、検収した版、終了時の一覧）の回帰試験。

議論（docs/debate-opus-astra-2026-12-16.md）の 4 例を固定する。
- 阪神JF：索引に無い公式ラップを「取り込み・照合済み」と書いた
- F2：承認の一次記録も版も添えずに「完了」へ写した
- sprmix.py：検査スクリプトが制作機にしか無い補助スクリプトを import していた
- sprmix.py の改行：Git にあるファイルを作業ファイルの SHA-256 で記録し、Git から取り出した版と合わなかった
一時ディレクトリの Git だけを使い、ネットワークには出ない（session の push 確認も一時の bare リポジトリ）。
"""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
ENV.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_AUTHOR_NAME="Test",
           GIT_AUTHOR_EMAIL="test@example.org", GIT_COMMITTER_NAME="Test", GIT_COMMITTER_EMAIL="test@example.org",
           GIT_ALLOW_PROTOCOL="file")


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


status_ids = load("check_status_ids")
rerun = load("rerun_checks")
binding = load("check_review_binding")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, env=ENV, capture_output=True, text=True,
                          encoding="utf-8", check=True).stdout.strip()


class TempRepo(unittest.TestCase):
    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="wf tests "))) / "repo"
        git(self.repo.parent, "init", "-q", "-b", "main", str(self.repo))

    def write(self, rel, text):
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))

    def commit(self, message="c"):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", message)
        return git(self.repo, "rev-parse", "HEAD")


TABLE = "| 対象 | 残り | 状態 |\n|---|---|---|\n| #4 | {cell} | 継続 |\n"


class StatusIdentifierTest(TempRepo):
    def run_check(self, text):
        self.write("AGENT_TASKS.md", text)
        self.commit()
        repo = status_ids.Repo(self.repo, "HEAD")
        return status_ids.check(repo, ["AGENT_TASKS.md"])

    def laps(self, races):
        self.write("data/laps-official/index.json", json.dumps({"races": [{"file": f} for f in races]}))

    def test_hanshin_jf_claim_without_identifier_stops_even_if_runbook_exists(self):
        self.write("docs/runbooks/issue-04-laps-accumulate.md", "手順")
        row = ("| 対象 | 残り | 状態 | 手順・場所 |\n|---|---|---|---|\n"
               "| #4 公式の各馬ラップ | 阪神JF分は取り込み・照合済み（2026-12-15、神）。以後 GⅠ ごと | 継続 | "
               "`docs/runbooks/issue-04-laps-accumulate.md` |\n")
        errors, _ = self.run_check(row)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("識別子", errors[0])

    def test_hanshin_jf_laps_must_be_in_the_tree_and_the_index(self):
        cell = "阪神JF分は取り込み・照合済み（成果物：`data/laps-official/2026121309050411.json`）"
        self.laps(["2026112905050812.json"])
        errors, _ = self.run_check(TABLE.format(cell=cell))
        self.assertTrue(any("提出版" in e for e in errors), errors)
        self.write("data/laps-official/2026121309050411.json", "{}")
        errors, _ = self.run_check(TABLE.format(cell=cell))
        self.assertTrue(any("index.json" in e for e in errors), errors)
        self.laps(["2026112905050812.json", "2026121309050411.json"])
        errors, _ = self.run_check(TABLE.format(cell=cell))
        self.assertEqual(errors, [])

    def test_f2_copied_completion_without_version_stops(self):
        self.write("app/treeModels.ts", "a")
        reviewed = self.commit("reviewed")
        copied = ("完了（工程3の実装、工程4の検収合格とオーナー承認、2026-12-16。"
                  "[記録](sprinters-2026-regime-video.md#水曜朝の工程4独立検収2026-12-16codex)）")
        errors, _ = self.run_check(TABLE.format(cell=copied))
        self.assertEqual(len(errors), 1, errors)
        errors, notes = self.run_check(TABLE.format(cell=f"完了（版：`{reviewed[:7]}` `app/treeModels.ts`）"))
        self.assertEqual((errors, notes), ([], []))
        self.write("app/treeModels.ts", "b")
        errors, notes = self.run_check(TABLE.format(cell=f"完了（版：`{reviewed[:7]}` `app/treeModels.ts`）"))
        self.assertEqual(errors, [])
        self.assertTrue(any("app/treeModels.ts" in n for n in notes), notes)

    def test_version_must_be_an_ancestor_and_name_existing_files(self):
        self.commit("base")
        git(self.repo, "switch", "-q", "-c", "side")
        self.write("app/x.ts", "side")
        side = self.commit("side")
        git(self.repo, "switch", "-q", "main")
        errors, _ = self.run_check(TABLE.format(cell=f"合格（版：`{side}` `AGENT_TASKS.md`）"))
        self.assertTrue(any("祖先" in e for e in errors), errors)
        base = git(self.repo, "rev-parse", "HEAD")
        for cell in (f"合格（版：`{base}` `missing.ts`）", f"合格（版：`{base}`）", "合格（版：`zzzzzzz` `a`）"):
            with self.subTest(cell=cell):
                errors, _ = self.run_check(TABLE.format(cell=cell))
                self.assertTrue(errors)

    def test_git_file_recorded_with_working_sha256_stops(self):
        # sprmix.py の改行：作業ファイルの SHA-256 は Git から取り出した版と合わない。Git 管理なら blob で書く。
        self.write("scripts/video_polish/polish/sprmix.py", "x = 1\r\n")
        digest = "5" * 64
        errors, _ = self.run_check(TABLE.format(
            cell=f"合格（保存先：`scripts/video_polish/polish/sprmix.py` sha256 `{digest}`）"))
        self.assertTrue(any("Git 管理" in e for e in errors), errors)
        errors, _ = self.run_check(TABLE.format(cell=f"合格（保存先：`outputs/video/a.mp4` sha256 `{digest}`）"))
        self.assertEqual(errors, [])
        errors, _ = self.run_check(TABLE.format(cell="合格（保存先：`outputs/video/a.mp4` sha256 `abc`）"))
        self.assertTrue(errors)

    def test_negations_plans_and_other_tables_are_not_claims(self):
        text = (TABLE.format(cell="未完了。F2 は検収待ち。完了条件は別。合格後に再実施。不合格なら戻す")
                + "\n| 日付 | 決定 |\n|---|---|\n| 2026-12-16 | 植栽承認済み |\n")
        errors, _ = self.run_check(text)
        self.assertEqual(errors, [])


class RerunListTest(TempRepo):
    def report(self, *entries):
        lines = "\n".join(json.dumps(e, ensure_ascii=False) for e in entries)
        self.write("docs/report.md", f"# 報告\n\n```paddock-checks\n{lines}\n```\n")

    def lint(self):
        self.commit()
        tree = rerun.Tree(self.repo, "HEAD")
        return rerun.lint(tree, self.repo, ["docs/report.md"])

    def test_sprmix_helper_only_on_the_production_machine_stops(self):
        self.write("scripts/video_polish/recheck.py",
                   "import sys\nsys.path.insert(0,'scripts/video_polish/polish')\nfrom sprmix import *\n")
        self.write(".gitignore", "scripts/video_polish/polish/\n")
        self.write("scripts/video_polish/polish/sprmix.py", "class Film: pass\n")  # 作業ツリーにだけある
        self.report({"id": "films", "env": "ci", "argv": ["python", "scripts/video_polish/recheck.py"]})
        errors, count = self.lint()
        self.assertEqual(count, 1)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("sprmix", errors[0])
        self.assertIn("作業ツリーにだけある", errors[0])

    def test_tracked_helpers_requirements_and_stdlib_pass(self):
        self.write("requirements.txt", "numpy==2.4.4\nopencv-python-headless==4.11.0.86\n")
        self.write("scripts/video_polish/recheck.py",
                   "import json, sys\nimport cv2 as cv\nimport numpy as np\nfrom helper import f\nfrom . import sib\n")
        self.write("scripts/video_polish/helper.py", "import os\nfrom pkg.mod import g\n")
        self.write("scripts/video_polish/sib.py", "")
        self.write("scripts/video_polish/__init__.py", "")
        self.write("pkg/__init__.py", "")
        self.write("pkg/mod.py", "def g(): pass\n")
        self.write("tests/test_recheck.py", "import unittest\n")
        self.report({"id": "films", "env": "ci", "argv": ["python", "scripts/video_polish/recheck.py"]},
                    {"id": "unit", "env": "ci", "argv": ["python", "-m", "unittest", "discover", "-s", "tests",
                                                         "-p", "test_*.py"]})
        errors, count = self.lint()
        self.assertEqual((errors, count), ([], 2))

    def test_unknown_third_party_import_stops(self):
        self.write("requirements.txt", "numpy==2.4.4\n")
        self.write("check.py", "import yaml\n")
        self.report({"id": "x", "env": "ci", "argv": ["python", "check.py"]})
        errors, _ = self.lint()
        self.assertEqual(len(errors), 1, errors)

    def test_entry_format(self):
        bad = [
            {"id": "x", "env": "gpu", "argv": ["python", "a.py"]},
            {"id": "x", "env": "ci", "argv": []},
            {"id": "x", "env": "ci", "argv": ["C:/Python314/python.exe", "a.py"]},
            {"id": "x", "env": "ci", "argv": ["/usr/bin/python3", "a.py"]},
            {"id": "x", "env": "ci", "argv": ["python"], "inputs": [{"path": "a", "sha256": "0" * 64}]},
            {"id": "x", "env": "machine", "argv": ["python"]},
            {"id": "x", "env": "machine", "argv": ["python"], "inputs": [{"path": "a", "sha256": "abc"}]},
            {"id": "x", "env": "machine", "argv": ["python"], "inputs": [{"db": "mykeiba", "last_date": "12/14", "rows": 1}]},
        ]
        for entry in bad:
            with self.subTest(entry=entry):
                with self.assertRaises(rerun.CheckError):
                    rerun.validate(entry, "r")
        rerun.validate({"id": "x", "env": "machine", "argv": ["python"], "inputs": [
            {"path": "outputs/a.mp4", "sha256": "0" * 64}, {"db": "mykeiba", "last_date": "2026-12-14", "rows": 5}]}, "r")

    def test_worktree_rerun_uses_only_the_submitted_version(self):
        self.write("check.py", "import helper\n")
        self.write("helper.py", "")
        self.report({"id": "ok", "env": "ci", "argv": ["python", "check.py"]})
        sha = self.commit()
        cwd = os.getcwd()
        os.chdir(self.repo)
        try:
            env_backup = {k: os.environ.get(k) for k in ENV if k.startswith("GIT_")}
            os.environ.update({k: v for k, v in ENV.items() if k.startswith("GIT_")})
            rerun.worktree(str(self.repo), sha, "docs/report.md", None)
            # helper.py が提出版から消えると、作業ツリーに残っていても止まる。
            self.write(".gitignore", "helper.py\n")
            git(self.repo, "rm", "-q", "--cached", "helper.py")
            sha2 = self.commit("drop helper")
            with self.assertRaises(rerun.CheckError):
                rerun.worktree(str(self.repo), sha2, "docs/report.md", None)
        finally:
            os.chdir(cwd)
            for k, v in env_backup.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertEqual(git(self.repo, "worktree", "list").count("\n"), 0)


class ReviewBindingTest(unittest.TestCase):
    def test_review_line_must_name_the_current_head(self):
        head, old = "a" * 40, "b" * 40
        self.assertIsNone(binding.judge(f"説明\n\n検収: {head}\n", head))
        self.assertIsNone(binding.judge(f"検収: {old}\n検収：{head}", head))
        self.assertIn("未検収", binding.judge("説明だけ", head))
        self.assertIn("未検収", binding.judge(None, head))
        self.assertIn("違う", binding.judge(f"検収: {head}\n検収: {old}", head))
        self.assertIn("違う", binding.judge(f"検収: {old}", head))
        self.assertIn("未検収", binding.judge(f"検収: {head[:7]}", head))
        self.assertIn("不正", binding.judge(f"検収: {head}", "main"))

    def test_cli_reads_body_from_environment_only(self):
        head = "c" * 40
        script = ROOT / "scripts/check_review_binding.py"
        env = os.environ | {"PR_BODY": f"検収: {head}"}
        ok = subprocess.run([sys.executable, "-I", script, "--head", head, "--body-env", "PR_BODY"],
                            env=env, capture_output=True)
        self.assertEqual(ok.returncode, 0, ok.stderr)
        env.pop("PR_BODY")
        missing = subprocess.run([sys.executable, "-I", script, "--head", head, "--body-env", "PR_BODY"],
                                 env=env, capture_output=True)
        self.assertNotEqual(missing.returncode, 0)


class SessionReportTest(TempRepo):
    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", ROOT / "scripts/session_report.py", *args], cwd=self.repo,
                              env=ENV, capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_end_separates_inherited_and_session_changes_and_stops_on_unrecorded_dependency(self):
        origin = self.repo.parent / "origin.git"
        git(self.repo.parent, "init", "-q", "--bare", str(origin))
        self.write("README.md", "x")
        self.commit()
        git(self.repo, "remote", "add", "origin", str(origin))
        git(self.repo, "push", "-q", "-u", "origin", "main")
        self.write("notes-before.txt", "着手前から")
        record = self.repo.parent / "start.json"
        started = self.cli("start", "--out", str(record))
        self.assertEqual(started.returncode, 0, started.stderr)
        self.assertEqual(self.cli("start", "--out", str(self.repo / "inside.json")).returncode, 1)
        self.write("docs/answer.md", "[原稿](review.md) と `scripts/tool.py`")
        self.write("docs/review.md", "未収録の原稿")
        git(self.repo, "add", "docs/answer.md")
        git(self.repo, "commit", "-q", "-m", "answer only")
        ended = self.cli("end", "--start", str(record))
        self.assertEqual(ended.returncode, 1, ended.stdout)
        out = ended.stdout
        self.assertIn("docs/answer.md", out.split("## 着手前からの差分")[0])
        self.assertIn("notes-before.txt", out.split("## 着手前からの差分")[1].split("##")[0])
        self.assertIn("docs/answer.md → docs/review.md：未収録", out)
        self.assertIn("未 push", out)
        git(self.repo, "add", "docs/review.md")
        git(self.repo, "commit", "-q", "-m", "review too")
        git(self.repo, "push", "-q", "origin", "main")
        (self.repo / "notes-before.txt").unlink()
        ended = self.cli("end", "--start", str(record))
        self.assertEqual(ended.returncode, 0, ended.stdout + ended.stderr)
        self.assertIn("push 済み", ended.stdout)

    def test_branch_without_upstream_is_listed(self):
        self.commit()
        git(self.repo, "branch", "local-only")
        record = self.repo.parent / "start.json"
        self.assertEqual(self.cli("start", "--out", str(record)).returncode, 0)
        ended = self.cli("end", "--start", str(record), "--no-fetch")
        self.assertIn("| local-only | - | 追跡先なし |", ended.stdout)
        self.assertNotEqual(ended.returncode, 0)


if __name__ == "__main__":
    unittest.main()
