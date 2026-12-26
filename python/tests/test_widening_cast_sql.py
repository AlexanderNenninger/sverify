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
from sverify.errors import UnverifiedRunWarning
from sverify.incremental import changes_of, unseen_changes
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
    with pytest.warns(UnverifiedRunWarning):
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


@pytest.mark.parametrize(
    ("query", "digest"),
    [
        (UNTRACKED["greatest"], "3f6fb890f9fa2afcf4c7bc0d8b84cb5bba4069c412a54e5246ddfef04dc0fb76"),
        (
            UNTRACKED["any_value"],
            "8e50f05d89757582fb839997b5016037cbe87c1bd85edc62059f88f8e6b75ea7",
        ),
        # One of its two casts was lost.
        (
            _GROUPED.format("any_value(f)", "min(g)"),
            "816d885f34f42c4b4a2bab47d87ba0cc4b84c20af72ae4cfbc57b1b6504e3ea2",
        ),
    ],
)
def test_a_stored_view_with_a_lost_cast_is_computed_again(query, digest):
    """The digests sverify 0.12.0 stored. The written plan has the cast now, so the digest is
    another's by itself, and no entry of `MEANING_CHANGES` could be found for it. A condition
    that sets rows aside has no digest: it is marked with #5538, which names every such plan."""
    report = sv.verify(query, tables={"t": SINGLES.schema}, on_inferred="ignore")
    assert report.internal_plan is not None
    plan = written_plan(report.internal_plan)
    assert unseen_changes(digest, plan, "portable") is None
    assert "#5538" in changes_of(plan)


def test_a_stored_view_that_kept_its_casts_is_found():
    report = sv.verify(_ONE.format("f", "g"), tables={"t": SINGLES.schema}, on_inferred="ignore")
    assert report.internal_plan is not None
    digest = "3fc9b16b30df9e2595fe34e75720e0564542161407976ee437ef19248e5c0588"
    assert unseen_changes(digest, written_plan(report.internal_plan), "portable") == ("#5538",)
