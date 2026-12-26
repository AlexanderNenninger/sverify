"""`--may-raise` on double sums (`Measure.finiteMayOverflow`, ruling 417, amendment B): whether some
order of adding a group's finite values overflows. The criterion has no Lean proof, so these tests
add real doubles near the largest one in every order and tree."""

import json
import math
import sys
from collections.abc import Sequence
from fractions import Fraction
from functools import cache
from itertools import combinations_with_replacement

import ibis
import pytest

from sverify._lean_eval import inline_tables, lean_assumed, lean_may_raise
from sverify.ibis_substrait import to_substrait

INF = float("inf")
MAX = sys.float_info.max
ULP = 2.0**971  # of the largest double
T = ibis.table({"x": "float64"}, name="t")
PLANS = {
    agg: json.dumps(to_substrait(T.aggregate(s=getattr(T.x, agg)()))) for agg in ("sum", "mean")
}

#: Beside each other, two or three of these end just below the largest double or just above it.
VALUES = (
    MAX,
    -MAX,
    MAX / 2,
    -MAX / 2,
    MAX / 2 + ULP / 2,
    2.0**1023,
    -(2.0**1022),
    ULP,
    -ULP / 2,
    1.0,
)
GROUPS = [g for k in (1, 2, 3) for g in combinations_with_replacement(VALUES, k)] + [
    (MAX / 4,) * 4,
    (MAX / 4 + ULP,) * 4,
    (MAX / 2, MAX / 2, ULP / 2, ULP / 2),
    (MAX, -MAX, MAX / 2, -MAX / 2),
    (MAX / 2, MAX / 4, MAX / 8, -MAX),
    (MAX / 3, MAX / 3, MAX / 3, 1.0, 1.0),
]


def may_raise(values: Sequence[float], agg: str = "sum") -> bool:
    plan = inline_tables(json.loads(PLANS[agg]), {"t": [(x,) for x in values]})
    found = lean_may_raise(json.dumps(plan))
    assert found in (None, "overflow to infinity"), found
    return found is not None


def every_sum(values: Sequence[float]) -> frozenset[float]:
    """The results of adding `values` in every order and tree."""

    @cache
    def of(rows: int) -> frozenset[float]:
        if rows.bit_count() == 1:
            return frozenset((values[rows.bit_length() - 1],))
        out: set[float] = set()
        part = (rows - 1) & rows
        while part:
            if part > rows ^ part:  # each split once: addition commutes
                out |= {a + b for a in of(part) for b in of(rows ^ part)}
            part = (part - 1) & rows
        return frozenset(out)

    return of((1 << len(values)) - 1)


def excess(values: Sequence[float]) -> Fraction:
    """By how much the values of one sign, whichever is more, exceed the largest double."""
    exact = [Fraction(x) for x in values]
    pos, neg = sum(x for x in exact if x > 0), -sum(x for x in exact if x < 0)
    return max(pos, neg) - Fraction(MAX)


def larger_sign_first(values: Sequence[float]) -> float:
    """The values of the sign that adds up to more, added one by one."""
    sides = ([x for x in values if x > 0], [x for x in values if x < 0])
    side = max(sides, key=lambda side: abs(sum(map(Fraction, side))))
    total = 0.0
    for x in side:  # `sum` compensates from Python 3.12 on
        total += x
    return total


def test_an_overflow_in_some_order_is_reported() -> None:
    """No overflow in any order where the checker says no. Where it says yes by more than its
    margin, a unit in the last place for each addition, adding the larger sign first overflows."""
    said = {True: 0, False: 0}
    for values in GROUPS:
        margin = (len(values) - 1) * Fraction(ULP)
        may = may_raise(values)
        said[may] += 1
        assert may == (excess(values) + margin > 0), values
        if not may:
            assert all(map(math.isfinite, every_sum(values))), values
        elif excess(values) > margin:
            assert math.isinf(larger_sign_first(values)), values
    assert min(said.values()) > 20, said


@pytest.mark.parametrize("agg", ["sum", "mean"])
@pytest.mark.parametrize(
    ("values", "may"),
    [
        ((1.7e308,), False),  # #5995: one value has one order
        ((1.7e308, INF), False),
        ((1e308, -1e308, 7e307), False),
        ((1.7e308, 1.7e308, -INF), True),
        ((1.7e308, -1.7e308, 1.7e308), True),
        ((1.7e308, 1.7e308), True),
    ],
)
def test_sums_and_means(agg: str, values: tuple[float, ...], may: bool) -> None:
    assert may_raise(values, agg) is may
    assumed = lean_assumed(
        json.dumps(inline_tables(json.loads(PLANS[agg]), {"t": [(x,) for x in values]}))
    )
    assert assumed is None or may
