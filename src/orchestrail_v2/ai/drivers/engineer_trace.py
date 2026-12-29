"""Opt-in, context-local counters. No sink, arbitrary labels or exception text."""

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import time

from ..port import FENCE, INVALID

_STAGES = {
    "SCOPE",
    "INPUT",
    "PROXY",
    "RUN",
    "PARSE",
    "SCHEMA",
    "CHECK",
    "CONTRACT",
    *(
        f"{which}_{part}"
        for which in ("PROBE", "WORK")
        for part in ("HOME", "LOGIN", "CONFIG", "ROLE", "CATALOG", "ROUTE")
    ),
}
_EVENTS = {"step_start", "step_finish", "text", "reasoning", "tool_use", "error"}
_GATE = {
    "CHECK",
    "ALLOW",
    "INVALID_SOURCE",
    "REPLAY",
    "REVOKED",
    "FENCE",
    "OWNER",
    "CHECK_ERROR",
    "EDGE_ROUTE",
    "EDGE_HOST",
    "EDGE_REDIRECT",
    "EDGE_MATCH",
    "EDGE_OTHER",
}
_current = ContextVar("engineer_trace", default=None)
_step = ContextVar("engineer_stage", default=None)
_diagnose = ContextVar("engineer_local_diagnostic", default=False)


@dataclass
class Trace:
    rows: list = field(default_factory=list)
    gate: Counter = field(default_factory=Counter)
    events: Counter = field(default_factory=Counter)
    protocol: dict = field(default_factory=dict)

    def count(self, key):
        if key in _GATE:
            self.gate[key] += 1


def active():
    return _current.get()


@contextmanager
def capture(*, diagnose=False):
    """Only an explicit local observer receives the bounded classification records."""
    trace = Trace()
    token = _current.set(trace)
    diagnostic = _diagnose.set(diagnose is True)
    outer = _step.set(None)
    try:
        yield trace
    finally:
        _step.reset(outer)
        _diagnose.reset(diagnostic)
        _current.reset(token)


def diagnosing():
    return _diagnose.get()


def contract(*, rules, config, role, environment, arguments):
    row = _step.get()
    if diagnosing() and row is not None and row["stage"] == "CONTRACT":
        row.update(
            rules=int(bool(rules)),
            config=int(bool(config)),
            role=int(bool(role)),
            environment=int(bool(environment)),
            arguments=int(bool(arguments)),
        )


def stderr_classifier():
    if diagnosing() and (row := _step.get()) is not None and row["stage"] == "RUN":
        from .engineer_stderr import Classifier

        return Classifier()


def finish_stderr(classifier):
    if classifier is not None and (row := _step.get()) is not None:
        row.update(classifier.finish())


def _category(exc):
    from .live import Failure

    if isinstance(exc, Failure):
        if exc.reason == "TIMEOUT":
            return "TIMEOUT"
        if exc.reason == "CLI_EXIT_ERROR":
            return "EXIT"
        if exc.code == FENCE:
            return "FENCE"
        if exc.code == INVALID:
            return "INVALID"
        return "BLOCKED"
    if isinstance(exc, TimeoutError):
        return "TIMEOUT"
    if isinstance(exc, BrokenPipeError):
        return "PIPE"
    if isinstance(exc, OSError):
        return "IO"
    if isinstance(exc, KeyError):
        return "MISSING"
    if isinstance(exc, (TypeError, ValueError)):
        return "INVALID"
    return "ERROR" if isinstance(exc, Exception) else "CANCELLED"


@contextmanager
def stage(name):
    trace = active()
    if trace is None:
        yield
        return
    if name not in _STAGES:
        raise ValueError
    row = dict(seq=len(trace.rows) + 1, stage=name, result="ACTIVE")
    trace.rows.append(row)
    token = _step.set(row)
    start = time.monotonic_ns()
    try:
        yield
        row["result"] = "OK"
    except BaseException as exc:
        row["result"] = _category(exc)
        raise
    finally:
        row["ms"] = (time.monotonic_ns() - start) // 1_000_000
        _step.reset(token)


def spawned(has_input):
    if (row := _step.get()) is not None:
        row.update(started=1, ended=0, stdin_present=int(has_input), stdin_done=0)


def exited(code, complete):
    if (row := _step.get()) is not None:
        row.update(ended=1, stdin_done=int(complete))
        if code < 0:
            row["signal"] = -code
        else:
            row["exit"] = code


def count_events(buffer):
    """Classify only bounded run output already needed by the strict decoder."""
    trace, row = active(), _step.get()
    if trace is None or row is None or row["stage"] != "RUN":
        return
    for i, line in enumerate(buffer.split(b"\n", 128)):
        if not line:
            continue
        if i == 128:
            trace.events["overflow"] += 1
            break
        try:
            event = json.loads(line)
            kind = event.get("type")
            trace.events[kind if kind in _EVENTS else "other"] += 1
        except (AttributeError, ValueError, TypeError, RecursionError):
            trace.events["other"] += 1
