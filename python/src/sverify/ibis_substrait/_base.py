"""Shared parts of the Ibis producer: the expression and relation
translators, the dispatch tables the area modules register their rules
into, exact decimal types, and the entry points.

Part of the Ibis producer (`sverify.ibis_substrait`), derived from
ibis-substrait (Apache License 2.0); `__init__.py` notes the changes.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Mapping
from contextvars import ContextVar
from decimal import Decimal, localcontext
from functools import wraps
from keyword import iskeyword
from typing import Any

import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import ibis.expr.rules as rlz
import ibis.expr.types as ir

from sverify import _decimals, _enums, _functions
from sverify._dialect import DialectDifference
from sverify._unsupported import DECIMAL_MOD_38
from sverify.ibis_substrait._constructs import class_construct, op_construct, op_label
from sverify.plan_json import (
    INSTANT_NOTE,
    Json,
    ProducerUnsupported,
    Unsupported,
    call,
    cast_json,
    compiling,
    decimal_literal,
    decimal_type_of,
    field_ref,
    float_common,
    literal,
    plan,
    same_type,
    select,
)
from sverify.plan_json import decimal_dtype as _decimal

# --------------------------------------------------------------------------
# Expressions


#: Where each relation's columns start in the input of the expression being
#: translated: the input itself at 0, join tables at their join offsets.
Offsets = Mapping[Any, int]

#: Ibis's window functions that count from 0: ROW_NUMBER, RANK, DENSE_RANK
#: and NTILE.
_FROM_ZERO = (ops.RowNumber, ops.MinRank, ops.DenseRank, ops.NTile)

#: What a refusal says where a constant is needed (#176).
CONSTANT_FIX = "use a literal, or write each case with ifelse"


class Exprs:
    """Translates value expressions over one input."""

    def __init__(self, offsets: Offsets, windows: Mapping[Any, int] | None = None):
        self.offsets = offsets
        # Window functions computed beforehand, by column (see `project`).
        self.windows = windows or {}

    def __call__(self, op: Any, to: Any = None) -> Json:
        """`op`, cast to `to` when its type differs. A decimal `to` gives
        the scale: a decimal or integer is brought to it exactly (#27)."""
        if to is not None and to.is_decimal() and not op.dtype.is_null():
            return self.rescaled(op, to)
        if to is not None and to.is_floating():
            t = exact(op)
            if t.is_decimal() or to.is_float32() and op.dtype.is_float32() and t.is_float64():
                op = _branches_at(op, to)
            if (e := _at_float(op, to)) is not None:
                return e
        e = self.translate(op)
        if to is not None and not op.dtype.is_null() and not same_type(exact(op), to):
            return cast_json(e, to)
        return e

    def rescaled(self, op: Any, to: Any) -> Json:
        """`op` at the scale of the decimal `to`: a cast to that scale with
        the integer digits it has, or a constant at that scale."""
        t, s = exact(op), to.scale
        v = op.value if isinstance(op, ops.Literal) else None
        if t.is_decimal() and isinstance(v, float):
            v = Decimal(repr(v))
        if isinstance(v, int | Decimal) and not isinstance(v, bool):
            d = Decimal(v)
            # Exactly: the default context holds 28 digits, and a constant has up to 38.
            with localcontext(_decimals.EXACT):
                at_scale = d == d.quantize(Decimal(1).scaleb(-s))
            if at_scale:
                digits = len(str(abs(int(_decimals.scaled(d, s)))))
                return decimal_literal(d, _decimal(max(digits, s, 1), s))
        e = self.translate(op)
        if t.is_decimal() or t.is_integer():
            p, s0 = _digits(t, op)
            return e if s0 == s else cast_json(e, _decimal(p - s0 + s, s))
        return cast_json(e, to)

    def translate(self, op: Any) -> Json:
        if op in self.windows:
            ref = field_ref(self.windows[op])
            if isinstance(op, ops.WindowFunction) and isinstance(op.func, _FROM_ZERO):
                # Ibis's compiler subtracts 1, wherever the rank is read (#4338).
                return call("subtract", [ref, literal(1, dt.int64)])
            return ref
        rule = _RULES.get(type(op))
        if rule is None:
            name = type(op).__name__
            # A refusal with a reason names its exit there; the others are
            # the operations the producer does not map yet (#60).
            if reason := _REFUSED.get(name):
                raise ProducerUnsupported(
                    f"{op_label(name)} is not supported", reason, construct=class_construct(name)
                )
            raise ProducerUnsupported(
                f"{op_label(name)} is not supported yet ({_ISSUE_60})",
                construct=class_construct(name),
                issue=60,
            )
        return rule(self, in_doubles(op))


#: Why some operations are refused (#58).
#: Where the Ibis operations the producer does not map yet are tracked.
_ISSUE_60 = "see #60, https://github.com/AlexanderNenninger/sverify/issues/60"

_REFUSED: dict[str, str] = {}


def register_refusals(reasons: Mapping[str, str]) -> None:
    """Add one area's refusal reasons to `_REFUSED`, by operation name."""
    if dup := _REFUSED.keys() & reasons.keys():
        raise ValueError(f"refusals registered twice: {sorted(dup)}")
    _REFUSED.update(reasons)


#: The rule of each expression operation; each area module registers its own.
_RULES: dict[Any, Callable[[Exprs, Any], Json]] = {}


def register(rules: Mapping[Any, Callable[[Exprs, Any], Json]]) -> None:
    """Add one area's expression rules to `_RULES`; each operation has one rule."""
    if dup := _RULES.keys() & rules.keys():
        raise ValueError(f"rules registered twice: {sorted(t.__name__ for t in dup)}")
    _RULES.update(rules)


def _common(*types: Any) -> Any:
    stamps = [t for t in types if t.is_timestamp()]
    if any(t.timezone is not None for t in stamps) and any(t.timezone is None for t in stamps):
        # D53: Ibis leaves the two kinds as they are, and DuckDB or Spark would bring the
        # naive side to the session's zone; the conversion is written, not guessed.
        raise Unsupported(
            "a timestamp with a time zone and a timestamp without one are compared or combined "
            "(#1725): "
            'convert one with .cast("timestamp(\'UTC\', 6)") or .cast("timestamp") ' + INSTANT_NOTE,
            construct="TIMESTAMP WITH TIME ZONE",
        )
    # Ibis's precedence of a date and a timestamp, or of a decimal and a
    # double, follows the operands' order; DuckDB, which runs Ibis's SQL,
    # compares at the timestamp, or the floating type (#4340, #4341).
    if stamps and any(t.is_date() for t in types):
        return dt.highest_precedence(stamps)
    floats = [t for t in types if t.is_floating()]
    if floats and any(t.is_decimal() for t in types):
        f = dt.highest_precedence(floats)
        if f.is_float32():
            # DuckDB compares at FLOAT, and the model holds no decimal cast to
            # FLOAT (#4440).
            raise ProducerUnsupported(
                "a decimal and a float32 are combined, which DuckDB computes at FLOAT (fp32)",
                SINGLE_FIX,
                construct="CAST",
                issue=417,
            )
        return f
    return dt.highest_precedence([t for t in types if not t.is_null()] or [dt.null])


# --------------------------------------------------------------------------
# Decimals (#27, #67)
#
# Ibis types decimal arithmetic loosely: `decimal(15, 2) * decimal(15, 2)` is a
# `decimal(15, 2)` to Ibis, but its SQL computes the product exactly, at scale
# 4, as the Lean model does. The plan follows the SQL, so the producer works
# out each decimal's exact type here, as `Parse.decimalCall` does: `+` and `-`
# at the larger scale with one more integer digit, `×` at the sum of the
# scales, `SUM` ten more digits, `AVG` four more digits and decimal places,
# all at most 38 digits. A float constant next to a decimal is a decimal, as
# Ibis writes it into SQL (`0.05`); any other double makes a double.


def _float_const(op: Any) -> bool:
    """A finite float constant Ibis writes in fixed-point form (`0.05`), which
    DuckDB reads as a DECIMAL. Written with an exponent (`1e-05`, Python's
    `repr`) it is a DOUBLE (#4352, M17)."""
    return (
        isinstance(op, ops.Literal)
        and op.dtype.is_floating()
        and isinstance(op.value, float)
        and math.isfinite(op.value)
        and "e" not in repr(op.value)
    )


# --------------------------------------------------------------------------
# float32 (#1908, #5483, #5507)
#
# Ibis writes a float constant as a bare `0.1`, which DuckDB reads as a DECIMAL
# and brings to a REAL beside a float32, as it does an integer. Ibis types the
# result a float64 all the same, so `exact` says where a value is a float32.


#: What `exact` found for the plan being built, None outside one:
#: a memo across plans would keep every expression's tables alive, in-memory
#: data included (#4352, M51).
_TYPES: ContextVar[dict[Any, Any] | None] = ContextVar("_TYPES", default=None)


def _remembered(typed: Callable[[Any], Any]) -> Callable[[Any], Any]:
    """`typed`, computed once for each operation of a plan: it follows columns to
    their definitions, and a pipeline that uses each column twice would double
    the work at every step. Outside a plan, each call remembers for itself."""

    def look(op: Any) -> Any:
        memo = _TYPES.get()
        if memo is None:
            ours = _TYPES.set({})
            try:
                return look(op)
            finally:
                _TYPES.reset(ours)
        if (typed, op) not in memo:
            memo[typed, op] = typed(op)
        return memo[typed, op]

    return wraps(typed)(look)


def _is_single(*args: Any) -> bool:
    """Whether DuckDB brings `args` to a REAL as one value."""
    if not any(exact(a).is_float32() for a in args):
        return False
    t = float_common(exact(a) for a in args if not a.dtype.is_null())
    return t is not None and t.is_float32()


#: The exit of what DuckDB computes at FLOAT, which the model does not hold (#417).
_NO_SINGLES = "sverify has no single-precision arithmetic yet (#417)"
FLOAT_FIX = 'cast the column with .cast("float64") to compute in double'
SINGLE_FIX = f'cast the float32 column itself with .cast("float64"); {_NO_SINGLES}'


#: The operators of `cast_text`.
_OPERATORS: dict[type, str] = {
    ops.Add: "+", ops.Subtract: "-", ops.Multiply: "*", ops.Divide: "/", ops.FloorDivide: "//",
    ops.Modulus: "%", ops.Equals: "==", ops.NotEquals: "!=", ops.Less: "<", ops.LessEqual: "<=",
    ops.Greater: ">", ops.GreaterEqual: ">=",
}  # fmt: skip


#: The statistics of `cast_text`.
_STATISTICS: dict[type, str] = {
    ops.Sum: "sum", ops.Mean: "mean", ops.Median: "median", ops.Variance: "var",
    ops.StandardDev: "std",
}  # fmt: skip


def cast_text(op: Any) -> str | None:
    """`op` as Ibis code over `_`, its float32 columns cast to float64; None
    where it holds more than columns, constants, operators, `fill_null` and
    plain statistics, or a float32 that is no table's own column: Ibis drops the
    cast of one that it types float64 already, and DuckDB's SQL loses the cast
    of a `greatest` (#5572)."""
    match op:
        case ops.Field():
            name = op.name
            declared: Any = op.dtype
            # `_.count` is the table's method, and `_.class` no Python.
            plain = name.isidentifier() and not iskeyword(name) and not hasattr(ir.Table, name)
            ref = f"_.{name}" if plain else f"_[{name!r}]"
            if not exact(op).is_float32():
                return None if declared.is_float32() else ref  # a float32 constant's column
            own = same_type(declared, dt.float32) and _is_stored(op.rel, op.name)
            return f'{ref}.cast("float64")' if own else None
        case ops.Literal(value=bool() | int() | float() | str()):
            return repr(op.value)
        case ops.Coalesce(arg=(value, other)):
            parts = cast_text(value), cast_text(other)
            return f"{parts[0]}.fill_null({parts[1]})" if None not in parts else None
    if (name := _STATISTICS.get(type(op))) and op.where is None:
        if getattr(op, "how", "sample") != "sample" or (text := cast_text(op.arg)) is None:
            return None
        return f"({text}).{name}()" if type(op.arg) in _OPERATORS else f"{text}.{name}()"
    if (sign := _OPERATORS.get(type(op))) is None:
        return None
    sides = []
    for side in (op.left, op.right):
        if (text := cast_text(side)) is None:
            return None
        sides.append(f"({text})" if type(side) in _OPERATORS else text)
    return f"{sides[0]} {sign} {sides[1]}"


def single_fix(op: Any) -> str:
    """The exit of `op`, which DuckDB computes at FLOAT: its own text with the
    cast, where there is one."""
    text = cast_text(op)
    return SINGLE_FIX if text is None else f"write `{text}`; {_NO_SINGLES}"


def _at_float(op: Any, to: Any) -> Json | None:
    """`op` at the floating type `to`, where that is not a plain cast: a
    constant from the text Ibis writes for it, and the refusal of a column
    that would be rounded to a float32. None for the rest."""
    if to.is_float32() and (constant := _single_constant(op)) is not None:
        op = constant
    if isinstance(op, ops.Literal):
        if to.is_float32() and _float_const(op) and op.value:  # -0.0 keeps its sign
            # The checker folds the cast, rounding once as DuckDB does, or
            # refuses where it cannot (ruling 186 P3, `castConst`).
            return cast_json(decimal_literal(repr(op.value), exact(op)), to)
        if op.value is not None and (
            op.dtype.is_float32() or op.dtype.is_floating() and to.is_float64()
        ):
            return literal(op.value, to)
        return None
    if to.is_float32() and not op.dtype.is_null() and not exact(op).is_float32():
        if op.dtype.is_float32():
            if isinstance(op, ops.Binary):
                return None  # arithmetic has a refusal of its own (`_refuse_single`)
            raise ProducerUnsupported(
                "a value from a float32 constant, which Ibis types float32 and DuckDB computes "
                "as a DECIMAL or a DOUBLE, is not supported here",
                'write the constant as a Python float, or as `ibis.literal(0.1).cast("float32")` '
                "for one that is a float32 on every engine",
                construct="CAST",
                issue=417,
            )
        # A float64 to Ibis that comes here is computed from constants its SQL
        # writes as decimals.
        t = exact(op)
        other = "computed from decimal constants" if t.is_float64() else f"of type {t}"
        raise ProducerUnsupported(
            f"a float32 is compared or combined with a value {other}, which DuckDB does at "
            "FLOAT (fp32)",
            SINGLE_FIX,
            construct="CAST",
            issue=417,
        )
    return None


def _digits(t: Any, op: Any) -> tuple[int, int]:
    """`(precision, scale)` of a decimal or an integer (a constant's own digits,
    else a `BIGINT`'s 19)."""
    if t.is_decimal():
        if t.precision is None or t.scale is None:
            # Ibis's type of `floor`, `ceil` or `round` of a decimal constant (#2691).
            raise Unsupported(
                f"{type(op).__name__} of a decimal of unknown precision is not supported; "
                "cast it to DECIMAL(p, s)",
                construct=op_construct(op),
            )
        return t.precision, t.scale
    if isinstance(op, ops.Literal) and isinstance(op.value, int):
        return max(1, len(str(abs(op.value)))), 0
    return 19, 0


def holds(t: Any, values: Any) -> bool:
    """Whether type `t` holds each value of the type `values` as it is, for two decimals;
    True for other types, which Ibis gives as the model does."""
    if not (t.is_decimal() and values.is_decimal()) or None in (t.precision, t.scale):
        return True
    return t.scale >= values.scale and t.precision - t.scale >= values.precision - values.scale


def _decimal_args(*args: Any) -> bool:
    """Whether DuckDB computes or compares `args` as decimals: one of them is a
    decimal, and the others are decimals, integers or NULL (#4352, M16:
    `2**53 + 1 = 9007199254740992.0` is false)."""
    ts = [exact(a) for a in args]
    return any(t.is_decimal() for t in ts) and all(
        t.is_decimal() or t.is_integer() or t.is_null() for t in ts
    )


def _common_exact(args: Iterable[Any], t: Any = None) -> Any:
    """The type `args` are brought to as one value: for a value of type `t`
    (`CASE`, `COALESCE`), or without it for a comparison (`IN`). The largest
    scale and the most integer digits, or a floating type."""
    args = [a for a in args if not a.dtype.is_null()]
    if not _decimal_args(*args):
        if any(exact(a).is_floating() for a in args):
            return dt.float32 if _is_single(*args) else dt.float64
        return _common(*(exact(a) for a in args)) if t is None else t
    return _decimal(*_decimals.common(_digits(exact(a), a) for a in args))


def _definition(rel: Any, name: str) -> Any:
    """The expression that computes column `name` of `rel`, None where there
    is none (a table's own column)."""
    if isinstance(rel, ops.TableUnnest) and name == rel.column_name:
        # Its `values` hold the list under this name.
        return ops.Unnest(rel.column)
    if isinstance(rel, ops.FillNull):
        # Ibis's rewrite (`fill_null_to_select`): a scalar replaces in every nullable column.
        value: Any = rel.replacements
        if isinstance(value, Mapping):
            value = value.get(name)
        elif not rel.parent.schema[name].nullable:
            value = None
        column = ops.Field(rel.parent, name)
        return column if value is None else ops.Coalesce((column, value))
    for attr in ("values", "groups", "metrics"):
        v = getattr(rel, attr, None)
        if v is not None and name in v:
            return v[name]
    return None


def _is_stored(rel: Any, name: str) -> bool:
    """Whether column `name` of `rel` is a table's own, or the elements of its list, renamed
    at most."""
    while True:
        value = _definition(rel, name)
        while isinstance(value, ops.Alias | ops.Unnest):
            value = value.arg
        if isinstance(value, ops.Field):
            rel, name = value.rel, value.name
        elif value is None and isinstance(getattr(rel, "parent", None), ops.Relation):
            rel = rel.parent
        else:
            return value is None and not isinstance(rel, ops.Set)


def _field_exact(rel: Any, name: str) -> Any:
    """The exact type of column `name` of `rel`, from the expression that
    computes it."""
    rel, name = _source(rel, name)
    schema: Any = rel.schema
    if (value := _definition(rel, name)) is not None:
        return exact(value)
    if isinstance(rel, ops.Set):
        # A left-deep chain has one side per input: no recursion over it (#2769).
        sides = []
        while isinstance(rel, ops.Set):
            sides.append(ops.Field(rel.right, name))
            rel = rel.left
        return _common_exact([ops.Field(rel, name), *reversed(sides)], schema[name])
    return schema[name]


def _source(rel: Any, name: str) -> tuple[Any, str]:
    """The step that computes column `name` of `rel`, or its table, and the column's
    name there: past the steps that only hand it on. A loop, not recursion: a pipeline
    may have hundreds of them (#6745)."""
    while True:
        value = _definition(rel, name)
        parent = getattr(rel, "parent", None)
        if isinstance(value, ops.Field):
            rel, name = value.rel, value.name
        elif value is None and isinstance(parent, ops.Relation) and name in parent.schema:
            rel = parent
        else:
            return rel, name


def _branches(op: Any) -> list[Any]:
    """The operands of `op` that its result takes the type of: a `CASE`'s results, the
    arguments of `COALESCE`, `GREATEST`, `LEAST` and `NULLIF`."""
    match op:
        case ops.IfElse():
            return [op.true_expr, op.false_null_expr]
        case ops.SearchedCase() | ops.SimpleCase():
            return [*op.results, op.default]
        case ops.Coalesce() | ops.Greatest() | ops.Least():
            return list(op.arg)
        case ops.NullIf():
            return [op.arg, op.null_if_expr]
    return []


class AsIbis(ops.Value):
    """`arg`, which Ibis sees at its own type `to`, and the plan at its exact type. Ibis then
    types and accepts what the user wrote above `arg` as it did for them: it gives a product
    of decimals too few decimal places, and refuses some arithmetic at the exact types."""

    arg: ops.Value
    to: dt.DataType

    shape = rlz.shape_like("arg")

    @property
    def dtype(self) -> Any:
        return self.to


def _branches_at(op: Any, to: Any) -> Any:
    """`op` with each of its branches cast to the floating `to`: the same value,
    as rounding keeps the order, and the plan of `ifelse(c, 0.5, 0.25)` keeps
    its constants."""
    if isinstance(op, ops.NullIf) or not (branches := _branches(op)):
        return op  # `NULLIF` compares its operands as they are

    def cast(a: Any) -> Any:
        if isinstance(a, tuple):
            return tuple(map(cast, a))
        return ops.Cast(a, to) if a in branches and not a.dtype.is_null() else a

    kept = ("bool_expr", "base", "cases")
    return op.copy(
        **{n: cast(a) for n, a in zip(op.argnames, op.args, strict=True) if n not in kept}
    )


#: The relations each of whose rows has its input's values, with no NULL of its
#: own as an outer join's.
_KEEPS_VALUES = (ops.Filter, ops.Sort, ops.Limit, ops.Distinct, ops.DropColumns)


def _single_constant(op: Any) -> Any:
    """The float32 constant that every row of the column `op` holds, or None."""
    while op.dtype.is_float32():
        if isinstance(op, ops.Literal):
            return op
        if isinstance(op, ops.Alias):
            op = op.arg
        elif not isinstance(op, ops.Field):
            return None
        elif isinstance(op.rel, ops.Project | ops.Aggregate):
            op = _definition(op.rel, op.name)
        elif isinstance(op.rel, _KEEPS_VALUES):
            op = ops.Field(op.rel.parent, op.name)
        else:
            return None
    return None


@_remembered
def exact(op: Any) -> Any:
    """The type of `op`'s value in the plan: Ibis's, except for decimals, and
    for a float32 that Ibis types a float64 (`_exact_float`)."""
    if isinstance(op, AsIbis):
        return exact(op.arg)
    t = op.dtype
    branches = _branches(op)
    _common(*(b.dtype for b in branches))  # refuses an instant mixed with a timestamp
    stamps = any(b.dtype.is_timestamp() for b in branches)
    dates = any(b.dtype.is_date() for b in branches)
    if stamps and (t.is_date() or (dates and isinstance(op, ops.NullIf))):
        # Ibis types `ifelse(c, ts, d)` a date, and its SQL gives the
        # timestamp, time of day and all (#4340). `NULLIF(a, b)` is `a` to
        # the SQL, and Ibis types `d.nullif(ts)` a timestamp.
        raise Unsupported(
            f"{op_label(type(op).__name__)} of a date and a timestamp has one type to Ibis "
            'and the other to its SQL; cast the timestamp with .cast("date"), or the '
            'date with .cast("timestamp")',
            construct=op_construct(op),
        )
    if not (t.is_floating() or t.is_decimal()):
        return t
    match op:
        case ops.Literal(value=v) if v is not None:
            if t.is_decimal():
                return decimal_type_of(v)
            if _float_const(op):
                return decimal_type_of(repr(v))
            return dt.float64 if math.isfinite(v) else t
        case ops.Field():
            return _field_exact(op.rel, op.name)
        case ops.ScalarSubquery():
            rel: Any = op.rel
            return _field_exact(rel, rel.schema.names[0])
        case ops.WindowFunction():
            return exact(op.func)
        case ops.Add() | ops.Subtract() | ops.Multiply() | ops.Modulus():
            if not _decimal_args(op.left, op.right):
                return dt.float32 if _is_single(op.left, op.right) else dt.float64
            return _computed(op)
        case ops.Divide():
            return dt.float32 if _is_single(op.left, op.right) else dt.float64
        case ops.Clip() if t.is_floating() and exact(op.arg).is_decimal():
            bounds = [b for b in (op.lower, op.upper) if b is not None]
            return _common_exact([op.arg, *bounds], t)
        case ops.Clip() if t.is_decimal() and (a := exact(op.arg)).is_decimal():
            # The column's scale, and the integer digits of the widest bound.
            bounds = [_digits(exact(b), b) for b in (op.lower, op.upper) if b is not None]
            ints = max([a.precision - a.scale] + [p - s for p, s in bounds])
            return _decimal(ints + a.scale, a.scale)
        case _ if isinstance(op, _KEEPS_TYPE):
            return exact(op.arg)
        case ops.Sum() if (a := exact(op.arg)).is_decimal():
            return _decimal(*_decimals.sum_digits((a.precision, a.scale)))
        case ops.Mean() if t.is_decimal() and (a := exact(op.arg)).is_decimal():
            return _decimal(*_decimals.avg_digits((a.precision, a.scale)))
        # A function of doubles, and a sum or mean of them: Ibis's type is its decimal
        # argument's, and its SQL's value a double (#6753).
        case ops.MathUnary() | ops.Variance() | ops.StandardDev() if t.is_decimal():
            return dt.float64
        case ops.Sum() | ops.Mean() if t.is_decimal():
            return dt.float64
    return _common_exact(branches, t) if branches else t


def _computed(op: Any) -> Any:
    """The decimal type of `op`, arithmetic of decimals and integers."""
    a, b = _digits(exact(op.left), op.left), _digits(exact(op.right), op.right)
    if isinstance(op, ops.Modulus):
        digits = _decimals.mod_digits(a, b)
    else:
        digits = (_decimals.mul if isinstance(op, ops.Multiply) else _decimals.add)(a, b)
    if digits is None and op.dtype.is_decimal():
        raise ProducerUnsupported(DECIMAL_MOD_38, construct=op_construct(op))
    if digits is None or digits[1] > _decimals.MAX_DIGITS:
        raise ProducerUnsupported(
            f"{op_label(type(op).__name__)} here needs a decimal of more than "
            f"{_decimals.MAX_DIGITS} digits, which DuckDB does not compute as one",
            FLOAT_FIX,
            construct=op_construct(op),
        )
    return _decimal(*digits)


class AsFloat(ops.Value):
    """`arg`, a decimal, under the float64 that Ibis types it: a decimal still
    to the plan, as `i * 0.1` is. `sverify._linear` finishes a kept `SUM`,
    `MIN` or `MAX` of such numbers with it."""

    arg: ops.Value

    shape = rlz.shape_like("arg")
    dtype = dt.float64


class Declared(ops.Value):
    """A column `arg` of the plan's output, at the type Ibis declares."""

    arg: ops.Value

    shape = rlz.shape_like("arg")
    dtype = rlz.dtype_like("arg")


#: The operations whose decimals `exact` types as the model does.
_TYPED = (
    ops.Literal, ops.Field, ops.ScalarSubquery, ops.WindowFunction, ops.Alias, ops.Cast, AsIbis,
    ops.Add, ops.Subtract, ops.Multiply, ops.Negate, ops.Abs, ops.Clip, ops.Min, ops.Max, ops.Sum,
    ops.Mean, ops.IfElse, ops.SearchedCase, ops.SimpleCase, ops.Coalesce, ops.Greatest, ops.Least,
    ops.NullIf,
)  # fmt: skip


def _has_type(op: Any) -> bool:
    """Whether `exact(op)` holds every value of a decimal `op` if it does for the operands.
    It is Ibis's type for an operation outside `_TYPED`, which has too few places for
    `(a * b) % 5`, and for the first or any value of a product (#5678)."""
    if isinstance(op, _TYPED):
        return True
    if isinstance(op, ops.Modulus) and _decimal_args(op.left, op.right):
        a, b = _digits(exact(op.left), op.left), _digits(exact(op.right), op.right)
        digits = _decimals.mod_digits(a, b)
        return digits is not None and holds(exact(op), _decimal(*digits))
    if isinstance(op, ops.ArrayIndex | ops.StructField | ops.Unnest):
        # Of a table's own list or struct.
        return isinstance(op.arg, ops.Field) and _is_stored(op.arg.rel, op.arg.name)
    return isinstance(op, _KEEPS_TYPE) and holds(exact(op), exact(op.arg))


def untyped(op: Any) -> Any:
    """The decimal that `exact` doesn't know the type of, among those that decide the type of
    `op`, followed as `exact` follows them; None without one. A condition decides none, and a
    cast states its type, whatever its operand is."""
    todo, seen = [op], set()
    while todo:
        op = todo.pop()
        if op in seen or not op.dtype.is_decimal() or isinstance(op, ops.Cast):
            continue
        seen.add(op)
        if isinstance(op, ops.ScalarSubquery):
            op = ops.Field(op.rel, next(iter(op.rel.schema)))
        if not isinstance(op, ops.Field):
            if not _has_type(op):
                return op
            args = (a if isinstance(a, tuple) else (a,) for a in op.args)
            todo += [a for group in args for a in group if isinstance(a, ops.Value)]
        elif (value := _definition(op.rel, op.name)) is not None:
            todo.append(value)
        elif isinstance(op.rel, ops.Set):
            todo += [ops.Field(op.rel.left, op.name), ops.Field(op.rel.right, op.name)]
        else:
            rel = getattr(op.rel, "parent", None)
            if isinstance(rel, ops.Relation) and op.name in rel.schema:
                todo.append(ops.Field(rel, op.name))
    return None


#: The operations that give one of their argument's values, or its negative.
_KEEPS_TYPE = (
    AsFloat, ops.Alias, ops.Negate, ops.Abs, ops.NullIf, ops.Min, ops.Max, ops.First, ops.Last,
    ops.Arbitrary, ops.Mode, ops.ArgMin, ops.ArgMax, ops.Lag, ops.Lead, ops.NthValue, ops.Clip,
)  # fmt: skip

#: The operations whose rule reads a decimal that Ibis types a float64
#: (`i * 0.1`) as DuckDB does, or refuses it. The others get it as a double.
_TAKES_DECIMALS = (
    *_KEEPS_TYPE, ops.Binary, ops.Between, ops.InValues, ops.IfElse, ops.SearchedCase,
    ops.SimpleCase, ops.Bucket, ops.Coalesce, ops.Greatest, ops.Least, ops.IsNull, ops.NotNull,
    ops.Floor, ops.Ceil, ops.Round, ops.Cast, ops.TryCast, ops.TypeOf, ops.Sum, ops.Count,
    ops.CountDistinct, ops.Median, ops.Quantile, ops.Array, ops.ArrayCollect, ops.ArrayMap,
    ops.ArrayContains, ops.InSubquery, Declared,
)  # fmt: skip


def in_doubles(op: Any) -> Any:
    """`op` with each operand that is a decimal to DuckDB and a float to Ibis
    cast to the double, as DuckDB does for a function of doubles. The operations
    of `_TAKES_DECIMALS` keep theirs."""
    if isinstance(op, _TAKES_DECIMALS):
        return op

    def double(a: Any) -> Any:
        if isinstance(a, tuple):
            return tuple(map(double, a))
        if isinstance(a, ops.Value) and a.dtype.is_floating() and exact(a).is_decimal():
            return ops.Cast(a, dt.float64)
        return a

    args = [double(a) for a in op.__args__]
    return op if args == list(op.__args__) else type(op)(*args)


def at_types(input: Json, op: Any, to: Mapping[str, Any]) -> Json:
    """`input`, the plan of `op` below a set operation or `IN`, its columns at the types `to`:
    a float32 beside a double is widened, and a decimal has the places of the one it meets
    (#5715), which changes no value."""
    if not any(_moves(_field_exact(op, n), t) for n, t in to.items()):
        return input
    x, names = Exprs({op: 0}), op.schema.names
    return select(input, len(names), [x(ops.Field(op, n), to.get(n)) for n in names])


def _moves(own: Any, to: Any) -> bool:
    """Whether a column of type `own` is cast to be one of type `to`. Two decimals of one
    scale differ in no value."""
    if own.is_decimal() and to.is_decimal():
        return own.scale != to.scale
    return not same_type(own, to)


def refuse_nested(op: Any, *elements: Any) -> None:
    """Refuse a list whose elements the plan computes at another type than Ibis's: float32s
    or decimals that Ibis types float64, or doubles that it types decimals (#6753). A later use
    of an element would not see DuckDB's type."""
    for e in elements:
        decimal, exactly = e.dtype.is_decimal(), exact(e)
        if isinstance(e, ops.Literal) or not (
            exactly.is_floating() if decimal else e.dtype.is_floating() and exactly.is_decimal()
        ):
            continue
        computed, typed = ("doubles", "decimals") if decimal else ("decimals", "float64")
        raise ProducerUnsupported(
            f"{op_label(type(op).__name__)} of numbers that DuckDB computes as {computed} and Ibis "
            f"types {typed} is not supported",
            FLOAT_FIX,
            construct=op_construct(op),
        )
    if any(e.dtype.is_float64() and exact(e).is_float32() for e in elements):
        raise ProducerUnsupported(
            f"{op_label(type(op).__name__)} of a float32 and a constant, FLOAT (fp32) to DuckDB, "
            "is not supported",
            SINGLE_FIX,
            construct=op_construct(op),
            issue=417,
        )


#: The type of a constant without its own in Ibis's SQL: DuckDB's default decimal (IB-25).
BARE_DECIMAL = dt.Decimal(18, 3)


def _at_sql_type(op: Any, kwargs: Any) -> Any:
    """`op`, a node of an expression whose operands are `kwargs`, at its type in Ibis's SQL on
    DuckDB where the plan reads a decimal at another one: the default type of a constant
    without its own (IB-25), a `TINYINT` for a sign, a double for a mean (IB-20) and the places
    of the finest bound for a clip."""
    windowed = isinstance(op, ops.WindowFunction) and isinstance(op.func, ops.Mean)
    # A window takes no cast for its function, and a mean is a double whatever it is of.
    new = op.__recreate__(kwargs) if kwargs and not windowed else op
    if isinstance(op, ops.FillNull):
        # It holds its constants as plain values.
        names: Any = op.schema
        filled = {n: _definition(new, n) for n in names}
        return ops.Project(
            new.parent,
            {
                n: ops.Coalesce((v.arg[0], _at_sql_type(v.arg[1], None)))
                if isinstance(v, ops.Coalesce)
                else v
                for n, v in filled.items()
            },
        )
    if not isinstance(op, ops.Value) or not op.dtype.is_decimal() or not exact(op).is_decimal():
        return new
    to: Any = None
    match new:
        case ops.Literal(value=v) if v is not None and op.dtype.precision is None:
            to = BARE_DECIMAL
        case ops.Sign():
            to = dt.Decimal(1, 0)
        case ops.Mean() | ops.WindowFunction(func=ops.Mean()):
            to = dt.float64
        case ops.Clip():
            bounds = [b for b in (new.lower, new.upper) if b is not None]
            return AsIbis(ops.Least((new.arg, *bounds)), op.dtype)
    return new if to is None else AsIbis(ops.Cast(new, to), op.dtype)


def refuse_text(op: Any) -> None:
    """Refuse the text of a decimal, or of a list of them, that has other decimal places in
    Ibis's SQL (`_at_sql_type`): `sign` gives `'1.00'` in the plan and `'1'` there (#6774)."""
    if isinstance(op, ops.ArrayIndex):
        op = op.arg
    if op.dtype.is_array():
        for n in op.find(lambda n: isinstance(n, ops.Value) and n.dtype.is_array()):
            for a in n.__args__:
                for e in a if isinstance(a, tuple) else (a,):
                    if isinstance(e, ops.Value) and e.dtype.is_decimal():
                        refuse_text(e)
        return
    if not (t := exact(op)).is_decimal() or (there := op.replace(_at_sql_type)) == op:
        return
    if untyped(there) is None and (u := exact(there)).is_decimal() and u.scale == t.scale:
        return
    raise ProducerUnsupported(
        "the text of a decimal that Ibis's SQL on DuckDB computes at another type is not supported",
        "cast the number to a decimal type of your choice first, other than the one Ibis gives "
        'it, such as .cast("decimal(18, 2)")',
        construct="CAST",
        issue=6774,
    )


def _unary(name: str) -> Callable[[Exprs, Any], Json]:
    return lambda x, op: call(name, [x(op.arg)])


#: What the function table's arguments are cast to (`sverify._functions`).
_CASTS = {"str": None, "int": dt.int64, "float": dt.float64}


def table_rules(
    area: str, by_group: Mapping[str, Callable[[str], Callable[[Exprs, Any], Json]]] | None = None
) -> dict[Any, Callable[[Exprs, Any], Json]]:
    """The rules of an area's rows of the function table, by Ibis operation:
    the group's rule (`by_group`, of the function's name), or by default the
    function of the operation's arguments, each cast to the row's kind."""

    def plain(f: _functions.Fn) -> Callable[[Exprs, Any], Json]:
        casts = [_CASTS[k] for k in f.args]
        return lambda x, op: call(f.name, [x(a, t) for a, t in zip(op.args, casts, strict=True)])

    by_group = by_group or {}
    return {
        getattr(ops, n): by_group[f.group](f.name) if f.group in by_group else plain(f)
        for f in _functions.area(area)
        for n in f.ibis
    }


def rel(op: Any) -> Json:
    rule = _RELS.get(type(op))
    if rule is None:
        raise ProducerUnsupported(
            f"{op_label(type(op).__name__)} is not supported yet ({_ISSUE_60})",
            construct=op_construct(op),
            issue=60,
        )
    return rule(op)


#: The rule of each relation operation; area modules register theirs.
_RELS: dict[Any, Callable[[Any], Json]] = {}


def register_rels(rules: Mapping[Any, Callable[[Any], Json]]) -> None:
    """Add one area's relation rules to `_RELS`; each operation has one rule."""
    if dup := _RELS.keys() & rules.keys():
        raise ValueError(f"relation rules registered twice: {sorted(t.__name__ for t in dup)}")
    _RELS.update(rules)


def _sort_key(x: Exprs, k: Any) -> Json:
    order = "ASC" if k.ascending else "DESC"
    nulls = "FIRST" if k.nulls_first else "LAST"
    return {"expr": x(k.arg), "direction": f"SORT_DIRECTION_{order}_NULLS_{nulls}"}


# --------------------------------------------------------------------------
# Plans


def leaves(op: Any) -> dict[str, Any]:
    """The tables `op` reads, by name: a plan names a table by its name
    alone (#4328).

    Raises:
        Unsupported: Two different tables share a name, such as `orders` of
            two databases, or two unbound tables of one name with
            different schemas.
    """
    out: dict[str, Any] = {}
    for t in op.find((ops.UnboundTable, ops.DatabaseTable)):
        if out.setdefault(t.name, t) != t:
            raise ProducerUnsupported(
                f"the expression reads two tables named {t.name!r}",
                "a plan names a table by its name alone, without its database or "
                "schema; give each table its own name",
                construct="FROM",
            )
    return out


def _at_schema(op: Any) -> Json:
    """The relation `op`, its columns at the types Ibis declares: one that Ibis
    types a float64 and DuckDB computes as a decimal is rounded to the double
    here, and nowhere before."""
    if isinstance(op, ops.Project | ops.DummyTable):
        values = {n: Declared(v) if v.dtype.is_floating() else v for n, v in op.values.items()}
        return rel(op.copy(values=values))
    # The plan before the types: `exact` then knows the columns below.
    out, types = rel(op), op.schema
    columns = [ops.Field(op, n) for n in types.names]
    if not any(_undeclared(c) for c in columns):
        return out
    x = Exprs({op: 0})
    return select(out, len(columns), [x(Declared(c)) for c in columns])


def _undeclared(v: Any) -> bool:
    """Whether the plan computes `v` at another type than the floating one Ibis
    declares; a float32 stands for a float64 (#5507)."""
    t = exact(v)
    return v.dtype.is_floating() and (t.is_decimal() or v.dtype.is_float32() and t.is_float64())


def returned_as_interval(v: Any) -> bool:
    """Whether the engines return the interval `v` as one: it's the time between two
    timestamps, or taken from such values alone. The plan computes every other interval as an
    integer, its microseconds."""
    todo, seen = [v], set()  # a list, not recursion: a pipeline may have hundreds of steps
    while todo:
        if (v := todo.pop()) in seen:
            continue
        seen.add(v)
        match v:
            case ops.TimestampDiff():
                of = None
            case ops.Field(rel=rel, name=name):
                parent = getattr(rel, "parent", None)
                if (value := _definition(rel, name)) is not None:
                    of = [value]
                elif isinstance(rel, ops.Set):
                    of = [ops.Field(rel.left, name), ops.Field(rel.right, name)]
                elif isinstance(parent, ops.Relation) and name in parent.schema:
                    of = [ops.Field(parent, name)]
                else:
                    of = []
            case ops.ScalarSubquery():
                schema: Any = v.rel.schema
                of = [ops.Field(v.rel, schema.names[0])]
            case ops.WindowFunction(func=func):
                of = [func]
            case ops.NullIf(arg=arg):
                of = [arg]
            case _:
                of = [
                    a for a in v.__children__ if isinstance(a, ops.Value) and a.dtype.is_interval()
                ]
        if of is None:
            continue
        if not of:
            return False
        todo += of
    return True


def _refuse_integer_intervals(op: Any) -> None:
    """Refuse an output column that Ibis types an interval and that a run would return as an
    integer (#6739), and one that holds intervals in a list, which are integers too."""
    for name, t in op.schema.items():
        if t.is_interval() and returned_as_interval(ops.Field(op, name)):
            continue
        if _enums.holds(t, lambda x: x.is_interval()):
            raise ProducerUnsupported(
                f"an output column that holds an interval, {name}, is not supported unless it is "
                "the time between two timestamps",
                hint="select a number of one unit in its place, such as n for n.as_interval('D'), "
                'or b.delta(a, unit="day") for the days between two dates',
                construct="INTERVAL",
            )


def to_substrait(expr: ir.Table, semantics: str = "portable") -> Json:
    """The Substrait plan of an Ibis table expression, as protobuf JSON. Under
    `semantics="polars"`, integer `//` and `%` are Polars's: they state
    `division_type` = `FLOOR` (`Profile.polars`)."""
    return plan_and_differences(expr, semantics)[0]


def plan_and_differences(
    expr: ir.Table, semantics: str = "portable"
) -> tuple[Json, tuple[DialectDifference, ...]]:
    """`to_substrait`, and where the portable semantics reads the DuckDB SQL inside `expr`
    differently from DuckDB (`Report.dialect_differences`)."""
    from sverify._plugins import check_declared_types

    check_declared_types(expr)
    leaves(expr.op())
    from sverify.ibis_substrait.prune import prune_unmentioned

    expr = prune_unmentioned(expr)
    memo = _TYPES.set({})
    try:
        with compiling(semantics) as compiler:
            op: Any = expr.op()
            _refuse_integer_intervals(op)
            out = plan(compiler, _at_schema(op), list(op.schema.names))
            return out, tuple(dict.fromkeys(compiler.differences))
    except RecursionError:
        raise Unsupported(
            "the pipeline has more steps than fit in one plan; store a step in the middle "
            "as a table and read it",
            construct="NESTING DEPTH",
        ) from None
    finally:
        _TYPES.reset(memo)


def to_substrait_json(expr: ir.Table, semantics: str = "portable") -> str:
    return json.dumps(to_substrait(expr, semantics))
