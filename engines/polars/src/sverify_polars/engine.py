"""Polars as a Substrait consumer, for the plans Lean writes.

Internal except `RuntimeIssue`, the error a run raises where a check fires:
the rest is not part of sverify's public API (`docs/stability.md`) and may
change in any release.

`to_lazy` translates a Substrait JSON plan into a Polars `LazyFrame`. It reads
the form `substrait-check` writes (`Write.writePlan`: `--write` and the delta
plans of `--delta`), which holds only constructs the Lean `Rel` model has, so
the plan Polars runs is the `Rel` Lean checked (`engine.written_plan` turns
any plan the checker accepts into that form). Anything outside it raises
`Unsupported`; nothing falls back to a Polars default.

Semantics are pinned to `Rel.eval` rather than left to Polars:

* Filters and join conditions keep a row only when the condition is TRUE
  (`Value.isTrue`); `and`/`or` are Polars's `&` and `|`, which are Kleene's
  (`and3`/`or3`).
* Rows come out in `Rel.eval`'s list order: joins are left-major (each left
  row with its matches in right order, a left join's unmatched row in its
  place), unions concatenate and windows emit rows in their sort order.
  `FetchRel` then takes the same rows as Lean.
* Doubles have one zero and one NaN as identity, as the float codes of
  `core/Sverify/Core/Float.lean` do: `-inf < … < 0.0 < … < inf < NaN`, `-0.0` is
  `0.0` and NaN equals itself. Comparisons, join keys, window partitions and
  sort keys use a key with that order (`_float_key`: the one zero and the
  one positive NaN, which Polars orders and compares that way). Values stay
  raw (D31, #1461): a read and a scalar result keep `-0.0`, so `cot(-0.0)` is
  `-inf`. A double `SUM` or `AVG` of zeros, and a `+`, `-` or power of zeros,
  gives Polars's zero, a member of the class (D47 rule 1, as amended): its
  order of additions, literal kernels and morsels pick it (polars-zero-add,
  polars-sum-negative-zero, polars-zero-sign-streaming). The exact level
  names such a `SUM` or `AVG` open until a tie-down fixes it (ruling 411).
* Integers are unbounded in Lean. Columns are widened to `Int64` on read.
  `+`, `-` and `*` of `Int64` run natively, and a guard on 128 bits raises
  `IntegerOverflow` where Polars would wrap. Division and remainder truncate
  toward zero (`Int.tdiv`, `Int.tmod`; Polars floors).
* Where Polars's native value differs from the reference's on inputs the
  reference does not raise on, a shim of `sverify_polars.shims` gives the
  reference's (#444): truncating division, `ROUND`'s halves, an empty `SUM`,
  the integer `AVG`, one zero, each sort key's NULL placement and stable
  ties. `SUM` and `AVG` of a group run as Polars's own aggregations, with
  those shims; Polars adds doubles in its own order (`sum_order`:
  `SEQUENTIAL` or `ANY`, polars-sum-float-streaming), within the plan's bound
  of the reference's correctly rounded sum (D25).
* Runtime errors are the `Issue`s of `analysis/Sverify/Analysis/Safety.lean`, which a
  checked plan is proved free of. Each expression carries a per-row flag for
  each issue, masked by `CASE` as `Expr.issues` masks it (both sides of
  `AND`/`OR` count), and the operator raises the matching `RuntimeIssue` if it
  hits on a row it evaluates: a filter on its input, a project on every
  expression and row, a join's residual condition on the key matches.
* Sorts (`SortRel`, and the sort of a window) are stable and place NULLs as
  each key says; window partitions group NULLs together, as `samePart` does,
  and `DISTINCT` keeps the first of equal rows (`dedup`), NULLs equal.
* Strings are sequences of Unicode scalar values (`core/Sverify/Core/Text.lean`):
  positions and lengths count characters, not bytes. `UPPER`, `LOWER` and
  regular expressions are black boxes in Lean; Polars computes them with
  Rust's `str::to_uppercase` and the `regex` crate.
* `date_part` and `date_trunc` follow `core/Sverify/Core/Time.lean`: sub-day
  parts and truncations are integer arithmetic on the microseconds, calendar
  ones go through Polars' calendar, and the calendar functions raise outside
  the reference's timestamps, 0001-01-01 to 9999-12-31 (D32).
"""

from __future__ import annotations

import contextlib
import functools
import itertools
import json
import math
import re
import threading
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
from typing import Any, Literal

import pyarrow as pa

from sverify import _case_tables, _decimals, _plan_read, _support
from sverify._lean_tables import export, issue_name
from sverify._plan_read import REPEAT_MAX, US_PER_DAY, unicode_classes
from sverify.engines import UnsupportedError as _Unsupported
from sverify.engines.plan import (
    avg_digits,
    function_names,
    mod_digits,
    quantile_fraction,
    sum_digits,
)
from sverify.profiles import DECIMAL_MOD_38

try:
    import polars as pl
except ImportError as e:
    raise ImportError("the Polars engine needs polars: pip install 'sverify[polars]'") from e

from sverify_polars import lowering, shims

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
        if "engine=" not in message:
            message = f"{message}; {DUCKDB_ONLY}"
        super().__init__(message)


class RuntimeIssue(ArithmeticError):
    """A runtime error happened on a row the operator evaluates: one of the
    `Issue`s of `analysis/Sverify/Analysis/Safety.lean`, which a checked plan is proved
    free of. `issue` is its `Issue.name`, which `guards` selects by."""

    issue = "raised by a guard"


def fired_check(error: BaseException) -> str | None:
    """The check a `RuntimeIssue` names (`ProfilePlugin.fired_check`)."""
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
    a class, `ILIKE`. Polars gives a value where the reference raises."""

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
    #575): an error of the reference, which verification rules out by an
    inferred precondition (`Report.assumed`) that the job checks on the data.
    Checked with or without guards, as a `SUM`'s overflow is."""

    issue = issue_name("infinite")


class InfiniteAggregate(InfiniteResult):
    """The same for a `SUM` or `AVG` (`Measure.makesInf`): under
    `semantics="duckdb"` (`finite="aggregates"`) the check stays while the
    operations' own are dropped, since DuckDB's running sum can overflow where
    the exact one does not (#2057)."""

    issue = "aggregate overflow to infinity"


class SubnormalDivisor(RuntimeIssue):
    """A double divided by a subnormal: the translation's precondition for
    Polars's division, which goes through the divisor's reciprocal (PL-3,
    polars-double-scalar-divisor) and is within 2 ulps of IEEE's otherwise;
    the reciprocal of a subnormal overflows."""

    issue = "subnormal divisor"


class VarianceNaN(RuntimeIssue):
    """A variance or deviation of finite values that Polars computes as NaN:
    its algorithm overflows on the way (`[1e308] * 100000` ungrouped, streaming).
    The reference gives a value (D30) and no NaN without a NaN or an infinity
    in the inputs, so this is the engine's limit (D16: sound, incomplete),
    as `SubnormalDivisor` is for division. Checked with or without guards."""

    issue = "variance computed as NaN"


#: The issues `guards=True` checks: every one, Lean's (`Issue.name`) and Polars's own.
ALL_GUARDS = frozenset(i["name"] for i in export("issues")) | {
    "aggregate overflow to infinity",
    "subnormal divisor",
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
        "subnormal divisor",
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
    what they meet."""
    match _plan_read.type_kind(t):
        case "int", _:
            return pl.Null
        case "list", elem:
            return pl.List(materialize(null_type(elem or {"i64": {}})))
        case "struct", fields:
            return struct_type([materialize(null_type(f)) for f in fields])
    return type_of(t)


def struct_type(fields: list[DType]) -> DType:
    """A struct of these field dtypes. The model's structs are positional:
    a struct the plan builds names its fields `f0`, `f1`, …; a table's
    struct keeps the names its read declares (`named_type`)."""
    return pl.Struct([pl.Field(f"f{i}", t) for i, t in enumerate(fields)])


def positional_type(t: Any) -> DType:
    """`t` with every struct's fields named `f0`, `f1`, …, nested ones too:
    its shape, which is all the model sees of a struct."""
    if isinstance(t, pl.Struct):
        return struct_type([positional_type(f.dtype) for f in t.fields])
    if isinstance(t, pl.List):
        return pl.List(positional_type(t.inner))
    return t


def nested(t: Any) -> bool:
    """Whether `t` is a list or a struct: a type the model orders by
    `list_null_order` (`Epsilon.mayListKind`)."""
    return isinstance(t, pl.List | pl.Struct)


def relabel(e: pl.Expr, have: Any, want: Any) -> pl.Expr:
    """`e` of type `have` with the field names of `want`, a type of the same
    shape (`positional_type`). Polars casts a struct by field name, nulling
    the fields it does not find, so structs are renamed, never cast."""
    if have == want or have == pl.Null:
        return e
    if isinstance(have, pl.Struct) and isinstance(want, pl.Struct):
        hs, ws = have.fields, want.fields
        if all(h.dtype == w.dtype for h, w in zip(hs, ws, strict=True)):
            return e.struct.rename_fields([w.name for w in ws])
        fields = [
            relabel(e.struct.field(h.name), h.dtype, w.dtype).alias(w.name)
            for h, w in zip(hs, ws, strict=True)
        ]
        return pl.when(e.is_null()).then(None).otherwise(pl.struct(fields))
    if isinstance(have, pl.List) and isinstance(want, pl.List):
        return e.list.eval(relabel(pl.element(), have.inner, want.inner))
    return e


def literal(lit: dict) -> tuple[Any, DType]:
    """A literal as a Python value and its dtype."""
    kind, v = _plan_read.literal(lit, Unsupported)
    match kind:
        case "bool":
            return v, pl.Boolean
        case "int":
            # A virtual table's narrow column (Lean writes its rows typed).
            key, i = v
            return _int(i), {"i8": pl.Int8, "i16": pl.Int16, "i32": pl.Int32}.get(key, pl.Int64)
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
        case "date":
            return _int(v), pl.Date
        case "interval" if v[0] == 0:
            return _int(v[1]), INTERVAL
        case "tod":
            return _int(v), pl.Time
        case "emptyList":
            return [], pl.List(materialize(null_type(v)))
        case "struct":
            fields = [literal(e) for e in v]
            dtype = struct_type([materialize(t) for _, t in fields])
            return {f"f{i}": f for i, (f, _) in enumerate(fields)}, dtype
        case "list":
            elems = [literal(e) for e in v]
            t: DType = pl.Null
            for _, et in elems:
                t = unify(t, et, "list literal")
            return [e for e, _ in elems], pl.List(materialize(t))
    raise Unsupported(f"unsupported literal {json.dumps(lit)}")


def lit_expr(value: Any, dtype: DType) -> pl.Expr:
    if value is not None and dtype == pl.Time:
        # Polars' times are nanoseconds.
        return pl.lit(value * 1000, pl.Int64).cast(pl.Time)
    if value is not None and dtype in (US, INTERVAL, pl.Date):
        # Temporal literals are given as their integer encoding.
        return pl.lit(value, pl.Int64 if dtype != pl.Date else pl.Int32).cast(dtype)
    return pl.lit(value, dtype)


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


def issues(*vals: Val) -> tuple[Issue, ...]:
    return tuple(i for v in vals for i in v.issues)


def null_everywhere(v: Val) -> bool:
    """Is `v` NULL on every row: an untyped NULL, or a NULL literal?"""
    return v.dtype == pl.Null or v.expr.meta.eq(pl.lit(None, v.dtype))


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


def unify(a: DType, b: DType, what: str) -> DType:
    if a == pl.Null:
        return b
    if b == pl.Null or a == b:
        return a
    if positional_type(a) == positional_type(b):
        # Structs of one shape: a table's field names win over `f0`, `f1`, ….
        return b if a == positional_type(a) else a
    if is_decimal(a) and is_decimal(b) and a.scale == b.scale:  # pyrefly: ignore
        # One scale: the larger precision holds both (`Parse.decimalPassThrough`).
        return decimal_type(max(a.precision, b.precision), a.scale)  # pyrefly: ignore
    raise Unsupported(f"{what} of {a} and {b}")


def wide(v: Val) -> pl.Expr:
    """The physical value (microseconds for times and intervals) in 128 bits."""
    return v.expr.to_physical().cast(pl.Int128)


def narrow(w: pl.Expr, out: DType, what: str, *vals: Val, kind=None) -> Val:
    """A 128-bit result back in 64 bits. Leaving them is an issue: an error
    for `MIN / -1` (`kind`), and `IntegerOverflow` otherwise
    (the model's integers are unbounded, so wrapping would be wrong)."""
    outside = (w < I64_MIN) | (w > I64_MAX)
    return Val(
        pl.when(outside).then(None).otherwise(w).cast(pl.Int64).cast(out),
        out,
        (*issues(*vals), issue(outside, kind or IntegerOverflow, f"{what} leaves 64 bits")),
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
    return fit_decimal(u, p, s, "multiply", a, b, bad=pl.any_horizontal(raised))


def decimal_div(a: Val, b: Val, p: int, s: int) -> Val:
    """`a / b`, a decimal of scale `s₁` by an integer, at scale `s ≥ s₁`, half
    away from zero (`BinFn.ddiv`, `roundDivInt?`); NULL for `b = 0`."""
    s1 = decimal_of(a.dtype, "sverify_decimal_div")[1]
    if s - s1 > 18:
        raise Unsupported("sverify_decimal_div by more than 18 decimal places is not supported")
    x, n = unscaled(a), b.expr.cast(pl.Int128)
    u, bad = shims.decimal_div_half_away(x, n, s - s1)
    out = fit_decimal(u, p, s, "sverify_decimal_div", a, b, bad=bad.fill_null(False) & (n != 0))
    return Val(pl.when(n == 0).then(None).otherwise(out.expr), out.dtype, out.issues)


def decimal_mod(a: Val, b: Val, p: int, s: int, floor: bool = False) -> Val:
    """`a % b` of decimals at scale `s` (`BinFn.dmod`, D62): the remainder with
    the dividend's sign, on the unscaled values at that scale. Polars's `%`
    takes the divisor's (polars-decimal-modulus, polars-int128-remainder): the
    generated table's template (`Polars.dmodTemplate`), or Polars's own with `floor`
    (`division_type` FLOOR, `Profile.polars`). The types bound both operands to 38 digits at scale
    `s` (`mod_digits`), so they fit 128 bits. Polars raises for a zero
    divisor, which the issue raises as the reference does, for a dividend
    that is not NULL (`shims.zero_divisor`): `NULL % 0` is NULL."""
    (_, s1), (_, s2) = decimal_of(a.dtype, "modulus"), decimal_of(b.dtype, "modulus")
    x, y = unscaled(a) * i128(10 ** (s - s1)), unscaled(b) * i128(10 ** (s - s2))
    zero = y == 0
    safe = pl.when(zero).then(i128(1)).otherwise(y)
    u = x % safe if floor else lowered("dmod", x, safe)
    out = fit_decimal(u, p, s, "modulus", a, b)
    by_zero = issue(shims.zero_divisor(x, y), DivisionByZero, "modulus by zero")
    return Val(out.expr, out.dtype, (*out.issues, by_zero))


#: The smallest normal double, 2⁻¹⁰²².
MIN_NORMAL = 2.0**-1022


def fdiv(x: pl.Expr, y: pl.Expr) -> pl.Expr:
    """Division of doubles, Polars's own. Where the divisor is a constant
    (a literal, or a column made from one), Polars multiplies by its
    reciprocal (PL-3, polars-double-scalar-divisor): `49.0 / 49.0` is
    `0.9999999999999999`. The reference's division is `approx` there, within
    2 ulps per division, given a divisor that is not subnormal
    (`subnormal_divisor`, checked on the data)."""
    return x / y


def subnormal_divisor(y: pl.Expr) -> pl.Expr:
    """Is `y` a subnormal double (not zero), whose reciprocal overflows?"""
    return (y != 0.0) & (y.abs() < MIN_NORMAL)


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
#: (`Epsilon.opExtra`), tested, not proved (#1270).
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
    """The reference's replacement `r` (`Text.rewriteOk`: `\\0` … `\\9` name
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

#: The reference's timestamps, 0001-01-01 00:00:00 to 9999-12-31
#: 23:59:59.999999 (`Time.tsMin`, `Time.tsMax`, D32), in microseconds.
TS_MIN, TS_MAX = -62135596800000000, 253402300799999999
OUTSIDE_TS = "outside the reference's timestamps (0001-01-01 to 9999-12-31)"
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
    """`Time.datePart`, an error (`Overflow`) outside the reference's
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
    outside the reference's timestamps an error (`Overflow`); to a day or less,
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


#: The reference's dates, 0001-01-01 to 9999-12-31 (`Time.dayMin`, #251).
DAY_MIN, DAY_MAX = -719162, 2932896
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
    message = f"{what} outside the reference's dates (0001-01-01 to 9999-12-31)"
    return Val(value, pl.Date, (*issues(v, *vals), issue(bad, Overflow, message)))


def day_part(part: str, v: Val) -> Val:
    """`UnFn.dayPart`: the part of the date's midnight, an error (`Overflow`)
    outside the reference's dates."""
    x = _days(v)
    bad = (x < DAY_MIN) | (x > DAY_MAX)
    ts = (pl.when(bad).then(None).otherwise(x) * US_PER_DAY).cast(US)
    part_of = date_part(part, Val(ts, US, ()))
    message = f"date_part {part!r} outside the reference's dates (0001-01-01 to 9999-12-31)"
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
    reference's timestamps (D32)."""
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
    ):
        self.functions, self.dtypes, self.param = functions, dtypes, param
        self.binds = binds

    def bind(self, e: pl.Expr) -> pl.Expr:
        """`e` as a column of its own, for a template that reads an operand several
        times: it then reads the column, not a copy of the operand's expression, so
        nested products stay linear in size where they would grow with each level
        and outgrow Polars's plan formatter (#2801, PL-20). A column or a literal
        stays, and so does every `e` of a translator without `binds`. An operand
        already bound reads its column: a measure and the `COUNT` beside it
        (`Rel.aggShims`) read one argument, and its issues are then one flag."""
        if self.binds is None or e.meta.is_column() or e.meta.is_literal():
            return e
        for name, bound in self.binds:
            if bound.meta.eq(e):
                return pl.col(name)
        name = f"__sv_b{next(_BIND_IDS)}"
        self.binds.append((name, e))
        return pl.col(name)

    def function(self, ref: Any) -> str:
        anchor = int(ref or 0)
        if anchor not in self.functions:
            raise Unsupported(f"function reference {anchor} is not declared in extensions")
        name = self.functions[anchor].split(":")[0]
        # sverify's own remainder of doubles (#256) is `modulus` on doubles.
        return "modulus" if name == "sverify_fmod" else name

    def field(self, j: dict) -> int:
        if "child" in j["directReference"]["structField"]:
            raise Unsupported("nested field references are not supported here")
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
                return self.round_even(self(arg_js[0]))
            if name in ("divide", "modulus") and len(arg_js) == 2 and _floors(f):
                return self.floor_divide(name, self(arg_js[0]), self(arg_js[1]))
            if name == "sverify_raise" and len(arg_js) == 2:
                return self.raise_guard(arg_js)
            if name in ("any_match", "all_match", "transform", "filter"):
                return self.higher_order(name, arg_js)
            if name in _PICKS:
                # A chain of `BinFn.greatest`/`least`, as one pick over its
                # values: nested `when`s would each read the whole chain.
                return self.pick(name, [self(v) for v in self.pick_leaves(name, arg_js)])
            if name == "sverify_approx" and len(arg_js) == 2:
                # D52: a source mark for the checker; the plan's own value runs.
                return self(arg_js[0])
            if name == "round" and len(arg_js) == 2:
                return self.round_to(self(arg_js[0]), arg_js[1])
            if name == "array_length" and len(arg_js) == 1:
                return self.regex_match(arg_js[0])
            if name in ("regexp_extract", "regexp_replace") and len(arg_js) >= 2:
                return self.regex_rewrite(name, arg_js)
            if name == "replace" and len(arg_js) == 3:
                # `Text.replace` is Python's `str.replace`, except that an empty
                # pattern matches nowhere (D44).
                s_, p_, r_ = (self(a) for a in arg_js)
                if any(v.dtype not in (pl.String, pl.Null) for v in (s_, p_, r_)):
                    raise Unsupported(f"replace of {[s_.dtype, p_.dtype, r_.dtype]}")
                if "literal" in arg_js[1]:
                    # Polars's literal `replace_all` matches as `str.replace`
                    # does, except for the empty pattern (at every character
                    # boundary, polars-string-natives), which the plan folds to
                    # the string: a constant fold, not a shim of an engine value.
                    p = literal(arg_js[1]["literal"])[0]
                    x, r = s_.expr, r_.expr
                    out = pl.when(x.is_null() | r.is_null() | pl.lit(p is None)).then(None)
                    if p is not None:
                        out = out.otherwise(
                            x if p == "" else x.str.replace_all(pl.lit(p), r, literal=True)
                        )
                else:
                    raise Unsupported(
                        "replace with a pattern that is not a literal on Polars: Polars "
                        "refuses a pattern per row (polars-string-natives); run it on DuckDB "
                        "or Spark"
                    )
                return Val(out, pl.String, issues(s_, p_, r_))
            if name in ("like", "ilike") and len(arg_js) == 2 and "literal" in arg_js[1]:
                return self.like(name, self(arg_js[0]), literal(arg_js[1]["literal"])[0])

            if name in ("date_part", "date_trunc") and len(arg_js) == 2:
                which, ts = self.constant(arg_js[0], f"{name}'s unit"), self(arg_js[1])
                if not isinstance(which, str) or ts.dtype not in (US, pl.Date, pl.Time):
                    raise Unsupported(f"{name} of {ts.dtype} by {which!r}")
                if ts.dtype == pl.Time and name == "date_part":
                    return date_part(which.lower(), ts)
                if ts.dtype == pl.Time:
                    return time_trunc(which.lower(), ts)
                if ts.dtype == pl.Date:
                    if name == "date_part":
                        return day_part(which.lower(), ts)
                    x = _days(ts)
                    safe = pl.when((x >= DAY_MIN) & (x <= DAY_MAX)).then(x)
                    t = trunc_days(which.lower(), safe)
                    return date_range(ts, t, DAY_MIN, DAY_MAX, f"date_trunc to a {which}")
                return (date_part if name == "date_part" else date_trunc)(which.lower(), ts)
            if name == "add" and len(arg_js) == 2:
                months = self.months(arg_js[1])
                if months is not None:
                    return add_months(months, self(arg_js[0]))
            if name == "date_bin" and len(arg_js) == 3:
                # `Time.bucket`, raising outside the reference's timestamps.
                iv, ts = self(arg_js[0]), self(arg_js[1])
                k, origin = self.constant(arg_js[0], "a bin"), self.constant(arg_js[2], "an origin")
                if iv.dtype != INTERVAL or ts.dtype != US or not isinstance(origin, int) or k <= 0:
                    raise Unsupported(f"date_bin of {ts.dtype} by {k!r} from {origin!r}")
                us = wide(ts)
                r = us - (us - origin) % k
                bad = (us < TS_MIN) | (us > TS_MAX) | (r < TS_MIN) | (r > TS_MAX)
                value = pl.when(bad).then(None).otherwise(r).cast(pl.Int64).cast(US)
                found = issue(bad, Overflow, f"date_bin {OUTSIDE_TS}")
                return Val(value, US, (*ts.issues, found))
            if name == "strftime" and len(arg_js) == 2:
                ts, fmt = self(arg_js[0]), self.constant(arg_js[1], "a strftime format")
                if ts.dtype != US or not isinstance(fmt, str):
                    raise Unsupported(f"strftime of {ts.dtype} by {fmt!r}")
                return strftime(fmt, ts)
            if name == "date_diff" and len(arg_js) == 2:
                a, b = self(arg_js[0]), self(arg_js[1])
                if a.dtype != pl.Date or b.dtype not in (pl.Date, pl.Null):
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
                return self.substring(self(arg_js[0]), self(arg_js[1]), n, wrap)
            if name == "list_prepend" and len(arg_js) == 2:
                return self.list_constructor(f)
            args = [self(a) for a in arg_js]
            if any(is_decimal(v.dtype) for v in args):
                return self.decimal_call(name, args, f.get("outputType"))
            return self.call(name, args)
        raise Unsupported(f"unsupported expression {json.dumps(j)[:80]}")

    def list_constructor(self, f: dict) -> Val:
        """`[a, b, …]` of computed values, which the producer writes as
        `list_prepend(a, list_prepend(b, … []))` (#1955): a chain of
        `list_prepend` ending in an empty list literal, so no list in it is NULL
        (ruling 372). Polars's own `concat_list` of the elements (polars-list-constructor).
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
        elem = materialize(elem)
        parts = [v.expr.cast(elem) if v.dtype != elem else v.expr for v in items]
        return Val(pl.concat_list(parts), pl.List(elem), issues(*items))

    def decimal_call(self, name: str, args: list[Val], out_ty: dict | None) -> Val:
        """A call with a `DECIMAL` argument (#27), as `Parse.decimalCall` reads
        it: the result type from the operands', or the declared precision."""
        tys = [decimal_of(v.dtype, name) for v in args]
        declared = _plan_read.type_kind(out_ty) if isinstance(out_ty, dict) else None
        dp, ds = declared[1] if declared and declared[0] == "decimal" else (None, None)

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
            case "modulus", [a, b], [d1, d2]:
                if (t := mod_digits(d1, d2)) is None:
                    raise Unsupported(DECIMAL_MOD_38)
                return decimal_mod(a, b, dp if dp is not None else t[0], scale(t[1]))
            case (("negate" | "subtract"), [a], _):
                return Val(-a.expr, a.dtype, a.issues)
            case "abs", [a], _:
                return Val(a.expr.abs(), a.dtype, a.issues)
            case "sverify_decimal_div", [a, b], [(_, s1), (_, 0)] if b.dtype in (pl.Int64, pl.Null):
                if dp is None or ds is None or ds < s1:
                    raise Unsupported("sverify_decimal_div needs a DECIMAL type of a larger scale")
                return decimal_div(a, b, dp, ds)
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
        s, p = self(args[0]), self.constant(args[1], "a regular expression")
        if s.dtype not in (pl.String, pl.Null) or not isinstance(p, str):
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
        reference's is `''`: no match, a group that took no part, or no such
        group. Its replacement names groups `${1}` where the reference's names
        them `\\1`."""
        s, p, _, bad = self.regex_args(name, arg_js, pl.String)
        if bad is not None:
            return bad
        rest = [self.constant(a, f"{name}'s argument") for a in arg_js[2:]]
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
        if s.dtype not in (pl.String, pl.Null) or a.dtype not in (pl.Int64, pl.Null):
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
        v = self(c["input"])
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
            message = "CAST to TIMESTAMP outside the reference's dates (0001-01-01 to 9999-12-31)"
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
        integer half away from zero; NaN and ±∞ fail (`badCast`). Polars rounds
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
        # Past 2¹²⁷ it has more than 38 digits; the cast to `Int128` would fail.
        big = r.abs() >= 2.0**127
        u = pl.when(big).then(0.0).otherwise(r).cast(pl.Int128)
        out = fit_decimal(u, p, s, f"CAST to DECIMAL({p}, {s})", v, bad=big & ~fails)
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
            out = Val(
                value.cast(dtype) if is_decimal(dtype) else value,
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
        `CASE` restricts it to the rows that take its branch. Only the integer
        `%` guard is listed (`ProfilePlugin.guards`, #2058)."""
        dep = self(arg_js[0])
        msg = arg_js[1].get("literal", {}).get("string", "")
        # A NULL of no type: the `CASE` around it takes its other branch's.
        return Val(
            pl.lit(None),
            pl.Null,
            (*dep.issues, Issue(pl.lit(True), RuntimeIssue, msg)),
        )

    def floor_divide(self, name: str, a: Val, b: Val) -> Val:
        """Integer `//` or `%` with `division_type` = `FLOOR`: Polars's own,
        with no shim (`Profile.polars`, `engines/polars/Sverify/Polars/Profile.lean`).
        A zero divisor and `MIN // -1` raise, as under `Profile.polars`; the
        guards check them."""
        if name == "modulus" and (is_decimal(a.dtype) or is_decimal(b.dtype)):
            d1, d2 = decimal_of(a.dtype, name), decimal_of(b.dtype, name)
            if (t := mod_digits(d1, d2)) is None:
                raise Unsupported(DECIMAL_MOD_38)
            return decimal_mod(a, b, *t, floor=True)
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
        element = Val(pl.element(), self.param)
        child = sf.get("child")
        return element if child is None else self.segments(element, child)

    def higher_order(self, name: str, arg_js: list) -> Val:
        """`HoFn.apply`: `any_match`, `all_match` (Kleene OR and AND of the
        predicate over the elements), `transform` and `filter`, with the
        lambda's body run on each element (`list.eval`)."""
        if len(arg_js) != 2 or "lambda" not in arg_js[1]:
            raise Unsupported(f"{name} takes a list and a lambda")
        lst = self(arg_js[0])
        if not isinstance(lst.dtype, pl.List):
            raise Unsupported(f"{name} of a value of type {lst.dtype}")
        inner: Any = lst.dtype.inner
        body = Exprs(self.functions, [], param=inner)(arg_js[1]["lambda"]["body"])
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
            out = Val(base.expr.list.get(off, null_on_oob=True), inner, base.issues)
        else:
            raise Unsupported(f"unsupported reference segment {json.dumps(seg)}")
        child = seg.get("structField", seg.get("listElement", {})).get("child")
        return self.segments(out, child) if child is not None else out

    def unary(self, name: str, a: Val) -> Val:
        e, t = a.expr, a.dtype
        if name == "cardinality" and isinstance(t, pl.List):
            return Val(e.list.len().cast(pl.Int64), pl.Int64, a.issues)
        if name == "not" and t in (pl.Boolean, pl.Null):
            return Val(~e, pl.Boolean, a.issues)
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
            if name == "upper":
                return case_only(Val(e.str.to_uppercase(), pl.String, a.issues), e, "upper")
            if name == "lower":
                return case_only(Val(e.str.to_lowercase(), pl.String, a.issues), e, "lower")
            if name == "character_length":
                return Val(e.str.len_chars().cast(pl.Int64), pl.Int64, a.issues)
            if name == "reverse":
                return ascii_only(Val(reverse_chars(e), pl.String, a.issues), e, "reverse")
            if name == "ascii":
                return ascii_only(Val(first_code_point(e), pl.Int64, a.issues), e, "ascii")
        if t == pl.Float64:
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
                # The reference's `if x < 0 then -x else x`: `abs(-0.0)` is `-0.0`, as it is
                # in the written SQL (Polars's own `abs` gives `+0.0`).
                return Val(pl.when(e < 0.0).then(-e).otherwise(e), t, a.issues)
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
            bad = x.is_not_null() & y.is_not_null() & ((x <= 0.0) | (y <= 0.0) | (y == 1.0))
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
            x, y = a.expr, b.expr
            if name == "modulus":
                # The reference's `%` of doubles is C's `fmod`, exact and with the
                # dividend's sign; Polars's floors, is NaN for a finite `x % ±inf`
                # (polars-double-modulus) and goes through the reciprocal of a
                # literal divisor (polars-scalar-divisor): no exact native form
                # (#1270).
                raise Unsupported(
                    "% of doubles on Polars: Polars's % floors (polars-double-modulus), "
                    "where the reference's truncates as C's fmod; run it on DuckDB or Spark"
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
            tiny = (
                (issue(x.is_not_null() & subnormal_divisor(y), SubnormalDivisor,
                       "divide by a subnormal double"),)
                if name == "divide" else ()
            )  # fmt: skip
            if name != "divide":
                return Val(ops[name], pl.Float64, (*issues(a, b), nan, *inf))
            # `on_division_by_zero` = ERROR (`BinFn.issue`), for `fdiv`;
            # `NULL / 0.0` is NULL.
            zero = issue(x.is_not_null() & y.eq(0.0), DivisionByZero, f"{name} by zero")
            return Val(ops[name], pl.Float64, (*issues(a, b), zero, *tiny, nan, *inf))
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
                x = v.expr.cast(t)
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
        e = pl.concat_list([v.expr.cast(t) for v in vals]).list.get(idx, null_on_oob=True)
        return Val(e, t, issues(*vals))

    def string(self, name: str, a: Val, b: Val) -> Val:
        """The binary functions of `core/Sverify/Core/Text.lean`."""
        if name == "substring":
            return self.substring(a, b, None)
        if name == "repeat":
            if a.dtype not in (pl.String, pl.Null) or b.dtype not in (pl.Int64, pl.Null):
                raise Unsupported(f"repeat of {a.dtype} and {b.dtype}")
            # `Text.repeatFits`, with the count capped so that the product fits.
            cap = REPEAT_MAX + 1
            n = pl.when(b.expr > cap).then(cap).otherwise(b.expr)
            big = issue(n * a.expr.str.len_bytes().cast(pl.Int64) > REPEAT_MAX, Overflow,
                        "repeat beyond 2^31 - 1 bytes")  # fmt: skip
            # `Text.repeatStr`, natively (polars-string-natives): '' where the
            # count is not positive, and where it does not fit (the row raises).
            k = pl.when(big.flag).then(0).otherwise(n.clip(lower_bound=0))
            x = a.expr
            out = pl.when(x.is_null() | b.expr.is_null()).then(None)
            return Val(out.otherwise(x.repeat_by(k).list.join("")), pl.String, (*issues(a, b), big))
        if unify(a.dtype, b.dtype, name) not in (pl.String, pl.Null):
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
        if a.dtype not in (pl.String, pl.Null):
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
        if a.dtype != pl.Float64:
            raise Unsupported(f"round of {a.dtype}")
        return Val(lowering.native("Substrait.UnFn.froundEven", a.expr), pl.Float64, a.issues)

    @staticmethod
    def round_to(a: Val, digits: dict) -> Val:
        """`ROUND(x, d)`, `FloatCode.roundTo` (DuckDB 2.0's, #335), as the
        generated lowering's partial entry writes it (`Polars.froundToEntry`,
        `lowering.round_to`): Polars's own `round(d, mode=…)`, which
        `Profile.polars` states is the reference's for `0 ≤ d ≤ 22`
        (polars-round). Any other `d` is refused (polars-round-digits)."""
        if "literal" not in digits or literal(digits["literal"])[1] != pl.Int64:
            raise Unsupported("ROUND digits must be an integer literal")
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


# --- Relations ---------------------------------------------------------------


_FLAG_IDS = itertools.count()


#: The code of each issue a guard raises (`guard`), by kind and message, and
#: back. A code is above 127, so a guard's strict cast to `Int8` fails on it.
_CODES: dict[tuple[type[RuntimeIssue], str], int] = {}
_BY_CODE: dict[int, tuple[type[RuntimeIssue], str]] = {}
_CODE_BASE = 0x5F00_0000
_CODES_LOCK = threading.Lock()
#: Polars's message for a failed strict cast: the failed rows and the first value.
_FAILED_CAST = re.compile(
    r"conversion from `i64` to `i8` failed in column '[^']*' for (\d+) out of \d+ values: \[(\d+)"
)


def _code(i: Issue) -> int:
    with _CODES_LOCK:
        key = (i.kind, i.message)
        if key not in _CODES:
            _CODES[key] = code = _CODE_BASE + len(_CODES)
            _BY_CODE[code] = key
        return _CODES[key]


@contextlib.contextmanager
def raising_issues() -> Iterator[None]:
    """Raise a guard's failed cast (`guard`) as the `RuntimeIssue` it stands
    for, with its message and the rows Polars counted as flagged, by any of
    the guard's issues, in the failing batch."""
    try:
        yield
    except pl.exceptions.InvalidOperationError as e:
        m = _FAILED_CAST.search(str(e))
        if m is None or int(m[2]) not in _BY_CODE:
            raise
        kind, message = _BY_CODE[int(m[2])]
        raise kind(f"{message} ({m[1]} flagged row(s))") from None


def distinct_issues(found: Iterable[Issue]) -> tuple[Issue, ...]:
    """`found` without the issues an earlier one repeats: the same kind and
    message, and a structurally equal flag (`Expr.meta.eq`; `str(flag)` is not
    injective, it prints a long `is_in` list or a literal series in part). The
    first of each stays, in order."""
    kept: list[Issue] = []
    by_text: dict[tuple[type, str], list[Issue]] = {}
    for i in found:
        same = by_text.setdefault((i.kind, i.message), [])
        if not any(k.flag.meta.eq(i.flag) for k in same):
            same.append(i)
            kept.append(i)
    return tuple(kept)


def guard(lf: pl.LazyFrame, vals: list[Val], checks: frozenset[str] = ALL_GUARDS) -> pl.LazyFrame:
    """Raise if any row of `lf` runs into an issue of `vals`, which an operator
    evaluates on exactly these rows. A filter is never pruned, and `collect`
    keeps it in place (no predicate pushdown), so it sees the same rows. The
    raise is a native cast failure: `collect` and `sink_parquet` turn it into
    the issue (`raising_issues`), and anything else that runs the frame wraps
    itself in `raising_issues`."""
    found = distinct_issues(i for i in issues(*vals) if i.kind.issue in checks)
    if not found:
        return lf
    # An operand an operation reads twice reports its issues twice: the same
    # flag, once per read, so each distinct flag is checked once (#2210).
    # Each flag is a column of its own: one expression holding all of them
    # can outgrow what Polars's plan formatter takes (`fallback_nodes`).
    names = [f"__sv_flag{next(_FLAG_IDS)}" for _ in found]
    lf = lf.with_columns([i.flag.alias(n) for i, n in zip(found, names, strict=True)])
    # Polars has no expression that raises (#1270, #3825): each row gets the
    # code of its first issue, or 0, and a strict cast to `Int8` fails natively
    # on a code, which `raising_issues` turns back into the issue.
    code = pl.lit(0, pl.Int64)
    for i, n in reversed(list(zip(found, names, strict=True))):
        code = pl.when(pl.col(n)).then(pl.lit(_code(i), pl.Int64)).otherwise(code)
    return lf.filter(code.cast(pl.Int8, strict=True).is_not_null()).drop(names)


Frame = tuple[pl.LazyFrame, list[DType]]


#: What a user can do about an as-of join Polars does not run as its own
#: `join_asof` (ruling 424 Q2).
ISSUE_3833 = "see #3833, https://github.com/AlexanderNenninger/sverify/issues/3833"
"""Where the checker's own tolerance form is tracked (ruling 424, amendment E)."""
ASOF_EXITS = (
    "cast the column to an integer, a double, a decimal, a date, a timestamp or a string, "
    "or run the plan on another engine"
)


def named_type(t: Any, names: Iterator[str]) -> DType:
    """`t` with its structs' fields named from `names`, a schema's flattened
    names below a column, in `_plan_read.nested_names`'s order."""
    if isinstance(t, pl.Struct):
        return pl.Struct([pl.Field(next(names), named_type(f.dtype, names)) for f in t.fields])
    if isinstance(t, pl.List):
        return pl.List(named_type(t.inner, names))
    return t


def read_types(schema: dict) -> list[DType]:
    """The dtypes of a read's `baseSchema` (`type_of`), its structs' fields
    named as the schema names them. An opaque column (D67) is `pl.Null`:
    it is read as the table has it."""
    names, out, i = schema.get("names", []), [], 0
    for t in schema.get("struct", {}).get("types", []):
        n = _plan_read.nested_names(t)
        if _plan_read.holds_opaque(t):
            out.append(pl.Null)
        else:
            below = names[i + 1 : i + 1 + n]
            dtype = type_of(t)
            out.append(named_type(dtype, iter(below)) if len(below) == n else dtype)
        i += 1 + n
    return out


def top_level_names(schema: dict) -> list[str]:
    """The column names of a read's `baseSchema`, whose `names` list the fields
    of nested types after their own column."""
    names, out, i = schema.get("names", []), [], 0
    for t in schema.get("struct", {}).get("types", []):
        out.append(names[i])
        i += 1 + _plan_read.nested_names(t)
    return out


def positional(lf: pl.LazyFrame) -> pl.LazyFrame:
    return lf.rename({c: col(i) for i, c in enumerate(lf.collect_schema().names())})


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


def conform(e: pl.Expr, have: DType, want: DType, where: str) -> pl.Expr:
    """Load a table column as the model sees it: integers widened to 64 bits,
    single floats to doubles, `-0.0` as `0.0`. Anything else that would change
    values is refused."""
    if want == pl.Float64 and have in (pl.Float64, pl.Float32):
        return e.cast(pl.Float64)
    if have == want:
        return e
    if want == pl.Int64 and have.is_integer() and have not in (pl.UInt64, pl.Int128):
        return e.cast(pl.Int64)
    if want == pl.String and have == pl.Categorical:
        raise Unsupported(f"{where}: categorical strings are not supported")
    if have == pl.Null:
        return e.cast(want)
    if positional_type(have) == positional_type(want):
        return relabel(e, have, want)
    raise Unsupported(f"{where}: column has type {have}, the plan expects {want}")


def materialize(t: DType) -> DType:
    """Untyped NULL columns are `i64`, like the writer's placeholder types."""
    return pl.Int64 if t == pl.Null else t


def _fraction(j: dict) -> tuple[int, int]:
    """A quantile's fraction (`Parse.parseMeasure`, #53): a constant decimal,
    or the integer 0 or 1, as `(numerator, denominator)` in lowest terms. Past
    18 decimals `n·numerator` could leave the index's `Int128`: refused."""
    kind, v = _plan_read.literal(j.get("literal", {}), Unsupported)
    if kind == "decimal":
        m, _, s = v
        f = Fraction(m, 10**s)
    elif kind == "int" and v[1] in (0, 1):
        f = Fraction(v[1])
    else:
        raise Unsupported("a quantile needs a constant decimal fraction")
    return quantile_fraction(f, "Polars", Unsupported)


def _by_value(m: dict, arg: dict) -> bool:
    """Whether a `MODE`'s first sort key is its own argument, ascending: then
    of the most frequent values the smallest wins (`AggFn.mode`)."""
    sorts = m.get("sorts", [])
    return (
        bool(sorts)
        and sorts[0].get("expr") == arg
        and not shims.null_order(sorts[0].get("direction"))[0]
    )


def _int_output(f: dict) -> bool:
    """Does an `avg` declare an integer output type (`AggFn.iavg`)?"""
    return any(k in f.get("outputType", {}) for k in ("i8", "i16", "i32", "i64"))


@dataclass(frozen=True)
class Measure:
    """An aggregate measure: `fn` of `arg` over the rows `filter` keeps."""

    fn: str
    arg: Val
    distinct: bool
    filter: Val | None
    #: `collect`'s order: key, descending, NULLs last.
    sorts: tuple[tuple[Val, bool, bool], ...] = ()
    #: `concat`'s separator.
    sep: str = ""
    #: `qdisc`'s fraction, `(numerator, denominator)`.
    q: tuple[int, int] = (0, 1)

    @property
    def vals(self) -> list[Val]:
        return [self.arg] if self.filter is None else [self.arg, self.filter]

    @property
    def dtype(self) -> DType:
        if self.fn in ("count", "sum", "iavg", "bit_and", "bit_or", "bit_xor"):
            return pl.Int64
        if self.fn == "collect":
            return pl.List(materialize(self.arg.dtype))
        if self.fn == "concat":
            return pl.String
        if self.fn in _STAT_FNS:
            return pl.Float64
        if self.fn in ("dsum", "davg"):
            p, s = self.arg.dtype.precision, self.arg.dtype.scale  # pyrefly: ignore
            rule = sum_digits if self.fn == "dsum" else avg_digits
            return pl.Decimal(*rule((p, s)))
        if self.fn in ("fsum", "avg", "fmin", "fmax", "qcont"):
            return pl.Float64
        return materialize(self.arg.dtype)

    @property
    def values(self) -> pl.Expr:
        """The argument on the kept rows, NULL elsewhere (times as integers)."""
        a = (
            self.arg.expr.to_physical()
            if self.arg.dtype in (US, NS, INSTANT, pl.Date)
            else self.arg.expr
        )
        return a if self.filter is None else pl.when(is_true(self.filter.expr)).then(a)

    def result(self, values: pl.Expr) -> pl.Expr:
        """`ARRAY_AGG`, `STRING_AGG`, `FIRST`, `LAST`, `QUANTILE_DISC` and
        `MODE`, the measures without a native streaming aggregation, from the
        group's list of values in their sort order, NULLs dropped
        (`Measure.eval`): the list, its values joined by the separator, its
        first or last value (`AggFn.pick`), the value at `⌈n·q⌉` (at least the
        first) of the sorted values, or the smallest of the most frequent. NULL
        for no values (Polars's list is empty). Every other measure is
        `native`'s."""
        if self.fn == "qcont":
            # The exact position `(n − 1)·q` in integers: the neighbours at its
            # floor and the next (`contNeighbours`), the weight its fraction;
            # `lo + (hi − lo)·w` as Polars's own (polars-quantile), corrected
            # where it leaves the neighbours (`Shim.quant_diff_guard`): above a
            # `-∞` lower neighbour, where it is NaN, `-∞` unless the upper one is
            # NaN (kept, as DuckDB gives it, #2983), a `+∞` below a finite upper one
            # (the difference overflowed) is `lo`; equal neighbours are the value, and
            # the sum is kept between the neighbours, which rounding may leave.
            lo, hi, rest = self.neighbours(values)
            raw = lo + (hi - lo) * (rest.cast(pl.Float64) / float(self.q[1]))
            inf = float("inf")
            return (
                pl.when(values.list.len() == 0)
                .then(None)
                .when((rest == 0) | (lo == hi) | (lo.is_nan() & hi.is_nan()))
                .then(lo)
                .when((lo == -inf) & ~hi.is_nan())
                .then(-inf)
                .when((raw == inf) & ~(hi == inf))
                .then(lo)
                # Rounding may take the sum an ulp past `hi`: kept between the neighbours.
                .when(raw < lo)
                .then(lo)
                .when(raw > hi)
                .then(hi)
                .otherwise(raw)
            )
        if self.fn == "qdisc":
            # `quantile` reads the values as doubles (polars-quantile): the
            # index is taken in integers, the sort puts NaN last (polars-nan-order).
            num, den = self.q
            n = values.list.len().cast(pl.Int128)
            at = ((n * num + den - 1) // den - 1).clip(lower_bound=0).cast(pl.Int64)
            return values.list.sort().list.get(at, null_on_oob=True).cast(self.dtype)
        if self.fn == "mode":
            # One zero and one NaN (polars-mode); `min` skips NaN unless every
            # mode is NaN (polars-min-max-nan), so NaN is the greatest.
            w = _float_key(pl.element()) if self.arg.dtype == pl.Float64 else pl.element()
            return values.list.eval(w.mode().min()).list.first().cast(self.dtype)
        if self.fn == "first":
            return values.list.first().cast(self.dtype)
        if self.fn == "last":
            return values.list.last().cast(self.dtype)
        assert self.fn in ("collect", "concat"), self.fn
        out = values if self.fn == "collect" else values.list.join(self.sep)
        return pl.when(values.list.len() == 0).then(None).otherwise(out)

    def neighbours(self, values: pl.Expr) -> tuple[pl.Expr, pl.Expr, pl.Expr]:
        """`qcont`'s neighbours in its group's doubles, which `aggregate` sorts
        (NaN last, polars-nan-order), and the remainder of `(n − 1)·num` by `den`."""
        num, den = self.q
        s = values  # sorted doubles (`aggregate`)
        p = (values.list.len().cast(pl.Int128) - 1).clip(lower_bound=0) * num
        k = (p // den).cast(pl.Int64)
        lo = s.list.get(k, null_on_oob=True)
        return lo, s.list.get(k + 1, null_on_oob=True), p % den

    def flags(self, values: pl.Expr) -> tuple[tuple[pl.Expr, type[RuntimeIssue], str], ...]:
        """The issues of a measure read from its group's list: `qcont` between
        `-∞` and `+∞`, whose NaN the reference raises (#561)."""
        if self.fn != "qcont":
            return ()
        lo, hi, rest = self.neighbours(values)
        both = (rest != 0) & (lo == float("-inf")) & (hi == float("inf"))
        return ((both, DomainError, "quantile_cont of -inf and +inf would make a NaN"),)

    def native(self, name: str) -> NativeAgg | None:
        """The measure as Polars's own aggregation of the column `name` (the
        argument on the kept rows), with the reference's shims: the
        aggregations of the input `v`, and the result read from the
        aggregated column `r` of the same name. None for `ARRAY_AGG`, whose
        list `result` reads."""
        v = r = pl.col(name)
        if self.fn in _LISTED:
            return None
        if self.distinct:
            # `dedup` by `Value` equality: one zero and one NaN for doubles.
            # Integers to be summed are widened first: `unique` must be the
            # last step before the reduction for it to stream.
            if self.arg.dtype == pl.Float64:
                v = _float_key(v)
            elif self.fn in ("sum", "iavg"):
                v = v.cast(pl.Int128)
            v = v.unique()
        if self.fn == "sum":
            total = shims.int_sum(v)
            return NativeAgg(
                {name: total},
                pl.when(shims.sum_leaves_i64(r)).then(None).otherwise(r).cast(pl.Int64),
                ((shims.sum_leaves_i64(r), SumOverflow, "SUM leaves 64 bits"),),
            )
        if self.fn == "iavg":
            return NativeAgg({name: shims.avg_int_declared(v)}, r)
        if self.fn in ("dsum", "davg"):
            # Polars's exact sum, a `Decimal(38, s)` (polars-decimal-arith),
            # 0 without values, which the plan's shim reads as NULL
            # (`Rel.aggShims`); the sum's digits are those of `SUM`'s type
            # (`Measure.sumDigits`, #316), for `AVG` too.
            out = self.dtype
            p, s = self.arg.dtype.precision, self.arg.dtype.scale  # pyrefly: ignore
            digits = sum_digits((p, s))[0]
            total, n = f"{name}_sum", f"{name}_n"
            aggs = {total: v.sum(), n: v.count().cast(pl.Int64)}
            u = pl.col(total).to_physical()
            leaves = (u.abs() >= i128(10**digits)).fill_null(False)
            flags = ((leaves, SumOverflow, f"SUM leaves DECIMAL({digits}, {s})"),)
            if self.fn == "dsum":
                # NULL past the precision, where the guard raises.
                return NativeAgg(aggs, pl.col(total).cast(out, strict=False), flags)
            # `AVG`: the sum by the count at scale `s + 4`, half away from zero
            # (`decimalAvgs`, `roundDivInt?`); Polars's `mean` is a `Float64`.
            q, _ = shims.decimal_div_half_away(u, pl.col(n), 4)
            avg = of_unscaled(q, s + 4).cast(out)
            return NativeAgg(aggs, pl.when(pl.col(n) == 0).then(None).otherwise(avg), flags)
        if self.fn in ("fsum", "avg"):
            # One sum per group, which the result and the infinity flag
            # read (the optimizer's CSE is off).
            total, pos, neg, nan_in = (f"{name}_{k}" for k in ("sum", "pos", "neg", "nan_in"))
            aggs = {total: shims.float_sum(v), pos: (v == float("inf")).any(),
                    neg: (v == float("-inf")).any(), nan_in: v.is_nan().any()}  # fmt: skip
            # Polars's own zero: the exact level names it open (ruling 411).
            result = pl.col(total)
            if self.fn == "avg":
                aggs[name] = shims.float_avg(v)
                result = r
            both = shims.sum_makes_nan(pl.col(pos), pl.col(neg))
            inf = shims.sum_unexplained(pl.col(total), pl.col(pos), pl.col(neg), pl.col(nan_in))
            return NativeAgg(
                aggs,
                result,
                ((both, DomainError, f"{self.fn} of +inf and -inf would make a NaN"),
                 (inf, InfiniteAggregate, f"{self.fn} overflows to infinity")),
            )  # fmt: skip
        if self.fn == "count":
            return NativeAgg({name: v.count().cast(pl.Int64)}, r)
        if self.fn in ("min", "max"):
            # `pickFold`: equal values are the same value, so which of them
            # is kept does not show. Times aggregate as their integers.
            agg = v.min() if self.fn == "min" else v.max()
            temporal = self.arg.dtype in (US, NS, INSTANT, pl.Date)
            return NativeAgg({name: agg}, r.cast(self.arg.dtype) if temporal else r)
        if self.fn in ("bit_and", "bit_or", "bit_xor"):
            # `AggFn.bit`; NULL for no values, as Polars gives.
            agg = {"bit_and": v.bitwise_and(), "bit_or": v.bitwise_or(),
                   "bit_xor": v.bitwise_xor()}[self.fn]  # fmt: skip
            return NativeAgg({name: shims.sum_empty_null(agg, v)}, r)
        if self.fn == "fmin":
            # NaN is the greatest double; Polars's `min` skips NaN and keeps
            # either zero, a member of the class (polars-min-max-nan,
            # polars-min-max-zero, `Polars.min_ignore_nan`).
            return NativeAgg({name: v.min()}, r)
        if self.fn == "fmax":
            # Whether the group holds a NaN does not depend on `DISTINCT`.
            nan = f"{name}_nan"
            return NativeAgg(
                {name: v.max(), nan: pl.col(name).is_nan().any()},
                shims.max_nan_greatest(r, pl.col(nan)),
            )
        if self.fn in ("var_samp", "var_pop", "std_samp", "std_pop"):
            # `AggFn.var` (#54) with Polars's algorithm (`stat_algo =
            # SCHUBERT_GERTZ`, polars-var-std-streaming), within the plan's bound
            # of the exact moments rounded once (D30); a sample of one is NULL
            # in both. An infinity makes
            # a deviation NaN (#257); finite values may overflow (#575).
            ddof = 1 if self.fn.endswith("_samp") else 0
            agg = v.std(ddof=ddof) if self.fn.startswith("std") else v.var(ddof=ddof)
            # Aggregated once, and read: D30's clamp shim, at least 0 with NaN
            # kept (`Stat.clamp_near`, `FloatMoments.lean`). A group with a NaN
            # is NaN natively, one-row streaming groups included
            # (polars-var-pop-one-nan-2).
            bad, fin = f"{name}_bad", f"{name}_fin"
            clamped = pl.when(r.is_nan()).then(r).otherwise(r.clip(lower_bound=0.0))
            return NativeAgg(
                {name: agg, bad: v.is_infinite().any(), fin: v.is_finite().all()},
                clamped,
                ((pl.col(bad), DomainError, f"{self.fn} of an infinity would make a NaN"),
                 # `agg_makes_infinite`, its two halves read after the aggregation.
                 (pl.col(fin) & r.is_infinite(), InfiniteAggregate,
                  f"{self.fn} overflows to infinity (the result, or a step of Polars's "
                  "algorithm)"),
                 # Finite values give no NaN in the reference; Polars's algorithm
                 # overflows to one (polars-var-bound): its limit, not an overflow
                 # of the reference's value.
                 (pl.col(fin) & r.is_nan(), VarianceNaN,
                  f"{self.fn} of finite values: Polars's algorithm overflows to NaN")),
            )  # fmt: skip
        if self.fn in _PAIR_FNS:
            return self.pair_native(name)
        return None

    def pair_native(self, name: str) -> NativeAgg:
        """`AggFn.cov` and `AggFn.corr` of the pairs (#54, #2540): Polars's own
        `pl.cov` and `pl.corr` (`stat_algo = SCHUBERT_GERTZ`, polars-cov,
        polars-corr-2) over the pairs with no NULL side, within the plan's bound
        of the exact moments (D30). The reference's NULL and NaN cases are decided
        from counts, `min`, `max` and the NaNs, which Polars computes exactly in
        any thread count, so ungrouped and grouped agree where Polars's own value
        does not (polars-corr-degenerate-ungrouped, ruling 374): `shims.cov_guard`
        and `shims.corr_degenerate_null`."""
        pair = pl.col(name)
        x, y = pair.struct.field("x"), pair.struct.field("y")
        n, bad, fin, nan = f"{name}_n", f"{name}_bad", f"{name}_fin", f"{name}_nan"
        aggs = {
            n: x.count().cast(pl.Int64),
            bad: x.is_infinite().any() | y.is_infinite().any(),
            fin: x.is_finite().all() & y.is_finite().all(),
            nan: x.is_nan().any() | y.is_nan().any(),
        }
        pairs, has_nan = pl.col(n), pl.col(nan)
        if self.fn == "corr":
            aggs[name] = pl.corr(x, y)
            for side, z in (("x", x), ("y", y)):
                aggs[f"{name}_nan_{side}"] = z.is_nan().all()
                aggs[f"{name}_any_{side}"] = z.is_nan().any()
                aggs[f"{name}_min_{side}"] = z.min()
                aggs[f"{name}_max_{side}"] = z.max()
            flat = [
                shims.flat_side(
                    pl.col(f"{name}_nan_{side}"),
                    pl.col(f"{name}_any_{side}"),
                    pl.col(f"{name}_min_{side}"),
                    pl.col(f"{name}_max_{side}"),
                ).fill_null(False)
                for side in ("x", "y")
            ]
            result = shims.corr_degenerate_null(pl.col(name), pairs, flat[0], flat[1], has_nan)
        else:
            aggs[name] = pl.cov(x, y, ddof=1 if self.fn == "cov_samp" else 0)
            result = shims.cov_guard(pl.col(name), pairs, self.fn == "cov_samp", has_nan)
        return NativeAgg(
            aggs,
            result,
            (
                (pl.col(bad), DomainError, f"{self.fn} of an infinity would make a NaN"),
                (
                    pl.col(fin) & result.is_infinite(),
                    InfiniteAggregate,
                    f"{self.fn} overflows to infinity (the result, or a step of Polars's own)",
                ),
                (
                    pl.col(fin) & result.is_nan(),
                    VarianceNaN,
                    f"{self.fn} of finite values: Polars's algorithm overflows to NaN",
                ),
            ),
        )


#: The aggregates whose algorithm the profile states for the streaming engine
#: only (`sum_order`, `stat_algo`): refused beside a list in one grouping,
#: which Polars runs on the in-memory engine.
#: The measures read from the group's list of values (`Measure.result`).
_LISTED = frozenset({"collect", "concat", "first", "last", "qdisc", "qcont", "mode"})
#: The variances `Windows.framewise` computes.
#: The plan's names of the pair aggregates, and `Measure.fn`'s.
_PAIR_NAMES = {"covar_samp": "cov_samp", "covar_pop": "cov_pop", "corr": "corr"}
_WINDOW_VARS = frozenset({"var_samp", "var_pop", "std_samp", "std_pop"})
#: `COVAR_*` and `CORR` read a pair of doubles (a struct, NULL where a side is).
_PAIR_FNS = frozenset({"cov_samp", "cov_pop", "corr"})
#: The statistics, whose result is a double read from Polars's own algorithm.
_STAT_FNS = _WINDOW_VARS | _PAIR_FNS
_STREAMED_ONLY = frozenset({"fsum", "avg"}) | _STAT_FNS


@dataclass(frozen=True)
class NativeAgg:
    """A measure Polars aggregates natively: the aggregations (by column), the
    result read from them, and the flags of the issues it may raise, read
    from them too."""

    aggs: dict[str, pl.Expr]
    result: pl.Expr
    flags: tuple[tuple[pl.Expr, type[RuntimeIssue], str], ...] = ()


@dataclass(frozen=True)
class WindowSpec:
    """A window function `Windows` computes: ranks, NTILE, aggregates and
    FIRST/LAST/NTH_VALUE over a frame (`Window.lean`)."""

    fn: str
    dtype: DType
    n: int = 0
    col: int | None = None
    agg: str = ""
    frame: tuple = (False, ("unbounded", 0), ("unbounded", 0))
    #: `STRING_AGG`'s separator.
    sep: str = ""


def window_frame(w: dict) -> tuple:
    """`(range, lo, hi)` of a window (`Parse.parseFrame`)."""
    bt = w.get("boundsType", "BOUNDS_TYPE_RANGE")
    if bt not in ("BOUNDS_TYPE_ROWS", "BOUNDS_TYPE_RANGE", "BOUNDS_TYPE_UNSPECIFIED"):
        raise Unsupported(f"unsupported window bounds type {bt}")

    def bound(b: dict | None) -> tuple[str, int]:
        if not b or "unbounded" in b:
            return ("unbounded", 0)
        if "currentRow" in b:
            return ("preceding", 0)
        side = "preceding" if "preceding" in b else "following"
        return (side, int(b[side].get("offset", 0)))

    return (bt != "BOUNDS_TYPE_ROWS", bound(w.get("lowerBound")), bound(w.get("upperBound")))


def running_index() -> pl.Expr:
    """Each row's position, from 0: a running count, which streams (a bare
    `int_range` does not)."""
    return pl.repeat(1, pl.len(), dtype=pl.Int64).cum_sum() - 1


#: Block levels for a frame of unknown width: Polars counts rows in `UInt32`
#: (`pl.len()`), so a frame holds fewer than 2³² rows.
MAX_LEVELS = 32
#: A RANGE frame's key for NULL: below (NULLs first) or above (NULLs last)
#: every key plus any offset, which are `i64`s.
_NULL_KEY = 2**100
#: Limbs of a decimal's unscaled value, so that prefix sums cannot wrap.
_LIMB = 10**18
_WINDOW_IDS = itertools.count()
#: The keys a RANGE frame's offsets apply to (`Parse.parseFrame`): integers,
#: timestamps (microseconds) and dates (days).
_RANGE_KEYS = (pl.Int64, US, INSTANT, pl.Date)


class Windows:
    """Window functions of one `PARTITION BY` and `ORDER BY`, from Polars's
    own expressions (`WinFn.valueIn`). The frame is sorted by the window's
    keys; a stable sort by the partition keys makes each partition a run of
    rows in that order, and the input order comes back at the end.

    A row's frame (`Frame.rows`) is a run of its partition's rows: positions
    `lo` to `hi`, empty when `lo > hi`. A `ROWS` bound is the row's position
    plus its offset, a `CURRENT ROW` bound of a `RANGE` frame the first or
    last of its peers, and an offset bound of one the partition's
    `search_sorted` of the key plus the offset. Each function then reads that
    run:

    - counts, integer and decimal sums: differences of prefix sums, exact;
    - double sums and `MIN`/`MAX`: a running fold over the partition, read
      at `hi`, when the frame starts at the partition's first row; otherwise
      the frame's blocks of 2ᵏ rows, each folded as a balanced tree, folded
      in order. Both add the frame's own values, in an order the reference
      allows (`window_sum_algo` `RUNNING_ADD` and `TREE`, polars-window-agg);
    - `FIRST_VALUE`, `LAST_VALUE`, `NTH_VALUE`: the value at a position;
    - variances and `STRING_AGG`: each distinct frame's own values, grouped
      (`framewise`).
    """

    def __init__(
        self,
        lf: pl.LazyFrame,
        dtypes: list[DType],
        part: list[pl.Expr],
        sort: list,
        *,
        restore: bool = True,
    ):
        self.lf, self.dtypes, self.part, self.sort = lf, dtypes, part, sort
        self.temps: list[str] = []
        self.issues: list[Issue] = []
        self.frames: dict[tuple, tuple[pl.Expr, pl.Expr, pl.Expr]] = {}
        self.order: pl.Expr | None = None
        if part:
            # `restore`: the input's order comes back at the end, which only
            # `rows="sequence"` reads. The partition sort keeps the key sort's
            # order either way: it is the node's one arrangement of the ties,
            # which every function of the node reads (`Rel.Allowed`'s window).
            if restore:
                (self.order,) = self.put(running_index())
            self.lf = self.lf.sort(part, maintain_order=True)
        (self.g,) = self.put(running_index())
        if part:
            self.ps, self.pe = self.put(self.g.min().over(part), self.g.max().over(part))
        else:
            # The last position as a column of its own: Polars divides by a
            # broadcast scalar through its reciprocal (PL-3), and `PERCENT_RANK`
            # and `CUME_DIST` divide by the partition's size.
            self.ps, self.pe = self.put(pl.lit(0, pl.Int64), self.g * 0 + self.g.max())
        self.peer_bounds: tuple[pl.Expr, pl.Expr] | None = None

    def put(self, *es: pl.Expr) -> list[pl.Expr]:
        """Compute `es` into columns of their own, for later steps to read."""
        names = [f"__w{next(_WINDOW_IDS)}" for _ in es]
        self.lf = self.lf.with_columns([e.alias(n) for e, n in zip(es, names, strict=True)])
        self.temps += names
        return [pl.col(n) for n in names]

    def per_part(self, e: pl.Expr) -> pl.Expr:
        return e.over(self.part) if self.part else e

    def peers(self) -> tuple[pl.Expr, pl.Expr]:
        """The positions of each row's first and last peer (`peer`)."""
        if self.peer_bounds is None:
            if not self.sort:
                self.peer_bounds = (self.ps, self.pe)
            else:
                keys = self.part + [
                    ordered(pl.col(col(c)), self.dtypes[c]) for c, _, _ in self.sort
                ]
                first, last = self.put(self.g.min().over(keys), self.g.max().over(keys))
                self.peer_bounds = (first, last)
        return self.peer_bounds

    def bound(self, rng: bool, b: tuple[str, int], lower: bool) -> pl.Expr:
        """The first (`lower`) or last position of each row's frame."""
        side, k = b
        if side == "unbounded":
            return self.ps if lower else self.pe
        d = k if side == "following" else -k
        if not rng:
            return (
                pl.max_horizontal(self.g + d, self.ps)
                if lower
                else pl.min_horizontal(self.g + d, self.pe)
            )
        first, last = self.peers()
        if d == 0:
            return first if lower else last
        if len(self.sort) != 1:
            raise Unsupported("RANGE frames with offsets need exactly one sort key")
        c, desc, nulls_first = self.sort[0]
        if self.dtypes[c] not in _RANGE_KEYS:
            raise Unsupported(f"a RANGE frame with offsets over {self.dtypes[c]}")
        # `rangeFrom`/`rangeTo` with the key negated for a descending order:
        # an ascending key `a`, and `a + d` the bound on it. NULL keys get a
        # key past every value at their end.
        v = pl.col(col(c)).to_physical().cast(pl.Int128)
        a = (i128(0) - v if desc else v).fill_null(i128(-_NULL_KEY if nulls_first else _NULL_KEY))
        found = self.per_part(a.search_sorted(a + i128(d), side="left" if lower else "right"))
        at = self.ps + found.cast(pl.Int64) - (0 if lower else 1)
        # A NULL key's frame is its peers, the partition's NULLs.
        return pl.when(v.is_null()).then(first if lower else last).otherwise(at)

    def frame(self, fr: tuple) -> tuple[pl.Expr, pl.Expr, pl.Expr]:
        """Each row's frame: its first and last positions and its width."""
        if fr not in self.frames:
            rng, lo, hi = fr
            lo_e, hi_e = self.put(self.bound(rng, lo, True), self.bound(rng, hi, False))
            (w,) = self.put((hi_e - lo_e + 1).clip(lower_bound=0))
            self.frames[fr] = (lo_e, hi_e, w)
        return self.frames[fr]

    def total(self, x: pl.Expr, fr: tuple) -> pl.Expr:
        """The exact sum of the integers `x` (no NULLs) over each row's frame:
        a difference of prefix sums, 0 for an empty frame."""
        lo, hi, w = self.frame(fr)
        x, p = self.put(x, x.cum_sum())
        (q,) = self.put(p - x)
        nonempty = w > 0
        return (
            p.gather(pl.when(nonempty).then(hi)) - q.gather(pl.when(nonempty).then(lo))
        ).fill_null(0)

    def fold(self, x: pl.Expr, fr: tuple, op: str) -> pl.Expr:
        """`op` (`sum`, `min`, `max`) over each row's frame. For `sum`, `x` has
        no NULLs and the fold starts at 0.0; `min` and `max` skip NULLs."""
        rng, lo_b, hi_b = fr
        lo, hi, w = self.frame(fr)
        nonempty = w > 0
        if lo_b[0] == "unbounded":
            # A running fold over the partition from its first row. (Polars
            # 2.2.0 streams no reverse running fold, so a frame that ends at
            # the partition's last row takes blocks.)
            run = {"sum": x.cum_sum(), "min": x.cum_min(), "max": x.cum_max()}[op]
            if op != "sum":
                # The cumulative fold is NULL on NULL rows: the fold so far.
                run = run.forward_fill()
            (run,) = self.put(self.per_part(run))
            return run.gather(pl.when(nonempty).then(hi))
        if rng or hi_b[0] == "unbounded":
            levels = MAX_LEVELS
        else:
            d = {"preceding": -1, "following": 1}
            width = hi_b[1] * d[hi_b[0]] - lo_b[1] * d[lo_b[0]] + 1
            levels = min(MAX_LEVELS, max(1, width.bit_length()))

        def add(a: pl.Expr, b: pl.Expr) -> pl.Expr:
            if op == "sum":
                return a + b.fill_null(0.0)
            return pl.min_horizontal(a, b) if op == "min" else pl.max_horizontal(a, b)

        # `tables[k]` at position `i`: the fold of the 2ᵏ rows from `i`, as a
        # balanced tree (NULL past the last row, where no frame reaches). A
        # `gather` of the next half: a chain of `shift`s streams slowly.
        tables = self.put(x)
        for k in range(1, levels):
            half = self.g + (1 << (k - 1))
            tables += self.put(
                add(tables[-1], tables[-1].gather(pl.when(half < pl.len()).then(half)))
            )
        acc: pl.Expr = pl.lit(0.0) if op == "sum" else pl.lit(None, self.dtype_of(x))
        pos = lo
        # The frame's width in binary: a block of 2ᵏ rows for each bit, the
        # largest first, folded in the frame's order.
        for k in reversed(range(levels)):
            take = nonempty & ((w // (1 << k)) % 2 == 1)
            block = tables[k].gather(pl.when(take).then(pos))
            acc, pos = self.put(add(acc, block), pos + pl.when(take).then(1 << k).otherwise(0))
        return pl.when(nonempty).then(acc)

    def linear(self, fr: tuple) -> bool:
        """Do the frames' widths add up to the rows' count, at most a constant
        times it: every row's frame its whole partition, or a `ROWS` frame
        with an offset at both ends?"""
        rng, lo, hi = fr
        whole = lo[0] == hi[0] == "unbounded" or (rng and not self.sort)
        return whole or (not rng and "unbounded" not in (lo[0], hi[0]))

    def framewise(self, v: pl.Expr, fr: tuple, m: Measure) -> pl.Expr:
        """`m` of each row's frame, from the frame's own values: each distinct
        frame `lo..hi` becomes its positions, which read the values, grouped
        by frame. A variance is `Measure.native`'s grouped `var` of them, the
        algorithm `stat_algo` states and polars-var-bound bounds (Polars's
        `rolling_var` and `var().over` are others: polars-rolling-var,
        polars-var-over); `STRING_AGG` joins them in the frame's order. The
        result joins back by frame, NULL for a frame without values."""
        lo, hi, _ = self.frame(fr)
        # Read three times below, matched by position (`self.g`): one evaluation,
        # so a position names the same row in each (#3072).
        self.lf = self.lf.cache()
        name = f"__wf{next(_WINDOW_IDS)}"
        at, flo, fhi = f"{name}_at", f"{name}_lo", f"{name}_hi"
        frames = self.lf.select(lo.alias(flo), hi.alias(fhi)).unique()
        rows = (
            frames.with_columns(pl.int_ranges(pl.col(flo), pl.col(fhi) + 1).alias(at))
            .explode(at)
            .join(self.lf.select(self.g.alias(at), v.alias(name)), on=at)
        )
        if m.fn == "concat":
            # The frame's list in its order, as `Measure.result` reads a group's.
            lst = pl.col(name)
            nat = NativeAgg({name: pl.col(name).sort_by(at).drop_nulls()},
                            pl.when(lst.list.len() > 0).then(lst.list.join(m.sep)))  # fmt: skip
        else:
            nat = m.native(name)
            assert nat is not None, m.fn
        grouped = rows.group_by(flo, fhi).agg([e.alias(k) for k, e in nat.aggs.items()])
        self.lf = self.lf.join(
            grouped, left_on=[lo, hi], right_on=[flo, fhi], how="left", maintain_order="left"
        )
        self.temps += list(nat.aggs)
        self.issues += [issue(c, kind, msg) for c, kind, msg in nat.flags]
        (r,) = self.put(nat.result)
        return r

    def dtype_of(self, x: pl.Expr) -> DType:
        return self.lf.select(x).collect_schema().dtypes()[0]

    def value(self, f: WindowSpec) -> pl.Expr:
        """The window function `f` of each row."""
        ps, pe, g = self.ps, self.pe, self.g
        m = pe - ps + 1
        if f.fn in ("rank", "dense_rank", "percent_rank", "cume_dist"):
            first, last = self.peers()
            if f.fn == "rank":
                return first - ps + 1
            if f.fn == "dense_rank":
                return self.per_part((g == first).cast(pl.Int64).cum_sum())
            if f.fn == "percent_rank":
                return pl.when(m <= 1).then(0.0).otherwise((first - ps) / (m - 1))
            return (last - ps + 1) / m
        if f.fn == "ntile":
            # The SQL standard's buckets (`ntileOf`): the first `m % n` hold
            # one row more.
            i, size, big = g - ps, m // f.n, m % f.n
            edge = big * (size + 1)
            return (
                pl.when(i < edge).then(i // (size + 1) + 1).otherwise((i - edge) // size + big + 1)
            )
        lo, hi, w = self.frame(f.frame)
        if f.fn in ("first_value", "last_value", "nth_value"):
            v = pl.col(col(f.col))  # pyrefly: ignore
            if f.fn == "first_value":
                return v.gather(pl.when(w > 0).then(lo))
            if f.fn == "last_value":
                return v.gather(pl.when(w > 0).then(hi))
            nth = lo + (f.n - 1)
            return v.gather(pl.when(nth <= hi).then(nth))
        return self.aggregate(f)

    def aggregate(self, f: WindowSpec) -> pl.Expr:
        """`Measure.eval` of the frame's rows, with the choices of `Measure.native`."""
        fr = f.frame
        _, _, w = self.frame(fr)
        if f.col is None:
            return w
        v = pl.col(col(f.col))
        n = self.total(v.is_not_null().cast(pl.Int64), fr)
        some = n > 0
        if f.agg == "count":
            return n
        if f.agg in ("sum", "iavg"):
            s = self.total(v.cast(pl.Int128).fill_null(0), fr)
            if f.agg == "iavg":
                # `AggFn.iavg`: the exact mean, truncated toward zero (#209), as a group's.
                return shims.int_mean(s, n)
            leaves = some & ((s < I64_MIN) | (s > I64_MAX))
            self.issues.append(issue(leaves, SumOverflow, "SUM leaves 64 bits"))
            return pl.when(some & ~leaves).then(s)
        if f.agg == "dsum":
            return self.decimal_sum(v, fr, some, f.dtype)
        if f.agg in ("fsum", "avg"):
            x = v.cast(pl.Float64)
            s = self.fold(x.fill_null(0.0), fr, "sum")

            # A sum the frame's values do not explain (`shims.sum_unexplained`,
            # ruling 417). A frame of `+∞` and `-∞` gives NaN, as in the reference.
            def has(flag: pl.Expr) -> pl.Expr:
                return self.total(flag.fill_null(False).cast(pl.Int64), fr) > 0

            bad = shims.sum_unexplained(
                s, has(x == float("inf")), has(x == float("-inf")), has(x.is_nan())
            )
            self.issues.append(
                issue(some & bad, InfiniteAggregate, f"{f.agg} overflows to infinity")
            )
            return pl.when(some).then(s if f.agg == "fsum" else s / n)
        if f.agg in _WINDOW_VARS or f.agg == "concat":
            # A frame that grows with its partition holds quadratically many
            # values: for a variance, against one value per row; for
            # `STRING_AGG`, 14 times its output at 10⁴ rows (DuckDB's peak is 6).
            if not self.linear(fr):
                name = "string_agg" if f.agg == "concat" else f.agg
                raise Unsupported(
                    f"{name} over a frame that grows with its partition (an unbounded end, "
                    "or RANGE offsets) is not supported on Polars: write a ROWS frame with "
                    "an offset at both ends, or one over the whole partition, or run it with "
                    "engine='duckdb'"
                )
            x = v if f.agg == "concat" else v.cast(pl.Float64)
            m = Measure(f.agg, Val(x, pl.String if f.agg == "concat" else pl.Float64), False,
                        None, sep=f.sep)  # fmt: skip
            return self.framewise(x, fr, m)
        if f.agg in ("fmin", "fmax"):
            # By the codes' order: NaN above every double; of two zeros, either
            # (ruling 301). The fold skips NaN, as Polars's `min` and `max` do:
            # `MIN` reads `shims.min_ignore_nan` and `MAX` the group's shim
            # (`Polars.min_ignore_nan`, `Polars.max_nan_greatest`).
            r = self.fold(v.fill_nan(None), fr, f.agg[1:])
            if f.agg == "fmin":
                return shims.min_ignore_nan(r, some)
            nan = self.total(v.is_nan().fill_null(False).cast(pl.Int64), fr)
            return pl.when(some).then(shims.max_nan_greatest(r, nan > 0))
        # `MIN`, `MAX` (`pickFold`): equal values are the same value here.
        return self.fold(v, fr, f.agg)

    def decimal_sum(self, v: pl.Expr, fr: tuple, some: pl.Expr, out: DType) -> pl.Expr:
        """A decimal `SUM` over each row's frame, exactly (`Measure.sumDigits`):
        the unscaled values in two limbs of 18 digits, summed apart so that no
        prefix sum wraps, then joined."""
        digits, s = out.precision, out.scale  # pyrefly: ignore
        u = v.to_physical().cast(pl.Int128)
        limb = i128(_LIMB)
        high = self.total((u // limb).fill_null(0), fr)
        low = self.total((u % limb).fill_null(0), fr)
        high, low = high + low // limb, low % limb
        # Past ±(10²⁰ + 1) limbs, the sum is beyond 38 digits either way.
        cap = i128(10**20 + 1)
        total = high.clip(-cap, cap) * limb + low
        leaves = some & (total.abs() >= i128(10**digits))
        self.issues.append(issue(leaves, SumOverflow, f"SUM leaves {out}"))
        return pl.when(some & ~leaves).then(of_unscaled(total, s)).cast(out, strict=False)

    def finish(self, outs: dict[int, pl.Expr]) -> pl.LazyFrame:
        """The output columns; the input order back; the work columns dropped."""
        self.lf = self.lf.with_columns([e.alias(col(o)) for o, e in outs.items()])
        if self.order is not None:
            self.lf = self.lf.sort(self.order)
        return self.lf.drop(self.temps)


#: Which runtime issues to check: True for `ALL_GUARDS`, False for
#: `NO_GUARDS`, or the issues by their `Issue.name` (`RuntimeIssue.issue`).
Guards = bool | Collection[str]


def checks_of(guards: Guards) -> frozenset[str]:
    if guards is True:
        return ALL_GUARDS
    if guards is False:
        return NO_GUARDS
    names = frozenset(guards)
    if InfiniteResult.issue in names:  # an aggregate's overflow is one of them
        names |= {InfiniteAggregate.issue}
    unknown = names - ALL_GUARDS
    if unknown:
        raise ValueError(f"unknown issues to guard: {sorted(unknown)}")
    return names


class Translator:
    def __init__(
        self,
        plan: dict,
        tables: Tables,
        guards: Guards = True,
        rows: Literal["sequence", "multiset"] = "sequence",
    ):
        self.rows = rows
        self.sequence = rows == "sequence"
        """Give `Rel.eval`'s row order. Under `"multiset"` the joins, sorts,
        `DISTINCT`s and windows leave it open, as `Rel.Allowed` does (ruling 300
        Q4): no stable sort, no `maintain_order`, no sort to restore an order."""
        self.join_order: Literal["left_right", "none"] = "left_right" if self.sequence else "none"
        _support.check(plan, "Polars", Unsupported)
        self.functions = function_names(plan, Unsupported)
        self.tables = tables
        self.checks = checks_of(guards)
        self.inspects = False
        """The plan is translated to be looked at, not run (`plan_fallbacks`):
        an as-of join with a tolerance is then written in its form whatever
        checks the translation carries, since the run decides that itself."""
        self.asof: dict[int, dict] = {}
        """The plan's as-of joins (`sverify.engines.plan.asof_joins`), by `id`
        of their join's node: `asof_join` runs each as `join_asof`."""

    def read_asof(self, top: dict, sites: Sequence[dict]) -> None:
        """Note the joins of the plan's as-of joins, below its root's input
        `top`: under a site's node, which the checker names by its path, the
        first join down its inputs. A site has only one-input nodes above its
        join (the ranking, the filter, projections).

        Raises:
            Unsupported: A site's join is not in the plan as read here.
        """
        for site in sites:
            node = _plan_read.rel_at(top, site.get("json_path") or [])
            while node is not None and "join" not in node:
                body = next(iter(node.values()), None) if len(node) == 1 else None
                node = body.get("input") if isinstance(body, dict) else None
            if not isinstance(node, dict):
                raise Unsupported(
                    "asof_join is not run on Polars: the translation does not find the as-of "
                    f"join in the plan; {ASOF_EXITS}"
                )
            self.asof[id(node)] = site

    def guard(self, lf: pl.LazyFrame, vals: list[Val]) -> pl.LazyFrame:
        return guard(lf, vals, self.checks)

    def exprs(self, dtypes: list[DType], binds: Binds | None = None) -> Exprs:
        return Exprs(self.functions, dtypes, binds=binds)

    @staticmethod
    def bound(lf: pl.LazyFrame, binds: Binds) -> pl.LazyFrame:
        """`lf` with the columns `Exprs.bind` added, one step each, since a later one
        may read an earlier one."""
        for name, e in binds:
            lf = lf.with_columns(e.alias(name))
        return lf

    def rel(self, j: dict) -> Frame:
        kinds = [
            "read", "filter", "project", "cross", "join", "fetch", "set", "sort", "aggregate",
            "extensionSingle",
        ]  # fmt: skip
        found = [k for k in kinds if k in j]
        if len(found) != 1 or len(j) != 1:
            raise Unsupported(f"unsupported relation {json.dumps(j)[:80]}")
        kind = found[0]
        r = j[kind]
        if (site := self.asof.get(id(j))) is not None:
            lf, dtypes = self.asof_join(r, site)
        else:
            lf, dtypes = getattr(self, kind)(r)
        emit = r.get("common", {}).get("emit")
        if emit is not None:
            mapping = [int(i) for i in emit.get("outputMapping", [])]
            for i in mapping:
                if i >= len(dtypes):
                    raise Unsupported(f"emit refers to column {i} of {len(dtypes)}")
            lf = lf.select([pl.col(col(i)).alias(col(k)) for k, i in enumerate(mapping)])
            dtypes = [dtypes[i] for i in mapping]
        elif "common" in r and r["common"]:
            raise Unsupported(f"unsupported RelCommon {json.dumps(r['common'])}")
        return lf, dtypes

    def extensionSingle(self, r: dict) -> Frame:  # noqa: N802 - the relation's name
        """`Rel.unnest`: one row per element of the list in a column, in its
        place; none for an empty list or NULL (Polars' `explode` would give a
        row of NULL for those)."""
        d = r.get("detail", {})
        if d.get("@type") != "type.googleapis.com/sverify.Unnest" or d.get("keepEmpty"):
            raise Unsupported(f"unsupported ExtensionSingleRel {json.dumps(d)[:80]}")
        lf, dtypes = self.rel(r["input"])
        c = int(d.get("column", 0))
        t = dtypes[c] if c < len(dtypes) else None
        if not isinstance(t, pl.List):
            raise Unsupported(f"UNNEST of column {c} of type {t}")
        # `explode` gives a NULL row for a NULL list and none for `[]`
        # (polars-explode): the filter drops both, as UNNEST does.
        lf = lf.filter(pl.col(col(c)).list.len() > 0).explode(col(c))
        inner: Any = t.inner
        return lf, [*dtypes[:c], materialize(inner), *dtypes[c + 1 :]]

    def read(self, r: dict) -> Frame:
        for k in ("filter", "bestEffortFilter", "projection"):
            if k in r:
                raise Unsupported(f"ReadRel.{k} is not in Lean's written form")
        schema = r.get("baseSchema", {})
        raw = schema.get("struct", {}).get("types", [])
        # An opaque column (D67) is read as the table has it: the plan carries it.
        opaque = [_plan_read.holds_opaque(t) for t in raw]
        types = read_types(schema)
        if "namedTable" in r:
            name = ".".join(r["namedTable"]["names"])
            if name not in self.tables:
                raise KeyError(f"no data for table {name!r}")
            src = self.tables[name]
            if isinstance(src, pa.Table):
                src = pl.from_arrow(src)
            assert isinstance(src, pl.DataFrame | pl.LazyFrame)
            lf = src.lazy()
            if len(lf.collect_schema().names()) != len(types):
                # A plan reads the columns it mentions (a struct it never uses is left
                # out of it): the table's others are not read.
                names = top_level_names(schema)
                missing = [n for n in names if n not in lf.collect_schema().names()]
                if missing:
                    raise Unsupported(
                        f"table {name} has {len(lf.collect_schema().names())} columns, "
                        f"the plan {len(types)}"
                    )
                lf = lf.select(names)
            lf = positional(lf)
            have = list(lf.collect_schema().dtypes())
            types = [h if o else w for h, w, o in zip(have, types, opaque, strict=True)]
            lf = lf.select(
                [
                    conform(pl.col(col(i)), h, w, f"{name} column {i}").alias(col(i))
                    for i, (h, w) in enumerate(zip(have, types, strict=True))
                ]
            )
            return lf, types
        if "virtualTable" in r:
            return self.values(r["virtualTable"], len(types))
        raise Unsupported(f"unsupported read {json.dumps(r)[:80]}")

    def values(self, v: dict, arity: int) -> Frame:
        if "values" in v:
            raise Unsupported("the deprecated VirtualTable.values encoding is not written by Lean")
        if arity == 0:
            # A frame without columns has no rows in Polars, so `SELECT 1 + 1`'s
            # one row would vanish.
            raise Unsupported("a relation without columns (a plan that reads no table)")
        rows = []
        for row in v.get("expressions", []):
            fields = row.get("fields", [])
            if len(fields) != arity:
                raise Unsupported(f"virtual table row has {len(fields)} fields, not {arity}")
            vals = []
            for f in fields:
                if "literal" not in f:
                    raise Unsupported("virtual table fields must be literals")
                vals.append(literal(f["literal"]))
            rows.append(vals)
        dtypes: list[DType] = []
        for i in range(arity):
            t: DType = pl.Null
            for row in rows:
                t = unify(t, row[i][1], f"virtual table column {i}")
            dtypes.append(materialize(t))
        data = {
            col(i): pl.Series([row[i][0] for row in rows], dtype=pl.Int64 if dt in INTEGRAL else dt)
            for i, dt in enumerate(dtypes)
        }
        lf = pl.LazyFrame(data).with_columns(
            [pl.col(col(i)).cast(dt) for i, dt in enumerate(dtypes)]
        )
        return lf, dtypes

    def filter(self, r: dict) -> Frame:
        lf, dtypes = self.rel(r["input"])
        binds: Binds = []
        cond = self.exprs(dtypes, binds)(r["condition"])
        if cond.dtype not in (pl.Boolean, pl.Null):
            raise Unsupported(f"filter condition of type {cond.dtype}")
        lf = self.guard(self.bound(lf, binds), [cond]).filter(is_true(cond.expr))
        return lf.drop([name for name, _ in binds]), dtypes

    def project(self, r: dict) -> Frame:
        lf, dtypes = self.rel(r["input"])
        es = r.get("expressions", [])
        wins = [e for e in es if "windowFunction" in e]
        if wins:
            if len(wins) != len(es):
                raise Unsupported("a project mixing window functions and scalars is not written")
            return self.window(lf, dtypes, [e["windowFunction"] for e in es])
        binds: Binds = []
        ex = self.exprs(dtypes, binds)
        new = [ex(e) for e in es]
        # An untyped NULL column stays untyped, so that a union can type it
        # (an outer join's padding meets the right side's columns there).
        out = [v.dtype for v in new]
        n = len(dtypes)
        # Every expression is evaluated on every row, used later or not.
        lf = self.guard(self.bound(lf, binds), new).with_columns(
            [
                v.expr.cast(t).alias(col(n + k))
                for k, (v, t) in enumerate(zip(new, out, strict=True))
            ]
        )
        return lf.drop([name for name, _ in binds]), dtypes + out

    def window(self, lf: pl.LazyFrame, dtypes: list[DType], ws: list[dict]) -> Frame:
        """`Rel.window`: sort stably by the keys (NULLs placed per key), then
        each row sees its partition's rows before and after it."""
        ex = self.exprs(dtypes)
        part, sorts = ws[0].get("partitions", []), ws[0].get("sorts", [])
        for w in ws:
            if w.get("partitions", []) != part or w.get("sorts", []) != sorts:
                raise Unsupported("window functions in one project must share PARTITION/ORDER BY")
        lf = self.sorted(lf, ex, sorts)
        keys = [ordered(v.expr, v.dtype) for v in (self.column(ex, p) for p in part)]
        n = len(dtypes)
        new, out = [], []
        framed: list[tuple[int, WindowSpec]] = []
        for k, w in enumerate(ws):
            name = ex.function(w.get("functionReference"))
            args = [a["value"] for a in w.get("arguments", [])]
            if name == "row_number" and not args:
                # A running count, which streams; a bare `int_range` does not.
                e: pl.Expr = pl.repeat(1, pl.len(), dtype=pl.Int64).cum_sum()
                t: DType = pl.Int64
            elif name in ("lag", "lead") and 1 <= len(args) <= 3:
                arg = self.column(ex, args[0])
                c, t = arg.expr, arg.dtype
                offset = 1
                if len(args) > 1:
                    if "literal" not in args[1] or literal(args[1]["literal"])[1] != pl.Int64:
                        raise Unsupported(f"{name} offsets must be integer literals")
                    offset = literal(args[1]["literal"])[0]
                    if offset < 0:
                        raise Unsupported(f"negative {name} offset")
                default = pl.lit(None, t)
                if len(args) > 2:
                    if "literal" not in args[2]:
                        raise Unsupported(f"{name} defaults must be literals")
                    v, dt = literal(args[2]["literal"])
                    unify(t, dt, f"{name} default")
                    default = relabel(lit_expr(v, t if dt == pl.Null else dt), dt, t)
                e = c.shift(offset if name == "lag" else -offset, fill_value=default)
            else:
                spec = self.window_spec(ex, name, args, w, dtypes, sorts)
                framed.append((n + k, spec))
                out.append(spec.dtype)
                continue
            new.append((e.over(keys) if keys else e).cast(materialize(t)).alias(col(n + k)))
            out.append(materialize(t))
        lf = lf.with_columns(new)
        if framed:
            win = Windows(lf, dtypes + out, keys, self.sort_specs(ex, sorts), restore=self.sequence)
            outs = {o: win.value(f).cast(f.dtype) for o, f in framed}
            win.lf = self.guard(win.lf, [Val(pl.lit(None), pl.Null, tuple(win.issues))])
            lf = win.finish(outs)
        return lf, dtypes + out

    def sort_specs(self, ex: Exprs, sorts: list[dict]) -> list[tuple[int, bool, bool]]:
        """`(column, desc, nulls_first)` of each sort key."""
        out: list[tuple[int, bool, bool]] = []
        for s in sorts:
            if "selection" not in s["expr"]:
                raise Unsupported("window sort keys must be columns")
            desc, nulls_last = shims.null_order(s.get("direction"))
            out.append((ex.field(s["expr"]["selection"]), desc, not nulls_last))
        return out

    def window_spec(
        self, ex: Exprs, name: str, args: list[dict], w: dict, dtypes: list[DType], sorts: list
    ) -> WindowSpec:
        """A window function `Windows` computes (`WinFn.valueIn`)."""

        def int_arg(j: dict, what: str) -> int:
            if "literal" not in j or literal(j["literal"])[1] != pl.Int64:
                raise Unsupported(f"{what} must be an integer literal")
            v = literal(j["literal"])[0]
            if v <= 0:
                raise Unsupported(f"{what} must be positive")
            return v

        frame = window_frame(w)
        if name in ("rank", "dense_rank", "percent_rank", "cume_dist") and not args:
            t = pl.Float64 if name in ("percent_rank", "cume_dist") else pl.Int64
            return WindowSpec(name, t)
        if name == "ntile" and len(args) == 1:
            return WindowSpec(name, pl.Int64, n=int_arg(args[0], "NTILE's buckets"))
        if name in ("first_value", "last_value", "nth_value"):
            c = self.column(ex, args[0])
            n = int_arg(args[1], "NTH_VALUE's n") if name == "nth_value" else 0
            idx = ex.field(args[0]["selection"])
            return WindowSpec(name, materialize(c.dtype), col=idx, n=n, frame=frame)
        if name in ("variance", "std_dev") and len(args) == 1:
            # `varOf` over the frame (#54, D30), integers converted to double.
            a = args[0]
            sel = a["cast"]["input"] if "cast" in a else a
            if "selection" not in sel or dtypes[ex.field(sel["selection"])] not in (
                pl.Float64,
                pl.Int64,
            ):
                raise Unsupported(f"{name} over a window takes a double or integer column")
            pop = any(
                o.get("name") == "distribution" and o.get("preference", [None])[0] == "POPULATION"
                for o in w.get("options", [])
            )
            fn = ("var" if name == "variance" else "std") + ("_pop" if pop else "_samp")
            return WindowSpec(
                "agg", pl.Float64, agg=fn, col=ex.field(sel["selection"]), frame=frame
            )
        if name == "string_agg" and len(args) == 2:
            # A constant separator (`Parse.parseMeasure`, #55), the frame in the
            # window's order.
            sep = args[1].get("literal", {}).get("string")
            if sep is None or "selection" not in args[0]:
                raise Unsupported(
                    "string_agg over a window takes a column and a constant separator"
                )
            idx = ex.field(args[0]["selection"])
            return WindowSpec("agg", pl.String, agg="concat", col=idx, frame=frame, sep=sep)
        if name in ("count", "sum", "avg", "min", "max") and len(args) <= 1:
            if not args:
                return WindowSpec("agg", pl.Int64, agg="count", col=None, frame=frame)
            a = args[0]
            itof = "cast" in a and "selection" in a["cast"].get("input", {})
            sel = a["cast"]["input"] if itof else a
            if "selection" not in sel and "literal" not in sel:
                raise Unsupported("window aggregates of expressions are not supported")
            if "literal" in sel:
                return WindowSpec("agg", pl.Int64, agg="count", col=None, frame=frame)
            idx = ex.field(sel["selection"])
            t = dtypes[idx]
            fn = {"sum": "fsum" if t == pl.Float64 or itof else "sum"}.get(name, name)
            if name == "avg" and not itof and t == pl.Int64 and _int_output(w):
                fn = "iavg"
            if is_decimal(t) and not itof:
                # A decimal `SUM` has ten more digits (#27); Lean writes a
                # windowed `AVG` as `sverify_decimal_div` of `SUM` and `COUNT`.
                if name == "sum":
                    dsum = pl.Decimal(*sum_digits((t.precision, t.scale)))  # pyrefly: ignore
                    return WindowSpec("agg", dsum, agg="dsum", col=idx, frame=frame)
                if name not in ("count", "min", "max"):
                    raise Unsupported(f"{name} of a DECIMAL over a window is not supported")
            if name in ("min", "max") and t == pl.Float64 and not itof:
                # By the codes' order: NaN the greatest double, one zero.
                fn = "f" + name
            out = {"count": pl.Int64, "sum": pl.Int64, "fsum": pl.Float64, "avg": pl.Float64,
                   "fmin": pl.Float64, "fmax": pl.Float64, "iavg": pl.Int64,
                   "bit_and": pl.Int64, "bit_or": pl.Int64, "bit_xor": pl.Int64}  # fmt: skip
            return WindowSpec("agg", out.get(fn, materialize(t)), agg=fn, col=idx, frame=frame)
        raise Unsupported(f"unsupported window function {name}/{len(args)}")

    def sorted(self, lf: pl.LazyFrame, ex: Exprs, sorts: list[dict]) -> pl.LazyFrame:
        """`mergeSort (sortLe keys)`: stable, each key with its direction and
        NULL placement, values in `Value.le` order (strings by code point,
        which is UTF-8 byte order, as Polars sorts them)."""
        by, desc, nulls_last = [], [], []
        for s in sorts:
            d = shims.null_order(s.get("direction"))
            key = self.sort_column(ex, s)
            by.append(ordered(key.expr, key.dtype))
            desc.append(d[0])
            nulls_last.append(d[1])
        if not by:
            return lf
        return lf.sort(
            by,
            descending=desc,
            nulls_last=nulls_last,
            **(shims.tie_order() if self.sequence else {}),
        )

    def sort(self, r: dict) -> Frame:
        """`Rel.orderBy`."""
        lf, dtypes = self.rel(r["input"])
        return self.sorted(lf, self.exprs(dtypes), r.get("sorts", [])), dtypes

    def aggregate(self, r: dict) -> Frame:
        """`Rel.distinct` (a grouping by every column in order, no measures) or
        `Rel.aggregate` (`aggregateEval`): one row per distinct key, in order
        of first occurrence, or exactly one row without grouping expressions.
        Keys are equal as `Value`s: NULLs equal, doubles by their codes."""
        lf, dtypes = self.rel(r["input"])
        n = len(dtypes)
        # The grouping keys and measures read their bound columns on the input, before
        # the grouping drops them.
        binds: Binds = []
        ex = self.exprs(dtypes, binds)
        top = r.get("groupingExpressions", [])
        groupings = r.get("groupings", [])
        measures = r.get("measures", [])
        if len(groupings) > 1:
            raise Unsupported("grouping sets are not in Lean's written form")
        if groupings:
            refs = [int(k) for k in groupings[0].get("expressionReferences", [])]
            if any(k >= len(top) for k in refs):
                raise Unsupported("grouping expression out of range")
            group_js = [top[k] for k in refs]
        elif measures:
            group_js = []
        else:
            raise Unsupported("an aggregate without groupings needs measures")
        groups = [ex(g) for g in group_js]
        fields = [ex.field(g["selection"]) if "selection" in g else -1 for g in group_js]
        if not measures and fields == list(range(n)):
            return self.distinct(lf, dtypes)
        ms = [self.measure(m, ex) for m in measures]
        # Grouping expressions and every measure's argument and filter are
        # evaluated on every input row (`Rel.HasIssue`).
        lf = self.guard(self.bound(lf, binds), [*groups, *(v for m in ms for v in m.vals)])
        keys = [f"__sv_g{k}" for k in range(len(groups))]
        multiset = not self.sequence
        lf = lf.with_columns(
            [ordered(g.expr, g.dtype).alias(k) for g, k in zip(groups, keys, strict=True)]
            + ([] if multiset else [g.expr.alias(f"__sv_v{k}") for k, g in enumerate(groups)])
            + [m.values.alias(f"__sv_m{j}") for j, m in enumerate(ms)]
            + [
                ordered(key.expr, key.dtype).alias(f"__sv_m{j}_k{i}")
                for j, m in enumerate(ms)
                for i, (key, _, _) in enumerate(m.sorts)
            ]
        )
        # Native aggregations (`Measure.native`), and the lists of values
        # the others compute their measure from (`Measure.result`).
        values, aggs = [], []
        natives = [m.native(f"__sv_m{j}") for j, m in enumerate(ms)]
        for j, m in enumerate(ms):
            if (nat := natives[j]) is not None:
                aggs += [e.alias(k) for k, e in nat.aggs.items()]
                continue
            v = pl.col(f"__sv_m{j}")
            if m.sorts:
                # `Measure.eval`: the group's rows in a stable sort by the keys.
                v = v.sort_by(
                    [pl.col(f"__sv_m{j}_k{i}") for i in range(len(m.sorts))],
                    descending=[d for _, d, _ in m.sorts],
                    nulls_last=[n for _, _, n in m.sorts],
                    maintain_order=True,
                )
            v = v.drop_nulls()
            if m.distinct:
                # The first of equal values, in order (`dedup`).
                key = _float_key(v) if m.arg.dtype == pl.Float64 else v
                v = key.unique(maintain_order=True)
            if m.fn == "qcont":
                # Sorted once here, NaN last (polars-nan-order): `neighbours` reads it.
                v = v.cast(pl.Float64).sort()
            values.append(v)
        if groups and values and (bad := [m.fn for m in ms if m.fn in _STREAMED_ONLY]):
            # A list per group puts the whole grouping on the in-memory engine
            # (`ALLOWED_FALLBACKS`), whose double sums are Kahan's
            # (polars-sum-float) and whose variances its own (polars-var-std),
            # which `sum_order` and `stat_algo` do not allow (#2411, #2507).
            raise Unsupported(
                f"{bad[0]} of doubles beside a list in one Polars grouping, which "
                "Polars runs on the in-memory engine (polars-exec-streaming-fallback)"
            )
        if groups and multiset:
            # A bag: the groups in any order, each key the class's canonical
            # value (`ordered`), with no row index and no `first()` per group.
            out = lf.group_by(keys).agg(values + aggs)
        elif groups:
            firsts = [pl.col(f"__sv_v{k}").first() for k in range(len(groups))]
            out = lf.group_by(keys, maintain_order=True).agg(firsts + values + aggs)
        else:
            out = lf.select([v.implode() for v in values] + aggs)
        # The issues of whole groups: an integer `SUM` that leaves 64 bits, …
        out = self.guard(out, [
            Val(pl.lit(None), pl.Null, tuple(issue(f, k, msg) for f, k, msg in nat.flags))
            for nat in natives if nat is not None
        ] + [
            Val(pl.lit(None), pl.Null, tuple(
                issue(f, k, msg) for f, k, msg in m.flags(pl.col(f"__sv_m{j}"))
            ))
            for j, (m, nat) in enumerate(zip(ms, natives, strict=True)) if nat is None
        ])  # fmt: skip
        out = out.select(
            [
                pl.col(keys[k] if multiset else f"__sv_v{k}").alias(col(k))
                for k in range(len(groups))
            ]
            + [
                (m.result(pl.col(f"__sv_m{j}")) if nat is None else nat.result).alias(
                    col(len(groups) + j)
                )
                for j, (m, nat) in enumerate(zip(ms, natives, strict=True))
            ]
        )
        return out, [materialize(g.dtype) for g in groups] + [m.dtype for m in ms]

    @staticmethod
    def distinct(lf: pl.LazyFrame, dtypes: list[DType]) -> Frame:
        """`dedup`: the first of each set of equal rows, in order. Under
        `rows="multiset"` too: on homelab `keep="any"` without the order was
        slower (`scripts/bench/bench_ordinal.py`)."""
        n = len(dtypes)
        keys = [f"__sv_key{i}" for i in range(n)]
        return (
            lf.with_columns(
                [
                    ordered(pl.col(col(i)), t).alias(k)
                    for i, (t, k) in enumerate(zip(dtypes, keys, strict=True))
                ]
            )
            .unique(subset=keys, keep="first", maintain_order=True)
            .select([col(i) for i in range(n)]),
            dtypes,
        )

    def measure(self, j: dict, ex: Exprs) -> Measure:
        """A `Measure` as Lean writes it: one argument, `DISTINCT` or `ALL`, and
        an optional `FILTER`."""
        m = j.get("measure", {})
        name = ex.function(m.get("functionReference"))
        if m.get("sorts") and name not in ("array_agg", "string_agg", "first", "last", "mode"):
            raise Unsupported(f"ordered aggregates are not supported: {name}")
        invocation = m.get("invocation", "AGGREGATION_INVOCATION_ALL")
        if invocation not in ("AGGREGATION_INVOCATION_ALL", "AGGREGATION_INVOCATION_DISTINCT"):
            raise Unsupported(f"unsupported aggregate invocation {invocation}")
        args = [a["value"] for a in m.get("arguments", [])]
        sep = None
        if name == "string_agg" and len(args) == 2:
            # A constant separator (`Parse.parseMeasure`, #55).
            sep = args.pop().get("literal", {}).get("string")
            if sep is None:
                raise Unsupported("string_agg needs a constant separator")
        q = (0, 1)
        if name in ("quantile_disc", "quantile_cont") and len(args) == 2:
            q = _fraction(args.pop())
        elif name == "median":
            q = (1, 2)
        if name in _PAIR_NAMES and len(args) == 2:
            return self.pair_measure(j, name, args, ex, invocation)
        if len(args) != 1:
            raise Unsupported(f"{name} takes one argument in Lean's written form")
        if name == "mode" and not _by_value(m, args[0]):
            raise Unsupported(
                "mode() sorted by anything but its own value, ascending, is not supported "
                "on Polars: sort the MODE by its own value ascending"
            )
        arg = ex(args[0])
        cond = ex(j["filter"]) if "filter" in j else None
        if cond is not None and cond.dtype not in (pl.Boolean, pl.Null):
            raise Unsupported(f"aggregate filter of type {cond.dtype}")
        t = arg.dtype
        # The types sorted as `Value.le` sorts them; doubles too, NaN last.
        sortable = t in (pl.Int64, pl.Float64, pl.String, pl.Boolean, US, NS, INSTANT, pl.Date)
        sortable = sortable or is_decimal(t)
        fn: str | None = None
        if name == "count":
            fn = "count"
        elif name == "sum" and t in (pl.Int64, pl.Float64):
            fn = "sum" if t == pl.Int64 else "fsum"
        elif name in ("sum", "avg") and is_decimal(t):
            # `SUM` has ten more digits, `AVG` four more and four more places
            # (`Measure.kind`, `decimalAvgs`, #27).
            if name == "avg" and t.precision + 4 > DEC_DIGITS:  # pyrefly: ignore
                raise Unsupported("AVG of a DECIMAL of more than 34 digits is not supported")
            fn = "dsum" if name == "sum" else "davg"
        elif name == "avg" and t == pl.Float64:
            fn = "avg"
        elif name in ("variance", "std_dev") and t == pl.Float64:
            pop = any(
                o.get("name") == "distribution" and o.get("preference", [None])[0] == "POPULATION"
                for o in m.get("options", [])
            )
            fn = ("var" if name == "variance" else "std") + ("_pop" if pop else "_samp")
        elif name == "avg" and t == pl.Int64 and _int_output(m):
            fn = "iavg"
        elif name in ("min", "max") and sortable:
            # Doubles skip NaN in Polars's own `min` and `max` (polars-min-max-nan).
            fn = "f" + name if t == pl.Float64 else name
        elif name == "array_agg" and t in (pl.Int64, pl.Float64, pl.String, pl.Boolean):
            fn = "collect"
        elif name in ("first", "last"):
            fn = name
        elif name == "string_agg" and sep is not None and t in (pl.String, pl.Null):
            fn = "concat"
        elif name in ("bit_and", "bit_or", "bit_xor") and t == pl.Int64:
            fn = name
        elif name in ("quantile_disc", "mode") and sortable:
            fn = "qdisc" if name == "quantile_disc" else name
        elif name in ("quantile_cont", "median") and t in (pl.Int64, pl.Float64):
            fn = "qcont"
        if fn is None:
            raise Unsupported(f"unsupported aggregate {name} of {t}")
        sorts = [
            (self.sort_column(ex, s), *shims.null_order(s.get("direction")))
            for s in m.get("sorts", [])
        ]
        distinct = invocation == "AGGREGATION_INVOCATION_DISTINCT"
        # A `MODE`'s sort decided it above; the native mode reads no keys.
        keys = () if fn == "mode" else tuple(sorts)
        return Measure(fn, arg, distinct, cond, keys, sep or "", q)

    @staticmethod
    def pair_measure(j: dict, name: str, args: list[dict], ex: Exprs, invocation: str) -> Measure:
        """`COVAR_SAMP`, `COVAR_POP` and `CORR` of two doubles (`Parse.parseMeasure`,
        #54): the argument is the pair, a struct that is NULL where a side is."""
        if invocation == "AGGREGATION_INVOCATION_DISTINCT":
            raise Unsupported(f"a DISTINCT {name} is not supported")
        x, y = ex(args[0]), ex(args[1])
        if x.dtype != pl.Float64 or y.dtype != pl.Float64:
            raise Unsupported(f"{name} of {x.dtype} and {y.dtype}: Lean pairs two doubles")
        cond = ex(j["filter"]) if "filter" in j else None
        if cond is not None and cond.dtype not in (pl.Boolean, pl.Null):
            raise Unsupported(f"aggregate filter of type {cond.dtype}")
        # The filter goes into the sides: a struct's own NULL is not read by its fields.
        whole = x.expr.is_not_null() & y.expr.is_not_null()
        if cond is not None:
            whole = whole & is_true(cond.expr)
        pair = pl.struct(x=pl.when(whole).then(x.expr), y=pl.when(whole).then(y.expr))
        arg = Val(pair, pl.Struct({"x": pl.Float64, "y": pl.Float64}), issues(x, y))
        return Measure(_PAIR_NAMES[name], arg, False, cond)

    def sort_column(self, ex: Exprs, s: dict) -> Val:
        """The key column of a sort field. A list or struct key is refused, as
        the checker's `Epsilon.mayListKind` refuses it: Polars orders a NULL
        element or field lowest (polars-list-order-2), the reference greatest
        (#209, #3004, #3098)."""
        key = self.column(ex, s["expr"])
        if nested(key.dtype):
            raise Unsupported(
                "sort keys with lists or structs are not supported on Polars (#3004, #3098)"
            )
        return key

    @staticmethod
    def column(ex: Exprs, j: dict) -> Val:
        if "selection" not in j:
            raise Unsupported("window partitions, sort keys and arguments must be columns")
        return ex(j)

    def pair(self, r: dict) -> tuple[pl.LazyFrame, pl.LazyFrame, list[DType], int]:
        left, lt = self.rel(r["left"])
        right, rt = self.rel(r["right"])
        n = len(lt)
        right = right.rename({col(i): col(n + i) for i in range(len(rt))})
        return left, right, lt + rt, n

    def cross(self, r: dict) -> Frame:
        left, right, dtypes, _ = self.pair(r)
        return left.join(right, how="cross", maintain_order=self.join_order), dtypes

    def join(self, r: dict) -> Frame:
        """`Rel.join`, and `Rel.semi` for semi and anti joins. Equalities
        between a left and a right column become hash-join keys with NULLs
        never matching (`nulls_equal=False`, as `isTrue (eq NULL _)` is
        false); the rest of the condition filters the matches. A condition of
        keys alone is Polars's own join of that kind. Otherwise row indices
        tie each match to its left row. Under `rows="sequence"` the indices
        restore `Rel.eval`'s order."""
        how = {
            "JOIN_TYPE_INNER": "inner",
            "JOIN_TYPE_LEFT": "left",
            "JOIN_TYPE_LEFT_SEMI": "semi",
            "JOIN_TYPE_LEFT_ANTI": "anti",
        }.get(r.get("type", ""))
        if how is None:
            raise Unsupported(f"unsupported join type {r.get('type')}")
        if "postJoinFilter" in r:
            raise Unsupported("JoinRel.postJoinFilter is not supported")
        left, right, dtypes, n = self.pair(r)
        ex = self.exprs(dtypes)
        cond = r.get("expression", {"literal": {"boolean": True}})
        keys_l, keys_r, rest = [], [], []
        for c in self.conjuncts(cond, ex):
            pair = self.equi_key(c, ex, dtypes, n)
            if pair is None:
                rest.append(c)
            elif not any(
                pair[0].meta.eq(kl) and pair[1].meta.eq(kr)
                for kl, kr in zip(keys_l, keys_r, strict=True)
            ):
                # The same equality twice (`a = b AND a = b`) is one key: Polars
                # refuses to join on a pair of columns twice.
                keys_l.append(pair[0])
                keys_r.append(pair[1])
        left = left.with_row_index(_LEFT)
        right = right.with_row_index(_RIGHT)
        # Polars's own left, semi or anti join reads each input once.
        native = bool(keys_l) and not rest
        if how != "inner" and not native:
            # `left` is read twice below, and `_LEFT` must name the same row in
            # both: without the cache each read numbers the rows in the order the
            # joins under it give that time (`maintain_order="none"`, #3072), and
            # each read computes the subplan again (polars-exec-shared-subplan).
            left = left.cache()
        if keys_l:
            matches = left.join(
                right,
                left_on=keys_l,
                right_on=keys_r,
                how="left" if native and how == "left" else "inner",
                nulls_equal=False,
                coalesce=False,
                maintain_order=self.join_order,
            )
        else:
            matches = left.join(right, how="cross", maintain_order=self.join_order)
        if rest:
            # The rest of the condition, as one `and3` evaluated on every match.
            conds = [ex(c) for c in rest]
            for c in conds:
                if c.dtype not in (pl.Boolean, pl.Null):
                    raise Unsupported(f"join condition of type {c.dtype}")
            on = conds[0].expr
            for c in conds[1:]:
                on = and3(on, c.expr)
            matches = self.guard(matches, conds).filter(is_true(on))
        if how in ("semi", "anti"):
            # `Rel.semi`: the left rows with (`anti`: without) a match, in order.
            order: Literal["left", "none"] = "left" if self.sequence else "none"
            if native:
                kept = left.join(
                    right,
                    left_on=keys_l,
                    right_on=keys_r,
                    how=how,
                    nulls_equal=False,
                    maintain_order=order,
                )
            else:
                kept = left.join(
                    matches.select(_LEFT).unique(), on=_LEFT, how=how, maintain_order=order
                )
            if self.sequence:
                kept = kept.sort(_LEFT, maintain_order=True)
            return kept.select([col(i) for i in range(n)]), dtypes[:n]
        cols = [col(i) for i in range(len(dtypes))]
        if how == "left" and not native:
            # One read of the matches: a left join of the rows to them on the row index,
            # NULLs for the right columns of a row without one. Reading them twice (an
            # anti join, then a union) makes Polars cache them and fuse the filter into a
            # nested-loop join below the `guard`, which then never sees a pair the
            # condition rejects (#1857).
            right_cols = [col(i) for i in range(n, len(dtypes))]
            matches = left.join(
                matches.select(_LEFT, _RIGHT, *right_cols),
                on=_LEFT,
                how="left",
                maintain_order=self.join_order,
            )
        if not self.sequence:
            return matches.select(cols), dtypes
        ordered_rows = matches.sort([_LEFT, _RIGHT], nulls_last=True, maintain_order=True)
        return ordered_rows.select(cols), dtypes

    def asof_join(self, r: dict, site: dict) -> Frame:
        """The join of a builder's as-of join (`Rel.asofSite`,
        `sverify.engines.plan.asof_joins`) as Polars's own `join_asof` (#3824,
        ruling 424; polars-join-asof): each left row with the right row of its
        keys that has the greatest `on` at or before its own, where the plan's
        range join would pair it with every earlier row of its keys. Above the
        join the site has only its ranking and the filter that keeps the
        latest match, which then find one match per left row.

        Both sides are sorted by `on` here, and Polars's sortedness check stays
        on. Keys and `on` compare as the model's values do (`ordered`: one
        zero, one NaN). A right row with a NULL `on` matches nothing and is
        filtered first; a NULL key or a NULL left `on` matches nothing in
        `join_asof` itself. A marker column on the right says which left rows
        have a match, since a matched row's own columns may all be NULL: an
        inner join keeps those rows.

        A tolerance (`site["tolerance"]`, `AsofSite.tolerance`) is the rest of
        the condition, checked on the pair `join_asof` matched, the match
        tested first: the latest earlier row is within the tolerance or none
        is. A left join sets the right columns to NULL where it is not TRUE.
        `join_asof`'s own `tolerance=` is not used: it differs at a negative
        tolerance. The form runs only where none of the run's checks is an
        issue of the condition (`Translator.checks`: the checker found the
        plan free of them), so nothing in it can raise (ruling 424, amendment
        E). It is the form `AsofSite.tolerated` states, for a site the checker
        reads as the builder's ranking with the bound and the `on` column
        numbers of one kind (`ranked`, `tolerance_kinded`), and
        `Rel.tolerateSites_refines` proves that it refines the plan (#3833).

        Raises:
            Unsupported: A key or the `on` column has a type `join_asof` is not
                probed on, or the join has a tolerance and the run carries a
                check of it. Sverify runs no as-of join it built as a pairwise
                join.
        """
        unread = Unsupported(
            "asof_join is not run on Polars: the translation does not read the plan as the "
            f"as-of join it is; {ASOF_EXITS}"
        )
        outer = r.get("type") == "JOIN_TYPE_LEFT"
        if (
            r.get("type") not in ("JOIN_TYPE_INNER", "JOIN_TYPE_LEFT")
            or outer != bool(site.get("outer"))
            or "postJoinFilter" in r
        ):
            raise unread
        left, right, dtypes, n = self.pair(r)
        try:
            keys = [(int(a), n + int(b)) for a, b in site["keys"]]
            pairs = [*keys, (int(site["lon"]), n + int(site["ron"]))]
        except (KeyError, TypeError, ValueError):
            raise unread from None
        if any(not 0 <= a < n <= b < len(dtypes) for a, b in pairs):
            raise unread
        for k, (a, b) in enumerate(pairs):
            key = k < len(keys)
            t = dtypes[a]
            if t != dtypes[b] or not (t in ASOF or is_decimal(t) or (key and t == pl.Boolean)):
                what = "a key" if key else "the `on` column"
                types = (
                    f"{t}" if t == dtypes[b] else f"{t} on the left and {dtypes[b]} on the right"
                )
                raise Unsupported(
                    f"asof_join is not run on Polars: {what} is {types}, which its `join_asof` "
                    f"is not probed on (polars-join-asof); {ASOF_EXITS}"
                )
        lon, ron = pairs[-1]
        # Copies of the keys and of `on`, each side's under its own names:
        # `join_asof` drops the right side's `by` columns from its output.
        #
        # The two sorts below carry the result. With `by` columns Polars checks
        # no sortedness: sides in another order give other rows and no error
        # (polars-join-asof, "grid by k, sides sorted descending"). They sort by
        # the `on` copy, which orders as the reference does (`ordered`: one
        # zero, NaN greatest), NULLs first: a left row with a NULL `on` matches
        # nothing wherever it sorts, and the right side has none left.
        # `engines/polars/tests/test_polars_asof.py` runs both engines on sides
        # given descending and shuffled, and fails without either sort.
        names = [(f"{_ASOF_LEFT}{k}", f"{_ASOF_RIGHT}{k}") for k in range(len(keys))]
        if self.sequence:
            left = left.with_row_index(_LEFT)
        left = left.with_columns(
            *(
                ordered(pl.col(col(a)), dtypes[a]).alias(x)
                for (x, _), (a, _) in zip(names, keys, strict=True)
            ),
            ordered(pl.col(col(lon)), dtypes[lon]).alias(_ASOF_LEFT),
        ).sort(_ASOF_LEFT)
        right = (
            right.filter(pl.col(col(ron)).is_not_null())
            .with_columns(
                *(
                    ordered(pl.col(col(b)), dtypes[b]).alias(y)
                    for (_, y), (_, b) in zip(names, keys, strict=True)
                ),
                ordered(pl.col(col(ron)), dtypes[ron]).alias(_ASOF_RIGHT),
                pl.lit(True).alias(_RIGHT),
            )
            .sort(_ASOF_RIGHT)
        )
        matches = left.join_asof(
            right,
            left_on=_ASOF_LEFT,
            right_on=_ASOF_RIGHT,
            by_left=[x for x, _ in names] or None,
            by_right=[y for _, y in names] or None,
            strategy="backward",
            coalesce=False,
        )
        matched = pl.col(_RIGHT).is_not_null()
        if site.get("tolerance"):
            ex = self.exprs(dtypes)
            cond = r.get("expression", {"literal": {"boolean": True}})
            conds = [
                ex(c) for c in self.conjuncts(cond, ex) if self.equi_key(c, ex, dtypes, n) is None
            ]
            for c in conds:
                if c.dtype not in (pl.Boolean, pl.Null):
                    raise Unsupported(f"join condition of type {c.dtype}")
            if not self.inspects and any(i.kind.issue in self.checks for i in issues(*conds)):
                raise Unsupported(
                    "asof_join with a tolerance runs on Polars only for a plan the checker "
                    "found free of runtime errors, since the tolerance is checked on the "
                    "matched pair: state a `requires` that bounds the `on` column, so that "
                    "`on - tolerance` cannot overflow, or run it with engine='duckdb' "
                    f"({ISSUE_3833})"
                )
            if not (site.get("ranked") and site.get("tolerance_kinded")):
                # The form `Rel.tolerateSites_refines` proves (#3833): the builder's
                # ranking, the bound and the `on` column numbers of one kind (ruling
                # 424 G6, G7 and amendment H).
                raise Unsupported(
                    "asof_join is not run on Polars: its tolerance is run natively only for "
                    "`sverify.asof_join`'s ranking with the bound and the `on` column numbers "
                    f"of one kind; {ASOF_EXITS}"
                )
            on = conds[0].expr
            for c in conds[1:]:
                on = and3(on, c.expr)
            # The match first: an unmatched left row has no pair to test.
            within = matched & is_true(on)
            if outer:
                matches = matches.with_columns(
                    pl.when(within).then(pl.col(col(i))).alias(col(i))
                    for i in range(n, len(dtypes))
                )
            else:
                matches = matches.filter(within)
        elif not outer:
            matches = matches.filter(matched)
        if self.sequence:
            matches = matches.sort(_LEFT, maintain_order=True)
        return matches.select([col(i) for i in range(len(dtypes))]), dtypes

    def conjuncts(self, j: dict, ex: Exprs) -> list[dict]:
        f = j.get("scalarFunction")
        if f is not None and ex.function(f.get("functionReference")) == "and":
            return [c for a in f.get("arguments", []) for c in self.conjuncts(a["value"], ex)]
        return [j]

    def equi_key(
        self, j: dict, ex: Exprs, dtypes: list[DType], n: int
    ) -> tuple[pl.Expr, pl.Expr] | None:
        """`left col = right col` (either way round) of one type, as join keys."""
        f = j.get("scalarFunction")
        if f is None or ex.function(f.get("functionReference")) != "equal":
            return None
        args = [a["value"] for a in f.get("arguments", [])]
        if len(args) != 2 or not all("selection" in a for a in args):
            return None
        i, k = sorted(ex.field(a["selection"]) for a in args)
        if not (i < n <= k) or dtypes[i] != dtypes[k]:
            return None
        return ordered(pl.col(col(i)), dtypes[i]), ordered(pl.col(col(k)), dtypes[k])

    def fetch(self, r: dict) -> Frame:
        lf, dtypes = self.rel(r["input"])

        def constant(key: str) -> int | None:
            """`offsetExpr`/`countExpr` (Lean writes integer literals), or the
            deprecated `offset`/`count`."""
            if key + "Expr" in r:
                lit = r[key + "Expr"].get("literal", {})
                if "null" in lit:
                    return None
                if "i64" not in lit:
                    raise Unsupported(f"FetchRel.{key}Expr must be an integer literal")
                return int(lit["i64"])
            return int(r[key]) if key in r else None

        offset = constant("offset") or 0
        count = constant("count")
        count = -1 if count is None else count
        if offset < 0:
            raise Unsupported("negative FetchRel offset")
        return lf.slice(offset, None if count < 0 else count), dtypes

    def set(self, r: dict) -> Frame:
        if r.get("op") != "SET_OP_UNION_ALL":
            raise Unsupported(f"unsupported set operation {r.get('op')}")
        # A left-deep chain of UNION ALLs is one concat of its leaves (#2769).
        inputs = [self.rel(i) for i in _plan_read.union_inputs(r)]
        if not inputs:
            raise Unsupported("SetRel without inputs")
        arity = len(inputs[0][1])
        if any(len(t) != arity for _, t in inputs):
            raise Unsupported("union inputs differ in arity")
        out: list[DType] = []
        for i in range(arity):
            t: DType = pl.Null
            for _, ts in inputs:
                t = unify(t, ts[i], f"union column {i}")
            out.append(t)
        frames = [
            lf.with_columns(
                [relabel(pl.col(col(i)), ts[i], t).cast(t).alias(col(i)) for i, t in enumerate(out)]
            )
            for lf, ts in inputs
        ]
        return pl.concat(frames, how="vertical"), out


def _translate(
    plan: str | dict,
    tables: Tables,
    guards: Guards = True,
    rows: Literal["sequence", "multiset"] = "sequence",
    inspects: bool = False,
) -> tuple[pl.LazyFrame, list[str]]:
    """The plan's `LazyFrame`, with its columns still positional (`c0`, `c1`,
    …) and cast to their output types, and the root's column names. Every
    entry point (`run`, `to_lazy`, `plan_fallbacks`) reads the plan through
    here, with the aggregate shims Polars's profile needs written into it by
    the checker (`sverify.engines.plan.engine_plan`, `Rel.aggShims`), so the
    translation renders the native aggregates and no path runs without them."""
    from sverify.engines.plan import asof_joins, engine_plan

    text = engine_plan(plan if isinstance(plan, str) else json.dumps(plan), "polars")
    p = json.loads(text)
    roots = [r["root"] for r in p.get("relations", []) if "root" in r]
    if len(roots) != 1:
        raise Unsupported("plan must have exactly one root relation")
    translator = Translator(p, tables, guards, rows)
    translator.inspects = inspects
    # The as-of joins of the plan as it is translated, each run as `join_asof`.
    translator.read_asof(roots[0]["input"], asof_joins(p))
    lf, dtypes = translator.rel(roots[0]["input"])
    names = roots[0].get("names") or [col(i) for i in range(len(dtypes))]
    if len(names) != len(dtypes):
        raise Unsupported(f"root names {names} do not match arity {len(dtypes)}")
    return lf.select([pl.col(col(i)).cast(materialize(t)) for i, t in enumerate(dtypes)]), names


def to_lazy(
    plan: str | dict,
    tables: Tables,
    *,
    guards: Guards = True,
    rows: Literal["sequence", "multiset"] = "sequence",
) -> pl.LazyFrame:
    """The `LazyFrame` for a plan in Lean's written form, over `tables`
    (by name; columns in schema order). Columns are named by `RelRoot.names`;
    a Polars frame cannot hold two columns of one name, so a plan whose root
    repeats a name (legal in SQL and Substrait) is refused here, and `run`
    names its Arrow result instead.

    `guards=False` leaves out the per-row checks for runtime issues (`guard`);
    only for a plan whose contract report is `guard_free`, on data that meets
    its preconditions (`Rel.guardFree_sound`). Integer `SUM` keeps its check.
    A collection of `Issue.name`s checks exactly those: for a plan verified
    under the reference, the issues its report assumes (`Report.assumed`:
    "SUM overflow", "overflow to infinity", #575).

    `rows` is `to_sql`'s: `"sequence"` (default) gives the rows in the order
    `Rel.eval` gives them; `"multiset"` is for a caller that reads the rows as
    a bag (a view's state), and lets an aggregate emit its groups in any
    order, each key as the canonical value of its class (`Rel.Allowed`)."""
    lf, names = _translate(plan, tables, guards, rows)
    if len(set(names)) != len(names):
        raise Unsupported(f"root names {names} repeat a name; use `run`")
    return lf.rename({col(i): name for i, name in enumerate(names)})


def collect_streaming(lf: pl.LazyFrame, **kwargs: Any) -> pl.DataFrame:
    """`lf.collect` on Polars's streaming engine, named explicitly: with
    `engine="streaming"`, Polars 2.2.0 ignores `pl.Config.set_engine_affinity`,
    `POLARS_ENGINE_AFFINITY`, `POLARS_FORCE_STREAMING` and
    `POLARS_AUTO_STREAMING` (`LazyFrame::collect_with_engine`; `auto` would pick
    by the query's laziness and those switches, polars-exec-engine). Operators the
    streaming engine lacks still run on the in-memory engine inside the
    streaming plan (`fallback_nodes`)."""
    with raising_issues():
        return lf.collect(engine="streaming", **kwargs)


#: The colour Polars's physical plan gives a node the streaming engine runs
#: on the in-memory engine (`polars-stream`'s `NodeStyle::InMemoryFallback`:
#: `InMemoryMap`, `InMemoryJoin`, `ColumnarFunction`, `Recursive`).
_FALLBACK_COLOUR = '"0.0 0.3 1.0"'
_NODE = re.compile(r'^\d+ \[label="(.*)",style=filled,fillcolor=(".*")\];$')
#: The optimizations sverify runs a plan with (`collect`). Predicate pushdown
#: would move `guard`s below the filters before them, onto rows the plan never
#: evaluates there. Common-subexpression elimination hoists an expression two
#: `when/then` branches share into a column computed on every row, so a
#: guarded cast or division would run on the rows its `CASE` excludes and
#: raise (PL-6, polars-exec-cse-hoist, polars-exec-predicate-pushdown-3).
_OPTIMIZATIONS = pl.QueryOptFlags(predicate_pushdown=False, comm_subexpr_elim=False)


@dataclass(frozen=True)
class Fallback:
    """An allowed node of a streaming plan that runs on the in-memory engine:
    an operation Polars 2.2.0 cannot stream, or sverify does not yet."""

    name: str
    kind: str
    """The node's kind (`in-memory-map`, `columnar-function`, …)."""
    pattern: str
    """A regular expression the node's label matches."""
    reason: str
    fact: str


#: The fallbacks sverify's plans may have; any other one is a regression
#: (`tests/conftest.py` checks every plan the Polars tests run).
ALLOWED_FALLBACKS: tuple[Fallback, ...] = (
    Fallback("ordered list", "in-memory-map", r"\.implode\(",
             "an order-keeping list per group (`ARRAY_AGG`): Polars 2.2.0 has no streaming "
             "reduction for `implode` with `maintain_order` (`lower_group_by.rs`)",
             "polars-exec-streaming-fallback"),
    Fallback("RANGE frame bounds", "columnar-function", r"search_sorted\(",
             "a RANGE frame with offsets and no PARTITION BY: each row's bound is a "
             "`search_sorted` over the whole sorted key, which Polars 2.2.0 runs on the "
             "in-memory engine unless it runs per partition (`over`)",
             "polars-exec-streaming-fallback"),
    Fallback("as-of join with keys", "in-memory-join", rf"left_on: {_ASOF_LEFT}\b",
             "an as-of join with `by` columns: Polars 2.2.0 streams `join_asof` only "
             "without them, and runs it over the two sorted sides in memory otherwise",
             "polars-join-asof"),
)  # fmt: skip


def fallback_nodes(lf: pl.LazyFrame) -> list[str]:
    """The nodes of `lf`'s streaming plan, as `collect` runs it, that run on
    the in-memory engine: each node's kind and label, one line each
    (`in-memory-map: AGGREGATE[…] …`)."""
    try:
        dot = lf.show_graph(
            engine="streaming",
            plan_stage="physical",
            raw_output=True,
            show=False,
            optimizations=_OPTIMIZATIONS,
        )
    except BaseException as e:  # noqa: BLE001 - pyo3's PanicException is not an Exception
        if type(e).__name__ != "PanicException":
            raise
        # Polars's formatter takes expressions of at most 65 535 characters
        # (`polars-stream`'s `fmt.rs`); the nodes are then unknown.
        return [UNINSPECTABLE]
    out = []
    for line in str(dot).splitlines():
        if (m := _NODE.match(line)) and m[2] == _FALLBACK_COLOUR:
            kind, _, label = m[1].replace("\\n", " ").partition(" ")
            out.append(f"{kind}: {label.strip()}")
    return out


#: `fallback_nodes` of a plan Polars cannot describe: no allowed fallback.
UNINSPECTABLE = "unknown: Polars cannot describe the streaming plan (an expression too long)"


def plan_fallbacks(plan: str | dict, tables: Tables, *, guards: Guards = True) -> list[str]:
    """`fallback_nodes` of a plan in Lean's written form, as `run` would run
    it over `tables`. The plan is only looked at: an as-of join with a
    tolerance is written in its form here, and the run that follows refuses it
    where it carries a check of the tolerance (`Translator.asof_join`)."""
    lf, _ = _translate(plan, tables, guards, inspects=True)
    return fallback_nodes(lf)


def disallowed_fallbacks(lf: pl.LazyFrame) -> list[str]:
    """`fallback_nodes` that no entry of `ALLOWED_FALLBACKS` covers."""
    return [
        n
        for n in fallback_nodes(lf)
        if not any(
            n.startswith(f.kind + ":") and re.search(f.pattern, n) for f in ALLOWED_FALLBACKS
        )
    ]


def collect(lf: pl.LazyFrame) -> pl.DataFrame:
    """Run a translated plan on the streaming engine (`collect_streaming`),
    without predicate pushdown and common-subexpression elimination
    (`_OPTIMIZATIONS`)."""
    return collect_streaming(lf, optimizations=_OPTIMIZATIONS)


def sink_parquet(lf: pl.LazyFrame, path: str) -> None:
    """Stream a translated plan into a Parquet file on the streaming engine,
    with `collect`'s optimizations: the result never sits in memory whole."""
    with raising_issues():
        lf.sink_parquet(path, engine="streaming", optimizations=_OPTIMIZATIONS)


def run(
    plan: str | dict,
    tables: Tables,
    *,
    guards: Guards = True,
    rows: Literal["sequence", "multiset"] = "sequence",
) -> pa.Table:
    """Run a plan in Lean's written form on Polars (`guards`, `rows`: see
    `to_lazy`). The columns are named by `RelRoot.names`, repeats included."""
    lf, names = _translate(plan, tables, guards, rows)
    return collect(lf).to_arrow().rename_columns(names)


__all__ = ["RuntimeIssue"]
