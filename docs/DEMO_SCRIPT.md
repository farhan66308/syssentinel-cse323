# Demo video script: SysSentinel (target 2:50)

**Before recording**
- Close unneeded apps. Launch with `run_as_admin.bat` so every fix works.
- Let SysSentinel run for 1 minute first, so the graphs have history.
- Record at 1080p: OBS, or Xbox Game Bar (`Win + Alt + R`; it records one app window). Speak slowly. Recording the voice afterwards is fine.

| # | Time | On screen | Say (roughly) |
|---|---|---|---|
| 1 | 0:00–0:15 | GitHub README, highlights table | "This is SysSentinel, a system doctor for Windows. Task Manager shows what's using resources now. SysSentinel tells you what's going wrong, why, and fixes it, using Windows system calls." |
| 2 | 0:15–0:35 | **Overview** page: health score, CPU per core, RAM vs commit charge | "Every second it samples every process through the kernel. Here's CPU per core, physical RAM against commit charge, disk and network. And here's what it costs: about 8 milliseconds per sample and well under one percent CPU." |
| 3 | 0:35–1:05 | **Problem lab** → start *Memory leak*, then **Processes**: select the python process, show the memory graph | "To demonstrate, the problem lab starts programs that misbehave on purpose. This one leaks 8 megabytes a second. SysSentinel doesn't just use a threshold: it fits a regression line to private bytes. Here's the trend, the slope in MB per minute, and the R-squared, so a normal app that grows and frees memory isn't flagged." |
| 4 | 1:05–1:20 | **Problems** page: MemoryLeak row, evidence panel with forecast, click *Terminate* | "Detected in about 20 seconds, with a forecast of when the system would run out of memory. One click terminates it." |
| 5 | 1:20–1:50 | Lab → *Runaway CPU*; Overview CPU jumps to ~100 %; Problems → **Efficiency mode**, then **Fix log** | "Now a CPU hog on every core. Detected in about 10 seconds. Efficiency mode calls SetProcessInformation for EcoQoS and drops its priority. The fix log shows the measured effect, before and after, and the exact system calls." |
| 6 | 1:50–2:25 | Lab → *Deadlock*; **Deadlock analyzer** → *Scan all hung / lab processes*; red cycle graph | "This is the dining philosophers problem from our lecture, running as real threads on Windows mutexes. Each philosopher holds the left fork and waits for the right. Wait Chain Traversal asks the kernel who waits on whom, and Tarjan's algorithm finds the cycle: five threads in circular wait, a deadlock." |
| 7 | 2:25–2:40 | Lab → *Frozen window*; wait ~6 s; Problems shows HungWindow | "And a frozen window is detected the same way Windows decides 'Not Responding'." |
| 8 | 2:40–2:50 | **Report** page → Export HTML, open it in the browser | "Everything is logged and exported as a report. All of it runs natively on Windows. Thanks for watching." |

**If short on time:** cut shot 7.

**After uploading:** set the YouTube video to *Unlisted* and replace `REPLACE_WITH_VIDEO_ID` in `README.md` and `docs/REPORT.md`.
