"""A Python `Decimal` where Ibis writes or runs a condition (#5146, IB-25).

Ibis gives a bare `Decimal` no precision and writes it at its backend's default
type: `Decimal("1.1234")` is `CAST(1.1234 AS DECIMAL(18, 3))` on DuckDB, which
is 1.123, and a `DECIMAL(10, 0)` on MySQL. `exact_decimals` types each number of
an expression Ibis runs, and `exact_text` each number of the DuckDB SQL it
wrote. A plan sverify writes needs neither: the producer reads the value.
"""

from __future__ import annotations

from decimal import Decimal, localcontext
from fractions import Fraction
from typing import Any

import ibis
import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import ibis.expr.types as ir
import sqlglot as sg
import sqlglot.expressions as sge
from ibis.common.exceptions import IbisError

from sverify._decimals import EXACT, MAX_DIGITS
from sverify._plugins import SQL_DIALECT
from sverify.ibis_substrait._base import BARE_DECIMAL, exact
from sverify.ibis_substrait._constructs import op_construct
from sverify.plan_json import ProducerUnsupported

#: The digits of Python's default decimal context.
_WRITTEN = 28


def _type(value: Decimal) -> dt.Decimal | None:
    """The narrowest type that holds `value`, or None past 38 digits."""
    _, digits, exponent = value.as_tuple()
    assert isinstance(exponent, int)  # finite
    places = max(-exponent, 0)
    width = max(len(digits) + max(exponent, 0), places, 1)
    return dt.Decimal(width, places) if width <= MAX_DIGITS else None


def _widened(x: Any, places: int) -> Any:
    """`x`, a decimal, cast to a type with at least `places` decimal places
    that holds each of its values. Ibis's own type may have fewer than the value:
    it types a product with its column's places (IB-6)."""
    if not isinstance(x, ops.Value) or not x.dtype.is_decimal():
        return x
    if x.dtype.scale is None or x.dtype.scale >= places:
        return x
    t = exact(x)
    if not t.is_decimal() or t.precision is None or t.scale is None:
        raise ProducerUnsupported(
            f"Ibis compares a {t} with a number of {places} decimal places at a type of its own",
            "cast the value to a decimal type first",
            construct="DECIMAL",
        )
    scale = max(t.scale, places)
    width = t.precision - t.scale + scale
    if width > MAX_DIGITS:
        raise ProducerUnsupported(
            f"a DECIMAL({t.precision}, {t.scale}) and a number with {places} decimal places have "
            f"no common type of {MAX_DIGITS} digits for Ibis to compare them at",
            f"write the number with at most {t.scale} decimal places",
            construct="DECIMAL",
        )
    return ops.Cast(x, to=dt.Decimal(width, scale))


def _typed(node: Any, new: dict[str, Any] | None) -> Any:
    if isinstance(node, ops.Literal) and isinstance(node.value, Decimal):
        if not node.dtype.is_decimal() or not node.value.is_finite():
            return node
        t = _type(node.value) if node.dtype.precision is None else node.dtype
        if t is None:
            raise ProducerUnsupported(
                f"{node.value} has more than {MAX_DIGITS} digits",
                "write a number that has fewer",
                construct="DECIMAL",
            )
        value = Decimal(f"{node.value:f}")
        if "E" in str(value) or len(value.as_tuple().digits) > _WRITTEN:
            # As text: Ibis would write `1.5E-7`, which DuckDB reads as a double,
            # and SQLGlot negates a negative number in Python's 28 digits.
            return ops.Cast(ops.Literal(f"{value:f}", dtype=dt.string), to=t)
        return ops.Literal(value, dtype=t)
    if new is None:
        return node
    if isinstance(node, (ops.Comparison, ops.Between)):
        decimals = [v.dtype.scale or 0 for v in new.values() if v.dtype.is_decimal()]
        new = {k: _widened(v, max(decimals, default=0)) for k, v in new.items()}
    try:
        return node.__recreate__(new)
    except (IbisError, TypeError) as err:
        raise ProducerUnsupported(
            f"Ibis writes a number of this condition rounded: {err}",
            "give the number a type with ibis.literal(value, type=...) or cast the column",
            construct=op_construct(node),
        ) from None


def exact_decimals(expr: Any) -> Any:
    """`expr`, a condition, with each `Decimal` at a type that holds it. A
    comparison with a number finer than its other side widens that side, which
    is exact.

    Raises:
        UnsupportedError: Ibis takes the number at no exact type: beside a
            column of fewer decimal places in arithmetic, or past 38 digits.
    """
    return expr.op().replace(_typed).to_expr()


def exact_text(table: ir.Table) -> sge.Expr:
    """The DuckDB SQL Ibis writes for `table`, parsed, with each number at a
    type that holds it. One that DuckDB reads as written keeps its text, which
    sinks have stored."""
    # SQLGlot negates a negative number, in Python's 28 digits by default.
    with localcontext(EXACT):
        tree = sg.parse_one(ibis.to_sql(table, dialect=SQL_DIALECT), read=SQL_DIALECT)
    for cast in list(tree.find_all(sge.Cast)):
        number, to = cast.this, cast.to
        negative = isinstance(number, sge.Neg)
        if negative:
            number = number.this
        if not isinstance(number, sge.Literal) or number.is_string or not to.is_type("decimal"):
            continue
        bare = [int(e.name) for e in to.expressions] == [BARE_DECIMAL.precision, BARE_DECIMAL.scale]
        value = Decimal(number.name)
        held = (Fraction(value) * 1000).denominator == 1 and abs(value) < 10**15
        if bare and not held and (t := _type(value)) is not None:
            # In fixed point: DuckDB reads `2.5E+17` as a double.
            written = sge.Literal.number(f"{value:f}")
            cast.set("this", sge.Neg(this=written) if negative else written)
            cast.set("to", sge.DataType.build(f"DECIMAL({t.precision}, {t.scale})", SQL_DIALECT))
        elif bare and "E" in number.name and round(float(value) * 1000) != value * 1000:
            # Held, but the double DuckDB reads `1.5844402681343E+14` as isn't it.
            number.set("this", f"{value:f}")
    return tree
