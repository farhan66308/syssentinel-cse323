"""
fixes.py - actions that repair a problem, each measured before and after.

Every fix returns a FixResult with the metric it is meant to improve,
sampled just before the system call and again after the system settles,
so the GUI and the report can show the real effect instead of a claim.
"""
import time
from dataclasses import dataclass, field

import psutil

from . import winapi

MB = 1024 * 1024


@dataclass
class FixResult:
    action: str
    target: str
    ok: bool
    message: str
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    syscalls: list = field(default_factory=list)
    t: float = field(default_factory=time.time)

    def delta_text(self):
        parts = []
        for k, b in self.before.items():
            a = self.after.get(k)
            if a is None or not isinstance(b, (int, float)):
                continue
            unit = "MB" if "mb" in k else "%" if "pct" in k else ""
            parts.append("%s %s%s → %s%s" % (k.replace("_mb", "").replace("_pct", "").replace("_", " "),
                                            _fmt(b), unit, _fmt(a), unit))
        return ", ".join(parts)


def _fmt(v):
    return "%.0f" % v if abs(v) >= 10 else "%.1f" % v


def _proc_metrics(pid, settle=0.0):
    p = psutil.Process(pid)
    p.cpu_percent(None)
    time.sleep(max(settle, 1.0))
    mi = p.memory_info()
    return p, {"proc_cpu_pct": p.cpu_percent(None), "ws_mb": mi.rss / MB,
               "sys_cpu_pct": psutil.cpu_percent(None)}


def _sys_metrics(window=1.5):
    psutil.cpu_percent(None)
    time.sleep(window)
    vm = psutil.virtual_memory()
    return {"sys_cpu_pct": psutil.cpu_percent(None), "available_mb": vm.available / MB,
            "used_pct": vm.percent}


def _run(action, pid, fn, syscalls, settle=2.0):
    name = psutil.Process(pid).name()
    try:
        _, before = _proc_metrics(pid)
        fn()
        _, after = _proc_metrics(pid, settle)
        res = FixResult(action, "%s (%d)" % (name, pid), True, "applied", before, after, syscalls)
        res.message = res.delta_text()
        return res
    except (OSError, psutil.Error) as e:
        return FixResult(action, "%s (%d)" % (name, pid), False, str(e), syscalls=syscalls)


# ------------------------------------------------------------------ CPU fixes
def eco_mode(pid):
    """Efficiency mode = EcoQoS + idle priority (what Task Manager does)."""
    return _run("Efficiency mode", pid,
                lambda: (winapi.set_eco_qos(pid, True), winapi.set_priority(pid, "idle")),
                ["SetProcessInformation(ProcessPowerThrottling)", "SetPriorityClass(IDLE)"])


def limit_affinity(pid, cores=1):
    def fn():
        mask = 0
        for i in range(cores):
            mask |= 1 << (psutil.cpu_count() - 1 - i)     # last cores, away from core 0
        winapi.set_affinity(pid, mask)
    return _run("Limit to %d core%s" % (cores, "s" if cores > 1 else ""), pid, fn,
                ["SetProcessAffinityMask"])


def lower_priority(pid):
    return _run("Lower priority", pid, lambda: winapi.set_priority(pid, "below_normal"),
                ["SetPriorityClass(BELOW_NORMAL)"])


def restore(pid):
    def fn():
        winapi.set_eco_qos(pid, False)
        winapi.set_priority(pid, "normal")
        _, sysmask = winapi.get_affinity(pid)
        winapi.set_affinity(pid, sysmask)
    return _run("Restore defaults", pid, fn,
                ["SetProcessInformation", "SetPriorityClass(NORMAL)", "SetProcessAffinityMask"])


def suspend(pid):
    return _run("Suspend", pid, lambda: winapi.suspend(pid), ["NtSuspendProcess"], settle=1.0)


def resume(pid):
    return _run("Resume", pid, lambda: winapi.resume(pid), ["NtResumeProcess"], settle=1.0)


def kill(pid):
    name = psutil.Process(pid).name()
    before = _sys_metrics(1.0)
    try:
        winapi.terminate(pid)
    except OSError as e:
        return FixResult("Terminate", "%s (%d)" % (name, pid), False, str(e), syscalls=["TerminateProcess"])
    after = _sys_metrics(1.5)
    r = FixResult("Terminate", "%s (%d)" % (name, pid), True, "", before, after, ["TerminateProcess"])
    r.message = r.delta_text()
    return r


# ------------------------------------------------------------------ memory fixes
def trim(pid):
    name = psutil.Process(pid).name()
    try:
        b = psutil.Process(pid).memory_info().rss / MB
        avail_b = psutil.virtual_memory().available / MB
        winapi.empty_working_set(pid)
        time.sleep(0.5)
        a = psutil.Process(pid).memory_info().rss / MB
        avail_a = psutil.virtual_memory().available / MB
        r = FixResult("Trim working set", "%s (%d)" % (name, pid), True, "",
                      {"ws_mb": b, "available_mb": avail_b}, {"ws_mb": a, "available_mb": avail_a},
                      ["OpenProcess", "K32EmptyWorkingSet"])
        r.message = "freed %.0f MB of RAM (%s)" % (b - a, r.delta_text())
        return r
    except (OSError, psutil.Error) as e:
        return FixResult("Trim working set", "%s (%d)" % (name, pid), False, str(e),
                         syscalls=["K32EmptyWorkingSet"])


def optimize_memory(min_ws_mb=50, protect=(), busy=()):
    """Trim the working sets of every idle background process above min_ws_mb.
    The foreground app and SysSentinel itself are left alone."""
    fg = winapi.foreground_pid()
    vm0 = psutil.virtual_memory()
    trimmed, failed, freed_ws = [], 0, 0.0
    for p in psutil.process_iter(["name", "memory_info"]):
        mi = p.info.get("memory_info")
        if not mi or mi.rss < min_ws_mb * MB or p.pid in (fg,) or p.pid in protect:
            continue
        if p.pid in busy:            # busy processes would fault their pages straight back in
            continue
        try:
            winapi.empty_working_set(p.pid)
            trimmed.append(p.info["name"])
            freed_ws += mi.rss / MB
        except OSError:
            failed += 1
    time.sleep(1.0)
    vm1 = psutil.virtual_memory()
    r = FixResult("Optimize memory", "%d processes" % len(trimmed), True, "",
                  {"available_mb": vm0.available / MB, "used_pct": vm0.percent},
                  {"available_mb": vm1.available / MB, "used_pct": vm1.percent},
                  ["EnumProcesses", "OpenProcess", "K32EmptyWorkingSet"])
    r.message = "trimmed %d processes (%d skipped: access denied), %s" % (len(trimmed), failed, r.delta_text())
    return r


ACTIONS = {
    "eco": ("Efficiency mode", eco_mode),
    "affinity": ("Limit to 1 core", limit_affinity),
    "priority": ("Lower priority", lower_priority),
    "suspend": ("Suspend", suspend),
    "resume": ("Resume", resume),
    "trim": ("Trim working set", trim),
    "kill": ("Terminate", kill),
    "restore": ("Restore defaults", restore),
}
