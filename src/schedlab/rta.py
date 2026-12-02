"""Exact response-time analysis (RTA) for a QNX fixed-priority thread set.

For each thread i, the worst-case response time is the least fixed point of::

    R_i = C_i + B_i + sum over higher-priority threads j of ceil(R_i / T_j) * C_j

where C is worst-case execution time, T the period, and B_i the worst-case
blocking time from lower-priority threads holding a mutex thread i needs.
With priority inheritance (or a priority ceiling) a thread can be blocked by
at most one critical section per mutex it uses, so B_i is the longest single
hold among lower-priority users of each mutex it uses. With protocol ``none``
there is no such bound: B_i is the sum of all lower-priority holds, and the
report says so loudly.

Round-robin threads of the same priority share the CPU in quanta. For RTA
they are treated as interferers that can each delay the thread under
analysis by one quantum per period of the peer (a documented bound, not an
exact result — the simulator gives the exact picture for RR sets).
Sporadic threads are treated with C = budget; a job whose wcet exceeds its
budget is rejected by the model, so RTA never silently underestimates one.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .model import ThreadSet

MAX_ITERATIONS = 10_000


@dataclass
class ThreadRTA:
    name: str
    priority: int
    policy: str
    period_ms: float
    wcet_ms: float
    deadline_ms: float
    blocking_ms: float
    blocking_detail: str
    response_ms: float | None  # None = no fixed point below the deadline
    schedulable: bool
    iterations: int


@dataclass
class RTAReport:
    threads: list[ThreadRTA]
    utilization: float
    liu_layland_bound: float
    utilization_test_passed: bool

    @property
    def schedulable(self) -> bool:
        return all(t.schedulable for t in self.threads)


def blocking_time(ts: ThreadSet, thread) -> tuple[float, str]:
    """Worst-case blocking for `thread` from lower-priority mutex holders."""
    used = {cs.mutex for cs in thread.critical_sections}
    if not used:
        return 0.0, "no mutexes used"
    lowers = [t for t in ts.threads if t.priority < thread.priority]
    parts: list[str] = []
    total = 0.0
    for name in sorted(used):
        mutex = ts.mutex(name)
        holds = [(t.name, cs.hold_ms) for t in lowers for cs in t.critical_sections if cs.mutex == name]
        if not holds:
            continue
        if mutex.protocol in ("inherit", "ceiling"):
            worst_name, worst_hold = max(holds, key=lambda h: h[1])
            total += worst_hold
            parts.append(f"{name}: one {mutex.protocol} block of {worst_hold:g} ms by {worst_name}")
        else:  # protocol none: unbounded blocking, sum everything as the bound
            s = sum(h for _, h in holds)
            total += s
            parts.append(f"{name}: UNBOUNDED (protocol none) — sum of lower-priority holds {s:g} ms")
    return total, "; ".join(parts) if parts else "no lower-priority holders"


def _interference(ts: ThreadSet, thread, response_ms: float) -> float:
    total = 0.0
    for other in ts.threads:
        if other is thread:
            continue
        if other.priority > thread.priority:
            total += math.ceil(response_ms / other.period_ms) * other.wcet_ms
        elif other.priority == thread.priority and other.policy == "rr" and thread.policy == "rr":
            # Same-priority RR peer: at most one quantum per peer period.
            quantum = min(other.timeslice_ms or other.wcet_ms, other.wcet_ms)
            total += math.ceil(response_ms / other.period_ms) * quantum
    return total


def rta_analyze(ts: ThreadSet) -> RTAReport:
    n = len(ts.threads)
    bound = n * (2 ** (1 / n) - 1) if n else 1.0
    results: list[ThreadRTA] = []
    for thread in sorted(ts.threads, key=lambda t: -t.priority):
        blocking_ms, detail = blocking_time(ts, thread)
        r = thread.wcet_ms + blocking_ms
        iterations = 0
        response: float | None = None
        for iterations in range(1, MAX_ITERATIONS + 1):
            new_r = thread.wcet_ms + blocking_ms + _interference(ts, thread, r)
            if new_r == r:
                response = r
                break
            if new_r > thread.deadline_ms:
                response = None  # exceeds deadline; no need to keep iterating
                break
            r = new_r
        else:
            response = None
        results.append(ThreadRTA(
            name=thread.name,
            priority=thread.priority,
            policy=thread.policy,
            period_ms=thread.period_ms,
            wcet_ms=thread.wcet_ms,
            deadline_ms=thread.deadline_ms,
            blocking_ms=blocking_ms,
            blocking_detail=detail,
            response_ms=response,
            schedulable=response is not None and response <= thread.deadline_ms,
            iterations=iterations,
        ))
    return RTAReport(
        threads=results,
        utilization=ts.utilization,
        liu_layland_bound=bound,
        utilization_test_passed=ts.utilization <= bound,
    )


def format_rta(report: RTAReport) -> str:
    lines = [
        "Response-time analysis (exact, fixed-priority)",
        f"  utilisation U = {report.utilization:.3f}   Liu & Layland bound = {report.liu_layland_bound:.3f} "
        f"({'PASS' if report.utilization_test_passed else 'FAIL — bound is sufficient, not necessary; see per-thread RTA'})",
        "",
        f"  {'thread':<14} {'prio':>4} {'policy':>8} {'C':>6} {'T':>6} {'D':>6} {'B':>6} {'R':>7}  verdict",
    ]
    for t in report.threads:
        r = f"{t.response_ms:.3f}" if t.response_ms is not None else "> D"
        verdict = "OK " if t.schedulable else "MISS"
        lines.append(
            f"  {t.name:<14} {t.priority:>4} {t.policy:>8} {t.wcet_ms:>6g} {t.period_ms:>6g} "
            f"{t.deadline_ms:>6g} {t.blocking_ms:>6g} {r:>7}  {verdict}"
        )
        if t.blocking_ms:
            lines.append(f"    blocking: {t.blocking_detail}")
    lines.append("")
    lines.append("  OVERALL: " + ("SCHEDULABLE — every thread meets its deadline in the worst case"
                                  if report.schedulable else
                                  "NOT SCHEDULABLE — at least one thread can miss its deadline"))
    return "\n".join(lines)
