"""Per-run timing and live progress for data-access syncs.

A ``RunProfiler`` is bound to the thread running ``run_sync``. Loaders and apply helpers call
the module-level ``phase`` / ``timed_call`` / ``record_size`` / ``note`` helpers, which are
no-ops on threads without a profiler (for example approval-time membership changes).

Live visibility (Job log):

* ``phase`` logs ``step start`` and ``step done`` with durations, and tracks the current step.
* ``timed_call`` tracks every external call that is in flight, logs failed calls, and warns
  about calls slower than ``SLOW_CALL_SECONDS``.
* ``heartbeat`` (wrapped around a sync run) logs every ``HEARTBEAT_SECONDS``: the current step,
  how long it has been running, and the longest in-flight calls. A run that logs a heartbeat
  with the same call in flight for minutes is stuck on that call.
"""

from __future__ import annotations

import itertools
import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager

from backend.app.models.data_access import DataAccessRunProfile

_local = threading.local()

SLOW_CALL_SECONDS = 15.0
HEARTBEAT_SECONDS = 30.0

_log = logging.getLogger("backend.app.services.data_access_progress")

# Process-wide activity state. Only one sync runs at a time (lock in the service), so a single
# step stack is enough. In-flight calls may come from any thread (the heartbeat reports them).
_activity_lock = threading.Lock()
_step_stack: list[tuple[str, float]] = []
_inflight: dict[int, tuple[str, float]] = {}
_call_tokens = itertools.count()


class RunProfiler:
    """Accumulates phase timings, call counts, and sizes for one sync run."""

    def __init__(self) -> None:
        self.phases: dict[str, float] = {}
        self.calls: dict[str, int] = {}
        self.call_seconds: dict[str, float] = {}
        self.call_max_seconds: dict[str, float] = {}
        self.sizes: dict[str, int] = {}
        self.notes: list[str] = []

    def add_phase(self, name: str, seconds: float) -> None:
        """Add ``seconds`` to phase ``name`` (phases may repeat)."""
        self.phases[name] = self.phases.get(name, 0.0) + seconds

    def add_call(self, name: str, seconds: float) -> None:
        """Count one external call of kind ``name`` that took ``seconds``."""
        self.calls[name] = self.calls.get(name, 0) + 1
        self.call_seconds[name] = self.call_seconds.get(name, 0.0) + seconds
        self.call_max_seconds[name] = max(self.call_max_seconds.get(name, 0.0), seconds)

    def snapshot(self) -> DataAccessRunProfile:
        """Rounded copy suitable for storing on the run."""
        return DataAccessRunProfile(
            phases={k: round(v, 3) for k, v in self.phases.items()},
            calls=dict(self.calls),
            call_seconds={k: round(v, 3) for k, v in self.call_seconds.items()},
            call_max_seconds={k: round(v, 3) for k, v in self.call_max_seconds.items()},
            sizes=dict(self.sizes),
            notes=list(self.notes),
        )


def record_call(name: str, seconds: float) -> None:
    """Record one external call measured elsewhere (for example on a worker thread)."""
    profiler = active()
    if profiler is not None:
        profiler.add_call(name, seconds)


def active() -> RunProfiler | None:
    """The profiler bound to the current thread, if any."""
    return getattr(_local, "profiler", None)


@contextmanager
def profiling(profiler: RunProfiler) -> Iterator[RunProfiler]:
    """Bind ``profiler`` to the current thread for the duration of the block."""
    previous = active()
    _local.profiler = profiler
    try:
        yield profiler
    finally:
        _local.profiler = previous


def _enter_step(name: str) -> None:
    with _activity_lock:
        _step_stack.append((name, time.perf_counter()))
    _log.info("step start %s", name)


def _exit_step(name: str, seconds: float, error: BaseException | None) -> None:
    with _activity_lock:
        for index in range(len(_step_stack) - 1, -1, -1):
            if _step_stack[index][0] == name:
                del _step_stack[index]
                break
    if error is None:
        _log.info("step done %s in %.1fs", name, seconds)
    else:
        _log.error("step failed %s after %.1fs: %s: %s", name, seconds, type(error).__name__, error)


@contextmanager
def phase(name: str) -> Iterator[None]:
    """Time a block as phase ``name`` and log its start, end, and any failure."""
    profiler = active()
    if profiler is None:
        yield
        return
    started = time.perf_counter()
    _enter_step(name)
    error: BaseException | None = None
    try:
        yield
    except BaseException as exc:
        error = exc
        raise
    finally:
        seconds = time.perf_counter() - started
        profiler.add_phase(name, seconds)
        _exit_step(name, seconds, error)


@contextmanager
def timed_call(name: str) -> Iterator[None]:
    """Time one external call (SQL statement, SCIM request) of kind ``name``."""
    profiler = active()
    token = next(_call_tokens)
    started = time.perf_counter()
    with _activity_lock:
        _inflight[token] = (name, started)
    error: BaseException | None = None
    try:
        yield
    except BaseException as exc:
        error = exc
        raise
    finally:
        seconds = time.perf_counter() - started
        with _activity_lock:
            _inflight.pop(token, None)
        if profiler is not None:
            profiler.add_call(name, seconds)
        if error is not None:
            _log.warning(
                "call failed %s after %.1fs: %s: %s",
                name,
                seconds,
                type(error).__name__,
                _short(error),
            )
        elif seconds >= SLOW_CALL_SECONDS:
            _log.warning("slow call %s took %.1fs", name, seconds)


def _short(error: BaseException, limit: int = 240) -> str:
    text = " ".join(str(error).split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def activity_snapshot(label: str = "sync") -> str:
    """One line describing the current step and the longest in-flight calls."""
    now = time.perf_counter()
    with _activity_lock:
        steps = " > ".join(name for name, _ in _step_stack) or "idle"
        step_elapsed = now - _step_stack[-1][1] if _step_stack else 0.0
        calls = sorted(
            ((now - started, name) for name, started in _inflight.values()),
            reverse=True,
        )[:5]
    in_flight = ", ".join(f"{name} for {age:.0f}s" for age, name in calls) or "none"
    return (
        f"heartbeat {label} step={steps} step_elapsed={step_elapsed:.0f}s "
        f"in_flight_calls={len(calls)} [{in_flight}]"
    )


@contextmanager
def heartbeat(label: str, interval: float = HEARTBEAT_SECONDS) -> Iterator[None]:
    """Log ``activity_snapshot`` every ``interval`` seconds while the block runs."""
    stop = threading.Event()

    def _beat() -> None:
        while not stop.wait(interval):
            _log.info(activity_snapshot(label))

    thread = threading.Thread(target=_beat, name="sync-heartbeat", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=2)


class Progress:
    """Logs ``done of total`` with elapsed time and an ETA roughly every 5% of the work.

    Use for long loops in a sync run (groups, nests, membership, grants) so the Job log shows
    where it is.
    """

    def __init__(self, label: str, total: int) -> None:
        self.label = label
        self.total = total
        self.done = 0
        self._started = time.perf_counter()
        self._step = max(1, total // 20)
        if total > 0:
            _log.info("progress %s start total=%d", label, total)

    def tick(self, n: int = 1) -> None:
        """Count ``n`` finished items and log when a progress milestone is crossed."""
        before = self.done
        self.done += n
        if self.done == self.total or self.done // self._step != before // self._step:
            elapsed = time.perf_counter() - self._started
            rate = self.done / elapsed if elapsed > 0 else 0.0
            eta = (self.total - self.done) / rate if rate > 0 else 0.0
            _log.info(
                "progress %s %d of %d (%d%%) elapsed=%.0fs eta=%.0fs",
                self.label,
                self.done,
                self.total,
                round(100 * self.done / self.total) if self.total else 100,
                elapsed,
                eta,
            )


def record_size(name: str, value: int) -> None:
    """Record a row or item count."""
    profiler = active()
    if profiler is not None:
        profiler.sizes[name] = int(value)


def note(message: str) -> None:
    """Record a warning to read alongside the numbers."""
    profiler = active()
    if profiler is not None and message not in profiler.notes:
        profiler.notes.append(message)
