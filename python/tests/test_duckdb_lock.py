"""The process's DuckDB database (`sverify_duckdb.database`): a resident's weakref
finalizer queues it to be dropped (`forget`), and the garbage collector may
run it while this thread holds the module's lock, inside `cursor` or
`collect`. That deadlocked the process (tests hung in `cursor`)."""

import contextlib
import threading

import pytest

from _interrupts import interrupted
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
    place of contextlib and of `shared_cursor`."""

    def block() -> None:
        with database.shared_cursor("test.stopped") as db:
            db.execute("CREATE TEMP VIEW left_over AS SELECT 1 AS a")
            db.execute("DROP VIEW left_over")

    codes = (contextlib.__file__, database.__file__)
    names = ("__enter__", "__exit__", "shared_cursor")
    free: list[list[tuple[int]]] = []

    def clean_up() -> None:
        with database.shared_cursor("test.stopped") as db:
            db.execute("CREATE TEMP VIEW left_over AS SELECT 2 AS a")
            free.append(db.execute("SELECT a FROM left_over").fetchall())
            db.execute("DROP VIEW left_over")

    def block_then_clean_up() -> None:
        try:
            block()
        except KeyboardInterrupt:
            # The exception is held here, as in a refresh's own clean-up.
            assert run(clean_up)
            raise

    nth = 1
    while interrupted(
        nth, block_then_clean_up, lambda c: c.co_filename in codes and c.co_name in names
    ):
        nth += 1
    assert nth > 10 and free == [[(2,)]] * (nth - 1)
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


def test_the_check_before_a_write_reads_its_rows_beside_another_thread(monkeypatch):
    """The rows are registered on one cursor, and read on it: where another thread had it
    by then, the check found no table, and the Delta sink wrote without it."""
    import pyarrow as pa

    from sverify_duckdb import sink

    others, taken = [], sink._cursor

    def another_thread_is_first():
        other = taken()
        other.__enter__()
        others.append(other)
        return taken()

    with taken():  # one is there to be taken
        pass
    monkeypatch.setattr(sink, "_cursor", another_thread_is_first)
    try:
        rows = pa.table({"a": [1, -1, 2]})
        assert sink.breaking_rows(rows, {"positive": "a > 0"}) == {"positive": 1}
    finally:
        for other in others:
            other.__exit__(None, None, None)


def test_a_cursor_is_made_under_the_lock(monkeypatch):
    """So that a fork meanwhile gives the child a database of its own (`_forked`)."""
    free = []

    class Made:
        def cursor(self):
            return self

        def execute(self, sql):
            def try_it():
                free.append(database._LOCK.acquire(blocking=False))

            assert run(try_it)

    monkeypatch.setattr(database, "_DB", Made())
    monkeypatch.setattr(database, "_LIMIT", database._limit())
    database.cursor()
    assert free == [False]


def test_an_interrupt_in_a_store_update_leaves_the_state_whole_and_the_store_usable():
    """Ctrl-C at each place of `DuckDBStore.apply`, also between its BEGIN and the
    block that rolls back: the state holds the rows it had or the rows of the whole update
    (one transaction), and the next update on the store runs, where a transaction left open
    on a cursor would refuse it."""
    import pyarrow as pa

    import sverify_duckdb
    from sverify._meta import WEIGHT

    before = [(1, 1), (2, 1)]
    after = [(1, 5), (2, 1)]
    change = pa.table({"a": [1], WEIGHT: [1]})
    merged = pa.table({"a": [1], WEIGHT: [5]})

    def state(store, z) -> list[tuple[int, int]]:
        with database.shared_cursor("test.read") as db:
            return db.execute(f"SELECT a, {WEIGHT} FROM {z.ref} ORDER BY a").fetchall()

    codes = (contextlib.__file__, database.__file__, sverify_duckdb.__file__)
    names = ("__enter__", "__exit__", "shared_cursor", "apply")

    def wanted(c) -> bool:
        return c.co_filename in codes and c.co_name in names

    def stopped_at(nth: int) -> bool:
        store = sverify_duckdb.DuckDBStore()
        z = store._sql(f"SELECT * FROM (VALUES (1, 1), (2, 1)) t(a, {WEIGHT})")
        if not interrupted(nth, lambda: store.apply([(z, change, merged)]), wanted):
            return False
        assert state(store, z) in (before, after), nth
        store.apply([(z, change, merged)])  # the next update is not refused
        assert state(store, z) == after, nth
        return True

    nth = 1
    while stopped_at(nth):
        nth += 1
    assert nth > 5


@pytest.mark.parametrize("statement", ["DELETE", "INSERT"])
@pytest.mark.parametrize("how", ["fails", "interrupted"])
def test_a_failed_store_update_raises_its_own_error(monkeypatch, statement, how):
    """#6407: it raised "Current transaction is aborted" instead, from the clean-up."""
    import duckdb
    import pyarrow as pa

    import sverify_duckdb
    from sverify._meta import WEIGHT

    slow = "(SELECT sum(range % 7) FROM range(1000000000000)) > 0"
    extra, said = {
        "fails": ("error('the real cause')", "the real cause"),
        "interrupted": (slow, "Interrupted"),
    }[how]

    class Cursor:
        def __init__(self, db):
            self._db = db

        def __getattr__(self, name):
            return getattr(self._db, name)

        def execute(self, sql):
            if sql.startswith(statement):
                sql += f" {'AND' if statement == 'DELETE' else 'WHERE'} {extra}"
                if how == "interrupted":
                    threading.Timer(0.3, self._db.interrupt).start()
            return self._db.execute(sql)

    real = database.shared_cursor

    @contextlib.contextmanager
    def shared(*a, **k):
        with real(*a, **k) as db:
            yield Cursor(db)

    def rows() -> list[tuple[int, int]]:
        with real("test.read") as db:
            return db.execute(f"SELECT a, {WEIGHT} FROM {z.ref} ORDER BY a").fetchall()

    store = sverify_duckdb.DuckDBStore()
    z = store._sql(f"SELECT * FROM (VALUES (1, 1), (2, 1)) t(a, {WEIGHT})")
    update = (z, pa.table({"a": [1], WEIGHT: [1]}), pa.table({"a": [1], WEIGHT: [5]}))
    with monkeypatch.context() as m:
        m.setattr(database, "shared_cursor", shared)
        with pytest.raises(duckdb.Error, match=said):
            store.apply([update])
    assert rows() == [(1, 1), (2, 1)]
    store.apply([update])  # the names that the failed one registered are gone
    assert rows() == [(1, 5), (2, 1)]
