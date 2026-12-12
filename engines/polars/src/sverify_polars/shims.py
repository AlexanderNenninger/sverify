"""The shims of the translation from the reference to Polars (#444).

Internal: `polars_engine` uses them; not part of sverify's public API.

A plan verified under the reference runs on Polars natively wherever Polars
2.2.0 already gives a value the reference allows. Where Polars gives another
value on inputs the reference does not raise on, the translation writes a
shim: one small function here per value choice of the reference that Polars
lacks (`docs/core-semantics.md`, "Obligations, option by option", and its
Polars example). Each shim is a row of `SHIMS`, named as its Lean lemma
(`Polars.<name>`), with the option it discharges and the engine fact that
says what Polars does natively (`engines/polars/facts/`). The scalar functions
`Profile.polars` states are not here: the generated lowering writes them
(`sverify_polars.lowering`, the truncating `//` and `%`, and `round` and
`ceil` without `-0.0`), proved by `Lowering.polars_exact` (#271).

Polars's error-side differences (wrapping integers, `NULL` for a zero
divisor, NaN from `inf - inf`) need no shim: the reference raises there, so a
verified plan never reaches them. Where a precondition is checked on the data
(`Report.assumed`), a guard raises before Polars's value is used: the flags
of `GUARDS`, one per issue of `analysis/Sverify/Analysis/Safety.lean`, by its
`Issue.name`.
"""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from sverify._unsupported import unstated_sort
from sverify_polars import lowering

I64_MIN, I64_MAX = -(2**63), 2**63 - 1


@dataclass(frozen=True)
class Shim:
    """One value choice of the reference that Polars makes differently."""

    name: str
    """The Python function and the Lean lemma (`Polars.<name>`)."""
    option: str
    """The option it discharges (`core/Sverify/Core/Options.lean`)."""
    reference: str
    """The reference's choice."""
    polars: str
    """What Polars 2.2.0 does natively."""
    fact: str
    """The fact that records it (`engines/polars/facts/<fact>.json`)."""
    cost: str
    """`argument`: a written argument, free at run time; `expression`: extra
    per-row or per-group expressions."""


@dataclass(frozen=True)
class Guard:
    """A precondition checked on the data, where Polars answers and the
    reference raises."""

    issue: str
    """The issue's `Issue.name` (`analysis/Sverify/Analysis/Safety.lean`)."""
    flag: str
    """The function here that flags the rows or groups it hits."""
    polars: str
    """What Polars gives instead of raising."""
    fact: str


SHIMS: tuple[Shim, ...] = (
    Shim("null_order", "null_order", "as the key states; NULLS_LAST for UNSPECIFIED",
         "NULLS_FIRST in both directions", "polars-null-order", "argument"),
    Shim("tie_order", "tie_order", "ANY; Rel.eval keeps input order",
         "undocumented without maintain_order", "polars-sort-stability-streaming", "argument"),
    Shim("round_half_away", "rounding", "TIE_AWAY_FROM_ZERO (fp.round)",
         "TIE_TO_EVEN", "polars-round", "argument"),
    Shim("avg_int_declared", "avg_int_result", "DECLARED_TYPE: the exact mean, truncated",
         "Float64 mean", "polars-avg-int", "expression"),
    Shim("decimal_round_half_away", "decimal_rescale",
         "TIE_AWAY_FROM_ZERO: a cast to a smaller scale; a product at scale s1 + s2",
         "TIE_TO_EVEN, and a product at scale max(s1, s2)", "polars-decimal-casts",
         "expression"),
    Shim("decimal_div_half_away", "decimal_rescale",
         "TIE_AWAY_FROM_ZERO: AVG at scale s + 4, sverify_decimal_div",
         "mean is a Float64; / rounds half to even", "polars-decimal-arith", "expression"),
    Shim("max_nan_greatest", "nan_order", "GREATEST: MAX of a group with a NaN is NaN",
         "IGNORED: min and max skip NaN unless every value is NaN", "polars-min-max-nan",
         "expression"),
)  # fmt: skip

GUARDS: tuple[Guard, ...] = (
    Guard("overflow", "int_overflows", "wraps (two's complement)", "polars-int-arith"),
    Guard("overflow", "div_overflows", "MIN // -1 wraps to MIN", "polars-int-divide"),
    Guard("division by zero", "zero_divisor", "NULL", "polars-int-divide"),
    Guard("SUM overflow", "sum_leaves_i64", "wraps", "polars-sum-int"),
    Guard("domain error", "sum_makes_nan", "NaN from +inf and -inf",
          "polars-nonfinite-aggregates"),
    Guard("overflow to infinity", "makes_infinite", "±inf (IEEE)", "polars-double-arith"),
    Guard("overflow to infinity", "sum_unexplained",
          "a partial sum overflows to ±inf, NaN beside the other infinity",
          "polars-sum-partial-overflow"),
    Guard("domain error", "fractional_power_of_negative",
          "x ** 0.5 is sqrt(x): NaN for -inf, where IEEE pow gives +inf", "polars-double-arith"),
)  # fmt: skip


# --- Sorts ---------------------------------------------------------------------

#: `(descending, nulls_last)` per Substrait direction. Polars puts NULLs first
#: in both directions by default (polars-null-order), so every key is written
#: with its placement. A plan's open and clustered keys are stated before it
#: reaches the writer (`sverify.engine.stated_plan`, `Rel.writeSorts`).
SORT_DIRECTIONS: dict[str, tuple[bool, bool]] = {
    "SORT_DIRECTION_ASC_NULLS_FIRST": (False, False),
    "SORT_DIRECTION_ASC_NULLS_LAST": (False, True),
    "SORT_DIRECTION_DESC_NULLS_FIRST": (True, False),
    "SORT_DIRECTION_DESC_NULLS_LAST": (True, True),
}


def null_order(direction: str | None) -> tuple[bool, bool]:
    """`(descending, nulls_last)` for a sort key's stated direction."""
    d = SORT_DIRECTIONS.get(direction or "")
    if d is None:
        raise unstated_sort("Polars", direction)
    return d


#: Ties keep their input order, as `Rel.eval`'s stable `mergeSort` does. The
#: reference leaves the order of ties open (`tie_order = ANY`), so the
#: translator writes it only under `rows="sequence"`, which reads that order
#: (`Translator.sequence`, ruling 300 Q4).
TIE_ORDER = {"maintain_order": True}


def tie_order() -> dict[str, bool]:
    return dict(TIE_ORDER)


# --- Doubles -------------------------------------------------------------------


def round_half_away(e: pl.Expr) -> pl.Expr:
    """`ROUND` to an integer, halves away from zero (`roundMag`); Polars's
    default rounds them to even (polars-round)."""
    return e.round(0, mode="half_away_from_zero")


def makes_infinite(y: pl.Expr, *xs: pl.Expr) -> pl.Expr:
    """Do the finite doubles `xs` give the `±∞` `y` (`BinFn.infIssue`, #575)?
    NULL for NULL."""
    finite = xs[0].is_finite()
    for x in xs[1:]:
        finite = finite & x.is_finite()
    return finite & y.is_infinite()


def fractional_power_of_negative(x: pl.Expr, y: pl.Expr) -> pl.Expr:
    """A negative base, `-inf` included, to a finite power that is not a
    whole number: the reference's domain error for `power`. Polars computes
    `x ** 0.5` as `sqrt(x)`, NaN for `-inf` (IEEE's `pow` gives `+inf`), so
    the guard covers that input too (`Polars.fractional_power_of_negative`,
    `engines/polars/Sverify/Polars/Shims.lean`)."""
    return (x < 0.0) & y.is_finite() & (y.floor() != y)


# --- Integers ------------------------------------------------------------------


def int_overflows(a: pl.Expr, b: pl.Expr, op: str) -> pl.Expr:
    """Does `a op b` leave 64 bits (`Issue.wraps`)? Polars wraps instead
    (polars-int-arith); the check runs on 128 bits."""
    x, y = a.cast(pl.Int128), b.cast(pl.Int128)
    w = {"add": x + y, "subtract": x - y, "multiply": x * y}[op]
    return (w < I64_MIN) | (w > I64_MAX)


def div_overflows(a: pl.Expr, b: pl.Expr) -> pl.Expr:
    """`MIN / -1`, which Polars wraps to `MIN` (`Issue.overflow`)."""
    return (a == I64_MIN) & (b == -1)


def zero_divisor(a: pl.Expr, b: pl.Expr) -> pl.Expr:
    """A zero divisor of a value that is not NULL (`Issue.divByZero`); Polars
    gives NULL."""
    return a.is_not_null() & b.eq(0)


# --- Decimals ------------------------------------------------------------------
#
# On unscaled values, `Int128`s of at most 38 digits; Polars's `Int128`
# arithmetic wraps silently, so each step stays within 128 bits.


def _i128(n: int) -> pl.Expr:
    return pl.lit(n, pl.Int128)


def decimal_round_half_away(u: pl.Expr, k: int) -> pl.Expr:
    """The unscaled decimal `u` brought to a scale `k ≥ 1` digits smaller,
    halves away from zero (`decimal_rescale = TIE_AWAY_FROM_ZERO`,
    `roundDiv10`); Polars's cast rounds them to even (polars-decimal-arith).
    `|u| + 5·10ᵏ⁻¹ < 1.5·10³⁸` fits 128 bits."""
    q = (u.abs() + _i128(5 * 10 ** (k - 1))) // _i128(10**k)
    return pl.when(u < 0).then(_i128(0) - q).otherwise(q)


def decimal_div_half_away(x: pl.Expr, n: pl.Expr, k: int) -> tuple[pl.Expr, pl.Expr]:
    """`x · 10ᵏ / n` rounded half away from zero (`roundDivInt?`), for the
    unscaled decimal `x`, an integer `n ≠ 0` (64 bits) and `k ≤ 18`; Polars's
    division rounds to even (polars-decimal-arith). With `|x| = a·|n| + b`,
    the quotient is `a·10ᵏ + ⌊(2b·10ᵏ + |n|) / 2|n|⌋`, and `2b·10ᵏ < 2⁶⁴·10¹⁸`
    fits 128 bits. The second value flags an `a ≥ 10³⁸⁻ᵏ`, whose quotient has
    more than 38 digits (and would leave 128 bits)."""
    an = n.abs()
    an = pl.when(an == 0).then(_i128(1)).otherwise(an)
    ax = x.abs()
    a, b = ax // an, ax % an
    bad = a >= _i128(10 ** (38 - k))
    q = pl.when(bad).then(_i128(0)).otherwise(a) * _i128(10**k) + (_i128(2 * 10**k) * b + an) // (
        _i128(2) * an
    )
    return pl.when((x < 0) != (n < 0)).then(_i128(0) - q).otherwise(q), bad


# --- Strings -------------------------------------------------------------------


# --- Aggregates ----------------------------------------------------------------


def sum_empty_null(total: pl.Expr, values: pl.Expr) -> pl.Expr:
    """NULL for no values: the bitwise aggregates' guard. A `SUM` or `AVG` of
    no values is the plan's own shim (`Rel.aggShims`, `engine_plan`), where
    Polars's `sum` gives 0 (polars-sum-int, polars-sum-float-streaming).
    `values` is the aggregated column, NULLs not counted."""
    return pl.when(values.count() == 0).then(None).otherwise(total)


def int_sum(values: pl.Expr) -> pl.Expr:
    """The exact `SUM` of integers, on 128 bits: 0 for no values, as Polars
    gives, which the plan's own shim reads as NULL (`Rel.aggShims`). Its
    result fits 64 bits unless `sum_leaves_i64`. (A cast of 128-bit values
    is none: Polars drops it.)"""
    return values.cast(pl.Int128).sum()


def sum_leaves_i64(total: pl.Expr) -> pl.Expr:
    """Does a 128-bit `int_sum` leave 64 bits (`Issue.sumWraps`)? Polars
    wraps (polars-sum-int)."""
    return (total < I64_MIN) | (total > I64_MAX)


def avg_int_declared(values: pl.Expr) -> pl.Expr:
    """`AVG` of integers in the declared integer type (`AggFn.iavg`): the
    exact mean truncated toward zero; Polars's `mean` is a `Float64`
    (polars-avg-int). The sum is exact on 128 bits, and the mean of 64-bit
    values fits 64 bits. NULL for no values."""
    return int_mean(values.cast(pl.Int128).sum(), values.count()).cast(pl.Int64)


def int_mean(total: pl.Expr, n: pl.Expr) -> pl.Expr:
    """The mean of `n` integers from their exact 128-bit `total`, truncated
    toward zero by the generated table's `//` (`sverify_polars.lowering`), as
    `AggFn.iavg` gives; NULL for no values. A group's (`avg_int_declared`)
    and a window frame's."""
    n = n.cast(pl.Int128)
    q = lowering.render("idiv", [total, pl.when(n == 0).then(1).otherwise(n)])
    assert q is not None
    return pl.when(n == 0).then(None).otherwise(q)


def float_sum(values: pl.Expr) -> pl.Expr:
    """`SUM` of doubles: Polars's own order (sequential per group, pairwise
    per morsel, polars-sum-float-streaming), within the plan's bound of the
    reference's correctly rounded sum (D25). No values give 0, which the plan's own
    shim reads as NULL (`Rel.aggShims`)."""
    return values.sum()


def float_avg(values: pl.Expr) -> pl.Expr:
    """`AVG` of doubles: Polars's `mean` (polars-mean-float-streaming), NULL for no
    values natively."""
    return values.mean()


def reference_zero(total: pl.Expr, value: pl.Expr | None = None) -> pl.Expr:
    """`+0.0` where a double `SUM`'s `total` is a zero, else `value` (the total
    itself, or the mean of an `AVG`): the reference's sum is the exact sum
    rounded once (D25), so an exact zero is `+0.0` (ruling 285, ruling 367).
    Polars's own zero depends on the path and the morsels: a one-row group
    keeps `-0.0` (polars-sum-negative-zero), and `0.0 + x` is `x` in a morsel
    of two rows or more (polars-zero-add), which a `+ 0.0` shim would meet.
    `==` reads `-0.0` as `0.0` (polars-zero-order), and `when/then` returns
    its branch's bits (polars-literal-sign). An `AVG` passes its mean as
    `value`: a nonzero sum whose mean underflows keeps the mean's sign, as the
    reference's does, and a mean of no values stays NULL, where Polars's sum of
    them is 0 (an `AVG` of nothing is NULL before the plan's own shim,
    `Rel.aggShims`, reads it too). The one place this rule is written."""
    if value is None:
        return pl.when(total == 0.0).then(pl.lit(0.0)).otherwise(total)
    zero = (total == 0.0) & value.is_not_null()
    return pl.when(zero).then(pl.lit(0.0)).otherwise(value)


def sum_makes_nan(pos: pl.Expr, neg: pl.Expr) -> pl.Expr:
    """Do the values hold both `+∞` and `-∞`, whose sum Polars makes NaN
    (`nan_creation`, polars-nonfinite-aggregates)? The reference raises.
    `pos` and `neg` are whether the group holds each, aggregated already
    (`sum_unexplained` reads them too)."""
    return pos & neg


def sum_unexplained(total: pl.Expr, pos: pl.Expr, neg: pl.Expr, nan_in: pl.Expr) -> pl.Expr:
    """Is a double `SUM` or `AVG` one its values do not explain
    (`Shim.sumUnexplained`, ruling 417)? Where a value is not finite, IEEE
    gives `+∞` only for a `+∞` (`pos`) with no `-∞` (`neg`) and no NaN
    (`nan_in`), `-∞` likewise, and NaN for a NaN or both infinities; where
    every value is finite, a finite sum. Anything else is a finite partial
    sum that overflowed. All four are aggregated already, so the flag reads
    the sum the result reads."""
    inf = float("inf")
    return (
        ((total == inf) & ~(pos & ~neg & ~nan_in))
        | ((total == -inf) & ~(neg & ~pos & ~nan_in))
        | (total.is_nan() & ~nan_in & ~(pos & neg))
        | (total.is_finite() & (pos | neg | nan_in))
    )


def max_nan_greatest(maximum: pl.Expr, has_nan: pl.Expr) -> pl.Expr:
    """`MAX` of doubles from Polars's `max` and whether the group holds a NaN:
    NaN if it does, as NaN is the greatest double (`nan_order = GREATEST`),
    where Polars's `max` skips it (polars-min-max-nan); otherwise the `max`,
    either zero of two (polars-min-max-zero, `Polars.max_nan_greatest`). NULL
    without values, as Polars gives."""
    return pl.when(has_nan).then(pl.lit(float("nan"))).otherwise(maximum)


def min_ignore_nan(minimum: pl.Expr, has_values: pl.Expr) -> pl.Expr:
    """`MIN` of doubles from the minimum of the values that are not NaN
    (`None` where every value is NaN or there are none) and whether there are
    values: Polars's `min`, which skips NaN unless every value is NaN
    (`MinIgnoreNan`, polars-min-max-nan), and with NaN the greatest double
    (`nan_order = GREATEST`) that is the reference's `MIN`, either zero of two
    (polars-min-max-zero, `Polars.min_ignore_nan`). NULL without values."""
    return pl.when(has_values).then(minimum.fill_null(float("nan")))


def flat_side(all_nan: pl.Expr, any_nan: pl.Expr, minimum: pl.Expr, maximum: pl.Expr) -> pl.Expr:
    """Are a side's values all the same double (`Polars.flatSide`): every value
    NaN, or none NaN and Polars's `min` equal to its `max` (`==` of two
    doubles: one zero). Polars's `min` and `max` skip NaN (polars-min-max-nan),
    so `min = max` alone would call `[NaN, 1, 1]` flat."""
    return all_nan | (~any_nan & (minimum == maximum))


def corr_degenerate_null(
    corr: pl.Expr, pairs: pl.Expr, flat_x: pl.Expr, flat_y: pl.Expr, has_nan: pl.Expr
) -> pl.Expr:
    """`CORR` from Polars's `corr`, the number of pairs and whether a side is
    flat (`flat_side`): NULL for fewer than two pairs or a flat side, as the
    reference gives (D30), where Polars's own value is NaN grouped and NaN, 0
    or a number ungrouped, by thread count and morsel size
    (polars-corr-degenerate-ungrouped, ruling 291); NaN where a value is NaN;
    else Polars's `corr`, at most 1 in magnitude with NaN kept (D30's clamp,
    `Stat.clamp_near`). The guard is `Polars.corrGuard`, sound by
    `Polars.corr_degenerate_null`."""
    clamped = pl.when(corr.is_nan()).then(corr).otherwise(corr.clip(-1.0, 1.0))
    return (
        pl.when((pairs < 2) | flat_x | flat_y)
        .then(pl.lit(None, pl.Float64))
        .when(has_nan)
        .then(pl.lit(float("nan")))
        .otherwise(clamped)
    )


def cov_guard(cov: pl.Expr, pairs: pl.Expr, sample: bool, has_nan: pl.Expr) -> pl.Expr:
    """`COVAR_SAMP` (`sample`) and `COVAR_POP` from Polars's `cov` and the
    number of pairs: NULL without pairs or, for a sample, with one, as the
    reference gives; NaN where a value is NaN; else Polars's `cov`. The guard is
    `Polars.covGuard`, sound by `Polars.covGuard_covStat`."""
    none = pairs == 0
    if sample:
        none = none | (pairs == 1)
    return (
        pl.when(none)
        .then(pl.lit(None, pl.Float64))
        .when(has_nan)
        .then(pl.lit(float("nan")))
        .otherwise(cov)
    )
