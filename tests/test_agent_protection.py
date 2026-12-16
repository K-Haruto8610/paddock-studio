"""main 保護のオフライン試験。実際の gh、認証情報、リポジトリには接続しない。"""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/protect_main.py"
SPEC = importlib.util.spec_from_file_location("protect_main", SCRIPT)
gate = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(gate)
REPO = "K-Haruto8610/paddock-studio"
SHA = "a" * 40
WORKFLOW = "actions/workflows/agent-discipline.yml"
SUITE = f"{WORKFLOW}/runs?check_suite_id=123&head_sha={SHA}&event=push&branch=main"
RUNS = f"commits/{SHA}/check-runs?filter=latest&per_page=100"
LIST = "rulesets?per_page=100&page=1"
EFFECTIVE = "rules/branches/main?per_page=100&page=1"
SOURCE = {"source": REPO, "source_type": "Repository"}
ROW = {"name": "agent-discipline-main", "id": 42, **SOURCE}


def responses():
    return {
        "": {"full_name": REPO, "id": 1461331957, "private": False, "default_branch": "main",
             "archived": False, "disabled": False, "permissions": {"admin": True}},
        "branches/main": {"name": "main", "commit": {"sha": SHA}},
        WORKFLOW: {"id": 99, "state": "active", "path": ".github/workflows/agent-discipline.yml"},
        RUNS: {"total_count": 2, "check_runs": [
            {"name": name, "app": {"slug": "github-actions", "id": 15368}, "head_sha": SHA,
             "check_suite": {"id": 123}, "conclusion": result}
            for name, result in (("tests", "success"), ("freshness", "skipped"))]},
        SUITE: {"total_count": 1, "workflow_runs": [
            {"workflow_id": 99, "check_suite_id": 123, "head_sha": SHA, "head_branch": "main", "event": "push"}]},
        LIST: [{"id": 7, "name": "unrelated"}],
        "rulesets/42": {**deepcopy(gate.RULESET), **ROW},
        EFFECTIVE: [{"ruleset_id": 7, "type": "required_signatures"}] + [
            {**rule, "ruleset_id": 42, "ruleset_source": REPO, "ruleset_source_type": "Repository"}
            for rule in deepcopy(gate.RULESET["rules"])],
    }


class MainProtectionTest(unittest.TestCase):
    def exercise(self, data, argv, *, success, posts, failure=None):
        writes = []
        reads = []

        def gh(args, *, cwd, input, capture_output, timeout):
            self.assertTrue(gate.GH.is_absolute())
            self.assertEqual(cwd, gate.GH.parent)
            self.assertTrue(capture_output)
            self.assertGreater(timeout, 0)
            self.assertEqual(args[:5], [str(gate.GH), "api", "--hostname", "github.com", "--method"])
            method = args[5]
            base = "/repos/" + REPO
            path = next(a for a in args if a.startswith(base))
            self.assertTrue(path == base or path.startswith(base + "/"))
            path = path[len(base):].lstrip("/")
            if method == "GET":
                self.assertIsNone(input)
                reads.append(path)
                result = data[path]
            else:
                self.assertEqual((method, path), ("POST", "rulesets"))
                self.assertEqual(args[-2:], ["--input", "-"])
                writes.append(json.loads(input))
                data[LIST].append(ROW)
                result = {"id": 42}
            if failure == method:
                return subprocess.CompletedProcess(args, 1, b"secret-response", b"secret-error")
            return subprocess.CompletedProcess(args, 0, json.dumps(result).encode(), b"")

        output = io.StringIO()
        with patch.object(gate.subprocess, "run", side_effect=gh), patch.object(gate.time, "sleep"), \
                redirect_stdout(output), redirect_stderr(output):
            status = gate.main(argv)
        self.assertEqual(status, 0 if success else 1, output.getvalue())
        self.assertNotIn("secret", output.getvalue())
        self.assertEqual(len(writes), posts)
        return reads, writes

    def test_dry_run_never_posts(self):
        self.exercise(responses(), [], success=True, posts=0)
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()), \
                patch.object(gate.subprocess, "run", side_effect=AssertionError):
            gate.main(["--app"])

    def test_create_only_the_required_rules_and_read_back(self):
        data = responses()
        reads, writes = self.exercise(data, ["--apply"], success=True, posts=1)
        self.assertEqual(reads.count(LIST), 2)
        self.assertIn("rulesets/42", reads)
        self.assertIn(EFFECTIVE, reads)
        body, = writes
        self.assertEqual(body["name"], ROW["name"])
        self.assertEqual(body["enforcement"], "active")
        self.assertEqual(body["target"], "branch")
        self.assertEqual(body["conditions"], {"ref_name": {"include": ["refs/heads/main"], "exclude": []}})
        self.assertEqual(body["bypass_actors"], [])
        self.assertCountEqual([rule["type"] for rule in body["rules"]],
                              ["deletion", "non_fast_forward", "pull_request", "required_status_checks"])
        rules = {rule["type"]: rule.get("parameters") for rule in body["rules"]}
        self.assertEqual(rules["pull_request"]["required_approving_review_count"], 0)
        checks = rules["required_status_checks"]
        self.assertIs(checks["strict_required_status_checks_policy"], True)
        self.assertIs(checks["do_not_enforce_on_create"], False)
        self.assertCountEqual(checks["required_status_checks"], [
            {"context": "tests", "integration_id": 15368}, {"context": "freshness", "integration_id": 15368}])

    def test_same_ruleset_on_later_page_is_read_only_even_with_apply(self):
        data = responses()
        data[LIST] = [{"name": f"other-{i}"} for i in range(100)]
        data[LIST[:-1] + "2"] = [ROW]
        data["rulesets/42"]["rules"].reverse()
        data[EFFECTIVE].reverse()
        reads, _ = self.exercise(data, ["--apply"], success=True, posts=0)
        self.assertIn(EFFECTIVE, reads)

    def test_only_inactive_optional_review_settings_are_equivalent(self):
        data = responses()
        data[LIST].append(ROW)
        params = next(r["parameters"] for r in data["rulesets/42"]["rules"] if r["type"] == "pull_request")
        params.update(required_reviewers=[], require_extra_approval_for_unattributed_changes=False,
                      dismissal_restriction={"enabled": False, "allowed_actors": []})
        self.exercise(data, ["--apply"], success=True, posts=0)
        params["dismissal_restriction"]["enabled"] = True
        self.exercise(data, ["--apply"], success=False, posts=0)
        params["dismissal_restriction"]["enabled"] = False
        params["required_reviewers"].append({"minimum_approvals": 1})
        self.exercise(data, ["--apply"], success=False, posts=0)

    def test_auth_target_and_workflow_must_be_verified_before_writing(self):
        for path, changes in (
            ("", {"id": 1}), ("", {"full_name": "wrong/repository"}), ("", {"private": True}),
            ("", {"default_branch": "other"}), ("", {"permissions": {"admin": False}}),
            ("", {"permissions": {}}), ("branches/main", {"name": "wrong"}),
            (WORKFLOW, {"state": "disabled_manually"}), (WORKFLOW, {"id": 77}), (SUITE, {"total_count": 0}),
            (RUNS, {"total_count": 9}),
        ):
            with self.subTest(path=path, changes=changes):
                data = responses()
                data[path].update(changes)
                self.exercise(data, ["--apply"], success=False, posts=0)

    def test_checks_cannot_be_missing_duplicated_or_from_another_app_or_suite(self):
        for changes in ({"name": "other"}, {"name": "tests"}, {"head_sha": "b" * 40},
                        {"app": {"id": 1, "slug": "github-actions"}},
                        {"app": {"id": 15368, "slug": "other"}}, {"check_suite": {"id": 88}}):
            with self.subTest(changes=changes):
                data = responses()
                data[RUNS]["check_runs"][1].update(changes)
                self.exercise(data, ["--apply"], success=False, posts=0)

    def test_same_name_with_different_owner_or_duplicate_is_a_stop(self):
        for rows in ([ROW, ROW], [{**ROW, "source_type": "Organization"}],
                     [{**ROW, "source": "other/repo"}], [{**ROW, "name": ROW["name"].upper()}]):
            with self.subTest(rows=rows):
                data = responses()
                data[LIST] = rows
                self.exercise(data, ["--apply"], success=False, posts=0)

    def test_never_replaces_different_or_incomplete_configuration(self):
        for changes in ({"target": "tag"}, {"enforcement": "evaluate"}, {"conditions": {}}, {"rules": []},
                        {"bypass_actors": [{"actor_type": "DeployKey"}]}, {"id": 43}, {"source": "other/repo"}):
            with self.subTest(changes=changes):
                data = responses()
                data[LIST].append(ROW)
                data["rulesets/42"].update(changes)
                self.exercise(data, ["--apply"], success=False, posts=0)
        data = responses()
        data[LIST].append(ROW)
        del data["rulesets/42"]["bypass_actors"]
        self.exercise(data, ["--apply"], success=False, posts=0)

    def test_failed_verification_never_retries_a_post(self):
        data = responses()
        data[EFFECTIVE].pop()
        self.exercise(data, ["--apply"], success=False, posts=1)
        self.exercise(data, [], success=False, posts=0)
        data = responses()
        data[EFFECTIVE][-1]["parameters"]["strict_required_status_checks_policy"] = False
        self.exercise(data, ["--apply"], success=False, posts=1)
        data = responses()
        data[EFFECTIVE][-1]["ruleset_id"] = 99
        self.exercise(data, ["--apply"], success=False, posts=1)

    def test_gh_failure_does_not_expose_output(self):
        self.exercise(responses(), ["--apply"], success=False, posts=0, failure="GET")
        self.exercise(responses(), ["--apply"], success=False, posts=1, failure="POST")
