"""
selftest.py - end-to-end evaluation on the real machine.

Starts every Problem Lab program, measures how long SysSentinel takes to
detect it with the production thresholds, applies the fix, and measures the
effect. Also measures monitoring overhead and false positives on the normal
workload. Writes results/selftest.json and results/SELFTEST.md.

    python tools/selftest.py            (about 3-4 minutes)
"""
import json
import os
import platform
import sys
import time

import psutil

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from syssentinel import deadlock, fixes, lab, winapi   # noqa: E402
from syssentinel.detectors import Engine               # noqa: E402
from syssentinel.monitor import Monitor                # noqa: E402

MB = 1024 * 1024
R = {"machine": {"os": platform.platform(), "cpus": psutil.cpu_count(),
                 "ram_gb": round(psutil.virtual_memory().total / MB / 1024, 1),
                 "python": platform.python_version(), "admin": winapi.is_admin()}}

mon = Monitor(1.0)
eng = Engine(mon)


def tick():
    s, rows = mon.sample()
    eng.evaluate(s, rows)
    return s


def wait_for(kind, pid, timeout):
    t0 = time.time()
    while time.time() - t0 < timeout:
        t1 = time.time()
        tick()
        inc = eng.incidents.get((kind, pid))
        if inc and inc.active:
            return time.time() - t0, inc
        time.sleep(max(0, 1.0 - (time.time() - t1)))
    return None, None


def log(*a):
    print(*a, flush=True)


# 1. overhead + false positives on the normal workload -------------------------
log("[1/7] baseline: 60 s of normal workload (overhead + false positives)")
tick(); time.sleep(1)
ms, cpu = [], []
for _ in range(60):
    t1 = time.time()
    s = tick()
    ms.append(s["sample_ms"]); cpu.append(s["self_cpu"])
    time.sleep(max(0, 1.0 - (time.time() - t1)))
R["overhead"] = {"processes": s["nprocs"], "sample_ms_avg": round(sum(ms) / len(ms), 1),
                 "sample_ms_max": round(max(ms), 1), "self_cpu_pct_avg": round(sum(cpu[2:]) / len(cpu[2:]), 2),
                 "regressions": eng.stats["regressions"], "skipped_by_prefilter": eng.stats["skipped_prefilter"]}
R["false_positives"] = [{"kind": i.kind, "name": i.name, "summary": i.summary} for i in eng.history]
log("   ", R["overhead"], "false positives:", len(R["false_positives"]))

# 2. memory leak ----------------------------------------------------------------
log("[2/7] memory leak lab")
p = lab.spawn("leak")
dt, inc = wait_for("MemoryLeak", p.pid, 120)
R["leak"] = {"detected_s": round(dt, 1) if dt else None, "evidence": {k: v for k, v in (inc.evidence if inc else {}).items() if k != "fit"}}
if winapi.IS_WINDOWS and dt:
    R["leak"]["trim"] = fixes.trim(p.pid).__dict__
p.kill(); p.wait()
log("   ", R["leak"])

# 3. handle leak ----------------------------------------------------------------
log("[3/7] handle leak lab")
p = lab.spawn("handles")
dt, inc = wait_for("HandleLeak", p.pid, 120)
R["handles"] = {"detected_s": round(dt, 1) if dt else None, "evidence": inc.evidence if inc else {}}
p.kill(); p.wait()
log("   ", R["handles"])

# 4. runaway CPU + fixes ---------------------------------------------------------
log("[4/7] runaway CPU lab")
p = lab.spawn("cpu")
dt, inc = wait_for("RunawayCpu", p.pid, 60)
R["cpu"] = {"detected_s": round(dt, 1) if dt else None, "evidence": inc.evidence if inc else {}}
if winapi.IS_WINDOWS and dt:
    R["cpu"]["affinity"] = fixes.limit_affinity(p.pid, 1).__dict__
    R["cpu"]["restore"] = fixes.restore(p.pid).__dict__
    R["cpu"]["eco"] = fixes.eco_mode(p.pid).__dict__
    R["cpu"]["suspend"] = fixes.suspend(p.pid).__dict__
    fixes.resume(p.pid)
p.kill(); p.wait()
log("   ", {k: (v if not isinstance(v, dict) or "message" not in v else v["message"]) for k, v in R["cpu"].items()})

# 5. hung window ------------------------------------------------------------------
if winapi.IS_WINDOWS:
    log("[5/7] frozen window lab")
    p = lab.spawn("hang")
    t0 = time.time()
    dt, inc = wait_for("HungWindow", p.pid, 40)
    R["hang"] = {"detected_s_after_start": round(dt, 1) if dt else None,
                 "note": "window freezes 4 s after start; Windows reports a window hung after 5 s without messages",
                 "summary": inc.summary if inc else None}
    p.kill(); p.wait()
    log("   ", R["hang"])

    # 6. deadlock ---------------------------------------------------------------------
    log("[6/7] deadlock lab (5 dining philosophers on Win32 mutexes)")
    p = lab.spawn("deadlock")
    time.sleep(2.0)
    res = deadlock.scan_process(p.pid)
    R["deadlock"] = {"threads": len(res["threads"]), "blocked": len(res["blocked"]),
                     "cycles": res["cycles"], "cycle_len": [len(c) for c in res["cycles"]],
                     "kernel_reported_cycle_threads": len(res["kernel_cycle"]), "scan_ms": round(res["ms"], 1)}
    # control: a healthy process must show no cycle
    q = lab.spawn("leak"); time.sleep(1.5)
    ctl = deadlock.scan_process(q.pid)
    R["deadlock"]["control_cycles"] = len(ctl["cycles"])
    q.kill(); p.kill(); p.wait(); q.wait()
    log("   ", R["deadlock"])

    # 7. memory optimization ------------------------------------------------------------
    log("[7/7] optimize memory")
    tick()
    busy = {p for p, r in mon.procs.items() if r["cpu"] > 5}
    R["optimize"] = fixes.optimize_memory(protect={os.getpid()}, busy=busy).__dict__
    time.sleep(10)
    vm = psutil.virtual_memory()
    R["optimize"]["available_mb_after_10s"] = round(vm.available / MB)
    log("   ", R["optimize"]["message"], "| available 10 s later:", R["optimize"]["available_mb_after_10s"], "MB")

os.makedirs(os.path.join(ROOT, "results"), exist_ok=True)
with open(os.path.join(ROOT, "results", "selftest.json"), "w") as f:
    json.dump(R, f, indent=1, default=str)
log("\nwrote results/selftest.json")


# --------------------------------------------------------------- markdown summary
def fx(d):
    return d.get("message", "") if isinstance(d, dict) else ""


m = R["machine"]
L = ["# SysSentinel self-test results", "",
     "Machine: %s · %d logical CPUs · %.1f GB RAM · Python %s · admin: %s" %
     (m["os"], m["cpus"], m["ram_gb"], m["python"], m["admin"]), "",
     "| Test | Result |", "|---|---|",
     "| Monitoring cost | %d processes sampled in %.1f ms avg (max %.1f ms), SysSentinel CPU %.2f%% |" %
     (R["overhead"]["processes"], R["overhead"]["sample_ms_avg"], R["overhead"]["sample_ms_max"],
      R["overhead"]["self_cpu_pct_avg"]),
     "| Regressions avoided by prefilter | %d of %d |" %
     (R["overhead"]["skipped_by_prefilter"], R["overhead"]["skipped_by_prefilter"] + R["overhead"]["regressions"]),
     "| False positives in 60 s of normal use | %d |" % len(R["false_positives"]),
     "| Memory leak detected after | %s s (slope %s MB/min, R² %s) |" %
     (R["leak"]["detected_s"], R["leak"]["evidence"].get("slope_mb_per_min"), R["leak"]["evidence"].get("r2")),
     "| Handle leak detected after | %s s (%s handles/min) |" %
     (R["handles"]["detected_s"], R["handles"]["evidence"].get("handles_per_min")),
     "| Runaway CPU detected after | %s s (%s%% of machine) |" %
     (R["cpu"]["detected_s"], R["cpu"]["evidence"].get("machine_pct"))]
if "trim" in R["leak"]:
    L.append("| Trim working set (leak) | %s |" % fx(R["leak"]["trim"]))
for k in ("affinity", "eco", "suspend"):
    if k in R["cpu"]:
        L.append("| CPU fix: %s | %s |" % (R["cpu"][k]["action"], fx(R["cpu"][k])))
if "hang" in R:
    L.append("| Frozen window detected | %s s after start (freezes at 4 s) |" % R["hang"]["detected_s_after_start"])
if "deadlock" in R:
    d = R["deadlock"]
    L.append("| Deadlock scan | %d threads, %d blocked, cycle lengths %s, %.1f ms; healthy control: %d cycles |" %
             (d["threads"], d["blocked"], d["cycle_len"], d["scan_ms"], d["control_cycles"]))
if "optimize" in R:
    L.append("| Optimize memory | %s; available 10 s later %s MB |" % (fx(R["optimize"]), R["optimize"]["available_mb_after_10s"]))
with open(os.path.join(ROOT, "results", "SELFTEST.md"), "w", encoding="utf-8") as f:
    f.write("\n".join(L) + "\n")
print("\n".join(L))
