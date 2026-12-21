"""A statistical aggregate whose value is NaN though no input is raises, as a
double SUM does (ruling 491, #4863). The engine's algorithm is stood in for by a
`clamp_stat` that gives NaN: all three writer sites pass their value through it."""

import json
import math

import duckdb
import ibis
import pytest

from sverify.ibis_substrait import to_substrait_json
from sverify.sql.core import to_sql
from sverify_duckdb.dialect import DUCKDB

T = ibis.table({"i": "int64", "x": "float64", "y": "float64"}, name="t")
FINITE = "(1, 1.0, 2.0), (2, 2.0, 5.0)"

QUERIES = {
    "variance": lambda: T.aggregate(v=T.x.var()),
    "pair": lambda: T.aggregate(v=T.x.cov(T.y)),
    "window": lambda: T.select(v=T.x.var().over(ibis.window(order_by=T.i))),
}


def run(expr, rows: str, guards: bool) -> list:
    plan = json.loads(to_substrait_json(expr))
    con = duckdb.connect()
    con.execute("CREATE TABLE t (i BIGINT, x DOUBLE, y DOUBLE)")
    con.execute(f"INSERT INTO t VALUES {rows}")
    return [r[0] for r in con.execute(to_sql(plan, DUCKDB, guards=guards)).fetchall()]


@pytest.fixture
def nan_statistic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(type(DUCKDB), "clamp_stat", lambda self, fn, x: "CAST('nan' AS DOUBLE)")


@pytest.mark.parametrize("guards", [True, False])
@pytest.mark.parametrize("query", QUERIES)
def test_a_nan_of_finite_values_raises(nan_statistic: None, query: str, guards: bool) -> None:
    with pytest.raises(duckdb.Error, match="overflow to infinity"):
        run(QUERIES[query](), FINITE, guards)


@pytest.mark.parametrize("guards", [True, False])
@pytest.mark.parametrize("query", QUERIES)
def test_a_nan_value_still_gives_nan(query: str, guards: bool) -> None:
    out = run(QUERIES[query](), "(1, 'nan', 2.0), (2, 2.0, 5.0)", guards)
    assert math.isnan(out[-1])


@pytest.mark.parametrize("query", QUERIES)
def test_an_infinity_raises_the_domain_error_first(nan_statistic: None, query: str) -> None:
    with pytest.raises(duckdb.Error, match="domain"):
        run(QUERIES[query](), "(1, 'inf', 2.0), (2, 2.0, 5.0)", True)
