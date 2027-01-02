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
* Where Polars's native value differs from the portable profile's on inputs the
  portable semantics does not raise on, a shim of `sverify_polars.shims` gives the
  portable profile's (#444): truncating division, `ROUND`'s halves, an empty `SUM`,
  the integer `AVG`, one zero, each sort key's NULL placement and stable
  ties. `SUM` and `AVG` of a group run as Polars's own aggregations, with
  those shims; Polars adds doubles in its own order (`sum_order`:
  `SEQUENTIAL` or `ANY`, polars-sum-float-streaming), within the plan's bound
  of the portable profile's correctly rounded sum (D25).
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
  the portable profile's timestamps, 0001-01-01 to 9999-12-31 (D32).
"""

from __future__ import annotations

import contextlib
import itertools
import json
import re
import threading
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Any, Literal

import polars.selectors as cs
import pyarrow as pa

from sverify import _plan_read, _support
from sverify.engines.parts import fresh, holding
from sverify.engines.plan import (
    function_names,
    quantile_fraction,
    stop_message,
    sum_digits,
)

try:
    import polars as pl
except ImportError as e:
    raise ImportError("the Polars engine needs polars: pip install 'sverify[polars]'") from e

from sverify_polars import shims
from sverify_polars.expr import (  # the errors are re-exported: a run raises them
    _ASOF_LEFT,
    _ASOF_RIGHT,
    _LEFT,
    _RIGHT,
    ALL_GUARDS,
    ASOF,
    I64_MAX,
    I64_MIN,
    INSTANT,
    INTEGRAL,
    NO_GUARDS,
    NS,
    US,
    Binds,
    DomainError,
    DType,
    Exprs,
    InfiniteAggregate,
    InfiniteResult,
    Issue,
    RuntimeIssue,
    SumOverflow,
    Tables,
    Unsupported,
    Val,
    VarianceNaN,
    _float_key,
    and3,
    col,
    fdiv,
    i128,
    is_decimal,
    is_true,
    issue,
    issues,
    lit_expr,
    literal,
    materialize,
    nested,
    of_unscaled,
    ordered,
    physical_type,
    positional_type,
    relabel,
    type_of,
    typed,
    unify,
    unnamed,
)
from sverify_polars.expr import (
    BadCast as BadCast,
)
from sverify_polars.expr import (
    BadRegex as BadRegex,
)
from sverify_polars.expr import (
    CaseDiffers as CaseDiffers,
)
from sverify_polars.expr import (
    DivisionByZero as DivisionByZero,
)
from sverify_polars.expr import (
    IntegerOverflow as IntegerOverflow,
)
from sverify_polars.expr import (
    NegativeExponent as NegativeExponent,
)
from sverify_polars.expr import (
    NonAscii as NonAscii,
)
from sverify_polars.expr import (
    Overflow as Overflow,
)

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


@holding(lambda _: _CODES_LOCK)
def _code(i: Issue) -> int:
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


def cell(lit: dict, t: Any, where: str) -> Any:
    """A literal as a value of the nested type `t` that its table declares. A literal has no
    names for its struct's fields, and a NULL in it no type (#7039)."""
    kind, v = _plan_read.literal(lit, Unsupported)
    if kind == "null":
        return None
    if kind == "struct" and isinstance(t, pl.Struct) and len(v) == len(t.fields):
        return {f.name: cell(e, f.dtype, where) for e, f in zip(v, t.fields, strict=True)}
    if kind in ("list", "emptyList") and isinstance(t, pl.List):
        return [cell(e, t.inner, where) for e in v] if kind == "list" else []
    value, have = literal(lit)
    # The producer writes a decimal with 38 digits; Polars raises on one too long for `t`.
    wide = is_decimal(t) and is_decimal(have) and t.scale == have.scale  # pyrefly: ignore
    if have != t and not wide:
        raise Unsupported(f"{where} of {t} and {have}")
    return value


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


def _widens(have: Any, want: Any) -> bool:
    """Does `have` cast to `want` without changing a value: integers to 64
    bits, single floats to doubles, a decimal to a greater precision at the
    same scale, also as the elements of a list or the fields of a struct
    (#4359, U36; #4492, Y27)."""
    if have == want:
        return True
    if isinstance(have, pl.Decimal) and isinstance(want, pl.Decimal):
        return have.scale == want.scale and have.precision <= want.precision
    if want == pl.Int64:
        return have.is_integer() and have not in (pl.UInt64, pl.Int128)
    if want == pl.Float64:
        return have == pl.Float32
    if isinstance(have, pl.List) and isinstance(want, pl.List):
        return _widens(have.inner, want.inner)
    if isinstance(have, pl.Struct) and isinstance(want, pl.Struct):
        hf, wf = have.fields, want.fields
        return [f.name for f in hf] == [f.name for f in wf] and all(
            _widens(h.dtype, w.dtype) for h, w in zip(hf, wf, strict=True)
        )
    return False


def conform(e: pl.Expr, have: DType, want: DType, where: str) -> pl.Expr:
    """Load a table column as the model sees it: integers widened to 64 bits,
    single floats to doubles, a decimal to the plan's precision at the same
    scale, `-0.0` as `0.0`. Anything else that would change
    values is refused."""
    if have == want:
        return e
    if _widens(have, want):
        return e.cast(want)
    if want == pl.String and have == pl.Categorical:
        raise Unsupported(f"{where}: categorical strings are not supported")
    if have == pl.Null:
        return e.cast(want)
    if positional_type(have) == positional_type(want):
        return relabel(e, have, want)
    raise Unsupported(f"{where}: column has type {have}, the plan expects {want}")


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


def _without_null_skip(ex: Exprs, f: dict, arg: dict) -> dict | None:
    """The filter `f` without the `NOT arg IS NULL` the checker's shims add to it
    (`Measure.skipNulls`); None where it is that alone."""

    def call(j: dict) -> tuple[str | None, list[dict]]:
        c = j.get("scalarFunction")
        if c is None:
            return None, []
        return ex.function(c.get("functionReference")), [a["value"] for a in c["arguments"]]

    def skips(j: dict) -> bool:
        name, args = call(j)
        if name == "not":
            name, args = call(args[0])
            return name == "is_null" and args == [arg]
        return name == "is_not_null" and args == [arg]

    if skips(f):
        return None
    name, args = call(f)
    if name == "and" and len(args) == 2 and skips(args[1]):
        return args[0]
    return f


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
        """What the input's rows are guarded for: the argument on the rows the
        filter keeps (polars-filter-argument), and the filter on every row."""
        if self.filter is None:
            return [self.arg]
        keep = is_true(self.filter.expr)
        kept = tuple(replace(i, flag=i.flag & keep) for i in self.arg.issues)
        return [replace(self.arg, issues=kept), self.filter]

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
        if self.fn == "dsum":
            t = self.arg.dtype
            return pl.Decimal(*sum_digits((t.precision, t.scale)))  # pyrefly: ignore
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
        for no values (Polars's list is empty), but for the empty string of a
        `STRING_AGG`, which the checker guards in the plan (`Rel.aggShims`). Every other measure is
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
            raw = lo + (hi - lo) * fdiv(rest.cast(pl.Float64), pl.lit(float(self.q[1])))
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
        # A plain `get`, `first` or `last` below, and in `neighbours`: a group's list holds
        # one element per row, and Polars raises before a chunk of them holds the 2³² that
        # `lowering.list_element` is for (polars-list-index).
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
        if self.fn == "concat":
            return values.list.join(self.sep)
        return pl.when(values.list.len() == 0).then(None).otherwise(values)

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
        `-∞` and `+∞`, whose NaN the portable semantics raises (#561)."""
        if self.fn != "qcont":
            return ()
        lo, hi, rest = self.neighbours(values)
        both = (rest != 0) & (lo == float("-inf")) & (hi == float("inf"))
        return ((both, DomainError, "quantile_cont of -inf and +inf would make a NaN"),)

    def native(self, name: str) -> NativeAgg | None:
        """The measure as Polars's own aggregation of the column `name` (the
        argument on the kept rows), with the portable profile's shims: the
        aggregations of the input `v`, and the result read from the
        aggregated column `r` of the same name. None for `ARRAY_AGG`, whose
        list `result` reads."""
        v = r = pl.col(name)
        if self.fn in _LISTED:
            return None
        if self.distinct:
            # Integers to be summed are widened first: `unique` must be the
            # last step before the reduction for it to stream.
            wide = self.fn in ("sum", "iavg")
            v = distinct_values(v.cast(pl.Int128) if wide else v, self.arg.dtype)
        if self.fn == "sum":
            total = shims.int_sum(v)
            return NativeAgg(
                {name: total},
                pl.when(shims.sum_leaves_i64(r)).then(None).otherwise(r).cast(pl.Int64),
                ((shims.sum_leaves_i64(r), SumOverflow, "SUM leaves 64 bits"),),
            )
        if self.fn == "iavg":
            return NativeAgg({name: shims.avg_int_declared(v)}, r)
        if self.fn == "dsum":
            # Polars's exact sum, a `Decimal(38, s)` (polars-decimal-arith),
            # 0 without values, which the plan's shim reads as NULL
            # (`Rel.aggShims`); the sum's digits are those of `SUM`'s type
            # (`Measure.sumDigits`, #316).
            out = self.dtype
            p, s = self.arg.dtype.precision, self.arg.dtype.scale  # pyrefly: ignore
            digits = sum_digits((p, s))[0]
            total = f"{name}_sum"
            aggs = {total: v.sum()}
            u = pl.col(total).to_physical()
            leaves = (u.abs() >= i128(10**digits)).fill_null(False)
            flags = ((leaves, SumOverflow, f"SUM leaves DECIMAL({digits}, {s})"),)
            # NULL past the precision, where the guard raises.
            return NativeAgg(aggs, pl.col(total).cast(out, strict=False), flags)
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
                 (inf, InfiniteAggregate, _overflow(self.fn))),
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
                  _overflow("variance")),
                 # Finite values give no NaN in the reference; Polars's algorithm
                 # overflows to one (polars-var-bound): its limit, not an overflow
                 # of the reference's value.
                 (pl.col(fin) & r.is_nan(), VarianceNaN,
                  stop_message(VarianceNaN.issue, "variance"))),
            )  # fmt: skip
        if self.fn in _PAIR_FNS:
            return self.pair_native(name)
        return None

    def pair_native(self, name: str) -> NativeAgg:
        """`AggFn.cov` and `AggFn.corr` of the pairs (#54, #2540): Polars's own
        `pl.cov` and `pl.corr` (`stat_algo = SCHUBERT_GERTZ`, polars-cov,
        polars-corr-2) over the pairs with no NULL side, within the plan's bound
        of the exact moments (D30). The portable profile's NULL and NaN cases are decided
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
        spreads: tuple = ()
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
            # A spread or the product of the two outside the range where Polars's sums of
            # squares stay normal doubles (ruling 520, #5191): its value is then not the
            # correlation, and the reference's is a number.
            sx, sy = (pl.col(f"{name}_max_{z}") - pl.col(f"{name}_min_{z}") for z in "xy")
            lo, hi = _support.CORR_SPREAD_MIN, _support.CORR_SPREAD_MAX
            inside = pl.all_horizontal((z >= lo) & (z <= hi) for z in (sx, sy, sx * sy))
            outside = (pairs >= 2) & ~flat[0] & ~flat[1] & ~inside
            spreads = (
                (
                    pl.col(fin) & outside,
                    InfiniteAggregate,
                    _overflow("corr"),
                ),
            )
        else:
            aggs[name] = pl.cov(x, y, ddof=1 if self.fn == "cov_samp" else 0)
            result = shims.cov_guard(pl.col(name), pairs, self.fn == "cov_samp", has_nan)
        return NativeAgg(
            aggs,
            result,
            (
                *spreads,
                (pl.col(bad), DomainError, f"{self.fn} of an infinity would make a NaN"),
                (
                    pl.col(fin) & result.is_infinite(),
                    InfiniteAggregate,
                    _overflow("corr" if self.fn == "corr" else "covariance"),
                ),
                # For `corr`, whose spreads passed `spreads`, it has no way to fire.
                (
                    pl.col(fin) & result.is_nan(),
                    VarianceNaN,
                    stop_message(VarianceNaN.issue, "covariance"),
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


def _overflow(fn: str) -> str:
    """What a run says that stops on the check of the aggregate `fn` at Polars's limit, as its
    route lists it (`sverify._stops`)."""
    return stop_message(InfiniteResult.issue, "sum" if fn == "fsum" else fn)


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


def distinct_values(v: pl.Expr, dtype: DType, *, in_order: bool = False) -> pl.Expr:
    """The values of `v`, each once (`dedup`): one zero and one NaN for doubles.
    `in_order` keeps the first of equal values in its place."""
    v = _float_key(v) if dtype == pl.Float64 else v
    return v.unique(maintain_order=in_order)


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
#: A ROWS offset past this reaches the whole partition (see `Windows.bound`).
_ROWS_REACH = 2**62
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
      in order. Both add the frame's own values, in an order the portable semantics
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
            # A partition holds fewer than 2³² rows, so an offset past 2⁶² reaches
            # its end as 2⁶² does, and `g + d` cannot wrap past 2⁶³.
            d = max(-_ROWS_REACH, min(_ROWS_REACH, d))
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
            values = pl.col(name).sort_by(at).drop_nulls()
            nat = NativeAgg({name: values}, pl.col(name).list.join(m.sep))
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
                return pl.when(m <= 1).then(0.0).otherwise(fdiv(first - ps, m - 1))
            return fdiv(last - ps + 1, m)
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

            # A frame of `+∞` and `-∞` raises, as a group's does (the domain
            # issue of D37, #4492 Y6); a sum its values do not explain
            # (`shims.sum_unexplained`, ruling 417) raises too.
            def has(flag: pl.Expr) -> pl.Expr:
                return self.total(flag.fill_null(False).cast(pl.Int64), fr) > 0

            pos, neg = has(x == float("inf")), has(x == float("-inf"))
            both = shims.sum_makes_nan(pos, neg)
            bad = shims.sum_unexplained(s, pos, neg, has(x.is_nan()))
            self.issues.append(
                issue(some & both, DomainError, f"{f.agg} of +inf and -inf would make a NaN")
            )
            self.issues.append(issue(some & bad, InfiniteAggregate, _overflow(f.agg)))
            return pl.when(some).then(s if f.agg == "fsum" else fdiv(s, n))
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
            x = v.cast(pl.String if f.agg == "concat" else pl.Float64)
            m = Measure(f.agg, Val(x, pl.String if f.agg == "concat" else pl.Float64), False,
                        None, sep=f.sep)  # fmt: skip
            return self.framewise(x, fr, m)
        if f.agg in ("fmin", "fmax"):
            # By the codes' order: NaN above every double; of two zeros, either
            # (ruling 301). The fold skips NaN, as Polars's `min` and `max` do:
            # `MIN` reads `shims.min_ignore_nan` and `MAX` the group's shim
            # (`Polars.min_ignore_nan`, `Polars.max_nan_greatest`).
            v = v.cast(pl.Float64)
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


_ROWS = "__sv_rows"
"""The column of the frame of a relation without columns."""


def rows_only(src: pa.Table | pl.DataFrame | pl.LazyFrame) -> pl.LazyFrame:
    """As many rows as `src` has, in the column `_ROWS` alone. A scan then reads the
    files' row counts and no column."""
    if isinstance(src, pa.Table):  # which keeps its rows without a column
        return pl.LazyFrame({_ROWS: range(src.num_rows)})
    index = fresh(_ROWS, src.collect_schema().names())
    return src.lazy().with_row_index(index).select(pl.col(index).alias(_ROWS))


class Translator:
    def __init__(
        self,
        plan: dict,
        tables: Tables,
        guards: Guards = True,
        rows: Literal["sequence", "multiset"] = "sequence",
    ):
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
        self.bare = False
        """Whether a relation below has no columns: its frame then has the column
        `_ROWS`, since a Polars frame without columns has no rows
        (polars-frame-without-columns, #6605)."""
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
            out = [pl.col(col(i)).alias(col(k)) for k, i in enumerate(mapping)]
            if not out:
                self.bare = True
                out = [pl.col(self.held(len(dtypes))[0]).alias(_ROWS)]
            lf = lf.select(out)
            dtypes = [dtypes[i] for i in mapping]
        elif "common" in r and r["common"]:
            raise Unsupported(f"unsupported RelCommon {json.dumps(r['common'])}")
        elif self.bare:
            lf = lf.select(self.held(len(dtypes)))
        return lf, dtypes

    @staticmethod
    def held(n: int) -> list[str]:
        """The names of a frame's `n` columns, or of the one that keeps its rows."""
        return [col(i) for i in range(n)] or [_ROWS]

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
            if not types:
                self.bare = True
                return rows_only(src), []
            if isinstance(src, pa.Table):
                src = pl.from_arrow(src)
            assert isinstance(src, pl.DataFrame | pl.LazyFrame)
            lf = src.lazy()
            have, names = lf.collect_schema().names(), top_level_names(schema)
            if len(have) != len(types) or (have != names and set(names) <= set(have)):
                # A plan reads the columns it mentions (a struct it never uses is left
                # out of it): the table's others are not read. A table holding the
                # plan's columns in another order is read by name (#4310).
                missing = [n for n in names if n not in have]
                if missing:
                    raise Unsupported(
                        f"table {name} has {len(have)} columns, the plan {len(types)}"
                    )
                lf = lf.select(cs.by_name(*names))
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
            return self.values(r["virtualTable"], types)
        raise Unsupported(f"unsupported read {json.dumps(r)[:80]}")

    def values(self, v: dict, declared: list[DType]) -> Frame:
        arity = len(declared)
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
            for i, (f, t) in enumerate(zip(fields, declared, strict=True)):
                if "literal" not in f:
                    raise Unsupported("virtual table fields must be literals")
                lit, where = f["literal"], f"virtual table column {i}"
                vals.append((cell(lit, t, where), t) if nested(t) else literal(lit))
            rows.append(vals)
        dtypes: list[DType] = []
        for i in range(arity):
            t: DType = pl.Null
            for row in rows:
                t = unify(t, row[i][1], f"virtual table column {i}")
            # A column with no value to type it, empty or all NULL, takes its
            # declared type (#4359, U30).
            dtypes.append(materialize(declared[i] if t == pl.Null else t))

        def series(i: int, dt: DType) -> pl.Series:
            cells = [row[i][0] for row in rows]
            return pl.Series(cells, dtype=pl.Int64 if dt in (*INTEGRAL, pl.Time) else dt)

        data = {col(i): series(i, dt) for i, dt in enumerate(dtypes)}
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
                v.expr.cast(physical_type(t)).alias(col(n + k))
                for k, (v, t) in enumerate(zip(new, out, strict=True))
            ]
        )
        return lf.drop([name for name, _ in binds]), dtypes + out

    def window(self, lf: pl.LazyFrame, dtypes: list[DType], ws: list[dict]) -> Frame:
        """`Rel.window`: sort stably by the keys (NULLs placed per key), then
        each row sees its partition's rows before and after it."""
        ex = self.exprs(dtypes)
        part, sorts = ws[0].get("partitions", []), ws[0].get("sorts", [])
        # An untyped NULL is an integer while a function or a `RANGE` frame reads it, and has no
        # type again after the node. An opaque column is `pl.Null` too, and no function here
        # reads one (ruling 693).
        nulls = self.untyped(ex, dtypes, ws, sorts)
        lf = lf.with_columns([pl.col(col(i)).cast(pl.Int64) for i in nulls]) if nulls else lf
        read = [pl.Int64 if i in nulls else t for i, t in enumerate(dtypes)]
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
                v, dt = None, pl.Null
                if len(args) > 2:
                    if "literal" not in args[2]:
                        raise Unsupported(f"{name} defaults must be literals")
                    v, dt = literal(args[2]["literal"])
                    both = unify(t, dt, f"{name} default")
                    if nested(t) and positional_type(both) != positional_type(t):
                        raise Unsupported(f"{name} default of {t} and {dt}")
                if t == pl.Null:  # Polars shifts no untyped column with a fill value
                    t = materialize(dt)
                    c = c.cast(t)
                default = relabel(lit_expr(v, t if dt == pl.Null else dt), dt, t)
                e = c.shift(offset if name == "lag" else -offset, fill_value=default)
            else:
                spec = self.window_spec(ex, name, args, w, read)
                framed.append((n + k, spec))
                out.append(spec.dtype)
                continue
            new.append((e.over(keys) if keys else e).cast(materialize(t)).alias(col(n + k)))
            out.append(materialize(t))
        lf = lf.with_columns(new)
        if framed:
            win = Windows(lf, read + out, keys, self.sort_specs(ex, sorts), restore=self.sequence)
            outs = {o: win.value(f).cast(f.dtype) for o, f in framed}
            win.lf = self.guard(win.lf, [Val(pl.lit(None), pl.Null, tuple(win.issues))])
            lf = win.finish(outs)
        if nulls:
            lf = lf.with_columns([pl.col(col(i)).cast(pl.Null) for i in nulls])
        return lf, dtypes + out

    @staticmethod
    def untyped(ex: Exprs, dtypes: list[DType], ws: list[dict], sorts: list[dict]) -> set[int]:
        """The columns without a type that a window function or a sort key reads. `LAG` and
        `LEAD` read theirs at their default's type."""
        keys = [s["expr"] for s in sorts]
        for w in ws:
            if ex.function(w.get("functionReference")) not in ("lag", "lead"):
                keys += [a["value"] for a in w.get("arguments", [])[:1]]
        sels = [k.get("cast", {}).get("input", k).get("selection", {}) for k in keys]
        found = {ex.field(s) for s in sels if ex.is_column(s)}
        return {i for i in found if dtypes[i] == pl.Null}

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
        self, ex: Exprs, name: str, args: list[dict], w: dict, dtypes: list[DType]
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
                # COUNT of a constant is the frame's width; any other aggregate
                # of one, or a count of NULL, needs the value itself.
                if name != "count" or literal(sel["literal"])[0] is None:
                    raise Unsupported(f"{name} of a literal over a window is not supported")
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
            if name in ("min", "max") and (t == pl.Float64 or itof):
                # By the codes' order: NaN the greatest double, one zero. An
                # integer column under `itof` is cast to double first.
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
        if not group_js and not measures:
            raise Unsupported("an aggregate without columns")
        groups = [ex(g) for g in group_js]
        fields = [
            ex.field(g["selection"]) if "selection" in g and ex.is_column(g["selection"]) else -1
            for g in group_js
        ]
        if not measures and fields == list(range(n)):
            return self.distinct(lf, dtypes)
        ms = [self.measure(m, ex) for m in measures]
        # Grouping expressions and every measure's filter are evaluated on every
        # input row, and its argument on the rows the filter keeps (`Measure.vals`).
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
                v = distinct_values(v, m.arg.dtype, in_order=True)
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
        arg = typed(ex(args[0]), pl.String if name == "string_agg" else pl.Int64)
        # Every measure drops its argument's NULLs, so the filter needn't: a filter
        # that reads the argument would evaluate it on the rows it rejects (#5105).
        kept = _without_null_skip(ex, j["filter"], args[0]) if "filter" in j else None
        cond = ex(kept) if kept is not None else None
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
        elif name == "sum" and is_decimal(t):
            # Ten more digits (`Measure.kind`, #27). A decimal `AVG` is a `SUM` and a
            # `COUNT` divided in the plan the checker writes (`sverify_decimal_avg`).
            fn = "dsum"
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
        elif name == "string_agg" and sep is not None and t == pl.String:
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
        the checker's `Kind.mayList` refuses it: Polars orders a NULL
        element or field lowest (polars-list-order-2), the portable semantics greatest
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
        for i, (kl, kr) in enumerate(zip(keys_l, keys_r, strict=True)):
            if not (kl.meta.is_column() and kr.meta.is_column()):
                # Polars names a key after its root column, so `l[0] = l[0] AND l[1] = l[1]`
                # would join on `c0` twice, and refuses an alias on a key: make each
                # expression a column of its own first.
                left = left.with_columns(kl.alias(f"__sv_kl{i}"))
                right = right.with_columns(kr.alias(f"__sv_kr{i}"))
                keys_l[i], keys_r[i] = pl.col(f"__sv_kl{i}"), pl.col(f"__sv_kr{i}")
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
            binds: Binds = []
            of_match = self.exprs(dtypes, binds)
            conds = [of_match(c) for c in rest]
            for c in conds:
                if c.dtype not in (pl.Boolean, pl.Null):
                    raise Unsupported(f"join condition of type {c.dtype}")
            on = conds[0].expr
            for c in conds[1:]:
                on = and3(on, c.expr)
            matches = self.guard(self.bound(matches, binds), conds).filter(is_true(on))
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
            return kept.select(self.held(n)), dtypes[:n]
        cols = self.held(len(dtypes))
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
        numbers of one kind (`ranked`, `tolerance_kinded`), in a plan whose
        every measure an order allows (`closed`, #4265), and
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
            if not site.get("closed"):
                # `Rel.tolerateSites_refines` needs every measure an order allows
                # (`Rel.closedB`), which a quantile's is not (#4265).
                raise Unsupported(
                    "asof_join is not run on Polars: its tolerance is run natively only in "
                    "a plan whose every aggregate an order of its rows decides, which a "
                    "quantile is not (#4265); run the plan on DuckDB, or compute the "
                    "quantile from the joined rows in a separate plan"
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
        """`left = right` (either way round) of one type, as join keys: columns, or
        expressions of them such as a list element (`l[0]`), each reading one side only.
        An argument that may raise is no key: it is evaluated on every pair."""
        f = j.get("scalarFunction")
        if f is None or ex.function(f.get("functionReference")) != "equal":
            return None
        args = [a["value"] for a in f.get("arguments", [])]
        if len(args) != 2 or not all("selection" in a for a in args):
            return None
        vals = [ex(a) for a in args]
        if any(v.issues for v in vals) or vals[0].dtype != vals[1].dtype:
            return None
        sides = []
        for v in vals:
            cols = v.expr.meta.root_names()
            if not cols or not (
                all(int(c[1:]) < n for c in cols) or all(int(c[1:]) >= n for c in cols)
            ):
                return None
            sides.append(int(cols[0][1:]) >= n)
        if sides[0] == sides[1]:
            return None
        first, second = (vals[1], vals[0]) if sides[0] else (vals[0], vals[1])
        return ordered(first.expr, first.dtype), ordered(second.expr, second.dtype)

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
                [
                    relabel(pl.col(col(i)), ts[i], t).cast(physical_type(t)).alias(col(i))
                    for i, t in enumerate(out)
                ]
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
    if not dtypes:
        raise Unsupported("a result without columns")
    names = roots[0].get("names") or [col(i) for i in range(len(dtypes))]
    if len(names) != len(dtypes):
        raise Unsupported(f"root names {names} do not match arity {len(dtypes)}")
    if built := [n for n, t in zip(names, dtypes, strict=True) if unnamed(t)]:
        # A plan has no names for them, and a name made up here would reach the caller, or a
        # view whose rows are cast by name, where the values became NULL (#6896).
        raise Unsupported(
            f"a struct that the query builds loses its field names on Polars ({', '.join(built)}): "
            "select its fields as columns of their own (engine='duckdb' and 'spark' refuse it too)"
        )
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
    under the portable semantics, the issues its report assumes (`Report.assumed`:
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


def plan_fallbacks(plan: str | dict, tables: Tables) -> list[str]:
    """`fallback_nodes` of a plan in Lean's written form, as `run` would run
    it over `tables`. The plan is only looked at: an as-of join with a
    tolerance is written in its form here, and the run that follows refuses it
    where it carries a check of the tolerance (`Translator.asof_join`)."""
    lf, _ = _translate(plan, tables, inspects=True)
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
