"""Choose concurrency for a production step, without changing machine-wide settings."""
import ctypes
import os


class _MemoryStatus(ctypes.Structure):
    _fields_ = [('length', ctypes.c_uint32), ('load', ctypes.c_uint32)] + [
        (field, ctypes.c_uint64) for field in (
            'physical', 'available', 'commit_limit', 'commit_free',
            'virtual', 'virtual_free', 'extended',
        )
    ]


def _memory_status():
    status = _MemoryStatus()
    status.length = ctypes.sizeof(status)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return status
    return None


def has_headroom():
    """Recheck at each step. Keep the original limits on smaller or busy machines."""
    if os.name != 'nt' or os.environ.get('PADDOCK_LOW_MEMORY') == '1':
        return False
    if (os.process_cpu_count() or 1) < 16:
        return False
    status = _memory_status()
    if status is None:
        return False
    gib = 1 << 30
    return status.physical >= 60 * gib and min(status.available, status.commit_free) >= 24 * gib
