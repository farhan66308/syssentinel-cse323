"""
detectors.py - turns raw samples into diagnoses.

  MemoryLeak     private bytes grow steadily (least-squares slope + R^2)
  HandleLeak     handle count grows steadily
  RunawayCpu     a process holds >= 90 % of a core (or half the machine)
  HungWindow     a visible window stopped pumping messages (IsHungAppWindow)
  Deadlock       threads wait on each other in a cycle (Wait Chain Traversal)
  MemoryPressure physical RAM or commit charge almost exhausted
"""
import itertools
import os
import time
from dataclasses import dataclass, field

from . import winapi

SELF_PID = os.getpid()
IGNORE = {"System", "Registry", "Idle", "System Idle Process", "Memory Compression",
          "Secure System", "smss.exe", "csrss.exe", "wininit.exe"}

MB = 1024 * 1024


def linreg(xs, ys):
    """Ordinary least squares. Returns (slope, intercept, r2)."""
    n = len(xs)
    if n < 3:
        return 0.0, 0.0, 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return 0.0, my, 0.0
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    icpt = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (icpt + slope * x)) ** 2 for x, y in zip(xs, ys))
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
    return slope, icpt, r2


def monotonic_fraction(ys):
    ups = downs = 0
    for a, b in zip(ys, ys[1:]):
        if b > a:
            ups += 1
        elif b < a:
            downs += 1
    return ups / (ups + downs) if ups + downs else 0.0


_ids = itertools.count(1)


@dataclass
class Incident:
    kind: str
    pid: object
    name: str
    severity: str                 # info / warning / critical
    summary: str
    evidence: dict = field(default_factory=dict)
    fixes: list = field(default_factory=list)
    first_seen: float = field(default_factory=time.time)
    last_seen: float = field(default_factory=time.time)
    resolved: float = 0.0
    id: int = field(default_factory=lambda: next(_ids))

    @property
    def active(self):
        return not self.resolved


class DetectorConfig:
    leak_window_s = 60          # regression window
    leak_min_samples = 20
    leak_min_growth_mb = 25     # ignore small growth
    leak_min_r2 = 0.85
    leak_min_monotonic = 0.65
    handle_min_growth = 300
    cpu_core_pct = 90           # % of one core
    cpu_machine_pct = 50        # % of whole machine
    cpu_window_s = 10
    mem_pressure_pct = 90
    commit_pressure_pct = 90
    hung_check_every_s = 3


class Engine:
    def __init__(self, monitor, cfg=None):
        self.mon = monitor
        self.cfg = cfg or DetectorConfig()
        self.incidents = {}          # (kind, pid) -> Incident
        self.history = []            # all incidents ever (for the report)
        self._last_leak_scan = 0
        self._last_hung = 0
        self.stats = {"regressions": 0, "skipped_prefilter": 0, "last_ms": 0.0}
        self.on_new = []             # callbacks(incident)

    # ---------------------------------------------------------------- helpers
    def _raise(self, kind, pid, name, severity, summary, evidence, fixes):
        key = (kind, pid)
        inc = self.incidents.get(key)
        if inc and inc.active:
            inc.summary, inc.evidence, inc.severity, inc.last_seen = summary, evidence, severity, time.time()
            return inc
        inc = Incident(kind, pid, name, severity, summary, evidence, fixes)
        self.incidents[key] = inc
        self.history.append(inc)
        for cb in self.on_new:
            cb(inc)
        return inc

    def _clear(self, kind, pid):
        inc = self.incidents.get((kind, pid))
        if inc and inc.active:
            inc.resolved = time.time()

    def active(self):
        return [i for i in list(self.incidents.values()) if i.active]

    # ---------------------------------------------------------------- main entry
    def evaluate(self, sysrow, rows):
        t0 = time.perf_counter()
        now = time.time()
        self._cpu(rows)
        if now - self._last_leak_scan >= 5:          # regressions every 5 s, not every sample
            self._last_leak_scan = now
            self._leaks(sysrow)
        self._pressure(sysrow, rows)
        if winapi.IS_WINDOWS and now - self._last_hung >= self.cfg.hung_check_every_s:
            self._last_hung = now
            self._hung()
        # processes that exited: resolve their incidents
        for (kind, pid), inc in self.incidents.items():
            if inc.active and pid is not None and pid not in rows and kind != "Deadlock":
                inc.resolved = now
                inc.evidence["note"] = "process exited"
        self.stats["last_ms"] = (time.perf_counter() - t0) * 1000

    # ---------------------------------------------------------------- CPU
    def _cpu(self, rows):
        c = self.cfg
        n = max(1, int(c.cpu_window_s / self.mon.interval))
        for pid, r in rows.items():
            if pid == SELF_PID or r["name"] in IGNORE:
                continue
            h = self.mon.hist.get(pid)
            if h is None or len(h.cpu) < n:
                continue
            recent = list(h.cpu)[-n:]
            avg = sum(recent) / n
            machine = avg / self.mon.ncpu
            if avg >= c.cpu_core_pct or machine >= c.cpu_machine_pct:
                sev = "critical" if machine >= c.cpu_machine_pct else "warning"
                self._raise("RunawayCpu", pid, r["name"], sev,
                            "%s used %.0f%% of a core (%.0f%% of the machine) for %ds"
                            % (r["name"], avg, machine, c.cpu_window_s),
                            {"avg_core_pct": round(avg, 1), "machine_pct": round(machine, 1),
                             "window_s": c.cpu_window_s},
                            ["eco", "affinity", "priority", "suspend", "kill"])
            elif avg < c.cpu_core_pct * 0.6 and machine < c.cpu_machine_pct * 0.6:
                self._clear("RunawayCpu", pid)

    # ---------------------------------------------------------------- leaks
    def _leaks(self, sysrow):
        c = self.cfg
        headroom = None
        if "commit_limit" in sysrow:
            headroom = sysrow["commit_limit"] - sysrow["commit_total"]
        else:
            headroom = sysrow["mem_avail"]
        with self.mon.lock:
            hists = list(self.mon.hist.values())
        for h in hists:
            if h.pid == SELF_PID or h.name in IGNORE or len(h.t) < c.leak_min_samples:
                continue
            t = list(h.t)
            start = t[-1] - c.leak_window_s
            idx = next((i for i, x in enumerate(t) if x >= start), 0)
            ts = t[idx:]
            if len(ts) < c.leak_min_samples:
                continue
            priv = list(h.private)[idx:]
            hnd = list(h.handles)[idx:]
            # cheap prefilter: skip the regression unless it grew meaningfully
            grew_mem = priv[-1] - min(priv) >= c.leak_min_growth_mb * MB
            grew_hnd = hnd[-1] - min(hnd) >= c.handle_min_growth
            if not grew_mem and not grew_hnd:
                self.stats["skipped_prefilter"] += 1
                self._clear("MemoryLeak", h.pid)
                self._clear("HandleLeak", h.pid)
                continue
            xs = [x - ts[0] for x in ts]
            if grew_mem:
                self.stats["regressions"] += 1
                slope, icpt, r2 = linreg(xs, priv)
                mono = monotonic_fraction(priv)
                if slope > 0 and r2 >= c.leak_min_r2 and mono >= c.leak_min_monotonic:
                    mb_min = slope * 60 / MB
                    eta = headroom / slope if slope > 0 and headroom else None
                    sev = "critical" if eta is not None and eta < 600 else "warning"
                    self._raise("MemoryLeak", h.pid, h.name, sev,
                                "%s private memory growing %.1f MB/min (R²=%.2f)" % (h.name, mb_min, r2),
                                {"slope_mb_per_min": round(mb_min, 2), "r2": round(r2, 3),
                                 "monotonic": round(mono, 2), "private_mb": round(priv[-1] / MB, 1),
                                 "grew_mb": round((priv[-1] - priv[0]) / MB, 1),
                                 "eta_exhaust_s": round(eta) if eta else None,
                                 "fit": (icpt, slope, ts[0])},
                                ["trim", "priority", "kill"])
            if grew_hnd:
                self.stats["regressions"] += 1
                slope, icpt, r2 = linreg(xs, hnd)
                if slope > 0 and r2 >= c.leak_min_r2:
                    self._raise("HandleLeak", h.pid, h.name, "warning",
                                "%s leaking %.0f handles/min (now %d, R²=%.2f)" % (h.name, slope * 60, hnd[-1], r2),
                                {"handles_per_min": round(slope * 60), "handles": hnd[-1], "r2": round(r2, 3)},
                                ["kill"])

    # ---------------------------------------------------------------- memory pressure
    def _pressure(self, sysrow, rows):
        c = self.cfg
        commit_pct = None
        if "commit_limit" in sysrow and sysrow["commit_limit"]:
            commit_pct = 100 * sysrow["commit_total"] / sysrow["commit_limit"]
        if sysrow["mem_percent"] >= c.mem_pressure_pct or (commit_pct and commit_pct >= c.commit_pressure_pct):
            top = sorted(rows.values(), key=lambda r: r["ws"], reverse=True)[:5]
            self._raise("MemoryPressure", None, "System", "critical",
                        "RAM %.0f%% used%s" % (sysrow["mem_percent"],
                                               ", commit %.0f%% of limit" % commit_pct if commit_pct else ""),
                        {"mem_percent": sysrow["mem_percent"], "commit_pct": commit_pct,
                         "top": [(r["name"], round(r["ws"] / MB)) for r in top]},
                        ["optimize"])
        elif sysrow["mem_percent"] < c.mem_pressure_pct - 5:
            self._clear("MemoryPressure", None)

    # ---------------------------------------------------------------- hung windows
    def _hung(self):
        try:
            wins = winapi.top_level_windows()
        except OSError:
            return
        hung = {}
        for w in wins:
            if w["hung"]:
                hung.setdefault(w["pid"], w)
        for pid, w in hung.items():
            name = self.mon.procs.get(pid, {}).get("name", "?")
            self._raise("HungWindow", pid, name, "critical",
                        "%s window \"%s\" is not responding" % (name, w["title"][:50]),
                        {"title": w["title"], "tid": w["tid"]},
                        ["deadlock_scan", "kill"])
        for (kind, pid), inc in list(self.incidents.items()):
            if kind == "HungWindow" and inc.active and pid not in hung:
                inc.resolved = time.time()

    # ---------------------------------------------------------------- deadlock (fed by deadlock.py)
    def report_deadlock(self, pid, name, result):
        if result["cycles"]:
            self._raise("Deadlock", pid, name, "critical",
                        "%s: %d threads deadlocked in a wait cycle" % (name, len(result["deadlocked_tids"])),
                        {"cycles": result["cycles"], "threads": len(result["threads"])},
                        ["kill"])
        else:
            self._clear("Deadlock", pid)
