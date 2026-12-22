"""Covariance and correlation on Spark (#2540): Spark's own Welford
co-moment (spark-covar, spark-corr), clamped and with the reference's NULL
cases, against DuckDB's, equal up to rounding."""

import math

import ibis
import pyarrow as pa
import pytest

from _oracle import engine_rows
from sverify.engine import connect, plan_json, put_table, run_plan, written_plan

T = ibis.table({"k": "string", "x": "float64", "y": "int64"}, name="t")
BIG = 1e12
ROWS = pa.table(
    {
        "k": ["a", "a", "a", "a", "b", "c", "c", "d", "d", "e", "e", "e", "f", "f"],
        "x": [4.0, 7.0, 13.0, 16.0, 1.0, 2.0, 2.0, None, 3.0, BIG + 4, BIG + 7, BIG + 13,
              math.nan, 1.0],
        "y": [1, 3, None, 10, 5, 1, 2, 4, 4, 8, 14, 26, 1, 2],
    }
)  # fmt: skip


def both(spark, table: pa.Table, expr) -> list[list[tuple]]:
    return engine_rows({"t": table}, expr, ("duckdb", spark), key=lambda r: r[0])


def close(a, b) -> bool:
    if a is None or b is None:
        return a is b
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


def test_covariance_and_correlation_are_duckdbs(spark):
    q = T.group_by("k").aggregate(
        cs=T.x.cov(T.y), cp=T.x.cov(T.y, how="pop"), r=T.x.corr(T.y), rp=T.x.corr(T.y, how="pop")
    )
    duck, got = both(spark, ROWS, q)
    assert [r[0] for r in got] == [r[0] for r in duck]
    for g, d in zip(got, duck, strict=True):
        assert all(close(a, b) for a, b in zip(g[1:], d[1:], strict=True)), (g, d)
    # One pair: NULL sample covariance, 0.0 population; a constant side: NULL correlation.
    by = {r[0]: r for r in got}
    assert by["b"][1] is None and by["b"][2] == 0.0 and by["c"][3] is None


def test_an_infinite_side_raises(spark):
    rows = pa.table({"k": ["a", "a"], "x": [1.0, math.inf], "y": [1, 2]})
    con = connect()
    put_table(con, "t", rows)
    plan = written_plan(plan_json(con, T.group_by("k").aggregate(c=T.x.cov(T.y))))
    with pytest.raises(Exception, match="domain error"):
        run_plan(con, plan, spark, tie_free=False)


@pytest.mark.parametrize(
    "pairs",
    [
        [(1e-200, 1e-200), (-1e-200, -1e-200)],
        [(1e-200, 3e-200), (2e-200, 1e-200), (-1e-200, 5e-200)],
        [(5e-324, 1.0), (1e-320, 2.0)],
    ],
    ids=["same", "three", "subnormal"],
)
def test_a_correlation_that_underflows_raises(spark, pairs):
    # Spark's `CORR` is NULL where the squared deviations underflow, and the clamp
    # turned that NULL into `-1` (#5117); the reference has a number there.
    t = ibis.table({"x": "float64", "y": "float64"}, name="u")
    rows = pa.table({"x": [p[0] for p in pairs], "y": [p[1] for p in pairs]})
    con = connect()
    put_table(con, "u", rows)
    plan = written_plan(plan_json(con, t.aggregate(r=t.x.corr(t.y, how="pop"))))
    with pytest.raises(Exception, match="overflow to infinity"):
        run_plan(con, plan, spark, tie_free=False)


XS, YS = [1.0, 3.0, -2.0, 5.0], [2.0, -1.0, 4.0, 1.0]
RIGHT = -0.7775609342489921  # the correlation of XS and YS


def _corr_plan(sx: float, sy: float):
    t = ibis.table({"x": "float64", "y": "float64"}, name="u")
    rows = pa.table({"x": [v * sx for v in XS], "y": [v * sy for v in YS]})
    con = connect()
    put_table(con, "u", rows)
    return con, written_plan(plan_json(con, t.aggregate(r=t.x.corr(t.y, how="pop"))))


@pytest.mark.parametrize(
    ("sx", "sy"), [(1e-81, 1e-81), (1e-165, 1e30), (1e77, 1e77), (1e160, 1e-100)]
)
def test_a_spread_outside_the_range_raises(spark, sx, sy):
    # Ruling 520 (#5191): the engine's value there is 0.0, or off by digits, under a
    # proved verdict; the reference has a number.
    con, plan = _corr_plan(sx, sy)
    with pytest.raises(Exception, match="overflow to infinity"):
        run_plan(con, plan, spark, tie_free=False)


@pytest.mark.parametrize(("sx", "sy"), [(1.0, 1.0), (1e-120, 1.0), (1e-100, 1e100)])
def test_a_spread_inside_the_range_keeps_the_engines_value(spark, sx, sy):
    con, plan = _corr_plan(sx, sy)
    got = run_plan(con, plan, spark, tie_free=False).to_pylist()[0]["r"]
    assert math.isclose(got, RIGHT, rel_tol=1e-9)
