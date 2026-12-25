"""Time and memory budgets of a CLI call (#744, #783).

The time budget bounds proof, planning and checking only: an alarm raises
`BudgetExceeded` in the main thread (where there is no SIGALRM, as on
Windows, a timer interrupts the main thread through SIGINT instead), which stops the checker between
requests and is never caught by user code that catches `Exception`. A
watchdog thread ends the process if the main thread does not get back to
Python in time (a long native call). The memory budget is DuckDB's
`memory_limit` with a spill directory (`sverify_duckdb.database.limits`).
"""

from __future__ import annotations

import math
import os
import re
import signal
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

from sverify.cli._common import ExitCode, UsageError

#: The default time budget of every command, in seconds (#744).
DEFAULT_TIMEOUT = 30.0
#: How long the main thread may take to stop after the alarm before the
#: watchdog ends the process.
GRACE = 10.0


class BudgetExceeded(BaseException):  # noqa: N818 - a BaseException, like KeyboardInterrupt
    """The call ran out of its time or memory budget. A `BaseException`, so
    that a pipeline's `except Exception` does not swallow it."""

    def __init__(self, what: str, limit: str):
        super().__init__(f"{what} budget exceeded ({limit})")
        self.what, self.limit = what, limit


def timeout_from(arg: float | None, default: float = DEFAULT_TIMEOUT) -> float:
    """The time budget: `--timeout`, else `SVERIFY_TIMEOUT`, else `default`
    (30 s); 0 (or less) turns it off."""
    if arg is not None:
        return arg
    env = os.environ.get("SVERIFY_TIMEOUT", "").strip()
    if env:
        try:
            seconds = float(env)
        except ValueError:
            seconds = math.nan
        if math.isnan(seconds):
            raise ValueError(f"SVERIFY_TIMEOUT={env!r} is not a number of seconds")
        return seconds
    return default


def seconds(text: str) -> float:
    """`--timeout`'s argument: a number of seconds, which `inf` leaves
    unbounded."""
    value = float(text)
    if math.isnan(value):
        raise ValueError(text)
    return value


#: A whole number and a unit: what DuckDB's `memory_limit` and Spark's driver
#: memory (`sverify_spark.driver_memory`) both read.
_SIZE = re.compile(r"\s*\d+\s*(KB|KIB|MB|MIB|GB|GIB|TB|TIB)\s*", re.IGNORECASE)


def memory_limit_from(arg: str | None) -> str | None:
    """The memory budget, a whole number and a unit (`"2GB"`):
    `--memory-limit`, else `SVERIFY_MEMORY_LIMIT`; None if neither is set."""
    limit = arg if arg is not None else os.environ.get("SVERIFY_MEMORY_LIMIT", "").strip() or None
    if limit is None:
        return None
    if not _SIZE.fullmatch(limit):
        raise UsageError(f"memory limit {limit!r}: give a whole number and a unit, as 512MB or 2GB")
    return limit


class Budget:
    """A time budget for the stages it is `armed` over."""

    def __init__(self, seconds: float, on_hard_stop: Callable[[], None]):
        self.seconds = seconds
        self.on_hard_stop = on_hard_stop
        self.start = time.monotonic()
        self._deadline: float | None = None
        self._watchdog: threading.Timer | None = None
        self._timer: threading.Timer | None = None
        self._fired = False
        self._armed = False
        self.exceeded = False

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.start

    @contextmanager
    def armed(self) -> Iterator[None]:
        """Within the block, the budget runs: past it, `BudgetExceeded` is
        raised in the main thread. A budget entered again within its own
        block, or no finite number of seconds, runs nothing more; a budget
        within another's gives the outer one back its timer, and its signal
        handler, at the end."""
        if (
            not 0 < self.seconds < math.inf
            or self._armed
            or threading.current_thread() is not threading.main_thread()
        ):
            yield
            return
        left = self.seconds - self.elapsed
        if left <= 0:
            self._exceed()
        # A real SIGALRM also interrupts a blocking read (the checker's pipe);
        # a simulated SIGINT runs its handler at the next bytecode.
        sig = signal.SIGALRM if hasattr(signal, "SIGALRM") else signal.SIGINT
        self._previous = signal.signal(sig, self._alarm)
        outer = 0.0  # what an enclosing budget has left
        if sig == signal.SIGINT:
            self._fired = False
            self._timer = threading.Timer(left, self._interrupt)
            self._timer.daemon = True
            self._timer.start()
        else:
            outer = signal.getitimer(signal.ITIMER_REAL)[0]
            signal.setitimer(signal.ITIMER_REAL, min(left, outer) if outer > 0 else left)
        self._watchdog = threading.Timer(left + GRACE, self._hard_stop)
        self._watchdog.daemon = True
        self._watchdog.start()
        self._armed, entered = True, time.monotonic()
        try:
            yield
        finally:
            self._armed = False
            self.disarm()
            signal.signal(sig, self._previous)
            if outer > 0:
                left_outside = outer - (time.monotonic() - entered)
                signal.setitimer(signal.ITIMER_REAL, max(left_outside, 1e-3))

    def disarm(self) -> None:
        """Stop the budget: what runs after it is not bounded."""
        if hasattr(signal, "SIGALRM"):
            signal.setitimer(signal.ITIMER_REAL, 0)
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._watchdog is not None:
            self._watchdog.cancel()
            self._watchdog = None

    def _alarm(self, signum: int, frame: Any) -> None:
        if signum == signal.SIGINT and not self._fired:  # Ctrl-C, not the budget's timer
            if callable(self._previous):
                self._previous(signum, frame)
                return
            raise KeyboardInterrupt
        self._exceed()

    def _interrupt(self) -> None:
        """The timer's end where there is no SIGALRM: the main thread gets a
        SIGINT, which `_alarm` turns into `BudgetExceeded`. A raised signal
        goes through the C handler, which on Windows also wakes a sleep that
        `_thread.interrupt_main` would leave to the watchdog."""
        self._fired = True
        signal.raise_signal(signal.SIGINT)

    def _exceed(self) -> None:
        self.exceeded = True
        raise BudgetExceeded("time", f"{self.seconds:g} s")

    def _hard_stop(self) -> None:
        self.exceeded = True
        try:
            self.on_hard_stop()
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os._exit(ExitCode.BUDGET)


@contextmanager
def budget(
    timeout: float | None = None,
    *,
    default_timeout: float = DEFAULT_TIMEOUT,
    on_hard_stop: Callable[[], None] | None = None,
) -> Iterator[None]:
    """Bound the block as `sverify check` bounds a call: by a time budget.

    This is the watchdog of a command-line entry point, and not for a library
    that embeds sverify: it takes the process's alarm signal and timer, and a
    block that does not stop in time ends the process (exit code 5), after
    `on_hard_stop` runs.

    The time budget is `timeout`, else `SVERIFY_TIMEOUT`, else
    `default_timeout`; 0 turns it off. Past it the block stops. A finite
    budget needs the main thread, which alone receives the signal, and is
    refused elsewhere; a budget of 0 runs anywhere. The memory
    limit is not part of it: set `SVERIFY_MEMORY_LIMIT` (DuckDB's
    `memory_limit`, such as `"2GB"`) before the block's first DuckDB open.

    Args:
        timeout: Seconds, or None for the environment's and then the default.
        default_timeout: The seconds where neither `timeout` nor
            `SVERIFY_TIMEOUT` is set.
        on_hard_stop: Called before the process is ended, when the block does
            not stop after its budget.

    Raises:
        ValueError: `SVERIFY_TIMEOUT` is not a number.
        RuntimeError: The budget is finite and this is not the main thread.
        TimeoutError: The time budget ran out in the block.
    """
    clock = Budget(timeout_from(timeout, default_timeout), on_hard_stop or (lambda: None))
    if 0 < clock.seconds < math.inf and threading.current_thread() is not threading.main_thread():
        raise RuntimeError(
            f"a time budget of {clock.seconds:g} s needs the main thread, which alone gets "
            "the signal that stops the block: run it there, or pass timeout=0"
        )
    try:
        with clock.armed():
            yield
    except BudgetExceeded as e:
        raise TimeoutError(str(e)) from e
