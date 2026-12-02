"""Command-line interface for qnx-schedlab.

    schedlab analyze threads.yaml [--json]
    schedlab simulate threads.yaml [--duration-ms N] [--timeline out.html]
    schedlab demo inversion [--timeline out.html]
    schedlab init myproj
    schedlab compare threads.yaml measured.csv
    schedlab version

Exit codes: 0 = OK (and, for analyze/simulate, schedulable/clean),
1 = not schedulable / deadline misses found / usage or file error,
2 = invalid thread set.
"""
from __future__ import annotations

import argparse
import csv
import json
import shutil
import sys
from pathlib import Path

from . import __version__
from .demo_sets import inversion_set
from .model import load_thread_set
from .report import format_simulation, timeline_html
from .rta import format_rta, rta_analyze
from .simulate import simulate

TEMPLATES = Path(__file__).resolve().parent / "templates"


def _load(path: str):
    try:
        return load_thread_set(path)
    except (ValueError, OSError) as exc:
        print(f"schedlab: {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


def cmd_analyze(args) -> int:
    ts = _load(args.file)
    report = rta_analyze(ts)
    if args.json:
        data = {
            "utilization": report.utilization,
            "liu_layland_bound": report.liu_layland_bound,
            "utilization_test_passed": report.utilization_test_passed,
            "schedulable": report.schedulable,
            "threads": [
                {"name": t.name, "priority": t.priority, "policy": t.policy,
                 "period_ms": t.period_ms, "wcet_ms": t.wcet_ms,
                 "deadline_ms": t.deadline_ms, "blocking_ms": t.blocking_ms,
                 "response_ms": t.response_ms, "schedulable": t.schedulable}
                for t in report.threads
            ],
        }
        print(json.dumps(data, indent=2))
    else:
        print(format_rta(report))
    return 0 if report.schedulable else 1


def cmd_simulate(args) -> int:
    ts = _load(args.file)
    result = simulate(ts, duration_ms=args.duration_ms)
    print(format_simulation(result))
    if args.timeline:
        Path(args.timeline).write_text(
            timeline_html(result, f"schedlab timeline — {args.file}"), encoding="utf-8")
        print(f"timeline written to {args.timeline}")
    return 0 if result.total_misses == 0 else 1


def _demo_inversion(args) -> int:
    print("Priority inversion, before and after the fix")
    print("=============================================")
    print("logger (prio 10) holds bus_lock 15 ms; control (prio 90) needs it;")
    print("telemetry (prio 50) keeps preempting logger while control waits.\n")
    results = {}
    for label, protocol in (("WITHOUT priority inheritance (protocol: none)",
                             "none"),
                            ("WITH priority inheritance (protocol: inherit)",
                             "inherit")):
        result = simulate(inversion_set(protocol))
        results[protocol] = result
        print(label)
        print("-" * len(label))
        print(format_simulation(result))
        print()
    before = results["none"].threads["control"]
    after = results["inherit"].threads["control"]
    print("The fix, in numbers:")
    print(f"  control worst response: {before.max_response_ms:.3f} ms -> "
          f"{after.max_response_ms:.3f} ms")
    print(f"  priority-inversion time: {results['none'].total_inversion_ms:.3f} ms -> "
          f"{results['inherit'].total_inversion_ms:.3f} ms")
    print(f"  deadline misses: {results['none'].total_misses} -> "
          f"{results['inherit'].total_misses}")
    if args.timeline:
        Path(args.timeline).write_text(
            timeline_html(results["none"],
                          "schedlab demo — priority inversion (no inheritance)"),
            encoding="utf-8")
        print(f"\ntimeline (without the fix) written to {args.timeline}")
    return 0


def cmd_demo(args) -> int:
    if args.which == "inversion":
        return _demo_inversion(args)
    print(f"schedlab: unknown demo {args.which!r}", file=sys.stderr)
    return 2


def cmd_init(args) -> int:
    dest = Path(args.dir)
    if dest.exists() and any(dest.iterdir()):
        print(f"schedlab: {dest} already exists and is not empty", file=sys.stderr)
        return 2
    dest.mkdir(parents=True, exist_ok=True)
    name = dest.name
    for template in sorted(TEMPLATES.iterdir()):
        if template.is_dir():
            continue
        text = template.read_text(encoding="utf-8").replace("__PROJECT__", name)
        target = dest / template.name
        target.write_text(text, encoding="utf-8")
        if template.suffix == ".sh":
            target.chmod(0o755)
    print(f"scaffolded QNX 8.0 project in {dest}/")
    print("  schedprobe.c      QNX-native probe (message passing, TraceEvent, ClockCycles)")
    print("  schedprobe.build  mkifs buildfile for a QEMU x86_64 image")
    print("  CMakeLists.txt + qnx-toolchain.cmake  cross-compile with qcc")
    print("  run-qemu.sh       build the image and boot it in QEMU")
    print("  threads.yaml      the thread set the probe measures")
    print()
    print("Next: install QNX SDP 8.0 via QNX Everywhere, then ./run-qemu.sh")
    print("See README.md in the scaffolded project for the exact commands.")
    return 0


def cmd_compare(args) -> int:
    ts = _load(args.file)
    measured: dict[str, list[float]] = {}
    try:
        with open(args.measured, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                measured.setdefault(row["thread"], []).append(float(row["response_ms"]))
    except (OSError, KeyError, ValueError) as exc:
        print(f"schedlab: cannot read measured CSV: {exc}", file=sys.stderr)
        return 2
    result = simulate(ts, duration_ms=args.duration_ms)
    print(f"{'thread':<14} {'sim worst':>10} {'measured worst':>15} {'ratio':>7}  note")
    bad = False
    for name, st in result.threads.items():
        meas = measured.get(name, [])
        if not meas:
            print(f"{name:<14} {st.max_response_ms:>9.3f}m {'—':>15} {'—':>7}  no measurements")
            continue
        worst = max(meas)
        ratio = worst / st.max_response_ms if st.max_response_ms else float("inf")
        note = ""
        if ratio > 1.0:
            note = "measured WORSE than simulated — model is optimistic here"
            bad = True
        elif ratio < 0.5:
            note = "measured much better — wcet estimates may be loose"
        print(f"{name:<14} {st.max_response_ms:>9.3f}m {worst:>14.3f}m {ratio:>7.2f}  {note}")
    return 1 if bad else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="schedlab",
        description="Offline scheduling lab for QNX 8.0 real-time thread sets: "
                    "predict deadlines and priority inversions on the host, "
                    "then measure the same thread set on real QNX.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("analyze", help="exact response-time analysis of a thread set")
    p.add_argument("file", help="thread-set file (YAML or JSON)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("simulate", help="discrete-event simulation of the QNX scheduler")
    p.add_argument("file", help="thread-set file (YAML or JSON)")
    p.add_argument("--duration-ms", type=float, default=None,
                   help="simulation horizon (default: two hyperperiods)")
    p.add_argument("--timeline", default=None, help="write an HTML Gantt timeline to this file")
    p.set_defaults(func=cmd_simulate)

    p = sub.add_parser("demo", help="built-in demonstrations (no files needed)")
    p.add_argument("which", choices=["inversion"],
                   help="inversion: the classic priority inversion, before/after the fix")
    p.add_argument("--timeline", default=None,
                   help="write the without-fix HTML timeline to this file")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("init", help="scaffold a QNX 8.0 probe project for a thread set")
    p.add_argument("dir", help="directory to create the project in")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("compare", help="simulated vs measured (QNX probe) response times")
    p.add_argument("file", help="thread-set file (YAML or JSON)")
    p.add_argument("measured", help="CSV from schedprobe: thread,job,release_ms,response_ms")
    p.add_argument("--duration-ms", type=float, default=None)
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("version", help="print the version")
    p.set_defaults(func=lambda args: print(f"schedlab {__version__}") or 0)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
