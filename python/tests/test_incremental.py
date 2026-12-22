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
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import sverify as sv
from _pipelines import connect_with, doubled, paid, random_batch
from sverify.engines import ENGINES
from sverify.errors import NotIncrementalError
from sverify.incremental import IncrementalView, Pipeline
from sverify.io import Changes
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
    assert view.rows() == view.recompute()
    for _ in range(data.draw(st.integers(1, 4))):
        changes = {
            t: data.draw(random_batch(con, t, orders_row if t == "orders" else customers_row))
            for t in view.tables
        }
        view.apply(changes)
        assert view.rows() == view.recompute()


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


def test_view_named_after_an_input_is_rejected():
    con = connect_with([(1, "ada", 30), (2, "bob", 5)], [])
    with pytest.raises(ValueError, match="is a table the view reads"):
        IncrementalView(con, PIPELINES["filter_project"], "orders")
    assert con.rows("orders") == [(1, "ada", 30), (2, "bob", 5)]


def test_a_table_named_like_another_s_change_is_refused():
    """#4647, ruling 483 B1: a refresh loads the change of `a` as table
    `a$delta`, which would overwrite a source of that name. A name of the form
    the store gives its tables is refused where the source is registered,
    before the connection holds it."""
    import pyarrow as pa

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
