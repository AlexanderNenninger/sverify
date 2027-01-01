"""What `sverify.sql.core` is made of, but each area's functions (`strings`,
`temporal`, `nested`), which register themselves here (`register`)."""

from __future__ import annotations

import functools
import hashlib
import json
import math
import operator
import re
import threading
from collections import OrderedDict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from fractions import Fraction
from typing import TYPE_CHECKING, Any, ClassVar, Literal

if TYPE_CHECKING:
    from sverify._plugins import Finite

from sverify import (
    _case_tables,
    _decimals,
    _functions,
    _plan_read,
    _stops,
    _support,
    black_box,
)
from sverify._checker import per_install
from sverify._functions import FixedKind
from sverify._support import OPEN_COVERAGE
from sverify._threads import holding, locked
from sverify._unsupported import DECIMAL_MOD_38, ISSUE_1725, ISSUE_3833, unstated_sort
from sverify._unsupported import Unsupported as _Unsupported
from sverify.black_box import BlackBox

I64_MIN, I64_MAX = -(2**63), 2**63 - 1


@dataclass(frozen=True)
class Dec:
    """`DECIMAL(p, s)` (#27), a kind in SQL and in the model (`Kind.dec`)."""

    p: int
    s: int


@dataclass(frozen=True)
class Lst:
    """A list of `elem` values (#94): a kind in SQL and in the model
    (`Kind.list`). `None` is an element kind the model does not know."""

    elem: Any


@dataclass(frozen=True)
class Rec:
    """A struct with fields of the kinds `fields` (#94), which only `read_plan` meets: no
    writer reads a struct column."""

    fields: tuple[Any, ...]


Kind = (
    Literal["int", "float", "time", "timeNs", "instant", "date", "interval", "str", "bool", "tod"]
    | Dec
    | Lst
)

#: The constructors of `Substrait.Issue` (`core/Sverify/Core/Issue.lean`), which a
#: guard that raises names, and the guards that are not an issue, `UNISSUED`:
#: DuckDB's limits on a quantile's position (#900) and on a position in a list (#6245).
#: `tests/test_guards_issues.py` checks the list against the Lean source.
GuardIssue = Literal[
    "divByZero",
    "overflow",
    "badCast",
    "negExponent",
    "badRegex",
    "wraps",
    "sumWraps",
    "domain",
    "raised",
    "infinite",
    "nonAscii",
    "caseDiffers",
    "quantilePosition",
    "listPosition",
]

#: The guards of `GuardIssue` that no `Issue` reports yet.
UNISSUED = frozenset({"quantilePosition", "listPosition"})

#: The issue a shim's `raise` message names (`UnFn.raise`); `"raised"` for any other.
_RAISED: dict[str, GuardIssue] = {
    "division by zero": "divByZero",
    "domain error": "domain",
    "negative exponent": "negExponent",
    "integer overflow": "wraps",
    # A date past the reference's calendar (`rangeIssue`, Spark's `date_add` template).
    "overflow": "overflow",
    # A double cast to BIGINT at 2⁶³ or above (Spark's `ftoi` template, ruling 290).
    "CAST to BIGINT out of range": "badCast",
}


def raised_issue(message: str) -> GuardIssue:
    """The `Issue` of a guard a lowering's template raises with `message`."""
    return _RAISED.get(message, "raised")


"""What a value is in SQL. `time` is a microsecond TIMESTAMP without time
zone, `timeNs` a nanosecond one (D61), `tod` a microsecond TIME of day,
`interval` a day/second interval of microseconds. `None` (unknown) is used for
columns whose Substrait type the model does not know."""

LeanKind = (
    Literal["int", "float", "time", "timeNs", "instant", "date", "str", "bool", "tod", "other"]
    | Dec
    | Lst
    | Rec
)
"""`Parse.Kind`: what Lean's parser knows about a value. The parser decides
between integer and double arithmetic by it, so this module tracks it too."""


class Unsupported(_Unsupported):
    """The plan is outside the Lean model, or the dialect cannot express it.

    Raised by `sverify.engines.plan.to_sql`, and so by `sverify.engines.run` on
    DuckDB and Spark, and by `Node.to_sql` and `Report.to_sql`; the message says
    which construct, and for a dialect, why (e.g. Snowflake tables have no
    row order, so a `FETCH` cannot follow the model's). A subclass of
    `ValueError`, and of `sverify.errors.UnsupportedError`, which every refusal
    raises.
    """


STRUCT_FIELDS = "struct fields have no SQL form yet (#94)"
#: What a refusal says where a constant is needed (#176).
CONSTANT_FIX = "use a literal, or write each case as a CASE (ifelse in Ibis)"
RANGE_HINT = "change the constant, or the cast's type, so the value fits"
MALFORMED_PLAN = (
    "the plan is malformed or outside what this writer reads; build it with sverify, or fix it"
)


class WriterUnsupported(Unsupported):
    """The SQL writer does not write a construct of the plan. The message ends
    with the `hint` where the site has one (a malformed plan: what to fix),
    otherwise with what the user can do: rewrite the step. A dialect's own
    refusals (`Dialect.not_written`, `_support.refusal`) name the engine that
    runs it."""

    def __init__(self, message: str, hint: str | None = None):
        why = message
        if not hint and "engine=" not in message and "#" not in message:
            hint = "rewrite this step"
        if hint:
            message = f"{message}; {hint}"
        super().__init__(message, hint=hint, why=why)


# --------------------------------------------------------------------------
# Dialects


@dataclass(frozen=True)
class Dialect:
    """SQL syntax and semantics of one engine.

    Every hook takes SQL text for its operands (each already self-contained,
    e.g. parenthesised) and returns SQL text. The defaults are ANSI SQL;
    subclasses override what their engine writes differently and raise
    `Unsupported` for what it cannot do.

    Name a dialect where SQL is written (`"duckdb"`, `"snowflake"`,
    `"spark"`); `sverify.sql.dialect_of` gives its object, as each engine's
    plugin provides it (`EnginePlugin.dialect`). This is
    `sverify.engines.Dialect`. Its fields (`name`, `guards`, `finite`,
    `decimals`) are public; its SQL-writing methods change whenever a
    function lands, so they and subclassing are outside the 1.x promise
    (`docs/stability.md`).

    Attributes:
        name: The engine's name, used in `Unsupported` messages.
    """

    spellings: ClassVar[Mapping[str, str]] = {}
    """The engine's own SQL of a function of the table (`sverify._functions`),
    by the function's name, with `{0}`, `{1}` for the operands: where it is not
    the table's (`Fn.sql`), or where the table has none."""

    smallest_modes: ClassVar[bool] = False
    """The engine has a `MODE` that keeps the smallest of the tied values
    (`smallest_mode`): a measure sorted by its own value ascending first needs
    no row order (spark-first-last)."""

    engine_plan: ClassVar[bool] = False
    """The engine's writer takes the plan the checker writes for the engine
    (`sverify.engine.engine_plan`: `Rel.aggShims`, then `Rel.writeSorts`), so the
    shims its proofs cover reach the SQL, as D77 states (ruling 331 F3-2). Off:
    the plan as stated (`sverify.engine.stated_plan`). The entry points to a
    writer choose (`sverify.engine.writer_plan`); the writer itself takes the
    plan it is given."""

    nan_orders: ClassVar[bool] = False
    """The engine compares and sorts doubles as `Value.le` does: NaN equal to
    NaN and above `+∞` (an engine fact, e.g. `duckdb-nan-order`). Then `=`,
    `<` and sort keys are the engine's own; else NaN is ranked apart
    (`float_rank`)."""

    list_sort_keys: ClassVar[bool] = True
    """The engine orders lists as `Value.le` does, a NULL element greatest
    (#209). Without it the writer refuses a sort key that holds a list (#3004)."""

    binds_in_arms: ClassVar[bool] = False
    """A `CASE` in a subquery computes each arm only on the rows that take it, wherever
    the engine moves it, so the writer may compute an arm's operand once below (F681)."""

    name: str
    guards: bool = True
    """Write the run-time checks of `analysis/Sverify/Analysis/Safety.lean`'s issues:
    64-bit overflow, division by zero, `date_trunc` out of range. Without them
    (`to_sql(..., guards=False)`) the SQL is only right for plans whose
    contract report is `guard_free` (`Rel.guardFree_sound` in
    `analysis/Sverify/Analysis/Guards.lean`). Integer `SUM` keeps its check."""
    issue_free: bool = False
    """The run's report found no runtime error in the plan, and its
    preconditions were checked on the run's tables: the checks are written as
    ever, and none can fire (`sverify.engines.Runner.issue_free`). The
    writer then takes the form of an as-of join with a tolerance that it
    writes only for such a plan (`_Parser.native_asof`)."""
    finite: Finite = True
    """Write the check that an operation on finite doubles does not give
    `±∞` (`Issue.infinite`, #575), with or without `guards`: the portable profile's
    precondition. An expression the checker marked (`to_sql`'s `unchecked`)
    goes without it, since it meets no issue (ruling 223). `"aggregates"`
    (`to_sql(..., finite="aggregates")`) for a plan verified under an
    engine's semantics (`verify(semantics="duckdb")`): an operation's `±∞` is
    the engine's value there, but an aggregate's running sum overflows where
    the model's exact one does not (ruling 200 A4(2)), so only the aggregates
    keep the check. `False` writes none."""

    rows: ClassVar[Literal["sequence", "multiset"]] = "sequence"
    """What it writes for the rows (`to_sql`'s `rows`), and what a runner
    that runs its SQL keeps: `"sequence"` carries Lean's row order in an
    ordinal column, so two statements over one input pick the same tied
    rows; `"multiset"` leaves ties and the rows of a `LIMIT` open, and each
    statement picks its own."""

    context_native: ClassVar[Mapping[str, tuple[str, str]]] = {}
    """The engine's own function for each context column, at its native type,
    as `{column: (SQL, Arrow type)}` (`{"now": ("CURRENT_TIMESTAMP",
    "timestamp[us, tz=UTC]"), ...}`): `Report.to_sql` binds the context to
    them (ruling 395). Set only where the engine fact `_checker.EngineEntry.context_fact`
    names says the value is never NULL as well, as the context's knowledge
    does (ruling 391, M5). Empty: `to_sql` refuses a plan that reads the
    context for this dialect, as an out-of-tree dialect does until it brings
    its own evidence. That fact alone gates the run, which binds
    a literal."""

    not_yet: ClassVar[str] = OPEN_COVERAGE
    """What this dialect's refusals of what its writer does not write yet
    name: the open coverage issues, or the dialect's own."""

    def to_duckdb(self, reason: str, issue: str | None = None, rewrite: str = "") -> Unsupported:
        """A refusal of this dialect for `reason`, where DuckDB's writer
        writes the construct: the exit is `rewrite` (a change to the plan),
        when there is one, or `engine="duckdb"`; `issue` tracks this
        dialect's (`not_yet` by default)."""
        issue = issue or self.not_yet
        exit_ = f"{rewrite}, or run it" if rewrite else "run it"
        return Unsupported(f"{reason}: {exit_} with engine='duckdb' ({issue})")

    def not_written(self, what: str, issue: str | None = None) -> Unsupported:
        """The refusal of `what`, a construct this dialect's writer does not
        write yet (`to_duckdb`)."""
        return self.to_duckdb(f"the {self.name} writer does not write {what} yet", issue)

    def refused(self, fn: str) -> Unsupported:
        """The refusal of a function this dialect does not run. `to_sql`
        raises it before writing anything (`sverify._support`); the hooks of
        those functions raise it too, for a dialect the table misses."""
        error = _support.refused(fn, self.name, Unsupported)
        assert isinstance(error, Unsupported)
        return error

    def fn(self, name: str, *args: str) -> str:
        """The function `name` of `args` (SQL text), as this dialect spells it
        (`spellings`) or else as the function table does (`sverify._functions`).
        Refused where its engine's plugin refuses it (`EnginePlugin.refuses`),
        also where the plan calls it by another name (a logarithm to a base is
        written with `ln`)."""
        row = _functions.BY_NAME[name]
        sql = self.spellings.get(row.name, row.sql)
        if sql is None or _support.reason(row.name, self.name) is not None:
            raise self.refused(row.name)
        return sql.format(*args)

    def fit_int(self, mode: str, bits: int, op: str, args: list[str]) -> str:
        """`overflow` = `mode` (`SILENT` or `SATURATE`) of `op` (`+`, `-`, `*`, or
        `-` negating one argument) at `bits` bits (`UnFn.fit`, #241)."""
        raise self.not_written(f"overflow = {mode}")

    def lowered(
        self, fn: str, args: list[str], kind: Kind, consts: Sequence[float | int | None] = ()
    ) -> str | None:
        """`fn` of `args` as the engine's generated, proved lowering writes it
        (`sverify.sql.lowering`, #241), or None where there is none and the
        printer writes it by hand. `kind` is the result's. `consts`: each
        argument's value where it is a literal, so the guards that cannot fire
        for it are left out."""
        return None

    def refuse_plan(self, plan: dict) -> None:
        """Raise `ValueError` for a plan (Substrait JSON) this writer cannot write
        for its engine, which the route check reports before anything runs
        (`sverify.routes`, ruling 456 W1): a route that is not refused claims
        the plan can be written. The default writes it and turns the writer's
        `Unsupported` into the refusal (#4359). It refuses only what no run
        could write: a refusal that depends on the report (its checks, its
        ties, what its result observes) is `to_sql`'s. A plan the writer
        cannot read is refused too: every run reads it first.

        It writes a plain run's SQL first, which `to_sql` keeps for the run,
        and where that fails the other runs': the same without ties, and
        without checks, the rows as a multiset, with and without ties."""
        tie_free = functools.partial(to_sql, deterministic=True)
        open_run = functools.partial(to_sql, guards=False, finite=False, rows="multiset")
        refused: Unsupported | None = None
        for write in (to_sql, tie_free, open_run, functools.partial(open_run, deterministic=True)):
            try:
                write(plan, self)
            except Unsupported as e:
                refused = e
            else:
                return
        raise ValueError(str(refused)) from refused

    # Identifiers and types

    def quote(self, ident: str) -> str:
        return '"' + ident.replace('"', '""') + '"'

    def type_name(self, kind: Kind) -> str:
        if isinstance(kind, Dec):
            return self.decimal_type(kind)
        if isinstance(kind, Lst):
            if kind.elem is None:
                raise WriterUnsupported("a list whose elements' type is not known")
            return f"{self.type_name(kind.elem)}[]"
        return {
            "int": "BIGINT",
            "float": "DOUBLE PRECISION",
            "time": "TIMESTAMP",
            "timeNs": "TIMESTAMP_NS",
            "instant": "TIMESTAMP WITH TIME ZONE",
            "date": "DATE",
            "tod": "TIME",
            "interval": "INTERVAL",
            "str": "VARCHAR",
            "bool": "BOOLEAN",
        }[kind]

    def cast(self, sql: str, kind: Kind) -> str:
        return f"CAST({sql} AS {self.type_name(kind)})"

    def read_kind(self, kind: Kind | None) -> None:
        """Raise `Unsupported` if a table's column cannot have this kind, as `type_name` says.
        A dialect that reads a type it doesn't write overrides this."""
        self.type_name(_asked(kind, self.decimals))

    def result_kind(self, kind: Kind | None) -> None:
        """Raise `Unsupported` if a result column cannot have this kind."""

    # Literals

    def null(self, kind: Kind | None) -> str:
        return "NULL" if kind is None else self.cast("NULL", kind)

    def bool_lit(self, b: bool) -> str:
        return "TRUE" if b else "FALSE"

    def ntile(self, n: int, over: str) -> str:
        """`NTILE(n) over` for a positive constant `n` of 64 bits."""
        return f"NTILE({n}) {over}"

    def int_lit(self, i: int) -> str:
        """A BIGINT constant; `i` is in the 64-bit range."""
        return self.cast(str(i), "int")

    def float_lit(self, f: float) -> str:
        """A double: NaN, ±inf, or a number; `-0.0` keeps its sign (D31)."""
        if math.isnan(f):
            return self.cast("'NaN'", "float")
        if f == 0:
            return self.cast("'-0.0'" if str(f) == "-0.0" else "'0'", "float")
        if math.isinf(f):
            return self.cast("'Infinity'" if f > 0 else "'-Infinity'", "float")
        return self.cast(f"'{f!r}'", "float")

    def str_lit(self, s: str) -> str:
        return "'" + s.replace("'", "''") + "'"

    def timestamp_lit(self, micros: int) -> str:
        return f"TIMESTAMP '{_timestamp_text(micros)}'"

    def date_lit(self, days: int) -> str:
        return f"DATE '{_date_text(days)}'"

    def time_of_day_lit(self, micros: int) -> str:
        s, us = divmod(micros, 1_000_000)
        return f"TIME '{s // 3600:02}:{s // 60 % 60:02}:{s % 60:02}.{us:06}'"

    def interval_lit(self, micros: int) -> str:
        sign = "-" if micros < 0 else ""
        d, rest = divmod(abs(micros), 86_400_000_000)
        s, us = divmod(rest, 1_000_000)
        h, s = divmod(s, 3600)
        m, s = divmod(s, 60)
        return f"INTERVAL '{sign}{d} {h:02}:{m:02}:{s:02}.{us:06}' DAY TO SECOND"

    # Integer arithmetic on BIGINT operands; must raise on 64-bit overflow.

    def int_add(self, a: str, b: str) -> str:
        return f"({a} + {b})"

    def int_sub(self, a: str, b: str) -> str:
        return f"({a} - {b})"

    def int_mul(self, a: str, b: str) -> str:
        return f"({a} * {b})"

    def int_neg(self, a: str) -> str:
        return f"(- {a})"

    def raise_(self, message: str, dep: str, kind: Kind, issue: GuardIssue) -> str:
        """An expression of type `kind` that fails at run time with `message`
        when evaluated (and is NULL when `dep` is NULL). Only evaluated in a
        `CASE` branch that needs it. `issue` is the `Issue` of `Safety.lean` the
        raise enforces: written SQL raises only where Safety reports one
        (`tests/test_guards_issues.py`)."""
        raise self.not_written("an error at run time")

    def raise_always(self, message: str, dep: str, kind: Kind, issue: GuardIssue) -> str:
        """`raise_` that fails on every row it's evaluated on, NULL `dep`
        included: Lean's `UnFn.raise` (`Lowering.ref_raise`), which the
        lowered templates and the plan's `raise` render (#4511). Its dependency
        is never NULL and still reads `dep`, so the engine cannot fold it."""
        text = f"coalesce({self.cast(dep, 'str')}, {self.str_lit('NULL')})"
        return self.raise_(message, text, kind, issue)

    def trunc_div(self, a: str, b: str) -> str:
        """`a / b` rounded toward zero, for `b <> 0`; must raise on `MIN / -1`."""
        raise self.not_written("integer division")

    def trunc_mod(self, a: str, b: str) -> str:
        """The remainder of `trunc_div`, with the sign of `a`, for `b` not 0 or -1."""
        raise self.not_written("integer remainder")

    def int_div(self, a: str, b: str) -> str:
        """`BinFn.idiv`: truncating; division by zero raises (Lean: NULL), but
        `NULL / 0` is NULL, as in `Safety.lean` (only integers divide)."""
        if not self.guards:
            return self.trunc_div(a, b)
        fail = self.raise_("division by zero", b, "int", "divByZero")
        return (
            f"(CASE WHEN {a} IS NULL THEN {self.null('int')} WHEN {b} = {self.int_lit(0)} "
            f"THEN {fail} ELSE {self.trunc_div(a, b)} END)"
        )

    def int_mod(self, a: str, b: str) -> str:
        """`BinFn.imod`: the sign of `a`; by zero raises (Lean: NULL), by -1 is 0;
        `NULL % 0` is NULL."""
        zero = self.int_mul(a, self.int_lit(0))
        if not self.guards:
            # `MIN % -1` fails on some engines; that branch is semantics, not a check.
            return (
                f"(CASE WHEN {b} = {self.int_lit(-1)} THEN {zero} ELSE {self.trunc_mod(a, b)} END)"
            )
        fail = self.raise_("division by zero", b, "int", "divByZero")
        return (
            f"(CASE WHEN {a} IS NULL THEN {self.null('int')} WHEN {b} = {self.int_lit(0)} "
            f"THEN {fail} WHEN {b} = {self.int_lit(-1)} THEN {zero} "
            f"ELSE {self.trunc_mod(a, b)} END)"
        )

    def int_pow(self, a: str, b: int) -> str:
        """`BinFn.ipow` with a constant exponent: a negative exponent, or a
        result outside 64 bits, raises (Lean: NULL); NULL stays NULL."""
        null = self.null("int")
        if b < 0:
            fail = self.raise_("negative exponent", a, "int", "negExponent")
            return f"(CASE WHEN {a} IS NULL THEN {null} ELSE {fail} END)"
        if b > 64:
            # Only -1, 0 and 1 have powers that fit; `a * a` is |a| for them.
            small = a if b % 2 else self.int_mul(a, a)
            fail = self.raise_("integer overflow", a, "int", "wraps")
            lo, hi = self.int_lit(-1), self.int_lit(1)
            return (
                f"(CASE WHEN {a} IS NULL THEN {null} WHEN {a} >= {lo} AND {a} <= {hi} "
                f"THEN {small} ELSE {fail} END)"
            )
        if b == 0:
            return f"(CASE WHEN {a} IS NULL THEN {null} ELSE {self.int_lit(1)} END)"
        # Partial products grow in magnitude, so checked multiplication raises
        # exactly when the result leaves 64 bits.
        out = a
        for _ in range(b - 1):
            out = self.int_mul(out, a)
        return out

    def int_product(self, a: str, n: str) -> str:
        """`a` multiplied `n` times (1 ≤ n ≤ 64), raising on 64-bit overflow."""
        raise self.not_written("POWER with a non-constant exponent")

    def int_pow_var(self, a: str, b: str) -> str:
        """`BinFn.ipow` with an exponent column: as `int_pow`, row by row."""
        null, one = self.null("int"), self.int_lit(1)
        lo, sixty_four = self.int_lit(-1), self.int_lit(64)
        small = (
            f"(CASE WHEN {self.trunc_mod(b, self.int_lit(2))} = {one} "
            f"THEN {a} ELSE {self.int_mul(a, a)} END)"
        )
        big = (
            f"(CASE WHEN {a} >= {lo} AND {a} <= {one} THEN {small} "
            f"ELSE {self.raise_('integer overflow', a, 'int', 'wraps')} END)"
        )
        return (
            f"(CASE WHEN {a} IS NULL OR {b} IS NULL THEN {null} "
            f"WHEN {b} < {self.int_lit(0)} "
            f"THEN {self.raise_('negative exponent', b, 'int', 'negExponent')} "
            f"WHEN {b} = {self.int_lit(0)} THEN {one} WHEN {b} > {sixty_four} THEN {big} "
            f"ELSE {self.int_product(a, b)} END)"
        )

    # Doubles: IEEE 754. A zero divisor raises (`on_division_by_zero` = ERROR,
    # guarded in `expr`); the plan writes `IEEE`, `NULL` and `LIMIT` as a `CASE`.

    def float_add(self, a: str, b: str) -> str:
        return f"({a} + {b})"

    def float_sub(self, a: str, b: str) -> str:
        return f"({a} - {b})"

    def float_mul(self, a: str, b: str) -> str:
        return f"({a} * {b})"

    def float_div(self, a: str, b: str) -> str:
        return f"({a} / {b})"

    def float_mod(self, a: str, b: str) -> str:
        """`BinFn.fmod`, C's `fmod`: the sign of `a`; NaN for a NaN or an
        infinite `a`, and `a` for an infinite `b`. By zero it raises, as
        `int_mod`, but `NULL % 0.0` is NULL. The edge cases are written out,
        so that engines agree on them (Spark's ANSI `%` raises on zero, DuckDB
        gives NaN); only finite operands reach the engine's `%`."""
        nan, inf, ninf, zero = (self.float_lit(x) for x in (math.nan, math.inf, -math.inf, 0.0))
        by_zero = self.raise_("division by zero", b, "float", "divByZero") if self.guards else nan

        def infinite(x: str) -> str:
            return f"{x} = {inf} OR {x} = {ninf}"

        return (
            f"(CASE WHEN {a} IS NULL OR {b} IS NULL THEN {self.null('float')} "
            f"WHEN {b} = {zero} THEN {by_zero} "
            f"WHEN {self.is_nan(a)} OR {self.is_nan(b)} OR {infinite(a)} THEN {nan} "
            f"WHEN {infinite(b)} THEN {a} ELSE ({a} % {b}) END)"
        )

    def float_neg(self, a: str) -> str:
        """IEEE negation; NaN stays NaN, and `-0.0` is the portable profile's too (D31)."""
        return f"(- {a})"

    def float_abs(self, a: str) -> str:
        """IEEE's absolute value (D57): a zero of either sign is `0.0`, NaN stays NaN. An
        engine whose own `ABS` gives it, by a fact, writes that."""
        zero = self.float_lit(0.0)
        other = self.case_when(self.float_eq(a, zero), zero, a)
        return self.case_when(self.float_lt(a, zero), self.float_neg(a), other)

    def int_to_float(self, a: str) -> str:
        return self.cast(a, "float")

    def int_to_str(self, a: str) -> str:
        """Decimal digits with a leading `-` for negatives (Lean's `toString`)."""
        return self.cast(a, "str")

    def decimal_to_str(self, a: str, p: int, s: int) -> str:
        """A `DECIMAL(p, s)`'s text (D72): `-` for a negative value, the integer part with at
        least one digit, then `.` and exactly `s` digits (none for `s = 0`)."""
        return self.cast(a, "str")

    def float_floor(self, x: str) -> str:
        """Exact; NaN/±inf stay."""
        return f"FLOOR({x})"

    def float_ceil(self, x: str) -> str:
        """Exact; NaN/±inf stay."""
        return f"CEIL({x})"

    def float_round(self, x: str) -> str:
        """To an integer, halves away from zero; NaN/±inf stay."""
        return f"ROUND({x})"

    def float_round_even(self, x: str) -> str:
        """`UnFn.froundEven` (D55): to an integer, halves to the even one;
        NaN/±inf stay. A dialect writes it once its engine's facts say how."""
        raise self.not_written("ROUND with rounding TIE_TO_EVEN")

    def float_round_to(self, x: str, digits: int) -> str:
        """`ROUND(x, d)` as `FloatCode.roundTo` (DuckDB 2.0's, #335): with
        `m = 10^|d|`, `round(x · m) / m` for `d ≥ 0` and `round(x / m) · m`
        for `d < 0`, `x` where that is not finite; 0 for `d < 0` when `m` is
        `±∞`. `±∞` and NaN stay."""
        m = pow10(abs(digits))
        if math.isinf(m):
            # `x · ∞` and `x / ∞` leave no finite result: `x`, or 0 (NULL stays).
            if digits >= 0:
                return x
            odd = f"({self.is_nan(x)} OR {self.is_inf(x)})"
            return self.case_when(f"({x} IS NULL OR {odd})", x, self.float_lit(0.0))
        ml = self.float_lit(m)
        if digits >= 0:
            r = self.float_div(self.float_round(self.float_mul(x, ml)), ml)
        else:
            r = self.float_mul(self.float_round(self.float_div(x, ml)), ml)
        # A NaN or `±∞` `x` leaves `r` NaN or `±∞` (`m` is finite and positive), so
        # one test of `r` covers both.
        return self.case_when(f"({self.is_nan(r)} OR {self.is_inf(r)})", x, r)

    def float_pow(self, a: str, b: str) -> str:
        """C's `pow`: IEEE results, no errors."""
        return f"POWER({a}, {b})"

    # Elementary functions (`core/Sverify/Core/Numeric.lean`), as C's `libm`
    # computes them, and bitwise operations are the function table's (`fn`).
    # The writer guards their domains, so they only see arguments inside them.

    def float_logb(self, x: str, b: str) -> str:
        """`ln x / ln b`, for positive `x` and `b`, `b` not 1."""
        return self.float_div(self.fn("ln", x), self.fn("ln", b))

    def float_to_int(self, x: str) -> str:
        """`CAST(x AS BIGINT)`: truncation toward zero; NaN, ±inf and values
        outside 64 bits must raise (Lean: NULL)."""
        raise self.not_written("CAST(double AS BIGINT)")

    def float_to_int_or_null(self, x: str) -> str:
        """`TRY_CAST(x AS BIGINT)` (`UnFn.ftoiOrNull`, #58): truncation toward
        zero, NULL for NaN, ±inf and values outside 64 bits."""
        raise self.to_duckdb(f"TRY_CAST is not yet supported on {self.name}")

    def narrow_or_null(self, x: str, bits: int) -> str:
        """`TRY_CAST(x AS INT)` to `bits` bits (`UnFn.narrowOrNull`, #58): `x`,
        or NULL where it does not fit."""
        lo, hi = self.int_lit(-(2 ** (bits - 1))), self.int_lit(2 ** (bits - 1) - 1)
        return f"(CASE WHEN {x} BETWEEN {lo} AND {hi} THEN {x} END)"

    def is_nan(self, x: str) -> str:
        """TRUE for NaN, NULL for NULL."""
        return f"({x} <> {x})"

    def is_inf(self, x: str) -> str:
        """TRUE for `±∞`, NULL for NULL."""
        inf, ninf = self.float_lit(math.inf), self.float_lit(-math.inf)
        return f"({self.float_eq(x, inf)} OR {self.float_eq(x, ninf)})"

    def cte_hint(self, materialized: bool) -> str:
        """The hint that a common table expression is computed once
        (`materialized`) or inlined where it is read, where the dialect has
        one."""
        return ""

    def not_finite(self, x: str) -> str:
        """TRUE for NaN and `±∞`, NULL for NULL: the condition a double
        aggregate's checks read (ruling 200 A4(3), ruling 212 C1)."""
        return f"({self.is_inf(x)} OR {self.is_nan(x)})"

    def float_rank(self, x: str) -> str:
        """1 for NaN, 0 for other doubles, NULL for NULL: NaN is above `inf`."""
        return f"(CASE WHEN {x} IS NULL THEN NULL WHEN {self.is_nan(x)} THEN 1 ELSE 0 END)"

    def float_eq(self, a: str, b: str) -> str:
        """Equality of doubles: NaN = NaN (IEEE has NaN <> NaN)."""
        if self.nan_orders:
            return f"({a} = {b})"
        ra, rb = self.float_rank(a), self.float_rank(b)
        return f"({ra} = {rb} AND ({ra} = 1 OR {a} = {b}))"

    def float_lt(self, a: str, b: str) -> str:
        """`<` of doubles: NaN is above everything else."""
        if self.nan_orders:
            return f"({a} < {b})"
        ra, rb = self.float_rank(a), self.float_rank(b)
        return f"({ra} < {rb} OR ({ra} = 0 AND {rb} = 0 AND {a} < {b}))"

    # Timestamps and intervals

    def time_add_interval(self, ts: str, iv: str) -> str:
        return f"({ts} + {iv})"

    def time_sub_interval(self, ts: str, iv: str) -> str:
        return f"({ts} - {iv})"

    def interval_micros(self, iv: str) -> str:
        """The microseconds of an interval of days or less. New on DuckDB
        only (#271)."""
        raise self.not_written("an interval as a number")

    def time_add_micros(self, ts: str, us: str, sub: bool) -> str:
        """`ts ± us`, a count of microseconds from an expression. New on
        DuckDB only (#271)."""
        raise self.not_written("a timestamp plus a column's interval")

    def time_diff(self, a: str, b: str) -> str:
        """`a - b` for timestamps, as an interval."""
        return f"({a} - {b})"

    def interval_add(self, a: str, b: str) -> str:
        return f"({a} + {b})"

    def interval_sub(self, a: str, b: str) -> str:
        return f"({a} - {b})"

    def date_part(self, part: str, ts: str) -> str:
        """`Time.datePart` of a timestamp: the proleptic Gregorian calendar,
        `week` the ISO week, `dow` from Sunday = 0, `millisecond` and
        `microsecond` within the minute. Outside the portable profile's timestamps
        the writer raises first (D32), so any value does there."""
        raise self.not_written("date_part")

    def day_part(self, part: str, d: str) -> str:
        """`UnFn.dayPart`: the part of a DATE's midnight, for a date in the
        portable profile's dates (the caller checks)."""
        return self.date_part(part, self.date_to_time(d))

    def date_trunc(self, unit: str, ts: str) -> str:
        """`Time.trunc`: rounded down to the unit, weeks from Monday."""
        raise self.not_written("date_trunc")

    def to_date(self, ts: str) -> str:
        """`UnFn.toDate`: the calendar day of a timestamp (rounding down)."""
        return self.cast(ts, "date")

    def time_part(self, part: str, t: str) -> str:
        """`Time.partOf` of a time of day, for its clock parts (`millisecond`
        and `microsecond` within the minute)."""
        return self.date_part(part, f"(DATE '1970-01-01' + {t})")

    def time_add(self, t: str, micros: int) -> str:
        """A time of day plus `0 ≤ micros` < a day, wrapping around midnight
        (`Time.timeOfDay` of the sum)."""
        raise self.to_duckdb(f"a time of day plus an interval is not yet supported on {self.name}")

    def time_trunc(self, unit: str, t: str) -> str:
        """`Time.trunc` of a time of day, to a unit of an hour or less."""
        raise self.to_duckdb(f"truncating a time of day is not yet supported on {self.name}")

    def time_of_day(self, ts: str) -> str:
        """`Time.timeOfDay`: the TIME of a timestamp."""
        return self.cast(ts, "tod")

    def as_time(self, us: str) -> str:
        """`UnFn.asTime`: the timestamp `us` microseconds after 1970-01-01."""
        raise self.not_written("timestamps from microseconds")

    def to_instant(self, ts: str) -> str:
        """`UnFn.atUtc true`: the instant of a naive timestamp's wall clock in UTC,
        the same microseconds; no session zone is read."""
        raise self.not_written("timestamps with a time zone", ISSUE_1725)

    def to_naive(self, instant: str) -> str:
        """`UnFn.atUtc false`: the naive timestamp of an instant's UTC wall clock."""
        raise self.not_written("timestamps with a time zone", ISSUE_1725)

    def date_time(self, d: str) -> str:
        """`UnFn.dateTime`: a DATE as the TIMESTAMP of its midnight (#807)."""
        raise self.to_duckdb(f"a DATE as a TIMESTAMP is not yet supported on {self.name}")

    def epoch_us(self, ts: str) -> str:
        """`UnFn.epochUs`: a timestamp's microseconds since 1970-01-01 (#809)."""
        raise self.to_duckdb(f"a timestamp's microseconds are not yet supported on {self.name}")

    def zero_pad(self, n: str, width: int) -> str:
        """The integer `n ≥ 0` in decimal, padded with zeros to `width` digits
        (`lpad` would cut a longer one)."""
        s = self.int_to_str(n)
        pad = f"lpad({s}, {width}, '0')"
        return f"(CASE WHEN {self.char_length(s)} >= {width} THEN {s} ELSE {pad} END)"

    def time_micros(self, ts: str) -> str:
        """A timestamp as microseconds since 1970-01-01 (a BIGINT)."""
        raise self.not_written("timestamps as microseconds")

    def date_days(self, d: str) -> str:
        """A DATE as days since 1970-01-01 (a BIGINT)."""
        return f"({d} - DATE '1970-01-01')"

    def date_to_time(self, d: str) -> str:
        """The midnight of a DATE, for one in the portable profile's dates."""
        return self.cast(d, "time")

    def date_add_days(self, d: str, n: str) -> str:
        """`BinFn.dateAdd`: `n` days after the DATE `d`."""
        return f"({d} + {n})"

    def date_diff_days(self, a: str, b: str) -> str:
        """`BinFn.dateDiff`: the days from `b` to `a`."""
        return f"({self.date_days(a)} - {self.date_days(b)})"

    def add_months(self, x: str, months: int, kind: Kind) -> str:
        """`Time.addMonths`: the same day `months` months later, clamped to
        the end of that month (`kind` is `date` or `time`)."""
        raise self.not_written("adding months")

    # Strings: sequences of Unicode scalar values (`core/Sverify/Core/Text.lean`).
    # Lengths and positions count characters, and string order (which only
    # sorts use) is by code point, i.e. byte order: no collation.

    # The functions of strings alone are the function table's (`fn`).

    def char_length(self, s: str) -> str:
        return self.fn("character_length", s)

    def is_ascii(self, s: str) -> str:
        """Is every character of `s` ASCII? (Its UTF-8 bytes are its characters.)"""
        return f"(OCTET_LENGTH({s}) = {self.char_length(s)})"

    def concat(self, a: str, b: str) -> str:
        return self.fn("str_concat", a, b)

    def like(self, s: str, pattern: str) -> str:
        """`s LIKE pattern` with `\\` as the escape character; the pattern has
        no trailing lone backslash (`like_pattern`)."""
        return f"({s} LIKE {pattern} ESCAPE {self.str_lit(chr(92))})"

    def like_pattern(self, p: str) -> str:
        """`like_pattern` of a computed pattern: a backslash appended when `p`
        ends with an odd number of them."""
        raise self.not_written("LIKE with a computed pattern")

    def substring(self, s: str, start: str, length: str | None) -> str:
        """Characters from 1-based `start` ≥ 1 on (`length` of them)."""
        n = "" if length is None else f" FOR {length}"
        return f"SUBSTRING({s} FROM {start}{n})"

    def trim(self, s: str, chars: str, left: bool, right: bool) -> str:
        """Remove characters of the set `chars` from the start and/or end."""
        side = "BOTH" if left and right else "LEADING" if left else "TRAILING"
        return f"TRIM({side} {chars} FROM {s})"

    def octet_length(self, s: str) -> str:
        """The size of `s` in UTF-8 bytes."""
        return f"OCTET_LENGTH({s})"

    def repeat(self, s: str, n: str) -> str:
        """`s` `n` times, '' for `n ≤ 0`."""
        return f"REPEAT({s}, CASE WHEN {n} < {self.int_lit(0)} THEN {self.int_lit(0)} ELSE {n} END)"

    def replace(self, s: str, pattern: str, replacement: str) -> str:
        """Every non-overlapping `pattern` (not empty) from the left."""
        return f"REPLACE({s}, {pattern}, {replacement})"

    def ilike(self, s: str, pattern: str) -> str:
        """`LIKE` ignoring case (ASCII text only), with `like`'s escapes."""
        return f"({s} ILIKE {pattern} ESCAPE {self.str_lit(chr(92))})"

    def regex_search(self, s: str, pattern: str) -> str:
        """Does the regular expression (a constant) match somewhere in `s`?
        Regular expressions are black boxes in Lean; each engine has its
        own dialect, which agrees with Rust's on simple patterns."""
        raise self.not_written("regular expressions")

    def case_differs(self, s: str, which: Literal["upper", "lower"]) -> str:
        """Does `s` hold a scalar of `which`'s raise set (D51)? The one predicate of the
        writers' guard (`_Writer.case_only`) and, negated, of the inferred precondition
        `Report.check_inputs` checks."""
        return self.regex_search(s, case_class(which))

    def regex_extract(self, s: str, pattern: str, group: int) -> str:
        """`UnFn.regexExtract` (#50): group `group` of the first match of the
        constant `pattern` in `s`, `''` where there is none."""
        raise self.refused("regexp_extract")

    def regex_replace(self, s: str, pattern: str, replacement: str, every: bool) -> str:
        """`UnFn.regexReplace` (#50): the first match of the constant `pattern`
        in `s`, or every match, replaced (`\\1` is a group)."""
        raise self.refused("regexp_replace")

    # Black boxes (#325)

    def black_box(self, row: BlackBox, args: list[str]) -> str:
        """The scalar black box `row` of `args` (`sverify.black_box`)."""
        raise self.refused(row.name)

    def black_box_agg(self, row: BlackBox, v: str) -> str:
        """The aggregate black box `row` of the column `v`, NULLs skipped,
        `row.empty` without values."""
        raise self.refused(row.name)

    # Lists (#94)

    def unnest_from(self, source: str, lst: str, alias: str) -> str:
        """`source` joined with the elements of its list column `lst`, as
        `alias(e, i)`: element and 1-based position, no row for a NULL or
        empty list (`Rel.unnest`, #94)."""
        raise self.to_duckdb(f"unnest is not yet supported on {self.name}")

    #: Writes `[a, b, …]` of computed values with `list_lit` (ruling 372).
    list_constructor: ClassVar[bool] = False

    def list_lit(self, items: list[str], kind: Lst) -> str:
        """A list literal of the SQL items, of kind `kind` (#94)."""
        raise self.to_duckdb(f"lists are not yet supported on {self.name}")

    def list_element(self, x: str, offset: int) -> str:
        """`UnFn.listElement`: zero-based, from the end for a negative offset,
        NULL out of range (#94)."""
        raise self.to_duckdb(f"lists are not yet supported on {self.name}")

    def cardinality(self, x: str) -> str:
        """`UnFn.cardinality`: the number of elements, NULL ones included."""
        raise self.to_duckdb(f"lists are not yet supported on {self.name}")

    def list_fn(self, name: str, args: list[str]) -> str:
        """DuckDB's list functions (#810, #812): `list_prepend`,
        `list_concat`, `list_contains`, `list_position` (`BinFn` of the same
        names) and `flatten` (`UnFn.flatten`). New functions run on DuckDB
        only (#271)."""
        raise self.to_duckdb(f"{name} is not supported on {self.name}")

    def list_lt(self, a: str, b: str) -> str:
        """`Value.listLt3`: `a < b` of two lists, lexicographically; a proper
        prefix is smaller, two NULL elements are equal, and a NULL element
        against a value makes the result NULL (#207)."""
        raise self.not_written("ordering comparisons of lists")

    # Decimals (#27). The reference computes them exactly; a dialect whose
    # engine does too, with the hooks below, sets `decimals`.

    two_stage_sums: ClassVar[bool] = False
    """Internal (ruling 212 C5): write a grouped double `SUM` or `AVG` in two
    stages (`SqlWriter.aggregate`), where it is measured to pay on the engine
    and every `sum_order` behaviour of its table has a proof or a probed fact
    that a finite sum has finite values (`tests/test_two_stage_sums.py`)."""

    orders_text: bool = False
    """Whether the dialect writes ordering comparisons of strings and booleans
    (`<`, `BETWEEN`, `GREATEST`, `LEAST`): it has a fact that the engine
    orders them as the portable semantics does, by code point and `false < true`
    (#1492). A dialect without it refuses them."""

    decimals: bool = False
    """Whether the engine computes decimals exactly, as the portable semantics does
    (#27). A dialect without it refuses plans with decimal arithmetic."""

    def require_ordered(self, kind: Any) -> None:
        """Raise `Unsupported` for an ordering comparison of strings or
        booleans unless the dialect has `orders_text`."""
        if kind in ("str", "bool") and not self.orders_text:
            raise self.not_written(f"ordering comparisons of {kind} values")

    def decimal_type(self, k: Dec) -> str:
        if not self.decimals:
            raise Unsupported(
                f"{self.name} does not compute decimals as the portable semantics does yet (#27)"
            )
        return f"DECIMAL({k.p}, {k.s})"

    def decimal_lit(self, m: int, k: Dec) -> str:
        """The `DECIMAL(p, s)` of unscaled value `m`."""
        sign, digits = ("-" if m < 0 else ""), str(abs(m)).rjust(k.s + 1, "0")
        text = f"{sign}{digits[: len(digits) - k.s]}" + (f".{digits[-k.s :]}" if k.s else "")
        return self.cast(f"'{text}'", k)

    def decimal_arith(
        self, op: str, a: str, b: str, sa: int, k: Dec, kinds: tuple[Kind, Kind] | None = None
    ) -> str:
        """`a op b` of decimals or integers (of kinds `kinds`), exactly, as a
        `DECIMAL(p, s)`. A product widens `a` (of scale `sa`) to 38 digits
        first, so that the engine's own result type cannot overflow before the
        portable profile's (duckdb-decimal-int-literal-digits)."""
        if op == "*":
            a = self.cast(a, Dec(38, sa))
        return self.cast(f"({a} {op} {b})", k)

    def decimal_mod(self, a: str, b: str, k: Dec) -> str:
        """`a % b` of decimals or integers, the remainder with the dividend's sign
        (D62), as a `DECIMAL(p, s)`. The engine's own result type may be wider: the
        cast never raises, as the remainder fits the portable profile's type."""
        return self.cast(f"({a} % {b})", k)

    def decimal_neg(self, a: str, k: Dec | None = None) -> str:
        """`-a` of a `DECIMAL` of type `k`, exactly."""
        return f"(-{a})"

    def decimal_abs(self, a: str, k: Dec | None = None) -> str:
        """`|a|` of a `DECIMAL` of type `k`, exactly."""
        return f"ABS({a})"

    def decimal_cast(self, a: str, k: Dec, src: Kind | None = None) -> str:
        """A decimal, integer or double (`src`) as a `DECIMAL(p, s)`, rounding
        half away from zero to a smaller scale; a double as `round(x · 10ˢ)`
        in doubles (`FloatCode.toDecimal?`)."""
        return self.cast(a, k)

    def decimal_to_int(self, a: str) -> str:
        """`dtrunc`: truncated toward zero, a `BIGINT`; fails outside 64 bits."""
        raise self.not_written("CAST(decimal AS BIGINT)")

    def decimal_to_wide(self, a: str) -> str | None:
        """`dtrunc` in 128 bits, for a `narrow` that checks the 64-bit range after it
        (ruling 284's X2); None where the dialect writes `decimal_to_int` instead."""
        return None

    def decimal_to_float(self, a: str) -> str:
        """Correctly rounded: through the decimal's text."""
        return self.cast(self.cast(a, "str"), "float")

    def decimal_sum(self, v: str, k: Dec) -> str:
        return self.cast(f"SUM({v})", k)

    def decimal_div(self, a: str, b: str, sa: int, k: Dec) -> str:
        """`a / b`, a decimal of scale `sa` by an integer, at scale `k.s`,
        rounded half away from zero (`roundDivInt?`), in 128-bit integers;
        NULL for `b = 0` (`BinFn.ddiv`)."""
        u = f"CAST({a} * {10**sa} AS HUGEINT)"
        n = f"CAST({b} AS HUGEINT)"
        sign = f"CASE WHEN ({u} < 0) <> ({n} < 0) THEN -1 ELSE 1 END"
        mag = f"((2 * ABS({u}) * {10 ** (k.s - sa)} + ABS({n})) // (2 * ABS({n})))"
        q = self.cast(f"({sign} * {mag})", Dec(38, 0))
        scaled = f"{q} * {self.decimal_lit(1, Dec(max(k.s, 1), k.s))}"
        return self.case_when(f"{n} = 0", self.null(k), self.cast(scaled, k))

    def decimal_pair(self, what: str, ka: Kind | None, kb: Kind | None) -> None:
        """Called for a comparison, `GREATEST` or `LEAST` with a decimal operand, before
        the engine brings the two to one type. A dialect whose common type rounds an
        operand (Spark, past 38 digits, #1484) refuses the pair here; an operand of
        unknown kind (a `NULL` literal) is not checked. Default: nothing."""

    def decimal_compare(
        self,
        op: str,
        a: str,
        ka: Kind | None,
        b: str,
        kb: Kind | None,
        lits: tuple[tuple[int, int] | None, tuple[int, int] | None] = (None, None),
    ) -> str:
        """`a = b` or `a < b` (`op` is `eq` or `lt`) of decimals or integers, exactly, at
        any scales (#27). The engine's own comparison casts both sides to one
        type, which raises where a value does not fit it (#1498; DuckDB's
        `DECIMAL(38, s)`, duckdb-coerce-int-decimal); a dialect
        that does so writes the comparison without the cast. `lits` says which
        side is a constant, as its unscaled value and scale (`_literal`)."""
        self.decimal_pair("comparison", ka, kb)
        return self.eq(a, b) if op == "eq" else self.lt(a, b)

    def decimal_avg(self, v: str, a: Dec, k: Dec) -> str:
        """`SUM(v) / COUNT(v)` at scale `a.s + 4` (`decimalAvgs`); NULL with
        no values."""
        return self.decimal_div(f"SUM({v})", f"COUNT({v})", a.s, k)

    def decimal_window_sum(self, v: str, w: str, k: Dec) -> str:
        return self.cast(f"SUM({v}) {w}", k)

    # Aggregates

    def int_sum(self, v: str) -> str:
        """`SUM` of the BIGINT column `v`, exactly; a sum outside 64 bits
        raises (DataFusion wraps around, Lean's sum is the true one)."""
        raise self.not_written("integer SUM")

    def int_avg(self, v: str, over: str) -> str:
        """`AggFn.iavg` of the BIGINT column `v` (over the window `over`, or
        grouped for `''`): the exact mean, truncated toward zero; NULL without
        values (#209)."""
        raise self.not_written("AVG with an integer result")

    def bit_agg(self, fn: str, v: str, over: str) -> str:
        """`AggFn.bit` (`bit_and`, `bit_or`, `bit_xor`) of the BIGINT column
        `v` (over the window `over`, or grouped for `''`): NULLs skipped, NULL
        without values (#53)."""
        return f"{fn.upper()}({v}){over and ' ' + over}"

    def float_var(self, fn: str, v: str) -> str:
        """`AggFn.var` of the doubles of `v` with the engine's own algorithm
        (#54): `VAR_SAMP`, `VAR_POP`, `STDDEV_SAMP` or `STDDEV_POP`."""
        name = {"var_samp": "VAR_SAMP", "var_pop": "VAR_POP", "std_samp": "STDDEV_SAMP",
                "std_pop": "STDDEV_POP"}[fn]  # fmt: skip
        return f"{name}({v})"

    def stat_input(self, x: str, partition: Sequence[str]) -> str | None:
        """The values a `VAR_*` or `STDDEV_*` reads in place of `x`, the
        measure's argument over the group `partition` (its keys as `canon_key`
        writes them), or None for `x` itself. A shift by a constant per group keeps the
        portable profile's value (`momentNum_shift`)."""
        return None

    def keeps_nulls(self, fn: str) -> bool:
        """Does the engine's own `fn` keep a NULL value (`sverify._checker.keeps_nulls`)?
        Only a writer of the checker's plan (`engine_plan`) asks: that plan's filter
        skips the NULLs (`AggShimKind.nulls`), so the writer writes the filter as a
        `FILTER` (ruling 347)."""
        if not self.engine_plan:
            return False
        from sverify._checker import keeps_nulls

        return keeps_nulls(self.name, fn)

    @staticmethod
    def agg_filter(keep: str | None) -> str:
        """` FILTER (WHERE keep)` of an aggregate, nothing without `keep`."""
        return f" FILTER (WHERE {keep})" if keep else ""

    def pick(self, fn: str, v: str, order: Sequence[str], keep: str | None = None) -> str:
        """`AggFn.pick` (#55): the first or last value of the column `v` in the
        order `order`; NULL without values. Where the engine skips NULLs
        (`sverify._checker.keeps_nulls`), the measure's filter reaches `v` as a NULL
        mask; where it keeps them, `keep` is the filter's column, written as the
        aggregate's `FILTER`, and the plan's filter skips the NULLs
        (`AggShimKind.nulls`, ruling 347)."""
        raise self.refused(fn)

    def window_pick(self, fn: str, v: str, w: str, ignore_nulls: bool) -> str:
        """`AggFn.pick` over the frame `w` (#811): the frame's first or last value of
        `v` in the window's order. With `ignore_nulls`, which the plan states by
        `null_handling: IGNORE_NULLS` (ruling 353), its first or last non-NULL value,
        NULL without one (`FIRST_VALUE(v IGNORE NULLS)`). New on DuckDB only (#271)."""
        raise self.to_duckdb(f"{fn} over a window is not supported on {self.name}")

    def window_string_agg(
        self, v: str, sep: str, order: Sequence[str], w: str, in_order: bool = True
    ) -> str:
        """`AggFn.concat` over the frame `w` (#1915): the frame's non-NULL
        strings ordered by `order` (the node's order of its rows), joined by
        `sep`; NULL without values. `in_order`: `w`'s own ORDER BY is
        `order`, which a dialect that cannot order the inputs itself needs.
        New on DuckDB only (#271)."""
        raise self.to_duckdb(f"string_agg over a window is not supported on {self.name}")

    def string_agg(self, v: str, sep: str, order: Sequence[str]) -> str:
        """`AggFn.concat` (#55): the strings of the column `v`, NULLs skipped,
        in the order `order`, joined by `sep`; NULL without values."""
        raise self.refused("string_agg")

    def collect(self, v: str, order: Sequence[str], keep: str | None = None) -> str:
        """`AggFn.collect` (#94): the values of the column `v` as a list, in the
        order `order`. `keep` as for `pick`: the filter's column where the engine
        keeps NULLs, so the plan's filter skips them; the checker's plan writes
        NULL for no values (`AggShimKind.collect`, ruling 330)."""
        raise self.refused("array_agg")

    def quantile(self, cont: bool, v: str, q: str) -> str:
        """`AggFn.quantile` (#53) of the column `v` for the decimal literal `q`:
        the value at position `⌈n·q⌉` (`quantile_disc`), or the linear
        interpolation of the doubles at `⌊(n−1)·q⌋` and `⌈(n−1)·q⌉`
        (`quantile_cont`); NULLs skipped, NULL without values."""
        raise self.refused("quantile_cont" if cont else "quantile_disc")

    def mode(self, v: str, order: Sequence[str]) -> str:
        """`AggFn.mode` (#53): the most frequent value of the column `v`, of the
        values that tie the first in the order `order`; NULL without values."""
        raise self.refused("mode")

    def smallest_mode(self, v: str) -> str:
        """`AggFn.mode` of the column `v` where the measure is sorted by its own
        value ascending first: of the values that tie, the smallest
        (`smallest_modes`)."""
        raise self.refused("mode")

    def pair(self, a: str, b: str) -> str:
        """`BinFn.pair`: the two doubles as a list, NULL if either is (#54)."""
        raise self.refused("sverify_pair")

    def pair_item(self, v: str, i: int) -> str:
        """The first (`i` = 1) or second double of the pair `v`."""
        return f"{v}[{i}]"

    def covar(self, fn: str, v: str) -> str:
        """`AggFn.cov`/`corr` of the pairs `v` (`pair`'s lists), the engine's own
        algorithm (#54); NULL cases are the caller's."""
        raise self.refused(fn)

    def float_sum(self, v: str, o: str) -> str:
        """`floatSumCR` (D25): the engine's own `SUM`, within the plan's bound
        of the correctly rounded sum (`epsilon_sum_cr`). `o`, the row's
        ordinal, is not needed."""
        return f"SUM({v})"

    def bool_extreme(self, fn: str, v: str, over: str) -> str:
        """`AggFn.min`/`max` of the booleans of `v`, over the window `over` or the group: of
        1 and 0, FALSE below TRUE."""
        as_int = self.case_when(v, self.int_lit(1), self.int_lit(0))
        inner = self.case_when(f"{v} IS NULL", self.null("int"), as_int)
        return f"({fn}({inner}){over and ' ' + over} = {self.int_lit(1)})"

    def float_extreme(self, fn: str, v: str, over: str) -> str:
        """`AggFn.min`/`max` (`fn` is `MIN` or `MAX`) of the doubles of `v`, over
        the window `over` or the group: by their codes, NaN above `+∞` (#371)."""
        raise self.to_duckdb(f"{fn} of doubles is not yet supported on {self.name}")

    # Three-valued logic and comparisons (NULL-propagating)

    def eq(self, a: str, b: str) -> str:
        return f"({a} = {b})"

    def not_distinct(self, a: str, b: str) -> str | None:
        """`a = b` with NULL equal to NULL, where the dialect has a form of
        its own; None writes it out as a `CASE`."""
        return None

    def lt(self, a: str, b: str) -> str:
        return f"({a} < {b})"

    def greatest(self, a: str, b: str) -> str:
        """`GREATEST(a, b)`, skipping NULLs."""
        return f"GREATEST({a}, {b})"

    def least(self, a: str, b: str) -> str:
        """`LEAST(a, b)`, skipping NULLs."""
        return f"LEAST({a}, {b})"

    def and3(self, a: str, b: str) -> str:
        return f"({a} AND {b})"

    def or3(self, a: str, b: str) -> str:
        return f"({a} OR {b})"

    def not3(self, a: str) -> str:
        return f"(NOT {a})"

    def is_null(self, a: str) -> str:
        return f"({a} IS NULL)"

    def is_true(self, a: str) -> str:
        """TRUE when `a` is TRUE, FALSE when it is FALSE or NULL."""
        return f"({a} IS TRUE)"

    def where(self, a: str) -> str:
        """The condition `a` of a filter, which keeps a row only when it is TRUE:
        `is_true(a)`, or `a` itself (Snowflake), which says the same in a `WHERE`."""
        return self.is_true(a)

    def join_term(self, a: str) -> str:
        """The conjunct `a` of a join's condition, or of an `EXISTS`'s, that is more than
        a comparison of columns: as it stands, or in a form that the engine evaluates
        only there (DuckDB). Both keep a pair of rows only when `a` is TRUE."""
        return a

    def case_when(self, c: str, t: str, e: str) -> str:
        """`t` when `c` is TRUE, else `e` (also when `c` is NULL)."""
        return f"(CASE WHEN {c} THEN {t} ELSE {e} END)"

    # Ordering and windows

    def sort_key(self, expr: str, desc: bool, nulls_first: bool, kind: Kind | None = None) -> str:
        """One ORDER BY key; `kind` is what `expr` is (a double's sort is
        already split into rank and value keys)."""
        if isinstance(kind, Lst) and not self.list_sort_keys:
            raise self.not_written("sort keys with lists", "#3004")
        return f"{expr} {'DESC' if desc else 'ASC'} NULLS {'FIRST' if nulls_first else 'LAST'}"

    def canon_key(self, expr: str, kind: Kind | None) -> str:
        """The key `expr`, a value of `kind`, in the form in which values the reference
        holds equal are one, for an engine that tells some apart where it sorts or
        partitions rows (Snowflake: `-0.0` and `0.0`).

        The writer calls it on each column a window, a deduplication, the first row
        per value of a DISTINCT measure or a shift by the group's mean (`stat_input`)
        partitions by, and on the value key of a sort; the NaN rank reads `expr`.
        Group keys, join keys and comparisons don't pass through it, and only the key
        is rewritten: the column a query returns stays raw.

        An override's result is equal to `expr` wherever the reference holds two
        values apart, keeps their order, and is NULL exactly when `expr` is. An engine
        package outside this repository that relies on it needs a sverify that calls it
        (0.13 on)."""
        return expr

    def over(self, partition: Sequence[str], order: Sequence[str]) -> str:
        parts = []
        if partition:
            parts.append("PARTITION BY " + ", ".join(partition))
        if order:
            parts.append("ORDER BY " + ", ".join(order))
        return f"OVER ({' '.join(parts)})"

    def row_number(self, over: str) -> str:
        return f"ROW_NUMBER() {over}"

    def range_key(self, x: str, kind: Kind) -> str | None:
        """The ORDER BY key of a RANGE frame with offsets over `x` of `kind`,
        for a dialect whose own bound arithmetic differs from the plan's: an
        integer, rewritten to `int` order, or a timestamp's microseconds,
        which takes the `int` offset. None orders by `x` itself."""
        return None

    def over_frame(self, partition: Sequence[str], order: Sequence[str], frame: str) -> str:
        """`OVER (PARTITION BY … ORDER BY … frame)`."""
        return self.over(partition, order)[:-1] + f" {frame})"

    def day_interval(self, days: int) -> str:
        """`days` days, as a RANGE offset over a DATE."""
        return f"INTERVAL '{days}' DAY"

    def window_float_sum(self, v: str, over: str, moving: bool) -> str:
        """`floatSumCR` of the frame's doubles (D25): the engine's own `SUM`,
        within the plan's bound where its window algorithm sums the frame's
        own values (`window_sum_algo`, #1032). `moving`: rows leave the
        frame (`frame_moves`), where an engine that slides subtracts the
        rows that leave it."""
        return f"SUM({v}) {over}"

    def window_int_sum(self, v: str, over: str) -> str:
        """`SUM` of BIGINTs over a frame; must raise where it leaves 64 bits."""
        raise self.not_written("window sums")

    def var_nan(self, v: str, over: str, body: str) -> str:
        """A variance's `body` (over the window `over`, or the group with
        `""`) where a value of `v` may be NaN: `nan_through`, unless the
        engine's profile states its `agg.var` `stat_algo` row without that
        shim, its own `VAR_*` giving NaN there (spark-var-pop-one-nan). A
        dialect without a profile keeps the guard."""
        return body if var_guard_free(self.name) else self.nan_through(v, over, body)

    def nan_through(self, v: str, over: str, body: str) -> str:
        """`body`, or NaN where a value of `v` is NaN, as in `varOf`: the
        NaN guard of DD-3 (`Stat.nanGuard_varStat`)."""
        some = f"{self.nan_count(v, over)} > {self.int_lit(0)}"
        return self.case_when(some, self.float_lit(math.nan), body)

    def nan_count(self, v: str, over: str = "") -> str:
        """The number of NaN values of `v` (in the frame `over`, for a window).
        `nan_through` and a statistic's `agg_finite` check write the same text,
        so an engine computes the aggregate once."""
        one = self.case_when(self.is_nan(v), self.int_lit(1), self.null("int"))
        return f"COUNT({one}) {over}".rstrip()

    def clamp_stat(self, fn: str, x: str) -> str:
        """The clamp shims of D30: a variance or deviation at least `0`, a
        correlation in `[-1, 1]`, NaN kept. The exact value lies in the
        interval, so clamping never moves the engine's value further from it
        (`Stat.clamp_near`, `FloatMoments.lean`)."""
        if fn.startswith(("var", "std")):
            return self.case_when(self.is_nan(x), x, f"GREATEST({self.float_lit(0.0)}, {x})")
        if fn == "corr":
            inner = f"GREATEST({self.float_lit(-1.0)}, {x})"
            return self.case_when(self.is_nan(x), x, f"LEAST({self.float_lit(1.0)}, {inner})")
        return x

    def lag(self, x: str, offset: int, default: str, over: str) -> str:
        return f"LAG({x}, {offset}, {default}) {over}"

    def lead(self, x: str, offset: int, default: str, over: str) -> str:
        return f"LEAD({x}, {offset}, {default}) {over}"

    # Relations

    def row_ordinal(self) -> str:
        """An expression numbering a base table's rows in a fixed scan order,
        used where Lean's list order matters (below FETCH and windows)."""
        raise WriterUnsupported(f"{self.name} has no stable row order for tables")

    def no_row_order(self, engine: str) -> Unsupported:
        """The refusal of `row_ordinal` for an engine whose tables have no row
        order, naming the two ways on."""
        return Unsupported(
            f'{engine} tables have no row order, so rows="sequence" cannot follow the Lean '
            "model's list order for FETCH and windows over a named table; write "
            'rows="multiset" (ties and the rows of a LIMIT are open, as the portable semantics '
            "allows), "
            "or order by a key that is unique too and verify again: once `report.deterministic` "
            "is True, `report.to_sql(dialect)` writes the windows with the sort keys alone"
        )

    def subquery(self, select: str, alias: str) -> str:
        return f"({select}) AS {alias}"

    def values(self, rows: Sequence[Sequence[str]], columns: Sequence[str]) -> str:
        """A FROM item with these rows (at least one) and column names."""
        body = ", ".join("(" + ", ".join(r) + ")" for r in rows)
        return f"(VALUES {body}) AS v({', '.join(columns)})"

    def limit_offset(self, offset: int, count: int | None) -> str:
        parts = [] if count is None else [f"LIMIT {count}"]
        if offset:
            parts.append(f"OFFSET {offset}")
        return " ".join(parts)

    def bare_limit(self, count: int) -> str:
        """A `LIMIT` with no `ORDER BY` and no `OFFSET`."""
        return self.limit_offset(0, count)

    def cross_join(self, left: str, right: str) -> str:
        return f"{left} CROSS JOIN {right}"

    native_asof: ClassVar[bool] = False
    """The dialect writes an as-of join as one sorted pass of its engine
    (`asof_join`): the engine's own as-of join, or a form of its own
    operators that a fact probes (rulings 424 and 440). A dialect without one
    refuses the plan: sverify runs no as-of join it built as a pairwise join."""

    asof_range: ClassVar[bool] = False
    """The engine runs an as-of join's range join without comparing most of
    its pairs (DuckDB's, #1463), so an as-of join with a tolerance, which no
    engine's own as-of join takes, runs as the plan states it. A dialect
    without it refuses the plan (ruling 424, amendment E)."""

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
        """The as-of join of `left` and `right` as a FROM clause (DuckDB's
        `left ASOF [LEFT] JOIN right ON l = r AND ... AND l.on >= r.on`): per
        left row the right row of its equality group with the greatest `r.on`
        at or before `l.on` (#1447, #3824; rulings 162, 424 and 440).

        Above it the writer reads a left column as `<left alias>.<column>`
        and a matched right column as `<right alias>.<column>`, NULL for a
        left row without a match. `aliases` are those two names, and `kinds`
        the kinds of the keys and then of `on`, the same on both sides: what a
        dialect needs to write the join as a relation of its own over both
        sides, and an engine's own join does not read."""
        raise self.not_written("an ASOF JOIN")

    def union_all(self, *branches: str) -> str:
        """The branches, each a plain `SELECT`, in one flat `UNION ALL`: one
        operator throughout, so no engine reads it nested otherwise."""
        return " UNION ALL ".join(branches)


def _timestamp_text(micros: int) -> str:
    try:
        ts = datetime(1970, 1, 1) + timedelta(microseconds=micros)
    except OverflowError as e:
        raise WriterUnsupported(f"timestamp {micros}µs is out of range", hint=RANGE_HINT) from e
    # `%Y` is not zero-padded on every platform (glibc writes year 1 as `1`).
    return f"{ts.year:04d}-" + ts.strftime("%m-%d %H:%M:%S.%f")


def _decimal_text(unscaled: int, scale: int) -> str:
    """`decText` (D72): the digits of `unscaled / 10 ** scale`, `scale` of them after the
    point, with a `-` for a negative value."""
    sign = "-" if unscaled < 0 else ""
    digits = str(abs(unscaled))
    if scale == 0:
        return sign + digits
    digits = digits.rjust(scale + 1, "0")
    return f"{sign}{digits[:-scale]}.{digits[-scale:]}"


def _keeps_decimal_text(ty: dict, c: Const) -> bool:
    """`Parse.keepsDecimalText`: a `DECIMAL(p, p)` cast to a string stays a call (its text
    depends on the engine, D72), so a constant does not fold it."""
    return "string" in ty and c.tag == "dec" and c.precision == c.scale


def _date_text(days: int) -> str:
    try:
        return (date(1970, 1, 1) + timedelta(days=days)).isoformat()
    except OverflowError as e:
        raise WriterUnsupported(f"date {days} is out of range", hint=RANGE_HINT) from e


# --------------------------------------------------------------------------
# The model: `Expr` and `Rel` of the Lean development


@dataclass(frozen=True)
class Lit:
    """A constant. `value` is None (NULL), bool, int, str or float; `kind`
    says what an int is (integer, microseconds, days) and types NULLs."""

    value: Any
    kind: Kind | None


@dataclass(frozen=True)
class Field:
    index: int


# The operations of `Un` and `Bin`, by area: a new one goes into its area's.
CoreUnOp = Literal[
    "not", "is_null", "neg", "itof", "fneg", "fabs", "ffloor", "fceil", "fround",
    "froundEven", "froundTo",
    "ftoi", "narrow", "itos", "dtext", "fmath", "dtrunc", "dtof", "fit", "ftoi_or_null",
    "narrow_or_null", "black_box", "raise", "fwiden",
]  # fmt: skip
CoreBinOp = Literal[
    "add", "sub", "mul", "eq", "lt", "and", "or", "fadd", "fsub", "fmul", "fdiv", "fdivIeee",
    "fmod", "idiv", "imod", "ipow", "fpow", "fatan2", "flogb", "bit", "pair", "greatest", "least",
    "black_box",
]  # fmt: skip

#: Strings (`strings.py`).
StringUnOp = Literal[
    "upper", "lower", "length", "regex_match", "reverse", "ascii", "replace", "regex_extract",
    "regex_replace", "md5", "sha256",
]  # fmt: skip
StringBinOp = Literal[
    "concat", "strpos", "starts_with", "ends_with", "like", "substr", "trim", "repeat", "ilike",
    "levenshtein",
]  # fmt: skip

#: Dates and timestamps (`temporal.py`).
TemporalUnOp = Literal[
    "date_part", "date_trunc", "to_date", "day_part", "day_trunc", "add_months", "time_of_day",
    "as_time", "strftime", "bucket", "time_add", "time_trunc", "date_time", "epoch_us",
    "to_instant", "to_naive",
]  # fmt: skip
TemporalBinOp = Literal["date_add", "date_diff"]

#: Lists (`nested.py`).
NestedUnOp = Literal["list_elem", "cardinality", "flatten"]
NestedBinOp = Literal["list_lt", "list_prepend", "list_concat", "list_contains", "list_position"]


@dataclass(frozen=True)
class Un:
    op: CoreUnOp | StringUnOp | TemporalUnOp | NestedUnOp
    arg: Expr
    digits: int = 0
    """The `d` of `froundTo d`, the bits of `narrow` and `fit`, the months of
    `addMonths`, the group of `regexExtract`."""
    param: str = ""
    """The pattern of `regexMatch`, `regexExtract`, `regexReplace` and
    `replace`, the part of `datePart`, the unit of `dateTrunc`; `time` or
    `date` for `addMonths`; the function of `fmath` (`FMath.name`); `SILENT`
    or `SATURATE` for `fit`."""
    origin: int = 0
    """The origin of `bucket` (whose width is `digits`)."""
    replacement: str = ""
    """The replacement of `replace` and `regexReplace`."""
    flags: str = ""
    """The flags of `regexReplace`: `g` for every match."""


@dataclass(frozen=True)
class Bin:
    op: CoreBinOp | StringBinOp | TemporalBinOp | NestedBinOp
    left: Expr
    right: Expr
    length: int | None = None
    """The `n` of `substr n`."""
    sides: tuple[bool, bool] = (True, True)
    """`left` and `right` of `trim`."""
    param: str = ""
    """The operation of `bit` (`BitOp.name`); `LEFT_OF_BEGINNING` for a
    `substr` whose negative start does not wrap from the end."""


#: `FMath.name`: elementary functions of a double (`core/Sverify/Core/Numeric.lean`).
FMATH = tuple(f.name for f in _functions.FUNCTIONS if f.op == "fmath")
#: `BitOp.name`: bitwise operations of integers.
BITWISE = tuple(f.name for f in _functions.FUNCTIONS if f.op == "bit")
#: `Parse.doubleFns`: functions of doubles only.
DOUBLE_FNS = ("atan2", "logb", *FMATH)


@dataclass(frozen=True)
class If:
    cond: Expr
    then: Expr
    orelse: Expr


def _null_safe_eq(e: If) -> tuple[Expr, Expr] | None:
    """`(a, b)` where `e` is `a = b` with NULL equal to NULL, as the plans
    Lean writes compare set operations' rows: `if a IS NULL then b IS NULL
    else if b IS NULL then FALSE else a = b`."""
    match e:
        case If(
            cond=Un(op="is_null", arg=a),
            then=Un(op="is_null", arg=b),
            orelse=If(
                cond=Un(op="is_null", arg=b2),
                then=Lit(value=False),
                orelse=Bin(op="eq", left=a2, right=b3),
            ),
        ) if a == a2 and b == b2 == b3:
            return a, b
    return None


@dataclass(frozen=True)
class DecOp:
    """A `DECIMAL(p, s)` (#27), as `Parse.decimalCall` and decimal casts make
    them. `lit` is the unscaled `value`; `add`, `sub`, `mul` and `mod` (the
    remainder with the dividend's sign, D62) of two decimals or integers, `neg`
    and `abs` of one, are exact; `cast` of a decimal, an
    integer or a double rounds half away from zero to a smaller scale. The
    result has `p` digits, else the portable semantics raises (`UnFn.decimal`)."""

    op: Literal["lit", "add", "sub", "mul", "mod", "neg", "abs", "cast", "div"]
    args: tuple[Expr, ...]
    p: int
    s: int
    value: int = 0


@dataclass(frozen=True)
class Opaque:
    """An expression that has no SQL form, a struct's field or a lambda's function, as
    `read_plan` keeps it: what it reads (`args`) and its kind. No writer gets one. Two that
    are equal may still give different values: another field, or another lambda."""

    args: tuple[Expr, ...]
    kind: LeanKind = "other"


Expr = Lit | Field | Un | Bin | If | DecOp | Opaque


def _literal(e: Expr) -> tuple[int, int] | None:
    """The unscaled value and scale of an integer or decimal constant."""
    match e:
        case Lit(value=int(v), kind="int"):
            return v, 0
        case DecOp(op="lit", value=m, s=sc):
            return m, sc
    return None


@dataclass(frozen=True)
class SortKey:
    col: int
    desc: bool
    nulls_first: bool


@dataclass(frozen=True)
class Frame:
    """`Window.Frame`: `ROWS` or `RANGE`, each bound `("unbounded" | "preceding"
    | "following", k)`; `("preceding", 0)` is `CURRENT ROW`."""

    range: bool
    lo: tuple[str, int]
    hi: tuple[str, int]


WHOLE = Frame(False, ("unbounded", 0), ("unbounded", 0))


def frame_moves(fr: Frame) -> bool:
    """Whether a row can leave `fr` as the window advances: every frame but
    the whole partition and a running one (`UNBOUNDED PRECEDING` to `CURRENT
    ROW`), which only grow."""
    return fr.lo[0] != "unbounded" or fr.hi not in (("unbounded", 0), ("preceding", 0))


#: The window functions that return one row's value of their frame.
_VALUE_FNS = ("first_value", "last_value", "nth_value")


@dataclass(frozen=True)
class WinFn:
    fn: Literal[
        "row_number", "lag", "lead", "rank", "dense_rank", "percent_rank", "cume_dist", "ntile",
        "agg", "first_value", "last_value", "nth_value",
    ]  # fmt: skip
    col: int = 0
    offset: int = 0
    """`LAG`'s offset, `NTILE`'s buckets, `NTH_VALUE`'s n."""
    default: Lit = Lit(None, None)
    measure: Measure | None = None
    """The aggregate of `agg`."""
    frame: Frame = WHOLE

    @property
    def reads(self) -> bool:
        """Does it read column `col`?"""
        return self.fn in ("lag", "lead", *_VALUE_FNS)


@dataclass(frozen=True)
class Read:
    name: tuple[str, ...]
    columns: tuple[str, ...]
    kinds: tuple[Kind | None, ...]
    lean_kinds: tuple[LeanKind, ...]
    nanoseconds: bool = False
    """Whether a column holds nanosecond timestamps, zoned or in a list or a map too,
    which `kinds` names by another kind."""


@dataclass(frozen=True)
class Values:
    arity: int
    rows: tuple[tuple[Expr, ...], ...]
    kinds: tuple[Kind | None, ...]
    lean_kinds: tuple[LeanKind, ...]


@dataclass(frozen=True)
class Filter:
    input: Rel
    cond: Expr


@dataclass(frozen=True)
class Project:
    input: Rel
    exprs: tuple[Expr, ...]


@dataclass(frozen=True)
class Emit:
    input: Rel
    mapping: tuple[int, ...]


@dataclass(frozen=True)
class Cross:
    left: Rel
    right: Rel


@dataclass(frozen=True)
class Join:
    left: Rel
    right: Rel
    type: Literal["inner", "left"]
    on: Expr


@dataclass(frozen=True)
class Fetch:
    input: Rel
    offset: int
    count: int | None


@dataclass(frozen=True)
class UnionAll:
    """`Rel.unionAll`, of two or more inputs: Lean's left fold
    `((a ∪ b) ∪ c) ∪ ...` kept flat, so a wide union is no deeper than one
    (#2769)."""

    inputs: tuple[Rel, ...]


@dataclass(frozen=True)
class Unnest:
    """`Rel.unnest` (#94): one row per element of the list in column `col`,
    in its place; none for a NULL or empty list."""

    input: Rel
    col: int


@dataclass(frozen=True)
class Window:
    input: Rel
    part: tuple[int, ...]
    sort: tuple[SortKey, ...]
    fns: tuple[WinFn, ...]


@dataclass(frozen=True)
class Semi:
    """The left rows with some (`anti`: no) right row satisfying `on`."""

    left: Rel
    right: Rel
    anti: bool
    on: Expr


@dataclass(frozen=True)
class OrderBy:
    """A stable sort."""

    input: Rel
    keys: tuple[SortKey, ...]


@dataclass(frozen=True)
class Distinct:
    """The first occurrence of every row."""

    input: Rel


#: A measure's function, Lean's `AggFn` by the writer's names: `dsum` and `davg`
#: are `SUM` and `AVG` of decimals (#27); `black_box` is the aggregate black box
#: `bbox` (#325).
MeasureFn = Literal[
    "count",
    "sum",
    "fsum",
    "avg",
    "iavg",
    "min",
    "max",
    "dsum",
    "davg",
    "bit_and",
    "bit_or",
    "bit_xor",
    "var_samp",
    "var_pop",
    "std_samp",
    "std_pop",
    "first",
    "last",
    "covar_samp",
    "covar_pop",
    "corr",
    "string_agg",
    "collect",
    "black_box",
    "quantile_cont",
    "quantile_disc",
    "mode",
]


@dataclass(frozen=True)
class Measure:
    """`fn` of `arg` over the rows `filter` keeps (`core/Sverify/Core/Aggregate.lean`)."""

    fn: MeasureFn
    arg: Expr
    distinct: bool = False
    filter: Expr | None = None
    sort: tuple[SortKey, ...] = ()
    """The order `first`, `last` and `string_agg` take their values in (#55)."""
    sep: str = ""
    """The separator of `string_agg`."""
    bbox: str = ""
    """The name of a `black_box` aggregate (`sverify.black_box`)."""
    q: tuple[int, int] = (0, 0)
    """A quantile's fraction `num / 10 ** scale`, as `(num, scale)` (#53)."""


@dataclass(frozen=True)
class Aggregate:
    """`GROUP BY groups`, then one column per measure."""

    input: Rel
    groups: tuple[Expr, ...]
    measures: tuple[Measure, ...]


Rel = (
    Read | Values | Filter | Project | Emit | Cross | Join | Fetch | UnionAll | Window | Semi
    | OrderBy | Distinct | Aggregate | Unnest
)  # fmt: skip


# Kinds of columns and expressions. `kinds` is what SQL sees; `lean_kinds`
# mirrors `Rel.kinds`/`Expr.kind`, which the parser's choices depend on.


def kinds(r: Rel) -> list[Kind | None]:
    match r:
        case Read() | Values():
            return list(r.kinds)
        case Filter(input=i) | Fetch(input=i) | OrderBy(input=i) | Distinct(input=i):
            return kinds(i)
        case Semi(left=a):
            return kinds(a)
        case Aggregate(input=i, groups=gs, measures=ms):
            ks = kinds(i)
            return [expr_kind(g, ks) for g in gs] + [_measure_kind(m, ks, expr_kind) for m in ms]
        case Project(input=i, exprs=es):
            ks = kinds(i)
            return ks + [expr_kind(e, ks) for e in es]
        case Emit(input=i, mapping=m):
            ks = kinds(i)
            return [ks[j] if j < len(ks) else None for j in m]
        case Cross(left=a, right=b) | Join(left=a, right=b):
            return kinds(a) + kinds(b)
        case UnionAll(inputs=xs):
            ks = kinds(xs[0])
            if not any(isinstance(k, Dec) for k in ks):
                return ks
            arms = zip(ks, *map(kinds, xs[1:]), strict=True)
            return [functools.reduce(lambda k, o: _widest(k, lambda: o), c) for c in arms]
        case Unnest(input=i, col=c):
            ks = kinds(i)
            k = ks[c]
            return [*ks[:c], k.elem if isinstance(k, Lst) else None, *ks[c + 1 :]]
        case Window(input=i, fns=fns):
            ks = kinds(i)
            return ks + [_win_kind(f, ks, None) for f in fns]


def lean_kinds(r: Rel) -> list[LeanKind]:
    """`Rel.kinds`."""
    return _kinds_and_nulls(r)[0]


def _kinds_and_nulls(r: Rel) -> tuple[list[LeanKind], list[bool]]:
    """Of each column, the kind, and whether it holds only NULLs by the form of `r`
    (`Rel.nullCols`). One walk gives both: a union needs its arms' NULLs for its own kinds."""
    ks: list[LeanKind]
    match r:
        case Read() | Values():
            # `Rel.kinds` reads a `Values`' from the `baseSchema`, as for tables.
            ks = list(r.lean_kinds)
        case Filter(input=i) | Fetch(input=i) | OrderBy(input=i) | Distinct(input=i):
            return _kinds_and_nulls(i)
        case Semi(left=a):
            ks = lean_kinds(a)
        case Aggregate(input=i, groups=gs, measures=ms):
            ks = lean_kinds(i)
            ks = [lean_expr_kind(g, ks) for g in gs] + [
                _measure_kind(m, ks, lean_expr_kind) for m in ms
            ]
        case Project(input=i, exprs=es):
            ks, nulls = _kinds_and_nulls(i)
            own = [_is_null(e) for e in es]
            stated = [
                _stated_kind(e) if null else lean_expr_kind(e, ks)
                for e, null in zip(es, own, strict=True)
            ]
            return ks + stated, nulls + own
        case Emit(input=i, mapping=m):
            ks, nulls = _kinds_and_nulls(i)
            return (
                [ks[j] if j < len(ks) else "other" for j in m],
                [j < len(nulls) and nulls[j] for j in m],
            )
        case Cross(left=a, right=b) | Join(left=a, right=b):
            ks = lean_kinds(a) + lean_kinds(b)
        case UnionAll(inputs=xs):
            arms = [zip(*_kinds_and_nulls(x), strict=True) for x in xs]
            columns = list(zip(*arms, strict=True))
            # A column of NULLs in one arm says nothing of the others' kind (`Rel.kinds`).
            says = [[k for k, null in c if not null] or [k for k, _ in c] for c in columns]
            return (
                [functools.reduce(lambda k, o: _wider(k, lambda: o), c) for c in says],
                [all(null for _, null in c) for c in columns],
            )
        case Unnest(input=i, col=c):
            ks = lean_kinds(i)
            k = ks[c]
            ks = [*ks[:c], k.elem if isinstance(k, Lst) else "other", *ks[c + 1 :]]
        case Window(input=i, fns=fns):
            ks = lean_kinds(i)
            ks = ks + [_win_kind(f, ks, "other") for f in fns]
    return ks, [False] * len(ks)


def _is_null(e: Expr) -> bool:
    """`Expr.nullForm`, or an element of a NULL list: `e` is NULL whatever the row."""
    match e:
        case Lit(value=None):
            return True
        case If(then=t, orelse=o):
            return _is_null(t) and _is_null(o)
        case Un(op="list_elem", arg=a):
            return _is_null(a)
    return False


def _stated_kind(e: Expr) -> LeanKind:
    """The kind of a projected NULL, as the plan states it (`Parse.recordDeclaredKinds`,
    #6709). `_const_literal` leaves out an integer's."""
    if isinstance(e, If):
        k = _stated_kind(e.then)
        return _stated_kind(e.orelse) if k == "int" else k
    k = expr_kind(e, [])
    return "int" if k in (None, "interval") else k


def _win_kind[K](f: WinFn, cols: list[K], unknown: K) -> Any:
    """`WinFn.kind`."""
    if f.fn in ("row_number", "rank", "dense_rank", "ntile"):
        return "int"
    if f.fn in ("percent_rank", "cume_dist"):
        return "float"
    if f.fn == "agg" and f.measure is not None:
        m = f.measure
        if m.fn == "sum":
            # A decimal column's sum is a decimal (#27).
            a = cols[m.arg.index] if isinstance(m.arg, Field) and m.arg.index < len(cols) else None
            return dsum_kind(a) if isinstance(a, Dec) else "int"
        if m.fn in _INT_MEASURES:
            return "int"
        if m.fn in _FLOAT_MEASURES:
            return "float"
        return (
            cols[m.arg.index] if isinstance(m.arg, Field) and m.arg.index < len(cols) else unknown
        )
    return cols[f.col] if f.col < len(cols) else unknown


#: `AggFn.bit`'s functions (#53).
BIT_AGGS = ("bit_and", "bit_or", "bit_xor")
#: `AggFn.var`'s functions: variance and standard deviation, of a sample or a
#: population (#54).
VAR_FNS = ("var_samp", "var_pop", "std_samp", "std_pop")
VAR_AGGS = (*VAR_FNS, "covar_samp", "covar_pop", "corr")
#: The measures that give an integer, and those that give a double, whatever
#: their argument (`Measure.kind`); `sum` is an integer but for a decimal's.
_INT_MEASURES = ("count", "iavg", *BIT_AGGS)
_FLOAT_MEASURES = ("fsum", "avg", "quantile_cont", *VAR_AGGS)


def _by_value(m: Measure) -> bool:
    """A `MODE` sorted by its own value ascending first: of the tied values the
    smallest wins, and later keys only order equal values."""
    first = m.sort[0] if m.sort else None
    return (m.fn == "mode" and first is not None and not first.desc
            and isinstance(m.arg, Field) and first.col == m.arg.index)  # fmt: skip


def _measure_kind[K](m: Measure, cols: list[K], kind: Callable[[Expr, list[K]], Any]) -> Any:
    """`Measure.kind`."""
    if m.fn in ("dsum", "davg"):
        a = kind(m.arg, cols)
        if not isinstance(a, Dec):
            raise WriterUnsupported(f"{m.fn} of a non-decimal")
        return dsum_kind(a) if m.fn == "dsum" else davg_kind(a)
    if m.fn == "sum" or m.fn in _INT_MEASURES:
        return "int"
    if m.fn == "collect":
        return Lst(kind(m.arg, cols))
    if m.fn == "black_box":
        return _BB_KINDS[black_box.AGGREGATES[m.bbox].result]
    return "float" if m.fn in _FLOAT_MEASURES else kind(m.arg, cols)


#: The kind of each `black_box.Ty` (#325; `Parse.bbKind`).
_BB_KINDS: dict[str, Any] = {"int": "int", "double": "float", "str": "str", "bool": "bool",
                             "date": "date", "timestamp": "time", "atom": "other", "any": "other",
                             "doubles": Lst("float"), "ints": Lst("int"),
                             "strs": Lst("str")}  # fmt: skip


def _bb_kind(name: str) -> Any:
    """The result kind of the scalar black box `name` (`Parse.bbScalarKind`)."""
    row = black_box.SCALARS.get(name)
    return _BB_KINDS[row.result] if row is not None else "other"


def dsum_kind(a: Dec) -> Dec:
    """A decimal `SUM` has ten more digits (`Measure.kind`)."""
    return Dec(*_decimals.sum_digits((a.p, a.s)))


def davg_kind(a: Dec) -> Dec:
    """A decimal `AVG` has four more digits and decimal places (`decimalAvgs`)."""
    return Dec(*_decimals.avg_digits((a.p, a.s)))


def _issue_free(e: Expr) -> bool:
    """`Parse.issueFree`: columns, constants and their conversions to doubles."""
    match e:
        case Lit() | Field():
            return True
        case Un(op="itof" | "fwiden", arg=a):
            return _issue_free(a)
    return False


def _get(ks: list, i: int) -> Any:
    return ks[i] if i < len(ks) else None


def _lean_lit_kind(e: Lit) -> LeanKind:
    """`litKind`: a constant's kind is its value's. An interval is an integer of
    microseconds, a NULL says nothing, and a list is of the element's kind that says most."""
    if e.value is None:
        return "other"
    if isinstance(e.value, tuple):
        elem = e.kind.elem if isinstance(e.kind, Lst) else None
        k: LeanKind = "other"
        for v in e.value:
            k = _more(k, functools.partial(_lean_lit_kind, Lit(v, elem)))
        return Lst(k) if e.value else "other"
    if e.kind in (None, "interval"):
        return "bool" if isinstance(e.value, bool) else "str" if isinstance(e.value, str) else "int"
    return Dec(38, e.kind.s) if isinstance(e.kind, Dec) else e.kind  # pyrefly: ignore


def _open_depth(k: LeanKind) -> int | None:
    """How many lists deep a kind is that says no type (`Kind.isOpen`), else None."""
    depth = 0
    while isinstance(k, Lst):
        k, depth = k.elem, depth + 1
    return depth if k == "other" else None


def _more(k: LeanKind, other: Callable[[], LeanKind]) -> LeanKind:
    """`orKind`: the kind of a value that is one of two, `k`, or the second's where that says
    more, as beside a NULL, a `CASE` of NULLs (#5262) and a list of them (#6775)."""
    depth = _open_depth(k)
    if depth is None:
        return k
    second = _open_depth(o := other())
    return o if second is None or depth < second else k


def _or_kind(a: Expr, b: Expr, cols: list[LeanKind]) -> LeanKind:
    return _more(lean_expr_kind(a, cols), lambda: lean_expr_kind(b, cols))


#: The result kinds of operations whose result kind is fixed, by `Un.op` and
#: `Bin.op` (`Expr.kind`): the core ones here, each area module's registered by
#: it (`register`).
UN_KINDS: dict[str, FixedKind] = {
    "itof": "float", "fneg": "float", "fabs": "float", "ffloor": "float", "fceil": "float",
    "fround": "float",
    "froundEven": "float", "froundTo": "float", "ftoi": "int", "ftoi_or_null": "int",
    "narrow_or_null": "int", "narrow": "int", "fit": "int", "itos": "str", "dtext": "str",
    "fwiden": "float",
    **_functions.kinds("core", un=True),
}  # fmt: skip
BIN_KINDS: dict[str, FixedKind] = {
    "fadd": "float", "fsub": "float", "fmul": "float", "fdiv": "float", "fdivIeee": "float",
    "fmod": "float", "fpow": "float", "idiv": "int", "imod": "int", "ipow": "int",
    **_functions.kinds("core", un=False),
}  # fmt: skip


def lean_expr_kind(e: Expr, cols: list[LeanKind]) -> LeanKind:
    match e:
        case Opaque(kind=k):
            return k
        case DecOp(p=p, s=sc):
            return Dec(p, sc)
        case Un(op="dtrunc"):
            return "int"
        case Un(op="dtof"):
            return "float"
        case Lit():
            return _lean_lit_kind(e)
        case Field(index=i):
            return cols[i] if i < len(cols) else "other"
        case Un(op="neg", arg=a):
            return lean_expr_kind(a, cols)
        # A list's element (#94).
        case Un(op="list_elem", arg=a):
            k = lean_expr_kind(a, cols)
            return k.elem if isinstance(k, Lst) else "other"
        # DuckDB's list functions (#810, #812), as `Expr.kind` has them: an
        # empty or NULL list says nothing of its elements.
        case Un(op="flatten", arg=a):
            k = lean_expr_kind(a, cols)
            return k.elem if isinstance(k, Lst) else "other"
        case Bin(op="list_prepend", left=x, right=lst):
            return _more(lean_expr_kind(lst, cols), lambda: Lst(lean_expr_kind(x, cols)))
        case Bin(op="list_concat", left=a, right=b):
            return _or_kind(a, b, cols)
        case Un(op="add_months", param=k):
            return "time" if k == "time" else "date"
        case Un(op="black_box", param=n) | Bin(op="black_box", param=n):
            return _bb_kind(n)
        case Un(op=op) if op in UN_KINDS:
            return UN_KINDS[op]
        case Un():
            return "bool"
        case Bin(op="greatest" | "least", left=a, right=b):
            if isinstance(a, Lit) or isinstance(b, Lit):
                return _or_kind(b, a, cols) if isinstance(a, Lit) else _or_kind(a, b, cols)
            return _wider(lean_expr_kind(a, cols), lambda: lean_expr_kind(b, cols))
        case Bin(op="add" | "sub" | "mul", left=a, right=b):
            return lean_expr_kind(b if isinstance(a, Lit) else a, cols)
        case Bin(op=op) if op in BIN_KINDS:
            return BIN_KINDS[op]
        case Bin():
            return "bool"
        case If(then=Lit() as t, orelse=o):
            return _or_kind(t, o, cols) if isinstance(o, Lit) else _or_kind(o, t, cols)
        case If(then=Un(op="raise"), orelse=o):
            return lean_expr_kind(o, cols)
        case If(then=t, orelse=o):
            return _wider(lean_expr_kind(t, cols), lambda: lean_expr_kind(o, cols))


def _widest(k: Any, other: Callable[[], Any]) -> Any:
    """The kind of a value that is one of two: the first's, `k`, and of two decimals of one
    scale the one with more digits (#2693, #6309). `other` gives the second's, asked for only
    beside a decimal: a long `CASE` would be walked at each of its levels."""
    if isinstance(k, Dec) and isinstance(o := other(), Dec) and o.s == k.s:
        return Dec(max(k.p, o.p), k.s)
    return k


def _untyped(v: Any) -> bool:
    """Whether a literal's value is NULL or a list, at any depth, of nothing else."""
    return v is None or isinstance(v, tuple) and all(map(_untyped, v))


def _innermost(k: Kind | None) -> Kind | None:
    return _innermost(k.elem) if isinstance(k, Lst) else k


def _says_nothing(e: Expr) -> bool:
    """Whether `e` can only be NULL, or a list of nothing else. The checker writes such a list
    back as BIGINT's (`Write.writeValue`: a NULL says nothing), whatever type the plan gave it,
    so its type is that of what it stands beside (#5665, #6391)."""
    match e:
        case Lit(value=v, kind=k):
            if v is None and isinstance(k, Lst):  # a NULL list, of BIGINTs or of a known type
                return _innermost(k) in (None, "int")
            return k is None if v is None else _untyped(v)
        case Un(op="raise"):
            return True
        case Un(op="list_elem" | "flatten", arg=a):
            return _says_nothing(a)
        case Bin(op="list_prepend" | "list_concat", left=a, right=b) | If(then=a, orelse=b):
            return _says_nothing(a) and _says_nothing(b)
    return False


def _typed(e: Expr, k: Kind) -> Expr:
    """`e`, of which `_says_nothing` holds, with NULLs of the kind that makes it a `k`. No cast
    does it on every engine: Spark casts no list of BIGINTs to one of dates."""
    match e:
        case Lit():
            return replace(e, kind=k)
        case Un(op="list_elem" | "flatten", arg=a):
            return replace(e, arg=_typed(a, Lst(k)))
        case Bin(op="list_prepend", left=a, right=b) if isinstance(k, Lst) and k.elem:
            return replace(e, left=_typed(a, k.elem), right=_typed(b, k))
        case Bin(op="list_concat", left=a, right=b):
            return replace(e, left=_typed(a, k), right=_typed(b, k))
        case If(then=a, orelse=b):
            return replace(e, then=_typed(a, k), orelse=_typed(b, k))
    return e


def _wider(k: LeanKind, other: Callable[[], LeanKind]) -> LeanKind:
    """`widerKind`: the wider of two decimals, else `_more`."""
    return _widest(k, other) if isinstance(k, Dec) else _more(k, other)


def expr_kind(e: Expr, cols: list[Kind | None]) -> Kind | None:
    match e:
        case Opaque():
            return None
        case DecOp(p=p, s=sc):
            return Dec(p, sc)
        case Un(op="dtrunc"):
            return "int"
        case Un(op="dtof"):
            return "float"
        case Lit(kind=k):
            return k
        case Field(index=i):
            return _get(cols, i)
        case Un(op="neg", arg=a):
            return expr_kind(a, cols)
        case Un(op="list_elem", arg=a):
            k = expr_kind(a, cols)
            return k.elem if isinstance(k, Lst) else None
        case Un(op="flatten", arg=a):
            k = expr_kind(a, cols)
            return k.elem if isinstance(k, Lst) else None
        case Bin(op="list_prepend", left=x, right=lst):
            k = expr_kind(lst, cols)
            if isinstance(k, Lst) and k.elem is not None and not _says_nothing(lst):
                return k
            return Lst(expr_kind(x, cols))
        case Bin(op="list_concat", left=a, right=b):
            if _says_nothing(a):
                a, b = b, a
            k = expr_kind(a, cols)
            return k if isinstance(k, Lst) and k.elem is not None else expr_kind(b, cols)
        case Un(op="add_months", param=k):
            return "time" if k == "time" else "date"
        case Un(op="black_box", param=n) | Bin(op="black_box", param=n):
            k = _bb_kind(n)
            return None if k == "other" else k
        case Un(op="raise"):
            return None  # the kind of where it stands
        case Un(op=op) if op in UN_KINDS:
            return UN_KINDS[op]
        case Un():
            return "bool"
        case Bin(op="add" | "sub", left=a, right=b):
            ka, kb = expr_kind(a, cols), expr_kind(b, cols)
            if ka == "time" and kb == "time":
                return "interval"
            return ka if ka in ("time", "interval") or kb is None else kb
        case Bin(op="mul", left=a, right=b):
            return expr_kind(a, cols) or expr_kind(b, cols)
        case Bin(op="greatest" | "least", left=a, right=b):
            if _says_nothing(a):
                a, b = b, a
            k = expr_kind(a, cols)
            return _widest(k, lambda: expr_kind(b, cols)) if k else expr_kind(b, cols)
        case Bin(op=op) if op in BIN_KINDS:
            return BIN_KINDS[op]
        case Bin(op="pair"):
            # A covariance's or correlation's pair has no scalar kind: a
            # filtered measure's NULL stays untyped.
            return None
        case Bin():
            return "bool"
        case If(then=t, orelse=o):
            if _says_nothing(t):
                return expr_kind(o, cols) or expr_kind(t, cols)
            kt = expr_kind(t, cols)
            return _widest(kt, lambda: expr_kind(o, cols)) if kt else expr_kind(o, cols)


# --------------------------------------------------------------------------
# Parsing: a transcription of `frontend/Sverify/Frontend/Parse.lean`


def _field(j: dict, k: str) -> Any:
    """`field?`: a present, non-null member."""
    v = j.get(k) if isinstance(j, dict) else None
    return v


def _req(j: dict, k: str) -> Any:
    v = _field(j, k)
    if v is None:
        raise WriterUnsupported(
            f"missing field '{k}' in {_short(j)}",
            hint=MALFORMED_PLAN,
        )
    return v


_short = _plan_read.short


def _arr(j: dict, k: str) -> list:
    v = _field(j, k)
    if v is None:
        return []
    if not isinstance(v, list):
        raise WriterUnsupported(
            f"expected an array in '{k}'",
            hint=MALFORMED_PLAN,
        )
    return v


def _int(j: Any) -> int:
    return _plan_read.integer(j, Unsupported)


def _nat(j: Any) -> int:
    i = _int(j)
    if i < 0:
        raise WriterUnsupported(
            f"expected non-negative integer, got {i}",
            hint=MALFORMED_PLAN,
        )
    return i


def _nat_d(j: dict, k: str) -> int:
    v = _field(j, k)
    return 0 if v is None else _nat(v)


def _oneof(what: str, j: dict, keys: Sequence[str]) -> tuple[str, Any]:
    for k in keys:
        v = _field(j, k)
        if v is not None:
            return k, v
    raise WriterUnsupported(
        f"unsupported {what}: {_short(j)}",
        hint=MALFORMED_PLAN,
    )


def _float_lit(e: Expr) -> float | None:
    """The value of a double constant that is a number (not NaN or `±inf`)."""
    if isinstance(e, Lit) and isinstance(e.value, float) and math.isfinite(e.value):
        return e.value
    return None


def _int_lit(e: Expr) -> int | None:
    """The value of a non-NULL integer constant."""
    if isinstance(e, Lit) and e.kind == "int" and isinstance(e.value, int):
        return e.value
    return None


#: The date and time operations whose guards repeat their operand, written
#: without a branch of their own (`temporal.py`).
_DATE_OPS = frozenset(
    {
        "date_part", "day_part", "date_trunc", "day_trunc", "to_date", "date_time",
        "add_months", "as_time", "time_of_day", "bucket", "strftime", "epoch_us",
        "to_instant", "to_naive",
    }
)  # fmt: skip


_READS_BOTH = frozenset(
    {
        "fadd", "fsub", "fmul", "fdiv", "fdivIeee", "fmod", "fpow", "fatan2", "flogb",
        "add", "sub", "mul", "date_add", "date_diff", "greatest", "least", "eq", "lt",
        "idiv", "imod", "bit", "ipow",
        *(f.op for f in _functions.area("strings") if len(f.args) == 2),
    }
)  # fmt: skip
_READS_ARG = frozenset(
    {
        "neg", "fneg", "fabs", "itof", "fwiden", "fmath", "ffloor", "fceil", "fround", "froundEven",
        "froundTo", "ftoi", "ftoi_or_null", "narrow", "not", "is_null", "itos", "dtext", "dtof",
        "dtrunc", "fit", "time_add", "time_trunc",
        *(f.op for f in _functions.area("strings") if len(f.args) == 1),
    }
)  # fmt: skip


def _reads_all(e: Expr) -> bool:
    """Does `e` compute every operand on each row it is computed on? Double, integer
    and date arithmetic does, a function's guard included, which raises or reads its
    operand. `AND`, `OR` and `COALESCE` may leave an operand uncomputed, and its error
    must stay unraised; in an arm of a `CASE` the writer binds under the arm's
    conditions (`_Writer.arm`)."""
    match e:
        case Field() | Lit() | If():
            return True
        case Bin(op=op):
            return op in _READS_BOTH
        case Un(op=op):
            return op in _READS_ARG or op in _DATE_OPS
    return False


def _computed(e: Expr) -> list[Expr]:
    """The operands of `e` that every row computes it is computed on: of a `CASE` its first
    condition alone, also where the reference computes the arms of a Boolean one (D19)."""
    if isinstance(e, If):
        return [e.cond]
    return list(_operands(e)) if _reads_all(e) else []


_ARITHMETIC: dict[str, Callable[[int, int], int]] = {
    "add": operator.add, "sub": operator.sub, "mul": operator.mul,
}  # fmt: skip


def _bin(op: CoreBinOp | StringBinOp | TemporalBinOp | NestedBinOp, a: Expr, b: Expr) -> Expr:
    """`Bin(op, a, b)`, worked out where both are integer constants: a comparison, and a
    sum, difference or product that fits in 64 bits. `substr(s, 0, 3)` has the start
    `0 + 1`, which the guards compare and repeat."""
    x, y = _int_lit(a), _int_lit(b)
    if x is None or y is None:
        return Bin(op, a, b)
    if op in ("eq", "lt"):
        return Lit(x == y if op == "eq" else x < y, "bool")
    if op in _ARITHMETIC and -(2**63) <= (v := _ARITHMETIC[op](x, y)) < 2**63:
        return Lit(v, "int")
    return Bin(op, a, b)


def _not(a: Expr) -> Expr:
    """`NOT a`, worked out for a constant."""
    if isinstance(a, Lit) and a.kind == "bool" and a.value is not None:
        return Lit(not a.value, "bool")
    return Un("not", a)


def _operands(e: Expr) -> tuple[Expr, ...]:
    """What `e` is written from."""
    match e:
        case Un(arg=a):
            return (a,)
        case Bin(left=a, right=b):
            return a, b
        case If(cond=c, then=t, orelse=o):
            return c, t, o
        case DecOp(args=args) | Opaque(args=args):
            return args
    return ()


class _Numbers:
    """A number for each expression, the same for two that are written alike, in time linear
    in their size. `==` won't do: `0.0 == -0.0`, and comparing nested expressions level by
    level takes quadratic time."""

    def __init__(self) -> None:
        self.by_id: dict[int, tuple[Expr, int]] = {}  # keeps the expression, so its id stays its
        self.by_text: dict[tuple[Any, ...], int] = {}

    def of(self, e: Expr) -> int:
        if (known := self.by_id.get(id(e))) is not None:
            return known[1]
        inner = _operands(e)
        own = [
            (k, v) for k, v in vars(e).items() if v is not inner and not any(v is x for x in inner)
        ]
        key = (type(e), repr(own), *(self.of(x) for x in inner))
        n = self.by_text.setdefault(key, len(self.by_text))
        self.by_id[id(e)] = e, n
        return n

    def repeated(self, e: If) -> list[Expr]:
        """The largest operands that `e`'s condition computes on every row and that an arm
        of `e` has as well."""
        in_arms: set[int] = set()
        todo: list[Expr] = [e.then, e.orelse]
        while todo:
            x = todo.pop()
            if (n := self.of(x)) not in in_arms:
                in_arms.add(n)
                todo += _operands(x)
        found: dict[int, Expr] = {}
        todo = _computed(e.cond)
        while todo:
            x = todo.pop()
            if isinstance(x, Lit | Field):
                continue
            if (n := self.of(x)) in in_arms:
                found[n] = x
            else:
                todo += _computed(x)
        return list(found.values())


def _decided(c: Expr) -> Expr:
    """The condition `c` with the comparisons of integer constants worked out:
    `x AND TRUE` is `x`, `x AND FALSE` is `FALSE` (also for a NULL `x`), and
    `OR` the other way. Not a `Lit` bool where the data decides."""
    match c:
        case Bin(op="lt" | "eq" as op, left=a, right=b):
            return _bin(op, a, b)
        case Bin(op="and" | "or" as op, left=a, right=b):
            stop = op == "or"
            a, b = _decided(a), _decided(b)
            if any(isinstance(v, Lit) and v.value is stop for v in (a, b)):
                return Lit(stop, "bool")
            for v, w in ((a, b), (b, a)):
                if isinstance(v, Lit) and v.value is (not stop):
                    return w
            return Bin(op, a, b)
        case Un(op="not", arg=a):
            return _not(_decided(a))
    return c


def _nan_ruled_out(op: str, a: Expr, b: Expr) -> bool:
    """Does a constant operand rule out `nan_case` (#257)?"""
    fa, fb = _float_lit(a), _float_lit(b)
    match op:
        case "fadd" | "fsub" | "fdiv":
            return fa is not None or fb is not None
        case "fmul":
            return bool(fa) or bool(fb)
        case "fmod":
            return fa is not None
        case "fpow":
            return (fb is not None and fb.is_integer()) or (fa is not None and fa >= 0)
    return False


_base_name = _plan_read.base_name


#: `Parse.arithmeticFns`.
_ARITHMETIC_FNS = (
    "add", "subtract", "multiply", "divide", "modulus", "power", "negate", "abs",
    "bitwise_not", "shift_left", "shift_right", *BITWISE, *DOUBLE_FNS,
)  # fmt: skip


def _declared_double(fns: dict[int, str], j: Any) -> bool:
    """`Parse.doubleJ`: does the JSON expression `j` declare a double, though
    its parsed expression may not say so, as a typed `NULL` (#205, #341)?"""
    if not isinstance(j, dict):
        return False
    if isinstance(lit := j.get("literal"), dict):
        if "null" in lit:
            return _lean_type_kind(lit["null"]) == "float"
        if any(k in lit for k in ("boolean", "varChar", "precisionTimestamp", "precisionTime")):
            return False
        return _lean_type_kind(lit) == "float"
    if isinstance(c := j.get("cast"), dict):
        return _lean_type_kind(c.get("type")) == "float"
    if isinstance(f := j.get("scalarFunction"), dict):
        out = _lean_type_kind(f.get("outputType"))
        if out != "other":
            return out == "float"
        name = fns.get(f.get("functionReference", 0))
        if name is None or _base_name(name) not in (
            *_ARITHMETIC_FNS, "coalesce", "nullif", "greatest", "least",
            "greatest_skip_null", "least_skip_null", "round", "floor",
            "ceil",
        ):  # fmt: skip
            return False
        args = f.get("arguments")
        return isinstance(args, list) and any(
            isinstance(a, dict) and _declared_double(fns, a.get("value")) for a in args
        )
    if isinstance(i := j.get("ifThen"), dict):
        ifs = i.get("ifs")
        outs = [x.get("then") for x in ifs if isinstance(x, dict)] if isinstance(ifs, list) else []
        if "else" in i:
            outs.append(i["else"])
        return any(_declared_double(fns, o) for o in outs)
    return False


def _type_kinds(ty: Any) -> tuple[LeanKind, Kind | None]:
    """`typeKind`, and the SQL kind of the same type."""
    match _plan_read.type_kind(ty):
        case ("int" | "float" | "date" | "str" | "bool") as k, _:
            return k, k
        # Times are microseconds; a coarser precision is not modelled.
        case ("time" | "instant" | "tod") as k, 6:
            return k, k
        # Nanosecond timestamps (D61): a kind of their own, which the plan
        # carries, compares, orders and takes the MIN and MAX of, and never
        # mixes with microseconds.
        case "time", 9:
            return "timeNs", "timeNs"
        case "decimal", (p, sc):
            d = Dec(p, sc)
            return d, d
        case "list", elem:
            # A list (#94): its elements' kinds.
            lean, sql = _type_kinds(elem)
            return Lst(lean), Lst(sql)
        case "struct", fields:
            return Rec(tuple(_lean_type_kind(f) for f in fields)), None
    return "other", None


def _asked(kind: Kind | None, decimals: bool) -> Kind:
    """What `Dialect.type_name` is asked about a table's column of `kind`: an integer, which
    every dialect has, stands for a type the model doesn't know (a binary column), and for a
    decimal without `decimals` (`Dialect.decimals`). There `type_name` refuses the arithmetic,
    not a type the engine lacks, so the column is still read; the exception goes when the last
    dialect computes decimals."""
    if isinstance(kind, Lst):
        return Lst(_asked(kind.elem, decimals))
    if kind is None or (isinstance(kind, Dec) and not decimals):
        return "int"
    return kind


def _lean_type_kind(ty: Any) -> LeanKind:
    return _type_kinds(ty)[0]


def _holds_nanoseconds(ty: Any) -> bool:
    """Does a value of the Substrait type `ty` hold a timestamp finer than microseconds?"""
    if isinstance(ty, list):
        return any(map(_holds_nanoseconds, ty))
    if not isinstance(ty, dict):
        return False
    match _plan_read.type_kind(ty):
        case (("time" | "instant"), int(precision)) if precision > 6:
            return True
    return any(map(_holds_nanoseconds, ty.values()))


def _schema_types(schema: Any) -> list:
    st = _field(schema, "struct") if isinstance(schema, dict) else None
    types = _field(st, "types") if isinstance(st, dict) else None
    return types if isinstance(types, list) else []


@dataclass
class Const:
    """`Parse.Const`, plus what an integer stands for."""

    tag: Literal["int", "flt", "dec", "str", "bool", "null"]
    value: Any = None
    scale: int = 0
    kind: Kind | None = None
    precision: int = 0
    """A decimal's (`dec`)."""

    def to_float(self) -> float | None:
        match self.tag:
            case "int":
                return float(self.value)
            case "flt":
                return self.value
            case "dec":
                return float(Fraction(self.value, 10**self.scale))
            case "str":
                return _plan_read.parse_double(self.value)
        return None

    def to_int(self) -> int | None:
        match self.tag:
            case "int":
                return self.value
            case "flt":
                if math.isnan(self.value) or math.isinf(self.value):
                    return None
                return _round_half_away(Fraction(self.value))
            case "dec":
                return _round_half_away(Fraction(self.value, 10**self.scale))
            case "str":
                t = self.value.strip()
                return int(t) if re.fullmatch(r"-?\d+", t) else None
        return None


def _round_half_away(x: Fraction) -> int:
    mag = math.floor(abs(x) + Fraction(1, 2))
    return -mag if x < 0 else mag


def _int_bits(ty: dict) -> int:
    for k, b in (("i8", 8), ("i16", 16), ("i32", 32)):
        if k in ty:
            return b
    return 64


_TIMESTAMP = re.compile(r"(\d+)-(\d+)-(\d+)(?: (\d+):(\d+):(\d+)(?:\.(\d*))?)?")


def _parse_date(s: str) -> int | None:
    m = re.fullmatch(r"(\d+)-(\d+)-(\d+)", s)
    if m is None:
        return None
    return _days_from_civil(*map(int, m.groups()))


def _days_from_civil(y: int, m: int, d: int) -> int:
    """`Time.daysFromCivil` (Lean's `/` and `%` on these operands floor)."""
    y = y - 1 if m <= 2 else y
    era = (y if y >= 0 else y - 399) // 400
    yoe = y - era * 400
    mp = (m + 9) % 12
    doy = (153 * mp + 2) // 5 + d - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def _parse_timestamp(s: str) -> int | None:
    m = _TIMESTAMP.fullmatch(s)
    if m is None:
        return None
    y, mo, d, h, mi, sec, frac = m.groups()
    days = _days_from_civil(int(y), int(mo), int(d))
    if h is None:
        return days * 86_400_000_000
    micros = int((frac + "000000")[:6]) if frac else 0
    return ((days * 24 + int(h)) * 60 + int(mi)) * 60_000_000 + int(sec) * 1_000_000 + micros


def _interval_type(ty: Any) -> bool:
    return isinstance(ty, dict) and ("intervalDayToSecond" in ty or "intervalCompound" in ty)


def _cast_const(ty: dict, c: Const) -> Const:
    lean, kind = _type_kinds(ty)
    if c.tag == "null":
        return Const("null", kind=kind)
    match lean:
        case "float":
            f = c.to_float()
            if f is None:
                raise WriterUnsupported(
                    "cannot cast this value to a double",
                    hint=MALFORMED_PLAN,
                )
            return Const("flt", f, kind="float")
        case "int":
            i = c.to_int()
            if i is None:
                raise WriterUnsupported(
                    "cannot cast this value to an integer",
                    hint=MALFORMED_PLAN,
                )
            bits = _int_bits(ty)
            if not -(2 ** (bits - 1)) <= i < 2 ** (bits - 1):
                raise WriterUnsupported(
                    f"cast of {i} to a {bits}-bit integer overflows", hint=RANGE_HINT
                )
            return Const("int", i, kind="int")
        case "time" | "date":
            if c.tag == "str":
                parse = _parse_timestamp if lean == "time" else _parse_date
                v = parse(c.value.strip())
                if v is None:
                    raise WriterUnsupported(
                        f"cannot parse {'timestamp' if lean == 'time' else 'date'} '{c.value}'",
                        hint=MALFORMED_PLAN,
                    )
                return Const("int", v, kind=lean)
            if c.tag == "int":
                return Const("int", c.value, kind=lean)
            raise WriterUnsupported(
                f"cannot cast this value to a {'timestamp' if lean == 'time' else 'date'}",
                hint=MALFORMED_PLAN,
            )
        case "str":
            if c.tag == "str":
                return c
            # `true`/`false` and `YYYY-MM-DD`, as Lean folds them (#346).
            if c.tag == "bool":
                return Const("str", "true" if c.value else "false")
            if c.tag == "int" and c.kind == "date":
                return Const("str", _date_text(c.value))
            if c.tag == "dec":
                return Const("str", _decimal_text(c.value, c.scale))
            raise WriterUnsupported("casts of this value to strings are not supported")
        # An instant literal: the microseconds of a timestamp literal, read at UTC (D53).
        case "instant":
            if c.tag == "int":
                return Const("int", c.value, kind="instant")
            raise WriterUnsupported(
                "a cast of this value to a timestamp with a time zone is not supported "
                + ISSUE_1725
            )
    if isinstance(lean, Dec):
        return _cast_const_decimal(lean, c)
    raise WriterUnsupported(
        "unsupported cast type",
        hint=MALFORMED_PLAN,
    )


def _cast_const_decimal(t: Dec, c: Const) -> Const:
    """`castConst` to `DECIMAL(p, s)`: to a smaller scale rounds half away
    from zero; a double is `round(x · 10ˢ)` computed in doubles."""
    match c.tag:
        case "int":
            m = c.value * 10**t.s
        case "dec":
            m = (
                c.value * 10 ** (t.s - c.scale)
                if c.scale <= t.s
                else _round_half_away(Fraction(c.value, 10 ** (c.scale - t.s)))
            )
        case "flt":
            if not math.isfinite(c.value):
                raise WriterUnsupported("cannot cast NaN or infinity to a decimal", hint=RANGE_HINT)
            m = _round_half_away(Fraction(c.value * 10.0**t.s))
        case _:
            raise WriterUnsupported(
                "cannot cast this value to a decimal",
                hint=MALFORMED_PLAN,
            )
    if abs(m) >= 10**t.p:
        raise WriterUnsupported(f"cast to DECIMAL({t.p}, {t.s}) overflows", hint=RANGE_HINT)
    return Const("dec", m, t.s, t, t.p)


def _interval_micros(d: dict) -> int:
    return _plan_read.interval_micros(d, Unsupported)


def _year_months(ym: dict) -> int:
    return _plan_read.year_months(ym, Unsupported)


#: `Parse.returnsOperandFns`: functions the integer path computes on
#: decimals of one scale, keeping their type.
_DECIMAL_PASS_THROUGH = (
    "coalesce", "greatest", "least", "nullif", "greatest_skip_null", "least_skip_null",
)  # fmt: skip

_COMPARISONS = (
    "equal", "not_equal", "lt", "gt", "lte", "gte", "is_distinct_from", "is_not_distinct_from",
)  # fmt: skip


def _calendar_interval(j: Any) -> bool:
    """`calendarInterval`: an interval literal with days or months."""
    lit = _field(j, "literal")
    if lit is None:
        return False
    if (d := _field(lit, "intervalDayToSecond")) is not None:
        return _int(_field(d, "days") or 0) != 0
    if (ym := _field(lit, "intervalYearToMonth")) is not None:
        return _year_months(ym) != 0
    if (c := _field(lit, "intervalCompound")) is not None:
        ym, ds = _field(c, "intervalYearToMonth"), _field(c, "intervalDayToSecond")
        return (ym is not None and _year_months(ym) != 0) or (
            ds is not None and _int(_field(ds, "days") or 0) != 0
        )
    return False


def _interval_lit(j: Any) -> tuple[int, int] | None:
    """`intervalLit?`: an interval literal as months and microseconds."""
    lit = _field(j, "literal")
    if lit is None:
        return None
    if (d := _field(lit, "intervalDayToSecond")) is not None:
        return 0, _interval_micros(d)
    if (ym := _field(lit, "intervalYearToMonth")) is not None:
        return _year_months(ym), 0
    if (c := _field(lit, "intervalCompound")) is not None:
        ym, ds = _field(c, "intervalYearToMonth"), _field(c, "intervalDayToSecond")
        return (0 if ym is None else _year_months(ym)), (0 if ds is None else _interval_micros(ds))
    return None


def _holds_struct(ty: Any) -> bool:
    """Whether a type is a struct, or a list of them at any depth."""
    match _plan_read.type_kind(ty):
        case "struct", _:
            return True
        case "list", elem:
            return _holds_struct(elem)
    return False


def _const_literal(j: dict) -> Const:
    kind, v = _plan_read.literal(j, Unsupported)
    match kind:
        case "bool" | "str":
            return Const(kind, v, kind=kind)
        case "null":
            if _holds_struct(v):
                raise WriterUnsupported("a NULL of a struct type has no SQL form yet (#94)")
            # Lean writes every NULL whose kind it does not know as an `i64`
            # one, so that type says nothing (an outer join's padding is one).
            k = _type_kinds(v)[1]
            return Const("null", kind=None if k == "int" else k)
        case "float":
            return Const("flt", v, kind="float")
        case "decimal":
            value, p, sc = v
            return Const("dec", value, sc, Dec(p, sc), p)
        case "interval":
            months, micros = v
            if months != 0:
                raise WriterUnsupported(
                    "month and year intervals are only supported added to a date or timestamp"
                )
            return Const("int", micros, kind="interval")
        case "time" | "instant" | "date" | "tod":
            return Const("int", v, kind=kind)
        case "int":
            return Const("int", v[1], kind="int")
    raise WriterUnsupported(
        f"unsupported literal: {_short(j)}",
        hint=MALFORMED_PLAN,
    )


def _trunc(f: float) -> float:
    if math.isnan(f) or math.isinf(f):
        return f
    return math.copysign(float(math.floor(f) if f >= 0 else math.ceil(f)), f)


def _fold_call(name: str, cs: list[Const]) -> Const | None:
    """`foldFn?`: a function the parser evaluates on constants."""
    match name, cs:
        case "negate", [Const(tag="dec") as c]:
            return replace(c, value=-c.value)
        case "negate", [Const(tag="int") as c]:
            return Const("int", -c.value, kind=c.kind)
        case "negate", [c]:
            f = c.to_float()
            # One zero and one NaN: negating either gives itself.
            return None if f is None else Const("flt", -f if f == f and f != 0 else f, kind="float")
        case "trunc", [c]:
            f = c.to_float()
            return None if f is None else Const("flt", _trunc(f), kind="float")
        case "to_seconds", [c]:
            f = c.to_float()
            us = None if f is None else Const("flt", f * 1000000.0).to_int()
            return None if us is None else Const("int", us, kind="interval")
        case (("to_minutes" | "to_hours" | "to_days"), [c]):
            i = c.to_int()
            unit = {"to_minutes": 60_000_000, "to_hours": 3_600_000_000, "to_days": 86_400_000_000}
            return None if i is None else Const("int", i * unit[name], kind="interval")
        case "normalized_interval", [c]:
            return c
    return None


def _list_lit(lit: Any) -> Lit:
    """A list literal (#94): its elements' values as a tuple, of `Lst` kind."""
    if (empty := _field(lit, "emptyList")) is not None:
        return Lit((), Lst(_type_kinds(_field(empty, "type"))[1]))
    vals: list[Any] = []
    ks: list[Kind | None] = []
    for j in _arr(_req(lit, "list"), "values"):
        if _field(j, "list") is not None or _field(j, "emptyList") is not None:
            e = _list_lit(j)
        else:
            c = _const_literal(j)
            if c.tag == "dec":
                raise WriterUnsupported("a list of decimals has no SQL form yet")
            e = _lit(c)
            if not isinstance(e, Lit):
                raise WriterUnsupported("a list element that is not a constant")
        vals.append(e.value)
        ks.append(e.kind)
    known = [(v, k) for v, k in zip(vals, ks, strict=True) if k is not None]
    elem = next((k for v, k in known if not _untyped(v)), known[0][1] if known else None)
    if elem is None:
        # A list of NULLs is of the type its NULLs are written with (`[NULL]` of
        # `unnest(keep_empty=True)`, #1917), though a lone NULL says nothing.
        elem = next(
            (_type_kinds(n)[1] for j in _arr(_req(lit, "list"), "values")
             if (n := _field(j, "null")) is not None),
            None,
        )  # fmt: skip
    return Lit(tuple(vals), Lst(elem))


def _lit(c: Const) -> Expr:
    """`constExpr`."""
    match c.tag:
        case "int":
            return Lit(c.value, c.kind)
        case "flt":
            return Lit(c.value, "float")
        case "str":
            return Lit(c.value, "str")
        case "bool":
            return Lit(c.value, "bool")
        case "null":
            return Lit(None, c.kind)
    if c.tag == "dec":
        return DecOp("lit", (), c.precision, c.scale, c.value)
    raise WriterUnsupported(
        f"unsupported constant {c.tag}",
        hint=MALFORMED_PLAN,
    )


@dataclass
class _Cols:
    lean: list[LeanKind]
    sql: list[Kind | None]


_ASOF_KINDS = frozenset({"int", "float", "date", "time", "instant", "str"})
"""The kinds of an as-of join's `on` columns and keys that a dialect writes as
its engine's own as-of join, beside decimals: the comparisons each engine's
fact probed (`duckdb-asof-join`, `spark-asof-join`; rulings 162 A3 and 424
Q4). A key may be a boolean too."""


def _asof_kind(k: Kind | None, dialect: Dialect, key: bool) -> bool:
    """Does `dialect` compare an as-of join's column of kind `k` with its bare
    operator, on a kind its fact probed (ruling 424 T2)? A double does only
    where NaN orders as the portable profile's (`Dialect.nan_orders`)."""
    if isinstance(k, Dec):
        return True
    if k == "bool":
        return key
    if k == "float":
        return dialect.nan_orders
    return k in _ASOF_KINDS


def _asof_refused(dialect: Dialect, why: str) -> WriterUnsupported:
    """The refusal of an as-of join whose columns a dialect's own as-of join
    is not probed on (ruling 424 Q2)."""
    return WriterUnsupported(
        f"asof_join is not written for {dialect.name}: {why}",
        hint="cast the column to an integer, a double, a decimal, a date, a timestamp or a "
        "string, or run the plan on another engine",
    )


def _conjuncts(e: Expr) -> list[Expr]:
    """The conjuncts of a condition (`Expr.conjuncts`)."""
    match e:
        case Bin(op="and", left=a, right=b):
            return _conjuncts(a) + _conjuncts(b)
    return [e]


def _is_plain(e: Expr) -> bool:
    """`Expr.plain`: columns and constants, joined by `=`, `<`, `IS NULL`, `NOT`, `AND` and
    `OR`; a widening cast of a float stands for its input. It raises on no row
    (`Expr.issues_plain`), whichever columns stand in it."""
    match e:
        case Field() | Lit() | DecOp(op="lit"):
            return True
        case Un(op="not" | "is_null" | "fwiden", arg=a):
            return _is_plain(a)
        case Bin(op="eq" | "lt" | "and" | "or", left=a, right=b):
            return _is_plain(a) and _is_plain(b)
    return False


#: Operations that raise on no value, in the model and in the text written for DuckDB: beside
#: another key, one of them stays a key (ruling 537 R4). `tests/test_plain_operands.py` runs
#: each on its type's extremes. A missing one costs a join a hash key, never a raise.
_NEVER_RAISE = frozenset({"concat", "itof", "itos", "length", "replace", "trim"})


def _never_raises(e: Expr) -> bool:
    """Is `e` plain, or built from plain expressions by `_NEVER_RAISE` and `CASE`?"""
    match e:
        case Un(op=op, arg=a) if op in _NEVER_RAISE:
            return _never_raises(a)
        case Bin(op=op, left=a, right=b) if op in _NEVER_RAISE:
            return _never_raises(a) and _never_raises(b)
        case If(cond=c, then=t, orelse=o):
            return _never_raises(c) and _never_raises(t) and _never_raises(o)
        case Bin(op="eq" | "lt" | "and" | "or", left=a, right=b):
            return _never_raises(a) and _never_raises(b)
        case Un(op="not" | "is_null", arg=a):
            return _never_raises(a)
    return _is_plain(e)


def _across(e: Expr, nl: int) -> Literal["eq", "lt"] | None:
    """How `e` compares a value of one side with a value of the other: an equality, a key
    that an engine hashes, or an order, by which it joins ranges (also under NOT). None for
    any other term. `nl` is the left side's arity."""
    match e:
        case Un(op="not", arg=Bin(op="eq" | "lt") as c):
            return "lt" if _across(c, nl) else None
        case Bin(op="eq" | "lt" as op, left=a, right=b):
            sides = [{j < nl for j in expr_refs(x)} for x in (a, b)]
            return op if sides in ([{True}, {False}], [{False}, {True}]) else None
    return None


type _ColumnId = tuple[int, int]
"""A column of a plan: the `id` of the node that makes it, and its place there."""


@dataclass(frozen=True)
class _Source:
    """What a column of a relation was computed from, in the SELECTs that an engine merges with
    a condition on it: a condition on `s`, where `s` is `w * w`, is one on `w * w`."""

    refs: frozenset[_ColumnId]
    """The columns it reads."""
    two: bool = False
    """Whether an expression of two columns went into it, which may equate them."""
    raises: bool = False
    """Whether an expression that can raise went into it."""


def _source(e: Expr, cols: list[_Source]) -> _Source:
    """The source of the value of `e` over the columns `cols`."""
    read = [cols[i] for i in expr_refs(e) if i < len(cols)]  # `check_refs` refuses the rest
    return _Source(
        frozenset().union(*(c.refs for c in read)),
        len(read) > 1 or any(c.two for c in read),
        not _never_raises(e) or any(c.raises for c in read),
    )


def _sources(r: Rel, memo: dict[int, list[_Source]]) -> list[_Source]:
    """The source of each column of `r`. An aggregate's measure, a window function's value and a
    list's element are columns of their own: no condition on one goes below its node."""
    if id(r) in memo:
        return memo[id(r)]
    ins = [_sources(x, memo) for x in inputs(r)]
    own = [_Source(frozenset({(id(r), i)})) for i in range(arity(r))]
    match r:
        case Read() | Values():
            out = own
        case Project(exprs=es):
            out = [*ins[0], *(_source(e, ins[0]) for e in es)]
        case Emit(mapping=m):
            out = [ins[0][i] if i < len(ins[0]) else own[j] for j, i in enumerate(m)]
        case Cross() | Join():
            out = [*ins[0], *ins[1]]
        case Aggregate(groups=gs):
            out = [*(_source(g, ins[0]) for g in gs), *own[len(gs) :]]
        case Window():
            out = [*ins[0], *own[len(ins[0]) :]]
        case Unnest(col=c):
            out = [*ins[0][:c], own[c], *ins[0][c + 1 :]]
        case UnionAll():
            out = [
                _Source(
                    frozenset().union(*(c.refs for c in arms)),
                    any(c.two for c in arms),
                    any(c.raises for c in arms),
                )
                for arms in zip(*ins, strict=True)
            ]
        case _:
            out = ins[0]
    memo[id(r)] = out
    return out


def _stay(on: Expr, nl: int, cols: list[_Source]) -> set[int]:
    """The conjuncts (by `id`) of a join's condition that are written as they stand; any
    other goes through `Dialect.join_term`. `cols` are the sources of both sides' columns.

    The invariant for an engine that puts one side's column in place of the other's in a
    comparison and evaluates it there (DuckDB): an expression that can raise stands in no
    comparison the engine may combine with another (ruling 537), neither itself nor as a
    column computed below. So the plain terms stay (`_is_plain`), and the keys that raise on
    no value (`_never_raises`). Two exceptions
    keep joins fast, and rest on what the engine's fact (duckdb-exec-filter-pushdown) says it
    copies:

    - an order between the sides (`u.v >= t.i - 10`), by which it joins ranges;
    - the first key that can raise, where no other key stays, so that the join is hashed.
      No other term that stays then reads a column of that key: over an equality of such a
      column (`u.w = u.x`) the engine would copy the key's expression too. Over another
      join's key on that column it doesn't: by probes, not by a known rule (#5525)."""
    terms = _conjuncts(on)
    of = {id(c): _source(c, cols) for c in terms}
    keys = [c for c in terms if _across(c, nl) == "eq"]
    stay = [c for c in terms if _is_plain(c) and not of[id(c)].raises or _across(c, nl) == "lt"]
    stay += [k for k in keys if not _is_plain(k) and not of[id(k)].raises]
    if keys and all(of[id(k)].raises for k in keys):
        key = keys[0]
        stay = [key, *(c for c in stay if not of[id(c)].refs & of[id(key)].refs)]
    return {id(c) for c in stay}


def _stay_in_filter(
    cond: Expr, nl: int, cols: list[_Source], equated: set[_ColumnId], keyed_by_risk: bool
) -> set[int]:
    """`_stay` of a filter, whose terms an engine combines with those of the joins around it.
    Over a cross join, whose left side has `nl` columns, a filter is a join's condition (#5519);
    over anything else `nl` is 0 and no term is a key. A term stays where the plan equates
    none of its columns (`_equated`), so that the engine compares `x + 1 > 5` with a file's
    statistics. Of the others any term that raises on no value stays,
    but one: where a join of the plan has a key that can raise (`_keyed_by_risk`), an equality
    of two columns would carry that key's expression to the other column (#5469)."""
    terms = _conjuncts(cond)
    of = {id(c): _source(c, cols) for c in terms}
    stay = _stay(cond, nl, cols)
    if not any(_across(c, nl) == "eq" and of[id(c)].raises for c in terms if id(c) in stay):
        stay |= {i for i, c in of.items() if not c.raises}
    if keyed_by_risk:
        stay -= {id(c) for c in terms if _links(c, cols) and not _across(c, nl)}
    return stay | {i for i, c in of.items() if not c.refs & equated}


def _equated(r: Rel, memo: dict[int, list[_Source]]) -> set[_ColumnId]:
    """The columns that a condition in `r` may equate with another. Only on those can an engine
    evaluate a condition that wasn't written for them. Each column of a term over two counts,
    also of one that reads a column computed from two."""
    found = set().union(*(_equated(x, memo) for x in inputs(r)))
    match r:
        case Join(on=on) | Semi(on=on) | Filter(cond=on):
            cols = [c for x in inputs(r) for c in _sources(x, memo)]
            found.update(*(t.refs for c in _conjuncts(on) if (t := _source(c, cols)).two))
    return found


def _links(e: Expr, cols: list[_Source]) -> bool:
    """Does `e` equate two columns, or read a column that may?"""
    refs = expr_refs(e)
    return (isinstance(e, Bin) and e.op == "eq" and len(refs) > 1) or any(cols[i].two for i in refs)


def _keyed_by_risk(r: Rel, memo: dict[int, list[_Source]]) -> bool:
    """Does a join in `r`, or a filter over a cross join, keep a key that can raise (`_stay`)?"""
    match r:
        case (Join(left=left, right=right, on=on) | Semi(left=left, right=right, on=on)) | Filter(
            input=Cross(left=left, right=right), cond=on
        ):
            nl, cols = arity(left), [*_sources(left, memo), *_sources(right, memo)]
            stay = _stay(on, nl, cols)
            if any(
                _across(c, nl) == "eq" and _source(c, cols).raises
                for c in _conjuncts(on)
                if id(c) in stay
            ):
                return True
    return any(_keyed_by_risk(x, memo) for x in inputs(r))


def _asof_other(c: Expr, nl: int) -> bool:
    """Is the conjunct `c` of an as-of join's condition neither a key (a left
    column equal to a right one) nor the `on` conjunct (`NOT (left < right)`)?
    `nl` is the left side's arity."""
    match c:
        case Bin(op="eq", left=Field(index=a), right=Field(index=b)):
            return (a < nl) == (b < nl)
        case Un(op="not", arg=Bin(op="lt", left=Field(index=a), right=Field(index=b))):
            return not (a < nl <= b)
    return True


def _asof_numbered(
    r: Rel,
) -> tuple[list[Any], Rel, tuple[int, ...], tuple[SortKey, ...]] | None:
    """A relation that numbers the rows of `L` with `ROW_NUMBER` (partitioned by
    the columns `part` of `L`), under emits and projections: each of its columns
    as `("l", i)` for column `i` of `L`, `"n"` for the number or the number less
    one, `"x"` for anything else; `L`; `part`; and the numbering's sort keys,
    columns of `L`."""
    match r:
        case Window(input=i, part=part, sort=sort, fns=(f,)) if f.fn == "row_number":
            n = arity(i)
            return [*(("l", c) for c in range(n)), "n"], i, part, tuple(sort)
        case Project(input=i, exprs=es):
            found = _asof_numbered(i)
            if found is None:
                return None
            src, left, part, sort = found
            return src + [_asof_tag(e, src) for e in es], left, part, sort
        case Emit(input=i, mapping=m):
            found = _asof_numbered(i)
            if found is None or any(k >= len(found[0]) for k in m):
                return None
            return [found[0][k] for k in m], found[1], found[2], found[3]
    return None


def _asof_tag(e: Expr, tags: list[Any]) -> Any:
    """What a projected expression is: a copy of a column (its tag), the number
    less one (`"n"`), or `"x"`."""
    match e:
        case Field(index=i) if i < len(tags):
            return tags[i]
        case Bin(op="sub", left=Field(index=i), right=Lit(value=1)) if i < len(tags) and tags[
            i
        ] in ("n", "rank"):
            return "n" if tags[i] == "n" else "rank-1"
    return "x"


def _asof_layers(
    r: Rel, join: Join, nl: int, src: list[Any], part: tuple[int, ...], ron: int
) -> tuple[list[Any], SortKey] | None:
    """The layers of an as-of site above its join: the output columns of `r` as
    columns of the join and the ranking's sort key, or None where the layers are
    not the builder's and the
    lift's (`sverify.asof_join`, `sql_lift`): a `ROW_NUMBER` that numbers each
    left row's matches, latest first (partitioned by what identifies the left
    row, sorted by the right `on` descending), a filter that keeps its first, and
    emits and projections of columns around them. Any other filter or window
    changes the rows or their number, and keeps the range join."""
    layers: list[Rel] = []
    node = r
    while node is not join:
        if not isinstance(node, Filter | Project | Window | Emit):
            return None
        layers.append(node)
        node = node.input
    tags: list[Any] = [("c", i) for i in range(arity(join))]
    ranked = kept = False
    rank: SortKey | None = None
    for layer in reversed(layers):
        match layer:
            case Emit(mapping=m):
                if any(k >= len(tags) for k in m):
                    return None
                tags = [tags[k] for k in m]
            case Project(exprs=es):
                tags = tags + [_asof_tag(e, tags) for e in es]
            case Window(part=p, sort=(key,), fns=(f,)) if not ranked and f.fn == "row_number":
                # The left row's identity: the number and what the numbering partitions by.
                ident = {src[t[1]] for t in (tags[c] for c in p) if t[0] == "c" and t[1] < nl}
                want = {"n", *(("l", c) for c in part)}
                if (
                    not key.desc
                    or tags[key.col] != ("c", nl + ron)
                    or not want <= ident
                    or any(tags[c][0] != "c" or tags[c][1] >= nl for c in p)
                ):
                    return None
                ranked = True
                rank = key
                tags = tags + ["rank"]
            case Filter(cond=Bin(op="eq", left=Field(index=i), right=Lit(value=v))) if (
                ranked and not kept and i < len(tags)
            ):
                if (tags[i], v) not in (("rank", 1), ("rank-1", 0)):
                    return None
                kept = True
            case _:
                return None
    if not (ranked and kept) or rank is None or any(not isinstance(t, tuple) for t in tags):
        return None
    return [t[1] if t[0] == "c" else None for t in tags], rank


def _asof_join_below(r: Rel) -> Join | None:
    """The join under the layers of `r`."""
    while not isinstance(r, Join):
        if not isinstance(r, Filter | Project | Window | Emit):
            return None
        r = r.input
    return r


def _closed(e: Any, depth: int = 0) -> bool:
    """Whether the expression `e` of a plan, in the bodies of `depth` lambdas, reads their
    parameters and constants only. What isn't listed here, such as a subquery, may read
    anything."""
    if not isinstance(e, dict) or len(e) != 1:
        return False
    ((key, v),) = e.items()
    match key, v:
        case "literal", _:
            return depth > 0
        case "lambda", {"body": body, **rest}:
            return rest.keys() <= {"parameters"} and _closed(body, depth + 1)
        case "cast", {"input": x}:
            return depth > 0 and _closed(x, depth)
        case "scalarFunction", _:
            args = v.get("arguments") or []
            return depth > 0 and all(
                a.keys() == {"value"} and _closed(a["value"], depth) for a in args
            )
        case "ifThen", {"ifs": ifs, **rest}:
            parts = [x for i in ifs for x in (i.get("if"), i.get("then"))]
            parts += [rest["else"]] if "else" in rest else []
            return depth > 0 and all(_closed(x, depth) for x in parts)
        case "selection", {"directReference": _, "expression": x, **rest}:
            return depth > 0 and not rest and _closed(x, depth)
        case "selection", {"directReference": _, "lambdaParameterReference": p, **rest}:
            return not rest and int(p.get("stepsOut", 0)) < depth
    return False


def _holds_opaque(e: Expr) -> bool:
    match e:
        case Opaque():
            return True
        case Un(arg=a):
            return _holds_opaque(a)
        case Bin(left=a, right=b):
            return _holds_opaque(a) or _holds_opaque(b)
        case If(cond=c, then=t, orelse=o):
            return _holds_opaque(c) or _holds_opaque(t) or _holds_opaque(o)
        case DecOp(args=args):
            return any(map(_holds_opaque, args))
    return False


class _Parser:
    def __init__(self, plan: dict, dialect: Dialect | None = None, *, reads: bool = False):
        self.fns = _plan_read.function_names(plan, Unsupported)
        self.reads = reads
        """The caller writes no SQL (`read_plan`): what has no SQL form is kept."""
        self.dialect = dialect
        """The dialect the plan is written for, which decides the as-of joins."""
        self.sites: dict[int, dict] = {}
        """The as-of join sites by `id` of their JSON node."""
        self.native: dict[int, NativeAsof] = {}
        """The sites written natively, by `id` of their relation."""
        self.shaped: dict[int, dict] = {}
        """Per join (by `id`), the site whose layers the parser read as a
        builder's: the innermost such node above the join."""

    def name(self, anchor: int) -> str:
        if anchor not in self.fns:
            raise WriterUnsupported(
                f"function reference {anchor} is not declared in extensions",
                hint=MALFORMED_PLAN,
            )
        return self.fns[anchor]

    # Constants

    def const(self, j: Any) -> Const | None:
        """`constOf?`."""
        if (lit := _field(j, "literal")) is not None:
            if _field(lit, "list") is not None or _field(lit, "emptyList") is not None:
                return None
            if self.reads and _holds_struct(_field(lit, "null")):
                return Const("null")
            # Months are not microseconds: `temporal_arith` reads these.
            if (iv := _interval_lit(j)) is not None and iv[0] != 0:
                return None
            return _const_literal(lit)
        if (c := _field(j, "cast")) is not None:
            x = self.const(_req(c, "input"))
            if x is None or _keeps_decimal_text(_req(c, "type"), x):
                return None
            return _cast_const(_req(c, "type"), x)
        if (f := _field(j, "scalarFunction")) is not None:
            name = self.fns.get(_nat_d(f, "functionReference"))
            if name is None:
                return None
            args = [self.const(_req(a, "value")) for a in _arr(f, "arguments")]
            if any(a is None for a in args):
                return None
            return _fold_call(_base_name(name), args)  # type: ignore[arg-type]
        return None

    # Expressions

    def no_sql(self, what: str, args: tuple[Expr, ...], kind: LeanKind = "other") -> Opaque:
        """An expression without a SQL form that reads `args`, for `read_plan`; for a
        writer, the refusal `what`."""
        if not self.reads:
            raise Unsupported(what)
        return Opaque(args, kind)

    def segments(self, e: Expr, seg: Any, cols: _Cols) -> Expr:
        """The value a reference takes from `e`, segment by segment: an element of a list, or
        a field of a struct (#94)."""
        while seg is not None:
            if (le := _field(seg, "listElement")) is not None:
                e = Un("list_elem", e, digits=int(_field(le, "offset") or 0))
                seg = _field(le, "child")
                continue
            sf = _field(seg, "structField")
            of = lean_expr_kind(e, cols.lean)
            i = 0 if sf is None else _nat_d(sf, "field")
            known = isinstance(of, Rec) and i < len(of.fields)
            e = self.no_sql(STRUCT_FIELDS, (e,), of.fields[i] if known else "other")
            seg = _field(sf, "child")
        return e

    def higher_order(self, name: str, args: list, cols: _Cols) -> Expr:
        """A list function that takes a lambda. The model's lambdas are closed (#94): the
        body reads its parameter and constants, so the call reads what its lists read."""
        lists: list[Expr] = []
        for a in args if self.reads else ():
            if _field(a, "lambda") is None:
                lists.append(self.expr(a, cols))
            elif not _closed(a):
                raise WriterUnsupported(
                    "a lambda that reads more than its element is not supported"
                )
        kind: LeanKind = "bool" if name in ("any_match", "all_match") else Lst("other")
        if name == "filter" and lists:
            kind = lean_expr_kind(lists[0], cols.lean)
        elif name == "transform" and lists:
            kind = Lst(self.body_kind(args[-1]))
        return self.no_sql("lambdas have no SQL form yet (#348)", tuple(lists), kind)

    def body_kind(self, j: Any) -> LeanKind:
        """The kind of what the lambda `j` gives for an element, which a cast or a sum of it
        asks for (#6738): its body's, with its parameters as the columns."""
        fn = _field(j, "lambda") or {}
        params = [_type_kinds(t) for t in _arr(_field(fn, "parameters") or {}, "types")]
        cols = _Cols([lean for lean, _sql in params], [sql for _lean, sql in params])
        try:
            return lean_expr_kind(self.expr(_req(fn, "body"), cols), cols.lean)
        except Unsupported:  # such as a TRY_CAST to a decimal
            return "other"

    def expr(self, j: Any, cols: _Cols) -> Expr:
        """`parseExpr`."""
        if (c := self.const(j)) is not None:
            return _lit(c)
        lit = _field(j, "literal")
        if lit is not None and (
            _field(lit, "list") is not None or _field(lit, "emptyList") is not None
        ):
            return _list_lit(lit)
        if lit is not None:
            raise WriterUnsupported(
                "month and year intervals are only supported added to a date or timestamp"
            )
        key, v = _oneof(
            "expression", j, ("selection", "scalarFunction", "ifThen", "cast", "singularOrList")
        )
        match key:
            case "selection":
                if _field(v, "outerReference") is not None:
                    raise WriterUnsupported("outer references are not supported")
                ref = _req(v, "directReference")
                if (base := _field(v, "expression")) is not None:
                    return self.segments(self.expr(base, cols), ref, cols)
                sf = _field(ref, "structField")
                if sf is None:
                    raise Unsupported(STRUCT_FIELDS)
                return self.segments(Field(_nat_d(sf, "field")), _field(sf, "child"), cols)
            case "scalarFunction":
                full_name = self.name(_nat_d(v, "functionReference"))
                name = _base_name(full_name)
                # sverify's own remainder of doubles (#256) is `modulus` on doubles.
                fmod_ext = name == "sverify_fmod"
                if fmod_ext:
                    name = full_name = "modulus"
                arg_js = [_req(a, "value") for a in _arr(v, "arguments")]
                if name in ("any_match", "all_match", "transform", "filter"):
                    return self.higher_order(name, arg_js, cols)
                # `array_length(regexp_match(s, p))`: NULL if `p` does not match.
                if name == "array_length" and len(arg_js) == 1:
                    g = _field(arg_js[0], "scalarFunction")
                    inner = None if g is None else self.fns.get(_nat_d(g, "functionReference"))
                    if g is not None and inner is not None and _base_name(inner) == "regexp_match":
                        gargs = [_req(a, "value") for a in _arr(g, "arguments")]
                        if len(gargs) != 2:
                            raise WriterUnsupported("regexp_match with flags is not supported")
                        pat = self.const(gargs[1])
                        if pat is None or pat.tag != "str":
                            raise WriterUnsupported(
                                "regular expressions must be constants",
                                CONSTANT_FIX,
                            )
                        return Un("regex_match", self.expr(gargs[0], cols), param=pat.value)
                out_kind = _lean_type_kind(_field(v, "outputType"))
                parsed: list[Expr] = []
                if name in ("add", "subtract") and len(arg_js) == 2:
                    parsed = [self.expr(arg_js[0], cols)]
                    t = self.temporal_arith(name == "subtract", parsed[0], arg_js, cols, out_kind)
                    if t is not None:
                        return t
                if name in _COMPARISONS and any(_calendar_interval(a) for a in arg_js):
                    raise Unsupported(
                        f"{name} with an interval of days or months is not modelled yet "
                        "(their length varies, #342); write it in hours or seconds"
                    )
                # Each operand is parsed once, or a sum takes twice as long per term (#6901).
                parsed += [self.expr(a, cols) for a in arg_js[len(parsed) :]]
                if name == "date_diff" and any(
                    _arg_kind(cols.lean, a, e) != "date"
                    for a, e in zip(arg_js, parsed, strict=True)
                ):
                    raise WriterUnsupported(
                        "date_diff takes two dates",
                        hint=MALFORMED_PLAN,
                    )
                if name == "date_bin":
                    if len(arg_js) != 3:
                        raise WriterUnsupported(
                            "date_bin takes an interval, a timestamp and an origin",
                            hint=MALFORMED_PLAN,
                        )
                    iv = _interval_lit(arg_js[0])
                    origin = self.const(arg_js[2])
                    if iv is None or iv[0] != 0 or iv[1] <= 0:
                        raise WriterUnsupported(
                            "date_bin needs a constant interval of days or less",
                            CONSTANT_FIX,
                        )
                    if origin is None or origin.tag != "int":
                        raise WriterUnsupported(
                            "date_bin needs a constant origin",
                            CONSTANT_FIX,
                        )
                    if _arg_kind(cols.lean, arg_js[1], parsed[1]) != "time":
                        raise WriterUnsupported("date_bin is only supported on timestamps")
                    return Un("bucket", parsed[1], digits=iv[1], origin=origin.value)
                if name in ("strftime", "to_char", "date_format"):
                    first = parsed[0] if parsed else Lit(None, None)
                    if lean_expr_kind(first, cols.lean) != "time":
                        raise WriterUnsupported(f"{name} is only supported on timestamps")
                if name in ("date_part", "datepart", "date_trunc", "datetrunc"):
                    second = parsed[1] if len(parsed) > 1 else Lit(None, None)
                    k = _arg_kind(cols.lean, arg_js[1], second) if len(arg_js) > 1 else "other"
                    if k == "tod":
                        call = _call(name, parsed)
                        clock = ("hour", "minute", "second", "millisecond", "microsecond")
                        if isinstance(call, Un) and call.op == "date_part" and call.param in clock:
                            return call
                        if isinstance(call, Un) and call.op == "date_trunc" and call.param in clock:
                            return replace(call, op="time_trunc")
                        raise WriterUnsupported(
                            f"{name} of a time of day is only supported for its clock"
                        )
                    if k == "date":
                        # The same function of a DATE (days).
                        call = _call(name, parsed)
                        if isinstance(call, Un) and call.op == "date_part":
                            return replace(call, op="day_part")
                        if isinstance(call, Un) and call.op == "date_trunc":
                            if call.param not in ("day", "week", "month", "quarter", "year"):
                                raise WriterUnsupported(
                                    f"date_trunc of a date to a {call.param} is not supported"
                                )
                            return replace(call, op="day_trunc")
                        return call
                    if k != "time":
                        raise WriterUnsupported(f"{name} is only supported on timestamps and dates")

                def keep_int(k: int) -> bool:
                    # `ROUND(x, d)`: the digits stay an integer.
                    return name == "round" and k == 1

                out_ty = _field(v, "outputType")
                # Decimals (#27): `Parse.decimalCall`.
                if (null := self.decimal_null(name, parsed, out_ty, cols)) is not None:
                    return null
                overflow = _option(v, "overflow", "ERROR")
                if any(isinstance(lean_expr_kind(e, cols.lean), Dec) for e in parsed):
                    if overflow in ("SILENT", "SATURATE"):
                        raise WriterUnsupported(
                            f"{name}: overflow {overflow} is only modelled for integers"
                        )
                    if any(
                        _arg_kind(cols.lean, a, e) == "float"
                        for a, e in zip(arg_js, parsed, strict=True)
                    ):
                        raise Unsupported(
                            f"{name} of a DECIMAL and a double is not supported; cast one of them"
                        )
                    if name == "modulus" and (
                        _option(v, "division_type", "TRUNCATE") != "TRUNCATE"
                        or _div_by_zero_mode(v) != "ERROR"
                    ):
                        # `DecOp("mod")` is the truncated remainder and a zero divisor is an error.
                        raise WriterUnsupported(
                            "modulus of a DECIMAL with division_type FLOOR or "
                            "on_division_by_zero NULL is not supported in SQL"
                        )
                    dec = self.decimal_call(name, parsed, _field(v, "outputType"), cols)
                    if dec is not None:
                        return dec
                # A decimal result of non-decimal arguments is not modelled.
                if isinstance(out_ty, dict) and "decimal" in out_ty:
                    raise WriterUnsupported(f"{name}: decimal results are not supported")
                out = _lean_type_kind(out_ty)
                floats = (
                    "add", "subtract", "multiply", "divide", "modulus", "negate", "abs", "power",
                    "floor", "ceil", "round", *DOUBLE_FNS,
                )  # fmt: skip
                # A `NULL` of a double says so only by its declared kind (`doubleJ`).
                has_float = any(
                    lean_expr_kind(e, cols.lean) == "float" or _declared_double(self.fns, a)
                    for a, e in zip(arg_js, parsed, strict=True)
                )
                float_call = name in floats and (out == "float" or has_float or name in DOUBLE_FNS)
                if fmod_ext and not float_call:
                    raise WriterUnsupported(
                        "sverify_fmod takes doubles",
                        hint=MALFORMED_PLAN,
                    )
                if name in (*BITWISE, "bitwise_not", "shift_left", "shift_right") and has_float:
                    raise WriterUnsupported(f"{name} is only supported on integers")
                # An integer constant next to a double, or in a double
                # function, stands for that double.
                if has_float or float_call:
                    parsed = [
                        e if keep_int(k) else self._as_double(a, e)
                        for k, (a, e) in enumerate(zip(arg_js, parsed, strict=True))
                    ]
                # Substrait's typed `greatest`/`least` are NULL if any argument is.
                if name in ("greatest", "least") and ":" in full_name:
                    out_e = _call(name, parsed)
                    for a in reversed(parsed):
                        out_e = If(Un("is_null", a), Lit(None, None), out_e)
                    return out_e
                if float_call and overflow in ("SILENT", "SATURATE"):
                    raise WriterUnsupported(
                        f"{name}: overflow {overflow} is only modelled for integers"
                    )
                if float_call:
                    # Integer arguments of a double function are converted.
                    parsed = [
                        Un("itof", e)
                        if lean_expr_kind(e, cols.lean) == "int"
                        and not keep_int(k)
                        and not isinstance(e, Lit)
                        and not _declared_double(self.fns, arg_js[k])
                        else e
                        for k, e in enumerate(parsed)
                    ]
                    mode = _div_by_zero_mode(v)
                    if name == "divide" and len(parsed) == 2 and mode == "IEEE":
                        # IEEE division (`BinFn.fdivIeee`, D39).
                        return Bin("fdivIeee", parsed[0], parsed[1])
                    if (
                        name == "modulus"
                        and len(parsed) == 2
                        and _option(v, "division_type", "TRUNCATE") == "FLOOR"
                    ):
                        # Polars's `%` of doubles (`Expr.floorFmodOf`).
                        return _div_by_zero(mode, True, functools.partial(_floor, "fmod"), *parsed)
                    if name in ("divide", "modulus") and len(parsed) == 2 and mode != "ERROR":
                        op: Literal["fdiv", "fmod"] = "fdiv" if name == "divide" else "fmod"
                        return _div_by_zero(mode, True, lambda a, b: Bin(op, a, b), *parsed)
                    if (
                        name == "round"
                        and _option(v, "rounding", "TIE_AWAY_FROM_ZERO") == "TIE_TO_EVEN"
                    ):
                        # D55: half to even, at zero digits only (`Parse`'s `round` arm).
                        match parsed:
                            case [a] | [a, Lit(value=0, kind="int")]:
                                return Un("froundEven", a)
                        raise Unsupported(
                            "round: rounding TIE_TO_EVEN is only modelled at zero digits; "
                            "round to 0 digits and scale, or use TIE_AWAY_FROM_ZERO"
                        )
                    return _float_call(name, parsed)
                mode = _div_by_zero_mode(v)
                if name in ("divide", "modulus") and len(parsed) == 2:
                    # `division_type` = `FLOOR` (Polars's `//` and `%`), in the
                    # reference's truncating operations (`Parse.divisionTypeMode`).
                    floor = _option(v, "division_type", "TRUNCATE") == "FLOOR"
                    div = _int_div(name == "divide", floor)
                    return _div_by_zero(mode, False, div, *parsed)
                out_e = _call(name, parsed)
                # `overflow` = SILENT or SATURATE (`UnFn.fit`, #241): the exact
                # result, wrapped around or clamped at the width. The width is
                # the call's output type (Lean: its arguments', `argBits`).
                if overflow in ("SILENT", "SATURATE"):
                    exact = (isinstance(out_e, Bin) and out_e.op in ("add", "sub", "mul")) or (
                        isinstance(out_e, Un) and out_e.op == "neg"
                    )
                    if not exact or lean_expr_kind(out_e, cols.lean) != "int":
                        raise WriterUnsupported(
                            f"{name}: overflow {overflow} is only modelled for integers"
                        )
                    bits = _int_bits(out_ty) if isinstance(out_ty, dict) else 64
                    return Un("fit", out_e, digits=bits, param=overflow)
                if isinstance(out_e, Bin) and out_e.op == "substr":
                    # A negative start wraps from the end unless the plan says
                    # otherwise (`Text.substrWrap`, #209).
                    start = _option(v, "negative_start", "WRAP_FROM_END")
                    if start not in ("WRAP_FROM_END", "LEFT_OF_BEGINNING"):
                        raise WriterUnsupported(f"substring with negative_start = {start}")
                    if start == "LEFT_OF_BEGINNING":
                        out_e = replace(out_e, param=start)
                return out_e
            case "ifThen":
                # A `CASE` without `ELSE` is `ELSE NULL`.
                orelse = _field(v, "else")
                acc = Lit(None, None) if orelse is None else self.expr(orelse, cols)
                for clause in reversed(_arr(v, "ifs")):
                    cond = self.expr(_req(clause, "if"), cols)
                    then = self.expr(_req(clause, "then"), cols)
                    taken = then if isinstance(cond, Lit) and cond.value is True else acc
                    # An integer constant keeps its type without the other arm.
                    if isinstance(cond, Lit) and _int_lit(taken) is not None:
                        acc = taken
                    else:
                        acc = If(cond, then, acc)
                return acc
            case "cast":
                inp = _req(v, "input")
                target = _lean_type_kind(_req(v, "type"))
                # `CAST(d + INTERVAL '1' DAY AS DATE)`: the date arithmetic itself.
                f = _field(inp, "scalarFunction")
                retype = target == "date" and f is not None
                if retype and _lean_type_kind(_field(f, "outputType")) == "time":
                    inp = {"scalarFunction": {**f, "outputType": {"date": {}}}}
                e = self.expr(inp, cols)
                k = lean_expr_kind(e, cols.lean)
                # `TRY_CAST` (#58): NULL where the cast fails.
                or_null = _field(v, "failureBehavior") == "FAILURE_BEHAVIOR_RETURN_NULL"
                # Decimals (#27): rescaled, rounding half away from zero to a
                # smaller scale; to an integer truncates toward zero.
                if isinstance(target, Dec):
                    if or_null:
                        raise WriterUnsupported("TRY_CAST to DECIMAL is not supported yet")
                    if k in ("int", "float") or isinstance(k, Dec):
                        return DecOp("cast", (e,), target.p, target.s)
                    raise WriterUnsupported(
                        f"unsupported cast from {k} to DECIMAL({target.p}, {target.s})"
                    )
                if isinstance(k, Dec):
                    if target == "int":
                        bits = _int_bits(_req(v, "type"))
                        # A `DECIMAL(p, s)` with `p - s ≤ 18` integer digits fits a `BIGINT`.
                        t = Un("dtrunc", e)
                        if bits == 64 and k.p - k.s <= 18:
                            return t
                        if or_null:
                            raise WriterUnsupported(
                                "TRY_CAST of a DECIMAL to an integer is not supported yet"
                            )
                        return Un("narrow", t, digits=bits)
                    if target == "float":
                        return Un("dtof", e)
                    if target == "str":
                        return Un("dtext", e, digits=k.p, param=str(k.s))
                    raise WriterUnsupported(f"unsupported cast from DECIMAL to {target}")
                if k == "time" and _interval_type(_req(v, "type")):
                    return e
                if target == "float" and k == "int":
                    return Un("itof", e)
                # Fails on NaN, ±inf and out-of-range values.
                if target == "int" and k == "float":
                    return Un("ftoi_or_null" if or_null else "ftoi", e)
                if target == "str" and k == "int":
                    return Un("itos", e)
                if target == "date" and k == "time":
                    return Un("to_date", e)
                if target == "tod" and k == "time":
                    return Un("time_of_day", e)
                # The conversion at UTC (D53): the same microseconds, the other kind.
                # Written out, so no comparison mixes the two kinds, which DuckDB
                # decides in its session's TimeZone (duckdb-coerce-date-timestamptz).
                if target == "instant" and k == "time":
                    return Un("to_instant", e)
                if target == "time" and k == "instant":
                    return Un("to_naive", e)
                # Microseconds since 1970-01-01 (arrow's cast of an integer).
                if target == "time" and k == "int":
                    return Un("as_time", e)
                # A DATE's midnight (#807), a timestamp's microseconds (#809).
                if target == "time" and k == "date":
                    return Un("date_time", e)
                if target == "int" and k == "time" and _int_bits(_req(v, "type")) == 64:
                    return Un("epoch_us", e)
                # Fails where the value does not fit (`UnFn.narrow`).
                if target == "int" and k == "int":
                    bits = _int_bits(_req(v, "type"))
                    if bits == 64:
                        return e
                    return Un("narrow_or_null" if or_null else "narrow", e, digits=bits)
                # A FLOAT column cast to DOUBLE: written, or the engine computes in
                # single precision (#5538). A literal has no narrower type.
                if target == "float" and k == "float":
                    return e if isinstance(e, Lit) else Un("fwiden", e)
                if target == k and target != "other":
                    return e
                raise WriterUnsupported(f"unsupported cast from {k} to {target}")
            case "singularOrList":
                value = self.expr(_req(v, "value"), cols)
                is_float = lean_expr_kind(value, cols.lean) == "float"
                opts = [
                    self._as_double(o, self.expr(o, cols)) if is_float else self.expr(o, cols)
                    for o in _arr(v, "options")
                ]
                if not opts:
                    return Lit(False, "bool")
                acc: Expr = Bin("eq", value, opts[0])
                for o in opts[1:]:
                    acc = Bin("or", acc, Bin("eq", value, o))
                return acc
        raise WriterUnsupported(
            f"unsupported expression: {key}",
            hint=MALFORMED_PLAN,
        )

    def temporal_arith(
        self, sub: bool, a: Expr, arg_js: list, cols: _Cols, out: LeanKind
    ) -> Expr | None:
        """`temporalArith`: `x ± interval` of a DATE, or of a timestamp and an
        interval with months, where `a` is the first operand, parsed."""
        aj, bj = arg_js
        ka = _arg_kind(cols.lean, aj, a)
        if ka == "tod":
            # Lean's `timeOfDay (a + c)`, `c` brought into one day.
            iv = _interval_lit(bj)
            if iv is None:
                raise WriterUnsupported(
                    "a time of day plus an interval is only supported for constant intervals",
                    CONSTANT_FIX,
                )
            if iv[0] != 0:
                raise WriterUnsupported("a time of day plus months or years is not supported")
            return Un("time_add", a, digits=(-iv[1] if sub else iv[1]) % 86_400_000_000)
        if ka not in ("date", "time"):
            return None
        if ka == "date" and out == "time":
            raise WriterUnsupported("a date plus an interval typed as a timestamp is not supported")
        iv = _interval_lit(bj)
        if ka == "time" and (iv is None or iv[0] == 0):
            return None
        b = Lit(iv[1], "interval") if iv is not None else self.expr(bj, cols)
        if ka == "date" and _arg_kind(cols.lean, bj, b) == "date":
            raise Unsupported(
                "date - date is not modelled yet (an interval of days, #342); use date_diff"
            )
        if iv is not None:
            months = -iv[0] if sub else iv[0]
            rest: Expr | None = None if iv[1] == 0 else Lit(iv[1], "interval")
        else:
            months, rest = 0, b
        if ka == "time":
            x = Un("add_months", a, digits=months, param="time")
            return x if rest is None else Bin("sub" if sub else "add", x, rest)
        x = a if months == 0 else Un("add_months", a, digits=months, param="date")
        if rest is None:
            return x
        match rest:
            case Lit(value=int(us)):
                if us % US_PER_DAY:
                    raise WriterUnsupported("a date plus a part of a day is not supported")
                days: Expr = Lit(us // US_PER_DAY, "int")
            case Bin(op="mul", left=n, right=Lit(value=int(us))) if not isinstance(us, bool):
                if us % US_PER_DAY or us == 0:
                    raise WriterUnsupported("a date plus a part of a day is not supported")
                if lean_expr_kind(n, cols.lean) != "int" and _reads_field(n):
                    raise WriterUnsupported(
                        "a date plus an interval is only supported with an integer count of days"
                    )
                n = replace(n, kind="int") if isinstance(n, Lit) else n
                days = n if us == US_PER_DAY else Bin("mul", n, Lit(us // US_PER_DAY, "int"))
            case _:
                raise WriterUnsupported(
                    "a date plus an interval is only supported for constants, or a count of days",
                    CONSTANT_FIX,
                )
        if sub:
            days = Lit(-days.value, "int") if isinstance(days, Lit) else Un("neg", days)
        return Bin("date_add", x, days)

    def _as_double(self, j: Any, e: Expr) -> Expr:
        c = self.const(j)
        if c is not None and c.tag == "int":
            return Lit(float(c.value), "float")
        return e

    # Windows

    def column(self, j: Any, cols: _Cols, what: str) -> int:
        e = self.expr(j, cols)
        if not isinstance(e, Field):
            raise WriterUnsupported(f"window {what} must be columns")
        return e.index

    def sort_key(self, s: dict, cols: _Cols) -> SortKey:
        col = self.column(_req(s, "expr"), cols, "sort keys")
        d = _field(s, "direction")
        dirs = {
            "SORT_DIRECTION_ASC_NULLS_FIRST": (False, True),
            "SORT_DIRECTION_ASC_NULLS_LAST": (False, False),
            "SORT_DIRECTION_DESC_NULLS_FIRST": (True, True),
            "SORT_DIRECTION_DESC_NULLS_LAST": (True, False),
        }
        d = d or "SORT_DIRECTION_UNSPECIFIED"
        if d in ("SORT_DIRECTION_UNSPECIFIED", "SORT_DIRECTION_CLUSTERED"):
            # `stated_plan` (`Rel.writeSorts`) states every placement first.
            raise unstated_sort("SQL", d)
        if d not in dirs:
            raise WriterUnsupported(
                f"unsupported sort direction: {d}",
                hint=MALFORMED_PLAN,
            )
        return SortKey(col, *dirs[d])

    def window(self, w: dict, cols: _Cols) -> tuple[tuple[int, ...], tuple[SortKey, ...], WinFn]:
        name = _base_name(self.name(_nat_d(w, "functionReference")))
        part = tuple(self.column(p, cols, "partitions") for p in _arr(w, "partitions"))
        sort = tuple(self.sort_key(s, cols) for s in _arr(w, "sorts"))
        args = [_req(a, "value") for a in _arr(w, "arguments")]
        match name:
            case "row_number":
                if args:
                    raise WriterUnsupported(
                        "row_number takes no arguments",
                        hint=MALFORMED_PLAN,
                    )
                return part, sort, WinFn("row_number")
            case "lag" | "lead":
                if not args:
                    raise WriterUnsupported(f"{name} needs a column")
                c = self.column(args[0], cols, "function arguments")
                offset = 1
                if len(args) > 1:
                    k = self.const(args[1])
                    if k is None or k.tag != "int":
                        raise WriterUnsupported(
                            f"{name} offsets must be integer constants", CONSTANT_FIX
                        )
                    if k.value < 0:
                        raise WriterUnsupported(f"negative {name} offset")
                    offset = k.value
                default = Lit(None, None)
                if len(args) > 2:
                    d = self.const(args[2])
                    if d is None:
                        raise WriterUnsupported(f"{name} defaults must be constants", CONSTANT_FIX)
                    if d.tag == "int" and _get(cols.lean, c) == "float":
                        default = Lit(float(d.value), "float")
                    else:
                        lit = _lit(d)
                        if not isinstance(lit, Lit):
                            raise Unsupported(
                                f"{name} defaults of decimals are not supported yet (#27)"
                            )
                        default = lit
                return part, sort, WinFn(name, c, offset, default)
            case "rank" | "dense_rank" | "percent_rank" | "cume_dist":
                if args:
                    raise WriterUnsupported(
                        f"{name} takes no arguments",
                        hint=MALFORMED_PLAN,
                    )
                return part, sort, WinFn(name)
            case "ntile":
                return part, sort, WinFn("ntile", offset=self.positive(args, 0, name))
            case "first_value" | "last_value" | "nth_value":
                if len(args) != (2 if name == "nth_value" else 1):
                    raise WriterUnsupported(
                        f"{name} takes a column",
                        hint=MALFORMED_PLAN,
                    )
                c = self.column(args[0], cols, "function arguments")
                n = self.positive(args, 1, name) if name == "nth_value" else 0
                return part, sort, WinFn(name, c, n, frame=self.frame(w, cols, sort))
            case (
                "count"
                | "sum"
                | "avg"
                | "min"
                | "max"
                | "variance"
                | "std_dev"
                | "first"
                | "last"
                | "string_agg"
            ):
                # The window's sort keys order the frame, not the aggregate;
                # `first`/`last` take the frame's first (last) non-NULL value
                # in that order (#811).
                keys = ("functionReference", "arguments", "outputType", "options")
                m = self.measure({"measure": {k: w[k] for k in keys if k in w}}, cols)
                if m.distinct:
                    raise WriterUnsupported("DISTINCT window aggregates are not supported")
                if m.fn == "davg":
                    raise Unsupported(
                        "avg of DECIMAL over a window is written as SUM and COUNT (#27)"
                    )
                if not _issue_free(m.arg) and not _holds_opaque(m.arg):
                    raise Unsupported(
                        "window aggregates of expressions are not supported; use a column"
                    )
                # `null_handling: IGNORE_NULLS` is the checker's `NOT arg IS NULL` filter, the
                # one a window measure carries (`Parse.parseWindow`, ruling 353).
                match _option(w, "null_handling", "ACCEPT_NULLS"):
                    case "IGNORE_NULLS":
                        m = replace(m, filter=_skip_nulls(m.arg))
                    case "ACCEPT_NULLS":
                        pass
                    case other:
                        raise WriterUnsupported(
                            f"{name}: null_handling {other} is not supported",
                            hint=MALFORMED_PLAN,
                        )
                return part, sort, WinFn("agg", measure=m, frame=self.frame(w, cols, sort))
        raise WriterUnsupported(
            f"unsupported window function: {name}",
            hint=MALFORMED_PLAN,
        )

    def positive(self, args: list, i: int, name: str) -> int:
        k = self.const(args[i]) if i < len(args) else None
        if k is None or k.tag != "int" or k.value <= 0:
            raise WriterUnsupported(f"{name} needs a positive constant", CONSTANT_FIX)
        return k.value

    def frame(self, w: dict, cols: _Cols, sort: tuple[SortKey, ...]) -> Frame:
        """`parseFrame`."""
        bt = _field(w, "boundsType")
        if bt == "BOUNDS_TYPE_ROWS":
            rng = False
        elif bt in (None, "BOUNDS_TYPE_RANGE", "BOUNDS_TYPE_UNSPECIFIED"):
            rng = True
        else:
            raise WriterUnsupported(f"unsupported window bounds type: {bt}")

        def bound(b: Any) -> tuple[str, int]:
            if b is None:
                return ("unbounded", 0)
            key, v = _oneof("frame bound", b, ("unbounded", "currentRow", "preceding", "following"))
            if key == "unbounded":
                return ("unbounded", 0)
            if key == "currentRow":
                return ("preceding", 0)
            k = _int(_field(v, "offset") or 0)
            if k < 0:
                raise WriterUnsupported("negative frame offsets are not supported")
            return (key, k)

        lo, hi = bound(_field(w, "lowerBound")), bound(_field(w, "upperBound"))
        if rng and any(b[0] != "unbounded" and b[1] != 0 for b in (lo, hi)):
            if len(sort) != 1:
                raise WriterUnsupported("RANGE frames with offsets need exactly one sort key")
            if _get(cols.lean, sort[0].col) not in ("int", "time", "instant", "date"):
                raise WriterUnsupported(
                    "RANGE frames with offsets need an integer, timestamp or date sort key"
                )
        return Frame(rng, lo, hi)

    def window_project(self, inp: Rel, cols: _Cols, es: list) -> Rel:
        """`parseWindowProject`."""
        n = len(cols.lean)
        parsed: list[tuple[str, Any]] = []
        for e in es:
            w = _field(e, "windowFunction")
            parsed.append(
                ("w", self.window(w, cols)) if w is not None else ("e", self.expr(e, cols))
            )
        groups: list[tuple[tuple[int, ...], tuple[SortKey, ...], list[WinFn]]] = []
        for tag, p in parsed:
            if tag != "w":
                continue
            part, sort, f = p
            for g in groups:
                if g[0] == part and g[1] == sort:
                    g[2].append(f)
                    break
            else:
                groups.append((part, sort, [f]))
        windowed = inp
        for part, sort, fs in groups:
            windowed = Window(windowed, part, sort, tuple(fs))
        width = sum(len(g[2]) for g in groups)

        def column(part: tuple, sort: tuple, f: WinFn, seen: int) -> int:
            off = n
            for p, s, fs in groups:
                if p == part and s == sort:
                    idxs = [i for i, g in enumerate(fs) if g == f]
                    return off + (idxs[seen] if seen < len(idxs) else 0)
                off += len(fs)
            return off

        scalars = [p for tag, p in parsed if tag == "e"]
        mapping: list[int] = []
        seen: list[Any] = []
        j = 0
        for tag, p in parsed:
            if tag == "w":
                part, sort, f = p
                mapping.append(column(part, sort, f, seen.count(p)))
                seen.append(p)
            else:
                mapping.append(n + width + j)
                j += 1
        full = list(range(n)) + mapping
        if not scalars and full == list(range(n + width)):
            return windowed
        core = windowed if not scalars else Project(windowed, tuple(scalars))
        return Emit(core, tuple(full))

    # Relations

    def read(self, r: dict) -> Rel:
        schema = _req(r, "baseSchema")
        st = _field(schema, "struct")
        arity = len(_arr(st, "types")) if st is not None else len(_arr(schema, "names"))
        types = _schema_types(schema)
        # A struct compares as DuckDB's own equality and order
        # (duckdb-struct-equality), which no profile states yet.
        if not self.reads and any(map(_plan_read.nested_names, types)):  # also in a list (#6515)
            raise Unsupported("struct columns have no SQL form yet (#94)")
        sql_kinds = tuple(_type_kinds(t)[1] for t in types) + (None,) * (arity - len(types))
        lean = [_lean_type_kind(t) for t in types]
        key, v = _oneof("read type", r, ("namedTable", "virtualTable"))
        base: Rel
        if key == "namedTable":
            base = Read(
                tuple(_arr(v, "names")),
                tuple(_plan_read.column_names(schema)),
                sql_kinds,
                tuple(lean),
                nanoseconds=_holds_nanoseconds(types),
            )
        else:
            if _field(v, "expressions") is not None:
                rows = tuple(
                    tuple(self.expr(e, _Cols([], [])) for e in _arr(row, "fields"))
                    for row in _arr(v, "expressions")
                )
            else:
                rows = tuple(
                    tuple(_lit(_const_literal(e)) for e in _arr(row, "fields"))
                    for row in _arr(v, "values")
                )
            base = Values(arity, rows, _values_kinds(rows, sql_kinds), tuple(lean))
        cond = _field(r, "filter")
        if cond is not None:
            base = Filter(base, self.expr(cond, _Cols(lean, kinds(base))))
        mask = _field(r, "projection")
        if mask is not None:
            items = _arr(_req(mask, "select"), "structItems")
            if any(_field(i, "child") is not None for i in items):
                raise WriterUnsupported("nested projection masks are not supported")
            base = Emit(base, tuple(_nat_d(i, "field") for i in items))
        return base

    def cols(self, r: Rel) -> _Cols:
        return _Cols(lean_kinds(r), kinds(r))

    def rel(self, j: dict) -> Rel:
        """`parseRel`."""
        out = self._rel(j)
        site = self.sites.get(id(j))
        # The innermost node above a join whose layers are a builder's is the
        # as-of join; a node above it holds what the plan does with its rows.
        shape = None if site is None else self.asof_shape(out, site)
        if site is not None and shape is not None and id(shape.join) not in self.shaped:
            self.shaped[id(shape.join)] = site
            if self.dialect is not None and (nat := self.native_asof(shape, site)) is not None:
                self.native[id(out)] = nat
        return out

    def asof_shape(self, r: Rel, site: dict) -> _AsofShape | None:
        """The site `r` read as a builder's as-of join (`sverify.asof_join`,
        the lift of `ASOF JOIN`), or None where its layers are not one's: a
        further filter or window, or a ranking that keeps more than the latest
        row. Such a plan is the user's own range join and runs as one (ruling
        424 Q2). The checker recognised the site (`Rel.asofSite_sound`,
        `AsofSite.written`); what is checked here is that this parse of it has
        the same columns, and what its layers keep."""
        join = _asof_join_below(r)
        numbered = None if join is None else _asof_numbered(join.left)
        if join is None or numbered is None or (join.type == "left") != bool(site.get("outer")):
            return None
        src, left, part, numbering = numbered
        nl, nr = len(src), arity(join.right)
        col = lambda i: src[i][1] if src[i][0] == "l" else None  # noqa: E731
        try:
            keys = tuple((col(a), b) for a, b in site["keys"])
            lon, ron = col(site["lon"]), site["ron"]
        except (KeyError, TypeError, IndexError):
            return None
        layers = _asof_layers(r, join, nl, src, part, site["ron"])
        pairs = [*keys, (lon, ron)]
        trace, rank = layers if layers is not None else ([], None)
        if (
            rank is None
            or len(trace) != arity(r)
            or any(a is None or not 0 <= b < nr for a, b in pairs)
        ):
            return None
        out: list[tuple[bool, int]] = []
        for k in trace:
            if k is None:
                return None
            if k < nl:
                c = col(k)
                if c is None:
                    return None
                out.append((True, c))
            else:
                out.append((False, k - nl))
        rest = [c for c in _conjuncts(join.on) if _asof_other(c, nl)]
        bound = None
        if site.get("tolerance"):
            # `NOT (right on < e)`, `e` over the left columns (`Expr.asofBound`).
            match rest:
                case [Un(op="not", arg=Bin(op="lt", left=Field(index=i), right=e))] if (
                    i == nl + ron and all(j < nl and col(j) is not None for j in expr_refs(e))
                ):
                    e = _map_fields(e, lambda j: src[j][1])
                    bound = Un("not", Bin("lt", Field(arity(left) + ron), e))
                case _:
                    return None
        elif rest:
            return None
        order = (SortKey(ron, rank.desc, rank.nulls_first), *numbering)
        return _AsofShape(join, left, keys, lon, ron, tuple(out), bound, order)  # type: ignore[arg-type]

    def native_asof(self, shape: _AsofShape, site: dict) -> NativeAsof | None:
        """A builder's as-of join as the dialect's own (#3824; rulings 162 and
        424): the dialect compares the keys and the `on` columns with its
        bare operators, on kinds its as-of fact probed (`_asof_kind`).

        No engine's as-of join takes a tolerance (`shape.bound`). A dialect
        whose engine runs the plan's range join without comparing most pairs
        (`Dialect.asof_range`) keeps the plan as it is stated: None. Any
        other writes the engine's join and checks the tolerance on the pair
        it matched (`NativeAsof.bound`), the form `AsofSite.tolerated` states
        and `Rel.tolerateSites_refines` proves (#3833). It does so where the
        checker reads the site as the builder's ranking with the bound and the
        `on` column numbers of one kind (`ranked`, `tolerance_kinded`), in a
        plan whose every measure an order allows (`closed`, #4265), and
        only for a plan in which the checker finds no runtime error
        (`Dialect.issue_free`, or a run without checks, `Dialect.guards` off),
        so that nothing in that form can raise (ruling 424, amendments E, G
        and H).

        Raises:
            WriterUnsupported: The dialect does not write the join as its own
                as-of join. Sverify runs no as-of join it built as a pairwise
                join (ruling 424 Q2).
        """
        d = self.dialect
        assert d is not None
        if not d.native_asof:
            raise d.not_written("an as-of join (`sverify.asof_join`, `ASOF JOIN`)")
        if shape.bound is not None and d.asof_range:
            return None
        join, left = shape.join, shape.left
        lk, rk = kinds(left), kinds(join.right)
        if shape.bound is not None:
            if d.guards and not d.issue_free:
                raise d.to_duckdb(
                    f"the {d.name} writer writes an as-of join with a tolerance only for "
                    "a plan in which the checker finds no runtime error, until it knows "
                    "per join that the tolerance needs no check",
                    ISSUE_3833,
                    "state a `requires` that bounds the `on` column, so that "
                    "`on - tolerance` cannot overflow, and any other the report asks for",
                )
            if not (site.get("ranked") and site.get("tolerance_kinded")):
                raise _asof_refused(
                    d,
                    "its tolerance is written natively only for `sverify.asof_join`'s ranking "
                    "with the bound and the `on` column numbers of one kind",
                )
            if not site.get("closed"):
                raise WriterUnsupported(
                    f"asof_join is not written for {d.name}: its tolerance is written natively "
                    "only in a plan whose every aggregate an order of its rows decides, which a "
                    "quantile is not (#4265)",
                    hint="run the plan on DuckDB, or compute the quantile from the joined rows "
                    "in a separate plan",
                )
        for k, (a, b) in enumerate([*shape.keys, (shape.lon, shape.ron)]):
            key = k < len(shape.keys)
            if lk[a] != rk[b] or not _asof_kind(lk[a], d, key):
                what = "a key" if key else "the `on` column"
                kind = (
                    f"of kind {lk[a]}"
                    if lk[a] == rk[b]
                    else f"of kind {lk[a]} on the left and {rk[b]} on the right"
                )
                raise _asof_refused(
                    d, f"{what} is {kind}, which {d.name}'s as-of join is not probed on"
                )
        return NativeAsof(
            left,
            join.right,
            shape.keys,
            shape.lon,
            shape.ron,
            join.type == "left",
            shape.out,
            json.dumps(site.get("json_path") or []),
            shape.bound,
            shape.order,
        )

    def _rel(self, j: dict) -> Rel:
        kind, r = _oneof(
            "relation",
            j,
            ("read", "filter", "project", "cross", "join", "fetch", "set", "sort", "aggregate",
             "extensionSingle"),
        )  # fmt: skip
        core: Rel
        match kind:
            case "extensionSingle":
                # sverify's unnest (`docs/nested-values.md`, #94).
                detail = _req(r, "detail")
                if detail.get("@type") != "type.googleapis.com/sverify.Unnest":
                    raise WriterUnsupported(
                        f"unsupported extension relation {detail.get('@type')}",
                        hint=MALFORMED_PLAN,
                    )
                if detail.get("keepEmpty"):
                    raise WriterUnsupported("unnest keeping empty lists is not supported")
                inp = self.rel(_req(r, "input"))
                col = _nat_d(detail, "column")
                if col >= arity(inp) or not isinstance(lean_kinds(inp)[col], Lst):
                    raise Unsupported("unnest needs a list column")
                core = Unnest(inp, col)
            case "read":
                core = self.read(r)
            case "filter":
                inp = self.rel(_req(r, "input"))
                cols = self.cols(inp)
                # `x IN (subquery)` conjuncts become semi joins; the rest stays a filter.
                base: Rel = inp
                rest: list[Expr] = []
                for c in self.conjuncts(_req(r, "condition")):
                    sub = _field(c, "subquery")
                    ip = _field(sub, "inPredicate") if sub is not None else None
                    if ip is None:
                        rest.append(self.expr(c, cols))
                        continue
                    needles = _arr(ip, "needles")
                    if len(needles) != 1:
                        raise WriterUnsupported("IN with several needles is not supported")
                    needle = self.expr(needles[0], cols)
                    hay = self.rel(_req(ip, "haystack"))
                    if len(lean_kinds(hay)) != 1:
                        raise WriterUnsupported("IN subquery must return one column")
                    base = Semi(base, hay, False, Bin("eq", needle, Field(len(cols.lean))))
                if not rest:
                    core = base
                else:
                    cond = rest[0]
                    for e in rest[1:]:
                        cond = Bin("and", cond, e)
                    core = Filter(base, cond)
            case "project":
                inp = self.rel(_req(r, "input"))
                cols = self.cols(inp)
                ejs = _arr(r, "expressions")
                if any(_field(e, "windowFunction") is not None for e in ejs):
                    core = self.window_project(inp, cols, ejs)
                else:
                    es = tuple(self.expr(e, cols) for e in ejs)
                    core = Project(inp, es) if es else inp
            case "cross":
                core = Cross(self.rel(_req(r, "left")), self.rel(_req(r, "right")))
            case "join":
                t = _field(r, "type")
                if _field(r, "postJoinFilter") is not None:
                    raise WriterUnsupported("JoinRel.postJoinFilter is not supported")
                left, right = self.rel(_req(r, "left")), self.rel(_req(r, "right"))
                lc, rc = self.cols(left), self.cols(right)
                n, m = len(lc.lean), len(rc.lean)
                cols = _Cols(lc.lean + rc.lean, lc.sql + rc.sql)
                e = _field(r, "expression")
                on = Lit(True, "bool") if e is None else self.expr(e, cols)
                # The condition with the sides swapped, and `b`'s columns then
                # `a`'s put back in order.
                swapped = _map_fields(on, lambda i: m + i if i < n else i - n)
                back = tuple([m + i for i in range(n)] + list(range(m)))
                match t:
                    case "JOIN_TYPE_INNER":
                        core = Join(left, right, "inner", on)
                    case "JOIN_TYPE_LEFT":
                        core = Join(left, right, "left", on)
                    case "JOIN_TYPE_RIGHT":
                        core = Emit(Join(right, left, "left", swapped), back)
                    case "JOIN_TYPE_LEFT_SEMI":
                        core = Semi(left, right, False, on)
                    case "JOIN_TYPE_LEFT_ANTI":
                        core = Semi(left, right, True, on)
                    case "JOIN_TYPE_RIGHT_SEMI":
                        core = Semi(right, left, False, swapped)
                    case "JOIN_TYPE_RIGHT_ANTI":
                        core = Semi(right, left, True, swapped)
                    case "JOIN_TYPE_OUTER":
                        # The left join, plus the right rows nothing matches, padded.
                        pad = Project(Semi(right, left, True, swapped), (Lit(None, None),) * n)
                        core = UnionAll((Join(left, right, "left", on), Emit(pad, back)))
                    case _:
                        raise WriterUnsupported(
                            f"unsupported join type: {'unspecified' if t is None else t}",
                            hint=MALFORMED_PLAN,
                        )
            case "fetch":
                offset = self.fetch_int(r, "offset")
                if offset is not None and offset < 0:
                    raise WriterUnsupported(
                        "negative FetchRel offset",
                        hint=MALFORMED_PLAN,
                    )
                count = self.fetch_int(r, "count")
                core = Fetch(
                    self.rel(_req(r, "input")),
                    offset or 0,
                    None if count is None or count < 0 else count,
                )
            case "sort":
                inp = self.rel(_req(r, "input"))
                cols = self.cols(inp)
                core = OrderBy(inp, tuple(self.sort_key(k, cols) for k in _arr(r, "sorts")))
            case "aggregate":
                core = self.aggregate(r)
            case _:
                _arr(r, "inputs")  # an array, or the writer's own error
                inputs = [self.rel(i) for i in _plan_read.union_inputs(r)]
                if not inputs:
                    raise WriterUnsupported(
                        "SetRel without inputs",
                        hint=MALFORMED_PLAN,
                    )
                core = inputs[0] if len(inputs) == 1 else UnionAll(tuple(inputs))
                op = _field(r, "op")
                if op == "SET_OP_UNION_DISTINCT":
                    core = Distinct(core)
                elif op != "SET_OP_UNION_ALL":
                    raise WriterUnsupported(
                        f"unsupported set operation: {'unspecified' if op is None else op}",
                        hint=MALFORMED_PLAN,
                    )
        common = _field(r, "common")
        emit = _field(common, "emit") if common is not None else None
        if emit is not None:
            m = [_nat(i) for i in _arr(emit, "outputMapping")]
            if isinstance(core, Emit):
                return Emit(
                    core.input, tuple(core.mapping[i] if i < len(core.mapping) else 0 for i in m)
                )
            return Emit(core, tuple(m))
        return core

    def aggregate(self, r: dict) -> Rel:
        """`AggregateRel`, as `parseRel` reads it: `DISTINCT` when there are no
        measures and the groups are columns, else `Rel.aggregate`."""
        inp = self.rel(_req(r, "input"))
        cols = self.cols(inp)
        measures = _arr(r, "measures")
        groupings = _arr(r, "groupings")
        groups: list[Expr] | None
        if not groupings:
            groups = []
        elif len(groupings) > 1:
            raise WriterUnsupported("grouping sets are not supported")
        else:
            g = groupings[0]
            refs, exprs = _field(g, "expressionReferences"), _field(g, "groupingExpressions")
            if refs is None and exprs is None:
                # DataFusion writes `DISTINCT` as one empty grouping (which its
                # own consumer rejects); without measures it can only mean all columns.
                groups = None if not measures else []
            else:
                top = _arr(r, "groupingExpressions")
                if refs is not None:
                    js = []
                    for k in _arr(g, "expressionReferences"):
                        k = _nat(k)
                        if k >= len(top):
                            raise WriterUnsupported(
                                f"grouping expression {k} does not exist",
                                hint=MALFORMED_PLAN,
                            )
                        js.append(top[k])
                else:
                    js = _arr(g, "groupingExpressions")
                groups = [self.expr(e, cols) for e in js]
        if groups is None:
            return Distinct(inp)
        if not measures:
            if not groups:
                raise WriterUnsupported("an aggregate without groupings needs measures")
            if all(isinstance(e, Field) for e in groups):
                keys = tuple(e.index for e in groups if isinstance(e, Field))
                if keys == tuple(range(len(cols.lean))):
                    return Distinct(inp)
                return Distinct(Emit(inp, keys))
        return Aggregate(inp, tuple(groups), tuple(self.measure(m, cols) for m in measures))

    def decimal_null(self, name: str, args: list[Expr], out_ty: Any, cols: _Cols) -> Lit | None:
        """The NULL that DECIMAL arithmetic on a NULL literal gives, typed as the
        call declares it, or None where the literal decides nothing: another
        operand may raise, by its own expression or in the cast to the sum's
        scale that `decimalCall` checks past 38 digits (D56). A NULL literal has
        no kind in `Expr.kind`, so `decimal_call` cannot type it."""
        nulls = [e for e in args if isinstance(e, Lit) and e.value is None]
        # A zero divisor beside a NULL dividend is `decimal_call`'s to check.
        strict = name in ("add", "subtract", "multiply", "negate", "abs")
        if not strict and not (name == "modulus" and len(nulls) == len(args)):
            return None
        if not nulls or not all(isinstance(e, (Lit, Field)) for e in args):
            return None
        out = _lean_type_kind(out_ty) if len(args) > 1 else nulls[0].kind
        if not isinstance(out, Dec):
            return None
        if name in ("add", "subtract"):
            for e in args:
                k = lean_expr_kind(e, cols.lean)
                p, sc = (k.p, k.s) if isinstance(k, Dec) else (19, 0)
                if e not in nulls and p + out.s - sc > 38:
                    return None
        return Lit(None, out)

    def decimal_call(self, name: str, args: list[Expr], out_ty: Any, cols: _Cols) -> Expr | None:
        """`decimalCall`: a call with a `DECIMAL` argument (#27), or None where
        the integer path computes it (one scale, `COALESCE` and friends)."""
        tys: list[tuple[int, int]] = []
        for e in args:
            k = lean_expr_kind(e, cols.lean)
            if isinstance(e, Lit) and e.value is None:
                tys.append((1, 0))
            elif k == "int" and isinstance(e, Lit) and isinstance(e.value, int):
                # D79: an integer literal at its own digits.
                tys.append((len(str(abs(e.value))), 0))
            elif isinstance(k, Dec):
                tys.append((k.p, k.s))
            elif k == "int":
                tys.append((19, 0))
            else:
                raise WriterUnsupported(f"{name} of a DECIMAL and a non-number is not supported")
        declared = _lean_type_kind(out_ty)
        dp = declared.p if isinstance(declared, Dec) else None

        def check_scale(sc: int) -> None:
            # A plan that declares a smaller scale rounds, which is not modelled.
            if isinstance(declared, Dec) and declared.s != sc:
                raise WriterUnsupported(
                    f"{name}: a DECIMAL result of scale {declared.s} where the exact one has {sc} "
                    "is not supported"
                )

        one_scale = len({sc for _, sc in tys}) <= 1
        match name, args, tys:
            case (("add" | "subtract"), [a, b], [(p1, s1), (p2, s2)]):
                sc = max(s1, s2)
                check_scale(sc)
                p = dp if dp is not None else _decimals.add((p1, s1), (p2, s2))[0]
                return DecOp("add" if name == "add" else "sub", (a, b), p, sc)
            case "multiply", [a, b], [(p1, s1), (p2, s2)]:
                sc = s1 + s2
                if sc > 38:
                    raise WriterUnsupported(
                        "a DECIMAL product with more than 38 decimal places is not supported"
                    )
                check_scale(sc)
                p = dp if dp is not None else _decimals.mul((p1, s1), (p2, s2))[0]
                return DecOp("mul", (a, b), p, sc)
            case "modulus", [a, b], [d1, d2]:
                if (t := _decimals.mod_digits(d1, d2)) is None:
                    raise WriterUnsupported(DECIMAL_MOD_38)
                check_scale(t[1])
                return DecOp("mod", (a, b), dp if dp is not None else t[0], t[1])
            case (("negate" | "subtract"), [a], [(p, sc)]):
                return DecOp("neg", (a,), p, sc)
            case "abs", [a], [(p, sc)]:
                return DecOp("abs", (a,), p, sc)
            case "sverify_decimal_div", [a, b], [(_, s1), (_, 0)]:
                # sverify's own: a decimal by an integer at the declared scale,
                # rounded half away from zero (a decimal AVG over a window).
                if not isinstance(declared, Dec) or declared.s < s1:
                    raise WriterUnsupported(
                        "sverify_decimal_div needs a DECIMAL type of a larger scale"
                    )
                return DecOp("div", (a, b), declared.p, declared.s)
            case "sverify_decimal_avg", _, _:
                raise WriterUnsupported(
                    "this SQL writer has no form of sverify_decimal_avg, the divided AVG of a "
                    "decimal that the checker writes for an engine whose manifest selects "
                    "decimal_avg_divided_first"
                )
            case _, [a, b], _ if name in _COMPARISONS:
                # SQL compares decimals of any scales, and with integers, exactly.
                return _call(name, [a, b])
        if name in ("is_null", "is_not_null"):
            # `decimalScaleFree`: the scale does not matter.
            return None
        if name in _DECIMAL_PASS_THROUGH and one_scale:
            return None
        raise Unsupported(f"{name} of DECIMAL is not supported yet (#27)")

    def measure(self, mj: dict, cols: _Cols) -> Measure:
        """`parseMeasure`. `AVG` of integers averages their conversions to
        double; `COUNT(*)` may come with no argument."""
        m = _req(mj, "measure")
        name = _base_name(self.name(_nat_d(m, "functionReference")))
        if _arr(m, "sorts") and name not in ("first", "last", "string_agg", "array_agg", "mode"):
            raise WriterUnsupported(f"ordered aggregates are not supported: {name}")
        sort = tuple(self.sort_key(k, cols) for k in _arr(m, "sorts"))
        if name == "mode" and not sort:
            raise WriterUnsupported(f"{name} without ORDER BY is not supported")
        inv = _field(m, "invocation")
        if inv not in (None, "AGGREGATION_INVOCATION_ALL", "AGGREGATION_INVOCATION_UNSPECIFIED",
                       "AGGREGATION_INVOCATION_DISTINCT"):  # fmt: skip
            raise WriterUnsupported(
                f"unsupported aggregate invocation: {inv}",
                hint=MALFORMED_PLAN,
            )
        f = _field(mj, "filter")
        cond = None if f is None else self.expr(f, cols)
        args = [_req(a, "value") for a in _arr(m, "arguments")]
        sep = ""
        if len(args) == 1:
            arg = self.expr(args[0], cols)
        elif len(args) == 2 and name in ("covar_samp", "covar_pop", "corr"):
            # Two doubles, integers converted (`Parse.parseMeasure`, #54).
            x, y = (
                Un("itof", e)
                if lean_expr_kind(e, cols.lean) == "int" and not _declared_double(self.fns, a)
                else e
                for e, a in ((self.expr(a, cols), a) for a in args)
            )
            arg = Bin("pair", x, y)
        elif len(args) == 2 and name == "string_agg":
            # A constant separator (`Parse.parseMeasure`, #55).
            arg, s = (self.expr(a, cols) for a in args)
            if not (isinstance(s, Lit) and isinstance(s.value, str)):
                raise WriterUnsupported(
                    "string_agg needs a constant separator",
                    CONSTANT_FIX,
                )
            sep = s.value
        elif len(args) == 2 and name in ("quantile_cont", "quantile_disc", "arg_min", "arg_max"):
            arg = self.expr(args[0], cols)
        elif not args and name == "count":
            arg = Lit(1, "int")
        elif not args:
            raise WriterUnsupported(f"{name} needs an argument")
        else:
            raise WriterUnsupported(
                f"{name} takes one argument",
                hint=MALFORMED_PLAN,
            )
        # A quantile's fraction (`Parse.parseMeasure`, #53): a constant decimal
        # in [0, 1]; `median` is the 0.5 quantile.
        q = (0, 0)
        if name == "median":
            q = (5, 1)
        elif name in ("quantile_cont", "quantile_disc"):
            c = self.const(args[1]) if len(args) == 2 else None
            if c is not None and c.tag == "dec":
                q = (c.value, c.scale)
            elif c is not None and c.tag == "int" and c.value in (0, 1):
                q = (c.value, 0)
            else:
                raise WriterUnsupported(f"{name} needs a constant decimal fraction", CONSTANT_FIX)
            if not 0 <= q[0] <= 10 ** q[1]:
                raise WriterUnsupported(f"{name} needs a fraction between 0 and 1")
        # `arg_min(x, y)` is `first(x ORDER BY y)` over the rows where `y` is
        # not NULL (#53).
        if name in ("arg_min", "arg_max"):
            if len(args) != 2:
                raise WriterUnsupported(
                    f"{name} takes a value and a column to order by",
                    hint=MALFORMED_PLAN,
                )
            by = self.expr(args[1], cols)
            if not isinstance(by, Field):
                raise WriterUnsupported(f"{name} orders by a column only")
            if inv == "AGGREGATION_INVOCATION_DISTINCT":
                raise WriterUnsupported(f"{name}(DISTINCT …) is not supported")
            sort = (SortKey(by.index, name == "arg_max", False),)
            keep = Un("not", Un("is_null", by))
            cond = keep if cond is None else Bin("and", cond, keep)
        # A `NULL` of a double says so only by its declared kind (#205, #341).
        value_args = args[:1] if len(args) == 2 and name != "count" else args
        k = (
            "float"
            if any(_declared_double(self.fns, a) for a in value_args)
            else lean_expr_kind(arg, cols.lean)
        )
        # `AVG` of integers follows the declared output type (#209): a
        # double, or an integer (`AggFn.iavg`).
        decimal = isinstance(k, Dec)
        int_out = name == "avg" and k == "int" and _lean_type_kind(m.get("outputType")) == "int"
        if (
            name == "avg"
            and not decimal
            and not int_out
            and "outputType" in m
            and _lean_type_kind(m["outputType"]) != "float"
        ):
            raise WriterUnsupported("avg with a non-double result is not supported")
        fn: MeasureFn
        match name, k:
            case "count", _:
                fn = "count"
            case "sum", Dec():
                fn = "dsum"
            case "avg", Dec():
                if k.s > 34:
                    raise WriterUnsupported(
                        "avg of a DECIMAL with more than 34 decimal places is not supported"
                    )
                fn = "davg"
            case (("min" | "max"), Dec()):
                fn = name
            case "sum", "int":
                fn = "sum"
            case "sum", "float":
                fn = "fsum"
            case "avg", "int" if int_out:
                fn = "iavg"
            case "avg", "int":
                fn, arg = "avg", Un("itof", arg)
            case "avg", "float":
                fn = "avg"
            case (("bit_and" | "bit_or" | "bit_xor"), "int"):
                fn = name
            case (("first" | "last" | "covar_samp" | "covar_pop" | "corr"), _):
                fn = name
            case "string_agg", "str":
                fn = name
            # Exact quantiles and the mode (#53): `quantile_cont` of doubles, or
            # of integers converted to doubles.
            case (("median" | "quantile_cont"), ("int" | "float")):
                fn = "quantile_cont"
                if k == "int":
                    arg = Un("itof", arg)
            case (("median" | "quantile_cont"), _):
                raise WriterUnsupported(f"{name} of a value that is not a number is not supported")
            case (
                ("quantile_disc" | "mode"),
                (Dec() | "int" | "float" | "str" | "bool" | "time" | "date"),
            ):
                fn = name
            case (("quantile_disc" | "mode"), _):
                raise WriterUnsupported(f"{name} of this type is not supported")
            case (("arg_min" | "arg_max"), _):
                fn = "first"
            # NULLs are skipped (`Measure.inputs`), in the measure's order (#94).
            case "array_agg", _:
                fn = "collect"
            case (("variance" | "std_dev"), ("float" | "int")):
                pop = _option(m, "distribution", "SAMPLE") == "POPULATION"
                if name == "variance":
                    fn = "var_pop" if pop else "var_samp"
                else:
                    fn = "std_pop" if pop else "std_samp"
                if k == "int":
                    arg = Un("itof", arg)
            case (
                ("min" | "max"),
                ("int" | "float" | "str" | "bool" | "time" | "timeNs" | "instant" | "date"),
            ):
                fn = name
            case (("min" | "max" | "sum" | "avg"), _):
                raise WriterUnsupported(f"{name} of this type is not supported")
            # A black box (#325): NULLs skipped, its row's `empty` without values.
            case _ if name in black_box.AGGREGATES:
                fn = "black_box"
            case _:
                raise WriterUnsupported(
                    f"unsupported aggregate function: {name}",
                    hint=MALFORMED_PLAN,
                )
        bbox = name if fn == "black_box" else ""
        return Measure(fn, arg, inv == "AGGREGATION_INVOCATION_DISTINCT", cond, sort, sep, bbox, q)

    def conjuncts(self, j: Any) -> list[Any]:
        """The conjuncts of a condition, splitting top-level `and` calls."""
        f = _field(j, "scalarFunction")
        if f is not None:
            name = self.fns.get(_nat_d(f, "functionReference"))
            if name is not None and _base_name(name) == "and":
                return [c for a in _arr(f, "arguments") for c in self.conjuncts(_req(a, "value"))]
        return [j]

    def fetch_int(self, r: dict, key: str) -> int | None:
        e = _field(r, key + "Expr")
        if e is not None:
            c = self.const(e)
            if c is not None and c.tag == "int":
                return c.value
            if c is not None and c.tag == "null":
                return None
            raise WriterUnsupported(f"FetchRel.{key}Expr must be an integer constant", CONSTANT_FIX)
        v = _field(r, key)
        return None if v is None else _int(v)


def _values_kinds(rows: tuple, schema: tuple[Kind | None, ...]) -> tuple[Kind | None, ...]:
    """Column kinds of a virtual table: what its constants are, else what its
    `baseSchema` says (Lean ignores both, and writes placeholder `i64` types)."""
    out = []
    for j, k in enumerate(schema):
        # NULLs say nothing: Lean writes every one as an `i64` NULL.
        values = [row[j] for row in rows if j < len(row)]
        nonnull = [e for e in values if not (isinstance(e, Lit) and e.value is None)]
        seen = {expr_kind(e, []) for e in nonnull} - {None}
        if len(seen) > 1:
            raise WriterUnsupported(
                f"virtual table column {j} mixes {sorted(seen)}",  # type: ignore[type-var]
                hint=MALFORMED_PLAN,
            )
        out.append(seen.pop() if seen else k)
    return tuple(out)


def _map_fields(e: Expr, f: Callable[[int], int]) -> Expr:
    match e:
        case Lit():
            return e
        case Field(index=i):
            return Field(f(i))
        case Un(arg=a):
            return replace(e, arg=_map_fields(a, f))
        case Bin(left=a, right=b):
            return replace(e, left=_map_fields(a, f), right=_map_fields(b, f))
        case If(cond=c, then=t, orelse=o):
            return If(_map_fields(c, f), _map_fields(t, f), _map_fields(o, f))
        case DecOp(args=args) | Opaque(args=args):
            return replace(e, args=tuple(_map_fields(a, f) for a in args))


US_PER_DAY = _plan_read.US_PER_DAY


def _reads_field(e: Expr) -> bool:
    match e:
        case Field():
            return True
        case Un(arg=a):
            return _reads_field(a)
        case Bin(left=a, right=b):
            return _reads_field(a) or _reads_field(b)
        case If(cond=c, then=t, orelse=o):
            return _reads_field(c) or _reads_field(t) or _reads_field(o)
        case DecOp(args=args) | Opaque(args=args):
            return any(_reads_field(a) for a in args)
    return False


def _arg_kind(cols: list[LeanKind], j: Any, e: Expr) -> LeanKind:
    """`argKind`: a literal's kind is its type's (a date literal is a date)."""
    if _reads_field(e):
        return lean_expr_kind(e, cols)
    lit = _field(j, "literal")
    if lit is not None:
        if _field(lit, "date") is not None:
            return "date"
        if _field(lit, "precisionTimestamp") is not None or _field(lit, "timestamp") is not None:
            return "time"
        if _field(lit, "precisionTime") is not None or _field(lit, "time") is not None:
            return "tod"
    # A constant cast (`DATE '2024-01-31'` is a cast of a string).
    if (c := _field(j, "cast")) is not None:
        k = _lean_type_kind(_field(c, "type"))
        if k in ("date", "time"):
            return k
        return "other"
    # A constant computed from literals has the kind of its operation.
    return "other" if isinstance(e, Lit) else lean_expr_kind(e, cols)


#: Each area module (`strings`, `temporal`, `nested`) registers its `mkCall`
#: cases here: the expression, or None where the function is not the area's.
CALLS: list[Callable[[str, list[Expr]], Expr | None]] = []
#: … and its cases of `_Writer.expr`: the SQL, or None where the expression is
#: not the area's.
EXPRS: list[
    Callable[[_Writer, Expr, Callable[[int], str], list[Kind | None], Kind | None], str | None]
] = []


def register(
    call: Callable[[str, list[Expr]], Expr | None],
    expr: Callable[
        [_Writer, Expr, Callable[[int], str], list[Kind | None], Kind | None], str | None
    ],
    un_kinds: dict[str, FixedKind],
    bin_kinds: dict[str, FixedKind],
) -> None:
    """Add an area's `mkCall` cases, writer cases and the kinds of its
    operations (`UN_KINDS`, `BIN_KINDS`); each operation has one kind."""
    tables = ((UN_KINDS, un_kinds), (BIN_KINDS, bin_kinds))
    for table, kinds_ in tables:  # all checked first: a refusal adds nothing
        if dup := table.keys() & kinds_.keys():
            raise ValueError(f"kinds registered twice: {sorted(dup)}")
    for table, kinds_ in tables:
        table.update(kinds_)
    CALLS.append(call)
    EXPRS.append(expr)


def table_call(name: str, args: list[Expr], double: bool) -> Expr | None:
    """`mkCall` of a function of the function table (`sverify._functions`)
    whose operation takes its arguments as they are: of doubles (`mkFloatCall`)
    or of anything else."""
    f = _functions.BY_NAME.get(name)
    if f is None or not (f.op and f.call) or len(args) != len(f.args):
        return None
    if (f.args[:1] == ("float",)) != double:
        return None
    param = f.name if f.param else ""
    if f.un:
        return Un(f.op, args[0], param=param)  # type: ignore[arg-type]
    return Bin(f.op, args[0], args[1], param=param)  # type: ignore[arg-type]


def _call(name: str, args: list[Expr]) -> Expr:
    """`mkCall`: the core functions here, then each area's (`CALLS`)."""
    match name, args:
        case "not", [a]:
            return Un("not", a)
        case "is_null", [a]:
            return Un("is_null", a)
        case "is_not_null", [a]:
            return Un("not", Un("is_null", a))
        case (("negate" | "subtract"), [a]):
            return Un("neg", a)
        case "add", [a, b]:
            return _bin("add", a, b)
        case "subtract", [a, b]:
            return _bin("sub", a, b)
        case "multiply", [a, b]:
            return _bin("mul", a, b)
        case "equal", [a, b]:
            return _bin("eq", a, b)
        case "not_equal", [a, b]:
            return _not(_bin("eq", a, b))
        case "sverify_raise", [a, Lit(value=str(msg))]:
            # `UnFn.raise`: a guard of the lift's (`make_date`, #809).
            return Un("raise", a, param=msg)
        case "lt", [a, b]:
            return _bin("lt", a, b)
        case "gt", [a, b]:
            return _bin("lt", b, a)
        case "lte", [a, b]:
            return _not(_bin("lt", b, a))
        case "gte", [a, b]:
            return _not(_bin("lt", a, b))
        case "normalized_interval", [a]:
            return a
        case "sverify_approx", [a, Lit()]:
            # `UnFn.approx k` (D52): a source mark for the checker, the identity
            # for an engine, which computes the plan's value inside the band.
            return a
        case (("is_nan" | "isnan"), [a]):
            return Bin("eq", a, Lit(math.nan, "float"))
        case (("and" | "or"), [a, *rest]):
            for b in rest:
                a = Bin(name, a, b)  # type: ignore[arg-type]
            return a
        case "coalesce", [a, *rest]:
            return _coalesce(a, rest)
        case "nullif", [a, b]:
            return If(Bin("eq", a, b), Lit(None, None), a)
        # `BinFn.greatest`/`least`: one operation per pair, not the conditional
        # it equals, which copies its first argument (#340).
        case (("greatest" | "greatest_skip_null"), [a, *rest]):
            for b in rest:
                a = Bin("greatest", a, b)
            return a
        case (("least" | "least_skip_null"), [a, *rest]):
            for b in rest:
                a = Bin("least", a, b)
            return a
        case "abs", [a]:
            return If(Bin("lt", a, Lit(0, "int")), Un("neg", a), a)
        # Integer division and remainder truncate; doubles go to `_float_call`.
        case "divide", [a, b]:
            return Bin("idiv", a, b)
        case "modulus", [a, b]:
            return Bin("imod", a, b)
        case "power", [a, b]:
            return Bin("ipow", a, b)
        # Bitwise operations (`core/Sverify/Core/Numeric.lean`); `NOT x` is `x XOR -1`.
        case "bitwise_not", [a]:
            return Bin("bit", a, Lit(-1, "int"), param="bitwise_xor")
        case "shift_left", [a, b]:
            return Bin("bit", a, b, param="bitwise_shift_left")
        case "shift_right", [a, b]:
            return Bin("bit", a, b, param="bitwise_shift_right")
    if (out := table_call(name, args, double=False)) is not None:
        return out
    for call in CALLS:
        if (out := call(name, args)) is not None:
            return out
    raise WriterUnsupported(
        f"unsupported function {name}/{len(args)}",
        hint=MALFORMED_PLAN,
    )


def parse_format(fmt: str) -> list[str] | None:
    """`Time.parseFormat`: text characters and `%` directives (`%Y`, …)."""
    out, i = [], 0
    while i < len(fmt):
        if fmt[i] != "%":
            out.append(fmt[i])
            i += 1
        elif i + 1 < len(fmt) and fmt[i + 1] in "YmdHMSjFT%":
            out.append(fmt[i : i + 2])
            i += 2
        else:
            return None
    return out


def _coalesce(a: Expr, rest: list[Expr]) -> Expr:
    if not rest:
        return a
    return If(Un("not", Un("is_null", a)), a, _coalesce(rest[0], rest[1:]))


def _skip_nulls(arg: Expr) -> Expr:
    """`NOT arg IS NULL`: the filter of the checker's `nulls` and `collect` shims, the one a
    window measure carries (ruling 353)."""
    return Un("not", Un("is_null", arg))


def _without_null_skip(m: Measure) -> tuple[Expr | None, bool]:
    """`m`'s filter without the `NOT arg IS NULL` the checker's `nulls` and `collect` shims
    add to it (`Measure.skipNulls`), and whether it had one. The writer evaluates the argument
    once, where the rest of the filter holds, and skips its NULLs from the column."""
    skip = _skip_nulls(m.arg)
    match m.filter:
        case Bin("and", rest, last) if last == skip:
            return rest, True
        case f if f == skip:
            return None, True
        case f:
            return f, False


def constructor(e: Expr) -> list[Expr] | None:
    """The elements of `list_prepend(a, list_prepend(b, … []))`: a chain ending
    in an empty list literal, whose lists are never NULL; None for any other
    `list_prepend` (ruling 372)."""
    items: list[Expr] = []
    while isinstance(e, Bin) and e.op == "list_prepend":
        items.append(e.left)
        e = e.right
    return items if isinstance(e, Lit) and e.value == () else None


def _listed(m: Measure) -> Expr | None:
    """`x` of a `first` or `last` over the list `[x]`, which the SQL lift writes for a function
    that keeps NULLs. The writer runs the engine's own call on `x` and builds the list around its
    result, on an engine whose own call keeps a NULL (`Dialect.keeps_nulls`;
    duckdb-agg-keeps-nulls). DuckDB's `first` of a list gives its canonical value, so `[-0.0]`
    came back as `[0.0]` (duckdb-first-last-ties; ruling 655, amendment H, #7007)."""
    items = constructor(m.arg) if m.fn in ("first", "last") else None
    return items[0] if items is not None and len(items) == 1 else None


def _option(f: dict, name: str, default: str) -> str:
    """`Parse.optionPref`: the first preference of option `name`, or `default`
    when the plan omits it."""
    for o in _arr(f, "options"):
        if o.get("name") == name and o.get("preference"):
            return o["preference"][0]
    return default


def _div_by_zero_mode(f: dict) -> str:
    """`Parse.divByZeroMode`: `on_division_by_zero`, ERROR when omitted."""
    return _option(f, "on_division_by_zero", "ERROR")


@per_install(maxsize=64)
def var_guard_free(engine: str) -> bool:
    """Does `engine`'s profile state its `agg.var` `stat_algo` row without the
    NaN guard (`Stat.nanGuard_varStat`, DD-3)? Lean's table decides; no row
    keeps the guard."""
    from sverify._checker import observations

    rows = [r for r in observations().get(engine, []) if r.get("group") == "agg.var"]
    row = next((r["row"] for r in rows if r.get("option") == "stat_algo"), None)
    return row is not None and row.get("shim") is None


def _floor(kind: str, a: Expr, b: Expr) -> Expr:
    """`a // b`, `a % b` (`kind` `div`, `mod`) of integers or `a % b` of
    doubles (`fmod`) with `division_type` = `FLOOR`: Lean's template with the
    arguments filled in."""

    def go(t: Mapping[str, Any]) -> Expr:
        if "field" in t:
            return (a, b)[t["field"]]
        if "int" in t:
            return Lit(int(t["int"]), "int")
        if "if" in t:
            # A condition the literal divisor decides picks its arm.
            if isinstance(c := go(t["if"]), Lit) and c.kind == "bool":
                return go(t["then"] if c.value else t["else"])
            return If(c, go(t["then"]), go(t["else"]))
        args = [go(x) for x in t["args"]]
        if t["fn"] == "ffloor":
            return Un("ffloor", args[0])
        x, y = args
        if t["fn"] in ("and", "or"):
            stop = t["fn"] == "or"
            if any(isinstance(v, Lit) and v.value is stop for v in args):
                return Lit(stop, "bool")
            rest = [v for v in args if not isinstance(v, Lit)]
            if len(rest) == 1:
                return rest[0]
        return _bin(t["fn"], x, y)

    from sverify.sql import lowering

    return go(lowering.floor_table()[kind])


def _int_div(quotient: bool, floor: bool) -> Callable[[Expr, Expr], Expr]:
    """Integer `divide` (`quotient`) or `modulus`, truncating or `FLOOR`."""
    if floor:
        kind = "div" if quotient else "mod"
        return lambda a, b: _floor(kind, a, b)
    op: Literal["idiv", "imod"] = "idiv" if quotient else "imod"
    return lambda a, b: Bin(op, a, b)


def _div_by_zero(
    mode: str, double: bool, div: Callable[[Expr, Expr], Expr], a: Expr, b: Expr
) -> Expr:
    """`Parse.divByZero`: `div a b` under `on_division_by_zero` = `mode`; other
    than `ERROR`, a `CASE` on the divisor around the division. `LIMIT` is only
    for dividing doubles (`Parse.optionAccepts`). `IEEE` division of doubles is
    `BinFn.fdivIeee` (D39), written before this is reached, so `IEEE` here is
    a `%` or an integer division, which it does not apply to."""
    q = div(a, b)
    if mode == "ERROR":
        return q
    fdiv = isinstance(q, Bin) and q.op == "fdiv"
    if mode not in ("LIMIT", "NULL") or (not fdiv and mode != "NULL"):
        raise WriterUnsupported(f"on_division_by_zero = {mode} is not supported")
    lit = (lambda x: Lit(x, "float")) if double else (lambda x: Lit(x, "int"))
    nan, null = Lit(math.nan, "float"), Lit(None, "float" if double else "int")
    is_nan = Bin("eq", a, nan)
    by_zero: Expr
    if mode == "LIMIT":
        by_zero = If(is_nan, nan, If(Bin("lt", a, lit(0.0)), Lit(-math.inf, "float"),
                                     Lit(math.inf, "float")))  # fmt: skip
    else:
        by_zero = If(is_nan, nan, null) if double else null
    zero = lit(0.0) if double else lit(0)
    return If(Un("not", Bin("eq", b, zero)), q,
              If(Un("is_null", b), null, If(Un("is_null", a), null, by_zero)))  # fmt: skip


def _float_call(name: str, args: list[Expr]) -> Expr:
    """`mkFloatCall`."""
    match name, args:
        case "add", [a, b]:
            return Bin("fadd", a, b)
        case "subtract", [a, b]:
            return Bin("fsub", a, b)
        case "multiply", [a, b]:
            return Bin("fmul", a, b)
        case "divide", [a, b]:
            return Bin("fdiv", a, b)
        # C's `fmod`, as DuckDB, DataFusion and Spark compute `%` (#203).
        case "modulus", [a, b]:
            return Bin("fmod", a, b)
        case (("subtract" | "negate"), [a]):
            return Un("fneg", a)
        case "abs", [a]:  # `Expr.absOf` (D57): a zero of either sign is `0.0`.
            return Un("fabs", a)
        case "power", [a, b]:
            return Bin("fpow", a, b)
        case "floor", [a]:
            return Un("ffloor", a)
        case "ceil", [a]:
            return Un("fceil", a)
        case "round", [a]:
            return Un("fround", a)
        case "round", [a, Lit(value=int(d), kind="int")] if not isinstance(d, bool):
            return Un("fround", a) if d == 0 else Un("froundTo", a, d)
    if (out := table_call(name, args, double=True)) is not None:
        return out
    raise WriterUnsupported(
        f"unsupported double function {name}/{len(args)}",
        hint=MALFORMED_PLAN,
    )


@dataclass(frozen=True)
class _AsofShape:
    """A builder's as-of join as the parser read it (`_Parser.asof_shape`): its
    join, the numbered left side without its numbers, the key columns (left,
    right) and the `on` columns in that side's and the right side's own
    numbering, the site's output columns, each from the left (`True`) or the
    right side, and a tolerance's bound over the left columns, then the right
    ones."""

    join: Join
    left: Rel
    keys: tuple[tuple[int, int], ...]
    lon: int
    ron: int
    out: tuple[tuple[bool, int], ...]
    bound: Expr | None
    order: tuple[SortKey, ...]
    """The order the portable semantics gives the site's rows (`windowEval` sorts by its
    keys, stably): the ranking's key on the right `on` column first, then the
    numbering's keys on columns of the left side."""


@dataclass(frozen=True)
class NativeAsof:
    """An as-of join site (`Rel.asofSite`, #1447) the writer writes as the
    dialect's own as-of join: the numbered left side without its numbers,
    the right side, the key columns (left, right), the `on` columns, whether
    the join is a LEFT one, the site's output columns, each from the left
    or the right (`True`: left) side, and a tolerance's bound."""

    left: Rel
    right: Rel
    keys: tuple[tuple[int, int], ...]
    lon: int
    ron: int
    outer: bool
    out: tuple[tuple[bool, int], ...]
    path: str
    """The site's `json_path`, as JSON text."""
    bound: Expr | None = None
    """A tolerance (`AsofSite.tolerance`, ruling 424): the conjunct
    `NOT (right on < e)` over the left columns, then the right ones. The
    engine's join gives each left row its latest match, and the writer keeps
    the match where the conjunct is TRUE: `AsofSite.tolerated`, which
    `Rel.tolerateSites_refines` proves refines the plan's range join (#3833)."""
    order: tuple[SortKey, ...] = ()
    """`_AsofShape.order`: the ranking's key on the right `on` column, then the
    numbering's keys on columns of the left side."""


@dataclass
class Plan:
    root: Rel
    names: list[str]
    native: dict[int, NativeAsof] = field(default_factory=dict)
    """The as-of join sites written natively, by `id` of their node."""


def _read_sites(p: _Parser, plan: dict, top: dict) -> None:
    """Give the parser the plan's as-of join sites, as the checker lists them
    for the plan in its written form (`sverify._checker.asof_sites`), each at
    its node below the root's input `top`."""
    from sverify._checker import asof_sites

    for site in asof_sites(json.dumps(plan)):
        node = _plan_read.rel_at(top, site.get("json_path") or [])
        if node is not None:
            p.sites[id(node)] = site


def asof_joins(plan: dict) -> list[dict]:
    """The as-of joins of a plan that an engine runs as its own as-of join.

    For an engine whose translation reads the plan itself, as Polars's does: a
    SQL writer finds them on its own (`to_sql`). Outside the 1.x promise, like
    the rest of `sverify.engines.plan`: the fields follow the checker's.

    Args:
        plan: A Substrait JSON plan, parsed, in sverify's written form (the
            form `engine_plan` gives).

    Returns:
        One mapping per as-of join built by `sverify.asof_join` or lifted
        from `ASOF JOIN` (`_Parser.asof_shape`), as the checker lists it
        (`substrait-check --asof-sites`): `json_path`, the path to the
        site's node from the root's input (steps `input`, `left`, `right`;
        the join is the first join down its inputs); `keys`, the pairs of
        equal columns (left, right), and `lon` and `ron`, the `on` columns,
        each in its side's own numbering; `outer`, whether it is a LEFT
        join; `tolerance`, whether its condition has one more conjunct, a
        lower bound on the right `on` column. A join of another shape is
        not listed and runs as the join it is.
    """
    root = next((_field(r, "root") for r in _arr(plan, "relations") if _field(r, "root")), None)
    if root is None:
        return []
    p = _Parser(plan)
    top = _req(root, "input")
    _read_sites(p, plan, top)
    if p.sites:
        p.rel(top)
    return list(p.shaped.values())


def parse_plan(plan: dict, dialect: Dialect | None = None) -> Plan:
    """Read a Substrait JSON plan (as a dict) into the model, as `parsePlan` does.

    `dialect`: the dialect the plan is written for. `Plan.native` then has the
    plan's as-of joins (`asof_joins`), each as the dialect's own as-of join; a
    plan with one the dialect does not write is refused (`native_asof`).
    Without a dialect the plan is read as it is."""
    return _parse_plan(plan, dialect)


def read_plan(plan: dict) -> Rel:
    """The relations of a plan, for a caller that asks something about them and writes no
    SQL: what has no SQL form, a struct column or a lambda, is no reason to refuse here
    (#6730). An expression without one is an `Opaque`. Two equal `Opaque`s may differ in
    value, so don't compare the result with another plan's, use it as a key or share it
    between plans.

    Raises:
        Unsupported: The plan can't be read. The caller can't tell what it holds, so it must
            assume the worst.
    """
    return _parse_plan(plan, reads=True).root


def _parse_plan(plan: dict, dialect: Dialect | None = None, *, reads: bool = False) -> Plan:
    root = next((_field(r, "root") for r in _arr(plan, "relations") if _field(r, "root")), None)
    if root is None:
        raise WriterUnsupported(
            "plan has no root relation",
            hint=MALFORMED_PLAN,
        )
    p = _Parser(plan, dialect, reads=reads)
    top = _req(root, "input")
    if dialect is not None:
        _read_sites(p, plan, top)
    rel = p.rel(top)
    names = _arr(root, "names")
    if not all(isinstance(n, str) for n in names):
        raise WriterUnsupported("root names must be strings")
    return Plan(rel, names, p.native)


# --------------------------------------------------------------------------
# Writing SQL


def arity(r: Rel) -> int:
    return len(kinds(r))


def numbers_copies(w: Window) -> bool:
    """Is `w` `ROW_NUMBER() OVER (PARTITION BY` every column`)`? It numbers the
    copies of each row, and as a bag that does not depend on the row order
    (the copies are equal)."""
    return (
        not w.sort
        and all(f.fn == "row_number" for f in w.fns)
        and set(w.part) == set(range(arity(w.input)))
    )


#: The measures whose value does not depend on the order of their rows (the
#: reference's double `SUM` and `AVG` are correctly rounded, `floatSumCR_perm`).
_ORDER_FREE_FNS = frozenset({"count", "sum", "fsum", "avg", "iavg", "min", "max"})


def picks_a_row(f: WinFn) -> bool:
    """Does `f` return one row's value of its frame (`FIRST_VALUE`,
    `LAST_VALUE`, `NTH_VALUE`, a window `first` or `last`)?"""
    if f.fn == "agg":
        return f.measure is not None and f.measure.fn in ("first", "last")
    return f.fn in _VALUE_FNS


def peer_dependent(f: WinFn) -> bool:
    """Does `f` read how a window orders its tied rows? Ranks, `CUME_DIST` and
    the order-free measures over the whole partition or a RANGE frame do not."""
    if f.fn in ("rank", "dense_rank", "percent_rank", "cume_dist"):
        return False
    free = f.fn == "agg" and f.measure is not None and f.measure.fn in _ORDER_FREE_FNS
    return not (free and (f.frame == WHOLE or f.frame.range))


def order_matters(r: Rel) -> bool:
    """Does the result's row order matter (a FETCH, a window or a sort anywhere
    the order reaches the result)?"""
    match r:
        case Window(input=i) if numbers_copies(r):
            return order_matters(i)
        case Aggregate(groups=(), measures=ms) if all(m.fn in _ORDER_FREE_FNS for m in ms):
            # One row whatever the input's order, as a margin check's count (#929).
            return False
        case Fetch() | Window() | OrderBy():
            return True
        case Read() | Values():
            return False
        case (
            Filter(input=i) | Project(input=i) | Emit(input=i) | Distinct(input=i)
            | Aggregate(input=i)
        ):  # fmt: skip
            return order_matters(i)
        case Semi(left=a) | Unnest(input=a):
            return order_matters(a)
        case Cross(left=a, right=b) | Join(left=a, right=b):
            return order_matters(a) or order_matters(b)
        case UnionAll(inputs=xs):
            return any(map(order_matters, xs))


def chain_orders(r: Rel) -> bool:
    """Does `r` have a row order `Rel.Allowed` states: the one of an `OrderBy`
    that its result passes through only filters, projections, emits and
    fetches (`Allowed.lean`)? Every other operator leaves its rows' order
    open."""
    match r:
        case OrderBy(input=i, keys=sort):
            return bool(sort) or chain_orders(i)
        case Filter(input=i) | Project(input=i) | Emit(input=i) | Fetch(input=i):
            return chain_orders(i)
        case _:
            return False


def inputs(r: Rel) -> list[Rel]:
    """A node's inputs, in the order of Lean's `Rel.inputs` (`Marks.input`)."""
    match r:
        case Read() | Values():
            return []
        case Cross(left=a, right=b) | Join(left=a, right=b):
            return [a, b]
        case UnionAll(inputs=xs):
            return list(xs)
        case Semi(left=a, right=b):
            return [a, b]
        case _:
            return [r.input]


PRUNE_COLUMNS: bool = True
"""Write only the columns of each relation that something above it reads
(`needed_columns`, #2821). A switch for the test that compares the written SQL
with and without it; nothing else turns it off."""


def expr_refs(e: Expr) -> set[int]:
    """The input columns the expression `e` reads (its `Field`s)."""
    found: set[int] = set()
    todo: list[Any] = [e]
    while todo:
        x = todo.pop()
        match x:
            case Field(index=i):
                found.add(i)
            case Un(arg=a):
                todo.append(a)
            case Bin(left=a, right=b):
                todo += (a, b)
            case If(cond=c, then=t, orelse=o):
                todo += (c, t, o)
            case DecOp(args=args) | Opaque(args=args):
                todo += args
    return found


def _measure_refs(m: Measure) -> set[int]:
    return (
        expr_refs(m.arg)
        | (expr_refs(m.filter) if m.filter is not None else set())
        | {k.col for k in m.sort}
    )


def needed_columns(root: Rel, native: Mapping[int, Any] = {}) -> dict[int, frozenset[int]]:
    """For each relation of `root` (by `id`), the output columns that something
    above it reads: all of the root's; for an input, the columns its parent
    passes on and the ones the parent's expressions, keys and measures read
    (#2821). A projection keeps all its expressions, so a guard in one still
    runs; a `DISTINCT`, a window, an `UNNEST` and a native as-of site read all
    of their input. A relation that several parents read gets the union. A
    relation with columns keeps at least one, so its `SELECT` lists some.

    The writer writes only these columns, by their `c{i}` names, so its SQL
    grows with the columns a plan reads rather than with its tables' widths."""
    # Parents before children: reverse post-order of a depth-first walk (the
    # relations form a DAG: a full join reads its sides twice).
    order: list[Rel] = []
    seen: set[int] = set()
    stack: list[tuple[Rel, bool]] = [(root, False)]
    while stack:
        r, done = stack.pop()
        if done:
            order.append(r)
            continue
        if id(r) in seen:
            continue
        seen.add(id(r))
        stack.append((r, True))
        stack += ((x, False) for x in inputs(r) if id(x) not in seen)
    need: dict[int, set[int]] = {id(root): set(range(arity(root)))}

    def add(r: Rel, cols: Iterable[int]) -> None:
        need.setdefault(id(r), set()).update(cols)

    for r in reversed(order):
        out = need.setdefault(id(r), set())
        if not out and arity(r):
            # A SELECT lists at least one column: the first, so the rows stay.
            out.add(0)
        if id(r) in native:
            for x in inputs(r):
                add(x, range(arity(x)))
            continue
        match r:
            case Filter(input=i, cond=c):
                add(i, out | expr_refs(c))
            case Project(input=i, exprs=es):
                m = arity(i)
                add(i, {j for j in out if j < m}.union(*(expr_refs(e) for e in es)))
            case Emit(input=i, mapping=mapping):
                add(i, {mapping[k] for k in out if k < len(mapping)})
            case Cross(left=a, right=b) | Join(left=a, right=b):
                nl = arity(a)
                on = expr_refs(r.on) if isinstance(r, Join) else set()
                add(a, {j for j in out | on if j < nl})
                add(b, {j - nl for j in out | on if j >= nl})
            case Semi(left=a, right=b, on=on):
                nl = arity(a)
                refs = expr_refs(on)
                add(a, out | {j for j in refs if j < nl})
                add(b, {j - nl for j in refs if j >= nl})
            case Fetch(input=i) | OrderBy(input=i):
                keys = r.keys if isinstance(r, OrderBy) else ()
                add(i, out | {k.col for k in keys})
            case UnionAll(inputs=xs):
                for x in xs:
                    add(x, out)
            case Aggregate(input=i, groups=gs, measures=ms):
                add(i, set().union(*(expr_refs(g) for g in gs), *(_measure_refs(m) for m in ms)))
            case _:
                for x in inputs(r):
                    add(x, range(arity(x)))
    return {k: frozenset(v) for k, v in need.items()}


#: The kinds of group key the two-stage double `SUM` compares with `IS NOT
#: DISTINCT FROM` as its engine groups them (ruling 212 C3), with decimals.
_TWO_STAGE_KEYS = frozenset({"int", "str", "bool", "date", "time"})

#: The measures `aggregate` writes from their rows in order, not by `measure`.
_PICKS = frozenset({"first", "last", "string_agg", "collect", "mode"})


def _same_bag(r: Rel) -> bool:
    """Whether every read of `r` gives the same rows (ruling 212 C2): reads,
    filters, projections and joins of them, which leave no choice open."""
    match r:
        case Read() | Values():
            return True
        case Filter() | Project() | Emit() | Cross() | Join():
            return all(map(_same_bag, inputs(r)))
        case _:
            return False


WINDOW_CHOICE = "a window"
"""`open_choices`'s word for a window that reads the order of tied rows."""

ROW_WINDOW_CHOICE = "a window that chooses rows"
"""`open_choices`'s word for a window over ties whose value decides which rows
exist above it: a filter, a join's condition, a group key or a `DISTINCT` reads
it, as `WHERE ROW_NUMBER() OVER (...) = 1` does (ruling 480 B1)."""


def _tied(r: Rel, memo: dict[int, frozenset[int]]) -> frozenset[int]:
    """The columns of `r` whose values depend on how a window orders tied rows
    (ruling 480 B2): the output of a `peer_dependent` window function, and
    whatever a projection, `Emit`, measure, window or pass-through computes from
    one. A node the walk does not know passes every column on as such (B3)."""
    if (got := memo.get(id(r))) is not None:
        return got
    ins = [_tied(x, memo) for x in inputs(r)]
    out: set[int]
    match r:
        case Read() | Values():
            out = set()
        case Filter() | Fetch() | OrderBy() | Distinct() | Semi() | Unnest():
            out = set(ins[0])
        case Project(input=i, exprs=es):
            m = arity(i)
            out = set(ins[0]) | {m + k for k, e in enumerate(es) if expr_refs(e) & ins[0]}
        case Emit(mapping=mapping):
            out = {k for k, j in enumerate(mapping) if j in ins[0]}
        case Cross(left=a) | Join(left=a):
            out = set(ins[0]) | {arity(a) + j for j in ins[1]}
        case UnionAll():
            out = set().union(*ins)
        case Window(input=i, part=part, sort=sort, fns=fns):
            m, t = arity(i), ins[0]
            keyed = bool((set(part) | {k.col for k in sort}) & t)

            def reads(f: WinFn) -> set[int]:
                return ({f.col} if f.reads else set()) | (
                    _measure_refs(f.measure) if f.measure is not None else set()
                )

            out = set(t) | {
                m + k for k, f in enumerate(fns) if peer_dependent(f) or keyed or reads(f) & t
            }
        case Aggregate(groups=gs, measures=ms):
            t = ins[0]
            out = {k for k, g in enumerate(gs) if expr_refs(g) & t} | {
                len(gs) + k for k, ms_ in enumerate(ms) if _measure_refs(ms_) & t
            }
        case _:
            out = set(range(arity(r))) if any(ins) else set()
    memo[id(r)] = frozenset(out)
    return memo[id(r)]


def _chooses_by_ties(r: Rel, memo: dict[int, frozenset[int]]) -> bool:
    """Does `r` decide which rows exist, or how many copies, from a column
    `_tied` marks (ruling 480 B2): a filter's condition, a join's or a semi
    join's condition, a group key, a `DISTINCT` over it, or the list an `UNNEST`
    expands. A node the walk does not know chooses by any such column (B3)."""
    ins = [_tied(x, memo) for x in inputs(r)]
    match r:
        case Filter(cond=c):
            return bool(expr_refs(c) & ins[0])
        case Join(left=a, on=on) | Semi(left=a, on=on):
            both = ins[0] | {arity(a) + j for j in ins[1]}
            return bool(expr_refs(on) & both)
        case Aggregate(groups=gs):
            return any(expr_refs(g) & ins[0] for g in gs)
        case Distinct():
            return bool(ins[0])
        case Unnest(col=c):
            return c in ins[0]
        case (
            Read() | Values() | Project() | Emit() | Cross() | Fetch() | OrderBy() | UnionAll()
            | Window()
        ):  # fmt: skip
            return False
        case _:
            return any(ins)


def open_choices(r: Rel, _memo: dict[int, frozenset[int]] | None = None) -> list[str]:
    """The nodes of `r` whose rows `Rel.Allowed` leaves open: a `FETCH` takes
    the first rows of an order that may have ties, a window with a function
    that reads the order of tied rows (`peer_dependent`) orders them as the
    engine does, and a `first` or `last` (`ANY_VALUE` among them) picks a value
    from tied rows (`AggFn.pick`, ruling 463). A window of ranks or
    whole-partition measures has one result. Where a filter, join, group key or
    `DISTINCT` reads such a window's value, the window chooses rows as a `LIMIT`
    does (`ROW_WINDOW_CHOICE`, ruling 480). A second statement over `r` sees its
    own choices (#1608)."""
    memo = {} if _memo is None else _memo
    found: list[str] = []
    if isinstance(r, Fetch):
        found.append("a LIMIT")
    elif isinstance(r, Window) and any(map(peer_dependent, r.fns)):
        found.append(WINDOW_CHOICE)
    elif isinstance(r, Aggregate) and any(m.fn in ("first", "last") for m in r.measures):
        found.append("a pick (ANY_VALUE, FIRST or LAST)")
    if _chooses_by_ties(r, memo):
        found.append(ROW_WINDOW_CHOICE)
    return found + [n for k in inputs(r) for n in open_choices(k, memo)]


UNNAMED_CHOICE = "a choice the checker finds in the check's plan"
"""The choice of a plan in which the walk (`open_choices`) names none: the checker found one,
such as an open measure or a double group key below a site (ruling 482, amendments R Y3 and
S V5), or the plan can't be read, so it may hold any."""


@functools.lru_cache(maxsize=64)
def plan_choices(plan: str) -> tuple[str, ...]:
    """The `open_choices` of a plan as JSON text, `UNNAMED_CHOICE` for one that can't be read.
    A run asks for a check's several times."""
    try:
        return tuple(open_choices(read_plan(json.loads(plan))))
    except Unsupported:
        return (UNNAMED_CHOICE,)


def unchecked_slots(r: Rel, marks: dict) -> dict[int, frozenset[int]]:
    """The slots of each node of `r` whose expressions run without their checks,
    by node (`id`), from a contract report's `unchecked` (`Rel.marksJson`).
    Raises `Unsupported` when the marks are for another plan."""
    out: dict[int, frozenset[int]] = {}

    def node(x: Rel, m: Any, arity: int) -> list[Any]:
        if (
            not isinstance(m, dict)
            or m.get("node") != type(x).__name__
            or len(m.get("inputs", ())) != arity
        ):
            raise WriterUnsupported(
                "the unchecked expressions are for another plan",
                hint=MALFORMED_PLAN,
            )
        return m["inputs"]

    def walk(x: Rel, m: Any) -> None:
        kids = inputs(x)
        out[id(x)] = frozenset(m.get("slots", ()) if isinstance(m, dict) else ())
        if isinstance(x, UnionAll):
            # Lean's marks nest the union as its left fold: `((a ∪ b) ∪ c)`.
            rights: list[Any] = []
            for _ in kids[2:]:
                left, right = node(x, m, 2)
                rights.append(right)
                m = left
            marks = [*node(x, m, 2), *reversed(rights)]
        else:
            marks = node(x, m, len(kids))
        for k, mk in zip(kids, marks, strict=True):
            walk(k, mk)

    walk(r, marks)
    return out


def same_slots(a: Rel, b: Rel) -> bool:
    """Whether `a` and `b` have the same nodes, each with as many slots, so that the marks
    which fit one (`unchecked_slots`) name the same slots in the other. It compares the
    model's nodes: one JSON `project` is an `Emit`, or an `Emit` of a `Project` (#6768). A
    measure of another function, or with a filter of its own, has another slot."""
    todo = [(a, b)]
    while todo:
        x, y = todo.pop()
        match x, y:
            case Project(exprs=es), Project(exprs=fs):
                same = len(es) == len(fs)
            case Aggregate(measures=ms), Aggregate(measures=ns):
                same = [(m.fn, m.filter is None) for m in ms] == [
                    (n.fn, n.filter is None) for n in ns
                ]
            case _:
                same = type(x) is type(y)
        below = inputs(x), inputs(y)
        if not same or len(below[0]) != len(below[1]):
            return False
        todo += zip(*below, strict=True)
    return True


ORD = "o"


def _window_calls(sql: str) -> list[str]:
    """The window aggregate calls in `sql`, `F(…) OVER (…)`, outermost first.
    Parentheses inside string literals (`'…'`) and quoted identifiers
    (`"…"`, backquoted in Spark) do not count; a quote of the other kind inside
    one of them is a character (a column named `it's`), and a doubled quote
    escapes itself."""
    quoted = [False] * len(sql)
    q: str | None = None
    for i, ch in enumerate(sql):
        if q is None:
            if ch in "'\"`":
                q = ch
        elif ch == q:
            # A doubled quote stays inside: it closes here and opens again next.
            q = None
        quoted[i] = q is not None or ch in "'\"`"

    def match(i: int, step: int, open_: str, close: str) -> int:
        depth = 0
        while 0 <= i < len(sql):
            if not quoted[i]:
                if sql[i] == open_:
                    depth += 1
                elif sql[i] == close:
                    depth -= 1
                    if depth == 0:
                        return i
            i += step
        return -1

    out: list[str] = []
    i = 0
    while (k := sql.find(" OVER (", i)) != -1:
        i = k + 1
        if k == 0 or sql[k - 1] != ")" or quoted[k]:
            continue
        start = match(k - 1, -1, ")", "(")
        end = match(k + len(" OVER "), 1, "(", ")")
        if start <= 0 or end < 0:
            continue
        name = start
        while name > 0 and (sql[name - 1].isalnum() or sql[name - 1] == "_"):
            name -= 1
        if name < start:
            out.append(sql[name : end + 1])
            i = end + 1
    return out


@dataclass
class _Writer:
    d: Dialect
    tie_free: bool = False
    unchecked: dict[int, frozenset[int]] = field(default_factory=dict)
    """The slots per node (`id`) whose expressions run without checks
    (`Rel.evalG_marks`): a filter's, join's or semi-join's condition is slot 0,
    a projection's expressions are slots 0, 1, …, and slot 0 of an aggregate
    is all of its grouping expressions and measures' arguments and filters."""
    n: int = 0
    native: dict[int, NativeAsof] = field(default_factory=dict)
    """The as-of join sites to write natively, by `id` of their node."""
    need: dict[int, frozenset[int]] = field(default_factory=dict)
    """The columns of each node (`id`) something above it reads
    (`needed_columns`); a node not in it writes all of its columns."""
    equated: set[_ColumnId] = field(default_factory=set)
    """The columns that a condition of the plan may equate with another (`_equated`)."""
    keyed_by_risk: bool = False
    """Whether a join of the plan has a key that can raise (`_keyed_by_risk`)."""
    sources: dict[int, list[_Source]] = field(default_factory=dict)
    """What each node's columns were computed from (`_sources`), by `id`."""
    seq: bool = True
    """Write Lean's row order (`rows="sequence"`): every relation carries its
    ordinal and ties break by it. Off, only the rows an `OrderBy` orders carry
    one, numbered by its keys, and ties are open as `Rel.Allowed` leaves them.
    Below a window or an ordered aggregate it is on again: they read the
    ordinal."""
    enums: Mapping[str, Collection[str]] = field(default_factory=dict)
    """The columns of each table to read as text (`to_sql`)."""
    binds: list[tuple[str, str]] | None = None
    """While the expressions of a projection, a filter or an aggregate are written
    (`layer`): the subexpressions bound once as columns of a layer below it, as (name,
    SQL); None elsewhere."""
    bind_alias: str = ""
    shared: dict[tuple[Callable[[int], str], int], str] = field(default_factory=dict)
    """The SQL of the operands that a `CASE` around what is being written computes in its
    condition (`sharing`), by how their columns are read and their number (`numbers`)."""
    numbers: _Numbers = field(default_factory=lambda: _Numbers())
    bind_on: bool = False
    """Binding is sound for the operand being written: it is evaluated on every row that
    takes the arms of `path`, and nothing else above it (`AND`, `OR`) may leave it
    unevaluated (`_reads_all`)."""
    path: tuple[tuple[str, bool], ...] = ()
    """The arms of `CASE` around the operand being written, from the outside: the condition
    of each, and whether it is the `THEN` (or the `ELSE`)."""

    def bind(self, sql: str) -> str:
        """`sql` as a column of the layer below the expressions being written,
        where a guard repeats it (#1608); `sql` itself where there is no such
        layer or binding it could change its meaning (an earlier binding
        in it, a lambda).

        In an arm of a `CASE` the column is that `CASE` cut down to the arm, so the engine
        computes it on the rows that take the arm, as in the original (F681). An operand
        shorter than its conditions stays: the column would cost more than it saves."""
        if self.binds is None or not self.bind_on or "->" in sql:
            return sql
        if len(sql) < max(120, sum(len(c) for c, _ in self.path)):
            return sql
        # A column that more rows compute already, outside of some arms, serves as well.
        texts = [self.in_arms(sql, self.path[:n]) for n in range(len(self.path) + 1)]
        name = next((n for n, text in self.binds if text in texts), None)
        if name is None:
            name = f"b{len(self.binds)}"
            self.binds.append((name, texts[-1]))
        return self.ref(self.bind_alias, self.d.quote(name))

    def in_arms(self, sql: str, path: tuple[tuple[str, bool], ...]) -> str:
        """`sql` on the rows that take the arms of `path`, and NULL on the others."""
        for cond, then in reversed(path):
            sql = self.d.case_when(cond, *((sql, "NULL") if then else ("NULL", sql)))
        return sql

    @contextmanager
    def arm(self, cond: str, then: bool) -> Iterator[None]:
        """Write the `THEN` or the `ELSE` of a `CASE` with the condition `cond`."""
        old = self.path, self.bind_on
        self.path, self.bind_on = (*old[0], (cond, then)), old[1] and self.d.binds_in_arms
        try:
            yield
        finally:
            self.path, self.bind_on = old

    @contextmanager
    def layer(self, alias: str, on: bool = True) -> Iterator[list[tuple[str, str]]]:
        """Write the expressions over the relation `alias` and collect what they bind
        (`bind`) where `on`; `over` writes it below them."""
        old = self.binds, self.bind_alias, self.bind_on, self.path
        binds: list[tuple[str, str]] = []
        self.binds, self.bind_alias, self.bind_on, self.path = binds, alias, on, ()
        try:
            yield binds
        finally:
            self.binds, self.bind_alias, self.bind_on, self.path = old

    def over(
        self, binds: list[tuple[str, str]], i: Rel, sql: str, alias: str, ordered: bool
    ) -> str:
        """The input `i`, written as `sql`, with a column for each of `binds`; one that
        reads another goes a layer higher."""
        d = self.d
        src = d.subquery(sql, alias)
        level: dict[str, int] = {}
        for name, text in binds:
            level[name] = 1 + max((level[n] for n in level if d.quote(n) in text), default=0)
        for k in range(1, max(level.values(), default=0) + 1):
            inner = self.passthrough(alias, arity(i), ordered, keep=self.keep(i))
            for name, text in binds:
                if level[name] < k:
                    inner.append(f"{self.ref(alias, d.quote(name))} AS {d.quote(name)}")
                elif level[name] == k:
                    inner.append(f"{text} AS {d.quote(name)}")
            src = d.subquery(self.select(inner, src), alias)
        return src

    @property
    def stable(self) -> bool:
        """Do ties break by the input's ordinal?"""
        return self.seq and not self.tie_free

    @contextmanager
    def sequence(self) -> Iterator[None]:
        """Write the relations below in Lean's row order."""
        seq, self.seq = self.seq, True
        try:
            yield
        finally:
            self.seq = seq

    def child(self, r: Rel, ordered: bool) -> str:
        """`rel` of an input whose ordinal the caller reads."""
        if not ordered:
            return self.rel(r, False)
        with self.sequence():
            return self.rel(r, True)

    def alias(self) -> str:
        self.n += 1
        return f"s{self.n}"

    def c(self, i: int) -> str:
        return self.d.quote(f"c{i}")

    def keep(self, r: Rel) -> frozenset[int] | None:
        """The columns of `r` to write (`need`); None: all of them."""
        return self.need.get(id(r)) if PRUNE_COLUMNS else None

    def ref(self, alias: str, col: str) -> str:
        return f"{alias}.{col}"

    def ordinal(self, alias: str) -> str:
        return self.ref(alias, self.d.quote(ORD))

    def select(self, items: list[str], from_: str, rest: str = "") -> str:
        return f"SELECT {', '.join(items)} FROM {from_}" + (f" {rest}" if rest else "")

    @contextmanager
    def without_checks(self, on: bool = True) -> Iterator[None]:
        """Write without the run-time checks while `on`: the guards and the
        check against `±∞`."""
        if not on or not (self.d.guards or self.d.finite):
            yield
            return
        d = self.d
        self.d = replace(d, guards=False, finite=False)
        try:
            yield
        finally:
            self.d = d

    def slot(self, r: Rel, i: int) -> AbstractContextManager[None]:
        """Write slot `i` of node `r` without its checks if it is unchecked:
        its guards and its check against `±∞`, which never fire on data
        that meets the preconditions (`Expr.issues_nil_of_safe`)."""
        return self.without_checks(i in self.unchecked.get(id(r), ()))

    def passthrough(
        self, alias: str, n: int, ordered: bool, keep: frozenset[int] | None = None
    ) -> list[str]:
        """The input's columns, those in `keep` where it is given (`need`)."""
        items = [
            f"{x} AS {self.c(i)}"
            for i, x in ((i, self.ref(alias, self.c(i))) for i in range(n))
            if keep is None or i in keep
        ]
        if ordered:
            items.append(f"{self.ordinal(alias)} AS {self.d.quote(ORD)}")
        return items

    def order_by(self, keys: list[str]) -> str:
        return self.d.over([], keys)

    def asc(self, x: str, nulls_first: bool = False) -> str:
        """An ascending key on an ordinal or tag (an integer)."""
        return self.d.sort_key(x, False, nulls_first, "int")

    # Relations: each returns a SELECT with columns c0… (and `o` when ordered).

    def asof(self, site: NativeAsof, ordered: bool) -> str:
        """A site as the dialect's as-of join over its sides (`Dialect.asof_join`).

        Ordered, the rows come in the portable profile's order (`windowEval` sorts by
        its keys, stably): by the ranking's key, the matched right `on`, then
        by the numbering's keys, then as the left rows come.

        A tolerance (`site.bound`) is checked on the pair the join matched
        (ruling 424): an inner join keeps the rows where it is TRUE, and a
        left join sets the right columns to NULL where it is not, the match
        tested first. The checker found no runtime error in the plan
        (`native_asof`), so the condition's checks, where written, cannot
        fire."""
        d = self.d
        la, ra = self.alias(), self.alias()
        lsub = d.subquery(self.rel(site.left, ordered), la)
        rsub = d.subquery(self.rel(site.right, False), ra)
        side = lambda left: la if left else ra  # noqa: E731
        items = [
            f"{self.ref(side(left), self.c(j))} AS {self.c(k)}"
            for k, (left, j) in enumerate(site.out)
        ]
        eqs = [(self.ref(la, self.c(a)), self.ref(ra, self.c(b))) for a, b in site.keys]
        on = (self.ref(la, self.c(site.lon)), self.ref(ra, self.c(site.ron)))
        lks, rks = kinds(site.left), kinds(site.right)
        compared = [k for k in (lks[c] for c in (*(a for a, _ in site.keys), site.lon)) if k]
        # `native_asof` refused a column of no kind, and sides of two kinds.
        assert len(compared) == len(site.keys) + 1
        assert compared == [rks[c] for c in (*(b for _, b in site.keys), site.ron)]
        join = d.asof_join(lsub, rsub, eqs, on, site.outer, aliases=(la, ra), kinds=compared)
        within = None
        if site.bound is not None:
            nl = arity(site.left)
            within = self.expr(
                site.bound,
                lambda j: self.ref(side(j < nl), self.c(j if j < nl else j - nl)),
                kinds(site.left) + kinds(site.right),
                "bool",
            )
        # An unmatched left row has a NULL right `on`, and no bound to check.
        ok = (
            None
            if within is None
            else f"CASE WHEN {on[1]} IS NOT NULL THEN {d.is_true(within)} END"
        )

        def ordinal() -> str:
            """The rows' place in the portable profile's order. A row whose match is out
            of the tolerance sorts as the unmatched row it is."""
            matched_on = on[1] if ok is None else f"CASE WHEN {ok} THEN {on[1]} END"
            lks, rks = kinds(site.left), kinds(site.right)
            keys: list[str] = []
            for n, k in enumerate(site.order):
                x = matched_on if n == 0 else self.ref(la, self.c(k.col))
                for e, kind in self.sort_exprs(x, rks[k.col] if n == 0 else lks[k.col]):
                    keys.append(d.sort_key(e, k.desc, k.nulls_first, kind))
            keys.append(self.asc(self.ordinal(la)))
            return d.row_number(d.over([], keys))

        if ordered:
            items.append(f"{ordinal()} AS {d.quote(ORD)}")
        if within is None:
            return self.select(items, join)
        if not site.outer:
            return self.select(items, join, f"WHERE {d.where(within)}")
        a, flag = self.alias(), d.quote("_asof_within")
        items.append(f"{ok} AS {flag}")
        kept = [
            f"{self.ref(a, self.c(k))} AS {self.c(k)}"
            if left
            else f"CASE WHEN {self.ref(a, flag)} THEN {self.ref(a, self.c(k))} END AS {self.c(k)}"
            for k, (left, _) in enumerate(site.out)
        ]
        if ordered:
            kept.append(f"{self.ordinal(a)} AS {d.quote(ORD)}")
        return self.select(kept, d.subquery(self.select(items, join), a))

    def as_text(self, column: str, kind: Kind | None) -> str:
        """The table's `column`, an `ENUM` or a list of one, as the text the plan holds."""
        if kind is None:
            raise WriterUnsupported(
                f"column {column} holds an ENUM inside another type, which has no cast to text; "
                "cast it to text in a view, and verify the query over that"
            )
        return self.d.cast(self.d.quote(column), kind)

    def rel(self, r: Rel, ordered: bool) -> str:
        d = self.d
        n = arity(r)
        if n == 0:
            if not isinstance(r, Values):
                raise WriterUnsupported("relations without columns have no SQL form")
            # The rows of a table without columns (`SELECT 1 + 1`, #1916): a
            # column nothing reads gives each its place.
            cols = [d.quote("_")] + ([d.quote(ORD)] if ordered else [])
            rows = [
                [d.int_lit(0)] + ([d.int_lit(i)] if ordered else []) for i in range(len(r.rows))
            ]
            if not rows:
                return f"SELECT {', '.join(d.null('int') + ' AS ' + c for c in cols)} WHERE FALSE"
            return self.select([f"{self.ref('v', c)} AS {c}" for c in cols], d.values(rows, cols))
        if not self.seq:
            ordered = ordered and chain_orders(r)
        if (site := self.native.get(id(r))) is not None:
            return self.asof(site, ordered)
        match r:
            case Read(name=name, columns=columns):
                if len(columns) != n:
                    raise WriterUnsupported(
                        f"table {'.'.join(name)} needs one name per column in its baseSchema"
                    )
                if r.nanoseconds:
                    d.type_name("timeNs")  # an engine without the type can't hold the table
                keep = self.keep(r)
                read = [i for i in range(n) if keep is None or i in keep]
                for i in read:
                    try:
                        d.read_kind(r.kinds[i])
                    except Unsupported as e:
                        where = f"column {columns[i]} of table {'.'.join(name)}"
                        why = f"{where}: {e.why}"
                        raise Unsupported(f"{where}: {e}", hint=e.hint, why=why) from e
                enums = self.enums.get(".".join(name), ())
                items = [
                    f"{self.as_text(col, r.kinds[i]) if col in enums else d.quote(col)} "
                    f"AS {self.c(i)}"
                    for i, col in enumerate(columns)
                    if i in read
                ]
                if ordered:
                    ordinal = d.row_ordinal()
                    if any(c.lower() == ordinal.lower() for c in columns):
                        # The engine reads the table's own column where the
                        # name is ambiguous, so the rows would be numbered by
                        # the user's values.
                        raise WriterUnsupported(
                            f"table {'.'.join(name)} has a column named {ordinal}, which "
                            f"{d.name} numbers its rows with; rename the column"
                        )
                    items.append(f"{ordinal} AS {d.quote(ORD)}")
                return self.select(items, ".".join(d.quote(p) for p in name))
            case Values(rows=rows, kinds=ks):
                for row in rows:
                    if len(row) != n:
                        raise WriterUnsupported(
                            f"a virtual table row has {len(row)} fields, expected {n}",
                            hint=MALFORMED_PLAN,
                        )
                # The columns read, and any whose value is computed (it may raise).
                keep = self.keep(r)
                idx = [
                    i
                    for i in range(n)
                    if keep is None or i in keep or any(not isinstance(row[i], Lit) for row in rows)
                ]
                cols = [self.c(i) for i in idx] + ([d.quote(ORD)] if ordered else [])
                if not rows:
                    items = [f"{d.null(ks[i])} AS {self.c(i)}" for i in idx]
                    if ordered:
                        items.append(f"{d.null('int')} AS {d.quote(ORD)}")
                    return f"SELECT {', '.join(items)} WHERE FALSE"
                sql_rows = []
                for pos, row in enumerate(rows):
                    vals = [self.expr(row[i], lambda _: _no_fields(), [], ks[i]) for i in idx]
                    sql_rows.append(vals + ([d.int_lit(pos)] if ordered else []))
                a = "v"
                return self.select(
                    [f"{self.ref(a, c)} AS {c}" for c in cols], d.values(sql_rows, cols)
                )
            case Filter(input=i, cond=cond):
                a = self.alias()
                ks = kinds(i)
                self.check_refs(cond, len(ks))
                nl = arity(i.left) if isinstance(i, Cross) else 0
                cols = _sources(i, self.sources)
                stay = _stay_in_filter(cond, nl, cols, self.equated, self.keyed_by_risk)
                # A product's condition stays on the product: an engine joins by it.
                with self.layer(a, on=not isinstance(i, Cross)) as binds, self.slot(r, 0):
                    where = self.terms(cond, lambda j: self.ref(a, self.c(j)), ks, stay)
                return self.select(
                    self.passthrough(a, n, ordered, keep=self.keep(r)),
                    self.over(binds, i, self.rel(i, ordered), a, ordered),
                    f"WHERE {where}",
                )
            case Project(input=i, exprs=es):
                a = self.alias()
                ks = kinds(i)
                m = len(ks)
                keep = self.keep(r)
                items = [
                    f"{self.ref(a, self.c(j))} AS {self.c(j)}"
                    for j in range(m)
                    if keep is None or j in keep
                ]
                with self.layer(a) as binds:
                    for j, e in enumerate(es):
                        self.check_refs(e, m)
                        with self.slot(r, j):
                            sql = self.expr(
                                e, lambda x: self.ref(a, self.c(x)), ks, expr_kind(e, ks)
                            )
                        items.append(f"{sql} AS {self.c(m + j)}")
                if ordered:
                    items.append(f"{self.ordinal(a)} AS {d.quote(ORD)}")
                return self.select(items, self.over(binds, i, self.rel(i, ordered), a, ordered))
            case Emit(input=i, mapping=mapping):
                a = self.alias()
                m = arity(i)
                if any(j >= m for j in mapping):
                    raise WriterUnsupported(
                        f"emit refers to a column beyond the input's {m}",
                        hint=MALFORMED_PLAN,
                    )
                keep = self.keep(r)
                items = [
                    f"{self.ref(a, self.c(j))} AS {self.c(k)}"
                    for k, j in enumerate(mapping)
                    if keep is None or k in keep
                ]
                if ordered:
                    items.append(f"{self.ordinal(a)} AS {d.quote(ORD)}")
                return self.select(items, d.subquery(self.rel(i, ordered), a))
            case Cross(left=left, right=right) | Join(left=left, right=right):
                la, ra = self.alias(), self.alias()
                nl = arity(left)
                keep = self.keep(r)
                items = [
                    f"{self.ref(la, self.c(j))} AS {self.c(j)}"
                    for j in range(nl)
                    if keep is None or j in keep
                ]
                items += [
                    f"{self.ref(ra, self.c(j))} AS {self.c(nl + j)}"
                    for j in range(n - nl)
                    if keep is None or nl + j in keep
                ]
                if ordered:
                    # Left-major, and a left join's unmatched row (no right ordinal) in place.
                    keys = [
                        self.asc(self.ordinal(la)),
                        self.asc(self.ordinal(ra), nulls_first=True),
                    ]
                    items.append(f"{d.row_number(self.order_by(keys))} AS {d.quote(ORD)}")
                lsub = d.subquery(self.rel(left, ordered), la)
                rsub = d.subquery(self.rel(right, ordered), ra)
                if isinstance(r, Cross):
                    return self.select(items, d.cross_join(lsub, rsub))
                ks = kinds(left) + kinds(right)
                self.check_refs(r.on, n)

                def side(j: int) -> str:
                    return self.ref(la, self.c(j)) if j < nl else self.ref(ra, self.c(j - nl))

                with self.slot(r, 0):
                    on = self.join_condition(r, side, ks)
                join = "INNER JOIN" if r.type == "inner" else "LEFT JOIN"
                return self.select(items, f"{lsub} {join} {rsub} ON {on}")
            case Fetch(input=OrderBy(input=src, keys=sort), offset=off, count=cnt) if sort:
                return self.top_n(src, sort, off, cnt, n, ordered, self.keep(r))
            case Fetch(input=i, offset=off, count=cnt):
                a = self.alias()
                # The rows that stay are the first of the input's order, where it has one.
                rest = (
                    f"ORDER BY {self.asc(self.ordinal(a))}" if self.seq or chain_orders(i) else ""
                )
                bare = cnt is not None and not off and not rest
                if lo := d.bare_limit(cnt) if bare else d.limit_offset(off, cnt):
                    rest = f"{rest} {lo}".strip()
                return self.select(
                    self.passthrough(a, n, ordered, keep=self.keep(r)),
                    d.subquery(self.rel(i, True), a),
                    rest,
                )
            case UnionAll(inputs=xs):
                if len({arity(x) for x in xs}) != 1:
                    raise WriterUnsupported(
                        "UNION ALL inputs have different numbers of columns",
                        hint=MALFORMED_PLAN,
                    )
                if not ordered:
                    branches = []
                    for b in xs:
                        a = self.alias()
                        branches.append(
                            self.select(
                                self.passthrough(a, n, False, keep=self.keep(r)),
                                d.subquery(self.rel(b, False), a),
                            )
                        )
                    return d.union_all(*branches)
                branch = d.quote("b")
                branches = []
                # Each input's rows in its own order, the inputs in turn: the
                # order of Lean's nested binary unions, flat.
                for tag, b in enumerate(xs):
                    a = self.alias()
                    items = self.passthrough(a, n, True, keep=self.keep(r)) + [
                        f"{d.int_lit(tag)} AS {branch}"
                    ]
                    branches.append(self.select(items, d.subquery(self.rel(b, True), a)))
                u = self.alias()
                keys = [self.asc(self.ref(u, branch)), self.asc(self.ordinal(u))]
                items = self.passthrough(u, n, False, keep=self.keep(r)) + [
                    f"{d.row_number(self.order_by(keys))} AS {d.quote(ORD)}"
                ]
                return self.select(items, d.subquery(d.union_all(*branches), u))
            case Window(input=i, part=part, sort=sort, fns=fns):
                return self.window(i, part, sort, fns, ordered)
            case Unnest(input=i, col=col):
                # Each input row's elements in place, in list order after the row's.
                a, u = self.alias(), self.alias()
                elem, pos = self.ref(u, d.quote("e")), self.ref(u, d.quote("i"))
                items = [
                    f"{elem if j == col else self.ref(a, self.c(j))} AS {self.c(j)}"
                    for j in range(n)
                ]
                if ordered:
                    keys = [self.asc(self.ordinal(a)), self.asc(pos)]
                    items.append(f"{d.row_number(self.order_by(keys))} AS {d.quote(ORD)}")
                sub = d.subquery(self.rel(i, ordered), a)
                return self.select(items, d.unnest_from(sub, self.ref(a, self.c(col)), u))
            case Semi(left=left, right=right, anti=anti, on=on):
                # A correlated `EXISTS`: true when the condition is TRUE for
                # some right row (`hasMatch`); the left rows keep their order.
                # Its `WHERE` drops NULL as it drops FALSE, so the condition stands
                # there as in a join's `ON`: under `IS TRUE` an engine sees no
                # equality to hash on and compares every pair of rows (#5244).
                la, ra = self.alias(), self.alias()
                nl = arity(left)
                self.check_refs(on, nl + arity(right))

                def side(j: int) -> str:
                    return self.ref(la, self.c(j)) if j < nl else self.ref(ra, self.c(j - nl))

                with self.slot(r, 0):
                    cond = self.join_condition(r, side, kinds(left) + kinds(right))
                rsub = d.subquery(self.rel(right, False), ra)
                exists = f"{'NOT ' if anti else ''}EXISTS (SELECT 1 FROM {rsub} WHERE {cond})"
                return self.select(
                    self.passthrough(la, n, ordered, keep=self.keep(r)),
                    d.subquery(self.rel(left, ordered), la),
                    f"WHERE {exists}",
                )
            case OrderBy(input=i, keys=sort):
                # A stable sort: ties keep their input order, by its ordinal.
                a = self.alias()
                ks = kinds(i)
                if any(k.col >= n for k in sort):
                    raise WriterUnsupported(
                        "a sort key refers to a column beyond its input",
                        hint=MALFORMED_PLAN,
                    )
                keys = self.sort_keys(a, sort, ks)
                items = self.passthrough(a, n, False, keep=self.keep(r))
                if ordered:
                    if not keys:
                        items.append(f"{self.ordinal(a)} AS {d.quote(ORD)}")
                    else:
                        items.append(f"{d.row_number(self.order_by(keys))} AS {d.quote(ORD)}")
                needs = ordered and (self.stable or not keys)
                return self.select(items, d.subquery(self.rel(i, needs), a))
            case Distinct(input=i):
                return self.distinct(i, ordered)
            case Aggregate(input=i, groups=gs, measures=ms):
                slots = self.unchecked.get(id(r), frozenset())
                # Slot `k + 1`: measure `k` runs without its check against `±∞`.
                marked = frozenset(k - 1 for k in slots if k > 0)
                return self.aggregate(i, gs, ms, ordered, 0 in slots, marked)
        raise WriterUnsupported(
            f"unsupported relation {type(r).__name__}",
            hint=MALFORMED_PLAN,
        )

    def aggregate(
        self,
        i: Rel,
        groups: Sequence[Expr],
        measures: Sequence[Measure],
        ordered: bool,
        unchecked: bool = False,
        marked: frozenset[int] = frozenset(),
    ) -> str:
        """`aggregateEval`. Three steps: the grouping expressions and each
        measure's argument (NULL on rows its filter drops) on every input row;
        for `DISTINCT` measures, the argument only on the first row of each
        value in its group; then `GROUP BY` the groups, as `Value`s. Groups
        come in order of their first row. `unchecked`: write the grouping
        expressions and the measures' arguments and filters without checks
        (the measures themselves keep theirs). `marked`: the measures written
        without their own checks, a double `SUM` or `AVG` no summation order
        overflows (`Rel.marks_measure_finite`, ruling 238)."""
        d = self.d
        ks = kinds(i)
        m = len(ks)
        for e in [*groups, *(x for ms in measures for x in (ms.arg, ms.filter) if x is not None)]:
            self.check_refs(e, m)
        # Double sums need no ordinal: the reference's is the exact sum
        # rounded once (D25), and the engine's own order is within the plan's
        # bound of it.
        needs = ordered
        a = self.alias()

        def ref(j: int) -> str:
            return self.ref(a, self.c(j))

        g_cols = [d.quote(f"g{k}") for k in range(len(groups))]
        m_cols = [d.quote(f"m{k}") for k in range(len(measures))]
        # A DISTINCT measure's argument on the first row of each of its values.
        d_cols = [d.quote(f"d{k}") for k in range(len(measures))]
        g_kinds = [expr_kind(g, ks) for g in groups]
        # The aggregate's own checks stay (a measure has no mark).
        if unchecked:
            self.d = replace(d, guards=False, finite=False)
        # A `VAR_*`'s values shifted by their group's mean, where the dialect
        # asks for it (`stat_input`): column `t{k}` beside the measure's own.
        t_cols: dict[int, str] = {}
        # A filter's column, where the engine's function keeps NULLs: written as
        # the aggregate's `FILTER` (ruling 347), since it would keep a mask's NULLs.
        f_cols: dict[int, str] = {}
        # The measures whose `FILTER` skips their argument's NULLs.
        skipping: set[int] = set()
        # The picks of a list `[x]` written as `[first(x)]` (`_listed`), with their elements.
        # An `x` without a kind is always NULL: it has no sign to lose, and keeps the list's form.
        listed = {
            k: x
            for k, ms in enumerate(measures)
            if d.keeps_nulls(ms.fn)
            and (x := _listed(ms)) is not None
            and expr_kind(x, ks) is not None
        }
        try:
            with self.layer(a) as binds:
                g_sql = [self.expr(g, ref, ks, k) for g, k in zip(groups, g_kinds, strict=True)]
                items = [f"{x} AS {c}" for x, c in zip(g_sql, g_cols, strict=True)]
                # Measures of one argument (`SUM(x)` and `AVG(x)`) read one column:
                # the engine then shares their aggregation.
                column_of: dict[str, str] = {}
                for j, (ms, c) in enumerate(zip(measures, m_cols, strict=True)):
                    arg = listed.get(j, ms.arg)
                    k = expr_kind(arg, ks)
                    kept, skips = ms.filter, False
                    if d.keeps_nulls(ms.fn):
                        kept, skips = _without_null_skip(ms)
                    # `[x]` is never NULL: a pick of `x` itself has no NULL to skip.
                    skips = skips and j not in listed
                    with self.binding(kept is None):
                        x = self.expr(arg, ref, ks, k)
                    if kept is not None:
                        # The argument and its checks only on the rows the filter keeps:
                        # an engine evaluates a bare column on every row
                        # (duckdb-filter-argument, spark-filter-argument).
                        keep = d.is_true(self.expr(kept, ref, ks, "bool"))
                        x = d.case_when(keep, x, d.null(k))
                        if d.keeps_nulls(ms.fn) and not skips:
                            f_cols[j] = d.quote(f"f{j}")
                            items.append(f"{keep} AS {f_cols[j]}")
                    if skips:
                        skipping.add(j)
                    if x in column_of:
                        m_cols[j] = column_of[x]
                    else:
                        column_of[x] = c
                        items.append(f"{x} AS {c}")
                    if ms.fn in VAR_FNS and not ms.distinct:
                        part = [d.canon_key(g, k) for g, k in zip(g_sql, g_kinds, strict=True)]
                        shifted = d.stat_input(x, part)
                        if shifted is not None:
                            t_cols[j] = d.quote(f"t{j}")
                            items.append(f"{shifted} AS {t_cols[j]}")
        finally:
            self.d = d
        # `first`, `last` and `string_agg` (#55): each measure's sort keys, as
        # `Value.le` sorts.
        orders: list[list[tuple[str, SortKey, Kind | None]]] = []
        for k, ms in enumerate(measures):
            keys_k = []
            for key in ms.sort:
                for x, kind in self.sort_exprs(ref(key.col), ks[key.col]):
                    c = d.quote(f"s{k}_{len(keys_k)}")
                    items.append(f"{x} AS {c}")
                    keys_k.append((c, key, kind))
            orders.append(keys_k)
        # Without sort keys too: the ordinal is Lean's list order.
        picks = any(orders) or any(ms.fn in _PICKS for ms in measures)

        def native(ms: Measure) -> bool:
            """A `COUNT(DISTINCT x)` the engine counts itself: `x`'s values are
            equal where the engine's grouping says so, as on the window below
            (a double's NaNs and zeros, a list, are left to it)."""
            return (
                ms.distinct
                and ms.fn == "count"
                and expr_kind(ms.arg, ks) not in ("float",)
                and not isinstance(expr_kind(ms.arg, ks), Lst)
            )

        firsts = [ms for ms in measures if ms.distinct and not native(ms)]
        if picks and firsts:
            raise WriterUnsupported(
                "an ordered aggregate next to a DISTINCT measure is not supported"
            )
        # Under `rows="multiset"` a pick takes its keys alone: each measure has
        # its own arrangement of the group's rows in `Measure.Allowed`. `mode`
        # keeps the ordinal, since its tied values win by the first seen.
        smallest = [d.smallest_modes and _by_value(ms) for ms in measures]
        modes = any(ms.fn == "mode" and not s for ms, s in zip(measures, smallest, strict=True))
        if modes and d.smallest_modes:
            # Another sort needs the row order; the dialect's refusal says which.
            d.mode("", ())
        needs = needs or (picks and (self.seq or modes))
        if needs:
            items.append(f"{self.ordinal(a)} AS {d.quote(ORD)}")
        level = self.select(items, self.over(binds, i, self.child(i, needs), a, needs))
        b = self.alias()

        def col(c: str) -> str:
            return self.ref(b, c)

        keys = [col(c) for c in g_cols]
        if firsts:
            # The first row of each value of a DISTINCT measure's argument.
            # Every column the aggregate reads, once each: measures of one
            # argument share theirs (#4492 Y23), and a `VAR_*`'s shifted values
            # and a filter's column are read too (Y24).
            carried = dict.fromkeys([*g_cols, *m_cols, *t_cols.values(), *f_cols.values()])
            items = [f"{col(c)} AS {c}" for c in carried]
            if needs:
                items.append(f"{self.ordinal(b)} AS {d.quote(ORD)}")
            for ms, c, dc in zip(measures, m_cols, d_cols, strict=True):
                if not ms.distinct or native(ms):
                    continue
                raw = [*keys, col(c)]
                part_kinds = [*g_kinds, expr_kind(ms.arg, ks)]
                part = [d.canon_key(x, k) for x, k in zip(raw, part_kinds, strict=True)]
                order = [self.asc(self.ordinal(b))] if needs else raw
                first = f"{d.row_number(d.over(part, order))} = {d.int_lit(1)}"
                value = d.case_when(first, col(c), d.null(expr_kind(ms.arg, ks)))
                items.append(f"{value} AS {dc}")
            level = self.select(items, d.subquery(level, b))
            b = self.alias()
            keys = [col(c) for c in g_cols]
        if not needs and not firsts and self.two_stage(i, g_kinds, measures, marked):
            return self.two_stage_aggregate(level, g_cols, m_cols, t_cols, measures, ks, marked)
        out = [f"{col(c)} AS {self.c(i)}" for i, c in enumerate(g_cols)]
        for k, ms in enumerate(measures):
            v = col(d_cols[k] if ms.distinct and not native(ms) else m_cols[k])
            if native(ms):
                sql = f"COUNT(DISTINCT {v})"
            elif smallest[k]:
                sql = d.smallest_mode(v)
            elif ms.fn in _PICKS:
                # Ties go in Lean's list order, the ordinal's, where it is asked for.
                order = [d.sort_key(col(c), key.desc, key.nulls_first, kind)
                         for c, key, kind in orders[k]]  # fmt: skip
                if self.seq or ms.fn == "mode":
                    order.append(self.asc(self.ordinal(b)))
                keep = {"keep": col(f_cols[k])} if k in f_cols else {}
                if k in skipping:
                    keep = {"keep": f"{v} IS NOT NULL"}
                if ms.fn == "string_agg":
                    sql = d.string_agg(v, d.str_lit(ms.sep), order)
                elif ms.fn == "collect":
                    sql = d.collect(v, order, **keep)
                elif ms.fn == "mode":
                    sql = d.mode(v, order)
                else:
                    sql = d.pick(ms.fn, v, order, **keep)
                if k in listed:
                    of = expr_kind(ms.arg, ks)
                    assert isinstance(of, Lst)
                    sql = d.list_lit([sql], of)
                    if keep or not groups:
                        # No row kept: NULL, and not the list of a NULL.
                        rows = f"COUNT(*){d.agg_filter(keep.get('keep'))}"
                        sql = d.case_when(f"{rows} > 0", sql, d.null(of))
            else:
                shifted = col(t_cols[k]) if k in t_cols else None
                with self.without_checks(k in marked):
                    sql = self.measure(ms, v, expr_kind(ms.arg, ks), self.ordinal(b), shifted)
            out.append(f"{sql} AS {self.c(len(groups) + k)}")
        if ordered:
            out.append(f"COALESCE(MIN({self.ordinal(b)}), {d.int_lit(0)}) AS {d.quote(ORD)}")
        rest = f"GROUP BY {', '.join(keys)}" if keys else ""
        return self.select(out, d.subquery(level, b), rest)

    def two_stage(
        self,
        i: Rel,
        g_kinds: Sequence[Kind | None],
        measures: Sequence[Measure],
        marked: frozenset[int] = frozenset(),
    ) -> bool:
        """Whether `aggregate` writes its double `SUM`s and `AVG`s in two
        stages (ruling 212): the dialect asks for it (`two_stage_sums`), a
        measure is one whose checks the one-stage form writes (C4) and that
        is not `marked`, the keys compare NULL-safely as the engine groups
        them (C3), and both reads of the input give the same rows (C2)."""
        d = self.d
        return (
            d.two_stage_sums
            and bool(d.guards or d.finite)
            and any(ms.fn in ("fsum", "avg") and k not in marked for k, ms in enumerate(measures))
            # Measures `measure` writes alone: no pick, sort or DISTINCT.
            and not any(ms.distinct or ms.sort or ms.fn in _PICKS for ms in measures)
            and all(k in _TWO_STAGE_KEYS or isinstance(k, Dec) for k in g_kinds)
            and _same_bag(i)
        )

    def two_stage_aggregate(
        self,
        level: str,
        g_cols: Sequence[str],
        m_cols: Sequence[str],
        t_cols: dict[int, str],
        measures: Sequence[Measure],
        ks: list[Kind | None],
        marked: frozenset[int] = frozenset(),
    ) -> str:
        """`aggregate`'s groups in two stages (ruling 212, #1608 item 7). The
        first computes every measure, a double `SUM` or `AVG` as its engine
        sum and count only. The second computes those measures' checks
        (`sum_checks`) only over the rows of the groups where a sum is not
        finite, NaN included, and is joined back on the keys: where a sum is
        finite its checks cannot fire (`SumOrder.isFinCode`, and the probed
        facts for the orders it has no shape for), so they are NULL there.
        Each value is added once, by the first stage. `level` is the
        aggregate's input with its keys (`g_cols`) and arguments (`m_cols`)."""
        d = self.d
        src, one, two = self.alias(), self.alias(), self.alias()
        a, b = self.alias(), self.alias()
        # A `marked` sum needs no second stage: it is written as stage 1's sum.
        sums = [k for k, ms in enumerate(measures) if ms.fn in ("fsum", "avg") and k not in marked]

        def nd(x: str, y: str) -> str:
            return d.not_distinct(x, y) or f"({x} IS NOT DISTINCT FROM {y})"

        def at(t: str, c: str) -> str:
            return self.ref(t, c)

        # Stage 1: the keys, every other measure as the one-stage form writes
        # it, and each double sum's engine sum and count.
        items = [f"{at(a, c)} AS {c}" for c in g_cols]
        for k, ms in enumerate(measures):
            v = at(a, m_cols[k])
            if k in sums:
                items.append(f"{d.float_sum(v, '')} AS {d.quote(f's{k}')}")
                items.append(f"COUNT({v}) AS {d.quote(f'n{k}')}")
            else:
                shifted = at(a, t_cols[k]) if k in t_cols else None
                with self.without_checks(k in marked):
                    sql = self.measure(ms, v, expr_kind(ms.arg, ks), "", shifted)
                items.append(f"{sql} AS {d.quote(f'x{k}')}")
        keys = [at(a, c) for c in g_cols]
        stage1 = self.select(items, f"{src} AS {a}", f"GROUP BY {', '.join(keys)}" if keys else "")
        # Stage 2: the checks, over the rows of the groups whose sum is not finite.
        bad = " OR ".join(d.not_finite(at(one, d.quote(f"s{k}"))) for k in sums)
        match = " AND ".join([bad and f"({bad})", *(nd(at(one, c), at(b, c)) for c in g_cols)])
        items = [f"{at(b, c)} AS {c}" for c in g_cols]
        for k in sums:
            for name, sql in zip("vwz", self.sum_checks(at(b, m_cols[k])), strict=True):
                items.append(f"{sql} AS {d.quote(f'{name}{k}')}")
        keys = [at(b, c) for c in g_cols]
        rest = f"WHERE EXISTS (SELECT 1 FROM {one} WHERE {match})"
        stage2 = self.select(
            items, f"{src} AS {b}", rest + (f" GROUP BY {', '.join(keys)}" if keys else "")
        )
        # The groups, with the checks joined on.
        on = " AND ".join(nd(at(one, c), at(two, c)) for c in g_cols) or d.bool_lit(True)
        out = [f"{at(one, c)} AS {self.c(j)}" for j, c in enumerate(g_cols)]
        for k in range(len(measures)):
            if k in sums:
                checks = [at(two, d.quote(f"{name}{k}")) for name in "vwz"]
                total, count = at(one, d.quote(f"s{k}")), at(one, d.quote(f"n{k}"))
                sql = self.float_total(measures[k].fn, total, count, checks)
            else:
                sql = at(one, d.quote(f"x{k}"))
            out.append(f"{sql} AS {self.c(len(g_cols) + k)}")
        ctes = (
            f"{src} AS {d.cte_hint(False)}({level}), {one} AS {d.cte_hint(True)}({stage1}), "
            f"{two} AS ({stage2})"
        )
        return f"WITH {ctes} " + self.select(out, f"{one} LEFT JOIN {two} ON {on}")

    def measure(
        self, m: Measure, v: str, kind: Kind | None, o: str, shifted: str | None = None
    ) -> str:
        """`Measure.eval` of the column `v` (NULL where the measure skips a row).
        `shifted`: a `VAR_*`'s values shifted by their group's mean
        (`Dialect.stat_input`), which the engine's variance reads; the checks
        read `v`."""
        d = self.d
        match m.fn:
            case "count":
                return f"COUNT({v})"
            case "black_box":
                row = black_box.AGGREGATES[m.bbox]
                return d.black_box_agg(row, v)
            case "dsum" | "davg":
                if not isinstance(kind, Dec):
                    raise WriterUnsupported(f"{m.fn} of a non-decimal")
                if m.fn == "dsum":
                    return d.decimal_sum(v, dsum_kind(kind))
                return d.decimal_avg(v, kind, davg_kind(kind))
            case "sum":
                return d.int_sum(v)
            case "iavg":
                return d.int_avg(v, "")
            case "bit_and" | "bit_or" | "bit_xor":
                return d.bit_agg(m.fn, v, "")
            case "quantile_cont" | "quantile_disc":
                num, scale = m.q
                digits = str(num).rjust(scale + 1, "0")
                q = f"{digits[: len(digits) - scale]}.{digits[len(digits) - scale :] or '0'}"
                # The engine's own member of a zero (ruling 411): the exact level
                # names a `QUANTILE_CONT` open, and `QUANTILE_DISC` picks one (D45).
                return d.quantile(m.fn == "quantile_cont", v, q)
            case "covar_samp" | "covar_pop" | "corr":
                x, y = d.pair_item(v, 1), d.pair_item(v, 2)
                n = f"COUNT({v})"
                if m.fn == "corr":
                    # Fewer than two pairs, or a side whose values are all equal:
                    # NULL, as the SQL standard says (`corrOf`; DuckDB gives NaN).
                    flat = f"(MIN({x}) = MAX({x}) OR MIN({y}) = MAX({y}))"
                    none = f"({n} < {d.int_lit(2)} OR {flat})"
                else:
                    none = f"{n} <= {d.int_lit(1 if m.fn == 'covar_samp' else 0)}"
                # Finite pairs whose result overflows (#575), kept without
                # guards; an infinite side raises below.
                clean = f"({self.no_nan_count(x)} AND {self.no_nan_count(y)})"
                engine = d.covar(m.fn, v)
                value = self.agg_finite(
                    d.case_when(none, d.null("float"), engine),
                    nan_free=clean,
                    result=d.case_when(none, d.null("float"), d.clamp_stat(m.fn, engine)),
                    stops="corr" if m.fn == "corr" else "covariance",
                )
                if m.fn == "corr" and d.finite:
                    # Where the reference has a number, an engine's NULL is the
                    # statistic of finite values underflowing (#5117), which the clamp
                    # would turn into `-1` (`GREATEST` skips NULL), and a spread or the
                    # product of the two outside `[CORR_SPREAD_MIN, CORR_SPREAD_MAX]` has the
                    # engine's own sums of squares lose their digits or overflow (ruling 520,
                    # #5191): raise, as for NaN, from the data alone.
                    sx, sy = (f"(MAX({z}) - MIN({z}))" for z in (x, y))
                    lo, hi = (
                        d.float_lit(_support.CORR_SPREAD_MIN),
                        d.float_lit(_support.CORR_SPREAD_MAX),
                    )
                    inside = " AND ".join(
                        f"({z} >= {lo} AND {z} <= {hi})" for z in (sx, sy, f"({sx} * {sy})")
                    )
                    value = d.case_when(
                        f"(NOT {none} AND {clean} AND ({d.is_null(engine)} OR NOT ({inside})))",
                        d.raise_(
                            _stops.stop_message(_stops.INFINITE, "corr"),
                            f"MIN({x})",
                            "float",
                            "infinite",
                        ),
                        value,
                    )
                if not d.guards:
                    return value

                # An infinite side makes a deviation `∞ - ∞`, NaN, which no
                # operation creates (#257); NaN sorts above `+∞`, so leave it out.
                def top(z: str) -> str:
                    return f"MAX({d.case_when(d.is_nan(z), d.null('float'), f'ABS({z})')})"

                inf = d.float_lit(math.inf)
                bad = f"({d.float_eq(top(x), inf)} OR {d.float_eq(top(y), inf)})"
                return d.case_when(
                    bad, d.raise_("domain error", f"MIN({x})", "float", "domain"), value
                )
            case "var_samp" | "var_pop" | "std_samp" | "std_pop":
                sample = m.fn.endswith("_samp")
                n = f"COUNT({v})"
                if shifted is None and d.stat_input(v, []) is not None:
                    # A dialect that needs the shift has none for DISTINCT values.
                    raise Unsupported(
                        f"a DISTINCT {m.fn.upper()} of doubles on {d.name}: no shift by the "
                        "mean of distinct values yet (#1023)"
                    )
                engine = d.float_var(m.fn, shifted or v)
                none = f"{n} <= {d.int_lit(1 if sample else 0)}"

                def shape(x: str) -> str:
                    return d.case_when(none, d.null("float"), d.var_nan(v, "", x))

                # Finite values whose variance overflows (#575) or comes out
                # NaN (#4863), kept without guards; an infinity raises below.
                value = self.agg_finite(
                    shape(engine),
                    nan_free=self.no_nan_count(v),
                    result=shape(d.clamp_stat(m.fn, engine)),
                    stops="variance",
                )
                if not d.guards:
                    return value
                # An infinity makes a deviation `∞ - ∞`, NaN, which no operation
                # creates (#257); NaN sorts above `+∞`, so leave it out.
                top = f"MAX({d.case_when(d.is_nan(v), d.null('float'), f'ABS({v})')})"
                bad = d.float_eq(top, d.float_lit(math.inf))
                return d.case_when(
                    bad, d.raise_("domain error", f"MIN({v})", "float", "domain"), value
                )
            case "fsum" | "avg":
                return self.float_total(m.fn, d.float_sum(v, o), f"COUNT({v})", self.sum_checks(v))
        # `Value.le`: strings by code point (no collation), FALSE < TRUE.
        f = "MIN" if m.fn == "min" else "MAX"
        if kind == "bool":
            return d.bool_extreme(f, v, "")
        if kind == "float":
            return d.float_extreme(f, v, "")
        return f"{f}({v})"

    def top_n(
        self,
        src: Rel,
        sort: Sequence[SortKey],
        off: int,
        cnt: int | None,
        n: int,
        ordered: bool,
        keep: frozenset[int] | None = None,
    ) -> str:
        """`Fetch` of an `OrderBy`: the sort and the limit in one SELECT, which
        engines run as a top-N, rather than numbering the whole input first.
        Ties keep their input order (`sort_keys`). The output's ordinal, if
        wanted, numbers the few rows that stay."""
        d = self.d
        a = self.alias()
        ks = kinds(src)
        if any(k.col >= n for k in sort):
            raise WriterUnsupported(
                "a sort key refers to a column beyond its input", hint=MALFORMED_PLAN
            )
        keys = self.sort_keys(a, sort, ks)
        # The ordered output sorts the rows that stay again, by the same keys.
        inner = keep if keep is None or not ordered else keep | {k.col for k in sort}
        items = self.passthrough(a, n, False, keep=inner)
        numbered = not self.tie_free and (self.seq or chain_orders(src))
        if numbered:
            items.append(f"{self.ordinal(a)} AS {d.quote(ORD)}")
        rest = "ORDER BY " + ", ".join(keys)
        if lo := d.limit_offset(off, cnt):
            rest += " " + lo
        top = self.select(items, d.subquery(self.rel(src, numbered), a), rest)
        if not ordered:
            return top
        b = self.alias()
        items = self.passthrough(b, n, False, keep=keep)
        items.append(
            f"{d.row_number(self.order_by(self.sort_keys(b, sort, ks)))} AS {d.quote(ORD)}"
        )
        return self.select(items, d.subquery(top, b))

    def sorted_root(self, root: Rel, names: Sequence[str]) -> str | None:
        """Under a multiset observation, a root that is a sort, or a top-N, under
        column selections: the result sorted by the sort's own keys, where it
        would otherwise number the rows and sort them by the number (#2186).
        Ties are open (`rows="multiset"`), so the keys alone give an order
        `Rel.Allowed` allows. `None` for any other root."""
        cols = list(range(len(names)))
        r = root
        while isinstance(r, Emit) and id(r) not in self.native:
            cols = [r.mapping[j] for j in cols]
            r = r.input
        if id(r) in self.native:
            return None
        d = self.d
        match r:
            case OrderBy(input=src, keys=sort) if sort:
                a = self.alias()
                n = arity(src)
                if any(k.col >= n for k in sort):
                    return None
                inner = self.rel(src, False)
            case Fetch(input=OrderBy(input=src, keys=sort) as o, offset=off, count=cnt) if (
                sort and id(o) not in self.native
            ):
                n = arity(src)
                if any(k.col >= n for k in sort):
                    return None
                # The columns the input was pruned to, and the keys the outer
                # ORDER BY reads (#4492, Y22).
                keep = self.keep(r)
                if keep is not None:
                    keep = keep | {k.col for k in sort}
                inner = self.top_n(src, sort, off, cnt, n, False, keep)
                a = self.alias()
            case _:
                return None
        items = [
            f"{self.ref(a, self.c(j))} AS {d.quote(name)}"
            for j, name in zip(cols, names, strict=True)
        ]
        keys = self.sort_keys(a, sort, kinds(src))
        return self.select(items, d.subquery(inner, a), "ORDER BY " + ", ".join(keys))

    def sort_keys(self, a: str, sort: Sequence[SortKey], ks: list[Kind | None]) -> list[str]:
        """ORDER BY keys for `sortLe sort` over subquery `a`, ties broken by its
        ordinal (Lean's merge sort is stable) unless the caller promised none."""
        keys: list[str] = []
        for k in sort:
            for x, kind in self.sort_exprs(self.ref(a, self.c(k.col)), ks[k.col]):
                keys.append(self.d.sort_key(x, k.desc, k.nulls_first, kind))
        if keys and self.stable:
            keys.append(self.asc(self.ordinal(a)))
        return keys

    def distinct(self, i: Rel, ordered: bool) -> str:
        """`dedup`: rows equal as `Value`s (NULLs equal, one zero and one NaN)
        are one; the first of them stays, in place."""
        d = self.d
        a = self.alias()
        ks = kinds(i)
        n = len(ks)
        keys = [self.ref(a, self.c(j)) for j in range(n)]
        if not ordered:
            # Any row of a group stands for it: they are all the same value.
            return self.select(
                self.passthrough(a, n, False),
                d.subquery(self.rel(i, False), a),
                "GROUP BY " + ", ".join(keys),
            )
        first = d.quote("first")
        part = [d.canon_key(x, k) for x, k in zip(keys, ks, strict=True)]
        over = d.over(part, [self.asc(self.ordinal(a))])
        items = self.passthrough(a, n, True) + [f"{d.row_number(over)} AS {first}"]
        b = self.alias()
        return self.select(
            self.passthrough(b, n, True),
            d.subquery(self.select(items, d.subquery(self.rel(i, True), a)), b),
            f"WHERE {self.ref(b, first)} = {d.int_lit(1)}",
        )

    def window(self, i: Rel, part: tuple, sort: tuple, fns: tuple, ordered: bool) -> str:
        d = self.d
        a = self.alias()
        ks = kinds(i)
        m = len(ks)
        if (
            any(p >= m for p in part)
            or any(k.col >= m for k in sort)
            or any(f.reads and f.col >= m for f in fns)
        ):
            raise WriterUnsupported(
                "window refers to a column beyond its input",
                hint=MALFORMED_PLAN,
            )

        copies = numbers_copies(Window(i, part, sort, fns)) and not ordered
        # `Rel.Allowed` takes one arrangement of the ties for the whole node. Two
        # functions that read it would each see the engine's own, so one inner
        # number fixes it and the node's functions order by that (#1608).
        fixed = not (copies or self.stable or self.tie_free) and sum(map(peer_dependent, fns)) > 1

        def col(j: int) -> str:
            return self.ref(a, self.c(j))

        def order() -> tuple[list[str], list[str], list[str]]:
            """The partition, the sort keys (the peers) and the keys the node orders by."""
            partition = [d.canon_key(col(p), ks[p]) for p in part]
            peers: list[str] = []
            for k in sort:
                for x, kind in self.sort_exprs(col(k.col), ks[k.col]):
                    peers.append(d.sort_key(x, k.desc, k.nulls_first, kind))
            if copies:
                # Any order numbers the copies (some dialects need one).
                # No kind: these are not keys of the plan.
                return partition, peers, [d.sort_key(col(p), False, False) for p in part]
            if self.stable:
                # Lean sorts with a stable merge sort: ties keep their input order.
                return partition, peers, peers + [self.asc(self.ordinal(a))]
            if ordered and not peers and self.tie_free:
                raise WriterUnsupported(
                    "without ORDER BY a window keeps its input's order, which needs ordinals"
                )
            return partition, peers, peers

        partition, peers, keys = order()
        inner = ""
        if fixed:
            tie = d.quote("w")
            src = self.child(i, False)
            inner = self.select(
                [f"{col(j)} AS {self.c(j)}" for j in range(m)]
                + [f"{d.row_number(d.over(partition, keys))} AS {tie}"],
                d.subquery(src, a),
            )
            a = self.alias()
            partition, peers, _ = order()
            keys = [self.asc(self.ref(a, tie))]

        def over() -> str:
            # Written only for the functions that read the row order: a
            # dialect may refuse a window without ORDER BY (Spark's ranking
            # functions need one), and an aggregate over the whole partition
            # has none to give.
            return d.over(partition, keys)

        def whole() -> str:
            return f"OVER ({'PARTITION BY ' + ', '.join(partition) if partition else ''})"

        items = [f"{col(j)} AS {self.c(j)}" for j in range(m)]
        for j, f in enumerate(fns):
            if f.fn == "row_number":
                sql = d.row_number(over())
            elif f.fn in ("lag", "lead"):
                default = self.lit(f.default, ks[f.col])
                fn = d.lag if f.fn == "lag" else d.lead
                sql = fn(col(f.col), f.offset, default, over())
            elif f.fn in ("rank", "dense_rank"):
                sql = f"{f.fn.upper()}() {d.over(partition, peers)}"
            elif f.fn == "ntile":
                # The SQL standard's NTILE (`ntileOf`), as DuckDB, Spark and
                # Snowflake compute it, in the same row order as ROW_NUMBER.
                # A bare literal: the count is a positive constant (`positive`).
                sql = d.ntile(int(f.offset), over())
            elif f.fn in ("percent_rank", "cume_dist"):
                n = f"COUNT(*) {whole()}"
                if f.fn == "percent_rank":
                    r = f"(RANK() {d.over(partition, peers)} - {d.int_lit(1)})"
                    ratio = d.float_div(
                        d.int_to_float(r), d.int_to_float(f"({n} - {d.int_lit(1)})")
                    )
                    sql = d.case_when(f"{n} <= {d.int_lit(1)}", d.float_lit(0.0), ratio)
                else:
                    upto = f"COUNT(*) {d.over(partition, peers)}"
                    sql = d.float_div(d.int_to_float(upto), d.int_to_float(n))
            else:
                exact = f.measure is not None and f.measure.fn in ("count", "sum", "min", "max")
                if f.frame == WHOLE and f.fn == "agg" and exact:
                    # The whole partition, in any order.
                    w = whole()
                elif (self.stable or fixed) and f.frame.range and picks_a_row(f):
                    # The node's arrangement is the ordinal's or the inner
                    # number's, which a RANGE frame's keys alone don't follow.
                    w = self.range_pick(f, partition, keys)
                else:
                    w = self.framed(f.frame, partition, keys, peers, sort, ks, col)
                if f.fn == "agg":
                    assert f.measure is not None
                    # A RANGE frame orders by the sort keys alone: the node's
                    # arrangement only where nothing else fixes the ties.
                    in_order = not (f.frame.range and (self.stable or fixed))
                    sql = self.window_measure(
                        f.measure, col, ks, w, frame_moves(f.frame), keys, in_order
                    )
                elif f.fn == "nth_value":
                    sql = f"NTH_VALUE({col(f.col)}, {f.offset}) {w}"
                else:
                    sql = f"{f.fn.upper()}({col(f.col)}) {w}"
            items.append(f"{sql} AS {self.c(m + j)}")
        if ordered:
            # `windowEval` emits the rows in sort order.
            items.append(f"{d.row_number(self.order_by(keys))} AS {d.quote(ORD)}")
        # Written last, so a refusal in an expression comes before the input's.
        src = inner or self.child(i, self.stable and not copies)
        return self.bound_windows(items, m, a, d.subquery(src, a), ordered)

    def bound_windows(self, items: list[str], m: int, a: str, src: str, ordered: bool) -> str:
        """The window layer `items` over `src` (alias `a`, `m` input columns).
        A function whose guard repeats a window aggregate (an integer `SUM`'s
        overflow check reads it four times) gets each such aggregate once, as
        a column of this layer, and its guard in a layer above (#1608 item 5).
        Every engine computes a window function on every row before the
        expressions around it, so the bound column is what the repeats were."""
        d = self.d
        own = re.compile(rf"\b{re.escape(a)}\.")
        binds: list[tuple[str, str]] = []
        found: dict[int, tuple[str, str, dict[str, str]]] = {}
        for j in range(m, len(items) - (1 if ordered else 0)):
            expr, _, alias = items[j].rpartition(" AS ")
            calls = list(dict.fromkeys(c for c in _window_calls(expr) if expr.count(c) > 1))
            if not calls:
                continue
            names = {}
            for c in calls:
                name = next((n for n, t in binds if t == c), None)
                if name is None:
                    name = d.quote(f"w{len(binds)}")
                    binds.append((name, c))
                names[c] = name
            rest = expr
            for c in sorted(calls, key=len, reverse=True):
                rest = rest.replace(c, "")
            if own.search(rest):
                # It reads an input column outside a window aggregate: unchanged.
                continue
            found[j] = (expr, alias, names)
        if not found:
            return self.select(items, src)
        b = self.alias()
        outer: dict[int, str] = {}
        for j, (expr, alias, names) in found.items():
            for c in sorted(names, key=len, reverse=True):
                expr = expr.replace(c, f"{b}.{names[c]}")
            outer[j] = f"{expr} AS {alias}"
        inner = [it for j, it in enumerate(items) if j not in outer]
        inner += [f"{c} AS {name}" for name, c in binds if any(name in o for o in outer.values())]
        top = []
        for j, it in enumerate(items):
            col = it.rpartition(" AS ")[2]
            top.append(outer.get(j, f"{b}.{col} AS {col}"))
        return self.select(top, d.subquery(self.select(inner, src), b))

    def range_pick(self, f: WinFn, partition: list[str], keys: list[str]) -> str:
        """`OVER (…)` of a function that returns one row's value over a RANGE
        frame, in a node whose ties are arranged by `keys`, the ordinal's or
        the inner number's (ruling 476). The RANGE frame orders by the sort
        keys alone, so which tied row it picks would be the engine's, where
        `ROW_NUMBER` beside it numbers by `keys`.
        Its one exact form is written: FIRST_VALUE, NULLs kept, from UNBOUNDED
        PRECEDING to CURRENT ROW or later, whose frame starts at the
        partition's first row and is never empty, so ROWS from there to the
        row itself, ordered with the ordinal, is the same. The rest is refused."""
        fr = f.frame
        first = f.fn == "first_value" or (
            f.fn == "agg" and f.measure is not None and f.measure.fn == "first"
            and f.measure.filter is None
        )  # fmt: skip
        reaches_row = fr.hi[0] in ("unbounded", "following") or fr.hi[1] == 0
        if first and fr.lo[0] == "unbounded" and reaches_row:
            spec = "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW"
            return self.d.over_frame(partition, keys, spec)
        name = f.measure.fn if f.fn == "agg" and f.measure is not None else f.fn
        raise WriterUnsupported(
            f"{name} over a RANGE frame whose sort keys can tie, beside a function that "
            'reads the order of the ties or under rows="sequence": the frame orders by '
            "the keys alone, so the row it picks among ties is the engine's",
            hint="use a ROWS frame: a fill-forward such as LAST_VALUE(x IGNORE NULLS) OVER "
            "(ORDER BY ts) is ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW; or sort by "
            "keys that are unique together",
        )

    def framed(
        self,
        fr: Frame,
        partition: list[str],
        keys: list[str],
        peers: list[str],
        sort: tuple,
        ks: list[Kind | None],
        col: Callable[[int], str],
    ) -> str:
        """`OVER (…)` with the frame `fr`: ROWS frames order ties by the
        ordinal, as Lean's stable sort; RANGE frames by the keys alone."""
        d = self.d
        order = peers if fr.range else keys
        if fr.range and any(b[0] != "unbounded" and b[1] != 0 for b in (fr.lo, fr.hi)):
            if self.tie_free is False and len(peers) != 1:
                raise WriterUnsupported("RANGE frames with offsets need one sort key")
            k = sort[0]
            if (kind := ks[k.col]) in ("int", "time") and (
                key := d.range_key(col(k.col), kind)
            ) is not None:
                order = [d.sort_key(key, k.desc, k.nulls_first, "int")]

        def bound(b: tuple[str, int], lower: bool) -> str:
            side, k = b
            if side == "unbounded":
                return "UNBOUNDED PRECEDING" if lower else "UNBOUNDED FOLLOWING"
            if k == 0:
                return "CURRENT ROW"
            word = "PRECEDING" if side == "preceding" else "FOLLOWING"
            if fr.range:
                kind = ks[sort[0].col]
                if kind in ("time", "instant"):
                    return f"{d.interval_lit(k)} {word}"
                if kind == "date":
                    return f"{d.day_interval(k)} {word}"
            return f"{k} {word}"

        unit = "RANGE" if fr.range else "ROWS"
        spec = f"{unit} BETWEEN {bound(fr.lo, True)} AND {bound(fr.hi, False)}"
        return d.over_frame(partition, order, spec)

    def window_measure(
        self,
        m: Measure,
        col: Callable[[int], str],
        ks: list[Kind | None],
        w: str,
        moving: bool,
        keys: list[str],
        in_order: bool = True,
    ) -> str:
        """`Measure.eval` over the frame `w` (the argument is a column or a
        constant, `Parse.issueFree`); `moving`: rows leave the frame
        (`frame_moves`); `keys`: the node's order of its rows; `in_order`:
        `w`'s own ORDER BY is `keys`."""
        d = self.d
        v = self.expr(m.arg, col, ks, None)
        # A window measure's only filter is `NOT arg IS NULL` (ruling 353): a no-op for the
        # aggregates that skip NULLs, and `IGNORE NULLS` for `first` and `last`.
        skip = m.filter is not None
        if skip and m.filter != _skip_nulls(m.arg):
            raise WriterUnsupported("a window measure's filter other than NOT arg IS NULL")
        match m.fn:
            case "count":
                return f"COUNT({v}) {w}"
            case "sum":
                return d.window_int_sum(v, w)
            case "iavg":
                return d.int_avg(v, w)
            case "bit_and" | "bit_or" | "bit_xor":
                return d.bit_agg(m.fn, v, w)
            case "dsum":
                a = expr_kind(m.arg, ks)
                if not isinstance(a, Dec):
                    raise WriterUnsupported("dsum of a non-decimal")
                return d.decimal_window_sum(v, w, dsum_kind(a))
            case "var_samp" | "var_pop" | "std_samp" | "std_pop":
                return self.window_var(m.fn, v, w)
            case "fsum" | "avg":
                # The engine's own `SUM` (D25): within the plan's bound of
                # `floatSumCR` for the input's row cap, each frame being some
                # of its rows (`Epsilon.winSrcs`, #1032).
                # The grouped checks over the frame (`float_total`): both
                # infinities in a frame are a domain error there too (#4492, Y6).
                total = d.window_float_sum(v, w, moving)
                return self.float_total(m.fn, total, f"COUNT({v}) {w}", self.sum_checks(v, w))
            case "first" | "last":
                return d.window_pick(m.fn, v, w, ignore_nulls=skip)
            case "string_agg":
                return d.window_string_agg(v, d.str_lit(m.sep), keys, w, in_order)
        f = "MIN" if m.fn == "min" else "MAX"
        if expr_kind(m.arg, ks) == "bool":
            return d.bool_extreme(f, v, w)
        if expr_kind(m.arg, ks) == "float":
            return d.float_extreme(f, v, w)
        return f"{f}({v}) {w}"

    def window_var(self, fn: str, v: str, w: str) -> str:
        """`varOf` over the frame `w` (D30): the engine's own `VAR_*` or
        `STDDEV_*`, clamped (`Stat.clamp_near`). The plan states no bound for
        it, so a run is tested (#1032). NULL for no values or a sample of one,
        NaN for a NaN, and raising for an infinity as the aggregate does."""
        d = self.d
        sample = fn.endswith("_samp")
        name = ("STDDEV_" if fn.startswith("std") else "VAR_") + ("SAMP" if sample else "POP")
        engine = f"{name}({v}) {w}"
        none = f"COUNT({v}) {w} <= {d.int_lit(1 if sample else 0)}"

        def shape(x: str) -> str:
            return d.case_when(none, d.null("float"), d.var_nan(v, w, x))

        value = self.agg_finite(
            shape(engine),
            nan_free=self.no_nan_count(v, w),
            result=shape(d.clamp_stat(fn, engine)),
            stops="variance",
        )
        if not d.guards:
            return value
        # An infinity makes a deviation `∞ - ∞`, NaN, which no operation
        # creates (#257); NaN sorts above `+∞`, so leave it out.
        top = f"MAX({d.case_when(d.is_nan(v), d.null('float'), f'ABS({v})')}) {w}"
        bad = d.float_eq(top, d.float_lit(math.inf))
        return d.case_when(bad, d.raise_("domain error", f"MIN({v}) {w}", "float", "domain"), value)

    def sort_exprs(self, x: str, kind: Kind | None) -> list[tuple[str, Kind | None]]:
        """Expressions (and their kinds) that sort like `Value.le` on a column,
        NULL exactly when the value is NULL."""
        key = self.d.canon_key(x, kind)
        if kind != "float" or self.d.nan_orders:
            return [(key, kind)]
        return [(self.d.float_rank(x), "int"), (key, "float")]

    def check_refs(self, e: Expr, n: int) -> None:
        match e:
            case Field(index=i):
                if i >= n:
                    raise WriterUnsupported(
                        f"field reference ${i} is out of range (the input has {n} columns)",
                        hint=MALFORMED_PLAN,
                    )
            case Un(arg=a):
                self.check_refs(a, n)
            case Bin(left=a, right=b):
                self.check_refs(a, n)
                self.check_refs(b, n)
            case If(cond=c, then=t, orelse=o):
                for x in (c, t, o):
                    self.check_refs(x, n)
            case DecOp(args=args):
                for x in args:
                    self.check_refs(x, n)

    # Expressions

    def lit(self, lit: Lit, ctx: Kind | None) -> str:
        d = self.d
        v, k = lit.value, lit.kind
        if v is None:
            return d.null(k or ctx)
        if isinstance(k, Lst):
            return d.list_lit([self.lit(Lit(x, k.elem), k.elem) for x in v], k)
        match k:
            case "bool":
                return d.bool_lit(v)
            case "str":
                return d.str_lit(v)
            case "float":
                return d.float_lit(v)
        if not I64_MIN <= v <= I64_MAX:
            raise WriterUnsupported(
                f"integer constant {v} does not fit in 64 bits", hint=RANGE_HINT
            )
        match k:
            case "time":
                return d.timestamp_lit(v)
            case "instant":
                return d.to_instant(d.timestamp_lit(v))
            case "date":
                return d.date_lit(v)
            case "tod":
                return d.time_of_day_lit(v)
            case "interval":
                return d.interval_lit(v)
        return d.int_lit(v)

    def join_condition(
        self, r: Join | Semi, col: Callable[[int], str], ks: list[Kind | None]
    ) -> str:
        """The condition of the join or `EXISTS` `r`: `terms` with those of `_stay`."""
        cols = [*_sources(r.left, self.sources), *_sources(r.right, self.sources)]
        return self.terms(r.on, col, ks, _stay(r.on, arity(r.left), cols))

    def terms(
        self, on: Expr, col: Callable[[int], str], ks: list[Kind | None], stay: set[int]
    ) -> str:
        """The condition `on` of a filter, a join or an `EXISTS`, each of which keeps a row
        only when it is TRUE: the conjuncts of `stay` as they stand, and any other as the
        dialect's `join_term`."""

        def write(e: Expr) -> str:
            if isinstance(e, Bin) and e.op == "and":
                with self.binding(False):
                    return self.d.and3(write(e.left), write(e.right))
            sql = self.expr(e, col, ks, "bool")
            return sql if id(e) in stay else self.d.join_term(sql)

        return write(on)

    @contextmanager
    def binding(self, on: bool) -> Iterator[None]:
        """Write operands that are evaluated on every row only where `on`, and only where
        what holds them is (`bind_on`)."""
        old, self.bind_on = self.bind_on, self.bind_on and on
        try:
            yield
        finally:
            self.bind_on = old

    def expr(
        self, e: Expr, ref: Callable[[int], str], cols: list[Kind | None], ctx: Kind | None
    ) -> str:
        if self.shared and (sql := self.shared.get((ref, self.numbers.of(e)))) is not None:
            return sql
        with self.binding(_reads_all(e)), self.sharing(e, ref, cols):
            return self.written(e, ref, cols, ctx)

    @contextmanager
    def sharing(
        self, e: Expr, ref: Callable[[int], str], cols: list[Kind | None]
    ) -> Iterator[None]:
        """Write the `CASE` `e` with each operand that its condition computes and an arm
        repeats written, and bound (`bind`), once: `abs`, `COALESCE` and `NULLIF` are such
        cases. Its condition is evaluated wherever the `CASE` is, so the arms may read the
        column."""
        old = self.shared
        if isinstance(e, If) and self.bind_on and self.binds is not None:
            for x in self.numbers.repeated(e):
                if (k := expr_kind(x, cols)) is not None and not _says_nothing(x):
                    sql = self.bind(self.expr(x, ref, cols, k))
                    self.shared = {**self.shared, (ref, self.numbers.of(x)): sql}
        try:
            yield
        finally:
            self.shared = old

    def written(
        self, e: Expr, ref: Callable[[int], str], cols: list[Kind | None], ctx: Kind | None
    ) -> str:
        """`expr`, each of whose operands is evaluated where `bind_on` says so."""
        d = self.d

        def go(x: Expr, k: Kind | None = None) -> str:
            return self.expr(x, ref, cols, k)

        def kind(x: Expr) -> Kind | None:
            return expr_kind(x, cols)

        if ctx and _innermost(ctx) and _says_nothing(e) and kind(e) not in (None, ctx):
            e = _typed(e, ctx)
        match e:
            case Lit():
                return self.lit(e, ctx)
            case Field(index=i):
                return ref(i)
            case DecOp():
                return self.decimal(e, ref, cols)
            case Un(op="dtrunc", arg=a):
                return d.decimal_to_int(go(a, kind(a)))
            case Un(op="dtof", arg=a):
                return d.decimal_to_float(go(a, kind(a)))
            case Un(op="dtext", arg=a, digits=p, param=s):
                return d.decimal_to_str(go(a, kind(a)), p, int(s))
            case Un(op="not", arg=a):
                return d.not3(go(a, "bool"))
            case Un(op="raise", arg=a, param=msg):
                return d.raise_always(msg, go(a, kind(a)), ctx or "int", raised_issue(msg))
            case Un(op="is_null", arg=a):
                return d.is_null(go(a))
            case Un(op="neg", arg=a):
                if kind(a) == "interval":
                    return d.interval_sub(d.interval_lit(0), go(a))
                return d.int_neg(self.int_operand(a, ref, cols, "negation"))
            case Un(op="itof", arg=a):
                return d.int_to_float(self.int_operand(a, ref, cols, "CAST to DOUBLE"))
            case Un(op="fwiden", arg=a):
                return d.cast(self.float_operand(a, ref, cols), "float")
            # Values stay raw: a `-0.0` is the reference's too (D31), and the
            # engine's identity boundaries treat the two zeros as one.
            case Un(op="fneg", arg=a):
                return d.float_neg(self.float_operand(a, ref, cols))
            case Un(op="fabs", arg=a):
                return d.float_abs(self.float_operand(a, ref, cols))
            case Un(op="ffloor" | "fceil" | "fround" as op, arg=a):
                f = {"ffloor": d.float_floor, "fceil": d.float_ceil, "fround": d.float_round}[op]
                return f(self.float_operand(a, ref, cols))
            case Un(op="froundEven", arg=a):
                return d.float_round_even(self.float_operand(a, ref, cols))
            case Un(op="froundTo", arg=a, digits=digits):
                return d.float_round_to(self.float_operand(a, ref, cols), digits)
            case Un(op="ftoi", arg=a):
                return d.float_to_int(self.float_operand(a, ref, cols))
            case Un(op="ftoi_or_null", arg=a):
                return d.float_to_int_or_null(self.float_operand(a, ref, cols))
            case Un(op="narrow_or_null", arg=a, digits=bits):
                return d.narrow_or_null(self.int_operand(a, ref, cols, "TRY_CAST to INT"), bits)
            case Un(op="narrow", arg=Un(op="dtrunc", arg=b), digits=bits) if (
                w := d.decimal_to_wide(go(b, kind(b)))
            ) is not None:
                # The range check is narrow's own, on the 128-bit value, and the cast to
                # BIGINT after it cannot fail (ruling 284's X2).
                return d.cast(self.narrowed(w, bits), "int")
            case Un(op="narrow", arg=a, digits=bits):
                return self.narrowed(self.int_operand(a, ref, cols, "CAST to INT"), bits)
            case Un(op="itos", arg=a):
                return d.int_to_str(self.int_operand(a, ref, cols, "CAST to VARCHAR"))
            case Un(op="fit", arg=Un(op="neg", arg=a), digits=bits, param=mode):
                x = self.int_operand(a, ref, cols, "negation")
                # The exact result, in 128 bits, is the template's argument.
                low = d.lowered(f"fit:{mode}:{bits}", [f"(- CAST({x} AS HUGEINT))"], "int")
                return low if low is not None else d.fit_int(mode, bits, "-", [x])
            case Un(op="fit", arg=Bin(op=op, left=a, right=b), digits=bits, param=mode):
                sym = {"add": "+", "sub": "-", "mul": "*"}[op]
                xs = [self.int_operand(e, ref, cols, "arithmetic") for e in (a, b)]
                exact = f"(CAST({xs[0]} AS HUGEINT) {sym} {xs[1]})"
                low = d.lowered(f"fit:{mode}:{bits}", [exact], "int")
                return low if low is not None else d.fit_int(mode, bits, sym, xs)
            case Bin(op="and" | "or" as op, left=a, right=b):
                f = d.and3 if op == "and" else d.or3
                return f(go(a, "bool"), go(b, "bool"))
            case Un(op="fmath", arg=a, param=name):
                x = self.float_operand(a, ref, cols)
                if (low := d.lowered(f"fmath:{name}", [x], "float")) is not None:
                    sql = low
                else:
                    sql = self.domain(x, self.domain_error(name, x), d.fn(name, x))
                # Only `exp` of a finite double overflows (`UnFn.infIssue`).
                return self.finite(sql, [x]) if name == "exp" else sql
            case Bin(op="fatan2", left=a, right=b):
                y, x = self.float_operand(a, ref, cols), self.float_operand(b, ref, cols)
                if (low := d.lowered("fatan2", [y, x], "float")) is not None:
                    return low
                # A zero `y` with `x <= 0` raises (`atan2?`, D76): there the
                # result would tell the two zeros apart.
                zero = d.float_lit(0.0)
                bad = f"({d.float_eq(y, zero)} AND NOT {d.float_lt(zero, x)} AND NOT {d.is_nan(x)})"
                return self.domain(y, bad, d.fn("atan2", y, x))
            case Bin(op="flogb", left=a, right=b):
                x, base = self.float_operand(a, ref, cols), self.float_operand(b, ref, cols)
                zero, inf = d.float_lit(0.0), d.float_lit(math.inf)
                # `∞ / ∞` is NaN: both `+∞` raises too (#4441 W3).
                bad = (
                    f"(NOT {d.float_lt(zero, x)} OR NOT {d.float_lt(zero, base)} "
                    f"OR {d.float_eq(base, d.float_lit(1.0))} "
                    f"OR ({d.float_eq(x, inf)} AND {d.float_eq(base, inf)}))"
                )
                # `Expr.issues` reads a call with both arguments present: a NULL in either
                # makes the result NULL before the domain is looked at (#1990).
                bad = d.case_when(d.or3(d.is_null(x), d.is_null(base)), d.bool_lit(False), bad)
                return self.domain(x, bad, d.float_logb(x, base))
            case Bin(op="bit", left=a, right=b, param=name):
                sa, sb = (self.bind(self.int_operand(e, ref, cols, name)) for e in (a, b))
                if (low := d.lowered(f"bit:{name}", [sa, sb], "int")) is not None:
                    return low
                sql = d.fn(name, sa, sb)
                if "shift" not in name:
                    return sql
                # Only a shift of an integer raises (`BinFn.issue`): `NULL >> -1` is NULL.
                bad = f"({sa} IS NOT NULL AND ({sb} < {d.int_lit(0)} OR {sb} > {d.int_lit(63)}))"
                return self.domain(sb, bad, sql, "int")
            case Bin(
                op="fadd" | "fsub" | "fmul" | "fdiv" | "fdivIeee" | "fmod" | "fpow" as op,
                left=a,
                right=b,
            ):
                # IEEE division raises where `/` does, by a zero too (D76): one case.
                op = "fdiv" if op == "fdivIeee" else op
                f = {
                    "fadd": d.float_add,
                    "fsub": d.float_sub,
                    "fmul": d.float_mul,
                    "fdiv": d.float_div,
                    "fmod": d.float_mod,
                    "fpow": d.float_pow,
                }[op]
                sa, sb = self.float_operand(a, ref, cols), self.float_operand(b, ref, cols)
                # The operands that may be `±∞` or NaN: not a finite constant.
                unknown = [x for x, e in ((sa, a), (sb, b)) if _float_lit(e) is None]
                # Where an operand rules out a new NaN (a finite constant),
                # the template's guard could not fire: the operator alone.
                plain = _nan_ruled_out(op, a, b) and op not in ("fdiv", "fmod")
                consts = [_float_lit(a), _float_lit(b)]
                # A finite number divided by a constant of at least 1 in size, or
                # multiplied by one of at most 1, has no larger magnitude: no overflow
                # (`BinFn.shrinks_fin`). Nor divided by an integer as a double: zero
                # raises first, and any other is at least 1 in size
                # (`Expr.mayInfBin_sound`, #1787).
                shrinks = (
                    (op == "fdiv" and abs(consts[1] or 0.0) >= 1.0)
                    or (op == "fmul" and any(c is not None and abs(c) <= 1.0 for c in consts))
                    or (op == "fdiv" and isinstance(b, Un) and b.op == "itof")
                )
                if not plain and (low := d.lowered(op, [sa, sb], "float", consts)) is not None:
                    if op == "fmod" or shrinks:
                        return low
                    return self.finite(low, unknown)
                sql = f(sa, sb)
                if op != "fmod" and not shrinks:
                    # `fmod` is exact: it never overflows. The finite check is
                    # `d.finite`'s, which `guards=False` keeps (#4359, U28).
                    sql = self.finite(sql, unknown)
                if not d.guards:
                    return sql
                if not _nan_ruled_out(op, a, b):
                    sql = self.domain(sa, self.nan_case(op, sa, sb), sql)
                if op != "fdiv":
                    return sql
                # `on_division_by_zero` = ERROR (`BinFn.issue`); `NULL / 0.0` is NULL.
                zero = f"({sa} IS NOT NULL AND {sb} = {d.float_lit(0.0)})"
                return d.case_when(
                    zero, d.raise_("division by zero", sb, "float", "divByZero"), sql
                )
            case Bin(op="add" | "sub" | "mul" as op, left=a, right=b):
                return self.arith(op, a, b, ref, cols)
            case Bin(op="idiv" | "imod" as op, left=a, right=b):
                what = "division" if op == "idiv" else "remainder"
                sa = self.int_operand(a, ref, cols, what)
                sb = self.int_operand(b, ref, cols, what)
                consts = [_int_lit(a), _int_lit(b)]
                if not consts[1]:
                    # The guards against a zero repeat both.
                    sa, sb = self.bind(sa), self.bind(sb)
                if (low := d.lowered(op, [sa, sb], "int", consts)) is not None:
                    return low
                k = consts[1]
                if isinstance(k, int) and k != 0:
                    # A constant divisor other than 0 needs no zero guard, which
                    # would repeat the dividend: nested, as the lift's calendar
                    # arithmetic nests them, the SQL grows exponentially.
                    if op == "idiv":
                        return d.trunc_div(sa, sb)
                    return d.int_mul(sa, d.int_lit(0)) if k == -1 else d.trunc_mod(sa, sb)
                return d.int_div(sa, sb) if op == "idiv" else d.int_mod(sa, sb)
            case Bin(op="ipow", left=a, right=b):
                if isinstance(b, Lit) and b.value is None:
                    return d.null("int")
                sa = self.int_operand(a, ref, cols, "POWER")
                if isinstance(b, Lit) and isinstance(b.value, int) and b.kind == "int":
                    return d.int_pow(sa, b.value)
                return d.int_pow_var(sa, self.int_operand(b, ref, cols, "POWER"))
            case Bin(op="pair", left=a, right=b):
                return d.pair(go(a, "float"), go(b, "float"))
            case Bin(op="greatest" | "least" as op, left=a, right=b):
                # Skipping NULLs, by the order `lt` has: the engines' own
                # `GREATEST`/`LEAST` (NaN above everything, the first on a tie).
                ka, kb = kind(a), kind(b)
                k = (kb or ka) if _says_nothing(a) else (ka or kb)
                d.require_ordered(k)
                if isinstance(ka, Dec) or isinstance(kb, Dec):
                    d.decimal_pair(op.upper(), ka, kb)
                ca = ka if isinstance(ka, Dec) else k
                cb = kb if isinstance(kb, Dec) else k
                sa, sb = go(a, ca), go(b, cb)
                return d.greatest(sa, sb) if op == "greatest" else d.least(sa, sb)
            case Bin(op="eq" | "lt" as op, left=a, right=b) if isinstance(
                kind(a), Dec
            ) or isinstance(kind(b), Dec):
                # Decimals compare exactly at any scales, and with integers (#27).
                sa, sb = go(a, kind(a)), go(b, kind(b))
                return d.decimal_compare(op, sa, kind(a), sb, kind(b), (_literal(a), _literal(b)))
            case Bin(op="eq" | "lt" as op, left=a, right=b):
                ka, kb = kind(a), kind(b)
                k = ka or kb
                if ka is not None and kb is not None and ka != kb:
                    raise Unsupported(f"comparison of {ka} with {kb}; cast one side first")
                if op == "lt":
                    d.require_ordered(k)
                sa, sb = go(a, k), go(b, k)
                if k == "float":
                    return d.float_eq(sa, sb) if op == "eq" else d.float_lt(sa, sb)
                return d.eq(sa, sb) if op == "eq" else d.lt(sa, sb)
            case If(cond=c, then=t, orelse=o):
                c = _decided(c)
                if isinstance(c, Lit) and c.kind == "bool":
                    return go(t if c.value else o, kind(e) or ctx)
                if (ab := _null_safe_eq(e)) is not None and kind(ab[0]) == kind(ab[1]):
                    k = kind(ab[0])
                    if (sql := d.not_distinct(go(ab[0], k), go(ab[1], k))) is not None:
                        return sql
                k = kind(e) or ctx
                cond = go(c, "bool")
                with self.arm(cond, True):
                    then = go(t, k)
                with self.arm(cond, False):
                    return d.case_when(cond, then, go(o, k))
        for case in EXPRS:
            if (sql := case(self, e, ref, cols, ctx)) is not None:
                return sql
        raise WriterUnsupported(
            f"unsupported expression {e!r}",
            hint=MALFORMED_PLAN,
        )

    def decimal(self, e: DecOp, ref: Callable[[int], str], cols: list[Kind | None]) -> str:
        """A decimal operation (#27) as the dialect computes it exactly."""
        d = self.d
        k = Dec(e.p, e.s)
        if e.op == "lit":
            return d.decimal_lit(e.value, k)
        xs = [self.expr(a, ref, cols, expr_kind(a, cols)) for a in e.args]
        match e.op, xs:
            case ("add" | "sub" | "mul") as op, [a, b]:
                ka = expr_kind(e.args[0], cols)
                sa = ka.s if isinstance(ka, Dec) else 0
                kb = expr_kind(e.args[1], cols)
                if ka is None or kb is None:
                    raise WriterUnsupported(
                        f"decimal {op} of an operand of unknown type",
                        hint=MALFORMED_PLAN,
                    )
                return d.decimal_arith(
                    {"add": "+", "sub": "-", "mul": "*"}[op], a, b, sa, k, (ka, kb)
                )
            case "neg", [a]:
                return d.decimal_neg(a, k)
            case "abs", [a]:
                return d.decimal_abs(a, k)
            case "cast", [a]:
                return d.decimal_cast(a, k, expr_kind(e.args[0], cols))
            case "div", [a, b]:
                ka, kb = expr_kind(e.args[0], cols), expr_kind(e.args[1], cols)
                if isinstance(kb, Dec) and kb.p > 18:
                    # The writers' quotient holds the divisor and its remainder in
                    # 64 bits beside the scale step (#2824).
                    raise WriterUnsupported(
                        f"decimal division by a DECIMAL({kb.p}, {kb.s}), which can pass 64 bits",
                        hint="cast the divisor to BIGINT or to 18 digits",
                    )
                return d.decimal_div(a, b, ka.s if isinstance(ka, Dec) else 0, k)
            case "mod", [a, b]:
                # An integer literal at its own digits, as the types count it
                # (D79): as a BIGINT, DuckDB computes the `%` in DOUBLE (#4359, U4).
                a, b = (
                    d.decimal_lit(x.value, Dec(len(str(abs(x.value))), 0))
                    if isinstance(x, Lit) and x.kind == "int" and type(x.value) is int
                    else s
                    for x, s in zip(e.args, (a, b), strict=True)
                )
                return d.decimal_mod(a, b, k)
        raise WriterUnsupported(f"decimal {e.op} of {len(xs)} arguments")

    def operand(
        self, e: Expr, want: Kind, ref: Callable[[int], str], cols: list[Kind | None], what: str
    ) -> str:
        """`e` as a value of kind `want` (an untyped NULL is one too)."""
        k = expr_kind(e, cols)
        if k != want and not (isinstance(e, Lit) and e.value is None):
            raise WriterUnsupported(
                f"{what} needs a {want} value, not {k or 'one of unknown type'}"
            )
        # The guards repeat it: it is computed once.
        return self.bind(self.expr(e, ref, cols, want))

    def substring(self, s: str, a: str, n: int | None) -> str:
        """`Text.substr`: the characters at 1-based positions `a … a+n-1` that
        exist. Engines count a start below 1 differently (from the end, or
        not at all), so only starts ≥ 1 reach them."""
        d = self.d
        one = d.int_lit(1)
        null = d.null("str")
        if n == 0:
            return d.case_when(f"({s} IS NULL OR {a} IS NULL)", null, d.str_lit(""))
        if n is None:
            return (
                f"(CASE WHEN {a} IS NULL THEN {null} WHEN {a} >= {one} "
                f"THEN {d.substring(s, a, None)} ELSE {s} END)"
            )
        # No string has 2^62 characters; `a + (n - 1)` cannot overflow for `a < 1`.
        m = min(n, 2**62)
        rest = f"GREATEST({a} + {d.int_lit(m - 1)}, {d.int_lit(0)})"
        return (
            f"(CASE WHEN {a} IS NULL THEN {null} WHEN {a} >= {one} "
            f"THEN {d.substring(s, a, d.int_lit(m))} ELSE {d.substring(s, one, rest)} END)"
        )

    def date_trunc(self, unit: str, ts: str) -> str:
        """`Time.trunc`. To a week or longer it raises outside the portable profile's
        timestamps (`Issue.overflow`, D32). To a day or less it wraps below
        -2⁶³ µs, which no engine's timestamps reach. Truncation keeps the order
        and leaves the portable profile's first instant, a Monday's midnight that
        starts its month, quarter and year, as it is: the result is below it
        just where `ts` is, so the check reads `ts` alone (#1608 item 10). This
        holds for the units the model has, which stop at a year; a decade or a
        century would break it (DuckDB's decade of year 1 is year 0)."""
        d = self.d
        t = d.date_trunc(unit, ts)
        if unit not in ("week", "month", "quarter", "year") or not d.guards:
            return t
        lo, hi = d.timestamp_lit(TS_MIN), d.timestamp_lit(TS_MAX)
        fail = d.raise_(f"date_trunc to a {unit} {OUTSIDE_TS}", ts, "time", "overflow")
        return d.case_when(f"({ts} > {hi} OR {ts} < {lo})", fail, t)

    def ts_sum(self, ts: str, us: str, sub: bool, r: str) -> str:
        """`r`, the timestamp `ts ± us` (`us` a count of microseconds), raising
        where the sum leaves ±(2⁶³ − 2) µs or the count subtracted is −2⁶³ (D82).
        DuckDB raises at two of those counts and Spark holds them as values, so
        the check is written for both."""
        d = self.d
        if not d.guards:
            return r
        # In 20 digits, so that the sum itself never overflows before the check.
        # A dialect without decimals keeps the BIGINT sum, which its engine may
        # overflow before the check: DuckDB and Spark have decimals, and a new
        # dialect without them needs a wide sum of its own here.
        wide = (lambda x: d.cast(x, Dec(20, 0))) if d.decimals else (lambda x: x)
        total = f"({wide(d.time_micros(ts))} {'-' if sub else '+'} {wide(us)})"
        lo, hi = d.int_lit(TS_COUNT_MIN), d.int_lit(TS_COUNT_MAX)
        cond = f"{total} NOT BETWEEN {lo} AND {hi}"
        if sub:
            # Only of a timestamp (`Issue`'s `.time`): NULL minus the least
            # count is NULL (#4492, Y36).
            least = f"({us}) = {d.int_lit(TS_COUNT_MIN - 2)}"
            cond = f"({ts} IS NOT NULL AND {least}) OR {cond}"
        fail = d.raise_("a timestamp past ±(2⁶³ − 2) microseconds", ts, "time", "wraps")
        return d.case_when(f"({cond})", fail, r)

    def ts_interval(self, ts: str, iv: str, sub: bool, r: str) -> str:
        """`ts_sum` of a timestamp and an interval, counted in microseconds
        (`Dialect.interval_micros`): every dialect checks `ts ± iv` (#4492 Y15)."""
        return self.ts_sum(ts, self.d.interval_micros(iv), sub, r)

    def ts_only(self, ts: str, r: str, what: str, kind: Kind) -> str:
        """`r`, raising where the timestamp `ts` is outside the portable profile's
        timestamps (D32)."""
        d = self.d
        if not d.guards:
            return r
        lo, hi = d.int_lit(TS_MIN), d.int_lit(TS_MAX)
        fail = d.raise_(f"{what} {OUTSIDE_TS}", ts, kind, "overflow")
        return d.case_when(f"({d.time_micros(ts)} NOT BETWEEN {lo} AND {hi})", fail, r)

    def strftime(self, ts: str, fmt: str) -> str:
        """`Time.strftime`, from `date_part`s: `%Y` padded to four digits (the
        portable profile's years are 0001 to 9999, D32)."""
        d = self.d

        def part(p: str, width: int) -> str:
            return d.zero_pad(d.date_part(p, ts), width)

        year = d.zero_pad(d.date_part("year", ts), 4)
        pieces = {
            "%Y": year, "%m": part("month", 2), "%d": part("day", 2), "%H": part("hour", 2),
            "%M": part("minute", 2), "%S": part("second", 2), "%j": part("doy", 3),
        }  # fmt: skip
        pieces["%F"] = f"{year} || '-' || {pieces['%m']} || '-' || {pieces['%d']}"
        pieces["%T"] = f"{pieces['%H']} || ':' || {pieces['%M']} || ':' || {pieces['%S']}"
        tokens = parse_format(fmt) or []
        out = [pieces.get(t, d.str_lit("%" if t == "%%" else t)) for t in tokens]
        text = "(" + " || ".join(out or [d.str_lit("")]) + ")"
        if not any(t in pieces for t in tokens):
            # A format without a field reads no part of `ts`: its text is a constant,
            # which must still be NULL for a NULL timestamp (#2837).
            return d.case_when(f"{ts} IS NULL", d.null("str"), text)
        return text

    def date_range(
        self,
        x: str,
        f: Callable[[str], str],
        lo: int,
        hi: int,
        what: str,
        *,
        decided: tuple[int, int] | None = None,
    ) -> str:
        """`rangeIssue`: the DATE `f(x)`, raising unless `x` and it are within
        `[lo, hi]` days. `f` sees only dates in range, so the engine's own range
        errors cannot come first. `decided` is the range of `x` for which both
        are in range, where the caller knows it (#1608 item 10): then one
        comparison of `x` checks both, and the result is not computed twice."""
        d = self.d
        if not d.guards:
            return f(x)
        fail = d.raise_(f"{what} {OUTSIDE_DATES}", x, "date", "overflow")
        if decided is not None:
            a, b = d.int_lit(decided[0]), d.int_lit(decided[1])
            r = f(f"(CASE WHEN {d.date_days(x)} BETWEEN {a} AND {b} THEN {x} END)")
            # NULL (so not raising) where `x` is NULL.
            return d.case_when(f"({d.date_days(x)} NOT BETWEEN {a} AND {b})", fail, r)
        lo_, hi_ = d.int_lit(lo), d.int_lit(hi)
        r = f(f"(CASE WHEN {d.date_days(x)} BETWEEN {lo_} AND {hi_} THEN {x} END)")
        # NULL (so not raising) where `x` or the result is NULL.
        bad = (
            f"({d.date_days(x)} NOT BETWEEN {lo_} AND {hi_} "
            f"OR {d.date_days(r)} NOT BETWEEN {lo_} AND {hi_})"
        )
        return d.case_when(bad, fail, r)

    def ascii_only(
        self, x: str, value: str, what: str, kind: Kind = "str", *, classes: bool = False
    ) -> str:
        """`value`, a black box of the string `x` that the engine computes as
        Rust does on ASCII text only, or an error where `x` is not ASCII
        (#70). With `classes` (a regular expression with `\\w`, `\\d`, `\\s`
        or `\\b`), the vertical tab is out too, where Rust's `\\s` and RE2's
        differ: `Text.classesDiffer`, and the same predicate as
        `ascii_text`. The issue is `Issue.nonAscii`: the report lists it, and
        a plan whose text is declared ASCII has it proved away."""
        d = self.d
        fail = d.raise_(f"{what} of non-ASCII text differs between engines", x, kind, "nonAscii")
        return d.case_when(f"(NOT {ascii_text(d, x, classes)})", fail, value)

    def case_only(self, x: str, value: str, which: Literal["upper", "lower"]) -> str:
        """`value`, the engine's `UPPER` or `LOWER` of the string `x` (`which`), where the
        engines agree: an error on a scalar they map differently (`Issue.caseDiffers`,
        D51). The report lists the issue, and a plan whose text is declared free of
        those scalars (or ASCII) has it proved away."""
        d = self.d
        fail = d.raise_(
            f"{which.upper()} of a scalar the engines map differently", x, "str", "caseDiffers"
        )
        # Every scalar of the sets is outside ASCII, so the engine's own ASCII test comes
        # first: ASCII text, most of it, never reaches the regular expression.
        return d.case_when(f"(NOT {d.is_ascii(x)} AND {d.case_differs(x, which)})", fail, value)

    def narrowed(self, x: str, bits: int) -> str:
        """The integer `x` if it fits in `bits` bits, else the error. The range
        test, the error and the value each read `x`, so it is computed once
        (`bind`): a chain of narrowed sums grew as 4^n (#3298). `NOT BETWEEN`
        is NULL on a NULL `x`, which then stays NULL."""
        d = self.d
        x = self.bind(x)
        lo, hi = d.int_lit(-(2 ** (bits - 1))), d.int_lit(2 ** (bits - 1) - 1)
        fail = d.raise_(f"CAST to a {bits}-bit integer out of range", x, "int", "badCast")
        return f"(CASE WHEN {x} NOT BETWEEN {lo} AND {hi} THEN {fail} ELSE {x} END)"

    def int_operand(
        self, e: Expr, ref: Callable[[int], str], cols: list[Kind | None], what: str
    ) -> str:
        k = expr_kind(e, cols)
        if k == "interval":
            # Intervals are integer microseconds in the model (D58's delta
            # divides the microseconds between two timestamps). The writer's
            # interval kind never carries months (`Const` refuses them), so
            # no month interval reaches the dialect's `interval_micros`.
            if isinstance(e, Lit) and isinstance(e.value, int):
                return self.d.int_lit(e.value)
            return self.d.interval_micros(self.expr(e, ref, cols, "interval"))
        if k not in ("int", None) or (k is None and not (isinstance(e, Lit) and e.value is None)):
            raise WriterUnsupported(
                f"{what} needs an integer, not {k or 'a value of unknown type'}"
            )
        sql = self.expr(e, ref, cols, "int")
        # Columns may be narrower than 64 bits; widen them so overflow means 64 bits.
        return sql if isinstance(e, Lit) or _is_int_arith(e) else self.d.cast(sql, "int")

    def domain_error(self, name: str, x: str) -> str:
        """Is the double `x` outside the domain of `FMath` `name`
        (`FMath.inDomain`)? NULL for NULL; NaN is in every domain."""
        d = self.d
        zero = d.float_lit(0.0)
        if name == "sqrt":
            return d.float_lt(x, zero)
        if name in ("ln", "log10", "log2"):
            return f"(NOT {d.float_lt(zero, x)})"
        if name in ("asin", "acos"):
            below, above = d.float_lt(x, d.float_lit(-1.0)), d.float_lt(d.float_lit(1.0), x)
            return f"({below} OR ({above} AND NOT {d.is_nan(x)}))"
        if name in ("sin", "cos", "tan"):
            # `±∞` would give NaN, which no operation creates (#257).
            return d.is_inf(x)
        return d.bool_lit(False)

    def nan_case(self, op: str, a: str, b: str) -> str:
        """Would IEEE make a new NaN of `a op b` (`nanCase`), which no
        operation creates (#257)? NULL for NULL; NaN arguments stay NaN."""
        d = self.d
        pinf, ninf, zero = d.float_lit(math.inf), d.float_lit(-math.inf), d.float_lit(0.0)
        if op in ("fadd", "fsub"):
            other = ninf if op == "fadd" else pinf
            same = pinf if op == "fadd" else ninf
            return (
                f"(({d.float_eq(a, pinf)} AND {d.float_eq(b, other)}) OR "
                f"({d.float_eq(a, ninf)} AND {d.float_eq(b, same)}))"
            )
        if op == "fmul":
            return (
                f"(({d.float_eq(a, zero)} AND {d.is_inf(b)}) OR "
                f"({d.is_inf(a)} AND {d.float_eq(b, zero)}))"
            )
        if op == "fdiv":
            return f"({d.is_inf(a)} AND {d.is_inf(b)})"
        if op == "fmod":
            return f"({d.is_inf(a)} AND NOT {d.is_nan(b)})"
        if op == "fpow":
            # A negative base, finite or `-inf` (`negInfPow`, where IEEE gives
            # `+inf` or `0`), to a finite power that is not a whole number.
            return (
                f"({d.float_lt(a, zero)} AND {d.float_lt(ninf, b)} "
                f"AND {d.float_lt(b, pinf)} AND NOT {d.float_eq(d.float_floor(b), b)})"
            )
        return d.bool_lit(False)

    def no_nan(self, v: str, over: str = "") -> str:
        """No value of `v` is NaN (in the frame `over`, for a window)."""
        d = self.d
        flag = d.case_when(d.is_nan(v), d.int_lit(1), d.int_lit(0))
        return f"MAX({flag}){' ' + over if over else ''} = {d.int_lit(0)}"

    def no_nan_count(self, v: str, over: str = "") -> str:
        """`no_nan` by the count `Dialect.nan_through` takes, for a statistic."""
        d = self.d
        return f"{d.nan_count(v, over)} = {d.int_lit(0)}"

    def sum_checks(self, v: str, over: str = "") -> tuple[str, str, str]:
        """The aggregates a double `SUM` or `AVG` of `v` checks its value
        with (`float_total`), in the frame `over` for a window: the largest
        value that is not NaN, the smallest value, and that no value is NaN."""
        d = self.d
        w = f" {over}" if over else ""
        top = f"MAX({d.case_when(d.is_nan(v), d.null('float'), v)}){w}"
        return top, f"MIN({v}){w}", self.no_nan(v, over)

    def float_total(self, fn: str, total: str, count: str, checks: Sequence[str]) -> str:
        """A double `SUM` (`fn` `fsum`) or `AVG` from its engine sum `total`
        and its count, checked by `checks` (`sum_checks`): NULL without
        values, a value its inputs do not explain (`agg_finite`) and both
        infinities among them. In the two-stage form (`aggregate`) the checks are columns of
        the second stage, NULL for a group whose sum is finite, where neither
        check can fire (`SumOrder.isFinCode`)."""
        d = self.d
        top, low, nan_free = checks
        if fn == "avg":
            total = d.float_div(total, d.int_to_float(count))
        total = d.case_when(f"{count} = {d.int_lit(0)}", d.null("float"), total)
        # A sum its inputs do not explain (#575, ruling 417), kept without guards.
        infs = (d.float_eq(top, d.float_lit(math.inf)), d.float_eq(low, d.float_lit(-math.inf)))
        total = self.agg_finite(total, infs, low, nan_free, stops="avg" if fn == "avg" else "sum")
        if not d.guards:
            return total
        # `+∞` and `-∞` would sum to NaN, which no operation creates (#257).
        # NaN sorts above `+∞`, so the largest number leaves NaN out.
        both = f"({infs[0]} AND {infs[1]})"
        return d.case_when(both, d.raise_("domain error", low, "float", "domain"), total)

    def agg_finite(
        self,
        value: str,
        infs: tuple[str, str] | None = None,
        dep: str | None = None,
        nan_free: str | None = None,
        result: str | None = None,
        *,
        stops: str,
    ) -> str:
        """A sum's or a statistic's `value`, raising "overflow to infinity" where its
        inputs do not explain it (`Shim.sumUnexplained`, #575, ruling 417):
        where an input is not finite, unless the value is what IEEE adds
        them to (`±∞` for that infinity alone, NaN for a NaN or both
        infinities), and where every input is finite, unless the value is.
        `infs` are the conditions that an input is `+∞` and that one is `-∞`
        (None where the caller has ruled infinite inputs out), and `nan_free`
        that none is NaN (None: NaN is not checked). So a finite partial sum
        that overflows raises, whatever infinity the inputs hold beside it;
        an engine that adds the infinity first gives the portable profile's value
        (one-sided, as F249).

        `result` is what is returned where nothing raises (None: `value`): a
        statistic's clamped form, so that the check reads the engine's own
        number, which a clamp would turn from `-∞` into `0` or `±1`. `stops` is the
        operation by which `sverify._stops` names the check, whose condition the
        error then gives."""
        d = self.d
        result = value if result is None else result
        if not d.finite:
            return result
        pos, neg = infs or (d.bool_lit(False), d.bool_lit(False))
        clean = nan_free or d.bool_lit(True)
        inf, ninf = d.float_lit(math.inf), d.float_lit(-math.inf)
        # The value IEEE gives where an input is not finite, and finite elsewhere.
        cond = (
            f"(({d.float_eq(value, inf)} AND NOT ({pos} AND NOT {neg} AND {clean})) OR "
            f"({d.float_eq(value, ninf)} AND NOT ({neg} AND NOT {pos} AND {clean})) OR "
            f"(NOT {d.not_finite(value)} AND ({pos} OR {neg} OR NOT {clean})))"
        )
        if nan_free is not None:
            cond = f"({cond} OR ({d.is_nan(value)} AND {nan_free} AND NOT ({pos} AND {neg})))"
        said = _stops.stop_message(_stops.INFINITE, stops)
        return d.case_when(cond, d.raise_(said, dep or value, "float", "infinite"), result)

    def finite(self, sql: str, args: list[str]) -> str:
        """`sql`, raising where its finite arguments `args` (those that are not
        finite constants) give `±∞`
        (`Issue.infinite`, #575): the portable profile's check on the data of the
        assumption that a double operation does not overflow. Kept without
        guards, as a `SUM`'s check is (`Rel.guardFree_sound`)."""
        d = self.d
        if d.finite is not True:
            return sql
        fin = "".join(f"NOT {d.is_inf(x)} AND NOT {d.is_nan(x)} AND " for x in args)
        sql = self.bind(sql)
        return d.case_when(
            f"({fin}{d.is_inf(sql)})",
            d.raise_("overflow to infinity", sql, "float", "infinite"),
            sql,
        )

    def domain(self, dep: str, bad: str, sql: str, kind: Kind = "float") -> str:
        """`sql`, raising where the arguments are outside the function's
        domain (`Issue.domain`): Substrait's `on_domain_error` = ERROR."""
        if not self.d.guards or bad == self.d.bool_lit(False):
            return sql
        return self.d.case_when(bad, self.d.raise_("domain error", dep, kind, "domain"), sql)

    def float_operand(self, e: Expr, ref: Callable[[int], str], cols: list[Kind | None]) -> str:
        k = expr_kind(e, cols)
        if k != "float" and not (isinstance(e, Lit) and e.value is None):
            # Lean would read the integer as a double's code.
            raise Unsupported(
                f"double arithmetic on {k or 'a value of unknown type'}; cast it to DOUBLE first"
            )
        # The operator's guards repeat it: it is computed once.
        return self.bind(self.expr(e, ref, cols, "float"))

    def arith(
        self, op: str, a: Expr, b: Expr, ref: Callable[[int], str], cols: list[Kind | None]
    ) -> str:
        d = self.d
        ka, kb = expr_kind(a, cols), expr_kind(b, cols)
        sym = {"add": "+", "sub": "-", "mul": "*"}[op]
        if "float" in (ka, kb):
            raise WriterUnsupported(
                f"integer {sym} on a double (Lean reads it as a code): needs an fp64 outputType"
            )
        temporal = {ka, kb} & {"time", "date", "interval"}
        if not temporal:
            name = {"add": "addition", "sub": "subtraction", "mul": "multiplication"}[op]
            sa, sb = self.int_operand(a, ref, cols, name), self.int_operand(b, ref, cols, name)
            return {"add": d.int_add, "sub": d.int_sub, "mul": d.int_mul}[op](sa, sb)
        if "date" in temporal:
            raise WriterUnsupported(
                "date arithmetic is not in the Lean model (dates are days, intervals microseconds)"
            )
        if op != "mul" and {ka, kb} == {"time", "int"} and (op == "add" or ka == "time"):
            # A timestamp and a count of microseconds, as a column's count of an
            # interval is written (`Time`: intervals are integers).
            t, n = (a, b) if ka == "time" else (b, a)
            us = self.int_operand(n, ref, cols, "adding to a timestamp")
            ts = self.bind(self.expr(t, ref, cols, "time"))
            us = self.bind(us)
            return self.ts_sum(ts, us, op == "sub", d.time_add_micros(ts, us, op == "sub"))
        # The guard against a timestamp past the engine's repeats both.
        sa, sb = (self.bind(self.expr(e, ref, cols, k)) for e, k in ((a, ka or kb), (b, kb or ka)))
        match op, ka or kb, kb or ka:
            case "add", "time", "interval":
                return self.ts_interval(sa, sb, False, d.time_add_interval(sa, sb))
            case "add", "interval", "time":
                return self.ts_interval(sb, sa, False, d.time_add_interval(sb, sa))
            case "sub", "time", "interval":
                return self.ts_interval(sa, sb, True, d.time_sub_interval(sa, sb))
            case "sub", "time", "time":
                return d.time_diff(sa, sb)
            case "add", "interval", "interval":
                return d.interval_add(sa, sb)
            case "sub", "interval", "interval":
                return d.interval_sub(sa, sb)
        raise WriterUnsupported(f"{ka} {sym} {kb} is not supported")


DAY_MIN, DAY_MAX = _plan_read.DAY_MIN, _plan_read.DAY_MAX
TS_MIN, TS_MAX = _plan_read.TS_MIN, _plan_read.TS_MAX
TS_COUNT_MIN, TS_COUNT_MAX = _plan_read.TS_COUNT_MIN, _plan_read.TS_COUNT_MAX
#: What leaving the portable profile's dates or timestamps is called in an error.
OUTSIDE_DATES = "outside the portable profile's dates (0001-01-01 to 9999-12-31)"
OUTSIDE_TS = "outside the portable profile's timestamps (0001-01-01 to 9999-12-31)"


#: `LIKE` pattern of a string with a vertical tab in it.
VERTICAL_TAB_PATTERN = "%\x0b%"


def ascii_text(d: Dialect, x: str, vertical_tab_out: bool = False) -> str:
    """The SQL of `x` being ASCII (and, with `vertical_tab_out`, holding no
    vertical tab, the condition of a regular expression with classes): the
    one predicate of the writers' guard (`ascii_only`) and of the inferred
    precondition `Report.check_inputs` checks (`ascii_condition`)."""
    plain = d.is_ascii(x)
    if not vertical_tab_out:
        return plain
    # No ESCAPE clause: the pattern has no backslash, and the SQL lift reads the form without one.
    return f"({plain} AND NOT ({x} LIKE {d.str_lit(VERTICAL_TAB_PATTERN)}))"


def case_class(which: Literal["upper", "lower"]) -> str:
    """The regular expression class of the scalars `UPPER` (`which`) raises on
    (`_case_tables`, D51), written with the characters themselves and ranges of them:
    every member is outside ASCII, so none is a metacharacter, and the pattern is in
    the supported subset (`Text.simpleRegex`: 200 characters at most) that the lift
    reads and RE2, Java's `Pattern` and Rust's `regex` share."""
    runs: list[list[int]] = []
    for c in _case_tables.raise_set(which):
        if runs and runs[-1][1] + 1 == c:
            runs[-1][1] = c
        else:
            runs.append([c, c])
    return "[" + "".join(_class_run(lo, hi) for lo, hi in runs) + "]"


def case_raises(text: str, which: Literal["upper", "lower"]) -> bool:
    """Does `text` hold a scalar of `which`'s raise set (`Text.upperRaises`, `lowerRaises`)?"""
    raised = frozenset(_case_tables.raise_set(which))
    return any(ord(c) in raised for c in text)


def _class_run(lo: int, hi: int) -> str:
    return chr(lo) if lo == hi else f"{chr(lo)}-{chr(hi)}"


def like_pattern(p: str) -> str:
    """`Text.tokens` as a pattern for `LIKE … ESCAPE '\\'`: a backslash escapes
    the next character, and a trailing one stands for itself. Written in the
    form every engine reads: a backslash only before `%`, `_` or another
    backslash, which Spark requires (#4492, Y48), and a trailing one escaped,
    where SQL engines reject it."""
    out: list[str] = []
    rest = iter(p)
    for c in rest:
        if c != "\\":
            out.append(c)
        elif (n := next(rest, None)) is None:
            out.append("\\\\")
        else:
            out.append("\\" + n if n in "%_\\" else n)
    return "".join(out)


def pow10(k: int) -> float:
    """C's `pow(10, k)` for `k ≥ 0`, `inf` from 10³⁰⁹ on (Python's `10.0**k`
    raises there)."""
    try:
        return math.pow(10.0, k)
    except OverflowError:
        return math.inf


def _is_int_arith(e: Expr) -> bool:
    """Is `e` computed as a BIGINT already?"""
    if isinstance(e, Bin):
        return e.op in ("add", "sub", "mul", "idiv", "imod", "ipow")
    return isinstance(e, Un) and e.op in ("neg", "ftoi")


def _no_fields() -> str:
    raise WriterUnsupported(
        "virtual table rows cannot refer to fields",
        hint=MALFORMED_PLAN,
    )


def to_sql(
    plan: dict | str,
    dialect: Dialect | str,
    *,
    deterministic: bool = False,
    guards: bool = True,
    unchecked: dict | None = None,
    finite: Finite = True,
    rows: Literal["sequence", "multiset"] | None = None,
    enums: Mapping[str, Collection[str]] | None = None,
) -> str:
    """SQL for a Substrait JSON plan, with the semantics `Rel.eval` gives it.

    The result has the plan's output names (`RelRoot.names`, else `c0`, …),
    and is ordered as Lean orders it when the plan has a FETCH or a window.
    Raises `Unsupported` for plans outside the Lean model.
    `sverify.engines.plan.to_sql` is its public form, which always writes every
    check (ruling 322).

    `deterministic=True` promises that no two rows tie on any sort's keys or
    any window's PARTITION BY and ORDER BY columns (what a contract report's
    `deterministic` says). Then sorts and windows need no ordinal tiebreak, so
    engines without a stable scan order can run them; a FETCH below no sort
    still needs one.

    `rows` says what the SQL promises about the order of rows. `"multiset"`
    leaves it open where `Rel.Allowed` does (the observation's `rows` of
    anything but `"sequence"`): ties in a sort and the rows a LIMIT keeps among
    them are the engine's choice, and the result is ordered only where the
    plan's last sort orders it. `"sequence"` writes Lean's order, ties by the
    input's row order, which needs a scan order the engine may not have. The
    default is the dialect's (`Dialect.rows`): `"multiset"` for Spark and
    Snowflake, `"sequence"` for DuckDB and any other.

    `guards=False` leaves out the run-time checks (`Dialect.guards`). Only
    pass it for a plan whose contract report is `guard_free`, and run the
    SQL on data that meets the contract's preconditions.

    `unchecked` leaves them out of some expressions only, the check against
    `±∞` included: pass a contract report's `unchecked` for the same plan,
    and run the SQL on data that meets its preconditions (`Rel.evalG_marks`;
    `Expr.issues_nil_of_safe` for `±∞`). The other expressions, and every
    aggregate's own checks, keep theirs.

    Args:
        plan: A Substrait JSON plan, as a string or parsed (`json.loads`),
            such as a node's `internal_plan` or
            `sverify.engines.plan.written_plan`'s output.
        dialect: The engine to write SQL for, by name (`"duckdb"`,
            `"snowflake"`, `"spark"`), or its `Dialect`.
        deterministic: Promise that no two rows tie on any sort's keys or any
            window's PARTITION BY and ORDER BY columns (`Report.deterministic`).
            Default: False.
        guards: Write the run-time checks. Default: True.
        unchecked: The expressions to write without checks, as a contract
            report's `unchecked` (`sverify.Report._unchecked`) for this plan.
            Default: None (all of them keep their checks).
        finite: Write the check that finite doubles do not overflow to
            `±∞` (`Dialect.finite`), the portable profile's precondition (#575).
            Default: True; False for a plan verified with
            `semantics="duckdb"`.
        enums: The columns of each table that its engine holds as an `ENUM`
            and the plan as text. The SQL casts them to text where it reads
            the table, since the engine orders an `ENUM` by its values'
            positions (#5657). Default: None.

    Returns:
        One SQL query in the dialect. It reads the plan's tables by their
        names, quoted.

    Raises:
        Unsupported: The plan is outside the Lean model, its root names do
            not match its columns, the dialect cannot express it, or
            `unchecked` is for another plan.

    Examples:
        The plan of a transform, as Snowflake SQL:

        ```python
        import json

        import pyarrow as pa
        import sverify as sv
        from sverify.engines.plan import to_sql
        from sverify.io import StaticSource

        orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")


        @sv.transform()
        def big_orders(orders):
            return orders.filter(orders.amount > 10)


        print(to_sql(big_orders(orders).internal_plan, "snowflake"))
        # SELECT s1."c0" AS "id", s1."c1" AS "amount" FROM (SELECT s2."c0" AS "c0", ...
        ```
    """
    if isinstance(dialect, str):
        # A dialect by its engine's name, as its plugin provides it.
        from sverify.sql import dialect_of

        dialect = dialect_of(dialect)
    if rows is None:
        rows = dialect.rows
    from sverify._checker import installed_at

    text = plan if isinstance(plan, str) else json.dumps(plan)
    key = (
        dialect,
        hashlib.blake2b(text.encode(), digest_size=16).digest(),
        deterministic,
        guards,
        json.dumps(unchecked),
        finite,
        rows,
        frozenset((t, frozenset(cs)) for t, cs in (enums or {}).items()),
        PRUNE_COLUMNS,
        installed_at(),
    )
    if (kept := _kept(key)) is not None:
        return kept
    sql = _write(
        json.loads(text) if isinstance(plan, str) else plan,
        dialect,
        deterministic,
        guards,
        unchecked,
        finite,
        rows,
        enums or {},
    )
    _keep(key, sql)
    return sql


#: The SQL `to_sql` wrote, least recently used first, by every input the
#: writer reads (#4359): the dialect (a frozen dataclass, so its class and
#: fields), a digest of the plan's text, each option, the `PRUNE_COLUMNS`
#: switch, and what is installed (`installed_at`): the engine's record says what
#: it refuses, and the checker answers for the plan's as-of joins and for the
#: engine's NULLs (`asof_sites`, `keeps_nulls`, `observations`). The writer
#: reads no environment variable itself. A route's dry run
#: (`Dialect.refuse_plan`) and the run that follows write once, and an
#: incremental view's delta plans once for every batch.
_WRITTEN: OrderedDict[tuple[Any, ...], str] = OrderedDict()

#: Guards `_WRITTEN`: a sharded run writes from several threads
#: (`run_sharded`). The writing itself runs outside it.
_WRITTEN_LOCK = threading.Lock()

#: The most SQL texts `_WRITTEN` holds.
WRITTEN_LIMIT = 256


@holding(lambda _: _WRITTEN_LOCK)
def _kept(key: tuple[Any, ...]) -> str | None:
    if (sql := _WRITTEN.get(key)) is not None:
        _WRITTEN.move_to_end(key)
    return sql


@holding(lambda *_: _WRITTEN_LOCK)
def _keep(key: tuple[Any, ...], sql: str) -> None:
    _WRITTEN[key] = sql
    if len(_WRITTEN) > WRITTEN_LIMIT:
        _WRITTEN.popitem(last=False)


def forget_written() -> None:
    """Drop the SQL `to_sql` kept: for a test that patches the writer or a
    dialect's class, which no key can name."""
    locked(_WRITTEN_LOCK, _WRITTEN.clear)


def _write(
    plan: dict,
    dialect: Dialect,
    deterministic: bool,
    guards: bool,
    unchecked: dict | None,
    finite: Finite,
    rows: Literal["sequence", "multiset"],
    enums: Mapping[str, Collection[str]],
) -> str:
    """`to_sql`'s writing, unmemoized."""
    if not guards:
        dialect = replace(dialect, guards=False)
    if finite is not True:
        dialect = replace(dialect, finite=finite)
    _support.check(plan, dialect.name, Unsupported)
    p = parse_plan(plan, dialect)
    n = arity(p.root)
    names = p.names or [f"c{i}" for i in range(n)]
    if len(names) != n:
        raise WriterUnsupported(
            f"root names {names} do not match the plan's {n} columns",
            hint=MALFORMED_PLAN,
        )
    for k in kinds(p.root):
        dialect.result_kind(k)
    w = _Writer(dialect, deterministic, seq=rows == "sequence", enums=enums)
    w.equated = _equated(p.root, w.sources)
    w.keyed_by_risk = _keyed_by_risk(p.root, w.sources)
    w.native = p.native
    if PRUNE_COLUMNS:
        w.need = needed_columns(p.root, p.native)
    if unchecked is not None:
        w.unchecked = unchecked_slots(p.root, unchecked)
    if not w.seq and (sorted_root := w.sorted_root(p.root, names)) is not None:
        return sorted_root
    ordered = order_matters(p.root) if w.seq else chain_orders(p.root)
    a = w.alias()
    items = [f"{w.ref(a, w.c(i))} AS {dialect.quote(name)}" for i, name in enumerate(names)]
    rest = f"ORDER BY {w.asc(w.ordinal(a))}" if ordered else ""
    return w.select(items, dialect.subquery(w.rel(p.root, ordered), a), rest)
