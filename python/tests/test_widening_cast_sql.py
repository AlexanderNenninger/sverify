"""A cast to a wider type of the same kind keeps its `CAST` in the SQL (#5538).

`f::DOUBLE + g::DOUBLE` over two FLOAT columns computes in single precision
when the SQL leaves the casts out, and `i::BIGINT * j::BIGINT` over INTEGER
columns overflows in 32 bits. The plan has the casts, so the SQL must keep them.
"""

import re

import duckdb
import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.sql import to_sql

FLOATS = {"float32": pa.float32(), "float64": pa.float64()}
INTS = {"int8": pa.int8(), "int16": pa.int16(), "int32": pa.int32()}

DATA = {
    "float32": [0.1, 0.7, 0.3],
    "float64": [0.1, 0.7, 0.3],
    "int8": [100, 127, -128],
    "int16": [30000, 32767, -32768],
    "int32": [2_000_000_000, 2_147_483_647, -2_147_483_648],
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


def test_a_cast_of_a_literal_is_not_written():
    t = ibis.table({"i": "int32"}, name="t")
    internal = sv.verify(
        t.select(q=t.i + ibis.literal(1, "int64")), on_inferred="ignore"
    ).internal_plan
    assert internal is not None
    assert "CAST(1" not in to_sql(internal, "duckdb")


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
