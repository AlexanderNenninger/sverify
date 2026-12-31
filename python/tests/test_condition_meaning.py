"""The verdict on each postcondition under an engine's own profile (`Postcondition.meaning`,
#6507)."""

from __future__ import annotations

import ibis
import pytest

import sverify as sv
from sverify.types import ConditionMeaning

T = ibis.table({"id": "int64", "f": "float64", "xs": "array<int64>"}, name="t")
TOTAL = T.mutate(total=T.f.sum().over(ibis.window(group_by=T.id)))
CLEAN = ConditionMeaning(proved=True, without_assumed=True)


def _report(plan: ibis.Table, semantics: str = "spark") -> sv.Report:
    return sv.verify(
        plan,
        requires={"t": [T.id.notnull(), sv.unique("id")]},
        ensures=[lambda t: t.id.notnull(), sv.max_rows(3), sv.unique("id")],
        semantics=semantics,  # type: ignore[arg-type]
        counterexamples=0,
    )


def _own(r: sv.Report) -> list[ConditionMeaning | None]:
    return [c.meaning for c in r.ensures]


@pytest.mark.parametrize("semantics", ["spark", "duckdb"])
def test_an_open_option_leaves_what_it_does_not_reach_proved(semantics: str) -> None:
    """`max_rows` is no condition of the checker's verdict and has none."""
    r = _report(TOTAL, semantics)
    assert r.meaning is not None and "sum_order" in r.meaning.open
    assert _own(r) == [CLEAN, None, CLEAN]


def test_an_open_option_that_picks_the_rows_reaches_every_condition() -> None:
    r = _report(TOTAL.filter(TOTAL.total > 1).select("id"))
    assert r.meaning is not None
    row, _, key = _own(r)
    assert row is not None and row == key and not row.proved
    assert row.tainted_by == r.meaning.open


def test_an_open_sort_order_leaves_every_condition_unproved_and_names_none() -> None:
    """The order of what is sorted stays a matter of the whole plan (ruling 575)."""
    r = _report(T.order_by("xs").limit(3).select("id"))
    assert r.meaning is not None and "list_null_order" in r.meaning.open
    assert _own(r) == [ConditionMeaning(False), None, ConditionMeaning(False)]


def test_a_saved_report_keeps_the_verdicts() -> None:
    r = _report(TOTAL.filter(TOTAL.total > 1).select("id"))
    back = sv.Report.from_json(r.to_json())
    assert None not in (_own(r)[0], _own(r)[2])
    assert _own(back) == _own(r)


@pytest.mark.parametrize("semantics", ["spark", "duckdb", "polars"])
def test_a_proof_the_report_takes_back_is_taken_back_under_the_profile(semantics: str) -> None:
    """The proof uses `a IS NOT NULL`, which sverify inferred and nobody stated."""
    t = ibis.table({"id": "int64", "a": "int64"}, name="t")
    r = sv.verify(
        t,
        requires={"t": [t.a.isnull() | (t.a > 0)]},
        ensures=[lambda t: t.a > 0],
        semantics=semantics,  # type: ignore[arg-type]
        counterexamples=0,
    )
    [c] = r.ensures
    assert (c.proved, c.reason) == (False, "needs")
    assert c.meaning is not None
    assert (c.meaning.proved, c.meaning.without_assumed) == (False, False)
