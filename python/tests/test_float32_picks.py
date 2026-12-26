"""A function that returns one of a FLOAT column's values gives a FLOAT (#5576).

Arithmetic on it is refused as on the column itself, since DuckDB computes it in single
precision and the model in double. Of a DOUBLE it goes through, also in a query that reads a
FLOAT beside it.
"""

import json

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify._plan_read import objects
from sverify.engine import written_plan
from sverify.errors import UnsupportedError

COLUMNS = {
    "k": pa.int64(),
    "o": pa.int64(),
    "f": pa.float32(),
    "g": pa.float32(),
    "d": pa.float64(),
    "e": pa.float64(),
}
LISTS = {
    "l": pa.list_(pa.float32()),
    "ll": pa.list_(pa.list_(pa.float32())),
    "m": pa.list_(pa.float64()),
}
TABLES = {"t": pa.schema(list(COLUMNS.items()))}

#: One of a column's values, by the function that returns it: over `x` and `y`.
SCALARS = ["greatest(x, y)", "least(x, y)", "greatest(x, 0)", "coalesce(greatest(x, y), 0)"]
AGGREGATES = [
    "min(x)",
    "max(x)",
    "any_value(x)",
    "first(x ORDER BY o)",
    "last(x ORDER BY o)",
    "mode(x ORDER BY x)",
    "arg_min(x, o)",
    "arg_max(x, o)",
    "quantile_disc(x, 0.5)",
    "greatest(max(x), min(y))",
]
WINDOWS = [
    "lag(x) OVER (ORDER BY o)",
    "first_value(x) OVER (ORDER BY o)",
    "max(x) OVER (PARTITION BY k)",
    "greatest(lag(x) OVER (ORDER BY o), y)",
]
#: What a FLOAT is refused for.
USES = ["{} * 2.5::DOUBLE", "{} + {}", "sqrt({})", "{}::DECIMAL(9, 2)"]


def _on(call, single):
    x, y = ("f", "g") if single else ("d", "e")
    return call.replace("(x", f"({x}").replace(" x", f" {x}").replace("y)", f"{y})")


def _queries(call, single):
    value = _on(call, single)
    grouped = " GROUP BY k" if call in AGGREGATES else ""
    # The DOUBLE's query reads a FLOAT too, so the plan names one.
    beside = "max(f)" if grouped else "f"
    inner = f"SELECT k, {beside} AS seen, {value} AS v FROM t{grouped}"
    for use in USES:
        yield f"SELECT k, {beside} AS seen, {use.format(value, value)} AS r FROM t{grouped}"
        yield f"SELECT k, seen, {use.format('v', 'v')} AS r FROM ({inner}) s"
    for total in ("sum(v)", "avg(v)"):
        yield f"SELECT max(seen) AS seen, {total} AS r FROM ({inner}) s"


@pytest.mark.parametrize("call", [*SCALARS, *AGGREGATES, *WINDOWS])
def test_a_float_is_refused_and_a_double_goes_through(call):
    for query in _queries(call, single=True):
        with pytest.raises(UnsupportedError, match=r"FLOAT|float32"):
            sv.verify(query, tables=TABLES, on_inferred="ignore")
            pytest.fail(query)
    for query in _queries(call, single=False):
        sv.verify(query, tables=TABLES, on_inferred="ignore")


#: The same through Ibis, over a column `x` and its fellow `y`.
IBIS = {
    "greatest": lambda t, x, y: t.select(v=ibis.greatest(x, y)),
    "least": lambda t, x, y: t.select(v=ibis.least(x, y)),
    "arbitrary": lambda t, x, y: t.group_by("k").agg(v=x.arbitrary()),
    "first": lambda t, x, y: t.group_by("k").agg(v=x.first(order_by=t.o)),
    "last": lambda t, x, y: t.group_by("k").agg(v=x.last(order_by=t.o)),
    "argmin": lambda t, x, y: t.group_by("k").agg(v=x.argmin(t.o)),
    "argmax": lambda t, x, y: t.group_by("k").agg(v=x.argmax(t.o)),
    "max": lambda t, x, y: t.group_by("k").agg(v=x.max()),
    "a window's arbitrary": lambda t, x, y: t.select(
        v=x.arbitrary().over(group_by=t.k, order_by=t.o)
    ),
}


@pytest.mark.parametrize("name", IBIS)
def test_the_same_through_ibis(name):
    t = ibis.table(TABLES["t"], name="t")
    uses = {
        "round": lambda q: q.select(r=q.v.round(2)),
        "product": lambda q: q.select(r=q.v * q.v),
        "decimal": lambda q: q.select(r=q.v.cast("decimal(9, 2)")),
        "sum": lambda q: q.agg(r=q.v.sum()),
        "mean": lambda q: q.agg(r=q.v.mean()),
    }
    for use in uses.values():
        with pytest.raises(UnsupportedError, match=r"FLOAT|float32"):
            sv.verify(use(IBIS[name](t, t.f, t.g)), on_inferred="ignore")
        sv.verify(use(IBIS[name](t, t.d, t.e)), on_inferred="ignore")
        cast = IBIS[name](t, t.f, t.g)
        sv.verify(use(cast.mutate(v=cast.v.cast("float64"))), on_inferred="ignore")


@pytest.mark.parametrize(
    "value", ["d", "greatest(d, e)", "greatest(d, 0)", "CASE WHEN k = 1 THEN d ELSE 0 END"]
)
def test_a_cast_of_a_known_double_is_left_out(value):
    """Though the query reads a FLOAT: a cast that does nothing would hide a key, for one."""
    query = f"SELECT f, ({value})::DOUBLE AS v FROM t"
    report = sv.verify(query, tables=TABLES, on_inferred="ignore")
    assert report.internal_plan is not None
    plan = json.loads(written_plan(report.internal_plan))
    assert not [o for o in objects(plan) if "cast" in o and "input" in o["cast"]]


def lists(*names):
    """A table with `COLUMNS` and these columns of lists."""
    return ibis.table(pa.schema([*COLUMNS.items(), *((n, LISTS[n]) for n in names)]), name="t")


#: Elements of FLOAT lists: read, and built by the query.
ELEMENTS = {
    "an element": lambda t: t.select(v=t.l[0]),
    "a nested list's": lambda t: t.select(v=t.ll[0][0]),
    "a collected list's": lambda t: t.group_by("k").agg(l=t.f.collect()).select(v=ibis._.l[0]),
    "a built list's": lambda t: t.select(v=ibis.array([t.f, t.g])[0]),
}


@pytest.mark.parametrize("name", ELEMENTS)
def test_an_element_of_a_float_list_is_refused(name):
    query = ELEMENTS[name](lists("l", "ll"))
    for use in (
        lambda q: q.select(r=q.v.round(2)),
        lambda q: q.select(r=q.v * q.v),
        lambda q: q.select(r=q.v.cast("decimal(9, 2)")),
        lambda q: q.agg(r=q.v.sum()),
    ):
        with pytest.raises(UnsupportedError, match=r"FLOAT|float32"):
            sv.verify(use(query), on_inferred="ignore")
        sv.verify(use(query.mutate(v=query.v.cast("float64"))), on_inferred="ignore")


def test_an_element_is_refused_in_a_lambda_and_unnested():
    t = lists("l")
    with pytest.raises(UnsupportedError, match=r"FLOAT|float32"):
        sv.verify(t.select(r=t.l.map(lambda x: x.round(2))), on_inferred="ignore")
    tables = {"t": pa.schema([("l", LISTS["l"])])}
    for query in (
        "SELECT l[1]::DECIMAL(9, 2) AS r FROM t",
        "SELECT x::DECIMAL(9, 2) AS r FROM (SELECT unnest(l) AS x FROM t) u",
    ):
        with pytest.raises(UnsupportedError, match="FLOAT"):
            sv.verify(query, tables=tables, on_inferred="ignore")
            pytest.fail(query)


def test_the_cast_of_a_float_list_is_kept():
    """Else its elements would be FLOATs to the engine and DOUBLEs to the proof."""
    t = lists("l")
    report = sv.verify(t.select(r=t.l.cast("array<float64>")[0].round(2)), on_inferred="ignore")
    assert report.internal_plan is not None
    plan = json.loads(written_plan(report.internal_plan))
    assert [o for o in objects(plan) if "fp64" in (o.get("cast") or {}).get("type", {})]


def test_an_element_known_to_be_a_double_goes_through():
    """One of a list the query builds, also beside a FLOAT, and any in a query without one."""
    t = lists()
    for query in (
        t.select(t.f, v=ibis.array([t.d, t.e])[0]),
        t.group_by("k").agg(f=t.f.max(), l=t.d.collect()).select("f", v=ibis._.l[0]),
    ):
        sv.verify(query.mutate(r=query.v.round(2)), on_inferred="ignore")
    alone = ibis.table({"m": LISTS["m"]}, name="u")
    sv.verify(alone.select(r=alone.m[0].round(2)), on_inferred="ignore")


def test_an_element_of_a_double_list_beside_a_float_is_refused_for_now():
    """A list column's elements have no width yet, so the refusal asks for a cast (ruling 551,
    amendment B). If this fails since they have one, turn it into an acceptance."""
    t = lists("m")
    with pytest.raises(UnsupportedError, match="which may be a FLOAT"):
        sv.verify(t.select(t.f, r=t.m[0].round(2)), on_inferred="ignore")
