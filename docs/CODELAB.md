# Codelab: find the priority inversion hiding in your QNX thread set — before it finds you

**Time:** ~20 minutes. **Cost:** free. **You need:** a Linux machine with
Python 3.9+, no QNX installation, no hardware. (Steps 5–6 need QNX SDP 8.0
via QNX Everywhere, free; they are optional.)

A priority inversion is the real-time bug that sank Mars Pathfinder: a
low-priority thread holds a mutex, a high-priority thread waits for it, and a
medium-priority thread keeps running instead. The system still "works" —
until the one day the high-priority thread is late. In this codelab you will
reproduce that bug on your laptop, measure exactly how late it makes the
urgent thread, fix it with one word, and then measure the same thread set on
real QNX 8.0 in QEMU.

## Step 1 — Install qnx-schedlab (2 minutes)

```sh
git clone https://github.com/FinnRin-Newa/qnx-schedlab.git
cd qnx-schedlab
pip install .
schedlab version
```

No QNX is involved yet. The tool is pure Python, standard library only.

## Step 2 — See the inversion (3 minutes)

```sh
schedlab demo inversion
```

You will see two simulations of the same three threads:

- `logger` (priority 10) holds the `bus_lock` mutex for 15 ms per job.
- `control` (priority 90) needs that mutex 1 ms into its job.
- `telemetry` (priority 50) does unrelated work every 20 ms.

Without priority inheritance, `control` waits **16 ms** across two
inversions and its worst response is **19 ms**. With inheritance, the
inversion is **0 ms** and `control`'s worst response is **11 ms**.
The fix is one word in the thread-set file: `protocol: inherit`.

Look at the numbers, then look at *why*: open the timeline.

```sh
schedlab demo inversion --timeline inversion.html
```

Open `inversion.html` in a browser. The red dashed bands are the
inversions: `control` blocked on `bus_lock` while `telemetry` ran.

## Step 3 — Analyse your own thread set (5 minutes)

Write a file `mythreads.yaml` describing your threads. Priorities are QNX
priorities: 1–255, higher number wins.

```yaml
mutexes:
  - name: bus_lock
    protocol: none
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
    critical_sections:
      - mutex: bus_lock
        hold_ms: 2
        offset_ms: 1
```

Now ask the two questions, in order:

```sh
schedlab analyze mythreads.yaml
```

This is exact response-time analysis: the worst-case response of every
thread, with the blocking term spelled out. Note the `B` column for
`control`: with `protocol: none` the blocking is labelled UNBOUNDED,
because nothing stops a lower-priority thread from holding the mutex
indefinitely while medium-priority threads pile on.

```sh
schedlab simulate mythreads.yaml --timeline mine.html
```

The simulation shows what actually happens over two hyperperiods: deadline
misses, total blocked time, and every inversion with its duration and the
threads involved. If `analyze` says schedulable but `simulate` shows
inversions, you have a system that meets its deadlines *today* and has a
loaded gun pointed at them.

## Step 4 — Fix it, and prove the fix (3 minutes)

Change one word — `protocol: none` → `protocol: inherit` — and run both
commands again. The blocking term for `control` becomes one critical
section (15 ms, bounded), the inversion time drops to zero, and the worst
response falls. That is the whole point of priority inheritance, and you
have now measured it instead of trusting it.

Try `protocol: ceiling` with `ceiling: 200` too: the holder runs at the
ceiling while it holds the mutex, so it cannot be preempted by anything
below the ceiling at all. Compare the three numbers and pick the one your
system can actually afford. (Ceiling is the strongest guarantee; inheritance
is the smallest change.)

## Step 5 — Measure it on real QNX 8.0 in QEMU (5 minutes, optional)

This step needs QNX SDP 8.0, free via QNX Everywhere:

1. Go to https://qnx.com/getqnx, request the free non-commercial licence
   (you need a myQNX account), and **accept and deploy** the licence.
2. Download the QNX Software Center installer for Linux Hosts, run it, and
   install QNX SDP 8.0 into `~/qnx800`. Skip the 20 GB Quick Start QEMU
   image package.
3. Scaffold the probe project and boot it:

```sh
schedlab init myprobe
cd myprobe
source ~/qnx800/qnxsdp-env.sh
./run-qemu.sh
```

4. Run the probe on the target and pull the measurements back:

```sh
ssh -p 2222 root@localhost '/proc/boot/schedprobe -csv > /tmp/measured.csv'
scp -P 2222 root@localhost:/tmp/measured.csv .
schedlab compare threads.yaml measured.csv
```

The probe runs the same thread set with real `SCHED_FIFO` threads, a real
`PTHREAD_PRIO_INHERIT` mutex, `ClockCycles()` timing, and a native
message-passing (`MsgSend`) round-trip measurement. If a measured worst
response is worse than the simulated one, `compare` says so — that is the
model telling you your `wcet` estimates were optimistic, which is exactly
the information you want before the code ships.

For extra credit, capture a kernel trace of the probe run and read it back:

```sh
ssh -p 2222 root@localhost 'tracelogger -w -s 3 -f /tmp/probe.kev'
scp -P 2222 root@localhost:/tmp/probe.kev .
traceprinter -f probe.kev | grep -i user
```

The `trace_logi()` calls in the probe show up as `_NTO_TRACE_USER` events —
one per job, with its response time in cycles.

## Step 6 — What you have learned

- A thread set can pass response-time analysis and still contain a priority
  inversion: RTA bounds the worst case, the simulation shows you where it
  actually bites.
- Priority inheritance (or a ceiling) turns unbounded blocking into one
  bounded critical section — and you can now quote the improvement in
  milliseconds.
- The loop is: **model it on the host → fix it on the host → measure it on
  QNX → compare**. The expensive step (booting QNX) comes last, and only
  confirms what the cheap steps already told you.

## Troubleshooting

- `schedlab: ... priority ... outside QNX range 1..255` — QNX priorities
  are 1–255. Remember: higher number = higher priority, the opposite of
  Linux nice values.
- `schedlab: unknown mutex` — every mutex in a `critical_sections` list
  must be declared under `mutexes:`.
- `qcc: not found` in step 5 — you forgot `source ~/qnx800/qnxsdp-env.sh`
  in that terminal.
- The Software Center says no licence — in myQNX, deploy the licence, not
  just accept it. Accepting alone is not enough.
