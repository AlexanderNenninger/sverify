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


# -- under an engine's own semantics (#6654, ruling 667) -----------------------

OWN = ("duckdb", "polars")


def _own(semantics: str, column, floats) -> sv.Report:
    t = ibis.table({"g": "int64", "x": "float64"}, name="t")
    return sv.verify(
        column(t),
        requires={"t": [_.x.notnull(), _.x.between(-1, 1), sv.max_rows(100)]},
        ensures=[sv.equivalent(floats=floats, zeros="canon")],
        semantics=semantics,
        counterexamples=0,
    )


def _sum(t):
    return t.group_by("g").aggregate(s=t.x.sum())


@pytest.mark.parametrize("semantics", OWN)
@pytest.mark.parametrize("floats", ["exact", sv.within(rel=1e-6), sv.within(abs=1e-15)], ids=str)
def test_a_sum_of_doubles_misses_what_its_bound_does_not_give(semantics, floats) -> None:
    report = _own(semantics, _sum, floats)
    assert report.verdict == sv.Verdict.UNPROVED
    assert report.floats_unmet is not None and "s is within" in report.floats_unmet
    route = report.route("polars" if semantics == "polars" else "duckdb")
    assert route.refused and "the lenses' " in str(route.why)


def _by(t, key):
    """`key` of each `g`, as a group key of its own."""
    s = t.group_by("g").aggregate(k=key(t))
    return s.group_by("k").aggregate(n=s.count())


#: Queries that pass a sum or a mean on, most of them as a group key.
PASSED_ON = {
    "a key": lambda t: _by(t, lambda t: t.x.sum()).select(s="k"),
    "a mean as a key": lambda t: _by(t, lambda t: t.x.mean()).select(s="k"),
    "a scaled sum as a key": lambda t: _by(t, lambda t: t.x.sum() * 3.0).select(s="k"),
    "distinct": lambda t: _sum(t).distinct(),
    "a union": lambda t: ibis.union(_sum(t), _sum(t.filter(t.x > 0)), distinct=True),
    "a join": lambda t: t.select("g").distinct().join(_sum(t), "g").select("g", "s"),
    "the largest key": lambda t: _by(t, lambda t: t.x.sum()).aggregate(s=_.k.max()),
    "a list of keys": lambda t: _by(t, lambda t: t.x.sum()).aggregate(s=_.k.collect()),
    "a sum of keys": lambda t: _by(t, lambda t: t.x.sum()).aggregate(s=_.k.sum()),
}


@pytest.mark.parametrize("semantics", OWN)
@pytest.mark.parametrize("form", PASSED_ON)
def test_a_sum_that_is_passed_on_keeps_its_error(semantics, form) -> None:
    """`GROUP BY s` gives the engine's own sum: 0.5 for 0.5000000000000001."""
    for floats in ("exact", sv.within(abs=1e-30)):
        report = _own(semantics, PASSED_ON[form], floats)
        assert report.verdict == sv.Verdict.UNPROVED
        assert report.floats_unmet is not None and "s " in report.floats_unmet


@pytest.mark.parametrize("semantics", ["portable", *OWN])
@pytest.mark.parametrize(
    "key", [lambda t: t.x.max(), lambda t: t.x.min() * 2.0], ids=["max", "twice the min"]
)
def test_an_exact_key_stays_exact(semantics, key) -> None:
    report = _own(semantics, lambda t: _by(t, key).select(s="k"), "exact")
    assert report.verdict == sv.Verdict.PROVED, str(report)


@pytest.mark.parametrize("semantics", OWN)
def test_a_tolerance_above_the_sums_bound_is_met(semantics) -> None:
    report = _own(semantics, _sum, sv.within(abs=1e-6))
    assert report.verdict == sv.Verdict.PROVED, str(report)
    assert report.floats_unmet is None
    assert _own(semantics, _sum, "plan")._floats_on == {}


@pytest.mark.parametrize("semantics", OWN)
def test_scalar_operations_on_exact_doubles_stay_exact(semantics) -> None:
    report = _own(semantics, lambda t: t.select(y=t.x * 2.0), "exact")
    assert report.verdict == sv.Verdict.PROVED, str(report)
    assert all(not ps for ps in report._floats_on.values())


def _in_a_list(t):
    s = _sum(t)
    return s.select("g", s=ibis.array([s.s]))


def _list_of_sums(t):
    return _sum(t).group_by("g").aggregate(s=_.s.collect())


def _list_as_a_key(t):
    s = _sum(t)
    return s.group_by(s=ibis.array([s.s])).aggregate(n=s.count()).select("s")


@pytest.mark.parametrize("semantics", ["portable", *OWN])
@pytest.mark.parametrize("floats", ["exact", sv.within(abs=1e-6)], ids=str)
@pytest.mark.parametrize("column", [_in_a_list, _list_of_sums, _list_as_a_key])
def test_a_sum_inside_a_list_is_asked_too(semantics, floats, column) -> None:
    """The checker bounds no list, so no tolerance is met there (#6668)."""
    report = _own(semantics, column, floats)
    assert report.verdict == sv.Verdict.UNPROVED
    assert report.floats_unmet is not None and "s has no bound" in report.floats_unmet
    assert "max_rows" not in report.floats_unmet
    # Nothing else reads it: the plan's own doubles state nothing.
    plan = _own(semantics, column, "plan")
    assert plan._floats_on == {} and plan.verdict == sv.Verdict.PROVED


@pytest.mark.parametrize("semantics", ["portable", *OWN])
@pytest.mark.parametrize(
    "column",
    [
        lambda t: t.select("g", s=ibis.array([t.x])),
        lambda t: t.group_by("g").aggregate(s=t.x.collect()),
        lambda t: t.group_by("g").aggregate(s=(t.x * 2.0).collect()),
        lambda t: t.group_by("g").aggregate(m=t.x.max()).group_by("g").aggregate(s=_.m.collect()),
        lambda t: t.group_by("g").aggregate(s=t.g.collect()),
    ],
    ids=["[x]", "a list of x", "a list of 2x", "a list of maxima", "a list of integers"],
)
def test_a_list_of_the_sources_doubles_is_exact(semantics, column) -> None:
    report = _own(semantics, column, "exact")
    assert report.verdict == sv.Verdict.PROVED, str(report)


def test_substraits_semantics_is_judged_like_the_portable_one() -> None:
    """It belongs to no engine, so one that meets the doubles is enough."""
    missed = _own("substrait", _sum, "exact")
    assert set(missed._floats_on) == set(checker_engines()) and missed.floats_unmet is not None
    assert "no engine meets the lenses' exact doubles" in str(missed.route("duckdb").why)
    met = _own("substrait", lambda t: t.select(y=(t.x + 2.0).log10()), "exact")
    assert met._floats_on["duckdb"] == [] and met._floats_on["polars"]
    assert met.floats_unmet is None


def test_duckdbs_verdict_taken_to_spark_asks_sparks_doubles() -> None:
    """The report judges DuckDB alone; the run on Spark, which its verdict transfers to, judges
    Spark: refused where the checker's answer has Spark miss the tolerance, or says nothing."""
    pytest.importorskip("pyspark")
    report = _own("duckdb", _sum, sv.within(abs=1e-6))
    assert set(report._floats_on) == {"duckdb"} and report.verdict == sv.Verdict.PROVED
    assert report.route("spark").taken == "transfer", str(report.route("spark").why)
    engines = dict(report._engines or {})
    spark = {k: v for k, v in engines["spark"].items() if k != "floats_added"}
    for answer, why in (
        ({**spark, "floats_added": [{"code": "missed"}]}, "missed on spark"),
        (spark, "the checker gave no verdict on spark's doubles"),
    ):
        other = _with_engines(report, {**engines, "spark": answer})
        assert other.verdict == sv.Verdict.PROVED and not other.route("duckdb").refused
        assert other.route("spark").refused and why in str(other.route("spark").why)


def test_an_own_verdict_is_judged_on_its_engine_alone() -> None:
    """Another engine that meets the tolerance says nothing of DuckDB's doubles."""
    report = _own("duckdb", _sum, "exact")
    assert set(report._floats_on) == {"duckdb"}
    assert "DuckDB doesn't meet the lenses' exact doubles" in str(report.route("duckdb").why)
    engines = {e: {**v, "floats_added": []} for e, v in (report._engines or {}).items()}
    assert _with_engines(report, engines).floats_unmet is None
    for missing in (
        {e: v for e, v in engines.items() if e != "duckdb"},
        {**engines, "duckdb": {k: v for k, v in engines["duckdb"].items() if k != "floats_added"}},
    ):
        assert "the checker gave no verdict on duckdb" in str(
            _with_engines(report, missing).floats_unmet
        )


def test_an_infinity_only_duckdb_rounds_to_is_no_proved_tolerance() -> None:
    """DuckDB's mean of three of these is one step above them, so the product is infinite,
    where the plan's value is the largest double."""
    most = 3.9001979951054198
    report = sv.verify(
        "SELECT max(a * 4.609235575010149e307) AS s FROM (SELECT g, avg(x) AS a FROM t GROUP BY g)",
        tables={"t": {"g": "BIGINT", "x": "DOUBLE"}},
        requires={"t": [f"x IS NOT NULL AND x BETWEEN -{most} AND {most}", sv.max_rows(100)]},
        ensures=[sv.equivalent(floats=sv.within(rel=1e-6))],
        semantics="duckdb",
        counterexamples=0,
    )
    assert report.verdict == sv.Verdict.UNPROVED
    assert "s has no bound on its distance to the plan's value" in str(report.floats_unmet)
