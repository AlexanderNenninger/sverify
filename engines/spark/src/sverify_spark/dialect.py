"""Apache Spark SQL (and Databricks SQL) with the Lean model's semantics.

Targets Spark 4 with the session configuration of `SPARK_CONF`, above all
ANSI mode: without it integer overflow wraps around and a bad cast is NULL,
where the Lean model (and this SQL) raises. Every hook either emits SQL whose
result is the Lean value, checked on a local Spark session by
`engines/spark/tests/test_sql_spark.py`, or raises `Unsupported`. The divergences:

* **Integers** are `BIGINT`. In ANSI mode `+`, `-`, `*`, negation and
  `MIN div -1` raise on overflow. `/` returns a double, so integer division
  is `div`, which truncates; `%` has the sign of the dividend. A literal
  without a cast is an `INT` (or a `DECIMAL` beyond 64 bits), so every
  integer constant is cast. `SUM` of `BIGINT` raises as soon as a partial
  sum overflows, though Lean's is the true total: it adds `DECIMAL(38,0)`
  values instead (exact) and checks the total against 64 bits.
* **Doubles** are IEEE, but in ANSI mode `/` raises on a zero divisor of
  either sign, IEEE division (`on_division_by_zero` = `IEEE`) included: that
  raise is what `sparkBin .fdivIeee` states (ruling 161).
  `CAST(x AS BIGINT)` truncates, raises on NaN and ±inf, but saturates at
  2⁶³: the range is checked first. `FLOOR` and `CEIL` return `BIGINT`, so
  they keep NaN, ±inf and large values as they are. `POWER` is Java's
  `StrictMath.pow`, whose rounding is not the model's `pow`, and
  `power(±1, ±inf)` is NaN there where C's `pow` gives 1 (`pow_one_inf`), so
  double powers are refused.
* **Zero and NaN**: `=` and `<` are the model's: NaN equals itself and is
  largest, and -0.0 equals 0.0. `GROUP BY`, `DISTINCT` and window
  partitions treat them the same way (`NormalizeFloatingNumbers`).
* **NULL order**: `NULLS FIRST` is the default for ascending sorts; every
  key says where NULLs go.
* **Timestamps** are `TIMESTAMP_NTZ`: wall-clock microseconds like Lean.
  Plain `TIMESTAMP` is `TIMESTAMP_LTZ` (by `spark.sql.timestampType`), whose
  calendar fields follow the session time zone, and `date_trunc` returns
  one, so truncation is computed on `TIMESTAMP_NTZ` and `DATE` values
  instead and never touches the time zone. An instant (a UTC-zoned
  timestamp, D53) is a `TIMESTAMP_LTZ`, and the session's zone is UTC, so
  a cast between the two keeps the microseconds. Intervals are `INTERVAL DAY TO
  SECOND`, microseconds like Lean. `extract(SECOND …)` is a decimal with the
  microseconds; `WEEK` is ISO, and `dayofweek` counts from Sunday = 1. Spark
  holds timestamps beyond the portable profile's (years 0 and +10000), so the
  writer raises outside 0001-01-01 to 9999-12-31 before `date_part` (D32).
* **Strings**: string literals take backslash escapes (with
  `spark.sql.parser.escapedStringLiterals` off), so backslashes are
  doubled. Strings compare by UTF-8 bytes under the default collation
  `UTF8_BINARY`, which is Lean's code point order; a column with another
  collation (`UTF8_LCASE`, ICU) would compare differently. `length`,
  `locate` and `substring` count characters. Regular expressions are
  Java's, which agree with Rust's on simple patterns (black boxes in Lean);
  `RLIKE` searches. `upper` and `lower` call the collated form, which does not follow the
  JVM's default locale, and raise on the scalars the engines map differently (D51);
  patterns with `\\d`, `\\w` or `\\s` raise on non-ASCII text, where Java's tables
  differ from Rust's (#70).
* **Decimals** (#27) follow the portable profile's types, which are Spark's own
  (`DecimalPrecision`) up to 38 digits; past them Spark cuts the scale to no
  less than 6 (`spark.sql.decimalOperations.allowPrecisionLoss`), so a sum
  or product whose type would pass 38 digits at a scale above 6 is refused.
  A smaller scale rounds half away from zero (`ROUND_HALF_UP`), as the
  portable semantics does. `-x` rounds past 34 significant digits (SP-1), so a
  negation of more than 34 digits is `0 - x`, exact up to scale 6 at 38
  digits, and refused past it. A double goes to a decimal as
  `round(x · 10ˢ)` in doubles, through `BIGINT`, since Spark reads a double
  as its shortest text. Division by an integer (an `AVG`) splits the
  quotient exactly and rounds its tail half away from zero (`decimal_div`),
  up to 12 decimal places and 32 integer digits.
* **Rows**: tables (Parquet, Delta, views) have no row order, so nothing
  can stand for Lean's list order, which `to_sql(..., rows="sequence")`
  asks for: `row_ordinal` is refused. Under the default `rows="multiset"`
  ties and the rows of a FETCH are open, as `Rel.Allowed` leaves them, and
  the plan runs.
  A `SUM` or `AVG` of doubles is Spark's own, within the plan's bound of the
  portable profile's correctly rounded sum (D25, `float_sum`).
* **Identifiers** are quoted with backticks; `spark.sql.caseSensitive` keeps
  `a` and `A` apart.
"""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from sverify._plan_read import capture_groups
from sverify.engines.plan import quantile_fraction
from sverify.sql.core import (
    I64_MAX,
    I64_MIN,
    Dec,
    Dialect,
    GuardIssue,
    Kind,
    Lst,
    Unsupported,
    raised_issue,
    render,
)

if TYPE_CHECKING:
    from sverify.black_box import BlackBox

#: The end of a refusal of what only DuckDB runs: its exit (the core's
#: `DUCKDB_ONLY`, written here as the engine's own text).
DUCKDB_ONLY = (
    "run it with engine='duckdb' (see the open coverage issues, "
    "https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage)"
)

#: RE2's `\s` (`Regex.perl`): Java's adds `\x0B`.
_SPACE = "\\t\\n\\f\\r "


_REPEATED_EMPTY = (
    "the regular expression {!r} repeats a group that can match '' and holds a capture: "
    "Spark captures one more, empty, iteration than the portable semantics (spark-regex)"
)


def _empty_shapes(p: str) -> tuple[bool, bool]:
    """Whether the portable profile's pattern `p` can match `''`, and whether a group
    that can match `''` and holds a capture is repeated (`*`, `+`, `{…}`).
    Java differs from RE2 on both: it does not skip an empty match right
    after a match in a global replace, and it repeats a group once more
    with an empty iteration, which then holds the capture (spark-regex).
    `p` is in `Text.simpleRegex`'s syntax."""
    k = 0
    repeated = False

    def quantifier() -> str | None:
        nonlocal k
        if k < len(p) and p[k] in "*+?":
            k += 1
            return p[k - 1]
        if k < len(p) and p[k] == "{":
            end = p.index("}", k)
            q, k = p[k : end + 1], end + 1
            return q
        return None

    def alternatives() -> tuple[bool, bool]:
        nonlocal k
        empty, capture = sequence()
        while k < len(p) and p[k] == "|":
            k += 1
            e, c = sequence()
            empty, capture = empty or e, capture or c
        return empty, capture

    def sequence() -> tuple[bool, bool]:
        nonlocal k, repeated
        empty, capture = True, False
        while k < len(p) and p[k] not in "|)":
            c = p[k]
            atom_empty, atom_capture = False, False
            if c in "^$":
                k += 1
                atom_empty = True
            elif c == "\\":
                atom_empty = p[k + 1] in "bB"
                k += 2
            elif c == "[":
                # To the closing `]`, past escapes (`\\]` is a member).
                k += 2 if p[k + 1 : k + 2] == "^" else 1
                while p[k] != "]":
                    k += 2 if p[k] == "\\" else 1
                k += 1
            elif c == "(":
                capturing = p[k + 1 : k + 2] != "?"
                k += 1 if capturing else 3
                atom_empty, atom_capture = alternatives()
                atom_capture = atom_capture or capturing
                k += 1  # the `)`
            else:
                k += 1
            q = quantifier()
            if q is not None and q != "?" and atom_empty and atom_capture:
                repeated = True
            if q is not None and (q in "*?" or q.startswith(("{0}", "{0,"))):
                atom_empty = True
            empty, capture = empty and atom_empty, capture or atom_capture
        return empty, capture

    empty, _ = alternatives()
    return empty, repeated


def java_regex(p: str) -> str:
    """The portable profile's pattern (`Text.simpleRegex`, RE2's meaning) as a
    `java.util.regex` pattern that matches as RE2 does on ASCII text
    (spark-regex): `.` stops only at `\\n` (Java's also at `\\r`), `$` is the
    end of the text (Java's also before a final `\\n`), and `\\s` is
    `[\\t\\n\\f\\r ]` (Java's adds `\\x0B`). The writer keeps class
    patterns to ASCII text (`ascii_only`)."""
    out: list[str] = []
    k, in_class = 0, False
    while k < len(p):
        c = p[k]
        if c == "\\" and k + 1 < len(p):
            e, k = p[k + 1], k + 2
            if e == "s":
                out.append(_SPACE if in_class else f"[{_SPACE}]")
            elif e == "S" and not in_class:
                out.append(f"[^{_SPACE}]")
            elif e == "S":
                raise Unsupported(
                    f"\\S inside a character class on Spark ({p!r}): write it as an "
                    f"alternative outside the class, (?:[…]|\\S), or {DUCKDB_ONLY}"
                )
            else:
                out.append("\\" + e)
            continue
        if in_class:
            in_class = c != "]"
            out.append(c)
        elif c == "[":
            in_class = True
            out.append(c)
            if p[k + 1 : k + 2] == "^":
                out.append("^")
                k += 1
        elif c == ".":
            out.append("[^\\n]")
        elif c == "$":
            out.append("\\z")
        else:
            out.append(c)
        k += 1
    return "".join(out)


def java_rewrite(r: str, shift: int = 0, after_ref: bool = False) -> str:
    """The portable profile's replacement (`Text.rewriteOk`: `\\0` … `\\9` are groups,
    `\\\\` a backslash) as Java's, which names group `k` `$k`, reads as many
    digits after `$` as name a group, and escapes `$` and `\\` with `\\`.
    Group `k` is Java's `k + shift`; a digit right after a reference, or
    after one before `r` (`after_ref`), is escaped so it stays a digit."""
    out: list[str] = []
    k, ref = 0, after_ref
    while k < len(r):
        c = r[k]
        if c == "\\" and k + 1 < len(r) and r[k + 1].isdigit():
            out.append(f"${int(r[k + 1]) + shift}")
            k, ref = k + 2, True
            continue
        if c == "\\" and k + 1 < len(r):
            c, k = r[k + 1], k + 1
        out.append("\\" + c if c in "$\\" or (ref and c.isdigit()) else c)
        k, ref = k + 1, False
    return "".join(out)


#: `Time.partOf` of a time of day's microseconds: each clock part's divisor
#: and modulus.
_CLOCK_PARTS = {
    "hour": (3_600_000_000, 24),
    "minute": (60_000_000, 60),
    "second": (1_000_000, 60),
    "millisecond": (1000, 60_000),
    "microsecond": (1, 60_000_000),
}

#: The setting that lists the optimizer rules a session leaves out, by commas.
EXCLUDED_RULES = "spark.sql.optimizer.excludedRules"
#: The rule that copies a filter to a join's other side, over the equality of the keys.
#: It evaluates it on rows the join drops, where it may raise though the plan is proved
#: (spark-exec-evaluation-order, #5151).
INFERRED_FILTERS = "org.apache.spark.sql.catalyst.optimizer.InferFiltersFromConstraints"

#: Session settings the SQL relies on; `SparkSession.builder.config` each.
SPARK_CONF: dict[str, str] = {
    # Overflow, division by zero and bad casts raise instead of wrapping or
    # giving NULL.
    "spark.sql.ansi.enabled": "true",
    # An instant is a TIMESTAMP_LTZ: pinned to UTC, so a cast to or from
    # TIMESTAMP_NTZ keeps the microseconds (spark-time-zones).
    "spark.sql.session.timeZone": "UTC",
    "spark.sql.timestampType": "TIMESTAMP_NTZ",
    "spark.sql.caseSensitive": "true",
    # Backslash escapes in string literals, as `str_lit` writes them.
    "spark.sql.parser.escapedStringLiterals": "false",
    # No `${name}` substitution in the SQL text: on by default, it rewrites a
    # string literal or a name that holds one (#4492, Y17).
    "spark.sql.variable.substitute": "false",
    # A time of day: off by default at 4.3, Spark refuses a cast to TIME and
    # TIME arithmetic (spark-time-type). A plan without one reads nothing it
    # changes (spark-exec-settings, F287).
    "spark.sql.timeType.enabled": "true",
    # A scan read by Parquet field id (Iceberg, Delta's column mapping by id):
    # only a read whose schema carries `parquet.field.id` changes. Spark reads it
    # from the session, not from a reader's options (#3684).
    "spark.sql.parquet.fieldId.read.enabled": "true",
    # A session may exclude more rules: `setting_of` reads this one as a list.
    EXCLUDED_RULES: INFERRED_FILTERS,
}


def setting_of(name: str, value: str | None) -> str | None:
    """A session's `value` of the setting `name` as it compares with `SPARK_CONF`: a list
    of excluded rules that holds sverify's is sverify's, and any other value itself."""
    rules = [r.strip() for r in (value or "").split(",")]
    return INFERRED_FILTERS if name == EXCLUDED_RULES and INFERRED_FILTERS in rules else value


_TYPES: dict[str, str] = {
    "int": "BIGINT",
    "float": "DOUBLE",
    "time": "TIMESTAMP_NTZ",
    # An instant (D53): microseconds since the epoch, shown in the session's
    # zone, which sverify's session pins to UTC (spark-time-zones).
    "instant": "TIMESTAMP_LTZ",
    "tod": "TIME",
    "date": "DATE",
    "interval": "INTERVAL DAY TO SECOND",
    "str": "STRING",
    "bool": "BOOLEAN",
}


#: Why Spark refuses a column of nanosecond timestamps (D61).
NANOS = (
    "nanosecond timestamps are not supported on Spark, which holds microseconds only "
    "(spark-timestamp-precision); cast the column to microseconds, or run on DuckDB or Polars"
)


def _digits(k: Kind) -> tuple[int, int]:
    """The precision and scale Spark gives an operand of kind `k` in decimal
    arithmetic: a `BIGINT` is a `DECIMAL(20, 0)`."""
    if isinstance(k, Dec):
        return k.p, k.s
    if k == "int":
        return 20, 0
    raise Unsupported(f"decimal arithmetic with a {k} operand on Spark; {DUCKDB_ONLY}")


@dataclass(frozen=True)
class SparkDialect(Dialect):
    # The functions Spark spells its own way (`sverify._functions`). Upper and
    # lower case map by Unicode's rules under the UNICODE collation, as the other
    # engines do (D51).
    spellings: ClassVar[Mapping[str, str]] = {
        "bitwise_and": "({0} & {1})",
        "bitwise_or": "({0} | {1})",
        "bitwise_xor": "({0} ^ {1})",
        "bitwise_shift_left": "shiftleft({0}, CAST({1} AS INT))",
        "bitwise_shift_right": "shiftright({0}, CAST({1} AS INT))",
        "upper": "collate(upper(collate({0}, 'UNICODE')), 'UTF8_BINARY')",
        "lower": "collate(lower(collate({0}, 'UNICODE')), 'UTF8_BINARY')",
        "character_length": "length({0})",
        "strpos": "locate({1}, {0})",
        "starts_with": "startswith({0}, {1})",
        "ends_with": "endswith({0}, {1})",
        "sha256": "sha2({0}, 256)",
    }
    # Decimals (#27), as the module's docstring says.
    decimals: bool = True
    # Strings by code point, `false < true` (spark-string-order).
    orders_text: bool = True
    # NaN equals NaN and sorts above `+inf` (spark-nan-order, spark-nan-equality).
    nan_orders: ClassVar[bool] = True
    # An as-of join as a union of both sides and one window: one sort, where
    # Spark 4.3's own `ASOF JOIN` scans a key group once per left row
    # (spark-asof-union-window, spark-asof-join-scan; ruling 440).
    native_asof: ClassVar[bool] = True
    # Spark orders a NULL element of a list lowest (spark-list-order).
    list_sort_keys: ClassVar[bool] = False
    list_constructor: ClassVar[bool] = True
    # spark-exec-evaluation-order, round of 2026-12-31.
    binds_in_arms: ClassVar[bool] = True
    # `mode(v, true)` keeps the smallest of the tied values (spark-first-last).
    smallest_modes: ClassVar[bool] = True
    # The checker's engine plan, its aggregate shims written (#2902).
    engine_plan: ClassVar[bool] = True
    # Spark tables have no row order, so ties and the rows of a `LIMIT` are open.
    rows: ClassVar[Literal["sequence", "multiset"]] = "multiset"
    # Never NULL too, by spark-current-timestamp-per-query's probe (ruling 395, W5).
    context_native: ClassVar[Mapping[str, tuple[str, str]]] = {
        "now": ("current_timestamp()", "timestamp[us, tz=UTC]"),
        "today": ("current_date()", "date32[day]"),
    }

    # The widest flat `UNION ALL` written for Spark. Spark reads one as a
    # left-deep chain, and its analyzer (`DeduplicateRelations`) recurses once
    # per input: a thousand overflow the driver's stack (#2769). A wider union
    # is a balanced tree of parenthesised unions, as deep as the logarithm of
    # its inputs, with the same rows in the same order.
    union_width: ClassVar[int] = 32

    def asof_join(
        self,
        left: str,
        right: str,
        eqs: Sequence[tuple[str, str]],
        on: tuple[str, str],
        outer: bool,
        *,
        aliases: tuple[str, str],
        kinds: Sequence[Kind],
    ) -> str:
        """The join as one sort (spark-asof-union-window, ruling 440): a
        derived table under the left alias that holds the left side's columns
        and, as a struct named by the right alias, the matched right row.

        Both sides go into one relation, each row whole in a struct of its
        side beside its keys and its `on` value. A window per key group,
        ordered by `on` with the right rows first at equal values, gives each
        left row the last right row before it:

        * a right row with a NULL key or a NULL `on` is left out, and a left
          row with a NULL key meets no right row in its group;
        * a left row with a NULL `on` sorts first and so matches nothing;
        * the frame up to the left row holds the right rows of its keys at or
          before its `on`, and the last of them is the latest. At equal `on`
          values it is one of the tied rows;
        * a left row without a match has a NULL struct, so each of its right
          columns reads NULL, and an inner join keeps the rows whose struct
          is not NULL.

        The union coerces no column (ruling 440, W2): the keys and `on` are
        cast on both sides to the type of the kind they are compared at, and
        each side's rows travel in a struct of their own, beside an untyped
        NULL that takes the other struct's type as it is."""
        la, ra = aliases
        q = self.quote
        side, lrow, rrow, match = q("_asof_side"), q("_asof_l"), q("_asof_r"), q("_asof_m")
        names = [q(f"_asof_k{i}") for i in range(len(eqs))] + [q("_asof_on")]
        pairs = [*eqs, on]
        lcols = "".join(
            f"{self.cast(a, k)} AS {n}, " for (a, _), k, n in zip(pairs, kinds, names, strict=True)
        )
        rcols = "".join(
            f"{self.cast(b, k)} AS {n}, " for (_, b), k, n in zip(pairs, kinds, names, strict=True)
        )
        usable = " AND ".join(f"{b} IS NOT NULL" for _, b in pairs)
        over = self.over_frame(
            names[:-1],
            [f"{names[-1]} ASC NULLS FIRST", f"{side} ASC"],
            "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW",
        )
        both = (
            f"SELECT 1 AS {side}, {lcols}struct({la}.*) AS {lrow}, NULL AS {rrow} FROM {left} "
            f"UNION ALL SELECT 0 AS {side}, {rcols}NULL AS {lrow}, struct({ra}.*) AS {rrow} "
            f"FROM {right} WHERE {usable}"
        )
        matched = f"SELECT {side}, {lrow}, last_value({rrow}, true) {over} AS {match} FROM ({both})"
        keep = f"{side} = 1" + ("" if outer else f" AND {match} IS NOT NULL")
        return f"(SELECT {lrow}.*, {match} AS {ra} FROM ({matched}) WHERE {keep}) AS {la}"

    def union_all(self, *branches: str) -> str:
        if len(branches) <= self.union_width:
            return super().union_all(*branches)
        half = (len(branches) + 1) // 2
        return (
            f"({self.union_all(*branches[:half])}) UNION ALL ({self.union_all(*branches[half:])})"
        )

    def quote(self, ident: str) -> str:
        return "`" + ident.replace("`", "``") + "`"

    def type_name(self, kind: Kind) -> str:
        if isinstance(kind, Dec):
            return super().type_name(kind)
        if isinstance(kind, Lst):
            if kind.elem is None:
                raise Unsupported("a list whose elements' type is not known")
            return f"ARRAY<{self.type_name(kind.elem)}>"
        if kind == "timeNs":
            raise Unsupported(NANOS)
        return _TYPES[kind]

    def raise_(self, message: str, dep: str, kind: Kind, issue: GuardIssue) -> str:
        text = f"concat({self.str_lit(f'sverify: {message}: ')}, CAST({dep} AS STRING))"
        fail = self.cast(f"raise_error({text})", kind)
        return f"(CASE WHEN {dep} IS NULL THEN {self.null(kind)} ELSE {fail} END)"

    # Lists (#94)

    def unnest_from(self, source: str, lst: str, alias: str) -> str:
        # `posexplode` counts from 0 and gives no row for a NULL or empty list.
        e, i = self.quote("e"), self.quote("i")
        return (
            f"{source}, LATERAL (SELECT col AS {e}, CAST(pos + 1 AS BIGINT) AS {i} "
            f"FROM (SELECT posexplode({lst}))) AS {alias}"
        )

    def list_lit(self, items: list[str], kind: Lst) -> str:
        return self.cast(f"array({', '.join(items)})", kind)

    def list_element(self, x: str, offset: int) -> str:
        # `try_element_at` counts from 1 and from the end (-1 the last), and gives NULL out
        # of range where `element_at` raises (spark-list-index).
        return f"try_element_at({x}, {offset + 1 if offset >= 0 else offset})"

    def cardinality(self, x: str) -> str:
        return f"cardinality({x})"

    def pair(self, a: str, b: str) -> str:
        return f"(CASE WHEN {a} IS NULL OR {b} IS NULL THEN NULL ELSE array({a}, {b}) END)"

    def pair_item(self, v: str, i: int) -> str:
        # `element_at` counts from 1, as the reference's pair does; `v[i]` from 0.
        return f"element_at({v}, {i})"

    def covar(self, fn: str, v: str) -> str:
        # Spark's own Welford co-moment and Chan merge (spark-covar, spark-corr).
        return f"{fn.upper()}({self.pair_item(v, 1)}, {self.pair_item(v, 2)})"

    def string_agg(self, v: str, sep: str, order: Sequence[str]) -> str:
        # `listagg` skips NULLs and is NULL without values; `WITHIN GROUP`
        # sorts its inputs (spark-string-agg).
        within = f" WITHIN GROUP (ORDER BY {', '.join(order)})" if order else ""
        return f"string_agg({v}, {sep}){within}"

    def window_string_agg(
        self, v: str, sep: str, order: Sequence[str], w: str, in_order: bool = True
    ) -> str:
        # Spark refuses `WITHIN GROUP` over a window; the frame's rows come in
        # the window's order (spark-string-agg), which must be `order`. A RANGE
        # frame's order is the sort keys alone, beside an order that fixes the
        # ties (ruling 476 B).
        if not in_order:
            raise Unsupported(
                "string_agg over a RANGE frame whose sort keys can tie, beside a function "
                'that reads the order of the ties or under rows="sequence", on Spark: it '
                "joins tied rows in its own order; use a ROWS frame, or sort by keys that are "
                "unique together"
            )
        return f"string_agg({v}, {sep}) {w}"

    def collect(self, v: str, order: Sequence[str], keep: str | None = None) -> str:
        # `collect_list` skips NULLs and gives `[]` for no values (spark-collect-empty). The
        # engine plan every route takes (`writer_plan`) writes the reference's NULL there
        # (`AggShimKind.collect`, ruling 330). Sorted, its structs are never NULL, so
        # they skip `v`'s NULLs as `collect_list` does.
        if not order:
            return f"collect_list({v}){self.agg_filter(keep)}"
        return f"transform({_sorted(v, order, keep or f'{v} IS NOT NULL')}, s -> s.v)"

    def pick(self, fn: str, v: str, order: Sequence[str], keep: str | None = None) -> str:
        # Spark's `first` and `last` keep NULLs (spark-first-last): the plan's filter
        # skips them (ruling 347). Without an order they take the rows as they
        # arrive, any row of a tie; with one, the ends of the sorted list.
        if not order:
            return f"{fn}({v}){self.agg_filter(keep)}"
        return f"try_element_at({_sorted(v, order, keep)}, {1 if fn == 'first' else -1}).v"

    def quantile(self, cont: bool, v: str, q: str) -> str:
        # The values sorted, NaN last (spark-nan-order), and the positions in
        # integers from the decimal `q` read exactly: `percentile_disc` and
        # `percentile` read their values and positions as doubles
        # (spark-quantile).
        num, den = quantile_fraction(q, "Spark", Unsupported)
        n = f"CAST(COUNT({v}) AS DECIMAL(38, 0))"
        s = f"array_sort(collect_list({v}))"
        if not cont:
            # The value at `⌈n·q⌉`, at least the first.
            at = f"greatest(({n} * {num} + {den - 1}) div {den}, 1)"
            return f"try_element_at({s}, CAST({at} AS INT))"
        # The exact position `(n − 1)·q`: the neighbours at its floor and the
        # next (`contNeighbours`), the weight its fraction. `lo + (hi − lo)·w`
        # as Spark's own (spark-quantile), corrected where it leaves the
        # neighbours (`Shim.quant_diff_guard`): above a `-∞` lower neighbour,
        # where it is NaN, `-∞` unless the upper one is NaN (kept, as DuckDB
        # gives it, #2983), a `+∞` below a finite upper one (the difference overflowed)
        # is `lo`, and the sum is kept between the neighbours, which rounding
        # may leave. `-∞` beside `+∞` makes a NaN, which the reference raises
        # (#561). The sorted values and the count are bound once, as a lambda's
        # argument: Spark evaluates each copy of an expression.
        a = "sv_q"
        p = f"(greatest({a}.n - 1, 0) * {num})"
        rest = f"({p} % {den})"
        k = f"CAST({p} div {den} + 1 AS INT)"
        lo = f"try_element_at({a}.s, {k})"
        hi = f"try_element_at({a}.s, {k} + 1)"
        w = f"(CAST({rest} AS DOUBLE) / {self.float_lit(float(den))})"
        raw = f"({lo} + ({hi} - {lo}) * {w})"
        inf, neg = self.float_lit(math.inf), self.float_lit(-math.inf)
        # Equal neighbours are the value: `∞ − ∞` would make a NaN of two `+∞`.
        value = self.case_when(
            f"({rest} = 0 OR {lo} = {hi})",
            lo,
            self.case_when(
                f"({lo} = {neg} AND NOT {self.is_nan(hi)})",
                neg,
                self.case_when(
                    f"({raw} = {inf} AND NOT ({hi} = {inf}))",
                    lo,
                    f"greatest({lo}, least({raw}, {hi}))",
                ),
            ),
        )
        if self.guards:
            both = f"({rest} <> 0 AND {lo} = {neg} AND {hi} = {inf})"
            fail = self.raise_("domain error", f"element_at({a}.s, 1)", "float", "domain")
            value = self.case_when(both, fail, value)
        value = self.case_when(f"{a}.n = 0", self.null("float"), value)
        bound = f"array(named_struct('s', {s}, 'n', {n}))"
        return f"element_at(transform({bound}, {a} -> {value}), 1)"

    def mode(self, v: str, order: Sequence[str]) -> str:
        raise Unsupported(
            "mode() sorted by anything but its own value, ascending, is not supported on Spark: "
            "sort the MODE by its own value ascending, or run it with engine='duckdb'"
        )

    def smallest_mode(self, v: str) -> str:
        # `mode(v, true)`: of the most frequent values, the smallest (spark-first-last).
        return f"mode({v}, true)"

    # Literals

    def str_lit(self, s: str) -> str:
        s = s.replace("\\", "\\\\").replace("'", "\\'")
        # Control characters as escapes, so every query is one line of text.
        return "'" + "".join(f"\\u{ord(c):04x}" if ord(c) < 32 else c for c in s) + "'"

    def timestamp_lit(self, micros: int) -> str:
        literal = super().timestamp_lit(micros)
        if not literal.startswith("TIMESTAMP '"):
            raise AssertionError(f"the base's timestamp literal has another form: {literal}")
        return literal.replace("TIMESTAMP", "TIMESTAMP_NTZ", 1)

    # Integers: ANSI mode raises on BIGINT overflow.

    def trunc_div(self, a: str, b: str) -> str:
        return f"({a} div {b})"

    def trunc_mod(self, a: str, b: str) -> str:
        return f"({a} % {b})"

    def int_product(self, a: str, n: str) -> str:
        # Partial products grow in magnitude, so the checked `*` raises
        # exactly when the result leaves 64 bits.
        reps = f"array_repeat({a}, CAST({n} AS INT))"
        return f"aggregate({reps}, {self.int_lit(1)}, (acc, e) -> acc * e)"

    # The generated, proved lowering (`engines/spark/Sverify/Spark/Lowering.lean`, #271)

    def lowered(
        self, fn: str, args: list[str], kind: Kind, consts: Sequence[float | int | None] = ()
    ) -> str | None:
        return render(
            fn,
            args,
            lambda message, dep: self.raise_always(message, dep, kind, raised_issue(message)),
            self.float_lit,
            self.int_lit,
            self.guards,
            consts,
            engine="spark",
            call=self._call,
            date_lit=lambda days: f"date_from_unix_date({days})",
        )

    def _call(self, name: str, xs: list[str]) -> str | None:
        """A call of a Spark template, as `Profile.spark` states Spark computes
        it: `FLOOR` and `CEIL` give a `BIGINT`, which the template applies only
        below 2⁵², so the cast back is exact."""
        match name, xs:
            case ("ffloor" | "Substrait.UnFn.fceil") as f, [x]:
                return f"CAST({'FLOOR' if f == 'ffloor' else 'CEIL'}({x}) AS DOUBLE)"
            case "Substrait.BinFn.dateAdd", [d, n]:
                return f"date_add({d}, CAST({n} AS INT))"
            case "Substrait.BinFn.dateDiff", [a, b]:
                return f"CAST(datediff({a}, {b}) AS BIGINT)"
            case str(b), [x, y] if b.startswith("bit:"):
                return self.fn(b.removeprefix("bit:"), x, y)
        return None

    # Doubles

    def _table(self, fn: str, args: list[str], kind: Kind) -> str:
        """`fn` from Spark's table, which has an entry for it."""
        low = self.lowered(fn, args, kind)
        if low is None:
            raise RuntimeError(f"Spark's lowering table has no entry for {fn}")
        return low

    def float_floor(self, x: str) -> str:
        return self._table("ffloor", [x], "float")

    def float_ceil(self, x: str) -> str:
        return self._table("Substrait.UnFn.fceil", [x], "float")

    def float_round(self, x: str) -> str:
        # Half away from zero on the shortest decimal of the double, which is
        # the double's own rounding (a halfway double prints as one).
        return f"ROUND({x})"

    def float_round_even(self, x: str) -> str:
        # `BROUND` is HALF_EVEN on the double's shortest decimal, which at zero digits is
        # IEEE's half-to-even: a double prints as `k.5` only when it is `k + 0.5` (D55).
        return f"BROUND({x})"

    def float_pow(self, a: str, b: str) -> str:
        raise self.to_duckdb(
            "Spark's POWER calls StrictMath.pow (fdlibm), whose rounding is not the Lean "
            "model's pow (spark-elem-rounding), and power(±1, ±inf) is NaN there where the "
            "model's C pow gives 1 (pow_one_inf, spark-math-domain)"
        )

    def float_abs(self, a: str) -> str:
        return f"ABS({a})"  # spark-zero-sign

    def float_to_int(self, x: str) -> str:
        # The cast saturates at 2⁶³ (spark-cast-double-to-int): the generated, proved
        # template raises there before the cast (`Spark.ftoiEntry`, ruling 290).
        low = self.lowered("Substrait.UnFn.ftoi", [x], "int")
        assert low is not None, "Spark's lowering table has no entry for ftoi"
        return low

    def float_to_int_or_null(self, x: str) -> str:
        # `TRY_CAST` turns the double 2⁶³ into `MAX` (spark-cast-double-to-int,
        # spark-try-variants): the generated, proved template gives NULL there before
        # the cast (`Spark.ftoiOrNullEntry`).
        return self._table("Substrait.UnFn.ftoiOrNull", [x], "int")

    def is_nan(self, x: str) -> str:
        return f"isnan({x})"

    # Temporal

    def interval_micros(self, iv: str) -> str:
        # A day-time interval cast to a decimal counts seconds of its end
        # field, so it is made DAY TO SECOND first; 18 integer digits hold
        # every interval Spark has, and the product is exact.
        secs = f"CAST(CAST({iv} AS INTERVAL DAY TO SECOND) AS DECIMAL(24, 6))"
        return f"CAST({secs} * 1000000 AS BIGINT)"

    def time_add_micros(self, ts: str, us: str, sub: bool) -> str:
        return f"timestampadd(MICROSECOND, {f'-({us})' if sub else us}, {ts})"

    def date_time(self, d: str) -> str:
        return f"CAST({d} AS TIMESTAMP_NTZ)"

    # Times of day: through the microseconds since midnight, `time_diff` and
    # `time_from_micros` (spark-time-type, with spark.sql.timeType.enabled).

    def _tod_micros(self, t: str) -> str:
        return f"time_diff('MICROSECOND', TIME '00:00:00', {t})"

    def time_part(self, part: str, t: str) -> str:
        # `Time.partOf` of the microseconds: Spark's own `second` drops the
        # fraction, and it has no `MICROSECOND` field of a TIME.
        found = _CLOCK_PARTS.get(part.lower())
        if found is None:
            raise self.not_written(f"date_part {part!r} of a time of day")
        div, mod = found
        return f"(({self._tod_micros(t)} div {div}) % {mod})"

    def time_add(self, t: str, micros: int) -> str:
        # Spark's `TIME + INTERVAL` raises past midnight (spark-time-type);
        # the reference wraps. `0 ≤ micros <` a day, so the sum stays in 64 bits.
        day = 86_400_000_000
        return f"time_from_micros(({self._tod_micros(t)} + {micros}) % {day})"

    def time_trunc(self, unit: str, t: str) -> str:
        return f"time_trunc({self.str_lit(unit.upper())}, {t})"

    def date_part(self, part: str, ts: str) -> str:
        sec = f"extract(SECOND FROM {ts})"
        value = {
            "week": f"extract(WEEK FROM {ts})",
            "dow": f"(dayofweek({ts}) - 1)",
            "doy": f"dayofyear({ts})",
            # A second's fraction is never negative, so the cast's truncation floors it.
            "second": f"second({ts})",
            "millisecond": f"CAST({sec} * 1000 AS BIGINT)",
            "microsecond": f"CAST({sec} * 1000000 AS BIGINT)",
        }.get(part, f"{part}({ts})")
        return self.cast(value, "int")

    def date_trunc(self, unit: str, ts: str) -> str:
        # `date_trunc` returns TIMESTAMP_LTZ; these stay in NTZ and DATE.
        sec = f"extract(SECOND FROM {ts})"
        day = f"CAST({ts} AS DATE)"
        match unit:
            case "microsecond":
                return ts
            case "millisecond":
                return f"({ts} - make_dt_interval(0, 0, 0, {sec} - FLOOR({sec} * 1000) / 1000))"
            case "second":
                return f"({ts} - make_dt_interval(0, 0, 0, {sec} - FLOOR({sec})))"
            case "minute":
                return f"({ts} - make_dt_interval(0, 0, 0, {sec}))"
            case "hour":
                return f"({ts} - make_dt_interval(0, 0, minute({ts}), {sec}))"
            case "day":
                return f"CAST({day} AS TIMESTAMP_NTZ)"
            case "week":
                # dayofweek: Sunday 1, Monday 2.
                return f"CAST(date_sub({day}, (dayofweek({ts}) + 5) % 7) AS TIMESTAMP_NTZ)"
        return f"CAST(trunc({day}, {self.str_lit(unit.upper())}) AS TIMESTAMP_NTZ)"

    def date_days(self, d: str) -> str:
        return f"CAST(unix_date({d}) AS BIGINT)"

    def date_add_days(self, d: str, n: str) -> str:
        return self._table("Substrait.BinFn.dateAdd", [d, n], "date")

    def add_months(self, x: str, months: int, kind: Kind) -> str:
        # `add_months` clamps to the end of a shorter month, as
        # `Time.addMonths` (since Spark 3.0 also from a month's last day).
        if kind == "time":
            return f"({x} + make_ym_interval(0, {months}))"
        return f"add_months({x}, {months})"

    def as_time(self, us: str) -> str:
        # The session time zone is UTC, so the NTZ cast keeps the instant's clock.
        return f"CAST(timestamp_micros({us}) AS TIMESTAMP_NTZ)"

    def to_instant(self, ts: str) -> str:
        # The session time zone is UTC, so the cast keeps the microseconds.
        return f"CAST({ts} AS TIMESTAMP_LTZ)"

    def to_naive(self, instant: str) -> str:
        return f"CAST({instant} AS TIMESTAMP_NTZ)"

    def time_micros(self, ts: str) -> str:
        # The session time zone is UTC, so the LTZ cast keeps the wall clock.
        return f"unix_micros(CAST({ts} AS TIMESTAMP_LTZ))"

    # Aggregates

    def int_sum(self, v: str) -> str:
        total = f"SUM(CAST({v} AS DECIMAL(38,0)))"
        fail = self.raise_("integer overflow in SUM", total, "int", "sumWraps")
        inside = f"{total} BETWEEN {I64_MIN} AND {I64_MAX}"
        return f"(CASE WHEN {inside} THEN CAST({total} AS BIGINT) ELSE {fail} END)"

    def int_avg(self, v: str, over: str) -> str:
        # An exact DECIMAL(38,0) sum; `div` truncates toward zero.
        total = f"SUM(CAST({v} AS DECIMAL(38,0))) {over}"
        return f"CAST({total} div COUNT({v}) {over} AS BIGINT)"

    def window_int_sum(self, v: str, over: str) -> str:
        total = f"SUM(CAST({v} AS DECIMAL(38,0))) {over}"
        fail = self.raise_("integer overflow in SUM", total, "int", "sumWraps")
        inside = f"{total} BETWEEN {I64_MIN} AND {I64_MAX}"
        return f"(CASE WHEN {inside} THEN CAST({total} AS BIGINT) ELSE {fail} END)"

    def day_interval(self, days: int) -> str:
        return f"INTERVAL {days} DAYS"

    # Decimals

    def decimal_arith(
        self, op: str, a: str, b: str, sa: int, k: Dec, kinds: tuple[Kind, Kind] | None = None
    ) -> str:
        if kinds is None:
            raise Unsupported(f"decimal {op} of operands of unknown types on Spark; {DUCKDB_ONLY}")
        (p1, s1), (p2, s2) = (_digits(x) for x in kinds)
        if op == "*":
            p, sc = p1 + p2 + 1, s1 + s2
        else:
            sc = max(s1, s2)
            p = max(p1 - s1, p2 - s2) + sc + 1
        if p > 38 and sc > 6:
            # spark-decimal-arith: Spark cuts the scale to fit 38 digits.
            raise Unsupported(
                f"decimal {op} of DECIMAL({p1}, {s1}) and DECIMAL({p2}, {s2}) on Spark: "
                f"its type DECIMAL({p}, {sc}) has more than 38 digits, and Spark rounds it "
                "to fewer decimal places; cast an operand to fewer digits"
            )
        return self.cast(f"({a} {op} {b})", k)

    def decimal_pair(self, what: str, ka: Kind | None, kb: Kind | None) -> None:
        """Spark brings two decimals of different scales (a comparison, `IN`, a join key,
        `GREATEST`, `LEAST`) to the wider type `DECIMAL(max(p₁ - s₁, p₂ - s₂) + max(s₁,
        s₂), max(s₁, s₂))`, and where that has more than 38 digits cuts the scale, which
        rounds the operand of the higher scale: `CAST(2 AS DECIMAL(38,0)) =
        CAST(1.5 AS DECIMAL(38,10))` is true, and `GREATEST` of `1.50` and `1.5000000001`
        is `1.50` (spark-decimal-compare-scale). A pair that fits compares exactly. An
        operand of another or unknown kind (a `NULL` literal) is not checked."""
        if not (isinstance(ka, Dec) or ka == "int") or not (isinstance(kb, Dec) or kb == "int"):
            return
        (p1, s1), (p2, s2) = _digits(ka), _digits(kb)
        wide = max(p1 - s1, p2 - s2) + max(s1, s2)
        if s1 != s2 and wide > 38:
            raise Unsupported(
                f"{what} of DECIMAL({p1}, {s1}) with DECIMAL({p2}, {s2}) on Spark: "
                f"its common type has {wide} digits, and Spark rounds the operand of "
                "the higher scale to fit 38 (spark-decimal-compare-scale); "
                "cast an operand to fewer digits"
            )

    def decimal_neg(self, a: str, k: Dec | None = None) -> str:
        # SP-1: `-x` rounds past 34 significant digits. `0 - x`, with a zero of
        # `x`'s type, needs one digit more than `x`, so it is exact where that
        # keeps the scale: up to 37 digits, or 38 at scale 6 or less.
        if k is not None and k.p <= 34:
            return f"(-{a})"
        if k is not None and (k.p <= 37 or k.s <= 6):
            return self.cast(f"({self.decimal_lit(0, k)} - {a})", k)
        raise self.to_duckdb(
            f"negation of a DECIMAL({k.p if k else '?'}, {k.s if k else '?'}) on Spark: "
            "Spark rounds -x past 34 digits and 0 - x past scale 6 at 38 digits (SP-1)",
            "see #27",
            "cast it to 34 digits or fewer",
        )

    def decimal_abs(self, a: str, k: Dec | None = None) -> str:
        # SP-1: `abs` negates a negative value as `-x` does.
        return f"(CASE WHEN {a} < 0 THEN {self.decimal_neg(a, k)} ELSE {a} END)"

    def decimal_cast(self, a: str, k: Dec, src: Kind | None = None) -> str:
        if src != "float":
            return self.cast(a, k)
        if k.p > 18:
            raise self.to_duckdb(
                f"CAST of a double to DECIMAL({k.p}, {k.s}) on Spark: Spark reads the "
                "double as its shortest text, which past 18 digits is not its value",
                "see #27",
                "cast to 18 digits or fewer",
            )
        # `round(x · 10ˢ)` in doubles, halves away from zero (Spark's `ROUND` of
        # a double rounds its shortest text, which keeps every half where it
        # is); whole doubles below 2⁶³ are exact as `BIGINT`s.
        scale = self.float_lit(float(10**k.s))
        units = self.cast(f"CAST(ROUND({a} * {scale}) AS BIGINT)", Dec(k.p, 0))
        return self.cast(f"({units} * {self.decimal_lit(1, Dec(k.s + 1, k.s))})", k)

    def decimal_to_int(self, a: str) -> str:
        # Truncates toward zero; ANSI raises outside 64 bits.
        return f"CAST({a} AS BIGINT)"

    def decimal_to_wide(self, a: str) -> str | None:
        # `dtrunc` at 38 digits, so `narrow` tests the 64-bit range before the cast
        # to BIGINT, which then cannot fail: a bare cast raises Spark's own error
        # first (spark-decimal-trunc-wide, ruling 485). `floor` and `ceil` are
        # exact at every scale; the sign is tested on `floor`, at scale 0, since
        # `x < 0` rounds a decimal past 38 digits of common type
        # (spark-decimal-compare-scale).
        down = f"floor({a})"
        return f"CAST(CASE WHEN {down} < 0 THEN ceil({a}) ELSE {down} END AS DECIMAL(38,0))"

    def decimal_to_float(self, a: str) -> str:
        # Correctly rounded (spark-decimal-to-double).
        return self.cast(a, "float")

    def decimal_div(self, a: str, b: str, sa: int, k: Dec) -> str:
        """`a / b`, a decimal of scale `sa` by an integer, at scale `k.s`, half
        away from zero (`roundDivInt?`), NULL for `b = 0`. Spark's own quotient
        rounds at a scale of its own first (spark-decimal-arith), so the
        quotient is split exactly: `a = q·b + r` (`%` keeps `a`'s sign), the
        whole part `q = (a - r) / b`, and the rounded tail `t = r·10ᵏ / b`
        as integers below 10³² (`DIV` truncates, so `2R ± b` rounds half away
        from zero). Each step's type stays within what Spark keeps exact."""
        ks, whole = k.s, k.p - k.s
        if ks > 12 or whole > 32 or (k.p > 37 and ks > 6):
            raise self.to_duckdb(
                f"decimal division (an AVG of decimals) to DECIMAL({k.p}, {ks}) on Spark: "
                "past 12 decimal places, 32 integer digits, or 37 digits at more than 6 "
                "places, Spark rounds a step of the exact quotient (spark-decimal-arith)",
                "see #27, after 1.0",
                "cast it to fewer digits",
            )
        n = self.cast(f"NULLIF({b}, 0)", Dec(20, 0))  # `-n` and `2n` past 64 bits
        r = f"({a} % {n})"
        q = self.cast(f"(({a} - {r}) / {n})", Dec(max(whole, 1), 0))
        big = f"({r} * {10**ks})"
        sign = f"CASE WHEN ({big} < 0) <> ({n} < 0) THEN -{n} ELSE {n} END"
        tail = f"((2 * {big} + {sign}) DIV (2 * {n}))"
        tail = self.cast(tail, Dec(ks + 1, 0))
        frac = (
            self.cast(f"({tail} * {self.decimal_lit(1, Dec(ks, ks))})", Dec(ks + 1, ks))
            if ks
            else tail
        )
        return self.cast(f"({q} + {frac})", k)

    def float_lit(self, f: float) -> str:
        # Spark reads the text `-0.0` as a decimal zero (spark-zero-sign): a double
        # literal takes the suffix.
        return "-0.0D" if str(f) == "-0.0" else super().float_lit(f)

    def float_extreme(self, fn: str, v: str, over: str) -> str:
        # NaN is the greatest double, and -0.0 equals 0.0, keeping whichever
        # came first (spark-nan-order, spark-zero-order): the codes' order up
        # to the zero. Which zero depends on row order and partitioning
        # (spark-zero-order), a member of the class (D47 rule 1, as amended).
        return f"{fn}({v}) {over}" if over else f"{fn}({v})"

    def like_pattern(self, p: str) -> str:
        # `core.like_pattern`'s form (#4492): Spark rejects an escape before any
        # character but `%`, `_` and itself (Y48), so those keep theirs and the
        # rest lose it; a newline too (DOTALL). `\z`, since Java's `$` also
        # matches before a final line break (Y49).
        kept = self.str_lit(r"(?s)(\\[%_\\])|\\(.)")
        p = f"regexp_replace({p}, {kept}, '$1$2')"
        odd = f"({p} RLIKE {self.str_lit(r'(^|[^\\])(\\\\)*\\\z')})"
        return f"(CASE WHEN {odd} THEN concat({p}, {self.str_lit(chr(92))}) ELSE {p} END)"

    @staticmethod
    def _int(x: str) -> str:
        """`x`, a BIGINT, as the INT Spark's `substring` takes: past the INT
        range it is cut to it, which no string reaches (spark-substring-range),
        where a cast would raise. NULL stays NULL (`GREATEST` and `LEAST` would
        skip it)."""
        return (
            f"(CASE WHEN {x} IS NULL THEN NULL "
            f"ELSE CAST(LEAST(GREATEST({x}, -2147483648), 2147483647) AS INT) END)"
        )

    def ntile(self, n: int, over: str) -> str:
        """Spark's NTILE takes an INT (#4359, U47)."""
        if n > 2**31 - 1:
            raise Unsupported("NTILE of more than 2147483647 buckets on Spark; use fewer buckets")
        return super().ntile(n, over)

    def substring(self, s: str, start: str, length: str | None) -> str:
        start = self._int(start)
        if length is None:
            return f"substring({s}, {start})"
        return f"substring({s}, {start}, {self._int(length)})"

    def black_box(self, row: BlackBox, args: list[str]) -> str:
        if row.name in ("octet_length", "strlen"):  # UTF-8 bytes, an INT (spark-string-plain)
            return self.cast(self.octet_length(*args), "int")
        return super().black_box(row, args)

    def regex_search(self, s: str, pattern: str) -> str:
        # The portable pattern in Java's syntax, as for extract and replace:
        # Java's `$` also matches before a final `\n`, its `.` stops at `\r`
        # (spark-regex, #4491).
        return f"({s} RLIKE {self.str_lit(java_regex(pattern))})"

    def regex_extract(self, s: str, pattern: str, group: int) -> str:
        # `''` without a match or for a group that took no part, as the
        # reference; a group past the pattern's raises on Spark (spark-regex),
        # where the reference gives `''`.
        if group > capture_groups(pattern, Unsupported):
            return f"(CASE WHEN {s} IS NULL THEN NULL ELSE '' END)"
        if _empty_shapes(pattern)[1]:
            raise self.to_duckdb(_REPEATED_EMPTY.format(pattern))
        return f"regexp_extract({s}, {self.str_lit(java_regex(pattern))}, {group})"

    def regex_replace(self, s: str, pattern: str, replacement: str, every: bool) -> str:
        empty, repeated = _empty_shapes(pattern)
        if repeated:
            raise self.to_duckdb(_REPEATED_EMPTY.format(pattern))
        if every and empty:
            raise self.to_duckdb(
                f"regexp_replace(…, 'g') with {pattern!r}, which can match '': Spark "
                "replaces an empty match right after a match, which the portable semantics skips "
                "(spark-regex)"
            )
        p = java_regex(pattern)
        if every:
            return (
                f"regexp_replace({s}, {self.str_lit(p)}, {self.str_lit(java_rewrite(replacement))})"
            )
        # Spark replaces every match: the first alone is the whole text as
        # prefix, match and rest, the prefix lazy, so the match is the
        # leftmost and the pattern's own first choice there.
        g = capture_groups(pattern, Unsupported)
        whole = f"\\A([\\s\\S]*?)({p})([\\s\\S]*)\\z"
        r = "$1" + java_rewrite(replacement, shift=2, after_ref=True) + f"${g + 3}"
        return f"regexp_replace({s}, {self.str_lit(whole)}, {self.str_lit(r)})"

    # Windows

    def over(self, partition: Sequence[str], order: Sequence[str]) -> str:
        if not order:
            raise self.to_duckdb("Spark window functions need an ORDER BY")
        return super().over(partition, order)

    def range_key(self, x: str, kind: Kind) -> str | None:
        # Spark casts a RANGE offset to the key's type and computes the bound
        # there: an offset past a narrow key's range raises on every input
        # (spark-range-offset-cast). As a BIGINT the key keeps its order and
        # takes any offset a plan holds, with DuckDB's raises at the edge rows.
        return f"CAST({x} AS BIGINT)" if kind == "int" else None

    def over_frame(self, partition: Sequence[str], order: Sequence[str], frame: str) -> str:
        # An aggregate over the whole partition needs no ORDER BY: Spark
        # aggregates the partition once (spark-window-agg).
        if not order and frame.endswith("BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"):
            return super().over(partition, order)[:-1] + f" {frame})"
        return super().over_frame(partition, order, frame)

    def lag(self, x: str, offset: int, default: str, over: str) -> str:
        return x if offset == 0 else super().lag(x, offset, default, over)

    def lead(self, x: str, offset: int, default: str, over: str) -> str:
        return x if offset == 0 else super().lead(x, offset, default, over)

    # Relations

    def row_ordinal(self) -> str:
        raise self.no_row_order("Spark")


#: The Spark SQL dialect `Node.to_sql` and `Report.to_sql` write.
SPARK: Dialect = SparkDialect("spark")


def _sorted(v: str, order: Sequence[str], keep: str | None = None) -> str:
    """The values of `v` in the rows where `keep` holds (every row without it),
    as structs `(v, k0, k1, …)` sorted by the keys `order` (`expr ASC|DESC NULLS
    FIRST|LAST`), each with its own direction and NULLs' place: `array_sort`
    with a comparator, a stable sort (`sortLe`; spark-first-last)."""
    keys = [term.rsplit(" ", 3) for term in order]
    fields = ", ".join([f"'v', {v}", *(f"'k{i}', {e}" for i, (e, _, _, _) in enumerate(keys))])
    cmp = "0"
    for i, (_, direction, _, nulls) in reversed(list(enumerate(keys))):
        lo, hi = ("1", "-1") if direction == "DESC" else ("-1", "1")
        null_lo, null_hi = ("-1", "1") if nulls == "FIRST" else ("1", "-1")
        a, b = f"sv_l.k{i}", f"sv_r.k{i}"
        # Two NULLs, or equal keys, fall through to the next key.
        cmp = (
            f"CASE WHEN {a} IS NULL AND {b} IS NOT NULL THEN {null_lo}"
            f" WHEN {b} IS NULL AND {a} IS NOT NULL THEN {null_hi}"
            f" WHEN {a} < {b} THEN {lo} WHEN {a} > {b} THEN {hi} ELSE {cmp} END"
        )
    collected = f"collect_list(named_struct({fields})){Dialect.agg_filter(keep)}"
    return f"array_sort({collected}, (sv_l, sv_r) -> {cmp})"


__all__ = ["SPARK", "SPARK_CONF"]


#: Spark's error for `raise_`'s guard (`Runner.fired_check`): the guard
#: writes `sverify: <message>: <value>` and Spark puts its error class before
#: it. Anchored at the start of the error's text, as DuckDB's is: another
#: error may quote the SQL that holds the guard's literal. The value is data,
#: so only the message is kept.
_FIRED = re.compile(r"\A\[USER_RAISED_EXCEPTION\] sverify: (?P<message>[^:\n]+): ")


def fired_check(error: BaseException) -> str | None:
    """The message of a guard `raise_` wrote, where Spark raised it."""
    m = _FIRED.match(str(error))
    return m["message"] if m else None


def col(name: str) -> Any:
    """The column called `name`, taken whole: a bare name is read as a path
    (`a.b` is field `b` of `a`) and a backtick ends a quoted one."""
    from pyspark.sql import functions as F

    return F.col(SPARK.quote(name))
