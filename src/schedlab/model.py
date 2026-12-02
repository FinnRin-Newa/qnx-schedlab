"""Thread-set model and a small YAML-subset loader.

A thread set is a list of periodic threads plus the mutexes they share.
Priorities follow QNX: 1..255, **higher number = higher priority**
(255 is the highest). Policies are the QNX ones: ``fifo``, ``rr``
(round-robin, needs a timeslice) and ``sporadic`` (needs a budget and a
replenishment period).

Thread-set files are YAML (a small documented subset, parsed here with no
third-party dependency) or JSON. Example::

    mutexes:
      - name: bus_lock
        protocol: inherit        # inherit | ceiling | none
        ceiling: 200             # only for ceiling
    threads:
      - name: sensor
        priority: 100
        policy: fifo
        period_ms: 10
        wcet_ms: 2
        deadline_ms: 10          # optional, defaults to period_ms
        release_offset_ms: 0     # optional
        critical_sections:
          - mutex: bus_lock
            hold_ms: 0.5
            offset_ms: 1.0       # ms into the job when it locks

A critical section is ``offset_ms`` of CPU time into the job, then the
thread holds the mutex for ``hold_ms`` of CPU time. Sections must be in
increasing offset order and must not overlap.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

VALID_POLICIES = ("fifo", "rr", "sporadic")
VALID_PROTOCOLS = ("inherit", "ceiling", "none")


@dataclass
class CriticalSection:
    mutex: str
    hold_ms: float
    offset_ms: float


@dataclass
class Thread:
    name: str
    priority: int
    policy: str = "fifo"
    period_ms: float = 10.0
    wcet_ms: float = 1.0
    deadline_ms: float | None = None
    release_offset_ms: float = 0.0
    timeslice_ms: float | None = None
    budget_ms: float | None = None
    replenish_ms: float | None = None
    critical_sections: list[CriticalSection] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not (1 <= self.priority <= 255):
            raise ValueError(f"thread {self.name!r}: priority {self.priority} outside QNX range 1..255")
        if self.policy not in VALID_POLICIES:
            raise ValueError(f"thread {self.name!r}: unknown policy {self.policy!r}")
        if self.period_ms <= 0 or self.wcet_ms <= 0:
            raise ValueError(f"thread {self.name!r}: period and wcet must be > 0")
        if self.deadline_ms is None:
            self.deadline_ms = self.period_ms
        if self.policy == "rr" and not self.timeslice_ms:
            raise ValueError(f"thread {self.name!r}: round-robin needs timeslice_ms")
        if self.policy == "sporadic" and (not self.budget_ms or not self.replenish_ms):
            raise ValueError(f"thread {self.name!r}: sporadic needs budget_ms and replenish_ms")
        if self.policy == "sporadic" and self.budget_ms and self.wcet_ms > self.budget_ms:
            raise ValueError(
                f"thread {self.name!r}: wcet {self.wcet_ms} exceeds sporadic budget {self.budget_ms} "
                "(job can never finish inside one budget)"
            )
        total_hold = sum(cs.hold_ms for cs in self.critical_sections)
        if total_hold > self.wcet_ms:
            raise ValueError(f"thread {self.name!r}: critical sections ({total_hold} ms) exceed wcet")
        prev_end = 0.0
        for cs in self.critical_sections:
            if cs.offset_ms < prev_end or cs.offset_ms + cs.hold_ms > self.wcet_ms:
                raise ValueError(f"thread {self.name!r}: critical section at {cs.offset_ms} ms is out of order or out of range")
            prev_end = cs.offset_ms + cs.hold_ms

    @property
    def deadline(self) -> float:
        return self.deadline_ms  # type: ignore[return-value]


@dataclass
class Mutex:
    name: str
    protocol: str = "inherit"
    ceiling: int | None = None

    def __post_init__(self) -> None:
        if self.protocol not in VALID_PROTOCOLS:
            raise ValueError(f"mutex {self.name!r}: unknown protocol {self.protocol!r}")
        if self.protocol == "ceiling" and self.ceiling is None:
            raise ValueError(f"mutex {self.name!r}: ceiling protocol needs a ceiling priority")
        if self.ceiling is not None and not (1 <= self.ceiling <= 255):
            raise ValueError(f"mutex {self.name!r}: ceiling {self.ceiling} outside 1..255")


@dataclass
class ThreadSet:
    threads: list[Thread]
    mutexes: list[Mutex] = field(default_factory=list)

    def __post_init__(self) -> None:
        names = {t.name for t in self.threads}
        if len(names) != len(self.threads):
            raise ValueError("duplicate thread name")
        known = {m.name for m in self.mutexes}
        for t in self.threads:
            for cs in t.critical_sections:
                if cs.mutex not in known:
                    raise ValueError(f"thread {t.name!r}: unknown mutex {cs.mutex!r}")

    def mutex(self, name: str) -> Mutex:
        for m in self.mutexes:
            if m.name == name:
                return m
        raise KeyError(name)

    @property
    def utilization(self) -> float:
        return sum(t.wcet_ms / t.period_ms for t in self.threads)


# ---------------------------------------------------------------------------
# Minimal YAML-subset parser (no PyYAML dependency).
# Supports: mappings by indentation, "- " list items, nested maps in list
# items, scalars (int, float, bool, plain/quoted strings), "# " comments.
# Anything else raises a clear error telling the user to use JSON instead.
# ---------------------------------------------------------------------------

def _yaml_scalar(text: str):
    text = text.strip()
    if text in ("true", "True"):
        return True
    if text in ("false", "False"):
        return False
    if text in ("null", "Null", "~"):
        return None
    if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'":
        return text[1:-1]
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    return text


def _strip_comment(line: str) -> str:
    in_s = in_d = False
    for i, ch in enumerate(line):
        if ch == "'" and not in_d:
            in_s = not in_s
        elif ch == '"' and not in_s:
            in_d = not in_d
        elif ch == "#" and not in_s and not in_d and (i == 0 or line[i - 1] in " \t"):
            return line[:i].rstrip()
    return line.rstrip()


def _parse_yaml_subset(text: str):
    lines: list[tuple[int, str]] = []
    for raw in text.splitlines():
        line = _strip_comment(raw)
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        lines.append((indent, line.strip()))
    if not lines:
        raise ValueError("empty thread-set file")
    pos = [0]

    def peek():
        return lines[pos[0]] if pos[0] < len(lines) else None

    def parse_block(indent: int):
        item = peek()
        if item is None:
            return None
        if item[0] < indent:
            return None
        if item[1].startswith("- "):
            return parse_list(indent)
        if ": " in item[1] or item[1].endswith(":"):
            return parse_map(indent)
        raise ValueError(f"unsupported YAML line: {item[1]!r} (only maps, lists and scalars are supported)")

    def parse_map(indent: int):
        out: dict = {}
        while True:
            item = peek()
            if item is None or item[0] != indent or item[1].startswith("- "):
                break
            key, _, rest = item[1].partition(":")
            key = key.strip()
            rest = rest.strip()
            pos[0] += 1
            if rest:
                if rest.startswith(("[", "{")):
                    raise ValueError(f"flow collections are not supported (line: {item[1]!r}); use JSON instead")
                out[key] = _yaml_scalar(rest)
            else:
                nxt = peek()
                if nxt is not None and nxt[0] > indent:
                    out[key] = parse_block(nxt[0])
                else:
                    out[key] = None
        return out

    def parse_list(indent: int):
        out: list = []
        while True:
            item = peek()
            if item is None or item[0] != indent or not item[1].startswith("- "):
                break
            content = item[1][2:].strip()
            pos[0] += 1
            if not content:
                nxt = peek()
                if nxt is not None and nxt[0] > indent:
                    out.append(parse_block(nxt[0]))
                else:
                    out.append(None)
            elif ": " in content or content.endswith(":"):
                # "- key: value" starts an inline map; following keys are deeper.
                first_key, _, first_rest = content.partition(":")
                entry = {first_key.strip(): _yaml_scalar(first_rest.strip()) if first_rest.strip() else None}
                nxt = peek()
                if nxt is not None and nxt[0] > indent:
                    sub = parse_map(nxt[0])
                    entry.update(sub)
                out.append(entry)
            else:
                out.append(_yaml_scalar(content))
        return out

    result = parse_block(lines[0][0])
    if pos[0] != len(lines):
        raise ValueError(f"could not parse line: {lines[pos[0]][1]!r}")
    return result


def _thread_set_from_dict(data: dict) -> ThreadSet:
    if not isinstance(data, dict):
        raise ValueError("thread-set file must contain a mapping at the top level")
    mutexes = [Mutex(**m) for m in data.get("mutexes") or []]
    threads = []
    for t in data.get("threads") or []:
        t = dict(t)
        css = [CriticalSection(**cs) for cs in t.pop("critical_sections", None) or []]
        threads.append(Thread(critical_sections=css, **t))
    return ThreadSet(threads=threads, mutexes=mutexes)


def load_thread_set(path: str | Path) -> ThreadSet:
    """Load a thread set from a YAML or JSON file."""
    path = Path(path)
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        raise ValueError(f"{path}: empty file")
    if text.lstrip().startswith("{"):
        data = json.loads(text)
    else:
        try:
            data = _parse_yaml_subset(text)
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
    try:
        return _thread_set_from_dict(data)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{path}: invalid thread set: {exc}") from exc


def load_thread_set_from_text(text: str) -> ThreadSet:
    if text.lstrip().startswith("{"):
        data = json.loads(text)
    else:
        data = _parse_yaml_subset(text)
    return _thread_set_from_dict(data)
