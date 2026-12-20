"""Unit tests for the OS-concepts modules (run on any OS)."""
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from syssentinel import bankers, paging          # noqa: E402
from syssentinel.syncviz import BoundedBuffer    # noqa: E402

T = bankers.TEXTBOOK


class Bankers(unittest.TestCase):
    def test_need_matrix(self):
        self.assertEqual(bankers.need_matrix(T["max"], T["allocation"]),
                         [[7, 4, 3], [1, 2, 2], [6, 0, 0], [0, 1, 1], [4, 3, 1]])

    def test_textbook_state_is_safe(self):
        safe, seq, _ = bankers.safety(T["available"], T["max"], T["allocation"])
        self.assertTrue(safe)
        self.assertEqual(sorted(seq), [0, 1, 2, 3, 4])
        self.assertEqual(seq[0], 1)

    def test_request_granted_then_denied(self):
        r = bankers.request(1, [1, 0, 2], T["available"], T["max"], T["allocation"])
        self.assertTrue(r["granted"])
        self.assertEqual(r["available"], [2, 3, 0])
        p4 = bankers.request(4, [3, 3, 0], r["available"], T["max"], r["allocation"])
        self.assertFalse(p4["granted"]); self.assertIn("wait", p4["reason"])     # not available
        p0 = bankers.request(0, [0, 2, 0], r["available"], T["max"], r["allocation"])
        self.assertFalse(p0["granted"]); self.assertIn("UNSAFE", p0["reason"])   # unsafe

    def test_request_over_max_is_error(self):
        r = bankers.request(3, [1, 0, 0], T["available"], T["max"], T["allocation"])
        self.assertFalse(r["granted"]); self.assertIn("maximum", r["reason"])

    def test_unsafe_state(self):
        safe, seq, _ = bankers.safety([0, 0], [[2, 2], [2, 2]], [[1, 1], [1, 1]])
        self.assertFalse(safe); self.assertEqual(seq, [])

    def test_detection_textbook(self):
        alloc = [[0, 1, 0], [2, 0, 0], [3, 0, 3], [2, 1, 1], [0, 0, 2]]
        req = [[0, 0, 0], [2, 0, 2], [0, 0, 0], [1, 0, 0], [0, 0, 2]]
        self.assertEqual(bankers.detect([0, 0, 0], alloc, req), [])
        req[2] = [0, 0, 1]
        self.assertEqual(bankers.detect([0, 0, 0], alloc, req), [1, 2, 3, 4])

    def test_validate(self):
        self.assertTrue(bankers.validate([1], [[1]], [[2]]))
        self.assertEqual(bankers.validate(T["available"], T["max"], T["allocation"]), [])


class Paging(unittest.TestCase):
    def test_belady_anomaly_fifo(self):
        self.assertEqual(paging.faults("FIFO", paging.TEXTBOOK_REFS, 3), 9)
        self.assertEqual(paging.faults("FIFO", paging.TEXTBOOK_REFS, 4), 10)
        self.assertIn(4, paging.belady_points(paging.fault_curve("FIFO", paging.TEXTBOOK_REFS)))

    def test_textbook_counts(self):
        self.assertEqual(paging.faults("OPT", paging.TEXTBOOK_REFS, 4), 6)
        self.assertEqual(paging.faults("LRU", paging.TEXTBOOK_REFS, 4), 8)
        self.assertEqual(paging.faults("FIFO", paging.CLASSIC_REFS, 3), 15)
        self.assertEqual(paging.faults("LRU", paging.CLASSIC_REFS, 3), 12)
        self.assertEqual(paging.faults("OPT", paging.CLASSIC_REFS, 3), 9)

    def test_lru_and_opt_have_no_anomaly(self):
        for alg in ("LRU", "OPT"):
            self.assertEqual(paging.belady_points(paging.fault_curve(alg, paging.TEXTBOOK_REFS)), [])

    def test_opt_is_lower_bound(self):
        for f in range(1, 6):
            best = paging.faults("OPT", paging.CLASSIC_REFS, f)
            for alg in paging.ALGORITHMS:
                self.assertLessEqual(best, paging.faults(alg, paging.CLASSIC_REFS, f))

    def test_eat(self):
        self.assertAlmostEqual(paging.eat_ns(0.001) / 1000, 8.2, places=1)

    def test_parse(self):
        self.assertEqual(paging.parse_refs("1, 2 3"), [1, 2, 3])
        self.assertRaises(ValueError, paging.parse_refs, " ")


class ProducerConsumer(unittest.TestCase):
    def test_correct_order_never_overflows(self):
        b = BoundedBuffer(size=2, producers=2, consumers=1, delay=0.02)
        b.start()
        try:
            for _ in range(20):
                time.sleep(0.05)
                s = b.snapshot()
                self.assertTrue(0 <= s["produced"] - s["consumed"] <= 2)
                self.assertFalse(s["deadlock"])
        finally:
            b.shutdown()
        self.assertGreater(s["consumed"], 5)

    def test_wrong_order_deadlocks(self):
        b = BoundedBuffer(size=1, producers=2, consumers=1, delay=0.02, wrong_order=True)
        b.start()
        try:
            deadline = time.time() + 5
            while time.time() < deadline and not b.snapshot()["deadlock"]:
                time.sleep(0.05)
            self.assertTrue(b.snapshot()["deadlock"])
        finally:
            b.shutdown()


if __name__ == "__main__":
    unittest.main()
