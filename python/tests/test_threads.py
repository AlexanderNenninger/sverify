"""Ctrl-C during work on several threads (`sverify._threads`, #6184): an
interrupt in the standard library's own locking left the main thread waiting
for a worker, or for itself."""

import ast
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from _interrupts import interrupted
from _repo import needs_repo
from sverify import _checker
from sverify._threads import in_threads, locked


def ends(target) -> bool:
    """Whether `target` ends within ten seconds."""
    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(10)
    return not thread.is_alive()


def test_the_results_keep_the_order_and_errors_their_place():
    assert list(in_threads(lambda x: x * x, range(50), 8)) == [x * x for x in range(50)]
    assert list(in_threads(str, [], 4)) == []

    def odd(x: int) -> int:
        if x % 2:
            raise ValueError(x)
        return x

    results = in_threads(odd, range(4), 4)
    assert next(results) == 0
    with pytest.raises(ValueError, match="1"):
        next(results)
    # One item takes no thread.
    assert list(in_threads(lambda _: threading.current_thread(), [0], 4)) == [
        threading.current_thread()
    ]


class Freed:
    def __del__(self) -> None:
        pass


def test_an_interrupt_that_python_drops_is_raised_at_the_next_place():
    """#6992: dropped in a callback of an object that was freed, it ended the search for
    places early. The count says how many a test reached, so it must not stop there."""

    def call() -> None:
        Freed()
        for _ in range(10):
            len("")

    nth = 0
    while interrupted(nth := nth + 1, call, lambda code: code is call.__code__):
        pass
    assert nth > 10


def test_an_interrupt_while_threads_work_ends():
    # From 3.14, one placed in Python's own `threading` can keep a lock that every new
    # thread needs, with no code of sverify's: only the places in sverify's own are ours.
    ours = (in_threads.__code__.co_filename,)
    if sys.version_info < (3, 14):
        ours += (threading.__file__,)

    def work() -> None:
        try:
            list(in_threads(lambda _: time.sleep(0.0002), range(3), 2))
        except RuntimeError as e:
            # Python's own `Thread.start` can raise this in the interrupt's place.
            assert isinstance(e.__context__, KeyboardInterrupt)
            raise e.__context__ from None

    def every_place() -> None:
        nth = 0
        while interrupted(
            nth := nth + 1,
            work,
            lambda code: code.co_filename in ours,
        ):
            pass
        steps.append(nth)

    steps: list[int] = []
    assert ends(every_place)
    assert steps[0] > 20


def test_an_interrupted_checker_request_leaves_the_next_one_free():
    """`Event.set` and `clear` could keep their lock, which the request's own
    clean-up and the next request then waited for."""
    checker = _checker._Checker()
    ask = lambda: checker.ask(("--version",), "")  # noqa: E731
    ask()

    def every_place() -> None:
        nth = 0
        ours = ("_request", "_done", "set", "clear", "__enter__", "__exit__")
        files = (_checker.__file__, threading.__file__)
        while interrupted(
            nth := nth + 1, ask, lambda c: c.co_name in ours and c.co_filename in files
        ):
            answers.add(ask())
        steps.append(nth)

    steps: list[int] = []
    answers: set[tuple[int, str, str]] = set()
    try:
        assert ends(every_place)
        assert steps[0] > 20 and answers == {ask()}
    finally:
        checker.close()


class Interrupted:
    """A process's output. The request is written, and Ctrl-C comes as its answer is read."""

    def __init__(self, out: Any, stop: KeyboardInterrupt) -> None:
        self.out, self.stops, self.read, self.close = out, [stop], out.read, out.close

    def readline(self) -> bytes:
        if self.stops:
            raise self.stops.pop()
        return self.out.readline()


def test_a_second_interrupt_leaves_no_answer_for_the_next_request():
    """#6486: it skipped the clean-up's end, and the next request read the answer of the
    interrupted one, and each later request the one before it."""
    checker = _checker._Checker()
    right = checker.ask(("--options",), "")
    assert right != checker.ask(("--version",), "")
    first = KeyboardInterrupt()

    def twice() -> None:
        assert checker.proc is not None
        out: Any = Interrupted(checker.proc.stdout, first)
        checker.proc.stdout = out
        try:
            checker.ask(("--version",), "")
        except KeyboardInterrupt as e:
            if e is not first:
                raise
        finally:
            out.stops.clear()  # it was stopped before it read

    def every_place() -> None:
        nth = 0
        ours = ("_request", "_done", "close")
        while interrupted(
            nth := nth + 1,
            twice,
            lambda c: c.co_name in ours and c.co_filename == _checker.__file__,
        ):
            answers.append(checker.ask(("--options",), ""))
        steps.append(nth)

    steps: list[int] = []
    answers: list[tuple[int, str, str]] = []
    try:
        assert ends(every_place)
        assert steps[0] > 30
        assert [n for n, answer in enumerate(answers, 1) if answer != right] == []
    finally:
        checker.close()


@pytest.mark.parametrize("lock", [threading.Lock(), threading.RLock()], ids=["Lock", "RLock"])
def test_an_interrupt_anywhere_leaves_the_lock_as_it_was(lock):
    """#6479. The interrupt is kept, as the Python prompt and Jupyter keep the last one:
    with its frames it would keep a guard object that frees the lock as it goes."""
    kept: list[BaseException] = []

    def call() -> None:
        try:
            locked(lock, lambda: None)
        except KeyboardInterrupt as e:
            kept.append(e)
            raise

    nth = 0
    while interrupted(nth := nth + 1, call, lambda code: code.co_filename == locked_in):
        assert taken_elsewhere(lock)
    assert nth > 5 and len(kept) == nth - 1
    with pytest.raises(ZeroDivisionError):
        locked(lock, lambda: 1 / 0)
    assert taken_elsewhere(lock)


locked_in = locked.__code__.co_filename


def taken_elsewhere(lock: Any) -> bool:
    """Whether another thread can take `lock`, which it then frees."""
    got: list[bool] = []

    def take() -> None:
        got.append(lock.acquire(blocking=False))
        if got[0]:
            lock.release()

    thread = threading.Thread(target=take)
    thread.start()
    thread.join()
    return got[0]


def test_a_lock_held_already_stays_held():
    lock = threading.RLock()
    with lock:

        def call() -> None:
            locked(lock, lambda: None)

        nth = 0
        while interrupted(nth := nth + 1, call, lambda code: code.co_filename == locked_in):
            assert not taken_elsewhere(lock)
        assert nth > 5
    assert taken_elsewhere(lock)


SIGNALS = """
import signal, sys, threading, time
from sverify._threads import locked

def nothing():
    pass

lock, interrupts, end = threading.Lock(), 0, time.monotonic() + 2
signal.signal(signal.SIGALRM, signal.default_int_handler)
while time.monotonic() < end:
    kept = None
    try:
        signal.setitimer(signal.ITIMER_REAL, 1e-6 * (1 + interrupts % 60), 0.002)
        while True:
            locked(lock, nothing)
    except KeyboardInterrupt as e:
        kept = e
    while True:
        try:
            signal.setitimer(signal.ITIMER_REAL, 0)
            break
        except KeyboardInterrupt:
            pass
    interrupts += 1
    if lock.locked():
        sys.exit(f"held after {interrupts} interrupts")
assert interrupts > 100
"""


@pytest.mark.skipif(not hasattr(signal, "setitimer"), reason="no interval timer here")
def test_signals_at_any_time_leave_the_lock_free():
    """With real signals: 3.14 kept a lock taken by `with` (#6479). Without coverage, as in
    `test_one_refresh.py` (#6445)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("COVERAGE_PROCESS_")}
    ran = subprocess.run(
        [sys.executable, "-c", SIGNALS], env=env, timeout=120, capture_output=True, text=True
    )
    assert ran.returncode == 0, ran.stderr


ROOT = Path(__file__).resolve().parents[2]
#: The lock that a `with` may take: a watchdog thread's, which no interrupt reaches.
WITH = {("_checker.py", "sample")}


def lock_names(tree: ast.AST) -> set[str]:
    """The names and attributes that `tree` assigns a `threading.Lock()` or `RLock()`."""
    names = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, (ast.Assign, ast.AnnAssign))
            and isinstance(node.value, ast.Call)
            and ast.unparse(node.value.func) in ("threading.Lock", "threading.RLock")
        ):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names |= {ast.unparse(t).rpartition(".")[2] for t in targets}
    return names


@needs_repo
def test_the_main_thread_takes_no_lock_by_with():
    files = [f for d in ("python/src", "engines", "dbt/src") for f in (ROOT / d).rglob("*.py")]
    trees = {f: ast.parse(f.read_text(encoding="utf-8")) for f in files if "tests" not in f.parts}
    names = set().union(*map(lock_names, trees.values()))
    assert {"_WRITTEN_LOCK", "_binding", "sample"} <= names
    found = {
        (f.name, name)
        for f, tree in trees.items()
        for node in ast.walk(tree)
        if isinstance(node, ast.With)
        for item in node.items
        if (name := ast.unparse(item.context_expr).rpartition(".")[2]) in names
    }
    assert found == WITH, "take the lock by `sverify._threads.locked` or `holding`"
