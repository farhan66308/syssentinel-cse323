"""
monitor.py - samples the whole system and every process once per interval
and keeps a rolling history that the detectors and graphs read.

Cost matters: a monitor that eats the CPU it is supposed to watch is useless,
so each sample measures its own duration and SysSentinel's own CPU use.
"""
import logging
import os
import threading
import time
import traceback
from collections import deque

import psutil

from . import winapi

# Errors go to syssentinel.log next to the app (pythonw has no console).
LOG_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "syssentinel.log")
log = logging.getLogger("syssentinel")
if not log.handlers:
    try:
        _h = logging.FileHandler(LOG_PATH, encoding="utf-8")
    except OSError:
        _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(_h)
    log.setLevel(logging.INFO)

HISTORY_SECONDS = 600          # keep 10 minutes per process
SYSTEM_HISTORY = 600

ATTRS = ["name", "cpu_percent", "memory_info", "num_threads", "create_time"]
if winapi.IS_WINDOWS:
    ATTRS.append("num_handles")
else:
    ATTRS.append("num_fds")


class ProcHistory:
    __slots__ = ("pid", "name", "t", "cpu", "private", "ws", "handles", "faults", "last")

    def __init__(self, pid, name, maxlen):
        self.pid, self.name = pid, name
        self.t = deque(maxlen=maxlen)
        self.cpu = deque(maxlen=maxlen)
        self.private = deque(maxlen=maxlen)
        self.ws = deque(maxlen=maxlen)
        self.handles = deque(maxlen=maxlen)
        self.faults = deque(maxlen=maxlen)
        self.last = None


class Monitor:
    def __init__(self, interval=1.0):
        self.interval = interval
        self.ncpu = psutil.cpu_count(logical=True) or 1
        self.lock = threading.Lock()
        self.procs = {}                      # pid -> latest row
        self.hist = {}                       # pid -> ProcHistory
        self.sys_hist = deque(maxlen=SYSTEM_HISTORY)
        self.listeners = []
        self._stop = threading.Event()
        self._prev_disk = psutil.disk_io_counters()
        self._prev_net = psutil.net_io_counters()
        self._prev_t = time.monotonic()
        self._self = psutil.Process(os.getpid())
        self._self.cpu_percent(None)
        self._prev_faults = {}
        psutil.cpu_percent(None, percpu=True)
        self.start_time = time.time()
        self.last_error = None          # shown in the GUI status bar
        self.errors = 0
        self._swap_broken = False

    # -------------------------------------------------------------- errors
    def _note(self, e):
        """Remember an error for the GUI and write its traceback to the log once per kind."""
        self.errors += 1
        msg = "%s: %s" % (type(e).__name__, e)
        if msg != self.last_error:
            log.error("monitor: %s\n%s", msg, traceback.format_exc())
        self.last_error = msg

    def _safe(self, fn):
        try:
            return fn()
        except Exception as e:
            self._note(e)
            return None

    def _swap(self, vm):
        """Page-file use. psutil reads it from a PDH performance counter on Windows,
        and PDH fails on PCs whose counters are disabled or corrupted
        ("PdhAddEnglishCounterW failed"). Fall back to GetPerformanceInfo:
        page file in use ~= commit charge - physical RAM in use."""
        if not self._swap_broken:
            try:
                sw = psutil.swap_memory()
                return sw.used, sw.total
            except Exception as e:
                self._swap_broken = True          # don't retry a broken counter every second
                log.warning("swap_memory failed (%s); using GetPerformanceInfo instead", e)
        if winapi.IS_WINDOWS:
            try:
                pi = winapi.performance_info()
                total = max(0, pi["commit_limit"] - vm.total)
                used = min(total, max(0, pi["commit_total"] - (vm.total - vm.available)))
                return used, total
            except Exception as e:
                self._note(e)
        return 0, 0

    # -------------------------------------------------------------- sampling
    def sample(self):
        t0 = time.perf_counter()
        now = time.time()
        mono = time.monotonic()
        dt = max(1e-3, mono - self._prev_t)
        self._prev_t = mono

        per_core = psutil.cpu_percent(None, percpu=True) or [0.0]
        vm = psutil.virtual_memory()
        sw_used, sw_total = self._swap(vm)
        disk = self._safe(psutil.disk_io_counters)
        net = self._safe(psutil.net_io_counters)
        pd, pn = self._prev_disk, self._prev_net
        sysrow = {
            "t": now,
            "cpu": sum(per_core) / max(1, len(per_core)),
            "per_core": per_core,
            "mem_total": vm.total, "mem_used": vm.total - vm.available,
            "mem_avail": vm.available, "mem_percent": vm.percent,
            "swap_used": sw_used, "swap_total": sw_total,
            "disk_read": max(0, disk.read_bytes - pd.read_bytes) / dt if disk and pd else 0,
            "disk_write": max(0, disk.write_bytes - pd.write_bytes) / dt if disk and pd else 0,
            "net_rx": max(0, net.bytes_recv - pn.bytes_recv) / dt if net and pn else 0,
            "net_tx": max(0, net.bytes_sent - pn.bytes_sent) / dt if net and pn else 0,
        }
        self._prev_disk, self._prev_net = disk, net
        if winapi.IS_WINDOWS:
            try:
                sysrow.update(winapi.performance_info())
            except Exception as e:
                self._note(e)

        rows = {}
        for p in psutil.process_iter(ATTRS, ad_value=None):
          try:
            info = p.info
            pid = p.pid
            if pid == 0:
                continue                      # System Idle Process is not a real process
            mi = info.get("memory_info")
            if mi is None:
                continue
            # Windows: private bytes (commit charge of the process). Elsewhere: RSS.
            private = getattr(mi, "private", None) or getattr(mi, "pagefile", None) or mi.rss
            faults = getattr(mi, "num_page_faults", None)
            fault_rate = 0.0
            if faults is not None:
                prev = self._prev_faults.get(pid)
                if prev is not None:
                    fault_rate = max(0.0, (faults - prev) / dt)
                self._prev_faults[pid] = faults
            cpu = info.get("cpu_percent") or 0.0
            rows[pid] = {
                "pid": pid, "name": info.get("name") or "?",
                "cpu": cpu,                         # % of ONE core (can exceed 100)
                "cpu_norm": cpu / self.ncpu,        # % of the whole machine
                "ws": mi.rss, "private": private,
                "handles": info.get("num_handles", info.get("num_fds")) or 0,
                "threads": info.get("num_threads") or 0,
                "faults_s": fault_rate,
                "created": info.get("create_time") or 0,
            }
          except Exception as e:        # one odd process must never kill the sample
            self._note(e)

        with self.lock:
            for pid, r in rows.items():
                h = self.hist.get(pid)
                if h is None or h.name != r["name"]:
                    h = self.hist[pid] = ProcHistory(pid, r["name"], int(HISTORY_SECONDS / self.interval))
                h.t.append(now); h.cpu.append(r["cpu"]); h.private.append(r["private"])
                h.ws.append(r["ws"]); h.handles.append(r["handles"]); h.faults.append(r["faults_s"])
                h.last = r
            for pid in list(self.hist):
                if pid not in rows:
                    del self.hist[pid]
                    self._prev_faults.pop(pid, None)
            self.procs = rows
            sysrow["nprocs"] = len(rows)
            sysrow["sample_ms"] = (time.perf_counter() - t0) * 1000
            sysrow["self_cpu"] = self._self.cpu_percent(None) / self.ncpu
            self.sys_hist.append(sysrow)
        return sysrow, rows

    # -------------------------------------------------------------- thread
    def run_forever(self):
        while not self._stop.is_set():
            t0 = time.monotonic()
            try:
                sysrow, rows = self.sample()
                for cb in list(self.listeners):
                    cb(sysrow, rows)
            except Exception as e:          # never let the sampler die
                self._note(e)
            self._stop.wait(max(0.05, self.interval - (time.monotonic() - t0)))

    def start(self):
        th = threading.Thread(target=self.run_forever, name="sampler", daemon=True)
        th.start()
        return th

    def stop(self):
        self._stop.set()

    def history(self, pid):
        with self.lock:
            h = self.hist.get(pid)
            if h is None:
                return None
            return {"t": list(h.t), "cpu": list(h.cpu), "private": list(h.private),
                    "ws": list(h.ws), "handles": list(h.handles), "faults": list(h.faults),
                    "name": h.name}
