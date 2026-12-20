"""
deadlock.py - deadlock detection with Wait Chain Traversal (WCT).

For every thread of a process we ask the kernel (GetThreadWaitChain) for its
wait chain: thread -> object it waits on -> thread that owns the object -> ...
From all chains we build a wait-for graph between threads and find cycles
with Tarjan's strongly-connected-components algorithm. A cycle is exactly
the "circular wait" condition from the lecture: a deadlock.
"""
import time

import psutil

from . import winapi


def build_graph(chains):
    """chains: {tid: [node, node, ...]} as returned by WaitChainSession.chain.
    Returns (edges thread->thread with the lock between them, lock labels)."""
    edges = {}
    for tid, nodes in chains.items():
        for i in range(len(nodes) - 2):
            a, lock, b = nodes[i], nodes[i + 1], nodes[i + 2]
            if a.get("kind") == "thread" and lock.get("kind") == "lock" and b.get("kind") == "thread":
                label = lock.get("type", "?") + (" " + lock["name"] if lock.get("name") else "")
                edges[(a["tid"], b["tid"])] = label
    return edges


def find_cycles(edges):
    """Tarjan SCC on the wait-for graph. Any SCC with >1 node (or a self loop)
    is a set of threads waiting on each other forever."""
    graph = {}
    for (a, b) in edges:
        graph.setdefault(a, []).append(b)
        graph.setdefault(b, [])
    index, low, on, stack, out = {}, {}, set(), [], []
    counter = [0]

    def strong(v):
        index[v] = low[v] = counter[0]; counter[0] += 1
        stack.append(v); on.add(v)
        for w in graph[v]:
            if w not in index:
                strong(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp = []
            while True:
                w = stack.pop(); on.discard(w); comp.append(w)
                if w == v:
                    break
            if len(comp) > 1 or (v, v) in edges:
                out.append(order_cycle(comp, graph))

    for v in list(graph):
        if v not in index:
            strong(v)
    return out


def order_cycle(comp, graph):
    """Return the SCC's threads in wait order (t1 waits for t2 waits for ...)."""
    comp_set = set(comp)
    start = min(comp)
    order, cur = [start], start
    while True:
        nxt = next((w for w in graph[cur] if w in comp_set and w not in order), None)
        if nxt is None:
            break
        order.append(nxt); cur = nxt
    return order


def scan_process(pid):
    """Walk every thread of pid. Returns a dict the GUI and engine consume."""
    t0 = time.perf_counter()
    tids = [t.id for t in psutil.Process(pid).threads()]
    chains, kernel_cycle = {}, set()
    with winapi.WaitChainSession() as s:
        for tid in tids:
            nodes, cyc = s.chain(tid)
            if nodes:
                chains[tid] = nodes
                if cyc:
                    kernel_cycle.add(tid)
    edges = build_graph(chains)
    cycles = find_cycles(edges)
    blocked = [tid for tid, n in chains.items() if n and n[0].get("status") == "Blocked"]
    return {"pid": pid, "threads": tids, "chains": chains, "edges": edges,
            "cycles": cycles, "deadlocked_tids": sorted({t for c in cycles for t in c} | kernel_cycle),
            "blocked": blocked, "kernel_cycle": sorted(kernel_cycle),
            "ms": (time.perf_counter() - t0) * 1000}
