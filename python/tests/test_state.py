"""Views' state kept by a store and added up by a checked plan (#173).

The merge plan (`sverify._state.Merger`) must group rows as the model
compares them on every engine: these tests run it on each engine and compare
with DuckDB's `consolidated` (`sverify_duckdb.weighted`), the grouping it replaces. Then views on
DuckDB keep their state in DuckDB, views on other engines in Arrow, and both
give the rows a recomputation gives."""

import gc
from datetime import datetime
from decimal import Decimal

import pyarrow as pa
import pyarrow.compute as pc
import pytest

import sverify as sv
from _arrow_store import ArrowStore
from _engines import PROFILED
from _zero import one_zero
from sverify._parts import PartsState
from sverify._state import Merger, arrow_of
from sverify._weighted import WEIGHT, negated
from sverify.engine import put_table, run_plan
from sverify.incremental import Pipeline
from sverify.io import Changes
from sverify.testing import installed_engines
from sverify_duckdb import DuckDBStore, database
from sverify_duckdb.database import Resident
from sverify_duckdb.weighted import consolidated

NAN = float("nan")


def weighted_table(columns: dict, weights: list[int]) -> pa.Table:
    return pa.table({**columns, WEIGHT: pa.array(weights, pa.int64())})


CASES = {
    "doubles": weighted_table(
        {"x": [0.0, -0.0, NAN, NAN, None, None, 1.5, 1.5]}, [1, 1, 1, -1, 2, -1, 3, -3]
    ),
    "lists": weighted_table({"x": [[1, 2], [1, 2], None, [None], []]}, [1, 1, 1, 1, -1]),
    "mixed": weighted_table(
        {
            "s": ["a", "a", None, "b", "b"],
            "i": [1, 1, None, 2, 2],
            "d": [Decimal("1.50")] * 5,
            "t": [datetime(2024, 1, 1)] * 5,
        },
        [1, -1, 1, 4, 1],
    ),
    "empty": weighted_table({"x": pa.array([], pa.int64())}, []),
}


def same(got: pa.Table, want: pa.Table) -> bool:
    """The same weighted table, as the model compares rows."""
    return consolidated(got.cast(want.schema), negated(want)).num_rows == 0


@pytest.mark.parametrize("case", CASES)
def test_the_merge_plan_groups_as_the_model_on_every_engine(case):
    z = CASES[case]
    a, b = z.slice(0, z.num_rows // 2), z.slice(z.num_rows // 2)
    con = sv.connect()
    merge = Merger(con, z.schema, DuckDBStore())
    want = consolidated(a, b)
    plan = merge.plan()
    assert merge.refused is None and plan is not None
    assert same(merge(a, b), want)
    kept = merge(a, b, keep=True)
    assert isinstance(kept, Resident) and same(kept.to_arrow(), want)
    # The same plan on the other engines.
    put_table(con, "$merge_a", a)
    put_table(con, "$merge_b", b)
    for engine in installed_engines():
        try:
            out = run_plan(con, plan, engine)
        except ValueError as e:
            # An engine may refuse a type (Polars: decimals), never differ.
            assert type(e).__name__ == "Unsupported", e
            continue
        assert same(out.rename_columns(z.schema.names), want), engine


def test_a_refused_merge_plan_adds_up_in_arrow():
    """Struct columns have no SQL form on DuckDB yet (#94)."""
    z = weighted_table({"p": [{"a": 1}, {"a": 1}, {"a": 2}]}, [1, 1, -1])
    merge = Merger(sv.connect(), z.schema, DuckDBStore())
    assert same(merge(z), consolidated(z))
    assert merge.refused is not None


def test_a_store_that_refuses_the_merge_plan_adds_up_in_arrow(monkeypatch):
    """#6024: only the SQL writer's own subclass of the error a plugin raises counted."""

    def refuse(*_a, **_k):
        raise sv.errors.UnsupportedError("can't group this column")

    monkeypatch.setattr(DuckDBStore, "merge", refuse)
    z = weighted_table({"x": [1, 1, 2]}, [1, 1, -1])
    merge = Merger(sv.connect(), z.schema, DuckDBStore())
    with pytest.warns(sv.errors.SverifyWarning, match="driver's memory"):
        assert same(merge(z), consolidated(z))
    assert merge.refused == "UnsupportedError: can't group this column"


def test_a_merge_of_an_opaque_column_names_it_once_in_the_driver():
    """Ruling 438: D67 refuses an opaque column as a grouping key, so no plan
    is written (no checker call) and the states are added up in Arrow, said
    once, naming the column and its type."""
    z = weighted_table({"b": [b"x", b"x", b"\x00"]}, [1, 1, -1])
    merge = Merger(sv.connect(), z.schema, DuckDBStore(), "view `v`")
    with pytest.warns(sv.errors.SverifyWarning, match="driver's memory") as caught:
        assert same(merge(z), consolidated(z))
        merge(z)
    assert len(caught) == 1
    assert merge.refused is not None and "column `b` (binary)" in merge.refused


def test_no_state_a_spark_cluster_keeps_is_added_up_in_the_driver():
    """Ruling 438, C4: a session whose master is not local (a cluster) keeps
    the state off the driver, so a view with no merge plan is refused before
    any row is read, naming the view, the column and the exits."""
    from types import SimpleNamespace

    from sverify._parts import Lazy
    from sverify.errors import UnsupportedError

    store = pytest.importorskip("sverify_spark.store")

    class Unread:
        def __getattr__(self, name):
            raise AssertionError(f"the state was read ({name})")

    cluster = SimpleNamespace(sparkContext=SimpleNamespace(master="spark://h:7077"))
    z = weighted_table({"b": [b"x"]}, [1])
    state = Lazy(Unread(), z.schema, store.SparkBackend(cluster))
    merge = Merger(sv.connect(), z.schema, DuckDBStore(), "view `v`")
    with pytest.raises(UnsupportedError, match="view `v`.*column `b` \\(binary\\).*local session"):
        merge(state)


def test_rows_a_spark_cluster_would_keep_are_refused_before_the_first_state(monkeypatch):
    """#4321, ruling 438 C4: a resumed record's rows are Arrow, so the merge
    that makes the view's first state reads no engine's state; the state it
    keeps is the cluster's all the same, and is refused here, not on the next
    refresh. A merge that keeps nothing (a change) is not."""
    from types import SimpleNamespace

    from sverify.errors import UnsupportedError

    store = pytest.importorskip("sverify_spark.store")
    cluster = SimpleNamespace(sparkContext=SimpleNamespace(master="spark://h:7077"))
    monkeypatch.setattr(
        store.SparkStore, "default_backend", lambda self: store.SparkBackend(cluster)
    )
    z = weighted_table({"b": [b"x"]}, [1])
    merge = Merger(sv.connect(), z.schema, store.SparkStore(), "view `v`")
    merge.plan = lambda: None
    with pytest.raises(UnsupportedError, match="view `v`.*local session"):
        merge(z, keep=True)
    with pytest.warns(sv.errors.SverifyWarning, match="driver's memory"):
        assert same(merge(z), consolidated(z))


def test_duckdb_leaves_out_keyed_rows_in_duckdb():
    """#4321: the rows of a DuckDB state whose columns equal no key, NULLs
    equal, stay in DuckDB (a MIN view's delete from a sealed input) and are
    the rows the Arrow default gives."""
    from sverify.engines import Store
    from sverify_duckdb import Resident

    store = DuckDBStore()
    z = weighted_table({"k": [1, 2, 3, None], "v": [10, None, 30, 40]}, [1, 2, 1, 1])
    held = store.keep_table(z)
    keys = pa.table({"k": [2, None], "v": pa.array([None, 40], pa.int64())})
    got = store.without_keys(held, ["k", "v"], keys)
    assert isinstance(got, Resident)
    want = Store.without_keys(store, held, ["k", "v"], keys)
    assert same(arrow_of(got), want)
    assert sorted(arrow_of(got).column("k").to_pylist()) == [1, 3]


def test_a_lazy_state_reads_as_arrow():
    """#4321: a run's result the engine has not computed (`Lazy`) reads as
    Arrow, as a retention view's snapshot fallback reads the negated state."""
    pl = pytest.importorskip("polars")
    pytest.importorskip("sverify_polars")
    from sverify_polars.store import lazy_plan

    z = weighted_table({"a": [1, 2]}, [1, -1])
    assert lazy_plan(pl.from_arrow(z).lazy()).to_arrow().equals(z)


def test_a_refused_merge_adds_up_a_lazy_state_in_arrow():
    """A run's result the engine has not computed (`Lazy`) is computed by its
    own backend before the Arrow fallback adds it up (#3684)."""
    pl = pytest.importorskip("polars")
    pytest.importorskip("sverify_polars")
    from sverify_polars.store import lazy_plan

    z = weighted_table({"p": [{"a": 1}, {"a": 1}, {"a": 2}]}, [1, 1, -1])
    merge = Merger(sv.connect(), z.schema, DuckDBStore())
    assert same(merge(lazy_plan(pl.from_arrow(z).lazy())), consolidated(z))
    assert merge.refused is not None


def test_stores_negate_and_expand_alike():
    z = CASES["mixed"]
    duck = DuckDBStore()
    kept = duck.keep_table(z)
    for got, want in [
        (duck.negated(kept), ArrowStore().negated(z)),
        (
            duck.weighted(duck.keep_table(z.drop_columns([WEIGHT])), 3),
            ArrowStore().weighted(z.drop_columns([WEIGHT]), 3),
        ),
    ]:
        assert same(arrow_of(got), want)
    positive = z.filter(pc.call_function("greater", [z.column(WEIGHT), 0]))
    expanded = arrow_of(duck.expanded(duck.keep_table(positive)))
    assert expanded.num_rows == 1 + 1 + 4 + 1
    assert duck.has_negative(kept) and not duck.has_negative(duck.keep_table(positive))


def orders(n=0):
    return [(i, f"c{i % 3}", float(i % 4) if i % 5 else NAN) for i in range(n, n + 10)]


def pipeline(engine):
    con = sv.connect(engine if engine in installed_engines() else None)
    schema = pa.schema([("id", pa.int64()), ("c", pa.string()), ("x", pa.float64())])
    put_table(
        con,
        "o",
        pa.Table.from_pylist([dict(zip(schema.names, r, strict=True)) for r in orders()], schema),
    )
    pipe = Pipeline(con, engine)
    o = con.table("o")
    big = pipe.view("big", o.filter(o.x >= 1.0).select(o.c, o.x))
    by_c = pipe.view("by_c", big.table.group_by("c").aggregate(n=big.table.c.count()))
    small = pipe.view("small", o.filter(o.x < 1.0).select(o.id, o.x))
    return pipe, [big, by_c, small]


@pytest.mark.parametrize("engine", PROFILED)
def test_views_keep_their_state_where_their_engine_reads_it(engine):
    pipe, views = pipeline(engine)
    held: type = pa.Table
    if engine == "duckdb":
        held = Resident
    elif engine in ("polars", "spark"):
        held = PartsState
    for step in range(3):
        deletes = orders()[2 * step : 2 * step + 2]
        pipe.apply({"o": Changes(inserts=orders(100 + 10 * step), deletes=deletes)})
        for v in views:
            assert isinstance(v.state, held)
            assert one_zero(v.rows()) == one_zero(v.recompute())


#: The refresh code that may read a piece of state into Arrow: the state's rows of
#: the groups a change touches, which the change bounds (`with_keys`).
ANSWER_SITES = {"_linear_change"}


@pytest.mark.parametrize("engine", PROFILED)
def test_a_refresh_does_not_read_a_views_state_into_the_driver(engine, monkeypatch):
    """The state stays in its engine (#1329): during a refresh nothing reads a
    handle into Arrow except the answer sites above."""
    import inspect

    classes: list[type] = [Resident]
    if engine in ("polars", "spark"):
        classes = [PartsState]
    pipe, _ = pipeline(engine)

    def poisoned(cls):
        read = cls.to_arrow

        def to_arrow(self):
            caller = [f.function for f in inspect.stack()[1:6]]
            assert ANSWER_SITES & set(caller), f"state read into Arrow by {caller}"
            return read(self)

        return to_arrow

    for cls in classes:
        monkeypatch.setattr(cls, "to_arrow", poisoned(cls))
    for step in range(2):
        deletes = orders()[2 * step : 2 * step + 2]
        pipe.apply({"o": Changes(inserts=orders(100 + 10 * step), deletes=deletes)})


def resident_names(db) -> set[str]:
    sql = "SELECT table_name FROM duckdb_tables() UNION ALL SELECT view_name FROM duckdb_views()"
    return {r[0] for r in db.sql(sql).fetchall() if r[0].startswith("__sverify_resident")}


def held(pipe) -> set[str]:
    """Each view's state and the DuckDB view of its rows."""
    tables = [v.state for v in pipe.views.values()] + [pipe.con.get(n) for n in pipe.views]
    return {r.name for r in tables if isinstance(r, Resident)}


def test_states_change_in_place_and_old_views_are_dropped():
    pipe, _ = pipeline("duckdb")
    db = database.cursor()
    views = list(pipe.views.values())
    # A view with no delta rules is recomputed on the new tables, so the
    # views it reads are merged in full; every other view changes in place.
    recomputed = [v for v in views if v.fallback is not None]
    read_new = {t for v in recomputed for t in v.tables}
    in_place = [v for v in views if v.name not in read_new]
    assert in_place, "the pipeline has a view that changes in place"

    def states():
        return {v.state.name for v in in_place if isinstance(v.state, Resident)}

    before = states()
    first = held(pipe)
    assert len(before) == len(in_place) and first <= resident_names(db)
    for step in range(5):
        pipe.apply({"o": Changes(inserts=orders(100 + 10 * step))})
    gc.collect()
    database.collect(db)
    now = resident_names(db)
    # The same state tables, updated in place; the views of their rows are new.
    assert states() == before
    assert held(pipe) <= now
    assert not (first - before) & now


def tricky_pipeline(engine):
    con = sv.connect(engine)
    schema = pa.schema([("k", pa.int64()), ("x", pa.float64()), ("tags", pa.list_(pa.int64()))])
    rows = [(1, NAN, [1]), (1, NAN, [1]), (2, -0.0, None), (3, None, []), (3, None, [])]
    put_table(
        con,
        "t",
        pa.Table.from_pylist([dict(zip(schema.names, r, strict=True)) for r in rows], schema),
    )
    pipe = Pipeline(con)
    t = con.table("t")
    v = pipe.view("v", t.select(t.x, t.tags))
    return pipe, v


BATCHES = [
    Changes(inserts=[(4, NAN, [1]), (5, 0.0, None)], deletes=[(1, NAN, [1])]),
    Changes(deletes=[(3, None, []), (2, -0.0, None)]),
    Changes(inserts=[(6, None, [])], deletes=[(1, NAN, [1]), (4, NAN, [1])]),
]


def test_in_place_merges_match_recomputation_and_the_arrow_store():
    duck, v = tricky_pipeline("duckdb")
    arrow, w = tricky_pipeline("polars")
    for batch in BATCHES:
        duck.apply({"t": batch})
        arrow.apply({"t": batch})
        assert isinstance(v.state, Resident)
        assert one_zero(v.rows()) == one_zero(v.recompute()) == one_zero(w.rows())
    # The state holds each row once, with its weight.
    rows = [tuple(r[c] for c in ("x", "tags")) for r in v.state.to_arrow().to_pylist()]
    assert len({repr(r) for r in rows}) == len(rows)


def test_a_sink_writes_the_changes_it_missed():
    """A sink that skips a refresh writes the sum of the view's changes since
    the state it wrote."""
    from sverify.io import Sink

    class Recording(Sink):
        def __init__(self):
            super().__init__("rec")
            self.changes = []

        def write(self, change):
            self.changes.append(None if change.replace else change.change)

    pipe, v = tricky_pipeline("duckdb")
    sink = Recording()
    sink._attach(v)
    pipe.versions["t"] = 0  # a sink records the source versions it wrote
    sink._commit()
    pipe.apply({"t": BATCHES[0]})
    pipe.apply({"t": BATCHES[1]})
    assert v.serial == 2
    # A new epoch over the record the first write left; a sink without a
    # record would replace its rows instead (#3751).
    pipe.versions["t"] = 2
    sink._commit()
    first, total = sink.changes
    assert first is None  # the first write replaces
    want = consolidated(
        *[
            pa.Table.from_pylist(
                [{"x": r[1], "tags": r[2], WEIGHT: s} for r in rows],
                schema=total.schema,
            )
            for rows, s in [
                (BATCHES[0].inserts, 1),
                (BATCHES[0].deletes, -1),
                (BATCHES[1].inserts, 1),
                (BATCHES[1].deletes, -1),
            ]
            if rows
        ]
    )
    assert same(total, want)
