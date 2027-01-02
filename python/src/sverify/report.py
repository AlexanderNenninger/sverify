"""What a proof found: `Report`, its `Issue`s and their hints, the errors
that carry a report (`VerificationError`, `UnverifiedRunError`,
`PostconditionError`), and the abstract values the checker established, as
text (`render_fact`).

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release. The
layers are in `docs/layers.md`.
"""

from __future__ import annotations

import dataclasses
import json
import math
import re
import threading
import uuid
import warnings
from collections.abc import Callable, Collection, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, overload

import ibis
import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import ibis.expr.types as ir
import pyarrow as pa
import pyarrow.compute as pc
from ibis.common.deferred import Deferred

from sverify import (
    _checker,
    _context,
    _decimals,
    _engines,
    _hooks,
    _proof_env,
    _reply,
    _stops,
    _store,
)
from sverify import observation as _observation
from sverify._checker import decode_double, has_profile, need_profile, run_checker
from sverify._dialect import DialectDifference
from sverify._enums import listed, refuse_unread
from sverify._lean_tables import issue_name
from sverify._plan_read import column_names, objects, without_last
from sverify._plugins import SQL_DIALECT
from sverify._run_schema import declared_columns, int_range, null_message, range_message
from sverify._run_schema import problems as schema_problems
from sverify._scan import leafwise
from sverify._threads import holding, locked
from sverify._unsupported import SverifyError, SverifyWarning, UnsupportedError
from sverify.black_box import Law
from sverify.engine import (
    Connection,
    Engine,
    _run_plan,
    connection_of,
    plan_json,
    raw_rows,
    read_raw,
    read_tables,
    refuse_hidden_tables,
    run_guard_free,
    run_plan,
    runs_guard_free,
    written_plan,
)
from sverify.observation import Lenses
from sverify.plan_json import NATIVE_VERDICT
from sverify.routes import RouteError, _where

if TYPE_CHECKING:
    from sverify._margin_input import Shared
    from sverify._plugins import Finite, Reading
    from sverify._proposal import Proposal
    from sverify.routes import Route, RouteKind
from sverify.conditions import (
    DATA_CHECK,
    ROWS_SHOWN,
    ArrivesWithin,
    Discharged,
    InCalendar,
    Inferred,
    Key,
    MaxRows,
    NonOverlapping,
    NotNull,
    PlannedCondition,
    Postcondition,
    PreconditionError,
    References,
    RelationRows,
    RowsPer,
    TableCondition,
    Threshold,
    Unique,
    _count,
    label,
    qualified_names,
    range_conditions,
    resolve,
    rows_by,
)
from sverify.ibis_substrait.numbers import exact_decimals

Semantics = str
"""The profile a check is under: sverify's portable semantics (the
default), DuckDB's, whose SQL also means what DuckDB computes, or an
installed engine's profile (`EnginePlugin.profile`): Polars's or Spark's,
or Substrait's own, as its extension YAMLs state it.
`sverify.contracts.semantics_names` lists them."""


def _finite(strict: bool) -> Finite:
    """A run's `finite`: every overflow to ±∞ where the portable profile's precondition
    applies (`strict`), else only an aggregate's, whose engine sum overflows
    where the exact one does not (#2057)."""
    return True if strict else "aggregates"


def _data_size(n: int) -> str:
    """`n` bytes in decimal units, up to TB: "24 B", "48.0 MB"."""
    if n < 1000:
        return f"{n} B"
    units = ("kB", "MB", "GB", "TB")
    size, i = n / 1000, 0
    while size >= 1000 and i < len(units) - 1:
        size, i = size / 1000, i + 1
    return f"{size:,.1f} {units[i]}"


def _transfer_failure(f: Mapping[str, Any], semantics: str) -> str:
    """Why the portable profile's proof does not carry over to `semantics` at one option."""
    where = _where(f.get("group"), f["option"])
    return (
        f'not proved under semantics="{semantics}": {where} allows '
        f"{', '.join(f[semantics])}, the portable semantics only "
        f"{', '.join(f['reference']) or 'nothing'}"
    )


Condition = (
    Deferred
    | ir.BooleanValue
    | str
    | Unique
    | Key
    | References
    | ArrivesWithin
    | MaxRows
    | RowsPer
    | NonOverlapping
    | Threshold
    | Lenses
    | PlannedCondition
    | Callable[[ir.Table], ir.BooleanValue]
)


Transform = ir.Table | str


UnprovedReason = Literal[
    "lenses",
    "needs",
    "not_a_key",
    "open_measure",
    "ties",
    "always_false",
    "may_be_false",
    "may_be_null",
    "may_raise",
    "not_proved_kind",
    "profile_open",
    "unknown",
]
"""`Postcondition.reason`: why a postcondition is not proved."""


@dataclass(frozen=True)
class ConditionMeaning:
    """The verdict on one postcondition under an engine's own profile
    (`Postcondition.meaning`)."""

    proved: bool
    """It holds in every result the engine's profile allows: no option that the profile
    leaves open can move a column it reads, or the rows. Never true where the
    postcondition isn't `proved`. It counts on the report's assumed checks (`Report.assumed`)
    unless `without_assumed`, and says nothing where the engine raises, since there is no
    result."""
    tainted_by: tuple[str, ...] = ()
    """Where the portable semantics proves it and the profile does not: the open options
    that reach it. Empty where the checker names none, such as for an open sort order,
    which reaches the whole plan (`Meaning.open`)."""
    without_assumed: bool = False
    """It holds whatever happens at the report's assumed issues
    (`Postcondition.without_assumed`)."""

    @classmethod
    def _rows(cls, meaning: Mapping[str, Any] | None, key: str) -> tuple[ConditionMeaning, ...]:
        """The rows of `key` (`"ensures"` or `"keys"`) in the checker's `meaning`."""
        from sverify._reply import is_yes

        return tuple(
            cls(
                proved=is_yes(r, "proved"),
                tainted_by=tuple(r.get("tainted_by") or ()),
                without_assumed=is_yes(r, "without_assumed"),
            )
            for r in (meaning or {}).get(key) or ()
        )


@dataclass(frozen=True)
class Meaning:
    """The verdict on the plan's meaning under an engine's own profile
    (`verify(semantics="polars")`). The proof under the portable semantics
    carries over where every option the plan reads is within it on that
    engine, or is one where the engine's value never matters for this plan
    (`bases`). So `verdict` says whether the whole plan means under the engine
    what it means under the portable semantics, and one option without a
    reason (`open`) makes it UNPROVED, also where every postcondition keeps
    its proof. No run cites it: under `semantics="polars"` or `"spark"` every
    run rests on the portable route, and under `semantics="duckdb"` a native
    run cites `Report.verdict`, which judges each postcondition under DuckDB's
    profile by the options that reach it. A rank by a sum of doubles, with no
    postcondition, is proved there and UNPROVED here
    ([engine profiles](https://github.com/AlexanderNenninger/sverify/blob/main/docs/engine-profiles.md))."""

    semantics: str
    """The engine whose profile the plan's meaning is under."""
    verdict: Verdict
    """The verdict under that profile: PROVED where no option is `open` and
    the report is proved, every postcondition and runtime error counted (the
    profile's proof rests on the portable one);
    PROVED_WITH_CHECKS where that rests on the issues the report assumes
    (`Report.assumed`), which the job checks on the data before it uses the
    result; UNPROVED otherwise (#4949)."""
    bases: dict[str, str]
    """Each option where the profile allows more than the portable semantics, and why
    it does not change the verdict: `"unreached: issue"` (the plan raises
    nowhere there), `"no double"` (nothing in the plan
    that reads the option meets a double), `"non-empty"` (no group of the
    aggregate is empty), `"no list"` (only
    lists and structs read the option), `"nonzero divisor"` (every division
    where the profile allows more has a nonzero constant as its divisor),
    `"nonzero start"` (no `substring` starts at 0) or
    `"unreached: issue (assumed, checked on the data)"` (the plan raises
    nowhere there on data that passes the assumed checks,
    `Verdict.PROVED_WITH_CHECKS`). An option that the plan reads in several places may
    have a reason in some of them only. It is then in `open` too, which `verdict` follows."""
    open: tuple[str, ...]
    """The options where the profile allows more and no reason applies: each
    leaves the postconditions it can reach unproved under the profile."""
    _any_value: tuple[str, ...] = field(default=(), repr=False)
    """The open options whose every call is any value under the profile (ruling 295 W)."""
    _any_value_label: str = field(default="", repr=False)
    _portable: bool | None = field(default=None, repr=False)
    """The portable profile's verdict, where the report's verdict is this one
    (`semantics="duckdb"`, ruling 375 S1): shown beside it, read by nothing
    that runs. None where the report's verdict is the portable profile's."""

    @classmethod
    def _from_checker(cls, j: Mapping[str, Any] | None) -> Meaning | None:
        """The checker's answer's `meaning`."""
        if not j:
            return None
        opts = j.get("options") or []
        proved = bool(j.get("ok")) and all(e.get("proved", False) for e in j.get("ensures") or [])
        return cls(
            semantics=j["profile"],
            verdict=Verdict.UNPROVED
            if not proved
            else Verdict.PROVED_WITH_CHECKS
            if j.get("with_checks")
            else Verdict.PROVED,
            bases={o["option"]: o["basis"] for o in opts if o.get("basis")},
            open=tuple(dict.fromkeys(o["option"] for o in opts if not o.get("basis"))),
            _any_value=tuple(dict.fromkeys(o["option"] for o in opts if o.get("open_scope"))),
            _any_value_label=next((o["open_scope"] for o in opts if o.get("open_scope")), ""),
            _portable=j.get("portable"),
        )

    def line(self) -> str:
        """The verdict in one line."""
        if self._portable is not None:
            return self._own_line()
        if self.verdict == Verdict.UNPROVED:
            return f"under {self.semantics}'s own profile: not proved{self._why}"
        return f"under {self.semantics}'s own profile: proved{self._checks}"

    @property
    def _why(self) -> str:
        """What leaves the verdict unproved, from the options left open."""
        why = f": {', '.join(self.open)} allow more" if self.open else ""
        if self._any_value:
            why += f"; at {', '.join(self._any_value)}, {self._any_value_label}"
        if "list_null_order" in self.open:
            why += '; semantics="portable" has one place for a NULL inside a list or a struct'
        return why

    def _own_line(self) -> str:
        """The verdict in one line where it is the report's own, with the
        portable profile's beside it."""
        if self.verdict != Verdict.UNPROVED:
            head = f"verdict under {self.semantics}'s own profile: proved{self._checks}"
        else:
            head = f"verdict under {self.semantics}'s own profile: not proved{self._why}"
        tail = "proved" if self._portable else "not proved"
        return f"{head}; under the portable semantics: {tail}"

    @property
    def _checks(self) -> str:
        if self.verdict == Verdict.PROVED_WITH_CHECKS:
            return " with checks (the assumed issues, on the data)"
        return ""


@dataclass(frozen=True)
class TiePlace:
    """A place where the plan leaves its result open: a window, an ordered
    aggregate (`first`, `group_concat`, …) or a `LIMIT` whose order is not
    total on the input's keys, or a value picked from a class of doubles."""

    relation: int
    """The relation's index in the plan, in pre-order (`Report._relations`)."""
    op: str
    """The relation's operator: `window`, `aggregate` or `fetch`."""
    what: str
    """What is open there, with columns as `$i` of the relation's input."""
    kind: Literal["tie", "class", "zero", "open"] = "tie"
    """`"class"`: the place only picks a member of a class of doubles
    (`-0.0` or `0.0`, a NaN; D31), which an observation that reads one zero
    and one NaN cannot tell apart (D48); `"zero"`: a double `SUM` or `AVG`
    whose zero the engine's order of additions picks (ruling 411), open
    under the same observations; `"tie"`: the order of ties is open;
    `"open"`: what the class level leaves open, a tie or an expression that
    reads a picked value (`Report.deterministic`)."""

    def __str__(self) -> str:
        return f"the {self.op} at relation {self.relation}: {self.what}"


def black_boxes_from_json(rows: Sequence[Mapping[str, Any]] | None) -> dict[str, tuple[Law, ...]]:
    """`Report.black_boxes` from the checker's `"black_boxes"` rows
    (`[{"name", "laws"}]`, each law a list such as `["at_least", 0]`); an
    absent key, from an older checker, reads as none."""
    return {b["name"]: tuple(tuple(law) for law in b.get("laws") or ()) for b in rows or ()}


def black_boxes_json(boxes: Mapping[str, tuple[Law, ...]]) -> list[dict[str, Any]]:
    """`Report.black_boxes` as the checker writes it, for `to_json`."""
    return [{"name": n, "laws": [list(law) for law in laws]} for n, laws in boxes.items()]


def tie_places(out: Mapping[str, Any]) -> list[TiePlace]:
    """The `tie_places` of `substrait-check`'s report: the exact level's."""
    return [
        TiePlace(t["relation"], t["op"], t["what"], t.get("kind", "tie"))
        for t in out.get("tie_places", [])
    ]


def class_places(out: Mapping[str, Any]) -> list[TiePlace]:
    """The `class_places` of `substrait-check`'s report: what the class
    level leaves open (D48). A checker without them gives the exact level's."""
    if "class_places" not in out:
        return tie_places(out)
    return [TiePlace(t["relation"], t["op"], t["what"], "open") for t in out["class_places"]]


#: What a report suggests for an overflow it cannot rule out (#202).
OVERFLOW_HINT = (
    "an integer result may not fit its type (64 bits for BIGINT, or a timestamp's "
    "range), which raises. Bound the columns involved in `requires`, as a fact about "
    "your data: for example `_.amount < 1_000_000_000`, or, for an ASOF join with a "
    "tolerance, a lower bound on its time column such as `_.ts >= datetime(2000, 1, 1)`"
)


#: How a report's hint for a truncated timestamp or date starts.
TRUNC_HINT = "bound the truncated column"


def _truncates(expr: str) -> bool:
    """Whether an issue's expression (`Expr.render`) truncates a timestamp or
    a date, or bins a timestamp."""
    return any(f in expr for f in ("DATE_TRUNC_", "DAY_TRUNC_", "BUCKET_"))


#: What `Report.details` says of the checker when its generated proofs were not
#: checked (`substrait-check --build`, `docs/trusted-base.md`).
UNCHECKED_CHECKER = "checker: a development build, which skips the check of its generated proofs"

#: How a report explains a `SUM` that may overflow: an error like any other,
#: which the job also checks while it runs.
RUNTIME_CHECK = (
    "the job also checks it while it runs and raises if it happens; a bound on "
    "the column and on the rows of a group rules it out"
)

#: How a route's `warnings` say its run dropped the per-row checks (ruling 320 G5).
_GUARD_FREE_RUN = "runs without per-row checks"


def _renamed(plan: Any, names: Mapping[str, str]) -> Any:
    """`plan`, a check's (JSON objects), reading each table under its name in
    `names`, else its own."""
    if not names:
        return plan
    plan = json.loads(json.dumps(plan))
    for o in objects(plan):
        if (read := (o.get("namedTable") or {}).get("names")) and len(read) == 1:
            read[0] = names.get(read[0], read[0])
    return plan


#: Where the ways out begin in a margin check's message (`marginChecksJson`):
#: they are a run's, and a refresh names its own.
MARGIN_EXITS = " Widen the threshold's margin"


def _pinned(table: Any) -> bool:
    """Does every read of `table` see the same rows: an Arrow table, a table
    DuckDB holds, a store's parts, or a Delta or Iceberg table's files at one version?"""
    import pyarrow

    from sverify._parts import Expanded, PartsState
    from sverify._scan import Scan
    from sverify._store import held

    # The parts of a state are files that no one changes.
    if isinstance(table, pyarrow.Table | PartsState | Expanded):
        return True
    return "@v" in table.origin if isinstance(table, Scan) else held(table)


class InferredWarning(SverifyWarning):
    """A precondition sverify inferred is assumed (`on_inferred="warn"`), or a
    margin check flagged groups a run kept.

    Attributes:
        report: The `Report` whose `inferred` preconditions are assumed.
    """

    def __init__(self, message: str, report: Report | None = None):
        super().__init__(message)
        self.report = report


#: What a run does about a `SUM` that the report assumes fits (`Report.assumed`).
SUM_CHECKED = (
    ' (checked at run time: the job raises if it does not; on_inferred="off" makes it an error)'
)


#: The type a window's decimal `SUM` is checked at: 64 bits of its unscaled value,
#: not the aggregate's `DECIMAL(min(38, p + 10), s)` (#4441 W9).
WINDOW_DECIMAL_SUM = "64 bits of its unscaled value, a limit of sverify (#4441)"


#: A decimal `SUM`'s argument in Lean's notation: `DECIMAL_p_s(…)`.
_DECIMAL_ARG = re.compile(r"DECIMAL_(\d+)_(\d+)\(")


#: What a report assumes of an operation (#575), and how it explains what a run does about it.
STAYS_FINITE = "stays finite on finite inputs"
FINITE_ASSUMED = (
    f"{STAYS_FINITE} (checked at run time: the plan raises and "
    'commits nothing if it overflows to ±inf; on_inferred="off" makes it an error)'
)

#: What it adds for a statistic, whose run needs more than a finite value (#5221, #6141). An issue
#: over pairs doesn't say which statistic it is.
_VARIANCE, _COVARIANCE, _CORR = (
    _stops.STOPS[_stops.INFINITE, op] for op in ("variance", "covariance", "corr")
)
_RAISES = "or it raises (docs/float-bounds.md)"


def _finite_assumed(issue: Issue) -> str:
    """How a report explains `issue`, an operation it assumes stays finite."""
    of = issue.shown or issue.expr
    if " PAIR " in of:
        return (
            f"{FINITE_ASSUMED}; a run of COVAR also needs that {_COVARIANCE}, and one of CORR that "
            f"{_CORR}, {_RAISES}"
        )
    # Only of a column does an issue name the statistic. The route lists the check either way.
    if of.startswith(("var(", "std(")):
        return f"{FINITE_ASSUMED}; its run also needs that {_VARIANCE}, {_RAISES}"
    return FINITE_ASSUMED


#: The kind of an operation on finite doubles that may give `±∞` (#575).
INFINITE = issue_name("infinite")

#: The kind of a `SUM` that may leave its type.
SUM_OVERFLOW = issue_name("sumWraps")


#: What a report suggests for an operation that may overflow to `±∞` (#575).
INFINITE_HINT = (
    "no bound on a column proves a double operation finite; unless "
    'on_inferred="off", it is assumed and checked on the data while the job runs'
)


#: The kind of a decision on an `AVG` of integers that DuckDB may take the other way
#: (#1735, D52): the query's own `avg` is within a band of the value verified.
SOURCE_THRESHOLD = "source_threshold"

#: What a report says of such a decision (ruling 104): the construct, the consequence
#: and the ways out. 12b-2 restores the comparisons of the mean with integers.
SOURCE_THRESHOLD_HINT = (
    "DuckDB's AVG of integers returns a double within a band of the value sverify verified, "
    "so on DuckDB this query may keep other rows than the verified plan, or the column has "
    "no bound. Keep the mean away from the threshold with a precondition, or compare exact "
    "columns: SUM(y) > c * COUNT(y) for an integer c"
)


#: What a report says of a constant that raises (#609, D21).
CONSTANT_HINT = (
    "this operation reads no column and raises: DuckDB evaluates it when it "
    "plans the query, so the plan raises on any data, an empty table included, "
    "and no precondition rules it out. Fix or remove the constant"
)


def _sum(issue: Issue) -> bool:
    """Whether `issue` is a `SUM` that may leave its type."""
    return issue.kind == SUM_OVERFLOW


#: What an engine computes in an order of its own, by the profile's option.
_CHOSEN_BY = {
    "sum_order": "a sum or mean of doubles",
    "window_sum_algo": "a window's sum or mean of doubles",
    "stat_algo": "a variance, deviation, covariance or correlation of doubles",
}
#: The ways out of a check over open rows (`Report._refuse_open_rows`).
_OPEN_ROWS_EXITS = (
    "declare an order key unique or order by a key that makes the order total, run on "
    'another engine, or run with `on_inferred="warn"`'
)
#: The ways out for a refresh, which stores nothing under `"warn"` either.
_STORED_ROWS_EXITS = (
    "declare an order key unique or order by a key that makes the order total, or run on "
    "another engine"
)
#: The ways out of `UNNAMED_CHOICE`: only those that hold for any choice.
_UNNAMED_EXITS = 'run on an engine that numbers its rows, or run with `on_inferred="warn"`'
#: The ways out where the plan holds an as-of join, whose match a unique
#: `(by, on)` on its right side determines (ruling 488, #4675).
_ASOF_EXITS = (
    "declare `(by, on)` unique on the right side, run on another engine, or run with "
    '`on_inferred="warn"`'
)


def _rows_open(target: str) -> bool:
    """Whether the runner `target` leaves ties and a LIMIT's rows open
    (`Dialect.rows`: `"multiset"`), so that a check run as a statement of its
    own and the run each pick their own (ruling 463)."""
    from sverify import _plugins

    runner = _plugins.need(target)
    return runner is not None and _engines.rows(runner) == "multiset"


def _margin_label(check: Mapping[str, Any]) -> str:
    """What a margin check decides, in words, on one line whatever its column is called."""
    return " ".join(check["label"].split())


def _assumption(issue: Issue, run: bool = True) -> str:
    """How a report names an assumed issue, with what a run does about it; without `run`, the
    condition alone."""
    if _sum(issue):
        of = issue.shown if issue.shown and not issue.column else f"SUM of {issue.what}"
        return f"{of} {_sum_fits(issue)}{SUM_CHECKED if run else ''}"
    return f"{issue.shown or issue.expr} {_finite_assumed(issue) if run else STAYS_FINITE}"


def _cause(issue: Issue) -> str:
    """What makes an issue happen, where its kind does not say: a domain
    error of a double SUM or of arithmetic is NaN from an infinity."""
    if issue.kind != "domain error" or issue.shown is None:
        return ""
    m = re.fullmatch(r"(?:sum|avg|mean)\((\w+)\)(?: or \w+\(\1\))*", issue.shown)
    if m:
        return (
            f" (NaN where {m[1]} holds both +inf and -inf: bound it in requires, "
            f"e.g. `_.{m[1]}.between(-1e300, 1e300)`)"
        )
    nan = _NAN_FROM.get(_operator(issue.expr) or "")
    return f" (NaN from {nan}: bound the columns in requires)" if nan else ""


#: The infinite operands of which each operator of doubles makes a NaN, a domain error.
_NAN_FROM = {
    "+": "+inf minus +inf",
    "-": "+inf minus +inf",
    "*": "0 times ±inf",
    "/": "±inf divided by ±inf",
    "%": "the remainder of ±inf",
}


def _operator(expr: str) -> str | None:
    """The operator on doubles that `Issue.expr` applies last, None where that is something
    else. `expr` has columns by position, each operation in parentheses of its own and a dot
    after an operator on doubles: `(LN($1) /. $1)`."""
    bare = re.sub(r'"(?:[^"\\]|\\.)*"', "q", expr)
    if not bare.startswith("("):
        return None
    bare = bare[1:-1]
    while (inner := re.sub(r"[(\[][^()\[\]]*[)\]]", "f", bare)) != bare:
        bare = inner
    m = re.search(r" ([-+*/%])\. ", bare)
    return m and m[1]


def _sum_fits(issue: Issue) -> str:
    """What the report assumes of the `SUM` of `issue`: 64 bits for an integer `SUM`, the result's
    `DECIMAL(min(38, p + 10), s)` for a decimal one (`Measure.sumOk`, #316)."""
    if m := _DECIMAL_ARG.match(issue.expr):
        p, s = int(m[1]), int(m[2])
        sp, ss = _decimals.sum_digits((p, s))
        return f"fits DECIMAL({sp}, {ss}) in every group"
    if issue.hint and WINDOW_DECIMAL_SUM in issue.hint:
        return f"fits {WINDOW_DECIMAL_SUM} in every group"
    return "fits 64 bits in every group"


#: The fields of an `Issue` that a proof confirms (`Confirmation`): the advice, which no
#: verdict, digest or contract reads.
_ADVICE = frozenset({"hint", "needs", "suggested_requires", "unconfirmed"})


class Confirmation:
    """The proofs that confirm the hints of one report's issues (#5515): a
    proof for each distinct hint, which dominated the time of `verify` on a
    wide table and which only the report's text, JSON and `suggested_requires`
    read. They run once, when the first of those reads an `Issue`'s advice
    (`_ADVICE`) or the issue is pickled or copied, so a pickled report arrives
    with its hints confirmed and needs no checker; `refuted` gives the
    positions of the issues whose hint no proof confirms, and those fall back
    to their `unconfirmed` text. So do all of them where a proof fails (no
    checker, a timeout): printing the report still works.

    `env` is what the proofs read of the environment (the checker, the proof
    cache) as `verify` saw it (`_proof_env`); they read it, whatever the caller has
    set since, and `os.environ` stays as it is. Two threads that read advice at once
    confirm once."""

    def __init__(
        self, refuted: Callable[[Sequence[Issue]], set[int]], env: Mapping[str, str | None]
    ) -> None:
        self.refuted = refuted
        self.env = dict(env)
        self.issues: list[Issue] = []
        self._lock = threading.RLock()
        self._running = False
        self._done = False

    @holding(lambda self: self._lock)
    def settle(self) -> None:
        if self._running or self._done:  # the proofs read the issues' advice themselves
            return
        self._running = True
        try:
            try:
                with _proof_env.using(self.env):
                    refuted = self.refuted(self.issues)
            except Exception:  # noqa: BLE001 - advice is not worth a failed print
                refuted = set(range(len(self.issues)))
            for k, i in enumerate(self.issues):
                if k in refuted:
                    for name, value in (
                        ("hint", i.unconfirmed),
                        ("suggested_requires", {}),
                        ("unconfirmed", None),
                        ("needs", []),
                    ):
                        object.__setattr__(i, name, value)
                object.__setattr__(i, "_pending", None)
            self._done = True
        finally:
            self._running = False

    def __getstate__(self) -> dict[str, Any]:
        raise TypeError("a Confirmation is settled before its issues are pickled")


#: The kind of an issue where an engine's own profile raises and the reference's
#: does not (ruling 378 R1).
OWN_RAISE = "own_raise"


@dataclass(frozen=True)
class Issue:
    """Something that may go wrong when the transformation runs
    (`Rel.mayIssues_sound` in `analysis/Sverify/Analysis/Safety.lean`)."""

    kind: str
    """"division by zero", "overflow" (an integer result that does not fit its
    declared width, `MIN / -1`, …), "cast out of range", "negative exponent",
    "domain error", "SUM overflow" (a `SUM` leaving its type: 64 bits for
    integers, the result's precision for decimals), "overflow to infinity"
    (an operation on finite doubles, or their `SUM` or `AVG`, giving
    `±∞`), "non-ASCII text" or "invalid regular expression" (an operation on
    text the reference does not evaluate), "source_threshold" (a decision on
    DuckDB's `AVG` of integers, which DuckDB may take the other way, #1735),
    or "a NULL result" (a postcondition that may be NULL, which a `needs`
    condition rules out; not an error)."""
    expr: str
    """The operation, in Lean's notation (`$i` is the operation's i-th input
    column)."""
    error: bool
    """True if a proof must rule it out. Every issue in `Report.issues` is
    one; "a NULL result" is not. A "SUM overflow"
    or an "overflow to infinity" is also checked on the data before the job
    runs, by a plan whose result is the verdict (`Report._check_assumed`),
    and the transformation's SQL raises too where an engine evaluates it."""
    hint: str | None = None
    """For an overflow: the bound that would rule it out, as code to add to
    a contract, or why no bound on a column does (`infer_bounds`). None if
    there is nothing to suggest."""
    column: str | None = None
    """For a "SUM overflow": the column the SUM adds up, named as in its
    hint (the base table's column where it is passed on unchanged). None if
    `expr` is not a single column."""
    constant: bool = False
    """The operation reads no column and raises: DuckDB evaluates
    such a constant when it plans the query, so the plan raises on any data,
    and no precondition rules it out (`CONSTANT_HINT`)."""
    under_and_or: bool = False
    """The operation sits inside an operand of an `AND` or `OR`, which
    evaluates both operands: a guard in the other operand does
    not keep it from raising. The report suggests a `CASE` (`AND_OR_HINT`)."""
    _labels: tuple[str, ...] = field(default=(), repr=False, compare=False)
    """The preconditions that rule it out, as labels, where the inference
    found them (`infer_bounds` assumes them)."""
    shown: str | None = None
    """The operation in the user's terms: column names and the Ibis or SQL
    operator (`total // qty`, `sum(x)`); None where the plan does not say
    which columns `expr` reads."""
    needs: list[Needed] = field(default_factory=list, compare=False)
    """The preconditions that rule it out, one `Needed` each, where the
    inference found them: what `hint` says to state in `requires`, as data.
    Empty where it found none."""
    suggested_requires: dict[str, list[Condition]] = field(
        default_factory=dict, repr=False, compare=False
    )
    """The preconditions per input table that `hint` proposes, as code; a
    hint is shown only where a proof with them rules the issue out
    (`_confirm_hints`)."""
    unconfirmed: str | None = field(default=None, repr=False, compare=False)
    """The hint to show instead where a proof does not confirm `hint`."""
    assumed: bool = False
    """Assumed not to happen, and checked on the data while the job runs
    (`Issue.assumed` in `SubstraitLean/Issue.lean`, as the checker reports
    it): a `SUM` that may leave its type, or an operation on finite doubles
    that may give `±∞`."""
    _rests_on: str | None = field(default=None, repr=False, compare=False)
    """The kind of the assumed issue it happens only with (`"SUM overflow"`),
    as the checker reports it (`"rests_on"`, #5642): the check of that issue
    covers it. None for any other."""
    _pending: Any = field(default=None, repr=False, compare=False)
    """The proofs that confirm the hints of a report's issues, which run when
    one of `_ADVICE` is first read (`Confirmation`)."""

    def __getattribute__(self, name: str) -> Any:
        if name in _ADVICE and (pending := object.__getattribute__(self, "_pending")) is not None:
            pending.settle()
        return object.__getattribute__(self, name)

    def __getstate__(self) -> dict[str, Any]:
        if (pending := self._pending) is not None:
            pending.settle()
        return {k: v for k, v in self.__dict__.items() if k != "_pending"}

    @property
    def what(self) -> str:
        """The column, or else the expression, a report names the issue by."""
        return self.column or self.shown or self.expr

    @property
    def message(self) -> str:
        """The issue in words, as `str(report)` prints it after "may fail: ":
        its kind, the operation, what causes it where the kind does not say,
        and, for one the job also checks while it runs, that it does."""
        return f"{self}{_cause(self)}" + (f" ({RUNTIME_CHECK})" if self.assumed else "")

    @property
    def assumption(self) -> str:
        """For an issue in `Report.assumed`: what the report assumes of it, as
        `str(report)` prints it after "assumes: "."""
        return _assumption(self)

    def __str__(self) -> str:
        return f"{self.kind}: {self.shown or self.expr}"


#: The checker's rewrite rules by stable id, with the sentence the checker names each by
#: (`Rule` and `Rule.name` in `analysis/Sverify/Analysis/Semantic.lean`, `substrait-check
#: --rules`). `tests/test_run_plan.py` checks the table against the checker.
_REWRITE_RULES: dict[str, str] = {
    "filter_implied": "filter implied by the contract",
    "filter_ruled_out": "filter the contract rules out",
    "left_null_rejecting": "left join under a filter rejecting NULLs",
    "left_foreign_key": "left join on a foreign key",
    "distinct_key": "DISTINCT on a key",
    "group_by_key": "GROUP BY a key",
    "distinct_agg_key": "DISTINCT aggregate of a key",
    "join_foreign_key_unused": "join on a foreign key, no column used",
    "left_key_unused": "left join on a key, no column used",
    "group_by_determined": "GROUP BY columns that others determine",
    "aggregate_below_join": "aggregate below a join on a key",
}


def _rule_ids(names: Sequence[str]) -> list[str]:
    """The checker's rule sentences as ids, in order and once each; a sentence
    this table does not know (a newer checker's rule) stays as it is."""
    ids = {name: i for i, name in _REWRITE_RULES.items()}
    return list(dict.fromkeys(ids.get(n, n) for n in names))


#: Why the checker keeps the plan as written (`Rewrites.gate`): the first check
#: of `Request.runPlanIn` that failed, by `RunGate.name` in
#: `SubstraitLean/RunPlan.lean`. `tests/test_run_plan.py` checks the two agree.
RewriteGate = Literal[
    "profile",
    "no_rewrite",
    "rows",
    "issues",
    "guard_free",
    "near",
    "closed",
    "reads",
    "functions",
    "written",
]

#: Why a run took the plan as written where the checker gave a rewrite
#: (`Rewrites.runs`). `tests/test_run_plan.py` checks these are the codes `run`
#: and `to_sql` write.
RewriteRunReason = Literal["route", "unchecked", "near", "optimize", "writer"]


@dataclass(frozen=True)
class Rewrites:
    """What the checker rewrote in the plan, and whether a run took the rewrite:
    `Report.rewrites`.

    A rewrite is taken by default exactly where its preconditions are checked
    on the data: `run` checks them, so it takes the rewrite; `to_sql` checks
    nothing, so it writes the plan as written. The checks that decide whether a
    run may take it are in `docs/optimizations.md`, "When an engine runs a
    rewrite".
    """

    rules: tuple[str, ...]
    """The rules of the rewrite the checker gives a run, by id such as
    `"distinct_key"`, in the order they first fired. Empty where `gate` keeps
    the plan as written. `rules` describes the rewrite, and `runs` which runs
    took it."""
    gate: RewriteGate | None
    """Why the plan stays as written where the checker gave no rewrite to run
    (`"no_rewrite"`, `"profile"`, `"rows"`, `"issues"`, `"guard_free"`, `"near"`,
    `"closed"`, `"reads"`, `"functions"` or `"written"`), or None where it gave
    one."""
    runs: Mapping[str, RewriteRunReason]
    """Per engine, or `"to_sql"`, why its last run took the plan as written
    where the checker gave a rewrite: `"route"` (a route that does not rest on
    this report), `"unchecked"` (the run did not check the preconditions on its
    data), `"near"` (the verdict rests on doubles within a bound, and the
    rewrite or the plan leaves the reference at an option of this engine's
    table that not only doubles read), `"optimize"` (`run(optimize=False)`) or
    `"writer"` (the engine's writer refused the rewrite). An engine not in
    `runs` took the rewrite."""
    proposals: tuple[Proposal, ...] = field(default=(), repr=False)
    """The rewrites proposed by `sverify.proposers.propose_rewrite`, in call
    order, each with the checker's `verdict`. A record only: a run's plan does
    not take a proposal yet (#2245), so `rules` and `runs` don't reflect them.
    Outside the 1.x promise, as `sverify.proposers` is (`docs/stability.md`),
    and left out of the printed form."""


class Verdict(StrEnum):
    """What the checker proved about a transformation: `Report.verdict`.

    A verdict is not a boolean: `bool(verdict)` raises `TypeError`, so that
    `assert report.verdict` cannot pass on `UNPROVED`. Compare with the value
    you expect.
    """

    PROVED = "proved"
    """Every postcondition holds on every result the portable semantics allows for the
    transformation, and no run raises (`verdict_proved_sound`), except on a check a
    route lists (`Route.kept_checks`): an engine's arithmetic may have no value where
    the portable semantics has one, so a run may stop on it with the verdict
    standing (rulings 521 T and 578). On an engine
    they hold by its evidence line: that the model matches the engine, and
    that the writer computes the lowered plan, rest on tests
    (`docs/trusted-base.md`)."""
    PROVED_WITH_CHECKS = "proved_with_checks"
    """Every run that finishes satisfies the postconditions. A run stops where
    a check of `Report.assumed` fails on the data."""
    UNPROVED = "unproved"
    """A postcondition is not proved, a run-time error is possible, a
    precondition is needed, Substrait allows more, or no engine's doubles meet
    the observation."""

    def __bool__(self) -> bool:
        raise TypeError("a Verdict is not a bool: compare it with Verdict.PROVED, ...")


def _declared_width(given: pa.DataType, declared: pa.DataType) -> pa.DataType:
    """The type a run returns for the engine's plain type `given`: the report's, `declared`,
    where both are integers or both floats, or where the engine gave none."""
    alike = any(is_(given) and is_(declared) for is_ in (pa.types.is_integer, pa.types.is_floating))
    return declared if alike or pa.types.is_null(given) else given


@dataclass(kw_only=True)
class Report:
    """What the checker proved about a transformation, returned by `verify` and kept
    in `ContractedTransform.report`.

    `str(report)` lists each postcondition with its status, the possible
    runtime errors and warnings, and what is known about each output column;
    in a notebook the report renders as tables.

    sverify builds it; user code reads it and does not construct one
    (`Report.from_json` reads one back). Its fields are keyword-only.
    """

    requires: dict[str, list[str]]
    """The preconditions that were assumed, as labels, per input table; those
    on unbound parameters under `sverify_context`, the context's name."""
    ensures: list[Postcondition]
    """Each postcondition, in the order given: its label, whether it was
    proved, what the checker established about it, and a counterexample if one was
    found."""
    facts: dict[str, ColumnFacts] = field(default_factory=dict)
    """What the checker established about each output column, as data
    (`ColumnFacts`: whether it may be NULL, and bounds on its values) and in
    words (`str(report.facts["c"])`). Under `on_inferred="error"`, where the
    proof needs a precondition `requires` does not state, they rest on the
    stated preconditions alone (#701)."""
    deterministic: bool = True
    """True when every result the portable semantics allows is one up to row order
    and up to the member of each class of doubles (`-0.0` and `0.0`; every
    NaN; D31, D48): `check_class_determined_sound`. A `DISTINCT` or a group
    key over doubles, `MIN`, `MAX`, `MODE` and `QUANTILE_DISC` only pick a
    member of a class, which leaves the result determined (up to the class: two runs
    may give `-0.0` for `0.0`, or another NaN). False when rows may tie in
    the ORDER BY of a window or of an ordered aggregate (`first`, `last`,
    `group_concat`; without an `order_by` every row ties), when a `LIMIT`
    takes rows that tie in its `ORDER BY` or has none, when an expression
    reads a picked double and can tell the members apart (`atan2`), when the
    portable semantics leaves a value open (the median of doubles), or where the
    checker has not proved an aggregate a function of its values. The
    engine then picks, and a rerun may pick another. The proved postconditions
    hold for every choice. A rerun that must reproduce the result
    (`run(reproducible=sv.equivalent())`, a refresh, a sink's
    `reproducible=`) refuses such a plan and names each place; one whose
    observation reads the members of a class (exact doubles and zeros) also
    refuses each class pick (D48).

    The flag speaks of the portable semantics, also for a report under an
    engine's own (`semantics="duckdb"`), whose `meaning.open` lists what that
    engine leaves open. There a sum, a mean or a statistic of doubles is one
    value. An engine rounds it by its own order of
    additions, which this flag leaves out: two runs may differ in the double,
    and in a rank, a kept row or a group decided from it. A rerun that must
    reproduce the result refuses such a plan unless its observation allows the
    difference in the double."""
    _exact: bool = field(default=True, repr=False)
    """Every result the portable semantics allows is one up to row order, members of
    a class included (`check_deterministic_sound`): `deterministic` with no
    class pick and no open zero (ruling 411). The rerun and the lenses that
    read members (`zeros="exact"`) read this level; the SQL writers'
    tie-free windows read `_tie_free`."""
    _class_places: list[TiePlace] = field(default_factory=list, repr=False)
    """What the class level leaves open, one entry per place; empty exactly
    when `deterministic` (`Request.classDeterminedIn_eq`)."""
    _windows_total: bool = field(default=True, repr=False)
    """False only for the window and ordered-aggregate ties of
    `deterministic`."""
    _table_ignores: list[tuple[list[str], list[str]]] = field(default_factory=list, repr=False)
    """For each table condition of the postconditions, the open aggregate columns it reads and the
    components the observation ignores that it depends on, as the checker reports them (#1071)."""
    _tie_places: list[TiePlace] = field(default_factory=list, repr=False)
    """Where the plan leaves its result open, one entry per window, ordered
    aggregate, `LIMIT` or value the portable semantics leaves open, class picks
    (kind `"class"`) and open zeros (kind `"zero"`) included; empty exactly
    when `_exact` (`Request.deterministicIn_eq`)."""
    issues: list[Issue] = field(default_factory=list)
    """Runtime errors, SUM overflows among them, the checker could not rule out; when
    empty, the transformation provably runs without them."""
    _guard_free: bool = field(default=False, repr=False)
    """The only issues are assumed ones (`SUM`s that may overflow, double
    operations that may give `±∞`, which keep their checks): on data that meets
    the preconditions, the transformation's SQL (`sverify.engines.plan.to_sql`)
    and Polars plan give the same result with `guards=False`, without
    per-row checks (`Rel.guardFree_sound`)."""
    _unchecked: dict | None = field(default=None, repr=False)
    """The expressions that run correctly without their checks, on data that
    meets the preconditions (`Rel.evalG_marks`), as a tree parallel to the
    plan the checker writes; pass it to `sverify.engines.plan.to_sql(...,
    unchecked=...)` with `written_plan`'s output, and only the other
    expressions keep their checks (ruling 228). None when
    Lean found none (a left join with a filter on its right side, for one)."""
    _optimized: dict | None = field(default=None, repr=False)
    """The transformation as a Substrait JSON plan, rewritten by every rule with
    the facts and keys of the preconditions (`Rel.optimize` in
    `analysis/Sverify/Analysis/Semantic.lean`), for inspection: for example a
    `DISTINCT` over a key is gone. On data that meets the preconditions it gives
    the same rows (`check_optimized_sound`), which says nothing of the errors it
    raises, so no theorem licenses running it. The plan an engine runs is
    `_run_plan` (`check_run_plan_sound`). None if Lean did not return one."""
    _optimized_rules: list[str] = field(default_factory=list, repr=False, compare=False)
    """The rules of the rewrite in `optimized`, with every rule on, by id
    (`_rule_ids` of the checker's `rewrites`): what `Rel.optimize` does, which
    the tests of the rules and the bench read. A run reads `_rewrite_rules`."""
    _rewrite_rules: list[str] = field(default_factory=list, repr=False)
    """The rules that fired in the plan to run (`_run_plan`), by id such as
    `"distinct_key"`, in the order they first fired (the checker's
    `run_rules`); empty where a gate keeps the plan as written."""
    _fk_joins: list[tuple[str, str, str, str, bool]] = field(default_factory=list, repr=False)
    """The transformation's left joins on a foreign key, as (table, column,
    referenced table, column, declared): the proofs read the declared ones as
    inner joins, since every left row has a match (`contract_sound_all_fk`);
    for the others, `references` would be what the join needs."""
    _run_plan: dict | None = field(default=None, repr=False)
    """The plan an engine runs on a route that rests on this report
    (`_plan_to_run`): the transformation rewritten by the rules the gate turns
    on, where every gate passes (`Request.runPlanIn` in
    `SubstraitLean/RunPlan.lean`, `check_run_plan_sound`). None where a gate
    keeps the plan as written (`_run_gate`)."""
    _run_gate: RewriteGate | None = field(default=None, repr=False)
    """The gate that kept the plan as written (`RewriteGate`), or None where
    the plan to run is the rewrite."""
    _run_unchecked: dict | None = field(default=None, repr=False)
    """`_unchecked` for `_run_plan`, as the checker writes it: the marks of
    its expressions (ruling 226)."""
    _unchecked_on: dict | None = field(default=None, repr=False)
    """For each of `_unchecked` (`"plan"`) and `_run_unchecked` (`"run"`),
    the engines whose run may stop at a limit of the engine, each with those
    checks (`"kept"`), by kind and operation (`Epsilon.engineStops`, #6141). An
    engine that reads marks and keeps a check the reference leaves out has
    `"marks"` of its own: where an operation on a double the engine rounds is
    not shown finite there, its check stays written (`Rel.marks` with `ok`,
    #5230)."""
    _exact_lowering: dict[str, bool] | None = field(default=None, repr=False)
    """Per engine with a lowering, whether the
    plan as written is lowered by exact entries (`Rel.ExactOnB`): an engine runs
    it guard-free only where it is (`Engine.PolarsSide`, ruling 282). None
    where the checker wrote none (an older one)."""
    _run_exact_lowering: dict[str, bool] | None = field(default=None, repr=False)
    """`_exact_lowering` for `_run_plan`."""
    _run_engines: dict[str, bool] | None = field(default=None, repr=False)
    """Per engine of the checker's entries, whether it runs `_run_plan` past the
    `near` gate, asked at its own table (`Request.nearAt`, ruling 494 R3); an
    engine the checker has no entry for runs the plan as written. None where
    `_run_plan` is, or where the checker gave no answer, as an older one does."""

    _input_checks: list[dict] | None = field(default=None, repr=False)
    """The checker's plans of the row preconditions (D4, #4641): for each
    table with one, `{"table", "plan", "indices"}`, the plan in the written form, its
    columns each checking the `requires` plan at its index (`table_check`)."""

    _assumed_check: tuple[dict, list[tuple[str, str]]] | None = field(default=None, repr=False)
    """The check of the assumed issues (#2018, ruling 195): a plan of one row
    whose columns say where an issue of `assumed` occurs on the data, on the
    plan as written (`assumedCheck`, `Sverify/Analysis/AssumedCheck.lean`),
    and the issue each column checks, by the checker's kind and expression.
    None without assumed issues."""
    _standalone: bool = field(default=False, repr=False)
    """Whether the checker found the check's plan free of choices, so it runs as a
    statement of its own on any runner (`assumed_check.standalone`: the plan is
    well-formed and `Rel.detPlan` holds; ruling 482, amendment Q). False where the
    checker gives no answer, as an older one does."""
    _assumed_evidence: dict[str, Any] | None = field(default=None, repr=False)
    """What a pass of the assumed check proves: `covered`, whether a theorem covers each
    assumed issue, and `tested_because`, why not. None without a check, or where the checker
    or the document didn't say."""
    _assumed_moved: list[tuple[str, str, tuple[str, ...]]] = field(default_factory=list, repr=False)
    """Under an engine's own verdict, the assumed issues whose check reads rows that the
    engine may choose otherwise in each statement, by the checker's kind and expression,
    with the options that decide it (`assumedMoved`; ruling 521, amendments Z and AB)."""
    _run_gates: dict[str, RewriteRunReason] = field(default_factory=dict, repr=False, compare=False)
    """Per engine (or `"to_sql"`), why its last run took the plan as written
    where the checker gave a rewrite (`_run_gate` is None): `"route"` (a route
    that does not rest on this report), `"unchecked"` (the run did not check
    the preconditions on its data, or `to_sql` without `optimize=True`),
    `"near"` (the engine's table keeps the plan as written: `_run_engines`),
    `"optimize"` (`run(optimize=False)`) or `"writer"` (the engine's writer
    refused the rewrite). A run's own gate, apart from
    the checker's (ruling 150, C2)."""
    _proposals: list[Proposal] = field(default_factory=list, repr=False, compare=False)
    """`Rewrites.proposals`, appended to by `sverify.proposers.propose_rewrite`."""
    _inferred: dict[str, list[Condition]] = field(default_factory=dict, repr=False)
    """The bounds inferred to rule out overflow (`infer_bounds`), per input
    table: also in `requires`, and assumed like the rest of it."""
    _implied: dict[str, str] = field(default_factory=dict, repr=False)
    """A SQL condition per input table that every row reaching the result
    passes, given `requires` (#81, `Rel.need_eval` in
    `analysis/Sverify/Analysis/Implied.lean`): the transformation gives the same result
    on the table's rows that pass it. `sverify.io` sources read only those,
    and skip the files whose statistics rule it out."""
    assumed: list[Issue] = field(default_factory=list)
    """The `SUM`s assumed to fit their type in every group (64 bits for
    integers, the result's precision for decimals), and the operations on
    finite doubles assumed to stay finite: those the inputs' row caps
    (`max_rows`) and the values' range do not prove to fit. The job
    checks each at run time, on the data, and raises where one fails. The
    proof holds under these assumptions (`Rel.noIssue_of_assumedHold`). With
    `on_inferred="off"` they are errors instead."""
    _table_params: dict[str, str] = field(default_factory=dict, repr=False, compare=False)
    """For an input table the proof names (a base table, or the placeholder of a
    contracted upstream result), the transform's parameter it is bound to: the
    text says `requires orders`, the name in the transform's own `requires`, not
    the upstream node that feeds it (#1485)."""
    _handed_on: dict[str, dict[str, tuple[int, int]]] = field(
        default_factory=dict, repr=False, compare=False
    )
    """The ranges of integers that are proved of the earlier steps' results, by table
    and column. They are in `requires` too (`Provenance.ranges`)."""
    _params: list[str] = field(default_factory=list, repr=False)
    """The `ibis.param` values the transformation was verified with
    (`verify(..., params=...)`), as `param1 (int64) = 5`: every proof is for
    these values only."""
    _context: pa.Schema | None = field(default=None, repr=False, compare=False)
    """The context's schema where the plan reads it (D80): a run binds it."""
    _enums: Mapping[str, Collection[str]] = field(default_factory=dict, repr=False, compare=False)
    """The columns of each input table that its engine holds as an `ENUM` and the
    plan as text: `to_sql` reads them as text (#5657)."""
    _context_bound: dict[str, str] = field(default_factory=dict, repr=False, compare=False)
    """The last run's binding of the context, by column."""
    _unbound: dict[Any, str] = field(default_factory=dict, repr=False, compare=False)
    """Each `ibis.param` the transformation left unbound, with its column in
    the context (`param2`): a run binds it (`run(params=...)`, ruling 434)."""
    _hints: list[str] = field(default_factory=list, repr=False)
    """What to add to the contract for the `issues` it names (#379): bounds
    on a truncated timestamp column, or on the column an integer `SUM` adds
    up, with the largest group the bound lets fit."""
    _bounds: dict[str, tuple[int | None, int | None]] = field(
        default_factory=dict, repr=False, compare=False
    )
    """The integer bounds Lean found on each integer output column, lowest
    and highest (None: unbounded), for hints."""
    rows: int | None = None
    """At most this many output rows, from the inputs' row caps (`max_rows`
    in `requires`, `Rel.maxRows`); None if nothing bounds them."""
    _relations: list[RelationRows] = field(default_factory=list, repr=False, compare=False)
    """Each relation of the plan, from the result down in pre-order, with
    the bounds Lean proves on its rows and, for an aggregate, on the rows
    of a group (#219)."""
    meaning: Meaning | None = None
    """Under an engine's own profile (`verify(semantics="polars")`, or
    `"duckdb"`, where it is the report's verdict), the verdict on the plan's
    meaning there. None under every other semantics. The report's JSON keeps
    it (#4949); one written before that reads back with None."""
    _profile: str | None = field(default="reference", repr=False, compare=False)
    """The profile the checker's verdict is under, as its answer labels it:
    `"reference"`, `"substrait"`, or under `semantics="duckdb"` `"duckdb"`
    (ruling 375 S4). A route cites it only where it is the profile the route
    realizes (`routes.choose`). None for an answer with no label, which
    fails closed: the verdict is unproved and every route refuses."""
    semantics: Semantics = "portable"
    """The profile the report is under (`verify(semantics=...)`):
    `"portable"`, sverify's portable semantics (the portable profile); `"duckdb"`, what DuckDB
    computes; or `"substrait"`, Substrait's own. `verify(semantics="polars")` and
    `semantics="spark"` give a `"portable"` report, with the verdict under the
    engine's own profile in `meaning`."""
    engine_version: str | None = None
    """The engine version the profile of `semantics` describes: the version
    its facts were probed at (the first, where they were probed at several).
    None under the portable semantics and `"substrait"`, which describe no engine.
    A tool that runs the plan's SQL on its own engine (dbt) compares it with
    the installed version; `run` checks it itself (`EngineVersionError`)."""
    internal_plan: str | None = field(default=None, repr=False, compare=False)
    """The plan the report is about, as Substrait protobuf JSON: the
    transformation as `verify` compiled it and Lean checked it, with the
    `params` bound and the SQL lifted with `semantics`. `run` runs it."""
    lenses: Lenses = field(default_factory=lambda: _observation.PLAN_BOUND)
    """What the result's consumer observes (`sv.equivalent` in `ensures`).
    When `ensures` names none: rows and list elements as multisets, one zero
    and one NaN (`zeros="canon"`), doubles within the plan's bound
    (`floats="plan"`, printed with the bound, `epsilon`) and other values
    exact (`sverify.observation.PLAN_BOUND`). Under
    the plan's bound a run holds the double columns a postcondition reads
    to their exact value (`sverify.routes.observed`)."""
    _stated: bool = field(default=False, repr=False, compare=False)
    """Whether `ensures` names the observation (`sv.equivalent`)."""
    _floats_on: dict[str, list[str]] = field(default_factory=dict, repr=False, compare=False)
    """Where the observation asks for exact doubles or a tolerance: per
    engine the portable semantics translates to, why that engine's doubles may not
    meet it (empty where they do), checked against the plan's bound
    (`epsilon`) at `verify`. Empty under `floats="plan"`, which every
    engine meets. Where no engine meets it, the plan is not proved
    (`floats_unmet`)."""
    _depends: list[dict] | None = field(default=None, repr=False, compare=False)
    """The options of the profile the proof depends on (`docs/core-semantics.md`,
    step 3c), as the checker reports them: `{"group", "option",
    "behaviours"}` rows. None when the checker does not report them; the
    option-wise transfer check then takes every option of every group the
    plan calls."""
    routes: dict[str, Route] = field(default_factory=dict, repr=False, compare=False)
    """The route each engine ran the plan by (`run(..., route=...)`), by
    engine name."""
    _contract: dict | None = field(default=None, repr=False, compare=False)
    """The request the checker proved, for a check under another profile."""
    _transfer: list[dict] | None = field(default=None, repr=False, compare=False)
    """Under `semantics="substrait"`, the options where Substrait allows more
    than the portable semantics, and under `"duckdb"`, those where DuckDB orders
    values otherwise (ruling 575), so that the portable profile's proof does not carry over:
    `{"group", "option", "preferences", "substrait", "reference"}` rows, each
    with the behaviours the profile allows. Empty when it carries over; None
    under every other profile."""
    output: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)
    """The output's columns with their Ibis types, a decimal's precision and
    scale as the portable semantics types them (`docs/portable-semantics.md`, Decimals):
    the checker's, which a run returns, not Ibis's. A column is not nullable
    where the checker proves it never NULL (`count(*)`, a key, a column of
    a NOT NULL input), from what it established about it (`facts`); a stored
    node of a proved report writes those as NOT NULL columns. These are the
    plan's types, which `run` and `to_sql` give. Under `semantics="duckdb"`,
    DuckDB running the SQL as written may type a column wider: a `SUM` of
    integers is a `HUGEINT` there, and `BIGINT` here (#703)."""
    _epsilon: dict[str, dict[str, Any]] | None = field(default=None, repr=False, compare=False)
    """How far each double output column may be from a result the portable semantics
    allows on an engine whose summation order differs (`{"abs", "rel"}` per
    column, #568), as the checker computes it for this plan; None where it
    does not."""
    _asof_checks: list[dict[str, Any]] = field(default_factory=list, repr=False, compare=False)
    """The plan's as-of joins (#1447, `Rel.asofSite`): where each is and what
    it joins on, and whether it keeps one row per left row (`left_exact`). An
    engine's writer reads the sites of the plan it takes itself
    (`sverify._checker.asof_sites`) and runs each as the engine's own as-of
    join."""
    _margin_checks: list[dict[str, Any]] = field(default_factory=list, repr=False, compare=False)
    """The margin checks of the plan's threshold filters on double sums
    (#929): per filter, a plan in the written form that counts the groups whose sum lies within
    its bound's margin of the threshold (`Rel.marginCheck`). `run` runs each
    on the engine before the plan (`_check_margins`); `rows_exact` holds
    given them."""
    black_boxes: Mapping[str, tuple[Law, ...]] = field(
        default_factory=dict, repr=False, compare=False
    )
    """The black boxes the transformation and its conditions call, in the order of first call,
    each with the laws its row declares, as `sverify.black_box.Law` tuples
    (`("non_null",)`, `("at_least", 0)`), from the checker (#1484). The proofs
    trust a black box for these laws, its signature and its strictness, and
    `test_black_box.py` tests them (D16); no run checks them on the data. The
    verdict does not read this field."""
    _margin_flags: dict[str, int] = field(default_factory=dict, repr=False, compare=False)
    """After a run with `on_inferred="warn"`, per engine, the groups the
    margin checks flagged (#929): for those, the contract holds up to the
    sum's bound."""
    _rows_exact: dict[str, bool] | None = field(default=None, repr=False, compare=False)
    """Per engine, whether every filter, key and sort of the plan keeps the
    same rows and groups under the columns' `ε` (#568's threshold rule): a
    comparison on a double whose threshold lies within `ε` of its range may
    flip. None where the checker does not say."""
    _engines: dict[str, dict[str, Any]] | None = field(default=None, repr=False, compare=False)
    """Per engine, the checker's verdict on the plan's translation from the
    portable semantics (`SubstraitLean/Realize.lean`, #1166): its class and evidence
    over the options the proof depends on, the theorems and facts, the shims,
    the options realized only up to an observation, what refuses it, and the
    transfer check from each other profile. None from a checker without it."""
    _checker: Mapping[str, Any] = field(default_factory=dict, repr=False, compare=False)
    """The checker that made this report (`sverify._checker.checker_record`,
    #3705): the `sverify` version that verified the plan (#4961),
    `generated_proofs`, its binary's `sha256` and its `source`, and the host
    it ran on, its `platform` and `libm` (#3794), and the package and seal of
    each manifest it loaded an engine from (#5018). A report read back keeps
    it, so writing it again keeps the version that verified it. Empty in a
    report read back from one written before 1.0."""

    @property
    def _generated_proofs(self) -> bool | None:
        """Whether the checker that made this report had checked its generated
        lift and lowering proofs (`substrait-check --build`); None where it
        does not say. A checker without them proves with `sorry` in their
        place."""
        return self._checker.get("generated_proofs")

    _sorted: bool | None = field(default=None, repr=False, compare=False)
    """Whether the plan's result comes out of a sort, as the checker reads it."""
    _sequence_determined: bool = field(default=False, repr=False, compare=False)
    """Every result the portable semantics allows is its result row by row
    (`check_sequence_determined_sound`): `_exact`, and the result comes out of
    a sort whose columns contain a key of its input, so no rows tie. What a
    `rows="sequence"` observation needs."""
    _conditions: dict[str, list[Condition]] = field(default_factory=dict, repr=False, compare=False)
    _dialect: Literal["ibis", "sql"] = field(default="ibis", repr=False, compare=False)
    """The language of the transformation: the report names functions and
    writes code in it."""
    ties: dict[str, list[str]] = field(default_factory=dict, repr=False, compare=False)
    """For a result not determined up to row order (`deterministic`), the
    `sv.unique(...)` per input table that would determine it: the partition
    (or grouping) and order columns of its windows and ordered aggregates."""
    sql_front_ends: tuple[Reading, ...] = field(default=(), compare=False)
    """The SQL front-ends that read the transformation's SQL, one per dialect
    (`sverify.sql(dialect=)`, DuckDB's for a SQL string), each with its
    package, version and what its reading assumes: what the SQL means is
    theirs (`docs/trusted-base.md`). Empty for a transformation without SQL."""
    dialect_differences: tuple[DialectDifference, ...] = field(default=(), compare=False)
    """For SQL, where the portable semantics reads the text differently from DuckDB, as
    a value it gives and DuckDB does not: a double or decimal cast to an
    integer (the portable semantics truncates, DuckDB rounds) and `corr` of one pair
    or a constant side (NULL, NaN). Each entry has the construct, where it
    is, both readings, an example, and the spellings that mean the same under
    both semantics. It covers the DuckDB SQL inside an Ibis transformation too, such as
    an `sv.sql` step, and is empty where there is none (`docs/portable-semantics.md`,
    "DuckDB SQL under the portable semantics"). The verdict is unchanged: the list says what the
    proof covers."""
    # What an inferred precondition does (`verify(on_inferred=...)`): an error
    # unless the caller says otherwise (D23).
    _no_facts: str | None = field(default=None, repr=False, compare=False)
    """Why `facts` is empty, where the plan has an open measure: the analysis
    covers one order of the rows (ruling 383). None where it keeps them."""
    _stated_facts: dict[str, ColumnFacts] | None = field(default=None, repr=False, compare=False)
    """`facts` under the stated preconditions alone, before sverify inferred
    any (#701); None where it inferred none."""
    _on_inferred: OnInferred = field(default="error", repr=False, compare=False)
    """What the inferred preconditions (`inferred`) do to the proof
    (`verify(on_inferred=...)`): with `"error"`, a plan that needs one is
    not proved (`needed`)."""
    _inferred_from: dict[str, Issue] = field(default_factory=dict, repr=False, compare=False)
    """For each inferred precondition (by label), the runtime error it rules
    out: where it came from."""
    """The preconditions per input table, as conditions: `requires` and
    the bounds inferred (`inferred`). `check_inputs` checks them on data."""
    _postconditions: list[Condition] = field(default_factory=list, repr=False, compare=False)
    """The postconditions, as conditions, in the order of `ensures`
    (`to_substrait` ships them)."""
    inputs: dict[str, ibis.Schema] = field(default_factory=dict, repr=False, compare=False)
    """The schema of each input table the plan reads, by table name: the
    columns `requires` may name, per table, as `output` holds those
    `ensures` may name."""
    preconditions: list[Discharged] = field(default_factory=list, repr=False, compare=False)
    """How each precondition on a bound input was established in the call
    that made this report: from its schema, from metadata (`sverify.io`
    tables) or on the data. Empty for a report of unbound tables; a refresh
    reports its own (`StageRefresh.preconditions`)."""

    def to_json(self, indent: int | None = None) -> str:
        """The report as a versioned JSON document, for CI jobs and tools,
        in the format of `sverify/schemas/report.schema.json`:
        its `format` number, the verdict, each postcondition with its status and
        `reason`, the runtime errors and assumptions, `needs`, the facts on
        each output column, the routes engines ran the plan by, and the rest
        `str(report)` says. Conditions appear as their labels. Within 1.x
        the format only gains keys (`docs/stability.md`).

        Args:
            indent: Indent the JSON by this many spaces; None writes one line.

        Returns:
            The JSON document, keys sorted.
        """
        return json.dumps(_hooks.report_json().to_json(self), indent=indent, sort_keys=True)

    @staticmethod
    def from_json(data: str | Mapping[str, Any]) -> Report:
        """A report from what `to_json` wrote, by this version of sverify or
        an earlier one. Keys this version does not know are left out.

        The report has the same verdict, postconditions, issues, needs,
        facts and routes. It holds no plan, and its conditions are their
        labels, so it does not `run`, `check_inputs` or `to_substrait`.

        Args:
            data: The JSON, as text or parsed.

        Returns:
            The report.

        Raises:
            ValueError: The document's `format` is newer than this version
                reads, or older than format 2 (sverify 0.6 and 0.7 wrote format 1).
        """
        return _hooks.report_json().from_json(data)

    @staticmethod
    def from_substrait(data: str | bytes | Mapping[str, Any]) -> Report:
        """Read a plan `to_substrait` exported, and prove its contract again
        with the checker.

        The plan goes to the checker as it was exported, pinned options,
        shims and all, with the preconditions and postconditions it
        carries; the report says what the checker proves of it now. For an
        export of a verified plan, the verdict is `PROVED` again, with the same
        postconditions.

        Args:
            data: The export: protobuf JSON (a string or its dict) or bytes.

        Returns:
            A `Report` of the plan: its postconditions with their status,
            the runtime errors the checker cannot rule out, the facts on
            each output column and the options the proof depends on. Facts
            are in Lean's notation, and nothing is known of the Ibis types.

        Raises:
            ValueError: The plan carries no sverify contract, declares a
                function under another extension than `to_substrait` does,
                or the checker rejects it.
        """
        return _hooks.export()._recheck(data)

    @overload
    def to_substrait(
        self,
        format: Literal["json"] = "json",
        *,
        shims: Literal["apply", "annotate", "refuse"] = "apply",
    ) -> str: ...

    @overload
    def to_substrait(
        self,
        format: Literal["binary"],
        *,
        shims: Literal["apply", "annotate", "refuse"] = "apply",
    ) -> bytes: ...

    def to_substrait(
        self,
        format: Literal["json", "binary"] = "json",
        *,
        shims: Literal["apply", "annotate", "refuse"] = "apply",
    ) -> str | bytes:
        """The verified plan for any conforming Substrait consumer, with its
        contract as metadata.

        Every function call names its YAML's URN, its compound name and its
        output type (Substrait 0.106). Every option the proof depends on
        (`depends`) is pinned in the call's options at the portable profile's
        behaviour. Where Substrait has no option for a choice the proof uses
        (a spec gap, `docs/upstream/bugs/ST-*.json`), `shims` decides: `"apply"`
        rewrites the plan into well-specified Substrait, `"annotate"` keeps
        it and records the choice in the metadata as an assumption the
        consumer must honour, and `"refuse"` refuses the export. A gap where
        the portable semantics raises needs no shim in any mode: the preconditions,
        which travel with the plan, rule those inputs out.

        The contract travels in the plan's `advanced_extensions` as an
        `io.sverify.substrait.v1.Contract`: `requires` (declared, inferred
        and assumed) and `ensures`, each in your terms and as a Substrait
        plan, and a manifest (the profile, the pinned options, the shims and
        assumptions, the observation the result holds up to, the Substrait
        version and extension URNs, sverify's version). `sv.Report.from_substrait`
        reads it back and proves the contract again.

        Args:
            format: `"json"` (protobuf JSON, a string) or `"binary"` (the
                serialized `substrait.Plan`).
            shims: What to do at a spec gap the proof depends on.

        Returns:
            The plan, as protobuf JSON or bytes.

        Raises:
            sverify.errors.ExportError: The report is not proved,
                or the plan has no conforming Substrait form that keeps the
                proof; the message names the reason and the gap.
        """
        return _hooks.export().export(self, format, shims=shims)

    def substrait_contract(
        self, *, shims: Literal["apply", "annotate", "refuse"] = "apply"
    ) -> dict:
        """The contract `to_substrait` embeds, as JSON, for a sidecar file."""
        return _hooks.export().contract_json(self, shims=shims)

    def to_sql(self, dialect: Any = None, *, optimize: bool = False) -> str:
        """The verified plan as SQL whose meaning is the proof's, in
        `dialect`.

        The SQL computes the proved plan; the checks `run` makes on the data first
        are left to you (see Returns). Under the default
        observation (`rows="multiset"`) a window over ties is written with its
        own sort keys alone for every dialect: which tied row gets which number
        is open in the portable semantics, so any engine's choice is allowed, and
        `deterministic` is False. Under `rows="sequence"` the numbering must
        follow the input's order, which no dialect can write for ties: the
        window is refused (`RouteError` on DuckDB and Spark, `UnsupportedError`
        on Snowflake, whose tables have no row order). On Snowflake a
        `deterministic` report lifts it.
        A plan verified under an engine's semantics
        (`semantics="duckdb"`) is written only for an engine its route
        reaches (`sverify.routes.choose`). Snowflake takes plans verified
        under the portable semantics. Run the SQL on data that meets the
        preconditions (`requires`); `run` checks them first
        (`check_inputs`).

        Args:
            dialect: `"duckdb"`, `"snowflake"` or `"spark"`, or a `Dialect`
                (`sverify.sql.dialect_of`). Default: the default engine's
                (DuckDB's where it is installed).
            optimize: Write the plan the checker rewrote with the facts of
                the preconditions (`docs/optimizations.md`, "When an engine
                runs a rewrite"), where it gave one. A rewrite is taken by
                default exactly where its preconditions are checked on the
                data, and nothing checks the data this SQL runs on: it gives
                the plan's rows only on data that meets the preconditions it
                reads, so pass it only for data you know meets them. The SQL then
                starts with a comment naming each of them in the terms of
                `requires`, and has none where the rewrite reads none. Default
                False: the plan as written.

        Returns:
            One SQL query, reading the plan's tables by the names it was
            verified with. It keeps the checks written into the query, such
            as integers at their declared width. It leaves to you the
            preconditions, for which it writes no comment, and two kinds of
            check, each with a comment at its start. One is the margin check:
            a `HAVING` on a `SUM` or `AVG` of doubles keeps the proved rows only
            where no group lies within its bound of the threshold
            (`docs/float-bounds.md`). The other is the check of each assumption
            in `assumed`: the query raises where the engine computes a value that
            breaks one, and an engine may skip a value that the result doesn't need.

        Raises:
            ValueError: The report has no plan (it was not made by
                `verify`), `dialect` is unknown, or the plan reads the
                context where the dialect cannot bind it (no engine fact, a
                statement count above one, or another type).
            sverify.errors.UnverifiedRunError: The plan is not proved.
            sverify.errors.RouteError: No route takes the plan to the
                dialect's engine.
            sverify.errors.UnsupportedError: The dialect cannot express the plan.

        Examples:
            ```python
            report = sv.verify(
                "SELECT host, max(cpu) AS m FROM t GROUP BY host",
                tables={"t": t},
                ensures=[sv.unique("host")],
            )
            print(report.to_sql("snowflake"))
            ```
        """

        internal = self._plan("write as SQL")
        if types := self._param_types():
            shown = ", ".join(_context.shown(n, t, bound=False) for n, t in types.items())
            raise ValueError(
                f"the plan reads {shown} unbound, and to_sql writes no parameters yet: "
                "bind it at verify (params=) to write its value"
            )
        d, finite, kind = self._sql_route(dialect)
        # The SQL runs on data nothing here checks, so it is the plan as
        # written unless asked: the rewrite rests on the preconditions (ruling
        # 150, C1). It is the plan the route runs (`routes.runs_rewrite`): a
        # rewrite inherits the postconditions on the routes that rest on the
        # report (T5: `verified_holds_refining`, `verified_holds_runs_refining`
        # in `Statements.lean`, #4641), and a native or re-checked route
        # checked the plan as written (N3).
        plan = self._plan_to_run(kind, checked=optimize, engine="to_sql", runs_on=d.name)
        # The checker wrote the plan with its sorts stated. A dialect that
        # refuses the rewrite refuses this call: it asked for the rewrite.
        sql = self._write(
            plan, d, finite, stated=True, checks=self._margin_checks, assumed=self._assumptions()
        )
        reads = self._rewrite_reads() if plan != written_plan(internal) else []
        if not reads:
            return sql
        # The rewrite is right only on data that meets these, which nothing
        # checks for this SQL: it says so first (ruling 322).
        head = ["-- sverify rewrote this query; it gives the plan's rows on data that meets:"]
        return "\n".join([*head, *(f"--   {r}" for r in reads), sql])

    def _assumptions(self, called: Callable[[str], str] = str) -> list[str]:
        """What the report assumes, in words, each with the tables its check reads; `called`:
        what such a table is called outside the report."""
        reads = read_tables(self._assumed_check[0]) if self._assumed_check else []
        over = f" (over {', '.join(map(called, reads))})" if reads else ""
        return [f"{_assumption(i, run=False)}{over}" for i in self.assumed]

    def _written(
        self,
        plan: str,
        dialect: Any,
        *,
        stated: bool,
        checks: Sequence[Mapping[str, Any]],
        assumed: Sequence[str],
    ) -> str:
        """`plan`, this report's plan or one that runs it (a node's), as SQL
        in `dialect` by the report's route: the engine's own doubles where
        the route keeps them (`finite`), windows without a row-order
        tiebreak where the report is tie-free, and the context bound where
        the plan reads it. A dialect that takes the engine plan gets the
        shims where its table opens one (#2902); `stated`: the plan states
        its sorts; `checks` and `assumed`: the margin checks of `plan` and what it assumes."""
        d, finite, _ = self._sql_route(dialect)
        return self._write(plan, d, finite, stated=stated, checks=checks, assumed=assumed)

    def _write(
        self,
        plan: str,
        d: Any,
        finite: Finite,
        *,
        stated: bool,
        checks: Sequence[Mapping[str, Any]],
        assumed: Sequence[str],
    ) -> str:
        """`plan` as SQL in the dialect `d` on a route `_sql_route` chose."""
        from sverify.engine import write_sql

        sql = write_sql(
            plan,
            d,
            stated=stated,
            deterministic=self._tie_free,
            finite=finite,
            rows=self._rows,
            enums=self._enums,
        )
        sql = self._bind_context(sql, d) if self._context is not None else sql
        # Nothing checks the data this SQL runs on, so it says what `run` would check (#5208).
        notes = []
        for c in checks:
            on = ", ".join(_engines.title(e) for e in sorted(c["engines"]))
            notes.append(
                f"-- the proof holds where {_margin_label(c)}; this query doesn't check it "
                f"(report.run and node.refresh do, on {on})"
            )
        # The query's own check stops only where the engine computes the value (#6944).
        # Each on one line, whatever a column or table is called.
        for what in dict.fromkeys(" ".join(a.split()) for a in assumed):
            notes.append(
                f"-- the proof holds where {what}; this query may return rows where it doesn't "
                "(report.run and node.refresh check it first)"
            )
        return "\n".join([*notes, sql])

    def _bind_context(self, sql: str, d: Any) -> str:
        """`sql`, which reads the context source `sverify_context` (D80), with
        that table bound to the engine's own `CURRENT_TIMESTAMP` and
        `CURRENT_DATE`: a CTE first in the outermost `WITH`, which every scope
        sees (ruling 395). Each column is the engine's function at its native
        type, so the SQL gives what the user's own did. The plan was proved
        for a one-row input with non-null columns (ruling 391, M5): the
        engine's fact gives one value per statement, and says it is never
        NULL (`Dialect.context_native`), and the SQL is one statement.

        Raises:
            ValueError: The dialect has no such fact, the SQL is more than one
                statement, or a context column's type is not the function's.
        """
        import sqlglot as sg

        from sverify._plugins import plugins

        reads = "the plan reads CURRENT_TIMESTAMP or CURRENT_DATE"
        plugin = plugins().get(d.name)
        if plugin is None or not _checker.engine_entry(plugin).context_fact:
            raise ValueError(
                f"{reads}, and {d.name} has no engine fact that gives them one value per "
                "statement, so its own functions would not be the one-row input the plan was "
                "proved for; run the plan with report.run, which binds the context"
            )
        if not d.context_native:
            raise ValueError(
                f"{reads}, and the {d.name} fact does not say that they are never NULL, which "
                "the plan was proved for; run the plan with report.run, which binds the context"
            )
        assert self._context is not None
        for col in self._context:
            want = d.context_native.get(col.name)
            if want is None or str(col.type) != want[1]:
                raise ValueError(
                    f"{reads}: the context's column {col.name!r} has type {col.type}, "
                    f"where {d.name}'s own function gives "
                    f"{want[1] if want else 'none for it'}; run the plan with report.run"
                )
        if len(sg.parse(sql, read=d.name)) != 1:
            raise ValueError(
                f"{reads}, and the {d.name} SQL is more than one statement, so the engine's "
                "own functions could give each its own value; run the plan with report.run"
            )
        columns = ", ".join(
            f"{d.context_native[c.name][0]} AS {d.quote(c.name)}" for c in self._context
        )
        cte = f"{d.quote(_context.CONTEXT)} AS (SELECT {columns})"
        note = (
            "-- sverify_context is the engine's own CURRENT_TIMESTAMP and CURRENT_DATE: "
            "the time of the run, one value per statement"
        )
        head = re.match(r"(?:\s*--[^\n]*\n)*\s*WITH\s+(RECURSIVE\s+)?", sql, re.IGNORECASE)
        body = f"{sql[: head.end()]}{cte}, {sql[head.end() :]}" if head else f"WITH {cte} {sql}"
        return f"{note}\n{body}"

    def _rewrite_reads(self) -> list[str]:
        """The preconditions the checker's rewrite (`_run_plan`) reads, as
        `table: label`. The checker drops each labelled entry of the request in
        turn, and one without which it gives the same plan to run stays
        dropped, so the rest suffice for the rewrite (ruling 322). One checker
        call (`"rewrite_reads"`, #3603)."""
        req = self._contract or {}
        labels = req.get("labels")
        if self._run_plan is None or not labels:
            return []
        base = {k: v for k, v in req.items() if k != "labels"}
        entries: list[tuple[tuple, list[str]]] = [
            (("requires", i), [lab]) for i, lab in enumerate(labels["requires"])
        ]
        for kind in ("keys", "references", "rows_per", "ranges"):
            for t, es in (base.get(kind) or {}).items():
                labs = labels[kind].get(t, [])
                entries += [((kind, t, j), [labs[j]]) for j in range(min(len(es), len(labs)))]
        for kind in ("max_rows", "text"):
            for t, v in (base.get(kind) or {}).items():
                if v and labels[kind].get(t):
                    entries.append(((kind, t), labels[kind][t]))
        request = {**base, "rewrite_reads": [list(key) for key, _ in entries]}
        code, out, _ = run_checker(("--contract",), json.dumps(request))
        # A checker that fails reads every entry: none is known to be spare.
        kept = (
            _reply.entries(request, json.loads(out), "run_plan_reads", len(entries))
            if code in (0, 4)
            else range(len(entries))
        )
        return list(dict.fromkeys(lab for i in kept for lab in entries[i][1]))

    @property
    def rewrites(self) -> Rewrites:
        """What the checker rewrote in the plan with the facts of `requires`, and
        why a run took the plan as written where it did.

        `run` takes the rewrite, and `to_sql(optimize=True)` writes it, where the
        preconditions are checked on the data; every rewrite is proved to give the
        plan's rows (`Rel.optimize_sound`). The read is a snapshot: `runs` fills as
        runs happen."""
        return Rewrites(
            rules=tuple(self._rewrite_rules),
            gate=self._run_gate,
            runs=dict(self._run_gates),
            proposals=tuple(self._proposals),
        )

    @property
    def _tie_free(self) -> bool:
        """Does the plan leave the order of its ties to no engine: `_exact`, or
        each place it leaves open is a zero an engine's additions pick (kind
        `"zero"`, ruling 411), where `Rel.detPlan` holds? The SQL writers'
        tie-free windows and a run's tie-free sorts read this, so an open zero
        moves no route or run (ruling 411 Z4)."""
        places = self._tie_places
        return self._exact or (bool(places) and all(t.kind == "zero" for t in places))

    @property
    def _rows(self) -> Literal["sequence", "multiset"]:
        """What the observation reads of the rows, as `to_sql`'s `rows`:
        their order only under a `rows="sequence"` lens."""
        return "sequence" if self.lenses.rows == "sequence" else "multiset"

    def _run_rows(
        self,
        target: str,
        *,
        checked: bool,
        reproducible: Lenses | None,
        shared: Shared | None = None,
    ) -> tuple[Literal["multiset"] | None, str | None]:
        """What a run on `target` hands a runner that numbers the rows to keep
        Lean's order (`Dialect.rows`), and why it keeps the numbering
        where it does (ruling 223 O2, ruling 300 Q4).

        - Under a lens whose `rows` is not `"sequence"`, and without a
          `reproducible=` whose `rows` is, the order is not observed and
          `Rel.Allowed` leaves it open: `"multiset"`, which rests on the lens
          alone and needs no data.
        - Under `rows="sequence"`, the numbering goes only where the checker
          proved every allowed result the same row by row
          (`_sequence_determined`, `check_sequence_determined_sound`), on a run
          that checked the preconditions it rests on.
        - A margin check that reads open choices (`_margin_choices`) is a
          statement of its own over the rows below the sum, so it can't read the
          run's choices: the numbering stays for that run, and the second value
          says why for the route's warnings. Where the check and the run read
          that input from one table (`shared`, `_share_margins`), they read one
          choice, and the numbering goes.
        - The check of the assumed preconditions is one too: where its plan
          holds an open choice (`_assumed_choices`: the checker did not find it
          free of choices, and the report is not determined at the class
          level), a window whose value is only a value included, the numbering
          stays, so the check and the run take the same rows and the same tie
          order (ruling 480, amendment D; ruling 482, amendment R Y4).

        Returns:
            `"multiset"` to leave the numbering out, None for the runner's own
            `rows`; and the reason it stays, or None."""
        sequence = self._rows == "sequence" or (
            reproducible is not None and reproducible.rows == "sequence"
        )
        if sequence:
            return ("multiset" if checked and self._sequence_determined else None), None
        if choices := self._margin_choices(target, shared):
            return None, (
                f"the rows keep Lean's order: the margin check evaluates {choices} "
                "in a statement of its own, which reads the run's choices only so"
            )
        if choices := self._assumed_choices():
            why = (
                "the rows keep Lean's order: the check of the assumed preconditions "
                f"evaluates {' and '.join(choices)} in a statement of its own, which "
                "reads the run's choices only so"
            )
            from sverify.sql.core import UNNAMED_CHOICE

            if choices == [UNNAMED_CHOICE]:
                return None, why
            return None, (
                f"{why}; declare an order key unique, or order by a key that includes "
                "one, to drop the numbering"
            )
        return "multiset", None

    def _margin_choices(self, target: str, shared: Shared | None = None) -> str:
        """The open choices (`open_choices`: a `LIMIT` or a window over ties)
        below the sums of the margin checks that run on `target`, in words, or
        `""`; not those of a check that reads its input from the run's table
        (`shared`). A deterministic report has none: its choices give one result."""
        from sverify.sql.core import ROW_WINDOW_CHOICE

        # Every window is a choice here already (ruling 480 B4).
        found = {
            c
            for chk, choices in self._open_margin_checks(target)
            if shared is None or shared.check(chk) is None
            for c in choices
            if c != ROW_WINDOW_CHOICE
        }
        return " and ".join(sorted(found))

    def _margins_on(self, target: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
        """The margin checks that a run on the engine named `target` needs, each with the
        checker's entry for it: the one place that looks an engine up in them. A check without
        an entry isn't needed there: its threshold rule refused the route.

        Raises:
            ValueError: `target` is no engine's own name, such as `"DUCKDB"` or a session. No
                check would be found, and none would run (#6016).
        """
        from sverify import _plugins

        known = {e for chk in self._margin_checks for e in chk.get("engines") or {}}
        if self._margin_checks and target not in known and target not in _plugins.plugins():
            raise ValueError(f"no engine is named {target!r} (`routes.engine_name`)")
        found = [(chk, (chk.get("engines") or {}).get(target)) for chk in self._margin_checks]
        return [(chk, on) for chk, on in found if on is not None]

    def _open_margin_checks(self, target: str) -> list[tuple[dict[str, Any], list[str]]]:
        """The margin checks that run on `target` with open choices below their
        sums (`open_choices`), each with them; none for a deterministic report.

        That holds under an engine's own verdict too, though the flag is the
        portable semantics' (ruling 521 W1). A check's outcome backs two
        things there: a statement about the portable rows, which that verdict
        doesn't make, and the answer that a rerun gives the same rows. The
        second needs every row decision exact on the engine (`_rows_exact`).
        Where they are, the engine's rows are the portable ones and the flag
        speaks for them; where not, the rerun check refuses."""
        from sverify.sql.core import plan_choices

        if self.deterministic:
            return []
        out = []
        for chk, _on in self._margins_on(target):
            if choices := plan_choices(json.dumps(chk["plan"])):
                out.append((chk, list(choices)))
        return out

    def _share_margins(
        self,
        con: Connection,
        engine: Any,
        target: str,
        plan: str,
        reproducible: Lenses | None,
        streaming: str,
        finite: Finite,
    ) -> Shared | None:
        """The inputs of the margin checks over open choices (`_open_margin_checks`)
        run once into tables, which the checks and the run read (#2792,
        `sverify._margin_input`), so the run needs no ordinal for them
        (`_run_rows`). None where the run keeps the ordinal for its own sake: a
        `rows="sequence"` lens or `reproducible=`, a runner that numbers no rows,
        the checker's rewrite or an as-of join's native form (the run's plan is
        not the plan as written), `streaming="require"` (the run would be two
        Polars plans), or a check without such an input (a window's, ruling 307)."""
        from sverify import _plugins
        from sverify._margin_input import share

        plugin = _plugins.find(target)
        if (
            self._rows == "sequence"
            or reproducible is not None
            or streaming == "require"
            or self._asof_checks
            or plugin is None
            or _engines.rows(plugin) != "sequence"
            or self.internal_plan is None
            or plan != written_plan(self.internal_plan)
        ):
            return None
        checks = [chk for chk, _ in self._open_margin_checks(target)]
        if not checks or (shared := share(plan, checks)) is None:
            return None
        try:
            # An aggregate reads the input, in any order (`Rel.allowed_substRead`).
            filled = shared.fill(
                con,
                lambda p: _run_plan(
                    con, p, engine, finite=finite, tie_free=self._tie_free, rows="multiset"
                ),
            )
        except UnsupportedError:
            filled = False
        except BaseException:
            shared.drop(con)
            raise
        if not filled:
            shared.drop(con)
            return None
        return shared

    def _plan_to_run(
        self, kind: str | None, *, checked: bool, engine: str, runs_on: str | None = None
    ) -> str:
        """The plan `engine` runs on the route `kind`, as JSON text: the
        checker's plan to run (`_run_plan`) where the route rests on this
        report (`routes.runs_rewrite`), the run checked the preconditions on
        its data (`checked`), since every rewrite rests on them (ruling 150,
        C1), and the checker's `near` gate passed at the table of the engine
        the plan runs on (`runs_on`, `engine` by default; `_run_engines`,
        ruling 494 R3); the plan as written otherwise, with the reason in
        `_run_gates[engine]`. The one place a run reads the plan (#1787)."""
        from sverify import routes

        assert self.internal_plan is not None
        written = written_plan(self.internal_plan)
        if self._run_plan is None:
            return written
        if not routes.runs_rewrite(kind):
            self._run_gates[engine] = "route"
            return written
        if not checked:
            self._run_gates[engine] = "unchecked"
            return written
        if self._run_engines is not None and not self._run_engines.get(runs_on or engine, False):
            self._run_gates[engine] = "near"
            return written
        self._run_gates.pop(engine, None)
        return json.dumps(self._run_plan)

    def _marks_of(self, plan: str, engine: str = "") -> dict | None:
        """The checker's marks (`Rel.marks`) of `plan`, the plan a run runs
        on `engine`: `_run_unchecked` for the rewrite, `_unchecked` for the plan
        as written (`_unchecked`), each the marks of the root the checker
        writes (ruling 228), less the expressions that keep a check on
        `engine` (`_unchecked_on`, #5230; none where `engine` is empty); None where the checker
        gave none (ruling 223, M2), and where they are of another shape than the plan
        the writer reads, so every check stays (ruling 226, N1-N3)."""
        from sverify.sql.core import Unsupported, read_plan
        from sverify.sql.core._base import unchecked_slots

        marks = None
        which = None
        if self._run_plan is not None and plan == json.dumps(self._run_plan):
            marks, which = self._run_unchecked, "run"
        elif self.internal_plan is not None and plan == written_plan(self.internal_plan):
            marks, which = self._unchecked, "plan"
        if marks is None:
            return None
        marks = (((self._unchecked_on or {}).get(which) or {}).get(engine) or {}).get(
            "marks", marks
        )
        try:
            unchecked_slots(read_plan(json.loads(plan)), marks)
        except Unsupported:
            return None
        return marks

    def _kept_checks(self, engine: str, *, own: bool = False) -> tuple[str, ...]:
        """The checks `engine`'s run may stop on at a limit of the engine, where the
        reference has a value, as the checker lists them (`_unchecked_on`) and
        `sverify._stops` words them (#5230, #6141, rulings 521 T1 and 578). The checks of
        the plan as written and of its rewrite together: a run runs one of them, so a
        route may list a check the rewrite has removed. `own`: the run is under the
        engine's own semantics."""
        kept = (
            (((self._unchecked_on or {}).get(which) or {}).get(engine) or {}).get("kept", ())
            for which in ("plan", "run")
        )
        found = dict.fromkeys((k["kind"], k["operation"]) for ks in kept for k in ks)
        # An engine's own semantics lets an operation's infinity through (`_finite`).
        free = {(_stops.INFINITE, op) for op in _stops.OPERATIONS} if own else set()
        return tuple(_stops.route_line(*k) for k in found if k not in free)

    def _note_guard_free(self, engine: str, theorem: str) -> None:
        """Say on `engine`'s route that the run drops its per-row checks under
        `theorem`, and the column ranges of `requires` it takes as given
        (ruling 320 G5, ruling 368). Called where `run` takes the guard-free
        path, so the line and the run are one decision (H3). The list may
        over-name (H1): every name is checked on the run's tables first."""
        # The column ranges: what `check_inputs` checks (`_conditions`, also on a
        # report read back by `from_substrait`) but the conditions on the whole
        # table (keys, references, row counts, arrival).
        ranges = [
            f"{self._input_name(t)}: {label(c)}"
            for t, cs in self._conditions.items()
            for c in cs
            if not isinstance(c, TableCondition)
        ]
        note = f"{_GUARD_FREE_RUN} ({theorem})"
        if ranges:
            note += (
                f", taking the column ranges in `requires` as given ({', '.join(ranges)}),"
                " which the run checks on the data first"
            )
        route = self.routes.get(engine)
        if route is not None and note not in route.warnings:
            self.routes[engine] = dataclasses.replace(route, warnings=(*route.warnings, note))

    def _lowered_exactly(self, plan: str, engine: str) -> bool:
        """Whether `engine`'s table lowers `plan`, the plan a run runs, by exact
        entries (`_exact_lowering`, `_run_exact_lowering`), as a guard-free run
        needs (`Engine.PolarsSide`, rulings 282 and 580). Fails closed: false
        where the checker's answer doesn't name the engine."""
        if self._run_plan is not None and plan == json.dumps(self._run_plan):
            exact = self._run_exact_lowering
        else:
            exact = self._exact_lowering
        return _reply.is_yes(exact, engine)

    def _with_plan(
        self,
        plan: str,
        engine: str,
        f: Callable[[str], Any],
        recheck: Callable[[str], Any] | None = None,
    ) -> Any:
        """`f` on `plan`, the plan `_plan_to_run` chose. Where `engine`'s
        writer refuses the rewrite (`UnsupportedError`), the run's own checks
        (`recheck`) and `f` on the plan as written, with `"writer"` in
        `_run_gates[engine]`: the checker accepted both, so either run is sound
        (ruling 129, E), and a run checks the plan it runs."""
        assert self.internal_plan is not None
        written = written_plan(self.internal_plan)
        if plan == written:
            return f(plan)
        try:
            return f(plan)
        except UnsupportedError:
            self._run_gates[engine] = "writer"
            if recheck is not None:
                recheck(written)
            return f(written)

    def _sql_route(self, dialect: Any) -> tuple[Any, Finite, str]:
        """The dialect `dialect` names, whether its SQL checks the portable
        profile's `±∞` precondition, and the route taken (`Route.taken`), for
        this report's plan; refused as `run` refuses it."""
        from sverify import routes
        from sverify.sql import dialect_of

        d = dialect_of(dialect)
        if d.name in routes.translations():
            chosen = routes.choose(self, d.name)
        else:
            # An engine without a profile, built in or installed
            # (`sverify.engines`), takes the reference's translation, with no
            # class claimed.
            reason = None
            if not routes.verified(self):
                reason = routes.not_verified(self)
            elif self.semantics != "portable":
                reason = (
                    f"verified under {self.semantics} semantics; {d.name} SQL is written "
                    "only for plans verified under portable semantics"
                )
            elif (changed := routes.outdated(self, d.name)) is not None:
                reason = changed
            elif self.internal_plan:
                # The writer's own refusals, which a route checks where there is
                # one (`routes.choose`, #4277).
                reason = routes.written_by(self, d, rewrite=False)
            chosen = routes.Route(
                d.name,
                None if reason else "translated",
                self.semantics,
                reason or "the portable profile's translation",
                self.deterministic,
                cls="refused" if reason else None,
            )
        if chosen.refused:
            reason = chosen.why.removesuffix("; run(..., unverified=True) runs it anyway")
            chosen = replace(chosen, why=reason)
            if not routes.verified(self):
                raise UnverifiedRunError(self, chosen)
            raise routes.RouteError(chosen)
        if checked := [c.label for c in self.ensures if c.checked and not c.portable]:
            # `run` checks these on the output; the SQL carries no check and
            # would return the rows they withhold (#4500).
            shown = ", ".join(checked)
            raise routes.RouteError(
                replace(
                    chosen,
                    cls="refused",
                    why=f"{shown} is checked on the output data, not proved, and SQL "
                    "carries no such check: run the plan with run(), or prove it",
                )
            )
        taken = chosen.taken
        assert taken is not None  # a refused route raised above
        return d, _finite(self.semantics == "portable" or taken == "translated"), taken

    @property
    def _verified_under(self) -> str:
        """The semantics `verify` read the plan and its conditions under: an
        engine's own profile (`meaning`) where it was asked for, else the
        report's."""
        return self.meaning.semantics if self.meaning is not None else self.semantics

    def check_inputs(
        self,
        con: Connection,
        engine: str | None = None,
    ) -> None:
        """Check the tables of `con` against the schema the plan was verified
        for (`refuse_schema`), the preconditions (`requires`, the inferred
        bounds among them) and the issues assumed not to occur (`assumed`),
        before anything runs: a batch that breaks one is refused before the
        run, with the schema difference or the precondition as the message.

        Each table's conditions run on `engine`, or on the connection's
        engine (`con.engine`) without one, as plans: a result that is not
        TRUE, or a plan that raises, is a violation, and a condition the
        engine's writer refuses refuses the check. The assumed issues are
        checked by a plan of their own (`_check_assumed`), on the same engine.

        Args:
            con: The connection holding the tables.
            engine: The engine to check the conditions on. Default None, the
                connection's.

        Each condition reads the table's columns in the order the plan was
        verified for, whatever their order in `con`: a positional condition,
        `t[0]`, reads the column it was proved about.

        Raises:
            ValueError: The report has no plan (it was read back from JSON),
                so neither the schema nor the preconditions can be checked.
            PreconditionError: A precondition or an assumed `SUM` does not
                hold on the data, or the report holds no check for one.
        """
        plan = self._plan("check its inputs against")
        # A precondition with no check would pass data nobody looked at.
        if unchecked := self._unchecked_requires():
            raise PreconditionError(
                "no run-time check for the precondition(s) "
                + ", ".join(unchecked)
                + " of this report: refused before the run (run(check_requires=False) skips them)"
            )
        refuse_schema(json.loads(plan), con, engine)
        # Each table a condition reads: its own, and a reference's target,
        # which the plan may not read at all (#4641).
        reads: dict[str, list[Condition]] = {}
        for t, conds in self._conditions.items():
            for c in conds:
                reads.setdefault(t, []).append(c)
                if isinstance(c, References):
                    reads.setdefault(c.table, []).append(c)
        for t, conds in reads.items():
            if not con.has(t):
                # Nothing to count on: passing would vouch for data no one read (#4646).
                raise PreconditionError(
                    f"no table {t} in the connection to check "
                    + ", ".join(label(c) for c in conds)
                    + " on: refused before the run",
                    source=t,
                    condition=conds[0],
                )
        for t, conds in self._conditions.items():
            if not conds:
                continue  # nothing to check on it, there or not
            table = _in_order(con.table(t), self.inputs.get(t))
            for c, n, error, _ in checked_counts(
                table, t, conds, self._checked_request(), engine, self._verified_under
            ):
                if (n or error) and isinstance(c, _context.ClockRange):
                    # The run's clock is outside the range verify proved under (ruling 448).
                    at = self._context_bound
                    clock = ", ".join(f"{col} = {at[col]}" for col in _context.CLOCK if col in at)
                    raise PreconditionError(
                        f"the run's clock, {clock}, breaks {label(c)}, the "
                        "range the plan was proved under: refused before the run",
                        source=t,
                        condition=c,
                        rows=violating_rows(table, c),
                    )
                if (n or error) and t == _context.CONTEXT:
                    # A parameter's value: the binding breaks it, not a row.
                    types = self._param_types()
                    bound = ", ".join(
                        f"{_context.shown(col, types[col], bound=False)} = {v}"
                        for col, v in self._context_bound.items()
                        if col in types
                    )
                    raise PreconditionError(
                        f"the parameters' binding {bound} breaks {label(c)}, a "
                        "precondition the plan was proved under: refused before the run; bind "
                        "a value that meets it",
                        source=t,
                        condition=c,
                        rows=violating_rows(table, c),
                    )
                if n or error:
                    what = (
                        f"{label(c)} raised on {t}: {error}"
                        if error
                        else f"{n} row(s) of {t} violate {label(c)}"
                    )
                    raise PreconditionError(
                        f"{what}: refused before the run" + self._source(t, c),
                        source=t,
                        # A check that raised breaks no condition (ruling 482, X1).
                        condition=None if error else c,
                        rows=violating_rows(table, c),
                    )
        if self.assumed:
            self._check_assumed(con, engine if engine is not None else con.engine)

    def _one_snapshot(self, con: Connection, plan: str) -> bool:
        """Do the checks before the run and the run of `plan` read the same rows
        by construction: is every table the plan, a precondition or a referenced
        table's check reads pinned (`_pinned`)? Another input, such as a plain
        Parquet file, is trusted not to change in between
        (`docs/trusted-base.md`), so no theorem about the run is named over it
        (ruling 512, amendment A)."""
        from sverify.conditions import References
        from sverify.engine import read_tables

        tables = {*read_tables(json.loads(plan)), *self.requires}
        tables |= {
            c.table for cs in self._conditions.values() for c in cs if isinstance(c, References)
        }
        return all(con.has(t) and _pinned(con.get(t)) for t in tables)

    def _check_assumed(self, con: Connection, engine: str) -> None:
        """Check the assumed issues on the data, on `engine` (`_assumed_broken`).

        Raises:
            PreconditionError: An assumed issue occurs on the data.
        """
        if broken := self._assumed_broken(con, engine):
            labels = ", ".join(dict.fromkeys(_assumption(i) for i in broken))
            raise PreconditionError(
                f"the batch breaks an assumed precondition, {labels}: refused before the run"
            )

    def _assumed_broken(
        self,
        con: Connection,
        engine: str,
        renamed: Mapping[str, str] = MappingProxyType({}),
        among: Collection[tuple[str, str]] | None = None,
    ) -> list[Issue]:
        """The assumed issues the data breaks, none if it breaks none,
        where `con` holds each table the plan reads under its name in `renamed`, else
        its own (#2018, ruling 195): the checker's plan (`_assumed_check`) returns one
        row, one column per place in the plan as written where an issue may occur, `1`
        where it occurs on some row that place evaluates. Its verdict is a value in the
        result, which every engine computes: a guard inside the plan that runs is a side
        effect an engine skips where it needs no value (a column nothing reads, a filter
        or limit pushed below it, a join to an empty input). Those guards stay, for data
        that changes between the check and the run.

        Raises:
            PreconditionError: The report holds no check, or the rows the
                check reads are open.
        """
        if self._assumed_check is None:
            labels = ", ".join(_assumption(i) for i in self.assumed)
            raise PreconditionError(
                f"no check of the assumed precondition(s) {labels} for this report: "
                "refused before the run"
            )
        self._refuse_moved_check(among)
        # The check speaks of the reference's choices (`assumedCheck_sound`):
        # where the rows below a site are open, it and the run choose their own.
        # A LIMIT, a pick or a window whose value a filter, join, group key or
        # DISTINCT reads changes the rows a site evaluates, so the check is
        # refused as the margin check is (ruling 480). A window whose value is
        # only a value leaves those rows the same under every tie order, and only
        # values on tied rows differ; the run's own guard backs every value the
        # run reads, so the gap is an unread value that overflows under one tie
        # order alone: a stated limit, which warns (ruling 463, amendment A).
        from sverify.sql.core import UNNAMED_CHOICE
        from sverify.sql.core import WINDOW_CHOICE as _WINDOW

        if _rows_open(engine) and (choices := self._assumed_choices()):
            check = "check of the assumed preconditions"
            # An as-of join's match is such a window, which a unique `(by, on)`
            # on its right side determines (ruling 488): the exits name only
            # what works for the plan.
            unnamed = choices == [UNNAMED_CHOICE]
            self._refuse_open_rows(
                engine,
                check,
                " and ".join(c for c in choices if c != _WINDOW),
                (
                    "the check may pass on a choice the run does not take"
                    if unnamed
                    else "the check may pass on rows the run does not keep"
                )
                + ", where an overflow the run's guard does not see changes the rows it returns",
                exits=(
                    _UNNAMED_EXITS
                    if unnamed
                    else _ASOF_EXITS
                    if self._asof_checks
                    else _OPEN_ROWS_EXITS
                ),
            )
            if _WINDOW in choices:
                self._refuse_open_rows(
                    engine,
                    check,
                    _WINDOW,
                    "the check may pass on a tie order the run does not take, where a "
                    "value the run does not read overflows; declare an order key unique, "
                    "sum over a RANGE frame, or run on another engine",
                    refuse=False,
                )
        plan, issues = self._assumed_check
        plan = _renamed(plan, renamed)
        # The flags read the values the guards would stop at, so the check
        # runs without the guard against `±∞` (`finite`): its verdict is a value.
        out = run_plan(con, json.dumps(_over_held(con, plan)), engine, finite=False)
        what = "the check of the assumed preconditions"
        row = strict_row(out, len(issues), what)
        # A site's verdict is 1, 0, or NULL where it has no rows (`Site.verdict`);
        # any other value is no answer (ruling 482, amendment J, L2 and L3).
        if odd := [v for v in row if v not in (0, 1, None) or isinstance(v, float)]:
            raise PreconditionError(
                f"{what} gave {odd[0]!r}, not 1, 0 or NULL: no answer, refused before the run"
            )
        if 1 in row:
            found = {issues[j] for j, v in enumerate(row) if v == 1}
            # An issue the report shows folded with others names them all.
            if among is not None and not (found := found & set(among)):
                return []
            return [i for i in self.assumed if (i.kind, i.expr) in found] or list(self.assumed)
        return []

    def _plan(self, to: str) -> str:
        """The plan (`internal_plan`), or a refusal for a report that holds
        none, naming what it was needed `to` do."""
        if self.internal_plan is None:
            raise ValueError(
                f"this report has no plan to {to}: it was not made by sv.verify (a report "
                "read back from JSON keeps none)"
            )
        return self.internal_plan

    def _checked_request(self) -> dict[str, Any] | None:
        """The request the checker checked, with its plans of the row
        preconditions (`input_checks`): what a check on the data reads
        (`checked_counts`)."""
        if self._contract is None:
            return None
        return {**self._contract, "input_checks": self._input_checks or []}

    def _unchecked_requires(self) -> list[str]:
        """The preconditions in `requires` that `_conditions` holds no check
        for, as `table: label`."""
        have = {t: [label(c) for c in cs] for t, cs in self._conditions.items()}
        out = []
        for t, labs in self.requires.items():
            left = list(have.get(t, []))
            for lab in labs:
                if lab in left:
                    left.remove(lab)
                else:
                    out.append(f"{t}: {lab}")
        return out

    def _source(self, table: str, c: Condition) -> str:
        """Where a precondition the data breaks came from, and what to do,
        for one the report inferred."""
        lab = label(c)
        if lab not in {label(x) for x in self._inferred.get(table, [])}:
            return ""
        issue = self._inferred_from.get(lab)
        where = f" ({issue.kind} otherwise)" if issue is not None else ""
        what = f" from `{issue.what}`{where}" if issue is not None else ""
        return (
            f". The precondition was inferred{what}: drop those rows before the transform, "
            f"`{table}.filter({lab})`, and compute on the rest; or guard the "
            "operation with a CASE; or state the precondition in requires as a fact "
            "about your data"
            if issue is not None
            else f". The precondition was inferred: drop those rows first, `{table}.filter({lab})`"
        )

    def _param_types(self) -> dict[str, Any]:
        """The type of each parameter the plan reads unbound, by its column
        in the context (ruling 434)."""
        return {
            f.name: dt.dtype(f.type).copy(nullable=f.nullable)
            for f in self._context or ()
            if f.name not in _context.CLOCK
        }

    def _param_values(self, params: Mapping[Any, Any]) -> dict[str, Any]:
        """The values of a run's `params`, by column of the context, each
        checked against its parameter's type, before anything runs (ruling
        434, B2 and B3).

        Raises:
            TypeError: A key is not an `ibis.param`, or a value does not fit
                its type.
            ValueError: A key is no parameter the plan reads unbound, a value
                is missing, or NULL for a non-null type.
        """
        types = self._param_types()
        out: dict[str, Any] = {}
        for p, value in params.items():
            op = p.op() if isinstance(p, ir.Expr) else None
            if not isinstance(op, ops.ScalarParameter):
                raise TypeError(f"params keys must be ibis.param expressions, not {p!r}")
            name = self._unbound.get(op)
            if name is None:
                why = (
                    "this report was read back from JSON, which keeps no parameter to bind"
                    if types and not self._unbound
                    else "verify bound it, or the plan does not read it"
                )
                raise ValueError(f"params: ibis.param({op.dtype}) is not unbound here: {why}")
            if value is None and not op.dtype.nullable:
                raise ValueError(
                    f"params: {_context.shown(name, op.dtype, None)}, and its type is non-null"
                )
            try:
                lit = ibis.literal(value, type=op.dtype)
            except Exception as e:  # noqa: BLE001 - Ibis raises several kinds
                raise TypeError(
                    f"{value!r} is not a value of the parameter's type {op.dtype}"
                ) from e
            out[name] = lit.op().value  # pyrefly: ignore[missing-attribute]
        if missing := [n for n in types if n not in out]:
            shown = ", ".join(_context.shown(n, types[n], bound=False) for n in missing)
            raise ValueError(
                f"params: no value for {shown}: verify left it unbound, so each run binds it "
                "(report.run(con, params={param: value}))"
            )
        return out

    def run(
        self,
        con: Connection,
        engine: Engine | Any = None,
        *,
        route: RouteKind | Literal["auto"] = "auto",
        unverified: bool = False,
        reproducible: Lenses | None = None,
        check_requires: bool = True,
        streaming: Literal["allow", "require"] = "allow",
        optimize: bool = True,
        params: Mapping[Any, Any] | None = None,
    ) -> pa.Table:
        """Run the plan this report checked (`plan`) over the tables of
        `con`, so the result is the one the report is about.

        The plan reads the tables by the names it was verified with, and
        runs on `engine` as `sverify.engines.run` runs a plan, with the
        meaning `Rel.eval` gives it.

        A plan is refused (`UnverifiedRunError`), with what was not proved
        in the message, unless its verdict is `PROVED` or
        `PROVED_WITH_CHECKS`, or its only unproved postconditions are
        checked on the output (`on_unproved="check"`);
        `unverified=True` runs it anyway, and
        says so: a warning (`UnverifiedRunWarning`), the route `"unverified"`
        in `routes`, and `sverify.verified: false` in the result's schema
        metadata.

        The run first chooses how the proof reaches the engine
        (`sverify.routes.choose`): `"auto"` takes the plan natively
        where it was verified under the engine's profile, through the
        portable profile's translation where it was verified under the portable semantics,
        by the option-wise transfer check, or by a re-check under the
        engine's profile, and refuses it otherwise. The route goes into
        `routes`. Where `ensures` names no observation (`sv.equivalent`),
        the engine's doubles may differ from the portable profile's within the
        plan's bound (`epsilon`), except in the columns a postcondition
        reads.

        Args:
            con: The connection whose tables the plan reads (`sv.connect()`).
            engine: `"duckdb"`, `"polars"`, `"spark"`, or a
                Spark session. Default: the connection's engine.
            route: `"auto"` (the default) chooses a route; `"native"`,
                `"translated"` or `"transfer"` takes that one or refuses.
            unverified: Run a plan that is not proved, or an engine version
                outside its profile's range (D70), without a route. Default
                False: such a run is refused.
            reproducible: What a rerun must reproduce: the
                engine's run-to-run variation must refine it, as a sink's
                `reproducible=` states it; `sv.equivalent()` asks for the
                same rows and bits. Default None: determinism is only
                reported (`deterministic`).
            check_requires: Check the preconditions (`requires`, the
                inferred bounds among them) and the assumed `SUM`s on the
                tables of `con` before the run, and refuse a batch that
                breaks one (`check_inputs`), as
                `transform(check_requires=)` does on bound inputs. Default
                True. False skips the check, for a caller that has made it
                already (the tables are still checked against the schema the
                plan was verified for: types, NULLs, integer widths). The
                report's guarantee then holds only on data that meets the
                preconditions, and a batch that does not may raise on the
                engine. With the check, a guard-free plan on the portable profile's
                route runs without the per-row checks the checker discharged
                on data that meets them, on an engine where a theorem covers
                the lowering without them (`guard_free`; Polars, `Rel.polars_sound_divided`;
                the writer itself is tested);
                the checks of the assumed `SUM`s and `±∞` stay. Without it,
                and on the other engines, every check stays.
            streaming: On Polars, `"require"` refuses a plan any of whose
                nodes runs on the in-memory engine
                (`sverify_polars.engine.fallback_nodes`); `"allow"` (the default)
                runs it. Either way a chosen route records the nodes in
                `Route.fallbacks`.
            optimize: Run the plan the checker rewrote with the facts of the
                preconditions (`docs/optimizations.md`, "When an engine runs a
                rewrite"), where it gave one and this run checks the
                preconditions on the data (`check_requires`): a rewrite is
                taken by default exactly where its preconditions are checked
                on the data. Default True; False runs the plan as written.
            params: A value for each `ibis.param` `verify` left unbound, as
                `verify(params=...)` and Ibis's `execute(params=...)` take
                them. The run reads them from the context, and the report's
                notes show the binding. Default: none, which a plan with an
                unbound parameter refuses.

        Returns:
            The result as an Arrow table, with the transformation's output
            names.

        Raises:
            ValueError: The report has no plan (it was not made by
                `verify`), or `engine` is unknown.
            sverify.errors.UnverifiedRunError: The plan is not proved, and
                `unverified` is False. It is a `VerificationError` and a
                `RouteError`.
            sverify.errors.RouteError: No route takes the plan to `engine`,
                or, with `streaming="require"`, a node of its Polars plan
                runs on the in-memory engine.
            sverify.routes.EngineVersionError: The engine's version is
                outside its profile's range (D70), and `unverified` is False.
            sverify.errors.PreconditionError: With `check_inputs`, a
                precondition does not hold on the data: nothing ran.
            sverify.errors.PostconditionError: The result breaks a
                postcondition `on_unproved="check"` left to the output: the
                result is not returned.
            TypeError: A key of `params` is not an `ibis.param`, or its value
                is not of the parameter's type.

        Examples:
            Verify a query, then run what was verified:

            ```python
            con = sv.connect()
            con.put("t", pa.table({"host": ["a", "a", "b"], "cpu": [1, 5, 7]}))
            report = sv.verify(
                "SELECT host, max(cpu) AS m FROM t WHERE cpu > 3 GROUP BY host",
                tables={"t": con.table("t")},
                ensures=[sv.unique("host")],
            )
            result = report.run(con)  # refused if report.verdict is unproved
            ```
        """
        from sverify import _plugins, routes

        internal = self._plan("run")
        refuse_unread(self.output)
        # Checked once, before anything runs; the run inside the binding skips it.
        values = self._param_values(params or {}) if _BINDING.get() is not con else {}
        if self._context is not None and _BINDING.get() is not con:
            # The context's one row, bound afresh for this run (D80): an input
            # like the others while the run reads it. A binding the connection
            # already holds (a pipeline's) is put back afterwards.
            row = _context.bind(self._context, params=values)

            def bound() -> Any:
                self._context_bound = {
                    c: repr(v) if c in values else str(v)
                    for c in row.column_names
                    for v in [row[c][0].as_py()]
                    if c in values or not isinstance(v, bytes)  # an opaque `now`
                }
                held = con.get(_context.CONTEXT) if con.has(_context.CONTEXT) else None
                con.put(_context.CONTEXT, row)
                token = _BINDING.set(con)
                try:
                    return self.run(
                        con,
                        engine,
                        route=route,
                        unverified=unverified,
                        reproducible=reproducible,
                        check_requires=check_requires,
                        streaming=streaming,
                        optimize=optimize,
                    )
                finally:
                    _BINDING.reset(token)
                    if held is None:
                        con.drop(_context.CONTEXT)
                    else:
                        con.put(_context.CONTEXT, held)

            # Another run's binding on the connection waits for this one to end (#4502, Z8).
            return locked(con._binding, bound)
        kind: str | None = None
        target = engine if engine is not None else con.engine
        if missing := _engines.not_installed(target):
            raise missing
        # `target` runs plans, a session of the caller's included; `run_engine` is its
        # engine's own name, which every lookup takes (#6016).
        run_engine = routes.engine_name(target)
        need_profile(run_engine)
        chosen = None
        if unverified and (not routes.verified(self) or routes.no_route(self, run_engine)):
            routes.refuse_unreproducible(self, run_engine, reproducible, checks_margins=False)
            chosen = routes.unverified(self, target)
            self.routes[chosen.engine] = chosen
            kind = chosen.taken
            warnings.warn(
                f"running on {chosen.engine} unverified: {chosen.why}",
                routes.UnverifiedRunWarning,
                stacklevel=2,
            )
        else:
            try:
                chosen = routes.choose(
                    self,
                    target,
                    route,
                    reproducible=reproducible,
                    version=routes.run_version(target),
                )
            except routes.EngineVersionError as err:
                if not unverified:
                    raise
                # A proved plan on a version outside the range (D70).
                routes.refuse_unreproducible(self, run_engine, reproducible, checks_margins=False)
                chosen = routes.unverified(self, target, str(err))
                warnings.warn(
                    f"running on {chosen.engine} unverified: {chosen.why}",
                    routes.UnverifiedRunWarning,
                    stacklevel=2,
                )
            self.routes[chosen.engine] = chosen
            kind = chosen.taken
            if chosen.refused:
                if not routes.verified(self):
                    raise UnverifiedRunError(self, chosen)
                raise routes.RouteError(chosen)
        # The plan this run runs, decided once: the checks below and the run
        # read the same one.
        plan = self._plan_to_run(kind, checked=check_requires, engine=run_engine)
        # Opting out names its own gate only where it changed the plan, and
        # keeps an earlier reason ("route", "unchecked") otherwise.
        if not optimize:
            written = written_plan(internal)
            if plan != written:
                plan = written
                self._run_gates[run_engine] = "optimize"
        if check_requires:
            self.check_inputs(con, target)
        else:
            # The proof is about this schema, so it is checked whatever
            # `check_requires` says.
            refuse_schema(json.loads(internal), con, target)
        if chosen is not None:
            # Where a theorem covers this run end to end, the route names it
            # (ruling 478 amendment H): the plan that runs is decided above. Only
            # over inputs the check and the run read as one (ruling 512).
            exact = routes.with_exact_run(self, chosen, plan, checked=check_requires)
            if exact is not chosen and self._one_snapshot(con, plan):
                chosen = self.routes[chosen.engine] = exact
        plugin = _plugins.find(target)
        if plugin is not None and plugin.runner is not None and chosen is not None:
            chosen = self._record_reads(con, chosen, plugin.runner, target, plan)
        fallbacks = plugin.runner.fallbacks if plugin is not None and plugin.runner else None
        if (
            plugin is not None
            and fallbacks is not None
            and (chosen is not None or streaming == "require")
        ):
            self._streaming(con, chosen, streaming, plugin.engine, fallbacks, plan)
        # The check of an operation's overflow to ±∞ is the reference's
        # precondition (#575): it is written for a plan verified under the
        # reference, and for one that reaches the engine through the
        # reference's route. An aggregate's keeps it on every route: the
        # engine's running sum overflows where the exact one does not.
        finite = _finite(self.semantics == "portable" or kind == "translated")
        # The checks the checker discharged (#1166): where the preconditions
        # were checked on these tables and the plan runs by the reference's
        # translation, a guard-free plan runs without its per-row checks on an
        # engine where a theorem covers the lowering without them, as the checker
        # (`"guard_free_theorem"`) and the engine's record both name it; the assumed
        # issues keep theirs.
        answer = (self._engines or {}).get(run_engine) or {}
        theorem = answer.get("guard_free_theorem")
        # Short of a guard-free plan, the expressions the checker marked run
        # without their checks, the one against `±∞` included, on an engine
        # where a theorem covers the lowering so (`"marks_theorem"`, ruling 223), on
        # the same gate: the preconditions were checked on these tables.
        checked = check_requires and kind == "translated" and self.semantics == "portable"
        marked = checked and answer.get("marks_theorem") is not None
        rows: Literal["multiset"] | None = None
        # The margin checks' inputs over open choices, each run once into a table
        # the checks and the run read (`_share_margins`, #2792).
        shared: Shared | None = None

        def recheck(written: str) -> None:
            """The run's checks of the plan it runs, again for the plan as
            written after a writer refused the rewrite (the assumed issues are
            checked on the plan as written already)."""
            if plugin is not None and fallbacks is not None and chosen is not None:
                self._streaming(con, chosen, streaming, plugin.engine, fallbacks, written)

        guard_free = (
            check_requires
            and kind == "translated"
            and self.semantics == "portable"
            and self._guard_free
            # `Runner.run_tables` runs on the engine's own session, whose settings the route
            # didn't read where the caller passes one (#6847).
            and isinstance(target, str)
            and runs_guard_free(run_engine, theorem)
        )

        def run_one(plan: str) -> pa.Table:
            if shared is not None:
                # Every check kept: the theorems that let a run drop them speak
                # of the plan as written over its checked tables.
                return _run_plan(
                    con, shared.plan, engine, finite=finite, tie_free=self._tie_free, rows=rows
                )
            # A plan the table lowers with a one-sided entry (Polars's decimal
            # multiply) keeps its guards (`Engine.PolarsSide`, ruling 282).
            if guard_free and theorem is not None and self._lowered_exactly(plan, run_engine):
                self._note_guard_free(run_engine, theorem)
                return run_guard_free(con, plan, run_engine, theorem, finite=finite, rows=rows)
            return _run_plan(
                con,
                plan,
                engine,
                finite=finite,
                # A proved report's exact level justifies Spark's windows
                # without a row-order tiebreak (`to_sql`'s `deterministic`).
                tie_free=self._tie_free and kind != "unverified",
                unchecked=self._marks_of(plan, run_engine) if marked else None,
                rows=rows,
                # No runtime error is left in the plan, none is assumed (an
                # assumed `SUM` or `±∞` keeps a live check), and its
                # preconditions were checked on these tables: no check of the
                # run can fire.
                issue_free=checked and not self.issues and not self.assumed,
            )

        try:
            if kind != "unverified":
                shared = self._share_margins(
                    con, target, run_engine, plan, reproducible, streaming, finite
                )
                self._check_margins(con, target, run_engine, reproducible is not None, shared)
            # A runner that numbers the rows to keep Lean's order (`Dialect.rows`)
            # leaves the numbering out where the observation doesn't read the order
            # (`_run_rows`, ruling 300 Q4).
            if plugin is not None and _engines.rows(plugin) == "sequence":
                rows, kept = self._run_rows(
                    run_engine, checked=checked, reproducible=reproducible, shared=shared
                )
                if kept is not None and chosen is not None:
                    chosen = dataclasses.replace(chosen, warnings=(*chosen.warnings, kept))
                    self.routes[chosen.engine] = chosen
            out = self._with_plan(plan, run_engine, run_one, recheck)
        except Exception as e:
            if (oom := _store.memory_limit_error(e, "run", engine)) is not None:
                raise oom from e
            raise
        finally:
            if shared is not None:
                shared.drop(con)
        out = self._declared_widths(out)
        self._check_output(con, out, target)
        if kind == "unverified":
            meta = {**(out.schema.metadata or {}), b"sverify.verified": b"false"}
            out = out.replace_schema_metadata(meta)
        return out

    def _check_output(self, con: Connection, out: pa.Table, engine: Any) -> None:
        """Check the postconditions `on_unproved="check"` left to the data
        on the run's result, on `engine` (a name or a caller's session), before
        `run` returns it (#4267).

        Raises:
            PostconditionError: The result breaks one, or the report holds
                no condition to check it with.
        """
        todo = [p for p in self.ensures if p.checked and not self._holds(p)]
        if not todo:
            return
        name = f"__sverify_output_{uuid.uuid4().hex}"
        con.put(name, out)
        try:
            table = con.table(name)
            for p in todo:
                if p.condition is None:
                    raise PostconditionError(
                        f'no check of the postcondition {p.label}, which on_unproved="check" '
                        "left to the output: the result is withheld"
                    )
                if n := violations(table, p.condition, engine):
                    raise PostconditionError(
                        f"{n} output row(s) violate {p.label}: the result is withheld"
                    )
        finally:
            con.drop(name)

    def _declared_widths(self, out: pa.Table) -> pa.Table:
        """`out` with each integer or float column at the width `output` states, also
        inside lists, structs and maps (ruling 675 A4, #6737):
        a passed-through narrow column Polars widened to int64 goes back to its
        declared width (a native cast, exact: the values came from that width,
        ruling 121). A float32 column is the same (#1908): the checker refuses
        arithmetic on float32, so a float32 result holds float32 values, and a
        double the plan widened from one stays a double. A column of only NULLs that
        the engine gave no type (DuckDB), or an integer's in place of another
        (Polars), has the declared one (#5403)."""
        want = dict(self.output)
        fields, columns = [], []
        for f, column in zip(out.schema, out.columns, strict=True):
            ty = want.get(f.name)
            integer = pa.types.is_integer(f.type)
            if ty is None:
                pass
            elif column.null_count == len(column) and (integer or pa.types.is_null(f.type)):
                f = f.with_type(ty.to_pyarrow())
                column = pa.nulls(len(column), f.type)
            elif (t := leafwise(_declared_width, f.type, ty.to_pyarrow())) != f.type:
                f = f.with_type(t)
                column = column.cast(t)
            fields.append(f)
            columns.append(column)
        schema = pa.schema(fields, metadata=out.schema.metadata)
        return out if schema.equals(out.schema) else pa.table(columns, schema=schema)

    def _check_margins(
        self,
        con: Connection,
        engine: Any,
        target: str,
        deterministic: bool = False,
        shared: Shared | None = None,
        renamed: Mapping[str, str] = MappingProxyType({}),
        stores: bool = False,
    ) -> int:
        """Run the margin checks of the plan's threshold filters on double
        sums (`Rel.marginCheck`) on `engine`, on the tables of `con`
        the plan reads too, and count the groups they flag: those whose sum
        lies within its bound's margin of the threshold, where the engine may
        keep other groups than the portable semantics.

        Returns:
            The groups flagged; with `verify(on_inferred="warn")`, also
            recorded in `_margin_flags` and warned about (`InferredWarning`).

        The check and the plan must read one snapshot: each input the check
        reads is an Arrow table, a table a store holds or a `Scan` pinned to a
        version (`_pinned`). Another input warns (`InferredWarning`), and
        refuses the run with `deterministic` (a rerun that must reproduce
        the result, `reproducible=`). A check whose input the run reads from one
        table with it (`shared`, `_share_margins`) reads that table. `con`
        holds each table the checks read under its name in `renamed`, else its
        own: a refresh runs them on its view's inputs (`IncrementalView._check_margins`),
        with `stores`: a sink's rows are what a rerun must reproduce, so
        `on_inferred="warn"` doesn't keep a flagged group there (ruling 521 H3).

        Raises:
            PreconditionError: A check flags a group, and the report was not
                verified with `on_inferred="warn"`; or, with `deterministic`,
                an input the check reads is not pinned to one version.
        """

        total = 0
        for chk, on in self._margins_on(target):
            _refuse_unwritten(chk)
            plan = (shared.check(chk) if shared is not None else None) or json.dumps(
                _renamed(chk["plan"], renamed)
            )
            loose = [
                t for t in read_tables(json.loads(plan)) if con.has(t) and not _pinned(con.get(t))
            ]
            if loose:
                msg = (
                    f"the margin check and the plan read {', '.join(loose)} twice, and "
                    f"{'it is' if len(loose) == 1 else 'they are'} not pinned to one version: "
                    "the two reads may see different rows"
                )
                if deterministic:
                    raise PreconditionError(msg)
                warnings.warn(InferredWarning(msg, self), stacklevel=3)
            # The ordinal of `rows="sequence"` makes the check's choices and the
            # run's one, and `Report.run` keeps it for such a check (`_run_rows`).
            if _rows_open(target):
                self._refuse_open_rows(
                    target,
                    "margin check",
                    self._margin_choices(target, shared),
                    "the check's count may miss groups the run sums differently",
                    warns=not stores,
                    exits=_STORED_ROWS_EXITS if stores else _OPEN_ROWS_EXITS,
                )
            # Without the overflow checks of #575: the margin is at most `A`, and
            # a `v − t` past the largest double is farther than any bound.
            # Its own windows aggregate whole partitions, so no row order matters there;
            # the relations below the sum can hold open choices (above), and
            # `tie_free=True` drops their tiebreak on an engine that reads it.
            res = run_plan(con, plan, engine, finite=False, tie_free=True)
            k = int(res.column(0)[0].as_py() or 0)
            if not k:
                continue
            total += k
            msg = on["message"].replace("{k}", str(k))
            if self._on_inferred == "warn" and not stores:
                warnings.warn(InferredWarning(msg, self), stacklevel=3)
            else:
                raise PreconditionError(msg)
        if self._on_inferred == "warn":
            self._margin_flags[target] = total
        return total

    def _refuse_open_rows(
        self,
        target: str,
        check: str,
        what: str,
        miss: str,
        *,
        refuse: bool = True,
        warns: bool = True,
        exits: str = _OPEN_ROWS_EXITS,
    ) -> None:
        """Refuse a check that runs as a statement of its own over open choices
        (`open_choices`, in words `what`) on `target`, a runner whose rows are
        open (`_rows_open`, which the caller checks first, since finding the
        choices costs a parse): the check and the run each pick their own rows,
        so the check says nothing of the run's (ruling 463). One rule for the
        margin and the assumed check. `miss` says what the check may miss and
        `exits` the ways out; nothing happens where `what` is empty, and
        `refuse=False` only warns. Without `warns`, `on_inferred="warn"` refuses too.

        Raises:
            PreconditionError: The report was not verified with
                `on_inferred="warn"`, which warns instead.
        """
        if not what:
            return
        if refuse and not (warns and self._on_inferred == "warn"):
            raise PreconditionError(
                f"the {check} and the run each evaluate {what} on {target}, whose rows are "
                f"open (ties, or the rows of a LIMIT): {miss}; {exits}"
            )
        warnings.warn(
            InferredWarning(
                f"the {check} and the run each evaluate {what} on {target}, whose rows are "
                f"open: {miss}",
                self,
            ),
            stacklevel=4,
        )

    def _refuse_moved_check(self, among: Collection[tuple[str, str]] | None) -> None:
        """Refuse a run whose check of the assumed preconditions reads rows, or adds up
        values, that a rounded value decided (`_assumed_moved`), on every runner alike: the
        check and the run each round it, so the check may pass on rows or values the run
        doesn't take, and numbering the rows doesn't help. `among` names the issues to look
        at, None for all.

        Raises:
            PreconditionError: The report was not verified with `on_inferred="warn"`,
                which warns instead.
        """
        shown = {(i.kind, i.expr): _assumption(i) for i in self.assumed}
        for kind, expr, options in self._assumed_moved:
            if among is not None and (kind, expr) not in among:
                continue
            what = " or ".join(dict.fromkeys(_CHOSEN_BY.get(o, f"`{o}`") for o in options))
            why = (
                f"the check of the assumed precondition {shown.get((kind, expr), expr)} reads "
                f"rows or values that depend on {what} "
                f"({', '.join(options)}), and the check and the run each compute it, so the "
                "check may pass on rows or values the run doesn't take"
            )
            if self._on_inferred != "warn":
                raise PreconditionError(
                    f"{why}: refused before the run; state a bound in `requires` that rules the "
                    'overflow out, or run with `on_inferred="warn"`'
                )
            warnings.warn(InferredWarning(why, self), stacklevel=4)

    def _assumed_choices(self) -> list[str]:
        """The open choices of the assumed check's plan, in words and sorted: the
        one answer the gate (`_assumed_broken`) and the numbering (`_run_rows`)
        read (ruling 482, amendment R Y4).

        None where there is no check, where the checker found the check's plan
        free of choices (`_standalone`: every allowed result of the plan is one up
        to order, so the check and the run agree whatever rows each picks), or
        where the report is determined at the class level. That last is an
        argument, not a proof: every choice on which no assumed issue occurs
        gives the report's one result, so a check that passes on one such choice
        backs the run's (ruling 480, amendment B).

        Both speak of the portable semantics, and this gate reads them under an
        engine's own verdict too: the one exception to ruling 375 S5 (ruling
        521 W2). Where a filter, key or sort reads a double that the engine's
        profile leaves open, the check and the run may decide it differently;
        such a run is refused before (`_refuse_moved_check`, amendment Z).

        Otherwise the walk (`open_choices`) words them, and tells a window whose
        value is only a value, which warns, from a choice that changes a site's
        rows, which refuses (ruling 463, amendment A). The checker judges the
        plan by its structure, so a plan whose open column no site reads, such as
        an open measure or a double group key below a site, still holds a choice.
        Where the walk names none, the choice is `UNNAMED_CHOICE` (amendments R
        Y3 and S)."""
        from sverify.sql.core import UNNAMED_CHOICE, plan_choices

        if self._assumed_check is None or self._standalone or self.deterministic:
            return []
        return sorted(set(plan_choices(json.dumps(self._assumed_check[0])))) or [UNNAMED_CHOICE]

    def _assumed(self) -> list[Issue]:
        """The assumptions a report shows: not those about an operation
        that may raise a division by zero anyway."""
        raising = {i.expr for i in self.errors if i.kind == "division by zero"}
        return [i for i in self.assumed if i.expr not in raising]

    def _inferred_note(self, lab: str) -> str:
        issue = self._inferred_from.get(lab)
        return " (inferred)" if issue is None else f" (inferred from {issue.what})"

    def _record_reads(
        self, con: Connection, chosen: Any, runner: Any, target: Any, plan_text: str
    ) -> Any:
        """Record in the chosen route how the engine reads each input table
        (`Runner.read_route`, F53's N11): natively, through Arrow and why,
        or refused."""
        from sverify.engine import read_tables

        if runner.read_route is None:
            return chosen
        session = None if isinstance(target, str) else target
        reads = {t: runner.read_route(con, t, session) for t in read_tables(json.loads(plan_text))}
        chosen = dataclasses.replace(chosen, read_routes=reads)
        self.routes[chosen.engine] = chosen
        return chosen

    def _streaming(
        self,
        con: Connection,
        chosen: Any,
        streaming: str,
        engine: str,
        fallbacks: Any,
        plan_text: str,
    ) -> None:
        """Record the nodes of the plan the engine runs outside its chosen
        executor (`Runner.fallbacks`: Polars's in-memory nodes of its
        streaming plan) in its route, and refuse it with
        `streaming="require"` if it has any."""
        from sverify import _plugins, routes
        from sverify.engine import _as_read, read_tables

        assert self.internal_plan is not None
        plugin = _plugins.find(engine)
        runner = plugin.runner if plugin is not None else None
        plan = json.loads(plan_text)
        tables = _as_read(con, read_tables(plan), runner)
        nodes = tuple(fallbacks(plan, tables))
        if chosen is not None:
            chosen = dataclasses.replace(chosen, fallbacks=nodes)
            self.routes[chosen.engine] = chosen
        if streaming == "require" and nodes:
            refused = routes.Route(
                engine=engine,
                taken=None,
                semantics=chosen.semantics if chosen is not None else self.semantics,
                why=(
                    f"{len(nodes)} node(s) of the streaming plan run on the in-memory engine "
                    f"(streaming='require'): "
                    + "; ".join(n[:120] for n in nodes)
                    + "; run with streaming='allow' to let them run in memory"
                ),
                fallbacks=nodes,
            )
            self.routes[engine] = refused
            raise routes.RouteError(refused)

    @property
    def verdict(self) -> Verdict:
        """What the checker proved: `PROVED` (every postcondition holds and no
        run raises), `PROVED_WITH_CHECKS` (the same, but a run stops where a
        check of `assumed` fails on the data) or `UNPROVED`. With an
        observation (`sv.equivalent`), proved also means that no postcondition
        depends on what it ignores and that some engine's doubles meet it
        (`floats_unmet`). Under `semantics="substrait"` and `"duckdb"`, the
        portable profile's proof also carries over (`transfer` is empty)."""
        if not self._proved:
            return Verdict.UNPROVED
        return Verdict.PROVED_WITH_CHECKS if self.assumed else Verdict.PROVED

    @staticmethod
    def _holds(c: Postcondition) -> bool:
        """Whether postcondition `c` is a guarantee: proved, and not resting
        on what the observation ignores. Every reader of a postcondition's
        proof asks here (#4471)."""
        return c.portable

    @property
    def _proved(self) -> bool:
        """Either proved verdict: what a run, an export and a summary need."""
        return all(self._holds(c) for c in self.ensures) and self._otherwise_sound

    @property
    def _verified(self) -> bool:
        """Proved, or unproved only in postconditions checked on the output
        data (`on_unproved="check"`): what a run may take."""
        return not self._unmet_ensures() and self._otherwise_sound

    @property
    def _standing(self) -> Literal["proved", "checked", "not_proved"]:
        """What stands behind the plan's rows, in the word that `sverify
        check` and a refresh both report."""
        return "proved" if self._proved else "checked" if self._verified else "not_proved"

    @property
    def _otherwise_sound(self) -> bool:
        """What a proved verdict needs besides its postconditions."""
        return not (
            self.errors
            or self._transfer
            or self.needs
            or self.floats_unmet
            or self._profile is None
        )

    @property
    def _own_open(self) -> tuple[str, ...]:
        """Under an engine's own verdict, the options its profile leaves open
        (`Meaning.open`). What the portable profile's evaluation fills in (the
        determinism, the output's facts) then speaks for the portable semantics
        alone, and no run reads it (ruling 375 S5). Empty under the portable
        profile's verdict."""
        if self._profile in (None, "reference") or self.meaning is None:
            return ()
        return self.meaning.open

    @property
    def _engine_deterministic(self) -> bool:
        """`deterministic`, where the verdict's own profile leaves nothing open
        (`_own_open`): what a run, a route and a refusal read."""
        return self.deterministic and not self._own_open

    def _settle_meaning(self) -> None:
        """Hold `meaning` to what the report proves. The checker's answer to it
        covers the row conditions and the keys; what is decided beside them
        (`max_rows`, `references`, a runtime error, a precondition the proof
        needs) leaves the verdict unproved under every profile (#6326). The
        portable verdict beside an engine's own still counts as proved a
        postcondition that only the engine's options leave open, and passes over
        a runtime error of the engine alone. An error only the portable profile
        has is not listed (ruling 451). A postcondition the report takes back, as where its
        proof needs a precondition nobody stated, is taken back under the profile too."""
        if (m := self.meaning) is None:
            return
        self.ensures = [
            replace(c, meaning=replace(c.meaning, proved=False, without_assumed=False))
            if c.meaning is not None and not c.proved
            else c
            for c in self.ensures
        ]
        own = m.verdict if self._proved else Verdict.UNPROVED
        portable = m._portable and (
            not self.needs
            and all(i.kind == OWN_RAISE for i in self.errors)
            and all(self._holds(c) or c._profile_open for c in self.ensures)
        )
        self.meaning = replace(m, verdict=own, _portable=portable)

    def _unmet_ensures(self) -> list[Postcondition]:
        """The postconditions that are neither proved nor checked on the data."""
        return [c for c in self.ensures if not (self._holds(c) or c.checked)]

    def _unproved_reasons(self) -> list[str]:
        """Why the report is not proved, one reason per field `_proved` reads:
        each postcondition not proved, each runtime error, the proof that does
        not carry over, each need and the doubles no engine meets."""
        reasons = [f"not proved: {c.label}" for c in self.ensures if not self._holds(c)]
        reasons += [f"may fail: {i}" for i in self.errors]
        if self._transfer:
            reasons.append(f"{self._transfer_text} (see report.details())")
        reasons += [f"needs {n}" for n in self._needs_lines()]
        if self.floats_unmet:
            from sverify import routes as _routes

            who = _routes.floats_unmet_by(self)
            reasons.append(f"{who} the lenses' doubles: {self.floats_unmet}")
        if self._profile is None:
            reasons.append("the checker's answer names no profile its verdict is under")
        return reasons

    @property
    def _transfer_text(self) -> str:
        """Why the portable profile's proof does not carry over to the report's semantics
        (`_transfer`), in one line."""
        from sverify import _user_text

        where = ", ".join(_where(f.get("group"), f["option"]) for f in self._transfer or ())
        if self.semantics == "substrait":
            return f"Substrait allows more than the portable semantics at {where}"
        return _user_text.own_order(_engines.title(self.semantics), where)

    @property
    def floats_unmet(self) -> str | None:
        """Why no engine's doubles meet the observation's `floats` (exact
        doubles, or a tolerance below the plan's bound), in words; None
        where one does (`floats_on`)."""
        if not self._floats_on or not all(self._floats_on.values()):
            return None
        return "; ".join(f"on {e}: {'; '.join(ps)}" for e, ps in self._floats_on.items())

    def _evidence_lines(self) -> list[str]:
        """An `evidence:` line per engine a run has not taken the plan to
        yet: its class there, and how well the engine is known to agree with the
        portable semantics (`routes.evidence_on`)."""
        from sverify import routes as _routes

        lines = []
        for e, got in _routes.evidence_on(self).items():
            if e in self.routes or got.problems or got.evidence is None:
                continue
            text = _routes.evidence_text(got, e)
            # Beside an unproved plan the word speaks of the engine alone.
            text = text if self._proved else f"agreement with the portable semantics {text}"
            lines.append(f"evidence: {e} {got.cls}, {text}")
        return lines

    def _observes_lines(self) -> list[str]:
        """The `lenses:` line: the lenses, the plan's bound beside a
        stated tolerance, and which engines' doubles meet it."""
        from sverify import routes as _routes

        obs = self.lenses
        bound = _routes.plan_bound(self._epsilon)
        if obs == _observation.PLAN_BOUND and bound is None:
            return []
        line = f"lenses: {obs}"
        if obs.floats != "plan" and bound is not None:
            line += f"; the plan's bound on its doubles is {_observation._bound_text(bound)}"
        if not self._floats_on:
            return [line]
        met = [e for e, ps in self._floats_on.items() if not ps]
        missed = [e for e, ps in self._floats_on.items() if ps]
        want = "exact doubles" if obs.floats == "exact" else "the tolerance"
        if not missed:
            line += f"; {', '.join(met)} meet {want}"
        elif not met:
            line += f"; NOT met: {_routes.floats_unmet_by(self)} {want}"
            if cap := _routes.max_rows_fix(self, "", obs):
                line += cap.text
        else:
            line += f"; {', '.join(met)} meet {want}, {', '.join(missed)} do not"
        return [line] + [f"  on {e}: {p}" for e in missed for p in self._floats_on[e]]

    @property
    def needs(self) -> list[Needed]:
        """The preconditions the proof needs that `requires` does not state,
        one `Needed` each: the table, the column, the comparison and the
        bound, the SQL, the condition ready for `requires=`, the runtime
        error it rules out and the fixes in words. These are the bounds
        sverify inferred (`infer_bounds`) and does not assume, so the list
        is empty unless `on_inferred="error"`. `suggested_requires` adds
        them to the stated preconditions.

            report = sv.verify(expr)
            if report.needs:
                report = sv.verify(expr, requires=report.suggested_requires)
        """
        if self._on_inferred != "error":
            return []
        return self._inferred_needs()

    def _inferred_needs(self) -> list[Needed]:
        """Every inferred bound (`inferred`) as a `Needed`, assumed or not.

        Building them (an Ibis deferred and a text each) is most of the cost
        of `str(report)` and `to_json`, which read `needs` several times,
        so they are kept until what they are built from changes; `verify`
        sets those fields after constructing the report."""
        key = (
            self._dialect,
            tuple((t, tuple(map(str, cs))) for t, cs in self._inferred.items()),
            tuple((lab, id(i)) for lab, i in self._inferred_from.items()),
        )
        cached = self.__dict__.get("_needs_cache")
        if cached is not None and cached[0] == key:
            return list(cached[1])
        out = self._build_inferred_needs()
        self.__dict__["_needs_cache"] = (key, tuple(out))
        return out

    def _build_inferred_needs(self) -> list[Needed]:
        return [
            _needed(
                t,
                c,
                self._dialect,
                self._inferred_from.get(label(c)),
                self._needs_text(t, [label(c)]),
            )
            for t, cs in self._inferred.items()
            for c in cs
        ]

    @property
    def suggested_requires(self) -> dict[str, list[Condition]]:
        """The `requires=` mapping that states every precondition the proof
        uses: the stated ones and those sverify inferred (`needs`, and the
        bounds `on_inferred="warn"` or `"ignore"` assumes), per input table,
        ready to pass to `verify` or to paste into a contract."""
        out: dict[str, list[Condition]] = {}
        for t, cs in self._conditions.items():
            if t == _context.CONTEXT:
                continue  # no contract names the context (keyed by the parameter)
            # The clock's range is verify's own, never the caller's (ruling 448).
            out[t] = [c for c in cs if not isinstance(c, (Inferred, _context.ClockRange))]
        # The bounds a hint names, which a proof confirmed (`_confirm_hints`).
        extra = [(n.table, n.condition, n.label) for n in self._inferred_needs()]
        for i in self.issues:
            extra += [(t, c, label(c)) for t, cs in i.suggested_requires.items() for c in cs]
        if self._unmet_ensures():
            from sverify.conditions import References

            for t, col, s, p in self._fk_candidates():
                ref = References(cols=(col,), table=s, others=(p,))
                extra.append((t, ref, label(ref)))
        for t, c, lab in extra:
            if t == _context.CONTEXT:
                continue  # keyed by the parameter itself: `needs` says how (ruling 434, C6)
            have = out.setdefault(t, [])
            if c is not None and lab not in {label(x) for x in have}:
                have.append(c)
        return {t: cs for t, cs in out.items() if cs}

    def _needs_text(self, table: str, labs: Sequence[str]) -> str:
        """Needed preconditions on one table that come from one operation,
        where they come from, and the fixes."""
        table = self._input_name(table)
        issues = [i for lab in labs if (i := self._inferred_from.get(lab)) is not None]
        kinds = " or ".join(dict.fromkeys(i.kind for i in issues))
        where = f", inferred from `{issues[0].what}` ({kinds} otherwise)" if issues else ""
        both = " and ".join(labs)
        if table == _context.CONTEXT:
            stated = _context.where(table, ", ".join(f"`{lab}`" for lab in labs))
            verb = "" if stated == _context.ON_CLOCK else "state "
            return f"{both}{where}: {verb}{stated}"
        it = "it" if len(labs) == 1 else "them"
        # `a | b` binds looser than `&`, so a NULL-passing label is grouped.
        cond = (
            labs[0] if len(labs) == 1 else " & ".join(f"({x})" if " | " in x else x for x in labs)
        )
        return (
            f"{both} on {table}{where}: declare {it} in requires (each run then checks "
            f"{it} on the data), or rewrite so no row needs {it} (`{table}.filter({cond})` "
            f"first, or a CASE); on_inferred='warn' assumes {it} instead"
        )

    def _needs_lines(self, needed: Mapping[str, Sequence[str]] | None = None) -> list[str]:
        """`_needs_text` for each table and operation (the labels of `needs`
        by default; `inferred`, as labels, for a warning)."""
        out = []
        if needed is None:
            needed = _labels_by_table(self.needs)
        for t, labs in needed.items():
            groups: dict[str, list[str]] = {}
            for lab in labs:
                issue = self._inferred_from.get(lab)
                groups.setdefault(issue.what if issue else lab, []).append(lab)
            out += [self._needs_text(t, g) for g in groups.values()]
        return out

    @property
    def errors(self) -> list[Issue]:
        """The `issues` an engine fails on at run time (`Issue.error` is true)."""
        return [i for i in self.issues if i.error]

    @property
    def unproved(self) -> list[Postcondition]:
        """The postconditions in `ensures` that do not hold for the verdict:
        not proved, or proved resting on what the lenses ignore (its `reason`
        is `"lenses"`) (#4936)."""
        return [c for c in self.ensures if not self._holds(c)]

    @property
    def notes(self) -> list[str]:
        """What the report notes about the result as a whole, as `str(report)`
        prints them in its "Notes:" block and `details()` after "note: ":
        that rows may tie in an `ORDER BY` (`deterministic` is False, `ties`
        says which keys would help), that
        the proof holds for the `params` given only, and where the portable semantics
        reads the SQL differently from DuckDB (`dialect_differences`)."""
        out = [] if self.deterministic else [self._ties_hint()]
        if self._params:
            out.append(f"{PARAMS_NOTE}: {', '.join(self._params)}")
        types = self._param_types()
        bound = self._context_bound
        if self._context is not None and any(f.name in _context.CLOCK for f in self._context):
            clock = [f"{c} = {v}" for c, v in bound.items() if c in _context.CLOCK]
            out.append(
                "context: CURRENT_TIMESTAMP and CURRENT_DATE are read from sverify_context, "
                "bound once per run" + ("; the last run bound " + ", ".join(clock) if clock else "")
            )
        if types:
            out.append(
                f"{UNBOUND_NOTE}: "
                + ", ".join(
                    _context.shown(n, t, bound=False)
                    + (f" (the last run bound {bound[n]})" if n in bound else "")
                    for n, t in types.items()
                )
            )
        out += [f"dialect: {d}" for d in self.dialect_differences]
        out += [f"sql read by {f}" for f in self.sql_front_ends if f.dialect != SQL_DIALECT]
        return out

    def route(
        self,
        engine: Any = None,
        route: RouteKind | Literal["auto"] = "auto",
        *,
        reproducible: Lenses | None = None,
    ) -> Route:
        """The route by which `run` would take the plan to `engine`, and the
        plan's class there, without running it: the route `report.routes`
        records after a run.

        Args:
            engine: The engine's name (`"duckdb"`, `"polars"`, …) or a Spark
                session. Default: the default engine (`sv.connect()`'s).
            route: `"auto"` (the default) tries the routes in turn; a route
                by name (`"native"`, `"translated"`, `"transfer"`) is taken
                or refused.
            reproducible: What a rerun must reproduce, as `run` takes it.

        Returns:
            The `Route`: its `taken` (the route, None for a refusal), `cls`
            (`"exact"`, `"observed"`, `"shim"` or `"refused"`), `lenses` and
            `why`. A plan that is not proved is refused, with `why` saying so.

        Raises:
            EngineMissingError: The checker in use has no profile of the
                engine, though its package names one: a run raises too.
            EngineVersionError: The engine's version is outside its
                profile's range (D70).
            EngineSettingsError: A setting the engine's profile depends on
                differs from its facts'.
        """
        from sverify import _engines
        from sverify import routes as _routes

        engine = _engines.default() if engine is None else engine
        need_profile(_routes.engine_name(engine))
        return _routes.choose(self, engine, route, reproducible=reproducible)

    def _all_hints(self) -> list[str]:
        """`hints`, and the general overflow hint for an overflow neither they
        nor its own `Issue.hint` cover."""
        truncated = any(h.startswith(TRUNC_HINT) for h in self._hints)
        covered = [
            i
            for i in self.errors
            if i.kind == "overflow" and (i.hint or truncated and _truncates(i.expr))
        ]
        if any(i.kind == "overflow" and i not in covered for i in self.errors):
            return [*self._hints, OVERFLOW_HINT]
        return self._hints

    @property
    def _summary(self) -> str:
        """The report's first line, by the verdict: "proved"; "proved with
        checks: " and how many each run checks on the data ("2 run-time
        checks", the lines `while it runs:` lists, #1997);
        or "NOT proved: " and what is missing, counted ("1 of 2
        postconditions not proved, 1 possible runtime error")."""
        match self.verdict:
            case Verdict.PROVED:
                return "proved"
            case Verdict.PROVED_WITH_CHECKS:
                k = len(self.assumed)
                return f"proved with checks: {k} run-time check{'' if k == 1 else 's'}"
            case _:
                return f"NOT proved: {', '.join(self._counts())}"

    def _counts(self) -> list[str]:
        """What keeps the plan from being proved, counted."""

        def n(k: int, one: str) -> str:
            return f"{k} {one if k == 1 else one + 's'}"

        out = []
        # The checker's own fact: the text counts the two causes apart.
        if unproved := [c for c in self.ensures if not c.proved]:
            out.append(f"{len(unproved)} of {n(len(self.ensures), 'postcondition')} not proved")
        if ignored := [c for c in self.ensures if c.proved and c.ignores]:
            out.append(
                f"{n(len(ignored), 'postcondition')} "
                f"{'depends' if len(ignored) == 1 else 'depend'} on what the lenses ignore"
            )
        if self.errors:
            out.append(n(len(self.errors), "possible runtime error"))
        if needed := len(self.needs):
            out.append(n(needed, "precondition") + " needed")
        if self._transfer:
            out.append(self._transfer_text)
        if self.floats_unmet:
            out.append("no engine's doubles meet the lenses")
        return out or ["see the report"]

    def _ties_hint(self) -> str:
        """The note on ties (#688): where the order is open, and the key
        that closes it, where one on an input reaches the ORDER BY."""
        from sverify._user_text import named

        out = TIES_HINT.format(_ORDERED.get(self._dialect, _ORDERED["ibis"]))
        plan = json.loads(self.internal_plan) if self.internal_plan else None
        places = [named(t.what, plan) for t in self._class_places]
        if places and all(places):
            out += f" ({'; '.join(dict.fromkeys(p for p in places if p))})"
        if self.ties:
            keys = " and ".join(
                _context.where(t, ", ".join(f"`{k}`" for k in ks)) for t, ks in self.ties.items()
            )
            return f"{out}. For a reproducible result, declare {keys}"
        return (
            f"{out}. For a reproducible result, order by columns that are unique there; "
            "no key on an input that sverify follows reaches them"
        )

    def __str__(self) -> str:
        lines = [self._summary]
        c = self._plain_contract()
        if c["guarantees"]:
            lines += ["The output guarantees:", *[f"  {g}" for g in c["guarantees"]]]
        if c["checks"]:
            lines += ["Each run checks on the data:", *[f"  {k}" for k in c["checks"]]]
        if self._handed_on:
            lines += ["Proved of the steps before:"]
            lines += [
                f"  {self._input_name(t)}: {c} is NULL or in [{lo}, {hi}]"
                for t, cs in self._handed_on.items()
                for c, (lo, hi) in cs.items()
            ]
        bad = [x for head, more in self._not_proved() for x in (head, *[f"  {m}" for m in more])]
        if bad:
            lines += ["Not proved:", *[f"  {b}" for b in bad]]
        lines += self._trusts_lines()
        notes = [*self._all_hints(), *self.notes, *self._fk_notes()]
        if notes:
            lines += ["Notes:", *[f"  {n}" for n in notes]]
        if self.facts or self.rows is not None:
            # Under an engine's own verdict with an option open, the facts are the
            # reference's evaluation's (ruling 375 S5).
            under = " under the portable semantics" if self._own_open else ""
            lines.append(f"Known about the output{under}:")
            if self.rows is not None:
                lines.append(f"  {self._rows_line()}")
            lines += [f"  {name}: {value}" for name, value in self.facts.items()]
        if self._no_facts:
            lines.append(self._no_facts[0].upper() + self._no_facts[1:])
        return "\n".join(lines)

    def _input_name(self, table: str) -> str:
        """An input as the report names it: the context's stated conditions
        are listed under its name, `sverify_context` (ruling 436)."""
        return self._table_params.get(table, table)

    def _rows_line(self) -> str:
        """The output's row bound, with its data size where Lean bounds a
        row's bytes too (`Rel.bytes_le_capped_all`, #219)."""
        line = f"rows: at most {self.rows:,}"
        width = self._relations[0].row_bytes if self._relations else None
        if self.rows is None or width is None:
            return line
        return f"{line} × {width:,} B = {_data_size(self.rows * width)} of data"

    def _fk_notes(self) -> list[str]:
        """The left joins the proofs read through a declared foreign key."""
        return [
            f"left join on a foreign key, under references {t}.{c} -> {s}.{p}: every row of "
            f"{t} has a match, so the columns of the right side are as non-NULL as its own"
            for t, c, s, p, declared in self._fk_joins
            if declared
        ]

    def _fk_candidates(self) -> list[tuple[str, str, str, str]]:
        """The foreign keys whose declaration the unproved columns could use: the
        left joins that would be inner joins if the left rows all had a match."""
        return [(t, c, s, p) for t, c, s, p, declared in self._fk_joins if not declared]

    def _trusts_lines(self) -> list[str]:
        """One `trusts:` line per black box the plan calls, with its laws:
        trusted, not checked on the data (`assumes:` is for those)."""
        return [
            f"trusts: black box {name} keeps its declared laws"
            + (f" ({', '.join(' '.join(map(str, law)) for law in laws)})" if laws else "")
            for name, laws in self.black_boxes.items()
        ]

    def _plain_contract(self, sources: Collection[str] | None = None) -> dict[str, list[str]]:
        """What the contract means for the data, in words (`sverify.cli.summary`):

        * `guarantees`: what every output row (or the output) meets, proved;
        * `checks`: what each run checks on the data before it writes (the
          preconditions on the sources, postconditions checked on the output,
          thresholds on sums of doubles, sums assumed to fit). With
          `sources`, only the preconditions on those tables: the others follow
          from what the transforms feeding them guarantee;
        * `not_proved`: what is not proved, and the runtime errors it may raise.
        """
        from sverify._user_text import plain

        guarantees = [plain(c.label) for c in self.ensures if self._holds(c)]
        if self.rows is not None:
            guarantees.append(f"at most {self.rows:,} rows")
        checks: list[str] = []
        needed = _labels_by_table(self.needs)
        for table, conds in self.requires.items():
            if sources is not None and table not in sources:
                continue
            shown = self._input_name(table)
            inferred = {label(c) for c in self._inferred.get(table, [])}
            handed = {label(c) for c in range_conditions(self._handed_on.get(table, {}))}
            checks += [
                f"{shown}: {plain(c)}" + (self._inferred_note(c) if c in inferred else "")
                for c in conds
                if c not in needed.get(table, ()) and c not in handed
            ]
        checks += [f"output: {plain(c.label)}" for c in self.ensures if c.checked]
        checks += [f"before it runs: {_margin_label(c)}" for c in self._margin_checks]
        checks += [f"while it runs: {i.assumption}" for i in self.assumed]
        not_proved = [head for head, _ in self._not_proved()]
        return {"guarantees": guarantees, "checks": checks, "not_proved": not_proved}

    def _not_proved(self) -> list[tuple[str, list[str]]]:
        """What is not proved, each as one line and the lines that go with it:
        a postcondition that is not proved, or that depends on what the
        observation ignores (with its counterexample and suggestion), the
        preconditions it needs, the runtime errors it may raise (with their
        hints), Substrait's options and the observation's doubles."""
        from sverify._user_text import plain

        out: list[tuple[str, list[str]]] = []
        for c in self._unmet_ensures():
            more = []
            if c.counterexample is not None:
                more.append(f"counterexample: {c.counterexample}")
            if w := _would_hold(c):
                more.append(w)
            more += [
                f"would hold if every {t}.{col} has a row in {s}.{p}: declare "
                + _context.where(t, f"sv.references({col!r}, to=({s!r}, {p!r}))")
                for t, col, s, p in self._fk_candidates()
            ]
            out.append((f"{plain(c.label)}: {c.why}", more))
        out += [(n, []) for n in self._needs_lines()]
        out += [
            (f"may fail: {i.message}", [f"hint: {i.hint}"] if i.hint else []) for i in self.errors
        ]
        if self._transfer:
            out.append((self._transfer_text, []))
        if self.floats_unmet:
            out.append((f"doubles: {self.floats_unmet}", []))
        return out

    def details(self) -> str:
        """The full text of the report: the preconditions and `needs`, each
        postcondition with its status, the semantics, the evidence for each engine,
        whether the checker is a development build, the manifests that engines from
        outside were loaded from, and the routes, as an auditor reads it. `str(report)`
        is the contract in plain words."""
        lines = [self._summary]
        needed = _labels_by_table(self.needs)
        for table, conds in self.requires.items():
            inferred = {label(c) for c in self._inferred.get(table, [])}
            lines += [
                f"requires {self._input_name(table)}: {c}"
                + (self._inferred_note(c) if c in inferred else "")
                for c in conds
                if c not in needed.get(table, ())
            ]
        lines += [f"needs: {n}" for n in self._needs_lines()]
        for c in self.ensures:
            lines.append(f"ensures {c.label}: {c.message}")
            if c.counterexample is not None:
                lines.append(f"  counterexample: {c.counterexample}")
            if w := _would_hold(c):
                lines.append(f"  {w}")
        lines += [f"assumes: {i.assumption}" for i in self._assumed()]
        lines += self._trusts_lines()
        lines += [f"checks at run time: {_margin_label(c)}" for c in self._margin_checks]
        for i in self.errors:
            lines.append(f"may fail: {i.message}")
            if i.hint:
                lines.append(f"  hint: {i.hint}")
        lines += [f"hint: {h}" for h in self._all_hints()]
        lines += [f"note: {n}" for n in self.notes]
        lines.append(f"semantics: {self.semantics}")
        if self.meaning is not None:
            lines.append(self.meaning.line())
        lines += [f"  {_transfer_failure(f, self.semantics)}" for f in self._transfer or ()]
        lines += self._observes_lines()
        lines += self._evidence_lines()
        if self._generated_proofs is False:
            lines.append(UNCHECKED_CHECKER)
        lines += [
            f"manifest of {e}: {m['package'] or 'registered in code'}, seal {m['seal']}"
            for e, m in (self._checker.get("manifests") or {}).items()
        ]
        for e, r in self.routes.items():
            lines.append(f"route on {e}: {r}")
            lines += [f"  reads {line}" for line in r.read_lines()]
            lines += [f"  {w}" for w in r.warnings if w.startswith(_GUARD_FREE_RUN)]
        if self.facts or self.rows is not None:
            under = " under the portable semantics" if self._own_open else ""
            lines.append(f"known about the output{under}:")
            if self.rows is not None:
                lines.append(f"  {self._rows_line()}")
            lines += [f"  {name}: {value}" for name, value in self.facts.items()]
        if self._no_facts:
            lines.append(self._no_facts[0].upper() + self._no_facts[1:])
        return "\n".join(lines)

    def _repr_markdown_(self) -> str:
        def status(c: Postcondition) -> str:
            if self._holds(c):
                return "✅ proved"
            if c.proved:
                return f"⚠️ {c.message}"
            if c.checked:
                return f"☑️ {c.why}; {DATA_CHECK}"
            if c.counterexample is None:
                return f"❌ {c.why}"
            return f"❌ {c.why}; fails on `{c.counterexample}`".replace("|", "\\|")

        rows = []
        for c in self.ensures:
            rows.append(f"| `{c.label}` | {status(c)} |")
            if w := _would_hold(c):
                rows.append(f"| suggestion | {w.replace('|', '\\|')} |")
        for n in self._needs_lines():
            rows.append(f"| needs | ❌ {n.replace('|', '\\|')} |")
        # Issues quote expressions, which may contain `|` (a regex, an OR).
        for i in self.errors:
            note = f" ({RUNTIME_CHECK})" if i.assumed else ""
            rows.append(
                f"| runtime | ❌ may fail: {(str(i) + _cause(i)).replace('|', '\\|')}{note} |"
            )
            if i.hint:
                rows.append(f"| hint | {i.hint.replace('|', '\\|')} |")
        inferred = [
            f"`{label(c)}` on {t}" for t, cs in self._inferred.items() for c in cs if not self.needs
        ]
        inferred += [
            f"SUM of `{i.what}` {_sum_fits(i)}{SUM_CHECKED}"
            if _sum(i)
            else f"`{i.shown or i.expr}` {_finite_assumed(i)}"
            for i in self._assumed()
        ]
        rows += [f"| hint | {h.replace('|', '\\|')} |" for h in self._all_hints()]
        facts = [f"| `{n}` | {v} |" for n, v in self.facts.items()]
        if self._no_facts:
            facts.append(f"| | {self._no_facts} |")
        if self.rows is not None:
            facts.insert(0, f"| (rows) | at most {self.rows:,} |")
        note = [f"**{self._summary}**", ""]
        note += [] if self.deterministic else [f"> ⚠️ {self._ties_hint()}", ""]
        if self._params:
            note += [f"> ℹ️ {PARAMS_NOTE}: {', '.join(self._params)}", ""]
        if inferred:
            note += [f"> ℹ️ assumed (inferred): {', '.join(inferred)}", ""]
        for c in self._margin_checks:
            note += [f"> ℹ️ checked before each run: {_margin_label(c)}", ""]
        note += [f"> semantics: {self.semantics}", ""]
        return "\n".join(
            [
                *note,
                "| postcondition | status |",
                "|---|---|",
                *rows,
                "",
                "| output column | known values |",
                "|---|---|",
                *facts,
            ]
        )


def _would_hold(c: Postcondition) -> str | None:
    """The suggestion line of an unproved postcondition; None where it has
    no suggestion, or where `why` names what it needs already."""
    if not c.needs or c.reason == "needs":
        return None
    parts = [
        _context.where(t, ", ".join(f"`{lab}`" for lab in labs))
        for t, labs in _labels_by_table(c.needs).items()
    ]
    return "would hold with " + " and ".join(parts)


PARAMS_NOTE = "proved for these parameter values only"
#: The note on the parameters `verify` left unbound (ruling 434).
UNBOUND_NOTE = "proved for every value of these parameters, which each run binds in sverify_context"

#: The connection a `Report.run` has bound the context in, for the run it
#: makes inside that binding (D80).
_BINDING: ContextVar[Any] = ContextVar("sverify_context_binding", default=None)


#: The functions whose order of ties is open, in each input language.
_ORDERED = {
    "ibis": "first(), last(), group_concat(), mode(), argmin() or argmax()",
    "sql": "FIRST, LAST, STRING_AGG, MODE, ARG_MIN or ARG_MAX",
}


TIES_HINT = (
    "rows may tie in the ORDER BY of a window, of a LIMIT or of {}, or the portable semantics "
    "leaves a value open, so the engine decides and a rerun may give other rows. The "
    "proved postconditions hold for every choice"
)


class VerificationError(SverifyError):
    """A postcondition, or the absence of runtime errors, could not be proved.

    Import it from `sverify.errors`. The message's first line counts what
    is missing; then one line per finding: each needed precondition, each
    unproved postcondition with what the checker established about it, and
    each possible runtime error with its hint. `report` holds the rest.

    Attributes:
        report: The `Report` of the failed proof.
    """

    code = "not_proved"

    def __init__(self, report: Report):
        self.report = report
        super().__init__(error_text(report))


def error_text(report: Report) -> str:
    """A `VerificationError`'s message: what is missing, counted, and
    one line per finding with its hint, each hint once; `e.report` has the
    full report."""
    lines = [f"{', '.join(report._counts())} (e.report has the details)"]
    lines += [f"  needs: {n}" for n in report._needs_lines()]
    for c in report.ensures:
        # The checker's own fact: `_counts` names the conditions the lenses undo.
        if not c.proved:
            line = f"  not proved: {c.label}: {c.why}"
            if c.counterexample is not None:
                line += f" (counterexample: {c.counterexample})"
            lines.append(line)
            if w := _would_hold(c):
                lines.append(f"    {w}")
        elif c.ignores:
            lines.append(f"  not proved: {c.label}: {_observation.why(c.ignores)}")
    hints: list[str] = []
    for i in report.errors:
        lines.append(f"  may fail: {i.message}")
        if i.hint and i.hint not in hints:
            hints.append(i.hint)
            lines.append(f"    hint: {i.hint}")
    lines += [f"  hint: {h}" for h in report._all_hints() if h not in hints]
    lines += [f"  {_transfer_failure(f, report.semantics)}" for f in report._transfer or ()]
    if report.floats_unmet:
        lines.append(f"  doubles: {report.floats_unmet}")
    return "\n".join(lines)


class UnverifiedRunError(VerificationError, RouteError):
    """A run or refresh of a plan that is not proved, refused.

    Import it from `sverify.errors`. It is a `VerificationError`, so
    `except VerificationError` catches every "not proved", and a
    `RouteError`, as the refusal was before 0.6. `run(..., unverified=True)`
    or `refresh(unverified=True)` runs the plan anyway, and
    `transform(on_unproved="warn")` makes a node's refreshes do so.

    Attributes:
        report: The `Report` that is not proved.
        route: The refused `Route`, whose `why` says what was not proved.
    """

    code = "unverified_run"

    def __init__(self, report: Report, route: Route):
        self.report = report
        self.route = route
        Exception.__init__(self, f"refused on {route.engine}: {route.why}")


class PostconditionError(SverifyError):
    """Output data violates a postcondition (only raised by runtime checks).

    Import it from `sverify.errors`. Raised with `on_unproved="check"`,
    when a postcondition the checker could not prove fails on the output rows. The
    message says how many output rows violate which condition.
    """

    code = "postcondition_failed"


_EPOCH_DAY = date(1970, 1, 1)
_EPOCH = datetime(1970, 1, 1)


_MICROSECOND = timedelta(microseconds=1)
# What a Python datetime and date hold, the years 1 to 9999, as the checker's
# codes (microseconds and days from 1970-01-01): the reference's own range
# (D32). Bounds at or past them say nothing the type does not.
_TIMESTAMP_SPAN = (datetime.min - _EPOCH) // _MICROSECOND, (datetime.max - _EPOCH) // _MICROSECOND
_DATE_SPAN = (date.min - _EPOCH_DAY).days, (date.max - _EPOCH_DAY).days
# An interval as long as two of the reference's timestamps apart.
_WIDEST = (datetime.max - datetime.min) // _MICROSECOND


@dataclass(frozen=True)
class ColumnFacts:
    """What the checker proved about one output column (`Report.facts`), as
    data. `str()` gives it in words: "an integer ≥ 1"."""

    nullable: bool
    """Whether the column may be NULL; False where the checker proves it
    never NULL, as `Report.output` types it."""
    lower: Any = None
    """A bound every non-NULL value is at least (`col IS NULL OR col >=
    lower` holds), in the column's Python type (`int`, `Decimal`, `float`,
    `date`, `datetime`, `timedelta`); None where the checker proves none
    the type does not. A double column gets a finite bound only."""
    upper: Any = None
    """A bound every non-NULL value is at most, as `lower`."""
    _text: str = field(default="", repr=False, compare=False)

    def __str__(self) -> str:
        return self._text


def _beyond(k: int, span: tuple[int, int], upper: bool) -> bool:
    """Whether a bound reaches the edge of `span` on its own side, or lies
    past its other edge, where no value of the type is (an output that always
    raises, such as `now() + 10**12` seconds, ruling 436 V1)."""
    lo, hi = span
    return (k >= hi or k < lo) if upper else (k <= lo or k > hi)


def _bound_value(k: int | None, abstract: Mapping[str, Any], dtype: Any, upper: bool) -> Any:
    """The checker's integer code `k` of a lower (or `upper`) bound as a
    value of `dtype` (`render_fact` reads the same codes); None where it has
    none, or where the bound says nothing the type does not."""
    if k is None or dtype is None:
        return None
    if (dec := abstract.get("decimal")) is not None:
        widest = 10 ** dec["precision"] - 1
        return None if _beyond(k, (-widest, widest), upper) else _decimals.scaled(k, -dec["scale"])
    if dtype.is_floating():
        # A code between two doubles (even, but not 0) is a strict bound,
        # which `col >= lower` does not state; such a bound is left out.
        x = decode_double(k)
        return x if (k == 0 or k % 2 == 1) and math.isfinite(x) else None
    if dtype.is_timestamp():
        if _beyond(k, _TIMESTAMP_SPAN, upper):
            return None
        at = _EPOCH + timedelta(microseconds=k)
        # A timestamp with a time zone holds instants, which the codes count in UTC.
        return at if dtype.timezone is None else at.replace(tzinfo=UTC)
    if dtype.is_date():
        return None if _beyond(k, _DATE_SPAN, upper) else _EPOCH_DAY + timedelta(days=k)
    if dtype.is_interval():
        return None if _beyond(k, (-_WIDEST, _WIDEST), upper) else timedelta(microseconds=k)
    if not dtype.is_integer():
        return None
    # A bound at or past the type's own limits says nothing the type does not.
    return None if _beyond(k, dtype.bounds, upper) else k


def column_facts(abstract: Mapping[str, Any], dtype: Any, text: str) -> ColumnFacts:
    """A column's `ColumnFacts` from the checker's abstract value of it."""
    rng = abstract.get("int") or {}
    lo, hi = (None if rng.get(e) is None else int(rng[e]) for e in ("lo", "hi"))
    return ColumnFacts(
        abstract.get("null") is not False,
        _bound_value(lo, abstract, dtype, upper=False),
        _bound_value(hi, abstract, dtype, upper=True),
        text,
    )


def render_fact(abstract: dict, dtype: Any) -> str | None:
    """Describe a column's abstract value for doubles, decimals (their unscaled
    integers), timestamps, dates and intervals (microseconds); None
    keeps Lean's own description."""
    rng = abstract.get("int")
    span: tuple[int, int] | None = None
    if (dec := abstract.get("decimal")) is not None:
        # The plan's own type, which Lean states: Ibis may type a decimal
        # product at another scale than the model computes it.
        scale = dec["scale"]
        # The wider precision: the plan may declare more digits than the model
        # needs (DuckDB's SUM is DECIMAL(38, s)), or fewer (Ibis types `a + a`
        # at `a`'s), and the model computes exactly.
        same = dtype.is_decimal() and dtype.scale == scale and dtype.precision is not None
        precision = max(dtype.precision, dec["precision"]) if same else dec["precision"]
        show = lambda k: f"{_decimals.scaled(k, -scale):.{scale}f}"  # noqa: E731
        noun = f"a decimal({precision}, {scale})"
    elif dtype.is_floating():
        show: Callable[[int], str] = lambda k: repr(decode_double(k))  # noqa: E731
        noun = "a double"
    elif dtype.is_timestamp():
        span = _TIMESTAMP_SPAN
        show = lambda k: (  # noqa: E731
            (_EPOCH + timedelta(microseconds=k)).isoformat(sep=" ")
            if span[0] <= k <= span[1]
            else f"{k:+} µs from 1970-01-01"
        )
        noun = "a timestamp"
    elif dtype.is_date():
        span = _DATE_SPAN
        show = lambda k: (  # noqa: E731
            (_EPOCH_DAY + timedelta(days=k)).isoformat()
            if span[0] <= k <= span[1]
            else f"{k:+} days from 1970-01-01"
        )
        noun = "a date"
    elif dtype.is_interval():
        show = lambda k: str(timedelta(microseconds=k))  # noqa: E731
        noun = "an interval"
    elif (name := listed(dtype)) is not None:
        text = f"a value of type {name}, which sverify doesn't read"
        return f"{text}, or NULL" if abstract.get("null") else text
    else:
        return None
    parts = []
    if rng is not None:
        lo = None if rng["lo"] is None else int(rng["lo"])
        hi = None if rng["hi"] is None else int(rng["hi"])
        if not dtype.is_floating():
            # Bounds near the 64-bit limits go without saying (as in Lean's text).
            lo = None if lo is not None and lo <= -(2**60) else lo
            hi = None if hi is not None and hi >= 2**60 else hi
        if span is not None:
            # So do bounds at or past what a Python date or datetime holds, the
            # years 1 to 9999: they are the reference's own (D32), which a DATE
            # or TIMESTAMP has by its type (a DATE cast from a TIMESTAMP is
            # computed and may reach beyond, #435).
            lo = None if lo is not None and lo <= span[0] else lo
            hi = None if hi is not None and hi >= span[1] else hi
        if dtype.is_interval():
            # And an interval as long as two of the reference's timestamps
            # apart, or longer.
            lo = None if lo is not None and lo <= -_WIDEST else lo
            hi = None if hi is not None and hi >= _WIDEST else hi
        if lo is None and hi is None:
            parts.append(f"any {noun.split(' ', 1)[1]}")
        elif lo is not None and hi is not None and lo == hi:
            parts.append(f"{noun} = {show(lo)}")
        elif dtype.is_floating():
            # Codes are 0 and odd numbers of magnitude 3 or more; a bound
            # between two codes reads best against its neighbour, zero first.
            def valid(k: int) -> bool:
                return k == 0 or (k % 2 == 1 and abs(k) >= 3)

            def up(k: int) -> int:
                """The smallest code ≥ k."""
                return k if valid(k) else 0 if k in (-2, -1) else 3 if k in (1, 2) else k + 1

            def down(k: int) -> int:
                """The largest code ≤ k."""
                return k if valid(k) else 0 if k in (1, 2) else -3 if k in (-2, -1) else k - 1

            def ge(k: int) -> str:
                n = up(k)
                return f"≥ {show(n)}" if n in (k, 0) else f"> {show(down(k - 1))}"

            def le(k: int) -> str:
                p = down(k)
                return f"≤ {show(p)}" if p in (k, 0) else f"< {show(up(k + 1))}"

            if hi is None:
                parts.append(f"{noun} {ge(lo)}")  # type: ignore[arg-type]
            elif lo is None:
                parts.append(f"{noun} {le(hi)}")
            else:
                parts.append(f"{noun} {ge(lo)} and {le(hi)}")
        elif hi is None:
            parts.append(f"{noun} ≥ {show(lo)}")  # type: ignore[arg-type]
        elif lo is None:
            parts.append(f"{noun} ≤ {show(hi)}")
        else:
            parts.append(f"{noun} in [{show(lo)}, {show(hi)}]")
    if abstract.get("null"):
        parts.append("NULL")
    return " or ".join(parts) if parts else "nothing (no rows)"


@dataclass(frozen=True)
class Needed:
    """A precondition a proof needs that `requires` does not state: a bound
    on one input column. `Report.needs` lists those the proof needs
    (`on_inferred="error"` does not assume them), `Issue.needs` those that
    rule out one runtime error, and `Postcondition.needs` those under
    which an unproved postcondition is proved."""

    table: str
    """The input table, or `sverify_context` for a bound on an unbound
    parameter or the clock."""
    column: str | None
    """The input column it is on."""
    op: str | None
    """`>=`, `>`, `<=`, `<`, `<>` or `IS NOT NULL`; None if it is none of
    these."""
    value: str | None
    """The bound, as a SQL literal (`9000000000000000000`,
    `TIMESTAMP '2000-01-01 00:00:00'`); None for `IS NOT NULL`."""
    sql: str
    """The whole condition as DuckDB's SQL, NULL passing where the column
    is nullable: `"qty" IS NULL OR "qty" < 9000000000000000000`."""
    label: str
    """The condition as `str(report)` lists it: `(_.qty < 9 * 10**18)`, or
    `_.qty.isnull() | (_.qty < 9 * 10**18)` where `sql` lets NULL pass."""
    code: str
    """The condition as the Python a user writes in `requires`, for an
    editor's quick fix: `_.qty < 9 * 10**18`, `_.qty != 0`,
    `_.qty.notnull()`, each as `_.qty.isnull() | (...)` where `qty` may be NULL
    and `sql` lets it pass. `sql` is the form for a SQL contract."""
    issue: Issue | None
    """The runtime error it rules out, and where; None where it rules out
    none (a suggestion for a postcondition) or is the `Issue`'s own."""
    condition: Condition | None = None
    """The condition, ready for `requires=`: an Ibis deferred for an Ibis
    transform (`_.qty < 9 * 10**18`, or `_.qty.isnull() | (_.qty < 9 * 10**18)`
    where `qty` may be NULL, as the bound lets NULL pass), `sql` for a SQL
    one or where the bound has no Ibis form (an Ibis transform reads SQL
    conditions too)."""
    text: str = ""
    """The precondition in words: where it comes from, and the fixes."""


def _needed(
    table: str,
    c: Condition,
    dialect: str,
    issue: Issue | None = None,
    text: str = "",
) -> Needed:
    """A `Needed` for the condition `c` on `table`: an `Inferred` bound, or
    a label where the bound is not at hand."""
    lab = label(c)
    column = getattr(c, "column", None)
    op, value = c.parts() if isinstance(c, Inferred) else (None, None)
    sql = str(c) if isinstance(c, str) else lab
    n = Needed(table, column, op, value, sql, lab, _unparen(lab), issue, text=text)
    cond = _needed_deferred(n) if dialect == "ibis" else None
    return replace(n, condition=cond if cond is not None else n.sql)


def proved_not_null(report: Report) -> list[str]:
    """The output columns `report` proves never NULL, in the output's order:
    those `Report.output` types as not nullable."""
    return [c for c, t in report.output.items() if str(t).startswith("!")]


def _by_table(needs: Sequence[Needed]) -> dict[str, list[Condition]]:
    """The conditions of `needs` per input table, in order, ready for `requires=`."""
    out: dict[str, list[Condition]] = {}
    for n in needs:
        if n.condition is not None:
            out.setdefault(n.table, []).append(n.condition)
    return out


def _labels_by_table(needs: Sequence[Needed]) -> dict[str, tuple[str, ...]]:
    """The labels of `needs` per input table, in order."""
    out: dict[str, tuple[str, ...]] = {}
    for n in needs:
        out[n.table] = (*out.get(n.table, ()), n.label)
    return out


def _sql_value(value: str) -> Any:
    """The Python value of a SQL literal `Needed.value` gives: an integer,
    a double, a decimal, a date or a timestamp; None for anything else."""
    if re.fullmatch(r"-?\d+", value):
        return int(value)
    if re.fullmatch(r"-?\d+\.\d+", value):
        return Decimal(value)
    try:
        if (m := re.fullmatch(r"DATE '(.+)'", value)) is not None:
            return date.fromisoformat(m[1])
        if (m := re.fullmatch(r"TIMESTAMP '(.+)'", value)) is not None:
            return datetime.fromisoformat(m[1])
        x = float(value)
    except ValueError:
        return None
    return x if math.isfinite(x) else None


def _needed_deferred(n: Needed) -> Deferred | None:
    """`n` as an Ibis deferred, letting NULL pass where its SQL does; None
    where it has no such form."""
    if n.column is None or n.op is None:
        return None
    col: Any = ibis._[n.column]
    if n.op == "IS NOT NULL":
        return col.notnull()
    v = _sql_value(n.value or "")
    if v is None:
        return None
    ops_ = {">=": col >= v, ">": col > v, "<=": col <= v, "<": col < v, "<>": col != v}
    cmp = ops_[n.op]
    nulls = '"' + n.column.replace('"', '""') + '" IS NULL OR '
    return col.isnull() | cmp if n.sql.startswith(nulls) else cmp


#: The semantics a plan is verified under besides the installed profiles:
#: portable (the reference profile, `Profile.reference`), and those whose
#: verdict a native run realizes (`NATIVE_VERDICT`, `_own_verdict`).
_LIFTED = ("portable", *NATIVE_VERDICT)


def _profile_requests() -> frozenset[str]:
    """The profiles the checker is asked for by name (`"profile"` in a
    `--contract` request): every installed engine's that has one
    (`EnginePlugin.profile`) but the ones read through a lift (`_LIFTED`)."""
    from sverify import _plugins

    return frozenset(
        e for e, p in _plugins.plugins().items() if has_profile(e, p) and e not in _LIFTED
    )


def _read_under(query: object, semantics: str) -> str:
    """The semantics `verify(semantics=...)` reads `query` under, a condition or
    the transformation: its own, but a SQL text (an inferred bound, say) is
    DuckDB's SQL, read under the portable semantics where the profile has no
    lift of its own. A check of a condition on the data reads it the same
    way (#4623)."""
    own = not (isinstance(query, str) and semantics in _profile_requests())
    return semantics if own else "portable"


def _refuse_a_field(cond: str, columns: Mapping[str, dt.DataType]) -> None:
    """Refuse the SQL condition `cond` if a qualified name in it begins with a struct or map
    of `columns`. The condition is read over a table `t`, and DuckDB and sverify's reader take
    `t.id` for that table's column `id` before the field `id` of a column `t` (#6612)."""
    nested = {c.lower(): c for c, t in columns.items() if t.is_struct() or t.is_map()}
    for name in (qualified_names(cond) or ()) if nested else ():
        if (column := nested.get(name[0].lower())) is not None:
            raise UnsupportedError(
                f"condition {cond!r}: {'.'.join(name)} may be a field of the column {column!r} or "
                f"a column of the table. For the table's column write {name[-1]!r} alone; a "
                "condition can't read a field of a struct or map yet"
            )


def condition_query(
    table: Transform,
    cond: Condition,
    semantics: str = "portable",
    declared: ibis.Schema | None = None,
) -> Transform:
    """A query selecting one condition column from a table or transformation:
    SQL for a SQL condition on a SQL transformation, an Ibis expression
    otherwise (a SQL condition on an Ibis table is a SQL model over it, with
    `semantics`; an inferred bound needs no SQL reader, `Inferred.over`).
    `declared` are the columns before pruning, where `table` lacks some or is SQL."""
    if isinstance(cond, str):
        if declared is None and isinstance(table, ir.Table):
            declared = table.schema()
        _refuse_a_field(cond, dict(declared or {}))
    if isinstance(cond, Inferred) and isinstance(table, ir.Table):
        bound = cond.over(table)
        if bound is not None:
            return table.select(c=bound)
    if isinstance(cond, str):
        # Not `str.format`: a regular expression's `{8}` is no placeholder.
        select = f'SELECT ({cond}) AS "c" FROM '
        if isinstance(table, str):
            return f'{select}({table}) AS "t"'
        from sverify.ibis_substrait import SQLModel, Unsupported, sql_model_schema
        from sverify.ibis_substrait.prune import prune_unmentioned

        query = f'{select}"t" AS "t"'
        # The SQL model hides `table` from the producer's pruning: its unread
        # columns of types sverify does not read go first (#1958).
        inner: Any = prune_unmentioned(table).op()
        try:
            schema = sql_model_schema(query, {"t": inner.schema}, semantics)
        except Unsupported as e:
            raise Unsupported(f"condition {cond!r}: {e}") from e
        return SQLModel(query, (inner,), ("t",), schema, SQL_DIALECT, semantics).to_expr()
    if isinstance(table, str):
        raise TypeError("Ibis conditions need an Ibis transformation; use a SQL string instead")
    if isinstance(table, ir.Join):
        # Ibis merges a select over a join into the join's own select
        # (`Join.select`); the checker wants the condition over the
        # transformation as it is (#1484, `ContractCheck.postOf`).
        table = ir.Table(table.op())
    return table.select(c=resolve(cond, table))


def _unparen(code: str) -> str:
    """`code` without the one pair of parentheses around all of it."""
    if not (code.startswith("(") and code.endswith(")")):
        return code
    depth = 0
    for i, ch in enumerate(code):
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth == 0 and i < len(code) - 1:
            return code
    return code[1:-1]


OnInferred = Literal["error", "warn", "ignore", "off"]


def _raw_source(table: ir.Table) -> tuple[Any, str]:
    """The backend of `table` and its SQL there, to run with `raw_sql`. That registers no memtable
    the query reads, as an Ibis run does, so it is registered here.

    The hook is Ibis's own, which every run of its goes through. If a later Ibis drops it,
    `table.limit(0).to_pyarrow()` registers the same, at the cost of planning the query."""
    backend: Any = ibis.get_backend(table)
    refuse_hidden_tables(table)
    backend._run_pre_execute_hooks(table)
    return backend, str(ibis.to_sql(table, dialect=backend.name))


def _readable_there(table: ir.Table, cond: Condition) -> Condition:
    """`cond` in a form that the Ibis backend of `table` reads as the proof does. A condition
    written as SQL is DuckDB's: SQLite reads `n/2` as integer division, and has no `DATE '…'`.
    So another backend gets the Ibis form of a bound that sverify states itself (#6982, #6983).

    Raises:
        UnsupportedError: The caller wrote the SQL, and the backend isn't DuckDB."""
    if not isinstance(cond, str):
        return cond
    backend: Any = ibis.get_backend(table)
    if getattr(backend.dialect, "__name__", None) == "DuckDB":  # SQLGlot's dialect
        return cond
    ours = isinstance(cond, Inferred | InCalendar | NotNull)
    if ours and (bound := cond.over(table)) is not None:
        return bound
    raise UnsupportedError(
        f"the condition {label(cond)!r} is DuckDB's SQL, which {backend.name} can read "
        "differently. Write it in Ibis, such as `lambda t: t.n > 0` for `n > 0` or "
        "`lambda t: t.d >= ibis.date('2000-01-01')`, or read the table into sverify.connect()"
    )


def violations(
    table: ir.Table, cond: Condition, engine: Engine | None = None, semantics: str = "portable"
) -> int:
    """Rows of a bound table where `cond` is not TRUE (FALSE or NULL), or for
    `unique`, rows beyond the first for each repeated key. The condition
    means what `verify(semantics=semantics)` read it as (`_read_under`).

    The condition's plan, as the checker wrote it, runs on `engine`, or with
    none named on the engine of the connection `table` is bound to, over that
    connection's tables, and counts the rows in the engine (no row reaches
    Python; F219). A table of another Ibis backend is counted by Ibis there."""
    if engine is None:
        engine = _own_engine(table)
    if not isinstance(cond, TableCondition) and engine is not None:
        con = connection_of(table)
        if con is None:
            raise ValueError("checking a condition on an engine needs a table of sverify.connect()")
        q = condition_query(table, cond, _read_under(cond, semantics))
        assert isinstance(q, ir.Table)  # an Ibis table's condition query is Ibis
        broken = q.filter(~q.c.fill_null(False))
        broken = broken.aggregate(n=broken.count())
        # An inferred bound is read as its SQL would be.
        under = _read_under(cond, semantics) if isinstance(cond, Inferred) else semantics
        plan = written_plan(plan_json(con, broken, under))
        return int(run_plan(con, plan, engine).column(0)[0].as_py())
    if isinstance(cond, TableCondition):
        return _table_violations(table, cond, engine)
    cond = _readable_there(table, cond)
    if isinstance(cond, str):
        backend, sql = _raw_source(table)
        query = f'SELECT count(*) FROM ({sql}) AS "t" WHERE NOT coalesce(({cond}), FALSE)'
        # On the backend's own connection: Ibis 12's `backend.sql` asks DuckDB 2
        # for the query's schema with a method it no longer has.
        # `raw_sql` returns the connection itself, which stays open.
        return read_raw(backend, query, lambda cur: int(cur.fetchall()[0][0]))
    holds = exact_decimals(resolve(cond, table))
    broken = table.filter(~holds.fill_null(ibis.literal(False)))
    refuse_hidden_tables(broken)
    count: Any = broken.count()
    return _count(count)


def _own_engine(table: ir.Table) -> Engine | None:
    """The engine of the `sverify.connect()` connection `table` is bound to,
    which runs its data checks when none is named; None for a table of
    another Ibis backend."""
    con = connection_of(table)
    return None if con is None else con.engine


def _table_violations(table: ir.Table, cond: TableCondition, engine: str | None) -> int:
    """Rows of the bound `table` that break the table condition `cond`, from its
    count as a plan run by the engine (the connection's, unless one is named):
    the count has the portable profile's meaning on every engine, and a condition the
    engine's writer refuses refuses the check (`SverifyError`)."""
    return _table_counts(table, [cond], engine)[0]


def _table_counts(
    table: ir.Table, conds: Sequence[TableCondition], engine: str | None
) -> list[int]:
    """`_table_violations` for several table conditions on one table, from one
    plan where the writer takes it: their counts as the rows of a union, each
    tagged with its position. Where it does not, one plan each. A table of the
    caller's own Ibis backend is counted there, by the same relations."""
    con = connection_of(table)
    if con is None:
        # The caller's own Ibis backend (a database, a memtable): its rows stay
        # there, and it counts the same relations (`Report.run`'s engines work
        # on a connection's tables). A named engine cannot run there, as for a
        # row condition (#4502 Z31).
        if engine is not None:
            raise ValueError("checking a condition on an engine needs a table of sverify.connect()")
        backend = ibis.get_backend(table)
        counts = [c._count_query(table, backend.table) for c in conds]
        for count in counts:
            refuse_hidden_tables(count)
        return [
            c._settle(q.to_pyarrow().column(0)[0].as_py())
            for c, q in zip(conds, counts, strict=True)
        ]
    on = con.engine if engine is None else engine
    queries = [c._count_query(table, con.table) for c in conds]
    if len(queries) > 1:
        tagged = [
            q.select(i=ibis.literal(i, "int64"), v=q.v.cast("int64")) for i, q in enumerate(queries)
        ]
        try:
            plan = written_plan(plan_json(con, ibis.union(*tagged, distinct=False)))
            out = run_plan(con, plan, on)
        except SverifyError:
            pass  # a writer that takes one count at a time, below
        else:
            got = dict(zip(out.column(0).to_pylist(), out.column(1).to_pylist(), strict=True))
            return [c._settle(got[i]) for i, c in enumerate(conds)]
    return [
        c._settle(run_plan(con, written_plan(plan_json(con, q)), on).column(0)[0].as_py())
        for c, q in zip(conds, queries, strict=True)
    ]


def _in_order(table: ir.Table, verified: ibis.Schema | None) -> ir.Table:
    """The connection's `table` with the columns the plan was verified for
    first, in that schema's order, then the rest (#4325): a positional
    condition (`t[0]`) reads the column it was proved about. The types stay
    the table's own, which `refuse_schema` has compared already."""
    op = table.op()
    if verified is None or not isinstance(op, ops.DatabaseTable):
        return table
    have = table.schema()
    names = [n for n in verified if n in have]
    names += [n for n in have if n not in names]
    if names == list(have):
        return table
    schema = ibis.schema({n: have[n] for n in names})
    return ops.DatabaseTable(op.name, schema=schema, source=op.source).to_expr()


def violation_counts(
    table: ir.Table,
    conds: Sequence[Condition],
    engine: str | None = None,
    semantics: str = "portable",
) -> list[tuple[Condition, int, str | None]]:
    """Each condition of `conds` with the rows of `table` that break it (a
    result that is not TRUE) and the error that stopped its check, if one did.
    The conditions mean what they mean under `semantics`, the one they were
    proved under (#4623): `x % 2` under Polars's is not the portable one's.

    With an `engine`, the row-wise conditions that are SQL strings run there
    as one plan, and the Ibis ones as another (`_run_conditions`): one plan
    per table where each condition had one. An inferred text condition runs as its Ibis
    form, since its SQL is DuckDB's (#6636). A plan that raises is a violation
    of the first condition that raises alone. A condition the writer refuses
    for the engine refuses the check (`SverifyError`), with no fallback to
    Ibis. Without an `engine`, the connection's engine runs them; Ibis counts
    each condition on a table of another backend (`violations`)."""
    if engine is None:
        engine = _own_engine(table)
    counts: dict[int, tuple[int, str | None]] = {}
    on_table = [i for i, c in enumerate(conds) if isinstance(c, TableCondition)]
    if on_table:
        table_conds = [c for c in conds if isinstance(c, TableCondition)]
        for i, n in zip(on_table, _table_counts(table, table_conds, engine), strict=True):
            counts[i] = (n, None)
    if engine is None:
        for i, c in enumerate(conds):
            if i in counts:
                continue
            counts[i] = (
                _run_planned(table, c, engine)
                if isinstance(c, PlannedCondition)
                else (violations(table, c), None)
            )
        return [(c, *counts[i]) for i, c in enumerate(conds)]
    asked: list[Any] = [c.over(table) if isinstance(c, Inferred) and c.fact else c for c in conds]
    groups: dict[bool, list[int]] = {True: [], False: []}
    for i, c in enumerate(asked):
        if i in counts:
            continue
        if isinstance(c, PlannedCondition):
            counts[i] = _run_planned(table, c, engine)
        else:
            groups[isinstance(c, str)].append(i)
    con = connection_of(table)
    for idxs in groups.values():
        if not idxs:
            continue
        if con is None:
            raise ValueError("checking a condition on an engine needs a table of sverify.connect()")
        try:
            out = _run_conditions(con, table, [asked[i] for i in idxs], engine, semantics)
            for k, i in enumerate(idxs):
                counts[i] = (_not_true(out.column(k)), None)
        except SverifyError:
            raise
        except Exception:
            # Which condition raised: run them one by one.
            for i in idxs:
                try:
                    counts[i] = (
                        _not_true(
                            _run_conditions(con, table, [asked[i]], engine, semantics).column(0)
                        ),
                        None,
                    )
                except SverifyError:
                    raise
                except Exception as e:
                    counts[i] = (0, str(e).splitlines()[0] if str(e) else type(e).__name__)
    return [(c, *counts[i]) for i, c in enumerate(conds)]


def _run_planned(
    table: ir.Table, cond: PlannedCondition, engine: str | None
) -> tuple[int, str | None]:
    """The rows of `table` that break a condition read from an export, from its
    own plan run on `engine`; a plan that raises is a violation."""
    con = connection_of(table)
    if con is None:
        raise ValueError("checking a condition on an engine needs a table of sverify.connect()")
    try:
        return _not_true(run_plan(con, written_plan(cond.plan), engine).column(0)), None
    except SverifyError:
        raise
    except Exception as e:
        return 0, str(e).splitlines()[0] if str(e) else type(e).__name__


def _not_true(column: pa.ChunkedArray | pa.Array) -> int:
    """The values of a condition's column that are not TRUE (FALSE or NULL),
    counted in Arrow: a boolean column's sum is its TRUEs, and a column of
    another type holds none."""
    if not pa.types.is_boolean(column.type):
        return len(column)
    trues = pc.sum(pc.fill_null(column, False))  # pyrefly: ignore[missing-attribute]
    return len(column) - (trues.as_py() or 0)


def _columns_read(conds: Sequence[str], columns: Sequence[str]) -> list[str]:
    """The columns SQL conditions read, in table order, as SQLGlot finds them
    (DuckDB's identifiers match without case); empty, so that the whole
    table is read, where one does not parse or names no column of it."""
    import sqlglot as sg

    by_name = {c.lower(): c for c in columns}
    found: set[str] = set()
    for cond in conds:
        try:
            tree = sg.parse_one(cond, read=SQL_DIALECT)
            names = {c.name.lower() for c in tree.find_all(sg.exp.Column)}
        except sg.errors.ParseError:
            return []
        if not names <= by_name.keys():
            return []
        found |= {by_name[n] for n in names}
    return [c for c in columns if c in found]


def _refuse_unwritten(check: Mapping[str, Any]) -> None:
    """Refuse a check plan of the checker's that has no written form (`"refused"`)."""
    if why := check.get("refused"):
        raise UnsupportedError(
            f"a check that sverify runs on the data before the plan can't be written: {why}",
            hint="compute the value in an upstream node, and let the condition read its column",
        )


def table_check(contract: Mapping[str, Any], table: str) -> tuple[dict, list[int]]:
    """The checker's plan for `table`'s row preconditions in the checked
    request `contract` (D4, #4641), in the written form (`written_plan`), so an engine
    runs it as it is (#5559), with the `requires` index of each of its columns.
    The plan reads `table` and gives one row per data row; every
    column TRUE on a row is the precondition at its index holding there (T8).
    The column order is the checker's, so the columns are read only through
    the indices (ruling 482, amendment L, N1 and N2).

    The answer is checked before it is trusted (N3): each index is a
    `requires` plan that reads `table`, and each such plan is named at least
    once. A plan whose index stands on several columns holds where all of them
    are TRUE.

    Raises:
        PreconditionError: The checker gave no plan for `table`, or its
            indices do not name exactly `table`'s `requires` plans.
        UnsupportedError: The checker can't write the plan for an engine.
    """
    from sverify.engine import read_tables

    own = {i for i, p in enumerate(contract.get("requires") or ()) if read_tables(p)[:1] == [table]}
    entries = [e for e in contract.get("input_checks") or () if e.get("table") == table]
    plan, indices = (entries[0]["plan"], list(entries[0]["indices"])) if entries else ({}, [])
    if len(entries) != 1:
        why = f"has {len(entries)} plan(s), not one"
    elif not set(indices) <= own:
        why = f"names {sorted(set(indices) - own)}, not a precondition of {table}"
    elif own - set(indices):
        why = f"leaves out {sorted(own - set(indices))}"
    else:
        _refuse_unwritten(entries[0])
        return plan, indices
    raise PreconditionError(
        f"the check of {table}'s preconditions {why}: no answer, refused before the run",
        source=table,
    )


def strict_row(result: pa.Table, columns: int, what: str) -> list[Any]:
    """The one row of a check's `result`, read strictly (ruling 482, F5): one
    row of `columns` columns. An empty result or another shape is no answer,
    never a pass. A NULL is the plan's own value (the assumed check's flag
    over no rows) and is returned as it is.

    Raises:
        PreconditionError: The result is not one row of `columns` values.
    """
    if result.num_rows != 1 or result.num_columns != columns:
        raise PreconditionError(
            f"{what} gave {result.num_rows} row(s) of {result.num_columns} column(s), not one "
            f"row of {columns}: no answer, refused before the run"
        )
    return list(result.to_pylist()[0].values())


def _over_held(con: Connection, plan: dict) -> dict:
    """The check `plan` over the columns that `con` holds of its tables. A job that resumed
    over a table which has gained columns since holds the rows without them, and its checks
    are of the table with them (#6041). The last ones that `plan` doesn't read are left out.
    Where it reads one it stays as it is, and the engine refuses it."""
    more: dict[str, set[int]] = {}
    for o in objects(plan):
        names = (o.get("namedTable") or {}).get("names") or ()
        if len(names) == 1 and con.has(names[0]):
            read, held = column_names(o["baseSchema"]), con.schema(names[0]).names
            more.setdefault(names[0], set()).add(
                len(read) - len(held) if read[: len(held)] == held else 0
            )
    for table, n in more.items():
        if len(n) == 1 and (last := n.pop()):
            plan = without_last(plan, {table: last}, bare=False) or plan
    return plan


def table_holds(
    con: Connection, contract: Mapping[str, Any], table: str, engine: str
) -> dict[int, pa.ChunkedArray]:
    """By `requires` index, for each row of `table` in the result's order,
    whether the precondition at that index, as the checker read it, is TRUE
    there: one run of the table's plan (`table_check`; ruling 482, amendment
    K, M4), each index's columns all TRUE (amendment L, N3).

    Raises:
        SverifyError: The engine's writer refuses the plan.
        PreconditionError: The checker's answer is not a check of `table`'s
            preconditions (`table_check`), or the plan's result does not have
            one column per index.
        Exception: The plan raised on the data, as the engine raised it.
    """
    plan, indices = table_check(contract, table)
    result = run_plan(con, json.dumps(_over_held(con, plan)), engine)
    if result.num_columns != len(indices):
        raise PreconditionError(
            f"the check of {table}'s preconditions gave {result.num_columns} column(s), not "
            f"{len(indices)}: no answer, refused before the run",
            source=table,
        )
    holds: dict[int, Any] = {}
    for k, i in enumerate(indices):
        column = result.column(k)
        true = (
            pc.fill_null(column, False)  # pyrefly: ignore[missing-attribute]
            if pa.types.is_boolean(column.type)
            else pa.chunked_array([pa.repeat(False, len(column))])  # pyrefly: ignore[missing-attribute]
        )
        holds[i] = true if i not in holds else pc.and_(holds[i], true)  # pyrefly: ignore[missing-attribute]
    return holds


def table_broken(
    con: Connection, contract: Mapping[str, Any], table: str, engine: str
) -> dict[int, tuple[int, str | None]]:
    """By `requires` index, the rows of `table` on which the precondition at
    that index, as the checker read it, is not TRUE, and the error that
    stopped the check, if one did (`table_holds`).

    Where the table's plan raises, each `requires` plan of the table runs
    alone, only to name the precondition whose plan raises (M5); where none
    does, every precondition carries the table plan's error.

    Raises:
        SverifyError: The engine's writer refuses a plan, or the checker's
            answer is no answer (`table_holds`).
    """
    try:
        holds = table_holds(con, contract, table, engine)
    except SverifyError:
        raise
    except Exception as e:
        _, indices = table_check(contract, table)
        out: dict[int, tuple[int, str | None]] = {}
        for i in dict.fromkeys(indices):
            try:
                alone = json.loads(written_plan(json.dumps(contract["requires"][i])))
                run_plan(con, json.dumps(_over_held(con, alone)), engine)
            except SverifyError:
                raise
            except Exception as own:
                out[i] = (0, str(own) or type(own).__name__)
        error = f"the check plan of {table} raised: {str(e) or type(e).__name__}"
        return {i: out.get(i, (0, error)) for i in indices}
    return {i: (_not_true(h), None) for i, h in holds.items()}


def checked_counts(
    table: ir.Table,
    name: str,
    conds: Sequence[Condition],
    contract: Mapping[str, Any] | None,
    engine: str | None = None,
    semantics: str = "portable",
) -> list[tuple[Condition, int, str | None, bool]]:
    """What `violation_counts` gives for `conds` on `table`, read in the
    connection as `name`: each row precondition of the checked request
    `contract` counted by the checker's plan for the table, the one built
    from the preconditions it read, not one built again from each condition
    (`table_broken`; ruling 482, G7 and amendment K, M4). `contract` is the
    request with the checker's `input_checks` (`Report._checked_request`).
    The last item says whether that plan counted it.

    `violation_counts` counts the rest, a closed list, each a premise the
    report names (amendment F; amendment G, H8 and H9; amendment H): a
    precondition the request declares as an entry of its own rather than as a
    `requires` plan (keys, references, row caps, rows per key, ranges, text
    facts); an input on a backend sverify does not run, such as a user's own
    Ibis backend; and a link's check, which has no request of its own until
    slice 7 (`contract` None). A condition with a plan goes by its plan, also
    where the request declares it too. A report read back from an export
    (`Report.from_substrait`) checked a request too: each row precondition
    knows its plan's position in it (`PlannedCondition._index`).

    Raises:
        PreconditionError: A row precondition of `contract` on an input
            sverify runs has no plan in it to check it by, or the checker's
            plan for the table is no answer (`table_check`).
    """
    con = connection_of(table)
    checked = con is not None and contract is not None
    labels = (contract or {}).get("labels") or {}
    at = {lab: i for i, lab in enumerate(labels.get("requires") or ())}
    declared = set((labels.get("text") or {}).get(name) or ())

    checks: dict[int, int] = {}
    for c in conds:
        key = f"{name}: {label(c)}"
        if not checked:
            continue
        # A report read back from an export knows its row conditions' plans
        # by position in the request it checked (amendment K, M1).
        if isinstance(c, PlannedCondition) and c._index is not None:
            checks[id(c)] = c._index
            continue
        if key not in at and (isinstance(c, TableCondition) or key in declared):
            continue
        if key not in at:
            raise PreconditionError(
                f"no checked plan for the precondition {label(c)} of {name}: refused "
                "before the run",
                source=name,
                condition=c,
            )
        checks[id(c)] = at[key]
    found = (
        table_broken(con, contract, name, con.engine if engine is None else engine)
        if checks and con is not None and contract is not None
        else {}
    )
    rest = [c for c in conds if id(c) not in checks]
    counted = {id(c): (n, e) for c, n, e in violation_counts(table, rest, engine, semantics)}
    return [
        (c, *found[checks[id(c)]], True) if id(c) in checks else (c, *counted[id(c)], False)
        for c in conds
    ]


def _run_conditions(
    con: Connection, table: ir.Table, conds: Sequence[Condition], engine: str, semantics: str
) -> pa.Table:
    """The columns of `conds` over `table`, from one checker-written plan run
    on `engine`: SQL conditions as one `SELECT`, Ibis ones as one `select`,
    each read as `verify(semantics=semantics)` read it (`_read_under`)."""
    sqls = [c for c in conds if isinstance(c, str)]
    if len(sqls) == len(conds):
        # Only the columns the conditions name: the lift refuses a column of
        # a type it does not read (float32), which no condition reads (#860).
        named = _columns_read(sqls, table.columns)
        if named and isinstance(op := table.op(), ops.DatabaseTable):
            schema = ibis.schema({n: op.schema[n] for n in named})
            table = ops.DatabaseTable(op.name, schema=schema, source=op.source).to_expr()
        items = ", ".join(f'({c}) AS "c{i}"' for i, c in enumerate(conds))
        query = f'SELECT {items} FROM "t" AS "t"'
        from sverify.ibis_substrait import SQLModel, sql_model_schema

        sql_under = _read_under(query, semantics)
        schema = sql_model_schema(query, {"t": table.schema()}, sql_under)
        inputs: Any = (table.op(),)  # a table's op is the relation the model reads
        q = SQLModel(query, inputs, ("t",), schema, SQL_DIALECT, sql_under).to_expr()
    else:
        q = table.select(**{f"c{i}": resolve(c, table) for i, c in enumerate(conds)})
    return run_plan(con, written_plan(plan_json(con, q, semantics)), engine)


def violating_rows(table: ir.Table, cond: Condition, limit: int = ROWS_SHOWN) -> pa.Table | None:
    """Up to `limit` rows of the bound `table` where `cond` is not TRUE, or
    for `unique`, the rows of a repeated key; None for a condition on the
    table as a whole, or if the rows cannot be fetched (they only go into an
    error, which says how many rows break the condition either way)."""
    try:
        if isinstance(cond, Unique):
            cols = list(cond.cols)
            keys, n = rows_by(table, cols)
            dup = keys.filter(keys[n] > 1).select(cols)
            # NULLs are one key, so the rows match their keys NULL-safely (#4475).
            same = [table[c].identical_to(dup[c]) for c in cols]
            rows = table.semi_join(dup, same).limit(limit)
            refuse_hidden_tables(rows)
            return rows.to_pyarrow()
        if isinstance(cond, TableCondition):
            return None
        cond = _readable_there(table, cond)
        if isinstance(cond, str):
            backend, sql = _raw_source(table)
            query = (
                f'SELECT * FROM ({sql}) AS "t" WHERE NOT coalesce(({cond}), FALSE) LIMIT {limit}'
            )
            import pyarrow

            rows = raw_rows(backend, query)
            return pyarrow.Table.from_pylist(rows, schema=table.schema().to_pyarrow())
        bad = table.filter(~exact_decimals(resolve(cond, table)).fill_null(ibis.literal(False)))
        return bad.limit(limit).to_pyarrow()
    except Exception:
        return None


def _example(table: ir.Table, cond: Condition, col: str) -> object:
    """One value of column `col` where `cond` is not TRUE, for a message."""
    rows = violating_rows(table, cond, 1)
    return rows.column(col)[0].as_py() if rows is not None and rows.num_rows else "?"


def refuse_schema(plan: object, con: Connection, engine: str | None = None) -> None:
    """Refuse a table of `con` that differs from the schema `plan` was verified
    for (`sverify._run_schema`): a missing column, a type the reader would
    change, a NULL in a column read as non-null, an integer outside the
    declared type's range (D46). An Arrow table's range is one native pass; a
    table the engine reads where it is has its range counted on `engine`."""
    for t, schemas in declared_columns(plan).items():
        if not con.has(t):
            continue
        z = con.get(t)
        data = z if isinstance(z, pa.Table) else None
        checks: set[tuple[str, str | None]] = set()
        for declared in schemas:
            found, more = schema_problems(declared, con.schema(t), data)
            if found:
                raise PreconditionError(
                    f"table {t} differs from the schema the plan was verified for: "
                    + "; ".join(found)
                    + ": refused before the run. Declare the column as it is (a wider "
                    "integer type for a value outside the width), or fix the source"
                )
            checks.update(more)
        table = con.table(t)
        todo: list[tuple[str, str | None, Any]] = []
        for col, key in sorted(checks, key=lambda c: (c[0], c[1] or "")):
            x: Any = ibis._[col]
            if key is None:
                todo.append((col, key, x.notnull()))
            else:
                lo, hi = int_range(key)
                todo.append((col, key, x.isnull() | ((x >= lo) & (x <= hi))))
        # One plan over the table counts every check (`violation_counts`).
        counts = (
            violation_counts(table, [cond for _col, _key, cond in todo], engine) if todo else []
        )
        for (col, key, cond), (_c, n, error) in zip(todo, counts, strict=True):
            if n or error:
                what = (
                    f"the check of column {col!r} raised: {error}"
                    if error
                    else null_message(col, n)
                    if key is None
                    else range_message(col, key, n, _example(table, cond, col))
                )
                raise PreconditionError(
                    f"table {t} differs from the schema the plan was verified for: {what}"
                    ": refused before the run. Declare the column as it is (a wider integer "
                    "type for a value outside the width), or fix the source",
                    source=t,
                )
