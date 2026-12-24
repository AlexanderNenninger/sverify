"""The entries of the functions with a parameter (#5013): `round(x, d)`, a decimal cast by its
scale and `substring` by its length. The checker exports them as cases with holes, and
`sverify.sql.lowering.entry` picks the case and fills the holes. Lean proves that the filled case
is the entry the lowering uses; this ties Python's filling to Lean's own entries."""

from __future__ import annotations

import json
import subprocess
from typing import Any

import pytest

from sverify.engine import checker_path
from sverify.sql import lowering

SUBSTR = "Substrait.BinFn.substr"
ROUND = "Substrait.UnFn.froundTo"


def _samples() -> list[tuple[str, dict[str, Any]]]:
    out = subprocess.run(
        [str(checker_path()), "--family-samples"], capture_output=True, text=True, check=True
    ).stdout
    return [(engine, s) for engine, rows in json.loads(out).items() for s in rows]


def _unmarked(t: Any) -> Any:
    """`t` without `"renders"`, an engine's own data on a template (`Lowering.dtruncMark`)."""
    if isinstance(t, list):
        return [_unmarked(x) for x in t]
    if isinstance(t, dict):
        return {k: _unmarked(v) for k, v in t.items() if k != "renders"}
    return t


def test_a_filled_case_is_the_lowerings_own_entry():
    """At both ends of every case, inside it and just past it."""
    samples = _samples()
    for engine, s in samples:
        got = lowering.entry(engine, s["fn"], s["p"], wrap=s["wrap"])
        assert _unmarked(got) == s["template"], (engine, s["fn"], s["wrap"], s["p"])
    # Both outcomes are sampled, and every start rule of `substring`.
    assert any(s["template"] is None for _, s in samples)
    assert {s["wrap"] for e, s in samples if e == "polars" and s["fn"] == SUBSTR} == {True, False}


@pytest.mark.parametrize(
    ("fn", "wrap", "p"),
    [(ROUND, None, -1), (ROUND, None, 23), (SUBSTR, True, 2**32), (SUBSTR, False, 2**31 + 1)],
)
def test_a_value_in_no_case_is_refused(fn, wrap, p):
    assert lowering.entry("polars", fn, p, wrap=wrap) is None


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
def test_a_call_without_a_length_is_the_engines_own(engine):
    """A case for every value holds a hole, which a call without a value can't fill."""
    template = lowering.entry(engine, SUBSTR, None, wrap=True)
    assert template == {"fn": SUBSTR, "args": [{"field": 0}, {"field": 1}], "n": None}


def test_the_digits_an_engine_rounds_to_are_its_cases_end():
    assert lowering.round_digits("polars") == 22
    assert lowering.round_digits("duckdb") is None
    assert lowering.round_digits("spark") is None


def test_a_hole_without_a_value_is_an_error():
    with pytest.raises(ValueError, match="hole"):
        lowering._fill({"int": {"hole": {"neg": False, "plus": 0}}}, None)
