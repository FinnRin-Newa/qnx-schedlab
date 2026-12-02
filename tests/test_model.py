"""Tests for the thread-set model and the YAML-subset loader."""
import unittest

from schedlab.model import (
    CriticalSection, Mutex, Thread, ThreadSet,
    load_thread_set_from_text,
)


class TestYamlLoader(unittest.TestCase):
    def test_full_example(self):
        ts = load_thread_set_from_text("""
# a comment line
mutexes:
  - name: bus_lock
    protocol: inherit
threads:
  - name: logger
    priority: 10
    policy: fifo
    period_ms: 100
    wcet_ms: 30
    critical_sections:
      - mutex: bus_lock
        hold_ms: 15
        offset_ms: 5
  - name: control
    priority: 90
    policy: fifo
    period_ms: 25
    wcet_ms: 6
""")
        self.assertEqual(len(ts.threads), 2)
        self.assertEqual(ts.threads[0].critical_sections[0].hold_ms, 15)
        self.assertEqual(ts.threads[1].deadline_ms, 25)  # defaults to period

    def test_json_input(self):
        ts = load_thread_set_from_text(
            '{"threads": [{"name": "a", "priority": 10, "period_ms": 10, "wcet_ms": 1}]}')
        self.assertEqual(ts.threads[0].name, "a")

    def test_inline_comment(self):
        ts = load_thread_set_from_text(
            "threads:\n  - name: a  # trailing comment\n    priority: 10\n"
            "    period_ms: 10\n    wcet_ms: 1\n")
        self.assertEqual(ts.threads[0].name, "a")


class TestValidation(unittest.TestCase):
    def test_priority_range(self):
        with self.assertRaises(ValueError):
            Thread(name="a", priority=256, period_ms=10, wcet_ms=1)
        with self.assertRaises(ValueError):
            Thread(name="a", priority=0, period_ms=10, wcet_ms=1)

    def test_unknown_mutex(self):
        with self.assertRaises(ValueError):
            ThreadSet(threads=[Thread(
                name="a", priority=10, period_ms=10, wcet_ms=5,
                critical_sections=[CriticalSection(mutex="nope", hold_ms=1, offset_ms=1)])])

    def test_overlapping_sections(self):
        with self.assertRaises(ValueError):
            Thread(name="a", priority=10, period_ms=10, wcet_ms=5, critical_sections=[
                CriticalSection(mutex="m", hold_ms=2, offset_ms=3),
                CriticalSection(mutex="m", hold_ms=2, offset_ms=4)])

    def test_sporadic_needs_budget(self):
        with self.assertRaises(ValueError):
            Thread(name="a", priority=10, policy="sporadic", period_ms=10, wcet_ms=5)
        with self.assertRaises(ValueError):  # wcet bigger than budget: impossible job
            Thread(name="a", priority=10, policy="sporadic", period_ms=10, wcet_ms=5,
                   budget_ms=4, replenish_ms=10)

    def test_rr_needs_timeslice(self):
        with self.assertRaises(ValueError):
            Thread(name="a", priority=10, policy="rr", period_ms=10, wcet_ms=5)

    def test_ceiling_needs_ceiling(self):
        with self.assertRaises(ValueError):
            Mutex(name="m", protocol="ceiling")


if __name__ == "__main__":
    unittest.main()
