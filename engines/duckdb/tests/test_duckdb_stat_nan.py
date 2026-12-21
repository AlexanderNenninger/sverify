"""A statistical aggregate whose value is NaN though no input is raises, as a
double SUM does (ruling 491, #4863), and one that is `±∞` under its clamp raises.
A stand-in statistic that gives NaN covers the sites no engine input reaches."""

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
    nan = "CAST('nan' AS DOUBLE)"
    monkeypatch.setattr(type(DUCKDB), "float_var", lambda self, fn, x: nan)
    monkeypatch.setattr(type(DUCKDB), "covar", lambda self, fn, v: nan)


@pytest.mark.parametrize("guards", [True, False])
@pytest.mark.parametrize("query", ["variance", "pair"])
def test_a_nan_of_finite_values_raises(nan_statistic: None, query: str, guards: bool) -> None:
    with pytest.raises(duckdb.Error, match="overflow to infinity"):
        run(QUERIES[query](), FINITE, guards)


#: Finite inputs DuckDB's own statistics overflow or underflow on (the facts
#: duckdb-double-overflow and duckdb-corr): its `VAR_*` is `-inf` there, which
#: the clamp would show as 0, its `STDDEV_*` and `CORR` NaN.
NEAR_MAX = "(1, 1.7e308, 1.7e308), (2, 1.7e308, 1.6e308), (3, -1.7e308, 1.0)"
SUBNORMAL = "(1, 5e-324, 1.0), (2, 1e-320, 2.0)"
REAL = {
    "var": (lambda: T.aggregate(v=T.x.var(how="pop")), NEAR_MAX),
    "std": (lambda: T.aggregate(v=T.x.std(how="pop")), NEAR_MAX),
    "window var": (lambda: T.select(v=T.x.var().over(ibis.window(order_by=T.i))), NEAR_MAX),
    "window std": (lambda: T.select(v=T.x.std().over(ibis.window(order_by=T.i))), NEAR_MAX),
    "corr": (lambda: T.aggregate(v=T.x.corr(T.y, how="pop")), SUBNORMAL),
}


@pytest.mark.parametrize("guards", [True, False])
@pytest.mark.parametrize("case", REAL)
def test_an_overflowing_statistic_raises(case: str, guards: bool) -> None:
    query, rows = REAL[case]
    with pytest.raises(duckdb.Error, match="overflow to infinity"):
        run(query(), rows, guards)


@pytest.mark.parametrize("guards", [True, False])
@pytest.mark.parametrize("query", QUERIES)
def test_a_nan_value_still_gives_nan(query: str, guards: bool) -> None:
    out = run(QUERIES[query](), "(1, 'nan', 2.0), (2, 2.0, 5.0)", guards)
    assert math.isnan(out[-1])


@pytest.mark.parametrize("query", QUERIES)
def test_an_infinity_raises_the_domain_error_first(query: str) -> None:
    with pytest.raises(duckdb.Error, match="domain"):
        run(QUERIES[query](), "(1, 'inf', 2.0), (2, 2.0, 5.0)", True)
