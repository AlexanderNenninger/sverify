"""A function that returns one of a FLOAT column's values gives a FLOAT (#5576).

Arithmetic on it is refused as on the column itself, since DuckDB computes it in single
precision and the model in double. Of a DOUBLE it goes through, also in a query that reads a
FLOAT beside it.
"""

import json
from collections.abc import Callable
from typing import Any

import duckdb
import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from sverify._plan_read import objects
from sverify.engine import written_plan
from sverify.errors import UnsupportedError
from sverify.io import StaticSource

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
    "mm": pa.list_(pa.list_(pa.float64())),
    "s": pa.struct([("x", pa.float64())]),
    "fs": pa.struct([("x", pa.float32())]),
    "sm": pa.struct([("n", pa.int64()), ("x", pa.list_(pa.float64()))]),
    "ms": pa.list_(pa.struct([("n", pa.int64()), ("x", pa.float64())])),
    "both": pa.struct([("x", pa.float64()), ("y", pa.float32())]),
    "mb": pa.list_(pa.struct([("x", pa.float64()), ("y", pa.float32())])),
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


#: Elements of FLOAT lists, read and built by the query, and a struct's.
ELEMENTS = {
    "an element": lambda t: t.select(v=t.l[0]),
    "a nested list's": lambda t: t.select(v=t.ll[0][0]),
    "a filtered list's": lambda t: t.select(v=t.l.filter(lambda x: x > 0)[0]),
    "a concatenated list's": lambda t: t.select(v=(t.l + t.l)[0]),
    "a flattened list's": lambda t: t.select(v=t.ll.flatten()[0]),
    "a struct's": lambda t: t.select(v=t.fs.x),
    "a collected list's": lambda t: t.group_by("k").agg(l=t.f.collect()).select(v=ibis._.l[0]),
    "a built list's": lambda t: t.select(v=ibis.array([t.f, t.g])[0]),
}


@pytest.mark.parametrize("name", ELEMENTS)
def test_an_element_of_a_float_list_is_refused(name):
    query = ELEMENTS[name](lists("l", "ll", "fs"))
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


#: Elements of DOUBLE lists whose width the parser knows: a list column's, however it is read.
DOUBLES = {
    "an element": lambda t: t.select(t.f, v=t.m[0]),
    "without the FLOAT": lambda t: t.select(v=t.m[0]),
    "a cast that Ibis drops": lambda t: t.select(v=t.m[0].cast("float64")),
    "unnested": lambda t: t.unnest("m").select(v=ibis._.m),
    "collected again": lambda t: t.group_by("k").agg(l=t.m[0].collect()).select(v=ibis._.l[0]),
    "a nested list's": lambda t: t.select(v=t.mm[0][0]),
    "a nested list's, unnested": lambda t: t.unnest("mm").select(v=ibis._.mm[0]),
    "a filtered list's": lambda t: t.select(v=t.m.filter(lambda x: x > 0)[0]),
    "a mapped list's": lambda t: t.select(v=t.mm.map(lambda x: x[0])[0]),
    "computed in a mapped list": lambda t: t.select(v=t.m.map(lambda x: x * 1.5)[0]),
    "a concatenated list's": lambda t: t.select(v=(t.m + t.m)[0]),
    "a flattened list's": lambda t: t.select(v=t.mm.flatten()[0]),
    "lists collected": lambda t: t.group_by("k").agg(l=t.m.collect()).select(v=ibis._.l[0][0]),
    "one beside a constant": lambda t: t.select(v=ibis.array([0, t.d])[1]),
    "a constant beside one": lambda t: t.select(v=ibis.array([t.d, 0.5])[1]),
    "a struct's": lambda t: t.select(v=t.s.x),
    "a struct's list's": lambda t: t.select(v=t.sm.x[0]),
    "a list's struct's": lambda t: t.select(v=t.ms[0].x),
}


@pytest.mark.parametrize("name", DOUBLES)
def test_an_element_of_a_double_list_beside_a_float_goes_through(name):
    query = DOUBLES[name](lists("m", "mm", "s", "sm", "ms"))
    for v in (query.v, query.v.cast("float64")):
        sv.verify(query.select(r=v.round(2)), on_inferred="ignore")


def test_a_double_list_beside_a_float_goes_through_in_a_lambda_and_in_sql():
    t = lists("m")
    sv.verify(t.select(r=t.m.map(lambda x: x.round(2))), on_inferred="ignore")
    tables = {"t": pa.schema([("f", pa.float32()), ("m", LISTS["m"])])}
    for element in ("m[1]", "m[1]::DOUBLE"):
        sv.verify(f"SELECT round({element}, 2) AS r FROM t", tables=tables, on_inferred="ignore")


def test_a_field_of_a_struct_of_both_widths_is_refused_until_it_is_stored():
    """One width stands for a whole list or struct, so this DOUBLE beside a FLOAT has none
    (#5859). A cast to `float64` is none in Ibis. A column of another table has a width."""
    value = lists("both").both.x
    for v in (value, value.cast("float64")):
        with pytest.raises(UnsupportedError, match="stored as a column of another table"):
            sv.verify(v.round(2).name("r").as_table(), on_inferred="ignore")
    stored = value.name("v").as_table()
    sv.verify(stored, on_inferred="ignore")
    after = ibis.table(ibis.schema({"f": "float32", "v": stored.schema()["v"]}), name="stored")
    sv.verify(after.select(r=after.v.round(2)), on_inferred="ignore")


def array(values: list[Any]) -> Any:
    return ibis.array(values)


#: The FLOAT of a struct that has a DOUBLE too, through what is built around the struct.
MIXED: dict[str, Callable[[Any], Any]] = {
    "in a list": lambda t: array([t.both])[0].y,
    "in a list in a list": lambda t: array([array([t.both])])[0][0].y,
    "mapped": lambda t: t.mb.map(lambda e: e)[0].y,
    "mapped to a list": lambda t: t.mb.map(lambda e: array([e]))[0][0].y,
    "filtered": lambda t: t.mb.filter(lambda e: e.x > 0)[0].y,
    "flattened": lambda t: array([t.mb]).flatten()[0].y,
    "collected": lambda t: t.group_by("k").agg(l=t.both.collect()).l[0].y,
    "lists collected": lambda t: t.group_by("k").agg(l=t.mb.collect()).l[0][0].y,
    "a stored list": lambda t: t.select(l=array([t.both])).l[0].y,
    "unnested": lambda t: t.unnest("mb").mb.y,
}


@pytest.mark.parametrize("name", MIXED)
def test_what_is_built_around_a_struct_of_both_widths_has_none_either(name):
    """A list of such structs counted as DOUBLEs, so its FLOATs were rounded as DOUBLEs."""
    value = MIXED[name](lists("both", "mb"))
    with pytest.raises(UnsupportedError, match="stored as a column of another table"):
        sv.verify(value.round(2).name("r").as_table(), on_inferred="ignore")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("constant", [0, 0.5, -2.5, None])
def test_a_list_of_a_float32_column_and_a_constant_it_holds(constant, engine):
    """DuckDB makes it a list of FLOATs, which Ibis casts to DOUBLEs."""
    data = pa.table({"f": pa.array([0.1, 2.675], pa.float32())})
    t = ibis.table(data.schema, name="t")
    c = ibis.null("float64") if constant is None else constant
    first: Any = ibis.array([t.f, c, 0.25])[0]
    query = t.select(r=first.round(6))
    con = sv.connect(engine)
    con.put("t", data)
    ours = sv.verify(query, on_inferred="ignore").run(con, engine)["r"].to_pylist()
    duck = duckdb.connect()
    duck.register("t", data)
    theirs = [r for (r,) in duck.execute(ibis.to_sql(query, dialect="duckdb")).fetchall()]
    assert sorted(ours) == sorted(theirs)


@pytest.mark.parametrize("constant", [0.1, 0.7, 16777217])
def test_a_list_of_a_float32_column_and_a_constant_it_rounds_is_refused(constant):
    """`[f, 0.1]` holds 0.10000000149 on DuckDB, and held 0.1 here."""
    t = lists()
    for query in (ibis.array([t.f, constant, 0.5]), ibis.array([0.5, constant, t.f])):
        with pytest.raises(UnsupportedError, match="rounds to FLOAT"):
            sv.verify(t.select(r=query[1]), on_inferred="ignore")
    beside = ibis.array([t.f.cast("float64"), constant])
    sv.verify(t.select(r=beside[1]), on_inferred="ignore")


def test_a_list_of_a_float32_column_and_a_nan_is_read():
    t = lists()
    sv.verify(t.select(r=ibis.array([t.f, float("nan")])[1]), on_inferred="ignore")


def elements() -> pa.Table:
    """The table of `lists("m", "mm")` that these queries read, of two rows."""
    return pa.table(
        {
            "k": pa.array([1, 2], pa.int64()),
            "f": pa.array([0.1, 0.2], pa.float32()),
            "d": pa.array([0.123, 2.671], pa.float64()),
            "m": pa.array([[0.123], [2.671]], LISTS["m"]),
            "mm": pa.array([[[0.123]], [[2.671]]], LISTS["mm"]),
        }
    )


@pytest.mark.parametrize(
    ("name", "engine"),
    [
        *(("a nested list's", e) for e in PROFILED),
        *(("one beside a constant", e) for e in DUCKDB_POLARS),
        # The other engines don't run these list functions.
        ("a filtered list's", "polars"),
        ("a concatenated list's", "duckdb"),
        ("a flattened list's", "duckdb"),
    ],
)
def test_an_element_of_a_double_list_beside_a_float_gives_the_rows(name: str, engine: str):
    source = StaticSource(elements(), name="t")
    node = source.pipe(lambda t: DOUBLES[name](t).select(r=ibis._.v.round(2)))
    node.refresh(engine=engine)
    assert sorted(node.to_arrow()["r"].to_pylist()) == [0.12, 2.67]


#: A literal in first position, which has no type of its own in the parser.
LITERAL_FIRST: dict[str, Callable[[Any], Any]] = {
    "greatest": lambda t: ibis.greatest(0, t.f),
    "least": lambda t: ibis.least(9, t.f),
    "a constant beside it": lambda t: ibis.greatest(0.5, t.f),
    "a NULL": lambda t: ibis.greatest(ibis.null("float32"), t.f),
    "a float32 list": lambda t: ibis.array([ibis.literal(0.5, "float32"), t.f])[1],
}


@pytest.mark.parametrize("name", LITERAL_FIRST)
def test_a_float_behind_a_literal_is_refused(name):
    t = lists()
    with pytest.raises(UnsupportedError, match="FLOAT"):
        sv.verify(t.select(r=LITERAL_FIRST[name](t).round(2)), on_inferred="ignore")


#: Two projections of the same columns: a FLOAT as it is, and an INTEGER cast to BIGINT. The
#: computed `y` keeps them in the plan, where they share a recorded width.
BESIDE_A_CAST = {
    "a": pa.table({"f": pa.array([0.1, 0.7], pa.float32()), "k": [1, 2], "z": [1, 2]}),
    "b": pa.table({"i": pa.array([10, 20], pa.int32()), "k": [1, 2], "z": [1, 2]}),
}


@pytest.mark.parametrize("float_first", [True, False])
@pytest.mark.parametrize("name", ["add", "round", "sum"])
def test_a_float_beside_an_integer_cast_to_bigint_is_refused(name, float_first):
    a, b = (ibis.table(t.schema, name=n) for n, t in BESIDE_A_CAST.items())
    a = a.select("k", x=a.f, y=a.z + 1)
    b = b.select("k", n=b.i.cast("int64"), w=b.z + 1)
    t = a.join(b, "k") if float_first else b.join(a, "k")
    query = {
        "add": t.select(r=t.x + t.x),
        "round": t.select(r=t.x.round(2)),
        "sum": t.aggregate(r=t.x.sum()),
    }[name]
    with pytest.raises(UnsupportedError, match="FLOAT"):
        sv.verify(query, on_inferred="ignore")


@pytest.mark.parametrize("float_first", [True, False])
def test_a_cast_to_double_is_kept_beside_an_integer_cast_to_bigint(float_first):
    parts = [
        "(SELECT k, f AS x, z + 1 AS y FROM a WHERE f BETWEEN 0::FLOAT AND 9::FLOAT) p",
        "(SELECT k, CAST(i AS BIGINT) AS n, z + 1 AS y FROM b) q",
    ]
    joined = " JOIN ".join(parts if float_first else parts[::-1])
    report = sv.verify(
        f"SELECT x::DOUBLE * x::DOUBLE AS r FROM {joined} ON p.k = q.k",
        tables={n: t.schema for n, t in BESIDE_A_CAST.items()},
        on_inferred="ignore",
    )
    con = sv.connect("duckdb")
    for name, table in BESIDE_A_CAST.items():
        con.put(name, table)
    rows = report.run(con, "duckdb").column("r").to_pylist()
    singles = BESIDE_A_CAST["a"].column("f").to_pylist()
    assert sorted(rows) == [x * x for x in singles]
