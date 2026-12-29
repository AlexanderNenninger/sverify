"""`SverifyError`, the base of every exception sverify raises on purpose,
`UnsupportedError`, the class of every refusal of an input, `CheckFired`,
sverify's own run-time check that fired,
`SverifyWarning`, the base of every warning sverify issues, and
`warn_deprecated`, the one place a deprecation warns.

Internal module (a leaf, so that every module can import it); the public
names are in `sverify.errors`. `Unsupported` is the internal modules' short
name for `UnsupportedError`.
"""

import warnings
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Any, ClassVar, Literal

#: Where what sverify does not cover yet is tracked: the open coverage issues.
COVERAGE_ISSUES = (
    "https://github.com/AlexanderNenninger/sverify/issues?q=is%3Aopen+label%3Acoverage"
)
#: Where a refusal points when an engine's writer does not run something yet.
OPEN_COVERAGE = f"see the open coverage issues, {COVERAGE_ISSUES}"


def not_yet(engine: str) -> str:
    """What a refusal of a function `engine` does not run yet names: the open
    coverage issues, for every engine."""
    del engine
    return OPEN_COVERAGE


#: Where #1725 is: an engine that has no map for a UTC-zoned timestamp (an instant) yet.
ISSUE_1725 = "see #1725, https://github.com/AlexanderNenninger/sverify/issues/1725"
#: An as-of join with a tolerance, on an engine whose own as-of join takes none,
#: in a run that carries checks: the checker's run plan writes the tolerance
#: as a condition on the matched pair once that step is proved (ruling 424,
#: amendment E).
ISSUE_3833 = "see #3833, https://github.com/AlexanderNenninger/sverify/issues/3833"
#: Why a quantile of a DECIMAL is refused (by design, ruling 191, #1921): both
#: frontends say it, each adding its own way out (`CAST(x AS DOUBLE)`,
#: `x.cast('float64')`).
QUANTILE_OF_DECIMAL = (
    "is not supported: no engine gives one value for it (DuckDB truncates a double "
    "interpolation, Spark and Polars return doubles)"
)
#: Why `%` of decimals past 38 digits is refused (D62, ruling 188): an operand at the larger
#: scale would need more than 38 digits, where DuckDB computes a DOUBLE. The parser's message
#: (`Parse.decimalCall`) is the same.
DECIMAL_MOD_38 = (
    "% of decimals whose operands need more than 38 digits at the larger scale is not "
    "supported; cast an operand to a DECIMAL with fewer digits"
)
#: The end of a refusal of what only DuckDB runs: its exit.
DUCKDB_ONLY = f"run it with engine='duckdb' ({OPEN_COVERAGE})"

#: The start of the message of a RANGE frame's guard (#805): a bound that
#: leaves its integer key's type. An engine whose dialect raises writes it
#: (`_checker.EngineEntry.guards`).
RANGE_GUARD = "Overflow in a RANGE frame bound"
#: The message of the integer `%` guard under `semantics="duckdb"` (#2058): DuckDB
#: raises at `MIN % -1`, where the reference's remainder, 0, fits. DuckDB,
#: Spark and Polars run it (`_checker.EngineEntry.guards`).
MIN_MOD_GUARD = "integer overflow: MIN % -1"
#: The messages of `make_date`'s and `make_timestamp`'s guards (#1928): a date
#: outside the calendar, a time out of range.
MAKE_DATE_GUARD = "make_date of a date outside the calendar or the years 1 to 9999"
MAKE_TIMESTAMP_GUARD = "make_timestamp of a time out of range"
#: Every guard sverify writes, by message: an engine lists those it runs by
#: the start of a message (`_checker.EngineEntry.guards`).
GUARDS = (RANGE_GUARD, MIN_MOD_GUARD, MAKE_DATE_GUARD, MAKE_TIMESTAMP_GUARD)

#: What a plugin calls a window frame it refuses a function over
#: (`EnginePlugin.refuses`): its unit, and whether a bound is n `PRECEDING` or `FOLLOWING`.
FrameKind = Literal["ROWS", "RANGE", "ROWS offset", "RANGE offset"]

#: The window functions that read no frame.
FRAMELESS = frozenset(
    {
        *("row_number", "rank", "dense_rank", "percent_rank", "cume_dist", "ntile"),
        *("lag", "lead"),
    }
)


#: The exit of a refusal of data that breaks a stated condition.
ROWS_HELD = '; to hold the batch instead, use `on_violation="hold"`, or raise the cap'
#: The same, for a condition with a rule for which rows break it.
ROWS_ASIDE = '; to set such rows aside, use `on_violation="quarantine"` or `"hold"`'


def unstated_sort(writer: str, direction: object) -> AssertionError:
    """The internal error a writer raises on a sort key that leaves its NULL
    placement open or is clustered: every plan reaches a writer through
    `stated_plan`, so only a bug in sverify brings one there."""
    return AssertionError(
        f"internal error: the {writer} writer was given the sort direction {direction!r}, "
        "which `stated_plan` states before every run; "
        "report it at https://github.com/AlexanderNenninger/sverify/issues/new"
    )


class SverifyError(Exception):
    """The base of every exception sverify raises on purpose: a refusal
    (`Unsupported`), a proof that fails (`VerificationError`), data that
    breaks a condition (`PreconditionError`), a route, a sink, an export.
    `except sverify.errors.SverifyError` catches them all; each also keeps
    the built-in base it had (`ValueError`, `RuntimeError`), so existing
    handlers still catch it. Misuse of the API (a wrong argument) raises
    `TypeError` or `ValueError` as usual.

    Attributes:
        code: What failed, as a snake_case code that stays the same across
            1.x (`"not_proved"`, `"unsupported"`, `"precondition_failed"`,
            …): the code the CLI and SARIF report, which `sverify
            explain` explains. Each subclass sets its own.
    """

    code: ClassVar[str] = "error"


class CheckFired(SverifyError, ArithmeticError):
    """A run-time check of sverify's own fired on a refresh's batch, as an
    engine's guard does (`sverify._fired`, ruling 483): the node holds and
    commits nothing. `check` says which, as an engine's guard does, and
    `broken` the assumed preconditions the batch breaks, as a report names
    them: neither holds the data it fired on."""

    def __init__(self, check: str, broken: str = ""):
        self.check, self.broken = check, broken
        super().__init__(f"{check}: {broken}" if broken else check)


#: The constructs of the functions that read the clock (`CURRENT_TIMESTAMP`,
#: `NOW()`): each run gives another value, so the SQL lift refuses them, and a
#: caller with the run's time as a constant can offer it instead
#: (`UnsupportedError.reads_clock`).
CLOCKS = frozenset(
    f"function {name}"
    for name in (
        "current_timestamp",
        "current_date",
        "current_time",
        "current_datetime",
        "now",
        "today",
        "get_current_timestamp",
        "get_current_time",
        "transaction_timestamp",
    )
)


class UnsupportedError(SverifyError, ValueError):
    """Sverify refuses the input: the SQL lift or the Ibis producer cannot
    read it, Lean's model does not cover it, or an engine or SQL dialect
    cannot run it. The message says which construct, and why.

    The SQL lift, the Ibis producer, the SQL writer and the Polars
    translator raise subclasses of it, so `except sverify.errors.UnsupportedError`
    catches every refusal, whichever step made it. It is a `ValueError`.
    """

    code = "unsupported"

    def __init__(
        self,
        *args: object,
        construct: str | None = None,
        sql: str | None = None,
        issue: int | None = None,
        hint: str | None = None,
        why: str | None = None,
    ):
        super().__init__(*args)
        self.why = why if why is not None else (str(args[0]) if args else "")
        """Why it is refused, in words, as the site that refused it says it:
        the message without its `hint` (#4945). A reader that words a refusal
        its own way reads this, `hint` and `construct`, never the message."""
        self.construct = construct
        """The construct refused, as `"function md5"` for a function (its lower-case
        name as the user writes it) and otherwise the SQL keywords in upper case
        (`"WITH RECURSIVE"`, `"IS DISTINCT FROM"`); None where the refusal names none."""
        self.sql = sql
        """The SQL fragment the SQL lift refused, as the lift writes it (shortened): the
        innermost node being read, or the node a whole-query check found. None for the Ibis
        producer, and for a refusal about the query as a whole (its syntax, a clause)."""
        self.issue = issue
        """The open issue whose work would lift the refusal, as its number (`866` for
        #866); None where none does. The message may name it too, for the reader."""
        self.hint = hint
        """What to do instead, as the end of the message says it (a rewrite sverify
        reads, the general exit, as writing the step in Ibis, or the reason a
        construct stays refused); None where the refusal gives none."""

    @property
    def reads_clock(self) -> bool:
        """Whether the refused construct reads the clock, as `CURRENT_TIMESTAMP`
        or `NOW()` do: its value differs on every run, and a constant for the
        run's time, written in its place, is read. `random()` and `uuid()` are
        refused too, but have no such constant."""
        return self.construct in CLOCKS


Unsupported = UnsupportedError
"""The internal modules' name for `UnsupportedError`."""


@dataclass(frozen=True)
class ConditionFailure:
    """One condition `verify` cannot read (`ConditionError.failures`), by
    where it is: its side, its table and its position there, as the caller
    gave them. `sverify.errors.ConditionFailure`."""

    side: Literal["requires", "ensures"]
    """Whether it is a precondition or a postcondition."""
    table: str | None
    """The input table of a precondition; None for a postcondition."""
    position: int
    """Its index in the list it was given in: `requires[table]`, or
    `ensures`. A key (`sv.key`) is one entry, whichever of its conditions
    fails."""
    label: str
    """Its label, as `str(condition)` and the report name it."""
    error: UnsupportedError
    """Why sverify cannot read it; its message says why."""

    @property
    def where(self) -> str:
        """The side and the table, in words: `requires on orders`, `ensures`."""
        return f"requires on {self.table}" if self.side == "requires" else "ensures"


class ConditionError(UnsupportedError):
    """Conditions of `requires` or `ensures` that sverify cannot read: a
    column the table or the result does not have, SQL outside what the lift
    reads, a construct outside the model, an Ibis condition that does not
    type-check or names a column the table lacks. `verify` reads every condition
    before it proves anything and raises once, naming all of them; the query
    itself is not refused. Fix or drop those conditions.
    `sverify.errors.ConditionError`.

    Attributes:
        failures: Each unreadable condition, with its side, table and
            position (`ConditionFailure`), in the order they were given.
        errors: Each unreadable condition's refusal by its label, derived
            from `failures`. It keeps one error per label, the last; two
            conditions with one label, such as a table's and the result's,
            each have their own entry in `failures`.
    """

    code = "condition_unreadable"

    def __init__(self, failures: Sequence[ConditionFailure]):
        self.failures = list(failures)
        self.errors: dict[str, UnsupportedError] = {f.label: f.error for f in self.failures}
        listed = "".join(f"\n  {f.label} ({f.where}): {f.error}" for f in self.failures)
        super().__init__(
            f"{len(self.failures)} condition(s) cannot be read:{listed}\n"
            "fix or drop them; the query is not refused"
        )

    def _placed(
        self,
        requires: Mapping[str, Sequence[int]],
        ensures: Sequence[int],
    ) -> "ConditionError":
        """The same failures, each at its position in the caller's lists:
        `requires[t][i]` and `ensures[i]` are the caller's position of the
        `i`-th condition this error counted. A table the caller did not key,
        or a condition past the end of its list, keeps its position."""

        def at(f: ConditionFailure) -> int:
            origin = ensures if f.side == "ensures" else requires.get(f.table or "")
            if origin is None or not 0 <= f.position < len(origin):
                return f.position
            return origin[f.position]

        placed = ConditionError([replace(f, position=at(f)) for f in self.failures])
        placed.__cause__ = self.__cause__
        return placed


class ConditionTypeError(SverifyError, TypeError):
    """A condition over columns whose types do not compare, such as a
    `references` from an integer column to a date column: the data check's
    join would fail. Raised by `verify` before it proves anything.
    `sverify.errors.ConditionTypeError`. A `TypeError`."""

    code = "condition_types"


class MemoryLimitError(SverifyError, MemoryError):
    """A step ran out of the memory sverify or the engine allows it (#783):
    the checker past its cap during a proof, or DuckDB past its
    `memory_limit` during a run or a refresh. A refresh that raises it
    commits nothing. The engine's own exception is the `__cause__`.
    A `MemoryError`."""

    code = "memory_limit"

    def __init__(self, message: str, *, stage: str, limit: str, setting: str):
        super().__init__(message)
        self.stage = stage
        """Where it ran out: `"proof"`, `"run"` or `"refresh"`."""
        self.limit = limit
        """The limit in force, as text (`"2.0 GiB"`, `"4096 MB"`)."""
        self.setting = setting
        """The setting that raises the limit: `SVERIFY_MEMORY_LIMIT` (the data's
        engine) or `SVERIFY_CHECKER_MEMORY_MB` (the checker)."""


class EngineMissingError(SverifyError, ImportError):
    """The engine a call needs is an extra that is not installed (ruling 405):
    one it names, as the engine to run on, the dialect to read or the
    semantics to verify under, or any engine, to run a plan where none is
    installed. The message names `pip install 'sverify[<engine>]'`. Or the
    engine's package is installed and has a profile that the checker in use
    doesn't know: the package's checker or manifest is missing (#5011). An
    `ImportError`."""

    code = "engine_missing"


class PluginConflictError(SverifyError, ValueError):
    """The installed engine packages disagree: two register one engine or
    one SQL dialect, an engine's record did not load or names a function,
    guard, dialect or option sverify does not know, the checker refuses an
    engine's manifest, or two profiles name different checkers. The message
    names the packages and what to uninstall or set. A `ValueError`."""

    code = "plugin_conflict"


class SverifyWarning(UserWarning):
    """The base of every warning sverify issues. In a CI job,
    `warnings.filterwarnings("error", category=SverifyWarning)` (or pytest's
    `-W error::sverify.errors.SverifyWarning`) turns each into a failure, and
    nothing else."""


class SverifyDeprecationWarning(SverifyWarning, DeprecationWarning):
    """A deprecated name, parameter or form is used. It keeps working for at
    least two minor releases and six months after the release that
    deprecated it, and the message names its replacement
    ([Deprecations](https://github.com/AlexanderNenninger/sverify/blob/main/docs/stability.md#deprecations)).
    A `DeprecationWarning`, so Python shows it in tests and in `__main__`,
    and a scheduled job's log stays quiet."""


def warn_deprecated(old: str, new: str, since: str, *, stacklevel: int = 2) -> None:
    """Warn that `old`, deprecated in release `since` (`"1.3"`), is used;
    `new` is what to write instead. The message names the earliest release
    that may remove `old`: two minor releases on, six months after `since`.
    `stacklevel` counts from the caller of this function, as `warnings.warn`'s
    does from its own caller."""
    major, minor = (int(part) for part in since.split(".")[:2])
    message = (
        f"{old} is deprecated since sverify {since}; use {new}. "
        f"Sverify {major}.{minor + 2} at the earliest removes it, "
        f"and no sooner than six months after {since}."
    )
    warnings.warn(SverifyDeprecationWarning(message), stacklevel=stacklevel + 1)


_LOST: ContextVar[dict[str, str] | None] = ContextVar("sverify_lost", default=None)


def noting_lost[R](lost: dict[str, str], read: Callable[..., R], *args: Any) -> R:
    """`read(*args)`, where a read of a source that would lose a NULL doesn't raise and says so
    in `lost`, by column: for a caller that refuses only what reads the column (ruling 653,
    R4). Any other caller has the read refused. The context is the calling thread's."""
    token = _LOST.set(lost)
    try:
        return read(*args)
    finally:
        _LOST.reset(token)


def note_lost(column: str, why: str) -> None:
    """Raise `why`, or tell it to the caller that asked (`noting_lost`)."""
    if (lost := _LOST.get()) is None:
        raise UnsupportedError(why)
    lost.setdefault(column, why)
