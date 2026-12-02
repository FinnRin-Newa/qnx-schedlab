"""Tests for the discrete-event scheduler simulation.

The inversion numbers are the ones the demo prints; they are asserted
here so a future change to the simulator cannot silently change the story.
"""
import unittest
from pathlib import Path

from schedlab.demo_sets import inversion_set
from schedlab.model import CriticalSection, Mutex, Thread, ThreadSet, load_thread_set
from schedlab.report import timeline_html
from schedlab.rta import rta_analyze
from schedlab.simulate import simulate

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


class TestInversion(unittest.TestCase):
    def test_without_inheritance_there_is_inversion(self):
        result = simulate(inversion_set("none"))
        self.assertEqual(result.total_misses, 0)
        self.assertAlmostEqual(result.total_inversion_ms, 16.0)
        self.assertAlmostEqual(result.threads["control"].max_response_ms, 19.0)
        self.assertAlmostEqual(result.threads["control"].blocked_ms, 26.0)
        self.assertEqual(len(result.inversions), 2)
        self.assertAlmostEqual(result.inversions[0].start_ms, 40.0)
        self.assertAlmostEqual(result.inversions[0].end_ms, 48.0)
        self.assertEqual(result.inversions[0].runners, ["telemetry"])

    def test_with_inheritance_the_inversion_is_gone(self):
        result = simulate(inversion_set("inherit"))
        self.assertEqual(result.total_inversion_ms, 0.0)
        self.assertAlmostEqual(result.threads["control"].max_response_ms, 11.0)
        self.assertLess(result.threads["control"].max_response_ms,
                        simulate(inversion_set("none")).threads["control"].max_response_ms)

    def test_rta_bound_is_safe_vs_simulation(self):
        # RTA must never be optimistic: its worst-case response for control
        # (21 ms, unbounded blocking) must cover the simulated worst (19 ms).
        rta = rta_analyze(inversion_set("none"))
        sim = simulate(inversion_set("none"))
        control_rta = next(t for t in rta.threads if t.name == "control")
        self.assertGreaterEqual(control_rta.response_ms,
                                sim.threads["control"].max_response_ms)


class TestAgreement(unittest.TestCase):
    def test_rta_and_simulation_agree_on_automotive(self):
        # Two independent implementations (fixed-point RTA vs event
        # simulation) must be consistent: RTA is a safe upper bound, so the
        # simulated worst response must never exceed it — and for threads
        # with no blocking term the two must agree exactly.
        ts = load_thread_set(EXAMPLES / "automotive.yaml")
        rta = {t.name: t for t in rta_analyze(ts).threads}
        sim = simulate(ts)
        self.assertEqual(sim.total_misses, 0)
        for name, rta_thread in rta.items():
            sim_worst = sim.threads[name].max_response_ms
            self.assertLessEqual(sim_worst, rta_thread.response_ms,
                                 msg=f"thread {name}: simulation worse than RTA bound")
            if rta_thread.blocking_ms == 0:
                self.assertAlmostEqual(sim_worst, rta_thread.response_ms,
                                       msg=f"thread {name}")


class TestPolicies(unittest.TestCase):
    def test_round_robin_shares_fairly(self):
        ts = ThreadSet(threads=[
            Thread(name="a", priority=50, policy="rr", timeslice_ms=2,
                   period_ms=100, wcet_ms=6),
            Thread(name="b", priority=50, policy="rr", timeslice_ms=2,
                   period_ms=100, wcet_ms=6),
        ])
        result = simulate(ts)
        self.assertEqual(result.total_misses, 0)
        self.assertEqual(result.threads["a"].completed, 2)
        self.assertEqual(result.threads["b"].completed, 2)
        # Both interleave: neither waits for the other to finish entirely.
        a_segments = [s for s in result.timeline if s[0] == "a"]
        self.assertGreater(len(a_segments), 2)

    def test_sporadic_budget_protects_lower_priority(self):
        ts = ThreadSet(threads=[
            Thread(name="control", priority=80, policy="fifo",
                   period_ms=20, wcet_ms=4),
            Thread(name="encoder", priority=200, policy="sporadic",
                   period_ms=50, wcet_ms=10, budget_ms=10, replenish_ms=50),
        ])
        result = simulate(ts)
        self.assertEqual(result.total_misses, 0)
        self.assertLessEqual(result.threads["control"].max_response_ms, 14.0)

    def test_overload_produces_misses(self):
        ts = ThreadSet(threads=[
            Thread(name="a", priority=10, period_ms=10, wcet_ms=9),
            Thread(name="b", priority=20, period_ms=10, wcet_ms=9),
        ])
        result = simulate(ts)
        self.assertGreater(result.total_misses, 0)

    def test_job_ending_on_a_critical_section_boundary(self):
        # wcet == offset + hold: the job's last action is an unlock, which
        # used to lose the job's completion. It must still be counted done.
        ts = ThreadSet(
            threads=[
                Thread(name="a", priority=10, period_ms=50, wcet_ms=5,
                       critical_sections=[CriticalSection(mutex="m", hold_ms=2, offset_ms=3)]),
            ],
            mutexes=[Mutex(name="m", protocol="inherit")])
        result = simulate(ts, duration_ms=100)
        self.assertEqual(result.threads["a"].completed, 2)
        self.assertEqual(result.total_misses, 0)

    def test_timeline_html_is_self_contained(self):
        result = simulate(inversion_set("none"))
        html = timeline_html(result, "test timeline")
        for name in ("logger", "telemetry", "control"):
            self.assertIn(name, html)
        self.assertIn("Priority inversions", html)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)


if __name__ == "__main__":
    unittest.main()
