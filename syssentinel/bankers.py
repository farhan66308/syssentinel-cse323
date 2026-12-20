"""
bankers.py - deadlock AVOIDANCE with the Banker's algorithm (Ch 7).

Pure Python, no OS calls, so it runs and is unit-tested on any platform.

    Need = Max - Allocation
    safety():   is there an order in which every process can finish?
    request():  grant a request only if the state stays safe
    detect():   deadlock DETECTION for several instances per resource type
"""

# Textbook example (Silberschatz): 5 processes, A=10 B=5 C=7 instances.
TEXTBOOK = {
    "resources": ["A", "B", "C"],
    "available": [3, 3, 2],
    "max": [[7, 5, 3], [3, 2, 2], [9, 0, 2], [2, 2, 2], [4, 3, 3]],
    "allocation": [[0, 1, 0], [2, 0, 0], [3, 0, 2], [2, 1, 1], [0, 0, 2]],
}


def _le(a, b):
    return all(x <= y for x, y in zip(a, b))


def _add(a, b):
    return [x + y for x, y in zip(a, b)]


def _sub(a, b):
    return [x - y for x, y in zip(a, b)]


def need_matrix(max_, allocation):
    return [_sub(m, a) for m, a in zip(max_, allocation)]


def validate(available, max_, allocation):
    """Return a list of problems with the input (empty list = valid)."""
    errs = []
    m = len(available)
    if any(v < 0 for v in available):
        errs.append("Available cannot be negative.")
    for i, (mx, al) in enumerate(zip(max_, allocation)):
        if len(mx) != m or len(al) != m:
            errs.append("P%d: wrong number of resource columns." % i)
            continue
        if any(v < 0 for v in mx + al):
            errs.append("P%d: values cannot be negative." % i)
        if not _le(al, mx):
            errs.append("P%d: Allocation is larger than Max." % i)
    return errs


def safety(available, max_, allocation):
    """Safety algorithm.

    Returns (safe, sequence, steps). Each step is a dict that the GUI shows as
    one row of the trace: which process was checked, its Need, Work before,
    whether it could run, and Work after it finished and released everything.
    """
    n = len(allocation)
    need = need_matrix(max_, allocation)
    work = list(available)
    finish = [False] * n
    seq, steps = [], []
    progress = True
    while progress:
        progress = False
        for i in range(n):
            if finish[i]:
                continue
            ok = _le(need[i], work)
            before = list(work)
            if ok:
                work = _add(work, allocation[i])
                finish[i] = True
                seq.append(i)
                progress = True
            steps.append({"pid": i, "need": need[i], "work_before": before, "ok": ok,
                          "work_after": list(work)})
    return all(finish), seq, steps


def request(pid, req, available, max_, allocation):
    """Resource-request algorithm for process `pid`.

    Returns a dict: granted (bool), reason (text), and, when the request was
    tried, the pretend state and its safety result.
    """
    need = need_matrix(max_, allocation)
    if any(r < 0 for r in req):
        return {"granted": False, "reason": "A request cannot be negative."}
    if not _le(req, need[pid]):
        return {"granted": False, "reason": "Error: P%d asked for more than its declared maximum "
                                            "(Request %s > Need %s)." % (pid, req, need[pid])}
    if not _le(req, available):
        return {"granted": False, "reason": "P%d must wait: the resources are not available now "
                                            "(Request %s > Available %s)." % (pid, req, available)}
    new_avail = _sub(available, req)
    new_alloc = [list(r) for r in allocation]
    new_alloc[pid] = _add(new_alloc[pid], req)
    safe, seq, steps = safety(new_avail, max_, new_alloc)
    out = {"granted": safe, "available": new_avail, "allocation": new_alloc,
           "sequence": seq, "steps": steps}
    if safe:
        out["reason"] = ("Granted: the new state is safe. Safe sequence: %s."
                         % " → ".join("P%d" % p for p in seq))
    else:
        out["reason"] = ("Denied: the resources exist, but granting them would leave the system in an "
                         "UNSAFE state. P%d must wait and the allocation is rolled back." % pid)
    return out


def detect(available, allocation, requests):
    """Deadlock detection, several instances per resource type.

    Like the safety algorithm but uses the current Request instead of Need, and
    a process holding nothing counts as finished. Returns the deadlocked pids.
    """
    n = len(allocation)
    work = list(available)
    finish = [not any(a) for a in allocation]
    changed = True
    while changed:
        changed = False
        for i in range(n):
            if not finish[i] and _le(requests[i], work):
                work = _add(work, allocation[i])
                finish[i] = True
                changed = True
    return [i for i in range(n) if not finish[i]]
