"""親が用意した Windows ローカルアカウントで作業・検査を同期実行する。

アカウントの管理、作業場所の ACL、実行ファイルと環境変数の許可リストは親の責任。
ログのファイルは親だけが開く。別ユーザーで起動できなければそのまま失敗する。
"""
from contextlib import ExitStack, contextmanager
import ctypes as c
from ctypes import wintypes as w
import re
from pathlib import Path
import subprocess
from threading import Lock
import time
from typing import BinaryIO
from uuid import uuid4


class _StartupInfo(c.Structure):
    _fields_ = [
        ("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR), ("lpTitle", w.LPWSTR),
        ("dwX", w.DWORD), ("dwY", w.DWORD), ("dwXSize", w.DWORD), ("dwYSize", w.DWORD),
        ("dwXCountChars", w.DWORD), ("dwYCountChars", w.DWORD), ("dwFillAttribute", w.DWORD),
        ("dwFlags", w.DWORD), ("wShowWindow", w.WORD), ("cbReserved2", w.WORD),
        ("lpReserved2", w.LPVOID), ("hStdInput", w.HANDLE), ("hStdOutput", w.HANDLE),
        ("hStdError", w.HANDLE),
    ]


class _ProcessInfo(c.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


class _BasicLimits(c.Structure):
    _fields_ = [
        ("processTime", w.LARGE_INTEGER), ("jobTime", w.LARGE_INTEGER), ("flags", w.DWORD),
        ("minWorkingSet", c.c_size_t), ("maxWorkingSet", c.c_size_t), ("activeLimit", w.DWORD),
        ("affinity", c.c_size_t), ("priority", w.DWORD), ("scheduling", w.DWORD),
    ]


class _ExtendedLimits(c.Structure):
    _fields_ = [
        ("basic", _BasicLimits), ("ioCounters", w.ULARGE_INTEGER * 6),
        ("processMemory", c.c_size_t), ("jobMemory", c.c_size_t),
        ("peakProcessMemory", c.c_size_t), ("peakJobMemory", c.c_size_t),
    ]


class _Accounting(c.Structure):
    _fields_ = [
        ("times", w.LARGE_INTEGER * 4), ("pageFaults", w.DWORD), ("total", w.DWORD),
        ("active", w.DWORD), ("terminated", w.DWORD),
    ]


class _SidAndAttributes(c.Structure):
    _fields_ = [("sid", w.LPVOID), ("attributes", w.DWORD)]


class _TokenGroups(c.Structure):
    _fields_ = [("count", w.DWORD), ("groups", _SidAndAttributes * 1)]


class _SecurityAttributes(c.Structure):
    _fields_ = [("length", w.DWORD), ("descriptor", w.LPVOID), ("inherit", w.BOOL)]


def _api(dll, name, *args, result=w.BOOL):
    func = getattr(dll, name)
    func.argtypes, func.restype = args, result
    return func


_kernel = c.WinDLL("kernel32", use_last_error=True)
_security = c.WinDLL("advapi32", use_last_error=True)
_user = c.WinDLL("user32", use_last_error=True)
_parse_sd = _api(_security, "ConvertStringSecurityDescriptorToSecurityDescriptorW",
                 w.LPCWSTR, w.DWORD, c.POINTER(w.LPVOID), w.PDWORD)
_new_station = _api(_user, "CreateWindowStationW", w.LPCWSTR, w.DWORD, w.DWORD,
                    c.POINTER(_SecurityAttributes), result=w.HWINSTA)
_get_station = _api(_user, "GetProcessWindowStation", result=w.HWINSTA)
_set_station = _api(_user, "SetProcessWindowStation", w.HWINSTA)
_close_station = _api(_user, "CloseWindowStation", w.HWINSTA)
_new_desktop = _api(_user, "CreateDesktopW", w.LPCWSTR, w.LPCWSTR, w.LPVOID, w.DWORD, w.DWORD,
                    c.POINTER(_SecurityAttributes), result=w.HDESK)
_thread_id = _api(_kernel, "GetCurrentThreadId", result=w.DWORD)
_get_desktop = _api(_user, "GetThreadDesktop", w.DWORD, result=w.HDESK)
_set_desktop = _api(_user, "SetThreadDesktop", w.HDESK)
_close_desktop = _api(_user, "CloseDesktop", w.HDESK)
_logon = _api(_security, "LogonUserW", w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, w.DWORD, w.DWORD, w.PHANDLE)
_create = _api(_security, "CreateProcessWithTokenW", w.HANDLE, w.DWORD, w.LPCWSTR, w.LPWSTR,
               w.DWORD, w.LPVOID, w.LPCWSTR,
               c.POINTER(_StartupInfo), c.POINTER(_ProcessInfo))
_open_token = _api(_security, "OpenProcessToken", w.HANDLE, w.DWORD, w.PHANDLE)
_get_token = _api(_security, "GetTokenInformation", w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.PDWORD)
_set_token = _api(_security, "SetTokenInformation", w.HANDLE, w.DWORD, w.LPVOID, w.DWORD)
_convert_sid = _api(_security, "ConvertSidToStringSidW", w.LPVOID, c.POINTER(w.LPWSTR))
_parse_sid = _api(_security, "ConvertStringSidToSidW", w.LPCWSTR, c.POINTER(w.LPVOID))
_sid_size = _api(_security, "GetLengthSid", w.LPVOID, result=w.DWORD)
_free = _api(_kernel, "LocalFree", w.LPVOID, result=w.LPVOID)
_close = _api(_kernel, "CloseHandle", w.HANDLE)
_current = _api(_kernel, "GetCurrentProcess", result=w.HANDLE)
_pipe = _api(_kernel, "CreatePipe", w.PHANDLE, w.PHANDLE, w.LPVOID, w.DWORD)
_peek = _api(_kernel, "PeekNamedPipe", w.HANDLE, w.LPVOID, w.DWORD, w.PDWORD, w.PDWORD, w.PDWORD)
_read = _api(_kernel, "ReadFile", w.HANDLE, w.LPVOID, w.DWORD, w.PDWORD, w.LPVOID)
_new_job = _api(_kernel, "CreateJobObjectW", w.LPVOID, w.LPCWSTR, result=w.HANDLE)
_set_job = _api(_kernel, "SetInformationJobObject", w.HANDLE, w.DWORD, w.LPVOID, w.DWORD)
_get_job = _api(_kernel, "QueryInformationJobObject", w.HANDLE, w.DWORD, w.LPVOID, w.DWORD, w.PDWORD)
_assign = _api(_kernel, "AssignProcessToJobObject", w.HANDLE, w.HANDLE)
_kill_job = _api(_kernel, "TerminateJobObject", w.HANDLE, w.UINT)
_kill_process = _api(_kernel, "TerminateProcess", w.HANDLE, w.UINT)
_resume = _api(_kernel, "ResumeThread", w.HANDLE, result=w.DWORD)
_wait = _api(_kernel, "WaitForSingleObject", w.HANDLE, w.DWORD, result=w.DWORD)
_get_exit = _api(_kernel, "GetExitCodeProcess", w.HANDLE, w.PDWORD)

_TOKEN_QUERY = 0x0008
_TOKEN_USER, _TOKEN_GROUPS, _TOKEN_INTEGRITY_LEVEL = 1, 2, 25
_LOGON32_LOGON_INTERACTIVE, _LOGON32_PROVIDER_DEFAULT = 2, 0
_LOW_INTEGRITY, _SE_GROUP_INTEGRITY = "S-1-16-4096", 0x20
_ERROR_INSUFFICIENT_BUFFER, _ERROR_BROKEN_PIPE = 122, 109
_JOB_BASIC_ACCOUNTING, _JOB_EXTENDED_LIMITS = 1, 9
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
_STARTF_USESHOWWINDOW, _STARTF_USESTDHANDLES = 1, 0x100
_CREATE_SUSPENDED, _CREATE_UNICODE_ENVIRONMENT, _CREATE_NO_WINDOW = 4, 0x400, 0x08000000
_WAIT_OBJECT_0, _WAIT_TIMEOUT, _FAILED = 0, 258, 0xFFFFFFFF
_CWF_CREATE_ONLY, _GENERIC_ALL = 1, 0x10000000
_READ_CONTROL, _WINSTA_ALL_ACCESS, _DESKTOP_ALL_ACCESS = 0x20000, 0x37F, 0x1FF
_station_lock = Lock()


def _check(ok):
    if not ok:
        raise c.WinError(c.get_last_error())


def _token_info(token, kind):
    size = w.DWORD()
    if _get_token(token, kind, None, 0, c.byref(size)) or c.get_last_error() != _ERROR_INSUFFICIENT_BUFFER:
        raise c.WinError(c.get_last_error())
    data = c.create_string_buffer(size.value)
    _check(_get_token(token, kind, data, size, c.byref(size)))
    return data


def _sid_text(sid):
    text = w.LPWSTR()
    _check(_convert_sid(sid, c.byref(text)))
    try:
        return text.value
    finally:
        _free(text)


@contextmanager
def _process_token(process):
    token = w.HANDLE()
    _check(_open_token(process, _TOKEN_QUERY, c.byref(token)))
    try:
        yield token
    finally:
        _close(token)


def _token_sid(token, kind):
    data = _token_info(token, kind)
    return _sid_text(_SidAndAttributes.from_buffer(data).sid)


def _check_worker(token, expected_sid):
    if _token_sid(token, _TOKEN_USER) != expected_sid:
        raise PermissionError("unexpected worker SID")
    # UAC により「拒否のみに使用」になった管理者グループも拒否する。
    data = _token_info(token, _TOKEN_GROUPS)
    count = _TokenGroups.from_buffer(data).count
    groups = (_SidAndAttributes * count).from_buffer(data, _TokenGroups.groups.offset)
    if any(_sid_text(group.sid) == "S-1-5-32-544" for group in groups):
        raise PermissionError("administrator account cannot be a worker")
    if _token_sid(token, _TOKEN_INTEGRITY_LEVEL) != _LOW_INTEGRITY:
        raise PermissionError("worker must run at low integrity")


def _lower_integrity(token):
    sid = w.LPVOID()
    _check(_parse_sid(_LOW_INTEGRITY, c.byref(sid)))
    try:
        # TOKEN_MANDATORY_LABEL と直後に置く SID を一緒に確保する。
        length = _sid_size(sid)
        size = c.sizeof(_SidAndAttributes)
        data = c.create_string_buffer(size + length)
        label = _SidAndAttributes.from_buffer(data)
        label.attributes = _SE_GROUP_INTEGRITY
        label.sid = c.addressof(data) + size
        c.memmove(label.sid, sid, length)
        _check(_set_token(token, _TOKEN_INTEGRITY_LEVEL, data, len(data)))
    finally:
        _free(sid)


@contextmanager
def _worker_token(username, password, expected_sid):
    with _process_token(_current()) as supervisor:
        supervisor_sid = _token_sid(supervisor, _TOKEN_USER)
        if supervisor_sid == expected_sid:
            raise PermissionError("worker must differ from supervisor")
    # 一般ユーザーにバッチログオン権を付与しない。ローカルログオン権がなければ停止。
    token = w.HANDLE()
    secret = c.create_unicode_buffer(password)
    try:
        try:
            _check(_logon(username, ".", secret, _LOGON32_LOGON_INTERACTIVE,
                          _LOGON32_PROVIDER_DEFAULT, c.byref(token)))
        finally:
            c.memset(secret, 0, c.sizeof(secret))
        _lower_integrity(token)
        _check_worker(token, expected_sid)
        yield token, supervisor_sid
    finally:
        if token.value:
            _close(token)


@contextmanager
def _object_security(supervisor_sid, worker_sid, access):
    # 親/SYSTEM と指定 SID だけに許可。作業者に WRITE_DAC・WRITE_OWNER は渡さない。
    sddl = (f"D:P(A;;GA;;;SY)(A;;GA;;;{supervisor_sid})(A;;0x{access | _READ_CONTROL:x};;;{worker_sid})"
            "S:(ML;;NW;;;LW)")
    descriptor = w.LPVOID()
    _check(_parse_sd(sddl, 1, c.byref(descriptor), None))
    try:
        yield _SecurityAttributes(c.sizeof(_SecurityAttributes), descriptor, False)
    finally:
        _free(descriptor)


def _close_object(close, handle):
    _check(close(handle))


@contextmanager
def _private_desktop(supervisor_sid, worker_sid):
    """user32 初期化用。既存のウィンドウステーションやデスクトップに権限を足さない。"""
    name = "Paddock-" + uuid4().hex
    with ExitStack() as objects:
        with _object_security(supervisor_sid, worker_sid, _WINSTA_ALL_ACCESS) as security:
            station = _new_station(name, _CWF_CREATE_ONLY, _GENERIC_ALL, c.byref(security))
            _check(station)
            objects.callback(_close_object, _close_station, station)
        # CreateDesktop はプロセスの現在のステーションに作る。起動前に必ず親へ戻す。
        with _station_lock, _object_security(supervisor_sid, worker_sid, _DESKTOP_ALL_ACCESS) as security:
            original = _get_station()
            _check(original)
            thread = _thread_id()
            previous = _get_desktop(thread)
            _check(previous)
            try:
                _check(_set_station(station))
                desktop = _new_desktop("Default", None, None, 0, _GENERIC_ALL, c.byref(security))
                _check(desktop)
                objects.callback(_close_object, _close_desktop, desktop)
            finally:
                _check(_set_station(original))
                if _get_desktop(thread) != previous:
                    _check(_set_desktop(previous))
        yield name + "\\Default"


def _environment(env):
    # Windows の環境ブロックはキー名の大文字・小文字を区別せず、末尾は NUL 2 個。
    if any(not key or "=" in key or "\0" in key or "\0" in value for key, value in env.items()):
        raise ValueError("invalid worker environment")
    if len({key.upper() for key in env}) != len(env):
        raise ValueError("duplicate worker environment key")
    entries = [f"{key}={env[key]}" for key in sorted(env, key=str.upper)]
    return c.create_unicode_buffer("\0".join(entries) + "\0")


def _launch(info, token, argv, cwd, block, output, desktop):
    # Secondary Logon 経由で標準ハンドルだけを複製する。stdin は書き手のいないパイプ。
    stdin, writer = w.HANDLE(), w.HANDLE()
    _check(_pipe(c.byref(stdin), c.byref(writer), None, 0))
    try:
        _check(_close(writer))
        startup = _StartupInfo(cb=c.sizeof(_StartupInfo), lpDesktop=desktop,
                               dwFlags=_STARTF_USESHOWWINDOW | _STARTF_USESTDHANDLES,
                               hStdInput=stdin, hStdOutput=output, hStdError=output)
        flags = _CREATE_SUSPENDED | _CREATE_UNICODE_ENVIRONMENT | _CREATE_NO_WINDOW
        command = c.create_unicode_buffer(subprocess.list2cmdline(argv))
        if len(command) > 1024:
            raise ValueError("command exceeds CreateProcessWithTokenW limit")
        _check(_create(token, 0, argv[0], command, flags, block, str(cwd),
                       c.byref(startup), c.byref(info)))
    finally:
        _close(stdin)


def _stop_job(job):
    _check(_kill_job(job, 1))
    # TerminateJobObject は非同期。子孫の終了前に次の検査へ進めない。
    accounting = _Accounting()
    while True:
        _check(_get_job(job, _JOB_BASIC_ACCOUNTING, c.byref(accounting), c.sizeof(accounting), None))
        if accounting.active == 0:
            return
        time.sleep(0.01)


def _pump(process, job, reader, log):
    # 子孫が書き口を保持したままでも、起動した本体の終了を見落とさない。
    buffer = c.create_string_buffer(65536)
    available, size, code = w.DWORD(), w.DWORD(), w.DWORD()
    done = eof = False
    drain_until = None
    while True:
        if not eof:
            if not _peek(reader, None, 0, None, c.byref(available), None):
                if c.get_last_error() != _ERROR_BROKEN_PIPE:
                    raise c.WinError(c.get_last_error())
                eof = True
            elif available.value:
                _check(_read(reader, buffer, min(len(buffer), available.value), c.byref(size), None))
                if not size.value or log.write(buffer[:size.value]) != size.value:
                    raise OSError("incomplete worker log write")
        if done:
            if eof:
                return code.value
            if not available.value:
                # ActiveProcesses can reach zero a little before the last inherited
                # pipe handle is closed by the kernel. Do not drop buffered output.
                if time.monotonic() >= drain_until:
                    raise OSError("worker output pipe still open after job exit")
                time.sleep(0.01)
            continue
        status = _wait(process, 0 if not eof and available.value else 20)
        if status == _WAIT_OBJECT_0:
            _check(_get_exit(process, c.byref(code)))
            _stop_job(job)
            drain_until = time.monotonic() + 5
            done = True
        elif status != _WAIT_TIMEOUT:
            raise c.WinError(c.get_last_error())


def run_as_worker(username: str, password: str, expected_sid: str, argv: list[str],
                  cwd: Path, env: dict[str, str], log: BinaryIO) -> int:
    """指定 SID の非管理者として実行し、stdout/stderr の原文を親が転記して終了値を返す。"""
    if not username or any(char in username for char in "\\/@\0") or not password or "\0" in password:
        raise ValueError("invalid local worker credentials")
    if not re.fullmatch(r"S-1-5-21-(?:[0-9]+-){3}[0-9]+", expected_sid):
        raise ValueError("expected a local account SID")
    if not argv or not Path(argv[0]).is_absolute() or not cwd.is_absolute():
        raise ValueError("expected absolute executable and working directory")
    if any("\0" in value or password in value for value in [*argv, str(cwd), *env, *env.values()]):
        raise ValueError("unsafe worker command or environment")
    block = _environment(env)
    with ExitStack() as handles:
        job = _new_job(None, None)
        _check(job)
        handles.callback(_close, job)
        limits = _ExtendedLimits()
        limits.basic.flags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        _check(_set_job(job, _JOB_EXTENDED_LIMITS, c.byref(limits), c.sizeof(limits)))
        reader, writer = w.HANDLE(), w.HANDLE()
        _check(_pipe(c.byref(reader), c.byref(writer), None, 0))
        handles.callback(_close, reader)
        info = _ProcessInfo()
        assigned = False
        try:
            try:
                with _worker_token(username, password, expected_sid) as (token, supervisor_sid):
                    desktop = handles.enter_context(_private_desktop(supervisor_sid, expected_sid))
                    _launch(info, token, argv, cwd, block, writer, desktop)
            finally:
                _check(_close(writer))
            _check(_assign(job, info.process))
            assigned = True
            with _process_token(info.process) as actual:
                _check_worker(actual, expected_sid)
            previous = _resume(info.thread)
            if previous == _FAILED:
                raise c.WinError(c.get_last_error())
            if previous != 1:
                raise OSError("unexpected worker suspend count")
            return _pump(info.process, job, reader, log)
        except BaseException:
            if assigned:
                _stop_job(job)
            elif info.process:
                _check(_kill_process(info.process, 1))
            raise
        finally:
            if info.thread:
                _close(info.thread)
            if info.process:
                _close(info.process)
