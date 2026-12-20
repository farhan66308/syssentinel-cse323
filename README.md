# SysSentinel — a Windows system doctor

**SysSentinel watches every process on a Windows PC. It detects memory leaks, handle leaks, runaway CPU, frozen windows and real thread deadlocks, then fixes them with Windows system calls and measures the result before and after.**

CSE323 Operating Systems project. It brings the lecture topics (process management, memory management, scheduling, synchronization and deadlocks) onto a real machine. The program reads the same kernel data Task Manager uses, adds analysis that Task Manager does not have, and shows everything as live graphs.

> **Demo video (2–3 min):**
> [![SysSentinel demo](docs/img/linux_preview_overview.png)](https://youtu.be/REPLACE_WITH_VIDEO_ID)
> *Click to watch. Replace `REPLACE_WITH_VIDEO_ID` after uploading.*

---

## What it does

| | Detects | How | Fixes (Win32 call) |
|---|---|---|---|
| **Memory leak** | Private bytes rising steadily | Least-squares regression over 60 s: slope, R², monotonicity, time until commit limit | Trim working set (`K32EmptyWorkingSet`), terminate |
| **Handle leak** | Kernel handle count rising | Same regression on handle count | Terminate (`TerminateProcess`) |
| **Runaway CPU** | ≥ 90 % of a core, or ≥ 50 % of the machine, for 10 s | Rolling average per process | Efficiency mode (`SetProcessInformation` EcoQoS + `SetPriorityClass`), limit to 1 core (`SetProcessAffinityMask`), suspend (`NtSuspendProcess`) |
| **Frozen app** | Window not pumping messages | `EnumWindows` + `IsHungAppWindow` | Deadlock scan, terminate |
| **Deadlock** | Threads waiting on each other in a cycle | **Wait Chain Traversal** (`GetThreadWaitChain`) → wait-for graph → Tarjan cycle detection | Terminate |
| **Memory pressure** | RAM ≥ 90 % or commit ≥ 90 % of limit | `GlobalMemoryStatusEx`, `GetPerformanceInfo` | Optimize memory: trim idle background processes |

Plus:
- **Live graphs** of CPU (total and per core), RAM against commit charge, disk and network, with a health score.
- **Per-process history**: CPU, private memory with the fitted leak trend line, and handles.
- **Fix log**: every action with the measured before → after numbers and the exact system calls used.
- **Auto-fix mode**: runaway background processes are put into Efficiency mode automatically, and memory is optimized under pressure.
- **Problem lab**: six built-in programs (leak, handle leak, CPU hog, frozen window, dining-philosophers deadlock, and the deadlock-free ordered-forks version), so every feature can be demonstrated on demand.
- **HTML session report** with resource history, problems, fixes and deadlock scans.

### OS concepts lab (own section in the sidebar)

| Page | Course chapter | What you can do |
|---|---|---|
| **Banker's algorithm** | Ch 7 Deadlocks: avoidance | Edit Allocation / Max / Available, see Need computed live, run the safety algorithm with a step-by-step trace and safe sequence, and test resource requests (granted, must wait, or denied as unsafe). Loads the textbook example. |
| **Page replacement** | Ch 9 Virtual Memory | Simulate FIFO, LRU, OPT, Clock (second chance), LFU and MFU on any reference string. Frame-by-frame grid with faults and victims, fault rate, effective access time, a comparison chart, and a faults-vs-frames chart that flags **Belady's anomaly**. |
| **Producer–consumer** | Process Synchronization | Real threads on a bounded buffer with counting semaphores `mutex`, `empty`, `full`. Watch the buffer, semaphore values (negative = blocked threads), thread states and an event log. Switch to the wrong `wait()` order to create a deadlock, which is detected and explained. |
| **Problem lab: Deadlock prevented** | Ch 7 Deadlocks: prevention | The dining philosophers again, but every philosopher takes the lower-numbered fork first. Total ordering breaks circular wait, so a deadlock scan finds 0 cycles. |

## Screenshots

| Overview | Process detail with leak trend |
|---|---|
| ![overview](docs/img/linux_preview_overview.png) | ![processes](docs/img/linux_preview_processes.png) |

| Problems and fixes | Problem lab |
|---|---|
| ![problems](docs/img/linux_preview_problems.png) | ![lab](docs/img/linux_preview_lab.png) |

| Banker's algorithm | Page replacement | Producer–consumer deadlock |
|---|---|---|
| ![bankers](docs/img/concepts_bankers.png) | ![paging](docs/img/concepts_paging.png) | ![sync](docs/img/concepts_sync_deadlock.png) |

*Screenshots from the development build. Windows-only panels (commit charge, deadlock graph) appear on Windows.*

---

## Results

Run `selftest.bat` to measure everything on your own PC. Full results are in [`results/SELFTEST.md`](results/SELFTEST.md).

| Measurement | Result |
|---|---|
| Monitoring cost | ~90 processes sampled in **7.7 ms**; SysSentinel uses **0.19 % CPU** |
| Analysis cost | **644 of 644** leak regressions skipped by a cheap growth prefilter on a healthy system |
| False positives | **0** in 60 s of normal use |
| Memory leak (8 MB/s) | detected in **19 s**, slope 485 MB/min, R² = 1.00, time-to-exhaustion forecast |
| Handle leak (200/s) | detected in **21 s** |
| Runaway CPU (all cores) | detected in **9 s** (89 % of the machine) |
| Deadlock (5 philosophers) | 5-thread cycle found by WCT; healthy control process: 0 cycles |

*Development machine figures (4 CPUs). Windows-only rows (fix effects, frozen window, deadlock scan time) come from `selftest.bat` on the target PC.*

---

## How it works

```mermaid
flowchart LR
    K[(Windows kernel)] -->|"NtQuerySystemInformation<br/>GetPerformanceInfo<br/>EnumWindows"| S[Sampler thread<br/>1 Hz]
    S --> H[(Rolling history<br/>10 min per process)]
    H --> D[Detectors<br/>regression · thresholds · IsHungAppWindow]
    D --> P[Problems]
    P -->|user or auto-fix| F[Fixes<br/>measured before/after]
    F -->|"EmptyWorkingSet · SetPriorityClass<br/>SetProcessAffinityMask · EcoQoS<br/>NtSuspendProcess · TerminateProcess"| K
    P -->|hung or suspicious| W[Wait Chain Traversal<br/>Tarjan SCC]
    H --> G[GUI: live graphs]
```

- **Three threads.** The sampler collects data, the GUI only redraws, and a worker pool runs fixes and deadlock scans. So the window never freezes, even while a fix waits to measure its "after" value.
- **Leak detection is statistical, not a threshold.** A browser that grows and then frees memory has a poor linear fit (low R²). A real leak has a straight line. The detector needs slope > 0, R² ≥ 0.85, mostly-increasing samples and at least 25 MB of growth.
- **Deadlock detection follows the lecture.** WCT gives *thread → object → owner thread → …* for every thread. SysSentinel builds the wait-for graph and runs Tarjan's strongly-connected-components algorithm. A cycle means the *circular wait* condition holds, so the threads are deadlocked.
- **Every fix is an experiment.** The target metric is sampled, the system call is made, the system settles, and the metric is sampled again.

### Windows system calls used ([`syssentinel/winapi.py`](syssentinel/winapi.py))

| DLL | Functions |
|---|---|
| kernel32 | `OpenProcess`, `SetPriorityClass`, `GetPriorityClass`, `SetProcessAffinityMask`, `GetProcessAffinityMask`, `SetProcessInformation` (EcoQoS), `K32EmptyWorkingSet`, `TerminateProcess`, `CreateMutexW`, `CreateEventW`, `WaitForSingleObject` |
| psapi | `GetPerformanceInfo` (commit charge, kernel pools, system handle/thread counts) |
| user32 | `EnumWindows`, `IsHungAppWindow`, `GetWindowThreadProcessId`, `GetForegroundWindow` |
| advapi32 | `OpenThreadWaitChainSession`, `GetThreadWaitChain`, `AdjustTokenPrivileges` (SeDebugPrivilege) |
| ntdll | `NtSuspendProcess`, `NtResumeProcess` |

Process enumeration and counters use `psutil`, which wraps `NtQuerySystemInformation`.

---

## Run it

**Requirements:** Windows 10/11 and Python 3.10+ ([python.org](https://www.python.org/downloads/), tick *Add python.exe to PATH*).

| File | What it does |
|---|---|
| `run.bat` | First run: creates `.venv` and installs packages (~2 min). Then opens SysSentinel. |
| `run_as_admin.bat` | Same, elevated: needed to inspect or fix other users' and system processes. |
| `selftest.bat` | 4-minute end-to-end test, writes `results/SELFTEST.md`. |
| `build_exe.bat` | Optional: builds a standalone `dist\SysSentinel\SysSentinel.exe` with PyInstaller. |

Developers: `pip install -r requirements.txt`, `python -m syssentinel`, `python -m unittest discover tests`.

**Try it in 60 seconds:** open *Problem lab*, start **Memory leak**, wait about 20 s, then open *Problems* and see the leak with its slope and forecast. Click **Terminate**, then check the *Fix log*.

---

## Repository layout

```
syssentinel/winapi.py     every Win32 system call (ctypes)
syssentinel/monitor.py    1 Hz sampler + rolling history, measures its own cost
syssentinel/detectors.py  leak regression, CPU, pressure, hung windows
syssentinel/deadlock.py   Wait Chain Traversal + Tarjan cycle detection
syssentinel/fixes.py      fixes with before/after measurement
syssentinel/lab.py        misbehaving programs for demos and tests
syssentinel/app.py        PySide6 + pyqtgraph GUI
syssentinel/concepts.py   OS concepts lab pages (Banker's, page replacement, producer-consumer)
syssentinel/bankers.py    Banker's safety + request algorithms, detection algorithm
syssentinel/paging.py     FIFO / LRU / OPT / Clock / LFU / MFU simulator, Belady check, EAT
syssentinel/syncviz.py    bounded buffer on real threads with observable counting semaphores
syssentinel/report.py     HTML session report
tools/selftest.py         end-to-end evaluation on the real machine
tests/test_core.py        unit tests (regression, cycle detection)
tests/test_concepts.py    unit tests (Banker's, page replacement, producer-consumer)
docs/REPORT.md            technical report with STAR challenges
docs/DEMO_SCRIPT.md       video script and shot list
docs/SysSentinel_Presentation.pptx   project slides
docs/Process_Synchronization.pptx    course lecture slides this builds on
```

## Skills demonstrated

- **Windows internals**: process and thread objects, working sets vs private bytes vs commit charge, scheduling priority classes, CPU affinity, EcoQoS, message queues, Wait Chain Traversal, access tokens and privileges.
- **Systems programming from Python**: hand-written `ctypes` bindings, structures and unions for 20+ Win32 functions.
- **Algorithms**: least-squares regression with R² for leak detection, Tarjan SCC for deadlock detection.
- **Concurrency**: a sampler thread, a GUI thread and a worker pool, with no blocking calls on the GUI thread.
- **Engineering discipline**: measured overhead, a false-positive test, unit tests, a reproducible self-test, and honest before/after numbers.

## Report

[`docs/REPORT.md`](docs/REPORT.md): design, results and the challenges in STAR format.

*CSE323 Operating Systems · Author: Farhan · MIT License*
