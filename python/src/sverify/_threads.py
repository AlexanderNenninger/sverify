"""Work on several threads, and turns between them, that a Ctrl-C can stop at any moment.

Python's executors, `threading.Event` and `Condition` take their lock in a
Python function (`Condition.__enter__`). An interrupt as it returns leaves the
lock with the main thread for good. A worker then waits for it forever, and
the executor waits for the worker (#6184). Here the main thread shares no
such lock with a worker."""

from __future__ import annotations

import functools
import itertools
import os
import threading
import time
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from operator import methodcaller
from typing import Protocol


class Lock(Protocol):
    """A `threading.Lock` or `RLock`."""

    def acquire(self) -> bool: ...
    def release(self) -> None: ...


def in_threads[T, R](fn: Callable[[T], R], items: Sequence[T], workers: int) -> Iterator[R]:
    """`fn` of each item, in order, computed on up to `workers` threads: a
    single item on the caller's. All are done before the first is given. An
    error is raised at its item's place. Interrupted, it starts no further
    item, and waits for the ones that run."""
    if len(items) == 1:
        yield fn(items[0])
        return
    todo = deque(enumerate(items))
    done: dict[int, R] = {}
    failed: dict[int, BaseException] = {}

    def work() -> None:
        while True:
            try:
                i, item = todo.popleft()
            except IndexError:
                return
            try:
                done[i] = fn(item)
            except BaseException as e:  # noqa: BLE001 - raised at the item's place
                failed[i] = e

    started: list[threading.Thread] = []
    try:
        for _ in range(min(workers, len(items))):
            thread = threading.Thread(target=work, daemon=True)
            thread.start()
            # Noted once it runs: an interrupt in `start` can leave a thread
            # that never gets to `work`.
            started.append(thread)
        for thread in started:
            thread.join()
    except BaseException:
        todo.clear()
        for thread in started:
            thread.join()
        raise
    for i in range(len(items)):
        if i in failed:
            raise failed[i]
        yield done[i]


_ACQUIRE, _RELEASE = methodcaller("acquire"), methodcaller("release")


def locked[R](lock: Lock, fn: Callable[[], R]) -> R:
    """`fn()`, with `lock` held. Use it, or `holding`, where the main thread takes a lock.

    An interrupt leaves the lock free. A `with` can't promise that: on 3.14 one that
    arrives as the lock is taken skips the end of the block (#6479). Python looks for
    signals only between calls. So one call into C takes the lock and notes it, one
    call releases what was noted, and no call comes before that one in the `finally`.
    A context manager in Python can't do it: the interrupt's traceback would hold it."""
    held: list[Lock] = []
    release = map(_RELEASE, iter(held))
    try:
        held.extend(filter(_ACQUIRE, (lock,)))
        return fn()
    finally:
        next(release, None)


def holding[**P, R](lock: Callable[..., Lock]) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """A function that runs with a lock held.

    Use it for every lock that the main thread may take, in place of `with lock`: on
    Python 3.14, a Ctrl-C that arrives as `with` takes the lock can leave it held.

    `lock` is a function. It gets the arguments of the call and returns the lock.

    Don't put it on a generator function: the lock would be free again before the first
    value is computed.
    """

    def wrap(fn: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(fn)
        def run(*args: P.args, **kwargs: P.kwargs) -> R:
            return locked(lock(*args, **kwargs), functools.partial(fn, *args, **kwargs))

        return run

    return wrap


_CLAIMING = threading.Lock()
_TURNS: dict[int, threading.Lock] = {}
"""The turn that holds each object, by its id. A turn is a lock that its thread holds for as
long as it runs, so an entry whose lock is free holds nothing, however its turn ended."""
_WAITING: dict[threading.Lock, set[int]] = {}
"""The turns that wait, first come first served, and what each needs. An entry whose lock
is free waits no more: an interrupt ended it."""
_MINE = threading.local()
"""`turns`: the turns this thread is in, one inside another."""


def _forked() -> None:
    """In a forked child: the threads that had the turns are gone."""
    global _CLAIMING
    _CLAIMING = threading.Lock()
    _TURNS.clear()
    _WAITING.clear()


if hasattr(os, "register_at_fork"):  # not on Windows
    os.register_at_fork(after_in_child=_forked)


@holding(lambda *_: _CLAIMING)
def _claim(over: set[int], turn: threading.Lock, wait: bool) -> bool:
    """Give `turn` all the objects of `over`, by id, or none if another turn goes first:
    one that has an object, or, with `wait`, one that has waited longer for it and lacks
    nothing. One that waits for a turn to end lets others by, as that turn may wait for
    them. Whether `turn` has them.

    An interrupt in here leaves nothing behind: `turn` is free then, and its entries
    count no more."""

    def held(ids: set[int]) -> bool:
        return any(t.locked() for t in filter(None, map(_TURNS.get, ids)))

    goes = not held(over)
    if wait:
        for other in [t for t in _WAITING if not t.locked()]:
            del _WAITING[other]
        _WAITING.setdefault(turn, over)
        before = itertools.takewhile(lambda t: t is not turn, _WAITING)
        goes = goes and not any(_WAITING[t] & over and not held(_WAITING[t]) for t in before)
    if goes:
        _TURNS.update(dict.fromkeys(over, turn))
        _WAITING.pop(turn, None)
    return goes


def alone[R](over: Sequence[object], fn: Callable[[], R], refusal: Callable[[], Exception]) -> R:
    """`fn()`, once no other thread is in a turn over any object of `over`.

    A turn takes all its objects at once, or none and waits, so threads can't wait for
    each other in a circle. Those that wait for an object get it in the order they came
    (#6479), except that one which waits for a further object, held by a turn, is passed.
    A turn inside another turn of its thread shares that one's objects. It can't
    wait for further ones, as the outer turn holds some meanwhile, so where another thread
    has one it raises `refusal()`, and `fn` doesn't run.

    An interrupt leaves no lock behind that another thread needs (`_claim`, `locked`)."""
    outer: tuple[threading.Lock, ...] = getattr(_MINE, "turns", ())
    # What this thread's outer turns hold, only this thread changes.
    free = {i for i in map(id, over) if _TURNS.get(i) not in outer}
    turn = threading.Lock()

    def run() -> R:
        while not _claim(free, turn, not outer):
            if outer:
                raise refusal()
            time.sleep(0.005)  # then asks again: who goes first can change meanwhile
        try:
            _MINE.turns = (*outer, turn)
            return fn()
        finally:
            _MINE.turns = outer
            for i in free:  # still this turn's: another thread waits for it to end
                _TURNS.pop(i, None)

    return locked(turn, run)
