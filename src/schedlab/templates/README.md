# __PROJECT__ — QNX 8.0 probe project (scaffolded by `schedlab init`)

This project measures on real QNX 8.0 the thread set in `threads.yaml` —
the same set `schedlab` predicts on the host. It is the companion half of
[qnx-schedlab](https://github.com/FinnRin-Newa/qnx-schedlab).

## What is in here

| File | What it is |
|---|---|
| `schedprobe.c` | QNX-native probe: SCHED_FIFO threads, PTHREAD_PRIO_INHERIT mutex, `ClockCycles()` timing, native message passing (`ChannelCreate`/`MsgSend`/`MsgReceive`/`MsgReply`), `trace_logi()` user events for `tracelogger` |
| `schedprobe.build` | `mkifs` buildfile for a QEMU x86_64 image |
| `CMakeLists.txt`, `qnx-toolchain.cmake` | Cross-compile with `qcc -Vgcc_ntox86_64` |
| `run-qemu.sh` | Build the image, boot it in QEMU, run the probe |
| `threads.yaml` | The thread set the probe measures (and the host simulates) |

## Step 1 — get QNX SDP 8.0 (free, ~10 minutes + download)

QNX SDP 8.0 is free for non-commercial use through QNX Everywhere, but it
needs a myQNX account — there is no anonymous download:

1. Go to https://qnx.com/getqnx and request the free non-commercial licence
   (create a myQNX account if you do not have one).
2. In myQNX, **accept the licence and deploy it** to your account.
   Accepting alone is not enough — the installer checks for a deployed licence.
3. Download the QNX Software Center installer for Linux Hosts (~104 MB) and
   run it as your normal user (no `sudo`).
4. In the Software Center, install **QNX SDP 8.0** (~6.4 GB) into `~/qnx800`.
   Skip the 20 GB Quick Start QEMU image package — `run-qemu.sh` builds a
   ~170 MB image locally instead.

## Step 2 — build and boot

```sh
source ~/qnx800/qnxsdp-env.sh
sudo apt install -y qemu-system-x86
ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519   # skip if you already have one
./run-qemu.sh
```

## Step 3 — run the probe and compare with the prediction

```sh
ssh -p 2222 root@localhost '/proc/boot/schedprobe -csv > /tmp/measured.csv'
scp -P 2222 root@localhost:/tmp/measured.csv .
schedlab compare threads.yaml measured.csv
```

To capture a kernel trace of the probe run as well:

```sh
ssh -p 2222 root@localhost 'tracelogger -w -s 3 -f /tmp/probe.kev'
scp -P 2222 root@localhost:/tmp/probe.kev .
traceprinter -f probe.kev | grep -i user   # the trace_logi() events
```

## QNX version / target / toolchain

- QNX version: **QNX SDP 8.0 (QNX 8.0.0)**, via QNX Everywhere
- Target: **QEMU x86_64** (`mkqnximage --type=qemu --arch=x86_64`)
- Toolchain: `qcc -Vgcc_ntox86_64`
