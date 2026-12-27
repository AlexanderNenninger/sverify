"""The DuckDB dialect.

DuckDB already raises on BIGINT overflow (`+`, `-`, `*` and negation), divides
doubles by IEEE 754 rules, has `isnan`, and numbers a table's rows in insertion
order with `rowid`. Its `=` and `<` on doubles are the model's: NaN equals
itself and is largest, and -0.0 equals 0.0 (D31 keeps the values raw). Its `//` truncates BIGINTs
(and is plain `/` on doubles), so integer division is built from `%`, which
truncates, and is exact whichever way `//` rounds; `error()` raises where
the portable semantics does.

Strings: `length`, `strpos` and `substring` count code points (DuckDB has
`*_grapheme` variants for grapheme clusters), and strings compare bytewise
without a collation. `LIKE` has no escape character by default, so the SQL
names one. Regular expressions are RE2's, Polars's Rust's: they agree on
the simple patterns of `Text.simpleRegex`, but `\\d`, `\\w` and `\\s` are
ASCII-only in RE2. `upper`/`lower` map case with utf8proc (black boxes in
Lean; `'ß'` stays one character, where Rust's `to_uppercase` writes `'SS'`).
So the SQL raises on non-ASCII text, where the engines would differ (#70).

Where DuckDB computes a function differently from the portable semantics (doubles'
NaN and ±inf, the elementary functions outside their domains, division and
`%` by zero, `MIN % -1`, `<<`, `overflow` = `SILENT` or `SATURATE`), the SQL is
the generated lowering's template, proved in Lean (`lowered`,
`sverify.sql.lowering`, `engines/duckdb/facts/` R15).

Times: `date_part`'s parts mean what they do in `Time.lean` (`millisecond`
and `microsecond` within the minute, `week` ISO, `dow` from Sunday) on the
proleptic calendar with a year 0. DuckDB's timestamps reach beyond the
portable profile's (0001-01-01 to 9999-12-31, D32), so the writer raises outside them
before `date_part`, truncation or date arithmetic. Adding months clamps to the
end of the month, as `Time.addMonths` does. The
timestamp 2⁶³ - 1 µs is DuckDB's `infinity` (and its range starts in 290309
BC), which `date_trunc` leaves as it is.
"""

import functools
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, ClassVar, Literal

from sverify.black_box import BlackBox
from sverify.engines.plan import stop_message
from sverify.sql.core import (
    I64_MAX,
    I64_MIN,
    Dec,
    Dialect,
    GuardIssue,
    Kind,
    Lst,
    Unsupported,
    entry,
    raised_issue,
    render,
)


def _order_by(order: Sequence[str]) -> str:
    """` ORDER BY …` of an ordered aggregate, nothing when it has no keys."""
    return f" ORDER BY {', '.join(order)}" if order else ""


#: DuckDB's table in the checker's `--lowering-table`, by its
#: `error_on_division_by_zero` setting: `on`, DuckDB's default and the one
#: sverify runs DuckDB with. Under other settings DuckDB computes other
#: values, and there is no proved table for them (#241).
TABLE = "on"

#: Why DuckDB refuses the text of a `DECIMAL(38, 38)` (D72, ruling 245): it prints a
#: `DECIMAL(p, p)` without its integer part, and has no wider type to print this one from.
DECIMAL_38_38 = (
    "a DECIMAL(38, 38) cast to VARCHAR is not supported on DuckDB: DuckDB prints it without its "
    "integer part and has no wider decimal to print it from; cast it to DECIMAL(38, 37) first"
)


def _no_raise(message: str, dep: str) -> str:
    raise ValueError(f"lowering table: an entry raises where none should ({message})")


def _no_float(v: float) -> str:
    raise ValueError(f"lowering table: a double literal where none should be ({v})")


def _hugeint(x: str) -> str:
    return f"CAST({x} AS HUGEINT)"


def _call(name: str, xs: list[str]) -> str | None:
    """A call of a template that DuckDB spells its own way; None for a spelling
    engines share (`sverify.sql.lowering`). The wrap-arounds (`dadd`, …) compute
    in 128 bits."""
    match name, xs:
        case "dadd", [x, y]:
            return f"({_hugeint(x)} + {y})"
        case "dsub", [x, y]:
            return f"({_hugeint(x)} - {y})"
        case "dmul", [x, y]:
            return f"({_hugeint(x)} * {y})"
        case "idiv", [x, y]:  # which truncates integers
            return f"({x} // {y})"
        case "bit:bitwise_shift_right", [x, y]:
            return f"({x} >> {y})"
        case "Substrait.BinFn.splitFirst", [s, t]:
            # The template calls it only for a pattern that is not empty (ruling 290,
            # duckdb-split-part).
            return f"split_part({s}, {t}, 1)"
        case "trunc", [x]:  # duckdb-decimal-trunc, ruling 284 V4 as amended
            return f"trunc({x})"
    return None


@functools.cache
def _dtrunc_entry() -> Any:
    tmpl = entry("duckdb", "Substrait.UnFn.dtrunc", 0)
    assert tmpl is not None, "DuckDB's table has a dtrunc entry at every scale"
    return tmpl


def _dtrunc(x: str, width: str = "HUGEINT") -> str:
    """DuckDB's decimal cast to an integer as its entry writes it at every scale
    (`Lowering.dtruncEntry`): `dtrunc k (x − x % 10ᵏ)`, the cast as a
    HUGEINT, which never raises on 38 digits, or as a BIGINT where the caller has the bound
    that it cannot fail (`width`). The template has one shape at every scale, so it is read
    at 0, once a process."""
    from sverify.sql import lowering

    assert width in ("HUGEINT", "BIGINT"), width
    return lowering.render_template(
        _dtrunc_entry(),
        [x],
        _no_raise,
        _no_float,
        str,
        call=lambda name, xs: (
            f"CAST({xs[0]} AS {width})" if name == "Substrait.UnFn.dtrunc" else _call(name, xs)
        ),
    )


#: The rows past which `quantile_disc` may not hold the position `QUANTILE_CONT` rounds to
#: (`DuckDBDialect.quantile`).
QUANTILE_ROWS = 10**14
#: The last position `list_position` gives right: DuckDB counts in 32 bits (#6245).
POSITIONS = 2**31 - 1


@dataclass(frozen=True)
class DuckDBDialect(Dialect):
    # The functions DuckDB spells its own way (`sverify._functions`). Its `<<` is
    # its lowering's (`Dialect.lowered`): it raises where bits are shifted out.
    spellings: ClassVar[Mapping[str, str]] = {
        "bitwise_and": "({0} & {1})",
        "bitwise_or": "({0} | {1})",
        "bitwise_xor": "xor({0}, {1})",
        "bitwise_shift_right": "({0} >> {1})",
        "character_length": "length({0})",
        "strpos": "strpos({0}, {1})",
        "ends_with": "suffix({0}, {1})",
    }
    # DuckDB computes decimals exactly (#27): `+`, `-` and `×` at the types the
    # reference gives them, casts rounding half away from zero.
    decimals: bool = True
    # NaN equals NaN and sorts above `+inf` (duckdb-nan-order).
    nan_orders: ClassVar[bool] = True
    # Never NULL too, by duckdb-current-timestamp-per-statement's probe (ruling
    # 395, W5).
    context_native: ClassVar[Mapping[str, tuple[str, str]]] = {
        "now": ("CURRENT_TIMESTAMP", "timestamp[us, tz=UTC]"),
        "today": ("CURRENT_DATE", "date32[day]"),
    }
    orders_text: bool = True
    # Measured on homelab (ruling 212 C6, #1608 item 7): 10M rows, 4 threads,
    # 3.5× on a table, 2.0× behind a join, 1.9× with many groups, and 0.98× where
    # every group's sum is infinite. ANY is proved and SCALED_CONSTANT probed
    # (duckdb-sum-double).
    two_stage_sums: ClassVar[bool] = True

    def type_name(self, kind: Kind) -> str:
        return "DOUBLE" if kind == "float" else super().type_name(kind)

    def cte_hint(self, materialized: bool) -> str:
        # DuckDB materializes a CTE once by default, and evaluates a NOT MATERIALIZED
        # one per reference (duckdb-exec-cte-shared): the writer says which.
        return "MATERIALIZED " if materialized else "NOT MATERIALIZED "

    def bare_limit(self, count: int) -> str:
        # DuckDB 2.0 drops a bare LIMIT over an outer join whose optional side its
        # statistics prove empty (DD-27, #5352), also inside a view, which reads as a
        # table here. It keeps one with an OFFSET, which costs at most 0.5 ms.
        return f"{super().bare_limit(count)} OFFSET 0"

    def interval_lit(self, micros: int) -> str:
        return f"to_microseconds({self.int_lit(micros)})"

    def interval_micros(self, iv: str) -> str:
        return f"epoch_us({iv})"

    native_asof: ClassVar[bool] = True
    # A tolerance keeps the plan's range join, which skips most pairs (#1463).
    asof_range: ClassVar[bool] = True
    # The checker's engine plan, its aggregate shims written (#2902).
    engine_plan: ClassVar[bool] = True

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
        # DuckDB's own join over the two sides, which reads neither their
        # aliases nor the compared kinds.
        cond = " AND ".join([*(f"{a} = {b}" for a, b in eqs), f"{on[0]} >= {on[1]}"])
        return f"{left} ASOF {'LEFT ' if outer else ''}JOIN {right} ON {cond}"

    def time_add_micros(self, ts: str, us: str, sub: bool) -> str:
        return f"({ts} {'-' if sub else '+'} to_microseconds({us}))"

    def join_term(self, a: str) -> str:
        # From `a = b AND f(a) = 1` DuckDB makes `f(b) = 1` and evaluates it on the other
        # input, on rows the join drops too, where it may raise though the plan is proved
        # (duckdb-exec-filter-pushdown, #5464). It does so for comparisons, not for a CASE.
        return self.case_when(a, self.bool_lit(True), self.bool_lit(False))

    def is_nan(self, x: str) -> str:
        return f"isnan({x})"

    def raise_(self, message: str, dep: str, kind: Kind, issue: GuardIssue) -> str:
        # NULL where `dep` is, as `Dialect.raise_` promises (#4511): `concat`
        # reads a NULL as '', so `error` alone raised there.
        text = f"concat({self.str_lit(f'sverify: {message}: ')}, CAST({dep} AS VARCHAR))"
        fail = self.cast(f"error({text})", kind)
        return f"(CASE WHEN {dep} IS NULL THEN {self.null(kind)} ELSE {fail} END)"

    def trunc_div(self, a: str, b: str) -> str:
        # The dividend minus the remainder divides exactly, however `//` rounds. `MIN % -1`
        # raises at 2.0.0 and is 0 at 2.0.1 (`duckdb-int-modulus-min-neg-one`); there the
        # quotient `MIN // -1` overflows, and the raise comes from `//`.
        return f"(({a} - ({a} % {b})) // {b})"

    def trunc_mod(self, a: str, b: str) -> str:
        return f"({a} % {b})"

    def int_product(self, a: str, n: str) -> str:
        return f"list_reduce(list_transform(range({n}), lambda i: {a}), lambda x, y: x * y)"

    def float_to_int(self, x: str) -> str:
        # DuckDB's cast rounds half to even (duckdb-R9): the generated, proved
        # template truncates first (`Lowering.ftoi_agree`, ruling 284). The cast
        # raises on NaN, ±inf and values outside 64 bits. The template's cast is
        # the BIGINT: no wrap-around to cast back.
        # Without the table's entry, the hand-written truncation: a bare cast would round.
        return self.lowered("Substrait.UnFn.ftoi", [x], "float") or f"CAST(trunc({x}) AS BIGINT)"

    def decimal_to_wide(self, a: str) -> str | None:
        # The generated, proved template of a decimal cast to an integer at every scale
        # (`Lowering.dtruncEntry`, ruling 284 as amended): `x − x % 10ᵏ` rendered
        # `trunc(x)` (duckdb-decimal-trunc), cast to HUGEINT, which never raises on 38 digits.
        return _dtrunc(a)

    def decimal_to_int(self, a: str) -> str:
        # A bare `dtrunc` is the parser's only where its decimal has at most 18 integer
        # digits (`Parse.lean`, `Lowering.dtrunc_bare_fits`), so the entry's cast of
        # `trunc(x)` can be the BIGINT itself: it cannot fail, and it skips the HUGEINT
        # (ruling 284's X3, a third of the time, X5).
        return _dtrunc(a, "BIGINT")

    def float_to_int_or_null(self, x: str) -> str:
        # NULL where `float_to_int` raises: the template's `TRY_CAST` of the
        # truncated value (`Lowering.ftoiOrNull_agree`).
        return (
            self.lowered("Substrait.UnFn.ftoiOrNull", [x], "float")
            or f"TRY_CAST(trunc({x}) AS BIGINT)"
        )

    def lowered(
        self, fn: str, args: list[str], kind: Kind, consts: Sequence[float | int | None] = ()
    ) -> str | None:
        sql = self.template(
            fn,
            args,
            lambda message, dep: self.raise_always(message, dep, kind, raised_issue(message)),
            self.guards,
            consts,
        )
        # Wrap-arounds compute in HUGEINT: the result is a BIGINT again.
        return self.cast(sql, "int") if sql is not None and kind == "int" else sql

    def template(
        self,
        fn: str,
        args: Sequence[str],
        raise_: Callable[[str, str], str],
        guards: bool = True,
        consts: Sequence[float | int | None] = (),
    ) -> str | None:
        """`fn` as its generated, proved template writes it
        (`engines/duckdb/Sverify/DuckDB/Lowering.lean`), a wrap-around still a HUGEINT."""

        def int_lit(i: int) -> str:
            return self.int_lit(i) if -(2**63) <= i < 2**63 else _hugeint(str(i))

        return render(
            fn, args, raise_, self.float_lit, int_lit, guards, consts, engine=TABLE, call=_call
        )

    # `ROUND`, `ROUND_EVEN`, `CEIL` and `ROUND(x, d)` are DuckDB's own: IEEE's zero, the
    # reference's (duckdb-R15-round, duckdb-round-digits-2, D75).

    def float_round_to(self, x: str, digits: int) -> str:
        # The rendering of `round(x, d)` (`Lowering.duckdbRenderings`): at 1 to 22 digits
        # DuckDB 2.0.1's own call lets the exact product decide a midpoint
        # (duckdb-round-digits-3), so the reference's formula, `round(x * 10^d) / 10^d`
        # through `float_round`, as Spark's writer has it. Elsewhere DuckDB's own call (D75).
        from sverify.sql import lowering

        if digits in (lowering.rendered("duckdb", "UnFn.froundTo") or ()):
            return super().float_round_to(x, digits)
        return f"ROUND({x}, {digits})"

    def float_round_even(self, x: str) -> str:
        return f"ROUND_EVEN({x}, 0)"

    def row_ordinal(self) -> str:
        return "rowid"

    @staticmethod
    def _unscaled(x: str, s: int) -> str:
        """The integer `x · 10ˢ` of a decimal of scale `s`, as a HUGEINT, without
        the product (DuckDB's `DECIMAL(38) * 10ˢ` raises where `x` has more
        than `38 - s` integer digits): the integer part, then the fraction.
        The fraction `f` keeps scale `s`, so `f · 10ˢ` needs `2s` digits; past
        scale 19 it is split at 19 places (#2668), `TRUNC(f, 19) · 10¹⁹` and
        the rest, which is below `10⁻¹⁹` and so exact at scale `s - 19` once
        multiplied by `10¹⁹`: no step needs more than 38 digits."""
        if not s:
            return f"CAST({x} AS HUGEINT)"
        whole = f"CAST(TRUNC({x}) AS HUGEINT) * {10**s}"
        f = f"({x} - TRUNC({x}))"
        if s <= 19:
            return f"({whole} + CAST({f} * {10**s} AS HUGEINT))"
        hi = f"TRUNC({f}, 19)"
        top = f"CAST(CAST({hi} AS DECIMAL(38, 19)) * {10**19} AS HUGEINT) * {10 ** (s - 19)}"
        rest = f"CAST(({f} - {hi}) * {10**19} AS DECIMAL(38, {s - 19}))"
        return f"({whole} + {top} + CAST({rest} * {10 ** (s - 19)} AS HUGEINT))"

    def decimal_to_str(self, a: str, p: int, s: int) -> str:
        """DuckDB prints a `DECIMAL(p, p)` without its integer part (`.500`): the text of the
        decimal at one more digit of precision has it (D72, `UnFn.dwiden`, ruling 245). A
        `DECIMAL(38, 38)` has no wider type."""
        if p != s:
            return super().decimal_to_str(a, p, s)
        if p >= 38:
            raise Unsupported(DECIMAL_38_38)
        return self.cast(self.cast(a, Dec(p + 1, s)), "str")

    def decimal_div(self, a: str, b: str, sa: int, k: Dec) -> str:
        """As the base writes it, with the quotient `⌊(2·|u|·f + |n|) / 2|n|⌋`
        (`f = 10ᵏ`) split as `|u| = q·|n| + r`: `q·f` plus the rounded tail
        `⌊(r·f + ⌊|n|/2⌋) / |n|⌋`, the same integer (#1497). The divisor has
        at most 64 bits (the writer refuses a wider one), so `r·f` stays within
        a HUGEINT for `f ≤ 10¹⁹`, and `q·f` wherever the result fits."""
        if k.s - sa > 19:
            raise Unsupported(
                f"decimal division from scale {sa} to scale {k.s} on DuckDB: a step of "
                "more than 19 places passes a HUGEINT (#2824); divide at fewer places"
            )
        u = self._unscaled(a, sa)
        n = f"CAST({b} AS HUGEINT)"
        sign = f"CASE WHEN ({u} < 0) <> ({n} < 0) THEN -1 ELSE 1 END"
        f = 10 ** (k.s - sa)
        mag = (
            f"((ABS({u}) // ABS({n})) * {f} + ((ABS({u}) % ABS({n})) * {f} + ABS({n}) // 2) "
            f"// ABS({n}))"
        )
        q = self.cast(f"({sign} * {mag})", Dec(38, 0))
        scaled = f"{q} * {self.decimal_lit(1, Dec(max(k.s, 1), k.s))}"
        return self.case_when(f"{n} = 0", self.null(k), self.cast(scaled, k))

    def decimal_compare(
        self,
        op: str,
        a: str,
        ka: Kind | None,
        b: str,
        kb: Kind | None,
        lits: tuple[tuple[int, int] | None, tuple[int, int] | None] = (None, None),
    ) -> str:
        """A decimal against a constant that fits its type is compared in that type:
        `x < CAST(c AS DECIMAL(p, s))` for `x` of `Dec(p, s)` and an integer or
        decimal `c` of scale at most `s` with `|c·10ˢ| ≤ 10ᵖ - 1`. The cast is
        exact and cannot raise, a NULL `x` gives NULL, and DuckDB compares two
        decimals of one type natively. It relies on what `_unscaled` relies on:
        `x` has the scale of its kind. A larger constant, a finer one and two
        columns take the form below.

        Decimals of different scales compared as integers: DuckDB casts both
        sides to one `DECIMAL(38, s)` and raises on a value that does not fit
        (duckdb-decimal-compare-scale, #1498). With `m = 10ᵏ` for the scale
        gap, the low-scale side `L` and the high-scale side `H` as unscaled
        integers: `L·m = H` is `L = H // m ∧ H % m = 0` (`//` truncates, and
        is exact where the remainder is 0), `L·m < H` is `L < ⌈H/m⌉`, and
        `H < L·m` is `⌊H/m⌋ < L`. Each is NULL where `L` or `H` is: `H % m = 0`
        is kept unknown for a NULL `L`, since `NULL AND FALSE` is FALSE (#2664)."""

        for x, kx, lit, flip in ((a, ka, lits[1], False), (b, kb, lits[0], True)):
            if isinstance(kx, Dec) and lit is not None and lit[1] <= kx.s:
                m = lit[0] * 10 ** (kx.s - lit[1])
                if abs(m) < 10**kx.p:
                    c = self.decimal_lit(m, kx)
                    return super().decimal_compare(op, c if flip else x, kx, x if flip else c, kx)

        def scale(k: Kind | None) -> int | None:
            return k.s if isinstance(k, Dec) else 0 if k == "int" else None

        sa, sb = scale(ka), scale(kb)
        if sa is None or sb is None or sa == sb:
            return super().decimal_compare(op, a, ka, b, kb)
        lo_is_a = sa < sb
        (low, sl), (high, sh) = ((a, sa), (b, sb)) if lo_is_a else ((b, sb), (a, sa))
        m = 10 ** (sh - sl)
        ul, uh = self._unscaled(low, sl), self._unscaled(high, sh)
        if op == "eq":
            return f"({ul} = {uh} // {m} AND ({uh} % {m} = 0 OR {ul} IS NULL))"
        if lo_is_a:  # L·m < H
            return f"({ul} < {uh} // {m} + CASE WHEN {uh} % {m} > 0 THEN 1 ELSE 0 END)"
        return f"({uh} // {m} - CASE WHEN {uh} % {m} < 0 THEN 1 ELSE 0 END < {ul})"  # H < L·m

    def int_sum(self, v: str) -> str:
        # SUM of BIGINT is a HUGEINT: exact.
        total = f"SUM({v})"
        fail = self.raise_("integer overflow in SUM", total, "int", "sumWraps")
        inside = f"{total} BETWEEN {I64_MIN} AND {I64_MAX}"
        return (
            f"(CASE WHEN {total} IS NULL THEN {self.null('int')} WHEN {inside} "
            f"THEN CAST({total} AS BIGINT) ELSE {fail} END)"
        )

    def int_avg(self, v: str, over: str) -> str:
        # SUM of BIGINT is a HUGEINT, so the sum is exact; `//` truncates.
        return f"CAST(SUM({v}) {over} // COUNT({v}) {over} AS BIGINT)"

    def window_int_sum(self, v: str, over: str) -> str:
        # SUM of BIGINT is a HUGEINT: exact.
        total = f"SUM({v}) {over}"
        fail = self.raise_("integer overflow in SUM", total, "int", "sumWraps")
        inside = f"{total} BETWEEN {I64_MIN} AND {I64_MAX}"
        return (
            f"(CASE WHEN {total} IS NULL THEN {self.null('int')} WHEN {inside} "
            f"THEN CAST({total} AS BIGINT) ELSE {fail} END)"
        )

    def float_extreme(self, fn: str, v: str, over: str) -> str:
        # DuckDB orders doubles as the codes do: NaN above `+∞` (#371). Of equal
        # zeros it keeps the one it read last (duckdb-minmax-zero-sign), a member of
        # the class (D47 rule 1, as amended).
        return f"{fn}({v}) {over}" if over else f"{fn}({v})"

    def pick(self, fn: str, v: str, order: Sequence[str], keep: str | None = None) -> str:
        # DuckDB's own `first`/`last`, which keep NULLs (duckdb-agg-keeps-nulls):
        # the plan's filter skips them (ruling 347). The group's values are not
        # gathered into a list (4x faster on 5M rows, #810).
        return f"{fn}({v}{_order_by(order)}){self.agg_filter(keep)}"

    def window_pick(self, fn: str, v: str, w: str, ignore_nulls: bool) -> str:
        # `IGNORE NULLS` only where the plan states the skip (ruling 353); without it,
        # DuckDB's own `FIRST_VALUE` keeps a NULL (agg_nulls KEEP).
        skip = " IGNORE NULLS" if ignore_nulls else ""
        return f"{'FIRST' if fn == 'first' else 'LAST'}_VALUE({v}{skip}) {w}"

    def window_string_agg(
        self, v: str, sep: str, order: Sequence[str], w: str, in_order: bool = True
    ) -> str:
        # Its own ORDER BY: DuckDB orders an aggregate's inputs only then.
        return f"string_agg({v}, {sep}{_order_by(order)}) {w}"

    def string_agg(self, v: str, sep: str, order: Sequence[str]) -> str:
        return f"string_agg({v}, {sep}{_order_by(order)})"

    def collect(self, v: str, order: Sequence[str], keep: str | None = None) -> str:
        # `list` keeps NULLs too: the plan's filter skips them (ruling 347).
        return f"list({v}{_order_by(order)}){self.agg_filter(keep)}"

    def quantile(self, cont: bool, v: str, q: str) -> str:
        # DuckDB reads a decimal fraction exactly (#53). Its `RN = (n - 1)·q`
        # is a double and its interpolation `lo·(1 - d) + hi·d` rounds, so
        # `QUANTILE_CONT` leaves the model's neighbours in two places
        # (`duckdb-quantile-cont-interpolation`, #900):
        # - where the exact position is whole and its double is not, it
        #   interpolates toward the next value: the written plan takes
        #   `quantile_disc`, whose index `⌈n·q⌉ - 1` is the whole position
        #   (the decimal `q` is read exactly) and so the model's neighbour;
        # - where the lower neighbour is the first value, the weight rounds
        #   and the result can pass the upper neighbour, which the clamp to
        #   `[MIN, MAX]` does not catch below the maximum: the second
        #   smallest value, `min(x, 2)[2]`, bounds it.
        # The guards read `COUNT` and the decimal `q` in integers. A dyadic
        # `q` needs none: its double position is exact.
        # Elsewhere `RN`'s double is within `(n - 1)·2^-51` of the exact
        # position `P`. Outside the band `d·2^51 <= (n - 1)·den`, with `d`
        # the distance of `P` to the nearest whole position, its floor and
        # ceiling are the exact ones and the clamp keeps the result between
        # the neighbours. In the band (whole positions included) the engine's
        # pair holds the nearest whole position `m`, and the written plan
        # takes `quantile_disc` of `q` moved by 10^-15 toward 1/2: its index
        # `⌈n·q'⌉ - 1` is `m` for `n <= 10^14` (the decimal is read exactly,
        # `duckdb-quantile-cont-interpolation`). Past that count it raises.
        # Between -inf and +inf the interpolation is NaN, which no operation
        # creates (#561): raise where it is NaN and no value is, or where
        # those are the position's neighbours.
        if not cont:
            return f"quantile_disc({v}, {q})"
        qc = f"quantile_cont({v}, {q})"
        value = f"LEAST(GREATEST({qc}, MIN({v})), MAX({v}))"
        frac = Fraction(q)
        num, den = frac.numerator, frac.denominator
        dyadic = den & (den - 1) == 0
        n1 = f"CAST(COUNT({v}) - 1 AS HUGEINT)"
        if not dyadic:
            first = f"({n1} * {num} < {den})"
            value = self.case_when(first, f"LEAST({value}, ({self.second_smallest(v)}))", value)
        fail = self.raise_("domain error", f"MIN({v})", "float", "domain")
        rest = f"({n1} * {num} % {den})"
        # The neighbours of the position, `s[k] = -inf` and `s[k + 1] = +inf`
        # at a fractional position (`quantileOpposite`), counted: a NaN
        # elsewhere in the group does not explain the NaN between them
        # (#4492, Y13).
        k = f"({n1} * {num} // {den})"
        inf = "CAST('inf' AS DOUBLE)"
        opposite = (
            f"({rest} <> 0 AND COUNT(*) FILTER (WHERE {v} = -{inf}) = {k} + 1"
            f" AND COUNT(*) FILTER (WHERE {v} < {inf}) = {k} + 1"
            f" AND COUNT(*) FILTER (WHERE {v} = {inf}) > 0)"
        )
        if self.guards:
            made = f"({self.is_nan(qc)} AND NOT {self.is_nan(f'MAX({v})')})"
            value = self.case_when(f"({made} OR {opposite})", fail, value)
        if dyadic:
            return value
        scale = next(s for s in range(1000) if (frac * 10**s).denominator == 1)
        if scale > 21:
            raise Unsupported(
                f"quantile fraction {q} has {scale} decimals; DuckDB's quantile writes "
                "at most 21 (#900), use a shorter fraction"
            )
        shifted = frac + (Fraction(1, 10**15) if 2 * num < den else -Fraction(1, 10**15))
        digits = max(scale, 15)
        disc = f"quantile_disc({v}, 0.{int(shifted * 10**digits):0{digits}d})"
        if self.guards:
            disc = self.case_when(opposite, fail, disc)
        band = f"(LEAST({rest}, {den} - {rest}) <= {n1} * {den} // {2**51})"
        value = self.case_when(band, disc, value)
        # An engine limit the reference does not have, so a `guard_free`
        # report cannot prove it absent: it is written with `guards=False`
        # too, like integer `SUM`'s check and `finite`.
        beyond = f"({n1} >= {QUANTILE_ROWS})"
        raise_ = self.raise_(
            stop_message("quantile count beyond 10^14", "quantile_cont"),
            f"COUNT({v})",
            "float",
            "quantilePosition",
        )
        return self.case_when(beyond, raise_, value)

    def second_smallest(self, v: str) -> str:
        """The second value of the column `v` in order, NULLs skipped."""
        return f"min({v}, 2)[2]"

    def mode(self, v: str, order: Sequence[str]) -> str:
        # Its input in this order, DuckDB keeps the value seen first of those
        # that tie (`engines/duckdb/facts/duckdb-mode-ties.json`).
        return f"mode({v} ORDER BY {', '.join(order)})"

    def unnest_from(self, source: str, lst: str, alias: str) -> str:
        e, i = self.quote("e"), self.quote("i")
        return f"{source}, UNNEST({lst}) WITH ORDINALITY AS {alias}({e}, {i})"

    def list_lit(self, items: list[str], kind: Lst) -> str:
        if not items:
            return self.cast("[]", kind)
        return self.cast(f"[{', '.join(items)}]", kind)

    def list_element(self, x: str, offset: int) -> str:
        # DuckDB counts from 1, and from the end (-1 the last) like the model.
        return f"({x})[{offset + 1 if offset >= 0 else offset}]"

    def cardinality(self, x: str) -> str:
        return f"len({x})"

    def list_fn(self, name: str, args: list[str]) -> str:
        # DuckDB's own, as the model states them (#810, #812). `list_contains` of a NULL
        # needle is NULL in the model and at 2.0.0, but FALSE for an empty list at 2.0.1
        # (`duckdb-list-contains-null`): the native call sees non-NULL needles only.
        if name == "list_contains":
            lst, x = args
            return f"(CASE WHEN {x} IS NULL THEN NULL ELSE list_contains({lst}, {x}) END)"
        if name == "list_position":
            lst, x = args
            past = self.past_positions(f"len({lst})", "list_position")
            return f"(CASE {past} ELSE list_position({lst}, {x}) END)"
        return f"{name}({', '.join(args)})"

    def past_positions(self, n: str, operation: Literal["list_position", "list order"]) -> str:
        """The branch of `operation`'s `CASE` that raises where a list of `n` elements is
        longer than `list_position` can count: it gives the position in 32 bits, a later one as
        a negative number, without an error (duckdb-list-position-32-bits, #6245)."""
        # An engine's limit, which the reference doesn't have: written with
        # `guards=False` too, as `quantile_cont`'s.
        kind = "int" if operation == "list_position" else "bool"
        message = stop_message("list position beyond 2^31 - 1", operation)
        fail = self.raise_(message, n, kind, "listPosition")
        if kind == "int":  # the type `list_position` gives
            fail = f"CAST({fail} AS INTEGER)"
        return f"WHEN {n} > {POSITIONS} THEN {fail}"

    def pair(self, a: str, b: str) -> str:
        return f"(CASE WHEN {a} IS NULL OR {b} IS NULL THEN NULL ELSE list_value({a}, {b}) END)"

    def covar(self, fn: str, v: str) -> str:
        return f"{fn.upper()}({self.pair_item(v, 1)}, {self.pair_item(v, 2)})"

    def is_ascii(self, s: str) -> str:
        return f"(strlen({s}) = length({s}))"

    def octet_length(self, s: str) -> str:
        return f"strlen({s})"

    def like_pattern(self, p: str) -> str:
        odd = f"regexp_matches({p}, {self.str_lit(r'(^|[^\\])(\\\\)*\\$')})"
        return f"(CASE WHEN {odd} THEN {p} || {self.str_lit(chr(92))} ELSE {p} END)"

    def list_lt(self, a: str, b: str) -> str:
        # DuckDB orders a NULL element above every value; the reference makes
        # the comparison NULL where such an element decides it. `k` is the
        # first position where the elements are distinct (NULL equals NULL).
        n = f"least(len({a}), len({b}))"
        k = (
            f"list_position(list_transform(range(1, {n} + 1), "
            f"lambda i: {a}[i] IS DISTINCT FROM {b}[i]), true)"
        )
        past = self.past_positions(n, "list order")
        return (
            f"(CASE WHEN {a} IS NULL OR {b} IS NULL THEN NULL {past} "
            f"WHEN {k} IS NULL THEN len({a}) < len({b}) "
            f"WHEN {a}[{k}] IS NULL OR {b}[{k}] IS NULL THEN NULL ELSE {a}[{k}] < {b}[{k}] END)"
        )

    def substring(self, s: str, start: str, length: str | None) -> str:
        return (
            f"substring({s}, {start})" if length is None else f"substring({s}, {start}, {length})"
        )

    def trim(self, s: str, chars: str, left: bool, right: bool) -> str:
        f = "trim" if left and right else "ltrim" if left else "rtrim"
        return f"{f}({s}, {chars})"

    def regex_search(self, s: str, pattern: str) -> str:
        return f"regexp_matches({s}, {self.str_lit(pattern)})"

    def regex_extract(self, s: str, pattern: str, group: int) -> str:
        return f"regexp_extract({s}, {self.str_lit(pattern)}, {group})"

    def regex_replace(self, s: str, pattern: str, replacement: str, every: bool) -> str:
        flags = ", 'g'" if every else ""
        return f"regexp_replace({s}, {self.str_lit(pattern)}, {self.str_lit(replacement)}{flags})"

    def black_box(self, row: BlackBox, args: list[str]) -> str:
        # DuckDB's own function: the black box is pinned to it (#325).
        return row.sql.format(*args)

    def black_box_agg(self, row: BlackBox, v: str) -> str:
        return row.sql.format(v)

    def date_part(self, part: str, ts: str) -> str:
        return self.cast(f"date_part({self.str_lit(part)}, {ts})", "int")

    def day_part(self, part: str, d: str) -> str:
        # A DATE's own parts, which are its midnight's: no cast.
        if part in ("hour", "minute", "second", "millisecond", "microsecond"):
            return super().day_part(part, d)
        return self.cast(f"date_part({self.str_lit(part)}, {d})", "int")

    def date_trunc(self, unit: str, ts: str) -> str:
        return ts if unit == "microsecond" else f"date_trunc({self.str_lit(unit)}, {ts})"

    def time_micros(self, ts: str) -> str:
        return f"epoch_us({ts})"

    def time_add(self, t: str, micros: int) -> str:
        # TIME + INTERVAL wraps around midnight (`duckdb-time-plus-interval`).
        return f"({t} + {self.interval_lit(micros)})"

    def time_trunc(self, unit: str, t: str) -> str:
        # DuckDB has no `date_trunc` of a TIME: truncate it on 1970-01-01.
        return self.cast(self.date_trunc(unit, f"(DATE '1970-01-01' + {t})"), "tod")

    def as_time(self, us: str) -> str:
        return f"make_timestamp({us})"

    def date_time(self, d: str) -> str:
        return f"CAST({d} AS TIMESTAMP)"

    def to_instant(self, ts: str) -> str:
        # By the microseconds, so that no session zone is read (duckdb-instant-conversion).
        return f"make_timestamptz(epoch_us({ts}))"

    def to_naive(self, instant: str) -> str:
        return f"make_timestamp(epoch_us({instant}))"

    def epoch_us(self, ts: str) -> str:
        return f"epoch_us({ts})"

    def date_add_days(self, d: str, n: str) -> str:
        # DATE + INTEGER is a DATE; a count beyond 32 bits leaves chrono's
        # dates anyway (and the cast raises).
        return f"({d} + CAST({n} AS INTEGER))"

    def add_months(self, x: str, months: int, kind: Kind) -> str:
        # DuckDB clamps to the month's end; DATE + INTERVAL is a TIMESTAMP.
        return self.cast(f"({x} + to_months({self.int_lit(months)}))", kind)


#: The DuckDB dialect `Node.to_sql` and `Report.to_sql` write.
DUCKDB: Dialect = DuckDBDialect("duckdb")

__all__ = ["DUCKDB"]


#: DuckDB's error for `raise_`'s guard (`Runner.fired_check`): the guard
#: writes `sverify: <message>: <value>` and DuckDB puts its own prefix before
#: it. Anchored at the start of the error's text: DuckDB quotes the SQL around
#: another error's position, and that SQL contains the guard's literal. The
#: value is data, so only the message is kept.
_FIRED = re.compile(r"\AInvalid Input Error: sverify: (?P<message>[^:\n]+): ")


def fired_check(error: BaseException) -> str | None:
    """The message of a guard `raise_` wrote, where DuckDB raised it."""
    m = _FIRED.match(str(error))
    return m["message"] if m else None
