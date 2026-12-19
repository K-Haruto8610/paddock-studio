"""制作機から公開用の独立した Git 履歴に、検査した台帳と一覧だけを送る。"""
import os
import subprocess


REMOTE = "https://github.com/K-Haruto8610/paddock-studio.git"
BRANCH = "task-progress"
HEAD = "refs/heads/" + BRANCH
PUBLISHED = "refs/sync/published"
LINK = "https://github.com/K-Haruto8610/paddock-studio"


def overview(data, availability):
    tasks = data["tasks"]
    states = {key: availability(tasks, key)[0] for key in tasks}
    done = sum(v == "完了" for v in states.values())
    total = sum(v != "対象外" for v in states.values())
    lines = [
        "# Paddock Studio　作業の進捗", "",
        f"**完了 {done} / {total} 件**　　[台帳全文](tasks/progress.json)　／　"
        f"[依存関係]({LINK}/blob/main/tasks/workflow.md)　／　[更新手順]({LINK}/blob/main/tasks/progress.md)", "",
        "制作機からの自動反映です。更新は制作機で行ってください。", "",
        "| 手順 | 状態 | 更新日時 |", "|---|---|---|",
    ]
    for key, task in tasks.items():
        title = " ".join(task["title"].split()).replace("|", "｜")
        stamp = task["updated_at"] or "—"
        lines.append(f"| [{key}]({LINK}/blob/main/tasks/{key}.md)　{title} | {states[key]} | {stamp} |")
    return ("\n".join(lines) + "\n").encode()


def git(repo, *args, payload=b""):
    # 呼出元のブランチ、インデックス、作業ツリーを一切使用しない。
    env = {k: v for k, v in os.environ.items() if k not in {
        "GIT_DIR", "GIT_COMMON_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_NAMESPACE",
    }}
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never", LC_ALL="C")
    try:
        result = subprocess.run(
            ["git", "--git-dir", str(repo), *args], env=env, input=payload,
            capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"git {args[0]} がタイムアウトしました。") from exc
    if result.returncode:
        if b"[rejected]" in result.stderr:
            raise ValueError("GitHub 側に別の更新があります。強制送信せず履歴を確認してください。")
        detail = result.stderr.decode("utf-8", "replace").strip()
        raise ValueError(f"git {args[0]} が失敗しました。{detail}")
    return result.stdout.decode().strip()


def publish(path, raw, data, availability, *, enable=False, if_needed=False):
    """台帳ロックの内側で実行。コミット済み・未送信の変更は次回も送る。"""
    repo = path.parent / ".progress-sync"
    source = repo / "source"
    if path.name != "progress.json" or (path.parent.parent / ".git").exists():
        raise ValueError("有効化できるのは制作ルートの tasks/progress.json だけです。")
    if repo.is_symlink() or repo.resolve() != repo:
        raise ValueError("同期用の保存先がリンクです。")
    if enable and not repo.exists():
        git(repo, "init", "--quiet", "--bare", "--initial-branch", BRANCH)
        source.write_text(str(path), encoding="utf-8")
    if not source.is_file() or source.read_text(encoding="utf-8") != str(path):
        raise ValueError("この台帳の同期設定がありません。制作機の設定を確認してください。")

    # 作業フォルダーを一括追加せず、固定の2ファイルから Git ツリーを作る。
    def blob(content):
        return git(repo, "hash-object", "-w", "--stdin", payload=content)

    tasks = git(repo, "mktree", payload=f"100644 blob {blob(raw)}\tprogress.json\n".encode())
    readme = blob(overview(data, availability))
    tree = git(repo, "mktree", payload=(
        f"100644 blob {readme}\tREADME.md\n040000 tree {tasks}\ttasks\n"
    ).encode())
    refs = git(repo, "for-each-ref", "--format=%(refname) %(objectname)", HEAD, PUBLISHED)
    refs = dict(line.split() for line in refs.splitlines())
    previous = refs.get(HEAD)
    if not previous or git(repo, "rev-parse", previous + "^{tree}") != tree:
        parent = ["-p", previous] if previous else []
        commit = git(repo, "commit-tree", tree, *parent, "-m", "制作機の進捗台帳を更新")
        git(repo, "update-ref", HEAD, commit, previous or "")
    else:
        commit = previous
    if if_needed and commit == refs.get(PUBLISHED):
        return
    git(repo, "push", "--quiet", "--no-follow-tags", REMOTE, f"{HEAD}:{HEAD}")
    git(repo, "update-ref", PUBLISHED, commit)
    print(f"GitHub に反映済み　{BRANCH}　{commit[:12]}")
