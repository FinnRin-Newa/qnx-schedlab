"""Text and HTML reports for simulation results."""
from __future__ import annotations

import html

from .simulate import SimulationResult

COLORS = [
    "#2563eb", "#16a34a", "#dc2626", "#d97706", "#7c3aed",
    "#0891b2", "#db2777", "#65a30d", "#4f46e5", "#ea580c",
]


def format_simulation(result: SimulationResult) -> str:
    lines = [
        f"Simulation over {result.horizon_ms:.1f} ms",
        f"  deadline misses: {result.total_misses}   "
        f"priority-inversion time: {result.total_inversion_ms:.3f} ms",
        "",
        f"  {'thread':<14} {'prio':>4} {'policy':>8} {'jobs':>5} {'done':>5} {'miss':>5} "
        f"{'worst resp':>10} {'blocked':>8} {'inversion':>9}",
    ]
    for t in result.threads.values():
        lines.append(
            f"  {t.name:<14} {t.priority:>4} {t.policy:>8} {t.jobs:>5} {t.completed:>5} {t.misses:>5} "
            f"{t.max_response_ms:>9.3f}m {t.blocked_ms:>7.3f}m {t.inversion_ms:>8.3f}m"
        )
    if result.inversions:
        lines.append("")
        lines.append("  Priority inversions (a high-priority thread waited while a "
                     "medium-priority thread ran):")
        for inv in result.inversions:
            lines.append(
                f"    {inv.start_ms:8.3f}–{inv.end_ms:8.3f} ms ({inv.duration_ms:.3f} ms): "
                f"{inv.waiter} waited on {inv.mutex} held by {inv.holder}; "
                f"ran instead: {', '.join(inv.runners)}"
            )
    if result.misses:
        lines.append("")
        lines.append("  Deadline misses:")
        for name, job_no, resp in result.misses[:20]:
            lines.append(f"    {name} job #{job_no}: response {resp:.3f} ms")
        if len(result.misses) > 20:
            lines.append(f"    ... and {len(result.misses) - 20} more")
    lines.append("")
    lines.append("  OVERALL: " + ("CLEAN — no deadline misses"
                                  if result.total_misses == 0 else
                                  f"{result.total_misses} DEADLINE MISS(ES)"))
    if result.total_inversion_ms > 0:
        lines[-1] += f"; {result.total_inversion_ms:.3f} ms lost to priority inversion"
    return "\n".join(lines)


def timeline_html(result: SimulationResult, title: str) -> str:
    """Self-contained HTML Gantt timeline (no external resources)."""
    names = list(result.threads)
    color = {n: COLORS[i % len(COLORS)] for i, n in enumerate(names)}
    horizon = max(result.horizon_ms, 0.001)
    width, lane_h, top = 960, 34, 70
    height = top + len(names) * lane_h + 90
    px = lambda ms: 70 + (ms / horizon) * (width - 140)

    parts: list[str] = []
    parts.append("<!DOCTYPE html><html><head><meta charset='utf-8'>")
    parts.append(f"<title>{html.escape(title)}</title><style>"
                 "body{font-family:system-ui,sans-serif;margin:24px;color:#111}"
                 "svg{background:#fff;border:1px solid #ddd} .lbl{font-size:12px}"
                 ".inv{fill:#fecaca;stroke:#dc2626;stroke-dasharray:4 2}"
                 ".miss{fill:#dc2626} h1{font-size:18px} p{color:#444;max-width:900px}"
                 "</style></head><body>")
    parts.append(f"<h1>{html.escape(title)}</h1>")
    parts.append(f"<p>Simulated horizon {result.horizon_ms:.1f} ms · "
                 f"{result.total_misses} deadline miss(es) · "
                 f"{result.total_inversion_ms:.3f} ms lost to priority inversion. "
                 f"Red dashed bands are priority inversions; red ticks are missed deadlines.</p>")
    parts.append(f"<svg width='{width}' height='{height}' viewBox='0 0 {width} {height}'>")
    # time gridlines every 10% of horizon
    step = horizon / 10
    for i in range(11):
        x = px(i * step)
        parts.append(f"<line x1='{x:.1f}' y1='{top - 8}' x2='{x:.1f}' y2='{height - 60}' stroke='#eee'/>")
        parts.append(f"<text x='{x:.1f}' y='{height - 42}' font-size='11' text-anchor='middle'>"
                     f"{i * step:.0f} ms</text>")
    # inversion bands across all lanes
    for inv in result.inversions:
        x0, x1 = px(inv.start_ms), px(max(inv.end_ms, inv.start_ms + horizon * 0.002))
        parts.append(f"<rect class='inv' x='{x0:.1f}' y='{top - 8}' width='{x1 - x0:.1f}' "
                     f"height='{len(names) * lane_h}'><title>{html.escape(inv.waiter)} waited "
                     f"{inv.duration_ms:.3f} ms on {html.escape(inv.mutex)} held by "
                     f"{html.escape(inv.holder)}</title></rect>")
    # lanes
    for idx, name in enumerate(names):
        y = top + idx * lane_h
        t = result.threads[name]
        parts.append(f"<text class='lbl' x='4' y='{y + 20}'>{html.escape(name)} "
                     f"(p{t.priority}, {html.escape(t.policy)})</text>")
        parts.append(f"<line x1='70' y1='{y + lane_h - 4}' x2='{width - 70}' y2='{y + lane_h - 4}' stroke='#eee'/>")
        for seg_name, start, end in result.timeline:
            if seg_name != name:
                continue
            parts.append(f"<rect x='{px(start):.1f}' y='{y + 6}' width='{max(px(end) - px(start), 1.5):.1f}' "
                         f"height='20' fill='{color[name]}' rx='2'>"
                         f"<title>{html.escape(name)} {start:.3f}–{end:.3f} ms</title></rect>")
    parts.append("</svg>")
    if result.inversions:
        parts.append("<h2>Priority inversions</h2><ul>")
        for inv in result.inversions:
            parts.append(f"<li>{inv.start_ms:.3f}–{inv.end_ms:.3f} ms ({inv.duration_ms:.3f} ms): "
                         f"<b>{html.escape(inv.waiter)}</b> waited on {html.escape(inv.mutex)} "
                         f"held by {html.escape(inv.holder)}; ran instead: "
                         f"{html.escape(', '.join(inv.runners))}</li>")
        parts.append("</ul>")
    parts.append("</body></html>")
    return "\n".join(parts)
