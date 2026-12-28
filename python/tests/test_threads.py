"""Ctrl-C during work on several threads (`sverify._threads`, #6184): an
interrupt in the standard library's own locking left the main thread waiting
for a worker, or for itself."""

import sys
import threading
import time
from typing import Any

import pytest

from _interrupts import interrupted
from sverify import _checker
from sverify._threads import in_threads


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
