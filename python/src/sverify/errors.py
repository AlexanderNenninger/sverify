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
two that are defined beside what gives them, `sverify.odcs.UnreadRuleWarning` and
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
  a sink while this refresh wrote it, or read it for another node; that
  write was not committed, and the next refresh recovers.
* `SinkKept` (`sink_kept`): a refresh would replace rows the sink may hold
  the only copy of, and writes nothing; `.rows` has some of them,
  where sverify has read them. A
  `ValueError`.
* `UnsupportedError` (`unsupported`): sverify refuses the input; the SQL
  lift, the Ibis producer, the checker, the SQL writer and the Polars
  translator all raise it (or a subclass), saying which construct. A
  `ValueError`.
* `ConditionError` (`condition_unreadable`): conditions of `requires` or
  `ensures` cannot be read (an unknown column, SQL the lift does not read, a
  type error); `.failures` names each with its side, table and position
  (`ConditionFailure`), and `.errors` gives each refusal by label. An
  `UnsupportedError`.
* `ConditionTypeError` (`condition_types`): a condition compares columns
  whose types do not compare, such as a `references` from an integer to a
  date. A `TypeError`.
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
* `EngineMissingError` (`engine_missing`): the engine a call needs (to run
  on, to read SQL in, or to verify under) is an extra that is not
  installed, and the message names the extra; or its package is installed
  without the checker or manifest that knows its profile. An `ImportError`.
* `EngineVersionError` (`engine_version`), `EngineVersionWarning`: an
  engine's version is not one its profile's facts were probed at (D70: an
  unprobed patch warns, a version outside the probed minors refuses).
* `EngineSettingsError` (`engine_settings`), `EngineSettingsWarning`: an
  engine setting differs from the one its profile's facts were probed
  under.
* `PluginConflictError` (`plugin_conflict`): the installed engine
  packages disagree: two register one engine or one SQL dialect, an
  engine's record did not load, the checker refuses an engine's manifest, or
  two profiles name different checkers.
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
* `EnginePluginWarning`: an entry point of `sverify.engines` did not load
  an `EnginePlugin`, and is skipped.
* `SverifyDeprecationWarning`: a deprecated name or form is used; the
  message names its replacement and the earliest release that may remove it
  (docs/stability.md, "Deprecations"). Also a `DeprecationWarning`, so
  Python hides it outside tests and `__main__`.
"""

import importlib as _importlib
from typing import TYPE_CHECKING as _TYPE_CHECKING
from typing import Any as _Any

from sverify._unsupported import (
    ConditionError,
    ConditionFailure,
    ConditionTypeError,
    EngineMissingError,
    MemoryLimitError,
    PluginConflictError,
    SverifyDeprecationWarning,
    SverifyError,
    SverifyWarning,
    UnsupportedError,
)

if _TYPE_CHECKING:
    from sverify._checker import CheckerVersionError
    from sverify._plugins import EnginePluginWarning
    from sverify._retention import SinkKept
    from sverify.conditions import AuditError, PreconditionError
    from sverify.contracts import CompositionError, UnprovedWarning
    from sverify.engine import NotIncrementalError, SQLError
    from sverify.incremental import SchemaError
    from sverify.io._common import ConcurrentWriteError
    from sverify.io._secrets import SecretError
    from sverify.partition import NotShardable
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

# Where the other classes are defined. Each is imported on first use (PEP 562),
# so `except sverify.errors.SverifyError` and the command's `--help` load
# neither Ibis nor pyarrow (#3621).
_HOME = {
    "AuditError": "sverify.conditions",
    "CheckerVersionError": "sverify._checker",
    "CompositionError": "sverify.contracts",
    "ConcurrentWriteError": "sverify.io._common",
    "EngineSettingsError": "sverify.routes",
    "EngineSettingsWarning": "sverify.routes",
    "EngineVersionError": "sverify.routes",
    "EngineVersionWarning": "sverify.routes",
    "ExportError": "sverify.substrait_export",
    "InferredWarning": "sverify.report",
    "NotIncrementalError": "sverify.engine",
    "NotShardable": "sverify.partition",
    "PostconditionError": "sverify.report",
    "PreconditionError": "sverify.conditions",
    "EnginePluginWarning": "sverify._plugins",
    "RouteError": "sverify.routes",
    "SchemaError": "sverify.incremental",
    "SecretError": "sverify.io._secrets",
    "SinkKept": "sverify._retention",
    "SQLError": "sverify.engine",
    "UnprovedWarning": "sverify.contracts",
    "UnverifiedRunError": "sverify.report",
    "UnverifiedRunWarning": "sverify.routes",
    "VerificationError": "sverify.report",
}


def __getattr__(name: str) -> _Any:
    """A class of `_HOME`, imported from where it is defined on first use."""
    if name not in _HOME:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(_importlib.import_module(_HOME[name]), name)
    globals()[name] = value
    return value


__all__ = [
    "AuditError",
    "CheckerVersionError",
    "CompositionError",
    "ConditionError",
    "ConditionFailure",
    "ConditionTypeError",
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
    "SinkKept",
    "SQLError",
    "SverifyDeprecationWarning",
    "SverifyError",
    "EnginePluginWarning",
    "SverifyWarning",
    "UnprovedWarning",
    "UnsupportedError",
    "UnverifiedRunError",
    "UnverifiedRunWarning",
    "VerificationError",
]
