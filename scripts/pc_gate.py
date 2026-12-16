"""Project-specific command dispatcher. Install with install-pc-gate.ps1, never into a checkout."""
import argparse
import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import subprocess
import sys

# -I excludes the script directory. Only import siblings from the installed supervisor.
SCRIPTS = Path(__file__).resolve().parent
BASE = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
import agent_discipline as gate
from agent_discipline import digest, require
from pc_isolation import execute_isolated


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=gate.unique_fields)


def task_path(name):
    gate.identity(name)
    require(len(name) <= 72 and not name.endswith(".") and not ntpath.isreserved(name),
            "invalid PC task name")
    return BASE / "tasks" / name


def paths_to_check(args):
    yield Path.cwd()
    for index, arg in enumerate(args):
        if arg in ("-C", "--cd", "--add-dir") and index + 1 < len(args):
            yield Path(args[index + 1])
        elif arg.startswith(("--cd=", "--add-dir=")):
            yield Path(arg.partition("=")[2])
        elif arg.startswith("-C") and len(arg) > 2:
            yield Path(arg[2:])


def in_project(config, path):
    # Match this installation's worktrees, including siblings and nested subdirectories.
    path = path.resolve()
    if path.is_relative_to(Path(config["root"]).resolve()):
        return True
    for parent in [path, *path.parents]:
        marker = parent / ".git"
        if marker.is_file():
            line = marker.read_text(encoding="utf-8").strip()
            if line.startswith("gitdir: "):
                directory = (parent / line[8:]).resolve()
                if directory.is_relative_to(Path(config["common"]).resolve()):
                    return True
        if marker.is_dir() and marker.resolve() == Path(config["common"]).resolve():
            return True
    return False


def trusted_git(config):
    # Discard caller-supplied repository, config, executable and hook overrides.
    for key in list(os.environ):
        if key.startswith("GIT_") or key in ("BASH_ENV", "ENV", "CDPATH", "SHELLOPTS"):
            del os.environ[key]
    system = Path(os.environ["SystemRoot"])
    git = Path(config["git"])
    os.environ.update(PATH=os.pathsep.join(map(str, [git.parent, system / "System32", system])),
                      GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
    require(Path(gate.tool("git")).resolve() == git.resolve(), "unexpected Git executable")
    common = Path(os.fsdecode(gate.git("rev-parse", "--path-format=absolute", "--git-common-dir").strip()))
    require(common.resolve() == Path(config["common"]).resolve(), "wrong repository")
    require(Path(os.fsdecode(gate.git("rev-parse", "--show-toplevel").strip())).resolve() == gate.ROOT,
            "launch from the assigned worktree root")
    origin = gate.git("remote", "get-url", "origin").strip()
    require(origin.removesuffix(b".git") == b"https://github.com/K-Haruto8610/paddock-studio",
            "unexpected origin")


def safe_target(name):
    parts = name.casefold().split("/")
    require(not any(part in {".git", ".github", ".codex", ".claude", ".ssh"} or
                    part.startswith(".env") or ntpath.isreserved(part) for part in parts)
            and parts[0] != "public", "PC worker cannot change deployment or control paths")
    gate.target_path(name)


def location():
    return {"root": str(gate.ROOT), "head": gate.git("rev-parse", "HEAD").decode().strip(),
            "branch": gate.git("branch", "--show-current").decode().strip()}


def assign(args):
    parser = argparse.ArgumentParser(prog="paddock-agent assign")
    parser.add_argument("--ticket", required=True, type=Path)
    parser.add_argument("--client", required=True, choices=("codex", "claude"))
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--prompt-file", type=Path)
    choice.add_argument("--probe", action="store_true")
    opts = parser.parse_args(args)
    require(not opts.ticket.resolve().is_relative_to(gate.ROOT), "ticket must be outside the checkout")
    raw = opts.ticket.read_bytes()
    ticket = gate.parse_ticket(raw)
    tracked = {os.fsdecode(x) for x in gate.git("ls-files", "-z").split(b"\0") if x}
    for name in ticket["targets"]:
        safe_target(name)
        require(name in tracked or not gate.target_path(name).exists(), "untracked target already exists")
    task = task_path(ticket["task"])
    prompt = b"" if opts.probe else opts.prompt_file.read_bytes()
    require(opts.probe or prompt.decode("utf-8-sig").strip(), "empty task prompt")
    subprocess.run(gate.preflight(), check=True)
    gate.context(ticket)
    require(not gate.git("status", "--porcelain", "-z"), "use a clean dedicated worktree")
    task.mkdir(parents=True, exist_ok=False)
    (task / "ticket.json").write_bytes(raw)
    (task / "prompt.txt").write_bytes(prompt)
    gate.write_json(task / "assignment.json", {**location(), "client": opts.client, "probe": opts.probe,
                                               "ticket_sha256": digest(task / "ticket.json"),
                                               "prompt_sha256": digest(task / "prompt.txt")})
    print(f"Assigned {task.name} to {opts.client} in {gate.ROOT}")


class Runtime:
    def __init__(self, task, config, requested):
        self.task = task
        self.config = config
        self.requested = requested
        self.assignment = None

    def load(self, ticket):
        self.assignment = read_json(self.task / "assignment.json")
        self.client = self.assignment["client"]
        self.probe = self.assignment["probe"]
        require(self.client in ("claude", "codex") and type(self.probe) is bool, "invalid assignment")
        require(self.requested in (self.client, "paddock-agent"), "wrong client for task")
        self.exe = Path(self.config[self.client])
        self.ticket = ticket
        for name in self.ticket["targets"]:
            safe_target(name)

    def binding(self, ticket):
        if self.assignment is None:
            self.load(ticket)
        current = read_json(self.task / "assignment.json")
        require(current == self.assignment == {
            **location(), "client": self.client, "probe": self.probe,
            "ticket_sha256": digest(self.task / "ticket.json"),
            "prompt_sha256": digest(self.task / "prompt.txt"),
        }, "assignment, prompt, worktree, branch or commit changed")
        require(ticket == self.ticket and ticket["task"] == self.task.name, "ticket differs from assignment")
        files = ["pc_gate.py", "pc_isolation.py", "windows_worker.py", "start-agent.ps1"]
        checks = {}
        for check in ticket["checks"]:
            for arg in check["argv"]:
                path = Path(arg)
                if path.is_absolute() and path.is_file():
                    checks[str(path)] = digest(path)
        return {**current, "exe_sha256": digest(self.exe),
                "supervisor": {file: digest(SCRIPTS / file) for file in files},
                "checks": checks}

    def command(self, ticket):
        self.load(ticket)
        if self.probe:
            return [str(self.exe), "exec" if self.client == "codex" else "-p", "--help"]
        prompt = r"Read ..\tools\task.txt as the sole task. Work only in the current directory."
        if self.client == "codex":
            return [str(self.exe), "exec", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
                    "--sandbox", "workspace-write", "--model", "gpt-6.3-astra", "-c",
                    'model_reasoning_effort="ultra"', prompt]
        return [str(self.exe), "-p", "--no-session-persistence", "--setting-sources", "user",
                "--strict-mcp-config", "--permission-mode", "acceptEdits", prompt]

    def execute(self, label, argv, log):
        worker = label == "worker"
        if worker:
            require(not gate.git("status", "--porcelain", "-z"), "dirty worktree, worker not started")
        targets = set(self.ticket["targets"])
        names = {os.fsdecode(x) for x in gate.git("ls-files", "-z").split(b"\0") if x} | targets
        for name in names:
            gate.target_path(name)
        # Never copy the supervisor's user profile or provider login.
        acct = task_path(self.ticket["worker"]).name
        filename = "auth.json" if self.client == "codex" else ".credentials.json"
        credential = BASE / "worker-accounts" / acct / self.client / filename
        if worker and not self.probe:
            require(credential.is_file(), "missing dedicated worker login, supervisor login cannot be used")
        else:
            credential = None

        def before_copy():
            self.binding(self.ticket)
            require(not gate.git("status", "--porcelain", "-z"), "parent worktree changed")

        code = execute_isolated(store=self.task, root=gate.ROOT, names=names, targets=targets,
                                argv=argv, log=log, prompt=(self.task / "prompt.txt").read_bytes(),
                                client=self.client, credential=credential, worker=worker, probe=self.probe,
                                before_copy=before_copy)
        if worker and not code:
            changed = gate.git("diff", "--name-only", "-z", "HEAD", "--")
            new = gate.git("ls-files", "--others", "--exclude-standard", "-z")
            require({os.fsdecode(x) for x in (changed + new).split(b"\0") if x} <= targets,
                    "unexpected parent changes")
        return code


def main(client, args):
    config = read_json(BASE / "config.json")
    if client in ("codex", "claude"):
        # Only exact informational commands can bypass an in-project assignment.
        info = len(args) == 1 and args[0] in ("--version", "-V", "--help", "-h")
        if info or not any(in_project(config, p) for p in paths_to_check(args)):
            return subprocess.call([config[client], *args])
        trusted_git(config)
        task_id = os.environ.get("PADDOCK_TASK")
        if not task_id:
            subprocess.run(gate.preflight(), check=True)
            raise ValueError("missing PADDOCK_TASK, use paddock-agent assign in a dedicated worktree")
        allowed = [["exec"]] if client == "codex" else [["-p"], ["--print"]]
        require(args in allowed,
                "use codex exec or claude -p without extra options. Supply the prompt at assignment")
        task = task_path(task_id)
        action = "run"
    else:
        require(client == "paddock-agent", "unknown client")
        trusted_git(config)
        if args[:1] == ["assign"]:
            assign(args[1:])
            return 0
        require(len(args) == 2 and args[0] in ("approve", "complete", "verify"),
                "expected assign, approve TASK, complete TASK or verify TASK")
        action, task = args[0], task_path(args[1])
    require(task.is_dir() and task.resolve().parent == (BASE / "tasks").resolve(), "unknown PC task")
    runtime = Runtime(task, config, client)
    cmd = [action, "--ticket", str(task / "ticket.json"), "--state-dir", str(task / "state")]
    key = hashlib.sha256(str(gate.ROOT).casefold().encode()).hexdigest()
    lock = BASE / "locks" / key
    lock.mkdir(parents=True)
    try:
        gate.main(cmd, runtime=runtime)
    finally:
        lock.rmdir()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1], sys.argv[2:]))
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        sys.exit(f"Paddock: {exc}")
