"""main 専用の GitHub ruleset を点検する。--apply のときだけ新規作成する。"""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time


GH = Path(r"C:\Program Files\GitHub CLI\gh.exe") if os.name == "nt" else Path("/usr/bin/gh")
REPO = "K-Haruto8610/paddock-studio"
REPO_ID = 1461331957
ACTIONS_ID = 15368
CHECKS = ("tests", "freshness")
NAME = "agent-discipline-main"
WORKFLOW = "agent-discipline.yml"
RULESET = {
    "name": NAME,
    "target": "branch",
    "enforcement": "active",
    "bypass_actors": [],
    "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
    "rules": [
        {"type": "deletion"},
        {"type": "non_fast_forward"},
        {"type": "pull_request", "parameters": {
            "required_approving_review_count": 0,
            "dismiss_stale_reviews_on_push": False,
            "require_code_owner_review": False,
            "require_last_push_approval": False,
            "required_review_thread_resolution": False,
            "allowed_merge_methods": ["merge", "squash", "rebase"],
        }},
        {"type": "required_status_checks", "parameters": {
            "strict_required_status_checks_policy": True,
            "do_not_enforce_on_create": False,
            "required_status_checks": [
                {"context": name, "integration_id": ACTIONS_ID} for name in CHECKS
            ],
        }},
    ],
}


class ProtectionError(Exception):
    pass


def require(ok, message):
    if not ok:
        raise ProtectionError(message)


def identifier(value):
    require(type(value) is int and value > 0, "GitHub ID が不正です")
    return value


class GitHub:
    """認証済み gh を直列に使う。読み取り結果はこの処理の間だけ保持する。"""

    def __init__(self):
        self.cache = {}
        self.next_request = 0

    def _request(self, path, *, create=False):
        method = "POST" if create else "GET"
        args = [str(GH), "api", "--hostname", "github.com", "--method", method,
                "-H", "Accept: application/vnd.github+json",
                "-H", "X-GitHub-Api-Version: 2026-03-10", f"/repos/{REPO}/{path}".rstrip("/")]
        body = None
        if create:
            require(path == "rulesets", "ruleset 新規作成以外の変更はできません")
            args += ["--input", "-"]
            body = json.dumps(RULESET).encode()
        wait = self.next_request - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            result = subprocess.run(args, cwd=GH.parent, input=body, capture_output=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            raise ProtectionError(f"gh api {method} の起動失敗またはタイムアウト") from None
        self.next_request = time.monotonic() + 2.5
        # gh の診断や API 応答には認証・アカウント情報を含み得るため転記しない。
        require(result.returncode == 0, f"gh api {method} {path or 'repository'} 失敗。認証と権限を確認してください")
        try:
            return json.loads(result.stdout)
        except ValueError:
            raise ProtectionError(f"gh api {method} の応答が JSON ではありません") from None

    def get(self, path):
        if path not in self.cache:
            self.cache[path] = self._request(path)
        return self.cache[path]

    def pages(self, path):
        page = 1
        while True:
            rows = self.get(f"{path}?per_page=100&page={page}")
            require(isinstance(rows, list) and len(rows) <= 100, "GitHub の一覧が不正です")
            yield from rows
            if len(rows) < 100:
                return
            page += 1

    def create(self):
        self.cache.clear()
        return identifier(self._request("rulesets", create=True)["id"])


def check_target(api):
    repo = api.get("")
    require(repo["full_name"] == REPO and identifier(repo["id"]) == REPO_ID
            and repo["private"] is False and repo["default_branch"] == "main"
            and repo["archived"] is False and repo["disabled"] is False,
            "対象の公開リポジトリ・既定ブランチ・稼働状態が一致しません")
    # permissions は認証済みの呼び出し元についてのみ返る。
    require(isinstance(repo.get("permissions"), dict) and repo["permissions"].get("admin") is True,
            "認証済みの admin 権限が必要です")
    branch = api.get("branches/main")
    sha = branch["commit"]["sha"]
    require(branch["name"] == "main" and re.fullmatch("[0-9a-f]{40}", sha), "main の先端が不正です")
    return sha


def check_workflow(api, sha):
    workflow = api.get(f"actions/workflows/{WORKFLOW}")
    require(workflow["state"] == "active" and workflow["path"] == f".github/workflows/{WORKFLOW}",
            "agent-discipline が有効ではありません")
    result = api.get(f"commits/{sha}/check-runs?filter=latest&per_page=100")
    runs = result["check_runs"]
    require(isinstance(runs, list) and result["total_count"] == len(runs), "check-run 一覧が不完全です")
    suites = set()
    for name in CHECKS:
        matches = [r for r in runs if r["name"] == name]
        require(len(matches) == 1, f"main の {name} が欠落または重複しています")
        run = matches[0]
        require(run["head_sha"] == sha and run["app"]["slug"] == "github-actions"
                and identifier(run["app"]["id"]) == ACTIONS_ID, f"{name} の SHA または発行元が異なります")
        suites.add(identifier(run["check_suite"]["id"]))
    # push 時は freshness が skipped になる。ここでは検査名と発行元を照合する。
    require(len(suites) == 1, "必須チェックが別々の実行に属しています")
    suite = suites.pop()
    data = api.get(f"actions/workflows/{WORKFLOW}/runs?check_suite_id={suite}&head_sha={sha}&event=push&branch=main")
    require(data["total_count"] == len(data["workflow_runs"]) == 1, "該当する workflow 実行が一意ではありません")
    run = data["workflow_runs"][0]
    require(run["check_suite_id"] == suite and run["workflow_id"] == identifier(workflow["id"])
            and run["head_sha"] == sha and run["head_branch"] == "main" and run["event"] == "push",
            "必須チェックが agent-discipline の main 実行に属していません")


def find_ruleset(api):
    # 親組織を含めて検索する。同名でも他の設定を編集・上書きしない。
    found = []
    for row in api.pages("rulesets"):
        name = row["name"].strip()
        require(name, "ruleset 名が空です")
        if name.casefold() == NAME:
            found.append(row)
    if not found:
        return None
    require(len(found) == 1, "同名の ruleset が複数あります")
    row = found[0]
    require(row["name"] == NAME and row["source_type"] == "Repository" and row["source"] == REPO,
            "同名 ruleset の名前または設定元が異なります")
    return identifier(row["id"])


def canonical(value):
    """配列順を無視し、件数、重複、数値と真偽値の区別は残す。"""
    def ordered(v):
        if isinstance(v, dict):
            if v.get("type") == "pull_request":
                # GitHub が応答に展開する任意設定は、空・無効のものだけを同一視する。
                params = v["parameters"].copy()
                if params.get("required_reviewers") == []:
                    del params["required_reviewers"]
                if params.get("require_extra_approval_for_unattributed_changes") is False:
                    del params["require_extra_approval_for_unattributed_changes"]
                dismissal = params.get("dismissal_restriction")
                if (dismissal == {"enabled": False, "allowed_actors": []}
                        and dismissal["enabled"] is False):
                    del params["dismissal_restriction"]
                v = {**v, "parameters": params}
            return {k: ordered(item) for k, item in v.items()}
        if isinstance(v, list):
            return sorted((ordered(item) for item in v), key=lambda item: json.dumps(item, sort_keys=True))
        return v

    return json.dumps(ordered(value), sort_keys=True)


def verify(api, ruleset_id):
    actual = api.get(f"rulesets/{ruleset_id}")
    require(actual["source_type"] == "Repository" and actual["source"] == REPO
            and actual["id"] == ruleset_id, "ruleset の取得元または ID が異なります")
    for key, expected in RULESET.items():
        require(canonical(actual[key]) == canonical(expected),
                f"同名 ruleset の {key} が異なります。既存設定は変更しません")
    effective = []
    for row in api.pages("rules/branches/main"):
        if row["ruleset_id"] == ruleset_id:
            require(row["ruleset_source_type"] == "Repository" and row["ruleset_source"] == REPO,
                    "main 実効ルールの設定元が異なります")
            effective.append({k: v for k, v in row.items() if k not in
                              ("ruleset_source", "ruleset_source_type", "ruleset_id")})
    require(canonical(effective) == canonical(RULESET["rules"]),
            "対象 ruleset の全ルールが main に適用されていることを確認できません")


def protect(api, *, apply):
    sha = check_target(api)
    check_workflow(api, sha)
    ruleset_id = find_ruleset(api)
    if ruleset_id is None:
        if not apply:
            print(f"未設定・変更なし。{REPO} main {sha} に {NAME} を追加予定。")
            print("PR 必須、GitHub Actions の tests と freshness 必須（strict）、削除・強制 push・例外なし。")
            return
        print(f"{REPO} main に {NAME} の新規作成を要求します。失敗時は変更の有無を再点検してください。")
        ruleset_id = api.create()
        require(find_ruleset(api) == ruleset_id, "作成後の ruleset ID が一致しません")
    verify(api, ruleset_id)
    print(f"確認済み。{REPO} main {sha}、{NAME} ID {ruleset_id}、必須チェックと実効ルールが一致。")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--apply", action="store_true", help="同名設定がない場合だけ新規作成")
    args = parser.parse_args(argv)
    try:
        protect(GitHub(), apply=args.apply)
    except ProtectionError as exc:
        print(f"停止。{exc}", file=sys.stderr)
        return 1
    except (KeyError, TypeError, AttributeError, IndexError):
        print("停止。GitHub 応答の必須項目がない、または形式が不正です。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
