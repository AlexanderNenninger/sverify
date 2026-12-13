"""An observation of exact doubles is met only where an engine's verdict says
so: an answer whose engines section is missing or empty fails closed (#3099),
and the engines are the checker's, whatever is installed (#3652)."""

from __future__ import annotations

from dataclasses import replace

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify import _engines, routes
from sverify._lean_tables import checker_engines


def _exact_doubles() -> sv.Report:
    t = ibis.table({"x": "float64"}, name="t")
    return sv.verify(
        t.select(y=t.x * 2.0),
        requires={"t": [_.x.between(0, 1)]},
        ensures=[_.y >= 0, sv.equivalent(floats="exact")],
        counterexamples=0,
    )


def _with_engines(report: sv.Report, engines: dict | None) -> sv.Report:
    out = replace(report, _engines=engines)
    out._floats_on = routes.floats_on(out)
    return out


def test_an_empty_engines_section_fails_closed() -> None:
    report = _exact_doubles()
    for engines in ({}, None):
        broken = _with_engines(report, engines)
        assert broken.floats_unmet is not None
        assert "the checker gave no verdict on duckdb" in broken.floats_unmet
        assert broken.verdict == sv.Verdict.UNPROVED


def test_an_engine_missing_from_the_section_is_not_judged_met() -> None:
    report = _exact_doubles()
    engines = dict(report._engines or {})
    assert "duckdb" in engines
    only = _with_engines(report, {"duckdb": engines["duckdb"]})
    assert only._floats_on["duckdb"] == report._floats_on["duckdb"]
    assert set(only._floats_on) == set(checker_engines())
    for e in set(only._floats_on) - {"duckdb"}:
        assert only._floats_on[e] == [f"the checker gave no verdict on {e}"]


@pytest.mark.parametrize("installed", [("polars",), ("spark",), ()])
def test_the_verdict_does_not_depend_on_the_installed_engines(monkeypatch, installed) -> None:
    """Ruling 409: the same checker answer gives the same portable verdict, its
    float lens included, with DuckDB installed or not. The answer here has DuckDB
    meet exact doubles and Polars and Spark miss them, the case that flipped."""
    report = _exact_doubles()
    engines = dict(report._engines or {})
    assert {"duckdb", "polars", "spark"} <= set(engines)
    missed = {"floats_added": [{"code": "threshold"}]}
    answer = {e: {**v, **missed} if e != "duckdb" else v for e, v in engines.items()}
    everything = _with_engines(report, answer)
    assert everything._floats_on["duckdb"] == [] and everything.floats_unmet is None
    found = {e: t for e, t in _engines.translations().items() if e in installed}
    monkeypatch.setattr(_engines, "translations", lambda: found)
    monkeypatch.setattr(routes, "translations", lambda: found)
    some = _with_engines(report, answer)
    assert some._floats_on == everything._floats_on
    assert some.floats_unmet == everything.floats_unmet
    assert some.verdict == everything.verdict
    assert set(some._floats_on) == {"duckdb", "polars", "spark"}
