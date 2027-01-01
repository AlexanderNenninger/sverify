"""The lift's rules of logic, comparisons, conditionals, NULL handling,
arithmetic and math."""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
from typing import Any

import ibis.expr.datatypes as dt
import sqlglot.expressions as sge
from ibis.common.temporal import IntervalUnit

from sverify import _decimals, _functions
from sverify._dialect import difference
from sverify._unsupported import DECIMAL_MOD_38, MIN_MOD_GUARD
from sverify.plan_json import (
    Json,
    SqlUnsupported,
    Unsupported,
    between,
    if_then,
    in_values,
    interval_json,
    literal,
    logical,
)
from sverify.plan_json import decimal_dtype as _decimal
from sverify.plan_json import same_type as _same
from sverify.sql_lift._base import _Lift
from sverify.sql_lift.surface import CONSTANT_FIX, DUCKDB, USING_KEY, _category, _shown
from sverify.sql_lift.temporal import (
    _count_times,
    _temporal_literals,
    _temporal_plus,
    _timestamp_diff,
)
from sverify.sql_lift.toolkit import (
    Column,
    E,
    Sub,
    _digits,
    _fits,
    _generated,
    _numeric,
    _option,
    _overflow,
    fn,
    register,
)

_COMPARISONS: dict[type, str] = {
    sge.EQ: "equal",
    sge.NEQ: "not_equal",
    sge.LT: "lt",
    sge.LTE: "lte",
    sge.GT: "gt",
    sge.GTE: "gte",
}

_ARITHMETIC: dict[type, str] = {sge.Add: "add", sge.Sub: "subtract", sge.Mul: "multiply"}
_SYMBOLS = {"add": "+", "subtract": "-", "multiply": "*"}


def _column(lf: _Lift, node: sge.Column, sub: Sub, scope: list[Column]) -> E:
    return lf.column(node, scope)


def _literal(lf: _Lift, node: sge.Literal, sub: Sub, scope: list[Column]) -> E:
    text = node.this
    if node.is_string:
        return E(literal(text, dt.string), dt.string, text)
    return _number(text)


def _number(text: str, negative: bool = False) -> E:
    """A number as DuckDB types it: the narrowest of `INTEGER` and `BIGINT`,
    a `DECIMAL(p, s)` with the digits as written, or a `DOUBLE` with an
    exponent or more than 38 digits."""
    sign = "-" if negative else ""
    if re.fullmatch(r"\d+", text):
        v = int(sign + text)
        for t in (dt.int32, dt.int64):
            if t.bounds.lower <= v <= t.bounds.upper:
                return E(literal(v, t), t, v, literal=True)
        raise Unsupported(
            f"the integer {sign}{text} is a HUGEINT, which is not supported; "
            f"write it as a decimal literal ({sign}{text}.0, up to 38 digits)",
            construct="HUGEINT",
        )
    m = re.fullmatch(r"(\d*)\.(\d*)", text)
    if m and len(m.group(1)) + len(m.group(2)) <= 38:
        v = Decimal(sign + text)
        t = _decimal(max(len(m.group(1)) + len(m.group(2)), 1), len(m.group(2)))
        return E(literal(v, t), t, v)
    v = float(sign + text)
    return E(literal(v, dt.float64), dt.float64, v)


def _boolean(lf: _Lift, node: sge.Boolean, sub: Sub, scope: list[Column]) -> E:
    return E(literal(bool(node.this), dt.boolean), dt.boolean, bool(node.this))


def _null(lf: _Lift, node: sge.Null, sub: Sub, scope: list[Column]) -> E:
    # Typed where it is used (`to`); alone, an untyped NULL.
    return E(literal(None, dt.null), dt.null, None)


def _paren(lf: _Lift, node: sge.Paren, sub: Sub, scope: list[Column]) -> E:
    return sub(node.this)


def _neg(lf: _Lift, node: sge.Neg, sub: Sub, scope: list[Column]) -> E:
    inner = node.this
    if isinstance(inner, sge.Literal) and not inner.is_string:
        return _number(inner.this, negative=True)
    a = sub(inner)
    if not _numeric(a.type):
        raise SqlUnsupported(f"-{a.type} is not supported", construct="NEGATION")
    if a.literal and isinstance(inner.unnest(), sge.Literal | sge.Neg):
        # `-(100)` and `-(-100)` are literals still (`E.literal`), of the
        # inner one's type where they fit it.
        v = -a.value
        if _fits(v, a.type):
            return E(literal(v, a.type), a.type, v, literal=True)
        return _number(str(v))
    return E(fn("negate", [a.json], a.type, _overflow(lf, a.type)), a.type)


def _date_plus_days(name: str, a: E, b: E) -> E:
    """`DATE ± INTEGER`: DuckDB adds days and the result is a DATE (#319). A
    constant count is the interval of that many days; a column's is not read."""
    if name == "add" and b.type.is_date():
        a, b = b, a
    if not a.type.is_date() or not (b.type.is_integer() or b.type.is_null()):
        raise SqlUnsupported(
            f"{name} of {a.type} and {b.type} is not supported yet", construct=name.upper()
        )
    if not b.constant or b.value is None:
        raise SqlUnsupported(
            f"DATE {'+' if name == 'add' else '-'} an integer that is not a constant is not "
            "supported yet (#319); write the interval, DATE + INTERVAL 1 DAY",
            issue=319,
            construct=name.upper(),
        )
    if abs(int(b.value)) > 3_000_000:  # a date's range is about 5.8 million years
        raise SqlUnsupported(
            f"DATE {'+' if name == 'add' else '-'} {b.value} days leaves DuckDB's date range",
            construct=name.upper(),
        )
    if a.constant and a.value is None:  # a DATE still: with an interval it is a TIMESTAMP (#6370)
        return a
    micros = int(b.value) * 86_400_000_000
    day = E(interval_json(0, micros), dt.Interval(unit=IntervalUnit.MICROSECOND), (0, micros))
    try:
        return replace(_temporal_plus(name, a, day), midnight=False)
    except OverflowError:
        raise SqlUnsupported(
            f"DATE {'+' if name == 'add' else '-'} {b.value} days leaves the dates sverify reads",
            construct=name.upper(),
        ) from None


def _arith(lf: _Lift, node: sge.Expression, sub: Sub, scope: list[Column]) -> E:
    name = _ARITHMETIC[type(node)]
    a, b = sub(node.this), sub(node.expression)
    if name == "multiply" and (a.type.is_interval() or b.type.is_interval()):
        return _count_times(lf, a, b)
    if a.type.is_interval() or b.type.is_interval():
        return _temporal_plus(name, a, b)
    if (
        name == "subtract"
        and a.type.is_timestamp()
        and b.type.is_timestamp()
        and a.type.timezone is None
        and b.type.timezone is None
    ):
        return _timestamp_diff(a, b)
    if name == "subtract" and a.type.is_timestamp() and b.type.is_date():
        # A whole-day TIMESTAMP (`E.midnight`) or a TIMESTAMP minus a DATE.
        raise SqlUnsupported(
            "a TIMESTAMP minus a DATE (an interval) is not supported yet",
            issue=342,
            construct="SUBTRACT",
        )
    if name in ("add", "subtract") and a.type.is_date() != b.type.is_date():
        lf.counts_days.add("plus")
        return _date_plus_days(name, a, b)
    if name == "subtract" and a.type.is_date() and b.type.is_date():
        # DuckDB's DATE - DATE is a BIGINT of days.
        lf.counts_days.add("minus")
        return E(fn("date_diff", [a.json, b.json], dt.int64), dt.int64)
    if not (_numeric(a.type) or a.type.is_null()) or not (_numeric(b.type) or b.type.is_null()):
        # Arithmetic of a FLOAT rounds to 32 bits, which the model lacks (#417).
        raise SqlUnsupported(
            f"{name} of {a.type} and {b.type} is not supported yet",
            issue=417 if a.type.is_float32() or b.type.is_float32() else None,
            construct=name.upper(),
        )
    t = lf.common([a, b], name, sum_digits=name != "multiply")
    if t.is_null():
        t = dt.int32
    if t.is_decimal():
        # The model computes decimals at their exact scales itself; the
        # output type is DuckDB's: `+`/`-` at the larger scale with one more
        # integer digit, `×` at the sum of the precisions and scales, but at
        # most 18 digits when both fit in 18 (a checked 64-bit product).
        (p1, s1), (p2, s2) = (
            _digits(lf.to(x, t).type if x.type.is_null() else x.type) for x in (a, b)
        )
        if name == "multiply":
            p = p1 + p2
            if p1 <= 18 and p2 <= 18 and p > 18:
                p = 18
            t = _decimal(p, s1 + s2)
        args = [x if not x.type.is_null() else lf.to(x, t) for x in (a, b)]
        return E(fn(name, [x.json for x in args], t, _overflow(lf, t)), t)
    # DuckDB's: NaN for `inf - inf` and `0 * inf`, where the reference raises.
    if t.is_float64() and (g := _generated(lf, f"DOUBLE {_SYMBOLS[name]} DOUBLE", [a, b])):
        return g
    return E(fn(name, [lf.to(a, t).json, lf.to(b, t).json], t, _overflow(lf, t)), t)


def _div(lf: _Lift, node: sge.Div, sub: Sub, scope: list[Column]) -> E:
    a, b = sub(node.this), sub(node.expression)
    for x in (a, b):
        if not (_numeric(x.type) or x.type.is_null()):
            raise SqlUnsupported(
                f"/ of {a.type} and {b.type} is not supported", construct="DIVISION"
            )
    # `typed` is another dialect's integer division.
    if node.args.get("typed"):
        raise SqlUnsupported("typed division is not DuckDB's /", construct="DIVISION")
    # DuckDB's `/` divides as doubles (F1): integers as BIGINTs, decimals as
    # doubles; by zero it gives ±inf or NaN.
    ints = all(x.type.is_integer() or x.type.is_null() for x in (a, b))
    return _generated(lf, "BIGINT / BIGINT" if ints else "DOUBLE / DOUBLE", [a, b])


def _int_div(lf: _Lift, node: sge.IntDiv, sub: Sub, scope: list[Column]) -> E:
    a, b = sub(node.this), sub(node.expression)
    t = lf.common([a, b], "//")
    if not t.is_integer():
        raise SqlUnsupported(
            f"// of {a.type} and {b.type} is not supported; it divides integers",
            construct="INTEGER DIVISION",
        )
    opts = [
        _option("overflow", lf.profile.overflow),
        _option("on_division_by_zero", lf.profile.on_division_by_zero),
    ]
    return E(fn("divide", [lf.to(a, t).json, lf.to(b, t).json], t, opts), t)


def _decimal_mod(lf: _Lift, a: E, b: E) -> E:
    """`a % b` with a decimal operand (D62): the portable profile's remainder, with
    the dividend's sign, widened to DuckDB's type, its operands' common decimal
    (duckdb-decimal-modulus, ruling 188 X3), by an exact cast at the same scale.
    An integer operand is the decimal DuckDB widens it to. Past 38 digits
    DuckDB computes a DOUBLE: refused."""
    ts = [x.type if not x.type.is_null() else y.type for x, y in ((a, b), (b, a))]
    d1, d2 = (_digits(t) for t in ts)
    if (ref := _decimals.mod_digits(d1, d2)) is None:
        raise SqlUnsupported(DECIMAL_MOD_38, construct="MODULO")
    s = ref[1]
    duck = _decimal(max(d1[0] - d1[1], d2[0] - d2[1]) + s, s)
    args = [lf.to(x, _decimal(*d)).json for x, d in ((a, d1), (b, d2))]
    opts = [
        _option("on_division_by_zero", lf.profile.on_division_by_zero),
        _option("division_type", "TRUNCATE"),
    ]
    mod = E(fn("modulus", args, _decimal(*ref), opts), _decimal(*ref))
    return lf.to(mod, duck)


def modulus(
    lf: _Lift, node: sge.Mod, sub: Sub, scope: list[Column], *, min_raises: bool | None = None
) -> E:
    """`a % b`. `min_raises`: whether the engine raises at `MIN % -1`, where the
    portable profile's remainder, 0, fits; None reads the profile's
    `min_mod_neg_one`. DuckDB 2.0.0 raises there (`duckdb-R15-int-modulus`,
    DD-18, until the 2.0.1 floor, D70); T-SQL's `%` keeps the raise in
    the plan too (F371 M1 and M2). The raise is in the plan, so a bound
    on either operand discharges it (D54, #2058)."""
    a, b = sub(node.this), sub(node.expression)
    ts = (a.type, b.type)
    if any(t.is_decimal() for t in ts) and all(t.is_decimal() or t.is_integer() or t.is_null()
                                               for t in ts):  # fmt: skip
        return _decimal_mod(lf, a, b)
    t = lf.common([a, b], "%")
    if t.is_float64():
        # DuckDB's: NaN by zero or of an infinity.
        return _generated(lf, "DOUBLE % DOUBLE", [a, b])
    elif not t.is_integer():
        raise SqlUnsupported(f"% of {a.type} and {b.type} is not supported yet", construct="MODULO")
    # The remainder takes the dividend's sign (`division_type` TRUNCATE, #209
    # R3), in DuckDB and the model.
    opts = [
        _option("on_division_by_zero", lf.profile.on_division_by_zero),
        _option("division_type", "TRUNCATE"),
    ]
    x, y = lf.to(a, t).json, lf.to(b, t).json
    mod = fn("modulus", [x, y], t, opts)
    positive = isinstance(node.expression, sge.Literal) and node.expression.is_int
    if min_raises is None:
        min_raises = lf.profile.min_mod_neg_one == "ERROR"
    if min_raises and not positive:
        low = -(1 << (8 * t.nbytes - 1))
        hit = logical("and", [fn("equal", [y, literal(-1, t)], dt.boolean),
                              fn("equal", [x, literal(low, t)], dt.boolean)],
                      eager=True)  # fmt: skip
        msg = literal(MIN_MOD_GUARD, dt.string)
        mod = if_then([(hit, fn("sverify_raise", [hit, msg], t))], mod)
    return E(mod, t)


def _has_struct(t: Any) -> bool:
    """Whether `t` is a struct, or holds one."""
    if t.is_struct():
        return True
    if t.is_array():
        return _has_struct(t.value_type)
    if t.is_map():
        return _has_struct(t.key_type) or _has_struct(t.value_type)
    return False


def _whole_digits(e: E) -> int:
    """The integer digits of a decimal or an integer: a constant's own, else
    its type's."""
    if e.constant:
        whole = 0 if e.value is None else abs(int(e.value))
        return len(str(whole)) if whole else 0
    p, s = _digits(e.type)
    return p - s


def _cast_may_raise(lf: _Lift, es: list[E], node: sge.Expression) -> None:
    """A comparison of decimals, or of a decimal and integers, whose common
    type needs more than 38 digits. DuckDB casts both sides to a
    `DECIMAL(38, s)` and raises on a value that does not fit
    (`duckdb-coerce-int-decimal`); the plan compares the exact values. Listed
    under every semantics, an exception to D54 as `list_null_order` is."""
    es = [e for e in es if not e.type.is_null()]
    scale = max(_digits(e.type)[1] for e in es)
    if lf.surface.native is not DUCKDB or max(map(_whole_digits, es)) + scale <= 38:
        return
    lf.differences.append(difference("decimal_compare_cast", _category(node), _shown(node)))


def _operands(lf: _Lift, es: list[E], what: str, node: sge.Expression) -> list[Json]:
    """Arguments of the comparison `node`: decimals and integers as they are (the
    model compares them at a common scale), anything else at one type."""
    ts = [e.type for e in es if not e.type.is_null()]
    if any(t.is_decimal() for t in ts) and all(t.is_decimal() or t.is_integer() for t in ts):
        _cast_may_raise(lf, es, node)
        t = lf.common(es, what)
        return [(e if not e.type.is_null() else lf.to(e, t)).json for e in es]
    es = _temporal_literals(es, lf.surface.issue)
    t = lf.common(es, what)
    # An integer column against integer constants that fit its type: the
    # constants at the column's type, as DuckDB binds them, so the
    # comparison is a fact about the column itself (`v >= -127` on a
    # TINYINT, #616), not about a cast of it.
    cols = [e for e in es if not e.constant]
    if (
        t.is_integer()
        and cols
        and all(_same(e.type, cols[0].type) for e in cols)
        and all(e.value is None or _fits(e.value, cols[0].type) for e in es if e.constant)
    ):
        t = cols[0].type.copy(nullable=True)
    if t.is_null():
        t = dt.int32
    return [lf.to(e, t).json for e in es]


def _null_free_list(node: sge.Expression) -> bool:
    """Whether `node` is a list literal whose elements are all non-NULL literals."""
    return isinstance(node, sge.Array) and all(
        isinstance(e.this if isinstance(e, sge.Neg) else e, sge.Literal) for e in node.expressions
    )


def _list_order(lf: _Lift, node: sge.Expression, operands: list[sge.Expression]) -> None:
    """List the order of lists (D54, ruling 232, #2163): the plan gives NULL where a NULL element
    decides it and DuckDB, running the text natively, orders NULL last. Both readings agree where
    every operand is a constant list without a NULL element."""
    if not all(_null_free_list(o) for o in operands):
        lf.differences.append(difference("list_null_order", _category(node), _shown(node)))


def _compare(lf: _Lift, node: sge.Expression, sub: Sub, scope: list[Column]) -> E:
    name = _COMPARISONS[type(node)]
    # A string constant beside a date is one before its order is asked for.
    a, b = _temporal_literals([sub(node.this), sub(node.expression)], lf.surface.issue)
    if name not in ("equal", "not_equal"):
        lf.ordered_by(node, a.type, b.type)
    if name not in ("equal", "not_equal") and any(_has_struct(x.type) for x in (a, b)):
        # DuckDB orders structs field by field, NULLs last; the model's order
        # of structs is not that one yet. (Lists it orders as DuckDB does.)
        raise SqlUnsupported(
            f"{_shown(node)}: ordering comparisons of {a.type} are not supported yet",
            construct="COMPARISON",
        )
    if name not in ("equal", "not_equal") and (a.type.is_array() or b.type.is_array()):
        _list_order(lf, node, [node.this, node.expression])
    args = _operands(lf, [a, b], name, node)
    return E(fn(name, args, dt.boolean), dt.boolean)


def _chain_operands(node: sge.Expression, kind: type) -> list[sge.Expression]:
    """The operands of a chain `a AND b AND c`, in order."""
    out = [node.expression]
    while isinstance(node.this, kind):
        node = node.this
        out.append(node.expression)
    return [node.this, *reversed(out)]


def _logical(name: str) -> Callable[..., E]:
    kind = sge.And if name == "and" else sge.Or

    def rule(lf: _Lift, node: sge.Expression, sub: Sub, scope: list[Column]) -> E:
        args = [sub(o) for o in _chain_operands(node, kind)]
        for a in args:
            if not (a.type.is_boolean() or a.type.is_null()):
                raise SqlUnsupported(
                    f"{name.upper()} of a {a.type} is not supported", construct=name.upper()
                )
        eager = lf.profile is DUCKDB
        return E(logical(name, [lf.to(a, dt.boolean).json for a in args], eager), dt.boolean)

    return rule


def _not(lf: _Lift, node: sge.Not, sub: Sub, scope: list[Column]) -> E:
    inner = node.this
    if isinstance(inner, sge.Is) and isinstance(inner.expression, sge.Null):
        return E(fn("is_not_null", [sub(inner.this).json], dt.boolean), dt.boolean)
    a = sub(inner)
    if not (a.type.is_boolean() or a.type.is_null()):
        raise SqlUnsupported(f"NOT of a {a.type} is not supported", construct="NOT")
    return E(fn("not", [lf.to(a, dt.boolean).json], dt.boolean), dt.boolean)


def _is(lf: _Lift, node: sge.Is, sub: Sub, scope: list[Column]) -> E:
    if isinstance(node.expression, sge.Boolean):
        # `x IS TRUE` is `COALESCE(x, FALSE)` and `x IS FALSE` is
        # `COALESCE(NOT x, FALSE)`, never NULL; `IS NOT` is their NOT.
        x = node.this.copy()
        test = x if node.expression.this else sge.Not(this=sge.Paren(this=x))
        return sub(sge.Coalesce(this=test, expressions=[sge.false()]))
    if not isinstance(node.expression, sge.Null):
        raise SqlUnsupported(
            f"IS {_shown(node.expression)} is not supported; only IS [NOT] NULL, TRUE or FALSE is",
            construct="IS",
        )
    return E(fn("is_null", [sub(node.this).json], dt.boolean), dt.boolean)


def _between(lf: _Lift, node: sge.Between, sub: Sub, scope: list[Column]) -> E:
    if node.args.get("symmetric"):
        raise SqlUnsupported("BETWEEN SYMMETRIC is not supported", construct="BETWEEN SYMMETRIC")
    # The operand and the lower bound are evaluated on every row, so a nested
    # expression in them may be bound below the SELECT list (`_Lift.share`); the
    # upper bound is evaluated only where the lower bound's comparison does not
    # decide, so nothing under it is bound.
    es = [sub(node.this), sub(node.args["low"])]
    saved, lf.shared = lf.shared, None
    try:
        es.append(sub(node.args["high"]))
    finally:
        lf.shared = saved
    es = _temporal_literals(es, lf.surface.issue)
    lf.ordered_by(node, *(e.type for e in es if not e.type.is_null()))
    if any(e.type.is_array() for e in es):
        _list_order(lf, node, [node.this, node.args["low"], node.args["high"]])
    x, lo, hi = _operands(lf, es, "BETWEEN", node)
    # The operand is named by both bounds and every row evaluates it (the lower
    # bound's comparison is the first of the `AND`): it is bound to a column
    # once, so a `BETWEEN` of a `BETWEEN` stays linear in its depth (#2338).
    return E(between(lf.share(x, calls=True), lo, hi, typed=True), dt.boolean)


def _in(lf: _Lift, node: sge.In, sub: Sub, scope: list[Column]) -> E:
    if node.args.get("unnest") is not None:
        raise SqlUnsupported("IN UNNEST is not supported yet", construct="IN UNNEST")
    if (field := node.args.get("field")) is not None:
        # `x IN map(…)` is key membership, `x IN [..]` a list's (#626); with
        # the field dropped, the IN would be over no values: FALSE.
        raise SqlUnsupported(
            f"IN {_shown(field)} (a list or map, not a list of values) is not supported yet",
            construct="IN",
        )
    if (query := node.args.get("query")) is not None:
        # SQL's NULLs: NULL when no value matches and the needle or a value
        # is NULL (the model lifts it so, `Parse.liftSubquery`).
        needle = sub(node.this)
        rel, cols = lf.nested(query, scope)
        if len(cols) != 1:
            raise SqlUnsupported("an IN subquery must return one column", construct="IN SUBQUERY")
        t = cols[0].type
        if not needle.type.is_null() and not _same(lf.common([needle, E({}, t)], "IN"), t):
            raise SqlUnsupported(
                f"IN of a {needle.type} in a subquery of {t} is not supported yet",
                construct="IN SUBQUERY",
            )
        x = lf.to(needle, t).json
        return E({"subquery": {"inPredicate": {"needles": [x], "haystack": rel}}}, dt.boolean)
    es = [sub(node.this), *(sub(o) for o in node.expressions)]
    es = _temporal_literals(es, lf.surface.issue)
    t = lf.common(es, "IN")
    if t.is_null():
        t = dt.int32
    value, *options = [lf.to(e, t).json for e in es]
    ints = [_int_of(o) for o in node.expressions] if t.is_integer() else None
    return E(in_values(value, options, ints, typed=True), dt.boolean)


def _int_of(node: sge.Expression) -> int | None:
    """The value of an integer literal, `3` or `-3`; else None."""
    neg = isinstance(node, sge.Neg)
    lit = node.this if neg else node
    if not (isinstance(lit, sge.Literal) and lit.is_int):
        return None
    v = int(lit.this)
    return -v if neg else v


def _always_null(lf: _Lift, args: list[E]) -> E:
    """A function's NULL, where its arguments make it one whatever they are: typed
    where it is used (`null_as`), as DuckDB's `"NULL"`. The arguments stay in
    conditions, for the errors they may raise."""
    null = literal(None, dt.null)
    reads = [e if not e.type.is_null() else lf.to(e, dt.int32) for e in args if not e.constant]
    if not reads:
        return E(null, dt.null, None)
    return E(if_then([(fn("is_null", [e.json], dt.boolean), null) for e in reads], null), dt.null)


def _case(lf: _Lift, node: sge.Case, sub: Sub, scope: list[Column]) -> E:
    ifs = node.args.get("ifs") or []
    base = node.this
    results = [sub(i.args["true"]) for i in ifs]
    default = node.args.get("default")
    dflt = sub(default) if default is not None else E(literal(None, dt.int32), dt.null, None)
    shown = lf.common([*results, dflt], "CASE")
    t = dt.int32 if shown.is_null() else shown
    conds = []
    for i in ifs:
        if base is not None:
            conds.append(
                fn("equal", _operands(lf, [sub(base), sub(i.this)], "CASE", node), dt.boolean)
            )
        else:
            c = sub(i.this)
            if not (c.type.is_boolean() or c.type.is_null()):
                raise SqlUnsupported(
                    f"CASE WHEN {_shown(i.this)}: a {c.type}, not a condition",
                    construct="CASE WHEN",
                )
            conds.append(lf.to(c, dt.boolean).json)
    pairs = [(c, lf.to(r, t).json) for c, r in zip(conds, results, strict=True)]
    # All NULL, it is typed where it is used (`null_as`); alone, an INTEGER.
    return E(if_then(pairs, lf.to(dflt, t).json), shown)


def _if(lf: _Lift, node: sge.If, sub: Sub, scope: list[Column]) -> E:
    """DuckDB's `if(c, a, b)`, another spelling of `CASE WHEN c THEN a ELSE b END`
    (#328). DuckDB's `if` needs all three arguments."""
    if node.args.get("false") is None:
        raise SqlUnsupported(
            f"{_shown(node)}: DuckDB's if takes three arguments",
            hint="write if(condition, then, else), or CASE WHEN condition THEN then END",
            construct="function if",
        )
    case = sge.Case(
        ifs=[sge.If(this=node.this, true=node.args["true"])], default=node.args.get("false")
    )
    return _case(lf, case, sub, scope)


def _coalesce(lf: _Lift, node: sge.Coalesce, sub: Sub, scope: list[Column]) -> E:
    es = [sub(node.this), *(sub(a) for a in node.expressions)]
    if (key := node.meta.get(USING_KEY)) and any(not _same(e.type, es[0].type) for e in es):
        # The type of the columns the engine reads (`_Lift._own_column` for one).
        es = [es[i] for i in key]
    if len(es) == 1 and es[0].literal:
        return es[0]  # still a literal (`E.literal`)
    t = lf.common(es, "COALESCE")
    if t.is_null():
        return _always_null(lf, es)
    return E(fn("coalesce", [lf.to(e, t).json for e in es], t), t)


# -- numbers ------------------------------------------------------------------


def _prefer(name: str, value: str) -> Json:
    """An option preferring `value`, then ERROR: DuckDB's behaviour first,
    which the model may not support, and the portable profile's, which it does. A
    plan whose rows may meet the difference "may raise" (#185); where
    `verify` rules that out, the two agree."""
    prefs = [value] if value == "ERROR" else [value, "ERROR"]
    return {"name": name, "preference": prefs}


def _doubles(lf: _Lift, es: list[E], what: str) -> list[Json]:
    """Numbers as doubles, as DuckDB's elementary functions take them."""
    for e in es:
        if not (_numeric(e.type) or e.type.is_null()):
            raise SqlUnsupported(
                f"{what} of a {e.type} is not supported", construct=f"function {what}"
            )
    return [lf.to(e, dt.float64).json for e in es]


#: Elementary functions of doubles (the function table's), by SQLGlot's node.
_ELEMENTARY: dict[type, str] = {
    getattr(sge, n): f.name for f in _functions.area("core") for n in f.lift
}


def _elementary_call(lf: _Lift, name: str, args: list[Json]) -> E:
    """`name` of `args`, with the options of its group that DuckDB fixes."""
    fixed = {"on_domain_error": lf.profile.domain_error, "on_log_zero": lf.profile.log_zero}
    opts = [_prefer(o, fixed[o]) for o in _functions.BY_NAME[name].options if o in fixed]
    return E(fn(name, args, dt.float64, opts), dt.float64)


def _elementary(lf: _Lift, node: sge.Expression, sub: Sub, scope: list[Column]) -> E:
    name = _ELEMENTARY[type(node)]
    return _elementary_call(lf, name, _doubles(lf, [sub(node.this)], name))


def generated_elementary(lf: _Lift, node: sge.Expression, sub: Sub, scope: list[Column]) -> E:
    """An elementary function of a double as the generated table lifts it
    (`name(DOUBLE)`), for a dialect whose own values are the table's: the
    options DuckDB fixes (`_elementary_call`) are not the dialect's; so is `power`.
    `log10(x)` and `log2(x)` are SQLGlot's `Log` with the base first."""
    if isinstance(node, sge.Pow):
        args = [sub(node.this), sub(node.expression)]
        _doubles(lf, args, "power")
        return _generated(lf, "power(DOUBLE, DOUBLE)", args)
    if isinstance(node, sge.Log):
        base = node.this
        if not (isinstance(base, sge.Literal) and base.this in ("2", "10")):
            raise SqlUnsupported(
                "a two-argument log is not supported",
                issue=lf.surface.issue,
                construct="function log",
            )
        name, arg = f"log{base.this}", node.expression
    else:
        name, arg = _ELEMENTARY[type(node)], node.this
    a = sub(arg)
    _doubles(lf, [a], name)
    return _generated(lf, f"{name}(DOUBLE)", [a])


def _log(lf: _Lift, node: sge.Log, sub: Sub, scope: list[Column]) -> E:
    # DuckDB's `log(x)` is base 10, `log(b, x)` base b; `log2`, `log10`
    # are SQLGlot's `Log` with the base set.
    if node.expression is None:
        (x,) = _doubles(lf, [sub(node.this)], "log")
        return _generated(lf, "log(DOUBLE)", [E(x, dt.float64)])
    base, x = node.this, node.expression
    if isinstance(base, sge.Literal) and base.this in ("2", "10"):
        return _elementary_call(lf, f"log{base.this}", _doubles(lf, [sub(x)], "log"))
    x_, b = _doubles(lf, [sub(x), sub(base)], "log")
    return _elementary_call(lf, "logb", [x_, b])


def _pow(lf: _Lift, node: sge.Pow, sub: Sub, scope: list[Column]) -> E:
    # DuckDB's `power` is of doubles, whatever its arguments.
    args = _doubles(lf, [sub(node.this), sub(node.expression)], "power")
    opts = [_prefer("on_domain_error", lf.profile.domain_error)]
    return E(fn("power", args, dt.float64, opts), dt.float64)


def _angle(factor: float) -> Callable[..., E]:
    """`radians(x)` is `x * (pi / 180)` and `degrees(x)` `x * (180 / pi)`,
    DuckDB's own constants (`duckdb-radians-degrees`, #1938), so the product is
    the generated `DOUBLE * DOUBLE`."""

    def rule(lf: _Lift, node: sge.Expression, sub: Sub, scope: list[Column]) -> E:
        (x,) = _doubles(lf, [sub(node.this)], type(node).__name__.lower())
        k = E(literal(factor, dt.float64), dt.float64, factor)
        return _generated(lf, "DOUBLE * DOUBLE", [E(x, dt.float64), k])

    return rule


def _abs(lf: _Lift, node: sge.Abs, sub: Sub, scope: list[Column]) -> E:
    a = sub(node.this)
    if not (_numeric(a.type) or a.type.is_null()):
        raise SqlUnsupported(f"abs of a {a.type} is not supported", construct="function abs")
    t = dt.int32 if a.type.is_null() else a.type
    return E(fn("abs", [lf.to(a, t).json], t, _overflow(lf, t)), t)


def _rounding(name: str) -> Callable[..., E]:
    """`floor`, `ceil`, `round`: of a double, a double (an integer is one
    first for `floor` and `ceil`, as in DuckDB); `round` rounds halves away
    from zero, as DuckDB's of doubles does."""

    def rule(lf: _Lift, node: sge.Expression, sub: Sub, scope: list[Column]) -> E:
        a = sub(node.this)
        if a.type.is_decimal():
            raise SqlUnsupported(
                f"{name} of a DECIMAL is not supported yet", construct=f"function {name}"
            )
        digits = node.args.get("decimals") if name == "round" else None
        if name == "round" and a.type.is_integer() and digits is None:
            # DuckDB's `round` of an integer is itself, and no literal.
            return replace(a, literal=False)
        args = _doubles(lf, [a], name)
        if digits is not None:
            d = sub(digits)
            if not (d.constant and isinstance(d.value, int)):
                raise SqlUnsupported(
                    "round needs a constant number of digits",
                    CONSTANT_FIX,
                    construct="function round",
                )
            if a.type.is_integer():
                raise SqlUnsupported(
                    "round of an integer to digits is not supported yet", construct="function round"
                )
            args.append(literal(d.value, dt.int32))
        return E(fn(name, args, dt.float64), dt.float64)

    return rule


def _extremum(name: str) -> Callable[..., E]:
    def rule(lf: _Lift, node: sge.Expression, sub: Sub, scope: list[Column]) -> E:
        # DuckDB's `greatest` and `least` leave NULLs out.
        es = [sub(node.this), *(sub(a) for a in node.expressions)]
        t = lf.common(es, name)
        if t.is_null():
            return _always_null(lf, es)
        lf.enum_order(node, t)
        if t.is_array():
            _list_order(lf, node, [node.this, *node.expressions])
        sql = "BIGINT" if t.is_int64() else "DOUBLE" if t.is_float64() else None
        if sql is not None:
            # Of BIGINTs or DOUBLEs: the generated lift's, pairwise.
            g = es[0]
            for e in es[1:]:
                g = _generated(lf, f"{name}({sql}, {sql})", [lf.to(g, t), lf.to(e, t)])
            return g
        # Other types: pending generation (#268).
        return E(fn(f"{name}_skip_null", [lf.to(e, t).json for e in es], t), t)

    return rule


def _nullif(lf: _Lift, node: sge.Nullif, sub: Sub, scope: list[Column]) -> E:
    a, b = sub(node.this), sub(node.expression)
    if a.type.is_null():
        return _always_null(lf, [a, b])
    t = lf.common([a, b], "nullif")
    if _same(a.type, t):
        return E(fn("nullif", [lf.to(a, t).json, lf.to(b, t).json], t), t)
    # DuckDB's `NULLIF(a, b)` is `CASE WHEN a = b THEN NULL ELSE a END`
    # (`default_functions.cpp`): it compares in the common type and returns `a`
    # itself, at `a`'s type, never cast to the common one and back
    # (`duckdb-nullif-type`).
    same = fn("equal", _operands(lf, [a, b], "equal", node), dt.boolean)
    return E(if_then([(same, literal(None, a.type))], a.json), a.type)


def _sign(lf: _Lift, node: sge.Sign, sub: Sub, scope: list[Column]) -> E:
    # A TINYINT: -1, 0 or 1; 0 for NaN, as DuckDB's.
    a = sub(node.this)
    if not (_numeric(a.type) or a.type.is_null()) or a.type.is_decimal():
        raise SqlUnsupported(f"sign of a {a.type} is not supported yet", construct="function sign")
    sql = "DOUBLE" if a.type.is_float64() else "BIGINT"
    return _generated(lf, f"sign({sql})", [a])


def _isnan(lf: _Lift, node: sge.IsNan, sub: Sub, scope: list[Column]) -> E:
    # NULL for NULL, as in DuckDB.
    (x,) = _doubles(lf, [sub(node.this)], "isnan")
    return E(fn("is_nan", [x], dt.boolean), dt.boolean)


def _distinct_from(negate: bool) -> Callable[..., E]:
    def rule(lf: _Lift, node: sge.Expression, sub: Sub, scope: list[Column]) -> E:
        args = _operands(lf, [sub(node.this), sub(node.expression)], "IS DISTINCT FROM", node)
        same = fn("is_not_distinct_from", args, dt.boolean)
        return E(fn("not", [same], dt.boolean) if negate else same, dt.boolean)

    return rule


register(
    {
        sge.Column: _column,
        sge.Literal: _literal,
        sge.Boolean: _boolean,
        sge.Null: _null,
        sge.Paren: _paren,
        sge.Neg: _neg,
        sge.Add: _arith,
        sge.Sub: _arith,
        sge.Mul: _arith,
        sge.Div: _div,
        sge.IntDiv: _int_div,
        sge.Mod: modulus,
        sge.EQ: _compare,
        sge.NEQ: _compare,
        sge.LT: _compare,
        sge.LTE: _compare,
        sge.GT: _compare,
        sge.GTE: _compare,
        sge.And: _logical("and"),
        sge.Or: _logical("or"),
        sge.Not: _not,
        sge.Is: _is,
        sge.Between: _between,
        sge.In: _in,
        sge.Case: _case,
        sge.If: _if,
        sge.Coalesce: _coalesce,
        sge.Pow: _pow,
        sge.Abs: _abs,
        sge.Radians: _angle(math.pi / 180),
        sge.Degrees: _angle(180 / math.pi),
        sge.Log: _log,
        sge.Floor: _rounding("floor"),
        sge.Ceil: _rounding("ceil"),
        sge.Round: _rounding("round"),
        sge.Greatest: _extremum("greatest"),
        sge.Least: _extremum("least"),
        sge.Nullif: _nullif,
        sge.Sign: _sign,
        sge.IsNan: _isnan,
        sge.NullSafeEQ: _distinct_from(False),
        sge.NullSafeNEQ: _distinct_from(True),
        **{cls: _elementary for cls in _ELEMENTARY},
    }
)
