"""Unit tests that run on any OS (python -m unittest discover tests)."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from syssentinel.deadlock import build_graph, find_cycles   # noqa: E402
from syssentinel.detectors import linreg, monotonic_fraction  # noqa: E402


def T(tid, status="Blocked"):
    return {"kind": "thread", "tid": tid, "status": status, "pid": 1}


def L(kind="Mutex"):
    return {"kind": "lock", "type": kind, "status": "Owned", "name": ""}


class Regression(unittest.TestCase):
    def test_perfect_line(self):
        s, i, r2 = linreg([0, 1, 2, 3], [10, 12, 14, 16])
        self.assertAlmostEqual(s, 2); self.assertAlmostEqual(i, 10); self.assertAlmostEqual(r2, 1)

    def test_flat_noise_is_not_a_leak(self):
        ys = [100, 103, 99, 101, 102, 98, 100, 101]
        s, _, r2 = linreg(list(range(8)), ys)
        self.assertLess(r2, 0.5)

    def test_sawtooth_gc_pattern_is_not_a_leak(self):
        # memory that grows and is then garbage-collected: fit is poor
        ys = [100, 110, 120, 100, 110, 120, 100, 110, 120]
        _, _, r2 = linreg(list(range(len(ys))), ys)
        self.assertLess(r2, 0.85)

    def test_monotonic_fraction(self):
        self.assertEqual(monotonic_fraction([1, 2, 3, 4]), 1.0)
        self.assertEqual(monotonic_fraction([4, 3, 2, 1]), 0.0)


class Deadlock(unittest.TestCase):
    def test_five_philosophers_cycle(self):
        n = 5
        chains = {}
        for i in range(n):          # thread i waits on fork owned by thread i+1
            nodes = []
            for k in range(n):
                nodes += [T(100 + (i + k) % n), L()]
            chains[100 + i] = nodes[:-1]
        cyc = find_cycles(build_graph(chains))
        self.assertEqual(len(cyc), 1)
        self.assertEqual(sorted(cyc[0]), [100, 101, 102, 103, 104])

    def test_chain_without_cycle(self):
        chains = {1: [T(1), L(), T(2), L(), T(3, "Running")]}
        self.assertEqual(find_cycles(build_graph(chains)), [])

    def test_two_separate_deadlocks(self):
        chains = {1: [T(1), L(), T(2), L(), T(1)], 3: [T(3), L(), T(4), L(), T(3)], 5: [T(5), L(), T(1)]}
        cyc = find_cycles(build_graph(chains))
        self.assertEqual(sorted(sorted(c) for c in cyc), [[1, 2], [3, 4]])

    def test_cycle_order_follows_waits(self):
        chains = {1: [T(1), L(), T(3), L(), T(2), L(), T(1)]}
        cyc = find_cycles(build_graph(chains))[0]
        self.assertEqual(cyc, [1, 3, 2])


if __name__ == "__main__":
    unittest.main()
