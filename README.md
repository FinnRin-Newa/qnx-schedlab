# qnx-schedlab

**Predict QNX 8.0 deadline misses and priority inversions on your laptop —
before you boot QNX at all.**

`qnx-schedlab` is a host-side scheduling lab for QNX 8.0 real-time thread
sets. You describe your threads (period, worst-case execution time, priority,
scheduling policy, mutexes) in a small YAML file, and it tells you:

- **Will every thread meet its deadline?** Exact response-time analysis
  (RTA), per thread, with the blocking term spelled out.
- **Where exactly will priority inversion hurt?** A discrete-event
  simulation of the QNX scheduler that finds every inversion, names the
  threads involved, and puts a number on it — how late, for how long.
- **What does the fix buy?** Run the same set with priority inheritance
  (or a priority ceiling) and see the before/after numbers, plus a
  self-contained HTML Gantt timeline.

Then, when you do have QNX, the scaffolded companion probe
(`schedlab init`) runs the *same* thread set on real QNX 8.0 in QEMU and
`schedlab compare` checks the prediction against the measurement.

```sh
pip install .
schedlab demo inversion          # the 60-second story
schedlab analyze examples/automotive.yaml
schedlab simulate examples/inversion.yaml --timeline inversion.html
```

No QNX installation is needed for the host tool. Pure Python 3.9+,
standard library only, no dependencies.

## Why this exists

QNX's own tooling — the System Profiler, `tracelogger`/`traceprinter` —
measures a system **after** you built it and booted it. A missed deadline
found on the host costs minutes; found on the target costs a debug session;
found in a vehicle or a medical device costs far more. `qnx-schedlab` moves
the question earlier: is this thread set even schedulable, and where is the
priority inversion hiding?

It is deliberately not a trace reader, a buildfile linter, or a porting
scanner — those already exist for QNX. It predicts behaviour *before*
execution, then closes the loop to measurement on real QNX.

## The demo in 30 seconds

```
$ schedlab demo inversion
WITHOUT priority inheritance (protocol: none)
  priority-inversion time: 16.000 ms
  control worst response: 19.000 ms

WITH priority inheritance (protocol: inherit)
  priority-inversion time: 0.000 ms
  control worst response: 11.000 ms
```

The classic Mars-Pathfinder-style inversion: `logger` (prio 10) holds
`bus_lock` for 15 ms, `control` (prio 90) needs it 1 ms into its job, and
`telemetry` (prio 50) keeps preempting `logger` while `control` waits.
Without inheritance `control` waits 16 ms across two inversions; with
inheritance `logger` borrows `control`'s priority, finishes its critical
section at once, and the inversion disappears.

## Commands

| Command | What it does |
|---|---|
| `schedlab analyze FILE [--json]` | Exact RTA: per-thread worst-case response, utilisation, schedulable yes/no. Exit 1 if not schedulable — CI-ready. |
| `schedlab simulate FILE [--duration-ms N] [--timeline OUT.html]` | Discrete-event simulation of the QNX scheduler; reports misses, blocking, inversions; optional HTML Gantt timeline. Exit 1 on deadline misses. |
| `schedlab demo inversion [--timeline OUT.html]` | The built-in priority-inversion story, before/after the fix. |
| `schedlab init DIR` | Scaffold a QNX 8.0 probe project (probe C source, `mkifs` buildfile, qcc CMake toolchain, QEMU run script, thread set). |
| `schedlab compare FILE MEASURED.csv` | Simulated vs measured (probe) worst response times, per thread. Flags it when reality is worse than the model. |

## Thread-set files

YAML (or JSON). Priorities are QNX priorities: 1–255, higher number wins.

```yaml
mutexes:
  - name: bus_lock
    protocol: inherit        # inherit | ceiling | none
threads:
  - name: control
    priority: 90
    policy: fifo             # fifo | rr | sporadic
    period_ms: 25
    wcet_ms: 6
    critical_sections:
      - mutex: bus_lock
        hold_ms: 2
        offset_ms: 1
```

See `examples/` — `inversion.yaml` / `inversion-fixed.yaml` (the demo set),
`automotive.yaml` (a simplified ADAS thread set), `sporadic.yaml`.

## What the simulator models

Documented QNX scheduling behaviour, in integer microseconds:

- Fixed priorities, higher number preempts immediately.
- `SCHED_FIFO`: run until block, finish, or preemption.
- `SCHED_RR`: same-priority threads share the CPU in quanta (`timeslice_ms`).
- `SCHED_SPORADIC`: a thread consumes its budget while running; on
  exhaustion its priority drops to 1 until the next replenishment.
- Mutexes with `inherit` (transitive priority inheritance), `ceiling`, or
  `none` (unbounded inversion — the model shows you exactly how unbounded).

What it does **not** model: interrupts, memory, devices. Thread sets,
mutexes and scheduling policies only — the part that decides deadlines.
RTA and the simulator are two independent implementations; the test suite
checks they agree (RTA is a safe upper bound; for threads with no blocking
term they agree exactly).

## Measuring on real QNX 8.0

```sh
schedlab init myprobe
cd myprobe
# install QNX SDP 8.0 free via QNX Everywhere (see myprobe/README.md),
# then:
./run-qemu.sh
ssh -p 2222 root@localhost '/proc/boot/schedprobe -csv > /tmp/measured.csv'
scp -P 2222 root@localhost:/tmp/measured.csv .
schedlab compare threads.yaml measured.csv
```

The probe (`schedprobe.c`) uses QNX-native APIs: `SCHED_FIFO` threads,
`PTHREAD_PRIO_INHERIT` mutexes, `ClockCycles()` timing, native message
passing (`ChannelCreate`/`MsgSend`/`MsgReceive`/`MsgReply`), and
`trace_logi()` user events so a `tracelogger -w` capture of a probe run can
be read back with `traceprinter`. It targets **QNX SDP 8.0 / QNX 8.0.0**,
**QEMU x86_64**, toolchain `qcc -Vgcc_ntox86_64`.

## QNX evidence (for reviewers)

- `src/schedlab/` — the host tool: models QNX scheduling policies,
  priorities, mutex protocols, and sporadic scheduling.
- `src/schedlab/templates/schedprobe.c` — QNX-native C: message passing,
  `TraceEvent` family (`trace_logi`), `ClockCycles`, `SCHED_FIFO`,
  priority-inheritance mutexes.
- `src/schedlab/templates/schedprobe.build` — `mkifs` buildfile for a
  QEMU x86_64 image (bootstrap + script sections, `procnto-smp-instr`).
- `src/schedlab/templates/qnx-toolchain.cmake` — qcc cross-compile setup.
- `docs/CODELAB.md` — the 20-minute tutorial (also the Best Codelab entry).

## Tests

```sh
python3 -m unittest discover -s tests -t . -v   # 35 tests, no dependencies
```

Includes hand-computed RTA cases, hand-traced inversion timelines, the
RTA↔simulation agreement check, CLI end-to-end tests, and a `gcc`
syntax check of the probe against stub QNX headers (the real check is
`qcc` with SDP 8.0 — see `docs/CODELAB.md`).

## Licence

MIT. See `LICENSE`.
