"""Forms whose type or value the DuckDB lift once gave otherwise than DuckDB
(#4351, D54): integer literals, a USING key, a constant double as a decimal,
and UNPIVOT over renamed columns. Each query runs in DuckDB as written, and
its lifted plan through the checker, Lean's evaluator and DuckDB."""

import json
from decimal import Decimal

import ibis
import pyarrow as pa
import pytest

from sverify.engine import run_checker, writer_plan, written_plan
from sverify_dev.lift import check, duckdb_result
from sverify_duckdb import engine as duckdb_engine
from sverify_duckdb.sql import lift_duckdb as lift


def _decimals(precision: int, scale: int, *values: str) -> pa.Array:
    return pa.array([Decimal(v) for v in values], pa.decimal128(precision, scale))


TABLES = {
    "n": pa.table({"x": pa.array([20, None], pa.int8())}),
    "t": pa.table({"a": [1, 4], "b": [2, 5], "c": [3, None]}),
    "l": pa.table({"k": _decimals(10, 2, "1.25", "2.00"), "i": [1, 2]}),
    "r": pa.table({"k": _decimals(12, 4, "1.2500", "3.0000"), "j": [1, 3]}),
}
SCHEMAS = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in TABLES.items()}

_LITERALS = ["100", "(100)", "-(-100)", "-(-(-(-100)))", "coalesce(100)", "coalesce((-100))",
             "coalesce(coalesce(100))"]  # fmt: skip
_NOT_LITERALS = ["round(100)", "abs(100)", "greatest(100)", "coalesce(100, 1)", "ifnull(100, 1)",
                 "-coalesce(100)",
    "CAST(100 AS INTEGER)", "(50 + 50)"]  # fmt: skip
_JOINS = ["JOIN r", "LEFT JOIN r", "RIGHT JOIN r", "FULL JOIN r"]


@pytest.mark.parametrize(
    "query",
    [
        *(f"SELECT {e} + x AS v FROM n" for e in _LITERALS + _NOT_LITERALS),
        *(f"SELECT k, CAST(k AS VARCHAR) AS s FROM l {j} USING (k)" for j in _JOINS),
        *(f"SELECT * FROM l NATURAL {j}" for j in _JOINS),
        "SELECT k, count(*) AS n FROM l LEFT JOIN r USING (k) GROUP BY k",
        "SELECT q.k FROM l JOIN (SELECT k FROM r) q USING (k)",
        # A COALESCE the query writes keeps its common type.
        "SELECT coalesce(l.k, r.k) AS k FROM l JOIN r ON l.k = r.k",
        "SELECT CAST(0.5::DOUBLE AS DECIMAL(38, 37)) AS v FROM n",
        "SELECT CAST(0.5::DOUBLE AS DECIMAL(10, 2)) AS v, CAST(0.1::DOUBLE AS DECIMAL(10, 2)) AS w"
        " FROM n",
        "SELECT * FROM t AS s(b, a) UNPIVOT (v FOR k IN (a, c))",
        "SELECT * FROM t AS s(p, q, w) UNPIVOT (v FOR k IN (p, w))",
        "SELECT * FROM (SELECT a, b FROM t) AS s(Foo, Bar) UNPIVOT (v FOR k IN (foo, bar))",
        "WITH r(Foo, Bar) AS (SELECT a, b FROM t) SELECT * FROM r UNPIVOT (v FOR k IN (foo, bar))",
        "WITH r(Foo) AS (SELECT a, b FROM t) SELECT * FROM r UNPIVOT (v FOR k IN (foo, B))",
    ],
)
def test_the_lift_gives_duckdbs_type_and_rows(query):
    expected = duckdb_result(query, TABLES)
    lifted = lift(query, SCHEMAS)
    assert list(lifted.schema.to_pyarrow().types) == list(expected.schema.types)
    assert lifted.schema.names == tuple(expected.column_names)
    got = check(query, TABLES)
    assert got.ok, got


@pytest.mark.parametrize("literal", _LITERALS)
def test_a_literal_past_the_columns_width_raises_as_duckdb_does(literal):
    """`coalesce(100) + x` is a TINYINT: past 127 DuckDB raises, and so does
    the plan, which once gave 200."""
    sign = -1 if literal == "coalesce((-100))" else 1
    tables = {"n": pa.table({"x": pa.array([100 * sign], pa.int8())})}
    query = f"SELECT {literal} + x AS v FROM n"
    with pytest.raises(Exception, match="Overflow in addition of INT8"):
        duckdb_result(query, tables)
    plan = json.dumps(lift(query, SCHEMAS).plan)
    code, out, err = run_checker((), plan)
    assert code == 0, err or out
    with pytest.raises(Exception, match="(?i)overflow|out of range"):
        duckdb_engine.run(writer_plan(written_plan(plan), "duckdb", stated=True), tables)
