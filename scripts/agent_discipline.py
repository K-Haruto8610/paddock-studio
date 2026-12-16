"""起動・必須検査・独立検収・完了のゲート。運用と権限境界は docs/agent-discipline.md。"""
import argparse
import base64
from datetime import datetime, timezone
from functools import cache
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid


ROOT = Path.cwd().resolve()
PREFLIGHT = Path(__file__).with_name("agent-preflight.sh").resolve()
FIELDS = {"task", "base_sha", "worker", "reviewer", "worker_key", "reviewer_key", "targets", "checks"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def write_json(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_bytes((json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())
    temp.replace(path)


def record(store, state):
    """親が管理する履歴に遷移を残す。過去の state.json の復元だけでは再開できない。"""
    state["at"] = datetime.now(timezone.utc).isoformat()
    with (store / "events.jsonl").open("a", encoding="utf-8") as events:
        events.write(json.dumps(state) + "\n")
    write_json(store / "state.json", state)


def unique_fields(items):
    result = {}
    for name, value in items:
        require(name not in result, f"duplicate field: {name}")
        result[name] = value
    return result


def identity(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", value),
            f"invalid id: {value!r}")
    return value.casefold()


def key(value):
    require(isinstance(value, str) and len(value.split()) >= 2, "missing SSH public key")
    kind, data, *_ = value.split()
    blob = base64.b64decode(data, validate=True)
    prefix = b"\0\0\0\x0bssh-ed25519\0\0\0\x20"
    require(kind == "ssh-ed25519" and blob[:-32] == prefix, "expected an Ed25519 public key")
    return base64.b64encode(blob).decode()


def target_path(name):
    require(isinstance(name, str) and name.strip() and not re.search(r'[:\\\x00-\x1f]', name),
            f"invalid target: {name!r}")
    path = ROOT
    for part in name.split("/"):
        require(part not in ("", ".", "..") and part.casefold() != ".git" and not part.endswith((" ", ".")),
                f"invalid target: {name}")
        path /= part
        require(not path.is_symlink() and not path.is_junction(), f"link in target: {name}")
    require(path.resolve().is_relative_to(ROOT), f"not in worktree: {name}")
    return path


def parse_ticket(raw):
    ticket = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    require(isinstance(ticket, dict) and ticket.keys() == FIELDS, f"required ticket fields: {sorted(FIELDS)}")
    identity(ticket["task"])
    require(identity(ticket["worker"]) != identity(ticket["reviewer"]), "self review")
    require(key(ticket["worker_key"]) != key(ticket["reviewer_key"]), "same signing key")
    require(isinstance(ticket["base_sha"], str) and re.fullmatch("[0-9a-f]{40}", ticket["base_sha"]),
            "expected full base_sha")
    targets, checks = ticket["targets"], ticket["checks"]
    require(isinstance(targets, list) and targets, "no targets")
    require(len({str(target_path(t)).casefold() for t in targets}) == len(targets), "duplicate target")
    require(isinstance(checks, list) and checks, "no required checks")
    ids = set()
    for check in checks:
        require(isinstance(check, dict) and check.keys() == {"id", "argv"}, "expected check id and argv")
        name = identity(check["id"])
        require(name not in ids, f"duplicate check: {name}")
        ids.add(name)
        argv = check["argv"]
        require(isinstance(argv, list) and argv and all(isinstance(a, str) and "\0" not in a for a in argv)
                and argv[0].strip(), f"invalid argv: {name}")
    return ticket


@cache
def tool(name):
    # Windows の実行ファイル検索で作業ツリー内の同名ファイルを拾わない。
    for directory in map(Path, os.get_exec_path()):
        if directory.is_absolute() and not directory.resolve().is_relative_to(ROOT):
            found = shutil.which(str(directory / name))
            if found and not Path(found).resolve().is_relative_to(ROOT):
                return found
    raise ValueError(f"not found on supervisor PATH: {name}")


def git(*args):
    return subprocess.check_output([tool("git"), *args])


def git_root(git_exe):
    """Git for Windows の導入先。git.exe は cmd\\・bin\\・mingw64\\bin\\ のどれからでも解決される。"""
    path = Path(git_exe).resolve()
    for parent in path.parents:
        if (parent / "bin" / "sh.exe").is_file() and (parent / "usr" / "bin").is_dir():
            return parent
    raise ValueError(f"Git for Windows の導入先が見つからない: {path}")


def git_for_windows(executable):
    # sh.exe と ssh-keygen.exe を同じ関数で探す（Git Bash では git が mingw64\\bin\\git.exe に解決される）。
    found = git_root(tool("git")) / executable
    require(found.is_file(), f"not found in Git for Windows: {found}")
    return str(found)


def preflight():
    shell = git_for_windows("bin/sh.exe") if os.name == "nt" else "/bin/sh"
    return [shell, str(PREFLIGHT)]


def context(ticket):
    require(Path(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip())).resolve() == ROOT,
            "run from worktree root")
    base = git("rev-parse", "refs/remotes/origin/main").decode().strip()
    require(ticket["base_sha"] == base, f"base_sha differs from origin/main {base}")
    branch = git("branch", "--show-current").decode().strip()
    require(branch and branch != "main", "expected a work branch")
    head = git("rev-parse", "HEAD").decode().strip()
    git("merge-base", "--is-ancestor", base, head)
    return {"root": str(ROOT), "branch": branch, "head": head, "base_sha": base,
            "gate_sha256": digest(Path(__file__)), "preflight_sha256": digest(PREFLIGHT)}


def changes_digest():
    """対象以外の作業差分・ステージ・未追跡ファイルの変更でも検収を失効させる。"""
    tree = hashlib.sha256(git("ls-files", "--stage", "-z"))
    tree.update(git("diff", "--no-ext-diff", "--no-textconv", "--binary", "HEAD", "--"))
    for raw in git("ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
        if raw:
            path = target_path(os.fsdecode(raw))
            tree.update(b"\0" + raw + b"\0" + digest(path).encode())
    return tree.hexdigest()


def snapshot(ticket):
    artifacts = {}
    for name in ticket["targets"]:
        path = target_path(name)
        require(path.is_file() and path.stat().st_size, f"missing or empty artifact: {name}")
        artifacts[name] = digest(path)
    return {"git": context(ticket), "artifacts": artifacts, "changes_sha256": changes_digest()}


def execute(folder, label, argv, *, runtime=None):
    """終了コードを直接収集する。エージェントの出力内容では合否を決めない。"""
    path = folder / f"{label}.log"
    started = datetime.now(timezone.utc).isoformat()
    with path.open("xb") as log:
        try:
            if runtime is None:
                code = subprocess.run(argv, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL).returncode
            else:
                code = runtime.execute(label, argv, log)
        except OSError as error:
            log.write(str(error).encode())
            code = None
    record = {"argv": argv, "started": started, "ended": datetime.now(timezone.utc).isoformat(),
              "returncode": code, "log_sha256": digest(path)}
    write_json(folder / f"{label}.json", record)
    print(f"{label} exit={code} log={path}", flush=True)
    return record


def run(args, state, runtime):
    # 実行ごとに先に旧承認を切り離す。起動失敗・中断でも以前の成功には戻さない。
    store = args.state_dir
    rid = uuid.uuid4().hex
    folder = store / "runs" / rid
    state.update(run_id=rid, phase="running")
    record(store, state)
    folder.mkdir(parents=True)
    for name in ("review.json", "review.json.sig"):
        (store / name).unlink(missing_ok=True)
    require(args.ticket is not None, "missing --ticket")
    require(not args.ticket.resolve().is_relative_to(ROOT), "use a supervisor ticket outside the worktree")
    raw = args.ticket.read_bytes()
    ticket = parse_ticket(raw)
    (folder / "ticket.json").write_bytes(raw)
    if runtime is not None:
        args.command = ["--", *runtime.command(ticket)]
    require(args.command[:1] == ["--"] and len(args.command) > 1, "expected -- <agent> [args...]")
    for argv in [args.command[1:]] + [check["argv"] for check in ticket["checks"]]:
        program = Path(argv[0])
        require(program.is_absolute() and program.is_file() and not program.resolve().is_relative_to(ROOT),
                f"expected an absolute executable outside the worktree: {program}")
    records = {"preflight": execute(folder, "preflight", preflight())}
    require(records["preflight"]["returncode"] == 0, "preflight failed")
    start = {**context(ticket), "changes_sha256": changes_digest()}
    if runtime is not None:
        start["runtime"] = runtime.binding(ticket)
    write_json(folder / "start.json", start)
    records["worker"] = execute(folder, "worker", args.command[1:], runtime=runtime)
    require(records["worker"]["returncode"] == 0, "worker failed")
    result = snapshot(ticket)
    for name in ("branch", "gate_sha256", "preflight_sha256"):
        require(result["git"][name] == start[name], f"worker changed {name}")
    for i, check in enumerate(ticket["checks"]):
        label = f"check-{i}"
        records[label] = execute(folder, label, check["argv"], runtime=runtime)
        require(snapshot(ticket) == result, f"worktree changed during {check['id']}")
    require(all(r["returncode"] == 0 for r in records.values()), "required check failed")
    require(args.ticket.read_bytes() == raw, "ticket changed")
    if runtime is not None:
        require(start["runtime"] == runtime.binding(ticket), "launcher or assignment changed")
    review = {"run_id": rid, "ticket": ticket, "ticket_sha256": digest(folder / "ticket.json"),
              "start": start, "result": result, "commands": records}
    write_json(folder / "review.json", review)
    shutil.copyfile(folder / "review.json", store / "review.json")
    state.update(phase="checked", review_sha256=digest(folder / "review.json"))


def verify_signature(store, ticket, payload):
    # 委任票で固定した検収者の公開鍵だけを使う。署名の作成機能・秘密鍵は作業者側に置かない。
    signers = store / "allowed_signers"
    reviewer = ticket["reviewer"]
    signers.write_bytes(f"{reviewer} ssh-ed25519 {key(ticket['reviewer_key'])}\n".encode())
    # Windows 標準版は長い入力で停止することがあるため、Git 同梱版で検証する。
    program = git_for_windows("usr/bin/ssh-keygen.exe") if os.name == "nt" else tool("ssh-keygen")
    subprocess.run([program, "-Y", "verify", "-n", "paddock-review",
                    "-f", str(signers), "-I", reviewer, "-s", str(store / "review.json.sig")],
                   input=payload, check=True, timeout=10)


def advance(args, state, runtime):
    store = args.state_dir
    phases = {"approve": ("checked", "approved"), "complete": ("approved", "complete"),
              "verify": ("complete", "complete")}
    before, after = phases[args.action]
    require(state["phase"] == before, f"expected {before}, found {state['phase']}")
    folder = store / "runs" / state["run_id"]
    payload = (store / "review.json").read_bytes()
    require(hashlib.sha256(payload).hexdigest() == state["review_sha256"]
            and payload == (folder / "review.json").read_bytes(), "review changed")
    review = json.loads(payload)
    require(review["run_id"] == state["run_id"], "stale run")
    require(review["start"] == json.loads((folder / "start.json").read_bytes()), "start record changed")
    raw = args.ticket.read_bytes()
    ticket = parse_ticket(raw)
    if runtime is not None or "runtime" in review["start"]:
        require(runtime is not None and review["start"].get("runtime") == runtime.binding(ticket),
                "wrong supervisor or assignment")
        require(not review["start"]["runtime"]["probe"], "diagnostic runs cannot be approved")
    require(ticket == review["ticket"] and raw == (folder / "ticket.json").read_bytes()
            and hashlib.sha256(raw).hexdigest() == review["ticket_sha256"], "ticket changed")
    commands = review["commands"]
    expected = {"preflight", "worker"} | {f"check-{i}" for i in range(len(ticket["checks"]))}
    require(commands.keys() == expected, "missing command")
    for label, entry in commands.items():
        require(entry["returncode"] == 0 and entry == json.loads((folder / f"{label}.json").read_bytes())
                and entry["log_sha256"] == digest(folder / f"{label}.log"), f"invalid evidence: {label}")
    for i, check in enumerate(ticket["checks"]):
        require(commands[f"check-{i}"]["argv"] == check["argv"], f"wrong check: {check['id']}")
    subprocess.run(preflight(), check=True)
    require(snapshot(ticket) == review["result"], "worktree or artifacts changed")
    verify_signature(store, ticket, payload)
    if args.action == "approve":
        shutil.copyfile(store / "review.json.sig", folder / "review.json.sig")
    else:
        require(digest(store / "review.json.sig") == digest(folder / "review.json.sig"), "signature changed")
    state.update(phase=after)


def main(argv=None, *, runtime=None):
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("run", "approve", "complete", "verify"):
        sub = actions.add_parser(name)
        # run は保存先のロック後に欠落を判定し、旧承認を無効にする。
        sub.add_argument("--ticket", type=Path, required=(name != "run"))
        sub.add_argument("--state-dir", type=Path, required=True)
        if name == "run":
            sub.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    store = args.state_dir.resolve()
    require(not store.is_relative_to(ROOT), "use a dedicated state directory outside the worktree")
    args.state_dir = store
    store.mkdir(parents=True, exist_ok=True)
    lock = store / ".lock"
    lock.mkdir()
    try:
        path = store / "state.json"
        if args.action == "run":
            if not (store / "events.jsonl").exists():
                require(not any(p != lock for p in store.iterdir()), "use a new, empty state directory")
            state = {}
            try:
                run(args, state, runtime)
            except BaseException:
                record(store, {**state, "phase": "failed"})
                raise
        else:
            state = json.loads(path.read_bytes())
            events = (store / "events.jsonl").read_bytes().splitlines()
            require(events and json.loads(events[-1]) == state, "stale state")
            try:
                advance(args, state, runtime)
            except BaseException:
                if (args.action, state["phase"]) in (("complete", "approved"), ("verify", "complete")):
                    record(store, {**state, "phase": "invalidated"})
                raise
        record(store, state)
        print(f"{state['phase']} run_id={state['run_id']}")
    finally:
        lock.rmdir()


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"NG: {error}")
