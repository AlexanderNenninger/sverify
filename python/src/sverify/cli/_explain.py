"""`sverify explain <code>`: what a finding's code in `sverify check`'s
output means and how to fix it, so the default output stays short (#744)."""

from __future__ import annotations

CODES: dict[str, str] = {
    "may_be_false": (
        "A postcondition may be FALSE on some output rows that the preconditions allow. "
        "The counterexample, where sverify found one, is such an input. Fix it by stating "
        "in `requires` what the inputs meet (the report's `would hold` line names "
        "preconditions under which it holds), by filtering the rows that break it, or by "
        "relaxing the postcondition."
    ),
    "may_be_null": (
        "A postcondition is never FALSE but may be NULL, where a column it reads is NULL. "
        "State `_.col.notnull()` in `requires` for the columns the report names, or write "
        "the postcondition so NULL passes (`_.x.isnull() | (_.x > 0)`)."
    ),
    "may_raise": (
        "Evaluating a postcondition may raise on a row the preconditions allow: an "
        "overflow or a division by zero in its own arithmetic. Such a row has no value "
        "to check, so sverify proves a postcondition only where it raises on no row. "
        "State a bound on the columns it reads in `requires`, or write the same "
        "statement without the operation (`x >= 0` rather than `x + 1 > 0`)."
    ),
    "always_false": (
        "A postcondition is FALSE on every row the transform can output. The transform or "
        "the postcondition is wrong: check the comparison's direction and the column."
    ),
    "not_a_key": (
        "A `unique(...)` postcondition: the preconditions do not make those columns a key "
        "of the output. Declare a key of the inputs (`sv.unique(...)` in `requires`) that "
        "the transform keeps, or deduplicate. A hash (`md5`, `sha256`) isn't proved "
        "unique by a key of the columns it is computed from, since two values can have the same "
        "one. Grouping by the hash makes it a key."
    ),
    "open_measure": (
        "The plan has an aggregate whose result the portable semantics leaves open: "
        "`quantile_cont` or `median`, which may give another double between the two "
        "neighbouring inputs, or a black box, which may receive its rows in another order. "
        "A postcondition or key is proved for one of those results, not yet for every one, "
        'so it is not proved. Check it on the data with `on_unproved="check"`.'
    ),
    "ties": (
        "Rows may tie in an ORDER BY (a window, `first`, a LIMIT), so the result is not "
        "determined by the inputs. Order by columns that are unique there; the report's "
        "note names a key of an input that would make the order total."
    ),
    "not_proved_kind": (
        "A condition sverify checks on the data only (`references`, `rows_per`, "
        '`arrives_within`): no proof covers it. With `on_unproved="check"` each refresh '
        "checks it on the rows it writes."
    ),
    "profile_open": (
        'Under semantics="duckdb" the verdict is DuckDB\'s own: the postcondition holds '
        "under the portable semantics, and at an option the plan reads DuckDB either sets "
        "another value than the portable semantics (list aggregates keep NULLs), which the "
        "proof does not cover yet, or allows other values (an order of a double sum, a "
        "NaN). Write it as "
        "`sv.approx(...)`, bound the inputs so the option is never reached, or verify "
        'under semantics="portable", whose runs take the translated route.'
    ),
    "unknown": (
        "The checker knows nothing that decides the postcondition. State more about the "
        'inputs in `requires`, or check it on the data with `on_unproved="check"`.'
    ),
    "lenses": (
        "A postcondition is proved, but depends on what its lenses "
        "(`sv.equivalent(...)`) ignores, such as row order or exact doubles."
    ),
    "needs": (
        "sverify inferred a precondition the proof needs, a bound that rules out a runtime "
        'error (an overflow, a division by zero), and `on_inferred="error"` (the default) '
        "does not assume it. `sverify check <file> --fix` writes it into `requires=`, "
        "after which each refresh checks it on the data; or rewrite the transform so no "
        "row needs it."
    ),
    "overflow": (
        "An integer operation may leave its type (64 bits for BIGINT). State a bound on "
        "the inputs in `requires` (the report's hint names it), or cast to a wider type "
        "first."
    ),
    "sum_overflow": (
        "A SUM may leave its type. sverify assumes it fits and checks that on the data "
        'while the job runs; with `on_inferred="off"`, state the bound yourself.'
    ),
    "division_by_zero": (
        "A divisor may be 0. State `_.d != 0` in `requires`, or guard the division "
        "(`ibis.ifelse(d == 0, None, n / d)`)."
    ),
    "cast_out_of_range": (
        "A cast may receive a value its target type cannot hold. Bound the value in "
        "`requires`, or cast to a wider type."
    ),
    "negative_exponent": "An integer power may get a negative exponent: bound it in `requires`.",
    "domain_error": (
        "A math function may get an argument outside its domain (the logarithm of 0, the "
        "square root of a negative number): bound it in `requires`, or guard the call."
    ),
    "own_raise": (
        'Under an engine\'s own semantics (`semantics="duckdb"`), the plan reads a case where '
        "that engine may raise and the portable semantics does not, such as a shift past "
        "the width, a degenerate variance, or the square root of a value computed from a "
        "mean, which the engine rounds. State a precondition in `requires` that rules the "
        "case out, clamp the argument (`greatest(0.1 - m, 0)`), or verify under the portable "
        "semantics, where sverify's translation gives the portable result on that engine."
    ),
    "overflow_to_infinity": (
        "An operation on finite doubles, or their SUM or AVG, may give ±infinity. Bound "
        "the inputs in `requires`."
    ),
    "composition": (
        "A transform's precondition on another transform's result does not follow from "
        "what that transform guarantees. Add it to the producing transform's `ensures` "
        '(and prove it there), or check it on the data with `on_unproved="check"`.'
    ),
    "transfer": (
        'Under `semantics="substrait"`, the proof holds for the portable semantics but Substrait '
        "allows more at some option; the report names the options. Under an engine's own semantics "
        '(`semantics="duckdb"`), the engine orders values, such as lists with a NULL inside, '
        'otherwise than the plan: verify with `semantics="portable"`.'
    ),
    "floats": (
        "No engine's doubles meet the lenses' tolerance. Widen the tolerance in "
        "`sv.equivalent(floats=sv.within(...))`, or cap the rows (`sv.max_rows`)."
    ),
    "checked_only": (
        "With `--require-proved`: the node's postconditions are not all proved. Those it does not "
        'prove are checked on the data at each refresh (`on_unproved="check"`). Prove them '
        "(add the preconditions `check --fix` suggests, or weaken the `ensures`), or run "
        "`check` without the flag to accept the runtime check."
    ),
    "unchecked": (
        "The file defines a contracted transform but never applies it, so it has no input "
        'schemas to be proved on. Declare them in the decorator, `@sv.transform(schemas={"orders": '
        "{...}})`, which `sverify check` proves, pipe a source into it (`orders.pipe(paid)`), or "
        'test it with `paid.verify(tables={"orders": {...}})`.'
    ),
    "unsupported": (
        "sverify refuses a construct of the file: a function, type or operator outside "
        "its model (`sverify.errors.UnsupportedError`). The message names it. Rewrite it in "
        "what sverify reads, or open an issue."
    ),
    "timeout": (
        "The time budget ran out during proof, planning or checking (not while a refresh "
        "moves data). What was proved before is reported; the rest is not. Raise it with "
        "`--timeout` or `SVERIFY_TIMEOUT` (0 turns it off)."
    ),
    "memory_limit": (
        "A step ran out of the memory allowed it (`sverify.errors.MemoryLimitError`), "
        "and the run stopped like a timeout. Two limits, each with its own setting: "
        "DuckDB's `--memory-limit` (`SVERIFY_MEMORY_LIMIT`, past which it spills to disk "
        "first) while a run or refresh moves data, after which nothing was written to a "
        "sink; and the checker's cap (`SVERIFY_CHECKER_MEMORY_MB`, 4096 by default) "
        "during a proof. The message names which. Raise that limit, or refresh in "
        "smaller batches. The limit does not reach Polars."
    ),
    "refused": (
        "The node is proved, but no route takes its proof to the engine, or its sink "
        "refuses it: a stored node whose result is not determined up to row order, or an "
        "engine whose behaviour differs from the proof's semantics. The message names "
        "the reason; `sverify check --full` prints the routes."
    ),
    "scope": (
        "A node writes a sink (or reads a source) outside what its credential may touch: "
        "the prefixes `Storage(reads=, writes=)` or the credential's configuration "
        "(`[tool.sverify.secrets.names]`) declare. The refresh would fail on a "
        "denied write, or the credential is wider than its configuration says. Move the "
        "table, or use a credential scoped to it."
    ),
    "inline_credentials": (
        "A source or sink holds credentials as values (`storage_options` with literal "
        "keys), which travel with every object holding them. "
        'Name them instead: `Storage(credentials="lake")`, `Secret("env:NAME")`, '
        "or leave them to the store's default chain."
    ),
    "contract_weakened": (
        "With `--against-sink`: a promise of the contract a stored node's sink last "
        "committed (a NOT NULL column, a CHECK constraint, a unique key) that the node, as "
        "the file now defines it, does not prove. Consumers of the sink rely on it. A CHECK "
        "whose text changed is kept when sverify proves the old text from the new contract. "
        "Restore the guarantee in the transform's `ensures`, or accept the change knowingly "
        "and let the next refresh record the new contract."
    ),
    "plan_changed": (
        "With `--against-sink`: the stored node's plan, or its profile, differs from the "
        "one its sink last committed, so the next refresh recomputes the node rather than "
        "resuming its state. A note: the contract may be unchanged."
    ),
    "usage": "The command line is wrong: a flag, a missing file, or a node the file lacks.",
    "error": (
        "An error with no code of its own: the file raised it while sverify imported or "
        "ran it. See the message."
    ),
    # The codes of `sverify.errors`, which the CLI prints as `error.code`.
    "not_proved": (
        "The checker could not prove a postcondition (`VerificationError`). The report "
        "says what it established; `sverify check` names each condition's reason."
    ),
    "composition_not_proved": (
        "One transform's precondition does not follow from what the transform feeding it "
        "guarantees (`CompositionError`). State it in the upstream transform's `ensures`, "
        "or check it on the data."
    ),
    "unverified_run": (
        "A run or refresh of a plan that is not proved was refused (`UnverifiedRunError`). "
        "Prove it first, or run it with `unverified=True`."
    ),
    "precondition_failed": (
        "A precondition failed on the data (`PreconditionError`). The message names the "
        "table and the condition, and shows up to ten rows that break it."
    ),
    "postcondition_failed": (
        'A postcondition checked on the output (`on_unproved="check"`) failed on the data '
        "(`PostconditionError`)."
    ),
    "audit_failed": (
        "With `refresh(audit=True)`, a change feed or a view disagrees with recomputation "
        "(`AuditError`). Nothing was applied."
    ),
    "schema_changed": (
        "A source's schema changed in a way the contract, proved against the old schema, "
        "cannot follow (`SchemaError`). Verify the node again against the new schema."
    ),
    "route_refused": (
        "No route takes the plan to the engine (`RouteError`); the message says why. "
        "`sverify check --full` prints the routes."
    ),
    "not_incremental": (
        "The plan has no verified delta rules (`NotIncrementalError`), so it cannot be "
        "refreshed incrementally. Recompute it, or rewrite the step the message names."
    ),
    "concurrent_write": (
        "Another process committed to the sink while this refresh wrote it, or read it for "
        "another node (`ConcurrentWriteError`). The nodes refreshed before that are written, "
        "and no other. The next refresh recovers."
    ),
    "sink_kept": (
        "A refresh would replace rows that the sink may hold the only copy of "
        "(`SinkKept`), and it wrote nothing; `rows` on the exception has some of them, "
        "where sverify has read them. "
        "Have the source return every row of a group that can still change, or write the "
        "node to a new sink and keep this one as the record."
    ),
    "condition_unreadable": (
        "A condition of `requires` or `ensures` cannot be read (`ConditionError`): an "
        "unknown column, SQL the lift does not read, or a type error. The message names it."
    ),
    "condition_types": (
        "A condition compares columns whose types do not compare (`ConditionTypeError`), "
        "such as a `references` from an integer column to a date. Cast one column first."
    ),
    "sql_refused": "A SQL producer refused the query (`SQLError`). The message names why.",
    "export_refused": (
        "The plan has no conforming Substrait form that keeps its proof (`ExportError`). "
        "The message names the reason and the spec gap."
    ),
    "checker_version": (
        "The `substrait-check` binary is older or newer than this sverify "
        "(`CheckerVersionError`). Reinstall sverify, or rebuild the checker."
    ),
    "engine_missing": (
        "The engine the call needs is an extra that is not installed (`EngineMissingError`). "
        "Install the extra the message names. Or the engine's package is installed and the "
        "checker in use has no profile of it: install the package with its checker or manifest, "
        "or set SVERIFY_CHECKER to a checker that has the profile."
    ),
    "engine_version": (
        "The engine's version is outside the minors its profile's facts were probed at "
        "(`EngineVersionError`). Install a supported version."
    ),
    "engine_settings": (
        "An engine setting differs from the one its profile's facts were probed under "
        "(`EngineSettingsError`). Reset the setting the message names."
    ),
    "secret_unreadable": (
        "A secret could not be read (`SecretError`). The message names it, never its value; "
        "check the environment variable or the store it points to."
    ),
    "plugin_conflict": (
        "The installed engine packages disagree (`PluginConflictError`): two register one "
        "engine or read one SQL dialect, an engine's record did not load, or the checker "
        "refuses its manifest. Uninstall, update or set what the message names."
    ),
    "not_shardable": (
        "The plan's result would depend on how the rows are split (`NotShardable`), for "
        "example a `SUM` of doubles. Run it unsharded, or split on the key the message names."
    ),
}


#: Each code's level, as SARIF names them; "error" where it is not listed.
LEVELS: dict[str, str] = {
    "unchecked": "warning",
    "plan_changed": "note",
    "sum_overflow": "warning",
    "scope": "warning",
    "inline_credentials": "warning",
}


def code_of(kind: str) -> str:
    """A report's reason or issue kind as a code, in snake case:
    "division by zero" is `division_by_zero`; `may-be-false` (kebab case)
    is `may_be_false`."""
    return kind.strip().lower().replace("-", "_").replace(" ", "_")


def level_of(code: str) -> str:
    """The level of a finding with `code`: "error", "warning" or "note"."""
    return LEVELS.get(code_of(code), "error")


def explain(code: str) -> str | None:
    """The explanation of `code`, or None if there is none."""
    return CODES.get(code_of(code))
