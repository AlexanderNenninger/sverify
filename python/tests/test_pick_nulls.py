"""Pick-like aggregates with a NULL at the picked place (#3843): first, last,
any_value, arg_min and arg_max, grouped and over a window, on every engine
against the reference evaluator. A checker from another commit once wrote
DuckDB's `first` without its keep filter (ruling 347), and DuckDB returned
the NULL."""

import json

import ibis
import pytest

from sverify.engine import connect, run_plan, written_plan
from sverify.plan_json import ProducerUnsupported
from sverify.ibis_substrait import to_substrait_json
from sverify.testing import inline_tables, lean_values

T = ibis.table({"k": "int64", "x": "int64", "o": "int64"}, name="t")
# Group 1 holds one value, 7, between NULLs at the first and last places by
# `o`; group 2 holds only a NULL.
ROWS = [(1, None, 1), (1, 7, 2), (1, None, 3), (2, None, 1)]

GROUPED = {
    "first": T.x.first(),
    "last": T.x.last(),
    "first by o": T.x.first(order_by=T.o),
    "last by o": T.x.last(order_by=T.o),
    "first by o desc": T.x.first(order_by=T.o.desc()),
    "any_value": T.x.arbitrary(),
    "arg_min": T.x.argmin(T.o),
    "arg_max": T.x.argmax(T.o),
}
# Over a window Ibis keeps the NULL at the picked place: the first and last
# rows of group 1 read NULL.
WINDOWED = {"first over o": T.x.first(), "last over o": T.x.last()}
EXPRS = {
    **{n: T.group_by("k").aggregate(v=e) for n, e in GROUPED.items()},
    **{n: T.select("k", "o", v=e.over(group_by="k", order_by="o")) for n, e in WINDOWED.items()},
}


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
@pytest.mark.parametrize("name", list(EXPRS))
def test_a_null_at_the_picked_place_is_the_references(name, engine):
    if engine == "spark":
        pytest.importorskip("pyspark")
    plan = to_substrait_json(EXPRS[name])
    lean = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": ROWS}))), key=repr)
    con = connect()
    con.create("t", T.schema(), ROWS)
    got = run_plan(con, written_plan(plan), engine).to_pylist()
    assert sorted((tuple(r.values()) for r in got), key=repr) == lean


@pytest.mark.parametrize("fn", ["first", "last"])
def test_a_grouped_pick_that_keeps_nulls_is_refused(fn):
    with pytest.raises(ProducerUnsupported, match=rf"{fn}\(include_null=True\)"):
        to_substrait_json(T.group_by("k").aggregate(v=getattr(T.x, fn)(include_null=True)))
