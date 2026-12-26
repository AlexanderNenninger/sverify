"""Shared parts of the Ibis producer: the expression and relation
translators, the dispatch tables the area modules register their rules
into, exact decimal types, and the entry points.

Part of the Ibis producer (`sverify.ibis_substrait`), derived from
ibis-substrait (Apache License 2.0); `__init__.py` notes the changes.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal, localcontext
from typing import Any

import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import ibis.expr.rules as rlz
import ibis.expr.types as ir

from sverify import _decimals, _functions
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
    literal,
    plan,
    same_type,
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
        e = self.translate(op)
        if to is not None and not op.dtype.is_null() and not same_type(exact(op), to):
            return cast_json(e, to)
        return e

    def operand(self, op: Any) -> Json:
        """An argument of decimal arithmetic or a comparison, which the model
        computes at a common scale itself: a float constant as its decimal."""
        if _float_const(op):
            return literal(_const_decimal(op), dt.Decimal(precision=None, scale=None))
        return self(op)

    def rescaled(self, op: Any, to: Any) -> Json:
        """`op` at the scale of the decimal `to`: a cast to that scale with
        the integer digits it has, or a constant at that scale."""
        t, s = exact(op), to.scale
        v = op.value if isinstance(op, ops.Literal) else None
        if _float_const(op) or (isinstance(v, int | Decimal) and not isinstance(v, bool)):
            d = _const_decimal(op) if _float_const(op) else Decimal(op.value)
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
        return rule(self, op)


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
            raise Unsupported(
                "a decimal and a float32 are compared or combined; DuckDB computes at FLOAT, "
                'which the model does not hold: cast the float32 with .cast("float64")',
                construct="CAST",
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


def _const_decimal(op: Any) -> Decimal:
    """A float constant as the decimal Ibis's SQL writes for it."""
    return Decimal(repr(op.value))


def _digits(t: Any, op: Any) -> tuple[int, int]:
    """`(precision, scale)` of a decimal, an integer (a constant's own digits,
    else a `BIGINT`'s 19) or a float constant (its decimal)."""
    if _float_const(op):
        d = decimal_type_of(_const_decimal(op))
        return d.precision, d.scale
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
    """Whether `args` compute as decimals: one of them is a decimal, and the
    others are decimals, integers, float constants or NULL."""
    ts = [exact(a) for a in args]
    return any(t.is_decimal() for t in ts) and all(
        t.is_decimal() or t.is_integer() or t.is_null() or _float_const(a)
        for a, t in zip(args, ts, strict=True)
    )


def _compared_as_decimals(*args: Any) -> bool:
    """Whether a comparison of `args` compares decimals: `_decimal_args`, or
    integers next to a fixed-point float constant, which DuckDB reads as a
    DECIMAL and compares exactly (#4352, M16: `2**53 + 1 = 9007199254740992.0`
    is false)."""
    return _decimal_args(*args) or (
        any(_float_const(a) for a in args)
        and all(exact(a).is_integer() or a.dtype.is_null() or _float_const(a) for a in args)
    )


def _rounds_first(args: list[Any]) -> bool:
    """Whether the plan of a query gives `args`, the values of one `CASE`, the type of a first one
    with fewer decimal places than a later one has (#5715): a remainder has more than `exact`
    says outside `remainders_kept`, which gives the type that the plan casts the others to. A
    refresh that kept every place would differ from the plan."""
    has = [_digits(exact(a), a)[1] for a in args]
    ours, memo = _REMAINDERS.set(False), _EXACT.set({})
    try:
        to = _decimal(*_decimals.common(_digits(exact(a), a) for a in args))
        cast = isinstance(args[0], ops.Literal) or not same_type(exact(args[0]), to)
    finally:
        _EXACT.reset(memo)
        _REMAINDERS.reset(ours)
    return (to.scale if cast else has[0]) < max(has)


def _common_exact(args: Iterable[Any], t: Any, compared: bool = False) -> Any:
    """The type `args` are brought to as one value (`CASE`, `COALESCE`, or
    with `compared`, `IN`): the largest scale and the most integer digits,
    or a double."""
    args = [a for a in args if not a.dtype.is_null()]
    if not (_compared_as_decimals if compared else _decimal_args)(*args):
        return dt.float64 if any(exact(a).is_floating() for a in args) else t
    if _REMAINDERS.get() and not compared and _rounds_first(args):
        raise Unsupported(
            "a value with fewer decimal places before a remainder in one CASE or UNION is "
            "computed again, as its plan rounds (#5715)",
            construct="CASE",
        )
    return _decimal(*_decimals.common(_digits(exact(a), a) for a in args))


def _field_exact(rel: Any, name: str) -> Any:
    """The exact type of column `name` of `rel`, from the expression that
    computes it."""
    schema: Any = rel.schema
    for attr in ("values", "groups", "metrics"):
        v = getattr(rel, attr, None)
        if v is not None and name in v:
            return exact(v[name])
    if isinstance(rel, ops.Set):
        sides = [ops.Field(rel.left, name), ops.Field(rel.right, name)]
        return _common_exact(sides, schema[name])
    parent = getattr(rel, "parent", None)
    if isinstance(parent, ops.Relation) and name in parent.schema:
        return exact(ops.Field(parent, name))
    return schema[name]


#: `exact`'s memo for the plan being built, None outside one: a memo across
#: plans would keep every expression's tables alive, in-memory data included
#: (#4352, M51).
_EXACT: ContextVar[dict[Any, Any] | None] = ContextVar("_EXACT", default=None)


def exact(op: Any) -> Any:
    """The type of `op`'s value in the plan: Ibis's, except for decimals."""
    memo = _EXACT.get()
    if memo is None:
        return _exact(op)
    if op not in memo:
        memo[op] = _exact(op)
    return memo[op]


#: Whether `exact` gives a decimal remainder the places it has (`remainders_kept`).
_REMAINDERS: ContextVar[bool] = ContextVar("_REMAINDERS", default=False)


@contextmanager
def remainders_kept() -> Iterator[None]:
    """Inside, `exact` gives a remainder of decimals the model's type where Ibis's has too few
    places: a refresh that kept `(a * b) % 5` at Ibis's type rounded it (#5678). A query's own
    plan is written outside: the type would change its text (the type of a `NULL` or a
    constant beside a remainder), and with it a stored node's digest. No type memoised outside
    is read inside, or the other way round: `exact` starts without a memo here, and gets the
    old one back after, also where a planner raises. Another thread sees neither."""
    ours, memo = _REMAINDERS.set(True), _EXACT.set({})
    try:
        yield
    finally:
        _EXACT.reset(memo)
        _REMAINDERS.reset(ours)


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


def _exact(op: Any) -> Any:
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
    if not t.is_decimal():
        return t
    match op:
        case ops.Literal(value=v) if v is not None:
            return decimal_type_of(v)
        case ops.Field():
            return _field_exact(op.rel, op.name)
        case ops.ScalarSubquery():
            rel: Any = op.rel
            return _field_exact(rel, rel.schema.names[0])
        case ops.WindowFunction():
            return exact(op.func)
        case ops.Add() | ops.Subtract() | ops.Multiply():
            if not _decimal_args(op.left, op.right):
                return dt.float64
            a, b = _digits(exact(op.left), op.left), _digits(exact(op.right), op.right)
            rule = _decimals.mul if isinstance(op, ops.Multiply) else _decimals.add
            return _decimal(*rule(a, b))
        case ops.Modulus() if _REMAINDERS.get() and _decimal_args(op.left, op.right):
            a, b = _digits(exact(op.left), op.left), _digits(exact(op.right), op.right)
            digits = _decimals.mod_digits(a, b)
            if digits is None:
                return t
            of = _decimal(*digits)
            return t if t.scale is not None and holds(t, of) else of
        case ops.Negate() | ops.Abs() | ops.Min() | ops.Max():
            return exact(op.arg)
        case ops.Clip():
            # The column's scale, and the integer digits of the widest bound.
            a = exact(op.arg)
            bounds = [_digits(exact(b), b) for b in (op.lower, op.upper) if b is not None]
            ints = max([a.precision - a.scale] + [p - s for p, s in bounds])
            return _decimal(ints + a.scale, a.scale)
        case ops.Sum():
            a = exact(op.arg)
            return _decimal(*_decimals.sum_digits((a.precision, a.scale))) if a.is_decimal() else t
        case ops.Mean():
            a = exact(op.arg)
            return _decimal(*_decimals.avg_digits((a.precision, a.scale))) if a.is_decimal() else t
        case ops.IfElse():
            return _common_exact([op.true_expr, op.false_null_expr], t)
        case ops.SearchedCase() | ops.SimpleCase():
            return _common_exact([*op.results, op.default], t)
        case ops.Coalesce() | ops.Greatest() | ops.Least():
            return _common_exact(op.arg, t)
        case ops.NullIf():
            return exact(op.arg)
    return t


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


def to_substrait(expr: ir.Table, semantics: str = "portable") -> Json:
    """The Substrait plan of an Ibis table expression, as protobuf JSON. Under
    `semantics="polars"`, integer `//` and `%` are Polars's: they state
    `division_type` = `FLOOR` (`Profile.polars`)."""
    from sverify.profiles import check_declared_types

    check_declared_types(expr)
    leaves(expr.op())
    from sverify.ibis_substrait.prune import prune_unmentioned

    expr = prune_unmentioned(expr)
    memo = _EXACT.set({})
    try:
        with compiling(semantics) as compiler:
            op: Any = expr.op()
            return plan(compiler, rel(op), list(op.schema.names))
    finally:
        _EXACT.reset(memo)


def to_substrait_json(expr: ir.Table, semantics: str = "portable") -> str:
    return json.dumps(to_substrait(expr, semantics))
