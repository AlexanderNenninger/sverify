"""Engines, built in or from outside sverify: a package registers one under
the entry-point group `sverify.engines`, and sverify finds engines there and
nowhere else.

An engine is one `EnginePlugin`, under one entry point. The packages of
sverify's own engines register theirs the same way as a package from outside,
and sverify's own metadata registers Substrait's (`sverify._builtin`):

```toml
[project.entry-points."sverify.engines"]
myengine = "my_package:PLUGIN"
```

A plugin is made of the parts the engine brings, each optional:

- `profile`, a `Profile`: what the engine computes, proved by a Lean
  package of its own (`EnginePlugin.profile`, `Profile.checker`).
- `dialect`, the `sverify.engines.Dialect` that `to_sql` writes for it.
- `sql`, a `SQLFrontEnd`: the SQL the engine's package reads.
- `runner`, a `Runner`: runs plans on the engine.
- `store`, a `Store` subclass: keeps an incremental pipeline's state there.

Beside the parts, `refuses` says which functions the engine refuses, and why.
The checker states which it runs, its guards and its settings
(`_checker.engine_entry`).

One engine has one plugin, and `EnginePlugin` says what happens when
two packages register it.

The public names of this module are `sverify.engines`'s, and those only a
store uses `sverify.engines.parts`'s. They are defined here, below `_scan` and
`_store`, which use them.
"""

from __future__ import annotations

import contextlib
import functools
import inspect
import re
import sys
import warnings
from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import KW_ONLY, dataclass, field, fields, is_dataclass
from importlib.metadata import (
    PackageNotFoundError,
    distribution,
    entry_points,
    packages_distributions,
    version,
)
from pathlib import Path
from types import MappingProxyType, UnionType
from typing import (
    TYPE_CHECKING,
    Any,
    Literal,
    NoReturn,
    Union,
    get_args,
    get_origin,
    get_type_hints,
)

from sverify._meta import PLUGIN_API, PLUGIN_API_OLDEST, release
from sverify._unsupported import (
    FRAMELESS,
    EngineMissingError,
    FrameKind,
    PluginConflictError,
    SverifyWarning,
)

if TYPE_CHECKING:
    import ibis
    import ibis.expr.datatypes as dt
    import ibis.expr.types as ir
    import pyarrow as pa

    from sverify._dialect import DialectDifference
    from sverify._unsupported import MemoryLimitError

Finite = Literal[True, False, "aggregates"]
"""Which overflows to ±∞ a run checks: all, none, or only an aggregate's."""


@dataclass(frozen=True)
class Setting:
    """An engine setting a profile assumes, as the checker states it. Before a
    routed run, sverify reads the setting in the run's session
    (`Runner.read_settings`) and refuses or warns where its value is not one
    of `expected`: it refuses where `action` is `"refuse"`, and warns where
    it is `"warn"` or the plan relies on none of `options`. State one for
    each setting that changes a value the profile's facts state. `affects`
    and `options` are keyword-only."""

    name: str
    """The setting's name, as the engine's session reads it
    (`default_null_order`)."""
    expected: tuple[Any, ...]
    """The values the profile's facts hold under (normalised: lower-case
    strings, bools)."""
    action: Literal["refuse", "warn"]
    """`"refuse"` where a choice-table row depends on the setting, `"warn"`
    where only behaviour sverify does not rely on changes."""
    _: KW_ONLY
    affects: str = ""
    """What it changes, for the message."""
    options: tuple[str, ...] = ()
    """The choice-table options it changes. A plan that depends on none of
    them, or states the behaviour at each (`"stated"` in its dependency
    report, as a sort's NULLS LAST), does not rely on the setting, and the
    run only warns. Empty: every plan relies on it."""


#: The entry-point group a package registers its profile under.
GROUP = "sverify.engines"
#: The group before 0.13 (#5004), read only to say so (`_old_group`). It goes
#: when `PLUGIN_API_OLDEST` next moves.
_OLD_GROUP = "sverify.profiles"

#: The name of the state, the first of the two weighted tables a merge plan
#: adds up (`Store.merge`).
MERGE_A = "$merge_a"
#: The name of the change, the second of the two weighted tables a merge plan
#: adds up (`Store.merge`).
MERGE_B = "$merge_b"

#: The dialect of a SQL string: `verify`'s, a SQL condition's and `sv.sql`'s
#: default. A SQL string is DuckDB's SQL (#3396 Q1, ruling 405), read through
#: the front-end of this name (`sql_front_end`).
SQL_DIALECT = "duckdb"

#: The warning when sverify's own engines are not in its metadata: an
#: editable install from before they were plugins, or a borrowed venv.
MISSING_BUILTINS = (
    "sverify's engine entry points are not installed, so it names no engine; "
    "run `uv sync` in python/ (or reinstall sverify)"
)


@dataclass(frozen=True)
class SQLFrontEnd:
    """The SQL an engine's package reads: the dialect's SQLGlot name and
    the lift of its text to a plan. The front-end decides what the SQL means, so
    it is part of the trusted base (`docs/trusted-base.md`), and the package that
    provides it provides the engine's profile too.

    Sverify finds the front-end by `read`, and refuses a dialect that no
    installed plugin reads, naming those that are installed. It passes the
    lift only the schemas of the tables the query reads. It calls the lift
    under `"portable"` or under the plugin's engine's semantics, which it
    accepts only where the plugin brings a profile. It refuses any other
    semantics before the lift runs. Every report names the front-end's
    package, its version and `assumes`.

    The lift keeps the rest. For every query it lifts, the plan's value
    under the semantics it is given is what the engine computes for the text.
    Where the two differ, it translates the construct into one whose value
    is the engine's, or refuses it with `UnsupportedError`, naming the
    construct and what to write instead. It refuses a semantics it does not
    read with `ValueError`. `docs/build-an-engine-plugin.md` builds a
    front-end with its tests."""

    read: str
    """The SQLGlot `read=` name, which is also the dialect's name in
    `sverify.sql(dialect=)` and `sverify check --dialect`. It names a dialect
    SQLGlot knows: sverify parses the text with it before the lift, to find
    the tables a query reads before any schema is known and to split a `.sql`
    file into statements. A dialect SQLGlot lacks subclasses the closest one,
    which SQLGlot registers under its class name in lower case."""
    lift: Callable[[str, Mapping[str, Any], str], Lifted]
    """`lift(query, schemas, semantics)`: the `Lifted` query, its plan over
    the Ibis schemas `schemas` (by table name) under the profile `semantics`
    names, with its `plan`, `schema`, `differences`, `context`,
    `partial_sums`, `typed_lists` and `counts_days`. Sverify calls it with `semantics` the
    plugin's engine or `"portable"` and refuses any other before the lift; the lift may refuse
    `"portable"` (`Unsupported`), never by reading the query as another
    dialect."""
    assumes: str = ""
    """The engine version and settings the reading assumes, as a report
    names them after the front-end (`Spark 4.3.0, spark.sql.ansi.enabled=true,
    …`): what the SQL means where they differ from the engine's defaults.
    Name every version and setting the reading depends on. Empty: the
    reading depends on none."""
    types: Any = None
    """Ibis's type mapper of the dialect (`DuckDBType`), which reads the type
    names of a schema file (`sverify check FILE.sql --schema`) as the dialect
    names them: `INT8` is DuckDB's BIGINT and Spark's TINYINT. None reads them
    as `sverify.verify(tables=)` does."""


@dataclass(frozen=True)
class Lifted:
    """A query its front-end lifted (`SQLFrontEnd.lift`): its plan and output
    schema, and what the reading states beside them. Each optional field's
    default claims nothing: no dialect difference, no context read, no
    partial sum."""

    plan: dict[str, Any]
    """The Substrait plan, as protobuf JSON."""
    schema: ibis.Schema
    """The query's output schema."""
    differences: tuple[DialectDifference, ...] = ()
    """Where the portable semantics reads the text differently from DuckDB (`sverify._dialect`)."""
    context: Mapping[str, Any] | None = None
    """The Ibis types of `sverify_context`'s columns where the plan reads it
    (D80): the caller supplies that input, one row, bound once per run."""
    partial_sums: Mapping[str, tuple[tuple[str, str, str], ...]] = field(default_factory=dict)
    """The partial sums the plan states (`Surface.partial_sums`), by the width
    they raise past (`64 bits`, `38 digits`): the aggregate's name, the engine
    and the fact, by which a report names their issue (ruling 400)."""
    typed_lists: frozenset[str] = frozenset()
    """The list columns whose type the query gives, as `CAST([n] AS INTEGER[])` does, though the
    plan may not show it. The report gives any other computed list as a list of BIGINTs, and
    so for every column of a lift that leaves this out (ruling 675)."""
    counts_days: frozenset[str] = frozenset()
    """How the query counts the days of a date without an interval or a function: `plus` for
    `d + 1` and `d - 1`, `minus` for a date minus a date, `range` for `RANGE 1 PRECEDING` over
    a date. Another database can read each differently, so a transform on the caller's own
    connection asks it first (#7025)."""


@dataclass(frozen=True)
class Profile:
    """How the checker's profile of an engine is reached (Lean's
    `Profile.duckdb`, `Profile.polars`, …): one concept with Lean's `Profile`,
    here with the versions it assumes, its translation from the
    portable semantics and the facts the Python side reads. The portable semantics is no
    plugin's."""

    checker: str | Path | None = None
    """A `substrait-check` built over the built-in profiles and this one;
    None: sverify's own, which holds the profiles of sverify's engines.
    A profile from outside names the checker its Lean package builds.
    `$SVERIFY_CHECKER` takes precedence over it, and two installed profiles
    that name different checkers raise `PluginConflictError` until
    `$SVERIFY_CHECKER` names one built over both."""
    manifest: str | Path | None = None
    """The engine's manifest, the file its Lean build prints
    (`docs/design/4928-manifest-schema.md`): sverify's own checker loads it when
    it starts, so the package needs no checker of its own. A manifest the
    checker refuses raises `PluginConflictError` wherever the engine is used. A
    profile names a `manifest` or a `checker`, not both. A manifest's proofs
    count as tests where its build left generated proofs unchecked, or where
    they rest on an axiom that sverify doesn't trust."""
    versions: tuple[str, ...] = ()
    """The engine versions its facts were probed at. Empty for a profile the
    checker carries the versions of (sverify's own)."""
    version_range: tuple[str, str] | None = None
    """The versions the profile covers: the lowest one and the first one above
    them, `("1.2.0", "2.0")`. For a service, whose users don't choose the
    version they run. A verified run on a version inside the range that is not
    one of `versions` warns (`EngineVersionWarning`) and marks its route
    (`Route.unprobed_version`); one outside it is refused. None: the minor
    releases that hold a probed version, each from its lowest probed patch up.
    Only a profile that states `versions` states a range, and every one of them
    lies in it."""
    translation: str = ""
    """The translation from the portable profile to the engine, with what makes it
    sound, as a route line names it. It is only the words: the `manifest` decides
    whether a route reaches the engine, and the line of one without words says that
    the translation is its package's own."""
    guard_free_theorem: str = ""
    """The theorem that covers `Runner.run_tables(..., guard_free=True)`, as
    the checker names it (`"guard_free_theorem"`); empty: no guard-free run. With a
    `manifest`, the name in its `theorems.guardFree`: another one is refused at the
    engine's first use."""
    floor_division: bool = False
    """The engine's integer `//` and `%` floor (the remainder takes the
    divisor's sign): under its profile, the Ibis producer writes them as the
    engine computes them (`division_type: FLOOR`), and no division hint is
    given."""
    refuse_plan: Callable[[Any], None] | None = None
    """Raises `Unsupported` for a plan (Substrait JSON) its profile does not
    state what the engine computes for, called on every plan verified under
    the profile, whatever its frontend (ruling 403, amendment A2): DuckDB's
    refuses `round(x, d)` of a double where its version decides a midpoint
    otherwise. None: the profile refuses no plan."""

    def __post_init__(self) -> None:
        if self.version_range is None:
            return
        stated = f"Profile.version_range {self.version_range!r}"
        bounds = tuple(self.version_range)
        if len(bounds) != 2 or not all(isinstance(b, str) for b in bounds):
            raise ValueError(f"{stated}: give two versions as text, as in ('1.2.0', '2.0')")
        lo, hi = map(release, bounds)
        if self.manifest is not None:
            raise ValueError(f"{stated}: a profile with a manifest states its versions there")
        if not self.versions:
            raise ValueError(f"{stated} without versions: state the versions the facts hold at")
        if lo is None or hi is None:
            raise ValueError(f"{stated}: each bound needs a major and a minor, as in '2.0'")
        if lo >= hi:
            raise ValueError(f"{stated}: the first version must be below the second")
        out = [v for v in self.versions if (r := release(v)) is None or not lo <= r < hi]
        if out:
            raise ValueError(f"{stated} leaves out the probed versions {', '.join(out)}")


def probed_footer_type(t: pa.DataType) -> bool:
    """The types the Parquet writer facts probe for footer bounds
    (`python/scripts/probes/parquet_writer_bounds.py`): integers, doubles,
    strings, booleans, dates, microsecond timestamps and decimals. A
    store's `footer_bounds` takes at most these."""
    import pyarrow as pa

    return (
        pa.types.is_integer(t)
        or pa.types.is_float64(t)
        or pa.types.is_string(t)
        or pa.types.is_large_string(t)
        or pa.types.is_boolean(t)
        or pa.types.is_date32(t)
        or (pa.types.is_timestamp(t) and t.unit == "us")
        or pa.types.is_decimal(t)
    )


@dataclass(frozen=True, kw_only=True)
class Runner:
    """Runs plans on an engine (`EnginePlugin.runner`). Only `run` is required;
    each hook left out is None, which means the engine does not have it."""

    run: Callable[..., Any]
    """`run(con, plan_json, session, *, keep, finite, tie_free, **extra)` runs a
    plan in Lean's written form over a `Connection`'s tables, with `session` the
    object `session` recognised (None: the engine's own); `sverify.engines.run`
    runs plans with it. Beside the three keywords it always takes, the core
    passes these, each only where it applies, so a runner declares the ones its
    engine meets (#4279):

    - `rows`, `"sequence"` or `"multiset"`: to a runner whose rows are Lean's
      order (`Dialect.rows` is `"sequence"`, and every engine without a
      dialect), where the caller says whether the result needs the ordinal
      (`Report.run`, an incremental view);
    - `unchecked`, the plan's marks (`Rel.marks`): on a checked run, to an
      engine the checker names a `"marks_theorem"` for, a manifest's
      `theorems.marks` (ruling 223). A runner that doesn't declare it writes
      every check;
    - `issue_free` and `credentials`: where the fields of those names say."""
    local: bool = False
    """Whether a `Connection` takes the engine as the one it runs plans on."""
    modules: tuple[str, ...] = ()
    """The modules a run needs (`sverify.testing.installed_engines`)."""
    credentials: Mapping[str, str] = MappingProxyType({})
    """The secrets `run` takes, by keyword, each with the name the caller's
    configuration looks it up by (`sverify.io.Secret`, #775). A run passes each
    as a `Secret` (the caller's own reference where
    `sverify.engines.run(credentials=)` gives one), so the runner reads the
    value through the configured resolver when it connects and no value passes
    through sverify."""
    issue_free: bool = False
    """`run` takes the keyword `issue_free`: True where the report found no
    runtime error in the plan, assumes none, and its preconditions were checked
    on the run's tables, so that no check the runner writes can fire. A writer may then
    take a form it writes only for such a plan: an as-of join with a
    tolerance as the engine's own join and a condition on the matched pair
    (ruling 424, amendment G)."""
    run_tables: Callable[..., Any] | None = None
    """`run_tables(plan_json, tables, *, guard_free=False, finite=True, rows=…)`
    runs a plan over Arrow tables by name. `guard_free=True` leaves out the
    per-row checks a `guard_free` contract report discharged, keeping the
    assumed issues' checks (`Profile.guard_free_theorem`). `finite` is a
    `Finite`: True checks every overflow to ±∞, False none, and "aggregates"
    only a `SUM`'s or `AVG`'s. `rows` as `run`'s, passed on a guard-free run
    where the caller gives it. For `sverify.engines.run_sharded` and guard-free
    runs, both on the engine's own session: a run on a session of the caller's
    goes through `run`, with its checks."""
    fallbacks: Callable[[Mapping[str, Any], Mapping[str, Any]], Sequence[str]] | None = None
    """`fallbacks(plan, tables)`: the nodes of a plan (Lean's written form,
    parsed) the engine runs outside its chosen executor over these tables
    (Polars's in-memory nodes of a streaming plan). Each table comes as the
    engine reads it: the connection's `Native` table where `read_route` says
    `"native"`, else Arrow. A route records them; `streaming="require"` refuses
    a plan with any."""
    read_route: Callable[[Any, str, Any], tuple[str, str]] | None = None
    """`read_route(con, name, session)`: how `run` reads table `name` of the
    `Connection` on `session` (None: the engine's own), as a
    `sverify.routes.ReadRoute` and why: `("native", "Parquet files")`,
    `("arrow", "a filter the scan doesn't apply")`, `("refused", …)`. `run`
    reads each table so, and `Report.run` records it (`Route.read_routes`)."""
    session: Callable[[Any], bool] | None = None
    """`session(obj)`: whether `obj` is a session of the engine passed as
    `engine=` in place of its name (a Spark session)."""
    version: Callable[[], str | None] | None = None
    """The engine version this process runs, where it can tell."""
    run_version: Callable[[Any], str | None] | None = None
    """The engine's version on the connection a run uses: the caller's
    session it is given, or with None this package's own, which it opens.
    For an engine whose version only a connection tells (`version` is None
    before): a verified run or refresh reads it before anything runs
    (`sverify.routes.run_version`) and checks it against the profile (D70)."""
    read_settings: Callable[[Sequence[str], Any], Mapping[str, Any]] | None = None
    """`read_settings(names, session)`: the values of the named settings in
    `session`, or with None in the engine's own session, the one the next run
    uses. It answers every name and opens that session if it must; a runner
    that starts its own session with fixed values reports those. A verified run
    treats a setting without a value as one that differs from the profile's, and
    refuses where the plan relies on it. Only an engine whose profile assumes no
    settings leaves the hook out."""
    restore: Callable[[Setting], str] | None = None
    """`restore(setting)`: how the user puts a setting back."""
    refuse_plan: Callable[[dict, Mapping[str, Any]], None] | None = None
    """`refuse_plan(plan, tables)`, for an engine without a `Dialect`: raise
    `ValueError` for a plan (Substrait JSON, parsed) this runner cannot run,
    without running it, as `Dialect.refuse_plan` does for a SQL writer (#4359).
    `tables` holds an empty Arrow table of the declared types for each table the
    plan reads. A plan the runner cannot read is not refused here. Only the
    route asks it, so it must refuse only what the runner's own translation
    refuses at the run: a path without a route (`sverify.engines.run`, a sharded
    run) then loses no refusal. A refusal the runner does not raise has no
    place here."""
    refuse_declared_types: Callable[[Any, Any], None] | None = None
    """`refuse_declared_types(backend, table_op)` refuses an Ibis base table of
    the engine's backend by the types the engine declares for its columns (those
    of `table_op.schema`, which may leave some out), which
    Ibis may type as another kind (DuckDB's ENUM is `string` to Ibis), raising
    `ValueError` with the exit. Called once for each base table of an expression
    that `to_substrait` compiles, and for the columns of one that a SQL query of
    `verify` reads."""
    fired_check: Callable[[BaseException], str | None] | None = None
    """Whether an error is one of the engine's run-time checks firing (ruling
    258, `sverify._fired.fired_check`): the guard's message as the guard
    wrote it, without the value it fired on, or None. It is given one
    exception; the core follows `__cause__` and skips sverify's own errors. It
    recognises only its own engine's errors, by their type or by a pattern
    anchored at the start of their text, never by a search: another error may
    quote the SQL or the data that holds a guard's literal. None: no run-time
    check of this engine holds a node (ruling 408)."""


class Store[S](ABC):
    """Keeps an incremental pipeline's state on an engine (#1189): the part of
    a plugin that holds data (`EnginePlugin.store`). The plugin names the class;
    sverify makes an instance where a pipeline needs the engine's state
    (`sverify._store.store_for`), and a process shares one for the work that
    belongs to no engine.

    `S` is the engine's own handle on a weighted table (`Resident` for a table
    DuckDB holds, `sverify.engines.parts.PartsState` for Polars and Spark,
    each a `sverify.engines.Native`: sverify reads its `schema` and `to_arrow()`),
    or an Arrow table. The invariant: state stays a handle. The operations take
    and give back handles, so the state stays where the engine keeps it; only
    answers cross into concrete data (a count, whether a weight is negative, how
    many buckets were retired, a bounded set of violating keys), and the rows a
    sink writes at the end.

    A store implements `merge` and the nine operations that group rows or match
    whole rows. `sverify_duckdb.WeightedSQL` has the nine for Arrow tables, in
    DuckDB's SQL: a store names it before its base class."""

    keep = False
    """Whether merges leave their result where the engine holds it."""

    def reads(self, scan: Any, engine: object) -> bool:
        """Whether `engine` (a name, or a session the plugin recognises) reads
        `scan`, a table format's version as its files, itself, so that a
        pipeline holds such a source as those files and keeps no copy of it
        (#2907). Default: no."""
        return False

    @classmethod
    def limits(cls, budget: str) -> str | None:
        """What the engine makes of the memory limit `budget`
        (`SVERIFY_MEMORY_LIMIT`, such as `4GB`): None where it applies it, else
        a note saying why it does not, which `sverify refresh` prints once.
        Default: None."""
        return None

    @classmethod
    def refuse_plan(cls, plan: dict) -> None:
        """Raises `sverify.errors.UnsupportedError` for a plan that this engine
        can run and can't maintain: the engine may compute a row with other bits
        in a refresh of a few rows than in a run over all of them, and the
        refresh then can't take the stored row back. The message names the
        engine fact and the ways on.

        `plan` (Substrait JSON, parsed) is the one the view is maintained from, as
        sverify holds it, or the check of a precondition that sets rows
        aside. Sverify asks wherever a view's state is about to be kept on the
        engine, before the view writes anything: when the view is made if the
        engine is known then, else at its first refresh, also for a view that an
        earlier release stored.

        The answer depends on the plan alone, never on the installed engine's
        version, a session or data. A plan the engine can't run at all is
        `Runner.refuse_plan`'s or `EnginePlugin.refuses`'s to refuse. Default:
        no plan is refused."""
        return None

    def memory_limit_error(self, error: BaseException, stage: str) -> MemoryLimitError | None:
        """`error` as a `sverify.errors.MemoryLimitError` where it is this
        store's own engine running out of its memory limit, else None. `stage`
        is where it ran out, `"run"` or `"refresh"`. Default: None, and the
        engine's error is raised as it is."""
        return None

    def content_digest(self, table: pa.Table) -> str | None:
        """A digest of `table`'s schema, with its column names, and its rows,
        each as often as it occurs, in no order. A source whose cursors don't
        last is recognised by it after a restart, so equal digests of different
        contents would keep a wrong result: only a hash collision may give
        them. A NULL list differs from an empty one, and a NULL struct from
        one of NULLs. The same contents may give another digest under another version of
        the engine, and the source then reads as changed. None where the engine
        can't hash the table, and sverify computes a slower digest itself.
        Sverify asks only the store of the engine that reads its SQL, DuckDB's:
        a source belongs to no engine. Default: None."""
        return None

    def filter_rows(self, table: pa.Table, where: str) -> pa.Table | None:
        """The rows of `table` on which `where` is TRUE, in the table's schema:
        a Delta or Iceberg source's `where`. The text is DuckDB's SQL with
        DuckDB's meaning, and sverify asks only the store of the engine that
        reads that SQL, DuckDB's. A store that can't give that meaning returns
        None and never reads the text as its own SQL. Default: None."""
        return None

    def where_refusal(self, where: str) -> str | None:
        """Why a source's `where` is not a fact about the row alone, as the
        rest of a sentence ("reads now, the clock or the connection"), or None
        where `where` is. A source tests each row once, as it arrives, so a
        condition that reads the clock, a random value, a window, an aggregate
        or another query would lose rows under a proved node (#5740). The text
        is DuckDB's SQL with DuckDB's meaning, and sverify asks only the store
        of the engine that reads that SQL, DuckDB's. None only where the text is
        one expression, every part of which depends on the row alone; the answer
        depends on the text and the engine's built-in catalogue, never on a
        table, a session's own macros or data, and a `where` it accepts is one
        `filter_rows` answers. Default: a reason, since a store that doesn't
        read the text knows nothing about it."""
        return "is read by no installed engine, which cannot say it depends on the row alone"

    def in_place(self, state: object) -> bool:
        """Whether `apply` may change `state` in place: a table this store holds
        itself. Only `apply` changes such a table, so every read of it between
        two refreshes gives the same rows (`Report.run` relies on it). A refresh
        that would change the states of two engines' stores in place raises
        `RuntimeError`. Default: False."""
        return False

    def read(self, scan: Any) -> pa.Table:
        """The rows of `scan` (`sverify._scan.Scan`, a table format's version
        as its files) as an Arrow table in its schema: the reader of the portable semantics,
        which an engine's own scan of the files must equal (`Scan.to_arrow`).
        Default: none."""
        raise NotImplementedError(f"{type(self).__name__} reads no table format's files")

    def ibis(self) -> Any:
        """The Ibis backend a connection's own Ibis queries and the pipelines'
        state tables run on, holding the connection's tables
        (`sverify.engine.Connection`), as an object with the backend's `name`,
        the `backend`, made on first need, and `put(name, table, calendar)`
        and `drop(name)` for the tables. `calendar` holds, for each date or
        timestamp column of a table the engine reads where it is whose files
        don't show its values in range, the column and what its values are
        called (`"dates"`, `"timestamps"`). `put` checks that every value of
        those columns lies within 0001-01-01 to 9999-12-31 (D32) and raises
        where one does not; it is empty for an Arrow table, whose rows sverify
        checked (#4279). A connection's tables belong to no engine,
        so a connection asks the default engine's store (ruling 403,
        amendment F). Default: None, and an Ibis query over a connection's
        tables is refused."""
        return None

    def sink_writer(self) -> Any:
        """The engine's writer of a Delta or Iceberg sink's Parquet files from
        its state (#173), a private protocol of the core (`sverify.io._sink`,
        `_SinkWriter`). Default: None, and a sink writes the Arrow tables
        through delta-rs or pyiceberg."""
        return None

    def write_files(
        self, rows: S | pa.Table, schema: pa.Schema, directory: str
    ) -> list[str] | None:
        """The rows of the weighted state `rows`, each as many times as its
        weight, written by the engine as Parquet files in `directory`, which
        it creates and which must not exist: a sink's files (#3746, ruling
        449). The files take `schema`'s columns and types, NOT NULL where its
        fields are, and Iceberg's field ids where its fields' metadata has
        `PARQUET:field_id`. Returns the files written. Default: None, and a
        sink writes the Arrow tables through delta-rs or pyiceberg."""
        return None

    def footer_bounds(self, t: pa.DataType) -> bool:
        """Whether the footers of the files `write_files` writes bound the
        values of a column of type `t`, NaN left out and -0.0 below 0.0, as
        the engine's Parquet writer fact says: only then does a sink record
        a footer's bounds, which every reader that skips files trusts
        (ruling 449). -0.0 sits below 0.0 because Iceberg orders doubles so,
        and arrow-rs's kernels, through which delta-rs and DataFusion prune,
        do too. Default: False."""
        return False

    @abstractmethod
    def merge(
        self, plan: str, schema: pa.Schema, a: S | pa.Table, b: S | pa.Table, *, keep: bool
    ) -> S | pa.Table:
        """The weighted tables `a` and `b` added up by the merge `plan`
        (`sverify._state.Merger`: its tables are `MERGE_A` and `MERGE_B`), run
        on the store's engine: the result as the store's state with `keep`,
        else an Arrow table. Either operand may be an Arrow table instead of
        the store's state: a run's result before it is kept, or the empty
        table a first consolidation merges with (#4279). Raises
        `sverify.errors.UnsupportedError` where the engine refuses the plan:
        sverify then adds the tables up in Arrow, where the engine lets the
        rows into the driver."""

    def kept(self, table: pa.Table) -> S:
        """A weighted Arrow table as the store's state: the table itself, for
        a store that holds Arrow tables."""
        return table  # type: ignore[return-value]

    def refuse_uncompared(self, schema: pa.Schema) -> None:  # noqa: B027 - most hold every type
        """Raise `UnsupportedError`, naming the column, where the engine can't tell rows of
        `schema` apart by every column, as a source that keeps them all needs."""

    def copy(self, z: S) -> S:
        """A state with the rows of `z` that a later `apply` leaves alone:
        `z` itself, for a store whose states are never changed in place."""
        return z

    def apply(self, updates: list[tuple[S, pa.Table, pa.Table]]) -> None:
        """For each `(state, change, merged)`, all or none: replace the rows
        of `state` equal to a row of `change` by `merged`, in place. Only a
        store whose states are changed in place (`keep`) has it."""
        raise NotImplementedError(f"{type(self).__name__} changes no state in place")

    # The operations below do what an Arrow table needs (a change, the state
    # per group): `sverify._weighted`, in the Python process. A store
    # overrides them for the handles of its own engine and calls them for an
    # Arrow table.

    def weighted(self, rows: S, weight: int = 1) -> S:
        """`rows` (a batch the engine read) with the weight `weight` on
        every row."""
        from sverify._weighted import arrow_of, weighted

        return weighted(arrow_of(rows), weight)  # type: ignore[arg-type, return-value]

    def negated(self, z: S) -> S:
        """`z` with every weight negated."""
        from sverify._weighted import arrow_of, negated

        return negated(arrow_of(z))  # type: ignore[arg-type, return-value]

    def expanded(self, z: S) -> S:
        """Each row as many times as its weight."""
        from sverify._weighted import arrow_of, expanded

        return expanded(arrow_of(z))  # type: ignore[arg-type, return-value]

    def prune(self, rows: pa.Table, keep: frozenset[str]) -> pa.Table:
        """`rows` as the store holds a table that keeps only the columns `keep`
        (#1329, reduction 2): here, the others NULL, which Parquet stores at
        almost no cost. `WEIGHT` stays."""
        from sverify._weighted import masked

        return masked(rows, keep)

    def widen(self, rows: S, schema: pa.Schema) -> S:
        """`rows` (an expanded state of pruned rows, `prune`) with every column
        of `schema`, a column `prune` dropped as NULL: here, `rows` as they are.
        `schema` says that such a column may be NULL."""
        return rows

    def has_negative(self, z: S) -> bool:
        """Does a row of `z` have a negative weight?"""
        from sverify._weighted import arrow_of, has_negative

        return has_negative(arrow_of(z))  # type: ignore[arg-type]

    def retire(self, view, column: str, cutoff: object) -> int:
        """Drop the rows of `view.state` whose bucket `column` starts at or
        before `cutoff` (`sverify._retention`); returns how many buckets."""
        from sverify._weighted import after, arrow_of, buckets, through

        state = arrow_of(view.state)
        gone = buckets(through(state, column, cutoff), column)
        view.state = after(state, column, cutoff)
        return gone

    def with_keys(self, z: S, columns: Sequence[str], keys: S) -> S:
        """The rows of `z` whose `columns` equal a row of `keys` (the same
        number of columns, in order), NULLs equal."""
        from sverify._weighted import arrow_of, by_keys

        return by_keys(arrow_of(z), columns, arrow_of(keys))  # type: ignore[arg-type, return-value]

    def without_keys(self, z: S, columns: Sequence[str], keys: S) -> S:
        """The rows of `z` whose `columns` equal no row of `keys`: the rows
        `with_keys` leaves out."""
        from sverify._weighted import arrow_of, by_keys

        return by_keys(arrow_of(z), columns, arrow_of(keys), keep=False)  # type: ignore[arg-type, return-value]

    # The operations below group rows or match whole rows (ruling 403,
    # amendment C, C-2): the engine's, with no default here, so the model's
    # equality for grouping is written once per engine and not a second time
    # in pyarrow. Each takes Arrow tables, and where noted a handle of the
    # engine's (a `Scan` DuckDB reads), and gives Arrow.
    # `sverify_duckdb.weighted.WeightedSQL` is DuckDB's.

    @abstractmethod
    def consolidated(self, *parts: pa.Table) -> pa.Table:
        """The weighted tables added up: the weights of equal rows summed,
        rows of weight 0 left out."""

    @abstractmethod
    def matching(self, z: Any, rows: pa.Table) -> pa.Table:
        """The rows of the weighted table `z` (or handle) equal to some row
        of `rows`, with their weights."""

    @abstractmethod
    def split_matching(self, table: pa.Table, rows: pa.Table) -> tuple[pa.Table, pa.Table]:
        """The rows of `table` equal to some row of `rows`, and the others."""

    @abstractmethod
    def missing(self, table: Any, change: pa.Table) -> pa.Table:
        """The rows the weighted table `change` deletes more copies of than
        `table` (or handle) holds, each weighted by the copies it lacks."""

    @abstractmethod
    def weights_in(self, z: Any, rows: pa.Table) -> pa.Array:
        """The weight in `z` (or handle) of each row of `rows`, 0 where `z`
        lacks it."""

    @abstractmethod
    def duplicate_keys(self, table: Any, cols: Sequence[str], among: pa.Table | None = None) -> int:
        """How many copies beyond the first the keys `cols` of `table` (or
        handle) have, over all keys or only those of `among`; NULLs equal."""

    @abstractmethod
    def duplicate_key_rows(
        self, table: Any, cols: Sequence[str], among: pa.Table | None, limit: int
    ) -> pa.Table:
        """Up to `limit` rows of `table` (or, with `among`, of `among`) whose
        key `cols` occurs more than once in `table`; NULLs equal."""

    @abstractmethod
    def key_counts(self, z: pa.Table, cols: Sequence[str]) -> list[int]:
        """For each row of the weighted table `z`, the copies over all rows
        with its key `cols`; NULLs equal."""

    @abstractmethod
    def key_indices(self, z: pa.Table, cols: Sequence[str], keys: pa.Table) -> pa.Array:
        """The positions of the rows of `z` whose `cols` equal a row of
        `keys`, NULLs equal, in `z`'s order."""

    def row_count(self, table: Any) -> int:
        """How many rows `table` has: an Arrow table's here, an engine
        handle's in the store that reads it."""
        import pyarrow as pa

        if isinstance(table, pa.Table):
            return table.num_rows
        raise NotImplementedError(f"{type(self).__name__} counts no rows of {type(table).__name__}")


@dataclass(frozen=True, kw_only=True)
class EnginePlugin:
    """An engine, as sverify needs it: the parts it brings, each optional
    (`sverify.engines`). This is the plugin interface; sverify's own engines
    use it as a package from outside does. A package registers its plugin
    under the entry-point group `sverify.engines`, and
    `docs/build-an-engine-plugin.md` builds one. A record needs only
    `engine`, but sverify skips one without `built_for`.

    An engine has one plugin. An installed package's plugin replaces the one
    in sverify's own metadata, Substrait's, whole. DuckDB, Polars, Spark and
    Snowflake come from packages like any other. Where two installed packages
    register one engine, or its plugin does not load, sverify warns
    (`EnginePluginWarning`) when it reads its plugins, and any use of the
    engine's name raises `PluginConflictError`. The portable semantics and the
    other engines keep working."""

    engine: str
    """The engine's name, the profile's in the checker's tables, in lower case."""
    title: str = ""
    """The engine's name as prose writes it (`"DuckDB"`); empty: `engine`."""
    profile: Profile | None = None
    """What says how a proof reaches the engine. The manifest it names decides
    (`Profile.manifest`):

    - With a `table`, `verify(semantics=engine)` checks under the engine's profile,
      and a verified plan has a route to the engine with its class.
    - Without one, the manifest states which functions the engine runs, and the
      engine is no semantics. A plan verified under the portable semantics has a
      route there with the class `exact` and the evidence `tested`, since sverify
      has no profile of the engine. It is refused where a postcondition holds a
      double the plan computes, or the plan's rows depend on one, since nothing
      bounds the engine's doubles.

    None, or a profile that names no manifest: no route. The engine reads SQL,
    writes it, and runs plans with `run(..., unverified=True)`."""
    dialect: Callable[[], Any] | None = None
    """Makes the `sverify.engines.Dialect` that `Node.to_sql` and
    `Report.to_sql` write for the engine, on first use, with the engine's name:
    an engine that writes another's SQL gives
    `dataclasses.replace(dialect, name=...)`. The dialect also
    says whether the engine keeps a result's row order (`Dialect.rows`),
    which context functions it writes natively (`Dialect.context_native`),
    and which plans its writer refuses (`Dialect.refuse_plan`), where a
    route to the engine is refused too. None: `to_sql` refuses the
    engine's name."""
    sql: SQLFrontEnd | None = None
    """The SQL the engine's package reads (`sverify.sql`, `sverify check
    query.sql`). The semantics of the dialect is the engine's own (`engine`),
    accepted only where this plugin brings a profile; the front-end offers or
    refuses any other. None: no SQL front-end."""
    runner: Runner | None = None
    """Runs plans on the engine. None: the engine runs no plan."""
    store: type[Store] | None = None
    """Keeps an incremental pipeline's state on the engine. None: the engine
    keeps none, and a node refreshed on it is an error. A plugin with a store
    names a runner too. `sverify.testing.assert_store` and `assert_refresh` test
    a store."""
    refuses: (
        Mapping[str, tuple[str, str]] | Mapping[str | tuple[str, FrameKind], tuple[str, str]]
    ) = field(default_factory=dict)
    """The functions it refuses with a reason of their own: by plan name, the
    reason and what tracks it (an issue or an upstream bug), `""` where the
    engine refuses the function for good.

    A pair of the name and a window frame, as `("nth_value", "RANGE offset")`,
    refuses the function over that frame alone: `"ROWS"` or `"RANGE"` stands for
    every frame of the unit, and with ` offset` for one with a bound of n
    `PRECEDING` or `FOLLOWING`.

    A window without a frame has one too, over the whole partition where there is
    no `ORDER BY`: `"RANGE"` from SQL, `"ROWS"` from Ibis. The ranking functions,
    `lag` and `lead` read no frame, so a pair with one is an error."""
    built_for: int | None = None
    """The plugin interface revision the plugin is built for: `PLUGIN_API` of
    the sverify it was written against, as a number in its source. sverify
    loads it where `PLUGIN_API_OLDEST <= built_for <= PLUGIN_API`, and skips it
    otherwise, or where it is missing, with a warning that names the plugin,
    its revision and the range."""


class EnginePluginWarning(SverifyWarning):
    """An entry point of `sverify.engines` did not load."""


#: The names no plugin registers: the portable semantics, and its name
#: before 1.0, which `verify` reads without any plugin (#4277).
_RESERVED = frozenset({"portable", "reference"})


def _reserved(name: str) -> bool:
    """Whether `name` is the portable semantics' own, warning that a record
    of it is skipped."""
    if name.lower() not in _RESERVED:
        return False
    warnings.warn(
        f"{GROUP} entry point {name!r} is the portable semantics, which no plugin "
        "registers: skipped",
        EnginePluginWarning,
        stacklevel=3,
    )
    return True


_type_hints = functools.cache(get_type_hints)


def _fits(x: Any, hint: Any) -> bool:
    """Whether `x` is what the annotation `hint` of a record's field takes, as
    far as sverify can tell without a call: a function of any signature, and a
    list where it says a tuple."""
    origin, args = get_origin(hint) or hint, get_args(hint)
    if origin in (Union, UnionType):
        return any(_fits(x, a) for a in args)
    if origin is Any:
        return True
    if origin is Literal:  # which names it takes is checked at first use (`_unknown_name`)
        return isinstance(x, str)
    if origin is Callable:
        return callable(x)
    if origin is type:
        return isinstance(x, type) and issubclass(x, args[0])
    if origin is Mapping:
        return isinstance(x, Mapping) and all(
            _fits(k, args[0]) and _fits(v, args[1]) for k, v in x.items()
        )
    if origin is tuple:
        if not isinstance(x, (tuple, list)):
            return False
        each = args[:1] * len(x) if args[-1] is ... else args
        return len(x) == len(each) and all(map(_fits, x, each))
    return isinstance(x, origin) and not (origin is int and isinstance(x, bool))


def _mistyped(record: Any, at: str = "") -> str | None:
    """The first field of `record`, or of a part of it, that isn't what its
    annotation says, as a refusal says it, or None (#6838). Of a plugin's subclass,
    the fields that sverify's own class declares: it reads no other."""
    own = next((c for c in type(record).__mro__ if c.__module__ == __name__), None)
    if own is None:
        return None
    for f in fields(own):
        x = getattr(record, f.name)
        if not _fits(x, _type_hints(own)[f.name]):
            return f"states {at}{f.name} as {type(x).__name__}, not {f.type}"
        if is_dataclass(x) and not isinstance(x, type) and (why := _mistyped(x, f"{f.name}.")):
            return why
    return None


def _invalid(plugin: EnginePlugin) -> str | None:
    """Why `plugin` is a record sverify cannot use, or None."""
    lo, hi = PLUGIN_API_OLDEST, PLUGIN_API
    takes = f"this sverify takes plugin interface {lo}" + (f" to {hi}" if hi != lo else "")
    n = plugin.built_for
    if n is None:
        return f"states no built_for; {takes}"
    if not _fits(n, int):
        return f"states built_for as {type(n).__name__}, not a whole number; {takes}"
    if n > hi:
        return f"is built for plugin interface {n}, newer than this sverify: {takes}"
    if n < lo:
        return f"is built for plugin interface {n}, older than this sverify takes: {takes}"
    if why := _mistyped(plugin):
        return why
    # `find` and a connection look a name up in lower case.
    if plugin.engine != plugin.engine.lower():
        return f"names the engine {plugin.engine!r}; an engine's name is lower case"
    if plugin.store is not None and inspect.isabstract(plugin.store):
        left = ", ".join(sorted(plugin.store.__abstractmethods__))
        return f"has a store that leaves out {left}; an engine that keeps no state names no store"
    if plugin.store is not None and plugin.runner is None:
        return "has a store and no runner, and only an engine that runs plans keeps state"
    if plugin.profile is not None and None not in (plugin.profile.checker, plugin.profile.manifest):
        return "names a checker and a manifest: a checker built over its profile reads no manifest"
    return None


def _unknown_name(plugin: EnginePlugin) -> str | None:
    """The first name `plugin` states that sverify does not know, as a
    refusal says it, or None (#5002): a misspelt name would otherwise never
    match. Functions are checked against the model's and Substrait's
    (`black_box.standard_names`) and the black boxes; a SQL dialect named other
    than the engine, an alias, against SQLGlot's. The names its profile states
    are checked where they are read (`_checker.engine_entry`).
    Whether the checker has a profile of the engine is checked where a plan
    is verified under it."""
    import sqlglot

    from sverify import black_box

    known = black_box.standard_names() | black_box.NAMES
    names = {k[0] if isinstance(k, tuple) else k for k in plugin.refuses}
    if unknown := sorted(names - known):
        return f"lists refuses {', '.join(map(repr, unknown))}, which sverify has no function of"
    for key in plugin.refuses:
        if isinstance(key, tuple) and (len(key) != 2 or key[1] not in get_args(FrameKind)):
            kinds = ", ".join(map(repr, get_args(FrameKind)))
            return f"lists refuses {key!r}, whose frame is none of {kinds}"
        if isinstance(key, tuple) and key[0] in FRAMELESS:
            return f"lists refuses {key!r}, but {key[0]} reads no frame"
    if plugin.sql is not None and plugin.sql.read != plugin.engine:
        # A dialect of another name is an alias, as Fabric reads `tsql`.
        try:
            sqlglot.Dialect.get_or_raise(plugin.sql.read)
        except ValueError:
            return (
                f"reads the SQL dialect {plugin.sql.read!r}, neither its engine's name "
                "nor a dialect SQLGlot knows"
            )
    return None


def _misnamed(name: str, engine: str) -> str | None:
    """Why an entry point `name` may not register `engine`, or None: the
    entry point's name is its engine's (#5002)."""
    if name.lower() == engine:
        return None
    return f"registers the engine {engine!r}; an entry point's name is its engine's"


class _InCode:
    """A record registered in code (`installed`), read as an entry point is."""

    def __init__(self, plugin: EnginePlugin) -> None:
        # A name of another type is refused with the record (`_mistyped`).
        self.name, self._plugin = str(plugin.engine), plugin

    def load(self) -> EnginePlugin:
        return self._plugin


#: The records `installed` registers, innermost last.
_IN_CODE: list[_InCode] = []


@contextlib.contextmanager
def installed(*records: EnginePlugin) -> Iterator[None]:
    """Register `records` as installed engines until the block ends, as an
    installed package's entry points register them: a notebook trying a
    plugin, or a plugin's own tests.

    Inside the block the records count as installed: they are checked and
    may conflict as an installed package's are, so a record can't stand in
    for DuckDB where `sverify-duckdb` is installed. The engine lists are refreshed, so
    `sverify.engines.ENGINES` and `sverify.sql.DIALECTS` name a record's
    engine while the block runs.

        with engines.installed(PLUGIN):
            sv.connect("toysql")
    """
    added = [_InCode(r) for r in records]
    try:
        _IN_CODE.extend(added)
        _changed()  # raises where a warning is an error
        yield
    finally:
        _IN_CODE[:] = [a for a in _IN_CODE if a not in added]
        _changed()


#: What derives from the registry and is read again when it changes: the
#: engine lists of `sverify._engines` register their refresh here, so this
#: module imports none of them.
_ON_CHANGE: list[Callable[[], None]] = []


def reads_no_settings(names: Sequence[str]) -> str:
    """Why an engine is refused whose profile assumes the settings `names` and whose
    runner reads none (ruling 687, R4)."""
    return (
        f"its profile's facts hold under settings ({', '.join(names)}), and its runner has no "
        "`Runner.read_settings` to read them with"
    )


#: Why an engine's manifest can't be used, or None: `sverify._checker` sets it,
#: which asks the checker and imports this module.
_MANIFEST_REFUSED: list[Callable[[str, str | Path], str | None]] = []


def _changed() -> None:
    """Read the registry again, and what is derived from it."""
    plugins.cache_clear()
    for refresh in _ON_CHANGE:
        refresh()
    plugins()  # a record it can't use is reported here, where it is registered


def _builtin(ep: Any) -> bool:
    return getattr(ep, "value", "").startswith("sverify._builtin.")


def _dist(ep: Any) -> str:
    if isinstance(ep, _InCode):
        return f"the record of {ep.name!r} registered in code"
    dist = getattr(ep, "dist", None)
    return dist.name if dist is not None else f"the entry point {ep.name!r}"


class _Registry(dict[str, EnginePlugin]):
    """The installed engines, by name, and the names no record may stand for
    (ruling 403, amendment B): an engine two installed records claim, or whose
    record did not load. Looking one up raises `PluginConflictError` with the
    reason; every other engine, and the portable semantics, work as before.

    `fronts` are the SQL front-ends by the dialect they read, and
    `blocked_dialects` the dialects two engines claim, refused the same way.
    `packages` names the package (`name==version`) that registered each
    engine from outside sverify. `at` stands for this registry in a memo's key
    (`sverify._checker.installed_at`): another set of records has another.

    It is read-only: what is derived from it (the front-ends, the engine
    lists) is derived once."""

    def _read_only(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise TypeError(
            "the plugin registry is read-only: a package registers an engine "
            f"under the entry-point group {GROUP!r}"
        )

    __setitem__ = __delitem__ = __ior__ = _read_only  # type: ignore[assignment]
    clear = pop = popitem = setdefault = update = _read_only  # type: ignore[assignment]

    def __init__(
        self,
        found: dict[str, EnginePlugin],
        blocked: dict[str, str],
        failed: set[str],
        packages: dict[str, str],
    ) -> None:
        super().__init__(sorted(found.items()))
        self.blocked, self.failed, self.packages = blocked, failed, packages
        self.checked: set[str] = set()
        self.at = object()
        self.fronts: dict[str, tuple[EnginePlugin, SQLFrontEnd]] = {}
        self.blocked_dialects: dict[str, str] = {}
        for e, p in self.items():
            if p.sql is None:
                continue
            if (other := self.fronts.get(p.sql.read)) is not None:
                msg = (
                    f"the engines {other[0].engine!r} and {e!r} both read the SQL dialect "
                    f"{p.sql.read!r}; a dialect has one front-end, so uninstall one of them, "
                    "or don't register it if its record is in code"
                )
                warnings.warn(msg, EnginePluginWarning, stacklevel=3)
                self.blocked_dialects[p.sql.read] = msg
            self.fronts[p.sql.read] = (p, p.sql)
        for d in self.blocked_dialects:
            del self.fronts[d]

    def _refuse(self, engine: str) -> None:
        if engine not in self.checked and dict.__contains__(self, engine):
            # The first use of an engine checks the names its record states (#5002).
            if reason := _unknown_name(dict.__getitem__(self, engine)):
                self.blocked[engine] = f"the record of the engine {engine!r} {reason}"
            self.checked.add(engine)  # not where the check itself raised (#6839)
        if engine not in self.blocked:
            self._refuse_manifest(engine)
            return
        # A record that did not load because its engine is missing names the extra.
        if engine in self.failed and (missing := not_installed(engine)) is not None:
            raise type(missing)(f"{missing} ({self.blocked[engine]})")
        raise PluginConflictError(self.blocked[engine])

    def _refuse_manifest(self, engine: str) -> None:
        """At every use, and not only the first: an engine is usable once the
        checker in use has taken its manifest, which a changed file or a first
        try without a checker leaves open."""
        plugin = super().get(engine)
        if plugin is None or (path := _manifest(plugin)) is None:
            return
        for refused in _MANIFEST_REFUSED:
            if reason := refused(engine, path):
                package = self.packages.get(engine, "registered in code")
                raise PluginConflictError(
                    f"the manifest of the engine {engine!r} ({package}) is refused: {reason}; "
                    "install a release of its package made for this sverify, or use another engine"
                )

    def __getitem__(self, engine: str) -> EnginePlugin:
        self._refuse(engine)
        return super().__getitem__(engine)

    def get(self, engine: str, default: Any = None) -> Any:  # type: ignore[override]
        self._refuse(engine)
        return super().get(engine, default)


@functools.cache
def _old_group() -> dict[str, str]:
    """The packages that register an engine only under the group sverify no
    longer reads, by the engine's name: read from the metadata, nothing is
    loaded. A package under both groups, for a release that also works with
    0.12, is not among them. Warns once per process, at the registry's first
    use."""
    new = {ep.name.lower() for ep in entry_points(group=GROUP)}
    old = entry_points(group=_OLD_GROUP)
    found = {ep.name.lower(): _dist(ep) for ep in old if ep.name.lower() not in new}
    for name, dist in found.items():
        warnings.warn(f"{_moved(name, dist)}; it is skipped", EnginePluginWarning, stacklevel=3)
    return found


def _moved(name: str, dist: str) -> str:
    return (
        f"{dist} registers the engine {name!r} under the entry-point group "
        f"{_OLD_GROUP!r}, which sverify no longer reads: install a release of it that "
        f"registers under {GROUP!r}"
    )


@functools.cache
def plugins() -> dict[str, EnginePlugin]:
    """The installed engines, by name, sverify's own among them. An entry
    point that loads no `EnginePlugin` warns and is skipped, and so does a
    record with a field of another type than its annotation says, whose engine
    name is not lower case or not the entry point's, or whose store leaves an
    operation out. The first use of an engine checks the
    names its record states, and one sverify does not know raises
    `sverify.errors.PluginConflictError` wherever the engine is used
    (#5002). A use by name checks (`plugins()[e]`, `.get`);
    iterating the mapping does not, so a lookup by name comes before a
    record is trusted. The mapping is read-only. An installed
    package's record replaces the one in sverify's metadata, Substrait's. An engine
    two installed records claim, or whose record does not load, warns here
    and raises `sverify.errors.PluginConflictError` wherever its name is
    used: neither record is registered (ruling 403, amendment B). So does a
    SQL dialect two engines read, wherever it is read."""
    found: dict[str, EnginePlugin] = {}
    source: dict[str, Any] = {}
    blocked: dict[str, str] = {}
    failed: set[str] = set()
    _old_group()
    eps = list(entry_points(group=GROUP))
    if not any(_builtin(ep) for ep in eps):
        warnings.warn(MISSING_BUILTINS, EnginePluginWarning, stacklevel=2)
    seen: set[tuple[str, str]] = set()
    # Built-ins first, and the records registered in code last.
    for ep in [*sorted(eps, key=lambda ep: not _builtin(ep)), *_IN_CODE]:
        value = getattr(ep, "value", None)
        # By name too: a misnamed one must not hide the right one beside it (#6840).
        if value is not None and (ep.name.lower(), value) in seen:
            continue  # one module:attribute, as an editable install beside a wheel
        if _reserved(ep.name):
            continue  # not loaded either: a failed load would block the name
        if value is not None:
            seen.add((ep.name.lower(), value))
        try:
            plugin = ep.load()
        except (Exception, SystemExit) as err:  # a broken plugin must not break sverify
            why = repr(err) if isinstance(err, SystemExit) else err
            msg = f"{GROUP} entry point {ep.name!r} ({_dist(ep)}) did not load: {why}"
            warnings.warn(msg, EnginePluginWarning, stacklevel=2)
            blocked.setdefault(ep.name.lower(), msg)
            failed.add(ep.name.lower())
            continue
        if not isinstance(plugin, EnginePlugin):
            warnings.warn(
                f"{GROUP} entry point {ep.name!r} is no EnginePlugin",
                EnginePluginWarning,
                stacklevel=2,
            )
            continue
        e = plugin.engine
        if isinstance(e, str) and _reserved(e):
            continue
        try:
            reason = _invalid(plugin) or _misnamed(ep.name, e)
        except Exception as err:  # a record whose own code raises must not break sverify
            reason = f"can't be checked: {err!r}"
        if reason:
            warnings.warn(
                f"{GROUP} entry point {ep.name!r} ({_dist(ep)}) {reason}: skipped",
                EnginePluginWarning,
                stacklevel=2,
            )
            continue
        if e in found and not _builtin(source[e]):
            # A record in code comes last, and can't be uninstalled (#6855).
            fix = "uninstall one of them"
            if isinstance(source[e], _InCode):
                fix = "register one of them"
            elif isinstance(ep, _InCode):
                fix = (
                    f"uninstall {_dist(source[e])}, or register the one in code under another name"
                )
            msg = (
                f"{_dist(source[e])} and {_dist(ep)} both register the engine {e!r}; "
                f"an engine has one record, so {fix}"
            )
            warnings.warn(msg, EnginePluginWarning, stacklevel=2)
            blocked[e] = msg
            continue
        found[e], source[e] = plugin, ep
    for e in blocked:
        found.pop(e, None)
    packages = {
        e: f"{dist.name}=={dist.version}"
        for e, ep in source.items()
        if e in found
        and (dist := getattr(ep, "dist", None)) is not None
        and dist.name.lower().replace("_", "-") != "sverify"
    }
    return _Registry(found, blocked, failed, packages)


def _registry() -> _Registry:
    """`plugins()` with its front-ends and packages. A plain mapping in its
    place (a test's stand-in) is read as a registry with no conflicts."""
    found = plugins()
    if isinstance(found, _Registry):
        return found
    return _Registry(dict(found), {}, set(), {})


@functools.cache
def _engine_extras() -> dict[str, str]:
    """The extras of sverify named for the engine package they install, with
    that package's module (`polars`: `sverify-polars`, so `sverify_polars`),
    read from sverify's own metadata."""
    import re
    from importlib.metadata import PackageNotFoundError, requires

    try:
        reqs = requires("sverify") or []
    except PackageNotFoundError:
        return {}
    found = (re.match(r"sverify-([\w-]+).*extra *== *['\"]([\w-]+)['\"]", r) for r in reqs)
    return {m.group(2): f"sverify_{m.group(1)}" for m in found if m and m.group(1) == m.group(2)}


def facts_of(engine: str) -> str:
    """Where the facts of `engine`'s profile are, for a message: this repository holds
    those of sverify's own engines, and a package from outside keeps its own (#6855)."""
    if engine in _engine_extras():
        return f"engines/{engine}/facts"
    package = getattr(plugins(), "packages", {}).get(engine)
    return f"the facts of {package}" if package else "its package's facts"


def not_installed(name: object) -> EngineMissingError | None:
    """The error for a name of an engine sverify installs as an extra, where
    the engine's package or a module it runs on is missing: it names the
    extra. An engine registered only under the old group is missing too, and
    the error says so. None for any other name."""
    from importlib.util import find_spec

    if not isinstance(name, str):
        return None
    old = _old_group().get(name.lower())
    if old is not None and dict.get(plugins(), name.lower()) is None:
        return EngineMissingError(_moved(name.lower(), old))
    if (module := _engine_extras().get(name.lower())) is None:
        return None
    p = dict.get(plugins(), name.lower())  # a record that did not load is None here
    # A package that is installed but registers no plugin is a broken
    # install (`MISSING_BUILTINS`), which no extra fixes.
    own = p.runner.modules if p is not None and p.runner else ()
    modules = (*(own or (name.lower(),)), module) if p is not None else (module,)

    def found(module: str) -> bool:
        try:
            return find_spec(module) is not None
        except ModuleNotFoundError:  # the parent of a dotted name is missing
            return False

    if all(map(found, modules)):
        return None
    return EngineMissingError(
        f"engine {name!r} is not installed: pip install 'sverify[{name.lower()}]'"
    )


def sql_front_ends() -> dict[str, tuple[EnginePlugin, SQLFrontEnd]]:
    """The installed SQL front-ends by dialect name (`SQLFrontEnd.read`). A
    dialect two engines read is left out (`sql_front_end` refuses it)."""
    return dict(_registry().fronts)


def sql_front_end(dialect: str) -> tuple[EnginePlugin, SQLFrontEnd]:
    """The plugin and front-end of `dialect`.

    Raises:
        EngineMissingError: `dialect` is an engine's whose extra is not installed.
        ValueError: No installed package reads it; the message lists those that do.
        PluginConflictError: Two installed engines read it, or two records
            claim the engine of that name.
    """
    registry = _registry()
    registry.get(dialect)  # an engine two records claim raises here
    if dialect in registry.blocked_dialects:
        raise PluginConflictError(registry.blocked_dialects[dialect])
    found = registry.fronts
    if dialect in found:
        registry.get(found[dialect][0].engine)  # a dialect may have another name (#6841)
    else:
        names = ", ".join(repr(n) for n in sorted(found)) or "none installed"
        raise not_installed(dialect) or ValueError(f"dialect must be {names}, not {dialect!r}")
    return found[dialect]


def plain_tables(tables: Mapping[str, ir.Table]) -> dict[str, ir.Table]:
    """`tables` of `_dialect_tables` without the marks of an `ENUM`'s text."""
    import ibis

    from sverify._enums import plain_schema

    return {n: ibis.table(plain_schema(t.schema()), name=n) for n, t in tables.items()}


def dialect_tables(dialect: str, schemas: Mapping[str, Any]) -> dict[str, ir.Table]:
    """The input tables of a query in `dialect`, unbound, by name. Each value
    of `schemas` is an Ibis schema or table, or a mapping of column names to
    types, with a type name read as the dialect names it: `"TIMESTAMP"` has no
    zone in DuckDB's SQL and is an instant in Spark's. A name may end in `NOT
    NULL`. `sverify.verify(dialect=)`, `sverify check --schema`, the
    OpenLineage reader and sverify-dbt read type names this way (#4943).

    Raises:
        ValueError: The dialect does not name a type, or no installed
            package reads the dialect.
    """
    return plain_tables(_dialect_tables(dialect, schemas))


def _dialect_tables(
    dialect: str, schemas: Mapping[str, Any], unnamed: Callable[[str, str], Any] | None = None
) -> dict[str, ir.Table]:
    """`dialect_tables` with the text of an `ENUM` marked (`sverify._enums`), also
    of a table whose engine declares one. `unnamed(column, name)` reads a type name
    the dialect does not have; without it, that is refused."""
    import ibis
    import ibis.expr.types as ir

    types = sql_front_end(dialect)[1].types

    def read(column: str, t: Any) -> Any:
        if types is None or not isinstance(t, str):  # a front-end that brings no mapper
            return _column_type(column, t)
        if (dtype := dialect_type(t, types)) is not None:
            return dtype
        if unnamed is None:
            raise ValueError(f"column {column!r} has type {t!r}, which {dialect} does not name")
        return unnamed(column, t)

    out = {}
    for name, s in schemas.items():
        if isinstance(s, Mapping) and not isinstance(s, ibis.Schema):
            s = ibis.schema({c: read(c, t) for c, t in s.items()})
        out[name] = ibis.table(
            _engine_schema(s) if isinstance(s, ir.Table) else input_schema(s), name=name
        )
    return out


def _engine_schema(table: ir.Table) -> ibis.Schema:
    """The schema of an Ibis table with the text and the times marked that its engine
    declares as another type (`refuse_declared_types`), as Ibis does not say."""
    import ibis
    import ibis.expr.operations as ops

    from sverify._enums import marked, with_offsets

    schema, op = table.schema(), table.op()

    def hidden(base: Any, columns: Mapping[str, Any]) -> bool:
        try:
            check_declared_types(base.copy(schema=ibis.schema(columns)).to_expr())
        except ValueError:
            return True
        return False

    out = dict(schema.items())
    for mark in (marked, with_offsets):
        suspects = {c: t for c, t in out.items() if mark(t) != t}
        if isinstance(op, ops.DatabaseTable):
            found = [c for c, t in suspects.items() if hidden(op, {c: schema[c]})]
        else:  # of a query's columns, any may be the one
            bases: Any = op.find(ops.DatabaseTable) if suspects else []
            read = [(b, {c: t for c, t in b.schema.items() if mark(t) != t}) for b in bases]
            found = list(suspects) if any(cs and hidden(b, cs) for b, cs in read) else []
        out.update({c: mark(out[c]) for c in found})
    return ibis.schema(out)


def input_schema(s: Any) -> ibis.Schema:
    """An input of `verify(tables=...)` as an Ibis schema: an Ibis table or
    schema, or a mapping of column names to types, each an Ibis type or a
    type name: Ibis's names first, then DuckDB's (`"HUGEINT"`), as `CREATE
    TABLE` and `DESCRIBE` write them. A SQL query's type names are its
    dialect's (`dialect_tables`)."""
    import ibis
    import ibis.expr.types as ir

    from sverify._enums import plain_schema

    if isinstance(s, ir.Table):
        return s.schema()
    if isinstance(s, ibis.Schema) or not isinstance(s, Mapping):
        return ibis.schema(s)
    return plain_schema(ibis.schema({c: _column_type(c, t) for c, t in s.items()}))


def _column_type(col: str, t: Any, dialect: str | None = None) -> Any:
    """`t` as an Ibis type: Ibis's names, then DuckDB's. With a `dialect`,
    whose own names `dialect_tables` has tried: the dialect's after Ibis's
    `!`, then Ibis's."""
    import ibis

    if not isinstance(t, str):
        return t
    title, types = "DuckDB", None
    if dialect is not None:
        plugin, front = sql_front_end(dialect)
        title, types = plugin.title or dialect, front.types
        if t.strip().startswith("!") and (named := dialect_type(t.strip()[1:], types)) is not None:
            return named.copy(nullable=False)
    try:
        return ibis.dtype(t)
    except Exception:  # noqa: BLE001 - Ibis raises several kinds
        pass
    from ibis.backends.sql.datatypes import DuckDBType

    dtype = dialect_type(t, DuckDBType) if dialect is None else None
    if dtype is None:
        raise ValueError(
            f"tables: column {col!r} has type {t!r}, "
            f"which is neither an Ibis type nor one of {title}'s"
        )
    return dtype


@functools.cache
def declared_types(types: Any) -> Any:
    """Ibis's type mapper `types`, corrected where it reads a type's name as
    another type: an `ENUM` is marked text and a `TIMETZ` a time with an offset
    (`sverify._enums`), and `DECIMAL(5)` has scale 0 (IB-12)."""
    from sverify._enums import Enum, ZonedTime

    class Declared(types):
        @classmethod
        def _from_sqlglot_ENUM(cls, *values: Any, nullable: bool | None = None) -> Any:
            return Enum(nullable=nullable is not False)

        @classmethod
        def _from_sqlglot_TIMETZ(cls, *args: Any, nullable: bool | None = None) -> Any:
            return ZonedTime(nullable=nullable is not False)

        @classmethod
        def _from_sqlglot_DECIMAL(
            cls, precision: Any = None, scale: Any = None, nullable: bool | None = None
        ) -> Any:
            if precision is not None and scale is None:
                scale = precision.copy()
                scale.set("this", type(scale.this).number(0))
            return super()._from_sqlglot_DECIMAL(precision, scale, nullable=nullable)

    return Declared


def dialect_type(t: str, types: Any) -> dt.DataType | None:
    """The type name `t`, with an optional `NOT NULL` suffix, as the type
    mapper `types` reads it, or None where it names no type. An `ENUM` is marked
    text (`sverify._enums`)."""
    types = declared_types(types)
    m = re.fullmatch(r"(.*?)\s+NOT\s+NULL", t.strip(), re.IGNORECASE)
    try:
        dtype = types.from_string(m[1] if m else t.strip(), nullable=not m)
    except Exception:  # noqa: BLE001 - SQLGlot and Ibis raise several kinds
        return None
    return None if dtype.is_unknown() else dtype


def dialect_semantics(plugin: EnginePlugin) -> tuple[str, str]:
    """The semantics a dialect's text is read under: its engine's and the
    portable one (D73). Reading it under another engine's would read the
    query as that engine's dialect."""
    return (plugin.engine, "portable")


def lift_sql(dialect: str, query: str, schemas: Mapping[str, Any], semantics: str) -> Lifted:
    """`query`, in `dialect`, lifted by its front-end (`SQLFrontEnd.lift`)
    over the Ibis schemas `schemas` under the profile `semantics` names.

    Raises:
        ValueError: `semantics` is not one of the dialect's
            (`dialect_semantics`); the front-end is not called. Also as
            `sql_front_end`.
    """
    plugin, front = sql_front_end(dialect)
    if semantics not in (own := dialect_semantics(plugin)):
        raise ValueError(
            f"{dialect} SQL is read under semantics {' or '.join(map(repr, own))}, "
            f"not {semantics!r}"
        )
    return front.lift(query, schemas, semantics)


@functools.cache
def _distributions() -> dict[str, list[str]]:
    """The installed distributions by top-level package (a scan of all of them, once)."""
    return dict(packages_distributions())


@dataclass(frozen=True)
class Reading:
    """The SQL front-end that read a dialect's text (`Report.sql_front_ends`).
    The front-end decides what the SQL means, so a result names who read it
    (`docs/trusted-base.md`)."""

    dialect: str
    """The dialect's name, as `sverify.sql(dialect=)` takes it."""
    package: str
    """The distribution that provides the front-end."""
    version: str | None
    """That distribution's version; None where it is not installed as one."""
    assumes: str
    """The engine version and settings the reading assumes
    (`SQLFrontEnd.assumes`); empty where it states none."""

    def __str__(self) -> str:
        version = f" {self.version}" if self.version else ""
        assumes = f", reading {self.assumes}" if self.assumes else ""
        return f"{self.package}{version} ({self.dialect}){assumes}"


def read_by(dialect: str) -> Reading:
    """The front-end that reads `dialect`, as a report names it
    (`Raises` as `sql_front_end`)."""
    _, front = sql_front_end(dialect)
    module = getattr(front.lift, "__module__", "") or ""
    top = module.partition(".")[0]
    dist = next(iter(_distributions().get(top, [])), top)
    try:
        meta = distribution(dist).metadata
    except PackageNotFoundError:
        return Reading(dialect, dist, None, front.assumes)
    # The project's name as it publishes it (`sverify-duckdb`), not as the
    # installer spells its directory (`sverify_duckdb`).
    return Reading(dialect, meta["Name"], meta["Version"], front.assumes)


def find(engine: Any) -> EnginePlugin | None:
    """The installed engine `engine` names: by name (any case), or a session
    an engine recognises (`Runner.session`).

    Raises:
        PluginConflictError: Two engines recognise the session.
    """
    if isinstance(engine, str):
        return plugins().get(engine.lower())
    found = [
        p
        for p in plugins().values()
        if p.runner is not None and p.runner.session and p.runner.session(engine)
    ]
    if len(found) > 1:
        raise PluginConflictError(
            f"the engines {', '.join(repr(p.engine) for p in found)} each recognise this "
            f"{type(engine).__name__} as their session (Runner.session); name the engine, "
            "or keep only one of them installed or registered"
        )
    if not found:
        return None
    plugins()._refuse(found[0].engine)  # type: ignore[attr-defined]
    return found[0]


def need(engine: Any) -> EnginePlugin | None:
    """`find` for a call whose result depends on what the package of the
    engine it names says (ruling 583, P1). None for the portable semantics,
    which are no engine's, and for a session no installed engine recognises.

    Raises:
        EngineMissingError: No installed package registers the engine: the
            call would otherwise go on with a default for what the package
            says, such as a refusal, a setting or how `//` rounds.
        PluginConflictError: As `find`.
    """
    if engine == "portable":
        return None
    plugin = find(engine)
    if plugin is None and isinstance(engine, str):
        raise not_installed(engine) or EngineMissingError(
            f"no installed package registers the engine {engine!r}: install the one that does"
        )
    return plugin


def writes(plugin: EnginePlugin) -> Any:
    """The `Dialect` `plugin`'s SQL is written in (`EnginePlugin.dialect`), or
    None where it writes none.

    Raises:
        PluginConflictError: The dialect is named as another engine. Its name
            says whose settings, versions and lowering a plan written in it
            takes, so they would be that engine's (#6025).
    """
    if plugin.dialect is None:
        return None
    dialect = plugin.dialect()
    if dialect.name != plugin.engine:
        raise PluginConflictError(
            f"the engine {plugin.engine!r} writes SQL in a dialect named {dialect.name!r}: name "
            f"it as the engine, with dataclasses.replace(dialect, name={plugin.engine!r})"
        )
    return dialect


#: What a sink records about the engine and the release that wrote a state
#: (`Contract.engine` …); a record without them reads as unknown.
RUNTIME_FIELDS = ("engine", "engine_version", "sverify", "package")


def _installed_version(engine: str) -> str | None:
    """`routes.installed_version`, here so `runtime` reads it without
    importing the routes."""
    p = find(engine)
    if p is None or p.runner is None or p.runner.version is None:
        return None
    try:
        return p.runner.version()
    except ImportError:
        return None


def _session_version(engine: Any) -> str | None:
    """`routes.session_version`, here so `runtime` reads it without
    importing the routes."""
    v = None if isinstance(engine, str) else getattr(engine, "version", None)
    return v if isinstance(v, str) else None


def _package(engine: str) -> str | None:
    """The package (`name==version`) engine `engine` comes from, None for one
    of sverify's own. Asks the engine nothing, unlike `runtime`."""
    return _registry().packages.get(engine.lower())


def runtime(engine: Any) -> dict[str, str | None]:
    """The engine's name and library version, the version of sverify, and, for an
    engine that comes from another package than sverify (its facts ship with it),
    that package as `name==version`. A field is None where it is unknown.

    The engine version is the one the routes read (a session's, then
    `Runner.version`), and the distribution of a module it runs on only for a
    runtime with no `version`. One that cannot tell yet (Snowflake before its
    first connection) leaves it unknown."""
    from sverify import _meta

    plugin = find(engine)
    out: dict[str, str | None] = dict.fromkeys(RUNTIME_FIELDS)
    out["sverify"] = _meta.VERSION
    out["engine"] = plugin.engine if plugin else (engine if isinstance(engine, str) else None)
    if plugin is None:
        return out
    out["package"] = _package(plugin.engine)
    out["engine_version"] = _session_version(engine) or _installed_version(plugin.engine)
    if out["engine_version"] is not None or (plugin.runner and plugin.runner.version):
        return out
    modules = plugin.runner.modules if plugin.runner is not None else ()
    for module in modules or (plugin.engine,):
        try:
            out["engine_version"] = version(module.split(".")[0])
            break
        except PackageNotFoundError:
            continue
    return out


def unstated(plugin: EnginePlugin) -> bool:
    """Whether the record of an engine from outside names nothing that states what the
    engine runs: neither a manifest nor a checker of its own (ruling 688 A, #6846). Only a
    checker that `SVERIFY_CHECKER` names can state it then. Never so for
    sverify's own records and the engines it has an extra for, so no checker is asked
    about those."""
    if (profile := plugin.profile) is None:
        return True
    own = sys.modules.get(f"sverify._builtin.{plugin.engine}")
    return (
        profile.manifest is None
        and profile.checker is None
        and plugin.engine not in _engine_extras()
        and plugin is not getattr(own, "PLUGIN", None)
    )


def _manifest(plugin: EnginePlugin) -> str | Path | None:
    return None if plugin.profile is None else plugin.profile.manifest


def manifests() -> dict[str, str | Path]:
    """The manifest files the installed profiles name, by engine and in the
    order of the names. An engine whose name is blocked (two records claim it)
    has none here."""
    named = {e: _manifest(p) for e, p in sorted(plugins().items())}
    return {e: path for e, path in named.items() if path is not None}


def checker() -> tuple[Path, str] | None:
    """The checker the installed profiles name, with the first engine (by
    name) whose profile names it; None where none names one.

    Raises:
        PluginConflictError: Two profiles name different checkers: neither
            is a superset of the other, so set `SVERIFY_CHECKER`.
    """
    named = {
        e: Path(p.profile.checker)
        for e, p in plugins().items()
        if p.profile is not None and p.profile.checker is not None
    }
    paths = set(named.values())
    if len(paths) > 1:
        raise PluginConflictError(
            "the engine profiles "
            + ", ".join(sorted(named))
            + " each name a checker of their own; set SVERIFY_CHECKER to one built over all of them"
        )
    if not named:
        return None
    first = min(named)
    return named[first], first


def check_declared_types(expr: Any) -> None:
    """Refuse the base tables of Ibis expression `expr` whose backend's
    engine declares a type sverify does not model (`refuse_declared_types`).
    Tables of sverify's own connection are Arrow and are not asked.

    Raises:
        EngineMissingError: The backend is one of sverify's engines whose
            package is not installed, so nothing says which types it declares.
        UnsupportedError: The engine declares such a type.
    """
    import ibis.expr.operations as ops

    for op in expr.op().find(ops.DatabaseTable):
        backend = getattr(op, "source", None)
        if backend is None or hasattr(backend, "_sverify_connection"):
            continue
        name = str(getattr(backend, "name", "")).lower()
        plugin = find(name)
        if plugin is None and (missing := not_installed(name)) is not None:
            raise missing
        runner = plugin.runner if plugin is not None else None
        if runner is not None and runner.refuse_declared_types is not None:
            runner.refuse_declared_types(backend, op)
