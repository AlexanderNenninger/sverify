"""`CORR` raises where a side's spread or the product of the two leaves
`[CORR_SPREAD_MIN, CORR_SPREAD_MAX]`, from the data alone (ruling 520, #5191):
there an engine's sums of squares lose their digits or overflow, and its value
is a wrong number or an irrelevant one. Inside, and for a constant side, nothing
changes."""

import json
import math

import duckdb
import ibis
import pytest

from sverify.ibis_substrait import to_substrait_json
from sverify.profiles import CORR_SPREAD_MAX, CORR_SPREAD_MIN
from sverify.sql.core import to_sql
from sverify_duckdb.dialect import DUCKDB

T = ibis.table({"x": "float64", "y": "float64"}, name="t")
XS, YS = [1.0, 3.0, -2.0, 5.0], [2.0, -1.0, 4.0, 1.0]
RIGHT = -0.7775609342489921  # the correlation of XS and YS, exactly


def corr(xs: list[float], ys: list[float], guards: bool) -> float | None:
    plan = json.loads(to_substrait_json(T.aggregate(v=T.x.corr(T.y, how="pop"))))
    con = duckdb.connect()
    con.execute("CREATE TABLE t (x DOUBLE, y DOUBLE)")
    con.executemany("INSERT INTO t VALUES (?, ?)", list(zip(xs, ys, strict=True)))
    return con.execute(to_sql(plan, DUCKDB, guards=guards)).fetchone()[0]  # type: ignore[index]


def scaled(sx: float, sy: float) -> tuple[list[float], list[float]]:
    return [x * sx for x in XS], [y * sy for y in YS]


def test_the_range_is_the_models() -> None:
    assert (CORR_SPREAD_MIN, CORR_SPREAD_MAX) == (2.0**-480, 2.0**468)


@pytest.mark.parametrize("guards", [True, False])
@pytest.mark.parametrize(
    ("sx", "sy"),
    [
        (1e-162, 1e-162),  # DuckDB's clamp gave -1.0 here
        (1e-165, 1e30),  # one side's spread below the range, the product inside
        (1e-100, 1e-100),  # the product below it
        (1e77, 1e77),  # the product above it (Spark and Polars gave 0.0)
        (1e160, 1e-100),  # one side above, the product inside
    ],
)
def test_a_spread_outside_the_range_raises(sx: float, sy: float, guards: bool) -> None:
    with pytest.raises(duckdb.Error, match="overflow to infinity"):
        corr(*scaled(sx, sy), guards)


@pytest.mark.parametrize("guards", [True, False])
@pytest.mark.parametrize(
    ("sx", "sy"), [(1.0, 1.0), (1e-120, 1.0), (1e-100, 1e100), (1e100, 1e-100), (1e-60, 1e-70)]
)
def test_a_spread_inside_the_range_keeps_the_engines_value(
    sx: float, sy: float, guards: bool
) -> None:
    assert math.isclose(corr(*scaled(sx, sy), guards) or math.nan, RIGHT, rel_tol=1e-9)


@pytest.mark.parametrize("guards", [True, False])
def test_a_constant_side_stays_null_at_any_size(guards: bool) -> None:
    for c in (1e-200, 1e200):
        assert corr([c] * 4, YS, guards) is None
        assert corr(XS, [c] * 4, guards) is None
