"""A decimal cast to `BIGINT` on Spark: truncated at 38 digits, its range
tested before the cast (`SparkDialect.decimal_to_wide`, #4665, ruling 485,
spark-decimal-trunc-wide)."""

from decimal import Decimal, localcontext

import ibis
import pyarrow as pa
import pytest

from _oracle import run_plan, written
from sverify._fired import fired_check

pytestmark = pytest.mark.backend("spark")

#: Precisions and scales the parser hands a cast: scale 0 to 38, the
#: precision from the scale (or 1) to 38.
GRID = [
    (p, s)
    for s in (0, 1, 2, 10, 18, 19, 20, 37, 38)
    for p in sorted({max(s, 1), s + 1, min(38, s + 19), 38})
    if s <= p <= 38
]

FITS = 2**63


def _values(p: int, s: int) -> list[Decimal]:
    """Zero, the smallest step, either side of 1, the largest value, each sign."""
    with localcontext() as c:
        c.prec = 100
        ulp = Decimal(1).scaleb(-s)
        top = Decimal(10) ** (p - s) - ulp
        xs = {Decimal(0), ulp, top}
        if p - s >= 1:
            xs |= {Decimal(1) - ulp, Decimal(1), Decimal(1) + ulp}
        return sorted({*xs, *(-x for x in xs)})


def _trunc(x: Decimal) -> int:
    with localcontext() as c:
        c.prec = 100
        return int(x.to_integral_value(rounding="ROUND_DOWN"))


def _cast(xs: list[Decimal], p: int, s: int, spark):
    t = pa.table({"x": pa.array([*xs, None], pa.decimal128(p, s))})
    q = ibis.table(t.schema, name="t")
    con, plan = written({"t": t}, q.select(y=q.x.cast("int64")))
    return run_plan(con, plan, spark)


@pytest.mark.parametrize(("p", "s"), GRID)
def test_a_decimal_cast_to_bigint_truncates_toward_zero(p, s, spark):
    xs = [x for x in _values(p, s) if abs(_trunc(x)) < FITS]
    got = _cast(xs, p, s, spark).column("y").to_pylist()
    assert got == [*(_trunc(x) for x in xs), None]


@pytest.mark.parametrize("x", [Decimal(2**63), Decimal(-(2**63) - 1), Decimal("1e37")])
def test_a_decimal_cast_past_64_bits_is_a_fired_check(x, spark):
    """Before the hook, Spark's own `CAST_OVERFLOW` ended the run, which no
    classifier reads as the plan's check."""
    with pytest.raises(Exception) as e:
        _cast([x], 38, 0, spark)
    assert fired_check(e.value) == "CAST to a 64-bit integer out of range"


def test_the_bounds_of_64_bits_cast(spark):
    xs = [Decimal(2**63 - 1), Decimal(-(2**63)), Decimal("-9223372036854775808.9")]
    got = _cast(xs, 38, 1, spark).column("y").to_pylist()
    assert got == [2**63 - 1, -(2**63), -(2**63), None]
