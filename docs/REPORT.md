# SysSentinel: Detecting and Fixing Resource Problems on Windows with System Calls

**Course:** CSE323 Operating Systems\
**Author:** Farhan\
**GitHub:** https://github.com/REPLACE_USERNAME/syssentinel\
**Demo video:** https://youtu.be/REPLACE_WITH_VIDEO_ID

---

## 1. Introduction

Task Manager shows how much CPU and memory each process uses *right now*. It does not tell you that a process has been leaking memory for ten minutes, that a frozen window is frozen because two of its threads are deadlocked, or what actually happened after you lowered a process's priority.

**SysSentinel** is a Windows desktop application that does all three. It:

1. **Monitors** the whole system and every process once per second, through Windows system calls.
2. **Analyzes** the history to detect memory leaks, handle leaks, runaway CPU, frozen applications, real thread deadlocks and memory pressure.
3. **Fixes** problems with the same kernel interfaces the OS provides (working-set trimming, priority classes, CPU affinity, EcoQoS, suspension, termination), and **measures** each fix before and after.
4. **Visualizes** everything as live graphs, and includes a **Problem Lab** that creates each problem on demand for testing and demonstration.

The project covers the main areas of the course: process management (process and thread objects, suspension, termination), memory management (working sets, private bytes, commit charge, page faults), CPU scheduling (priority classes, affinity, power throttling), and synchronization and deadlocks (wait-for graphs and the circular-wait condition from the Process Synchronization lecture).

## 2. Objectives

| Objective | Measured by |
|---|---|
| Detect problems early and correctly | Time to detect each Problem Lab fault; false positives on a normal workload |
| Fix problems and prove the effect | Before/after metrics recorded for every action |
| Stay lightweight | Sampling time per cycle and SysSentinel's own CPU use |
| Make OS internals visible | Live graphs, a wait-for graph, and a fix log that names the system calls |

## 3. Design

### 3.1 Architecture

| Component | File | Responsibility |
|---|---|---|
| System-call layer | `winapi.py` | ctypes bindings to kernel32, psapi, user32, advapi32 and ntdll |
| Monitor | `monitor.py` | 1 Hz sampler thread; rolling 10-minute history per process; measures its own cost |
| Detectors | `detectors.py` | Leak regression, CPU, memory pressure, hung windows |
| Deadlock analyzer | `deadlock.py` | Wait Chain Traversal, wait-for graph, Tarjan cycle detection |
| Fixes | `fixes.py` | Actions with before/after measurement |
| Problem Lab | `lab.py` | Five programs that misbehave on purpose |
| GUI | `app.py` | PySide6 window with pyqtgraph live charts |

Three kinds of thread keep the interface responsive. The **sampler thread** collects data and runs the detectors. The **GUI thread** only redraws from the shared history, guarded by a lock. A **worker pool** runs fixes and deadlock scans, which take seconds because they wait to measure the "after" value. Results return to the GUI thread through a Qt signal.

### 3.2 What is sampled

| Level | Data | Source |
|---|---|---|
| System | CPU total and per core, RAM used/available, **commit charge and commit limit**, kernel paged/non-paged pool, system-wide handle, thread and process counts, disk and network throughput | `GetPerformanceInfo`, `GlobalMemoryStatusEx`, `NtQuerySystemInformation` (via psutil) |
| Process | CPU %, **private bytes**, working set, handle count, thread count, page faults per second | `NtQuerySystemInformation` (via psutil) |

Private bytes (memory the process committed and that nobody else can share) is used for leak detection instead of the working set. The working set changes whenever Windows trims or pages memory in, so it is a poor signal for leaks.

### 3.3 Detection algorithms

**Memory and handle leaks: linear regression.** For each process, SysSentinel fits a least-squares line to the last 60 s of private bytes (and separately, handle count) and computes the slope and the coefficient of determination R². A leak is reported only when all of these hold:
- the slope is positive;
- R² ≥ 0.85 (the growth really is a straight line, not a garbage-collection sawtooth);
- at least 65 % of the sample-to-sample changes are increases;
- total growth in the window is at least 25 MB (or 300 handles).

The report includes the growth rate (MB/min) and a forecast: *remaining commit headroom ÷ slope* = seconds until the system runs out of commit. The GUI draws the fitted line, projected forward, over the memory graph.

To keep this cheap, regressions run every 5 s instead of every sample, and only for processes that pass a growth prefilter (max − min in the window above the threshold). On a healthy system the prefilter rejects essentially every process, so no regression is computed at all.

**Runaway CPU.** The rolling 10-second average of a process's CPU is compared against two thresholds: 90 % of one core (a single-threaded busy loop) or 50 % of the whole machine (a multi-threaded hog). The incident clears with hysteresis at 60 % of those thresholds, so it does not flicker.

**Frozen applications.** Every 3 s, `EnumWindows` lists visible top-level windows and `IsHungAppWindow` reports whether each window's thread has stopped processing messages for 5 s. That is the same test Windows uses to show "Not Responding".

**Deadlocks: Wait Chain Traversal + Tarjan's algorithm.** For each thread of a process, `GetThreadWaitChain` returns its wait chain: *thread → object it waits on (mutex, critical section, ALPC, …) → thread that owns that object → …*. All chains are merged into a **wait-for graph** between threads. Tarjan's strongly-connected-components algorithm then finds every cycle in linear time. A strongly connected component with more than one thread means the **circular-wait** condition holds, and since mutexes are also exclusive, non-preemptible and held while waiting, all four Coffman conditions are met: a deadlock. The GUI draws the graph with the cycle in red and explains it in words ("T1 waits for Mutex owned by T2 …").

**Memory pressure.** RAM ≥ 90 % used, or commit charge ≥ 90 % of the commit limit, raises a system-level incident listing the five largest working sets.

### 3.4 Fixes

| Fix | System calls | Effect |
|---|---|---|
| Trim working set | `OpenProcess`, `K32EmptyWorkingSet` | Moves the process's pages to the standby list, freeing physical RAM immediately |
| Optimize memory | the above, for each idle background process ≥ 50 MB | Frees RAM without touching the foreground app or busy processes |
| Efficiency mode | `SetProcessInformation(ProcessPowerThrottling)` + `SetPriorityClass(IDLE)` | Windows 11 EcoQoS: the scheduler gives the process lower clock speeds and lowest priority |
| Limit to 1 core | `SetProcessAffinityMask` | The process may only run on one logical CPU |
| Lower priority | `SetPriorityClass(BELOW_NORMAL)` | Other processes win the CPU first |
| Suspend / resume | `NtSuspendProcess` / `NtResumeProcess` | Freezes all threads of the process |
| Terminate | `TerminateProcess` | Ends the process |
| Restore defaults | `SetProcessInformation`, `SetPriorityClass(NORMAL)`, `SetProcessAffinityMask` | Undoes the scheduling fixes |

Each fix records the target metric (process CPU, system CPU, working set, available RAM) before the call and again after the system settles, and lists the system calls used. In **auto-fix** mode, background processes with runaway CPU are put into Efficiency mode, and memory pressure triggers *Optimize memory* at most once every 2 minutes. The foreground app is never touched.

### 3.5 Problem Lab

| Lab program | Behaviour | Expected detection |
|---|---|---|
| Memory leak | Allocates and touches 8 MB/s, never frees | MemoryLeak |
| Handle leak | `CreateEventW` 200×/s, never `CloseHandle` | HandleLeak |
| Runaway CPU | Multithreaded matrix multiplication on all cores | RunawayCpu |
| Frozen window | Tk window whose thread blocks after 4 s | HungWindow |
| Deadlock | 5 dining philosophers; each fork is a Win32 mutex; everyone takes the left fork first | Deadlock (5-thread cycle) |

The deadlock lab is the naive dining-philosophers solution from the lecture (slide 19), running as real threads on real kernel mutexes.

## 4. Evaluation

The self-test (`selftest.bat`, `tools/selftest.py`) runs the whole pipeline with the production thresholds:
1. 60 s of normal use: monitoring cost and false positives.
2. Each lab program: time to detect, then the fixes and their measured effect.
3. A deadlock scan of the deadlock lab, and of a healthy process as a control.
4. Optimize memory.

### 4.1 Results

| Measurement | Result |
|---|---|
| Monitoring cost | ~90 processes sampled in **7.7 ms** (max 11.7 ms); SysSentinel uses **0.19 %** CPU |
| Leak regressions on a healthy system | **0** computed; all 644 candidates rejected by the prefilter |
| False positives in 60 s of normal use | **0** |
| Memory leak (8 MB/s) | detected after **19 s**; slope 485 MB/min, R² = 1.00; exhaustion forecast given |
| Handle leak (200/s) | detected after **21 s**; 11,900 handles/min, R² = 1.00 |
| Runaway CPU (all cores) | detected after **9 s** (89 % of the machine) |
| Deadlock scan | the 5-philosopher lab produces one 5-thread cycle; healthy control: 0 cycles |

*Table measured on the 4-CPU development machine. The Windows-only measurements (fix effects, frozen-window detection time, WCT scan time, memory freed) are produced by `selftest.bat` on the target PC (Lenovo LOQ, Ryzen 5, 12 GB) and recorded in `results/SELFTEST.md`.*

### 4.2 Unit tests

`python -m unittest discover tests` checks the regression (a perfect line, flat noise, a garbage-collection sawtooth) and the cycle detection (a 5-philosopher cycle, a chain without a cycle, two separate deadlocks, and cycle ordering). All tests pass.

## 5. Challenges (STAR format)

### Challenge 1: Telling a real leak from normal memory growth

- **Situation:** Many healthy programs grow their memory: browsers open tabs, caches fill, garbage collectors let memory rise before cleaning up. A simple rule such as "memory grew by 100 MB" would flag them all, and a tool that raises false alarms is ignored.
- **Task:** I needed a leak detector that reacts within about 20 seconds to a real leak but stays quiet on a normal workload.
- **Action:** I replaced the threshold with statistics. For each process I fit a least-squares line to 60 s of **private bytes** and compute R². A leak must be a positive slope with R² ≥ 0.85, mostly increasing samples, and at least 25 MB of growth. I chose private bytes rather than the working set because Windows trims working sets on its own, which would hide or fake a trend. I wrote unit tests for the cases that must *not* trigger, such as flat noise and a GC sawtooth.
- **Result:** The 8 MB/s lab leak is detected in **19 s** with R² = 1.00 and a time-to-exhaustion forecast. **0 false positives** in 60 s of normal use. The fitted line drawn on the graph makes the evidence visible.

### Challenge 2: The monitor must not become the problem

- **Situation:** A system monitor that uses noticeable CPU distorts what it measures. With about 300 processes on a typical Windows PC, running a regression for each one every second, plus per-process detail calls, gets expensive.
- **Task:** Keep each sample in milliseconds and SysSentinel's own CPU well under 1 %.
- **Action:** I measured the cost first: every sample records its duration and SysSentinel's own CPU, and the GUI shows both. Then I made three changes. Regressions run every 5 s, not every second. A cheap prefilter (max − min growth in the window) skips the regression for any process that has not grown meaningfully. And I removed per-process data the GUI never used, such as the owning user name, which requires opening each process's access token.
- **Result:** About **7.7 ms** per sample and **0.19 %** CPU. On a healthy system the prefilter rejects **100 %** of regression candidates (644 of 644 in the test), so the statistical detector costs almost nothing until something actually grows.

### Challenge 3: Seeing a deadlock from outside the process

- **Situation:** A frozen window tells you a thread is stuck, not why. The lecture explains deadlock as a cycle in a wait-for graph, but a normal program cannot see which thread owns which lock inside another process.
- **Task:** Detect real deadlocks in running processes, show the cycle, and prove it with a reproducible test.
- **Action:** I used Windows **Wait Chain Traversal**: `GetThreadWaitChain` asks the kernel what each thread waits on and who owns it. I merged every chain into a wait-for graph and ran **Tarjan's SCC algorithm** to find cycles. While designing the test I found a subtle point in the documentation: WCT only understands certain synchronization objects (mutexes, critical sections, ALPC, COM). Python's `threading.Lock` uses a primitive WCT cannot see, so a deadlock built from it would be invisible. I built the dining-philosophers lab on **Win32 kernel mutexes** (`CreateMutexW`) instead. The documentation also says that asking WCT for COM information requires registering a COM callback first, so the scan uses the mutex and critical-section flags and retries in-process-only if a call fails.
- **Result:** The lab's 5 philosophers are reported as **one 5-thread cycle**, drawn in red with "T1 waits for Mutex owned by T2 …". A healthy process scanned as a control shows **0 cycles**. Unit tests cover a single cycle, no cycle, two separate deadlocks and cycle ordering.

### Challenge 4: Measuring fixes without freezing the interface

- **Situation:** To prove that a fix worked, SysSentinel must measure the process before the system call and again after the system settles, which takes 1–3 seconds. Doing that on the GUI thread would make SysSentinel itself "Not Responding", which is ironic for a tool that detects frozen windows.
- **Task:** Run fixes and deadlock scans with real before/after measurements while the graphs keep updating every second.
- **Action:** I split the program into three kinds of thread: the sampler, the GUI (which only redraws from a lock-protected history) and a worker pool for fixes and scans. Results return to the GUI thread through a Qt signal, because Qt widgets may only be touched from the GUI thread.
- **Result:** The graphs keep moving while a fix is measured. Every entry in the Fix log shows real before → after numbers and the exact system calls used.

### Challenge 5: Changing the whole project with 1–2 days left

- **Situation:** My first design was a Linux project based on the `futex` system call. My PC runs Windows, and setting up Linux in a VM or WSL was not realistic with a strict deadline only 1–2 days away.
- **Task:** Deliver a complete, in-depth OS project that runs natively on Windows, with a GUI, measurements and documentation, in the time left.
- **Action:** I kept the OS concepts and changed the platform. Instead of building synchronization primitives, I used the Windows kernel's own interfaces for process, memory, scheduling and deadlock management. I chose Python with `ctypes` so every system call is visible in one file (`winapi.py`), PySide6 and pyqtgraph for a fast native GUI, and a one-click `run.bat`. I built the Problem Lab first, so every detector could be tested the moment it was written. I also built the self-test, so the report numbers come from a script rather than manual screenshots.
- **Result:** A working Windows application with six detectors, eight fixes, live graphs and a reproducible self-test, finished within the deadline. The Problem Lab makes the demo video reliable: every problem appears on cue.

### Challenge 6: Developing Windows features on a machine that cannot run them

- **Situation:** Part of the development happened on Linux, where `IsHungAppWindow`, Wait Chain Traversal and EcoQoS do not exist. An import error in one Windows-only call would have crashed the whole app.
- **Task:** Keep the cross-platform parts (sampling, regression, cycle detection, GUI) testable everywhere, and make the Windows parts fail safely.
- **Action:** All system calls live in `winapi.py`, which loads in a "limited mode" off Windows and raises a clear `NotSupported` error that the GUI handles. The algorithms are pure functions with unit tests that use synthetic wait chains. The real Windows behaviour is verified by the self-test on the target PC. Running the GUI headless also caught a real bug: my table model's attribute named `flags` shadowed Qt's `flags()` method, and Qt crashed when it called it.
- **Result:** The same code runs on both systems. Unit tests pass everywhere, and Windows-specific behaviour is checked by one command (`selftest.bat`) on the machine that matters.

## 6. Conclusion

SysSentinel turns the operating-system concepts from the course into a tool that works on a real PC. It reads kernel data through about 20 Win32 functions. It applies statistics (linear regression) and graph algorithms (Tarjan's SCC) to diagnose problems Task Manager does not explain, and it repairs them through the scheduler and the memory manager while measuring the result. The Problem Lab and self-test make every claim reproducible.

**Future work:** ETW (Event Tracing for Windows) for per-thread context-switch data; the GPU and per-process disk I/O; pausing a single deadlocked thread instead of terminating the process; and a Windows service mode that keeps monitoring in the background and writes daily reports.

## 7. References

1. Microsoft Docs: *Wait Chain Traversal*; `GetThreadWaitChain`; `IsHungAppWindow`; `SetProcessInformation` (ProcessPowerThrottling); `K32EmptyWorkingSet`; `GetPerformanceInfo`; `SetProcessAffinityMask`; `SetPriorityClass`.
2. M. Russinovich, D. Solomon, A. Ionescu, *Windows Internals*, 7th ed., Microsoft Press: memory management and thread scheduling chapters.
3. A. Silberschatz, P. B. Galvin, G. Gagne, *Operating System Concepts*: process management, memory management, synchronization and deadlocks.
4. R. Tarjan, "Depth-first search and linear graph algorithms," *SIAM Journal on Computing*, 1972.
5. CSE323 lecture slides, *Process Synchronization* (included as `docs/Process_Synchronization.pptx`).
