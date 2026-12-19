"""進捗CLIの検査。更新対象は一時フォルダー内のコピーに限る。"""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


HERE = Path(__file__).resolve().parent


class ProgressTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.file = Path(folder.name) / "progress.json"
        data = json.loads((HERE / "progress.json").read_bytes())
        # 実際の作業が進んだ後も、検査用のコピーだけは未着手から始める。
        data["previous_snapshot"] = None
        for task in data["tasks"].values():
            task.update(
                status="未着手", owner=None, updated_at=None, confirmation=None,
                handoff=dict.fromkeys(task["handoff"]) | {"next": "照合する"},
            )
            if "contributors" in task:
                task["contributors"] = []
        self.file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        self.artifact = self.file.parent / "本番に使わない検査用の記録.txt"
        self.artifact.write_text("検査用", encoding="utf-8")

    def cli(self, *args, reject=False):
        before = self.file.read_bytes()
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", HERE / "progress.py",
             "--file", self.file, *args],
            cwd=self.file.parent, capture_output=True, encoding="utf-8", timeout=15,
        )
        if reject:
            self.assertEqual(self.file.read_bytes(), before, args)
            self.assertNotEqual(result.returncode, 0, args)
            self.assertNotIn("Traceback", result.stderr, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def tasks(self):
        return json.loads(self.file.read_bytes())["tasks"]

    def start(self, key, *args, owner="担当甲", reject=False):
        self.cli("start", key, "--owner", owner, "--confirm", "検査用の確認", *args, reject=reject)

    def done(self, key, *args, owner="担当甲", version="0123456789ab", reject=False):
        self.cli("done", key, "--owner", owner, "--artifact", self.artifact, "--version", version,
                 "--check", "照合", "--next", "次の工程へ", *args, reject=reject)

    def test_race_branches_and_reopen(self):
        race = "2026122009050611"
        self.start("V0", "--race", race, reject=True)
        self.cli("start", "A1", "--owner", "担当甲", reject=True)
        self.start("A1")
        self.done("A1")
        self.start("A2")
        self.done("A2", version="daa310f0d219", reject=True)
        self.done("A2")
        self.start("A5")  # A3・A4・撮影を待たず、確定後に採点できる。
        self.done("A5", version="deadbeef0000", reject=True)
        self.done("A5")
        self.start("V0", "--race", race)
        self.done("V0", "--route", "plan")
        self.start("V2", reject=True)
        self.start("A3")
        self.cli("reopen", "A2", "--reason", "入力変更", reject=True)
        self.cli("hold", "A3", "--owner", "担当甲", "--reason", "変更", "--resume", "更新後")
        self.cli("reopen", "A2", "--reason", "入力変更")
        data = json.loads(self.file.read_bytes())
        old = json.loads((self.file.parent / data["previous_snapshot"]).read_bytes())
        self.assertEqual(old["tasks"]["V0"]["handoff"]["race_id"], race)
        for key in ("A2", "A3", "A5", "V0"):
            self.assertEqual(data["tasks"][key]["status"], "未着手")
        self.assertEqual(data["tasks"]["A1"]["status"], "完了")

    def test_camera_and_independence(self):
        self.start("V0", "--race", "2026121309050411")
        self.done("V0", "--route", "camera")
        self.assertIn("対象外", self.cli("show", "V1"))
        self.start("V1", reject=True)
        self.start("V2")
        self.done("V2")
        self.start("V3", owner="交代前")
        self.cli("hold", "V3", "--owner", "交代前", "--reason", "中断", "--resume", "交代")
        self.start("V3")
        self.done("V3")
        self.start("V4", owner=" 交代前 ", reject=True)
        self.start("V4", owner="担当甲", reject=True)
        self.start("V4", owner="担当乙")
        self.done("V4", owner="担当乙")
        self.cli("reopen", "V0", "--reason", "別の依頼")
        self.assertEqual(self.tasks()["V3"]["contributors"], [])
        self.assertIsNone(self.tasks()["V0"]["handoff"]["race_id"])
        self.start("V0")
        self.done("V0", "--race", "2026121309050411", "--route", "plan")
        self.start("V2", reject=True)
        self.start("V1")
        self.done("V1")
        self.start("V2")

    def test_locked_and_malformed_board(self):
        lock = self.file.with_suffix(".json.lock")
        lock.touch()
        self.start("D1", reject=True)
        self.assertTrue(lock.exists())
        lock.unlink()
        data = json.loads(self.file.read_bytes())
        del data["previous_snapshot"]
        self.file.write_text(json.dumps(data), encoding="utf-8")
        self.start("D1", reject=True)

    def test_dependencies_match_diagram(self):
        tasks = self.tasks()
        source = (HERE / "workflow.md").read_text(encoding="utf-8").split("```mermaid")[1].split("```")[0]
        nodes = re.findall(r'\b([DAV]\d)\("', source)
        self.assertCountEqual(nodes, tasks)
        arrows = re.findall(r'^\s*([DAV]\d)\s+(?:-->|-\.->)\|[^|]+\|\s*([DAV]\d)', source, re.M)
        edges = {(dep, key) for key, t in tasks.items()
                 for field in ("depends_on", "if_asahi", "if_plan") for dep in t.get(field, [])}
        # D3 は図の D1 → D2 → D3 に沿い、D1の相手表も直接参照する。
        self.assertEqual(edges, set(arrows) | {("D1", "D3")})
        self.assertEqual(tasks["A5"]["depends_on"], ["A2"])

    def test_note_and_cycle(self):
        self.start("D1")
        self.cli("note", "D1", "--owner", "担当甲", "--next", "⑮を確認", "--check", "④を確認")
        view = self.cli("show", "D1")
        self.assertIn("⑮を確認", view)
        self.assertIn("④を確認", view)
        data = json.loads(self.file.read_bytes())
        data["tasks"]["D2"]["depends_on"].append("D3")
        self.file.write_text(json.dumps(data), encoding="utf-8")
        self.cli("check", reject=True)

    def test_handoff(self):
        self.cli("check")
        before = self.tasks()
        self.cli("start", "D1", "--owner", "担当甲")
        self.cli("hold", "D1", "--owner", "担当甲", "--reason", "集計に欠け", "--resume", "17組そろう")
        held = self.tasks()["D1"]
        self.assertEqual(held["status"], "保留")
        self.assertEqual(held["handoff"]["reason"], "集計に欠け")
        self.assertEqual(held["handoff"]["resume_when"], "17組そろう")
        self.cli("start", "D1", "--owner", "担当乙", "--confirm", "17組確認")
        current = self.tasks()["D1"]
        self.assertEqual((current["status"], current["owner"]), ("作業中", "担当乙"))
        self.cli("note", "D1", "--owner", "担当甲", "--next", "古い担当の追記", reject=True)
        artifact = self.file.parent / "相手の表.md"
        artifact.write_text("検査用の表", encoding="utf-8")
        self.cli("done", "D1", "--owner", "担当乙", "--artifact", artifact, "--version", "検査版123",
                 "--check", "2行照合", "--next", "D2の順位を比較")
        after = self.tasks()
        self.assertEqual(after.pop("D1")["status"], "完了")
        before.pop("D1")
        self.assertEqual(after, before)
        view = self.cli("show", "D2")
        self.assertIn(artifact.name, view)
        self.assertIn("検査版123", view)
        self.cli("start", "D2", "--owner", "担当丙")

    def test_rejects_invalid_updates(self):
        self.cli("start", "D2", "--owner", "担当甲", reject=True)
        self.cli("start", "D9", "--owner", "担当甲", reject=True)
        self.cli("start", "D1", "--owner", "担当甲")
        self.cli("start", "D1", "--owner", "担当乙", reject=True)
        self.cli("done", "D1", "--owner", "担当甲", "--version", "検査版", "--next", "D2", reject=True)

    def test_invalid_data_is_preserved(self):
        data = json.loads(self.file.read_bytes())
        data["tasks"]["D1"]["status"] = "不明な状態"
        for text in (json.dumps(data), '{"tasks":'):
            with self.subTest(prefix=text[:32]):
                self.file.write_text(text, encoding="utf-8")
                self.cli("start", "D1", "--owner", "担当甲", reject=True)


if __name__ == "__main__":
    unittest.main()
