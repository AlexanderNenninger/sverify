"""`round(x, d)` of a double at a midpoint product on DuckDB (#2825): at 1 to 22
digits DuckDB 2.0.1 lets the exact product decide (duckdb-round-digits-3), where
the reference and `Profile.duckdb` take 2.0.0's `round(x * 10^d) / 10^d`. The
writer writes that formula there, never DuckDB's own call, and `semantics="duckdb"`
refuses those digits."""

from __future__ import annotations

import json
import math
import re

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify._lean_eval import inline_tables, lean_values
from sverify.engine import written_plan
from sverify.errors import UnsupportedError
from sverify.ibis_substrait import to_substrait_json
from sverify.sql.core._base import to_sql
from sverify.sql.lowering import rendered

T = ibis.table({"x": "float64"}, name="t")
# Midpoint products whose stored double is below or above the midpoint.
XS = [2.675, -2.675, 1.005, 0.125, 527.55, 37.485, 858.3095]
# DuckDB's own call at two digits: `round(x, 2)`, the digits a literal.
NATIVE = re.compile(r"round\([^()]*, -?\d+\)", re.IGNORECASE)


def _written(d: int) -> str:
    return to_sql(written_plan(to_substrait_json(T.select(r=T.x.round(d)))), "duckdb")


@pytest.mark.parametrize("d", [1, 2, 3, 15, 22])
def test_the_writer_writes_the_formula_at_one_to_22_digits(d):
    sql = _written(d)
    assert not NATIVE.search(sql), sql


@pytest.mark.parametrize("d", [-1, 23, 30])
def test_the_writer_writes_duckdbs_own_call_elsewhere(d):
    assert NATIVE.search(_written(d)), d


def test_the_digits_are_the_renderings():
    assert rendered("duckdb", "UnFn.froundTo") == range(1, 23)


# NaN and `±∞` stay; a product that overflows keeps the input.
ODD = [math.nan, math.inf, -math.inf, 1.5e308, -0.0]


def _same(a: float, b: float) -> bool:
    return (math.isnan(a) and math.isnan(b)) or (
        a == b and math.copysign(1, a) == math.copysign(1, b)
    )


@pytest.mark.parametrize("d", [1, 2, 3, 22, -2])
def test_duckdb_runs_the_references_value(d):
    xs = XS + ODD
    query = T.select(r=T.x.round(d))
    plan = json.loads(to_substrait_json(query))
    want = [r[0] for r in lean_values(json.dumps(inline_tables(plan, {"t": [(x,) for x in xs]})))]
    con = sv.connect("duckdb")
    con.put("t", pa.table({"x": pa.array(xs, pa.float64())}))
    got = sv.verify(query, counterexamples=0).run(con, "duckdb", unverified=True)
    have = got.column("r").to_pylist()
    assert all(_same(a, b) for a, b in zip(have, want, strict=True)), (d, have, want)


@pytest.mark.parametrize("d", [1, 2, 22])
def test_duckdbs_semantics_refuses_one_to_22_digits_from_ibis_and_sql(d):
    with pytest.raises(UnsupportedError, match="duckdb-round-digits-3"):
        sv.verify(T.select(r=T.x.round(d)), semantics="duckdb")
    with pytest.raises(UnsupportedError, match="duckdb-round-digits-3"):
        sv.verify(f"SELECT round(x, {d}) AS r FROM t", tables={"t": T}, semantics="duckdb")


@pytest.mark.parametrize("d", [0, -1, 23])
def test_duckdbs_semantics_keeps_other_digits(d):
    sv.verify(T.select(r=T.x.round(d)), semantics="duckdb")
    sv.verify(f"SELECT round(x, {d}) AS r FROM t", tables={"t": T}, semantics="duckdb")


def test_portable_keeps_every_digit():
    sv.verify(T.select(r=T.x.round(2)))


def test_a_checker_without_renderings_is_refused(monkeypatch):
    """`rendered` fails closed: an export with no renderings (an older checker)
    raises, so the writer never writes DuckDB's own call at 1 to 22 digits and
    `semantics="duckdb"` never stops refusing them."""
    from sverify.sql import lowering

    rendered.cache_clear()
    monkeypatch.setattr(lowering, "_export", lambda: {"on": []})
    try:
        with pytest.raises(RuntimeError, match="duckdb_renderings"):
            rendered("duckdb", "UnFn.froundTo")
        monkeypatch.setattr(lowering, "_export", lambda: {"duckdb_renderings": []})
        rendered.cache_clear()
        assert rendered("duckdb", "UnFn.froundTo") is None
    finally:
        rendered.cache_clear()
