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
