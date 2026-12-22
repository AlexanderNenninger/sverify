"""The checker's `--raises` and `--assumed` see what the plan runs into (#4441):
a double aggregate IEEE makes NaN from numbers raises (W26), and the plan
below a window is checked (W28)."""

import json

import ibis
import pytest

from sverify._lean_eval import inline_tables, lean_assumed, lean_values
from sverify.ibis_substrait import to_substrait
from sverify.testing import LeanRaised

INF = float("inf")
T = ibis.table({"g": "int64", "x": "float64"}, name="t")


def plan(expr, rows) -> str:
    return json.dumps(inline_tables(json.loads(json.dumps(to_substrait(expr))), {"t": rows}))


@pytest.mark.parametrize("agg", ["sum", "mean", "var"])
def test_a_double_aggregate_of_both_infinities_raises(agg):
    """W26: `SUM`, `AVG` and `VARIANCE` of `+∞` and `-∞` are NaN in IEEE, and the
    reference raises (D37). The checker returned the NaN."""
    with pytest.raises(LeanRaised):
        lean_values(plan(T.aggregate(s=getattr(T.x, agg)()), [(1, INF), (1, -INF)]))


def test_infinities_in_different_groups_do_not_raise():
    """The domain error is per group: `+∞` in one and `-∞` in another sum to `±∞`."""
    rows = lean_values(
        plan(T.group_by("g").aggregate(s=T.x.sum()).order_by("g"), [(1, INF), (2, -INF)])
    )
    assert rows == [(1, INF), (2, -INF)]


def test_an_overflow_below_a_window_is_assumed():
    """W28: `--assumed` stopped at a window, and missed the overflow under it."""
    y = T.mutate(y=T.x * 10.0)
    rows = [(1, 1e308), (1, 2.0)]
    below = lean_assumed(plan(y, rows))
    assert below is not None
    assert lean_assumed(plan(y.mutate(rn=ibis.row_number().over(order_by=y.y)), rows)) == below


@pytest.mark.parametrize("zero", [0.0, -0.0], ids=["+0", "-0"])
def test_a_negative_zero_does_not_hide_an_aggregate_overflow(zero):
    """W10: a `-0.0` among the values read as not finite, so `--assumed`
    missed the overflow of `1.7e308 + 1.7e308`, which it reported beside `+0.0`."""
    rows = [(1, 1.7e308), (1, 1.7e308), (1, zero)]
    assert lean_assumed(plan(T.aggregate(s=T.x.sum()), rows)) is not None
