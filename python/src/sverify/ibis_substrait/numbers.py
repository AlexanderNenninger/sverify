"""A Python `Decimal` where Ibis writes or runs a condition (#5146, IB-25).

Ibis gives a bare `Decimal` no precision and writes it at its backend's default
type: `Decimal("1.1234")` is `CAST(1.1234 AS DECIMAL(18, 3))` on DuckDB, which
is 1.123, and a `DECIMAL(10, 0)` on MySQL. `exact_decimals` types each number of
an expression Ibis runs, and `exact_text` each number of the DuckDB SQL it
wrote. A plan sverify writes needs neither: the producer reads the value.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal, localcontext
from fractions import Fraction
from functools import partial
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


#: What binds no tighter than `IS NOT DISTINCT FROM`, and than `IN` and `BETWEEN`.
_LOOSE = (ops.LogicalBinary, ops.Not, ops.IsNull, ops.NotNull, ops.IdenticalTo)
_LOOSER = (
    *_LOOSE,
    ops.Comparison,
    ops.Between,
    ops.InValues,
    ops.StringSQLLike,
    ops.StringSQLILike,
)


def _loses_parentheses(node: Any, first: bool, operand: Any) -> bool:
    """Whether Ibis's SQL lacks the parentheses that `operand`, the first of `node`'s or a
    later one, needs on DuckDB: `(~k) % 5` is written `~k % 5`, which is `~(k % 5)` (IB-31)."""
    match node:
        case ops.BitwiseNot():
            # `xor` is a function.
            bits = isinstance(operand, ops.BitwiseBinary) and not isinstance(
                operand, ops.BitwiseXor
            )
            return bits or isinstance(operand, ops.BitwiseNot)
        case ops.IdenticalTo():
            null_test = isinstance(operand, (ops.IsNull, ops.NotNull))
            # `NOT p = q IS NOT DISTINCT FROM r` negates it all.
            negates = isinstance(operand, ops.Comparison) and any(
                isinstance(x, ops.Not) for x in operand.args
            )
            return negates or (isinstance(operand, _LOOSE) and not (first and null_test))
        case ops.Xor():
            return first and isinstance(operand, ops.Xor)
        case ops.InValues() | ops.Between():
            # `x IN (1) IN (2)` is read from the left.
            chained = first and isinstance(operand, ops.InValues)
            return isinstance(operand, _LOOSER) and not chained
        case ops.Comparison():
            # `NOT p = q` has the value of `(NOT p) = q`.
            ordered = not isinstance(node, (ops.Equals, ops.NotEquals))
            negated = first and ordered and isinstance(operand, ops.Not)
            return negated or isinstance(operand, ops.IdenticalTo)
        case ops.Add() | ops.Subtract() | ops.Multiply() | ops.Divide() | ops.Modulus():
            tilde = first and isinstance(operand, ops.BitwiseNot)
            return tilde and not isinstance(node, ops.FloorDivide)
    return False


def _bracketed(node: Any, new: dict[str, Any] | None, *, by: Callable[[Any], Any]) -> Any:
    """`node` with operands `new`, each that loses its parentheses in Ibis's SQL wrapped
    `by` a function that keeps its value (#6786). The rest of the text stays as Ibis
    writes it, since sinks have stored it."""
    args = new if new is not None else dict(zip(node.__argnames__, node.__args__, strict=True))

    def bracket(x: Any, first: bool) -> Any:
        if isinstance(x, tuple):
            return tuple(bracket(v, False) for v in x)
        return by(x) if _loses_parentheses(node, first, x) else x

    if isinstance(node, ops.Value):
        found = {k: bracket(v, i == 0) for i, (k, v) in enumerate(args.items())}
        if found != args:
            return node.__recreate__(found)
    return node if new is None else node.__recreate__(new)


def _run(node: Any, new: dict[str, Any] | None) -> Any:
    """For an expression Ibis runs: such an operand in a cast to its own type, on every
    backend. So is a map's length, which is unsigned on DuckDB (IB-32, #6795)."""
    node = _bracketed(node, new, by=lambda x: ops.Cast(x, to=x.dtype))
    return ops.Cast(node, to=node.dtype) if isinstance(node, ops.MapLength) else node


#: For a text: `COALESCE(x)`, which `exact_text` writes as `(x)`.
_marked = partial(_bracketed, by=lambda x: ops.Coalesce((x,)))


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
    """`expr`, a condition, as Ibis can write it: with the parentheses that its SQL
    leaves out (`_bracketed`), a map's length signed, and each `Decimal` at a type that holds it. A
    comparison with a number finer than its other side widens that side, which
    is exact.

    Raises:
        UnsupportedError: Ibis takes the number at no exact type: beside a
            column of fewer decimal places in arithmetic, or past 38 digits.
    """
    return expr.op().replace(_typed).replace(_run).to_expr()


def exact_text(table: ir.Table) -> sge.Expr:
    """The DuckDB SQL Ibis writes for `table`, parsed, with the parentheses that
    Ibis leaves out (`_bracketed`) and each number at a type that holds it. One
    that DuckDB reads as written keeps its text, which sinks have stored."""
    marked = table.op().replace(_marked).to_expr()
    # SQLGlot negates a negative number, in Python's 28 digits by default.
    with localcontext(EXACT):
        tree = sg.parse_one(ibis.to_sql(marked, dialect=SQL_DIALECT), read=SQL_DIALECT)
    for mark in list(tree.find_all(sge.Coalesce)):
        if not mark.expressions:  # not a copy, which the marks inside it wouldn't be in
            mark.replace(
                mark.this if isinstance(mark.this, sge.Paren) else sge.paren(mark.this, copy=False)
            )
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
