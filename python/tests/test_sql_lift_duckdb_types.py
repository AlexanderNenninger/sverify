"""Forms whose type or value the DuckDB lift once gave otherwise than DuckDB
(#4351, D54): integer literals, a USING key, a constant double as a decimal,
and UNPIVOT over renamed columns. Each query runs in DuckDB as written, and
its lifted plan through the checker, Lean's evaluator and DuckDB."""

import itertools
import json
from decimal import Decimal

import ibis
import pyarrow as pa
import pytest

from sverify.engine import run_checker, writer_plan, written_plan
from sverify.plan_json import Unsupported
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
        *(f"SELECT k, i, j FROM r {j.replace(' r', ' l')} USING (k)" for j in _JOINS),
        "SELECT k FROM r RIGHT JOIN l USING (k) JOIN l AS s USING (k)",
        "SELECT k FROM r RIGHT JOIN l USING (k) FULL JOIN l AS s USING (k)",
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


NESTED = {
    "l": pa.table({"k": [1, 3, None], "i": [10, 30, 5]}),
    "r": pa.table({"k": [2, 3, None], "j": [20, 33, 6]}),
    "u": pa.table({"a": [7, 8]}),
    "w": pa.table({"a": [7, 7, 8], "b": [2, 3, 1]}),
}
_MAX = "SELECT j, (SELECT max(w.b) FROM w {inner} u USING (a) WHERE w.b = k) AS m FROM l {outer} r"
_EXISTS = (
    "SELECT j FROM l {outer} r USING (k)"
    " WHERE EXISTS (SELECT 1 FROM w {inner} u USING (a) WHERE w.b = k)"
)


@pytest.mark.parametrize("inner", ["JOIN", "FULL JOIN"])
@pytest.mark.parametrize("outer", ["JOIN", "LEFT JOIN", "RIGHT JOIN", "FULL JOIN"])
@pytest.mark.parametrize("query", [_MAX + " USING (k)", _EXISTS])
def test_a_subquery_reads_the_key_of_the_join_it_belongs_to(query, inner, outer):
    """Which columns give a USING key its type is decided by the joins of the
    SELECT the key comes from, not by the subquery's own. The key stays the
    COALESCE, which a scalar subquery is refused over, so the rows are
    DuckDB's whatever the join."""
    scalar = query is not _EXISTS
    query = query.format(inner=inner, outer=outer)
    schemas = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in NESTED.items()}
    if scalar:
        with pytest.raises(Unsupported, match="COALESCE"):
            lift(query, schemas)
        return
    result = check(query, NESTED)
    assert result.ok, result


def test_a_using_key_of_one_type_keeps_its_stored_form():
    """Both sides' types equal, the plan reads the COALESCE of both, as every
    release has written it: another form would compute each stored node with
    such a join again (ruling 518). Where they differ, it is one column."""
    same = {n: ibis.schema({"k": "int64"}) for n in "ab"}
    differ = {"a": ibis.schema({"k": "decimal(10,2)"}), "b": ibis.schema({"k": "decimal(12,4)"})}
    for join in ("JOIN", "LEFT JOIN", "RIGHT JOIN"):
        query = f"SELECT k FROM a {join} b USING (k)"
        assert "coalesce" in json.dumps(lift(query, same).plan)
        assert "coalesce" not in json.dumps(lift(query, differ).plan)


CHAINED = {"a": (10, 2), "b": (12, 4), "c": (9, 3), "d": (15, 1)}


@pytest.mark.parametrize("count", [1, 2, 3])
@pytest.mark.parametrize("order", ["abcd", "bacd", "dcba"])
def test_the_key_of_a_chain_of_joins_has_duckdbs_type(order, count):
    """Along the joins, inner and LEFT keep the key, RIGHT takes the right
    column, FULL gives a COALESCE (`duckdb-using-key-type`)."""
    tables = {n: pa.table({"k": _decimals(*t, "1")}) for n, t in CHAINED.items()}
    schemas = {n: ibis.Schema.from_pyarrow(t.schema) for n, t in tables.items()}
    for sides in itertools.product(["", "LEFT ", "RIGHT ", "FULL "], repeat=count):
        joins = " ".join(
            f"{side}JOIN {t} USING (k)" for side, t in zip(sides, order[1:], strict=False)
        )
        query = f"SELECT k FROM {order[0]} {joins}"
        want = duckdb_result(query, tables).schema.types
        assert list(lift(query, schemas).schema.to_pyarrow().types) == list(want), query
