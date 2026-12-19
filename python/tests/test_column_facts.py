"""`Report.facts` as data (#704, ruling 184): `ColumnFacts` agrees with
`Report.output`, rests on the stated preconditions alone under
`on_inferred="error"`, and each of its fields is a postcondition that proves."""

from __future__ import annotations

import math

import ibis
import pytest
from ibis import _

import sverify as sv
from _repo import needs_repo
from sverify.report import ColumnFacts

S = {"s": {"mrr": "BIGINT", "n": "BIGINT"}}


def test_facts_are_data_and_words():
    r = sv.verify("select k, count(*) as c from t group by k", tables={"t": {"k": "VARCHAR"}})
    assert r.facts["c"] == ColumnFacts(nullable=False, lower=1, upper=r.facts["c"].upper)
    assert str(r.facts["c"]) == "an integer ≥ 1"
    assert r.facts["k"].nullable and r.facts["k"].lower is None
    again = sv.Report.from_json(r.to_json())
    assert again.facts == r.facts
    assert {c: str(f) for c, f in again.facts.items()} == {c: str(f) for c, f in r.facts.items()}


def test_nullable_is_one_value_for_facts_and_output():
    """F2: `ColumnFacts.nullable` and `output[c].nullable` agree."""
    t = ibis.table({"a": "int64", "b": "!int64", "s": "string"}, name="t")
    exprs = [
        t.group_by("s").aggregate(n=t.count(), m=t.a.max(), total=t.b.sum()),
        t.select(t.a, x=t.b * 2, y=t.a.fill_null(0), z=t.s.upper()),
    ]
    for e in exprs:
        r = sv.verify(e, requires={"t": [_.a >= 0, _.a < 1000, _.b >= 0, _.b < 1000]})
        assert {c: f.nullable for c, f in r.facts.items()} == {
            c: t.nullable for c, t in r.output.items() if c in r.facts
        }


def test_facts_rest_on_the_stated_preconditions_under_error():
    """F1: with a needed precondition, no fact rests on an inferred bound."""
    sql, req = "select mrr * 12 as arr from s", {"s": ["mrr >= 0"]}
    r = sv.verify(sql, tables=S, requires=req)
    assert r.needs
    alone = sv.verify(sql, tables=S, requires=req, on_inferred="off")
    assert r.facts == alone.facts
    assert r.output == alone.output
    # Without the bound, `arr` reaches past BIGINT's range: no upper bound.
    assert r.facts["arr"].upper is None
    assumed = sv.verify(sql, tables=S, requires=req, on_inferred="ignore")
    assert assumed.facts["arr"].upper is not None


def _as_ensures(c: str, f: ColumnFacts) -> list:
    col = _[c]
    out = [] if f.nullable else [col.notnull()]
    if f.lower is not None:
        out.append(col.isnull() | (col >= f.lower))
    if f.upper is not None:
        out.append(col.isnull() | (col <= f.upper))
    return out


def _cases():
    pytest.importorskip("sverify_dev")
    from sverify_dev.coverage import CASES

    return [c for c in CASES if c.expected == "verified"]


@needs_repo
@pytest.mark.slow
def test_each_fact_is_a_postcondition_that_proves():
    """F3: over the coverage cases, every field of every column's facts
    proves when given as `ensures`."""
    failed = []
    for case in _cases():
        expr = case.build()
        r = sv.verify(expr, counterexamples=0)
        ensures = []
        for c, f in r.facts.items():
            if isinstance(f.lower, float) and not math.isfinite(f.lower):
                failed.append((case.label, c, "an infinite bound"))
            try:
                ensures += _as_ensures(c, f)
            except Exception as e:  # noqa: BLE001 - a bound Ibis cannot write
                failed.append((case.label, c, repr(e)))
        if not ensures:
            continue
        try:
            again = sv.verify(expr, ensures=ensures, counterexamples=0)
        except Exception as e:  # noqa: BLE001 - reported with the case
            failed.append((case.label, "ensures", repr(e)))
            continue
        failed += [(case.label, e.label, e.why) for e in again.ensures if not e.proved]
    assert not failed, failed


def test_a_bound_at_the_types_edge_is_none_on_its_own_side() -> None:
    """An integer or decimal bound at the type's limit says nothing the type
    does not, on its own side only; a time-zoned timestamp's bound is UTC."""
    from datetime import UTC, datetime

    import ibis.expr.datatypes as dt

    from sverify.report import _bound_value

    top = 2**63 - 1
    assert _bound_value(top, {}, dt.int64, upper=True) is None
    assert _bound_value(top, {}, dt.int64, upper=False) == top
    dec = {"decimal": {"precision": 5, "scale": 2}}
    assert _bound_value(99999, dec, dt.Decimal(5, 2), upper=True) is None
    assert str(_bound_value(99999, dec, dt.Decimal(5, 2), upper=False)) == "999.99"
    utc = _bound_value(0, {}, dt.Timestamp(timezone="UTC"), upper=False)
    assert utc == datetime(1970, 1, 1, tzinfo=UTC)


def test_a_bound_past_the_types_other_edge_is_none() -> None:
    """A lower bound past the type's greatest value, or an upper bound below
    its least, holds of no value of the type (an output that always raises,
    `now() + 10**12` seconds): it is None, never an overflow (ruling 436 V1)."""
    import ibis.expr.datatypes as dt

    from sverify.report import _bound_value

    past = 937864403200000000  # microseconds: past 9999-12-31
    assert _bound_value(past, {}, dt.Timestamp(), upper=False) is None
    assert _bound_value(-past, {}, dt.Timestamp(), upper=True) is None
    assert _bound_value(10**7, {}, dt.date, upper=False) is None  # days
    assert _bound_value(-(10**7), {}, dt.date, upper=True) is None


def test_output_is_nullable_where_ibis_types_a_nullable_column_non_null():
    """#4327: Ibis types `lag()` of a non-NULL column as non-NULL; its first
    row is NULL, and the output says so."""
    t = ibis.table({"x": "!int64"}, name="t")
    r = sv.verify(t.select("x", prev=t.x.lag().over(order_by=t.x)), on_inferred="off")
    assert str(r.output["prev"]) == "int64" and str(r.output["x"]) == "!int64"
    assert r.facts["prev"].nullable
