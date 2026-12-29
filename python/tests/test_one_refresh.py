"""Refreshes that several threads of a process start at once (#6249): those that share a
node, or a source that keeps its last read, take turns. Two at once left the stored table
out of date, and the next refresh said `skipped`."""

from __future__ import annotations

import os
import random
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from functools import partial
from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _interrupts import interrupted
from sverify import _threads
from sverify._threads import alone
from sverify.errors import ConcurrentWriteError

SCHEMA = pa.schema([("k", pa.int64())])


class Stuck(Exception):
    """A turn inside another one that would wait."""


@pytest.fixture(autouse=True)
def _no_turn_for_the_next_test():
    """A test that fails may leave a lock held: the ones after it wouldn't end."""
    yield
    _threads._forked()


def at_once(calls: list[Callable[[], Any]]) -> list[BaseException]:
    """The errors of `calls`, each on a thread of its own, which all end within a minute."""
    errors: list[BaseException] = []

    def caught(call: Callable[[], Any]) -> None:
        try:
            call()
        except BaseException as e:
            errors.append(e)

    threads = [threading.Thread(target=caught, args=(c,), daemon=True) for c in calls]
    for t in threads:
        t.start()
    end = time.monotonic() + 60
    for t in threads:
        t.join(max(0, end - time.monotonic()))
    assert not any(t.is_alive() for t in threads)
    return errors


class Table:
    """Rows that `from_query` reads, and how many threads were in a read at once."""

    def __init__(self) -> None:
        self.rows, self.reading, self.most = [1, 2, 3], 0, 0
        self.fails: set[int] = set()
        self.reads = 0

    def query(self, since: Any) -> pa.Table:
        self.reads += 1
        failing = self.reads in self.fails
        self.reading += 1
        self.most = max(self.most, self.reading)
        rows = [k for k in list(self.rows) if since is None or k > since]
        time.sleep(0.01)
        self.reading -= 1
        if failing:
            raise OSError("the source is away")
        return pa.table({"k": rows}, SCHEMA)

    def source(self) -> Any:
        from sverify.io import from_query

        return from_query(lambda since: self.query(since), cursor_on="k", name="t", schema=SCHEMA)


def counted(source: Any, path: Any) -> Any:
    pytest.importorskip("deltalake")
    from sverify.io import DeltaSink

    count = sv.transform()(lambda t: t.group_by(g=t.k % 2).aggregate(n=_.count()))
    return source.pipe(count).write(DeltaSink(str(path)))


def stored(node: Any) -> int:
    return sum(node.sink.source().snapshot().table["n"].to_pylist())


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("nodes", [1, 3], ids=["one node", "a node each over one source"])
def test_threads_that_refresh_at_once_leave_every_table_right(tmp_path, nodes, engine):
    table = Table()
    source = table.source()
    made = [counted(source, tmp_path / str(i)) for i in range(nodes)]
    for node in made:
        node.refresh(engine=engine)

    def go(node: Any) -> None:
        for _i in range(4):
            table.rows.append(max(table.rows) + 1)
            node.refresh(engine=engine)

    assert at_once([lambda n=made[i % nodes]: go(n) for i in range(3)]) == []
    assert table.most == 1
    for node in made:
        node.refresh(engine=engine)
        assert stored(node) == len(table.rows)


@pytest.mark.parametrize("nodes", [1, 2], ids=["one node", "a node each over one source"])
def test_a_refresh_waits_while_another_has_read_the_source(tmp_path, nodes):
    """In a forced order: the first has read the old rows when the second starts, which
    without turns ends before the first goes on."""
    table = Table()
    source = table.source()
    made = [counted(source, tmp_path / str(i)) for i in range(nodes)]
    for node in made:
        node.refresh(engine="duckdb")
    read, has_read, second_ended = table.query, threading.Event(), threading.Event()
    overtaken: list[bool] = []

    def query(since: Any) -> pa.Table:
        rows = read(since)
        if not has_read.is_set():
            has_read.set()
            overtaken.append(second_ended.wait(2))
        return rows

    def second() -> None:
        assert has_read.wait(10)
        table.rows.append(5)
        try:
            made[-1].refresh(engine="duckdb")
        finally:
            second_ended.set()

    table.query = query  # type: ignore[method-assign]
    table.rows.append(4)
    assert at_once([lambda: made[0].refresh(engine="duckdb"), second]) == []
    assert overtaken == [False]
    assert stored(made[-1]) == 5
    for node in made:
        node.refresh(engine="duckdb")
        assert stored(node) == 5


def test_a_refresh_that_fails_beside_others_leaves_the_next_one_right(tmp_path):
    table = Table()
    node = counted(table.source(), tmp_path / "out")
    node.refresh(engine="duckdb")
    table.fails = {table.reads + n for n in (2, 5, 6)}

    def go() -> None:
        for _i in range(3):
            table.rows.append(max(table.rows) + 1)
            try:
                node.refresh(engine="duckdb")
            except OSError:
                failed.append(1)

    failed: list[int] = []
    assert at_once([go] * 3) == []
    assert len(failed) == 3
    node.refresh(engine="duckdb")
    assert stored(node) == len(table.rows)


def test_a_source_may_refresh_the_node_that_reads_it(tmp_path):
    """On the same thread that is no second turn, and it worked before."""
    table = Table()
    read, inner = table.query, []

    def query(since: Any) -> pa.Table:
        if len(inner) == 1:
            inner.append(None)
            inner.append(node.refresh(engine="duckdb"))
        return read(since)

    table.query = query  # type: ignore[method-assign]
    node = counted(table.source(), tmp_path / "out")
    node.refresh(engine="duckdb")
    table.rows.append(4)
    inner.append(None)
    node.refresh(engine="duckdb")
    assert len(inner) == 3 and stored(node) == 4


@pytest.mark.parametrize("fails", ["the inner refresh", "the source"])
@pytest.mark.parametrize("at", ["its versions", "its changes"])
def test_an_inner_refresh_that_would_wait_raises_and_the_outer_one_stops(tmp_path, at, fails):
    """The outer refresh leaves what it leaves where the source's function fails by itself
    (ruling 624), and doesn't run that function again. A `from_query` source is read before
    any node is refreshed, a source of your own that has versions at its node's place."""
    deltalake = pytest.importorskip("deltalake")
    from sverify.io import DeltaSource

    def put(name: str, k: int) -> None:
        deltalake.write_deltalake(str(tmp_path / name), pa.table({"k": [k]}, SCHEMA), mode="append")

    def delta(name: str) -> Any:
        return DeltaSource(str(tmp_path / name), name="t")

    put("a", 1)
    put("b", 1)
    queried, inner_rows = Table(), Table()
    queried.rows, inner_rows.rows = [1], [1]
    own = delta("b") if at == "its changes" else queried.source()
    inner = counted(inner_rows.source(), tmp_path / "inner")
    first = counted(delta("a"), tmp_path / "first")
    second = counted(own, tmp_path / "second")
    both = sv.group(first, second)
    both.refresh(engine="duckdb")
    inner.refresh(engine="duckdb")

    busy, leave, calls = threading.Event(), threading.Event(), []
    read_inner = inner_rows.query

    def held(since: Any) -> pa.Table:
        busy.set()
        assert leave.wait(30)
        return read_inner(since)

    def nested(read: Callable[..., Any]) -> Callable[..., Any]:
        def query(*args: Any, **kwargs: Any) -> Any:
            calls.append(None)
            if fails == "the source":
                raise OSError("the source is away")
            inner.refresh(engine="duckdb")
            return read(*args, **kwargs)

        return query

    def outer() -> None:
        try:
            assert busy.wait(30)
            with pytest.raises(expected) as raised:
                both.refresh(engine="duckdb")
            assert (stored(inner), len(calls)) == (1, 1)
            seen.append(str(raised.value))
        finally:
            leave.set()

    expected = OSError if fails == "the source" else ConcurrentWriteError
    seen: list[str] = []
    put("a", 2)
    put("b", 2)
    queried.rows.append(2)
    inner_rows.rows.append(2)
    inner_rows.query = held  # type: ignore[method-assign]
    if at == "its changes":
        own.changes, original = nested(own.changes), own.changes
    else:
        queried.query, original = nested(queried.query), queried.query  # type: ignore[method-assign]
    record = second.sink.contract()
    assert at_once([lambda: inner.refresh(engine="duckdb"), outer]) == []
    assert fails == "the source" or "inside another refresh" in seen[0]
    assert stored(first) == (2 if at == "its changes" else 1)
    assert stored(second) == 1 and second.sink.contract() == record
    assert stored(inner) == 2
    # With the other thread done, the next refresh brings all up to date.
    if fails == "the source":
        if at == "its changes":
            own.changes = original
        else:
            queried.query = original  # type: ignore[method-assign]
    both.refresh(engine="duckdb")
    assert [stored(n) for n in (first, second, inner)] == [2, 2, 2]


def test_turns_over_other_objects_run_at_once():
    both = threading.Barrier(2, timeout=30)
    assert at_once([lambda: alone([object()], both.wait, Stuck)] * 2) == []


def test_turns_that_share_objects_in_any_order_all_end():
    things, holder = [object() for _i in range(4)], [None] * 4

    def go(seed: int) -> None:
        rng = random.Random(seed)
        for _i in range(200):
            mine = rng.sample(range(4), rng.randint(1, 3))

            def turn(mine: list[int] = mine) -> None:
                assert all(holder[i] is None for i in mine)
                for i in mine:
                    holder[i] = seed  # type: ignore[call-overload]
                time.sleep(0)
                assert all(holder[i] == seed for i in mine)
                for i in mine:
                    holder[i] = None

            alone([things[i] for i in mine], turn, Stuck)

    assert at_once([lambda s=s: go(s) for s in range(8)]) == []
    assert not {id(t) for t in things} & _threads._TURNS.keys()


def test_a_turn_inside_another_raises_where_it_would_wait():
    """Each thread has one object and asks for the other's: waiting would never end."""
    a, b = object(), object()
    both = threading.Barrier(2, timeout=30)

    def go(mine: object, other: object) -> None:
        def outer() -> None:
            both.wait()
            try:
                with pytest.raises(Stuck):
                    alone([mine, other], lambda: None, Stuck)
            finally:
                both.wait()

        alone([mine], outer, Stuck)

    assert at_once([lambda: go(a, b), lambda: go(b, a)]) == []
    alone([a, b], lambda: None, Stuck)


def test_an_interrupt_leaves_no_turn_behind():
    a, b = object(), object()

    def twice() -> None:
        alone([a], lambda: alone([a, b], lambda: None, Stuck), Stuck)

    ours, nth = _threads.__file__, 0
    while interrupted(nth := nth + 1, twice, lambda code: code.co_filename == ours):
        assert at_once([lambda: alone([b, a], lambda: None, Stuck)]) == []
        assert getattr(_threads._MINE, "turns", ()) == ()  # unset before a first turn
    assert nth > 20


INTERRUPTED = """
import faulthandler, os, random, signal, sys, threading, time
from sverify import _threads

def interrupt(*_):
    raise KeyboardInterrupt

def claiming():
    return repr(_threads._CLAIMING).startswith("<locked")  # `RLock.locked` is new in 3.14

def watch():
    # A lock left behind is held for good. A busy machine stands still for a while only, so
    # looks are counted, not seconds: they stop too while the whole process does.
    seen, same = -1, 0
    while same < 30:
        same = same + 1 if seen == turns else 0
        seen = turns
        time.sleep(1)
    held = [k for k, turn in _threads._TURNS.items() if turn.locked()]
    print("no turn after", turns, "claiming:", claiming(), "held:", held)
    print("ids:", id(a), id(b), flush=True)
    faulthandler.dump_traceback()
    os._exit(3)

a, b, turns = object(), object(), 0
signal.signal(signal.SIGALRM, interrupt)
threading.Thread(target=watch, daemon=True).start()
waits = sys.argv[1] == "waiting"  # for another thread, whose turns count then

def other():
    global turns
    while True:
        turns += 1
        _threads.alone([a, b], lambda: time.sleep(0.001), Exception)

if waits:
    threading.Thread(target=other, daemon=True).start()
end = time.monotonic() + (4 if waits else 2)
while time.monotonic() < end:
    try:
        try:
            signal.setitimer(signal.ITIMER_REAL, random.uniform(5e-6, 6e-3 if waits else 6e-5))
            while True:
                turns += not waits
                inner = lambda: _threads.alone([a, b], lambda: None, Exception)
                _threads.alone([a], inner, Exception)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    except KeyboardInterrupt:
        pass
os._exit(claiming())
"""


@pytest.mark.skipif(not hasattr(signal, "setitimer"), reason="no interval timer here")
@pytest.mark.parametrize("which", ["free", "waiting"])
def test_signals_at_any_time_leave_no_turn_behind(which):
    """With real signals, which also arrive where a loop goes back: 3.13 kept the lock,
    and 3.14 where one arrived as it was taken.

    Without coverage: a signal in its tracer leaves its own lock held for good (#6445)."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("COVERAGE_PROCESS_")}
    ran = subprocess.run([sys.executable, "-c", INTERRUPTED, which], env=env, timeout=120)
    assert ran.returncode == 0  # what the script printed says where it stood still


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no fork here")
@pytest.mark.filterwarnings("ignore:.*multi-threaded.*:DeprecationWarning")
def test_a_forked_child_does_not_wait_for_the_parents_threads():
    thing, has, leave = object(), threading.Event(), threading.Event()

    def hold() -> None:
        has.set()
        leave.wait(60)

    thread = threading.Thread(target=lambda: alone([thing], hold, Stuck), daemon=True)
    thread.start()
    assert has.wait(30)
    child = os.fork()
    if child == 0:
        ends = threading.Thread(target=lambda: alone([thing], lambda: None, Stuck), daemon=True)
        ends.start()
        ends.join(10)
        os._exit(int(ends.is_alive()))
    code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
    leave.set()
    thread.join(30)
    assert code == 0


class Queue:
    """Turns over one object, by name in the order they ran, and one that holds it first."""

    def __init__(self) -> None:
        self.thing, self.ran, self.free = object(), [], threading.Event()
        self.threads: list[threading.Thread] = []
        self.start("first", self.free.wait)
        until(lambda: self.ran == ["first"])

    def turn(self, name: str, then: Callable[[], Any] = lambda: None) -> None:
        alone([self.thing], lambda: (self.ran.append(name), then()), Stuck)

    def start(self, name: str, then: Callable[[], Any] = lambda: None) -> None:
        self.threads.append(threading.Thread(target=self.turn, args=(name, then), daemon=True))
        self.threads[-1].start()

    def wait(self, name: str) -> None:
        """A further turn, once it is in the queue."""
        before = sum(t.locked() for t in list(_threads._WAITING))
        self.start(name)
        until(lambda: [t.locked() for t in list(_threads._WAITING)] == [True] * (before + 1))

    def end(self) -> list[str]:
        self.free.set()
        for t in self.threads:
            t.join(10)
        return self.ran


def until(true: Callable[[], bool]) -> None:
    end = time.monotonic() + 10
    while not true():
        assert time.monotonic() < end
        time.sleep(0.001)


def test_turns_come_in_the_order_they_were_asked_for():
    """#6479: a thread that looked at the right moment went first, so others starved."""
    queue, names = Queue(), [str(i) for i in range(6)]
    for name in names:
        queue.wait(name)
    assert queue.end() == ["first", *names]
    assert not _threads._WAITING


def test_an_interrupted_wait_gives_up_its_place(monkeypatch):
    queue, sleep, me = Queue(), time.sleep, threading.get_ident()

    def interrupt(seconds: float) -> None:
        if threading.get_ident() == me:
            raise KeyboardInterrupt
        sleep(seconds)

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(_threads.time, "sleep", interrupt)
        queue.turn("interrupted")
    queue.wait("next")
    assert queue.end() == ["first", "next"]
    assert not _threads._WAITING


def test_a_turn_inside_another_does_not_queue():
    """It can't wait, since its outer turn may hold what the one before it needs."""
    a, b, ran = object(), object(), []

    def outer() -> None:
        waits = threading.Thread(target=lambda: alone([a, b], lambda: ran.append("both"), Stuck))
        waits.start()
        until(lambda: len(_threads._WAITING) == 1)
        alone([b], lambda: ran.append("inner"), Stuck)  # nobody has `b`, though one waits for it
        threads.append(waits)

    threads: list[threading.Thread] = []
    alone([a], outer, Stuck)
    threads[0].join(10)
    assert ran == ["inner", "both"]


def test_a_turn_may_wait_for_a_thread_of_its_own():
    """Another thread waits for `a` and `b`. A turn over `a` then needs `b` on a thread that
    it waits for: that one goes by."""
    a, b, ran = object(), object(), []

    def go(name: str, over: list[object]) -> threading.Thread:
        fn = partial(alone, over, lambda: ran.append(name), Stuck)
        thread = threading.Thread(target=fn, daemon=True)
        thread.start()
        return thread

    def outer() -> threading.Thread:
        both = go("both", [a, b])
        until(lambda: len(_threads._WAITING) == 1)
        go("helper", [b]).join(10)
        ran.append("outer")
        return both

    alone([a], outer, Stuck).join(10)
    assert ran == ["helper", "outer", "both"]


def test_a_turn_in_the_queue_goes_by_once_the_one_before_it_has_to_wait():
    """`both` could start, so the next one waits for it. Then a turn inside another takes
    `a` before it, and waits for that next one."""
    a, b, c, ran = object(), object(), object(), []
    both, needs = threading.Lock(), {id(a), id(b)}

    def outer() -> None:
        helper = threading.Thread(target=alone, args=([b], lambda: ran.append(1), Stuck))
        helper.daemon = True
        helper.start()
        until(lambda: len(_threads._WAITING) == 2)
        time.sleep(0.05)
        assert ran == []
        alone([a], lambda: helper.join(10), Stuck)
        assert ran == [1]

    with both:
        _threads._WAITING[both] = needs
        alone([c], outer, Stuck)
        assert _threads._claim(needs, both, True)
    alone([a, b], lambda: None, Stuck)
    assert not _threads._WAITING
