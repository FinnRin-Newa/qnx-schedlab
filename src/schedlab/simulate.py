"""Discrete-event simulation of the QNX scheduler for a thread set.

Models the documented QNX scheduling behaviour, in integer microseconds:

- Priorities 1..255, higher number wins. A higher-priority ready thread
  preempts a lower-priority running one immediately.
- ``SCHED_FIFO``: a thread runs until it blocks, finishes, or is preempted
  by a strictly higher-priority thread.
- ``SCHED_RR``: same-priority ready threads share the CPU in quanta
  (``timeslice_ms``); when a quantum expires and another thread of the same
  priority is ready, the runner goes to the back of its priority group.
- ``SCHED_SPORADIC``: a thread consumes its budget while running; when the
  budget is exhausted its priority drops to 1 until the next replenishment
  (budget refills in full every ``replenish_ms`` from the thread's release).
- Mutexes: a thread that locks a held mutex blocks. With protocol
  ``inherit`` the holder inherits the blocked thread's (effective) priority,
  transitively; with ``ceiling`` the holder runs at the ceiling while it
  holds the mutex; with ``none`` nothing happens — the classic unbounded
  priority inversion.
- A job released while its thread's previous job is still unfinished is
  counted as a deadline miss and the overdue job is dropped (its mutexes
  are released to the highest-priority waiter).

What the simulation reports, per thread: jobs released/completed, deadline
misses, worst response time, total time blocked on a mutex, and total
priority-inversion time (time a higher-priority thread waited while a
medium-priority thread ran instead of the mutex holder).

This is a model, not the kernel: no interrupt model, no memory model, no
device model. Thread sets, mutexes and scheduling policies only — the part
that decides deadlines. The ``compare`` command exists to check the model
against measurements from the QNX companion probe.
"""
from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

from .model import ThreadSet

MS_TO_US = 1000


def _ms(ms: float) -> int:
    return int(round(ms * MS_TO_US))


def _lcm(a: int, b: int) -> int:
    return a // math.gcd(a, b) * b


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------

class Job:
    def __init__(self, thread, number: int, release_us: int):
        self.thread = thread
        self.number = number
        self.release_us = release_us
        self.deadline_us = release_us + _ms(thread.deadline_ms)
        self.actions: list[list] = []  # [kind, arg, remaining_us]
        cursor = 0
        for cs in thread.critical_sections:
            off, hold = _ms(cs.offset_ms), _ms(cs.hold_ms)
            if off > cursor:
                self.actions.append(["run", None, off - cursor])
            self.actions.append(["lock", cs.mutex, 0])
            self.actions.append(["run", None, hold])
            self.actions.append(["unlock", cs.mutex, 0])
            cursor = off + hold
        wcet = _ms(thread.wcet_ms)
        if wcet > cursor:
            self.actions.append(["run", None, wcet - cursor])
        self.pc = 0
        self.held: list[str] = []
        self.blocked_on: str | None = None
        self.state = "ready"  # ready | running | blocked | done | dropped
        self.first_start_us: int | None = None
        self.finish_us: int | None = None
        self.blocked_since_us: int | None = None
        self.blocked_total_us = 0
        self.missed = False
        # sporadic / RR bookkeeping
        self.budget_left_us = _ms(thread.budget_ms) if thread.policy == "sporadic" else None
        self.timeslice_left_us = _ms(thread.timeslice_ms) if thread.policy == "rr" else None

    @property
    def name(self) -> str:
        return self.thread.name

    @property
    def base_priority(self) -> int:
        return self.thread.priority

    def current_action(self):
        return self.actions[self.pc] if self.pc < len(self.actions) else None


# ---------------------------------------------------------------------------
# Results
# ---------------------------------------------------------------------------

@dataclass
class ThreadStats:
    name: str
    priority: int
    policy: str
    jobs: int = 0
    completed: int = 0
    misses: int = 0
    max_response_ms: float = 0.0
    blocked_ms: float = 0.0
    inversion_ms: float = 0.0


@dataclass
class Inversion:
    waiter: str
    holder: str
    mutex: str
    start_ms: float
    end_ms: float
    duration_ms: float
    runners: list[str] = field(default_factory=list)


@dataclass
class SimulationResult:
    horizon_ms: float
    threads: dict[str, ThreadStats]
    timeline: list[tuple[str, float, float]]  # (thread, start_ms, end_ms)
    inversions: list[Inversion]
    misses: list[tuple[str, int, float]]  # (thread, job_no, response_ms)

    @property
    def total_inversion_ms(self) -> float:
        return sum(i.duration_ms for i in self.inversions)

    @property
    def total_misses(self) -> int:
        return sum(t.misses for t in self.threads.values())


# ---------------------------------------------------------------------------
# Simulation
# ---------------------------------------------------------------------------

def simulate(ts: ThreadSet, duration_ms: float | None = None) -> SimulationResult:
    periods = [_ms(t.period_ms) for t in ts.threads]
    hyper = 1
    for p in periods:
        hyper = _lcm(hyper, p)
    horizon_us = _ms(duration_ms) if duration_ms else min(2 * hyper, 10_000_000)
    horizon_us = max(horizon_us, hyper) if not duration_ms else horizon_us

    stats = {t.name: ThreadStats(name=t.name, priority=t.priority, policy=t.policy) for t in ts.threads}
    thread_by_name = {t.name: t for t in ts.threads}
    mutex_owner: dict[str, Job | None] = {m.name: None for m in ts.mutexes}
    mutex_waiters: dict[str, list[Job]] = {m.name: [] for m in ts.mutexes}

    events: list[tuple[int, int, str, object]] = []  # (time, seq, kind, payload)
    seq = 0

    def push(time_us: int, kind: str, payload):
        nonlocal seq
        seq += 1
        heapq.heappush(events, (time_us, seq, kind, payload))

    for t in ts.threads:
        push(_ms(t.release_offset_ms), "release", t)
        if t.policy == "sporadic":
            push(_ms(t.release_offset_ms) + _ms(t.replenish_ms), "replenish", t)

    ready: list[Job] = []
    running: Job | None = None
    segment_start_us = 0
    timeline: list[tuple[str, float, float]] = []
    inversions: list[Inversion] = []
    misses: list[tuple[str, int, float]] = []
    inversion_open: dict[int, dict] = {}  # id(job) -> {start, holder, mutex, runners}
    now = 0
    job_counters = {t.name: 0 for t in ts.threads}
    live_jobs: dict[str, Job] = {}  # thread name -> unfinished job

    def eff_priority(job: Job) -> int:
        prio = job.base_priority
        if job.thread.policy == "sporadic" and job.budget_left_us == 0:
            prio = 1
        for m in job.held:
            mutex = ts.mutex(m)
            if mutex.protocol == "ceiling" and mutex.ceiling is not None:
                prio = max(prio, mutex.ceiling)
            elif mutex.protocol == "inherit":
                # Only with inheritance does a waiter raise the holder.
                # With protocol "none" the holder keeps its own priority —
                # that missing boost IS the priority inversion.
                for waiter in mutex_waiters[m]:
                    prio = max(prio, eff_priority(waiter))
        return prio

    def best_ready() -> Job | None:
        if not ready:
            return None
        return max(ready, key=lambda j: (eff_priority(j), -ready.index(j)))

    def close_segment(end_us: int):
        nonlocal segment_start_us
        if running is not None and end_us > segment_start_us:
            timeline.append((running.name, segment_start_us / MS_TO_US, end_us / MS_TO_US))

    def start_running(job: Job, at_us: int):
        nonlocal running, segment_start_us
        running = job
        job.state = "running"
        if job.first_start_us is None:
            job.first_start_us = at_us
        segment_start_us = at_us

    def stop_running(at_us: int):
        nonlocal running
        close_segment(at_us)
        running = None

    def drop_job(job: Job, reason: str):
        """Discard an overdue job, releasing its mutexes to top waiters."""
        nonlocal running
        job.state = "dropped"
        job.missed = True
        stats[job.name].misses += 1
        resp = (now - job.release_us) / MS_TO_US
        misses.append((job.name, job.number, resp))
        if job is running:
            close_segment(now)
            running = None
        if job.blocked_on:
            job.blocked_total_us += now - (job.blocked_since_us or now)
            stats[job.name].blocked_ms += job.blocked_total_us / MS_TO_US
            job.blocked_total_us = 0
            mutex_waiters[job.blocked_on].remove(job)
            job.blocked_on = None
        for m in list(job.held):
            release_mutex(m, job)
        if job in ready:
            ready.remove(job)
        live_jobs.pop(job.name, None)

    def release_mutex(name: str, job: Job):
        mutex_owner[name] = None
        job.held.remove(name)
        waiters = mutex_waiters[name]
        if waiters:
            nxt = max(waiters, key=lambda j: (eff_priority(j), -waiters.index(j)))
            waiters.remove(nxt)
            mutex_owner[name] = nxt
            nxt.held.append(name)
            nxt.blocked_on = None
            nxt.blocked_total_us += now - (nxt.blocked_since_us or now)
            stats[nxt.name].blocked_ms += nxt.blocked_total_us / MS_TO_US
            nxt.blocked_total_us = 0
            nxt.blocked_since_us = None
            nxt.state = "ready"
            nxt.pc += 1  # the lock action is now complete
            ready.append(nxt)

    def finish_job(job: Job):
        job.state = "done"
        job.finish_us = now
        resp_us = now - job.release_us
        st = stats[job.name]
        st.completed += 1
        st.max_response_ms = max(st.max_response_ms, resp_us / MS_TO_US)
        if now > job.deadline_us:
            job.missed = True
            st.misses += 1
            misses.append((job.name, job.number, resp_us / MS_TO_US))
        live_jobs.pop(job.name, None)

    def update_inversions():
        """Open/close inversion intervals for the current instant."""
        active: dict[int, tuple[Job, Job, str]] = {}
        if running is not None:
            for t in ts.threads:
                job = live_jobs.get(t.name)
                if job is None or job.state != "blocked" or not job.blocked_on:
                    continue
                holder = mutex_owner[job.blocked_on]
                if holder is None or holder is running:
                    continue
                if running.base_priority < eff_priority(job) and running.base_priority > holder.base_priority:
                    active[id(job)] = (job, holder, job.blocked_on)
        for key, (job, holder, mutex) in active.items():
            if key not in inversion_open:
                inversion_open[key] = {"start": now, "waiter": job.name,
                                       "holder": holder, "mutex": mutex, "runners": set()}
            inversion_open[key]["runners"].add(running.name if running else "?")
        for key in list(inversion_open):
            if key not in active:
                rec = inversion_open.pop(key)
                inversions.append(Inversion(
                    waiter=rec["waiter"],
                    holder=rec["holder"].name,
                    mutex=rec["mutex"],
                    start_ms=rec["start"] / MS_TO_US,
                    end_ms=now / MS_TO_US,
                    duration_ms=(now - rec["start"]) / MS_TO_US,
                    runners=sorted(rec["runners"]),
                ))

    # -- main loop -----------------------------------------------------------
    while True:
        # 1. Process due events.
        while events and events[0][0] <= now:
            etime, _, kind, payload = heapq.heappop(events)
            if kind == "release":
                t = payload
                if t.name in live_jobs:
                    drop_job(live_jobs[t.name], "overrun")
                job_counters[t.name] += 1
                job = Job(t, job_counters[t.name], etime)
                live_jobs[t.name] = job
                stats[t.name].jobs += 1
                ready.append(job)
                push(etime + _ms(t.period_ms), "release", t)
            elif kind == "replenish":
                t = payload
                job = live_jobs.get(t.name)
                if job is not None and job.thread.policy == "sporadic":
                    job.budget_left_us = _ms(t.budget_ms)
                push(etime + _ms(t.replenish_ms), "replenish", t)

        # 2. Finish / block processing for the running job (zero-time actions).
        while running is not None:
            action = running.current_action()
            if action is None:
                # Job's last action was a lock/unlock: it is done.
                job = running
                stop_running(now)
                finish_job(job)
                running = None
                break
            if action[0] == "lock":
                owner = mutex_owner[action[1]]
                if owner is None:
                    mutex_owner[action[1]] = running
                    running.held.append(action[1])
                    running.pc += 1
                    continue
                # Block.
                job = running
                stop_running(now)
                job.state = "blocked"
                job.blocked_on = action[1]
                job.blocked_since_us = now
                mutex_waiters[action[1]].append(job)
                running = None
                break
            if action[0] == "unlock":
                release_mutex(action[1], running)
                running.pc += 1
                continue
            break  # run action: needs time

        # Re-fetch running after possible finish above (finish handled below).
        if running is not None and running.current_action() is None:
            job = running
            stop_running(now)
            finish_job(job)
            running = None

        # 3. Reschedule if needed.
        if running is None:
            nxt = best_ready()
            if nxt is not None:
                ready.remove(nxt)
                start_running(nxt, now)
                if nxt.thread.policy == "rr":
                    nxt.timeslice_left_us = _ms(nxt.thread.timeslice_ms)
            elif events:
                nxt_time = events[0][0]
                if nxt_time >= horizon_us:
                    break
                now = nxt_time
                update_inversions()
                continue
            else:
                break
        else:
            cand = best_ready()
            if cand is not None and eff_priority(cand) > eff_priority(running):
                preempted = running
                stop_running(now)
                preempted.state = "ready"
                ready.append(preempted)
                ready.remove(cand)
                start_running(cand, now)
                if cand.thread.policy == "rr":
                    cand.timeslice_left_us = _ms(cand.thread.timeslice_ms)

        if running is None:
            if now >= horizon_us:
                break
            continue

        # Inversion state can change at this instant (a block, a wake, a
        # preemption) with no time passing — evaluate it before advancing.
        update_inversions()

        # 4. How far can the running job go before something changes?
        action = running.current_action()
        if action is None:  # finished exactly at an event boundary
            job = running
            stop_running(now)
            finish_job(job)
            running = None
            continue
        dt = action[2]  # remaining run time
        if running.thread.policy == "rr":
            same_ready = [j for j in ready if eff_priority(j) == eff_priority(running)]
            if same_ready and running.timeslice_left_us is not None:
                dt = min(dt, running.timeslice_left_us)
        if running.thread.policy == "sporadic" and running.budget_left_us is not None:
            dt = min(dt, running.budget_left_us)
        if events:
            dt = min(dt, events[0][0] - now)
        dt = min(dt, horizon_us - now)
        if dt <= 0:
            if now >= horizon_us:
                break
            # Next event is due now; loop to process it.
            if events and events[0][0] <= now:
                continue
            break

        # 5. Advance time.
        now += dt
        action[2] -= dt
        if running.thread.policy == "rr" and running.timeslice_left_us is not None:
            running.timeslice_left_us -= dt
        if running.thread.policy == "sporadic" and running.budget_left_us is not None:
            running.budget_left_us -= dt
        update_inversions()

        # 6. End of run segment / quantum / budget / horizon.
        if action[2] == 0:
            running.pc += 1
            if running.current_action() is None:
                job = running
                stop_running(now)
                finish_job(job)
                running = None
                continue
        elif running.thread.policy == "rr" and running.timeslice_left_us == 0:
            same_ready = [j for j in ready if eff_priority(j) == eff_priority(running)]
            if same_ready:
                job = running
                stop_running(now)
                job.state = "ready"
                ready.append(job)  # back of its priority group
                running = None
                continue
            running.timeslice_left_us = _ms(running.thread.timeslice_ms)
        elif running.thread.policy == "sporadic" and running.budget_left_us == 0:
            # Budget exhausted: priority drops to 1 until replenishment.
            # If anything else is ready it preempts; otherwise keep running
            # at priority 1 (the loop's reschedule step handles it).
            if best_ready() is not None:
                job = running
                stop_running(now)
                job.state = "ready"
                ready.append(job)
                running = None
                continue
        if now >= horizon_us:
            break

    # -- wrap up -------------------------------------------------------------
    if running is not None:
        close_segment(now)
    for key, rec in list(inversion_open.items()):
        inversions.append(Inversion(
            waiter=rec["waiter"],
            holder=rec["holder"].name,
            mutex=rec["mutex"],
            start_ms=rec["start"] / MS_TO_US,
            end_ms=now / MS_TO_US,
            duration_ms=(now - rec["start"]) / MS_TO_US,
            runners=sorted(rec["runners"]),
        ))
    inversion_open.clear()
    for job in list(live_jobs.values()):
        if job.state == "blocked":
            stats[job.name].blocked_ms += (now - (job.blocked_since_us or now)) / MS_TO_US
        if job.state in ("ready", "running", "blocked"):
            if now > job.deadline_us and not job.missed:
                job.missed = True
                stats[job.name].misses += 1
                misses.append((job.name, job.number, (now - job.release_us) / MS_TO_US))
    for inv in inversions:
        if inv.waiter in stats:
            stats[inv.waiter].inversion_ms += inv.duration_ms

    return SimulationResult(
        horizon_ms=horizon_us / MS_TO_US,
        threads=stats,
        timeline=timeline,
        inversions=sorted(inversions, key=lambda i: i.start_ms),
        misses=sorted(misses, key=lambda m: (m[0], m[1])),
    )
