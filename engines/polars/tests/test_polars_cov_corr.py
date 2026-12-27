"""Covariance and correlation on Polars (#2540): Polars's own `pl.cov` and
`pl.corr` (polars-cov, polars-corr-2), clamped and with the reference's NULL
cases, against DuckDB's, equal up to rounding."""

import math
import os
import subprocess
import sys

import ibis
import pyarrow as pa
import pytest

from _oracle import engine_rows
from sverify.engine import connect, plan_json, put_table, run_plan, written_plan
from sverify.errors import UnsupportedError

T = ibis.table({"k": "string", "x": "float64", "y": "int64"}, name="t")
BIG = 1e12
ROWS = pa.table(
    {
        "k": ["a", "a", "a", "a", "b", "c", "c", "d", "d", "e", "e", "e", "f", "f", "g", "g"],
        "x": [4.0, 7.0, 13.0, 16.0, 1.0, 2.0, 2.0, None, 3.0, BIG + 4, BIG + 7, BIG + 13,
              math.nan, 1.0, math.nan, math.nan],
        "y": [1, 3, None, 10, 5, 1, 2, 4, 4, 8, 14, 26, 1, 2, 3, 4],
    }
)  # fmt: skip


def both(table: pa.Table, expr) -> list[list[tuple]]:
    return engine_rows({"t": table}, expr, ("duckdb", "polars"), key=lambda r: r[0])


def close(a, b) -> bool:
    if a is None or b is None:
        return a is b
    if math.isnan(a) or math.isnan(b):
        return math.isnan(a) and math.isnan(b)
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)


def test_covariance_and_correlation_are_duckdbs():
    q = T.group_by("k").aggregate(
        cs=T.x.cov(T.y), cp=T.x.cov(T.y, how="pop"), r=T.x.corr(T.y), rp=T.x.corr(T.y, how="pop")
    )
    duck, got = both(ROWS, q)
    assert [r[0] for r in got] == [r[0] for r in duck]
    for g, d in zip(got, duck, strict=True):
        assert all(close(a, b) for a, b in zip(g[1:], d[1:], strict=True)), (g, d)
    # One pair: NULL sample covariance, 0.0 population; a constant side: NULL correlation.
    by = {r[0]: r for r in got}
    assert by["b"][1] is None and by["b"][2] == 0.0 and by["c"][3] is None


def test_a_filter_and_an_empty_group_give_null():
    q = T.group_by("k").aggregate(c=T.x.cov(T.y, where=T.y > 3), r=T.x.corr(T.y, where=T.y > 3))
    duck, got = both(ROWS, q)
    for g, d in zip(got, duck, strict=True):
        assert all(close(a, b) for a, b in zip(g[1:], d[1:], strict=True)), (g, d)


DEGENERATE = pa.table(
    {
        "k": ["none", "none", "one", "two", "two", "nan", "nan", "mix", "mix", "mix", "zeros"]
        + ["zeros", "zeros", "flaty", "flaty", "flaty"],
        "x": [None, 1.0, 1.0, 2.0, 2.0, math.nan, math.nan, math.nan, 1.0, 1.0, -0.0, 0.0, 0.0]
        + [1.0, 2.0, 3.0],
        "y": [1, None, 2, 1, 3, 1, 2, 1, 2, 3, 1, 2, 3, 5, 5, 5],
    }
)  # fmt: skip


def test_the_degenerate_cases_are_the_references():
    """No pairs, one pair, a flat side, a side of all NaN, `[NaN, 1, 1]` and `-0.0`
    beside `0.0` (ruling 374, C3), grouped."""
    q = T.group_by("k").aggregate(
        cs=T.x.cov(T.y), cp=T.x.cov(T.y, how="pop"), r=T.x.corr(T.y), rp=T.x.corr(T.y, how="pop")
    )
    duck, got = both(DEGENERATE, q)
    assert [r[0] for r in got] == [r[0] for r in duck]
    for g, d in zip(got, duck, strict=True):
        assert all(close(a, b) for a, b in zip(g[1:], d[1:], strict=True)), (g, d)
    by = {r[0]: r for r in got}
    # A flat side is NULL, also of all NaN or of both zeros; a NaN beside others is NaN.
    for k in ("none", "one", "two", "nan", "zeros", "flaty"):
        assert by[k][3] is None and by[k][4] is None, k
    assert math.isnan(by["mix"][3])


@pytest.mark.parametrize("key", sorted(set(DEGENERATE["k"].to_pylist())))
def test_the_degenerate_cases_are_the_references_ungrouped(key):
    """The same cases as above, one group at a time and ungrouped (ruling 374, C3)."""
    q = T.aggregate(
        cs=T.x.cov(T.y), cp=T.x.cov(T.y, how="pop"), r=T.x.corr(T.y), rp=T.x.corr(T.y, how="pop")
    )
    duck, got = both(DEGENERATE.filter([k == key for k in DEGENERATE["k"].to_pylist()]), q)
    assert len(got) == 1 and all(close(a, b) for a, b in zip(got[0], duck[0], strict=True)), (
        got,
        duck,
    )
    if key == "mix":
        assert math.isnan(got[0][2])
    else:
        assert got[0][2] is None and got[0][3] is None, key


_FLAT = """
import os, sys
import ibis, pyarrow as pa
from sverify.engine import connect, plan_json, put_table, run_plan, written_plan
n = 100_000
t = ibis.table({"x": "float64", "y": "int64"}, name="t")
con = connect("duckdb")
put_table(con, "t", pa.table({"x": pa.array([0.1] * n), "y": pa.array(range(n), pa.int64())}))
plan = written_plan(plan_json(con, t.aggregate(r=t.x.corr(t.y))))
print(run_plan(con, plan, "polars", tie_free=False).to_pylist())
g = ibis.table({"k": "int64", "x": "float64", "y": "int64"}, name="g")
put_table(con, "g", pa.table({"k": pa.array([i % 2 for i in range(n)], pa.int64()),
                              "x": pa.array([0.1] * n), "y": pa.array(range(n), pa.int64())}))
plan = written_plan(plan_json(con, g.group_by("k").aggregate(r=g.x.corr(g.y))))
print(sorted(map(repr, run_plan(con, plan, "polars", tie_free=False).to_pylist())))
"""


@pytest.mark.parametrize(("threads", "morsel"), [("1", "64"), ("4", "1000"), ("12", "100000")])
def test_a_flat_side_is_null_in_every_setting(threads, morsel):
    """Polars's ungrouped `corr` of a flat side is NaN, 0 or a residue by thread
    count and morsel size (polars-corr-degenerate-ungrouped); the writer decides the
    case from `min` and `max`, so each setting gives the reference's NULL, ungrouped and
    grouped (ruling 374)."""
    env = {**os.environ, "POLARS_MAX_THREADS": threads, "POLARS_IDEAL_MORSEL_SIZE": morsel}
    out = subprocess.run(
        [sys.executable, "-c", _FLAT], env=env, capture_output=True, text=True, check=True
    )
    ungrouped, grouped = out.stdout.strip().splitlines()
    assert ungrouped == "[{'r': None}]", out.stderr
    assert grouped == "[\"{'k': 0, 'r': None}\", \"{'k': 1, 'r': None}\"]", out.stderr


def test_an_infinite_side_raises():
    rows = pa.table({"k": ["a", "a"], "x": [1.0, math.inf], "y": [1, 2]})
    con = connect()
    put_table(con, "t", rows)
    plan = written_plan(plan_json(con, T.group_by("k").aggregate(c=T.x.cov(T.y))))
    with pytest.raises(Exception, match="of an infinity"):
        run_plan(con, plan, "polars", tie_free=False)


@pytest.mark.parametrize("how", ["sample", "pop"])
def test_a_window_covariance_or_correlation_is_refused(how):
    """No path writes `COVAR_*` or `CORR` over a window: Lean's model has no window form of
    them, so the guard (ruling 374, C1) has no frame to miss and the plan is refused before
    any engine reads it."""
    con = connect()
    put_table(con, "t", ROWS)
    for e in (
        T.mutate(r=T.x.corr(T.y).over(group_by="k")),
        T.mutate(r=T.x.cov(T.y, how=how).over(group_by="k")),
    ):
        with pytest.raises(UnsupportedError, match="unsupported window function"):
            written_plan(plan_json(con, e))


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
def test_a_spread_outside_the_range_raises(sx, sy):
    # Ruling 520 (#5191): the engine's value there is 0.0, or off by digits, under a
    # proved verdict; the reference has a number.
    con, plan = _corr_plan(sx, sy)
    with pytest.raises(Exception, match="each spread and their product lie in the range"):
        run_plan(con, plan, "polars", tie_free=False)


@pytest.mark.parametrize(("sx", "sy"), [(1.0, 1.0), (1e-120, 1.0), (1e-100, 1e100)])
def test_a_spread_inside_the_range_keeps_the_engines_value(sx, sy):
    con, plan = _corr_plan(sx, sy)
    got = run_plan(con, plan, "polars", tie_free=False).to_pylist()[0]["r"]
    assert math.isclose(got, RIGHT, rel_tol=1e-9)
