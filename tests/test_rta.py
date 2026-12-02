"""Tests for exact response-time analysis (hand-computed cases)."""
import unittest

from schedlab.model import CriticalSection, Mutex, Thread, ThreadSet
from schedlab.rta import blocking_time, rta_analyze


def two_thread_set():
    # Low:  C=2, T=10. High: C=3, T=20.
    # High: R = 3. Low: R = 2 + ceil(R/20)*3 -> 2 -> 5 -> 5.
    return ThreadSet(threads=[
        Thread(name="low", priority=10, period_ms=10, wcet_ms=2),
        Thread(name="high", priority=20, period_ms=20, wcet_ms=3),
    ])


class TestRTA(unittest.TestCase):
    def test_hand_computed(self):
        report = rta_analyze(two_thread_set())
        by_name = {t.name: t for t in report.threads}
        self.assertEqual(by_name["high"].response_ms, 3)
        self.assertEqual(by_name["low"].response_ms, 5)
        self.assertTrue(report.schedulable)

    def test_utilization_bound(self):
        # U = 0.2 + 0.15 = 0.35; bound for n=2 is 2*(sqrt(2)-1) = 0.828.
        report = rta_analyze(two_thread_set())
        self.assertAlmostEqual(report.utilization, 0.35)
        self.assertAlmostEqual(report.liu_layland_bound, 2 * (2 ** 0.5 - 1))
        self.assertTrue(report.utilization_test_passed)

    def test_overloaded_set_is_not_schedulable(self):
        ts = ThreadSet(threads=[
            Thread(name="a", priority=10, period_ms=10, wcet_ms=8),
            Thread(name="b", priority=20, period_ms=10, wcet_ms=8),
        ])
        report = rta_analyze(ts)
        self.assertFalse(report.schedulable)

    def test_blocking_inherit_is_one_section(self):
        ts = ThreadSet(
            threads=[
                Thread(name="low", priority=10, period_ms=100, wcet_ms=30,
                       critical_sections=[CriticalSection(mutex="m", hold_ms=15, offset_ms=5)]),
                Thread(name="high", priority=90, period_ms=25, wcet_ms=6,
                       critical_sections=[CriticalSection(mutex="m", hold_ms=2, offset_ms=1)]),
            ],
            mutexes=[Mutex(name="m", protocol="inherit")])
        high = next(t for t in ts.threads if t.name == "high")
        b, detail = blocking_time(ts, high)
        self.assertEqual(b, 15)
        self.assertIn("inherit", detail)

    def test_blocking_none_is_unbounded(self):
        ts = ThreadSet(
            threads=[
                Thread(name="low", priority=10, period_ms=100, wcet_ms=30,
                       critical_sections=[CriticalSection(mutex="m", hold_ms=15, offset_ms=5)]),
                Thread(name="high", priority=90, period_ms=25, wcet_ms=6,
                       critical_sections=[CriticalSection(mutex="m", hold_ms=2, offset_ms=1)]),
            ],
            mutexes=[Mutex(name="m", protocol="none")])
        high = next(t for t in ts.threads if t.name == "high")
        b, detail = blocking_time(ts, high)
        self.assertEqual(b, 15)
        self.assertIn("UNBOUNDED", detail)

    def test_deadline_shorter_than_period(self):
        ts = ThreadSet(threads=[
            Thread(name="a", priority=10, period_ms=20, wcet_ms=6, deadline_ms=10),
            Thread(name="b", priority=20, period_ms=20, wcet_ms=6),
        ])
        report = rta_analyze(ts)
        by_name = {t.name: t for t in report.threads}
        self.assertFalse(by_name["a"].schedulable)


if __name__ == "__main__":
    unittest.main()
