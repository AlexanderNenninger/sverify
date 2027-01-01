"""The checker's verdict per engine (`"engines"`, `SubstraitLean/Realize.lean`,
#1166), which `sverify.routes` reads: the class over the options the proof
depends on, its evidence and what it rests on, the transfer check, and
whether the result comes out of a sort.
"""

from __future__ import annotations

import json
from typing import cast

import ibis
import ibis.expr.types as ir
import pytest
from ibis import _

import sverify as sv

T = ibis.table({"k": "int64", "a": "int64", "b": "int64", "x": "float64", "s": "string"}, name="t")
BOUNDED = {"t": [_.a.between(0, 1000), _.b.between(1, 100), _.x.between(0, 1)]}
CAPPED = {"t": [*BOUNDED["t"], sv.max_rows(1000)]}

CASES = {
    "projection": (T.select("k", "a"), BOUNDED),
    "int division": (T.select(q=T.a // T.b, m=T.a % T.b), BOUNDED),
    "int sum": (T.group_by("k").aggregate(s=T.a.sum()), CAPPED),
    "double sum": (T.group_by("k").aggregate(s=T.x.sum()), CAPPED),
    "double mean": (T.group_by("k").aggregate(m=T.x.mean()), CAPPED),
    "filter on a double sum": (
        T.group_by("k").aggregate(s=T.x.sum()).filter(_.s > 500),
        CAPPED,
    ),
    "sort, nulls stated": (T.order_by([ibis.asc("a", nulls_first=True), "k"]), BOUNDED),
    "sort, nulls unstated": (T.order_by(["a", "k"]), BOUNDED),
    "string length": (T.select(n=T.s.length()), BOUNDED),
    "double division": (T.select(r=T.x / (T.b.cast("float64") + 0.5)), BOUNDED),
    # `b + 0.5` is a decimal, divided by as a double (ruling 549).
    "division by a decimal": (T.select(r=T.x / (T.b + 0.5)), BOUNDED),
}

#: Each case's class per engine: exact, observed, after a shim, or refused.
#: A threshold filter on a double sum runs with its margin check (#929), a
#: precondition on the data, in place of #568's refusal.
EXPECTED = {
    "projection": {"duckdb": "exact", "polars": "exact", "spark": "exact"},
    "int division": {"duckdb": "exact", "polars": "shim", "spark": "exact"},
    "int sum": {"duckdb": "exact", "polars": "exact", "spark": "shim"},
    "double sum": {"duckdb": "observed", "polars": "observed", "spark": "observed"},
    "double mean": {"duckdb": "observed", "polars": "observed", "spark": "observed"},
    "filter on a double sum": {"duckdb": "observed", "polars": "observed", "spark": "observed"},
    "sort, nulls stated": {"duckdb": "exact", "polars": "exact", "spark": "exact"},
    "sort, nulls unstated": {"duckdb": "exact", "polars": "exact", "spark": "exact"},
    "string length": {"duckdb": "exact", "polars": "exact", "spark": "exact"},
    "double division": {"duckdb": "exact", "polars": "shim", "spark": "exact"},
    "division by a decimal": {"duckdb": "exact", "polars": "shim", "spark": "shim"},
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_the_checker_s_verdict(case: str) -> None:
    """Each case's verdict, as the routes read it: the class per engine."""
    expr, requires = CASES[case]
    report = sv.verify(expr, requires=requires)
    got = {e: v["class"] for e, v in (report._engines or {}).items() if v["profile"]}
    assert got == EXPECTED[case], case


def test_the_checker_says_whether_the_result_is_sorted() -> None:
    sorted_ = sv.verify(T.order_by("k").select("k", "a"), requires=BOUNDED)
    unsorted = sv.verify(T.select("k", "a"), requires=BOUNDED)
    assert (sorted_._sorted, unsorted._sorted) == (True, False)


def test_the_checker_s_transfer_is_its_own_check() -> None:
    """`"transfer"` per source profile matches `substrait-check --transfer`
    on the plan's reads (`transferB`)."""
    report = sv.verify(CASES["int division"][0], requires=BOUNDED)
    engines = report._engines or {}
    assert engines["polars"]["transfer"]["duckdb"]["ok"] is False
    failed = {f["option"] for f in engines["polars"]["transfer"]["duckdb"]["failures"]}
    assert "division_type" in failed


def test_the_verdict_says_what_it_rests_on() -> None:
    """The class and the sort are computed, not proved (#900); the guard-free
    theorem is named per engine; an option without a row makes the evidence
    tested, and the block names it."""
    report = sv.verify(CASES["int division"][0], requires=BOUNDED)
    engines = report._engines or {}
    assert report._sorted is False
    for e, v in engines.items():
        assert v["class_basis"] == "computed", e
        assert isinstance(v["issues"], list) and isinstance(v["without_row"], list), e
        if v["without_row"]:
            assert v["evidence"] == "tested", e
    assert engines["polars"]["guard_free_theorem"] == "Rel.polars_sound_divided"
    assert engines["duckdb"]["guard_free_theorem"] is None


def _checker_out(monkeypatch: pytest.MonkeyPatch, expr, **kw) -> dict:
    """The checker's answer to the first `--contract` request `verify`
    sends, before it adds any inferred precondition."""

    from sverify import contracts

    seen: list[dict] = []
    real = contracts.run_checker

    def spy(args, text):
        code, out, err = real(args, text)
        if args == ("--contract",):
            seen.append(json.loads(out))
        return code, out, err

    monkeypatch.setattr(contracts, "run_checker", spy)
    sv.verify(expr, **kw)
    return seen[0]


def test_the_checker_says_which_issues_are_assumed(monkeypatch: pytest.MonkeyPatch) -> None:
    """A SUM that may leave its type and a double that may overflow to ±∞ are
    assumed and checked on the data (`Issue.assumed`, #575); the checker says
    so per issue, and its `proved` does not count them (#1088)."""
    expr = T.group_by("k").aggregate(s=T.a.sum(), p=(T.x * T.x).sum())
    out = _checker_out(monkeypatch, expr, on_inferred="ignore")
    kinds = {i["kind"]: i["assumed"] for i in out["issues"]}
    assert kinds["SUM overflow"] is True
    assert kinds["overflow to infinity"] is True


def test_an_overflow_to_infinity_is_the_reference_s_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """Under DuckDB's semantics a double that overflows gives ±∞, as DuckDB
    does: the checker reports no issue for it (#575). Under Polars's, whose run
    is the portable route though its table also chooses ±∞, the reference's
    issue stays (`Request.underReference`, ruling 451)."""
    expr = T.select(y=T.x * T.x)
    kinds = {
        semantics: {
            i["kind"]
            for i in _checker_out(monkeypatch, expr, semantics=semantics, on_inferred="ignore")[
                "issues"
            ]
        }
        for semantics in ("portable", "duckdb", "polars")
    }
    assert "overflow to infinity" in kinds["portable"]
    assert "overflow to infinity" not in kinds["duckdb"]
    assert "overflow to infinity" in kinds["polars"]


def test_an_engine_profile_keeps_the_reference_s_issues(monkeypatch: pytest.MonkeyPatch) -> None:
    """Under an engine's own profile the report keeps the reference's verdict,
    which runs rest on, labelled so, with the reference's issues, the overflow
    to ±∞ among them (ruling 152 F1); the verdict under the profile is
    `meaning` (#2545, ruling 308, V1)."""
    pytest.importorskip("sverify_polars")
    expr = T.select(y=T.x * T.x)
    out = _checker_out(monkeypatch, expr, semantics="polars", on_inferred="ignore")
    assert out.get("profile") == "reference" and "pending" not in out
    assert out["meaning"]["profile"] == "polars"
    assert "overflow to infinity" in {i["kind"] for i in out["issues"]}


def test_an_engine_without_a_profile_gets_a_verdict(monkeypatch) -> None:
    """An engine with no profile in the checker (a plugin's from outside):
    the translation's tests stand for the plan, and the checker says so
    (#1166)."""
    from sverify import routes

    found = routes.translations()
    monkeypatch.setattr(routes, "translations", lambda: {**found, "outside": "its translation"})
    report = sv.verify(CASES["projection"][0], requires=BOUNDED)
    v = (report._engines or {})["outside"]
    assert (v["class"], v["evidence"], v["profile"]) == ("exact", "tested", False)
    assert v["tested_because"] == ["no_profile"]


def test_the_translated_evidence_says_why_it_is_tested() -> None:
    report = sv.verify(CASES["projection"][0], requires=BOUNDED)
    for e, v in (report._engines or {}).items():
        assert isinstance(v["tested_because"], list), e
        proved = v["evidence"] == "proved" and not v["tested_because"]
        assert v["translated_evidence"] == ("proved" if proved else "tested"), e


WIDE = {"t": [_.x.between(-1000, 1000)]}

#: A column computed from `x`, and the engines whose own bound is proved; none where some engine
#: gives no bound. DuckDB states no ulps for these functions, and its zero error holds only on the
#: host that checked the plan (ruling 646). Polars states them for the logarithms.
OWN_BOUND = {
    "sin": (T.x.sin(), ["spark"]),
    "cos": (T.x.cos(), ["spark"]),
    "atan": (T.x.atan(), ["spark"]),
    "sin of NULL": (cast(ir.FloatingScalar, ibis.null("float64")).sin(), None),
    "a sum with an exact column": (T.x.sin() + 1.0, None),
    "an exact column": (T.x + 1.0, ["duckdb", "polars", "spark"]),
    "sin of an inexact argument": (T.x.sin().sin(), None),
    "atan2": (T.x.atan2(T.x + 2000.0), None),
    "pow": ((T.x + 2000.0) ** 0.5, None),
}


@pytest.mark.parametrize("case", sorted(OWN_BOUND))
def test_an_engine_s_label_reads_its_own_bound(monkeypatch, case: str) -> None:
    """A column's bound counts as proved on an engine that states its ulps, whatever the others
    state, and in the portable report only where every engine's is (#6093, ruling 646)."""
    from sverify import routes

    column, expected = OWN_BOUND[case]
    found = routes.translations()
    monkeypatch.setattr(routes, "translations", lambda: {**found, "outside": "its translation"})
    report = sv.verify(T.select("k", y=column), requires=WIDE)
    verdicts = report._engines or {}
    outside = verdicts["outside"]["epsilon"]["y"]
    engines = {e: v for e, v in verdicts.items() if v["profile"]}
    assert sorted(engines) == ["duckdb", "polars", "spark"]
    portable = (report._epsilon or {})["y"]
    if expected is None:
        assert all(v["epsilon"]["y"]["unbounded"] for v in engines.values())
        assert outside["unbounded"] and portable["unbounded"]
        return
    bounds = {e: v["epsilon"]["y"]["bounds"]["abs"] for e, v in engines.items()}
    assert sorted(e for e, b in bounds.items() if b["proved"]) == expected
    assert portable["bounds"]["abs"]["proved"] == (len(expected) == len(engines))
    # One bound for every engine, the largest; an engine without a profile has none for a double
    # that the plan computes, not even a zero (#6888).
    assert len({b["value"] for b in [*bounds.values(), portable["bounds"]["abs"]]}) == 1
    assert outside["unbounded"]


@pytest.mark.parametrize("semantics", sv.contracts.semantics_names())
def test_a_verdict_under_another_profile_is_refused_on_receipt(
    monkeypatch: pytest.MonkeyPatch, semantics: str
) -> None:
    """The checker labels its verdict with the profile it was checked under:
    `"substrait"` under Substrait, the reference's elsewhere (an engine's own
    verdict comes as `meaning`). `verify` compares the label as the answer
    arrives, under every semantics, so a verdict under another profile is
    never read as this one (#4005)."""
    from sverify import contracts

    real = contracts.run_checker
    wrong = "reference" if semantics == "substrait" else "substrait"

    def relabelled(args, text):
        code, out, err = real(args, text)
        if args == ("--contract",):
            out = json.dumps({**json.loads(out), "profile": wrong})
        return code, out, err

    monkeypatch.setattr(contracts, "run_checker", relabelled)
    with pytest.raises(ValueError, match=f"a verdict under '{wrong}'"):
        sv.verify(CASES["projection"][0], requires=BOUNDED, semantics=semantics)
