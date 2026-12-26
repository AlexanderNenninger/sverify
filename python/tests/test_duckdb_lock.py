"""The process's DuckDB database (`sverify_duckdb.database`): a resident's weakref
finalizer queues it to be dropped (`forget`), and the garbage collector may
run it while this thread holds the module's lock, inside `cursor` or
`collect`. That deadlocked the process (tests hung in `cursor`)."""

import contextlib
import sys
import threading

from sverify_duckdb import database


def run(fn) -> bool:
    """Whether `fn` returns within ten seconds."""
    t = threading.Thread(target=fn, daemon=True)
    t.start()
    t.join(10)
    return not t.is_alive()


def test_forget_while_the_lock_is_held():
    def finalizer_inside_cursor():
        with database._LOCK:  # as in `cursor`, when the collector runs
            database.forget("sverify_gone", "TABLE")

    assert run(finalizer_inside_cursor)
    assert ("sverify_gone", "TABLE") in database._GONE
    database.collect(database.cursor())
    assert ("sverify_gone", "TABLE") not in database._GONE


def test_each_owner_keeps_its_own_cursor_until_reset():
    """`shared_cursor` (#3396, R3): an owner gets the same cursor across calls,
    another owner a cursor of its own, and `reset` drops them all."""
    with database.shared_cursor("test.a") as a:
        a.execute("SET threads = 3")
    with database.shared_cursor("test.a") as again, database.shared_cursor("test.b") as b:
        assert again is a and b is not a
        assert again.execute("SELECT current_setting('threads')").fetchone() == (3,)
    database.reset()
    with database.shared_cursor("test.a") as after:
        assert after is not a


def test_an_interrupt_between_a_view_and_its_clean_up_leaves_no_name_behind():
    """#6114: Ctrl-C while DuckDB creates a block's temporary view is raised
    before the block registers its clean-up. The next call on that owner's
    cursor then met `View with name "z" already exists`, until the process
    restarted. A block that ends with an exception gives its cursor up."""
    import pyarrow as pa
    import pytest

    from sverify_duckdb.weighted import _sql

    table = pa.table({"a": [1, 2]})
    with pytest.raises(KeyboardInterrupt), database.shared_cursor("sverify_duckdb.weighted") as db:
        db.execute("CREATE TEMP VIEW z AS SELECT 1 AS a")  # the clean-up never ran
        raise KeyboardInterrupt
    assert _sql("SELECT a FROM z", z=table).column("a").to_pylist() == [1, 2]
    with database.shared_cursor("sverify_duckdb.weighted") as db:
        assert db.execute(
            "SELECT count(*) FROM duckdb_views() WHERE view_name = 'z'"
        ).fetchall() == [(0,)]


def test_another_owner_keeps_its_cursor_when_one_block_fails():
    import pytest

    with database.shared_cursor("test.keep") as keep:
        keep.execute("SET threads = 3")
    with pytest.raises(RuntimeError), database.shared_cursor("test.failing"):
        raise RuntimeError("a plan failed")
    with database.shared_cursor("test.keep") as again:
        assert again is keep
    with database.shared_cursor("test.failing") as fresh:
        fresh.execute("SELECT 1")


def test_an_interrupted_block_leaves_nobody_waiting():
    """#6184: Ctrl-C inside contextlib left the block's generator suspended
    with the owner's lock, for as long as the exception was held. A clean-up
    that used the same cursor then waited for itself. Interrupted here at each
    step of contextlib and of `shared_cursor`."""

    def block() -> None:
        with database.shared_cursor("test.stopped") as db:
            db.execute("CREATE TEMP VIEW left_over AS SELECT 1 AS a")
            db.execute("DROP VIEW left_over")

    codes = (contextlib.__file__, database.__file__)
    names = ("__enter__", "__exit__", "shared_cursor")
    nth, stopped, free = 0, True, []

    def clean_up() -> None:
        with database.shared_cursor("test.stopped") as db:
            db.execute("CREATE TEMP VIEW left_over AS SELECT 2 AS a")
            free.append(db.execute("SELECT a FROM left_over").fetchall())
            db.execute("DROP VIEW left_over")

    while stopped:
        nth += 1
        steps, stopped = 0, False

        def trace(frame, event, arg):
            nonlocal steps
            if frame.f_code.co_filename not in codes or frame.f_code.co_name not in names:
                return None
            frame.f_trace_opcodes = True
            if event == "opcode":
                steps += 1
                if steps == nth:  # noqa: B023 - called within this turn of the loop
                    raise KeyboardInterrupt
            return trace

        before = sys.gettrace()
        sys._getframe().f_trace_opcodes = True  # Python 3.12 steps only where asked before
        sys.settrace(trace)
        try:
            block()
        except KeyboardInterrupt:
            stopped = True
            sys.settrace(before)
            # The exception is held here, as in a refresh's own clean-up.
            assert run(clean_up), nth
        finally:
            sys.settrace(before)
    assert nth > 50 and free == [[(2,)]] * (nth - 1)
    assert not database._USED


def test_a_cursor_in_use_is_nobody_elses():
    """Two threads, or a block within a block, each have a cursor of their own,
    and both are kept for the next calls."""
    with database.shared_cursor("test.two") as a, database.shared_cursor("test.two") as b:
        assert b is not a
        a.execute("CREATE TEMP TABLE t AS SELECT 1 AS a")
        b.execute("CREATE TEMP TABLE t AS SELECT 2 AS a")
        assert a.execute("SELECT a FROM t").fetchall() == [(1,)]
    with database.shared_cursor("test.two") as c, database.shared_cursor("test.two") as d:
        assert {c, d} == {a, b}


def test_reset_during_a_block_drops_its_cursor_too():
    with database.shared_cursor("test.reset") as a:
        database.reset()
    with database.shared_cursor("test.reset") as b:
        assert b is not a and b.execute("SELECT 1").fetchall() == [(1,)]
