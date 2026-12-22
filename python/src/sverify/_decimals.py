"""The portable profile's decimal types (#27, #731): the `(precision, scale)` of a
decimal operation's result, as `Parse.decimalCall` and `Measure.kind` type it.

`+` and `-` are exact at the larger scale with one more integer digit, `×` at
the sum of the scales, `SUM` has ten more digits, `AVG` four more digits and
decimal places, and values brought to one type (`CASE`, `COALESCE`, `IN`)
take the most integer digits and the largest scale. A precision is at most
38 digits. The Ibis producer, the SQL writer, the Polars engine and the
incremental views read the rules here, and the SQL lift its common type. The
lift's arithmetic types are DuckDB's (`sverify.sql_lift`), its own semantics.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Context, Decimal
from fractions import Fraction
from typing import Any

#: The most digits a decimal has (DuckDB's and the model's).
MAX_DIGITS = 38

#: A context past 38 digits and any scale, in which nothing a decimal holds rounds.
#: Python's default context rounds to 28 digits.
EXACT = Context(prec=100)


def scaled(value: Decimal | int | str, exp: int) -> Decimal:
    """`value` times `10 ** exp`, exactly (`Decimal.scaleb` rounds to 28 digits)."""
    return EXACT.scaleb(Decimal(value), exp)


type Digits = tuple[int, int]
"""A decimal type as `(precision, scale)`."""


def capped(p: int, s: int) -> Digits:
    """`(p, s)` with the precision at most `MAX_DIGITS`."""
    return min(MAX_DIGITS, p), s


def add(a: Digits, b: Digits) -> Digits:
    """The type of `a + b` and `a - b`: the larger scale, one more integer digit."""
    (p1, s1), (p2, s2) = a, b
    s = max(s1, s2)
    return capped(max(p1 - s1, p2 - s2) + s + 1, s)


def mul(a: Digits, b: Digits) -> Digits:
    """The type of `a × b`: `p1 + p2 + 1` digits at the sum of the scales."""
    (p1, s1), (p2, s2) = a, b
    return capped(p1 + p2 + 1, s1 + s2)


def mod_digits(a: Digits, b: Digits) -> Digits | None:
    """The type of `a % b` (D62): the larger scale and the fewer integer digits, as the
    remainder is smaller than either operand. None where an operand at the larger scale
    needs more than 38 digits, which the portable semantics refuses."""
    (p1, s1), (p2, s2) = a, b
    s = max(s1, s2)
    if max(p1 - s1, p2 - s2) + s > MAX_DIGITS:
        return None
    return min(p1 - s1, p2 - s2) + s, s


def sum_digits(a: Digits) -> Digits:
    """The type of a decimal `SUM`: ten more digits (`Measure.kind`)."""
    return capped(a[0] + 10, a[1])


def avg_digits(a: Digits) -> Digits:
    """The type of a decimal `AVG`: four more digits and decimal places
    (`decimalAvgs`)."""
    return capped(a[0] + 4, a[1] + 4)


def common(ds: Iterable[Digits]) -> Digits:
    """The type decimals are brought to as one value: the most integer digits
    and the largest scale."""
    ds = list(ds)
    s = max(s for _, s in ds)
    return capped(max(p - s0 for p, s0 in ds) + s, s)


def _fits_duckdbs_default(v: Decimal) -> bool:
    """Whether a DECIMAL(18, 3) holds `v`."""
    return (Fraction(v) * 1000).denominator == 1 and abs(v) < 10**15


def exact_decimals(expr: Any, *, stored: bool = False) -> Any:
    """`expr` with each `Decimal` at a type that holds it, for Ibis to write or
    run. Ibis gives a bare `Decimal` no precision, and writes it at its
    backend's default: `Decimal("1.1234")` is `CAST(1.1234 AS DECIMAL(18, 3))`
    on DuckDB, which is 1.123, and a `DECIMAL(10, 0)` on MySQL. A comparison
    with a number finer than its column widens the column, which is exact. With
    `stored`, a number that DuckDB's DECIMAL(18, 3) holds stays as it is, since
    sinks have stored its text. A plan sverify writes needs none of this: it
    reads the value (#5146, IB-25).

    Raises:
        UnsupportedError: Ibis takes the number at no exact type, in an
            arithmetic with a column of fewer decimal places.
    """
    import ibis.expr.datatypes as dt
    import ibis.expr.operations as ops
    from ibis.common.exceptions import IbisError

    from sverify._unsupported import UnsupportedError

    def typed(node: Any) -> Any:
        _, digits, exponent = node.value.as_tuple()
        places = max(-exponent, 0)
        whole = len(digits) + max(exponent, 0)
        return ops.Literal(node.value, dtype=dt.Decimal(max(whole, places, 1), places))

    def widened(x: Any, places: int) -> Any:
        if not isinstance(x, ops.Value) or not x.dtype.is_decimal() or x.dtype.scale is None:
            return x
        if x.dtype.scale >= places:
            return x
        whole = (x.dtype.precision or 38) - x.dtype.scale
        return ops.Cast(x, to=dt.Decimal(min(whole + places, 38), places))

    def exact(node: Any, new: dict[str, Any] | None) -> Any:
        if isinstance(node, ops.Literal) and isinstance(node.value, Decimal):
            bare = node.dtype.is_decimal() and node.dtype.precision is None
            if not bare or not node.value.is_finite():
                return node
            return node if stored and _fits_duckdbs_default(node.value) else typed(node)
        if new is None:
            return node
        if isinstance(node, (ops.Comparison, ops.Between)):
            places = max((v.dtype.scale or 0) for v in new.values() if v.dtype.is_decimal())
            new = {k: widened(v, places) for k, v in new.items()}
        try:
            return node.__recreate__(new)
        except (IbisError, TypeError) as err:
            hint = "give the number a type with ibis.literal(value, type=...) or cast the column"
            raise UnsupportedError(
                f"Ibis writes a number of this condition rounded: {err}; {hint}", hint=hint
            ) from None

    return expr.op().replace(exact).to_expr()
