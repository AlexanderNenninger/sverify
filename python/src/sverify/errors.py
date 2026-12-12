"""The exceptions and warnings sverify raises.

Every exception below derives from `SverifyError`, so
`except sverify.errors.SverifyError` catches whatever sverify raises on
purpose. Most also keep a built-in base (`ValueError`, `RuntimeError`);
six derive from `SverifyError` alone, since none is a bad argument:
`AuditError`, `NotIncrementalError`, `SchemaError`, `PostconditionError`,
`PreconditionError` and `VerificationError`. `UnverifiedRunError` is also a
`RouteError`, and so a `ValueError`. The bases are fixed for 1.x. Each
exception has a `code`, a snake_case string that names what failed and stays
the same across 1.x. Every warning derives from `SverifyWarning`, also the
two that live beside what gives them, `sverify.odcs.UnreadRuleWarning` and
`sverify.openlineage.LineageWarning`. The same classes are importable where
they are defined (`sverify.routes.RouteError`,
`sverify.engines.UnsupportedError`); import them from here.

The proof:

* `VerificationError` (`not_proved`): the checker could not prove a
  postcondition; `.report` says what it could establish.
* `CompositionError` (`composition_not_proved`): one transform's
  precondition does not follow from what the transform feeding it
  guarantees. A `VerificationError`.
* `UnverifiedRunError` (`unverified_run`): a run or refresh of a plan that
  is not proved, refused. It is a `VerificationError` and a `RouteError`.

The data:

* `PreconditionError` (`precondition_failed`), `PostconditionError`
  (`postcondition_failed`): a condition checked on the data failed (an
  input, or an output in `on_unproved="check"` mode). A
  `PreconditionError` names the table (`.source`) and the condition
  (`.condition`), and holds up to ten of the rows that break it (`.rows`).
* `SchemaError` (`schema_changed`): a source's schema changed in a way a
  contract proved against the old schema cannot follow.
* `AuditError` (`audit_failed`): in `refresh(audit=True)`, a change feed or
  a view disagrees with recomputation; nothing was applied.

Running:

* `RouteError` (`route_refused`): no route takes a plan to an engine
  (`Report.run`, `Node.refresh`); `.route` says why.
* `NotIncrementalError` (`not_incremental`): a plan has no verified delta
  rules.
* `ConcurrentWriteError` (`concurrent_write`): another process committed to
  a sink while this refresh wrote it; the write was not committed, and the
  next refresh recovers.
* `UnsupportedError` (`unsupported`): sverify refuses the input; the SQL
  lift, the Ibis producer, the checker, the SQL writer and the Polars
  translator all raise it (or a subclass), saying which construct. A
  `ValueError`.
* `ConditionError` (`condition_unreadable`): one condition of `requires` or
  `ensures` cannot be read (an unknown column, SQL the lift does not read, a
  type error); `.condition` names it and `.reason` says why. An
  `UnsupportedError`.
* `SQLError` (`sql_refused`): a SQL producer refused a query.
* `ExportError` (`export_refused`): a plan has no conforming Substrait form
  that keeps its proof (`Report.to_substrait`); the message names the
  reason and the spec gap.
* `MemoryLimitError` (`memory_limit`): a step ran out of the memory allowed
  it: the checker past `SVERIFY_CHECKER_MEMORY_MB` during a proof, or
  DuckDB past its `memory_limit` (`SVERIFY_MEMORY_LIMIT`) during a run or a
  refresh, which then commits nothing. `.stage`, `.limit` and `.setting`
  say which. A `MemoryError`.
* `NotShardable` (`not_shardable`): a plan's result would depend on how
  its rows are split (`sverify.engines.run_sharded`); the message says
  why. A `ValueError`.

Setup:

* `CheckerVersionError` (`checker_version`): the `substrait-check` binary
  is older or newer than this sverify.
* `EngineMissingError` (`engine_missing`): an engine a call names (to run
  on, to read SQL in, or to verify under) is an extra that is not
  installed; the message names the extra. An `ImportError`.
* `EngineVersionError` (`engine_version`), `EngineVersionWarning`: an
  engine's version is not one its profile's facts were probed at (D70: an
  unprobed patch warns, a version outside the probed minors refuses).
* `EngineSettingsError` (`engine_settings`), `EngineSettingsWarning`: an
  engine setting differs from the one its profile's facts were probed
  under.
* `PluginConflictError` (`plugin_conflict`): the installed engine
  packages disagree: two register one engine or one SQL dialect, an
  engine's record did not load, or two profiles name different checkers.
  A `ValueError`.
* `SecretError` (`secret_unreadable`): a secret could not be read;
  the message names it, never its value. A `LookupError`.

Warnings:

* `SverifyWarning`: the base of every warning below;
  `filterwarnings("error", category=SverifyWarning)` fails a CI job on any.
* `UnverifiedRunWarning`: a plan that is not proved runs, with
  `unverified=True` or `transform(on_unproved="warn")`.
* `UnprovedWarning`: a transform with `on_unproved="warn"` is built
  although its contract is not proved; `.report` has the details.
* `InferredWarning`: an inferred precondition is assumed
  (`on_inferred="warn"`); `.report` has the details.
* `ProfilePluginWarning`: an entry point of `sverify.profiles` did not load
  a `ProfilePlugin`, and is skipped.
"""

from sverify._unsupported import (
    ConditionError,
    EngineMissingError,
    MemoryLimitError,
    PluginConflictError,
    SverifyError,
    SverifyWarning,
    UnsupportedError,
)
from sverify.conditions import PreconditionError
from sverify.contracts import CompositionError, UnprovedWarning
from sverify.engine import CheckerVersionError, SQLError
from sverify.incremental import AuditError, NotIncrementalError, SchemaError
from sverify.io._common import ConcurrentWriteError
from sverify.io._secrets import SecretError
from sverify.partition import NotShardable
from sverify.profiles import ProfilePluginWarning
from sverify.report import (
    InferredWarning,
    PostconditionError,
    UnverifiedRunError,
    VerificationError,
)
from sverify.routes import (
    EngineSettingsError,
    EngineSettingsWarning,
    EngineVersionError,
    EngineVersionWarning,
    RouteError,
    UnverifiedRunWarning,
)
from sverify.substrait_export import ExportError

__all__ = [
    "AuditError",
    "CheckerVersionError",
    "CompositionError",
    "ConditionError",
    "ConcurrentWriteError",
    "EngineMissingError",
    "EngineSettingsError",
    "EngineSettingsWarning",
    "EngineVersionError",
    "EngineVersionWarning",
    "ExportError",
    "InferredWarning",
    "MemoryLimitError",
    "NotIncrementalError",
    "NotShardable",
    "PluginConflictError",
    "PostconditionError",
    "PreconditionError",
    "RouteError",
    "SchemaError",
    "SecretError",
    "SQLError",
    "SverifyError",
    "ProfilePluginWarning",
    "SverifyWarning",
    "UnprovedWarning",
    "UnsupportedError",
    "UnverifiedRunError",
    "UnverifiedRunWarning",
    "VerificationError",
]
