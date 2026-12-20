"""
winapi.py - direct Windows system calls through ctypes.

Every OS-level operation SysSentinel performs is defined here, so the report
can point at exactly which kernel32 / psapi / user32 / advapi32 / ntdll
functions are used. On non-Windows systems the module loads in a
"limited" mode: IS_WINDOWS is False and the functions raise
NotSupported, which the rest of the app handles gracefully.
"""
import ctypes
import sys
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"


class NotSupported(OSError):
    pass


# ----------------------------------------------------------------- constants
PROCESS_TERMINATE = 0x0001
PROCESS_SET_INFORMATION = 0x0200
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_SET_QUOTA = 0x0100
PROCESS_SUSPEND_RESUME = 0x0800
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
PROCESS_VM_READ = 0x0010

PRIORITY = {
    "idle": 0x00000040,
    "below_normal": 0x00004000,
    "normal": 0x00000020,
    "above_normal": 0x00008000,
    "high": 0x00000080,
}
PRIORITY_NAMES = {v: k for k, v in PRIORITY.items()}

ProcessPowerThrottling = 4          # PROCESS_INFORMATION_CLASS
PROCESS_POWER_THROTTLING_CURRENT_VERSION = 1
PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 0x1

# Wait Chain Traversal
WCT_MAX_NODE_COUNT = 16
WCT_OBJNAME_LENGTH = 128
WCT_OUT_OF_PROC_FLAG = 0x1
WCT_OUT_OF_PROC_COM_FLAG = 0x2
WCT_OUT_OF_PROC_CS_FLAG = 0x4
WCTP_GETINFO_ALL_FLAGS = 0x7

WCT_OBJECT_TYPE = {1: "CriticalSection", 2: "SendMessage", 3: "Mutex", 4: "Alpc", 5: "Com",
                   6: "ThreadWait", 7: "ProcessWait", 8: "Thread", 9: "ComActivation",
                   10: "Unknown", 11: "SocketIo", 12: "SmbIo"}
WCT_STATUS = {1: "NoAccess", 2: "Running", 3: "Blocked", 4: "PidOnly", 5: "PidOnlyRpcss",
              6: "Owned", 7: "NotOwned", 8: "Abandoned", 9: "Unknown", 10: "Error"}


# ----------------------------------------------------------------- structures
class PROCESS_POWER_THROTTLING_STATE(ctypes.Structure):
    _fields_ = [("Version", wintypes.ULONG), ("ControlMask", wintypes.ULONG),
                ("StateMask", wintypes.ULONG)]


class PERFORMANCE_INFORMATION(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD),
                ("CommitTotal", ctypes.c_size_t), ("CommitLimit", ctypes.c_size_t),
                ("CommitPeak", ctypes.c_size_t), ("PhysicalTotal", ctypes.c_size_t),
                ("PhysicalAvailable", ctypes.c_size_t), ("SystemCache", ctypes.c_size_t),
                ("KernelTotal", ctypes.c_size_t), ("KernelPaged", ctypes.c_size_t),
                ("KernelNonpaged", ctypes.c_size_t), ("PageSize", ctypes.c_size_t),
                ("HandleCount", wintypes.DWORD), ("ProcessCount", wintypes.DWORD),
                ("ThreadCount", wintypes.DWORD)]


class _LockObject(ctypes.Structure):
    _fields_ = [("ObjectName", wintypes.WCHAR * WCT_OBJNAME_LENGTH),
                ("Timeout", ctypes.c_longlong), ("Alertable", wintypes.BOOL)]


class _ThreadObject(ctypes.Structure):
    _fields_ = [("ProcessId", wintypes.DWORD), ("ThreadId", wintypes.DWORD),
                ("WaitTime", wintypes.DWORD), ("ContextSwitches", wintypes.DWORD)]


class _NodeUnion(ctypes.Union):
    _fields_ = [("LockObject", _LockObject), ("ThreadObject", _ThreadObject)]


class WAITCHAIN_NODE_INFO(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("ObjectType", ctypes.c_int), ("ObjectStatus", ctypes.c_int), ("u", _NodeUnion)]


# ----------------------------------------------------------------- bindings
if IS_WINDOWS:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    ntdll = ctypes.WinDLL("ntdll")
    psapi = ctypes.WinDLL("psapi", use_last_error=True)

    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.GetPriorityClass.argtypes = [wintypes.HANDLE]
    kernel32.GetPriorityClass.restype = wintypes.DWORD
    kernel32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    kernel32.GetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_size_t),
                                                ctypes.POINTER(ctypes.c_size_t)]
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.K32EmptyWorkingSet.argtypes = [wintypes.HANDLE]
    kernel32.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.WaitForSingleObject.restype = wintypes.DWORD
    kernel32.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel32.ReleaseMutex.restype = wintypes.BOOL
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    psapi.GetPerformanceInfo.argtypes = [ctypes.POINTER(PERFORMANCE_INFORMATION), wintypes.DWORD]

    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p]
    advapi32.AdjustTokenPrivileges.argtypes = [wintypes.HANDLE, wintypes.BOOL, ctypes.c_void_p,
                                               wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]

    ntdll.NtSuspendProcess.argtypes = [wintypes.HANDLE]
    ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsHungAppWindow.argtypes = [wintypes.HWND]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetForegroundWindow.restype = wintypes.HWND

    advapi32.OpenThreadWaitChainSession.argtypes = [wintypes.DWORD, ctypes.c_void_p]
    advapi32.OpenThreadWaitChainSession.restype = wintypes.HANDLE
    advapi32.CloseThreadWaitChainSession.argtypes = [wintypes.HANDLE]
    advapi32.GetThreadWaitChain.argtypes = [wintypes.HANDLE, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD,
                                            ctypes.POINTER(wintypes.DWORD),
                                            ctypes.POINTER(WAITCHAIN_NODE_INFO),
                                            ctypes.POINTER(wintypes.BOOL)]
    advapi32.GetThreadWaitChain.restype = wintypes.BOOL


def _need_windows():
    if not IS_WINDOWS:
        raise NotSupported("This action needs Windows")


def _err(what):
    code = ctypes.get_last_error()
    msg = {5: "Access denied (run SysSentinel as administrator for system processes)",
           87: "Invalid parameter", 6: "Invalid handle"}.get(code, ctypes.FormatError(code).strip())
    return OSError("%s failed: %s (error %d)" % (what, msg, code))


class ProcHandle:
    """Context manager around OpenProcess / CloseHandle."""

    def __init__(self, pid, access):
        _need_windows()
        self.h = kernel32.OpenProcess(access, False, pid)
        if not self.h:
            raise _err("OpenProcess(pid=%d)" % pid)

    def __enter__(self):
        return self.h

    def __exit__(self, *a):
        kernel32.CloseHandle(self.h)


# ----------------------------------------------------------------- memory / system
def performance_info():
    """GetPerformanceInfo: commit charge, kernel pools, handle/thread counts."""
    _need_windows()
    pi = PERFORMANCE_INFORMATION()
    pi.cb = ctypes.sizeof(pi)
    if not psapi.GetPerformanceInfo(ctypes.byref(pi), pi.cb):
        raise _err("GetPerformanceInfo")
    pg = pi.PageSize
    return {"commit_total": pi.CommitTotal * pg, "commit_limit": pi.CommitLimit * pg,
            "commit_peak": pi.CommitPeak * pg, "system_cache": pi.SystemCache * pg,
            "kernel_paged": pi.KernelPaged * pg, "kernel_nonpaged": pi.KernelNonpaged * pg,
            "handles": pi.HandleCount, "processes": pi.ProcessCount, "threads": pi.ThreadCount}


def empty_working_set(pid):
    """K32EmptyWorkingSet: move all of a process's pages to the standby list."""
    with ProcHandle(pid, PROCESS_SET_QUOTA | PROCESS_QUERY_INFORMATION) as h:
        if not kernel32.K32EmptyWorkingSet(h):
            raise _err("EmptyWorkingSet")


# ----------------------------------------------------------------- scheduling
def get_priority(pid):
    with ProcHandle(pid, PROCESS_QUERY_LIMITED_INFORMATION) as h:
        return PRIORITY_NAMES.get(kernel32.GetPriorityClass(h), "unknown")


def set_priority(pid, name):
    with ProcHandle(pid, PROCESS_SET_INFORMATION) as h:
        if not kernel32.SetPriorityClass(h, PRIORITY[name]):
            raise _err("SetPriorityClass")


def get_affinity(pid):
    with ProcHandle(pid, PROCESS_QUERY_LIMITED_INFORMATION) as h:
        pm, sm = ctypes.c_size_t(), ctypes.c_size_t()
        if not kernel32.GetProcessAffinityMask(h, ctypes.byref(pm), ctypes.byref(sm)):
            raise _err("GetProcessAffinityMask")
        return pm.value, sm.value


def set_affinity(pid, mask):
    with ProcHandle(pid, PROCESS_SET_INFORMATION | PROCESS_QUERY_LIMITED_INFORMATION) as h:
        if not kernel32.SetProcessAffinityMask(h, mask):
            raise _err("SetProcessAffinityMask")


def set_eco_qos(pid, enable=True):
    """SetProcessInformation(ProcessPowerThrottling): Windows 11 'Efficiency mode'.
    The scheduler prefers efficient cores and lower clock speeds for the process."""
    st = PROCESS_POWER_THROTTLING_STATE(PROCESS_POWER_THROTTLING_CURRENT_VERSION,
                                        PROCESS_POWER_THROTTLING_EXECUTION_SPEED,
                                        PROCESS_POWER_THROTTLING_EXECUTION_SPEED if enable else 0)
    with ProcHandle(pid, PROCESS_SET_INFORMATION) as h:
        if not kernel32.SetProcessInformation(h, ProcessPowerThrottling, ctypes.byref(st), ctypes.sizeof(st)):
            raise _err("SetProcessInformation(PowerThrottling)")


def suspend(pid):
    with ProcHandle(pid, PROCESS_SUSPEND_RESUME) as h:
        st = ntdll.NtSuspendProcess(h)
        if st != 0:
            raise OSError("NtSuspendProcess NTSTATUS 0x%08x" % (st & 0xFFFFFFFF))


def resume(pid):
    with ProcHandle(pid, PROCESS_SUSPEND_RESUME) as h:
        st = ntdll.NtResumeProcess(h)
        if st != 0:
            raise OSError("NtResumeProcess NTSTATUS 0x%08x" % (st & 0xFFFFFFFF))


def terminate(pid, code=1):
    with ProcHandle(pid, PROCESS_TERMINATE) as h:
        if not kernel32.TerminateProcess(h, code):
            raise _err("TerminateProcess")


# ----------------------------------------------------------------- windows (GUI hang)
def top_level_windows():
    """EnumWindows + IsHungAppWindow: visible top-level windows and whether
    their thread has stopped pumping messages for 5+ seconds."""
    _need_windows()
    out = []

    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n > 0:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                pid = wintypes.DWORD()
                tid = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                out.append({"hwnd": hwnd, "title": buf.value, "pid": pid.value, "tid": tid,
                            "hung": bool(user32.IsHungAppWindow(hwnd))})
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return out


def foreground_pid():
    if not IS_WINDOWS:
        return None
    hwnd = user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


# ----------------------------------------------------------------- wait chains (deadlock)
class WaitChainSession:
    """OpenThreadWaitChainSession / GetThreadWaitChain / Close...: asks the
    kernel what each thread is blocked on and who owns that object."""

    def __init__(self):
        _need_windows()
        self.h = advapi32.OpenThreadWaitChainSession(0, None)   # synchronous session
        if not self.h:
            raise _err("OpenThreadWaitChainSession")

    def chain(self, tid):
        nodes = (WAITCHAIN_NODE_INFO * WCT_MAX_NODE_COUNT)()
        count = wintypes.DWORD(WCT_MAX_NODE_COUNT)
        cycle = wintypes.BOOL(False)
        ok = advapi32.GetThreadWaitChain(self.h, 0, WCT_OUT_OF_PROC_FLAG | WCT_OUT_OF_PROC_CS_FLAG, tid,
                                         ctypes.byref(count), nodes, ctypes.byref(cycle))
        if not ok:                       # retry in-process only (e.g. protected target)
            count = wintypes.DWORD(WCT_MAX_NODE_COUNT)
            ok = advapi32.GetThreadWaitChain(self.h, 0, 0, tid, ctypes.byref(count), nodes, ctypes.byref(cycle))
        if not ok:
            return None, False
        out = []
        for i in range(min(count.value, WCT_MAX_NODE_COUNT)):
            n = nodes[i]
            t = WCT_OBJECT_TYPE.get(n.ObjectType, str(n.ObjectType))
            s = WCT_STATUS.get(n.ObjectStatus, str(n.ObjectStatus))
            if t == "Thread":
                out.append({"kind": "thread", "pid": n.ThreadObject.ProcessId,
                            "tid": n.ThreadObject.ThreadId, "status": s,
                            "wait_ms": n.ThreadObject.WaitTime})
            else:
                out.append({"kind": "lock", "type": t, "status": s,
                            "name": n.LockObject.ObjectName or ""})
        return out, bool(cycle.value)

    def close(self):
        advapi32.CloseThreadWaitChainSession(self.h)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


# ----------------------------------------------------------------- privileges
_ADMIN = None


def is_admin():
    global _ADMIN
    if _ADMIN is None:
        try:
            _ADMIN = IS_WINDOWS and bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            _ADMIN = False
    return _ADMIN


def enable_debug_privilege():
    """AdjustTokenPrivileges(SeDebugPrivilege): lets an elevated SysSentinel
    open and inspect processes owned by other users and services."""
    if not IS_WINDOWS:
        return False
    try:
        return _enable_debug_privilege()
    except Exception:
        return False


def _enable_debug_privilege():
    class LUID(ctypes.Structure):
        _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]

    class LUID_AND_ATTRIBUTES(ctypes.Structure):
        _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]

    class TOKEN_PRIVILEGES(ctypes.Structure):
        _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]

    tok = wintypes.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0020 | 0x0008, ctypes.byref(tok)):
        return False
    luid = LUID()
    if not advapi32.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(luid)):
        kernel32.CloseHandle(tok)
        return False
    tp = TOKEN_PRIVILEGES(1, (LUID_AND_ATTRIBUTES * 1)(LUID_AND_ATTRIBUTES(luid, 0x2)))
    advapi32.AdjustTokenPrivileges(tok, False, ctypes.byref(tp), 0, None, None)
    ok = ctypes.get_last_error() == 0
    kernel32.CloseHandle(tok)
    return ok
