"""Disposable Windows principals and working copies for the supervised PC launcher."""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import hashlib
import os
from pathlib import Path
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile


class _UserInfo(c.Structure):
    _fields_ = [("name", w.LPWSTR), ("password", w.LPWSTR), ("age", w.DWORD),
                ("priv", w.DWORD), ("home", w.LPWSTR), ("comment", w.LPWSTR),
                ("flags", w.DWORD), ("script", w.LPWSTR)]


def _require(ok, msg):
    if not ok:
        raise ValueError(msg)


def _sid(name):
    security = c.WinDLL("advapi32", use_last_error=True)
    sid, domain, use = c.create_string_buffer(68), c.create_unicode_buffer(256), w.DWORD()
    size, length = w.DWORD(len(sid)), w.DWORD(len(domain))
    if not security.LookupAccountNameW(None, os.environ["COMPUTERNAME"] + "\\" + name, sid, c.byref(size),
                                       domain, c.byref(length), c.byref(use)):
        raise c.WinError(c.get_last_error())
    _require(use.value == 1, "not a local user")
    buf = w.LPWSTR()
    if not security.ConvertSidToStringSidW(sid, c.byref(buf)):
        raise c.WinError(c.get_last_error())
    try:
        return buf.value
    finally:
        c.windll.kernel32.LocalFree(buf)


@contextmanager
def principal():
    """No persisted password, group membership grants or reusable worker account."""
    net = c.WinDLL("netapi32")
    name = "PdW" + secrets.token_hex(8)
    password = "aZ7!" + secrets.token_urlsafe(36)
    user = _UserInfo(name, password, 0, 1, None, "Paddock disposable task", 0x201, None)
    status = net.NetUserAdd(None, 1, c.byref(user), None)
    if status:
        raise OSError(f"NetUserAdd failed ({status}), supervisor elevation required")
    try:
        yield name, password, _sid(name)
    finally:
        status = net.NetUserDel(None, name)
        if status:
            raise OSError(f"NetUserDel failed ({status}) for {name}, disable and remove it")


def grant(path, sid, *, writable):
    program = Path(os.environ["SystemRoot"]) / "System32/icacls.exe"
    rights = "M" if writable else "RX"
    if writable:
        subprocess.run([program, path, "/setintegritylevel", "(OI)(CI)L"],
                       stdout=subprocess.DEVNULL, check=True)
    subprocess.run([program, path, "/grant:r", f"*{sid}:(OI)(CI){rights}"],
                   stdout=subprocess.DEVNULL, check=True)


def clean_env(home):
    system = Path(os.environ["SystemRoot"])
    paths = {"SystemRoot": system, "WINDIR": system, "COMSPEC": system / "System32/cmd.exe",
             "TEMP": home / "tmp", "TMP": home / "tmp", "USERPROFILE": home, "HOME": home,
             "APPDATA": home / "Roaming", "LOCALAPPDATA": home / "Local",
             "CODEX_HOME": home / ".codex", "CLAUDE_CONFIG_DIR": home / ".claude"}
    for key in ("TEMP", "APPDATA", "LOCALAPPDATA", "CODEX_HOME", "CLAUDE_CONFIG_DIR"):
        paths[key].mkdir()
    return {k: str(v) for k, v in paths.items()} | {
        "PATH": os.pathsep.join(map(str, [system / "System32", system, Path(sys.base_prefix),
                                          Path(os.environ["ProgramFiles"]) / "Git/cmd"])),
        "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never", "GIT_CONFIG_NOSYSTEM": "1",
        "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1", "NO_COLOR": "1",
    }


def regular(path):
    st = path.lstat()
    _require(not getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
             "reparse point in staged output")
    _require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1, "non-regular or hardlinked output")
    return path


def manifest(root):
    st = root.lstat()
    _require(stat.S_ISDIR(st.st_mode) and
             not getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT,
             "working copy must be a real directory")
    result = {}
    def fail(error):
        raise error
    for parent, dirs, files in root.walk(on_error=fail):
        for item in dirs:
            p = parent / item
            _require(not getattr(p.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                     and p.name.casefold() != ".git", "unexpected directory")
        for item in files:
            p = regular(parent / item)
            with p.open("rb") as f:
                result[p.relative_to(root).as_posix()] = hashlib.file_digest(f, "sha256").hexdigest()
    return result


def stage(root, dest, names):
    for name in sorted(names):
        source = root / name
        if source.exists():
            target = dest / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(regular(source), target)


def collect(root, dest, before, after, targets):
    changed = {n for n in before.keys() | after.keys() if before.get(n) != after.get(n)}
    _require(changed <= targets, "worker wrote outside ticket targets")
    for name in targets:
        _require(name in after and regular(dest / name).stat().st_size, "missing or empty target")
    # Do not let any worker-controlled path participate in parent path resolution.
    for name in sorted(before.keys() | targets):
        path = root / name
        if name in before:
            with regular(path).open("rb") as f:
                _require(hashlib.file_digest(f, "sha256").hexdigest() == before[name],
                         "parent artifact changed while worker was running")
        else:
            _require(not path.exists(), "parent output already exists")
    for name in sorted(changed):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        with (dest / name).open("rb") as src, path.open("wb" if name in before else "xb") as out:
            shutil.copyfileobj(src, out)
    return changed


def execute_isolated(*, store, root, names, targets, argv, log, prompt, client, credential,
                     worker, probe, before_copy):
    from windows_worker import run_as_worker
    # Give each required check its own identity. Never give it the model credential.
    with tempfile.TemporaryDirectory(dir=store, prefix="box-") as temp, principal() as account:
        sid = account[2]
        base = Path(temp)
        home, work, tools = (base / name for name in ("home", "work", "tools"))
        for path in (home, work, tools):
            path.mkdir()
        env = clean_env(home)
        stage(root, work, names)
        before = manifest(work)
        if worker:
            source = Path(argv[0])
            if client == "codex":
                # Retain the npm distribution layout without making the user's npm directory readable.
                vendor = source.parents[1]
                for name in ("bin/codex.exe", "bin/codex-code-mode-host.exe", "codex-path/rg.exe",
                             "codex-resources/codex-command-runner.exe",
                             "codex-resources/codex-windows-sandbox-setup.exe", "codex-package.json"):
                    target = tools / name
                    target.parent.mkdir(exist_ok=True)
                    shutil.copyfile(vendor / name, target)
                exe = tools / "bin/codex.exe"
                _require(source.resolve() == (vendor / "bin/codex.exe").resolve(), "wrong Codex binary")
                env.update(CODEX_MANAGED_PACKAGE_ROOT=str(tools), CODEX_MANAGED_BY_NPM="1")
            else:
                exe = tools / "claude.exe"
                shutil.copyfile(source, exe)
            argv = [str(exe), *argv[1:]]
            if not probe:
                _require(credential is not None, "missing worker login")
                (tools / "task.txt").write_bytes(prompt)
                filename = "auth.json" if client == "codex" else ".credentials.json"
                shutil.copyfile(regular(credential), home / ("." + client) / filename)
        grant(tools, sid, writable=False)
        grant(home, sid, writable=True)
        grant(work, sid, writable=True)
        code = run_as_worker(*account, argv, work, env, log)
        if code:
            return code
        # The job has stopped and no process can still be modifying its files.
        after = manifest(work)
        if worker:
            before_copy()
            changed = collect(root, work, before, after, targets)
            _require(probe or changed, "worker produced no change")
        else:
            _require(after == before, "check changed its working copy")
        return code
