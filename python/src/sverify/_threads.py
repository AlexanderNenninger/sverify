"""Work on several threads that a Ctrl-C can stop at any moment.

Python's executors, `threading.Event` and `Condition` take their lock in a
Python function (`Condition.__enter__`). An interrupt as it returns leaves the
lock with the main thread for good. A worker then waits for it forever, and
the executor waits for the worker (#6184). Here the main thread shares no
such lock with a worker."""

from __future__ import annotations

import threading
from collections import deque
from collections.abc import Callable, Iterator, Sequence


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
