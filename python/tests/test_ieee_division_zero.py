"""IEEE division by a zero raises under every semantics (D76's second part,
U-2026-11-29-d76-division-nonzero, ruling 306 (b)): its `±∞` would tell the two
zeros apart. DuckDB SQL `x / y` of doubles under `semantics="duckdb"` then
requires a nonzero divisor, as the default semantics does, and a `NULLIF(y, 0)`
divisor still verifies."""

from __future__ import annotations

import json

import ibis
import pytest

import sverify as sv
from sverify._lean_eval import inline_tables, lean_values
from sverify.testing import LeanRaised
from sverify_duckdb.sql import lift_duckdb as lift

T = ibis.table({"x": "float64", "y": "float64"}, name="t")
SCHEMAS = {"t": T.schema()}


def _needs_nonzero(report: sv.Report) -> bool:
    """Does the report infer a nonzero divisor (`y != 0.0`)?"""
    return any(n.issue is not None and n.issue.kind == "division by zero" for n in report.needs)


def _run(sql: str, semantics: str, rows: list[tuple[float, float]]) -> list:
    plan = lift(sql, SCHEMAS, semantics).plan
    return [r[0] for r in lean_values(json.dumps(inline_tables(plan, {"t": rows})))]


@pytest.mark.parametrize("semantics", ["duckdb", "portable"])
@pytest.mark.parametrize("y", [0.0, -0.0])
def test_a_double_divided_by_a_zero_raises(semantics, y):
    with pytest.raises(LeanRaised, match="divByZero"):
        _run("SELECT x / y AS r FROM t", semantics, [(1.0, y)])


@pytest.mark.parametrize("semantics", ["duckdb", "portable"])
def test_a_nonzero_divisor_divides(semantics):
    assert _run("SELECT x / y AS r FROM t", semantics, [(1.0, 2.0), (-3.0, 4.0)]) == [0.5, -0.75]


def test_duckdbs_infinity_over_infinity_is_still_nan():
    [r] = _run("SELECT x / y AS r FROM t", "duckdb", [(float("inf"), float("-inf"))])
    assert r != r


@pytest.mark.parametrize("semantics", ["duckdb", "portable"])
def test_division_by_a_column_needs_a_nonzero_divisor(semantics):
    report = sv.verify("SELECT x / y AS r FROM t", tables={"t": T}, semantics=semantics)
    assert _needs_nonzero(report), semantics


@pytest.mark.parametrize("semantics", ["duckdb", "portable"])
def test_a_nullif_divisor_verifies(semantics):
    report = sv.verify(
        "SELECT x / NULLIF(y, 0) AS r FROM t",
        tables={"t": T},
        semantics=semantics,
    )
    assert not _needs_nonzero(report), semantics
    assert _run("SELECT x / NULLIF(y, 0) AS r FROM t", semantics, [(1.0, 0.0), (1.0, -0.0)]) == [
        None,
        None,
    ]
