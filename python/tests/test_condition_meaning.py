"""The verdict on each postcondition under an engine's own profile (`Meaning.ensures`,
`Meaning.keys` and `Meaning.of`, #6507)."""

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


@pytest.mark.parametrize("semantics", ["spark", "duckdb"])
def test_an_open_option_leaves_what_it_does_not_reach_proved(semantics: str) -> None:
    """`max_rows` is no condition of the checker's verdict and has none."""
    r = _report(TOTAL, semantics)
    assert r.meaning is not None and "sum_order" in r.meaning.open
    assert r.meaning.of(r.ensures) == [CLEAN, None, CLEAN]


def test_an_open_option_that_picks_the_rows_reaches_every_condition() -> None:
    r = _report(TOTAL.filter(TOTAL.total > 1).select("id"))
    assert r.meaning is not None
    row, _, key = r.meaning.of(r.ensures)
    assert row is not None and row == key and not row.proved
    assert row.tainted_by == r.meaning.open


def test_an_open_sort_order_leaves_every_condition_unproved_and_names_none() -> None:
    """The order of what is sorted stays a matter of the whole plan (ruling 575)."""
    r = _report(T.order_by("xs").limit(3).select("id"))
    assert r.meaning is not None and "list_null_order" in r.meaning.open
    assert r.meaning.of(r.ensures) == [ConditionMeaning(False), None, ConditionMeaning(False)]


def test_a_saved_report_keeps_the_verdicts() -> None:
    r = _report(TOTAL.filter(TOTAL.total > 1).select("id"))
    back = sv.Report.from_json(r.to_json())
    assert r.meaning is not None and back.meaning is not None
    assert (back.meaning.ensures, back.meaning.keys) == (r.meaning.ensures, r.meaning.keys)
    # Which one is which needs the conditions as they were given.
    assert back.meaning.of(back.ensures) == [None] * 3
