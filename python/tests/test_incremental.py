"""Differential tests: an incrementally maintained view must always equal the
view recomputed from scratch, across random batches of inserts and deletes, on
every engine.

Keys of other types (doubles with both zeros and NaN, decimals, dates, NULLs) are
drawn in `test_incremental_keys.py`.

These drive `IncrementalView` and `Pipeline` directly: they test the delta
rules on any batch, and the guards of a pipeline of several views, which a
node (one view per stage, fed by its sources) does not reach. What users see
of both is tested through nodes in `test_nodes.py`."""

from datetime import datetime

import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from _pipelines import connect_with, doubled, paid, random_batch
from sverify._refresh_checks import unequal
from sverify.engine import connect
from sverify.engines import ENGINES
from sverify.errors import NotIncrementalError
from sverify.incremental import IncrementalView, Pipeline, arrow_rows
from sverify.io import Changes, Snapshot, SourceBatch
from sverify_dev.examples import PIPELINES, UNSUPPORTED

# Plain SQL goes through the same route as Ibis ;
# one query keeps that entry point covered.
SQL_QUERY = "select o.id, c.city from orders o, customers c where o.amount > 20"

names = st.sampled_from(["ada", "bob", "cy", None])
orders_row = st.tuples(st.integers(0, 5), names, st.one_of(st.none(), st.integers(0, 40)))
customers_row = st.tuples(names, st.sampled_from(["Paris", "Rome", None]))


def run_differential(data, make_view):
    con = connect_with(
        data.draw(st.lists(orders_row, max_size=6)), data.draw(st.lists(customers_row, max_size=4))
    )
    view = make_view(con)
    assert unequal(view.rows(), view.recompute()) == ({}, {})
    for _ in range(data.draw(st.integers(1, 4))):
        changes = {
            t: data.draw(random_batch(con, t, orders_row if t == "orders" else customers_row))
            for t in view.tables
        }
        view.apply(changes)
        assert unequal(view.rows(), view.recompute()) == ({}, {})


SETTINGS = settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])


@pytest.mark.slow
@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("name", PIPELINES)
@SETTINGS
@given(data=st.data())
def test_ibis_view_matches_recompute(name, engine, data):
    run_differential(data, lambda con: IncrementalView(con, PIPELINES[name], "v", engine))


@pytest.mark.parametrize("engine", ENGINES)
@SETTINGS
@given(data=st.data())
def test_sql_view_matches_recompute(engine, data):
    run_differential(data, lambda con: IncrementalView(con, SQL_QUERY, "v", engine))


def test_left_join_is_rejected():
    con = connect_with([], [])
    with pytest.raises(NotIncrementalError):
        IncrementalView(con, UNSUPPORTED["left_join"], "v")


def test_aggregate_is_rejected():
    con = connect_with([], [])
    with pytest.raises(NotIncrementalError):
        IncrementalView(con, UNSUPPORTED["aggregate"], "v")


@pytest.mark.parametrize("engine", ENGINES)
def test_count_and_sum_per_group_are_maintained(engine):
    con = connect_with([(1, "ada", 30), (2, "ada", None), (3, "bob", 5)], [])
    orders = con.table("orders")
    query = orders.group_by("customer").aggregate(total=orders.amount.sum(), n=orders.count())
    view = IncrementalView(con, query, "v", engine)
    assert view.strategy == "state per group"
    view.apply({"orders": Changes(inserts=[(4, "cy", 7)], deletes=[(1, "ada", 30)])})
    assert view.rows() == view.recompute() == [("ada", None, 1), ("bob", 5, 1), ("cy", 7, 1)]


@pytest.mark.parametrize("name", ["orders", "other"])
def test_a_view_named_like_a_table_is_rejected(name):
    """Also like one that it doesn't read (#5696, G35)."""
    con = connect_with([(1, "ada", 30), (2, "bob", 5)], [])
    con.put("other", pa.table({"x": [None]}, pa.schema([("x", pa.int64())])))
    held = con.rows(name)
    with pytest.raises(ValueError, match=f"already has a table '{name}'"):
        IncrementalView(con, PIPELINES["filter_project"], name)
    assert con.rows(name) == held


class Feed:
    """A versioned source that isn't a `sverify.io.Source`: the pipeline keeps its rows."""

    def __init__(self, name, table):
        self.name, self.table, self.log = name, table, []
        self.schema = table.schema

    def latest(self):
        return len(self.log)

    def snapshot(self, version=None):
        return Snapshot(version=self.latest(), table=self.table, facts=[])

    def add(self, rows):
        self.log.append(rows)
        self.table = pa.concat_tables([self.table, rows])

    def changes(self, since, until=None):
        until = self.latest() if until is None else until
        if since == until:
            return SourceBatch.unchanged(since)
        new = pa.concat_tables(self.log[since:until])
        return SourceBatch.from_changes(since, until, inserts=new, assumes="the test")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_table_read_between_two_batches_goes_on(engine):
    """#5699, G11: `con.rows` left a copy of the source's rows in the connection. The next
    batches went into the store alone, and a join read the copy."""
    con = connect(engine)
    pipe = Pipeline(con, engine)
    a = Feed("a", pa.table({"k": [1], "a": [10]}))
    b = Feed("b", pa.table({"k": [1], "b": [5]}))
    pipe.source("a", a)
    pipe.source("b", b)
    view = pipe.view("joined", con.table("a").join(con.table("b"), "k"))
    pipe.seal()
    for k in (2, None, 3):
        assert sorted(con.rows("a"), key=repr) == sorted(arrow_rows(a.table), key=repr)
        a.add(pa.table({"k": pa.array([k], pa.int64()), "a": [20]}))
        pipe.refresh()
        b.add(pa.table({"k": pa.array([k], pa.int64()), "b": [6]}))
        pipe.refresh()
    assert view.rows() == view.recompute() == [(1, 10, 5), (2, 20, 6), (3, 20, 6)]


def test_a_table_named_like_another_s_change_is_refused():
    """#4647, ruling 483 B1: a refresh loads the change of `a` as table
    `a$delta`, which would overwrite a source of that name. A name of the form
    the store gives its tables is refused where the source is registered,
    before the connection holds it."""
    import sverify as sv
    from sverify.io import from_frame

    @sv.transform()
    def both(a, other):
        joined = a.join(other, "id")
        return joined.select("id", v=a.v, w=other.v)

    table = pa.table({"id": [1, 2], "v": [10, 20]})
    node = both(from_frame(lambda: table, name="a"), from_frame(lambda: table, name="a$delta"))
    with pytest.raises(ValueError, match=r"'a\$delta' has a '\$', which sverify reserves"):
        node.refresh()


def test_a_column_named_as_the_weight_is_refused():
    """#4319: a change carries each row's weight in a column `__weight`; a
    source column of that name is refused where the source is registered."""
    from sverify.io import from_frame

    @sv.transform()
    def kept(a):
        return a.select("id")

    table = pa.table({"id": [1, 2], "__weight": [10, 20]})
    with pytest.raises(
        ValueError, match="a table has a column named .__weight., which sverify reserves"
    ):
        kept(from_frame(lambda: table, name="a")).refresh()


_WEIGHT_NAMED = {
    "delta rules": lambda t: t.filter(t.a > 0),
    "state per group": lambda t: t.group_by("a").aggregate(s=t.x.sum()),
    "recomputed": lambda t: t.mutate(d=ibis.today()).filter(lambda s: s.a > 0).drop("d"),
    "only read": lambda t: t.select("a"),
    "in the result": lambda t: t.select("a", **{"__Weight": t.x}),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", ["__weight", "__Weight"])
@pytest.mark.parametrize("query", _WEIGHT_NAMED)
def test_a_column_named_as_the_weight_in_any_case_is_refused(query, name, engine):
    """#6778: a source column `__Weight` was read as the weight, and a refresh stored each row
    as many times as it said."""
    from sverify.io import StaticSource

    column = "plain" if query == "in the result" else name
    table = pa.table({"a": [1, 1, 2], "x": [5, 6, 7], column: pa.array([10, None, 30], pa.int64())})
    node = sv.transform()(_WEIGHT_NAMED[query])(StaticSource(table, name="t"))
    with pytest.raises(ValueError, match="(?i)has a column named .__weight..*rename it"):
        node.refresh(engine=engine)


def test_a_view_that_reads_no_column_is_maintained():
    """#4319: a view of constants reads no column of its source; the source's
    state keeps one column, where an empty set of columns gave DuckDB a
    `SELECT , -"__weight"`."""
    from sverify.io import StaticSource

    @sv.transform()
    def ones(a):
        return a.select(one=ibis.literal(1))

    src = StaticSource(pa.table({"id": [1, 2]}), name="a")
    node = ones(src)
    node.refresh()
    src.apply(Changes(inserts=[(3,)], deletes=[(1,)]))
    node.refresh()
    assert sorted(node.to_arrow().column("one").to_pylist()) == [1, 1]


def test_a_failed_commit_gets_the_change_log_back():
    """#4319: `_commit` keeps a view's change log by reference to restore it
    on a failure; `_record` makes a new list, so the kept one has no entry of
    the change that failed."""
    from types import SimpleNamespace

    sink = SimpleNamespace(_pending=None, _written=0)
    view = SimpleNamespace(serial=1, _sinks=[sink], _log=[(1, "first")])
    kept = view._log
    IncrementalView._record(view, "second")  # pyrefly: ignore[bad-argument-type]
    assert view._log == [(1, "first"), (2, "second")]
    assert kept == [(1, "first")]


def test_a_double_narrowed_back_to_a_float_must_fit():
    """#4319: a float column widened to double is cast back to the pipeline's
    float; Arrow's safe cast rounds without a word, so a value that does not
    come back the same is refused (NULL and NaN fit)."""
    from sverify.incremental import _conform

    schema = pa.schema([pa.field("x", pa.float32())])
    fits = pa.table({"x": pa.array([0.5, None, float("nan"), 2.0], pa.float64())})
    assert _conform(fits, schema).column("x").type == pa.float32()
    for value in (0.1, 1e300, 16777217.0):
        with pytest.raises(ValueError, match="a value of column x does not fit float"):
            _conform(pa.table({"x": pa.array([value], pa.float64())}), schema)


def test_a_snapshot_with_its_columns_reordered_diffs_by_name():
    """#4319: a source that reorders its columns has the same schema by name;
    the snapshot diff matches them by name, where Arrow's cast needs one
    order."""
    from sverify.incremental import snapshot_diff

    old = pa.table({"a": [1, 2], "b": ["x", "y"]})
    new = pa.table({"b": ["x", "z"], "a": [1, 3]})
    got = sorted(snapshot_diff(old, new).to_pylist(), key=lambda r: r["a"])
    assert got == [{"a": 2, "b": "y", "__weight": -1}, {"a": 3, "b": "z", "__weight": 1}]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("rows", [[], [(1, 1)], [(1, 1), (1, 1), (2, 5)]], ids=len)
def test_a_column_that_loses_its_nulls_and_allows_none(engine, rows):
    """#5698, G37: the NULL that a source no longer has is a delete, also where its new
    schema says that the column has none."""
    fields = [("id", pa.int64()), pa.field("x", pa.int64(), nullable=False)]
    some = pa.schema([("id", pa.int64()), ("x", pa.int64())])

    def table(schema, *rows):
        return pa.table({"id": [r[0] for r in rows], "x": [r[1] for r in rows]}, schema)

    @sv.transform()
    def sums(t):
        return t.group_by("id").aggregate(n=t.count(), x=t.x.sum())

    source = sv.io.StaticSource(table(some, (0, None), (1, 1), (1, None)), name="t")
    node = sums(source)
    node.refresh(engine=engine)
    nulls = table(some, (1, None), (3, None))
    steps = [table(pa.schema(fields), *rows), nulls, table(some, (4, 4))]
    for version, now in enumerate(steps, 1):
        source.replace(now, version)
        node.refresh(engine=engine)
        want = sums(sv.io.StaticSource(now, name="t"))
        want.refresh(engine=engine)
        order = [("id", "ascending")]
        assert node.to_arrow().sort_by(order).equals(want.to_arrow().sort_by(order))


def test_a_bucket_range_past_the_calendar_reads_every_row():
    """#4319: the touched buckets' range ends a bucket past the last one; past
    the calendar's last day there is no range to write, and the recompute
    reads every row."""
    from datetime import timedelta
    from types import SimpleNamespace

    from sverify.incremental import _bucket_range

    r = SimpleNamespace(key="b", width=timedelta(days=1))
    near = pa.table({"b": pa.array([datetime(2024, 1, 1)], pa.timestamp("us"))})
    end = pa.table({"b": pa.array([datetime(9999, 12, 31, 12)], pa.timestamp("us"))})
    assert _bucket_range(r, near) == (r, datetime(2024, 1, 1), datetime(2024, 1, 2))
    assert _bucket_range(r, end) is None


@pytest.mark.parametrize("engine", ENGINES)
def test_deleting_a_missing_row_fails_and_rolls_back(engine):
    con = connect_with([(1, "ada", 30)], [])
    view = IncrementalView(con, PIPELINES["filter_project"], "v", engine)
    with pytest.raises(ValueError):
        view.apply({"orders": Changes(deletes=[(9, "zed", 1)])})
    assert view.rows() == view.recompute() == [(1, 60)]
    assert con.rows("orders") == [(1, "ada", 30)]


EVENTS = ibis.table({"name": "string", "ts": "timestamp"}, name="events")
#: Views with the string and time functions, whose delta plans Lean writes.
EVENT_VIEWS = {
    "strings": EVENTS.filter(EVENTS.name.like("a%") | EVENTS.name.re_search("^b")).select(
        u=EVENTS.name.upper(),
        n=EVENTS.name.length(),
        s=EVENTS.name.substr(1, 2),
        t=EVENTS.name.strip(),
        c=EVENTS.name + "!",
        e=EVENTS.name.endswith("y"),
    ),
    "time": EVENTS.filter(EVENTS.ts.year() >= 2000).select(
        "name",
        d=EVENTS.ts.date(),
        h=EVENTS.ts.truncate("h"),
        m=EVENTS.ts.month(),
        w=EVENTS.ts.week_of_year(),
    ),
}
events_row = st.tuples(
    st.sampled_from(["ada", "bob", " amy ", "by", None]),
    st.one_of(st.none(), st.datetimes(datetime(1990, 1, 1), datetime(2030, 1, 1))),
)


@pytest.mark.parametrize("name", EVENT_VIEWS)
@SETTINGS
@given(data=st.data())
def test_string_and_time_views_match_recompute(name, data):
    con = sv.connect()
    con.create("events", EVENTS.schema(), data.draw(st.lists(events_row, max_size=6)))
    view = IncrementalView(con, EVENT_VIEWS[name], "v")
    assert view.rows() == view.recompute()
    for _ in range(data.draw(st.integers(1, 3))):
        view.apply({"events": data.draw(random_batch(con, "events", events_row))})
        assert view.rows() == view.recompute()


# -- Pipeline guards ----------------------------------------------------------


def test_unproved_links_cannot_be_maintained():
    con = connect_with([(1, "ada", 5)])
    derived = con.table("orders").filter(ibis._.id > 0)
    with pytest.raises(ValueError, match="not proved"):
        IncrementalView(con, doubled(derived), "v")


def test_preconditions_on_unproved_views_are_refused():
    con = connect_with([(1, "ada", 15)])
    pipe = Pipeline(con)
    plain = pipe.view("plain", con.table("orders").filter(ibis._.amount > 0))
    with pytest.raises(ValueError, match="must be proved"):
        pipe.view("p", paid(plain.table))


@pytest.mark.backend("polars")
def test_a_duckdb_view_after_a_polars_view_updates_in_place():
    """#4321: a DuckDB view's state is updated in place, by its own store,
    where the pipeline's first view keeps its state on Polars, whose store
    changes nothing in place."""
    pytest.importorskip("sverify_polars")
    con = connect_with([(1, "ada", 15)])
    pipe = Pipeline(con)
    first = pipe.view("p", doubled(paid(con.table("orders"))), engine="polars")
    second = pipe.view("d", doubled(paid(con.table("orders"))), engine="duckdb")
    pipe.apply({"orders": Changes(inserts=[(2, "bob", 20)], deletes=[(1, "ada", 15)])})
    assert second.rows() == second.recompute() == first.rows()


def test_views_change_only_through_their_inputs():
    con = connect_with([(1, "ada", 15)])
    pipe = Pipeline(con)
    pipe.view("base", doubled(paid(con.table("orders"))))
    with pytest.raises(ValueError, match="views change only through their inputs"):
        pipe.apply({"base": Changes(inserts=[(9, "x", 1)])})
