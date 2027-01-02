"""Polars expressions for the plans Lean writes: the scalar half of
`sverify_polars.engine` (#3617).

Internal: not part of sverify's public API (`docs/stability.md`).
`engine` translates relations and runs them; this module translates a
plan's expressions (`Exprs`), with the doubles, literals, decimals, strings
and times they need, the column types, and the errors a run raises where a
check fires (`RuntimeIssue`). The rules both follow are in `engine`'s
docstring.
"""

from __future__ import annotations

import functools
import itertools
import json
import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any

import pyarrow as pa

from sverify import _case_tables, _decimals, _plan_read
from sverify._lean_tables import export, issue_name
from sverify._plan_read import REPEAT_MAX, US_PER_DAY, unicode_classes
from sverify.engines import UnsupportedError as _Unsupported
from sverify.engines.plan import (
    DECIMAL_MOD_38,
    mod_digits,
    stop_message,
)

try:
    import polars as pl
except ImportError as e:
    raise ImportError("the Polars engine needs polars: pip install 'sverify[polars]'") from e

from sverify_polars import lowering, shims

#: The reference's dates and timestamps (D32, polars-calendar-range), and the
#: counts a computed timestamp may take (D82): `sverify._plan_read`'s.
DAY_MIN, DAY_MAX = _plan_read.DAY_MIN, _plan_read.DAY_MAX
TS_MIN, TS_MAX = _plan_read.TS_MIN, _plan_read.TS_MAX
TS_COUNT_MIN, TS_COUNT_MAX = _plan_read.TS_COUNT_MIN, _plan_read.TS_COUNT_MAX

#: The end of a refusal of what only DuckDB runs: its exit (the core's
#: `DUCKDB_ONLY`, written here as the engine's own text).
DUCKDB_ONLY = (
    "run it with engine='duckdb' (see the open coverage issues, "
    "https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage)"
)


def lowered(fn: str, *xs: pl.Expr, raise_: Callable[[str, pl.Expr], None] | None = None) -> pl.Expr:
    """`fn` as the generated table writes it (`sverify_polars.lowering`):
    the functions Polars computes its own way. `raise_` takes the rows where
    its template raises."""
    e = lowering.render(fn, xs, raise_)
    if e is None:
        raise AssertionError(f"the Polars lowering table has no entry for {fn}")
    return e


I64_MIN, I64_MAX = -(2**63), 2**63 - 1
US = pl.Datetime("us")
#: A timestamp in nanoseconds (D61): ordered and aggregated by `MIN` and `MAX`, never
#: in arithmetic.
NS = pl.Datetime("ns")
INSTANT = pl.Datetime("us", "UTC")
"""An instant: a UTC-zoned timestamp (#1725)."""
INTERVAL = pl.Duration("us")
_LEFT, _RIGHT = "__sv_left", "__sv_right"

#: A Polars dtype, as a class (`pl.Int64`) or an instance (`pl.Datetime("us")`).
DType = pl.DataType | type[pl.DataType]
Tables = Mapping[str, pl.LazyFrame | pl.DataFrame | pa.Table]


class Unsupported(_Unsupported):
    """The plan uses something the translator does not map to Polars
    (`sverify.errors.UnsupportedError`). DuckDB runs what the translator
    refuses, so a message that names no exit of its own ends with
    `engine="duckdb"` (`DUCKDB_ONLY`)."""

    def __init__(self, message: str) -> None:
        hint = None if "engine=" in message else DUCKDB_ONLY
        super().__init__(f"{message}; {hint}" if hint else message, hint=hint, why=message)


class RuntimeIssue(ArithmeticError):
    """A runtime error happened on a row the operator evaluates: one of the
    `Issue`s of `analysis/Sverify/Analysis/Safety.lean`, which a checked plan is proved
    free of. `issue` is its `Issue.name`, which `guards` selects by."""

    issue = "raised by a guard"


def fired_check(error: BaseException) -> str | None:
    """The check a `RuntimeIssue` names (`Runner.fired_check`)."""
    return str(error.issue) if isinstance(error, RuntimeIssue) else None


class IntegerOverflow(RuntimeIssue):
    """`+`, `-`, `*` or negation left 64 bits. The model's integers are
    unbounded, so the only faithful answer is to stop."""

    issue = "overflow"


class SumOverflow(IntegerOverflow):
    """An integer `SUM` left 64 bits (`Issue.sumWraps`); Polars wraps."""

    issue = issue_name("sumWraps")


class Overflow(RuntimeIssue):
    """`MIN / -1` or an integer `POWER` outside 64 bits."""

    issue = "overflow"


class DivisionByZero(RuntimeIssue):
    """Integer division or remainder by zero, or a double divided by zero."""

    issue = "division by zero"


class NegativeExponent(RuntimeIssue):
    """`POWER` of integers with a negative exponent."""

    issue = "negative exponent"


class BadCast(RuntimeIssue):
    """`CAST(double AS BIGINT)` of NaN, ±∞ or a value outside 64 bits."""

    issue = "cast out of range"


class BadRegex(RuntimeIssue):
    """A regular expression that does not compile."""

    issue = "invalid regular expression"


class NonAscii(RuntimeIssue):
    """A function the engines compute alike on ASCII text only, of text that is
    not (`Issue.nonAscii`, #70): `ascii`, `reverse`, a regular expression with
    a class, `ILIKE`. Polars gives a value where the portable semantics raises."""

    issue = "non-ASCII text"


class CaseDiffers(RuntimeIssue):
    """`UPPER` or `LOWER` of a scalar the engines map differently
    (`Issue.caseDiffers`, D51)."""

    issue = "text the engines' case mapping treats differently"


class DomainError(RuntimeIssue):
    """An argument outside a function's domain (`sqrt` of a negative, a
    shift count outside 0–63, …): Substrait's `on_domain_error` = ERROR."""

    issue = "domain error"


#: The issue a lowering template's `raise` stands for, by its message.
RAISED: dict[str, type[RuntimeIssue]] = {
    c.issue: c for c in (DomainError, DivisionByZero, Overflow)
}


class InfiniteResult(RuntimeIssue):
    """An operation on finite doubles whose result is `±∞` (`Issue.infinite`,
    #575): an error of the portable semantics, which verification rules out by an
    inferred precondition (`Report.assumed`) that the job checks on the data.
    Checked with or without guards, as a `SUM`'s overflow is."""

    issue = issue_name("infinite")


class InfiniteAggregate(InfiniteResult):
    """The same for a `SUM` or `AVG` (`Measure.makesInf`): under
    `semantics="duckdb"` (`finite="aggregates"`) the check stays while the
    operations' own are dropped, since DuckDB's running sum can overflow where
    the exact one does not (#2057)."""

    issue = "aggregate overflow to infinity"


class VarianceNaN(RuntimeIssue):
    """A variance or deviation of finite values that Polars computes as NaN:
    its algorithm overflows on the way (`[1e308] * 100000` ungrouped, streaming).
    The portable semantics gives a value (D30) and no NaN without a NaN or an infinity
    in the inputs, so this is the engine's limit (D16: sound, incomplete). Checked with
    or without guards."""

    issue = "variance computed as NaN"


class WideProduct(RuntimeIssue):
    """A product of decimals past 2¹²⁶ - 1 that still fits its 38 digits, or the same in
    the quotient of a decimal `AVG`: Polars's 128-bit product is proved up to there
    (`Lowering.ProductWithin`)."""

    issue = "decimal product past 126 bits"


#: The issues `guards=True` checks: every one, Lean's (`Issue.name`) and Polars's own.
ALL_GUARDS = frozenset(i["name"] for i in export("issues")) | {
    WideProduct.issue,
    "aggregate overflow to infinity",
    "variance computed as NaN",
}
#: `guards=False`: the checks of the preconditions a `guard_free` report
#: assumes (`Issue.assumed`): integer `SUM`s fit, and no operation on finite
#: doubles gives `±∞` (#575).
NO_GUARDS = frozenset(
    {
        issue_name("sumWraps"),
        issue_name("infinite"),
        "aggregate overflow to infinity",
        "variance computed as NaN",
    }
)


def col(i: int) -> str:
    """Columns are positional (Substrait refers to fields by ordinal)."""
    return f"c{i}"


# --- Doubles: one zero, one NaN ---------------------------------------------


def _float_key(e: pl.Expr) -> pl.Expr:
    """A double with the model's order and equality: `-0.0` is `0.0`, and
    every NaN is the one positive NaN, which Polars puts above `inf` and
    makes equal to itself in sorts, comparisons, groups and joins
    (polars-nan-order, polars-nan-equality, on both engines). `e` appears three
    times, where `canon(e).fill_nan(nan)` wrote it six: the plan Polars collects
    has no common-subexpression elimination (`_OPTIMIZATIONS`), so every copy
    of a nested operand is computed (#2210)."""
    return (
        pl.when(e == 0.0).then(pl.lit(0.0, pl.Float64)).when(e.is_nan()).then(math.nan).otherwise(e)
    )


#: `BinFn.greatest`/`least`, as Lean writes them.
_PICKS = ("greatest", "least", "greatest_skip_null", "least_skip_null")


def ordered(e: pl.Expr, dtype: DType) -> pl.Expr:
    """A value that compares like the model's `Value`."""
    return _float_key(e) if dtype == pl.Float64 else e


# --- Literals ----------------------------------------------------------------


def _int(v: Any) -> int:
    i = int(v)
    if not I64_MIN <= i <= I64_MAX:
        raise Unsupported(f"integer {i} does not fit in 64 bits")
    return i


def interval_micros(d: dict) -> int:
    """`intervalDayToSecond` in microseconds, as `Parse.intervalMicros`."""
    return _plan_read.interval_micros(d, Unsupported)


def null_type(t: dict) -> DType:
    """The dtype of a typed NULL: `type_of`'s, but the writer types unknown
    kinds as `i64`, so those stay untyped (`pl.Null`) and take the type of
    what they meet, in a list or a struct too (`physical_type`)."""
    match _plan_read.type_kind(t):
        case "int", _:
            return pl.Null
        case "list", elem:
            return pl.List(null_type(elem or {"i64": {}}))
        case "struct", fields:
            return struct_type([null_type(f) for f in fields])
    return type_of(t)


def positional_name(i: int) -> str:
    """The name of field `i` of a struct the plan builds, whose names the plan doesn't
    have: one no table uses, so that `unnamed` knows it."""
    return f"__sverify_f{i}"


def struct_type(fields: list[DType]) -> DType:
    """A struct of these field dtypes. The model's structs are positional:
    a struct the plan builds names its fields by `positional_name`; a table's
    struct keeps the names its read declares (`named_type`)."""
    return pl.Struct([pl.Field(positional_name(i), t) for i, t in enumerate(fields)])


def unnamed(t: Any) -> bool:
    """Whether `t` holds a struct whose field names the plan doesn't have (`struct_type`)."""
    if isinstance(t, pl.Struct):
        return any(f.name == positional_name(i) or unnamed(f.dtype) for i, f in enumerate(t.fields))
    return isinstance(t, pl.List) and unnamed(t.inner)


def positional_type(t: Any) -> DType:
    """`t` with every struct's fields named by position, nested ones too:
    its shape, which is all the model sees of a struct."""
    if isinstance(t, pl.Struct):
        return struct_type([positional_type(f.dtype) for f in t.fields])
    if isinstance(t, pl.List):
        return pl.List(positional_type(t.inner))
    return t


def nested(t: Any) -> bool:
    """Whether `t` is a list or a struct: a type the model orders by
    `list_null_order` (`Kind.mayList`)."""
    return isinstance(t, pl.List | pl.Struct)


def relabel(e: pl.Expr, have: Any, want: Any) -> pl.Expr:
    """`e` of type `have` with the field names of `want`, which `unify` gives: a type of the
    same shape, whose decimals may have a larger precision and whose untyped NULLs a type.
    Polars casts a struct by field name, nulling the fields it does not find, so structs are
    renamed, and cast only inside."""
    if have == want or have == pl.Null:
        return e
    if isinstance(have, pl.Struct) and isinstance(want, pl.Struct):
        hs, ws = have.fields, want.fields
        if all(h.dtype == w.dtype for h, w in zip(hs, ws, strict=True)):
            return e.struct.rename_fields([w.name for w in ws])
        fields = [
            _inside(e.struct.field(h.name), h.dtype, w.dtype).alias(w.name)
            for h, w in zip(hs, ws, strict=True)
        ]
        # It keeps a NULL struct NULL, and a `when` can panic in a join's condition (PL-26).
        return e.struct.rename_fields([w.name for w in ws]).struct.with_fields(fields)
    if isinstance(have, pl.List) and isinstance(want, pl.List):
        return e.list.eval(_inside(pl.element(), have.inner, want.inner))
    return e


def _inside(e: pl.Expr, have: Any, want: Any) -> pl.Expr:
    """A field or an element, `relabel`ed, at the precision `want` has (#7051), and an untyped
    NULL at its type (#7071)."""
    out = relabel(e, have, want)
    return out if positional_type(have) == positional_type(want) else out.cast(materialize(want))


def literal(lit: dict) -> tuple[Any, DType]:
    """A literal as a Python value and its dtype."""
    kind, v = _plan_read.literal(lit, Unsupported)
    match kind:
        case "bool":
            return v, pl.Boolean
        case "int":
            # 64 bits as every integer here; Lean types a virtual table's rows narrower.
            return _int(v[1]), pl.Int64
        case "str":
            return v, pl.String
        case "float":
            return v, pl.Float64  # raw, -0.0 too (D31)
        case "decimal":
            m, p, s = v
            return _decimals.scaled(m, -s), decimal_type(p, s)
        case "null":
            return None, null_type(v)
        case "time":
            return _int(v), US
        case "instant":
            return _int(v), INSTANT
        case "date":
            return _int(v), pl.Date
        case "interval" if v[0] == 0:
            return _int(v[1]), INTERVAL
        case "tod":
            return _int(v) * 1000, pl.Time  # Polars counts nanoseconds
        case "emptyList":
            return [], pl.List(null_type(v))
        case "struct":
            fields = [literal(e) for e in v]
            dtype = struct_type([t for _, t in fields])
            return {positional_name(i): f for i, (f, _) in enumerate(fields)}, dtype
        case "list":
            elems = [literal(e) for e in v]
            t: DType = pl.Null
            for _, et in elems:
                t = unify(t, et, "list literal")
            return [e for e, _ in elems], pl.List(t)
    raise Unsupported(f"unsupported literal {json.dumps(lit)}")


def lit_expr(value: Any, dtype: DType) -> pl.Expr:
    if value is not None and dtype in (US, INTERVAL, pl.Date, pl.Time):
        # Temporal literals are given as their integer encoding.
        return pl.lit(value, pl.Int64 if dtype != pl.Date else pl.Int32).cast(dtype)
    return pl.lit(value, physical_type(dtype))


# --- Expressions -----------------------------------------------------------

INTEGRAL = (pl.Int64, US, INSTANT, INTERVAL)
#: The types `<`, `GREATEST` and `LEAST` order, as the model does (`Value.ltB`): strings by
#: code point (UTF-8 byte order) and booleans `FALSE < TRUE` among them.
ORDERED = (*INTEGRAL, NS, pl.Date, pl.Time, pl.Float64, pl.String, pl.Boolean)
#: The types of an as-of join's `on` column and keys that `join_asof` is probed on
#: (polars-join-asof), beside decimals; a key may be a boolean too.
ASOF = (pl.Int64, pl.Float64, pl.String, pl.Date, US, INSTANT)
_ASOF_LEFT, _ASOF_RIGHT = "__sv_asof_l", "__sv_asof_r"


@dataclass(frozen=True)
class Issue:
    """A runtime error `Expr.issues` (`analysis/Sverify/Analysis/Safety.lean`) reports:
    `flag` is TRUE (never NULL) on the rows where it happens."""

    flag: pl.Expr
    kind: type[RuntimeIssue]
    message: str


@dataclass(frozen=True)
class Val:
    """A translated expression: its value, dtype and possible issues."""

    expr: pl.Expr
    dtype: DType
    issues: tuple[Issue, ...] = ()


def typed(v: Val, t: DType = pl.Int64) -> Val:
    """`v`, at the type `t` where it is an untyped NULL, for a function of Polars that takes
    none: by default the plan's type for one (ruling 693, polars-null-casts)."""
    return Val(v.expr.cast(t), t, v.issues) if v.dtype == pl.Null else v


def issues(*vals: Val) -> tuple[Issue, ...]:
    return tuple(i for v in vals for i in v.issues)


def null_everywhere(v: Val) -> bool:
    """Is `v` NULL on every row: an untyped NULL, or a NULL literal?"""
    return v.dtype == pl.Null or v.expr.meta.eq(pl.lit(None, physical_type(v.dtype)))


def compare(name: str, a: Val, b: Val, x: pl.Expr, y: pl.Expr) -> Val:
    """`a = b` (`name` "equal") or `a < b` ("lt"), compared as `x` and `y`. Where
    an operand is NULL on every row it is NULL, written as a literal: Polars
    rewrites `x == NULL` to `repeat(NULL, count(x))`, which the streaming
    engine's zip node rejects when `x` is scalar per morsel (PL-24)."""
    if null_everywhere(a) or null_everywhere(b):
        return Val(pl.lit(None, pl.Boolean), pl.Boolean, issues(a, b))
    return Val(x == y if name == "equal" else x < y, pl.Boolean, issues(a, b))


def issue(when: pl.Expr, kind: type[RuntimeIssue], message: str) -> Issue:
    return Issue(when.fill_null(False), kind, message)


def unify(a: Any, b: Any, what: str) -> DType:
    if a == pl.Null:
        return b
    if b == pl.Null or a == b:
        return a
    if isinstance(a, pl.List) and isinstance(b, pl.List):
        return pl.List(unify(a.inner, b.inner, what))
    if isinstance(a, pl.Struct) and isinstance(b, pl.Struct) and len(a.fields) == len(b.fields):
        # A table's field names win over those by position.
        built = all(f.name == positional_name(i) for i, f in enumerate(a.fields))
        fields = zip(b.fields if built else a.fields, a.fields, b.fields, strict=True)
        return pl.Struct([pl.Field(n.name, unify(x.dtype, y.dtype, what)) for n, x, y in fields])
    if is_decimal(a) and is_decimal(b) and a.scale == b.scale:  # pyrefly: ignore
        # One scale: the larger precision holds both (`Parse.returnsOperandFns`).
        return decimal_type(max(a.precision, b.precision), a.scale)  # pyrefly: ignore
    raise Unsupported(f"{what} of {a} and {b}")


def wide(v: Val) -> pl.Expr:
    """The physical value (microseconds for times and intervals) in 128 bits."""
    return v.expr.to_physical().cast(pl.Int128)


def narrow(
    w: pl.Expr,
    out: DType,
    what: str,
    *vals: Val,
    kind=None,
    lo: int = I64_MIN,
    hi: int = I64_MAX,
    also: pl.Expr | None = None,
) -> Val:
    """A 128-bit result back in 64 bits, or in `lo … hi`. Leaving them, or
    `also`, is an issue: an error for `MIN / -1` (`kind`), and `IntegerOverflow`
    otherwise (the model's integers are unbounded, so wrapping would be wrong)."""
    outside = (w < lo) | (w > hi)
    if also is not None:
        outside = outside | also
    within = "64 bits" if (lo, hi) == (I64_MIN, I64_MAX) else "the timestamps' range"
    return Val(
        pl.when(outside).then(None).otherwise(w).cast(pl.Int64).cast(out),
        out,
        (*issues(*vals), issue(outside, kind or IntegerOverflow, f"{what} leaves {within}")),
    )


def arith_type(name: str, a: DType, b: DType) -> DType:
    """Result type of integer-like arithmetic. Timestamps and intervals are
    microseconds in the model, so they add like integers."""
    if a == pl.Null or b == pl.Null:
        return unify(a, b, name) if a in INTEGRAL or b in INTEGRAL else pl.Int64
    types: dict[tuple[str, DType, DType], DType] = {
        ("add", pl.Int64, pl.Int64): pl.Int64,
        ("add", US, INTERVAL): US,
        ("add", INTERVAL, US): US,
        ("add", INTERVAL, INTERVAL): INTERVAL,
        ("add", US, pl.Int64): US,
        ("add", pl.Int64, US): US,
        ("subtract", US, pl.Int64): US,
        ("subtract", pl.Int64, pl.Int64): pl.Int64,
        ("subtract", US, INTERVAL): US,
        ("subtract", US, US): INTERVAL,
        ("subtract", INTERVAL, INTERVAL): INTERVAL,
        ("multiply", pl.Int64, pl.Int64): pl.Int64,
    }
    out = types.get((name, a, b))
    if out is None:
        raise Unsupported(f"{name} of {a} and {b}")
    return out


# --- Decimals (#27) -----------------------------------------------------------
#
# A `DECIMAL(p, s)` is its unscaled integer (`UnFn.decimal`), and a value has
# the plan's type, `pl.Decimal(p, s)`. Polars computes every result of `+`,
# `-`, `*` and `/` as a `Decimal(38, max(s₁, s₂))`, rounding half to even
# (polars-decimal-arith, polars-decimal-int-literal-digits); the reference's
# product has scale `s₁ + s₂`, exactly, a rescale rounds half away from zero,
# and a result of more than `p` digits
# is an overflow. So `+` and `-` (exact at the larger scale) run natively and
# are checked against `p`; a product, a rescale and a division run on the
# unscaled values (`to_physical`, an `Int128`), with the reference's rounding
# (`shims.decimal_round_half_away`, `shims.decimal_div_half_away`).

#: Polars's largest precision, and the reference's.
DEC_DIGITS = 38


def decimal_type(p: int, s: int) -> DType:
    if not 0 <= s <= p <= DEC_DIGITS or p == 0:
        raise Unsupported(f"DECIMAL({p}, {s}) is not a decimal type Polars has")
    return pl.Decimal(p, s)


def is_decimal(t: DType) -> bool:
    return isinstance(t, pl.Decimal)


def decimal_of(t: DType, what: str) -> tuple[int, int]:
    """`(p, s)` of a decimal operand; an integer is a `DECIMAL(19, 0)` and an
    untyped NULL a `DECIMAL(1, 0)` (`decimalCall`)."""
    if is_decimal(t):
        return t.precision, t.scale  # pyrefly: ignore
    if t == pl.Int64:
        return 19, 0
    if t == pl.Null:
        return 1, 0
    if t == pl.Float64:
        raise Unsupported(f"{what} of a DECIMAL and a double is not supported; cast one of them")
    raise Unsupported(f"{what} of a DECIMAL and {t} is not supported")


def literal_digits(j: Any) -> tuple[int, int] | None:
    """The decimal type D79 gives an integer literal argument, `DECIMAL(max 1
    (digits |v|), 0)` (`Parse.decType?`); None for any other argument."""
    lit = j.get("literal") if isinstance(j, dict) else None
    if isinstance(lit, dict):
        for k in ("i8", "i16", "i32", "i64"):
            if k in lit:
                return len(str(abs(int(lit[k])))), 0
    return None


def unscaled(v: Val) -> pl.Expr:
    """The unscaled value of a decimal, or an integer, as an `Int128`."""
    return v.expr.to_physical() if is_decimal(v.dtype) else v.expr.cast(pl.Int128)


def of_unscaled(u: pl.Expr, s: int) -> pl.Expr:
    """The `Decimal(38, s)` whose unscaled value is the `Int128` `u`, which has
    at most 38 digits: `u` at scale 0 times `10⁻ˢ`, a product Polars computes
    exactly (its scale is the result's)."""
    return u.cast(pl.Decimal(DEC_DIGITS, 0)) * pl.lit(
        Decimal(1).scaleb(-s), pl.Decimal(DEC_DIGITS, s)
    )


def i128(n: int) -> pl.Expr:
    return pl.lit(n, pl.Int128)


def fit_decimal(
    u: pl.Expr,
    p: int,
    s: int,
    what: str,
    *vals: Val,
    bad: pl.Expr | None = None,
    kind: type[RuntimeIssue] | None = None,
) -> Val:
    """The unscaled `Int128` result `u` as a `DECIMAL(p, s)`; more than `p`
    digits is an overflow (`UnFn.decimal`), as is `bad`, where `u` is not the
    result (it would leave 128 bits)."""
    out = u.abs() >= i128(10**p)
    if bad is not None:
        out = bad | out
    value = of_unscaled(pl.when(out).then(None).otherwise(u), s).cast(pl.Decimal(p, s))
    found = issue(out, kind or IntegerOverflow, f"{what} leaves DECIMAL({p}, {s})")
    return Val(value, pl.Decimal(p, s), (*issues(*vals), found))


def fit_product(
    u: pl.Expr, raised: pl.Expr, size: pl.Expr, p: int, s: int, op: str, *vals: Val
) -> Val:
    """`fit_decimal` of a product `u` that `raised` past 2¹²⁶ - 1, below 38 digits' end and
    above 37's. Where the result fits 38 digits all the same, by its `size` as a double, the
    run stops at Polars's limit (`WideProduct`), and elsewhere on the overflow that the
    portable semantics has too."""
    if p < DEC_DIGITS:
        return fit_decimal(u, p, s, op, *vals, bad=raised)
    value = of_unscaled(pl.when(raised).then(None).otherwise(u), s)
    fits = size.abs() < 10.0**DEC_DIGITS
    found = (
        issue(raised & fits, WideProduct, stop_message(WideProduct.issue, op)),
        issue(raised & ~fits, IntegerOverflow, f"{op} leaves DECIMAL({p}, {s})"),
    )
    return Val(value, pl.Decimal(p, s), (*issues(*vals), *found))


def decimal_rescale(v: Val, p: int, s: int, what: str) -> Val:
    """A decimal or an integer as a `DECIMAL(p, s)` (`UnFn.decimal`, `dround`):
    exact to a larger scale, half away from zero to a smaller one, where
    Polars's cast rounds half to even (polars-decimal-arith)."""
    s0 = decimal_of(v.dtype, what)[1]
    if s == s0:
        return fit_decimal(unscaled(v), p, s, what, v)
    if s > s0:
        # Exact; NULL past 38 digits, which overflows any `p`.
        up = v.expr.cast(pl.Decimal(DEC_DIGITS, s), strict=False)
        lost = up.is_null() & v.expr.is_not_null()
        u = pl.when(lost).then(i128(0)).otherwise(up.to_physical())
        return fit_decimal(u, p, s, what, v, bad=lost)
    return fit_decimal(shims.decimal_round_half_away(unscaled(v), s0 - s), p, s, what, v)


def decimal_mul(
    a: Val, b: Val, p: int, s: int, bind: Callable[[pl.Expr], pl.Expr] = lambda e: e
) -> Val:
    """`a × b` at scale `s₁ + s₂`, exactly (`BinFn.dmul`): the product of the
    unscaled values, as the generated table writes it (`Polars.dmulTemplate`).
    Polars's own product rounds to `max(s₁, s₂)`. The template raises an
    overflow before the Int128 product could leave 128 bits; the product's
    digits are then `fit_decimal`'s. The template reads each operand several
    times, so `bind` (`Exprs.bind`) makes each a column of its own first."""
    raised: list[pl.Expr] = []
    x, y = bind(unscaled(a)), bind(unscaled(b))
    u = lowered("dmul", x, y, raise_=lambda _, rows: raised.append(rows))
    size = x.cast(pl.Float64) * y.cast(pl.Float64)
    return fit_product(u, pl.any_horizontal(raised), size, p, s, "multiply", a, b)


def decimal_div(a: Val, b: Val, p: int, s: int) -> Val:
    """`a / b`, a decimal of scale `s₁` by an integer, at scale `s ≥ s₁`, half
    away from zero (`BinFn.ddiv`, `roundDivInt?`); NULL for `b = 0`."""
    s1 = decimal_of(a.dtype, "sverify_decimal_div")[1]
    if s - s1 > 18:
        raise Unsupported("sverify_decimal_div by more than 18 decimal places is not supported")
    x, n = unscaled(a), b.expr.cast(pl.Int128)
    u, bad = shims.decimal_div_half_away(x, n, s - s1)
    # A zero divisor's row is NULL, never an overflow (#4359, U17).
    u = pl.when(n == 0).then(i128(0)).otherwise(u)
    out = fit_decimal(u, p, s, "sverify_decimal_div", a, b, bad=bad.fill_null(False) & (n != 0))
    return Val(pl.when(n == 0).then(None).otherwise(out.expr), out.dtype, out.issues)


def decimal_avg(
    a: Val, b: Val, p: int, s: int, bind: Callable[[pl.Expr], pl.Expr] = lambda e: e
) -> Val:
    """`AVG` of decimals, a `SUM` by its `COUNT` at four more decimal places, as the
    checker divides it (`DecimalAvg.quotient`): its steps on the unscaled values, each by
    Polars's own entry (`lowering.render_written`). NULL for a count of 0."""
    raised: list[pl.Expr] = []
    n = b.expr.cast(pl.Int128)
    # Polars fails the query at a remainder by zero, and gives NULL by NULL.
    n = pl.when(n == 0).then(None).otherwise(n)
    x = unscaled(a)
    u = lowering.render_written(
        "sverify_decimal_avg", (x, n), lambda _, rows: raised.append(rows), bind
    )
    size = x.cast(pl.Float64) * 1e4 / n.cast(pl.Float64)
    return fit_product(u, pl.any_horizontal(raised).fill_null(False), size, p, s, "avg", a, b)


def decimal_mod(a: Val, b: Val, p: int, s: int, floor: bool = False) -> Val:
    """`a % b` of decimals at scale `s` (`BinFn.dmod`, D62): the remainder with
    the dividend's sign, on the unscaled values at that scale. Polars's `%`
    takes the divisor's (polars-decimal-modulus, polars-int128-remainder): the
    generated table's template (`Polars.dmodTemplate`), or Polars's own with `floor`
    (`division_type` FLOOR, `Profile.polars`). The types bound both operands to 38 digits at scale
    `s` (`mod_digits`), so they fit 128 bits. Polars raises for a zero
    divisor, which the issue raises as the portable semantics does, for a dividend
    that is not NULL (`shims.zero_divisor`): `NULL % 0` is NULL."""
    (_, s1), (_, s2) = decimal_of(a.dtype, "modulus"), decimal_of(b.dtype, "modulus")
    x, y = unscaled(a) * i128(10 ** (s - s1)), unscaled(b) * i128(10 ** (s - s2))
    zero = y == 0
    safe = pl.when(zero).then(i128(1)).otherwise(y)
    u = x % safe if floor else lowered("dmod", x, safe)
    out = fit_decimal(u, p, s, "modulus", a, b)
    by_zero = issue(shims.zero_divisor(x, y), DivisionByZero, "modulus by zero")
    return Val(out.expr, out.dtype, (*out.issues, by_zero))


def fdiv(x: pl.Expr, y: pl.Expr) -> pl.Expr:
    """`x / y` of doubles, as IEEE divides. By a divisor held as one value (a
    literal, a column made from one, or the size of a window's only
    partition, #6039) Polars multiplies by its reciprocal
    (PL-3, polars-double-scalar-divisor): `49.0 / 49.0` is
    `0.9999999999999999`, and a quotient past the largest double can stay
    finite, which hides the overflow (#5996). A plan doesn't show how a column
    is held, so the divisor always gets a factor of the dividend's length,
    1.0 wherever `x` has a value: Polars then divides row by row
    (polars-exact-division). Read a check of the divisor from `y` itself: the
    product is `0.0 * y` where `x` is NULL."""
    return x / (y * (1.0 - x.is_null().cast(pl.Float64)))


def _ipow(a: pl.Expr, b: pl.Expr) -> pl.Expr:
    """`BinFn.ipow` where it is defined and fits 64 bits, else NULL. For
    `|a| ≥ 2` a power past `2^64.5` (by `b · log2 |a|`, far from the
    boundary in doubles) overflows; below it Polars's `pow` on 128 bits is
    exact and the range is checked. `|a| ≤ 1` takes any exponent: `a`'s
    power by the exponent's parity."""
    tiny = a.is_between(-1, 1)
    huge = ~tiny & (a.cast(pl.Float64).abs().log(2) * b.cast(pl.Float64) > 64.5)
    e = pl.when(tiny | huge | (b < 0)).then(0).otherwise(b).clip(0, 127).cast(pl.UInt32)
    small = pl.when(b == 0).then(1).when(a == 1).then(1).when(a == 0).then(0)
    small = small.otherwise(1 - 2 * (b % 2))
    p = pl.when(tiny).then(small.cast(pl.Int128)).otherwise(a.cast(pl.Int128).pow(e))
    ok = a.is_not_null() & b.is_not_null() & (b >= 0) & ~huge & p.is_between(I64_MIN, I64_MAX)
    return pl.when(ok).then(p).cast(pl.Int64)


def ipow(a: Val, b: Val) -> Val:
    """Integer powers. Exponents beyond 64 overflow unless `|a| ≤ 1`."""
    value = _ipow(a.expr.cast(pl.Int64), b.expr.cast(pl.Int64))
    known = a.expr.is_not_null() & b.expr.is_not_null()
    negative = known & (b.expr < 0)
    return Val(
        value,
        pl.Int64,
        (
            *issues(a, b),
            issue(negative, NegativeExponent, "POWER with a negative exponent"),
            issue(known & ~negative & value.is_null(), Overflow, "POWER leaves 64 bits"),
        ),
    )


def and3(a: pl.Expr, b: pl.Expr) -> pl.Expr:
    """Kleene conjunction: FALSE dominates, otherwise any NULL gives NULL
    (Polars's `&`, fact `polars-kleene`). Each operand appears once: a
    `when`/`then` form wrote it twice, so a nest of depth d was 2ᵈ times the
    size, and Polars's collect of a CASE over such a nest took 5 GB of
    memory on 64 rows (#2210)."""
    return a.cast(pl.Boolean) & b.cast(pl.Boolean)


def or3(a: pl.Expr, b: pl.Expr) -> pl.Expr:
    """Kleene disjunction: TRUE dominates, otherwise any NULL gives NULL
    (Polars's `|`, fact `polars-kleene`); each operand once, as `and3`."""
    return a.cast(pl.Boolean) | b.cast(pl.Boolean)


def is_true(e: pl.Expr) -> pl.Expr:
    """`Value.isTrue`: NULL is not true."""
    return e.eq_missing(True)


# --- Strings (`core/Sverify/Core/Text.lean`) ------------------------------------


#: `FMath.name`s whose Polars counterparts are C's libm (as Lean's are).
FMATH_NATIVE = {
    "sqrt": pl.Expr.sqrt, "exp": pl.Expr.exp, "ln": pl.Expr.log, "sin": pl.Expr.sin,
    "cos": pl.Expr.cos, "tan": pl.Expr.tan, "asin": pl.Expr.arcsin, "acos": pl.Expr.arccos,
    "atan": pl.Expr.arctan,
}  # fmt: skip
#: `FMath.name`s Polars computes as `ln(x) / ln(b)` (polars-log-base), not as
#: libm's `log10` and `log2`: within 2.1 ulp of them (polars-ulp-libm), the
#: bound Polars's `fp.log` row states and the plan's bound adds per call
#: (`Epsilon.opExtra`, #1270). The ulps are measured.
FMATH_LOGS = {"log10": pl.Expr.log10, "log2": lambda e: e.log(2.0)}


def fmath_domain_error(name: str, e: pl.Expr) -> pl.Expr | None:
    """`FMath.inDomain` fails (NaN is in every domain; Polars puts NaN
    above every number)."""
    if name == "sqrt":
        return e < 0.0
    if name in ("ln", "log10", "log2"):
        return e <= 0.0
    if name in ("asin", "acos"):
        return (e < -1.0) | ((e > 1.0) & ~e.is_nan())
    if name in ("sin", "cos", "tan"):
        # `±∞` would give NaN, which no operation creates (#257).
        return e.is_infinite()
    return None


def nan_case(name: str, x: pl.Expr, y: pl.Expr) -> pl.Expr:
    """Would IEEE make a new NaN of `x name y` (`nanCase`), which no
    operation creates (#257)? NaN arguments stay NaN."""
    inf = float("inf")
    x, y = x.cast(pl.Float64), y.cast(pl.Float64)
    if name in ("add", "subtract"):
        other = -inf if name == "add" else inf
        return ((x == inf) & (y == other)) | ((x == -inf) & (y == -other))
    if name == "multiply":
        return ((x == 0.0) & y.is_infinite()) | (x.is_infinite() & (y == 0.0))
    if name == "divide":
        return x.is_infinite() & y.is_infinite()
    if name == "modulus":
        return x.is_infinite() & ~y.is_nan()
    # `power`: a negative base, finite or `-inf` (`negInfPow`: IEEE's `+inf`
    # or `0`, Polars's NaN for `** 0.5`), to a finite power that is not a
    # whole number.
    return shims.fractional_power_of_negative(x, y)


#: `BitOp.name`.
BITWISE = (
    "bitwise_and", "bitwise_or", "bitwise_xor", "bitwise_shift_left", "bitwise_shift_right",
)  # fmt: skip


def like_regex(p: str, fold: bool = False) -> str:
    """`Text.like`'s pattern, or with `fold` `Text.ilike`'s, as a regular
    expression of the `regex` crate (polars-regex): `%` any characters, `_`
    one, a backslash makes the next character literal (a trailing one is
    itself). `(?i)` folds case for `ILIKE` (Unicode's simple
    case folding); `(?s)` lets `.` match a newline; `$` is the end of the
    text. Every literal character is an escape `\\x{…}`."""
    out, k = [], 0
    while k < len(p):
        c = p[k]
        if c == "\\" and k + 1 < len(p):
            c, k = p[k + 1], k + 1
            out.append(f"\\x{{{ord(c):X}}}")
        else:
            out.append(".*" if c == "%" else "." if c == "_" else f"\\x{{{ord(c):X}}}")
        k += 1
    return ("(?is)^" if fold else "(?s)^") + "".join(out) + "$"


def non_ascii(x: pl.Expr, classes: bool = False) -> pl.Expr:
    """`x` is not ASCII (`ascii_text`'s predicate), or with `classes` (a regular
    expression with `\\w`, `\\d`, `\\s` or `\\b`) holds a vertical tab, where
    Rust's `\\s` and RE2's differ (`Text.classesDiffer`)."""
    out = x.str.len_bytes() != x.str.len_chars()
    return out | x.str.contains("\x0b", literal=True) if classes else out


def ascii_only(v: Val, x: pl.Expr, what: str, classes: bool = False) -> Val:
    """`v`, with the issue `Issue.nonAscii` where `x` is not ASCII (the
    writers' `ascii_only`)."""
    flag = issue(
        non_ascii(x, classes), NonAscii, f"{what} of non-ASCII text differs between engines"
    )
    return Val(v.expr, v.dtype, (*v.issues, flag))


def case_only(v: Val, x: pl.Expr, which: str) -> Val:
    """`v`, with the issue `Issue.caseDiffers` where `x` holds a scalar of
    `which`'s raise set (`Text.upperRaises`, `lowerRaises`; the writers'
    `case_only`)."""
    chars = [chr(c) for c in _case_tables.raise_set(which)]  # type: ignore[arg-type]
    hit = non_ascii(x) & x.str.contains_any(chars)
    msg = f"{which.upper()} of a scalar the engines map differently"
    return Val(v.expr, v.dtype, (*v.issues, issue(hit, CaseDiffers, msg)))


def reverse_chars(s: pl.Expr) -> pl.Expr:
    """`Text.reverse`, by code points. Polars's `str.reverse` reverses
    grapheme clusters (polars-reverse); `split("")` gives the code points
    (polars-string-natives), whose list is reversed and joined."""
    return pl.when(s.is_null()).then(None).otherwise(s.str.split("").list.reverse().list.join(""))


def first_code_point(s: pl.Expr) -> pl.Expr:
    """`Text.ascii`: the first code point, 0 for ''. Polars has no `ascii`
    (polars-string-functions-missing); the first character's UTF-8 bytes, as
    hex and then as an integer `b` (polars-string-natives), decode exactly:
    `L` bytes, the first with `L` marker bits, the rest with two."""
    first = s.str.slice(0, 1)
    n = first.str.len_bytes().cast(pl.Int64)
    b = first.str.encode("hex").str.to_integer(base=16, strict=False)

    def byte(i: int) -> pl.Expr:
        shift = pl.lit(256, pl.Int64).pow((n - 1 - i).clip(0, 3).cast(pl.UInt32))
        return (b // shift) % 256

    cp = (
        pl.when(n == 0).then(0)
        .when(n == 1).then(b)
        .when(n == 2).then((byte(0) % 32) * 64 + byte(1) % 64)
        .when(n == 3).then((byte(0) % 16) * 4096 + (byte(1) % 64) * 64 + byte(2) % 64)
        .otherwise((byte(0) % 8) * 262144 + (byte(1) % 64) * 4096 + (byte(2) % 64) * 64
                   + byte(3) % 64)
    )  # fmt: skip
    return pl.when(s.is_null()).then(None).otherwise(cp).cast(pl.Int64)


def rust_replacement(r: str) -> str:
    """The portable profile's replacement `r` (`Text.rewriteOk`: `\\0` … `\\9` name
    groups and `\\\\` is a backslash) as the `regex` crate's, which names
    groups `${0}` … `${9}` and writes a literal `$` as `$$` (polars-regex)."""
    out, k = [], 0
    while k < len(r):
        c = r[k]
        if c == "\\" and k + 1 < len(r):
            k += 1
            c = r[k]
            out.append(f"${{{c}}}" if c.isdigit() else c)
        else:
            out.append("$$" if c == "$" else c)
        k += 1
    return "".join(out)


@functools.cache
def regex_groups(p: str) -> int | None:
    """Entries of `regexp_match(s, p)` on a match (`_plan_read.regex_groups`).
    `None` if the pattern does not compile, asked of Polars, which compiles
    patterns with the `regex` crate."""
    try:
        pl.Series([""], dtype=pl.String).str.contains(p)
    except pl.exceptions.ComputeError:
        return None
    return _plan_read.regex_groups(p, Unsupported)


# --- Times (`core/Sverify/Core/Time.lean`) ---------------------------------------

OUTSIDE_TS = "outside the portable profile's timestamps (0001-01-01 to 9999-12-31)"
OUTSIDE_DATES = "outside the portable profile's dates (0001-01-01 to 9999-12-31)"
#: Sub-day parts as `(modulus, divisor)` of the microseconds (`Time.partOf`).
CLOCK_PARTS = {
    "hour": (US_PER_DAY, 3_600_000_000),
    "minute": (3_600_000_000, 60_000_000),
    "second": (60_000_000, 1_000_000),
    "millisecond": (60_000_000, 1000),
    "microsecond": (60_000_000, 1),
}
CLOCK_UNITS = {
    "microsecond": 1,
    "millisecond": 1000,
    "second": 1_000_000,
    "minute": 60_000_000,
    "hour": 3_600_000_000,
    "day": US_PER_DAY,
}
CALENDAR_UNITS = {"month": "1mo", "quarter": "1q", "year": "1y"}


def date_part(part: str, v: Val) -> Val:
    """`Time.datePart`, an error (`Overflow`) outside the portable profile's
    timestamps (`UnFn.issue`). A time of day is a timestamp on 1970-01-01, for
    its clock parts."""
    if v.dtype == pl.Time:
        if part not in CLOCK_PARTS:
            raise Unsupported(f"date_part {part!r} of a time of day")
        m, d = CLOCK_PARTS[part]
        tod = v.expr.to_physical().cast(pl.Int64) // 1000
        return Val((tod % m // d).cast(pl.Int64), pl.Int64, v.issues)
    us = v.expr.dt.epoch("us")
    if part in CLOCK_PARTS:
        m, d = CLOCK_PARTS[part]
        value = us % m // d
    elif part == "dow":
        # 1970-01-01 is a Thursday; Sunday is 0.
        value = (us // US_PER_DAY + 4) % 7
    else:
        dt = v.expr.dt
        calendar = {"year": dt.year, "quarter": dt.quarter, "month": dt.month,
                    "week": dt.week, "day": dt.day, "doy": dt.ordinal_day}  # fmt: skip
        if part not in calendar:
            raise Unsupported(f"unsupported date part {part!r}")
        value = calendar[part]()
    return ts_only(v, value.cast(pl.Int64), pl.Int64, f"date_part {part!r}")


def date_trunc(unit: str, v: Val) -> Val:
    """`Time.trunc` with the `Issue`s of `UnFn.issue`: to a week or longer,
    outside the portable profile's timestamps an error (`Overflow`); to a day or less,
    a result below 64 bits an error (`IntegerOverflow`)."""
    us = wide(v)
    if unit in CLOCK_UNITS:
        k = CLOCK_UNITS[unit]
        return narrow(us - us % k, US, f"date_trunc to a {unit}", v)
    if unit == "week":
        # Monday is 3 days before 1970-01-01.
        days = us // US_PER_DAY
        t = (days - (days + 3) % 7) * US_PER_DAY
    elif unit in CALENDAR_UNITS:
        # Polars's calendar on the timestamps the result counts for.
        inside = us.is_null() | ((us >= TS_MIN) & (us <= TS_MAX))
        safe = pl.when(inside).then(v.expr).otherwise(pl.lit(0, US))
        t = wide(Val(safe.dt.truncate(CALENDAR_UNITS[unit]), US))
    else:
        raise Unsupported(f"unsupported date_trunc unit {unit!r}")
    bad = (us > TS_MAX) | (us < TS_MIN) | (t < TS_MIN)
    value = pl.when(bad).then(None).otherwise(t).cast(pl.Int64).cast(US)
    return Val(value, US, (*v.issues, issue(bad, Overflow, f"date_trunc to a {unit} {OUTSIDE_TS}")))


#: The days Polars's calendar (chrono) computes, years -262143 to 262142:
#: wider ones are NULL before a calendar call, which Polars would fail on.
CHRONO_DAY_MIN, CHRONO_DAY_MAX = -96465292, 95026236


def _days(v: Val) -> pl.Expr:
    """A DATE as days since 1970-01-01 (`Int64`)."""
    return v.expr.to_physical().cast(pl.Int64)


def _as_date(d: pl.Expr) -> pl.Expr:
    return d.cast(pl.Int32).cast(pl.Date)


def add_months_days(m: int, d: pl.Expr) -> pl.Expr:
    """`Time.addMonths`: the same day `m` months later, or that month's last,
    as Polars's `offset_by` clamps it (polars-month-arith). Polars raises past
    the years chrono represents and evaluates every branch, so a day whose
    result could leave them is NULL before the call: a non-NULL day that
    gives NULL is out of range (`add_months` flags it)."""
    lo = CHRONO_DAY_MIN + 31 * (max(0, -m) + 1)
    hi = CHRONO_DAY_MAX - 31 * (max(0, m) + 1)
    if lo > hi:
        return pl.lit(None, pl.Int64)
    d = d.cast(pl.Int64)
    safe = pl.when((d >= lo) & (d <= hi)).then(d)
    return _as_date(safe).dt.offset_by(f"{m}mo").cast(pl.Int64)


def trunc_days(unit: str, d: pl.Expr) -> pl.Expr:
    """`Time.truncDay`, by Polars's calendar for months, quarters and years.
    `d` must be within the years chrono represents (the caller's range)."""
    if unit == "day":
        return d
    if unit == "week":
        return d - (d + 3) % 7
    every = {"month": "1mo", "quarter": "1q", "year": "1y"}.get(unit)
    if every is None:
        raise Unsupported(f"date_trunc of a date to a {unit} is not supported")
    d = d.cast(pl.Int64)
    safe = pl.when((d >= CHRONO_DAY_MIN) & (d <= CHRONO_DAY_MAX)).then(d)
    return _as_date(safe).dt.truncate(every).cast(pl.Int64)


def date_range(v: Val, days: pl.Expr, lo: int, hi: int, what: str, *vals: Val) -> Val:
    """`rangeIssue`: the DATE `days` computed from `v`, an error (`Overflow`)
    unless both are within `[lo, hi]` days."""
    x = _days(v)
    bad = (x < lo) | (x > hi) | (days < lo) | (days > hi)
    value = pl.when(bad).then(None).otherwise(days).cast(pl.Int32).cast(pl.Date)
    message = f"{what} {OUTSIDE_DATES}"
    return Val(value, pl.Date, (*issues(v, *vals), issue(bad, Overflow, message)))


def day_part(part: str, v: Val) -> Val:
    """`UnFn.dayPart`: the part of the date's midnight, an error (`Overflow`)
    outside the portable profile's dates."""
    x = _days(v)
    bad = (x < DAY_MIN) | (x > DAY_MAX)
    ts = (pl.when(bad).then(None).otherwise(x) * US_PER_DAY).cast(US)
    part_of = date_part(part, Val(ts, US, ()))
    message = f"date_part {part!r} {OUTSIDE_DATES}"
    return Val(part_of.expr, part_of.dtype, (*v.issues, issue(bad, Overflow, message)))


def add_months(m: int, v: Val) -> Val:
    """`UnFn.addMonths` of a date or a timestamp, with its `rangeIssue`."""
    if v.dtype == pl.Date:
        days = add_months_days(m, _days(v))
        # A day `add_months_days` cannot take: out of range.
        days = pl.when(v.expr.is_not_null() & days.is_null()).then(DAY_MAX + 1).otherwise(days)
        return date_range(v, days, DAY_MIN, DAY_MAX, "adding months")
    us = wide(v)
    shifted = add_months_days(m, us // US_PER_DAY)
    r = shifted * US_PER_DAY + us % US_PER_DAY
    lost = us.is_not_null() & shifted.is_null()
    bad = (us < TS_MIN) | (us > TS_MAX) | (r < TS_MIN) | (r > TS_MAX) | lost
    value = pl.when(bad).then(None).otherwise(r).cast(pl.Int64).cast(US)
    message = f"adding months {OUTSIDE_TS}"
    return Val(value, US, (*v.issues, issue(bad, Overflow, message)))


#: A time of day's truncation units, in microseconds.
_CLOCK_UNITS = {"hour": 3_600_000_000, "minute": 60_000_000, "second": 1_000_000,
                "millisecond": 1000, "microsecond": 1, "day": US_PER_DAY}  # fmt: skip


def time_trunc(unit: str, v: Val) -> Val:
    """`Time.trunc` of a time of day (`UnFn.dateTrunc`): down to a multiple of `unit`."""
    k = _CLOCK_UNITS.get(unit)
    if k is None:
        raise Unsupported(f"date_trunc of a time of day to a {unit!r}")
    us = wide(v) // 1000
    return Val(((us - us % k) * 1000).cast(pl.Int64).cast(pl.Time), pl.Time, v.issues)


def ts_only(v: Val, value: pl.Expr, dtype: DType, what: str) -> Val:
    """`value`, an error (`Overflow`) where the timestamp `v` is outside the
    portable profile's timestamps (D32)."""
    us = wide(v)
    bad = (us < TS_MIN) | (us > TS_MAX)
    message = f"{what} {OUTSIDE_TS}"
    safe = pl.when(bad).then(None).otherwise(value)
    return Val(safe, dtype, (*v.issues, issue(bad, Overflow, message)))


def strftime(fmt: str, v: Val) -> Val:
    """`Time.strftime`: chrono's formatting, which Polars uses (polars-strftime)."""
    inside = (wide(v) >= TS_MIN) & (wide(v) <= TS_MAX)
    safe = pl.when(inside).then(v.expr)
    return ts_only(v, safe.dt.strftime(fmt), pl.String, "strftime")


def ftoi(v: Val) -> Val:
    """`CAST(double AS BIGINT)`: truncation toward zero (`FloatCode.toInt?`), Polars's
    own cast (polars-cast-double-to-int); NaN, ±∞ and results outside 64 bits are
    errors. No double lies strictly between -2⁶³ - 1 and -2⁶³, so the range check on the
    double is the check on its truncation."""
    x = v.expr.cast(pl.Float64)
    bad = v.expr.is_nan() | v.expr.is_infinite() | (x < -(2.0**63)) | (x >= 2.0**63)
    # The bad rows are NULL first; `strict=False` gives NULL rather than raising
    # for the rest of an invalid cast (polars-exec-strict-false).
    value = pl.when(bad).then(None).otherwise(x).cast(pl.Int64, strict=False)
    return Val(value, pl.Int64, (*v.issues, issue(bad, BadCast, "CAST to BIGINT out of range")))


def narrow_int(v: Val, bits: int) -> Val:
    """`CAST(x AS INT)` to `bits` bits (`UnFn.narrow`): values that do not fit
    are errors."""
    lo, hi = -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
    bad = (v.expr < lo) | (v.expr > hi)
    value = pl.when(bad).then(None).otherwise(v.expr).cast(pl.Int64)
    message = f"CAST to a {bits}-bit integer out of range"
    return Val(value, pl.Int64, (*v.issues, issue(bad, BadCast, message)))


def _floors(f: dict) -> bool:
    """Does the call state `division_type` = `FLOOR` (Polars's `//` and `%`)?"""
    return any(
        o.get("name") == "division_type" and (o.get("preference") or [None])[0] == "FLOOR"
        for o in f.get("options", [])
    )


def _rounds_to_even(f: dict) -> bool:
    """Does the call state `rounding` = `TIE_TO_EVEN` (`UnFn.froundEven`, D55)?"""
    return any(
        o.get("name") == "rounding" and (o.get("preference") or [None])[0] == "TIE_TO_EVEN"
        for o in f.get("options", [])
    )


#: Numbers the columns `Exprs.bind` adds.
_BIND_IDS = itertools.count()

#: The columns `Exprs.bind` adds to a node's input, each `(name, expression)`, in order:
#: a later one may read an earlier one (`Translator.bound`).
Binds = list[tuple[str, pl.Expr]]


class Exprs:
    """Translates expressions over input columns of the given dtypes, or, with
    `param`, a lambda's body over its parameter of that dtype (#94). With
    `binds`, the node adds those columns to its input first (`bind`)."""

    def __init__(
        self,
        functions: Mapping[int, str],
        dtypes: list[DType],
        param: DType | None = None,
        binds: Binds | None = None,
        element: pl.Expr | None = None,
    ):
        self.functions, self.dtypes, self.param = functions, dtypes, param
        self.binds = binds
        self.element = pl.element() if element is None else element
        #: In a lambda's body the bound values are fields of a struct (`lambda_body`).
        self.place = pl.col if param is None else pl.field
        self.leaves = [] if param is None else [self.element]

    def bind(self, e: pl.Expr) -> pl.Expr:
        """`e` as a column of its own, for a template that reads an operand several
        times: it then reads the column, not a copy of the operand's expression, so
        nested products stay linear in size where they would grow with each level
        and outgrow Polars's plan formatter (#2801, PL-20). A column or a literal
        stays, and so does every `e` of a translator without `binds`. An operand
        already bound reads its column: a measure and the `COUNT` beside it
        (`Rel.aggShims`) read one argument, and its issues are then one flag."""
        if self.binds is None or self.leaf(Val(e, pl.Null)):
            return e
        for name, bound in self.binds:
            if bound.meta.eq(e):
                return self.place(name)
        name = f"__sv_b{next(_BIND_IDS)}"
        self.binds.append((name, e))
        if self.param is not None:
            self.leaves.append(self.place(name))
        return self.place(name)

    def once(self, f: Callable[..., Val], *vals: Val) -> Val:
        """`f(*vals)`, with each operand that its value reads more than once bound first. Copies
        would multiply with each level of nesting: three clamps of a double took gigabytes for one
        row (#6713)."""
        if self.binds is None or all(map(self.leaf, vals)):
            return f(*vals)
        before, marks = len(self.binds), [f"__sv_a{i}" for i in range(len(vals))]
        reads = f(
            *(v if self.leaf(v) else replace(v, expr=pl.col(m))
              for v, m in zip(vals, marks, strict=True))
        ).expr.meta.root_names()  # fmt: skip
        del self.binds[before:]
        return f(
            *(replace(v, expr=self.bind(v.expr)) if reads.count(m) > 1 else v
              for v, m in zip(vals, marks, strict=True))
        )  # fmt: skip

    def leaf(self, v: Val) -> bool:
        """Is `v` a column, a literal or a value already bound, which costs nothing to repeat?"""
        return (
            v.expr.meta.is_column()
            or v.expr.meta.is_literal()
            or any(v.expr.meta.eq(e) for e in self.leaves)
        )

    def function(self, ref: Any) -> str:
        anchor = int(ref or 0)
        if anchor not in self.functions:
            raise Unsupported(f"function reference {anchor} is not declared in extensions")
        name = self.functions[anchor].split(":")[0]
        # sverify's own remainder of doubles (#256) is `modulus` on doubles.
        return "modulus" if name == "sverify_fmod" else name

    def is_column(self, j: dict) -> bool:
        """Whether a selection is a plain column of the input: not a field of a struct, an
        element of a list (`l[0]`), a reference into an expression or an outer one."""
        sf = j.get("directReference", {}).get("structField")
        return (
            sf is not None and "child" not in sf and not {"expression", "outerReference"} & j.keys()
        )

    def field(self, j: dict) -> int:
        """The index of the column a selection names; `Unsupported` where it isn't one."""
        if not self.is_column(j):
            ref = j.get("directReference", {})
            what = "a list element" if "listElement" in ref else "a nested field or an expression"
            raise Unsupported(f"{what} is not supported here, only a column")
        return self.field_index(j)

    def field_index(self, j: dict) -> int:
        if "outerReference" in j:
            raise Unsupported("outer references are not supported")
        if "expression" in j:
            raise Unsupported("a reference into an expression is not supported here")
        i = int(j["directReference"]["structField"].get("field", 0))
        if i >= len(self.dtypes):
            raise Unsupported(f"field {i} is out of range ({len(self.dtypes)} columns)")
        return i

    def __call__(self, j: dict) -> Val:
        if "literal" in j:
            v, t = literal(j["literal"])
            return Val(lit_expr(v, t), t)
        if "selection" in j:
            sel = j["selection"]
            if "expression" in sel:
                return self.segments(self(sel["expression"]), sel["directReference"])
            if self.param is not None:
                return self.parameter(sel)
            i = self.field_index(sel)
            column = Val(pl.col(col(i)), self.dtypes[i])
            child = sel["directReference"]["structField"].get("child")
            return column if child is None else self.segments(column, child)
        if "cast" in j:
            return self.cast(j["cast"])
        if "ifThen" in j:
            return self.if_then(j["ifThen"])
        if "scalarFunction" in j:
            f = j["scalarFunction"]
            name = self.function(f.get("functionReference"))
            arg_js = [a["value"] for a in f.get("arguments", [])]
            for o in f.get("options", []):
                # Lean's written plans spell the other modes as a `CASE`
                # (`Parse.divByZero`), but for IEEE division of doubles
                # (`BinFn.fdivIeee`, D39), which raises where `/` does (D76).
                prefs = o.get("preference") or ["ERROR"]
                if (
                    o.get("name") == "on_division_by_zero"
                    and prefs[0] != "ERROR"
                    and (prefs[0] != "IEEE" or name != "divide")
                ):
                    raise Unsupported(f"on_division_by_zero = {prefs}")
                # Wrap-around and clamping run on DuckDB only so far (#241).
                if o.get("name") == "overflow" and prefs[0] != "ERROR":
                    raise Unsupported(f"overflow = {prefs}")
            if name == "round" and len(arg_js) in (1, 2) and _rounds_to_even(f):
                # D55: `rounding: TIE_TO_EVEN` at zero digits is Polars's own `round(0)`.
                if len(arg_js) == 2 and self.constant(arg_js[1], "ROUND digits") != 0:
                    raise Unsupported(
                        "ROUND to digits with TIE_TO_EVEN: the model has zero digits only"
                    )
                return self.once(self.round_even, self(arg_js[0]))
            if name in ("divide", "modulus") and len(arg_js) == 2 and _floors(f):
                return self.floor_divide(
                    name, self(arg_js[0]), self(arg_js[1]), f.get("outputType"), arg_js
                )
            if name == "sverify_raise" and len(arg_js) == 2:
                return self.raise_guard(arg_js)
            if name in ("any_match", "all_match", "transform", "filter"):
                return self.higher_order(name, arg_js)
            if name in _PICKS:
                # A chain of `BinFn.greatest`/`least`, as one pick over its
                # values: nested `when`s would each read the whole chain.
                vals = [self(v) for v in self.pick_leaves(name, arg_js)]
                return self.once(lambda *vs: self.pick(name, list(vs)), *vals)
            if name == "sverify_approx" and len(arg_js) == 2:
                # D52: a source mark for the checker; the plan's own value runs.
                return self(arg_js[0])
            if name == "round" and len(arg_js) == 2:
                return self.once(lambda v: self.round_to(v, arg_js[1]), self(arg_js[0]))
            if name == "array_length" and len(arg_js) == 1:
                return self.regex_match(arg_js[0])
            if name in ("regexp_extract", "regexp_replace") and len(arg_js) >= 2:
                return self.regex_rewrite(name, arg_js)
            if name == "replace" and len(arg_js) == 3:
                # `Text.replace` is Python's `str.replace`, except that an empty
                # pattern matches nowhere (D44).
                s_, p_, r_ = (typed(self(a), pl.String) for a in arg_js)
                if any(v.dtype != pl.String for v in (s_, p_, r_)):
                    raise Unsupported(f"replace of {[s_.dtype, p_.dtype, r_.dtype]}")
                if "literal" not in arg_js[1]:
                    raise Unsupported(
                        "replace with a pattern that is not a literal on Polars: Polars "
                        "refuses a pattern per row (polars-string-natives); run it on DuckDB "
                        "or Spark"
                    )
                pattern = literal(arg_js[1]["literal"])[0]
                return self.once(lambda x, r: self.replaced(x, pattern, r), s_, r_)
            if name in ("like", "ilike") and len(arg_js) == 2 and "literal" in arg_js[1]:
                return self.like(name, self(arg_js[0]), literal(arg_js[1]["literal"])[0])

            if name in ("date_part", "date_trunc") and len(arg_js) == 2:
                which, ts = self.constant(arg_js[0], f"{name}'s unit"), self(arg_js[1])
                if not isinstance(which, str) or ts.dtype not in (US, pl.Date, pl.Time):
                    raise Unsupported(f"{name} of {ts.dtype} by {which!r}")
                return self.once(lambda v: self.date_unit(name, which.lower(), v), ts)
            if name == "add" and len(arg_js) == 2:
                months = self.months(arg_js[1])
                if months is not None:
                    return self.once(lambda v: add_months(months, v), self(arg_js[0]))
            if name == "date_bin" and len(arg_js) == 3:
                iv, ts = self(arg_js[0]), typed(self(arg_js[1]), US)
                k, origin = self.constant(arg_js[0], "a bin"), self.constant(arg_js[2], "an origin")
                if iv.dtype != INTERVAL or ts.dtype != US or not isinstance(origin, int) or k <= 0:
                    raise Unsupported(f"date_bin of {ts.dtype} by {k!r} from {origin!r}")
                return self.once(lambda v: self.date_bin(k, origin, v), ts)
            if name == "strftime" and len(arg_js) == 2:
                ts, fmt = typed(self(arg_js[0]), US), self.constant(arg_js[1], "a strftime format")
                if ts.dtype != US or not isinstance(fmt, str):
                    raise Unsupported(f"strftime of {ts.dtype} by {fmt!r}")
                return strftime(fmt, ts)
            if name == "date_diff" and len(arg_js) == 2:
                a, b = (typed(self(j), pl.Date) for j in arg_js)
                if a.dtype != pl.Date or b.dtype != pl.Date:
                    raise Unsupported(f"date_diff of {a.dtype} and {b.dtype}")
                return Val(_days(a) - _days(b), pl.Int64, issues(a, b))
            if name == "substring" and len(arg_js) in (2, 3):
                n = self.constant(arg_js[2], "substring length") if len(arg_js) == 3 else None
                if len(arg_js) == 3 and (not isinstance(n, int) or isinstance(n, bool) or n < 0):
                    raise Unsupported("substring lengths must be integer literals ≥ 0")
                start = next(
                    (o["preference"][0] for o in f.get("options", [])
                     if o.get("name") == "negative_start" and o.get("preference")),
                    "WRAP_FROM_END",
                )  # fmt: skip
                if start not in ("WRAP_FROM_END", "LEFT_OF_BEGINNING"):
                    raise Unsupported(f"substring with negative_start = {start}")
                wrap = start == "WRAP_FROM_END"
                return self.once(
                    lambda s, a: self.substring(s, a, n, wrap), self(arg_js[0]), self(arg_js[1])
                )
            if name == "list_prepend" and len(arg_js) == 2:
                return self.list_constructor(f)
            args = [self(a) for a in arg_js]
            if any(is_decimal(v.dtype) for v in args):
                out_ty = f.get("outputType")
                return self.once(
                    lambda *vs: self.decimal_call(name, list(vs), out_ty, arg_js), *args
                )
            return self.once(lambda *vs: self.call(name, list(vs)), *args)
        raise Unsupported(f"unsupported expression {json.dumps(j)[:80]}")

    @staticmethod
    def replaced(s: Val, p: str | None, r: Val) -> Val:
        """`replace(s, p, r)` by a literal pattern. Polars's literal `replace_all` matches as
        `str.replace` does, except for the empty pattern (at every character boundary,
        polars-string-natives), which the plan folds to the string: a constant fold, not a shim of
        an engine value."""
        x, y = s.expr, r.expr
        out = pl.when(x.is_null() | y.is_null() | pl.lit(p is None)).then(None)
        if p is not None:
            out = out.otherwise(x if p == "" else x.str.replace_all(pl.lit(p), y, literal=True))
        return Val(out, pl.String, issues(s, r))

    @staticmethod
    def date_unit(name: str, unit: str, ts: Val) -> Val:
        """`date_part` or `date_trunc` of a date, a time or a timestamp by a unit."""
        if ts.dtype == pl.Time:
            return (date_part if name == "date_part" else time_trunc)(unit, ts)
        if ts.dtype == pl.Date and name == "date_part":
            return day_part(unit, ts)
        if ts.dtype == pl.Date:
            x = _days(ts)
            safe = pl.when((x >= DAY_MIN) & (x <= DAY_MAX)).then(x)
            t = trunc_days(unit, safe)
            return date_range(ts, t, DAY_MIN, DAY_MAX, f"date_trunc to a {unit}")
        return (date_part if name == "date_part" else date_trunc)(unit, ts)

    @staticmethod
    def date_bin(k: int, origin: int, ts: Val) -> Val:
        """`Time.bucket`, raising outside the reference's timestamps."""
        us = wide(ts)
        r = us - (us - origin) % k
        bad = (us < TS_MIN) | (us > TS_MAX) | (r < TS_MIN) | (r > TS_MAX)
        value = pl.when(bad).then(None).otherwise(r).cast(pl.Int64).cast(US)
        found = issue(bad, Overflow, f"date_bin {OUTSIDE_TS}")
        return Val(value, US, (*ts.issues, found))

    def list_constructor(self, f: dict) -> Val:
        """`[a, b, …]` of computed values, which the producer writes as
        `list_prepend(a, list_prepend(b, … []))` (#1955): a chain of
        `list_prepend` ending in an empty list literal, so no list in it is NULL
        (ruling 372). Polars's own `pl.list` of the elements (polars-list-constructor):
        `concat_list` appends the items of an element that is itself a list.
        A `list_prepend` onto anything else is refused."""
        items: list[Val] = []
        while True:
            a, rest = (v["value"] for v in f["arguments"])
            items.append(self(a))
            if "literal" in rest and "emptyList" in rest["literal"]:
                break
            g = rest.get("scalarFunction")
            if g is None or self.function(g.get("functionReference")) != "list_prepend":
                raise Unsupported(
                    "list_prepend onto a list that is not a constructor's tail (a list of "
                    "computed values is `[a, b, …]`): its NULL list is not pinned on Polars"
                )
            f = g
        elem: DType = pl.Null
        for v in items:
            elem = unify(elem, v.dtype, "list elements")
        parts = [relabel(v.expr, v.dtype, elem).cast(materialize(elem)) for v in items]
        return Val(pl.list(parts), pl.List(elem), issues(*items))

    @staticmethod
    def decimal_types(
        name: str, args: list[Val], out_ty: dict | None, arg_js: list | None
    ) -> tuple[list[tuple[int, int]], int | None, int | None]:
        """Each operand's decimal type, an integer literal at its own digits
        (D79, #4359 U18), and the declared precision and scale, if any."""
        js = arg_js if arg_js is not None and len(arg_js) == len(args) else [None] * len(args)
        tys = [
            (lit if v.dtype == pl.Int64 and (lit := literal_digits(j)) else None)
            or decimal_of(v.dtype, name)
            for v, j in zip(args, js, strict=True)
        ]
        declared = _plan_read.type_kind(out_ty) if isinstance(out_ty, dict) else None
        dp, ds = declared[1] if declared and declared[0] == "decimal" else (None, None)
        return tys, dp, ds

    def decimal_mod_type(
        self, args: list[Val], out_ty: dict | None, arg_js: list | None
    ) -> tuple[int, int]:
        """The type `%` of decimals computes at: the declared precision or the
        operands' (`mod_digits`), at their scale."""
        (d1, d2), dp, ds = self.decimal_types("modulus", args, out_ty, arg_js)
        if (t := mod_digits(d1, d2)) is None:
            raise Unsupported(DECIMAL_MOD_38)
        if ds is not None and ds != t[1]:
            raise Unsupported(
                f"modulus: a DECIMAL result of scale {ds} where the exact one has {t[1]} "
                "is not supported"
            )
        return (dp if dp is not None else t[0]), t[1]

    def decimal_call(
        self, name: str, args: list[Val], out_ty: dict | None, arg_js: list | None = None
    ) -> Val:
        """A call with a `DECIMAL` argument (#27), as `Parse.decimalCall` reads
        it: the result type from the operands', or the declared precision."""
        tys, dp, ds = self.decimal_types(name, args, out_ty, arg_js)

        def scale(sc: int) -> int:
            # A plan that declares a smaller scale rounds, which is not modelled.
            if ds is not None and ds != sc:
                raise Unsupported(
                    f"{name}: a DECIMAL result of scale {ds} where the exact one has {sc} "
                    "is not supported"
                )
            return sc

        match name, args, tys:
            case (("add" | "subtract"), [a, b], [(p1, s1), (p2, s2)]):
                sc = scale(max(s1, s2))
                p = dp if dp is not None else _decimals.add((p1, s1), (p2, s2))[0]
                x, y = (v.expr.cast(pl.Decimal(DEC_DIGITS, 0)) if v.dtype == pl.Null else v.expr
                        for v in (a, b))  # fmt: skip
                # Exact at the larger scale (polars-decimal-arith).
                w = x + y if name == "add" else x - y
                return fit_decimal(w.to_physical(), p, sc, name, a, b)
            case "multiply", [a, b], [(p1, s1), (p2, s2)]:
                sc = scale(s1 + s2)
                if sc > DEC_DIGITS:
                    raise Unsupported(
                        "a DECIMAL product with more than 38 decimal places is not supported"
                    )
                p = dp if dp is not None else _decimals.mul((p1, s1), (p2, s2))[0]
                return decimal_mul(a, b, p, sc, self.bind)
            case "modulus", [a, b], _:
                return decimal_mod(a, b, *self.decimal_mod_type(args, out_ty, arg_js))
            case (("negate" | "subtract"), [a], _):
                return Val(-a.expr, a.dtype, a.issues)
            case "abs", [a], _:
                return Val(a.expr.abs(), a.dtype, a.issues)
            # An integer or a scale-0 decimal divisor that fits 64 bits, which
            # `decimal_div_half_away` divides by (#4359, U19).
            case "sverify_decimal_div", [a, b], [(_, s1), (p2, 0)] if b.dtype in (
                pl.Int64,
                pl.Null,
            ) or (is_decimal(b.dtype) and p2 <= 18):
                if dp is None or ds is None or ds < s1:
                    raise Unsupported("sverify_decimal_div needs a DECIMAL type of a larger scale")
                return decimal_div(a, b, dp, ds)
            case "sverify_decimal_avg", [a, b], [(_, s1), _] if b.dtype == pl.Int64:
                if dp is None or ds != s1 + 4:
                    raise Unsupported("sverify_decimal_avg needs a DECIMAL type of scale s + 4")
                return decimal_avg(a, b, dp, s1 + 4, self.bind)
            case (("equal" | "lt"), [a, b], _):
                # Polars compares decimals of any scales, and with integers,
                # exactly (polars-decimal-compare).
                return compare(name, a, b, a.expr, b.expr)
            case "is_null", [a], _:
                return self.unary(name, a)
        raise Unsupported(f"{name} of DECIMAL is not yet supported on Polars")

    @staticmethod
    def months(j: dict) -> int | None:
        """The months of a compound interval literal (Lean writes month
        intervals only added to a date or timestamp)."""
        c = j.get("literal", {}).get("intervalCompound")
        if c is None:
            return None
        if interval_micros(c.get("intervalDayToSecond", {})) != 0:
            raise Unsupported("an interval of months and days")
        return _plan_read.year_months(c.get("intervalYearToMonth", {}), Unsupported)

    @staticmethod
    def constant(j: dict, what: str) -> Any:
        if "literal" not in j:
            raise Unsupported(f"{what} must be a literal")
        return literal(j["literal"])[0]

    def regex_match(self, j: dict) -> Val:
        """`array_length(regexp_match(s, p))` (`UnFn.regexMatch`): the number
        of entries of the match, NULL if there is none."""
        f = j.get("scalarFunction")
        if f is None or self.function(f.get("functionReference")) != "regexp_match":
            raise Unsupported("array_length is only supported of regexp_match")
        args = [a["value"] for a in f.get("arguments", [])]
        if len(args) != 2:
            raise Unsupported("regexp_match with flags is not supported")
        s, p, groups, bad = self.regex_args("regexp_match", args, pl.Int64)
        if bad is not None:
            return bad
        found = s.expr.str.contains(p)
        out = Val(pl.when(found).then(pl.lit(groups, pl.Int64)), pl.Int64, s.issues)
        return (
            ascii_only(out, s.expr, f"regular expression {p!r}", True)
            if unicode_classes(p)
            else out
        )

    def regex_args(
        self, name: str, args: list[dict], dtype: DType
    ) -> tuple[Val, str, int, Val | None]:
        """The text, the constant pattern and its group count
        (`regex_groups`) of a regular expression's call, and the call's
        value of type `dtype` where the pattern does not compile: NULL, with
        the issue that raises it (`UnFn.issue`), since the pattern is
        compiled whatever the input."""
        s, p = typed(self(args[0]), pl.String), self.constant(args[1], "a regular expression")
        if s.dtype != pl.String or not isinstance(p, str):
            raise Unsupported(f"{name} of {s.dtype} and {p!r}")
        groups = regex_groups(p)
        if groups is None:
            bad = issue(pl.lit(True), BadRegex, f"invalid regular expression {p!r}")
            return s, p, 0, Val(pl.lit(None, dtype), dtype, (*s.issues, bad))
        return s, p, groups, None

    def regex_rewrite(self, name: str, arg_js: list[dict]) -> Val:
        """`regexp_extract(s, p, g)` and `regexp_replace(s, p, r[, 'g'])` of a
        constant pattern (`UnFn.regexExtract`, `UnFn.regexReplace`, #50), with
        the `regex` crate (polars-regex). Polars's `extract` is NULL where the
        portable profile's is `''`: no match, a group that took no part, or no such
        group. Its replacement names groups `${1}` where the portable profile's names
        them `\\1`."""
        s, p, _, bad = self.regex_args(name, arg_js, pl.String)
        if bad is not None:
            return bad
        rest = [self.constant(a, f"{name}'s argument") for a in arg_js[2:]]
        return self.once(lambda v: self.regex_result(name, v, p, rest), s)

    @staticmethod
    def regex_result(name: str, s: Val, p: str, rest: list) -> Val:
        """`regex_rewrite` of the text `s`."""
        if name == "regexp_extract":
            g = rest[0] if rest else 0
            if not isinstance(g, int) or isinstance(g, bool) or g < 0:
                raise Unsupported(f"regexp_extract's group {g!r}")
            out = s.expr.str.extract(p, g).fill_null("")
        else:
            r, *flags = rest
            if not isinstance(r, str) or flags not in ([], ["g"]):
                raise Unsupported(f"regexp_replace with {r!r} and flags {flags!r}")
            if flags:
                out = s.expr.str.replace_all(p, rust_replacement(r))
            else:
                out = s.expr.str.replace(p, rust_replacement(r), n=1)
        v = Val(pl.when(s.expr.is_null()).then(None).otherwise(out), pl.String, s.issues)
        return ascii_only(v, s.expr, f"regular expression {p!r}", True) if unicode_classes(p) else v

    def substring(self, s: Val, a: Val, n: int | None, wrap: bool = True) -> Val:
        s, a = typed(s, pl.String), typed(a)
        if s.dtype != pl.String or a.dtype != pl.Int64:
            raise Unsupported(f"substring of {s.dtype} from {a.dtype}")
        # The proved entry over Polars's `str.slice` (`Polars.substrEntry`, ruling 286 B):
        # an offset out of `Text.substrInRange` (#336) raises before the slice.
        tmpl = lowering.substr_template(n, wrap)
        if tmpl is None:
            raise Unsupported(f"substring with a length of {n} (Polars.substrEntry)")
        raised: list[pl.Expr] = []
        out = lowering.render_template(
            tmpl, [s.expr, a.expr], lambda _, rows: raised.append(rows), "substring"
        )
        err = issue(
            pl.any_horizontal(raised), DomainError, "substring offset or length out of range"
        )
        return Val(out, pl.String, (*issues(s, a), err))

    def cast(self, c: dict) -> Val:
        return self.once(lambda v: self.cast_of(v, c), self(c["input"]))

    def cast_of(self, v: Val, c: dict) -> Val:
        target = c.get("type", {})
        if c.get("failureBehavior") == "FAILURE_BEHAVIOR_RETURN_NULL":
            return self.try_cast(v, target)
        if "decimal" in target or is_decimal(v.dtype):
            return self.decimal_cast(v, target)
        if ("fp64" in target or "fp32" in target) and v.dtype in (pl.Int64, pl.Null):
            return Val(v.expr.cast(pl.Float64), pl.Float64, v.issues)
        if "fp64" in target and v.dtype in (pl.Float64, pl.Float32):
            # `UnFn.widen`: a FLOAT as a DOUBLE, exactly (#208).
            return Val(v.expr.cast(pl.Float64), pl.Float64, v.issues)
        if "i64" in target and v.dtype == pl.Float64:
            return ftoi(v)
        if "i64" in target and v.dtype in (pl.Int64, pl.Null):
            # A typed NULL (`CAST(NULL AS BIGINT)`), or an integer as it is.
            return Val(v.expr.cast(pl.Int64), pl.Int64, v.issues)
        if (bits := next((n for n in (8, 16, 32) if f"i{n}" in target), None)) and v.dtype in (
            pl.Int64,
            pl.Null,
        ):
            return narrow_int(v, bits)
        if "string" in target and v.dtype in (pl.Int64, pl.Null):
            return Val(v.expr.cast(pl.String), pl.String, v.issues)
        if "precisionTime" in target and v.dtype == US:
            # `UnFn.timeOfDay`; Polars' times are nanoseconds.
            tod = (wide(v) % US_PER_DAY * 1000).cast(pl.Int64).cast(pl.Time)
            return ts_only(v, tod, pl.Time, "CAST to TIME")
        if "precisionTimestampTz" in target and v.dtype == US:
            # `UnFn.atUtc true` (D53): the same microseconds, as an instant.
            return Val(v.expr.dt.replace_time_zone("UTC"), INSTANT, v.issues)
        if "precisionTimestamp" in target and v.dtype == INSTANT:
            # `UnFn.atUtc false`: the naive timestamp of the instant's UTC wall clock.
            return Val(v.expr.dt.replace_time_zone(None), US, v.issues)
        if "precisionTimestamp" in target and v.dtype in (pl.Int64, pl.Null):
            # `UnFn.asTime`: microseconds since 1970-01-01.
            # In the reference's timestamps only (D32, #1947).
            us = v.expr.cast(pl.Int64)
            bad = (us < TS_MIN) | (us > TS_MAX)
            safe = pl.when(bad).then(None).otherwise(us).cast(US)
            return Val(
                safe, US, (*v.issues, issue(bad, Overflow, f"CAST to TIMESTAMP {OUTSIDE_TS}"))
            )
        if "precisionTimestamp" in target and v.dtype == pl.Date:
            # `UnFn.dateTime`: the date's midnight, within the reference's dates.
            x = _days(v)
            bad = (x < DAY_MIN) | (x > DAY_MAX)
            value = pl.when(bad).then(None).otherwise(v.expr).cast(US)
            message = f"CAST to TIMESTAMP {OUTSIDE_DATES}"
            return Val(value, US, (*v.issues, issue(bad, Overflow, message)))
        if "date" in target and v.dtype == US:
            # `UnFn.toDate`: days since 1970-01-01, rounding down.
            days = v.expr.dt.epoch("us") // US_PER_DAY
            return Val(days.cast(pl.Int32).cast(pl.Date), pl.Date, v.issues)
        raise Unsupported(f"unsupported cast from {v.dtype} to {json.dumps(target)}")

    @staticmethod
    def try_cast(v: Val, target: dict) -> Val:
        """`TRY_CAST` (`UnFn.ftoiOrNull`, `UnFn.narrowOrNull`): NULL where
        `CAST` would fail. A double to BIGINT and an integer to a narrower one:
        the cast's own value, which is NULL where its issue is, without the issue."""
        if "i64" in target and v.dtype == pl.Float64:
            out = ftoi(v)
        elif (bits := next((n for n in (8, 16, 32) if f"i{n}" in target), None)) and v.dtype in (
            pl.Int64,
            pl.Null,
        ):
            out = narrow_int(v, bits)
        else:
            raise Unsupported(f"TRY_CAST from {v.dtype} to {json.dumps(target)}")
        return Val(out.expr, out.dtype, v.issues)

    def decimal_cast(self, v: Val, target: dict) -> Val:
        """Casts to and from decimals (#27), as the parser reads them."""
        kind, arg = _plan_read.type_kind(target) or ("other", (0, 0))
        t = v.dtype
        if kind == "decimal":
            p, s = arg
            if t == pl.Float64:
                return self.double_to_decimal(v, p, s)
            if t == pl.Null:
                return Val(pl.lit(None, decimal_type(p, s)), decimal_type(p, s), v.issues)
            if t == pl.Int64 or is_decimal(t):
                return decimal_rescale(v, p, s, f"CAST to DECIMAL({p}, {s})")
            raise Unsupported(f"unsupported cast from {t} to DECIMAL({p}, {s})")
        if kind == "str":
            # `UnFn.dtext` (D72): the scale's digits, with a leading zero; Polars's own text
            # (polars-cast-decimal-timestamp-text).
            return Val(v.expr.cast(pl.String), pl.String, v.issues)
        if kind == "float" and "fp64" in target:
            # Correctly rounded, as `FloatCode.ofDecimal` (polars-decimal-casts).
            return Val(v.expr.cast(pl.Float64), pl.Float64, v.issues)
        if kind == "int":
            # Truncated toward zero (`UnFn.dtrunc`), then the integer width.
            bits = next((n for n in (8, 16, 32) if f"i{n}" in target), 64)
            return narrow_int(Val(v.expr.cast(pl.Int128), pl.Int128, v.issues), bits)
        raise Unsupported(f"unsupported cast from {t} to {json.dumps(target)}")

    @staticmethod
    def double_to_decimal(v: Val, p: int, s: int) -> Val:
        """`FloatCode.toDecimal?`: `x · 10ˢ` rounded to a double, then to an
        integer half away from zero; NaN, ±∞ and a result of `10ᵖ` or more, as a
        number or as a double, fail (`badCast`). Polars rounds
        the product half to even (polars-decimal-casts). Past `10²²` the double
        `10ˢ` is inexact and Polars's product rounds twice."""
        if s > 22:
            raise Unsupported(
                "a CAST of a double to a DECIMAL of more than 22 decimal places is not "
                "supported on Polars"
            )
        x = v.expr
        y = x * (10.0**s)
        fails = ~y.is_finite()
        r = shims.round_half_away(pl.when(fails).then(0.0).otherwise(y))
        # At 38 digits the double nearest 10ᵖ is below it (ruling 546). `10.0**p` need not be
        # that double on every platform.
        big = r.abs() >= float(10**p)
        u = pl.when(big).then(0.0).otherwise(r).cast(pl.Int128)
        what = f"CAST to DECIMAL({p}, {s})"
        out = fit_decimal(u, p, s, what, v, bad=big & ~fails, kind=BadCast)
        bad = issue(fails, BadCast, "cannot cast NaN or infinity to a decimal")
        value = pl.when(fails).then(None).otherwise(out.expr)
        return Val(value, out.dtype, (*out.issues, bad))

    def if_then(self, t: dict) -> Val:
        """A `CASE` only evaluates the branch a row takes, so a branch's issues
        count only on its rows (`Expr.issues`)."""
        out = self(t["else"])
        for clause in reversed(t.get("ifs", [])):
            c = self(clause["if"])
            if c.dtype not in (pl.Boolean, pl.Null):
                raise Unsupported(f"IF condition of type {c.dtype}")
            then = self(clause["then"])
            taken = is_true(c.expr)
            dtype = unify(then.dtype, out.dtype, "IF branches")
            value = (
                pl.when(taken)
                .then(relabel(then.expr, then.dtype, dtype))
                .otherwise(relabel(out.expr, out.dtype, dtype))
            )
            if is_decimal(dtype):
                value = value.cast(dtype)
            elif isinstance(dtype, pl.Struct):
                # The same value, which Polars compares without a panic (PL-26).
                value = value.struct.with_fields([])
            out = Val(
                value,
                dtype,
                (
                    *c.issues,
                    *(Issue(taken & i.flag, i.kind, i.message) for i in then.issues),
                    *(Issue(~taken & i.flag, i.kind, i.message) for i in out.issues),
                ),
            )
        return out

    def raise_guard(self, arg_js: list[dict]) -> Val:
        """`sverify_raise(dep, message)`: NULL, and an issue on every row where
        the call is evaluated (`Profile.reference.un (.raise m)`); an enclosing
        `CASE` restricts it to the rows that take its branch. The guards of the
        integer `%` and of a RANGE frame are listed (`EngineEntry.guards`)."""
        dep = self(arg_js[0])
        msg = arg_js[1].get("literal", {}).get("string", "")
        # A NULL of no type: the `CASE` around it takes its other branch's.
        return Val(
            pl.lit(None),
            pl.Null,
            (*dep.issues, Issue(pl.lit(True), RuntimeIssue, msg)),
        )

    def floor_divide(
        self, name: str, a: Val, b: Val, out_ty: dict | None = None, arg_js: list | None = None
    ) -> Val:
        """Integer `//` or `%` with `division_type` = `FLOOR`: Polars's own,
        with no shim (`Profile.polars`, `engines/polars/Sverify/Polars/Profile.lean`).
        A zero divisor and `MIN // -1` raise, as under `Profile.polars`; the
        guards check them."""
        if name == "modulus" and (is_decimal(a.dtype) or is_decimal(b.dtype)):
            # The declared precision, as without FLOOR (#4359, U16).
            p, s = self.decimal_mod_type([a, b], out_ty, arg_js)
            return self.once(lambda a, b: decimal_mod(a, b, p, s, floor=True), a, b)
        if unify(a.dtype, b.dtype, name) not in (pl.Int64, pl.Null):
            raise Unsupported(f"{name} with division_type FLOOR of {a.dtype} and {b.dtype}")
        x, y = a.expr.cast(pl.Int64), b.expr.cast(pl.Int64)
        by_zero = issue(shims.zero_divisor(x, y), DivisionByZero, f"{name} by zero")
        if name == "modulus":
            return Val(x % y, pl.Int64, (*issues(a, b), by_zero))
        wraps = issue(shims.div_overflows(x, y), Overflow, "division leaves 64 bits")
        return Val(x // y, pl.Int64, (*issues(a, b), wraps, by_zero))

    def call(self, name: str, args: list[Val]) -> Val:
        types = [v.dtype for v in args]
        if name in ("and", "or") and args:
            if any(t not in (pl.Boolean, pl.Null) for t in types):
                raise Unsupported(f"{name} of {types}")
            op = and3 if name == "and" else or3
            # Paired up, so that a long `x IN (...)`, written as one `or`,
            # stays a shallow expression (#3370): both are associative,
            # NULLs included.
            exprs = [v.expr for v in args]
            while len(exprs) > 1:
                exprs = [
                    op(*exprs[i : i + 2]) if i + 1 < len(exprs) else exprs[i]
                    for i in range(0, len(exprs), 2)
                ]
            # Every argument is evaluated, so all their issues count.
            return Val(exprs[0], pl.Boolean, issues(*args))
        if len(args) == 1:
            return self.unary(name, args[0])
        if len(args) == 2:
            return self.binary(name, *args)
        raise Unsupported(f"unsupported function {name}/{len(args)} on {types}")

    def parameter(self, sel: dict) -> Val:
        """A reference in a lambda's body: only to its own parameter, which
        is the list element (`Parse.closeBody`)."""
        ref = sel.get("lambdaParameterReference")
        if ref is None or int(ref.get("stepsOut", 0)) != 0:
            raise Unsupported("a lambda body reads only its own parameter")
        sf = sel["directReference"]["structField"]
        if int(sf.get("field", 0)) != 0:
            raise Unsupported("lambdas have one parameter")
        assert self.param is not None
        element = Val(self.element, self.param)
        child = sf.get("child")
        return element if child is None else self.segments(element, child)

    def lambda_body(self, inner: DType, j: dict) -> Val:
        """The body `j` over an element (`pl.element()`). Where it binds a value, that is a field
        of a struct beside the element, added one step each (polars-struct-with-fields)."""
        binds: Binds = []
        body = Exprs(self.functions, [], param=inner, binds=binds)(j)
        if not binds:
            return body
        binds.clear()
        body = Exprs(self.functions, [], param=inner, binds=binds, element=pl.field("e"))(j)

        def over_fields(e: pl.Expr) -> pl.Expr:
            row = pl.struct(pl.element().alias("e"))
            for name, bound in binds:
                row = row.struct.with_fields(bound.alias(name))
            return row.struct.with_fields(e.alias("out")).struct.field("out")

        found = tuple(replace(i, flag=over_fields(i.flag)) for i in body.issues)
        return Val(over_fields(body.expr), body.dtype, found)

    def higher_order(self, name: str, arg_js: list) -> Val:
        """`HoFn.apply`: `any_match`, `all_match` (Kleene OR and AND of the
        predicate over the elements), `transform` and `filter`, with the
        lambda's body run on each element (`list.eval`)."""
        if len(arg_js) != 2 or "lambda" not in arg_js[1]:
            raise Unsupported(f"{name} takes a list and a lambda")
        lst = self(arg_js[0])
        if not isinstance(lst.dtype, pl.List):
            raise Unsupported(f"{name} of a value of type {lst.dtype}")
        inner = materialize(lst.dtype.inner)  # pyrefly: ignore
        body = self.lambda_body(inner, arg_js[1]["lambda"]["body"])
        # The lambda runs on every element (`Expr.issues`): a row fails where
        # one of its elements does.
        lifted = tuple(
            Issue(lst.expr.list.eval(i.flag).list.any().fill_null(False), i.kind, i.message)
            for i in body.issues
        )
        found = (*lst.issues, *lifted)
        each = lst.expr.list.eval(body.expr)
        if name == "transform":
            return Val(each, pl.List(materialize(body.dtype)), found)
        if name == "filter":
            kept = lst.expr.list.eval(pl.element().filter(body.expr.fill_null(False)))
            return Val(kept, lst.dtype, found)
        # Kleene: one decisive element decides; else a NULL makes it NULL.
        decisive = name == "any_match"
        hit = each.list.eval(pl.element().fill_null(not decisive) == decisive).list.any()
        unknown = each.list.eval(pl.element().is_null()).list.any()
        out = (
            pl.when(lst.expr.is_null())
            .then(None)
            .when(hit)
            .then(decisive)
            .when(unknown)
            .then(None)
            .otherwise(not decisive)
        )
        return Val(out, pl.Boolean, found)

    def segments(self, base: Val, seg: dict) -> Val:
        """`base` followed by reference segments (`Parse.segments`): a struct
        field (`UnFn.structField`), or a list element (`UnFn.listElement`:
        zero-based, negative from the end, NULL out of range)."""
        if "structField" in seg:
            sf = seg["structField"]
            k = int(sf.get("field", 0))
            if not isinstance(base.dtype, pl.Struct) or k >= len(base.dtype.fields):
                raise Unsupported(f"field {k} of a value of type {base.dtype}")
            f = base.dtype.fields[k]
            dtype: Any = f.dtype
            out = Val(base.expr.struct.field(f.name), dtype, base.issues)
        elif "listElement" in seg:
            le = seg["listElement"]
            if not isinstance(base.dtype, pl.List):
                raise Unsupported(f"an element of a value of type {base.dtype}")
            off = int(le.get("offset", 0))
            inner: Any = base.dtype.inner
            out = Val(lowering.list_element(base.expr, off), inner, base.issues)
        else:
            raise Unsupported(f"unsupported reference segment {json.dumps(seg)}")
        if out.dtype == pl.Null:  # an integer held it inside (`physical_type`)
            out = replace(out, expr=out.expr.cast(pl.Null))
        child = seg.get("structField", seg.get("listElement", {})).get("child")
        return self.segments(out, child) if child is not None else out

    def unary(self, name: str, a: Val) -> Val:
        e, t = a.expr, a.dtype
        if name == "cardinality" and isinstance(t, pl.List):
            return Val(e.list.len().cast(pl.Int64), pl.Int64, a.issues)
        if name == "not" and t in (pl.Boolean, pl.Null):
            return Val(~typed(a, pl.Boolean).expr, pl.Boolean, a.issues)
        if name == "is_null":
            return Val(e.is_null(), pl.Boolean, a.issues)
        if name in ("negate", "subtract"):
            if t == pl.Float64:
                return Val(-e, t, a.issues)  # NaN stays NaN; `-0.0` is the reference's too (D31)
            if t in (pl.Int64, INTERVAL, pl.Null):
                return narrow(
                    pl.lit(0, pl.Int128) - wide(a), pl.Int64 if t == pl.Null else t, "negation", a
                )
        if t in (pl.String, pl.Null):
            e = typed(a, pl.String).expr
            if name == "upper":
                return case_only(Val(e.str.to_uppercase(), pl.String, a.issues), e, "upper")
            if name == "lower":
                return case_only(Val(e.str.to_lowercase(), pl.String, a.issues), e, "lower")
            if name == "character_length":
                return Val(e.str.len_chars().cast(pl.Int64), pl.Int64, a.issues)
            if name in ("octet_length", "strlen"):  # UTF-8 bytes (`polars-length`)
                return Val(e.str.len_bytes().cast(pl.Int64), pl.Int64, a.issues)
            if name == "reverse":
                return ascii_only(Val(reverse_chars(e), pl.String, a.issues), e, "reverse")
            if name == "ascii":
                return ascii_only(Val(first_code_point(e), pl.Int64, a.issues), e, "ascii")
        if t in (pl.Float64, pl.Null):
            a = typed(a, pl.Float64)
            e, t = a.expr, a.dtype
            # Exact on doubles; ROUND's halves go away from zero (`roundMag`).
            # Values stay raw (D31): a zero result keeps its sign, IEEE's, the
            # reference's (D75). `ceil` and `round` are Polars's own, the table's native entries.
            if name == "floor":
                return Val(e.floor(), t, a.issues)
            if name == "ceil":
                return Val(lowering.native("Substrait.UnFn.fceil", e), t, a.issues)
            if name == "round":
                return Val(lowering.native("Substrait.UnFn.fround", e), t, a.issues)
            # `|x|`, which a split double's partial rows report (#428).
            if name == "abs":
                # D57: `abs(-0.0)` is `+0.0`, as Polars's own `abs` gives (polars-abs-zero).
                return Val(e.abs(), t, a.issues)
            if name in FMATH_NATIVE or name in FMATH_LOGS:
                return self.fmath(name, a)
        raise Unsupported(f"unsupported function {name}/1 on {t}")

    def fmath(self, name: str, a: Val) -> Val:
        """`UnFn.fmath`: `NULL` and a `DomainError` outside the domain."""
        e = a.expr
        bad = fmath_domain_error(name, e)
        safe = e if bad is None else pl.when(bad).then(1.0).otherwise(e)
        y = (FMATH_NATIVE | FMATH_LOGS)[name](safe)
        # Only `exp` of a finite double overflows (`UnFn.infIssue`, #575).
        inf = (
            (issue(shims.makes_infinite(y, e), InfiniteResult, f"{name} overflows to infinity"),)
            if name == "exp"
            else ()
        )
        if bad is None:
            return Val(y, pl.Float64, (*a.issues, *inf))
        err = issue(bad, DomainError, f"{name} outside its domain")
        return Val(pl.when(bad).then(None).otherwise(y), pl.Float64, (*a.issues, err, *inf))

    def domain(self, bad: pl.Expr, y: pl.Expr, out: DType, what: str, *vals: Val) -> Val:
        """`y`, or `NULL` and a `DomainError` where `bad`."""
        err = issue(bad, DomainError, f"{what} outside its domain")
        return Val(pl.when(bad).then(None).otherwise(y), out, (*issues(*vals), err))

    def binary(self, name: str, a: Val, b: Val) -> Val:
        ta, tb = a.dtype, b.dtype
        if name in ("atan2", "logb"):
            if unify(ta, tb, name) not in (pl.Float64, pl.Null):
                raise Unsupported(f"{name} of {ta} and {tb}")
            x, y = a.expr.cast(pl.Float64), b.expr.cast(pl.Float64)
            if name == "atan2":
                # A zero `y` with `x <= 0` raises (`atan2?`, D76).
                bad = (x == 0.0) & (y <= 0.0)
                return self.domain(bad, pl.arctan2(x, y), pl.Float64, name, a, b)
            # `ln x / ln b` (`logb?`), with the arguments made safe where it fails.
            inf = float("inf")
            bad = (
                x.is_not_null()
                & y.is_not_null()
                & ((x <= 0.0) | (y <= 0.0) | (y == 1.0) | ((x == inf) & (y == inf)))
            )
            sx = pl.when(bad).then(2.0).otherwise(x)
            sy = pl.when(bad).then(2.0).otherwise(y)
            # `logb?` divides once, exactly: Polars's `log` with a column base
            # is `ln x / ln b` per element, one IEEE division in the kernel
            # (polars-log-base), with no reciprocal.
            return self.domain(bad, sx.log(sy), pl.Float64, name, a, b)
        if name in BITWISE:
            if unify(ta, tb, name) not in (pl.Int64, pl.Null):
                raise Unsupported(f"{name} of {ta} and {tb}")
            x, y = a.expr.cast(pl.Int64), b.expr.cast(pl.Int64)
            if name in ("bitwise_and", "bitwise_or", "bitwise_xor"):
                out = {"bitwise_and": x & y, "bitwise_or": x | y, "bitwise_xor": x ^ y}[name]
                return Val(out, pl.Int64, issues(a, b))
            # `<<` and `>>` are the generated table's: Polars has no shift
            # (polars-int-shift). Only a shift of an integer raises
            # (`BinFn.issue`): `NULL >> -1` is NULL.
            errs: list[Issue] = []

            def raised(message: str, rows: pl.Expr) -> None:
                errs.append(issue(rows, RAISED[message], f"{name} outside its domain"))

            out = lowered(f"bit:{name}", x, y, raise_=raised).cast(pl.Int64)
            return Val(out, pl.Int64, (*issues(a, b), *errs))
        floats = ("add", "subtract", "multiply", "divide", "modulus", "power")
        if name in floats and pl.Float64 in (ta, tb):
            if unify(ta, tb, name) != pl.Float64:
                raise Unsupported(f"{name} of {ta} and {tb}")
            a, b = typed(a, pl.Float64), typed(b, pl.Float64)
            x, y = a.expr, b.expr
            if name == "modulus":
                # The reference's `%` of doubles is C's `fmod`, exact and with the
                # dividend's sign; Polars's floors, is NaN for a finite `x % ±inf`
                # (polars-double-modulus) and goes through the reciprocal of a
                # literal divisor (polars-scalar-divisor): no exact native form
                # (#1270).
                raise Unsupported(
                    "% of doubles on Polars: Polars's % floors (polars-double-modulus), "
                    "where the portable profile's truncates as C's fmod; run it on DuckDB or Spark"
                )
            # Polars rewrites `0.0 - x` as `-x` and `x + 0.0` as `x` on a morsel of
            # two rows or more (polars-zero-sign-streaming), and `x ** 0.5` as
            # `sqrt(x)`: a zero result is a member of IEEE's class (D47 rule 1).
            ops = {"add": x + y, "subtract": x - y, "multiply": x * y,
                   "divide": fdiv(x, y),
                   "power": x.pow(y)}  # fmt: skip
            nan = issue(nan_case(name, x, y), DomainError, f"{name} would make a NaN")
            inf = (
                issue(shims.makes_infinite(ops[name], x, y) & y.ne(0.0), InfiniteResult,
                      f"{name} overflows to infinity"),
            )  # fmt: skip
            if name != "divide":
                return Val(ops[name], pl.Float64, (*issues(a, b), nan, *inf))
            # `on_division_by_zero` = ERROR (`BinFn.issue`), for `fdiv`;
            # `NULL / 0.0` is NULL.
            zero = issue(x.is_not_null() & y.eq(0.0), DivisionByZero, f"{name} by zero")
            return Val(ops[name], pl.Float64, (*issues(a, b), zero, nan, *inf))
        if name in ("add", "subtract") and ta == pl.Time and tb in (INTERVAL, pl.Null):
            # `Time.addTod`: microseconds since midnight, wrapping past it;
            # Polars's times are nanoseconds.
            us = wide(a) // 1000
            iv = wide(b)
            m = ((us + iv if name == "add" else us - iv) % US_PER_DAY + US_PER_DAY) % US_PER_DAY
            return Val((m * 1000).cast(pl.Int64).cast(pl.Time), pl.Time, issues(a, b))
        if name == "add" and ta == pl.Date:
            # `BinFn.dateAdd`: days, as an interval or a count.
            if tb == INTERVAL:
                n = wide(b) // US_PER_DAY
            elif tb in (pl.Int64, pl.Null):
                n = wide(b)
            else:
                raise Unsupported(f"add of {ta} and {tb}")
            return date_range(a, _days(a) + n, DAY_MIN, DAY_MAX, "date + days", b)
        if name == "multiply" and tb == INTERVAL and ta in (pl.Int64, pl.Null):
            # A count of days (`add(d, multiply(n, INTERVAL '1' DAY))`).
            return narrow(wide(a) * wide(b), INTERVAL, name, a, b)
        if name in ("add", "subtract", "multiply"):
            out = arith_type(name, ta, tb)
            if out == pl.Int64:
                # Native: Polars wraps where the reference raises
                # (`Issue.wraps`), which only the guard sees.
                x, y = a.expr.cast(pl.Int64), b.expr.cast(pl.Int64)
                w = {"add": x + y, "subtract": x - y, "multiply": x * y}[name]
                bad = issue(shims.int_overflows(x, y, name), IntegerOverflow,
                            f"{name} leaves 64 bits")  # fmt: skip
                return Val(w, out, (*issues(a, b), bad))
            x, y = wide(a), wide(b)
            w = {"add": x + y, "subtract": x - y, "multiply": x * y}[name]
            if isinstance(out, pl.Datetime):
                # A timestamp stays inside ±(2⁶³ − 2) µs, and the count it
                # subtracts above −2⁶³ (`BinFn.issue`, D82).
                minus = name == "subtract" and isinstance(ta, pl.Datetime)
                also = (y == I64_MIN) if minus else None
                return narrow(w, out, name, a, b, lo=TS_COUNT_MIN, hi=TS_COUNT_MAX, also=also)
            return narrow(w, out, name, a, b)
        if (
            name in ("divide", "modulus")
            and INTERVAL in (ta, tb)
            and {ta, tb} <= {INTERVAL, pl.Null}
        ):
            # The model's intervals are their microseconds, divided as integers.
            a, b = (Val(v.expr.to_physical(), pl.Int64, v.issues) for v in (a, b))
            ta = tb = pl.Int64
        if name in ("divide", "modulus", "power"):
            if unify(ta, tb, name) not in (pl.Int64, pl.Null):
                raise Unsupported(f"{name} of {ta} and {tb}")
            if name == "power":
                return ipow(a, b)
            # Native `//` and `%` floor; the generated table's templates
            # truncate (`Polars.idivTemplate`, `Polars.imodTemplate`). A zero
            # divisor gives NULL in Polars and `MIN / -1` wraps: the guards raise.
            x, y = a.expr.cast(pl.Int64), b.expr.cast(pl.Int64)
            by_zero = issue(shims.zero_divisor(x, y), DivisionByZero, f"{name} by zero")
            if name == "modulus":
                return Val(lowered("imod", x, y).cast(pl.Int64), pl.Int64, (*issues(a, b), by_zero))
            wraps = issue(shims.div_overflows(x, y), Overflow, "division leaves 64 bits")
            q = lowered("idiv", x, y).cast(pl.Int64)
            return Val(q, pl.Int64, (*issues(a, b), wraps, by_zero))
        strings = ("str_concat", "strpos", "starts_with", "ends_with", "like", "substring",
                   "btrim", "ltrim", "rtrim", "repeat", "levenshtein", "ilike")  # fmt: skip
        if name in strings:
            return self.string(name, a, b)
        if name in _PICKS:
            return self.pick(name, [a, b])
        if name in ("equal", "lt"):
            t = unify(ta, tb, name)
            if name == "lt" and t not in (*ORDERED, pl.Null):
                raise Unsupported(f"lt of {t}")
            ka, kb = ordered(relabel(a.expr, ta, t), t), ordered(relabel(b.expr, tb, t), t)
            return compare(name, a, b, ka, kb)
        raise Unsupported(f"unsupported function {name}/2 on {[ta, tb]}")

    def pick_leaves(self, name: str, arg_js: list) -> list:
        """The values of a chain of `name` calls, in order: `greatest(greatest(a,
        b), c)` is `[a, b, c]`."""
        out = []
        for j in arg_js:
            f = j.get("scalarFunction")
            if f is not None and self.function(f.get("functionReference")) == name:
                out += self.pick_leaves(name, [a["value"] for a in f.get("arguments", [])])
            else:
                out.append(j)
        return out

    def pick(self, name: str, vals: list[Val]) -> Val:
        """`GREATEST`/`LEAST` of `vals` as the pairwise `BinFn.greatest`/`least`
        computes it (`Value.pick`): skipping NULLs, by the order `lt` has (NaN
        above everything, as `ordered` keys it), the first of equal values;
        NULL if all are."""
        t = pl.Null
        for v in vals:
            t = unify(t, v.dtype, name)
        if t not in (*ORDERED, pl.Null) and not is_decimal(t):
            raise Unsupported(f"{name} of {t}")
        if t == pl.Null:
            return Val(pl.lit(None), t, issues(*vals))
        if t in (pl.String, pl.Boolean):
            # Strings by byte (code point) order and `FALSE < TRUE`, as `Value.ltB`: a fold
            # that skips NULL and keeps the first of equal values (`Value.pick`).
            better = (
                (lambda new, best: new > best)
                if name.startswith("greatest")
                else (lambda new, best: new < best)
            )
            out = vals[0].expr.cast(t)
            for v in vals[1:]:
                x, out = v.expr.cast(t), self.bind(out)
                out = (
                    pl.when(out.is_null()).then(x)
                    .when(x.is_null()).then(out)
                    .when(better(x, out)).then(x)
                    .otherwise(out)
                )  # fmt: skip
            return Val(out, t, issues(*vals))
        # The first extreme's index in the list of keys: `arg_max` and
        # `arg_min` skip NULLs and NaN, and give the first of equal values;
        # NaN is the greatest double here (polars-min-max-nan). One list, so
        # the expression grows with the arguments, not their square.
        keys = pl.concat_list([ordered(v.expr, t) for v in vals])
        idx = keys.list.arg_max() if name.startswith("greatest") else keys.list.arg_min()
        if t == pl.Float64:
            nans = keys.list.eval(pl.element().is_nan())
            first_nan = pl.when(nans.list.any()).then(nans.list.arg_max())
            if name.startswith("greatest"):
                idx = pl.coalesce(first_nan, idx)
            else:
                idx = pl.coalesce(idx, first_nan)
        # A plain `get`: `concat_list` raises before a chunk holds the 2³² elements that
        # `lowering.list_element` is for (polars-list-index).
        e = pl.concat_list([v.expr.cast(t) for v in vals]).list.get(idx, null_on_oob=True)
        return Val(e, t, issues(*vals))

    def string(self, name: str, a: Val, b: Val) -> Val:
        """The binary functions of `core/Sverify/Core/Text.lean`."""
        a = typed(a, pl.String)
        if name == "substring":
            return self.substring(a, b, None)
        if name == "repeat":
            b = typed(b)
            if a.dtype != pl.String or b.dtype != pl.Int64:
                raise Unsupported(f"repeat of {a.dtype} and {b.dtype}")
            # `Text.repeatFits`, with the count capped so that the product fits,
            # and a negative count as 0, which repeats to '' (#4359, U22).
            cap = REPEAT_MAX + 1
            n = pl.when(b.expr > cap).then(cap).when(b.expr < 0).then(0).otherwise(b.expr)
            big = issue(n * a.expr.str.len_bytes().cast(pl.Int64) > REPEAT_MAX, Overflow,
                        "repeat beyond 2^31 - 1 bytes")  # fmt: skip
            # `Text.repeatStr`, natively (polars-string-natives): '' where the
            # count is not positive, and where it does not fit (the row raises).
            # The empty string repeats to itself: no list of billions of copies.
            x = a.expr
            k = (
                pl.when(big.flag | (x.str.len_bytes() == 0))
                .then(0)
                .otherwise(n.clip(lower_bound=0))
            )
            out = pl.when(x.is_null() | b.expr.is_null()).then(None)
            return Val(out.otherwise(x.repeat_by(k).list.join("")), pl.String, (*issues(a, b), big))
        b = typed(b, pl.String)
        if unify(a.dtype, b.dtype, name) != pl.String:
            raise Unsupported(f"{name} of {a.dtype} and {b.dtype}")
        x, y, found = a.expr, b.expr, issues(a, b)
        if name == "str_concat":
            return Val(pl.concat_str([x, y]), pl.String, found)
        if name in ("starts_with", "ends_with"):
            e = x.str.starts_with(y) if name == "starts_with" else x.str.ends_with(y)
            return Val(e, pl.Boolean, found)
        if name == "strpos":
            # The generated table's template (`Polars.strposTemplate`, ruling 286).
            return Val(lowered("Substrait.BinFn.strpos", x, y), pl.Int64, found)
        if name == "levenshtein":
            raise Unsupported(
                "levenshtein on Polars: Polars has no levenshtein "
                "(polars-string-functions-missing); run it with engine='duckdb' or engine='spark'"
            )
        if name in ("like", "ilike"):
            # A literal pattern is `Exprs.like`'s. One per row would need its
            # regular expression built per row, its backslash escapes
            # included, which Polars's string expressions cannot do exactly
            # (#1270).
            raise Unsupported(
                f"{name.upper()} with a pattern that is not a literal on Polars; run it on "
                "DuckDB or Spark"
            )
        # Trimming: Polars strips whitespace for a NULL set, Lean gives NULL.
        strip = {"btrim": x.str.strip_chars, "ltrim": x.str.strip_chars_start,
                 "rtrim": x.str.strip_chars_end}[name]  # fmt: skip
        return Val(pl.when(y.is_not_null()).then(strip(y)), pl.String, found)

    def like(self, name: str, a: Val, p: str | None) -> Val:
        """`LIKE`, `ILIKE` with a literal pattern: its regular expression is
        written once here (`like_regex`) and Polars matches it."""
        a = typed(a, pl.String)
        if a.dtype != pl.String:
            raise Unsupported(f"{name} of {a.dtype}")
        if p is None:
            return Val(pl.lit(None, pl.Boolean), pl.Boolean, a.issues)
        regex = like_regex(p, fold=name == "ilike")
        out = Val(a.expr.str.contains(regex), pl.Boolean, a.issues)
        if name == "like":
            return out
        # Unicode case folding, which engines do with their own tables: ASCII text
        # and pattern only (the writers' `ascii_only` of the text and the pattern).
        x = a.expr if p.isascii() else a.expr + pl.lit(p)
        return ascii_only(out, x, "ILIKE")

    @staticmethod
    def round_even(a: Val) -> Val:
        """`ROUND(x, 0)` with `rounding: TIE_TO_EVEN` (`UnFn.froundEven`, D55):
        Polars's own `round(0, mode=…)` with the mode `Polars.asks` states, halves to
        even (polars-round). NaN and `±∞` stay."""
        a = typed(a, pl.Float64)
        if a.dtype != pl.Float64:
            raise Unsupported(f"round of {a.dtype}")
        return Val(lowering.native("Substrait.UnFn.froundEven", a.expr), pl.Float64, a.issues)

    @staticmethod
    def round_to(a: Val, digits: dict) -> Val:
        """`ROUND(x, d)`, `FloatCode.roundTo` (DuckDB 2.0's, #335), as the
        generated lowering's partial entry writes it (`Polars.froundToEntry`,
        `lowering.round_to`): Polars's own `round(d, mode=…)`, which
        `Profile.polars` states is the portable profile's for `0 ≤ d ≤ 22`
        (polars-round). Any other `d` is refused (polars-round-digits)."""
        if "literal" not in digits or literal(digits["literal"])[1] != pl.Int64:
            raise Unsupported("ROUND digits must be an integer literal")
        a = typed(a, pl.Float64)
        if a.dtype != pl.Float64:
            raise Unsupported(f"round of {a.dtype}")
        # Imported here: `sverify.sql` loads the engines, this one among them.
        from sverify.sql.lowering import round_digits

        d = int(literal(digits["literal"])[0])
        out = lowering.round_to(a.expr, d)
        if out is None:
            raise Unsupported(
                f"ROUND to {d} digits on Polars: the generated lowering covers 0 to "
                f"{round_digits('polars')} digits (polars-round-digits); run it on DuckDB or Spark"
            )
        return Val(out, pl.Float64, a.issues)


def type_of(t: dict) -> DType:
    """The engine dtype for a declared column type."""
    match _plan_read.type_kind(t):
        case "int", _:
            return pl.Int64
        case "float", _:
            return pl.Float64
        case "str", _:
            return pl.String
        case "bool", _:
            return pl.Boolean
        case "time", 9:
            return NS
        case "time", _:
            return US
        case "instant", _:
            return INSTANT
        case "date", _:
            return pl.Date
        case "tod", _:
            return pl.Time
        case "interval", _:
            return INTERVAL
        case "decimal", (p, s):
            return decimal_type(p, s)
        case "list", elem:
            return pl.List(type_of(elem or {}))
        case "struct", fields:
            return struct_type([type_of(f) for f in fields])
    raise Unsupported(f"unsupported column type {json.dumps(t)}")


def physical_type(t: Any) -> DType:
    """The dtype of the Polars expression of a `Val` of type `t`: an untyped NULL in a list or
    a struct is held as an `i64`, and one of its own as it is."""
    if isinstance(t, pl.List):
        return pl.List(materialize(t.inner))
    if isinstance(t, pl.Struct):
        return pl.Struct([pl.Field(f.name, materialize(f.dtype)) for f in t.fields])
    return t


def materialize(t: Any) -> DType:
    """Untyped NULL columns are `i64`, like the writer's placeholder types."""
    return pl.Int64 if t == pl.Null else physical_type(t)
