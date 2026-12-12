"""PROVED covers every result the reference allows (ruling 377, #3099). In a
plan with an open measure (`QUANTILE_CONT`, `MEDIAN`), the checker proves the
postconditions, keys and column facts there (`allowed`, `facts_allowed`, D1);
an answer that does not say so fails closed with `open_measure`."""

from __future__ import annotations

import json

import pytest

import sverify as sv
from sverify import contracts
from sverify.cli._explain import CODES

_T = {"t": {"g": "INTEGER NOT NULL", "x": "DOUBLE NOT NULL"}}
_REQ = {"t": ["x >= 0", "x <= 0.1"]}
_ENSURES = ["q <= 0.1 OR q IS NULL", "unique(g)"]


def _quantile() -> sv.Report:
    """The audit's repro: a run may give any double between the two
    neighbours, and the bound holds for each."""
    return sv.verify(
        "SELECT g, quantile_cont(x, 0.3) AS q FROM t GROUP BY g",
        tables=_T,
        requires=_REQ,
        ensures=[_ENSURES[0], sv.unique("g")],
        counterexamples=0,
    )


def _labels(r: sv.Report) -> list[str]:
    """The report's postconditions: one per requested condition, in order,
    so a check over them cannot pass on none."""
    return [c.label for c in r.ensures]


def test_a_postcondition_and_a_key_on_a_quantile_are_proved() -> None:
    r = _quantile()
    assert r.verdict != sv.Verdict.UNPROVED
    assert _labels(r) == _ENSURES
    assert all(c.proved and c.allowed for c in r.ensures)


def test_an_answer_that_does_not_say_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    """An older checker's answer: no `allowed` and no `facts_allowed`."""
    real = contracts.run_checker

    def old(args, text):
        code, out, err = real(args, text)
        if args == ("--contract",):
            answer = json.loads(out)
            answer.pop("facts_allowed", None)
            for e in (*answer["ensures"], *answer["keys"]):
                e.pop("allowed", None)
            out = json.dumps(answer)
        return code, out, err

    monkeypatch.setattr(contracts, "run_checker", old)
    r = _quantile()
    assert r.verdict == sv.Verdict.UNPROVED
    assert _labels(r) == _ENSURES
    for c in r.ensures:
        assert not c.proved and c.reason == "open_measure"
        assert "`quantile_cont(x)`" in c.why
    assert r.facts == {} and r._no_facts
    assert "open_measure" in CODES


def test_a_plan_without_an_open_measure_keeps_its_proof() -> None:
    r = sv.verify(
        "SELECT g, sum(x) AS s, avg(x) AS a FROM t GROUP BY g",
        tables=_T,
        requires=_REQ,
        ensures=["s >= 0", sv.unique("g")],
        counterexamples=0,
    )
    assert r.verdict != sv.Verdict.UNPROVED
    assert _labels(r) == ["s >= 0", "unique(g)"]
    assert all(c.proved for c in r.ensures)


def test_a_plan_with_an_open_measure_keeps_its_column_facts() -> None:
    """Ruling 383: an open plan's facts come from the analysis without window
    keys, which covers every allowed result, so a median's bounds and a
    count's NOT NULL stay."""
    r = sv.verify(
        "SELECT g, median(x) AS m, count(*) AS n FROM t GROUP BY g",
        tables=_T,
        requires=_REQ,
        counterexamples=0,
    )
    assert r._no_facts is None and "no column facts" not in str(r).lower()
    assert {"m", "n"} <= set(r.facts)
    assert not r.output["n"].nullable
