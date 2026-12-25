"""A cast to a wider type of the same kind keeps its `CAST` in the SQL (#5538).

`f::DOUBLE + g::DOUBLE` over two FLOAT columns computes in single precision
when the SQL leaves the casts out, and `i::BIGINT * j::BIGINT` over INTEGER
columns overflows in 32 bits. The plan has the casts, so the SQL must keep them.
"""

import json
import re

import duckdb
import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify._plan_read import objects
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait_json
from sverify.sql import to_sql

FLOATS = {"float32": pa.float32(), "float64": pa.float64()}
INTS = {"int8": pa.int8(), "int16": pa.int16(), "int32": pa.int32()}

DATA = {
    "float32": [0.1, 0.7, 0.3],
    "float64": [0.1, 0.7, 0.3],
    "int8": [100, 127, -128],
    "int16": [30000, 32767, -32768],
    "int32": [2_000_000_000, 1_000_000_000, -1_000_000_000],
}
WIDE = {"float32": "float64", "float64": "float64"} | dict.fromkeys(INTS, "int64")


def _queries(t, a, b):
    x, y = t[a].cast(WIDE[a[2:]]), t[b].cast(WIDE[b[2:]])
    return {
        "add": t.select(q=x + y),
        "sub": t.select(q=x - y),
        "mul": t.select(q=x * y),
        "div": t.select(q=x / y),
        "sum": t.aggregate(q=(x * y).sum()),
        "avg": t.aggregate(q=(x * y).mean()),
        "compare": t.filter(x * y > 0.07).select(q=x),
        "key": t.group_by(k=x + y).aggregate(n=t.count()),
    }


def _rows(sql, table):
    con = duckdb.connect()
    con.register("t", table)
    return sorted(map(str, con.execute(sql).fetchall()))


@pytest.mark.parametrize(
    "kinds",
    [
        ("float32", "float32"),
        ("float32", "float64"),
        ("int8", "int8"),
        ("int16", "int32"),
        ("int32", "int32"),
    ],
)
def test_a_widening_cast_is_written(kinds):
    names = (f"a_{kinds[0]}", f"b_{kinds[1]}")
    types = {names[0]: (FLOATS | INTS)[kinds[0]], names[1]: (FLOATS | INTS)[kinds[1]]}
    table = pa.table({n: pa.array(DATA[n[2:]], type=ty) for n, ty in types.items()})
    t = ibis.table(ibis.memtable(table).schema(), name="t")
    for what, query in _queries(t, *names).items():
        want = _rows(ibis.to_sql(query, dialect="duckdb"), table)
        internal = sv.verify(query, on_inferred="ignore").internal_plan
        assert internal is not None
        assert _rows(to_sql(internal, "duckdb"), table) == want, what


@pytest.mark.parametrize("dialect", ["duckdb", "spark"])
def test_a_join_on_two_cast_float_keys_stays_an_equality(dialect):
    left = ibis.table({"a": "float32", "b": "float32"}, name="l")
    right = ibis.table({"c": "float64", "d": "float64"}, name="r")
    query = left.join(right, [left.a.cast("float64") == right.c, left.b.cast("float64") == right.d])
    internal = sv.verify(query, on_inferred="ignore").internal_plan
    assert internal is not None
    assert "CASE" not in to_sql(internal, dialect)


@pytest.mark.parametrize("dialect", ["duckdb", "spark"])
def test_the_sql_of_two_float_columns_cast_to_double_has_both_casts(dialect):
    t = ibis.table({"f": "float32", "g": "float32"}, name="t")
    query = t.select(q=t.f.cast("float64") + t.g.cast("float64"))
    internal = sv.verify(query, on_inferred="ignore").internal_plan
    assert internal is not None
    sql = to_sql(internal, dialect)
    # The overflow guards write `CAST('Infinity' AS DOUBLE)`: count the columns' casts.
    assert len(re.findall(r"CAST\([\w.]*[`\"]c\d+[`\"] AS DOUBLE\)", sql, re.I)) >= 2, sql


_ONE = "SELECT k, {}::DOUBLE * {}::DOUBLE AS v FROM t"
_GROUPED = _ONE + " GROUP BY k"
#: FLOATs whose width the parser doesn't track (#5572).
UNTRACKED = {
    "greatest": _ONE.format("greatest(f, g)", "least(f, g)"),
    "any_value": _GROUPED.format("any_value(f)", "any_value(g)"),
    "arg_max": _GROUPED.format("arg_max(f, d)", "arg_max(g, d)"),
    "first": _GROUPED.format("first(f ORDER BY d)", "first(g ORDER BY d)"),
    "quantile_disc": _GROUPED.format("quantile_disc(f, 0.5)", "quantile_disc(g, 0.5)"),
    "a subquery's greatest": "SELECT k, p::DOUBLE * q::DOUBLE AS v FROM "
    "(SELECT k, greatest(f, g) AS p, least(f, g) AS q FROM t) s",
    "a subquery's any_value": "SELECT k, p::DOUBLE * q::DOUBLE AS v FROM "
    "(SELECT k, any_value(f) AS p, any_value(g) AS q FROM t GROUP BY k) s",
}
SINGLES = pa.table(
    {
        "k": [1, 2, 3],
        "d": [1, 2, 3],
        "f": pa.array([0.1, 0.7, 0.3], pa.float32()),
        "g": pa.array([0.1, 0.7, 0.3], pa.float32()),
    }
)


def _casts(plan: str) -> int:
    return sum("fp64" in o["cast"]["type"] for o in objects(json.loads(plan)) if "cast" in o)


@pytest.mark.parametrize("name", UNTRACKED)
def test_a_cast_float_of_untracked_width_stays_cast(name):
    report = sv.verify(UNTRACKED[name], tables={"t": SINGLES.schema}, on_inferred="ignore")
    assert report.internal_plan is not None
    written = written_plan(report.internal_plan)
    assert _casts(written) == 2
    assert written_plan(written) == written
    con = sv.connect("duckdb")
    con.put("t", SINGLES)
    with pytest.warns(sv.UnverifiedRunWarning):
        got = report.run(con, "duckdb", unverified=True)
    raw = duckdb.connect()
    raw.register("t", SINGLES)
    assert sorted(tuple(r.values()) for r in got.to_pylist()) == sorted(
        raw.execute(UNTRACKED[name]).fetchall()
    )


def test_a_proved_filter_on_cast_floats_keeps_duckdbs_rows():
    query = "SELECT k FROM t WHERE greatest(f, g)::DOUBLE * least(f, g)::DOUBLE > 0.0900000050"
    bounds = ["f BETWEEN 0 AND 10", "g BETWEEN 0 AND 10"]
    report = sv.verify(query, tables={"t": SINGLES.schema}, requires={"t": bounds})
    assert report.verdict == sv.Verdict.PROVED
    con = sv.connect("duckdb")
    con.put("t", SINGLES)
    assert sorted(report.run(con, "duckdb").column("k").to_pylist()) == [2, 3]


def test_a_plan_without_a_float_keeps_its_text():
    """A cast of a DOUBLE to DOUBLE is still left out, so the plan's digest stays."""
    plan = json.loads(written_plan(to_substrait_json(_doubles().select(q=_doubles().x))))
    project = next(o["project"] for o in objects(plan) if "project" in o)
    bare = json.dumps(plan)
    project["expressions"] = [
        {"cast": {"type": {"fp64": {}}, "input": e}} for e in project.get("expressions", [])
    ]
    assert written_plan(json.dumps(plan)) == written_plan(bare)


def _doubles():
    return ibis.table({"x": "float64"}, name="t")
