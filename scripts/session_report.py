"""セッションの着手時と終了時の一覧を出す。神はこの一覧を集約する（docs/change-harness.md 4 節）。

  start --out FILE [--check-auth]
      着手時の HEAD と未コミットの差分（パスと中身の SHA-256）をリポジトリの外の FILE に記録する。
      --check-auth は push の資格情報（git push --dry-run）と gh の認証を確かめ、使えなければ失敗で終わる。
      push や PR の操作を含む依頼では付ける。
  end --start FILE [--no-fetch]
      今回の差分と着手前からの差分を分け、今回の成果物（Markdown）が参照する未収録・未 push のファイル、
      全ローカルブランチの未 push・追跡先なし・リモート未確認、全作業ツリーの未コミットを一覧にする。
      今回の成果物が未収録のファイルに依存する、今のブランチに未コミット・未 push がある、のどれかなら失敗で終わる。
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys

LINK = re.compile(r"\]\(([^)\s#]+)(?:#[^)]*)?\)")
CODE_PATH = re.compile(r"`((?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]+)`")
NONINTERACTIVE = {"GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GH_PROMPT_DISABLED": "1"}


class ReportError(Exception):
    pass


def run(root, *args, check=True):
    result = subprocess.run(list(args), cwd=root, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", stdin=subprocess.DEVNULL, env=os.environ | NONINTERACTIVE)
    if check and result.returncode:
        raise ReportError(f"{' '.join(args)}: {result.stderr.strip()}")
    return result


def git(root, *args, check=True):
    return run(root, "git", *args, check=check)


def toplevel():
    return Path(git(Path.cwd(), "rev-parse", "--show-toplevel").stdout.strip()).resolve()


def dirty(root):
    """未コミットのパス → 中身の SHA-256（消えたものは "deleted"）。"""
    out = git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all").stdout
    items = out.split("\0")
    result = {}
    i = 0
    while i < len(items):
        entry = items[i]
        i += 1
        if not entry:
            continue
        code, path = entry[:2], entry[3:]
        if code[0] in "RC":
            i += 1  # 移動元
        full = root / path
        if full.is_file():
            with full.open("rb") as f:
                result[path] = hashlib.file_digest(f, "sha256").hexdigest()
        else:
            result[path] = "deleted"
    return result


def check_auth(root):
    problems = []
    branch = git(root, "branch", "--show-current").stdout.strip() or "HEAD"
    probe = git(root, "push", "--dry-run", "--porcelain", "origin", f"HEAD:refs/heads/{branch}", check=False)
    if probe.returncode:
        problems.append("git push の資格情報が使えない（push --dry-run が失敗）")
    gh = run(root, "gh", "auth", "status", check=False) if shutil.which("gh") else None
    if gh is None or gh.returncode:
        problems.append("gh が使えない（未導入または認証切れ）")
    return problems


def start(args):
    root = toplevel()
    out = Path(args.out).resolve()
    if out.is_relative_to(root):
        raise ReportError("記録はリポジトリの外に置く")
    record = {"at": datetime.now(timezone.utc).isoformat(), "root": str(root),
              "head": git(root, "rev-parse", "HEAD").stdout.strip(),
              "branch": git(root, "branch", "--show-current").stdout.strip(), "dirty": dirty(root)}
    problems = check_auth(root) if args.check_auth else []
    record["auth"] = problems if args.check_auth else "未確認"
    out.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"着手時の記録: {out}（HEAD {record['head'][:7]}、未コミット {len(record['dirty'])} 件）")
    if problems:
        raise ReportError("認証: " + "／".join(problems) + "。push・PR を含む依頼なら着手前に報告する")


def references(root, path, text):
    """Markdown が参照するリポジトリ内のパス（リポジトリのルートからの相対）。"""
    base = PurePosixPath(path).parent
    found = set()
    for target in LINK.findall(text):
        if re.match(r"[a-z]+:", target) or target.startswith("/"):
            continue
        joined = os.path.normpath((base / target).as_posix()).replace("\\", "/")
        if not joined.startswith(".."):
            found.add(joined)
    for target in CODE_PATH.findall(text):
        if (root / target).exists() or git(root, "ls-files", "--error-unmatch", target, check=False).returncode == 0:
            found.add(target)
    return found


def on_remote(root, path):
    last = git(root, "log", "-1", "--format=%H", "--", path, check=False).stdout.strip()
    if not last:
        return False
    return bool(git(root, "branch", "-r", "--contains", last, check=False).stdout.strip())


def branches(root, fetched):
    rows = []
    fmt = "%(refname:short)\t%(upstream:short)\t%(upstream:track)"
    for line in git(root, "for-each-ref", f"--format={fmt}", "refs/heads").stdout.splitlines():
        name, upstream, track = (line.split("\t") + ["", ""])[:3]
        if not upstream:
            state = "追跡先なし"
        elif "gone" in track:
            state = "追跡先が消えた"
        elif not fetched:
            state = f"リモート未確認（{track or '取得前は一致'}）"
        elif "ahead" in track:
            state = f"未 push {track}"
        else:
            state = f"push 済み {track}".rstrip()
        rows.append((name, upstream or "-", state))
    return rows


def worktrees(root):
    rows, current = [], {}
    for line in git(root, "worktree", "list", "--porcelain").stdout.splitlines() + [""]:
        if not line:
            if current:
                rows.append(current)
            current = {}
            continue
        key, _, value = line.partition(" ")
        current[key] = value or True
    result = []
    for row in rows:
        path = Path(row["worktree"])
        if not path.is_dir():
            result.append((str(path), row.get("branch", "detached"), "場所が無い（prune 対象）"))
            continue
        n = len([x for x in git(path, "status", "--porcelain", check=False).stdout.splitlines() if x])
        result.append((str(path), str(row.get("branch", "detached")).removeprefix("refs/heads/"),
                       f"未コミット {n} 件" if n else "差分なし"))
    return result


def end(args):
    root = toplevel()
    record = json.loads(Path(args.start).read_text(encoding="utf-8"))
    if Path(record["root"]).resolve() != root:
        raise ReportError("着手時の記録が別の作業ツリーのもの")
    fetched = False
    if not args.no_fetch:
        fetched = git(root, "fetch", "--quiet", "origin", check=False).returncode == 0
    before, now = record["dirty"], dirty(root)
    committed = [p for p in git(root, "diff", "--name-only", record["head"], "HEAD").stdout.splitlines() if p]
    session = sorted(set(committed) | {p for p, h in now.items() if before.get(p) != h})
    inherited = sorted(p for p in before if p in now and now[p] == before[p])
    tracked = set(git(root, "ls-files").stdout.splitlines())
    lines = [f"# 終了時の一覧（{datetime.now(timezone.utc).isoformat(timespec='seconds')}）", "",
             f"作業ツリー {root}、ブランチ {git(root, 'branch', '--show-current').stdout.strip() or '(detached)'}、"
             f"着手時 {record['head'][:7]} → 今 {git(root, 'rev-parse', '--short', 'HEAD').stdout.strip()}。"
             f"認証（着手時）: {record['auth'] if record['auth'] else 'OK'}", "", "## 今回の差分"]
    lines += [f"- {p}" + ("（未コミット）" if p in now else "") for p in session] or ["- なし"]
    lines += ["", "## 着手前からの差分（今回は触っていない）"] + ([f"- {p}" for p in inherited] or ["- なし"])
    missing = []
    for path in session:
        if not path.endswith(".md") or not (root / path).is_file():
            continue
        for target in sorted(references(root, path, (root / path).read_text(encoding="utf-8", errors="replace"))):
            if target in tracked and target not in now:
                if not on_remote(root, target):
                    missing.append(f"- {path} → {target}：コミット済み・未 push")
            elif (root / target).exists():
                missing.append(f"- {path} → {target}：未収録（Git に無い、または未コミット）")
            else:
                missing.append(f"- {path} → {target}：存在しない")
    lines += ["", "## 今回の成果物が依存する未収録・未 push のファイル"] + (missing or ["- なし"])
    lines += ["", "## ローカルブランチ" + ("" if fetched else "（origin の取得に失敗、または --no-fetch。リモート未確認）"),
              "", "| ブランチ | 追跡先 | 状態 |", "|---|---|---|"]
    branch_rows = branches(root, fetched)
    lines += [f"| {n} | {u} | {s} |" for n, u, s in branch_rows]
    lines += ["", "## 作業ツリー", "", "| 場所 | ブランチ | 状態 |", "|---|---|---|"]
    lines += [f"| {p} | {b} | {s} |" for p, b, s in worktrees(root)]
    print("\n".join(lines))
    current = git(root, "branch", "--show-current").stdout.strip()
    state = next((s for n, _, s in branch_rows if n == current), "detached")
    stops = []
    if any("未収録" in m or "存在しない" in m for m in missing):
        stops.append("今回の成果物が未収録・存在しないファイルを参照している")
    if any(p in now for p in session):
        stops.append("今回の差分に未コミットがある")
    if not state.startswith("push 済み"):
        stops.append(f"今のブランチが push 済みではない（{state}）")
    if stops:
        raise ReportError("引き渡せない: " + "／".join(stops))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="action", required=True)
    p_start = sub.add_parser("start")
    p_start.add_argument("--out", required=True)
    p_start.add_argument("--check-auth", action="store_true")
    p_end = sub.add_parser("end")
    p_end.add_argument("--start", required=True)
    p_end.add_argument("--no-fetch", action="store_true")
    args = parser.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    try:
        start(args) if args.action == "start" else end(args)
    except ReportError as error:
        sys.exit(f"NG {error}")


if __name__ == "__main__":
    main()
