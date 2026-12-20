"""
paging.py - page-replacement algorithms (Ch 9 Virtual Memory).

Windows does page replacement inside the kernel, so SysSentinel cannot change
it. This module simulates the textbook algorithms on a reference string so
they can be compared side by side, including Belady's anomaly for FIFO.
Pure Python, unit-tested on any platform.
"""

TEXTBOOK_REFS = [1, 2, 3, 4, 1, 2, 5, 1, 2, 3, 4, 5]      # Belady's anomaly string
CLASSIC_REFS = [7, 0, 1, 2, 0, 3, 0, 4, 2, 3, 0, 3, 2, 1, 2, 0, 1, 7, 0, 1]

ALGORITHMS = ["FIFO", "LRU", "OPT", "Clock", "LFU", "MFU"]
DESCRIPTIONS = {
    "FIFO": "Evict the page that has been in memory the longest. Simple, but suffers from Belady's anomaly.",
    "LRU": "Evict the page that was used least recently. A stack algorithm: never shows Belady's anomaly.",
    "OPT": "Evict the page that will not be used for the longest time. Needs the future, so it is only a "
           "lower bound to compare against.",
    "Clock": "Second chance: pages sit in a circle with a reference bit. If the bit is 1, clear it and move on; "
             "evict the first page with bit 0. This is how real kernels approximate LRU.",
    "LFU": "Evict the page with the smallest use count (ties: oldest).",
    "MFU": "Evict the page with the largest use count, assuming small counts are pages just brought in.",
}


def parse_refs(text):
    """'7 0 1, 2' -> [7, 0, 1, 2]. Raises ValueError on bad input."""
    parts = text.replace(",", " ").split()
    if not parts:
        raise ValueError("The reference string is empty.")
    return [int(p) for p in parts]


def simulate(alg, refs, nframes):
    """Run one algorithm. Returns a list of steps, one per reference:
    {"ref", "frames" (list, None = empty frame), "hit", "victim", "slot"}"""
    if nframes < 1:
        raise ValueError("Need at least one frame.")
    frames = [None] * nframes
    loaded_at = {}      # page -> time it was loaded (FIFO, ties)
    last_use = {}       # page -> last time used (LRU)
    count = {}          # page -> use count since loaded (LFU/MFU)
    refbit = {}         # page -> reference bit (Clock)
    hand = 0            # Clock hand / FIFO pointer
    steps = []
    for t, page in enumerate(refs):
        victim, slot = None, None
        if page in frames:
            hit = True
            slot = frames.index(page)
        else:
            hit = False
            if None in frames:
                slot = frames.index(None)
                if alg in ("FIFO", "Clock"):
                    hand = (slot + 1) % nframes
            else:
                if alg == "FIFO":
                    slot = hand
                    hand = (hand + 1) % nframes
                elif alg == "LRU":
                    slot = min(range(nframes), key=lambda s: last_use[frames[s]])
                elif alg == "OPT":
                    def next_use(s):
                        p = frames[s]
                        for k in range(t + 1, len(refs)):
                            if refs[k] == p:
                                return k
                        return float("inf")
                    slot = max(range(nframes), key=lambda s: (next_use(s), -s))
                elif alg == "Clock":
                    while refbit[frames[hand]]:
                        refbit[frames[hand]] = 0
                        hand = (hand + 1) % nframes
                    slot = hand
                    hand = (hand + 1) % nframes
                elif alg == "LFU":
                    slot = min(range(nframes), key=lambda s: (count[frames[s]], loaded_at[frames[s]]))
                elif alg == "MFU":
                    slot = min(range(nframes), key=lambda s: (-count[frames[s]], loaded_at[frames[s]]))
                else:
                    raise ValueError("Unknown algorithm %r" % alg)
                victim = frames[slot]
                for d in (loaded_at, count, refbit):
                    d.pop(victim, None)
            frames[slot] = page
            loaded_at[page] = t
            count[page] = 0
        last_use[page] = t
        count[page] = count.get(page, 0) + 1
        refbit[page] = 1                  # hardware sets the bit on every reference
        steps.append({"ref": page, "frames": list(frames), "hit": hit, "victim": victim, "slot": slot})
    return steps


def faults(alg, refs, nframes):
    return sum(1 for s in simulate(alg, refs, nframes) if not s["hit"])


def fault_curve(alg, refs, max_frames=7):
    """Faults for 1..max_frames frames. A rise anywhere = Belady's anomaly."""
    return [faults(alg, refs, f) for f in range(1, max_frames + 1)]


def belady_points(curve):
    """Frame counts (1-based) where adding a frame INCREASED the faults."""
    return [i + 2 for i in range(len(curve) - 1) if curve[i + 1] > curve[i]]


def eat_ns(fault_rate, mem_ns=200, fault_ms=8.0):
    """Effective access time = (1 - p) * memory access + p * page-fault time."""
    return (1 - fault_rate) * mem_ns + fault_rate * fault_ms * 1e6
