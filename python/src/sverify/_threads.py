"""Work on several threads, and turns between them, that a Ctrl-C can stop at any moment.

Python's executors, `threading.Event` and `Condition` take their lock in a
Python function (`Condition.__enter__`). An interrupt as it returns leaves the
lock with the main thread for good. A worker then waits for it forever, and
the executor waits for the worker (#6184). Here the main thread shares no
such lock with a worker."""

from __future__ import annotations

import os
import threading
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from operator import methodcaller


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


_CLAIMING = threading.Lock()
_TURNS: dict[int, threading.Lock] = {}
"""The turn that holds each object, by its id. A turn is a lock that its thread holds for as
long as it runs, so an entry whose lock is free holds nothing, however its turn ended."""
_MINE = threading.local()
"""`turns`: the turns this thread is in, one inside another."""


def _forked() -> None:
    """In a forked child: the threads that had the turns are gone."""
    global _CLAIMING
    _CLAIMING = threading.Lock()
    _TURNS.clear()


if hasattr(os, "register_at_fork"):  # not on Windows
    os.register_at_fork(after_in_child=_forked)


def alone[R](over: Sequence[object], fn: Callable[[], R], refusal: Callable[[], Exception]) -> R:
    """`fn()`, once no other thread is in a turn over any object of `over`.

    A turn takes all its objects at once, or none and waits, so threads can't wait for
    each other in a circle. A turn inside another turn of its thread shares that one's
    objects. It can't wait for further ones, as the outer turn holds some meanwhile, so
    where another thread has one it raises `refusal()`, and `fn` doesn't run.

    An interrupt leaves no lock behind (#6184): under `_CLAIMING` no loop runs in Python,
    where one can skip the end of a `with` on 3.13. On 3.14 one can skip it for any
    `with lock`, here and elsewhere."""
    outer: tuple[threading.Lock, ...] = getattr(_MINE, "turns", ())
    # What this thread's outer turns hold, only this thread changes.
    free = {i for i in map(id, over) if _TURNS.get(i) not in outer}
    turn = threading.Lock()
    with turn:
        while True:
            with _CLAIMING:
                turns = filter(None, map(_TURNS.get, free))
                if (other := next(filter(methodcaller("locked"), turns), None)) is None:
                    _TURNS.update(dict.fromkeys(free, turn))
                    break
            if outer:
                raise refusal()
            with other:
                pass
        try:
            _MINE.turns = (*outer, turn)
            return fn()
        finally:
            _MINE.turns = outer
            for i in free:  # still this turn's: another thread waits for it to end
                _TURNS.pop(i, None)
