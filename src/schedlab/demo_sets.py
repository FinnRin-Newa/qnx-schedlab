"""Built-in demo thread sets (no files needed)."""
from __future__ import annotations

from .model import CriticalSection, Mutex, Thread, ThreadSet

# The classic priority inversion, Mars-Pathfinder style:
# - logger (low) holds the bus mutex for 15 ms of its 30 ms job.
# - control (high) needs the same mutex 1 ms into its 6 ms job.
# - telemetry (medium) keeps preempting the logger while control waits.
# With protocol "none" the inversion is long and control misses deadlines;
# with "inherit" the logger inherits control's priority, finishes its
# critical section at once, and control runs almost immediately.
INVERSION_THREADS = [
    Thread(name="logger", priority=10, policy="fifo", period_ms=100,
           wcet_ms=30, critical_sections=[
               CriticalSection(mutex="bus_lock", hold_ms=15, offset_ms=5)]),
    Thread(name="telemetry", priority=50, policy="fifo", period_ms=20, wcet_ms=8),
    Thread(name="control", priority=90, policy="fifo", period_ms=25,
           wcet_ms=6, release_offset_ms=12, critical_sections=[
               CriticalSection(mutex="bus_lock", hold_ms=2, offset_ms=1)]),
]


def inversion_set(protocol: str) -> ThreadSet:
    return ThreadSet(
        threads=[Thread(
            name=t.name, priority=t.priority, policy=t.policy,
            period_ms=t.period_ms, wcet_ms=t.wcet_ms,
            deadline_ms=t.deadline_ms, release_offset_ms=t.release_offset_ms,
            critical_sections=list(t.critical_sections),
        ) for t in INVERSION_THREADS],
        mutexes=[Mutex(name="bus_lock", protocol=protocol)],
    )
