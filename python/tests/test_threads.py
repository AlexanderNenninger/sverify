"""Ctrl-C during work on several threads (`sverify._threads`, #6184): an
interrupt in the standard library's own locking left the main thread waiting
for a worker, or for itself."""

import dis
import functools
import sys
import threading
import time

import pytest

from sverify import _checker
from sverify._threads import in_threads


@functools.cache
def names(code) -> dict[int, str]:
    """The name of the instruction at each offset of `code`."""
    return {i.offset: i.opname for i in dis.get_instructions(code)}


def interrupted(nth, call, wanted) -> bool:
    """`call`, stopped on this thread at the `nth` place where a signal can
    arrive in the functions that `wanted(code)` accepts; False where they have
    fewer. Python looks for one as a function starts, after a call and as a
    loop goes back, so never between a `with` taking a C lock and its block."""
    places, last = 0, {}

    def trace(frame, event, arg):
        nonlocal places
        if not wanted(frame.f_code):
            return None
        frame.f_trace_opcodes = True
        if event == "opcode":
            before = last.get(frame, "RESUME")
            last[frame] = names(frame.f_code).get(frame.f_lasti, "")
            if before.startswith(("RESUME", "CALL", "JUMP_BACKWARD")):
                places += 1
                if places == nth:
                    raise KeyboardInterrupt
        return trace

    before = sys.gettrace()
    sys._getframe().f_trace_opcodes = True  # Python 3.12 steps only where asked before
    sys.settrace(trace)
    try:
        call()
    except KeyboardInterrupt:
        return True
    finally:
        sys.settrace(before)
    return False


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
    ours = (in_threads.__code__.co_filename, threading.__file__)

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
    assert steps[0] > 50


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
