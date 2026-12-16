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
RUNS = f"commits/{SHA}/check-runs?filter=latest&per_page=100"
LIST = "rulesets?per_page=100&page=1"
EFFECTIVE = "rules/branches/main?per_page=100&page=1"
SOURCE = {"source": REPO, "source_type": "Repository"}
# 名前 → (ワークフロー, ワークフロー ID, check suite ID, 既存の場合の ruleset ID)
LAYOUT = {"agent-discipline-main": ("agent-discipline.yml", 99, 123, 42),
          "product-ci-main": ("ci.yml", 98, 124, 43),
          "review-binding-main": ("review-binding.yml", 97, 125, 44)}
SPEC = {spec["name"]: spec for spec in gate.SPECS}
ROWS = {name: {"name": name, "id": rid, **SOURCE} for name, (_, _, _, rid) in LAYOUT.items()}
ROW = ROWS["agent-discipline-main"]
WORKFLOW = "actions/workflows/agent-discipline.yml"
SUITE = f"{WORKFLOW}/runs?check_suite_id=123&head_sha={SHA}&event=push&branch=main"
CI_WORKFLOW = "actions/workflows/ci.yml"


def suite_path(workflow, suite):
    return f"actions/workflows/{workflow}/runs?check_suite_id={suite}&head_sha={SHA}&event=push&branch=main"


def responses():
    data = {
        "": {"full_name": REPO, "id": 1461331957, "private": False, "default_branch": "main",
             "archived": False, "disabled": False, "permissions": {"admin": True}},
        "branches/main": {"name": "main", "commit": {"sha": SHA}},
        RUNS: {"total_count": 0, "check_runs": []},
        LIST: [{"id": 7, "name": "unrelated"}],
        EFFECTIVE: [{"ruleset_id": 7, "type": "required_signatures"}],
    }
    for name, (workflow, wid, suite, rid) in LAYOUT.items():
        data[f"actions/workflows/{workflow}"] = {"id": wid, "state": "active", "path": f".github/workflows/{workflow}"}
        for check in SPEC[name]["checks"]:
            result = "skipped" if check in ("freshness", "review-binding") else "success"
            data[RUNS]["check_runs"].append({"name": check, "app": {"slug": "github-actions", "id": 15368},
                                             "head_sha": SHA, "check_suite": {"id": suite}, "conclusion": result})
        data[suite_path(workflow, suite)] = {"total_count": 1, "workflow_runs": [
            {"workflow_id": wid, "check_suite_id": suite, "head_sha": SHA, "head_branch": "main", "event": "push"}]}
        data[f"rulesets/{rid}"] = {**deepcopy(gate.ruleset(SPEC[name])), **ROWS[name]}
        data[EFFECTIVE] += [{**rule, "ruleset_id": rid, "ruleset_source": REPO, "ruleset_source_type": "Repository"}
                            for rule in deepcopy(SPEC[name]["rules"])]
    data[RUNS]["total_count"] = len(data[RUNS]["check_runs"])
    return data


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
                body = json.loads(input)
                writes.append(body)
                data[LIST].append(ROWS[body["name"]])
                result = {"id": ROWS[body["name"]]["id"]}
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
        reads, writes = self.exercise(data, ["--apply"], success=True, posts=3)
        self.assertEqual(reads.count(LIST), 4)
        for rid in (42, 43, 44):
            self.assertIn(f"rulesets/{rid}", reads)
        self.assertIn(EFFECTIVE, reads)
        bodies = {body["name"]: body for body in writes}
        self.assertEqual(set(bodies), set(LAYOUT))
        for name, body in bodies.items():
            self.assertEqual(body["enforcement"], "active")
            self.assertEqual(body["target"], "branch")
            self.assertEqual(body["conditions"], {"ref_name": {"include": ["refs/heads/main"], "exclude": []}})
            self.assertEqual(body["bypass_actors"], [])
            rules = {rule["type"]: rule.get("parameters") for rule in body["rules"]}
            checks = rules["required_status_checks"]
            self.assertIs(checks["strict_required_status_checks_policy"], True)
            self.assertIs(checks["do_not_enforce_on_create"], False)
            self.assertCountEqual(checks["required_status_checks"],
                                  [{"context": c, "integration_id": 15368} for c in SPEC[name]["checks"]])
        main_rules = {rule["type"]: rule.get("parameters") for rule in bodies["agent-discipline-main"]["rules"]}
        self.assertCountEqual(main_rules, ["deletion", "non_fast_forward", "pull_request", "required_status_checks"])
        self.assertEqual(main_rules["pull_request"]["required_approving_review_count"], 0)
        self.assertEqual([r["type"] for r in bodies["product-ci-main"]["rules"]], ["required_status_checks"])

    def test_existing_protection_is_kept_and_product_rules_are_added(self):
        data = responses()
        data[LIST].append(ROW)
        reads, writes = self.exercise(data, ["--apply"], success=True, posts=2)
        self.assertEqual({body["name"] for body in writes}, {"product-ci-main", "review-binding-main"})
        self.assertIn("rulesets/42", reads)

    def test_expanded_github_rules_allow_only_missing_rulesets_to_be_created(self):
        data = responses()
        data[LIST].append(ROW)
        for rules in (data["rulesets/42"]["rules"], data[EFFECTIVE]):
            params = next(r["parameters"] for r in rules if r["type"] == "pull_request")
            params.update(required_approving_review_count=0, require_last_push_approval=False,
                          required_reviewers=[], require_extra_approval_for_unattributed_changes=True)
            params["allowed_merge_methods"].reverse()
            rules.reverse()
        self.exercise(data, [], success=True, posts=0)
        _, writes = self.exercise(data, ["--apply"], success=True, posts=2)
        self.assertEqual({body["name"] for body in writes}, {"product-ci-main", "review-binding-main"})
        self.exercise(data, ["--apply"], success=True, posts=0)

    def test_product_checks_must_come_from_their_own_workflow_run(self):
        for changes in ({"check_suite": {"id": 123}}, {"head_sha": "b" * 40},
                        {"app": {"id": 1, "slug": "github-actions"}}, {"name": "test"}):
            with self.subTest(changes=changes):
                data = responses()
                product = next(r for r in data[RUNS]["check_runs"] if r["name"] == "product-ci")
                product.update(changes)
                self.exercise(data, ["--apply"], success=False, posts=0)
        data = responses()
        data[CI_WORKFLOW]["state"] = "disabled_manually"
        self.exercise(data, ["--apply"], success=False, posts=0)

    def test_same_ruleset_on_later_page_is_read_only_even_with_apply(self):
        data = responses()
        data[LIST] = [{"name": f"other-{i}"} for i in range(100)]
        data[LIST[:-1] + "2"] = list(ROWS.values())
        data["rulesets/42"]["rules"].reverse()
        data[EFFECTIVE].reverse()
        reads, _ = self.exercise(data, ["--apply"], success=True, posts=0)
        self.assertIn(EFFECTIVE, reads)

    def test_only_inactive_optional_review_settings_are_equivalent(self):
        data = responses()
        data[LIST] += ROWS.values()
        params = next(r["parameters"] for r in data["rulesets/42"]["rules"] if r["type"] == "pull_request")
        params.update(required_reviewers=[], require_extra_approval_for_unattributed_changes=False,
                      dismissal_restriction={"enabled": False, "allowed_actors": []})
        self.exercise(data, ["--apply"], success=True, posts=0)
        params["dismissal_restriction"]["enabled"] = True
        self.exercise(data, ["--apply"], success=False, posts=0)
        params["dismissal_restriction"]["enabled"] = False
        params["required_reviewers"].append({"minimum_approvals": 1})
        self.exercise(data, ["--apply"], success=False, posts=0)

    def test_extra_approval_matters_when_approvals_are_required(self):
        params = {"required_approving_review_count": 1, "require_last_push_approval": False}
        rule = {"type": "pull_request", "parameters": params}
        extra = {**params, "require_extra_approval_for_unattributed_changes": True}
        self.assertNotEqual(gate.canonical(rule), gate.canonical({**rule, "parameters": extra}))

    def test_review_changes_in_either_response_stop_creation(self):
        for changes in (
            {"require_last_push_approval": True},
            {"require_extra_approval_for_unattributed_changes": 1},
            {"require_extra_approval_for_unattributed_changes": 0},
            {"required_approving_review_count": 1},
            {"allowed_merge_methods": ["merge", "squash"]},
            {"unknown_review_requirement": True},
        ):
            for path in ("rulesets/42", EFFECTIVE):
                with self.subTest(path=path, changes=changes):
                    data = responses()
                    data[LIST].append(ROW)
                    rules = data[EFFECTIVE] if path == EFFECTIVE else data[path]["rules"]
                    params = next(r["parameters"] for r in rules if r["type"] == "pull_request")
                    params["require_extra_approval_for_unattributed_changes"] = True
                    params.update(changes)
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
                data[LIST] += ROWS.values()
                data["rulesets/42"].update(changes)
                self.exercise(data, ["--apply"], success=False, posts=0)
        data = responses()
        data[LIST] += ROWS.values()
        del data["rulesets/42"]["bypass_actors"]
        self.exercise(data, ["--apply"], success=False, posts=0)

    def test_existing_product_ruleset_with_other_checks_is_a_stop(self):
        data = responses()
        # 先頭の agent-discipline-main が未作成でも、既存設定の不一致を先に検出する。
        data[LIST].append(ROWS["product-ci-main"])
        rule = data["rulesets/43"]["rules"][0]["parameters"]
        rule["required_status_checks"] = [{"context": "test", "integration_id": 15368}]
        self.exercise(data, ["--apply"], success=False, posts=0)

    def test_failed_verification_never_retries_a_post(self):
        data = responses()
        data[EFFECTIVE].pop()
        self.exercise(data, ["--apply"], success=False, posts=3)
        self.exercise(data, [], success=False, posts=0)
        data = responses()
        data[EFFECTIVE][-1]["parameters"]["strict_required_status_checks_policy"] = False
        self.exercise(data, ["--apply"], success=False, posts=3)
        data = responses()
        data[EFFECTIVE][-1]["ruleset_id"] = 99
        self.exercise(data, ["--apply"], success=False, posts=3)

    def test_gh_failure_does_not_expose_output(self):
        self.exercise(responses(), ["--apply"], success=False, posts=0, failure="GET")
        self.exercise(responses(), ["--apply"], success=False, posts=1, failure="POST")
