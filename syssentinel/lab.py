"""
lab.py - the Problem Lab: small programs that misbehave on purpose, so every
detector and fix can be demonstrated and tested on demand.

    python -m syssentinel.lab leak       leaks ~8 MB of private memory per second
    python -m syssentinel.lab handles    leaks ~200 kernel handles per second
    python -m syssentinel.lab cpu        burns every core with multithreaded math
    python -m syssentinel.lab hang       opens a window, then stops pumping messages
    python -m syssentinel.lab deadlock   5 dining philosophers on Win32 mutexes -> deadlock
    python -m syssentinel.lab deadlock_fixed  same philosophers, resource ordering -> no deadlock
"""
import os
import subprocess
import sys
import threading
import time

KINDS = {
    "leak": "Memory leak (8 MB/s)",
    "handles": "Handle leak (200/s)",
    "cpu": "Runaway CPU (all cores)",
    "hang": "Frozen window",
    "deadlock": "Deadlock (5 philosophers)",
    "deadlock_fixed": "Deadlock prevented (ordered forks)",
}


def leak(rate_mb=8):
    hoard = []
    while True:
        hoard.append(b"x" * (rate_mb * 1024 * 1024 // 4))   # touched pages, really committed
        time.sleep(0.25)


def handles(rate=200):
    from . import winapi
    hoard = []
    while True:
        for _ in range(rate // 10):
            if winapi.IS_WINDOWS:
                hoard.append(winapi.kernel32.CreateEventW(None, True, False, None))   # never CloseHandle
            else:
                hoard.append(open(os.devnull))
        time.sleep(0.1)


def cpu():
    try:
        import numpy as np
        a = np.random.rand(1500, 1500)
        while True:
            a = (a @ a) / 1500.0               # BLAS releases the GIL and uses every core
    except ImportError:
        import multiprocessing as mp
        for _ in range(os.cpu_count() or 2):
            mp.Process(target=_spin, daemon=True).start()
        _spin()


def _spin():
    x = 0
    while True:
        x += 1


def hang(after_s=4):
    import tkinter as tk
    root = tk.Tk()
    root.title("SysSentinel Lab - frozen window")
    root.geometry("420x160")
    tk.Label(root, text="This window will stop responding in %d s.\n"
                        "(its thread blocks instead of pumping messages)" % after_s,
             font=("Segoe UI", 11)).pack(expand=True)
    root.after(after_s * 1000, lambda: time.sleep(10 ** 6))
    root.mainloop()


def deadlock(n=5):
    """Dining philosophers, naive version: each takes the left fork, waits,
    then takes the right fork. Forks are kernel mutexes so WCT can see owners."""
    from . import winapi
    if winapi.IS_WINDOWS:
        forks = [winapi.kernel32.CreateMutexW(None, False, None) for _ in range(n)]
        take = lambda m: winapi.kernel32.WaitForSingleObject(m, 0xFFFFFFFF)
    else:
        forks = [threading.Lock() for _ in range(n)]
        take = lambda m: m.acquire()

    def philosopher(i):
        take(forks[i])               # left fork
        time.sleep(0.5)              # everyone now holds a left fork
        take(forks[(i + 1) % n])     # right fork: blocks forever -> circular wait

    for i in range(n):
        threading.Thread(target=philosopher, args=(i,), name="philosopher-%d" % i, daemon=True).start()
    while True:
        time.sleep(3600)


def deadlock_fixed(n=5):
    """Dining philosophers with deadlock PREVENTION: break circular wait by
    giving the forks a total order. Every philosopher picks up the LOWER
    numbered fork first, so philosopher 4 takes fork 0 before fork 4 and the
    cycle can never close. They eat and think forever; a scan shows 0 cycles."""
    from . import winapi
    if winapi.IS_WINDOWS:
        forks = [winapi.kernel32.CreateMutexW(None, False, None) for _ in range(n)]
        take = lambda m: winapi.kernel32.WaitForSingleObject(m, 0xFFFFFFFF)
        give = lambda m: winapi.kernel32.ReleaseMutex(m)
    else:
        forks = [threading.Lock() for _ in range(n)]
        take = lambda m: m.acquire()
        give = lambda m: m.release()

    def philosopher(i):
        first, second = sorted((i, (i + 1) % n))     # total ordering of resources
        while True:
            take(forks[first])
            time.sleep(0.05)
            take(forks[second])
            time.sleep(0.2)                           # eating
            give(forks[second])
            give(forks[first])
            time.sleep(0.2)                           # thinking

    for i in range(n):
        threading.Thread(target=philosopher, args=(i,), name="philosopher-%d" % i, daemon=True).start()
    while True:
        time.sleep(3600)


def spawn(kind):
    """Start a lab program as a separate process and return its Popen."""
    flags = 0
    if sys.platform == "win32" and kind != "hang":
        flags = 0x08000000           # CREATE_NO_WINDOW
    exe = sys.executable
    if kind == "hang" and sys.platform == "win32" and exe.lower().endswith("python.exe"):
        w = exe[:-10] + "pythonw.exe"
        if os.path.exists(w):
            exe = w
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return subprocess.Popen([exe, "-m", "syssentinel.lab", kind], cwd=root, creationflags=flags)


if __name__ == "__main__":
    k = sys.argv[1] if len(sys.argv) > 1 else ""
    fn = {"leak": leak, "handles": handles, "cpu": cpu, "hang": hang, "deadlock": deadlock,
          "deadlock_fixed": deadlock_fixed}.get(k)
    if not fn:
        print(__doc__)
        sys.exit(2)
    fn()
