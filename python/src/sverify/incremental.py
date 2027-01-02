"""Incrementally maintained views on the refresh's engine, with delta plans from Lean.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.

The verified part is the delta plan: `substrait-check --delta` compiles the
view's Substrait plan with `Rel.delta` and applies the weight-column encoding
(`Rel.weighted`). Lean proves its result is the change to the view
(`Rel.incremental_sound`, `Rel.weighted_eval`). This module
is the trusted glue around it: it keeps the view as rows with multiplicities
(a weighted Arrow table, `sverify._weighted`), builds the change tables, runs
the delta plans on the refresh's engine and merges the result. A batch is
computed completely before anything is replaced, so a failing batch changes
nothing.

A view of a contracted transformation (`sverify.transform`, possibly
composed) keeps its proved postconditions in every state: the preconditions
on the base tables are checked once in full, and then only on each batch
(row conditions on the inserted rows, `unique` keys against the kept keys;
`Spec.update`, `Triple.maintained` in `analysis/Sverify/Analysis/Compose.lean`).
Postconditions a transform checks on its output instead of proving them
(`on_unproved="check"`) are checked on the view's full state once, and then
on the rows each batch inserts into it, before anything is replaced
(`PostconditionError`).

Users meet this module through nodes (`sverify.nodes`): `Node.pipe` composes
contracted transforms over sources, `.write` stores a node in a sink and ends
a stage, and `Node.refresh` (or `sv.group(...).refresh()` for several nodes)
brings the stages up to date, upstream first. Each stage is one
`IncrementalView`, maintained by a `Pipeline`, the internal engine behind
nodes; a stored node's table is a source of the stages that read it.

A `Pipeline` maintains views that read each other. Each view's change becomes
the change table of the views that read it (the DBSP chain rule,
`Rel.chain_sound`). A view without a delta rule (a left join, fetch, window or aggregate) is
recomputed and diffed, which still yields its change for the views
downstream (`ZSet.diff_correct`).

Sources come from a table format (`sverify.io`): `Pipeline.source` loads a
snapshot and records its version, and a refresh applies the format's change
feed from the recorded version to the latest, advancing the version in the
same commit. The feed is trusted to turn the old snapshot into the new one
(`ChangeFeed`, `Rel.cdf_sound` in `analysis/Sverify/Analysis/TableFormat.lean`), and
every `BatchRefresh` says so; where the feed is unavailable, the new
snapshot is diffed against the view's state instead and the views reading it
are recomputed (`ChangeFeed.of_diff`). A source whose schema changed is read
in the schema the views were checked against where its data still fits
(added columns, widened types); otherwise the views reading it are planned
and checked again on the new schema and recomputed (`SchemaChange`). A source
that sets rows aside is held with its added columns, and its rows are split
again with them (#6650).
"""

from __future__ import annotations

import functools
import hashlib
import itertools
import json
import math
import re
import threading
import uuid
import warnings
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence, Set
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Concatenate,
    Literal,
    Protocol,
    cast,
    overload,
)

import ibis
import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import ibis.expr.types as ir
import pyarrow as pa
import pyarrow.compute as pc
import sqlglot as sg

from sverify import (
    _context,
    _exact_sum,
    _joins,
    _linear,
    _needs,
    _plugins,
    _quarantine,
    _retention,
    _semi,
    _store,
    _touched,
)
from sverify._enums import refuse_unread
from sverify._fired import fired_check
from sverify._lineage import doubles_of, sums_stored, table_changed, table_ids
from sverify._meta import release
from sverify._pipe import Pipeable
from sverify._plan_read import (
    column_names,
    function_names,
    objects,
    unread_last,
    without_last,
)
from sverify._quarantine import KEY_STORED, Held, Policy, Quarantined, QuarantineReport
from sverify._retention import RetentionReport, _step_names
from sverify._run_schema import null_message, table_problems
from sverify._scan import Native, Scan, ScanSnapshot, misfit
from sverify._state import Merger, State, arrow_of, by_keys, store_for
from sverify._store import default_store, sql_store
from sverify._threads import holding, locked
from sverify._to_schema import to_schema
from sverify._unsupported import (
    ROWS_ASIDE,
    CheckFired,
    EngineMissingError,
    SverifyError,
    SverifyWarning,
    UnsupportedError,
    noting_lost,
)
from sverify._weighted import (
    WEIGHT,
    ChangeLog,
    _call,
    _indices,
    _is_in,
    beyond_rounding,
    change_of,
    concat,
    deleted_count,
    expanded,
    has_negative,
    inserted_count,
    instants_schema,
    masked_schema,
    modelled_schema,
    negated,
    negative,
    one_pair,
    positive,
    refuse_weight,
    rows_of,
    split,
    through,
    total,
    weighted,
    weighted_schema,
)
from sverify.conditions import (
    ON_DATA,
    ROWS_SHOWN,
    STILL_RETURNED,
    ArrivesWithin,
    AuditError,
    Discharged,
    MaxRows,
    PreconditionError,
    References,
    TableCondition,
    Unique,
    condition_key,
    condition_text,
    distinct_labels,
    label,
    qualified_names,
    show_duration,
)
from sverify.contracts import (
    Fact,
    _computes_doubles,
    _mentioned_names,
    audited,
    carried,
    discharge,
    register_facts,
    register_view,
    table_facts,
    verify,
    view_contract,
)
from sverify.contracts import (
    _reads as _condition_reads,
)
from sverify.engine import (
    _SHIMMED_KEYS,  # noqa: F401  (NotIncrementalError, delta_plans: re-exported)
    Connection,
    Engine,
    NotIncrementalError,
    _run_plan,
    arrow_rows,
    check_values,
    connect,
    connection_of,
    delta_plans,
    ibis_schema,
    plan_json,
    put_table,
    read_tables,
    run_checker,
    to_arrow,
    written_plan,
)
from sverify.ibis_substrait.prune import mentioning
from sverify.report import (
    INFINITE,
    SUM_OVERFLOW,
    Condition,
    Issue,
    PostconditionError,
    Report,
    VerificationError,
    _assumption,
    _not_true,
    _renamed,
    proved_not_null,
    refuse_schema,
    table_holds,
    violating_rows,
    violations,
)
from sverify.sql.core import Unsupported, plan_choices

if TYPE_CHECKING:
    from sverify.contracts import Provenance, Semantics
    from sverify.io._common import Contract

Row = tuple


def _rows(fetch: Callable[..., pa.Table], *args: Any) -> pa.Table | None:
    """The violating rows `fetch(*args)` gives, for a `PreconditionError`;
    None if they cannot be fetched (the error says how many there are)."""
    try:
        return fetch(*args)
    except Exception:
        return None


_UNCHECKABLE = "which can't be checked against rows that the source no longer returns"


def _on_state(c: Condition) -> bool:
    """Stored rows can break `c` together with a batch's (`TableCondition._on_state`)."""
    return isinstance(c, TableCondition) and c._on_state


def _on_every_row(c: Condition) -> bool:
    """A view checks `c` on its whole new state: a cap on the table's rows."""
    return _on_state(c) and (isinstance(c, MaxRows) or not c._reads)  # type: ignore[union-attr]


def _value_key(x: object) -> object:
    # The model has one NaN, equal to itself (Python's is not), and one zero
    # (`-0.0 + 0.0` is `0.0`).
    if isinstance(x, float):
        return "NaN" if math.isnan(x) else x + 0.0
    return x


def row_key(row: Row) -> tuple:
    """Rows compare as the model compares them (see `_value_key`)."""
    return tuple(_value_key(x) for x in row)


@dataclass
class Changes:
    """Rows to insert into and delete from one table (bag semantics: each
    deleted row removes one occurrence).

    Rows are an Arrow table with the table's columns, or tuples in the
    table's column order. An update is a delete of the old row plus an insert
    of the new one. `StaticSource.apply` takes one.

    Attributes:
        inserts: Rows to add. Default: none.
        deletes: Rows to remove, one occurrence each; every one must be in
            the table, or `StaticSource.apply` raises `ValueError`.
            Default: none.
    """

    inserts: pa.Table | Sequence[Row] = field(default_factory=list)
    deletes: pa.Table | Sequence[Row] = field(default_factory=list)


def _as_table(
    rows: pa.Table | Sequence[Row], schema: pa.Schema, given: pa.Schema | None = None
) -> pa.Table:
    """Rows in `schema`: an Arrow table's columns by name, or tuples in the
    order of `given`, the schema they were written in (default: `schema`)."""
    if isinstance(rows, pa.Table):
        table = rows.select(schema.names)
        built = to_schema(table, schema)
        for col, back, f in zip(table.columns, built.columns, schema, strict=True):
            if pa.types.is_floating(col.type):  # a string column is cast as before
                try:
                    _check_fits(col, back, f)
                except ValueError as e:
                    raise ValueError(
                        f"{e}: cast the column to {f.type} first, if rounding is what you mean"
                    ) from None
        return built
    if given is not None:
        return _as_table(to_arrow(rows, given), schema)
    return to_arrow(rows, schema)


def change_table(ch: Changes, schema: pa.Schema, given: pa.Schema | None = None) -> pa.Table:
    """`ch` as one weighted table (`sverify._weighted`): each insert with
    weight 1, each delete with -1, in that order and not added up. Tuples are
    in the order of `given`, a batch's own schema, where it names one."""
    return change_of(_as_table(ch.inserts, schema, given), _as_table(ch.deletes, schema, given))


def snapshot_diff(old: pa.Table, new: pa.Table, store: _plugins.Store | None = None) -> pa.Table:
    """The change turning `old` into `new` (bag difference), as a weighted
    table, grouped by `store`, the store of the engine the call runs on, or
    else the default engine's (`default_store`). Where `new` starts with the
    rows of `old`, as a table that only grows does, the rest is the change."""
    new = _in_order(new, old.column_names)
    # A column that allows no NULL from now on: the NULLs it had are deletes (#5698, G37).
    left = {f.name for f in new.schema if not f.nullable and old.column(f.name).null_count}
    if left:
        loose = [f.with_nullable(f.nullable or f.name in left) for f in new.schema]
        new = to_schema(new, pa.schema(loose))
    old = to_schema(old, new.schema)
    if new.slice(0, old.num_rows).equals(old):
        return default_store(store).consolidated(weighted(new.slice(old.num_rows), 1))
    return default_store(store).consolidated(weighted(new, 1), weighted(old, -1))


def fitted(table: pa.Table, schema: pa.Schema) -> pa.Table:
    """`table` with the columns of `schema`, by position. A column of only NULLs
    takes its type and isn't cast: an engine gives such a one no type, or an
    integer's, and Arrow casts no integer to a date (#5452). Raises on a value that the
    type doesn't hold."""
    columns = []
    for c, f in zip(table.columns, schema, strict=True):
        if c.null_count == len(c):
            columns.append(pa.nulls(len(c), f.type))
        else:
            at = pa.schema([f.with_nullable(True)])
            columns.append(to_schema(pa.table([c], names=[f.name]), at).column(0))
            _check_fits(c, columns[-1], f)
    return pa.table(columns, schema=schema)


def _kind(t: pa.DataType) -> Any:
    """What a type is, without its width, unit or encoding."""
    if pa.types.is_list(t) or pa.types.is_large_list(t) or pa.types.is_fixed_size_list(t):
        return ("list", _kind(t.value_type))
    if pa.types.is_struct(t):
        return ("struct", *((f.name, _kind(f.type)) for f in t))
    if pa.types.is_map(t):
        return ("map", _kind(t.key_type), _kind(t.item_type))
    if pa.types.is_timestamp(t):
        return ("timestamp", t.tz is not None)
    for kind in ("integer", "floating", "decimal", "date", "time", "boolean"):
        if getattr(pa.types, f"is_{kind}")(t):
            return kind
    if pa.types.is_string(t) or pa.types.is_large_string(t) or pa.types.is_string_view(t):
        return "string"
    if pa.types.is_binary(t) or pa.types.is_large_binary(t) or pa.types.is_binary_view(t):
        return "binary"
    return str(t)


def other_kind(where: str, name: str, held: pa.DataType, given: pa.DataType) -> ResumeRefused:
    """The error for a stored column that holds another kind of value than the node gives for
    the same query: what it computes changed in sverify or in an engine (#5575)."""
    return ResumeRefused(
        f"{where}: the table holds column {name!r} as {held}, and the node gives {given} for the "
        "same query. Nothing was written. Write the node to a new sink"
    )


def _other_type(given: pa.DataType, stated: pa.DataType) -> bool:
    """Whether an engine's type isn't the `stated` one: it is of another kind, or
    a number's of another width, which `Report.run` sets right too."""
    kind = _kind(given)
    return kind != _kind(stated) or (kind in ("integer", "floating") and given != stated)


def _in_order(new: pa.Table, names: Sequence[str]) -> pa.Table:
    """`new` with its columns in the order of `names`, where it has the same
    columns in another order (a source whose columns were reordered): an
    Arrow cast matches columns by position."""
    if new.column_names != list(names) and sorted(new.column_names) == sorted(names):
        return new.select(list(names))
    return new


@dataclass(kw_only=True)
class Snapshot:
    """A table at one version, as a source hands it to a pipeline: what
    `VersionedSource.snapshot` returns.

    Built by keyword: a versioned source of your own returns one.

    Attributes:
        version: The version.
        table: The rows at that version.
        facts: What the metadata says about every row (`sverify.contracts.Fact`),
            such as file statistics; empty if nothing is known.
    """

    version: int
    table: pa.Table
    facts: list[Fact]
    """What the metadata says about every row (schema nullability is in
    `table.schema`)."""


@dataclass(kw_only=True)
class SourceBatch:
    """What a versioned source has between a recorded version and its latest
    one: what `VersionedSource.changes` returns.

    Built by keyword: a versioned source of your own returns one.

    Either `changes` from the format's change feed (the net change, with
    `facts` about the inserted rows and the assumption it rests
    on, `assumes`), or the new `snapshot` alone with the reason the feed is unavailable
    (`fallback`). Build one with `unchanged`, `from_changes` or
    `from_snapshot`.

    Attributes:
        start: The version the batch starts from (`since`).
        end: The version it reaches.
        snapshot_facts: What the metadata says about every row at `end`.
        changes: The change, or None with `snapshot`.
        facts: What the metadata says about the inserted rows.
        assumes: What the change rests on, for the refresh report.
        mode: `"change_feed"` (trusted) or `"snapshot_diff"` (exact), as `SourceRefresh.mode`.
        snapshot: The table at `end`, when there is no change.
        fallback: Why there is no change, with `snapshot`.
        schema: The table's schema at `end`; None: the one recorded.
    """

    start: int
    end: int
    snapshot_facts: list[Fact]
    """What the metadata says about every row at `end`."""
    changes: Changes | None = None
    """Its rows as given: Arrow tables or tuples."""
    facts: list[Fact] = field(default_factory=list)
    assumes: str = ""
    """E.g. "Δ trusted as coming from my log v3→v5"."""
    mode: Literal["change_feed", "snapshot_diff"] = "change_feed"
    """A snapshot diff is exact (`ChangeFeed.of_diff`): only the snapshots
    are trusted."""
    snapshot: pa.Table | None = None
    fallback: str | None = None
    schema: pa.Schema | None = None
    """The table's schema at `end`, which `changes` and `snapshot` have;
    None: the schema the pipeline recorded."""

    @classmethod
    def unchanged(
        cls, version: int, facts: Sequence[Fact] = (), schema: pa.Schema | None = None
    ) -> SourceBatch:
        """No change: the table is still at `version`.

        Args:
            version: The version asked for as `since`, and still the latest.
            facts: What the metadata says about every row. Default: none.
            schema: The table's schema. Default: the one recorded.

        Returns:
            A batch from `version` to `version`.
        """
        return cls(start=version, end=version, snapshot_facts=list(facts), schema=schema)

    @classmethod
    def from_changes(
        cls,
        since: int,
        until: int,
        *,
        inserts: pa.Table | Sequence[Row] = (),
        deletes: pa.Table | Sequence[Row] = (),
        assumes: str,
        facts: Sequence[Fact] = (),
        snapshot_facts: Sequence[Fact] = (),
        mode: Literal["change_feed", "snapshot_diff"] = "change_feed",
        schema: pa.Schema | None = None,
    ) -> SourceBatch:
        """The change from `since` to `until`, as rows inserted and deleted.

        Args:
            since: The version the change starts from.
            until: The version it reaches.
            inserts: Rows added: an Arrow table, or tuples in column order.
            deletes: Rows removed, one copy each, in the same forms.
            assumes: What the change rests on, shown in the refresh report,
                such as `"Δ trusted as coming from my log v3→v5"`.
            facts: What the metadata says about the inserted rows.
                Default: none (preconditions are checked on the rows).
            snapshot_facts: What the metadata says about every row at
                `until`. Default: none.
            mode: `"change_feed"` (the change is trusted) or `"snapshot_diff"`
                (it was computed from two snapshots, so it is exact).
            schema: The table's schema at `until`, which the rows have.
                Default: the one recorded.

        Returns:
            The batch.
        """
        return cls(
            start=since,
            end=until,
            snapshot_facts=list(snapshot_facts),
            changes=Changes(inserts=inserts, deletes=deletes),
            facts=list(facts),
            assumes=assumes,
            mode=mode,
            schema=schema,
        )

    @classmethod
    def from_snapshot(
        cls,
        since: int,
        until: int,
        table: pa.Table,
        *,
        why: str,
        snapshot_facts: Sequence[Fact] = (),
        schema: pa.Schema | None = None,
    ) -> SourceBatch:
        """No change is available from `since`: the whole table at `until`
        instead. The refresh diffs it against the state, and recomputes the
        nodes reading it.

        Args:
            since: The version the change would start from.
            until: The version of `table`.
            table: The table at `until`.
            why: Why there is no change, shown in the refresh report.
            snapshot_facts: What the metadata says about every row of
                `table`. Default: none.
            schema: The table's schema at `until`. Default: `table`'s.

        Returns:
            The batch.
        """
        return cls(
            start=since,
            end=until,
            snapshot_facts=list(snapshot_facts),
            snapshot=table,
            fallback=why,
            schema=table.schema if schema is None else schema,
        )


class VersionedSource(Protocol):
    """What a pipeline needs of a source: a table with integer versions that
    hands out its snapshot and its change between two versions. Delta and
    Iceberg tables implement it (`sverify.io`).

    Sources you write yourself usually subclass `sverify.io.Source`
    instead, which implements this protocol on top of one `read` method.
    Implement it directly for a table format with metadata facts and a
    change feed; `SourceBatch.from_changes` and `from_snapshot` build what
    `changes` returns.

    Attributes:
        name: The table's name in the plans that read it.
    """

    name: str
    """The table's name in the views that read it."""

    def schema(self) -> pa.Schema:
        """The table's schema at its latest version."""
        ...

    def latest(self) -> int:
        """The table's latest version."""
        ...

    def snapshot(self, version: int | None = None) -> Snapshot:
        """The table at `version`, or at its latest version."""
        ...

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        """The change from version `since` to `until` (default: the latest)."""
        ...


class SchemaError(SverifyError):
    """A source's new schema cannot be read in the old one, and a node
    reading it has a contract that was proved against the old one.

    Raised by `refresh`. A source whose data fits its old schema (added
    columns, widened types) is read in the old schema; otherwise the nodes
    reading it are planned again and recomputed, which a contracted node
    cannot be. Build its nodes again on the new schema, so the contract is
    proved against it. Nothing was applied.
    """

    code = "schema_changed"


def _plain(t: pa.DataType) -> pa.DataType:
    if pa.types.is_large_string(t) or getattr(pa.types, "is_string_view", lambda _: False)(t):
        return pa.string()
    return t


def _widens(old: pa.DataType, new: pa.DataType) -> bool:
    """Every value of `old` is a value of `new` (the type widenings Delta and
    Iceberg allow: wider integers, float to double)."""
    if pa.types.is_integer(old) and pa.types.is_integer(new):
        if pa.types.is_signed_integer(old) and not pa.types.is_signed_integer(new):
            return False
        extra = 0 if pa.types.is_signed_integer(old) == pa.types.is_signed_integer(new) else 1
        return new.bit_width >= old.bit_width + extra
    return pa.types.is_float32(old) and pa.types.is_float64(new)


@dataclass
class SchemaChange:
    """How a source's schema at a new version differs from the one the
    pipeline's views were checked against."""

    added: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    widened: dict[str, str] = field(default_factory=dict)
    """Column -> "int32→int64"."""
    nullable: list[str] = field(default_factory=list)
    """NOT NULL columns that may now be NULL."""
    retyped: dict[str, str] = field(default_factory=dict)

    @staticmethod
    def of(old: pa.Schema, new: pa.Schema) -> SchemaChange:
        out = SchemaChange()
        names = set(new.names)
        out.dropped = [n for n in old.names if n not in names]
        out.added = [n for n in new.names if n not in set(old.names)]
        for f in old:
            if f.name not in names:
                continue
            g = new.field(f.name)
            a, b = _plain(f.type), _plain(g.type)
            if a != b:
                kind = out.widened if _widens(a, b) else out.retyped
                kind[f.name] = f"{a}→{b}"
            if not f.nullable and g.nullable:
                out.nullable.append(f.name)
        return out

    def __bool__(self) -> bool:
        return bool(self.added or self.dropped or self.widened or self.nullable or self.retyped)

    @property
    def compatible(self) -> bool:
        """The old schema can hold the new data, if its values fit: nothing
        the views read was dropped or retyped."""
        return not self.dropped and not self.retyped

    def explain(
        self, t: str, start: int, end: int, views: Sequence[str], requires: Sequence[Condition]
    ) -> list[str]:
        """What changed that the contracts of `views` cannot follow, column by
        column, with the version and what to do."""
        when = f"at v{end}" if end == start + 1 else f"between v{start} and v{end}"
        who = " and ".join(f"`{v}`" for v in views)
        out = []
        for c in self.nullable:
            stated = [label(r) for r in requires if c in label(r)]
            need = f"requires {', '.join(stated)}" if stated else "was proved with it NOT NULL"
            out.append(
                f"`{t}.{c}` became nullable {when}, and the new rows have NULLs in it; {who} "
                f"{need}. Fix the upstream, or handle NULLs in {who} (e.g. `.fill_null(0)`) "
                "and relax `requires`."
            )
        out += [
            f"`{t}.{c}` was dropped {when}; {who} reads it. Restore it upstream, or change "
            f"{who} not to read it."
            for c in self.dropped
        ]
        out += [
            f"`{t}.{c}` changed type {when} ({change}); {who} was proved for the old type. "
            f"Fix the upstream, or cast it in {who} and state the contract for the new type."
            for c, change in self.retyped.items()
        ]
        return out

    def __str__(self) -> str:
        parts = []
        if self.added:
            parts.append(f"added {', '.join(self.added)}")
        if self.dropped:
            parts.append(f"dropped {', '.join(self.dropped)}")
        parts += [f"widened {c} {t}" for c, t in self.widened.items()]
        if self.nullable:
            parts.append(f"{', '.join(self.nullable)} now nullable")
        parts += [f"retyped {c} {t}" for c, t in self.retyped.items()]
        return "; ".join(parts)


def _conform(table: pa.Table, schema: pa.Schema) -> pa.Table:
    """`table` (a new schema) in the old `schema`: added columns left out,
    widened columns cast back. Raises if a value does not fit (a NULL in a NOT
    NULL column, a number out of range)."""
    cols = []
    for f in schema:
        col = table.column(f.name)
        if not f.nullable and col.null_count:
            raise ValueError(f"{col.null_count} NULL(s) in column {f.name}, NOT NULL before")
        back = to_schema(table.select([f.name]), pa.schema([f])).column(0)
        _check_fits(col, back, f)
        cols.append(back)
    return pa.Table.from_arrays(cols, schema=schema)


def _with_added(old: pa.Schema, new: pa.Schema) -> pa.Schema:
    """`old` with the columns that `new` adds, in the order of `new`, as a restarted job reads
    them. They may be NULL: a row held before has no value in them."""
    return pa.schema(
        [old.field(f.name) if f.name in old.names else f.with_nullable(True) for f in new]
    )


def _bucket_range(r: Any, keys: pa.Table) -> tuple[Any, Any, Any] | None:
    """The touched buckets' range, `r` and its ends, for a recompute that
    reads only that range; None where there is no bucket key, a key is
    NULL, or the last bucket ends past the calendar's last day or the key's
    integer type (#4319): the recompute then reads every row."""
    if r is None or keys.column(r.key).null_count:
        return None
    b = keys.column(r.key)
    try:
        end = _call("max", b).as_py() + r.width
        pa.scalar(end, b.type)  # the range is written as a column of this type
    except (OverflowError, pa.ArrowInvalid):
        return None
    return r, _call("min", b).as_py(), end


def _check_fits(col: pa.ChunkedArray, back: pa.ChunkedArray, f: pa.Field) -> None:
    """Raise if `back`, `col` cast to field `f`, is not what `col` held:
    Arrow's safe cast rounds a double to a float without a word (G38, #5698),
    also inside a list, a struct or a map (#6581)."""
    if col.type == f.type:
        return
    for was, now in zip(_leaves(col), _leaves(back), strict=True):
        if was.type == now.type or not pa.types.is_floating(now.type):
            continue
        if (value := _rounded(was, now)) is not None:
            raise ValueError(f"{misfit(f)}: {value}")


def _leaves(col: pa.ChunkedArray) -> list[pa.ChunkedArray]:
    """The columns of plain values that `col` holds: itself, or what is in its lists,
    structs and maps, without what lies under a NULL."""
    t = col.type
    if pa.types.is_map(t):
        entry = pa.struct([t.key_field, t.item_field.with_nullable(True)])
        col, t = col.cast(pa.list_(entry)), pa.list_(entry)
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        return _leaves(pa.chunked_array([c.flatten() for c in col.chunks], t.value_type))
    if pa.types.is_struct(t):
        return [
            leaf
            for i, f in enumerate(t)
            for leaf in _leaves(pa.chunked_array([c.flatten()[i] for c in col.chunks], f.type))
        ]
    return [col]


def _rounded(col: pa.ChunkedArray, back: pa.ChunkedArray) -> float | None:
    """The first value of `col` that `back`, `col` cast to a narrower float, doesn't give
    again, NaN for NaN and NULL for NULL; None where it gives each."""
    again = back.cast(col.type)
    nan = _call("and", _call("is_nan", again), _call("is_nan", col))
    same = _call("or", _call("equal", again, col), nan)
    at = same.index(False).as_py()  # NULLs skipped
    return None if at < 0 else col[at].as_py()


def _facts_within(facts: Sequence[Fact], names: Sequence[str]) -> list[Fact]:
    """The facts that only mention columns in `names`."""
    keep = set(names)
    out = []
    for f in facts:
        try:
            cols = {
                c.name for c in sg.parse_one(f.condition, read="postgres").find_all(sg.exp.Column)
            }
        except Exception:
            continue
        if cols <= keep:
            out.append(f)
    return out


def _refuse_schema(plan: str, tables: Mapping[str, pa.Table], source: str | None = None) -> None:
    """Refuse rows of `tables` that differ from the schema `plan` was verified
    for (`sverify._run_schema`): a NULL in a non-null column, a changed type, an
    integer outside its declared width (D46)."""
    _refuse_unlike(table_problems(json.loads(plan), tables), source)


def _refuse_nulls(t: str, rows: pa.Table, stated: pa.Schema) -> None:
    """Refuse `rows` of source `t` with a NULL in a column that the source itself, by its
    schema `stated`, calls NOT NULL (#6661), as a new node over them does."""
    counts = [(f.name, rows.column(f.name).null_count) for f in stated if not f.nullable]
    if bad := "; ".join(null_message(c, n) for c, n in counts if n):
        _refuse_unlike([f"table {t} differs from the schema the source states: {bad}"], t)


def _refuse_unlike(bad: Sequence[str], source: str | None) -> None:
    if bad:
        raise PreconditionError(
            "; ".join(bad)
            + ": refused before the run. Declare the column as it is in the transform "
            "(a wider integer type for a value outside the width), or fix the source",
            source=source,
        )


MEANING_CHANGES: tuple[str, ...] = (
    *("D71", "D74", "#3072", "#3920"),  # through 0.11.0
    *("D57", "#4491", "#4441", "#4863"),
    "#5538",
    "#5543",
    "#5504",
    "#5678",
    "#6056",  # in 0.12.2: an entry that no release has goes after it on every branch
    "#5996",
    "#5801",
    "#5807",
    "#5870",
    "#5677",
    "#5794",
    "#6578",  # and #6595: both of its tests ship in one release, else each needs an entry
    "#6605",
    "#6612",
    "#6816",
)
"""The changes that make an unchanged plan compute another result than before,
one entry per change, in the order they landed: `"D53"` for a decision that
changes a value of the portable semantics or narrows what it allows (its section in
`docs/decisions.md` says `Recomputes sinks: yes`), `"#1702"` for the fix of a
wrong result of a lowering or a shim. A decision that only opens a choice
leaves the stored rows among the allowed results and is not recorded. The
record is hashed into `plan_digest`, so a sink written before one of these
changes is recomputed, and a refresh says which change did it
(`tests/test_plan_digest.py` checks the record against the decisions). Append
an entry with its fix, never before it, in the same order on every branch; two
changes in different releases give different digests. An entry with a test in
`MEANING_TESTS` is narrow (ruling 544): it is hashed into the digest of the
plans that it can move, and every other sink resumes (`changes_of`). One
without a test has every sink computed again."""

BEFORE_NARROW = 8
"""The entries of `MEANING_CHANGES` that are in every stored digest, since they
landed before an entry could be narrow, and so stay in every digest. The tests
of the last four decide only whether a node resumes unchecked on a record of
0.11 or earlier (`IncrementalView._resumes_unchecked`)."""


def _calls(*names: str) -> Callable[[Any], bool]:
    """Whether a plan's canonical form calls one of the functions `names`."""
    return lambda plan: any(n.get("functionReference") in names for n in objects(plan))


def _reads_type(plan: Any, kind: str) -> bool:
    """Whether a plan's canonical form names the type `kind` anywhere, a read's schema too."""
    return any(kind in n for n in objects(plan))


def _casts_to(plan: Any, kind: str) -> bool:
    """Whether a plan's canonical form casts anything but a constant to `kind`."""
    casts = [n["cast"] for n in objects(plan) if "cast" in n]
    return any(kind in c["type"] and "literal" not in c["input"] for c in casts)


# The test of #5543, frozen once released (`MEANING_TESTS`). The fix changes how
# `--write-engine` reads `+`, `-`, `*` and a negation without an output type. A run reads a plan
# that way only for an aggregate or a window (`engine_plan`), and the two readings differ only
# where an operand is an integer of 8, 16 or 32 bits. The test says no only where each operand
# is shown to be none, in the four cases of `_shown_wide`; it doesn't repeat the parser's rule
# for widths.
_BARE = ("add", "subtract", "multiply", "negate")
_WIDE = ("i64", "fp32", "fp64", "decimal", "date", "precisionTimestamp", "precisionTimestampTz")
_INTERVALS = ("intervalDayToSecond", "intervalYearToMonth")
_VALUES = frozenset(("literal", "selection", "scalarFunction", "cast", "ifThen"))


def _shown_wide(value: Any, columns: Sequence[Any]) -> bool:
    """Whether an operand is plainly no narrow integer, over a relation whose first columns
    have the types `columns`."""
    match value:
        case {"literal": {"null": of}} | {"literal": of}:  # it states its type
            return any(k in of for k in (*_WIDE, *_INTERVALS))
        case {"cast": {"type": of}}:  # its target is its type
            return any(k in of for k in _WIDE)
        case {"selection": {"directReference": {"structField": of}, "rootReference": _}}:
            at = of.get("field", 0)  # the table's schema states it
            return "child" not in of and at < len(columns) and any(k in columns[at] for k in _WIDE)
    return False


def _table_columns(rel: Any) -> Sequence[Any]:
    """The types of a relation's columns where it is a table, or a filter of one, which keeps
    its columns; none for any other, whose columns count as unknown. So do those of a read or a
    filter that selects or reorders its columns (`projection`, `common`): the mapping isn't
    followed."""
    while "filter" in rel and "common" not in rel["filter"]:
        rel = rel["filter"]["input"]
    read = rel.get("read", {})
    if read and read.keys() <= {"baseSchema", "namedTable"}:
        return read["baseSchema"]["struct"]["types"]
    return ()


def _with_columns(
    plan: Any, columns_of: Callable[[Any], Sequence[Any]]
) -> Iterator[tuple[dict[str, Any], Sequence[Any]]]:
    """Each object of a plan's canonical form, with the columns that `columns_of` gives for the
    relation that its expressions read. It keeps a stack of its own: a plan nests as deep as the
    query's longest chain of `OR`."""
    todo: list[tuple[Any, Sequence[Any]]] = [(plan, ())]
    while todo:
        node, columns = todo.pop()
        if isinstance(node, list):
            todo += [(n, columns) for n in node]
        if not isinstance(node, dict):
            continue
        yield node, columns
        under = node.get("input")
        if isinstance(under, dict) and not under.keys() & _VALUES:  # a relation, not a cast
            todo.append((under, ()))
            columns = columns_of(under)
            node = {k: v for k, v in node.items() if k != "input"}
        todo += [(v, () if k == "subquery" else columns) for k, v in node.items()]


def _may_read_narrow(plan: Any) -> bool:
    """Whether a bare call of `_BARE` in a plan's canonical form may have a narrow operand."""
    for node, columns in _with_columns(plan, _table_columns):
        call = node.get("scalarFunction", {})
        bare = call.get("functionReference") in _BARE and "outputType" not in call
        if bare and not all(_shown_wide(a.get("value"), columns) for a in call["arguments"]):
            return True
    return False


# The test of #5504, frozen once released (`MEANING_TESTS`). The fix changes how the SQL writer
# types a `CASE`, `greatest` or `least`, and each place it changes asks first whether a value is
# only `NULL` (`_only_null` in `sql/core/_base.py`). So a plan without such a value, at any
# position, keeps its text. With one, the text stays where the `NULL` has the type of every other
# value, so the test works out the types it can and says yes where they differ or one is unknown.
# It leaves out two `NULL`s of a `CASE`. One written as a text, boolean, date or timestamp states
# the type of the whole `CASE`, since only numbers mix. And one written as a bare BIGINT, where the
# checker knew no type, was read with the first value's type if that is one of these (`IN`).
# Neither holds beside a column of nothing but `NULL`s.
def _branches(e: Any) -> list[Any] | None:
    """The values that a `CASE`, `greatest` or `least` gives one of; None for another node."""
    if "ifThen" in e:
        clauses = e["ifThen"]
        otherwise = clauses.get("else", {"literal": {"null": {}}})
        return [*(c["then"] for c in clauses["ifs"]), otherwise]
    f = e.get("scalarFunction", {})
    if f.get("functionReference") in ("greatest", "least"):
        return [a["value"] for a in f["arguments"]]
    return None


_DEEP = 50  # levels of an expression that the test reads, so no answer depends on the call stack


class _TooDeep(Exception):
    pass


def _only_nulls(e: Any, level: int = 0) -> bool:
    """Whether an expression gives nothing but `NULL`."""
    if level > _DEEP:
        raise _TooDeep
    if "cast" in e:
        return _only_nulls(e["cast"]["input"], level + 1)
    if (values := _branches(e)) is not None:
        return all(_only_nulls(v, level + 1) for v in values)
    return "null" in e.get("literal", {})


_STATED = ("string", "bool", "date", "precisionTimestamp", "precisionTimestampTz")


def _folds_to_null(e: Any) -> bool:
    """Whether an expression reads no column and holds a `NULL`: the writer computes such a one,
    so `NULL + 1` is a `NULL` too."""
    todo, null = [e], False
    while todo:
        node = todo.pop()
        if isinstance(node, dict):
            if "selection" in node or "subquery" in node:
                return False
            null |= "null" in node.get("literal", {})
        if isinstance(node, dict | list):
            todo += node.values() if isinstance(node, dict) else node
    return null


_INTEGERS = ("i8", "i16", "i32", "i64")
_COUNTS = ("count", "row_number", "rank", "dense_rank", "ntile")
_PICKS = ("max", "min", "lag", "lead", "first_value", "last_value", "nth_value")


def _type_name(of: Any) -> Any:
    """A type or a literal as a name, None for one that the test doesn't know. An integer's width
    doesn't count: the writer doesn't type it."""
    if any(k in of for k in _INTEGERS):
        return "i64"
    if "decimal" in of:
        return of["decimal"].get("precision"), of["decimal"].get("scale", 0)
    if "boolean" in of:  # a literal
        return "bool"
    return next((k for k in ("fp64", *_STATED) if k in of), None)


def _type_of(value: Any, columns: Sequence[Any], level: int = 0) -> Any:
    """The type that the SQL writer takes for an expression or measure over columns of the types
    `columns`; None where the test can't tell (for a window's sum of decimals the writer takes
    the type of what it adds)."""
    if level > _DEEP:
        return None
    if (values := _branches(value)) is not None:
        types = [_type_of(v, columns, level + 1) for v in values if not _only_nulls(v)]
        if "null" in types:  # a column of `NULL`s (`_column_type`), which may type this one too
            return "null"
        return types[0] if len(set(types)) == 1 else None
    match value:
        case {"literal": {"null": of}} | {"literal": of} | {"cast": {"type": of}}:
            return _type_name(of)
        case {"selection": {"directReference": {"structField": field}, "rootReference": _}}:
            at = field.get("field", 0)
            return columns[at] if "child" not in field and at < len(columns) else None
        case {"scalarFunction": {"outputType": of}}:
            return _type_name(of)
        case {"scalarFunction": f} | {"windowFunction": f} | {"measure": f}:
            name = f["functionReference"]
            types = [_type_of(a["value"], columns, level + 1) for a in f.get("arguments", ())]
        case _:
            return None
    if name in _COUNTS:
        return "i64"
    if "null" in types:
        return "null"
    if name in ("add", "subtract", "multiply", "divide", "negate") and "fp64" in types:
        return "fp64"
    if not types or None in types or len(set(types)) > 1:
        return None
    if name in _PICKS:
        return types[0]
    if name in ("add", "subtract", "multiply", "negate", "sum") and types[0] in ("i64", "fp64"):
        return types[0]
    if "measure" in value and name == "sum" and isinstance(types[0], tuple):
        return min(types[0][0] + 10, 38), types[0][1]
    return "fp64" if name == "avg" and types[0] in ("i64", "fp64") else None


def _column_type(e: Any, columns: Sequence[Any]) -> Any:
    """`_type_of` for a relation's column: `"null"` for one of nothing but `NULL`s, which the
    writer and the checker may type differently."""
    return "null" if _only_nulls(e) or _folds_to_null(e) else _type_of(e, columns)


def _columns_of(rel: Any, known: dict[int, list[Any]]) -> list[Any]:
    """The types of a relation's columns, as `_type_of` gives them, `[]` where the test can't tell
    how many there are. `known` holds the relations below that it has seen."""
    todo = [rel]
    while todo:
        kind, of = next(iter(todo[-1].items()))
        inputs = [of[k] for k in ("input", "left", "right") if k in of] + of.get("inputs", [])
        if missing := [r for r in inputs if id(r) not in known]:
            todo += missing
            continue
        below = [known[id(r)] for r in inputs]
        types: list[Any] = []
        if kind == "read":
            types = [_type_name(t) for t in of["baseSchema"]["struct"]["types"]]
        elif kind in ("filter", "sort", "fetch"):
            types = below[0]
        elif kind == "project" and below[0]:
            types = [*below[0], *(_column_type(e, below[0]) for e in of["expressions"])]
        elif kind == "aggregate" and len(of["groupings"]) <= 1:
            given = (*of["groupingExpressions"], *of.get("measures", ()))
            types = [_column_type(e, below[0]) for e in given]
        elif kind == "set" and all(below):
            types = [ts[0] if len(set(ts)) == 1 else None for ts in zip(*below, strict=False)]
        elif kind == "join" and of.get("type") in ("JOIN_TYPE_LEFT_SEMI", "JOIN_TYPE_LEFT_ANTI"):
            types = below[0]
        elif all(below) and (kind == "cross" or of.get("type") in _BOTH_SIDES):
            types = [t for side in below for t in side]
        if types and "emit" in (common := of.get("common", {})):
            types = [types[i] for i in common["emit"]["outputMapping"]]
        known[id(todo.pop())] = types
    return known[id(rel)]


_BOTH_SIDES = tuple(f"JOIN_TYPE_{side}" for side in ("INNER", "LEFT", "RIGHT", "OUTER"))


def _null_types_its_value(plan: Any) -> bool:
    """Whether a value beside a `NULL` in a `CASE`, `greatest` or `least` may have had the type of
    the `NULL`."""
    try:
        return _some_types_differ(plan)
    except _TooDeep:
        return True


def _some_types_differ(plan: Any) -> bool:
    known: dict[int, list[Any]] = {}
    for node, columns in _with_columns(plan, lambda rel: _columns_of(rel, known)):
        if (values := _branches(node)) is not None:
            types = [_type_of(v, columns) for v in values]
            if types[0] in (None, "null") or len(set(types)) > 1:
                for v, of in zip(values, types, strict=True):
                    if not (_only_nulls(v) or _folds_to_null(v)):
                        continue
                    by_first = of == "i64" and "literal" in v and v is not values[0]
                    stated = of in _STATED or (by_first and types[0] in _STATED)
                    stated &= "null" not in types
                    if "ifThen" not in node or not v.keys() & {"literal", "cast"} or not stated:
                        return True
    return False


def _named(node: Any, *names: str) -> bool:
    """Whether a read's schema or a plan's root names a column as one of `names`, in any case."""
    return any(isinstance(n, str) and n.lower() in names for n in node.get("names", ()))


# The test of #5678, frozen once released (`MEANING_TESTS`). A refresh that kept a state per
# group, or a count per key of a semi join, held each decimal at Ibis's type. It has too few
# places in two operations: a product has the sum of its factors' scales, where Ibis takes the
# larger, and a remainder with a constant on the left has the constant's too, where Ibis takes
# the column's. Every other operation's scale is right given its operands'. So the test looks
# for a product of two decimals that both have decimal places, or a remainder (`_rounds`), in
# or below the relation with that state (`_kept_per_key`). It leaves out what no table held at
# Ibis's type: an operation under a cast, which states its type (one that Ibis drops is not in
# the plan, #5686), in a filter or a measure's, and in a `count`. An `avg` had a product's own
# type, under the functions that a run of 0.12.1 showed right (`_AVERAGED_RIGHT`).
_AVERAGED_RIGHT = frozenset(
    {"avg", "multiply", "add", "subtract", "negate", "abs", "divide", "least", "greatest"}
    | {"equal", "lt", "is_null", "and", "or", "not"}
)


def _kept_per_key(plan: Any) -> Any:
    """The relation of a plan that a refresh may keep a state per group or key of: a grouped
    aggregate, a `DISTINCT` or a semi join under filters, sorts and projections, over rows
    without an aggregate, since those have delta rules; None for another plan."""
    rel = plan["relations"][0]["root"]["input"]
    while of := next((rel[k] for k in ("project", "filter", "sort", "fetch") if k in rel), None):
        rel = of["input"]
    if "aggregate" in rel:
        keyed, inputs = rel["aggregate"]["groupingExpressions"], rel["aggregate"]["input"]
    else:
        join = rel.get("join", {})
        keyed = join.get("type") in ("JOIN_TYPE_LEFT_SEMI", "JOIN_TYPE_LEFT_ANTI")
        inputs = join
    return rel if keyed and not any("aggregate" in n for n in objects(inputs)) else None


def _keeps_a_product(plan: Any) -> bool:
    """Whether a refresh may have held a product or a remainder of decimals at a type with too
    few decimal places."""
    if not _reads_type(plan, "decimal") or (rel := _kept_per_key(plan)) is None:
        return False
    apart: set[int] = set()
    for node in objects(rel):
        measure = node.get("measure", {})
        of = measure.get("functionReference")
        right = of == "count" or (
            of == "avg"
            and all(n.get("functionReference", of) in _AVERAGED_RIGHT for n in objects(measure))
        )
        for e in (
            node.get("cast"),
            node.get("filter") if measure else node.get("filter", {}).get("condition"),
            measure if right else None,
        ):
            if e and not any("subquery" in n for n in objects(e)):
                apart.update(id(n) for n in objects(e))
    known: dict[int, list[Any]] = {}
    for node, columns in _with_columns(rel, lambda of: _columns_of(of, known)):
        if id(node) in apart or not _rounds(call := node.get("scalarFunction", {})):
            continue
        places = [_may_have_places(_type_of(a["value"], columns)) for a in call["arguments"]]
        if all(places) or (call["functionReference"] == "modulus" and any(places)):
            return True
    return False


def _rounds(call: Any) -> bool:
    """Whether Ibis may give a call too few places: a product, or a remainder with a constant
    on the left or a product in it."""
    if call.get("functionReference") != "modulus":
        return call.get("functionReference") == "multiply"
    left, right = (a["value"] for a in call["arguments"])
    return any("literal" in n for n in objects(left)) or any(
        n.get("functionReference") == "multiply" for side in (left, right) for n in objects(side)
    )


def _may_have_places(of: Any) -> bool:
    """Whether a type as `_type_of` gives it may be a decimal with decimal places."""
    return of[1] > 0 if isinstance(of, tuple) else of in (None, "null")


# The test of #6056, frozen once released (`MEANING_TESTS`). The SQL writer took a double constant
# for an integer, and so a `SUM` over a column that holds one for an integer sum. The test says no
# without a `sum`, and where no double constant can give a column its type. One can't in two
# places: as an operand of a call that gives a double or a boolean whatever its operands
# (`_OWN_TYPE`), and beside a value that the writer knew as a double and took the type from
# (`_beside_a_double`), as in `coalesce(x, 0.0)`.
_OWN_TYPE = frozenset(
    ("add", "subtract", "multiply", "divide", "modulus", "power")
    + ("equal", "not_equal", "lt", "lte", "gt", "gte", "is_not_distinct_from")
)


def _sums_a_constant(plan: Any) -> bool:
    """Whether a plan has a `sum` and a double constant that may give a column its type."""
    if not _calls("sum")(plan):
        return False
    apart: set[int] = set()
    known: dict[int, list[Any]] = {}
    for node, columns in _with_columns(plan, lambda rel: _columns_of(rel, known)):
        if node.get("functionReference") in _OWN_TYPE:
            apart.update(id(a["value"]) for a in node.get("arguments", ()))
        elif (values := _branches(node)) is not None and _beside_a_double(node, values, columns):
            apart.update(map(id, values))
    return any(
        ("fp64" in c or any("fp64" in v for v in objects(c.get("list", {})))) and id(n) not in apart
        for n in objects(plan)
        if (c := n.get("literal")) is not None
    )


def _beside_a_double(node: Any, values: Sequence[Any], columns: Sequence[Any]) -> bool:
    """Whether the writer took the type of a `CASE`, `greatest` or `least` from a double among
    its `values` that is no constant: a column or a call of `_OWN_TYPE`. Of two constants in a
    `greatest`, it took the type first."""
    if "ifThen" not in node and sum("literal" in v for v in values) > 1:
        return False
    return any(
        ("selection" in v or v.get("scalarFunction", {}).get("functionReference") in _OWN_TYPE)
        and _type_of(v, columns) == "fp64"
        for v in values
    )


MEANING_TESTS: dict[str, Callable[[Any], bool]] = {
    # `Expr.absOf`, the value at a zero, which only `abs` is read as (#3774).
    "D57": _calls("abs"),
    # The pattern the Spark writer gives RLIKE, written for `regexp_match` alone.
    "#4491": _calls("regexp_match"),
    # `log(+inf, +inf)`: `logb?` alone changed.
    "#4441": _calls("logb"),
    # The statistics an engine may give as NaN: the writers' `clamp_stat` sites.
    "#4863": _calls("variance", "std_dev", "covar_samp", "covar_pop", "corr"),
    # The fix writes the cast of a float32 to DOUBLE, which the SQL left out. Without such a
    # cast in the plan no text changes, and without a float32 it changes no value: a double's
    # cast to DOUBLE is the double. A constant's cast was written before.
    "#5538": lambda plan: _reads_type(plan, "fp32") and _casts_to(plan, "fp64"),
    # See `_shown_wide`: arithmetic read a second time, with an operand that may be narrow.
    "#5543": lambda plan: (
        any(_reads_type(plan, k) for k in _SHIMMED_KEYS)
        and any(_reads_type(plan, k) for k in ("i8", "i16", "i32"))
        and _may_read_narrow(plan)
    ),
    # See `_branches`: a value that had the type of a `NULL` beside it.
    "#5504": _null_types_its_value,
    # See `_keeps_a_product`: a product of decimals that a refresh rounded.
    "#5678": _keeps_a_product,
    # See `_sums_a_constant`: a sum of a double constant's column, rounded to an integer.
    "#6056": _sums_a_constant,
    # Polars divided a double by one value through its reciprocal, in the last digits another
    # quotient. A plan doesn't show which divisors are held as one value, so any division counts,
    # and a sink that another engine wrote last may still hold Polars's quotients. A division of
    # integers casts them to DOUBLE, and one of decimals alone names no such type. These two
    # window functions divide by the size of a partition, one value where there is one (#6039).
    "#5996": lambda plan: (
        (_calls("divide")(plan) and _reads_type(plan, "fp64"))
        or _calls("percent_rank", "cume_dist")(plan)
    ),
    # DuckDB found a sink's rows to delete by columns of these names beside the sink's own. The
    # root names those; no other column was read with a position.
    "#5801": lambda plan: any(
        _named(n["root"], "__sverify_file", "__sverify_pos") for n in objects(plan) if "root" in n
    ),
    # The query knows (`known_changes`): a name from a middle step isn't in the plan.
    "#5807": lambda plan: False,
    "#5870": lambda plan: False,  # the same
    # The sources know (`known_changes`): a source's `where` is no part of the plan.
    "#5677": lambda plan: False,
    "#5794": lambda plan: False,  # the same: which table format a source reads
    "#6578": lambda plan: False,  # the same, and for #6595 the view's columns
    # Polars dropped the rows of a relation without columns. Only a read is ever written as
    # one, where the query uses no column of the table; a plan that kept a column was right.
    "#6605": lambda plan: any(
        "namedTable" in r and not r.get("baseSchema", {}).get("struct", {}).get("types")
        for n in objects(plan)
        if isinstance(r := n.get("read"), dict)
    ),
    "#6612": lambda plan: False,  # the same as #5677: what a source's `where` names
    # Polars read a `TIME` constant in a constant list or struct as a thousandth of it. Such a
    # constant names the type inside the list's, and no other plan was written with one.
    "#6816": lambda plan: any(
        "precisionTime" in part
        for n in objects(plan)
        for key in ("list", "struct")
        if key in (n.get("literal") or {})
        for part in objects(n["literal"][key])
    ),
}
"""For an entry of `MEANING_CHANGES`, whether it can move the result of a plan,
given in its canonical form (`_canonical`): False only where it cannot. It
counts every function the change can move, also one that the model or a
writer computes through the changed one, with one line of reason. An entry
without a test moves every plan, the safe default. A test is fixed once
released: a yes that became a no would give a stored node a digest that no
prefix of its changes has. A correction is a new entry with its own test
(ruling 544 R3; `tests/test_plan_digest.py` pins the answers). No engine is
part of a test, since it is hashed into the plan's digest: the engines whose
results a fix changed are in `MEANING_ENGINES`."""

MEANING_ENGINES: dict[str, tuple[str, ...]] = {
    "#5996": ("polars",),
    "#6605": ("polars",),
    "#6816": ("polars",),
}
"""For an entry of `MEANING_CHANGES`, the engines whose results its fix changed;
one that isn't listed changed every engine's. A view that runs on another
engine now resumes across the entry (`IncrementalView._as_now`, ruling 574,
amendment C). The engine that wrote a sink isn't asked: a record names only
the last one, and a determined view resumes across engines
(`IncrementalView._engine_change`)."""


KNOWABLE = ("#5801", "#5807", "#5870", "#5677", "#5794", "#6578", "#6612")
"""The entries of `MEANING_CHANGES` that can move a node whose plan doesn't show it: its
query or its sources do (`known_changes`, ruling 544 A2). They are in the digest of such a
node as if the plan's test had said yes."""


def known_changes(
    query: ir.Table | str, sources: Iterable[Any], tables: Iterable[pa.Schema] | None = None
) -> tuple[str, ...]:
    """The entries of `KNOWABLE` that can move `query` over `sources`: one of them is partitioned
    by a column `file` in any case, which DuckDB read as NULL or as the file's path (#5801; a
    record names only the last engine, so any engine's counts); or a step of the query has a
    column with the name of a range's bound (#5807); or a source has a `where`, which is read in
    UTC on every path since #5677; or a source is an Iceberg table and a table of the query has
    a list or map of structs, whose NULL was read as an empty one (#5794), whether the view
    reads that column or not, or a struct in two of them, whose fields were read by name after a
    rename (#6578); or the view has a column that an `IcebergSink` stored with a NULL for a
    field, whatever sink it has (#6595): for a text, whose columns aren't known before it runs,
    a table of `tables`, which it reads; or a source's `where` has a name that some paths read
    as a column of the table `t` (#6612). The names that this release gives the bounds wouldn't
    do: it may keep a view by another strategy, with no bounds, than the release that stored the
    rows did. Nor would today's choice of the count per key for a step's column `__weight`,
    which stood for the change's weight (#5870)."""
    sources = tuple(sources)  # read twice
    columns = (c for s in sources for c in getattr(s, "_partitioned_by", tuple)())
    file = any(c.lower() == "file" for c in columns)
    weight = any(c.lower() == WEIGHT for c in _step_names(query))
    where = any(_has_where(s) for s in sources)
    iceberg = any(getattr(s, "_by_pyiceberg", False) for s in sources)
    lists = _lists_around_a_struct(query) if iceberg else 0
    found = {
        "#5801": file,
        "#5807": _touched.names_a_bound(query),
        "#5870": weight,
        "#5677": where,
        "#5794": lists > 0,
        "#6578": lists > 1 or _loses_a_name(query, tables),
        "#6612": any(_has_where(s) and _names_a_table(s._given) for s in sources),
    }
    return tuple(c for c in KNOWABLE if found[c])


def _has_where(source: Any) -> bool:
    """Whether a source has a `where` of its own. A `where` is read in UTC on every path now
    (ruling 581, #5677) and was read in the host's zone on some before: it means something
    else, and a source's `where` is no part of the plan. A plain test on the source's
    definition: it looks at no earlier session's zone, record or stored rows."""
    return getattr(source, "_given", None) is not None


def _names_a_table(where: str) -> bool:
    """Whether a name in `where` has a part `t` before its last, or can't be told. `t` was the
    name of the source's rows on some paths, so `t.id` was the table's column `id` there and
    not the field of a column `t`, or of a lambda's or comprehension's variable `t`."""
    names = qualified_names(where, variables=True)
    return names is None or any("t" in map(str.lower, name[:-1]) for name in names)


def _structs(t: dt.DataType, lists: int = 0) -> Iterator[tuple[int, dt.Struct]]:
    """The structs in `t`, each with the lists and maps around it that are right inside each
    other. A map's key counts as two: pyiceberg goes by name in it at once."""
    if isinstance(t, dt.Struct):
        yield lists, t
        for inside in t.values():
            yield from _structs(inside)
    elif isinstance(t, dt.Map):
        yield from _structs(t.value_type, lists + 1)
        yield from _structs(t.key_type, 2)
    elif isinstance(t, dt.Array):
        yield from _structs(t.value_type, lists + 1)


def _lists_around_a_struct(query: ir.Table | str) -> float:
    """The most lists and maps, each right inside the last, that a table which `query` reads has
    around a struct; infinite for a text, whose tables aren't known here."""
    if isinstance(query, str):
        return math.inf
    tables = query.op().find(ops.PhysicalTable)
    types = (t for table in tables for t in table.schema.types)
    return max((lists for t in types for lists, _struct in _structs(t)), default=0)


def _loses_a_name(query: ir.Table | str, tables: Iterable[pa.Schema] | None) -> bool:
    """Whether a column of the view has a struct in two lists or maps with a field whose name
    pyiceberg changes in a file: it isn't of letters, digits and underscores, or starts with a
    digit (#6595). A text has no struct that isn't in a table it reads, since a query can't build
    one: whether one of `tables` has such a column, and true where they aren't known. This asks
    nothing of pyiceberg: the answer is in stored digests, and is the same with any release."""

    def kept(name: str) -> bool:  # as pyiceberg's `make_compatible_name`
        first, *rest = name or " "
        return (first.isalpha() or first == "_") and all(c.isalnum() or c == "_" for c in rest)

    if not isinstance(query, str):
        types = [*query.schema().values()]
    elif tables is None:
        return True
    else:
        types = [t for table in tables for t in ibis_schema(table).values()]
    found = (x for t in types for x in _structs(t))
    return any(lists > 1 and not all(map(kept, struct.keys())) for lists, struct in found)


def _knowable() -> Iterator[tuple[str, ...]]:
    """What a node may know: each choice of `KNOWABLE`."""
    sizes = range(1 + len(KNOWABLE))
    return itertools.chain.from_iterable(itertools.combinations(KNOWABLE, n) for n in sizes)


def same_plan(recorded: str, plan: str, semantics: str) -> bool:
    """Whether `recorded` is today's digest of `plan`, whatever the view knew."""
    may = dict.fromkeys(changes_of(plan, k) for k in _knowable())
    return any(recorded == plan_digest(plan, changes, semantics) for changes in may)


def unseen_changes(
    recorded: str, plan: str, semantics: str, known: tuple[str, ...] = ()
) -> tuple[str, ...] | None:
    """The entries of `MEANING_CHANGES` that landed after a sink wrote the
    digest `recorded` of `plan`; None where it is another plan's digest, or
    another semantics'. Only those that are in the digest of the view, which
    knows `known` (`changes_of`). The view that wrote the record may have
    known others, such as a source's partition columns before a change of them.
    The plan is the recorded one also where its tables have gained columns
    since that it doesn't read (`_before_added`)."""
    return _unseen_changes(recorded, plan, semantics, MEANING_CHANGES, known)


@functools.lru_cache(maxsize=64)
def _unseen_changes(
    recorded: str, plan: str, semantics: str, changes: tuple[str, ...], known: tuple[str, ...]
) -> tuple[str, ...] | None:
    for form in itertools.chain([plan], _before_added(plan)):
        shown = _changes_of(form, changes, ())
        may = [tuple(c for c in changes if c in shown or c in k) for k in (known, *_knowable())]
        # The choices share their first entries: each digest is computed once.
        for held in dict.fromkeys(m[:k] for m in may for k in range(len(m), -1, -1)):
            if recorded == plan_digest(form, held, semantics):
                return tuple(c for c in may[0] if c not in held)
    return None


ADDED = 256
"""About how many ways to leave out unread columns `_before_added` tries."""


def _before_added(plan: str) -> Iterator[str]:
    """The forms `plan` had before its tables gained last columns that it
    doesn't read, those with the fewest left out first (#5793, ruling 566 R2).
    A plan's digest holds every column of the tables it reads."""
    p = json.loads(plan)
    unread = unread_last(p)
    most = int(ADDED ** (1 / max(1, len(unread))))
    ways = itertools.product(*(range(min(n, most) + 1) for n in unread.values()))
    for way in sorted(ways, key=sum):
        if not any(way):
            continue
        for bare in (True, False):
            if (
                form := without_last(p, dict(zip(unread, way, strict=True)), bare=bare)
            ) is not None:
                yield json.dumps(form)


def changes_of(plan: str, known: tuple[str, ...] = ()) -> tuple[str, ...]:
    """The entries of `MEANING_CHANGES` that the digest of a view of `plan` holds, in their
    order: those from before entries could be narrow, and of the later ones each that can move
    the plan, or that the view knows (`known`)."""
    return _changes_of(plan, MEANING_CHANGES, known)


def _changes_of(plan: str, changes: tuple[str, ...], known: tuple[str, ...]) -> tuple[str, ...]:
    held = _moving(plan, changes).union(known)
    return (*changes[:BEFORE_NARROW], *(c for c in changes[BEFORE_NARROW:] if c in held))


@functools.lru_cache(maxsize=64)
def _moving(plan: str, changes: tuple[str, ...]) -> frozenset[str]:
    """The narrow entries of `changes` that can move `plan` by their own tests."""
    return frozenset(c for c in changes[BEFORE_NARROW:] if can_move(c, plan))


def can_move(change: str, plan: str) -> bool:
    """Whether an entry of `MEANING_CHANGES` can move `plan`'s result: always,
    unless its test in `MEANING_TESTS` says it cannot."""
    test = MEANING_TESTS.get(change)
    return test is None or test(json.loads(_canonical(plan)))


def marked(text: str, plans: Iterable[str]) -> str:
    """The text a record keeps of a condition that sets rows aside
    (`condition_text`), with each narrow entry of `MEANING_CHANGES` that can
    move one of the `plans` that check it. A condition is no part of the view's
    plan, so its digest can't say so (ruling 544 R6)."""
    moving = {c for p in plans for c in changes_of(p)[BEFORE_NARROW:]}
    moved = [c for c in MEANING_CHANGES if c in moving]
    return json.dumps([*json.loads(text), *moved]) if moved else text


def marks_between(
    stored: Mapping[str, Mapping[str, str]], now: Mapping[str, Mapping[str, str]]
) -> set[str] | None:
    """The entries that `marked` adds by which the conditions that a record
    `stored` differ from those of `now`; None if a condition changed."""
    entries: set[str] = set()

    def plain(conds: Mapping[str, Mapping[str, str]]) -> dict[str, dict[str, str]]:
        out: dict[str, dict[str, str]] = {}
        for table, texts in conds.items():
            for text, policy in texts.items():
                parts = json.loads(text)
                entries.symmetric_difference_update(
                    f"{table} {parts[1]} {p}" for p in parts[2:] if p in MEANING_CHANGES
                )
                rest = [p for i, p in enumerate(parts) if i < 2 or p not in MEANING_CHANGES]
                out.setdefault(table, {})[json.dumps(rest)] = policy
        return out

    if plain(stored) != plain(now):
        return None
    return {e.rsplit(" ", 1)[1] for e in entries}


def remarked(
    stored: Mapping[str, Mapping[str, str]], now: Mapping[str, Mapping[str, str]]
) -> str | None:
    """Why the conditions that a record `stored` differ from those of `now`, if
    only by entries (`marks_between`); None if a condition changed."""
    if not (entries := marks_between(stored, now)):
        return None
    what = ", ".join(sorted(entries))
    return f"sverify changed what a condition that sets rows aside computes ({what})"


def plan_digest(
    plan: str, changes: tuple[str, ...] | None = None, semantics: str = "portable"
) -> str:
    """The sha256 of a plan's canonical form and of the changes of meaning that
    can move it (`changes_of`, or `changes`): its JSON with sorted keys, no
    `extensions` (which once listed every function the writer knows, and grew
    with each release), each `functionReference` replaced by the function's name.
    The profile the plan was verified under is a component of its own, left out
    for `"portable"` (`verify(semantics=...)`): the same plan under two profiles
    has two digests. With no changes recorded the digest is that of the plan alone. It is the
    same across releases that change nothing the plan computes, so a sink
    written by one is resumed by the next; sinks record it, and `Stored`
    compares it. A release that changes the canonical form recomputes every sink
    once, and its changelog says so (`tests/test_plan_digest.py` pins a
    digest)."""
    text = _canonical(plan)
    if changes := changes_of(plan) if changes is None else changes:
        text += "\n" + json.dumps(list(changes))
    if semantics != "portable":
        # The digest's text keeps its word: stored digests are compared with it.
        text += "\nprofile:" + semantics
    return hashlib.sha256(text.encode()).hexdigest()


@functools.lru_cache(maxsize=64)
def _canonical(plan: str) -> str:
    """A plan's canonical form, once per plan: a sink's every commit records
    its digest, and a refresh that finds another digest tries each prefix of
    `MEANING_CHANGES`."""
    p = json.loads(plan)
    names = function_names(p)

    def canon(node: Any) -> Any:
        if isinstance(node, dict):
            return {
                k: names.get(v, v) if k == "functionReference" else canon(v)
                for k, v in node.items()
                if k != "extensions"
            }
        if isinstance(node, list):
            return [canon(x) for x in node]
        return node

    return json.dumps(canon(p), sort_keys=True, separators=(",", ":"))


def table_digest(table: pa.Table) -> str:
    """sha256 of a table's schema and bag of rows (in no particular order)."""
    rows = sorted(repr(row_key(r)) for r in arrow_rows(table))
    return hashlib.sha256(repr((str(table.schema), rows)).encode()).hexdigest()


def content_digest(table: pa.Table) -> str:
    """A digest of a table's schema and bag of rows, in no particular order,
    for tables of any size (`Store.content_digest` of `_store.sql_store`), or
    `table_digest`'s where that engine is not installed or can't hash the
    table. A digest computed another way differs, which a sink reads as other
    contents."""
    try:
        found = sql_store().content_digest(table)
    except EngineMissingError:
        found = None
    return table_digest(table) if found is None else found


class ResumeRefused(PostconditionError):
    """Stored rows can't be gone on from: they hold a column as another kind of value than the
    node gives (#5575), or break a guarantee (`StoredRowsBreak`). The node neither resumes
    nor recomputes over them."""


class StoredRowsBreak(ResumeRefused):
    """Stored rows break `broken`, one of the `guarantees` their record doesn't carry (ruling
    474, N1). The sources may have corrected them since, so a node that starts is computed
    again, and stops with this only where it may not replace them or gives such rows itself
    (ruling 676)."""

    def __init__(self, message: str, broken: Condition, guarantees: list[Condition]) -> None:
        super().__init__(message)
        self.broken, self.guarantees = broken, guarantees


@dataclass
class Stored:
    """A node's state as a sink stored it, which a restarted job's first
    refresh resumes from (`DeltaSource.stored`, `IcebergSource.stored`).
    Trusted: the sink's table holds exactly the node's rows at `sources`; it
    does while the sink is the only writer, and the sources check that the
    last commit is the sink's."""

    location: str
    """E.g. "data/big@v7"."""
    location_key: str
    """The table the sink writes (its uri or identifier)."""
    plan: str
    """`plan_digest` of the view's plan."""
    sources: dict[str, int]
    """The version of each source the state is at."""
    digests: dict[str, str]
    """`table_digest` of each static table the view read."""
    table: pa.Table
    """The state's rows."""
    table_ids: dict[str, str] | None = None
    """The source tables' ids the record names (`Contract.table_ids`), or
    None if the sink did not say: then they are read from its contract."""
    engine: str | None = None
    """The engine that computed the state (`Contract.engine`), or None where
    the record does not say; likewise the four below."""
    engine_version: str | None = None
    """The version of the engine's library (`Contract.engine_version`)."""
    sverify: str | None = None
    """The version of sverify that wrote the record (`Contract.sverify`)."""
    semantics: str | None = None
    """The semantics the plan was verified under (`Contract.semantics`)."""
    package: str | None = None
    """The engine's package as `name==version`, for an engine from another
    package than sverify (`Contract.package`)."""
    conditions: dict[str, dict[str, str]] | None = None
    """The conditions that set rows aside, by source table
    (`Contract.conditions`), or None where the record does not say."""
    contract: Contract | None = None
    """The record itself: what it promises of every row (`not_null`,
    `checks`, `unique`), which a resume checks a new guarantee against."""
    keeps_retired: bool = False
    """Whether the sink keeps the final buckets a view drops
    (`Sink.keeps_retired`), so that it may hold the only copy."""
    _commit_id: str | None = field(default=None, repr=False, compare=False)
    """The id of the commit that wrote the rows (`Sink._drawn`), or None where
    it has none."""
    _fields: dict[str, dict[str, list[int]]] = field(default_factory=dict, repr=False)
    """By source, the field ids its column names stood for, where the table may forget
    them (`_TableSink._beside`)."""

    @property
    def retention(self) -> dict[str, Any] | None:
        """The bucket column and the last final bucket (`Contract.retention`),
        or None where the record does not say."""
        return None if self.contract is None else self.contract.retention

    @staticmethod
    def of(location: str, location_key: str, contract: Contract, table: pa.Table) -> Stored:
        """The state `contract` records, with its rows `table`."""
        c = contract
        return Stored(
            location,
            location_key,
            c.plan,
            c.sources,
            c.digests,
            table,
            c.table_ids,
            c.engine,
            c.engine_version,
            c.sverify,
            c.semantics,
            c.package,
            c.conditions,
            c,
        )


class StaticSource(Pipeable):
    """An in-memory Arrow table as a source, such as a small lookup table or
    the rows a test feeds in.

    Its `version` is the caller's (a release number, a batch id), and its
    `digest` is recorded next to it, so a sink can write a node reading it
    exactly once. `apply` changes some rows (the next refresh gets exactly
    that change); `replace` swaps the whole table (the next refresh diffs the
    two). `name` is the table's name in the plans that read it.

    Args:
        table: The table's contents.
        name: The table's name in the plans that read it. Required: two
            sources of one name in a pipeline would collide.
        version: The version of these contents. Default: 0.
        on_violation: What a refresh does with a batch that breaks a
            precondition on this source, for transforms that set no
            `on_violation` of their own: `"error"`, `"quarantine"` or
            `"hold"` (see `sverify.transform`). Default: None,
            `"error"`.

    Attributes:
        table: The current contents.
        version: Their version.
        digest: sha256 of their schema and bag of rows.
        name: The table's name in the plans that read it.
        on_violation: What a refresh does with a batch that breaks a
            precondition, for transforms that set none: `"error"`,
            `"quarantine"`, `"hold"`, or None (`"error"`).
    """

    _vouches: str | None = "its deletes checked by {name}.apply"
    """A pipeline reads the table in place, at the version it consumed
    (ruling 328): `apply` checks each delete against the table it holds, and
    after `replace` the refresh diffs against the version the pipeline holds.
    `Pipeline._in_place` reads it; the report names it."""

    _forgets: ClassVar[bool] = False  # the caller's whole table

    def __init__(
        self,
        table: pa.Table,
        *,
        name: str,
        version: int = 0,
        on_violation: Policy | None = None,
    ) -> None:
        self.name = name
        self.on_violation = _quarantine.check_policy(on_violation)
        self._log: ChangeLog[pa.Table]
        """Each `apply`'s change, as a weighted table, since the last
        `replace`."""
        self._lock = threading.Lock()
        """Held while the table, its version and the log are read or changed
        together: several threads may call `apply`, also during a refresh."""
        self._set(table, version, ChangeLog(floor=version))

    def __getstate__(self) -> dict[str, object]:
        """The state to copy: a copy gets a lock of its own."""
        return {k: v for k, v in self.__dict__.items() if k != "_lock"}

    def __setstate__(self, state: dict[str, object]) -> None:
        self.__dict__.update(state)
        self._lock = threading.Lock()

    def _set(self, table: pa.Table, version: int, log: ChangeLog[pa.Table]) -> None:
        digest = table_digest(table)
        self.table, self.version, self.digest, self._log = table, version, digest, log

    @holding(lambda self, *_, **__: self._lock)
    def replace(self, table: pa.Table, version: int) -> None:
        """Swap in a new table at `version`, above the current one. The
        next `refresh` diffs it against the old one, and recomputes the
        nodes that read the table.

        Use `apply` when you know which rows changed: the refresh then gets
        exactly that change.

        Args:
            table: The new contents.
            version: Their version, above the current one.

        Raises:
            ValueError: `version` is not above the current version.
        """
        self._check_above(version)
        self._set(table, version, self._log.emptied(version))

    def apply(self, changes: Changes, version: int | None = None) -> None:
        """Insert and delete rows (an Arrow table, or tuples in schema
        order), as `version` (default: one above the current one).

        The next `refresh` of a node reading the source gets exactly this
        change (several `apply` calls in between add up), so the node is
        updated from it rather than recomputed.

        Args:
            changes: The rows to insert and delete.
            version: The new version, above the current one. Default: one
                above the current one.

        Raises:
            ValueError: `version` is not above the current version, or a
                deleted row is not in the table (nothing is changed).

        Examples:
            ```python
            import pyarrow as pa
            import sverify as sv
            from sverify.io import Changes, StaticSource

            orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")


            @sv.transform()
            def big_orders(orders):
                return orders.filter(orders.amount > 10)


            big = big_orders(orders)
            big.refresh()
            orders.apply(Changes(inserts=[(3, 50)], deletes=[(1, 30)]))  # version 1
            print(big.refresh())
            # big_orders:
            #   orders@v0→v1: 1 insert(s), 1 delete(s); Δ as applied to orders v0→v1;
            #     reads orders in place at v1, its deletes checked by orders.apply
            #   view big_orders: orders@v1
            assert big.to_arrow().to_pylist() == [{"id": 3, "amount": 50}]
            ```
        """

        def apply() -> None:
            new = self.version + 1 if version is None else version
            self._check_above(new)
            change = change_table(changes, self.table.schema)
            table = _apply_change(self.table, change, self.name)
            self._set(table, new, self._log.plus(new, change))

        locked(self._lock, apply)

    def _check_above(self, version: int) -> None:
        if version <= self.version:
            raise ValueError(f"a new table needs a version above {self.version}")

    @holding(lambda self, *_, **__: self._lock)
    def consumed(self, reader: object, version: int) -> None:
        """`reader` has committed `version` (`ChangeLog.consumed`)."""
        self._log.consumed(reader, version)

    def schema(self) -> pa.Schema:
        """The current table's schema."""
        return self.table.schema

    def latest(self) -> int:
        """The current version."""
        return self.version

    @holding(lambda self, *_, **__: self._lock)
    def snapshot(self, version: int | None = None) -> Snapshot:
        """The current table, as a refresh reads it.

        Args:
            version: The current version, or None for it.

        Returns:
            The version and the rows, with no facts from metadata.

        Raises:
            ValueError: `version` is not the current one; a static table
                keeps only its current contents.
        """
        if version not in (None, self.version):
            raise ValueError(f"a static table only has version {self.version}")
        return Snapshot(version=self.version, table=self.table, facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        """The change from version `since` to the current one, as a refresh
        reads it.

        Args:
            since: The version the node's state was computed from.
            until: The current version, or None for it.

        Returns:
            The rows `apply` inserted and deleted since `since`; or, if
            `replace` swapped the table since, the current table, to diff.

        Raises:
            ValueError: `until` is not the current version.
        """
        table, version, applied = locked(
            self._lock, lambda: (self.table, self.version, self._log.since(since))
        )
        if until not in (None, version):
            raise ValueError(f"a static table only has version {version}")
        if since == version:
            return SourceBatch.unchanged(since)
        if applied is not None:
            inserts, deletes = split(default_store().consolidated(*applied))
            return SourceBatch.from_changes(
                since,
                version,
                inserts=inserts,
                deletes=deletes,
                assumes=f"Δ as applied to {self.name} v{since}→v{version}",
                schema=table.schema,
            )
        return SourceBatch.from_snapshot(
            since,
            version,
            table,
            why="static table replaced, or its changes since are no longer kept",
        )


@dataclass
class SourceRefresh:
    """What one refresh read from one source: the versions it went from
    and to, how it got the change, and how many rows it inserts and
    deletes. `str()` gives one line."""

    table: str
    """The source's name in the plans that read it."""
    start: int
    """The version the refresh started from."""
    end: int
    """The version it reached; `start` when nothing is new."""
    mode: Literal["unchanged", "change_feed", "snapshot_diff", "recomputed"]
    """How the change was found: no new version, the source's change feed,
    the difference of two snapshots, or a recompute from scratch."""
    detail: str = ""
    """Why, in words: what the change rests on, or why it was recomputed."""
    inserts: int = 0
    """The rows the change inserts."""
    deletes: int = 0
    """The rows the change deletes."""
    schema: str = ""
    """How the source's schema changed in this batch (`SchemaChange`), or ""."""
    held: str = ""
    """How the pipeline holds the source's rows, and what its deletes rest on
    (rulings 325 V4, 328 P2): read in place at a version, read as a version's
    files, or a copy kept, with the reason."""

    def span(self) -> str:
        """The versions, as "orders@v3→v5" ("orders@v5" if unchanged)."""
        if self.mode == "unchanged":
            return f"{self.table}@v{self.start}"
        return f"{self.table}@v{self.start}→v{self.end}"

    def __str__(self) -> str:
        if self.mode == "unchanged":
            return f"{self.table}@v{self.start}: no new version"
        span = f"{self.table}@v{self.start}→v{self.end}"
        counts = f"{self.inserts} insert(s), {self.deletes} delete(s)"
        held = f"; {self.held}" if self.held else ""
        if self.mode == "recomputed":
            return f"{span}: recomputed from scratch ({self.detail}); {counts}{held}"
        return f"{span}: {counts}; {self.detail}{held}"


@dataclass
class BatchRefresh:
    """What one refresh did to a node's state: what it read from each
    source, how the preconditions on the batch were established, and how
    each view was brought up to date. `str()` gives one line per fact;
    `notable` lists what a log should show in full."""

    sources: list[SourceRefresh]
    """What the refresh read from each source."""
    preconditions: list[Discharged]
    """How each precondition on the batch was established."""
    versions: dict[str, dict[str, int]]
    """For each view, the version of every source it reads."""
    audited: bool = False
    """The batch was compared with the new snapshot, and each view with its
    recomputation, and they agreed."""
    retention: list[RetentionReport] = field(default_factory=list)
    """For each view over a source with `arrives_within`: its open buckets,
    those retired in this refresh, and the bound (`sverify._retention`)."""
    postconditions: list[Discharged] = field(default_factory=list)
    """The unproved postconditions (`on_unproved="check"`) checked on the
    rows the batch inserts into each view, by view."""
    touched: dict[str, int] = field(default_factory=dict)
    """For each view maintained by touched groups (`sverify._touched`): how
    many groups the batch touched, which were recomputed."""
    framed: dict[str, int] = field(default_factory=dict)
    """For each window view maintained by touched frames (`sverify._touched`):
    how many output rows near the change were recomputed
    (`TouchedFrames.framed_batch`)."""
    diffed: dict[str, str] = field(default_factory=dict)
    """The views the batch recomputed in full and diffed, each with why."""
    assumed: dict[str, str] = field(default_factory=dict)
    """The views whose assumed preconditions the batch checked on every row
    of their inputs (`IncrementalView.assumed`): by view, what they assume,
    as text in the report's words (ruling 489 B7; not `Report.assumed`'s
    issues)."""
    quarantine: list[QuarantineReport] = field(default_factory=list)
    """For each source with rows set aside (`on_violation="quarantine"`,
    #184): what the batch set aside, released and deleted, and how many
    rows are held."""

    @property
    def recomputed(self) -> list[str]:
        """The sources whose change could not be applied incrementally."""
        return [s.table for s in self.sources if s.mode == "recomputed"]

    @property
    def notable(self) -> list[str]:
        """What a log should show in full: sources whose change could not be
        applied incrementally, and schema changes."""
        out = [f"{t} recomputed" for t in self.recomputed]
        out += [f"{s.table} schema: {s.schema}" for s in self.sources if s.schema]
        return out

    def __str__(self) -> str:
        lines = [str(s) for s in self.sources]
        lines += [f"requires {p}" for p in self.preconditions]
        lines += [f"ensures {p}" for p in self.postconditions]
        for v, vs in self.versions.items():
            lines.append(f"view {v}: " + ", ".join(f"{t}@v{n}" for t, n in vs.items()))
        lines += [f"view {v}: {n} touched group(s) recomputed" for v, n in self.touched.items()]
        lines += [
            f"view {v}: {n} row(s) in touched frames recomputed" for v, n in self.framed.items()
        ]
        lines += [f"view {v}: recomputed and diffed ({why})" for v, why in self.diffed.items()]
        lines += [f"view {v}: {_checked_text(what)}" for v, what in self.assumed.items()]
        lines += [
            f"quarantine: {q}" for q in self.quarantine if q.quarantined or q.released or q.deleted
        ]
        if self.audited:
            lines.append("audit: batch matches the new snapshots; views match recomputation")
        lines += [str(r) for r in self.retention]
        return "\n".join(lines)


#: The exit of an `AuditError` that only a bug explains: where to report it.
_REPORT = "report it at https://github.com/AlexanderNenninger/sverify/issues/new"

#: The function group each exact measure's `float_overflow` is chosen in
#: (`core/Sverify/Core/Functions.lean`).
_OVERFLOW_GROUP = {
    "fsum": "agg.fsum",
    "favg": "agg.fsum",
    "var": "agg.var",
    "cov": "agg.stat",
    "corr": "agg.stat",
}


def _raising(semantics: str, exact: Sequence[_exact_sum.Exact]) -> frozenset[int]:
    """The exact measures whose overflow to ±∞ raises under `semantics`: its
    profile's `float_overflow` for the measure's function group has no
    `INFINITY` (ruling 483, A3). A profile the choices tables lack raises,
    as the reference does."""
    from sverify import _functions

    profile = "reference" if semantics == "portable" else semantics
    if profile not in _functions.choices():
        return frozenset(e.index for e in exact)
    return frozenset(
        e.index
        for e in exact
        if "INFINITY"
        not in _functions.choice(profile, _OVERFLOW_GROUP[e.kind], "float_overflow").behaviours
    )


_DELTA = "$delta"  # `deltaName` in `frontend/Sverify/Frontend/Write.lean`: keep them equal.
"""The suffix of the table a refresh loads each input `t`'s change into,
`t$delta`, as the checker's delta plans read it (`delta_plans`, `deltaName`
in `frontend/Sverify/Frontend/Write.lean`)."""


def _checked_text(what: str) -> str:
    """How a summary says a view's assumed preconditions were checked on
    every row of its inputs (`BatchRefresh.assumed`)."""
    return f"every input row checked: {what}, assumed where the maintained plan may not compute it"


def _one_aggregate(plan: str) -> bool:
    """Whether `plan` has one aggregate and no window function."""
    found = objects(json.loads(plan))
    aggregates = sum(1 for o in found if isinstance(o.get("aggregate"), dict))
    return aggregates == 1 and not any(
        "windowFunction" in o or "consistentPartitionWindow" in o for o in found
    )


def _shown_args(shown: str | None) -> tuple[str, ...] | None:
    """The columns an aggregate's issue names (`sum(x)`, `x PAIR y`, or
    several folded, `sum(x) or mean(x)`, all of the same columns), or None."""
    found = set()
    for part in (shown or "").split(" or "):
        m = re.fullmatch(r"\w+\((\w+)\)|(\w+) PAIR (\w+)", part)
        if m is None:
            return None
        found.add(tuple(g for g in m.groups() if g))
    return found.pop() if len(found) == 1 else None


@dataclass(frozen=True)
class _Assumed:
    """A report whose assumed preconditions a refresh checks (`IncrementalView.assumed`)."""

    report: Report
    issues: frozenset[tuple[str, str]]
    """The issues to check, as (kind, expr): those the view does not decide."""
    renamed: Mapping[str, str]
    """The tables the report reads under another name here, by its name."""


def _assumed_text(assumed: Sequence[_Assumed]) -> str:
    """The issues `assumed` checks, in the report's words (`_assumption`),
    each once."""
    return ", ".join(
        dict.fromkeys(
            _assumption(i)
            for a in assumed
            for i in a.report.assumed
            if (i.kind, i.expr) in a.issues
        )
    )


def joined_report(
    query: ir.Table | str, requires: Mapping[str, Sequence[Condition]], semantics: str
) -> Report:
    """The report of `query`, a node's whole stage, over its base tables, from
    `requires` on them and no postcondition."""
    from sverify.contracts import infer_bounds

    return infer_bounds(
        query,
        requires=requires,
        ensures=(),
        tables=None,
        counterexamples=0,
        params=[],
        semantics=cast("Semantics", semantics),
        on_inferred="ignore",
    )


def _margin_reads(report: Report) -> set[str]:
    """The tables the margin checks of `report` read."""
    return {t for chk in report._margin_checks for t in read_tables(chk["plan"])}


def _sums_doubles(query: ir.Table | str) -> bool:
    """Whether `query` adds doubles up, in a sum, a mean or a statistic: what
    0.11 may have stored as the engine rounded it. A step in SQL counts where
    it gives a double or reads one."""
    from sverify.ibis_substrait.relations import SQLModel

    if isinstance(query, str):
        return True
    steps: Any = query.op().find(SQLModel)
    schemas = [r.schema for step in steps for r in (step, *step.inputs)]
    if any(t.is_floating() for schema in schemas for t in schema.types):
        return True
    sums: Any = query.op().find(ops.Reduction)
    return any(v.dtype.is_floating() and not isinstance(v, ops.Min | ops.Max) for v in sums)


def _less(build: list[_Assumed], batch: list[_Assumed]) -> list[_Assumed]:
    """The issues of `build` that `batch` does not check, by report."""
    out = []
    for b in build:
        seen = frozenset().union(*(a.issues for a in batch if a.report is b.report))
        if extra := b.issues - seen:
            out.append(_Assumed(b.report, extra, b.renamed))
    return out


def _refuse_reserved(name: str) -> None:
    """Refuse a table named as the store names its temporary tables, `t$…`:
    `t$delta`, the change a refresh loads (`Write.lean`'s `isDeltaName`),
    `t$state`, `t$keys` and the others. A refresh would overwrite or drop a
    table of that name (#4647, ruling 483 B1)."""
    if "$" in name:
        raise ValueError(
            f"table {name!r} has a '$', which sverify reserves for the tables a refresh "
            f"makes (such as {name.split('$')[0]}{_DELTA}): rename it"
        )


class IncrementalView:
    """A query result kept up to date from table changes instead of recomputed.

    `query` is an Ibis expression or SQL over tables of `con` (`connect()`).
    The view is also registered as table `name`. `engine` (default: the
    connection's) runs the plans: the view's plan as Lean read it
    (`written_plan`) and the delta plans, all over the tables of `con`; with
    an engine named, preconditions are also checked there.

    If `query` is the result of contracted transformations, `guarantees` are
    its proved postconditions; they hold in every state of the view, because
    every batch is checked against the preconditions on the base tables
    (`requires`). A standalone view refuses a query without delta rules
    (`NotIncrementalError`); in a `Pipeline` such a view is recomputed instead.
    """

    def __init__(
        self,
        con: Connection,
        query: ir.Table | str,
        name: str,
        engine: Engine | None = None,
        *,
        pipeline: Pipeline | None = None,
        resume: Stored | None = None,
        looser: bool = False,
    ):
        self.con, self.name = con, name
        if con.has(name):  # publishing the view would replace it (#5696, G35)
            raise ValueError(f"the connection already has a table {name!r}: rename the view")
        self.engine: Engine = con.engine if engine is None else engine
        self.tie_free = False
        """The view's plan has no window ties on data that meets its
        preconditions (a proved report's `deterministic`), so Spark runs its
        windows without a row-order tiebreak; set by a stored node."""
        self.query = query
        contract = None if isinstance(query, str) else view_contract(query, self.engine)
        self.semantics: str = contract.semantics if contract else "portable"
        """The profile the view's plan was verified under; the plan's digest
        includes it unless it is `"portable"`."""
        self.deterministic: bool = contract.deterministic if contract else False
        """Its report proves the result determined up to row order and the
        members of a class: the same on every engine."""
        self.record_changes: dict[str, tuple[str | None, str | None]] = {}
        """What a resumed record says differently from this run: by field, the
        record's value and this run's (`Contract.engine` …)."""
        # The plans of the view's strategies read the columns the view and its
        # conditions mention, as `verify` writes them (`contracts._verify_once`).
        conditions = [*(contract.guarantees + contract.checked)] if contract else []
        names = _mentioned_names(query, contract.requires if contract else {}, conditions)
        with mentioning(names):
            self._plan(query, standalone=pipeline is None)
        self.lens_rows: SqlRows = (
            "multiset"
            if (contract is None or contract.rows == "multiset") and not self.ties_open
            else "sequence"
        )
        """`to_sql`'s `rows` for the view's plans (ruling 300 Q4). Its state is a
        bag, so they run without the row ordinal unless the view's lens reads the
        order (`ViewContract.rows`), or its ties are open (`ties_open`): the
        state then holds the choices of earlier runs, which a later run, as the
        audit's recomputation, reads only through the ordinal (#2795)."""
        self.requires: dict[str, list[Condition]] = contract.requires if contract else {}
        self.guarantees: list[Condition] = contract.guarantees if contract else []
        self.not_null: list[str] = contract.not_null if contract else []
        """The columns the view's proved report shows never NULL, in every
        state (not nullable in `Report.output`)."""
        self.checked: list[Condition] = contract.checked if contract else []
        """Postconditions that were not proved, checked on every state
        instead (`on_unproved="check"`): on the first in full, then on the
        rows each batch inserts (`unique` keys against the new state)."""
        # The proofs may have taken a column for NOT NULL that may be NULL now (#6695).
        fell, again = self._prove_again(query) if looser else ([], None)
        self.checked = [*self.checked, *fell]
        self.resting: list[Condition] = []
        """The postconditions whose proof needs a precondition that the stored rows
        may break (`_resting`): each batch checks them, as `checked` ones. The
        rows stored before aren't searched (ruling 627, amendment A)."""
        self._rests_on = ""
        """The preconditions that the proofs of `resting` need, for a message."""
        self.postconditions: list[Discharged] = []
        """How `checked` was established on the first state."""
        self._prov = prov = contract.provenance if contract else None
        self._joined: Report | None = None
        """`_joined_report`'s, once it is asked for."""
        self.assumed: list[_Assumed] = self._assumed(prov)
        """The reports of the view's expression whose assumed preconditions a
        refresh checks on every row of the view's inputs (`_check_assumed`):
        the maintained plan may not compute the value they are about (ruling
        483, A7, C4)."""
        self._build_only: list[_Assumed] = _less(self._assumed(prov, build=True), self.assumed)
        """The issues a build checks beside `assumed` (`_linear.Linear.decided`):
        a decimal sum the state decides on a batch only (ruling 489 D9)."""
        self.margins: list[tuple[Report, Mapping[str, str]]] = self._margins(prov)
        """The reports whose margin checks a refresh runs on the view's inputs
        before it stores rows the engine computed, each with its tables' names
        here (`_check_margins`, #5207)."""
        self.pipeline = pipeline or Pipeline(con, engine)
        self._check_engine: Engine | None = contract.check_engine if contract else None
        self.pipeline._covers(self)
        self.pipeline._check_new_requires(
            self.requires,
            contract.policies if contract else None,
            _requests_of(contract.provenance if contract else None, set(self.requires)),
        )
        found = _retention.plan(query, self.requires)
        self.retention: _retention.Retention | None = None if isinstance(found, str) else found
        """How the view drops its final time buckets (`sverify._retention`),
        if it does."""
        self.retention_off: str | None = found if isinstance(found, str) else None
        """Why a view over a source with `arrives_within` keeps every bucket."""
        if self.retention is not None and self.context is not None:
            # Its sink is replaced on every run (D80), and a replacement from
            # a retired state would drop the final buckets (#4302).
            self.retention = None
            self.retention_off = "it reads the context, so every run replaces its sink"
        if self.retention is not None and again is not None and any(map(_on_state, fell)):
            # Or the view would lose its retention unasked. No known query gets here: of 485
            # tried, none had such a guarantee that held only with NOT NULL.
            raise VerificationError(again)
        if self.retention is not None and (whole := [c for c in self.checked if _on_state(c)]):
            # Checked against the stored rows, it must see the ones a retired
            # bucket keeps only in the sink (#4304).
            self.retention = None
            self.retention_off = f"{label(whole[0])} is checked on every row it has written"
        if self.retention is not None and isinstance(query, ir.Table):
            history = _retention.history_unproved(
                query, self.requires, self.guarantees, self.semantics
            )
            if history is not None:
                # The final buckets the sink keeps need not meet it (ruling 468).
                self.retention = None
                self.retention_off = (
                    f"{label(history)} rests on a precondition about the whole source, which "
                    "the buckets the sink keeps need not meet together"
                )
        self.unchecked_since: str | None = None
        """The release that computed the final buckets its sink keeps, where
        this view resumed on them unchecked (`_resumes_unchecked`)."""
        self.retired_through: object = None
        """The start of the last bucket retired: the state holds every bucket
        after it, and none at or before it. None: nothing retired."""
        self.committed_latest: Any = None
        """The largest time read of the retention's column at the last commit of every sink
        that this job knows: it says which buckets are final (`_final_latest`)."""
        self.retired_rows = 0
        """How many rows retiring dropped from the state: the sink alone holds
        them (`Contract.retention`)."""
        self.past_retention: dict[str, Any] | None = None
        """`Contract.retention` of the record the view resumed from: the final
        buckets its sink holds, which this view may keep without dropping any."""
        self.expired_rows: int | None = 0
        """How many rows of its final buckets the sources expired, over the
        sink's whole history (`Contract.retention`): a recompute can't bring
        them back. None where it is not known: the view resumed from a record
        that doesn't say, or a source's files went without a delete it saw."""
        self.computed_for: str | None = None
        """Why it was computed again over the state a sink stored; None where
        it resumed or a sink stored none."""
        self.engine_moved: str | None = None
        """`computed_for` where the reason is that the engine changed: each sink then takes
        the rows once, also where no source has changed since."""
        self.resumed: str | None = None
        """How the view got its first state from `resume`, or why it could
        not and was computed instead."""
        self._lost_types = False
        """The engine gives a column of the view another type than its query
        states (`_stated`)."""
        self._uncompared: str | None = None
        """Where the view's state was resumed from, until an audit compares it
        with its recomputation (`_compare_resumed`); None for a state computed
        here, or compared already."""
        self._open_engine = False
        """The resumed state came from another engine and the plan leaves a
        value open: a recomputation here may differ within that openness, so
        no audit compares it."""
        self._lost_from: str | None = None
        """Where the stored rows are that a batch may only replace if the view
        still gives them (`_lost_at`)."""
        self._by_row_from: str | None = None
        """The same for a view that only a recompute can lose rows of: each row
        comes from one input row, and a batch replaces none (`_refuse_recomputed`)."""
        self.by_row = False
        """Each row that a batch adds or removes is compared too, not only the
        groups, partitions and join keys it touches: the batch may bring back a
        row that is stored (`nodes._caught_up`)."""
        self._differing: pa.Table | None = None
        """The rows by which they differ, once compared (`_unlike`)."""
        self._halves: dict[str, tuple[str, str]] = {}
        """The two plans of a recompute by touched groups (`_apart`)."""
        self._returned: pa.Table | None = None
        """The values of a `DISTINCT` that were stored and no longer given when
        a batch inserted them again (`_refuse_lost_groups`)."""
        self.differs: str | None = None
        """That they differ where no batch can be refused for it, until a
        refresh report has said so (`_refuse_lost_joined`)."""
        self.stored: tuple[str, State] | None = None
        """Where the view's state was restored from, and that state."""
        self.store: _plugins.Store = store_for(self.engine)
        self.serial = 0
        """How many times the view's state has changed: the sinks writing it
        record the serial they wrote."""
        self._token = uuid.uuid4().hex
        """Names this view's conditions without a stable text in its sink's
        record (`set_aside`), so no other process's record matches them."""
        self._took: str | None = None
        """The sink whose rows another job stored and the view took (`_take`)."""
        self._log: list[tuple[int, pa.Table | None]] = []
        self._sinks: list = []
        """Where the view keeps its state (`sverify._state`): in DuckDB on
        DuckDB, else in Arrow."""
        if self.context is not None:
            self.pipeline._bind_context(self, fresh=False)
        plan = json.loads(self.plan)
        self._refuse_unmaintained(plan)
        refuse_schema(plan, con, self.engine)
        reason = None if resume is None else self._mismatch(resume)
        note = None
        if resume is not None and reason is None:
            reason, note = self._engine_change(resume)
            self.engine_moved = reason
        first = None
        if resume is not None and reason is None:
            # The schema the engine gives the view, from a run on no rows.
            empty = {t: con.schema(t).empty_table() for t in self.tables}
            given = self._result_on(empty).schema
            # A sink keeps a column's type, also one that an earlier release
            # stored without it, and its merge compares the two.
            stored = resume.table.schema
            schema = self._stated(given, lambda c, t: not _other_type(stored.field(c).type, t))
            self._lost_types = not schema.equals(given)
            try:
                result = fitted(resume.table.select(schema.names), schema)
            except pa.ArrowException:
                for f in schema:
                    if _kind(stored.field(f.name).type) != _kind(f.type):
                        held = stored.field(f.name).type
                        raise other_kind(resume.location, f.name, held, f.type) from None
                raise
            self.pipeline._claim_keys(self, query, result)
            self.resumed = f"resumed from {resume.location}" + (f" ({note})" if note else "")
            if resume.retention is not None:
                self.unchecked_since = resume.retention.get("unchecked_since")
            elif self._resumes_unchecked(resume, resume.keeps_retired):
                self.unchecked_since = resume.sverify or "0.11 or earlier"
            self._uncompared = resume.location
            self._open_engine = note is not None and not self.deterministic
            self._lost_from = self._lost_at(resume.location)
        else:
            result, first = self._first_run()
            result = self._retyped(result)
        if resume is not None and reason is not None:
            self.computed_for = reason
            self.resumed = f"computed: {reason} (stored at {resume.location})"
        self._set_schema(result.schema)
        self.state: State = self._merge(self.store.weighted(result), keep=self.store.keep)
        self.groups: State | None = first[1] if first else self._groups_on({})
        """With a state per group (`linear`, or the count per key of
        `semi`): one row per group, the keys `k0, …`, the number of input
        rows and each measure's count and sum, as a weighted table of the
        store, each row of weight 1. The engine holds it; a batch reads the
        groups it touches only (#3746, ruling 415)."""
        """The view's rows, each once with its number of copies (a weighted
        table, `sverify._weighted`): an Arrow table, or one DuckDB holds."""
        if resume is not None and reason is None:
            self.stored = (resume.location_key, self.state)
        self._publish()
        self.table: ir.Table = con.table(name)
        """The view as a table for other queries; contracted transformations
        that read it build on `guarantees`."""
        # A resumed state too: the run that stored it may have checked other
        # postconditions, or none (#3688).
        self.postconditions = self._check(self.table, self.checked, "row(s)")
        if resume is not None and reason is None:
            self.resting = self._resting(resume)
            self._check_resumed(resume)
            self.checked = [*self.checked, *self.resting]
        if contract is not None:
            register_view(self.table, contract)
        self.pipeline._views.append(self)
        try:
            self.pipeline._refuse_lost(self.pipeline.lost)
        except UnsupportedError:
            self.pipeline._views.pop()
            raise

    def _plan(self, query: ir.Table | str, *, standalone: bool) -> None:
        """Plan the view, and how a batch changes it. Refused where a run is (`refuse_unread`),
        before anything is computed."""
        if not isinstance(query, str):
            refuse_unread(query.schema())
        self._plan_strategy(query, standalone=standalone)
        self.ties_open: bool = not self.deterministic and bool(plan_choices(self.plan))
        """The plan has open choices (a `LIMIT`, a window over ties or a measure
        that picks a row) and the report doesn't make them one result: its rows
        follow the order of its inputs' rows, which every change of them may
        move. So the view is computed as a whole (ruling 559)."""
        if self.ties_open and self.touched is not None:
            self.touched, self.touched_off = None, _TIES_OPEN

    def _plan_strategy(self, query: ir.Table | str, *, standalone: bool) -> None:
        plan = json.loads(plan_json(self.con, query))
        self.columns: list[str] = plan["relations"][0]["root"]["names"]
        self.tables = read_tables(plan)
        self.context: pa.Schema | None = None
        """The context's schema where the view reads it (D80): the pipeline
        binds it, and the view is recomputed on every refresh."""
        if _context.CONTEXT in self.tables:
            # The context is no input with a delta: the view recomputes on
            # every refresh over its one bound row. A delta plan must never
            # read a subset of it, which would break its lower bound of one
            # row (`Knowledge.minRows`, ruling 391, M7).
            self.tables = [t for t in self.tables if t != _context.CONTEXT]
            found = (
                _context.of_sql(query)
                if isinstance(query, str)
                else _context.of_ibis(query, "portable")[1]
            )
            assert found is not None
            self.context = found.to_pyarrow()
        for t in (*self.tables, self.name):
            _refuse_reserved(t)
        # Here for every strategy and every engine's own rows, which skip `weightless`.
        for t in self.tables:
            refuse_weight(self.con.schema(t).names, f"table {t!r}")
        refuse_weight(self.columns, f"the result {self.name!r}")
        self.fallback: str | None = None
        """Why the view has no delta plans and is recomputed, if it is."""
        self.touched: _touched.Touched | None = None
        """How the view is maintained by touched groups (`sverify._touched`)
        when it has no delta plans, if it can be."""
        self.touched_off: str | None = None
        """Why an aggregate without delta plans is recomputed and diffed."""
        self.linear: _linear.Linear | None = None
        """How the view is maintained from a state per group (`sverify._linear`):
        `COUNT`, exact `SUM` and `AVG` (of doubles too), `MIN` and `MAX` per group, or
        `DISTINCT`."""
        self.semi: _semi.Semi | None = None
        """How a view that ends in a semi or anti join is maintained from a
        count per key (`sverify._semi`)."""
        if self.context is not None:
            # A run's environment values change every run (ruling 386, K6).
            if standalone:
                raise NotIncrementalError(
                    f"view {self.name} has no delta rules: {_context.RECOMPUTES}; a view in a "
                    "Pipeline (a node built with .pipe) is recomputed and diffed instead"
                )
            self.deltas, self.fallback = [], _context.RECOMPUTES
            self.plan = written_plan(json.dumps(plan))
            return
        try:
            self.deltas = delta_plans(json.dumps(plan))
        except NotIncrementalError as e:
            try:
                linear = _linear.plan(self.name, query)
            except (UnsupportedError, NotIncrementalError) as refused:  # the other strategies
                linear = f"the state per group could not be planned ({first_line(refused)})"
            if isinstance(linear, _linear.Linear):
                self.deltas, self.linear = [], linear
                self.plan = written_plan(json.dumps(plan))
                return
            try:
                semi = _semi.plan(self.name, query)
            except (UnsupportedError, NotIncrementalError) as refused:  # the other strategies
                semi = f"the count per key could not be planned ({first_line(refused)})"
            if isinstance(semi, _semi.Semi):
                self.deltas, self.semi = [], semi
                self.plan = written_plan(json.dumps(plan))
                return
            if standalone:
                raise NotIncrementalError(
                    f"{e}: a view in a Pipeline (a node built with .pipe) is recomputed "
                    "and diffed instead"
                ) from e
            # An aggregate's own reason (a SUM of doubles) names the operator;
            # for other views the checker's refusal does.
            plain = linear in (_linear.SQL, _linear.NOT_AGGREGATE)
            self.deltas, self.fallback = [], str(e) if plain else str(linear)
            try:
                found = _touched.plan(self.name, query)
            except UnsupportedError as refused:  # recomputed and diffed
                found = f"they could not be planned ({first_line(refused)})"
            if isinstance(found, _touched.Touched):
                self.touched = found
            elif found not in (_touched.NOT_AGGREGATE, _touched.SQL):
                self.touched_off = found
        self.plan = written_plan(json.dumps(plan))

    @property
    def strategy(self) -> str:
        """How a batch changes the view, one of "delta rules", "state per
        group" (`COUNT`, `SUM`, `MIN`, `MAX`, `DISTINCT` or a semi join kept
        from a state per group), "touched groups" (the groups or partitions
        the batch touches, recomputed), "touched frames" (window rows near
        the change, recomputed) or "recompute and diff"."""
        if self.fallback is None:
            return "state per group" if self.linear or self.semi else "delta rules"
        if self.touched is None:
            return "recompute and diff"
        return "touched frames" if self.touched.framed is not None else "touched groups"

    @property
    def cause(self) -> str | None:
        """Why the view has no delta rules, or None where it has them (or
        a state per group). For a recompute, the operator that causes it."""
        if self.fallback is None:
            return None
        off = f"; no touched groups: {self.touched_off}" if self.touched_off else ""
        return f"{self.fallback}{off}" if self.touched is None else self.fallback

    @property
    def recomputed(self) -> bool:
        """The view is recomputed and diffed on every batch."""
        return self.fallback is not None and self.touched is None

    def _refuse_final(self, delta: pa.Table) -> None:
        """Refuse a change that adds, deletes or replaces a row of a final
        bucket that an earlier view dropped into the sink (`past_retention`),
        where this view keeps every bucket (#5169, #5172, ruling 525 R6). The
        sources may have expired the bucket's rows, so an expiry would delete
        the only copy, and a row computed from what is left would replace the
        full one, or stand for a group that a filter had left out. Where the
        record can't say which buckets are final, an addition passes."""
        past = self.past_retention
        if past is None or self._retires() or not delta.num_rows:
            return
        taken = _retention.held_final(rows_of(positive(negated(delta))), past)
        self._refuse_changed(taken, past, "delete or replace")
        if past["final_through"] is not None:
            added = _retention.held_final(rows_of(positive(delta)), past)
            self._refuse_changed(added, past, "add")

    def _refuse_changed(self, rows: pa.Table, past: Mapping[str, Any], how: str) -> None:
        """Refuse a change that would `how` the `rows` of the final buckets
        that `past` names, if there are any."""
        if not rows.num_rows:
            return
        through = past["final_through"]
        way = "Go back to a node that drops its final buckets"
        if past["expired"]:
            why = f"so the sink has the only copy of the {past['expired']} row(s) that the sources "
            why += "deleted of them since. "
            if self.lateness_on is None:
                why += "A node without an `arrives_within` can't go on in this sink. "
                way = "Put the `arrives_within` back"
        else:
            why = "so the sources may have expired their rows and the sink may have the only copy. "
        raise _retention.SinkKept(
            f"{self.name}: the refresh would {how} {rows.num_rows} row(s) "
            f"of final buckets of {past['column']}"
            + ("" if through is None else f" (through {through})")
            + " in the sink. An earlier version of the node dropped those buckets from its state, "
            f"{why}Nothing was written. {way}, or write this node to a new sink and keep the old "
            "one as the record.",
            rows.slice(0, ROWS_SHOWN),
        )

    @property
    def lateness_on(self) -> str | None:
        """The time column of a source's `arrives_within`, None without one.
        What the user declared decides whether an earlier release may have
        dropped this view's final buckets, not whether this one would
        (ruling 518, amendment C): a sink may then hold their only copy."""
        bases = {b for t in self.tables for b in self.pipeline.lineage(t)}
        conds = (self.pipeline.requires.get(b, []) for b in bases)
        return _retention.declared(itertools.chain(*self.requires.values(), *conds))

    def _resumes_unchecked(self, record: Stored | Contract, keeps_retired: bool) -> bool:
        """Whether this view resumes on `record` across the changes of meaning
        it hasn't seen, with the stored rows as an earlier release computed
        them (ruling 518, amendment B). Only where computing them again would
        be refused: the view drops its final buckets, the sink keeps them,
        and the record is from before `Contract.retention`, 0.11 or earlier.
        And only where no unseen change can have moved the rows: its test on
        the plan says so, and no `where` or quarantine decides rows outside
        it. Fixes that `MEANING_CHANGES` doesn't list aren't checked, so the
        view says so at each refresh (`unchecked_since`)."""
        if record.retention is not None or not keeps_retired:
            return False
        if self.context is not None or self._filtered_outside():
            return False
        if any(getattr(s, "_unnamed", False) for s in self.pipeline.sources.values()):
            return False  # its cursor may be another column's, and nothing is compared
        if self.retention is None:
            # It keeps every bucket now (#4304, #4305), so its sources' next
            # expiry would reach the final ones, or 0.11 stored wrong ones
            # (#4465, #4475).
            return False
        unseen, known = self._unseen(record), self._known_at(record)
        here = self._changed_here(unseen or ())
        return bool(unseen) and not any(c in known or can_move(c, self.plan) for c in here)

    def _changed_here(self, entries: Iterable[str]) -> list[str]:
        """Those of `entries` whose fix changed what the engine that this view
        runs on gives (`MEANING_ENGINES`)."""
        from sverify.routes import engine_name

        engine = engine_name(self.engine)
        return [c for c in entries if engine in MEANING_ENGINES.get(c, (engine,))]

    def _filtered_outside(self) -> bool:
        """Whether a source's `where` or a condition that sets rows aside
        decides this view's rows. `arrives_within` under the quarantine
        policy sets none aside: a late batch holds the node."""
        aside, opaque = self.set_aside()
        rules = (json.loads(text) for conds in aside.values() for text in conds)
        bases = {b for t in self.tables for b in self.pipeline.lineage(t)}
        given = (getattr(self.pipeline.sources.get(b), "_given", None) for b in bases)
        return (
            bool(opaque)
            or any(rule[:2] != ["table", ArrivesWithin.__name__] for rule in rules)
            or any(w is not None for w in given)
        )

    def _as_now[R: (Stored, Contract)](self, record: R, keeps_retired: bool) -> R:
        """`record` as this release would have written it, where this view
        resumes on it: across changes of meaning that changed another engine's
        results (`_changed_here`) or that nothing says moved the rows
        (`_resumes_unchecked`), with columns added to its tables that it
        doesn't read, or where only what the view knows differs
        (`unseen_changes`). A sink compares the plan's digest and the
        conditions to tell whether it holds this view's state."""
        if record.plan != self.digest:
            unseen = self._unseen(record)
            if unseen is not None and (
                not self._changed_here(unseen) or self._resumes_unchecked(record, keeps_retired)
            ):
                record = replace(record, plan=self.digest)
        if record.conditions:
            now = self.set_aside()[0]
            marks = marks_between(record.conditions, now)
            if marks and not self._changed_here(marks):
                record = replace(record, conditions=now)
        return record

    @functools.cached_property
    def known(self) -> tuple[str, ...]:
        """What this view and those that it reads know (`known_changes`)."""
        read = (self.pipeline.sources[t] for t in self.tables if t in self.pipeline.sources)
        held = (self.con.schema(t) for t in self.tables)
        found = set(known_changes(self.query, read, held))
        views = (self.pipeline.views.get(t) for t in self.tables)
        found.update(c for v in views if v is not None for c in v.known)
        return tuple(c for c in KNOWABLE if c in found)

    @functools.cached_property
    def digest(self) -> str:
        """The digest that this view's sinks record (`plan_digest`)."""
        return plan_digest(self.plan, changes_of(self.plan, self.known), self.semantics)

    def _known_at(self, record: Stored | Contract) -> tuple[str, ...]:
        """`known`, with #5801 also where a source was partitioned by `file` at the version
        `record` read, or that version's metadata can't be read any more. A record of 0.13
        or later, which have the entry, holds in its digest what its view knew."""
        wrote = release(record.sverify or "")
        if "#5801" in self.known or (wrote is not None and wrote >= (0, 13, 0)):
            return self.known
        for t, version in record.sources.items():
            columns = getattr(self.pipeline.sources.get(t), "_partitioned_by", None)
            if columns is None:
                continue
            try:
                was = any(c.lower() == "file" for c in columns(version))
            except Exception:  # noqa: BLE001 - expired from the log, or any other reason
                was = True
            if was:
                return tuple(c for c in KNOWABLE if c in ("#5801", *self.known))
        return self.known

    def _unseen(self, record: Stored | Contract) -> tuple[str, ...] | None:
        return unseen_changes(record.plan, self.plan, self.semantics, self._known_at(record))

    def _mismatch(self, stored: Stored) -> str | None:
        """Why `stored` is not this view's state at the versions the pipeline
        holds its inputs at, or None if it is."""
        if self.context is not None:
            # Its rows hold the last run's binding; this run binds anew (D80, #4300).
            return "it reads the context, which every run binds anew"
        unseen = self._unseen(stored)
        moved = self._changed_here(unseen or ())
        if unseen is None or (moved and not self._resumes_unchecked(stored, stored.keeps_retired)):
            if stored.semantics is not None and stored.semantics != self.semantics:
                return (
                    f"the plan was verified under semantics={stored.semantics!r}, "
                    f"and is now under semantics={self.semantics!r}"
                )
            if moved:
                what = ", ".join(moved)
                return f"sverify changed what this plan computes ({what})"
            now = _plugins.runtime(self.engine)["sverify"]
            if stored.sverify is None or stored.sverify == now:
                return "the plan changed: the query, or the columns of a table it reads"
            return (
                "the plan changed: the query, the columns of a table it reads, or how sverify "
                f"reads it since {stored.sverify}, which the upgrading page lists"
            )
        lineage: dict[str, int] = {}
        for t in self.tables:
            lineage.update(self.pipeline.lineage(t))
        if stored.sources != lineage:
            have = ", ".join(f"{t}@v{n}" for t, n in lineage.items())
            want = ", ".join(f"{t}@v{n}" for t, n in stored.sources.items())
            return f"stored from {want}, the pipeline holds {have}"
        if stored.table_ids:
            # The tables it read are the ones the pipeline holds (#5798): a source dropped and
            # created again at the same version has the same lineage and the rows of another.
            ids = table_ids(self.pipeline.sources, self.pipeline.table_ids, lineage)
            for t, now in ids.items():
                if (was := stored.table_ids.get(t)) is not None and (
                    why := table_changed(was, now)
                ):
                    return why
        # Over the tables: the pipeline does not hold this view yet.
        digests: dict[str, str] = {}
        for t in self.tables:
            digests.update(self.pipeline.digests(t))
        if stored.digests != digests:
            # "may": a record of 0.12 has no digest of a stored node's rows (#6086).
            names = {t for t, _digest in stored.digests.items() ^ digests.items()}
            return f"the rows of {', '.join(sorted(names))} may have changed"
        # The state holds the rows the conditions kept (#3688).
        stored = self._as_now(stored, stored.keeps_retired)
        if stored.conditions is None:
            return "the record predates the conditions that set rows aside"
        now, opaque = self.set_aside()
        if opaque:
            return (
                f"a condition that sets rows aside has no stable text ({', '.join(opaque)}), "
                "so a restart cannot tell it from another condition; state it as an Ibis "
                "deferred (`_.amount >= 0`) or SQL to resume"
            )
        if stored.conditions != now:
            changed = remarked(stored.conditions, now)
            return changed or "the conditions that set rows aside changed"
        return None

    def set_aside(self) -> tuple[dict[str, dict[str, str]], list[str]]:
        """The conditions that set rows aside on each source table the view
        is computed from, by text (`condition_text`) with their policy, as
        `Contract.conditions` records them; and the labels of those without
        a stable text. Conditions under the error and hold policies change no
        row, and a restart establishes them again (ruling 412)."""
        out: dict[str, dict[str, str]] = {}
        opaque: list[str] = []
        for base, c in self._setting_aside():
            if (text := condition_text(c)) is None:
                opaque.append(label(c))
                # Recorded under a token of this view alone: another process's
                # record never matches it, so its sink replaces rows another
                # callable kept (#3688).
                text = json.dumps(["opaque", label(c), self._token])
            out.setdefault(base, {})[marked(text, self._plans_of(base, c))] = "quarantine"
        return out, sorted(set(opaque))

    def _setting_aside(self) -> Iterator[tuple[str, Condition]]:
        """Each condition that sets rows aside on a source table the view is
        computed from, with that table."""
        for t in self.tables:
            for base in self.pipeline.lineage(t):
                policies = self.pipeline.policies.get(base, {})
                for c in [*self.pipeline.requires.get(base, []), *self.requires.get(base, [])]:
                    if policies.get(label(c)) == "quarantine":
                        yield base, c

    def _refuse_unmaintained(self, plan: dict) -> None:
        """Refuse a view whose engine can't maintain its `plan`, or the check of
        a condition that sets rows aside (`Store.refuse_plan`, #6045)."""
        refuse = type(self.store).refuse_plan
        try:
            refuse(plan)
        except UnsupportedError as e:
            raise Unsupported(f"{self.name} can't be maintained: {e}") from e
        for base, c in self._setting_aside():
            for check in self._plans_of(base, c):
                try:
                    refuse(json.loads(check))
                except UnsupportedError as e:
                    raise Unsupported(
                        f"{self.name} can't be maintained: {label(c)}, which sets rows of "
                        f"{base} aside: {e}"
                    ) from e

    def _plans_of(self, base: str, c: Condition) -> list[str]:
        """The plans that check `c` on the source table `base`. One without a
        plan runs as the user's SQL or Ibis's, which no entry changes."""
        return [
            json.dumps(plan)
            for name, request in self.pipeline.checks.get(base, [])
            for stated, plan in zip(request["labels"]["requires"], request["requires"], strict=True)
            if stated == f"{name}: {label(c)}"
        ]

    def _engine_change(self, stored: Stored) -> tuple[str | None, str | None]:
        """What a record that names other engines or releases than this run's
        means for resuming from it: `(reason, note)`, a reason to recompute the
        view instead, or a note on the resumed one, or neither. A record without
        the fields (written before them) says nothing. A field this run cannot
        tell yet (Snowflake's version before its first query) is no change, except
        for a view the change would recompute: there it could be one.

        A view that is recomputed and diffed resumes, as the diff is sound for any
        state. A view maintained from the state resumes where its plan is
        determined and, on another engine, where both give the same rows
        (`_same_rows_on`), so a delta retracts the row the state holds. Else it
        is recomputed once. Another version of one engine is taken to give the
        same doubles (ruling 654, E4). The release alone is recorded in
        `record_changes`."""
        now = _plugins.runtime(self.engine)
        self.record_changes = {
            f: (was, now[f])
            for f in _plugins.RUNTIME_FIELDS
            if (was := getattr(stored, f)) is not None and now[f] is not None and was != now[f]
        }
        moved = {
            f: (was, now[f] or "unknown")
            for f in ("engine", "engine_version")
            if (was := getattr(stored, f)) is not None and was != now[f]
        }
        if not moved:
            return None, None
        text = ", ".join(f"{f.replace('_', ' ')} {a} → {b}" for f, (a, b) in moved.items())
        diffed = (
            self.fallback is not None
            and self.touched is None
            and self.linear is None
            and self.semi is None
        )
        changed = "changed" if moved.keys() & self.record_changes.keys() else "may have changed"
        cause = None
        if not diffed:
            if not self.deterministic:
                cause = "the plan leaves a value open"
            elif "engine" in moved and not self._same_rows_on(*moved["engine"]):
                cause = "the two may round a double differently"
        if cause is None:
            return None, f"the engine changed: {text}" if changed == "changed" else None
        return f"the engine {changed} ({text}) and {cause}", None

    def _same_rows_on(self, *engines: str) -> bool:
        """Whether the view's rows are the same on each of `engines`, bit for bit (rulings
        521, H10, and 654): each row decision is exact there (`Report._rows_exact`), and each
        double has a bound of zero or is a sum the store keeps exactly."""
        if (report := self._whole_report()) is None:
            return False
        exact = report._rows_exact or {}
        doubles = [c for c, t in report.output.items() if t.is_floating()]
        return all(exact.get(e) and not self._inexact(report, e, doubles) for e in engines)

    def may_differ_on(self, engine: str | None) -> bool:
        """Whether `engine`, as a sink's record names it, is another one than the view's and
        may give other rows (`_same_rows_on`)."""
        now = _plugins.runtime(self.engine)["engine"]
        if engine is None or now is None or engine == now:
            return False
        return not self._same_rows_on(engine, now)

    def _whole_report(self) -> Report | None:
        """The report that bounds the doubles of the view's rows: its whole query's, or its
        own where the view is SQL; None where there is none."""
        if not isinstance(self.query, ir.Table):
            return None if self._prov is None else self._prov.report
        try:
            return self._joined_report()
        except UnsupportedError:
            return None

    def _inexact(self, report: Report, engine: str, doubles: list[str]) -> list[str]:
        """Those of the view's `doubles` that `engine` may round in its own way: `report`
        proves no bound of zero for them there, and they aren't sums the store keeps exactly."""
        from sverify.routes import epsilon_on

        kept = self.linear is not None and bool(self.linear.exact)
        bounds = epsilon_on(report, engine)
        return [
            c
            for c in doubles
            if bounds.get(c, {}).get("bounds", {}).get("abs", {}).get("value") != 0
            and not (kept and isinstance(self.query, ir.Table) and sums_stored(self.query, c))
        ]

    @property
    def check_engine(self) -> Engine:
        """Where the view's data checks run: the transform's `check_engine`,
        else the pipeline's engine (#4502 Z30)."""
        return self.pipeline.engine if self._check_engine is None else self._check_engine

    @property
    def contracted(self) -> bool:
        # A plain function's view requires nothing of each input: {"orders": []}.
        return any(self.requires.values()) or bool(self.guarantees) or bool(self.checked)

    def _check_resumed(self, stored: Stored) -> None:
        """Check on the stored rows each guarantee their record doesn't
        carry (ruling 474, N1). The rows may hold final buckets an earlier
        contract retired, which no precondition of this one bounds, so a new
        guarantee is proved of the live source only. A row that breaks one
        refuses the resume (`StoredRowsBreak`); nothing is written. A guarantee the record
        carries runs no check. It carries none about the table as a whole but a
        key, so another one that is in `resting` is checked (ruling 628)."""
        if stored.contract is None:
            return
        schema = self.table.schema()
        whole = [c for c in self.resting if _retention.whole(c) and not isinstance(c, Unique)]
        lacks = [*stored.contract._unrecorded(self.guarantees, self.not_null, schema), *whole]
        for c in lacks:
            if not violations(self.table, c, self.check_engine):
                continue
            rows = violating_rows(self.table, c, limit=1)
            row = f" such as {rows.to_pylist()[0]}" if rows is not None and rows.num_rows else ""
            out = "Keep the guarantee out of `ensures`"
            if not any(c is g for g in self.guarantees):
                out = (
                    "The guarantee isn't in the node's `ensures`: it follows from a precondition "
                    "before it. Go back to the earlier conditions"
                )
            raise StoredRowsBreak(
                f"{self.name}'s stored rows at {stored.location} break {label(c)}{row}, "
                "which their record doesn't carry: the contract changed over rows it "
                "doesn't bound, such as final buckets retired earlier or rows that a "
                f"source no longer returns. {out}, or write the node to a new sink; nothing "
                "was written",
                broken=c,
                guarantees=lacks,
            )

    def _resting(self, stored: Stored) -> list[Condition]:
        """The guarantees that aren't proved of the stored rows and a batch's together
        (`_retention.hypotheses`), of a view that resumed from `stored`: its sources
        may have forgotten rows (`Pipeline.unanswered`), or its sink keeps final
        buckets that a source expired (#4596). `resumed` says which and why."""
        fell, self._rests_on = self._fallen(stored.retention, self.guarantees)
        if fell:
            self.resumed = (
                f"{self.resumed}; {', '.join(map(label, fell))}: checked on the rows each batch "
                f"changes. It was proved from {self._rests_on}, {_UNCHECKABLE}"
            )
        return fell

    def _fallen(
        self, past: Mapping[str, Any] | None, proved: Sequence[Condition]
    ) -> tuple[list[Condition], str]:
        """Those of `proved`, conditions on the view's rows, that aren't proved of a
        sink's rows, whose record has the `past` retention, and a batch's together; and
        the preconditions that their proofs need, for a message."""
        final = past is not None and past["expired"] != 0 and self.retention is None
        kept = _retention.hypotheses(self.requires, None if final else self.pipeline.unanswered)
        fell = _retention.unproved_from(self.query, self.requires, kept, proved, self.semantics)
        held = {id(c) for cs in kept.values() for c in cs}
        dropped = [(t, c) for t, cs in self.requires.items() for c in cs if id(c) not in held]
        return fell, "; ".join(f"{label(c)} on {t}" for t, c in dropped)

    def _differs(self, state: State, new_tables: Mapping[str, pa.Table | Native]) -> bool:
        """Whether `state` differs from the view's recomputation on `new_tables`,
        over the buckets the view maintains (`_kept`): a sink keeps the final
        buckets the state drops, whose rows the source may have expired."""
        return bool(self._audited(state, new_tables).num_rows)

    def _audited(self, state: State, new_tables: Mapping[str, pa.Table | Native]) -> pa.Table:
        """`_difference` to the view's recomputation on `new_tables`, for an audit: without
        the final buckets of the record where rows of them expired. A view that keeps every
        bucket holds those too, and its sources can't say what they were (#6673)."""
        rows = self._difference(self._finished_on(new_tables), state, new_tables)
        if not rows.num_rows or not self._may_lack_final():
            return rows
        assert self.past_retention is not None
        final = _retention.held_final(rows, self.past_retention)
        return self.store.consolidated(rows, negated(final))

    def _may_lack_final(self) -> bool:
        """Whether this view keeps the record's final buckets, and the sources may lack rows of
        them: some expired, or a source forgets rows, which no record counts. A record that
        doesn't name those buckets leaves nothing out."""
        past = self.past_retention
        if past is None or past["final_through"] is None or self._retires():
            return False
        return past["expired"] != 0 or bool(self._forgetful())

    def _difference(
        self,
        want: pa.Table,
        state: State,
        new_tables: Mapping[str, pa.Table | Native] = MappingProxyType({}),
    ) -> pa.Table:
        """The rows by which `state` differs from the view's rows `want` on `new_tables`, over
        the buckets the view maintains: weight 1 for a row only `want` has, -1
        for one only `state` has."""
        given = weighted(self._kept(fitted(want, self.schema)), 1)
        return self._differing_by_more(
            arrow_of(self._merge(given, self.store.negated(self._kept(state)))), new_tables
        )

    @property
    def reruns_vary(self) -> bool:
        """Whether two computations of the rows on one engine may differ: the
        plan leaves a choice open, or the engine adds doubles up in an order of
        its own, where the state doesn't finish them exactly."""
        if not self.deterministic or isinstance(self.query, str):
            return True
        exact = self.linear is not None and self.linear.exact
        return not exact and _sums_doubles(self.query)

    @property
    def stored_rows_vary(self) -> bool:
        """Whether two runs on one engine may store different rows: the plan leaves a choice
        open, or a double column has no bound of zero. Narrower than `reruns_vary`, which any
        step in SQL over a double makes true. It misses nothing: where the plan is determined,
        runs differ only by how the engine rounds doubles. That reaches a row as a double, which
        `_rounded` names, or through a decision, a conversion or a list that reads one, and the
        rerun check refuses such a node before it has a sink (ruling 654, A2)."""
        return not self.deterministic or bool(self._rounded)

    def _differing_by_more(
        self, rows: pa.Table, new_tables: Mapping[str, pa.Table | Native] = MappingProxyType({})
    ) -> pa.Table:
        """Of the rows by which the stored ones differ from the view's, those
        that the engine's order of adding doubles can't explain (ruling 545), with
        the inputs at `new_tables`."""
        if not rows.num_rows or not (rounded := self._rounded):
            return rows
        rows = beyond_rounding(rows, dict.fromkeys(rounded, 0.0))
        return beyond_rounding(rows, self._largest(rounded, new_tables)) if rows.num_rows else rows

    @functools.cached_property
    def _rounded(self) -> list[str]:
        """The columns whose doubles an engine may give in other last digits when
        it computes them again: those for which the checker proves no bound of
        zero. Every floating one where no report says."""
        from sverify.routes import engine_name

        if not self.reruns_vary:
            return []
        floating = [f.name for f in self.schema if pa.types.is_floating(f.type)]
        report = self._whole_report()
        return (
            floating
            if report is None
            else self._inexact(report, engine_name(self.engine), floating)
        )

    def rounded_apart(self, rows: pa.Table) -> str:
        """What a message adds where a stored row differs from the view's in
        rounded doubles alone, by more than the threshold (ruling 545 R6)."""
        if (found := one_pair(rows, self._rounded)) is None:
            return ""
        column, stored, now = found
        return (
            f" Or the engine added the doubles of {column} in another order, and the two results "
            f"are further apart than sverify allows for: {stored!r} is stored, and {now!r} is "
            "computed now."
        )

    def _largest(
        self, columns: Sequence[str], new_tables: Mapping[str, pa.Table | Native]
    ) -> dict[str, float]:
        """For each of `columns`, the size of the largest finite double it is
        computed from, with the inputs at `new_tables` (#5830). A double that a
        column doesn't read says nothing about how it was rounded, and would hide
        a lost row if it is large."""
        tables = {t: _as_arrow(new_tables.get(t, self.con.get(t))) for t in self.tables}
        names = {t: table.schema.names for t, table in tables.items()}

        @functools.cache
        def largest(t: str, c: str) -> float:
            if not pa.types.is_floating(tables[t].schema.field(c).type):
                return 0.0
            size: Any = _call("abs", tables[t].column(c).cast(pa.float64()))
            return _call("max", size.filter(_call("is_finite", size))).as_py() or 0.0

        return {
            column: max((largest(*c) for c in doubles_of(self.query, column, names)), default=0.0)
            for column in columns
        }

    def _missing(self, stored: pa.Table) -> pa.Table | None:
        """The rows of `stored`, each with its copies, that the view's state
        lacks: all of them where they don't fit its types. None where the two
        don't have the same columns, which only a change of the query does."""
        if set(stored.column_names) != set(self.schema.names):
            return None
        try:
            rows = fitted(stored.select(self.schema.names), self.schema)
        except pa.ArrowException:
            return stored
        if any(rows[f.name].null_count for f in self.schema if not f.nullable):
            return stored  # Spark's merge raises on a NULL that the column can't hold now
        rest = self._merge(weighted(rows, 1), self.store.negated(self.state))
        return expanded(positive(self._differing_by_more(arrow_of(rest))))

    def _compare_resumed(self) -> str | None:
        """Raise `AuditError` unless the state resumed from a sink is the
        view's recomputation on the tables the pipeline holds (ruling 493,
        K13). A cursor source restores its table by reading it again, which
        equals the table as of the cursor only under the source's
        assumption, so only the stored rows still carry what the earlier
        process read. Once per resume; the line the stage's start shows, or
        None where the state was compared already. Where a table's files are gone
        there is nothing to compare with: the batch computes the view again."""
        at = self._uncompared
        if at is None:
            return None
        if self._open_engine:
            self._uncompared = None
            return "audit: not compared, the plan leaves a value open"
        if gone := [t for t in self.tables if _files_gone(self.con.get(t))]:
            at = ", ".join(f"{t}@v{self.pipeline.versions[t]}" for t in gone)
            return f"audit: the stored rows are not compared, the files of {at} are gone"
        self._check_margins({})
        if (rows := self._audited(self.state, {})).num_rows:
            raise AuditError(self._unmatched(at) + self.rounded_apart(rows))
        self._uncompared = None
        return "audit: matches recomputation" + self._audit_leaves_out()

    def _audit_leaves_out(self) -> str:
        """What an audit of the stored rows says it didn't compare: the final
        buckets, which only the sink holds (`_kept`, `_audited`)."""
        past = self.past_retention
        if past is None or not (self._retires() or self._may_lack_final()):
            return ""
        if past["final_through"] is not None:
            return f"; final buckets through {past['final_through']} not compared"
        return "" if past["expired"] == 0 else "; final buckets not compared"

    def _lost_at(self, location: str) -> str | None:
        """Where the rows are stored that this view compares before a batch
        replaces them (`_refuse_lost`): it resumed from them over a source that
        may have forgotten rows they came from (#5369, ruling 533). None where
        it has nothing to compare, or can't; `resumed` says so then."""
        if not self._forgetful():
            return None
        by_group = self.linear is not None or self.touched is not None or self.semi is not None
        if self.fallback is None and not by_group and not _joins.joined(self.query):
            self._by_row_from = location
            return None
        if (why := self._incomparable()) is not None:
            self.resumed = f"{self.resumed}; stored rows not compared, {why}"
            return None
        return location

    def _incomparable(self) -> str | None:
        """Why the resumed rows can differ from the view's although every
        source gives what it gave; None where they can't."""
        if self._open_engine or self.ties_open:
            return "the plan leaves a value open"
        if self.unchecked_since is not None:
            return f"sverify {self.unchecked_since} stored them"
        return None

    def _forgetful(self) -> list[str]:
        """The sources that may no longer return rows the stored ones came from."""
        return sorted(t for t, src in self.pipeline.sources.items() if forgets(src))

    def _all_differing(self) -> pa.Table:
        """The rows by which the state differs from the view on the tables as
        they are (`_difference`)."""
        if self.linear is not None or self._lost_types:
            return self._difference(self._finished_on({}), self.state)
        # On the engine: only the rows that differ come to the process.
        given = self.store.weighted(
            run_plan_on(
                self.pipeline,
                self.plan,
                self.engine,
                {},
                self.tables,
                rows=self.lens_rows,
                keep=self.store.keep,
            )
        )
        stored = self.store.negated(self._kept(self.state))
        return self._differing_by_more(arrow_of(self._merge(self._kept(given), stored)))

    def _unlike(self) -> pa.Table | None:
        """The rows by which the stored state differs from the view on the
        tables as they were restored (`_difference`). Compared once, before the
        first batch that changes the view: later batches only add to it, so a
        key that agreed stays right and one that differed stays unknown (ruling
        533, R7). None where nothing is compared (`_lost_at`)."""
        if self._lost_from is None:
            return None
        rows = self._differing
        if rows is None:
            rows = self._all_differing()
            self._differing = rows
        if self._returned is not None:
            rows = pa.concat_tables([rows, self._returned])
        return rows if rows.num_rows else None

    def _refuse_lost_groups(self, before: pa.Table, old: pa.Table, contrib: pa.Table) -> None:
        """`_refuse_lost` for a view with a state per group: of the groups a
        batch touches, `before` is the state, `old` the stored rows and
        `contrib` what the batch adds, so no other group is computed.

        Inserting a value that a `DISTINCT` stores leaves the sink as it is, and
        right, so only a delete of it is refused, then and later (ruling 533,
        amendment A)."""
        spec = self.linear
        assert spec is not None
        if self._lost_from is None:
            return
        rows = self._difference(self._finished(before, self.schema), old)
        if spec.what != "distinct":
            self._refuse_rows(rows)
            return
        returned = negative(rows)
        if self._returned is not None:
            returned = pa.concat_tables([self._returned, returned])
        weight = contrib.column(_linear.COUNT)
        gone = contrib.filter(_call("less", weight, pa.scalar(0))).select(spec.keys)
        lost = by_keys(returned, spec.columns, gone)
        self._refuse_rows(pa.concat_tables([positive(rows), lost]))
        self._returned = returned

    def _refuse_lost(
        self,
        columns: Sequence[str] | None = None,
        keys: pa.Table | None = None,
    ) -> None:
        """Refuse a change that is computed from rows of which the view no
        longer gives the stored result: a source no longer returns what they
        came from, and what is left would be written over them (#5369, ruling
        533). The change touches the rows whose `columns` equal a row of
        `keys`, all without them."""
        rows = self._unlike()
        if rows is None:
            return
        if keys is not None:
            assert columns is not None
            rows = by_keys(rows, columns, keys)
        self._refuse_rows(rows)

    def _refuse_recomputed(self) -> None:
        """`_refuse_lost` before a batch computes the whole view again, which
        replaces every stored row, also where each comes from one input row (#6197)."""
        if self._by_row_from is None:
            self._refuse_lost()
        elif (why := self._incomparable()) is not None:
            self.differs = f"computed again; stored rows not compared, {why}"
        else:
            self._lost_from = self._by_row_from
            try:
                self._refuse_lost()
            finally:
                self._lost_from = None  # other batches replace no row

    def _refuse_rows(self, rows: pa.Table) -> None:
        """Refuse a change that touches the stored rows `rows`, which differ
        from what the view gives (`_difference`), if there are any."""
        if not rows.num_rows:
            return
        stored = rows_of(positive(negated(rows)))
        n = max(stored.num_rows, rows_of(positive(rows)).num_rows)
        names = ", ".join(self._forgetful())
        put = put_back(self.pipeline.sources.values())
        raise _retention.SinkKept(
            f"{self.name}: the new rows change {n} row(s) stored at {self._lost_from} that the "
            "view doesn't give on what its sources returned when this run started (`rows` of "
            f"this error has some). Nothing was written.{put} Either {names} no longer returns "
            "rows that the stored ones came from, and the sink has the only copy; or rows below "
            "the cursor, or the sink, were changed. Have the source return every row of a group, "
            "partition or key that can still change, or declare `arrives_within` on it where "
            "only recent time buckets change. A total over all time needs all its rows. Write "
            "the node to a new sink to compute it from what is left, and keep this one as the "
            f"record.{self.rounded_apart(rows)}",
            stored.slice(0, ROWS_SHOWN),
        )

    @functools.cached_property
    def _needed(self) -> _needs.Needs:
        return _needs.needs_of(self.plan)

    def _gone_files(self) -> dict[str, str]:
        """The tables of which the source had lost files when this view resumed
        from its sink, each with what is gone in words. Empty for a view that
        this process computed: it is right for the files that were left."""
        return {} if self.stored is None else self._lost_files()

    def _lost_files(self) -> dict[str, str]:
        """`_gone_files`, also for a view that was computed over a sink's record."""
        sources = {t: self.pipeline.sources.get(t) for t in self.tables}
        return {t: lost for t, s in sources.items() if (lost := getattr(s, "_lost", str)())}

    def _refuse_gone(self, deltas: Mapping[str, pa.Table], stale: Collection[str]) -> None:
        """Refuse a batch that may need rows of removed files where the stored
        rows can't show it (ruling 548, amendment C)."""
        if not (gone := self._gone_files()):
            return
        if again := [t for t in self.tables if t in stale and t in self.pipeline.sources]:
            self._refuse_files(
                f"the changes of {', '.join(again)} can't be read, so all rows are computed again"
            )
        batch = {t: d for t in self.tables if (d := deltas.get(t)) is not None and d.num_rows}
        changed = {*batch, *(t for t in self.tables if t in stale)}
        deleting = {t for t in changed if t not in batch or negative(batch[t]).num_rows}
        if (why := self._needed.refused(gone, changed, deleting)) is not None:
            self._refuse_files(why)
        by_group = self.linear is not None or (
            self.touched is not None and self.touched.recompute is not None
        )
        if not by_group and total(arrow_of(self.state)):
            self._refuse_measures(changed)

    def _refuse_measures(self, changed: Collection[str]) -> None:
        """`_refuse_gone` for a batch that touches stored groups."""
        if (gone := self._gone_files()) and self._needed.measured(gone, changed):
            self._refuse_files(_MEASURE)

    def _refuse_recompute(self, instead: str = "") -> None:
        """Refuse to compute the view again, where nobody asked for it and a
        later batch may need removed files. Its stored rows can agree with the
        files that are left and still not show it: a row without a partner in a
        join so far, or a group below the maximum. `instead` is another way out."""
        if not (gone := self._lost_files()):
            return
        tables = set(self.tables)
        deleting = {
            t for t in tables if not getattr(self.pipeline.sources.get(t), "_adds_only", False)
        }
        why = self._needed.refused(gone, tables, deleting)
        if why is None and self._needed.measured(gone, tables):
            why = _MEASURE
        if why is not None:
            self._refuse_files(why, instead)

    def _refuse_files(self, why: str, instead: str = "") -> None:
        gone = "; ".join(self._lost_files().values())
        raise _retention.SinkKept._of_gone_files(
            f"{self.name}: when this run started, {gone}: put them back, and run the job again. "
            f"Nothing was written. The new rows can't be added without those files: {why}. If they "
            f"can't come back, {instead}write the node to a new sink to compute it from what is "
            "left, and keep this one as the record"
        )

    def _refuse_lost_joined(self, deltas: Mapping[str, pa.Table]) -> None:
        """`_refuse_lost` for a join maintained by its deltas: of the stored
        rows of each key that a change of either side has. A changed row that
        finds no partner left gives no row, so the view's change can't tell."""
        if self._unlike() is None:
            return
        found = _joins.sides_of(self.query)
        if isinstance(found, str) and (self.by_row or self.semi is not None):
            # A semi or anti join replaces a stored row where a key comes back or
            # is new, and which rows those are, only the key would tell (#6284).
            self._refuse_lost()
        if isinstance(found, str):
            if self._needed.outer and self._gone_files():
                self._refuse_files(
                    f"stored rows differ from what is left, and {found}, so they can't be matched "
                    "with the new rows"
                )
            self.differs = (
                f"stored rows differ from what the sources return now, not refused: {found}"
            )
            self._lost_from = None  # said once
            return
        for side in found:
            schema = pa.schema([self.schema.field(c) for c in side.columns])
            for part in self._run_deltas(side.deltas, deltas):
                if part.num_rows:
                    keys = part.select(range(len(schema))).rename_columns(schema.names)
                    self._refuse_lost(side.columns, keys.cast(schema, safe=False))

    def _unmatched(self, at: str) -> str:
        """Why the rows stored at `at` differ from the recomputation, by cause:
        each source the view reads that restores by reading its table again,
        a sink changed outside sverify, then sverify."""
        causes = []
        for t in self.tables:
            src = self.pipeline.sources[t]
            if hasattr(src, "reread") and getattr(src, "_durable", lambda: False)():
                assumes = getattr(src, "assumes", None)
                broke = f", which breaks its assumption: {assumes}" if assumes else ""
                causes.append(
                    f"source {t!r} restores by reading its table again, and its table "
                    f"changed below the cursor{broke}"
                )
        if self.unchecked_since is not None:
            causes.append(
                f"they are rows sverify {self.unchecked_since} stored, which this node keeps as "
                "they are: a double it rounded, or a value that a fix since corrects"
            )
        causes += [f"the table at {at} was changed outside sverify", f"sverify is wrong: {_REPORT}"]
        return (
            f"{self.name}: the rows stored at {at} differ from the view recomputed on the "
            f"tables as they are now; nothing was written. Either {'; or '.join(causes)}. "
            "To read the sources again, start the node on a new sink and keep this one "
            f"as the record.{put_back(self.pipeline.sources[t] for t in self.tables)}"
        )

    def _check(
        self,
        table: ir.Table,
        conds: Sequence[Condition],
        what: str,
        named: Condition | None = None,
    ) -> list[Discharged]:
        """Check runtime-checked postconditions on `table` (rows of the view),
        raising `PostconditionError` with "<n> <what> of <view> violate ...",
        which names `named` instead where it is given.
        """
        out = []
        for c in conds:
            if n := violations(table, c, self.check_engine):
                raise PostconditionError(
                    f"{n} {what} of {self.name} violate {label(named or c)}"
                    f"{self._why_resting(table, named or c)}; nothing was applied"
                )
            out.append(Discharged(self.name, label(named or c), ON_DATA))
        return out

    def _why_resting(self, table: ir.Table, c: Condition) -> str:
        """What a message adds where `c`, one of `resting`, fails on `table`."""
        if not any(c is r for r in self.resting):
            return ""
        rows = violating_rows(table, c, limit=1)
        row = f", such as {rows.to_pylist()[0]}" if rows is not None and rows.num_rows else ""
        return f"{row}. It was proved from {self._rests_on}, {_UNCHECKABLE}"

    def _check_change(self, delta: pa.Table, new: pa.Table | Native | None) -> list[Discharged]:
        """Check `checked` on a batch: row conditions on the rows `delta`
        inserts, a cap on the `new` state (None if there is none). `_check_near`
        checks the others."""
        caps = [c for c in self.checked if _on_every_row(c)]
        rowwise = [c for c in self.checked if not _on_state(c)]
        out: list[Discharged] = []
        for conds, rows, what in [
            (rowwise, rows_of(positive(delta)), "inserted row(s)"),
            (caps, new, "row(s)"),
        ]:
            if conds:
                assert rows is not None
                with self._put(rows) as table:
                    out += self._check(table, conds, what)
        return out

    @contextmanager
    def _put(self, rows: pa.Table | Native, name: str = "checked") -> Iterator[ir.Table]:
        """`rows` as a table of the connection, for a check."""
        name = f"{self.name}${name}"
        put_table(self.con, name, rows)
        try:
            yield self.con.table(name)
        finally:
            self.con.drop(name)

    @property
    def _refers(self) -> set[str]:
        """The tables that a checked condition names (`references()`), which the
        query need not read."""
        return {c.table for c in self.checked if isinstance(c, References)}

    def _check_near(
        self,
        deltas: Mapping[str, pa.Table],
        new_tables: Mapping[str, pa.Table | Native],
        gone: Collection[str],
    ) -> list[Discharged]:
        """Check the conditions that stored rows can break together with the rows a batch
        inserts, a key for one, once every table has its change in `deltas`: on the new state's
        rows near the change alone (`TableCondition._reads`), as the state before it met them
        (`self.postconditions`). The connection's tables are the old ones. For a table in
        `gone` they can't be read, and its change names no deleted row, so a reference to it is
        checked on every row."""
        out: list[Discharged] = []
        for c in self.checked:
            if not _on_state(c) or _on_every_row(c):
                continue
            assert isinstance(c, TableCondition)
            other = c.table if isinstance(c, References) else None
            if self.name not in deltas and other not in deltas:
                continue
            if isinstance(c, References) and c.table in gone:
                change = deltas.get(self.name)
                state = self.state if change is None else self._merge(self.state, change)
                parents = new_tables[c.table]
                with (
                    self._put(self.store.expanded(state)) as table,
                    self._put(parents, "referenced") as to,
                ):
                    found = replace(c, table=to.get_name())
                    out += self._check(table, [found], "row(s)", named=c)
                continue
            change = self._projected(self.name, c._reads, deltas)
            inserted = rows_of(positive(change))
            if isinstance(c, References):
                # A row that refers to one the other table loses is as open as an inserted one.
                target = self._projected(c.table, c.others, deltas)
                rows = self._after(self.name, c.cols, change, rows_of(negative(target)))
                parents = self._after(c.table, c.others, target, rows)
                with self._put(rows) as table, self._put(parents, "referenced") as to:
                    found = replace(c, table=to.get_name())
                    out += self._check(table, [found], "row(s)", named=c)
            else:
                rows = self._after(self.name, c._reads, change, inserted, c._near)
                with self._put(rows) as table:
                    out += self._check(table, [c], "row(s)")
        return out

    def _projected(
        self, name: str, cols: Sequence[str], deltas: Mapping[str, pa.Table]
    ) -> pa.Table:
        """The change of the table `name` on `cols` alone, added up; empty without one."""
        cols = list(dict.fromkeys(cols))
        if (delta := deltas.get(name)) is None:
            schema = self.con.schema(name)
            fields = [schema.field(c) for c in cols]
            return weighted_schema(pa.schema(fields)).empty_table()
        return self.store.consolidated(delta.select([*cols, WEIGHT]))

    def _after(
        self,
        name: str,
        cols: Sequence[str],
        change: pa.Table,
        rows: pa.Table,
        near: Callable[[ir.Table, ir.Table], ir.Table | None] = lambda _table, _rows: None,
    ) -> pa.Table:
        """The `cols` of the table `name` after `change`: of its rows that equal one of `rows`
        in them, or that are `near` to one, which the engine finds, and of those that `change`
        inserts."""
        cols = list(dict.fromkeys(cols))
        if rows.num_rows:
            with self._put(rows, "near") as given:
                query = near(self.con.table(name).select(cols), given)
                if query is not None:
                    query = query.group_by(query.columns).aggregate(**{WEIGHT: ibis._.count()})
                    plan = written_plan(plan_json(self.con, query))
                    found = _run(self.con, plan, self.engine, rows="multiset")
                else:
                    keys = rows.rename_columns([f"__sverify_k{i}" for i in range(len(cols))])
                    state = self.pipeline._state_of(name)
                    found = arrow_of(self.store.with_keys(state, cols, keys))
            held = fitted(found.select(change.column_names), change.schema)
            change = self.store.consolidated(held, change)
        # A row deleted that isn't near has a negative weight here, and matters to no check.
        return expanded(positive(change))

    def _assumed(self, prov: Provenance | None, build: bool = False) -> list[_Assumed]:
        """The reports of the transforms in the view's expression (`prov` and
        those it computes its inputs with, `Provenance.upstream`) that assume
        an issue the refresh does not decide, each with the issues to check
        and the tables its check reads by their names here.

        Raises:
            UnsupportedError: A report's check reads a table the view does not
                read: an input computed in the same node (ruling 483, C2, C4).
        """
        out: list[_Assumed] = []
        chain = [prov] if prov else []
        for p in chain:
            chain += [u for u in p.upstream if all(u is not c for c in chain)]
            report = p.report
            issues = frozenset(
                (i.kind, i.expr) for i in report.assumed if not self._decides(i, build)
            )
            if not issues:
                continue
            renamed = dict(p.inputs)
            reads = read_tables(report._assumed_check[0]) if report._assumed_check else None
            if reads is None or {renamed.get(t, t) for t in reads} - set(self.tables):
                # Ruling 483, F, G: the fused query's own report covers every
                # site; where it assumes nothing undecided, nothing is checked.
                if (fused := self._fused_report()) is not None:
                    issues = frozenset(
                        (i.kind, i.expr) for i in fused.assumed if not self._decides(i, build)
                    )
                    return [_Assumed(fused, issues, {})] if issues else []
                # A guard (G, H1): reached only by a query given as SQL text, or
                # a fused report that assumes an undecided issue with no site
                # in its plan (`assumedCheck`'s none), which no test reaches.
                assumed = [i for i in report.assumed if (i.kind, i.expr) in issues]
                labels = ", ".join(dict.fromkeys(_assumption(i) for i in assumed))
                # Ruling 483, C1-C5: refuse where the view is built.
                raise Unsupported(
                    f"cannot maintain {self.name!r}: {p.transform.name} assumes {labels}, "
                    "on an input the node computes itself, which no refresh can check; "
                    f"make the step that produces the input of {p.transform.name} a node "
                    "of its own (`.write(...)`), so its result is a stored table"
                )
            out.append(_Assumed(report, issues, renamed))
        return out

    def _margins(self, prov: Provenance | None) -> list[tuple[Report, Mapping[str, str]]]:
        """The reports whose margin checks guard the view's rows, each with
        the tables it reads by their names here; none where `_reads_exact`.

        A node of several steps is judged by the report of its whole query
        (`_joined_report`) where the last step's own report doesn't see every
        double (`Provenance.doubles_before`): it takes one that an earlier step computes for an
        exact column (ruling 521, H1).

        Raises:
            UnsupportedError: A check reads a table the view doesn't.
        """
        if prov is None or not isinstance(self.query, ir.Table):
            return []
        if not _computes_doubles(self.query.op()) or self._reads_exact(prov):
            return []
        inputs = {*self.tables, _context.CONTEXT}
        if not prov.doubles_before:
            own = {prov.inputs.get(t, t) for t in _margin_reads(prov.report)}
            if own <= inputs:
                return [(prov.report, prov.inputs)] if own else []
        report = self._joined_report()
        reads = _margin_reads(report)
        if other := sorted(reads - inputs):
            raise Unsupported(
                f"cannot maintain {self.name!r}: the check that each double sum is away from its "
                f"filter's threshold reads {', '.join(other)}, which the node doesn't read; "
                "write the step before the filter to a sink of its own (`.write(...)`). "
                f"{_retention.SPLIT}"
            )
        return [(report, {})] if reads else []

    def _reads_exact(self, prov: Provenance) -> bool:
        """Whether each step of the view reads exact values, so that its own
        report judges what it decides: the state per group finishes the sums
        exactly (`Linear.exact`), and no step hands on another double that
        the engine may round, such as `x / 49` or `s / 49`. The last step may
        compute one: its report sees that, over the exact sum."""
        return self.linear is not None and bool(self.linear.exact) and not prov.rounded_before

    def _refuse_rounded(self, target: str) -> None:
        """Refuse a node of several steps in which one decides on a double
        that `target` rounds in an earlier one: the route's threshold rule,
        asked of the whole query. A stage whose reports aren't all proved runs
        because its user allowed that (`refresh(unverified=True)`), and an
        engine's own semantics makes no claim about the portable value."""
        from sverify.routes import decides_on_rounded, verified

        prov = self._prov
        if prov is None or self.semantics != "portable" or not isinstance(self.query, ir.Table):
            return
        if not prov.doubles_before or self._reads_exact(prov):
            return
        chain = [prov]
        for p in chain:
            chain += [u for u in p.upstream if all(u is not c for c in chain)]
        if not all(verified(p.report) for p in chain):
            return
        if decides_on_rounded(self._joined_report(), target):
            raise Unsupported(
                f"{self.name}: a step of the node filters, sorts, groups, joins, compares or "
                f"rounds by a double that an earlier step computes, and {target} rounds that "
                "double, so the node may keep other rows than the portable semantics. Nothing was "
                "stored. Compute the double in DECIMAL, or write the earlier step to a sink of "
                f"its own (`.write(...)`), whose table fixes its values. {_retention.SPLIT}"
            )

    def _check_margins(self, new_tables: Mapping[str, pa.Table | Native]) -> None:
        """Run the margin checks of `margins` on the view's inputs at
        `new_tables`, as `Report.run` does before its plan
        (`Report._check_margins`): a filter on a double sum keeps the portable
        semantics' groups only where every sum is away from the threshold. Those
        of an unverified node too: its sink's rows must be reproducible as well.

        Raises:
            PreconditionError: A group is too close. Nothing is stored.
            UnsupportedError: `_refuse_rounded`.
        """
        from sverify.routes import engine_name

        target = engine_name(self.engine)
        self._refuse_rounded(target)
        if not self.margins:
            return
        with _at_new(self.pipeline, new_tables, self.tables):
            for report, renamed in self.margins:
                try:
                    report._check_margins(
                        self.con, self.engine, target, True, renamed=renamed, stores=True
                    )
                except PreconditionError as e:
                    from sverify.report import MARGIN_EXITS

                    why = str(e).partition(MARGIN_EXITS)[0].removesuffix(".")
                    raise PreconditionError(
                        f"{self.name}: {why}. Nothing was stored. Write the aggregate to a sink "
                        "of its own, which keeps exact sums, and filter in the next node; or "
                        "keep the values away from the threshold by a precondition, or sum in "
                        f"DECIMAL. If you split the node: {_retention.SPLIT[0].lower()}"
                        f"{_retention.SPLIT[1:]}"
                    ) from e

    def _joined_report(self) -> Report:
        """The report of the view's whole query over its base tables, from the
        preconditions it states on them and no postcondition."""
        if self._joined is None:
            self._joined = joined_report(self.query, self.requires, self.semantics)
        return self._joined

    def _fused_report(self) -> Report | None:
        """`_joined_report`, where its check of the assumed preconditions
        reads only tables the view reads, or it assumes nothing the view does
        not decide; else None (ruling 483, F, G)."""
        if isinstance(self.query, str):
            return None
        report = self._joined_report()
        if all(self._decides(i) for i in report.assumed):
            return report
        check = report._assumed_check
        if check is None or set(read_tables(check[0])) - set(self.tables):
            return None
        return report

    def _decides(self, issue: Issue, build: bool = False) -> bool:
        """Whether the view's state decides `issue` itself, from its spec
        (ruling 483, C7, D1, D3, D5): the view keeps a state per group, its
        plan has one aggregate and no window, so an issue at a column alone
        (`$i`, or `$i PAIR $j`) is at that aggregate, and the issue is, on a
        batch, or at a `build` (`init`) where the spec says so
        (`_linear.Linear.decided`):
        - a sum that leaves its type, where the state decides it (ruling 489
          B5): the issue is at a sum of the one aggregate, and it is decided
          where the state decides every sum it can be at, or where it is at
          an integer `SUM`'s column by name. The state decides an integer
          `SUM` and a decimal `SUM` or `AVG` whose state has fewer than 38
          digits (`_linear.decides`). No build and no refresh commits a group
          whose sum left the state's type (E1), because
          - the state's plans add the sum up at 38 digits (`_linear._at`),
            and on every engine a `SUM` at DECIMAL(38, s) is exact or stops
            the statement, never wraps or rounds (the engines' facts:
            duckdb-decimal-arith, polars-decimal-arith, spark-decimal-arith
            under ANSI);
          - where the sum becomes the state, in `init`, `merge` and
            `regroup`, an integer `SUM` is narrowed to BIGINT, which raises
            exactly where it left 64 bits (`_linear.WIDE`, ruling 485), and a
            decimal sum is tested against its state's type by the store
            (`_linear.fitted`), on every path that makes a state; the refresh
            holds on either check (`_sums_checked`, `CheckFired`);
          - a changed row's value times its weight is computed at 38 digits
            for an integer, where it always fits, and for a decimal at the
            state's type, as before, and ends the statement where it leaves
            the type the engine gives it, never wrapping or rounding (a
            product Spark would round, the writer refuses);
          or
        - an overflow to ±∞ of a measure the state finishes exactly
          (`_exact_sum.attach`), which gives the model's value under every
          semantics: it raises where the profile does, else gives ±∞."""
        spec = self.linear
        if spec is None or not _one_aggregate(self.plan):
            return False
        if issue.kind == SUM_OVERFLOW:
            if re.fullmatch(r"\$\d+", issue.expr) and issue.column in spec.decided:
                return True
            # A build decides an integer SUM only: it checks a decimal sum on
            # the whole input before `init` narrows it (ruling 489 D9, D10).
            held = {c for c, t in spec.wide.items() if not build or t == dt.int64}
            return bool(spec.sums) and all(c in held for c in spec.sums)
        if issue.kind == INFINITE and re.fullmatch(r"\$\d+|\(\$\d+ PAIR \$\d+\)", issue.expr):
            return _shown_args(issue.shown) in {e.args for e in spec.exact}
        return False

    def _first_run(self) -> tuple[pa.Table | Native, tuple[pa.Table, State] | None]:
        """The view's rows on its inputs as they are, and with exact measures
        the state per group too (`_exact_on`), once the assumed preconditions
        hold on them, a build's among them (`_check_assumed`)."""
        self._check_assumed({})
        self._check_assumed({}, self._build_only)
        self._check_margins({})
        if (first := self._exact_on({})) is not None:
            return first[0], first
        rows = _run(
            self.con,
            self.plan,
            self.engine,
            keep=self.store.keep,
            tie_free=self.tie_free,
            rows=self.lens_rows,
        )
        return rows, None

    def _check_assumed(
        self,
        new_tables: Mapping[str, pa.Table | Native],
        assumed: Sequence[_Assumed] | None = None,
    ) -> None:
        """Check the assumed preconditions of each report in `assumed` on every
        row of the view's inputs at `new_tables` (`Report._assumed_broken`). A
        breach is a run-time check that fired (`CheckFired`): the refresh holds
        and commits nothing, as `Report.run` refuses the batch (ruling 483,
        A6, A7). `assumed`: these in place of `self.assumed`."""
        assumed = self.assumed if assumed is None else assumed
        if not assumed:
            return
        with _at_new(self.pipeline, new_tables, self.tables):
            for a in assumed:
                if broken := a.report._assumed_broken(self.con, self.engine, a.renamed, a.issues):
                    # Named as the plan's own guards name a check, the issue,
                    # and with the precondition as a report names it (ruling
                    # 483, A6): never the data (ruling 258).
                    raise CheckFired(
                        ", ".join(dict.fromkeys(i.kind for i in broken)),
                        ", ".join(dict.fromkeys(_assumption(i) for i in broken)),
                    )

    def _prove_again(self, query: ir.Table | str) -> tuple[list[Condition], Report | None]:
        """Prove `not_null` and the guarantees again for `query`: the contract's report was
        proved of the schemas that the node was made over, and a source column may be NULL now
        (#6662, #6695). Returns the guarantees that no longer hold, and the report on all."""
        if not isinstance(query, ir.Table) or not (self.not_null or self.guarantees):
            return [], None
        # A precondition on a table that the query doesn't read says nothing about its rows.
        reads = {op.name for op in query.op().find(ops.DatabaseTable)}  # type: ignore[attr-defined]
        requires = {t: cs for t, cs in self.requires.items() if t in reads}
        prove = functools.partial(
            verify,
            query,
            requires=requires,
            semantics=self.semantics,  # type: ignore[arg-type]
            counterexamples=0,
            on_inferred="off",
        )
        report = of_held = prove(ensures=self.guarantees)
        held = [report._holds(e) for e in report.ensures]
        kept, fell = (
            [g for g, ok in zip(self.guarantees, held, strict=True) if ok is want]
            for want in (True, False)
        )
        if fell:
            of_held = prove(ensures=kept)
        self.not_null = proved_not_null(of_held) if of_held._proved else []
        return fell, report

    def _replan(self, changed: set[str]) -> None:
        """Plan the view again over the current schemas of the `changed`
        tables it reads, and recompute it. Refused where that takes a final
        bucket's row that an earlier view dropped out of the sink (#5172). A
        sum of doubles that isn't exact may come out in other digits, and is
        refused too, though the source still has its rows."""
        past, final = self.past_retention, None
        if past is not None and not self._retires():
            final = _retention.held_final(expanded(arrow_of(self.state)), past)
        query = self.query
        if not isinstance(query, str):
            old = [op for op in query.op().find(ops.DatabaseTable) if op.name in changed]
            new = {op: self.con.table(op.name).op() for op in old}
            query = query.op().replace(new).to_expr()  # type: ignore[attr-defined]
        self.query = query
        self._plan(query, standalone=False)
        self._prove_again(query)
        self._joined = None
        self.margins = self._margins(self._prov)
        result, first = self._first_run()
        self.groups = first[1] if first else self._groups_on({})
        result = self._retyped(result)
        self._set_schema(result.schema)
        self.state = self._merge(self.store.weighted(result), keep=self.store.keep)
        if past is not None and final is not None:
            missing = self._missing(final)
            self._refuse_changed(final if missing is None else missing, past, "delete or replace")
            if past["final_through"] is not None and missing is not None:
                now = _retention.held_final(expanded(arrow_of(self.state)), past)
                old = weighted(fitted(final.select(self.schema.names), self.schema), -1)
                more = expanded(positive(arrow_of(self._merge(weighted(now, 1), old))))
                self._refuse_changed(more, past, "add")
        self._record(None)
        self._publish()
        self.table = self.con.table(self.name)

    def _stated(self, schema: pa.Schema, asks: Callable[[str, pa.DataType], bool]) -> pa.Schema:
        """`schema`, the engine's, with the type the query states of each column
        that has another one (`_other_type`), where `asks` says so of its name
        and the stated type: a column of typed NULLs, whose type the plan lost
        (#5452)."""
        # The query's schema, not `Report.output`, which gives a NULL the
        # narrowest integer: values that come later need the stated width.
        if not isinstance(self.query, str):
            stated = dict(self.query.schema().items())
        else:
            stated = {} if self._prov is None else dict(self._prov.report.output)
        fields = []
        for f in schema:
            # A time stays as the engine gives it: Delta has no such type.
            if (ty := stated.get(f.name)) is not None and not ty.is_time():
                want = f.with_type(ty.to_pyarrow())
                if pa.types.is_timestamp(want.type) and want.type.unit in ("s", "ms"):
                    want = want.with_type(pa.timestamp("us", want.type.tz))  # as sverify reads one
                (want,) = instants_schema(pa.schema([want]))
                if _other_type(f.type, want.type) and asks(f.name, want.type):
                    f = want
            fields.append(f)
        return pa.schema(fields, metadata=schema.metadata)

    def _retyped(self, result: pa.Table | Native) -> pa.Table | Native:
        """The view's first rows, with the types it states where a column holds
        only NULLs (`_stated`)."""
        held: list[pa.Table] = []

        def empty(name: str, _: pa.DataType) -> bool:
            if not held:
                held.append(arrow_of(result))
            return held[0].column(name).null_count == held[0].num_rows

        schema = self._stated(result.schema, empty)
        if schema.equals(result.schema):
            return result
        self._lost_types = True
        return fitted(held[0], schema)

    def _set_schema(self, schema: pa.Schema) -> None:
        self.schema = schema = modelled_schema(schema)
        what = f"view `{self.name}`"
        self._merge = Merger(self.con, weighted_schema(schema), self.store, what)
        """Adds up weighted tables of the view's rows by a plan Lean
        checked."""

    def _record(self, delta: pa.Table | None) -> None:
        """The state changed by `delta` (None: replaced). The change is kept
        for the sinks that have not written it yet."""
        self.serial += 1
        # A write whose acknowledgement was lost may have landed: its sink
        # writes on from it, as from one it wrote (#4322).
        pending = [s._pending[0] for s in self._sinks if s._pending is not None]
        written = [*(s._written for s in self._sinks if s._written is not None), *pending]
        if written:
            # A new list: `_commit` keeps the old one by reference to restore.
            log = [*self._log, (self.serial, delta)]
            self._log = [(n, d) for n, d in log if n > min(written)]
        else:
            self._log = []

    def _floor_watermark(self, record: Mapping[str, Any] | None) -> None:
        """The view's largest `ts` is the source's, and at least what the final
        buckets of `record` (`Contract.retention`) need, on whose rows it goes
        on: deleted latest rows don't move the watermark back and reopen a
        final bucket (ruling 468, amendment A)."""
        spec = self.retention
        if spec is None or record is None or record.get("final_through") is None:
            return
        key = (spec.table, spec.ts)
        floor = spec.floor(record)
        now: Any = self.pipeline.latest.get(key)
        if now is None or now < floor:
            self.pipeline.latest[key] = floor

    def _refuse_other_buckets(self, stored: Stored | Contract, location: str) -> None:
        """Refuse to go on from the sink at `location` where this view can't tell the final
        buckets of its record `stored` (`Contract.retention`) among its own. A late row
        would replace a final row of the sink with what the sources still hold, or an expiry
        would delete one. So the view keeps the record's column, also where only its name is
        new (#5866, #6666). After a changed query, none of its buckets lies across the end of
        the final time (#6679, ruling 671). A record of 0.13 or earlier names only the start of
        the last one: a bucket of the view has to start there too, and with a bound its end is
        taken (`_take_retention`). Without one nothing trims the view, so it stops."""
        record = stored.retention
        if record is None or (record["final_through"] is None and record["expired"] == 0):
            return  # no bucket was final
        column, through, spec = record["column"], record["final_through"], self.retention
        holds = f"{self.name}: the sink {location} holds final buckets of {column}" + (
            "" if through is None else f", through {through}"
        )
        i = self.schema.get_field_index(column)
        if spec is not None and column != spec.column:
            now = f"now drops its final buckets by {spec.column}"
        elif i < 0 or not pa.types.is_temporal(self.schema.field(i).type):
            now = f"has no time column {column} now"
        elif through is None or self._unseen(stored) is not None:
            return  # it can't say which are final, or the query is the one it was
        elif (buckets := _retention.buckets_of(self.query, column)) is None:
            now = f"has no buckets of a fixed width in {column} now"
        elif (end := _retention.final_end(record)) is None:
            starts = not _retention.splits(buckets, datetime.fromisoformat(through))
            if starts and spec is not None:
                return
            if starts:
                raise _retention.SinkKept(
                    f"{holds}, and the plan of the node changed: the query, or how sverify reads "
                    f"it. The record, which sverify {stored.sverify or '0.13 or earlier'} wrote, "
                    "doesn't say where the last of them ends, and the node has no arrives_within, "
                    "so it could open a final bucket whose rows the source no longer has. "
                    "Nothing was written. Write the node to a new sink and keep this one as the "
                    "record, or go back to the earlier release. If you changed the query, refresh "
                    "once with the unchanged query first, which stores the end."
                )
            now = f"has no bucket now that starts at {through}"
        elif _retention.splits(buckets, end):
            now = f"has a bucket now that is final before {end.isoformat()} and open after it"
        else:
            return
        raise _retention.SinkKept(
            f"{holds}, and the node {now}. The record can't tell a new name for the same buckets "
            "from other buckets, as of an arrives_within on another time column, where a "
            "refresh could replace a final bucket whose rows the source no longer has. "
            f"Nothing was written. Keep the buckets in {column}, by the arrives_within they "
            "had, or write the node to a new sink and keep this one as the record."
        )

    def _take_retention(self, stored: Stored | Contract, location: str) -> None:
        """Go on from the final buckets and the count of expired rows that the record
        `stored`, of the sink at `location`, names. One of 0.13 or earlier doesn't say where
        they end: the view's own bucket that starts there does (ruling 671, amendment A)."""
        self._refuse_other_buckets(stored, location)
        if (record := stored.retention) is not None:
            buckets = _retention.buckets_of(self.query, record["column"])
            self.past_retention = record = _retention.with_end(record, buckets)
            self.expired_rows = record.get("expired")
            self._floor_watermark(record)

    def _take(self, change: pa.Table, stored: Stored) -> None:
        """Take the rows of `stored`, which another job computed for this very
        state, as the view's own (#5217); `change` is the change from them to
        the view's. A guarantee their record lacks is checked, as at a resume;
        where a row breaks it the view keeps its own rows, so the next refresh
        checks again. The record's final buckets and its count of expired rows
        hold for this view too, once it has the rows: the sink may have their
        only copy."""
        pipe, theirs = self.pipeline, negated(change)
        before = self.state, self.serial, self._log
        final = self.past_retention, self.expired_rows, dict(pipe.latest)

        def back() -> None:
            self.state, self.serial, self._log = before
            self.past_retention, self.expired_rows, pipe.latest = final
            if change.num_rows:
                self._publish()

        with _Changing(pipe, back):
            self._take_retention(stored, stored.location)
            if not change.num_rows:
                return
            self.state = self._merge(self.state, theirs, keep=self.store.keep)
            self._record(theirs)
            self._publish()
            self._check_resumed(stored)
            self._check(self.table, self.checked, "row(s)")
        self._took = stored.location

    def changes_since(self, serial: int) -> pa.Table | None:
        """The view's change since its state at `serial`, as a weighted
        table; None if it is not known (the state was replaced since)."""
        if serial == self.serial:
            return weighted(self.schema.empty_table(), 1)
        parts = [d for n, d in self._log if n > serial]
        if len(parts) != self.serial - serial or any(d is None for d in parts):
            return None
        return self._added([d for d in parts if d is not None])

    def _added(self, parts: Sequence[pa.Table]) -> pa.Table:
        """Weighted tables in the view's schema added up in one merge: one at
        a time, k pending parts cost k merges of a growing total."""
        empty = weighted(self.schema.empty_table(), 1)
        schema = empty.schema
        rows = pa.concat_tables([empty, *(to_schema(p, schema) for p in parts)])
        return arrow_of(self._merge(rows))

    def _publish(self) -> None:
        put_table(self.con, self.name, self.store.expanded(self.state))

    @property
    def versions(self) -> dict[str, int]:
        """The version of every source the view reads, e.g. `{"orders": 41}`
        (shown as `orders@v41`)."""
        return self.pipeline.lineage(self.name)

    def rows(self) -> list[Row]:
        """The view's contents as a bag of rows, in a canonical order. A view
        that retires buckets holds the buckets after `retired_through`."""
        rows = arrow_rows(expanded(arrow_of(self.state)))
        return sorted(rows, key=lambda r: repr(row_key(r)))

    def recompute(self) -> list[Row]:
        """The view computed from scratch, for checking."""
        rows = arrow_rows(
            _run(self.con, self.plan, self.engine, tie_free=self.tie_free, rows=self.lens_rows)
        )
        return sorted(rows, key=lambda r: repr(row_key(r)))

    def apply(self, changes: Mapping[str, Changes]) -> None:
        """Apply changes to base tables, and to every view of the pipeline."""
        self.pipeline.apply(changes)

    def _weighted(self, result: pa.Table) -> pa.Table:
        """A delta plan's result (the view's columns, then the weight) as a
        weighted table in the view's schema."""
        return fitted(result, weighted_schema(self.schema))

    def _delta(self, deltas: Mapping[str, pa.Table]) -> pa.Table:
        """The view's change, from its delta plans, as a weighted table. The
        tables hold their old contents; `t$delta` is loaded with each input's
        change."""
        return self._added([self._weighted(r) for r in self._run_deltas(self.deltas, deltas)])

    def _run_deltas(self, plans: Sequence[str], deltas: Mapping[str, pa.Table]) -> list[pa.Table]:
        """The results of delta plans over the view's inputs: the tables hold
        their old contents, and `t$delta` each input's change."""
        con = self.con
        try:
            for t in self.tables:
                _load_delta_table(con, t, deltas.get(t))
            return [_run(con, plan, self.engine, rows=self.lens_rows) for plan in plans]
        finally:
            for t in self.tables:
                con.drop(t + _DELTA)

    def _touched_change(
        self, deltas: Mapping[str, pa.Table], new_tables: Mapping[str, pa.Table | Native]
    ) -> tuple[pa.Table, int, str]:
        """The view's change by touched groups (`sverify._touched`), as a
        weighted table; how many groups (or, for framed windows, rows) it
        recomputed; and how: "groups", "frames", or "diff" where neither
        applies to the batch. The input's change comes from its delta plans;
        its group keys pick the groups, and the view over the new input rows
        of those keys replaces the state's rows of the same keys
        (`TouchedGroups.touched_sound`). Framed windows replace the rows of
        the touched partitions near the changed times (`_touched.Framed`,
        `TouchedFrames.framed_batch`)."""
        spec = self.touched
        assert spec is not None
        con = self.con
        empty = weighted(self.schema.empty_table(), 1)
        parts = [r for r in self._run_deltas(spec.deltas, deltas) if r.num_rows]
        if not parts:
            return empty, 0, "groups"
        rows = pa.concat_tables(
            [r.select(range(r.num_columns - 1)).rename_columns(spec.input_names) for r in parts]
        )
        fr = spec.framed
        if fr is not None and rows.column(fr.ts).null_count:
            fr = None  # a NULL time is in no frame: recompute the partitions
        if fr is None and spec.recompute is None:
            self._refuse_lost()
            return self._diff(self._finished_on(new_tables)), 0, "diff"
        names = (self.name + "$in", self.name + "$keys", self.name + "$range")
        keys = None
        span: list[Any] = []
        olo = ohi = lo = hi = None
        frame: pa.Table | None = None
        if fr is not None:
            t = rows.column(fr.ts)
            try:
                olo = _call("min", t).as_py() - fr.end
                ohi = _call("max", t).as_py() - fr.start
                span = [olo + fr.start, ohi + fr.end, olo, ohi]
                if self._lost_from is not None:
                    # To compare the stored rows that the changed rows' frames
                    # read, too, and not only those that are written.
                    lo, hi = span[:2]
                    span = [lo + fr.start, hi + fr.end, lo, hi]
            except OverflowError:
                # The frames reach past the calendar's first or last day: the
                # range can't be written, so the whole view is recomputed.
                self._refuse_lost()
                return self._diff(self._finished_on(new_tables)), 0, "diff"
            frame = _one_row(fr.bounds, span, t.type)

        def run(plan: str, tables: Mapping[str, pa.Table | Native]) -> pa.Table:
            return run_plan_on(
                self.pipeline, plan, self.engine, tables, self.tables, rows=self.lens_rows
            )

        try:
            if spec.keys is not None:
                put_table(con, names[0], rows)
                keys = _run(con, spec.keys, self.engine, rows=self.lens_rows)
                put_table(con, names[1], keys)
            by_key = keys is not None
            old = arrow_of(
                self.store.with_keys(self.state, spec.columns, keys) if by_key else self.state
            )
            if old.num_rows:
                self._refuse_measures([t for t, d in deltas.items() if d.num_rows])
            read: _touched.Touched | _touched.Ranged | _touched.Framed = spec
            if fr is not None:
                assert frame is not None
                plan, read = fr.plan, fr
                put_table(con, names[2], frame)
            else:
                assert spec.recompute is not None and keys is not None
                plan = spec.recompute
                # With a time bucket among the keys, read only the touched range.
                if (ranged := _bucket_range(spec.ranged, keys)) is not None:
                    read, lo, hi = ranged
                    bounds = _one_row(read.bounds, [lo, hi], keys.column(read.key).type)
                    put_table(con, names[2], bounds)
                    plan = read.plan
            if self._lost_from is None:
                new = run(plan, new_tables)
            else:
                # One scan gives the touched rows after the batch; those before
                # it are the same without the batch.
                scan, view = self._apart(read)
                after = run(scan, new_tables)
                schema = weighted_schema(after.schema)
                batch = self.store.consolidated(
                    *(to_schema(p.rename_columns(schema.names), schema) for p in parts)
                )
                was = _apply_change(after, negated(batch), self.name, self.store)
                given = self._over(view, was)
                stored = old
                if fr is not None:
                    given, stored = (_between(r, fr.column, lo, hi) for r in (given, old))
                self._refuse_rows(self._difference(given, stored))
                new = self._over(view, after)
                if fr is not None:
                    new = _between(new, fr.column, olo, ohi)
            if fr is not None:
                old = _between(old, fr.column, olo, ohi)
        finally:
            for n in names:
                con.drop(n)
        # With retention, the final buckets stay as they are.
        new = self._kept(fitted(new, self.schema))
        change = self._merge(weighted(new, 1), self.store.negated(self._kept(old)))
        if fr is not None:
            return arrow_of(change), arrow_of(new).num_rows, "frames"
        assert keys is not None
        return arrow_of(change), keys.num_rows, "groups"

    def _apart(self, read: _touched.Touched | _touched.Ranged | _touched.Framed) -> tuple[str, str]:
        """The recompute of `read` in two plans: the input rows it reads, and
        the view over them as the table `<view>$rows`."""
        from sverify.engine import plan_json, written_plan

        kind = type(read).__name__
        if kind not in self._halves:
            spec = self.touched
            assert spec is not None and spec.view is not None and read.rows is not None
            rows = ibis.table(read.rows.schema(), name=f"{self.name}$rows")
            self._halves[kind] = (
                written_plan(plan_json(None, read.rows)),  # type: ignore[arg-type]
                written_plan(plan_json(None, spec.view(rows))),  # type: ignore[arg-type]
            )
        return self._halves[kind]

    def _over(self, view: str, rows: pa.Table) -> pa.Table:
        """The view's rows over the input rows `rows` (`_apart`)."""
        name = f"{self.name}$rows"
        put_table(self.con, name, rows)
        try:
            out = _run(self.con, view, self.engine, rows=self.lens_rows)
        finally:
            self.con.drop(name)
        return fitted(out, self.schema)

    def _exact_on(
        self, new_tables: Mapping[str, pa.Table | Native]
    ) -> tuple[pa.Table, State] | None:
        """With SUMs or AVGs of doubles kept exact (`Linear.exact`): the view's
        rows on the new inputs finished from the state per group, and that
        state, as a change finishes the groups it touches. The plan would sum
        in the engine's order, which the maintained rows don't (#3920, ruling
        435; a recompute and an audit too, #4295). None otherwise."""
        spec = self.linear
        if spec is None or not spec.exact:
            return None
        groups = self._groups_on(new_tables)
        assert groups is not None
        return self._finished_from(groups), groups

    def _finished_from(self, groups: State) -> pa.Table:
        """The view's rows, finished from its whole state per group."""
        # The schema the engine gives the view, from a run on no rows.
        empty = {t: self.con.schema(t).empty_table() for t in self.tables}
        schema = self._result_on(empty).schema
        rows = self._as_groups(groups)
        return self._finished(rows, schema)

    def _finished(self, rows: pa.Table, schema: pa.Schema) -> pa.Table:
        """The view's rows of the groups whose state is `rows`. Each `__s` is
        finished from its limbs."""
        spec = self.linear
        assert spec is not None
        state = f"{self.name}$state"
        put_table(
            self.con,
            state,
            _exact_sum.attach(
                rows,
                spec.keys,
                spec.exact,
                # A domain error (+inf and -inf in one SUM) is refused here as
                # on every update, so the first build publishes no NaN an
                # update would refuse (#4319).
                check=True,
                raising=_raising(self.semantics, spec.exact),
            ),
        )
        try:
            out = _run(self.con, spec.finish, self.engine, rows=self.lens_rows)
        finally:
            self.con.drop(state)
        return fitted(out, schema)

    def _groups_on(self, new_tables: Mapping[str, pa.Table | Native]) -> State | None:
        """The state per group (`groups`, or the count per key of `semi`)
        computed from the inputs, at their new contents where `new_tables`
        has them, held by the store; None without either. The engine keeps
        the result (`keep`), so no group comes back to the process. An
        exact measure's `__s` is finished from its limbs where a batch
        touches its group (`_linear_change`): nothing reads it before."""
        spec = self.linear or self.semi
        if spec is None:
            return None
        with _sums_checked(self.linear):
            init = run_plan_on(
                self.pipeline,
                spec.init,
                self.engine,
                new_tables,
                self.tables,
                rows=self.lens_rows,
                keep=self.store.keep,
            )
        self._group_schema = schema = init.schema
        self._group_merge = Merger(self.con, weighted_schema(schema), self.store)
        return self._group_merge(self.store.weighted(init), keep=self.store.keep)

    def _groups_of(self, full: State, keys: pa.Table) -> pa.Table:
        """The rows of the state per group whose keys are among `keys`, from
        the engine: the groups a batch touches."""
        spec = self.linear or self.semi
        assert spec is not None
        found = self.store.with_keys(full, spec.keys, keys)
        return self._as_groups(found)

    def _as_groups(self, found: State) -> pa.Table:
        """Weighted rows of the state per group as plain ones."""
        rows = rows_of(self.store.consolidated(arrow_of(found)))
        return to_schema(rows, self._group_schema)

    def _groups_after(self, full: State, old: pa.Table, new: pa.Table) -> State:
        """The state per group with the touched groups' rows `old` replaced
        by `new`: a change of weight -1 and 1, added by the merge plan on
        the engine (`Store.merge`)."""
        change = pa.concat_tables([negated(weighted(old, 1)), weighted(new, 1)])
        return self._group_merge(full, change, keep=self.store.keep)

    def _linear_change(
        self, deltas: Mapping[str, pa.Table], new_tables: Mapping[str, pa.Table | Native]
    ) -> tuple[pa.Table, State | None]:
        """The view's change from its state per group (`sverify._linear`), as
        a weighted table, and the new state per group (None: unchanged). The
        input's change comes from its delta plans; each changed row's
        contribution is added to the old state of its group, and the view's
        rows of those groups are finished from the new state
        (`LinearAgg.aggregate_maintained`, `LinearAgg.distinct_maintained`).
        Beyond what those delta plans join, the input is not read, except with
        a `MIN` or `MAX`: the groups the change deletes from are recomputed on
        the new input
        (`ExtremeAgg.extreme_maintained`)."""
        spec, full = self.linear, self.groups
        assert spec is not None and full is not None
        schema = self._group_schema
        con = self.con
        parts = [r for r in self._run_deltas(spec.deltas, deltas) if r.num_rows]
        if not parts:
            return weighted(self.schema.empty_table(), 1), None
        rows = pa.concat_tables([r.rename_columns(spec.input_names) for r in parts])
        tables = {s: f"{self.name}${s}" for s in ("in", "old", "contrib", "state", "keys")}
        try:
            put_table(con, tables["in"], rows)
            contrib = _run(con, spec.contrib, self.engine, rows=self.lens_rows)
            # An integer SUM's contributions, and a decided decimal sum's, are
            # wide (`_linear.Linear.wide`).
            wide = pa.schema(
                [
                    f.with_type(_linear.wide_type(spec.wide[f.name])) if f.name in spec.wide else f
                    for f in schema
                ]
            )
            contrib = to_schema(contrib.rename_columns(schema.names), wide)
            # With retention, the final buckets stay as they are: a source's
            # expiry deletes only their rows (`Retention.expiry_sound`).
            contrib = self._kept_groups(contrib)
            keys = contrib.select(spec.keys)
            old = arrow_of(self.store.with_keys(self.state, spec.columns, keys))
            before = self._groups_of(full, keys)
            if old.num_rows:
                self._refuse_measures([t for t, d in deltas.items() if d.num_rows])
            self._refuse_lost_groups(before, old, contrib)
            put_table(con, tables["old"], before)
            put_table(con, tables["contrib"], contrib)
            with _sums_checked(spec):
                new = _run(con, spec.merge, self.engine, rows=self.lens_rows)
            new = _linear.fitted(new.rename_columns(schema.names), spec, schema)
            least = _call("min", new.column(_linear.COUNT)).as_py()
            if least is not None and least < 0:
                raise ValueError(f"changes delete rows that are not in the inputs of {self.name}")
            if spec.regroup is not None:
                # A MIN or MAX: the groups the change deletes from, recomputed.
                weight = contrib.column(_linear.COUNT)
                gone = contrib.filter(_call("less", weight, pa.scalar(0))).select(spec.keys)
                if gone.num_rows:
                    put_table(con, tables["keys"], gone)
                    with _sums_checked(spec):
                        again = run_plan_on(
                            self.pipeline,
                            spec.regroup,
                            self.engine,
                            new_tables,
                            self.tables,
                            rows=self.lens_rows,
                        )
                    again = _linear.fitted(again.rename_columns(schema.names), spec, schema)
                    kept = by_keys(new, spec.keys, gone, keep=False)
                    new = pa.concat_tables([kept, self._kept_groups(again)])
            new = _exact_sum.attach(
                new, spec.keys, spec.exact, check=True, raising=_raising(self.semantics, spec.exact)
            )
            put_table(con, tables["state"], new)
            out = _run(con, spec.finish, self.engine, rows=self.lens_rows)
        finally:
            for t in tables.values():
                con.drop(t)
        out = self._kept(fitted(out, self.schema))
        change = self._merge(weighted(out, 1), self.store.negated(self._kept(old)))
        live = _call("not_equal", new.column(_linear.COUNT), pa.scalar(0))
        if spec.exact:
            # A group's limb rows stay while it has rows; a gone group's are 0.
            live = _call("or", live, _call("is_valid", new.column(_exact_sum.CODE)))
        return arrow_of(change), self._groups_after(full, before, new.filter(live))

    def _semi_change(self, deltas: Mapping[str, pa.Table]) -> tuple[pa.Table, State | None]:
        """The view's change from its count per key (`sverify._semi`), as a
        weighted table, and the new counts (None: unchanged). The right
        input's change updates the counts; the left input's change is kept
        where the new counts keep it, and the old left rows whose key's
        count leaves or returns to 0 are emitted or retracted
        (`SemiDelta.semi_maintained`). The left input is read for those
        keys only, and the right input not at all, beyond what the inputs' own
        delta plans join."""
        spec, counts = self.semi, self.groups
        assert spec is not None and counts is not None
        con = self.con
        empty = weighted(self.schema.empty_table(), 1)
        lefts = [r for r in self._run_deltas(spec.left_deltas, deltas) if r.num_rows]
        rights = [r for r in self._run_deltas(spec.right_deltas, deltas) if r.num_rows]
        if not lefts and not rights:
            return empty, None
        tables = {
            s: f"{self.name}${s}" for s in ("rin", "old", "contrib", "state", "lin", "flip", "rows")
        }
        new_counts = counts
        parts: list[pa.Table] = []
        try:
            flip = None
            if rights:
                changed = [r.rename_columns(spec.right_names) for r in rights]
                put_table(con, tables["rin"], pa.concat_tables(changed))
                contrib = _run(con, spec.contrib, self.engine, rows=self.lens_rows)
                schema = self._group_schema
                contrib = to_schema(contrib.rename_columns(schema.names), schema)
                keys = contrib.select(spec.keys)
                before = self._groups_of(counts, keys)
                put_table(con, tables["old"], before)
                put_table(con, tables["contrib"], contrib)
                after = _run(con, spec.merge, self.engine, rows=self.lens_rows)
                after = to_schema(after.rename_columns(schema.names), schema)
                least = _call("min", after.column(_semi.COUNT)).as_py()
                if least is not None and least < 0:
                    raise ValueError(
                        f"changes delete rows that are not in the inputs of {self.name}"
                    )
                flip = _flips(before, after, spec)
                live = after.filter(_call("greater", after.column(_semi.COUNT), pa.scalar(0)))
                new_counts = self._groups_after(counts, before, live)
            if lefts:
                changed = [r.rename_columns(spec.left_names) for r in lefts]
                put_table(con, tables["lin"], pa.concat_tables(changed))
                # The counts as rows, on the engine: the plan joins them to the left change.
                put_table(con, tables["state"], self.store.expanded(new_counts))
                parts.append(_run(con, spec.kept, self.engine, rows=self.lens_rows))
            if flip is not None and flip.num_rows:
                # The old left rows of the keys whose count left or returned to 0.
                put_table(con, tables["flip"], flip)
                parts.append(_run(con, spec.flipped, self.engine, rows=self.lens_rows))
            parts = [p for p in parts if p.num_rows]
            if not parts:
                return empty, new_counts
            schema = parts[0].schema
            put_table(con, tables["rows"], pa.concat_tables([to_schema(p, schema) for p in parts]))
            out = _run(con, spec.finish, self.engine, rows=self.lens_rows)
        finally:
            for t in tables.values():
                con.drop(t)
        change = self._kept(self._weighted(out))
        return arrow_of(self._merge(empty, change)), new_counts

    def _kept_groups(self, table: pa.Table) -> pa.Table:
        """`_kept` for rows of the state per group (or contributions to it),
        whose keys hold the view's bucket column."""
        spec, lin = self.retention, self.linear
        if spec is None or lin is None or spec.column not in lin.columns:
            return table
        cutoff = spec.cutoff(self._final_latest())
        if cutoff is None:
            return table
        return _retention.after(table, lin.keys[lin.columns.index(spec.column)], cutoff)

    def _result_on(self, new_tables: Mapping[str, pa.Table | Native]) -> pa.Table:
        """The view computed on the new inputs; nothing is replaced."""
        return run_plan_on(
            self.pipeline, self.plan, self.engine, new_tables, self.tables, rows=self.lens_rows
        )

    def _recomputed(
        self, new_tables: Mapping[str, pa.Table | Native]
    ) -> tuple[pa.Table, State | None]:
        """The view's rows on the new inputs, as its maintained rows are
        computed (`_exact_on`), and its state per group (None without one).
        A recompute builds the state: it checks what only a build checks
        first (`_build_only`, ruling 489 D9)."""
        self._check_assumed(new_tables, self._build_only)
        if (exact := self._exact_on(new_tables)) is not None:
            return exact
        return self._result_on(new_tables), self._groups_on(new_tables)

    def _finished_on(self, new_tables: Mapping[str, pa.Table | Native]) -> pa.Table:
        """The view's rows on the new inputs, as its maintained rows are
        computed: without the state per group, unless exact measures need it."""
        exact = self._exact_on(new_tables)
        return self._result_on(new_tables) if exact is None else exact[0]

    def _diff(self, result: pa.Table) -> pa.Table:
        """The view's change from its state to `result`, its rows recomputed
        on the new inputs, as a weighted table."""
        new = self._kept(fitted(result, self.schema))
        return arrow_of(self._merge(weighted(new, 1), self._kept(self.store.negated(self.state))))

    def _trimmed(self, groups: State, cutoff: Any) -> State:
        """The state per group without the final buckets through `cutoff`,
        where a linear view keeps a group per bucket."""
        lin, spec = self.linear, self.retention
        if lin is None or spec is None or spec.column not in lin.columns:
            return groups
        held = _Held(groups)
        self.store.retire(held, lin.keys[lin.columns.index(spec.column)], cutoff)
        return held.state

    def _retires(self) -> bool:
        """The view drops its final buckets: it has retention and every sink
        keeps what the state drops."""
        return self.retention is not None and all(s.keeps_retired for s in self._sinks)

    def _latest_read(self) -> Any:
        """The largest time read of the retention's column, None before the first."""
        spec = self.retention
        return None if spec is None else self.pipeline.latest.get((spec.table, spec.ts))

    def _final_latest(self) -> Any:
        """The largest time by which a bucket is final: a delete from one is the source's
        expiry, and the state and the sink keep the row. A commit of every sink must have named
        the bucket final, so after a refresh that stopped, one that only that refresh read
        far enough for is still open (ruling 664). A view without a sink goes by what it read,
        and one whose sinks don't keep what the state drops has no final bucket: None."""
        read = self._latest_read() if self._retires() else None
        # None too for a source that is another table now: it has no final bucket yet.
        return self.committed_latest if self._sinks and read is not None else read

    def _final_cutoff(self, latest: Any) -> Any:
        """Where the view has a final bucket when the largest time is `latest`, the last start
        at which one is final; None where it has none, or keeps them all.

        Until some are retired, the state holds every bucket, and one is final only if it
        starts at or before the cutoff. A filter over the groups may have left a final
        bucket out, so there the cutoff alone names it (#5172), and so it does where the
        sink's record named one: no later record takes that back (#6679)."""
        spec = self.retention
        if spec is None or not self._retires():
            return None
        cutoff = spec.cutoff(latest)
        past = self.past_retention
        named = past is not None and past["final_through"] is not None
        if cutoff is None or spec.filtered or self.retired_rows or named:
            return cutoff
        return cutoff if through(arrow_of(self.state), spec.column, cutoff).num_rows else None

    def _kept(self, result: State) -> State:
        """The rows of a result (or a weighted table) whose change the view
        computes: with retention, the buckets that are not final before
        the batch (`_final_latest`). A final bucket changes in no admissible
        batch (`Retention.retention_sound`), and a source's expiry deletes
        only rows of final buckets (`Retention.expiry_sound`): the state and
        the sink keep those buckets as they were."""
        spec = self.retention
        if spec is None:
            return result
        cutoff = spec.cutoff(self._final_latest())
        if cutoff is None:
            return result
        return _retention.after(arrow_of(result), spec.column, cutoff)


def _one_row(names: Sequence[str], values: Sequence[Any], type_: pa.DataType) -> pa.Table:
    return pa.table({c: pa.array([v], type_) for c, v in zip(names, values, strict=True)})


def _between(rows: pa.Table, column: str, lo: Any, hi: Any) -> pa.Table:
    """The rows whose `column` lies from `lo` to `hi`; none where it is NULL."""
    c = rows.column(column)
    inside = _call(
        "and",
        _call("greater_equal", c, pa.scalar(lo, c.type)),
        _call("less_equal", c, pa.scalar(hi, c.type)),
    )
    return rows.filter(_call("coalesce", inside, pa.scalar(False)))


def _flips(before: pa.Table, after: pa.Table, spec: _semi.Semi) -> pa.Table:
    """The keys whose count leaves 0 (weight 1: a semi join emits their
    left rows) or returns to 0 (weight -1), from the counts `before` and
    `after` a change of the keys it touches; the weights negated for an
    anti join."""
    keys, w = spec.keys, spec.weight
    positive = _call("greater", before.column(_semi.COUNT), pa.scalar(0))
    was = before.filter(positive).select(keys)
    now = after.filter(_call("greater", after.column(_semi.COUNT), pa.scalar(0))).select(keys)
    up = by_keys(now, keys, was, keep=False)
    down = by_keys(was, keys, now, keep=False)
    sign = -1 if spec.anti else 1
    return pa.concat_tables(
        [
            up.append_column(w, pa.array([sign] * up.num_rows, pa.int64())),
            down.append_column(w, pa.array([-sign] * down.num_rows, pa.int64())),
        ]
    )


_TIES_OPEN = (
    "it may choose among tied rows; an ORDER BY that ends in a key declared with "
    "sv.unique keeps them"
)
"""Why a view that could be kept by touched groups isn't (`ties_open`)."""


SqlRows = Literal["sequence", "multiset"]
"""`to_sql`'s `rows`."""


@overload
def _run(
    con: Connection,
    plan: str,
    engine: Any,
    *,
    rows: SqlRows,
    keep: Literal[False] = False,
    tie_free: bool = False,
) -> pa.Table: ...


@overload
def _run(
    con: Connection, plan: str, engine: Any, *, rows: SqlRows, keep: bool, tie_free: bool = False
) -> pa.Table | Native: ...


def _run(
    con: Connection,
    plan: str,
    engine: Any,
    *,
    rows: SqlRows,
    keep: bool = False,
    tie_free: bool = False,
) -> pa.Table | Native:
    """`run_plan` for a view whose observation reads `rows` of its result
    (`IncrementalView.lens_rows`): under `"multiset"` a runner that numbers the
    rows to keep Lean's order leaves the numbering out (ruling 300 Q4), as
    `Report.run` does (`Report._run_rows`)."""
    return _run_plan(con, plan, engine, keep=keep, tie_free=tie_free, rows=rows)


def run_plan_on(
    pipeline: Pipeline,
    plan: str,
    engine: Any,
    new_tables: Mapping[str, pa.Table | Native],
    tables: Sequence[str],
    *,
    rows: SqlRows,
    keep: bool = False,
) -> Any:
    """`plan` run with each of `tables` that `new_tables` has at its new
    contents, as `_run` runs it (with `keep`, left on the engine); nothing
    is replaced."""
    with _at_new(pipeline, new_tables, tables):
        return _run(pipeline.con, plan, engine, rows=rows, keep=keep)


class _Changing:
    """A block that changes what `pipeline` holds: all of it takes effect, or,
    where the block fails, none, as `back` then puts everything back.

    `Pipeline.torn` is set from before the first change until the block or
    `back` is through. So a `KeyboardInterrupt` between two statements, or a
    `back` that fails itself, leaves it set, and nothing goes on from tables,
    states and versions that don't belong together (#6089). Without `back` a
    block that fails can't be undone, and leaves it set too.

    A class, since a generator's cleanup may run late, at its collection."""

    def __init__(self, pipeline: Pipeline, back: Callable[[], None] | None):
        self.pipeline, self.back = pipeline, back

    def __enter__(self) -> None:
        self.was = self.pipeline.torn
        self.pipeline.torn = True

    def __exit__(self, kind: object, *_: object) -> None:
        if kind is not None:
            if self.back is None:
                return
            self.back()
        self.pipeline.torn = self.was


def _put_back(con: Connection, tables: Mapping[str, pa.Table | Native]) -> None:
    """Put `tables`, which `con` held before, back. That reads the files of a `Scan`
    again: one whose files are gone from an object store is held as one that can't be
    read, as a local one is (#5739)."""
    for name, table in tables.items():
        try:
            put_table(con, name, table)
        except Exception:
            if (lost := _found_lost(table)) is None:
                raise
            put_table(con, name, lost)


def _found_lost(table: pa.Table | Native) -> Scan | None:
    """`Scan._found_lost` of a table whose read failed; None also where the lookup fails."""
    try:
        return table._found_lost() if isinstance(table, Scan) else None
    except Exception:  # noqa: BLE001 - the store can't be reached: the read's error stands
        return None


@contextmanager
def _at_new(
    pipeline: Pipeline, new_tables: Mapping[str, pa.Table | Native], tables: Sequence[str]
) -> Iterator[None]:
    """Each of `tables` that `new_tables` has at its new contents in the
    pipeline's connection for the block, and as it was afterwards."""
    con = pipeline.con
    old = {t: con.get(t) for t in tables if t in new_tables}

    def back() -> None:
        _put_back(con, old)

    with _Changing(pipeline, back):
        for t in old:
            put_table(con, t, new_tables[t])
        yield
        back()


@contextmanager
def _sums_checked(spec: _linear.Linear | None) -> Iterator[None]:
    """Name the sums a check that fires in the block breaks: the block runs
    a plan whose result is the state per group (`init`, `merge`,
    `regroup`), where a check fires only when a sum the state keeps leaves
    its type, whichever guard it is (ruling 485). Decided by where it fired,
    the same on every engine, never by the engine's text."""
    try:
        yield
    except CheckFired:
        raise
    except Exception as e:
        if spec is None or not spec.sums or fired_check(e) is None:
            raise
        raise CheckFired(SUM_OVERFLOW, ", ".join(dict.fromkeys(spec.sums.values()))) from e


@dataclass
class _Held:
    """A state the store retires rows of (`Store.retire` reads and sets
    `state`): a view's state per group."""

    state: State


def _load_delta_table(con: Connection, t: str, change: pa.Table | None) -> None:
    """Table `t$delta`: `change` (a weighted table, None: no change) in the
    schema of `t` and the weight."""
    base = con.schema(t)
    schema = weighted_schema(base)
    if change is None:
        change = schema.empty_table()
    put_table(con, t + _DELTA, to_schema(change.rename_columns(schema.names), schema))


def _requests_of(
    prov: Provenance | None, tables: Collection[str]
) -> dict[str, list[tuple[str, dict]]]:
    """By base table in `tables`, the checked requests in `prov` and the
    provenances upstream of it that state row preconditions on the table,
    each with the name its plans read the table by: a placeholder where the
    request reads one (`Provenance.inputs`), else the table's own (ruling
    482, amendment P, U1 and U2)."""
    out: dict[str, list[tuple[str, dict]]] = {}

    def walk(p: Provenance) -> None:
        request = p.report._checked_request()
        for entry in (request or {}).get("input_checks") or ():
            name = entry["table"]
            if request is not None and (t := p.inputs.get(name, name)) in tables:
                out.setdefault(t, []).append((name, request))
        for u in p.upstream:
            walk(u)

    if prov is not None:
        walk(prov)
    return out


def _stated(request: dict | None, name: str) -> set[str]:
    """The preconditions `request` states on the table it reads as `name`,
    as `name: label`: its `requires` plans and the text facts it declares
    (both labelled with the table already, `contracts._labels`)."""
    labels = (request or {}).get("labels") or {}
    return {*(labels.get("requires") or ()), *((labels.get("text") or {}).get(name) or ())}


def _planned(request: dict, name: str) -> list[str]:
    """The preconditions `request` checks with a plan on the table it reads as
    `name` (its `requires` labels), without the table's name."""
    return [
        x.removeprefix(f"{name}: ")
        for x in request["labels"]["requires"]
        if x.startswith(f"{name}: ")
    ]


@dataclass
class _RowCheck:
    """The checked requests on base table `t` as `_quarantine.RowCheck`: a
    split `row_failures` proposes is certified by their plans, and refused
    where they disagree (ruling 482, amendment P, U5 to U7)."""

    pipeline: Pipeline
    t: str

    def _no_answer(self, why: str) -> PreconditionError:
        return PreconditionError(
            f"the split of {self.t}'s rows is no answer: {why}: refused before the run",
            source=self.t,
        )

    def _holds(self, name: str, request: dict, rows: pa.Table) -> dict[int, pa.ChunkedArray]:
        with self.pipeline._bound(self.t, name, rows) as table:
            con = connection_of(table)
            assert con is not None
            try:
                return table_holds(con, request, name, self.pipeline.engine)
            except SverifyError:
                raise
            except Exception as e:  # noqa: BLE001 - the engine's own error, named
                raise self._no_answer(f"the check plan of {name} raised: {e}") from e

    def covers(self, label: str) -> bool:
        requests = self.pipeline.checks[self.t]
        if any(label in _planned(request, name) for name, request in requests):
            return True
        # A precondition a checked request states without a plan is one a
        # proof rests on: no split stands on the proposal for it (Z3). One
        # no checked request states is a view's that no proof reads (Z2).
        for name, request in requests:
            if f"{name}: {label}" in _stated(request, name):
                raise self._no_answer(f"{label}, a precondition of {name}, has no plan")
        return False

    def clean(self, rows: pa.Table) -> bool:
        if not rows.num_rows:
            return True
        return all(
            not _not_true(h)
            for name, request in self.pipeline.checks[self.t]
            for h in self._holds(name, request, rows).values()
        )

    def certify(self, kept: pa.Table, aside: pa.Table, conditions: list[list[str]]) -> None:
        requests = self.pipeline.checks[self.t]
        # The rows kept meet every request's preconditions (U5 (1)).
        for name, request in requests:
            for i, h in self._holds(name, request, kept).items():
                if n := _not_true(h):
                    raise self._no_answer(f"{n} kept row(s) break {_label_at(request, name, i)}")
        # Each row set aside, in the group of a request it is said to break,
        # breaks one of that request's preconditions (U5 (2)), as many rows
        # each as the proposal says (U7).
        # A row set aside only for conditions no plan checks stands on
        # `row_failures`' word, as the store's other conditions do.
        groups: dict[int, list[int]] = {}
        for j, labels in enumerate(conditions):
            stated = [
                k
                for k, (name, request) in enumerate(requests)
                if any(x in _planned(request, name) for x in labels)
            ]
            if stated:
                groups.setdefault(stated[0], []).append(j)
        for k, rows in groups.items():
            name, request = requests[k]
            holds = self._holds(name, request, aside.take(rows))
            meets = None
            for h in holds.values():
                meets = h if meets is None else pc.and_(meets, h)  # pyrefly: ignore[missing-attribute]
            if meets is not None and len(meets) - _not_true(meets):
                raise self._no_answer(f"a row set aside meets every precondition of {name}")
            for i, h in holds.items():
                x = _label_at(request, name, i)
                said = sum(x in conditions[j] for j in rows)
                if said != (n := _not_true(h)):
                    raise self._no_answer(
                        f"{said} row(s) are set aside for {x}, and its check finds {n}"
                    )


def _label_at(request: dict, name: str, i: int) -> str:
    """The label of `request`'s `requires` plan `i`, on the table it reads as `name`."""
    return request["labels"]["requires"][i].removeprefix(f"{name}: ")


_MEASURE = (
    "an average, a median or another measure of a stored group can't go on from its stored value "
    "alone"
)


def gone_now(sources: Iterable[object]) -> list[str]:
    """What the sources no longer have of what they read, for those that can
    tell (`Source._gone`)."""
    asked = (getattr(src, "_gone_now", None) for src in sources)
    return [text for ask in asked if ask is not None and (text := ask())]


def put_back(sources: Iterable[object]) -> str:
    """What a message adds where files that a source read were removed."""
    gone = "; ".join(gone_now(sources))
    return f" {gone[0].upper()}{gone[1:]}: put them back, and run the job again." if gone else ""


def forgets(source: object) -> bool:
    """Whether a stored node may hold rows that came from what `source` no
    longer returns: rows can leave it without a delete (`Source._forgets`), and
    it restores. A source without `restore` is read whole at each restart, so a
    sink holds nothing that the last one hadn't dropped."""
    durable = getattr(source, "_durable", None)
    return getattr(source, "_forgets", True) and (durable is None or durable())


def _on_own_store[**P, R](
    method: Callable[Concatenate[Any, P], R],
) -> Callable[Concatenate[Any, P], R]:
    """`method` of a pipeline run on the pipeline's own engine: the work in
    it that belongs to no engine, its sources' change logs and files, is
    done by the store of the engine it runs on (ruling 514, amending ruling
    403, E-2): its first view's, where it has views. Views on different
    engines get equal results from any of them."""

    @functools.wraps(method)
    def run(self: Pipeline, *args: P.args, **kwargs: P.kwargs) -> R:
        engine = self._views[0].engine if self._views else self.engine
        with _store.running_on(engine):
            return method(self, *args, **kwargs)

    return run


@dataclass(frozen=True)
class _Since:
    """What a source says of the change since the version that a pipeline holds, whose
    files are gone."""

    change: pa.Table | None = None
    """The change itself, consolidated. None: it can't say."""
    assumes: str = ""
    """What `change` rests on (`SourceBatch.assumes`)."""
    unknown: str | None = None
    """Why there is no `change` (`SourceBatch.fallback`)."""
    added_from: Mapping[str, Any] | None = None
    """Without `change`: that rows were only added, none NULL in the columns that
    `arrives_within` reads, and each column's lower bound over them. A column without a
    bound had no row added. None: it can't say."""

    def all_after(self, col: str, mark: Any) -> bool:
        """Whether the bound puts every row added at or after `mark`."""
        if self.added_from is None:
            return False
        low = self.added_from.get(col)
        return low is None or low >= mark


class Pipeline:
    """Views that read each other, maintained together.

        pipe = Pipeline(con)
        big = pipe.view("big", doubled(paid(con.table("orders"))))
        pipe.view("by_id", summarize(big.table))
        pipe.apply({"orders": Changes(inserts=[...])})

    A view may read base tables and views added before it, as `view.table`.
    `apply` runs the views in order: each view's change is the change table
    of the views that read it, so every intermediate result is materialized
    once and shared. Views without delta rules are recomputed and diffed
    (`fallbacks`). Preconditions of contracted views are checked per batch.

    Base tables may instead come from a table format (`source`), and then
    change only through `refresh`.
    """

    @property
    def store(self) -> _plugins.Store:
        """The store of the pipeline's engine, which reads the data that
        engine holds (ruling 403, amendment E, E-1): its views' store, or
        with none yet, the store of the engine it runs on."""
        if self._views:
            return self._views[0].store
        return store_for(self.engine)

    @property
    def engine(self) -> Engine:
        """The engine for plans and precondition checks: the one given, else the
        connection's, which a node sets at each refresh."""
        return self.con.engine if self._engine is None else self._engine

    def __init__(self, con: Connection, engine: Engine | None = None):
        self.con = con
        self._engine = engine
        self._views: list[IncrementalView] = []
        self.requires: dict[str, list[Condition]] = {}
        """Preconditions on base tables, of every contracted view."""
        self.checks: dict[str, list[tuple[str, dict]]] = {}
        """By base table, the checked requests that state its row
        preconditions, each with the name its plans read the table by
        (`_requests_of`; ruling 482, amendment P, U1 and U2)."""
        self._overlay: Connection | None = None
        """The connection a check binds a table's rows in under a request's
        name for it (`_bound`), made on first need."""
        self._context_at: datetime | None = None
        """The instant the context is bound to for this refresh (D80)."""
        self.preconditions: list[Discharged] = []
        """How each precondition was established on the full base tables."""
        self.sources: dict[str, VersionedSource] = {}
        self.torn = False
        """Whether a step stopped part-way (`_Changing`): the pipeline holds
        the state of no version, and has to be built again."""
        self.versions: dict[str, int] = {}
        """The version of each source table the pipeline's state reflects."""
        self._read_ids: dict[str, str] = {}
        """The ids the last refresh read, until its commit takes them over."""
        self.table_ids: dict[str, str] = {}
        """The id of the table each source gave at that version, as this
        pipeline read it: a source object that two nodes share remembers the
        id of the last read only (#5729)."""
        self.digested: dict[str, str] = {}
        """The content digest of each source with one (`StaticSource`), at
        the version in `versions`: a held batch leaves both (#3755)."""
        self.latest: dict[tuple[str, str], object] = {}
        """For each `arrives_within(col, …)` on table `t`, the largest `col`
        seen, keyed `(t, col)`: the watermark is it minus the lateness."""
        self.on_violation: dict[str, Policy | None] = {}
        """Each source's own `on_violation` (#184)."""
        self.inputs: dict[str, tuple[State, Merger]] = {}
        """Each sealed Arrow-fed source's rows as the store of the pipeline's
        engine holds them (a weighted state, and what adds to it): the
        connection holds a view of it, and no Arrow table (`seal`)."""
        self.kept: dict[str, frozenset[str]] = {}
        """The columns each sealed source keeps where its views and conditions
        read fewer than all (`_kept_columns`); the others are NULL in its store."""
        self.stated: dict[str, pa.Schema] = {}
        """The schema that each source in `kept` states (`_stated`)."""
        self.policies: dict[str, dict[str, Policy]] = {}
        """What a batch that breaks each precondition does, by table and
        label: the strictest of the views' and the source's settings."""
        self.quarantined: dict[str, Quarantined] = {}
        """The rows of each source set aside (`sverify._quarantine`): the
        base table holds the others."""
        self.quarantine: list[QuarantineReport] = []
        """On the first load: the rows each source set aside."""
        self.seed: dict[str, Quarantined] = {}
        """Rows set aside by an earlier run (read back from the quarantine
        table), whose time and version the first load keeps."""
        self.beyond: dict[str, dict[str, int]] = {}
        """Of those, the copies that a source which forgets rows no longer returned
        on the first load (`_take_back`)."""
        self.lost: dict[str, dict[str, str]] = {}
        """By source, the columns whose rows here may have lost a NULL in the read, each with
        why: a view that reads one is refused (`_refuse_lost`)."""
        self.ahead: dict[str, int] = {}
        """The sources for which the quarantine table is of a later state than the
        one resumed, with that state's version, until a batch brings them further
        (`_brought_again`)."""
        self.waiting: dict[str, dict[str, int]] = {}
        """The copies of `beyond` that a lost batch set aside: only the next batch judges them."""
        self.sunk: dict[str, Quarantined] = {}
        """The rows of each source set aside in the state that the sinks have (`aside_stored`)."""
        self.stored_keys: dict[str, dict[str, pa.Table]] = {}
        """By source and label of a required key, the keys of stored rows that a
        source which forgets rows no longer returns (`_claim_keys`)."""
        self.unanswered: dict[str, set[str]] = {}
        """By source which forgets rows, the labels of the preconditions about it as a
        whole that aren't checked against the stored rows: a row cap, and a key
        that they don't have (`_claim_keys`)."""

    @_on_own_store
    def source(self, name: str, source: VersionedSource, *, version: int | None = None) -> ir.Table:
        """Load the snapshot of `source` at `version` (default: the latest)
        as base table `name`, record its version and what its metadata says
        about it. On DuckDB, a Delta or Iceberg table is held as the files to
        read (`Scan`), which DuckDB reads itself."""
        if name in self.sources or name in self.views:
            raise ValueError(f"the pipeline already has a table {name!r}")
        _refuse_reserved(name)
        native = self._native(source, version)
        if native is not None:
            put_table(self.con, name, native.scan)
            facts, read = native.facts, native.version
        else:
            lost = self.lost[name] = {}
            snap = noting_lost(lost, source.snapshot, version)
            put_table(self.con, name, snap.table)
            facts, read = snap.facts, snap.version
        register_facts(self.con, name, facts)
        self.sources[name] = source
        self.versions[name] = read
        self._remember_ids({name: read})
        self._digest(name)
        _consumed(source, self, read)
        self.on_violation[name] = _quarantine.check_policy(getattr(source, "on_violation", None))
        return self.con.table(name)

    def release(self) -> None:
        """Tell each source the version this pipeline has durably committed,
        so its change log can drop what every reader has read
        (`ChangeLog.consumed`). The caller calls it once nothing can take the
        pipeline back below these versions: after its sink records them, or
        after a refresh where nothing is recorded. A rebuild from a sink
        starts at the versions it recorded, which the log then still
        keeps."""
        for t, src in self.sources.items():
            _consumed(src, self, self.versions[t])

    def seal(self) -> None:
        """Move the rows of every Arrow-fed source into the store of the
        views' engine (#1329, A1): the state that changes are added to and
        deletes are checked against, held where the engine keeps it. The
        connection then holds the store's rows, not an Arrow table. A source
        already sealed, held as files (`Scan`) or without a view to read it
        stays as it is."""
        if not self._views:
            return
        store = self.store
        for t, src in self.sources.items():
            static = isinstance(src, StaticSource) and _in_place(src)
            if self._quarantining(t) and not static:
                # Told apart by every column at its first delete, so asked now (ruling 669).
                try:
                    store.refuse_uncompared(self.con.schema(t))
                except UnsupportedError as e:
                    raise UnsupportedError(
                        f'{e}. on_violation="quarantine" and "hold" keep every column of {t}; use '
                        'on_violation="error", which leaves out a column that nothing reads'
                    ) from e
            table = self.con.get(t)
            if isinstance(table, Scan) and t not in self.inputs and not self._engines_read(table):
                # Held as files the views' engine cannot read (#2907): sealed as rows.
                table = table.to_arrow()
            if t in self.inputs or not isinstance(table, pa.Table) or _in_place(src):
                # Read in place, at the version consumed (rulings 328, 333).
                continue
            table = arrow_of(table)  # instants in UTC, as the store reads them
            if (keep := self._kept_columns(t, table.schema.names)) is not None:
                self.kept[t], self.stated[t] = keep, table.schema
                table = self._pruned(t, table)
            schema = weighted_schema(table.schema)
            merge = Merger(self.con, schema, store, f"source `{t}`")
            # Rows equal on the kept columns are one row, added up on the engine at
            # seal (ruling 324, J1; #3757); every later write is a merge, which adds up too.
            rows = weighted(table, 1)
            state = merge(rows, keep=True) if t in self.kept else store.kept(rows)
            self.inputs[t] = (state, merge)
            put_table(self.con, t, self._expanded(t, state))

    def _holding(self, t: str, src: object, new: object, start: int, end: int, mode: str) -> str:
        """How the pipeline holds source `t`'s rows after a refresh to `end`,
        and what its deletes rest on (`SourceRefresh.held`)."""
        if (vouch := _in_place(src)) and t not in self.inputs:
            if mode == "recomputed":
                return f"reads {t} in place at v{end}, diffed against v{start} held in place"
            return f"reads {t} in place at v{end}, " + vouch.format(name=t)
        if isinstance(new, Scan):
            basis = f"; deletes valid by the change log of {t}, v{start}→v{end}"
            return f"{t} read as its v{end} files" + (basis if mode == "change_feed" else "")
        if t in self.inputs:
            why = (
                "the views' engine does not read the source's files"
                if getattr(src, "_native", None) is not None
                else "the source holds no version the pipeline can read in place"
            )
            return f"input copy kept: {why}"
        return ""

    def _kept_columns(self, t: str, names: Sequence[str]) -> frozenset[str] | None:
        """The columns of source `t` that its store keeps, where that is fewer than all:
        those read (`_read_columns`), or all where `t` sets rows aside, since quarantine
        tells rows apart by every column (#4297)."""
        return None if self._quarantining(t) else self._read_columns(t, names)

    def _read_columns(self, t: str, names: Sequence[str]) -> frozenset[str] | None:
        """The columns of source `t` its views and conditions read (`_needed`), where that
        is fewer than all (#1329, reduction 2). None where nothing is left out, or nothing
        is read of a table whose every column is nested."""
        keep = self._needed(t, names, self._views, self.requires.get(t, []))
        if not keep:
            # Nothing is read (`SELECT 1`). A state of weights alone has no columns to write
            # SQL over, so one column that every engine holds carries the count of the rows.
            schema = ibis_schema(self.con.schema(t))
            keep = set([c for c, d in schema.items() if not d.is_nested()][:1])
        return frozenset(keep) if 0 < len(keep) < len(names) else None

    def _needed(
        self,
        t: str,
        names: Sequence[str],
        views: Iterable[IncrementalView],
        conditions: Iterable[Condition],
    ) -> set[str]:
        """The columns of source `t` (named `names`) that `views` and `conditions` read: a
        view's by the checker (`_reads`), and a condition's by the columns it reads bound over
        the table's schema, as `contracts._mentioned_names` reads them (#4641, F1); all where
        a condition's can't be read."""
        found: set[str] = set()
        for v in views:
            for c in v.checked:
                if isinstance(c, References) and c.table == t:
                    found.update(c.others)
            if t in v.tables:
                found.update(_reads(v, t, names))
        schema = dict(ibis_schema(self.con.schema(t)).items())
        for c in conditions:
            if (ws := _condition_reads(c, schema)) is None:
                return set(names)
            found.update(ws)
        return found

    def _pruned(self, t: str, rows: pa.Table) -> pa.Table:
        """`rows` of source `t` as its store holds them, the columns it does
        not keep left out (`Store.prune`)."""
        keep = self.kept.get(t)
        return rows if keep is None else self.store.prune(rows, keep)

    def _stated(self, t: str) -> pa.Schema:
        """The schema of `t` as its source states it. The connection's says that a column
        no view reads may be NULL (`masked_schema`), and new rows are read in this one, so
        that a NULL which the source has in a NOT NULL column isn't lost there (#5891)."""
        return self.stated[t] if t in self.kept else self.con.schema(t)

    def _state_of(self, name: str) -> State:
        """The rows of the view or source `name`, with their weights, before the next commit."""
        if (view := next((v for v in self._views if v.name == name), None)) is not None:
            return view.state
        if name in self.inputs:
            return self.inputs[name][0]
        return self.store.weighted(self.con.get(name))

    def _expanded(self, t: str, state: State) -> pa.Table | Native:
        """Source `t`'s rows from its store, with every column of the table
        (`Store.widen`: a column it does not keep is NULL, `Rel.pruneRead`)."""
        store = self.store
        rows = store.expanded(state)
        if (keep := self.kept.get(t)) is None:
            return rows
        return store.widen(rows, masked_schema(self.stated[t], keep))

    def _covers(self, view: IncrementalView) -> None:
        """Refuse a view that reads a column a sealed source no longer keeps, its
        conditions and checks included: the store holds only what the views before it
        read (`seal`), and a check would judge the others on NULLs."""
        for t, keep in self.kept.items():
            needed = self._needed(t, self.con.schema(t).names, [view], view.requires.get(t, []))
            if missing := sorted(needed - keep):
                raise ValueError(
                    f"view {view.name!r} reads {', '.join(missing)} of {t!r}, which the "
                    "pipeline's store no longer keeps: add every view before the first refresh"
                )

    def _refuse_lost(self, lost: Mapping[str, Mapping[str, str]], *, whole: bool = False) -> None:
        """Refuse a view that reads one of the `lost` columns (ruling 653, R4). A condition
        reads it too, and so does what keeps or compares whole rows of the source: a
        quarantine, a view whose plan names every column (`_reads`), and with `whole` this
        very step."""
        for t, columns in lost.items():
            names = self.con.schema(t).names
            keep = None if whole or not columns else self._kept_columns(t, names)
            for c, why in columns.items():
                if keep is None or c in keep:
                    raise UnsupportedError(why)

    def _native(self, source: VersionedSource, version: int | None) -> ScanSnapshot | None:
        """The snapshot of `source` as files the engines read themselves,
        where the source can give one and every engine the views run on reads
        it (`_engines_read`); else None."""
        native = getattr(source, "_native", None)
        if native is None:
            return None
        snap = native(version)
        return snap if snap is not None and self._engines_read(snap.scan) else None

    def _engines_read(self, scan: Scan) -> bool:
        """Whether each engine the views run on (the pipeline's, before there
        are views) reads `scan` itself (`Store.reads`): a Spark session that
        does not share the driver's filesystem does not (#2907)."""
        engines = {v.engine for v in self._views} or {self.engine}
        return all(store_for(e).reads(scan, e) for e in engines)

    @_on_own_store
    def view(
        self,
        name: str,
        query: ir.Table | str,
        *,
        resume: Stored | None = None,
        engine: Engine | None = None,
        looser: bool = False,
    ) -> IncrementalView:
        """Add a view. With `resume` (what a sink stored, e.g.
        `DeltaSource(uri).stored()`), its first state is the stored one
        instead of a computation, if the plan is the same and the pipeline
        holds the view's sources at the stored versions (`pipe.source(...,
        version=stored.sources[name])`); `view.resumed` says which. With
        `engine`, the view's plans run there and its state is kept in that
        engine's store (`store_for`), else on the pipeline's engine.
        `looser`: a source column may be NULL that was NOT NULL when `query`
        was proved."""
        if name in self.views or name in self.sources:
            raise ValueError(f"the pipeline already has a view {name!r}")
        on = self.engine if engine is None else engine
        return IncrementalView(
            self.con, query, name, on, pipeline=self, resume=resume, looser=looser
        )

    @property
    def views(self) -> dict[str, IncrementalView]:
        return {v.name: v for v in self._views}

    @property
    def fallbacks(self) -> dict[str, str]:
        """Views that are recomputed and diffed, with the reason."""
        return {v.name: v.fallback for v in self._views if v.fallback and v.touched is None}

    @property
    def touched(self) -> dict[str, str]:
        """Views without delta rules, maintained by touched groups
        (`sverify._touched`), with why they have no delta rules."""
        return {v.name: v.fallback for v in self._views if v.fallback and v.touched is not None}

    def lineage(self, name: str) -> dict[str, int]:
        """The version of every source table that `name` (a view or table)
        is computed from."""
        if name in self.versions:
            return {name: self.versions[name]}
        out: dict[str, int] = {}
        if (v := self.views.get(name)) is not None:
            for t in v.tables:
                out.update(self.lineage(t))
        return out

    def _remember_ids(self, read: Mapping[str, int]) -> None:
        """Remember the id of the table each source in `read` gave at its
        version, as the source object holds it now (`table_ids`): for the
        first load, which has no batch to tell it."""
        for t, version in read.items():
            ids = getattr(self.sources[t], "_ids", None)
            if ids is not None and version in ids:
                self.table_ids[t] = ids[version]

    def _digest(self, t: str) -> None:
        """Pin source `t`'s content digest to the version just taken."""
        self._pin_digest(t, getattr(self.sources[t], "digest", None))

    def _pin_digest(self, t: str, digest: str | None) -> None:
        """Keep `digest` for `t`, or none: an old digest is not the new read's."""
        if digest is not None:
            self.digested[t] = digest
        else:
            self.digested.pop(t, None)

    def digests(self, name: str) -> dict[str, str]:
        """The content digest of every source with one (`StaticSource`)
        that `name` is computed from, at the version the pipeline holds: the
        tables whose versions the caller gives, so a sink can tell other
        contents at the same version."""
        if name in self.digested:
            return {name: self.digested[name]}
        out: dict[str, str] = {}
        if (v := self.views.get(name)) is not None:
            for t in v.tables:
                out.update(self.digests(t))
        return out

    def _policy(self, t: str, cond: Condition) -> Policy:
        return self.policies.get(t, {}).get(label(cond), "error")

    def _quarantining(self, t: str) -> bool:
        """Whether a precondition on `t` sets rows aside or holds batches."""
        return any(p != "error" for p in self.policies.get(t, {}).values())

    def _held(self, e: PreconditionError) -> Held | None:
        """`e` as a hold of the stage, if its condition's policy is not raise:
        a condition with no rule for which rows break it holds the batch
        under quarantine too."""
        if e.source is None or e.condition is None:
            return None
        policy = self._policy(e.source, e.condition)
        return None if policy == "error" else Held(e, policy)

    def _rules(self, t: str) -> tuple[list[Condition], list[Unique]]:
        """The row conditions and keys on `t` that a split applies."""
        conds = self.requires.get(t, [])
        rows: list[Condition] = [c for c in conds if not isinstance(c, TableCondition)]
        return rows, [c for c in conds if isinstance(c, Unique)]

    def _judge(self, t: str, entries: Sequence[_quarantine.Entry]) -> None:
        """Raise unless every row `entries` sets aside may be set aside:
        `PreconditionError` if one breaks a condition that raises, `Held` if
        one breaks a condition that holds the batch."""
        policies = self.policies.get(t, {})
        for policy in ("error", "hold"):
            bad = [e for e in entries if any(policies.get(c) == policy for c in e.conditions)]
            if not bad:
                continue
            n = sum(e.copies for e in bad)
            labels = sorted({c for e in bad for c in e.conditions if policies.get(c) == policy})
            conds = [c for c in self.requires.get(t, []) if label(c) in labels]
            why = (
                f": a key is already {KEY_STORED}"
                if any(KEY_STORED in e.reason for e in bad)
                else ""
            )
            error = PreconditionError(
                f"{n} row(s) of {t} violate {', '.join(labels)}{why}"
                f"{ROWS_ASIDE if policy == 'error' else ''}",
                source=t,
                condition=conds[0] if len(conds) == 1 else None,
                rows=pa.Table.from_pylist([e.row for e in bad[:ROWS_SHOWN]]),
            )
            if policy == "error":
                raise error
            raise Held(error, "hold")

    def _take_back(self, t: str) -> None:
        """Add to `t`, on the first load, the rows of the quarantine table that
        the source no longer returns: the only copies are there (ruling 625).
        The rules as they are now judge them like the source's own rows."""
        rows = _as_arrow(self.con.get(t))
        seed = self.seed[t] = self.seed[t].fitted(rows.schema)
        if t in self.ahead:
            # The refresh that set the fresh ones aside never reached the sink. Beside a row
            # that the sink has, one may break a key, and only a batch takes it out.
            policies, gone = self.policies.get(t, {}), _quarantine.lacking(rows, seed, self.store)
            waiting = self.waiting[t] = {}
            for k, e in seed.entries.items():
                if e.fresh and all(policies.get(c) == "quarantine" for c in e.conditions):
                    waiting[k] = e.fresh
                elif k in gone:
                    seed.entries[k] = replace(e, fresh=0)  # judged now
            seed = self.sunk[t] = self._seeded(t)
        more = self.beyond[t] = _quarantine.lacking(rows, seed, self.store)
        if more:
            back = expanded(seed.weighted(list(more), list(more.values())))
            put_table(self.con, t, concat([rows, to_schema(back, rows.schema)]))
            register_facts(self.con, t, None)  # they are about the source's rows

    def _seeded(self, t: str) -> Quarantined:
        """The rows of `t` that the state resumed from had set aside."""
        if t in self.ahead:
            return self.seed[t].at_sink([label(k) for k in self._rules(t)[1]])
        return self.seed[t].settled()  # the sink has the others

    def _hold_forgotten(
        self, t: str, q: Quarantined, kept: pa.Table, keys: Sequence[Unique]
    ) -> None:
        """Set aside in `q` what a split of the rows of `t` can't tell: the rows
        that wait for a batch, and the copies beside a kept row that the source
        forgot, of which the split has just kept one in its place."""
        if (beyond := self.beyond.get(t)) is None:
            return
        seed = self._seeded(t)
        self._count_waiting(t, q, kept, seed, keys)
        repeated = seed.repeated({label(k): k.cols for k in keys})
        for k, e in seed.entries.items():
            have = q.entries[k].copies if k in q.entries else 0
            if have < e.copies and k in repeated:
                q.entries[k] = e
                beyond[k] = beyond.get(k, 0) + e.copies - have
        if not (waiting := self.waiting.get(t)):
            return
        for k, n in waiting.items():
            if not n:
                continue
            have = q.entries[k].copies if k in q.entries else 0
            e = replace(self.seed[t].entries[k], let_go=0, deleted=0, fresh=0)
            q.entries[k] = replace(e, copies=have + n)
            beyond[k] = beyond.get(k, 0) + n

    def _count_waiting(
        self, t: str, q: Quarantined, kept: pa.Table, seed: Quarantined, keys: Sequence[Unique]
    ) -> None:
        """Take from the copies that a lost batch set aside (`waiting`) those that the source had
        in the state resumed from. Such a one left the sink's rows for a clash, or came by a
        batch of another job, which has moved the sink since."""
        if not (waiting := self.waiting.get(t)):
            return
        beside = self.seed[t].settled().repeated({label(k): k.cols for k in keys})
        base = self._copies_in(kept, self.seed[t], list(waiting), keys)
        for k, had in zip(list(waiting), base, strict=True):
            for held, sign in ((q, 1), (seed, -1)):
                had += sign * held.entries[k].copies if k in held.entries else 0
            # Beside a set-aside copy the sink has one, which isn't among them.
            waiting[k] = max(waiting[k] - max(had - (k in beside), 0), 0)

    def _claim_keys(self, view: IncrementalView, query: ir.Table | str, stored: pa.Table) -> None:
        """Count the keys of the rows that `view` resumed from (`stored`) as present,
        where its source forgot them and the view passes the key on (ruling 627):
        from here on, a new row with such a key breaks the condition."""
        for t in [t for t in view.requires if t in self.sources and forgets(self.sources[t])]:
            wide = {label(c) for c in self.requires.get(t, []) if _retention.whole(c)}
            keyed = self._rules(t)[1]
            if capped := wide - {label(c) for c in keyed}:
                self.unanswered.setdefault(t, set()).update(capped)
            known: dict[str, pa.Table] = {}
            schema = _as_arrow(self.con.get(t)).schema
            for c in keyed:
                cols = carried(query, view.plan, t, c.cols) if isinstance(query, ir.Table) else None
                if cols is None:
                    self.unanswered.setdefault(t, set()).add(label(c))
                    continue
                as_source = pa.schema([schema.field(k) for k in c.cols])
                keys = to_schema(stored.select(cols).rename_columns(list(c.cols)), as_source)
                if '"join"' in view.plan or '"aggregate"' in view.plan:
                    keys = keys.drop_null()  # an outer join or a ROLLUP writes NULLs of its own
                known[label(c)] = keys
            for key in known:
                self._aside_again(t, key, known)
            rows = _as_arrow(self.con.get(t))
            for key, keys in known.items():
                have = self.store.key_indices(keys, keys.column_names, rows)
                gone = keys.filter(_call("invert", _is_in(_indices(keys.num_rows), have)))
                if gone.num_rows:
                    self.stored_keys.setdefault(t, {})[key] = gone
            if silent := self.unanswered.get(t):
                self.preconditions = [
                    replace(p, source=f"{p.source}, {STILL_RETURNED}")
                    if p.table == t and p.condition in silent
                    else p
                    for p in self.preconditions
                ]

    def _aside_again(self, t: str, key: str, stored: Mapping[str, pa.Table]) -> None:
        """Set aside again the rows of `t` that an earlier run set aside, where the
        source forgot the stored row with the same `key` and so returns them alone.
        `stored` has the stored rows' keys, by label."""
        if t not in self.seed:
            return
        seed, waiting = self._seeded(t), self.waiting.get(t, {})
        rows = _as_arrow(self.con.get(t))
        q, beyond = self.quarantined.get(t), self.beyond.get(t, {})
        cols = {label(c): c.cols for c in self._rules(t)[1]}
        hits = {
            c: set(self.store.key_indices(rows, ks.column_names, ks).to_pylist())
            for c, ks in stored.items()
        }
        found: dict[int, tuple[str, _quarantine.Entry]] = {}
        for i in sorted(hits[key]):
            row = rows.slice(i, 1).to_pylist()[0]
            k = _quarantine._key(row)
            e = seed.entries.get(k)
            if e is None or e.version > self.versions[t]:
                continue
            if not cols.keys() & set(e.conditions):
                continue  # let go: it passes the row rules that set it aside
            aside = q.entries[k].copies if q is not None and k in q.entries else 0
            returned = 1 + aside - beyond.get(k, 0)
            if returned > e.copies:
                continue
            if key not in e.conditions:
                why = _quarantine.stored_reason(row, stored[key].column_names)
                e = replace(e, conditions=[key], reason=why)
            e = replace(e, copies=e.copies + waiting.get(k, 0))
            found[i] = k, e
            beyond[k] = e.copies - returned
            if not beyond[k]:
                del beyond[k]
        if not found:
            return
        self._judge(t, [e for _k, e in found.values()])
        if q is not None:
            q.entries |= dict(found.values())
        mine = _is_in(_indices(rows.num_rows), pa.array(list(found), pa.int64()))
        put_table(self.con, t, rows.filter(_call("invert", mine)))

    def aside_stored(self) -> None:
        """The sinks have the state that the pipeline has."""
        for t in {**self.seed, **self.quarantined}.keys() - self.ahead.keys():
            self.sunk[t] = self.quarantined.get(t) or Quarantined(self.seed[t].schema)

    def aside_since_sink(self) -> dict[str, Quarantined]:
        """The rows set aside, with what changed since the state that the sink has
        (`Quarantined.since`), from sources that forget rows. The quarantine table keeps a row
        that is let go until the sink is written: a stop in between leaves it in both, not in
        neither."""
        out = dict(self.quarantined)
        for t in [t for t in {**self.seed, **self.sunk} if t in self.sources]:
            if forgets(self.sources[t]):
                old = self.sunk[t] if t in self.sunk else self.seed[t]
                now = self.quarantined.get(t) or Quarantined(old.schema)
                if old.schema.names != now.schema.names:
                    old = old.fitted(now.schema)  # written before the source gained a column
                q = now.since(old, self.ahead.get(t, self.versions[t]))
                self._mark_deleted(t, q, old)
                if q.entries or t in out:
                    out[t] = q
        return out

    def _held_rows(self, t: str) -> _Rows:
        """What the pipeline holds of source `t`."""
        return _Rows(
            self.con.get(t),
            self.quarantined.get(t),
            self.seed.get(t),
            self.beyond.get(t),
            self.waiting.get(t),
        )

    def _mark_deleted(self, t: str, q: Quarantined, old: Quarantined) -> None:
        """Say of the copies that `q` lets go which ones the source deleted: those that the
        rows kept didn't get since the sink's state, which had set `old` aside."""
        if not (gone := [k for k, e in q.entries.items() if e.let_go]):
            return
        keys = self._rules(t)[1]
        beside = old.repeated({label(k): k.cols for k in keys})
        have = self._copies_in(_as_arrow(self.con.get(t)), q, gone, keys)
        for k, n in zip(gone, have, strict=True):
            e = q.entries[k]
            q.entries[k] = replace(e, deleted=e.let_go - min(max(n - (k in beside), 0), e.let_go))

    def _copies_in(
        self, kept: pa.Table, q: Quarantined, only: Sequence[str], keys: Sequence[Unique]
    ) -> list[int]:
        """How many copies of each row `only` of `q` the rows `kept` have."""
        rows = to_schema(rows_of(q.weighted(only)), kept.schema)
        plain = pa.types.is_integer, pa.types.is_string, pa.types.is_large_string
        for c in [*(c for k in keys for c in k.cols), *kept.schema.names]:
            if any(is_type(kept.schema.field(c).type) for is_type in plain):
                kept = kept.filter(_is_in(kept[c], rows[c]))  # few rows to compare as a whole
                break
        return self.store.weights_in(self.store.consolidated(weighted(kept, 1)), rows).to_pylist()

    def _brought_again(
        self, t: str, ch: pa.Table, given: pa.Table, held: _Rows
    ) -> tuple[pa.Table, Quarantined | None, str]:
        """The change `ch`, the first after a stop between the quarantine's write and the
        sink's, and the rows set aside before it. It may bring again the copies that the lost
        batch set aside (`waiting`): each counts once. `given` is `ch` before its deletes took
        out copies that it adds, as they may be the lost batch's (#6681). A copy that it
        doesn't bring is forgotten, or was deleted and never named; it is kept, and the text
        returned says so (ruling 672, amendment A)."""
        q, waiting, seed = held.quarantined, held.waiting, held.seed
        if t not in self.ahead or not waiting or q is None or seed is None:
            return ch, q, ""
        q, keys = q.copy(), list(waiting)
        added = self.store.consolidated(positive(given))
        rows = to_schema(rows_of(seed.weighted(keys)), rows_of(ch).schema)
        brought = self.store.weights_in(added, rows).to_pylist()
        for k in keys:
            if not waiting[k]:
                continue
            e = q.entries.pop(k)
            if left := e.copies - waiting[k]:
                q.entries[k] = replace(e, copies=left)
        again = [max(waiting[k] - n, 0) for k, n in zip(keys, brought, strict=True)]
        back = to_schema(seed.weighted(keys, again), ch.schema)
        said = (
            f"; kept {sum(again)} row(s) that a refresh which stopped between its writes had "
            "set aside, and that the source no longer returns"
        )
        return self.store.consolidated(ch, back), q, said if any(again) else ""

    def _split_first(self, t: str) -> None:
        """Set aside the rows of `t` that break its preconditions, on the
        first load: the base table becomes the kept rows."""
        row_conds, keys = self._rules(t)
        rows = _as_arrow(self.con.get(t))
        version = self.versions.get(t, 0)
        kept, q = _quarantine.split_snapshot(
            self.con,
            rows,
            row_conds,
            keys,
            version,
            old=self.seed.get(t),
            store=self.store,
            check=self._row_check(t),
        )
        self._judge(t, list(q.entries.values()))
        self._hold_forgotten(t, q, kept, keys)
        put_table(self.con, t, kept)
        self.inputs.pop(t, None)  # sealed again at the next refresh
        self.kept.pop(t, None)
        # Statistics of the files describe the source's rows, not the kept ones.
        register_facts(self.con, t, None)
        self.quarantined[t] = q
        self.quarantine = [r for r in self.quarantine if r.source != t]
        report = _quarantine.report(t, q)
        if (seed := self.seed.get(t)) is not None:
            # Rows an earlier run set aside are not new.
            report = _quarantine.report(
                t, _quarantine.Moves(pa.table({}), pa.table({}), q, q.added_since(seed), 0, 0)
            )
        self.quarantine.append(report)

    def _check_new_requires(
        self,
        requires: Mapping[str, Sequence[Condition]],
        policies: Mapping[str, Mapping[str, set[Policy | None]]] | None = None,
        requests: Mapping[str, Sequence[tuple[str, dict]]] | None = None,
    ) -> None:
        """Establish a new view's preconditions on the full base tables, once:
        from metadata where possible, else on the data, by the plans of its
        checked `requests` (`_requests_of`). Where a policy sets rows aside,
        the base table becomes the kept rows first (#184); a condition that
        holds the batch raises `Held`. The requests stay registered only if
        the check passes."""
        for t, conds in requires.items():
            for c in conds:
                stated = (policies or {}).get(t, {}).get(label(c), {None})
                p = _quarantine.resolve(stated, self.on_violation.get(t))
                have = self.policies.setdefault(t, {})
                have[label(c)] = _quarantine.strictest([p, have.get(label(c), p)])
        for t in self.sources:
            if t in self.seed and t not in self.beyond and forgets(self.sources[t]):
                self._take_back(t)
        before = {t: list(rs) for t, rs in self.checks.items()}
        for t, rs in (requests or {}).items():
            self.checks.setdefault(t, []).extend(rs)
        try:
            self._check_requires(requires)
        except BaseException as e:
            self.checks = before
            if isinstance(e, PreconditionError) and (held := self._held(e)) is not None:
                raise held from e
            raise

    def _check_requires(self, requires: Mapping[str, Sequence[Condition]]) -> None:
        for t, conds in requires.items():
            if t in self.views:
                raise ValueError(
                    f"preconditions on view {t!r} must be proved, not checked: state them in "
                    "the ensures of the transform that builds it"
                )
            if refs := [label(c) for c in conds if isinstance(c, References)]:
                raise ValueError(
                    f"incremental views do not support foreign keys yet (#869): {refs}"
                )
            # By what each states, not by label: two callables share one (#3087).
            known = {condition_key(c) for c in self.requires.get(t, [])}
            new = [c for c in conds if condition_key(c) not in known]
            # One transform's requires name each condition once; two transforms
            # may each state a `<lambda>` of their own, and each is checked.
            distinct_labels(conds, f"the requires of {t!r}")
            if new and self._quarantining(t) and t in self.sources:
                self.requires.setdefault(t, []).extend(new)
                try:
                    self._split_first(t)
                finally:
                    del self.requires[t][-len(new) :]
            table = self.con.table(t)
            for c in new:
                if isinstance(c, Unique):
                    if dup := self.store.duplicate_keys(self.con.get(t), c.cols):
                        raise PreconditionError(
                            f"{dup} row(s) of {t} violate {label(c)}",
                            source=t,
                            condition=c,
                            rows=_rows(
                                self.store.duplicate_key_rows,
                                self.con.get(t),
                                c.cols,
                                None,
                                ROWS_SHOWN,
                            ),
                        )
                    self.preconditions.append(Discharged(t, label(c), ON_DATA))
                elif isinstance(c, ArrivesWithin):
                    first, self.latest[(t, c.col)] = self._first_arrivals(t, table, c)
                    self.preconditions.append(first)
            rowwise = [c for c in new if not isinstance(c, Unique | ArrivesWithin)]
            self.preconditions += self._discharge(
                t, None, rowwise, table_facts(table), f"row(s) of {t}"
            )
            self.requires.setdefault(t, []).extend(new)

    @contextmanager
    def _bound(
        self, t: str, name: str, rows: pa.Table | Native | None = None
    ) -> Iterator[ir.Table]:
        """Table `t`, or the plain `rows` of it, bound where a checked plan
        reads it as `name`: the pipeline's connection where that is `t` as
        it is, else an overlay holding the rows under `name` alone. The plan
        is the checker's; only the catalog it runs on is chosen (ruling 482,
        amendment P, U1)."""
        if rows is None and name == t:
            yield self.con.table(t)
            return
        if self._overlay is None:
            self._overlay = connect(self.con.engine)
        self._overlay.put(name, self.con.get(t) if rows is None else rows)
        try:
            yield self._overlay.table(name)
        finally:
            self._overlay.drop(name)

    def _by_request(
        self, t: str, conds: Sequence[Condition]
    ) -> list[tuple[str, dict | None, list[Condition]]]:
        """`conds` on `t`, grouped by each checked request that states them,
        with the name it reads `t` by: a condition two requests state is
        checked by each (U2). The rest, a closed list (declared entries), go
        with the first request, which refuses a row precondition it has no
        plan for (`checked_counts`)."""
        groups: list[tuple[str, dict | None, list[Condition]]] = []
        covered: set[int] = set()
        requests = self.checks.get(t, [])
        for name, request in requests:
            mine = [c for c in conds if f"{name}: {label(c)}" in _stated(request, name)]
            covered |= {id(c) for c in mine}
            if mine:
                groups.append((name, request, mine))
        if rest := [c for c in conds if id(c) not in covered]:
            name, request = requests[0] if requests else (t, None)
            groups.append((name, request, rest))
        return groups

    def _discharge(
        self,
        t: str,
        rows: pa.Table | Native | None,
        conds: Sequence[Condition],
        facts: Sequence[Fact] | None,
        what: str,
    ) -> list[Discharged]:
        """`discharge` of `conds` on table `t`, or on its plain `rows`, by the
        plans of the checked requests that state them (`_by_request`), each
        reading the rows under its own name for `t`."""
        found: list[Discharged] = []
        done: set[int] = set()
        for name, request, mine in self._by_request(t, conds):
            again = {label(c) for c in mine if id(c) in done}
            done |= {id(c) for c in mine}
            with self._bound(t, name, rows) as table:
                found += [
                    d
                    for d in discharge(table, t, mine, self.engine, facts, what, contract=request)
                    if d.condition not in again
                ]
        return found

    def _row_check(self, t: str) -> _RowCheck | None:
        """The checked plans of `t`'s row preconditions, which decide a
        quarantine split (ruling 482, amendment P, U5)."""
        return _RowCheck(self, t) if self.checks.get(t) else None

    def _first_watermarks(
        self, t: str, table: ir.Table
    ) -> tuple[list[Discharged], dict[tuple[str, str], object]]:
        """`_first_arrivals` of each `arrives_within` on `t`, and the largest times."""
        found, latest = [], {}
        for c in self._lateness(t):
            first, latest[(t, c.col)] = self._first_arrivals(t, table, c)
            found.append(first)
        return found, latest

    def _lateness(self, t: str) -> list[ArrivesWithin]:
        """The `arrives_within` conditions on `t`."""
        return [c for c in self.requires.get(t, []) if isinstance(c, ArrivesWithin)]

    def _first_arrivals(
        self, t: str, table: ir.Table, c: ArrivesWithin
    ) -> tuple[Discharged, object]:
        """`arrives_within` on the full table: no NULL times. Returns how, and the
        largest, which is the first watermark's."""
        col: Any = table[c.col]
        if not col.type().is_timestamp():
            raise ValueError(f"{label(c)}: {t}.{c.col} is {col.type()}, not a timestamp")
        stats = table.aggregate(latest=col.max(), nulls=col.isnull().sum()).to_pyarrow()
        if nulls := stats.column("nulls")[0].as_py():
            raise PreconditionError(
                f"{nulls} row(s) of {t} violate {label(c)}: {c.col} is NULL",
                source=t,
                condition=c,
                rows=violating_rows(table, col.notnull()),
            )
        latest = stats.column("latest")[0].as_py()
        seen = "no rows yet" if latest is None else f"latest {_retention.show_time(latest)}"
        how = f"no NULLs, {seen}; each batch checked at refresh"
        return Discharged(t, label(c), how), latest

    def _arrivals(
        self,
        changes: Mapping[str, pa.Table],
        moved: Mapping[str, _quarantine.Moves] | None = None,
        gone: Mapping[str, _Since] | None = None,
    ) -> tuple[list[Discharged], dict, dict[str, int]]:
        """Check `arrives_within` on a batch: every row the source changed at or
        after the watermark, as seen in the columns that a view or a condition reads
        (ruling 666). Rows that a quarantine set aside or released (`moved`)
        are neither late nor expired; a final bucket stays as it is (ruling 569).
        So a late row with a repeated key, set aside as it arrives, is never judged:
        released later, it is left out of a final bucket and counted in
        `released_final`. Of a table in `gone`, whose change has every row of the new
        snapshot, the change that the source gives is judged (#5812), or else its bound of
        the rows added since (ruling 637). Where it gives neither, a row before the
        watermark may be old or late, and is refused. Returns how, the
        largest times seen after it, and how many rows of each view's final buckets
        expired: the commit adds them up, since a held batch comes again."""
        found: list[Discharged] = []
        latest: dict[tuple[str, str], object] = {}
        dropped: dict[str, int] = {}
        for t, kept in changes.items():
            moves = (moved or {}).get(t)
            since = (gone or {}).get(t)
            if since is not None and since.change is not None:
                kept = since.change
            judged: _quarantine.Judged | None = None
            for c in self._lateness(t):
                if judged is None:
                    judged = self._judged(t, kept, moves)
                if judged.empty:
                    continue
                ch = judged.change
                before: Any = self.latest.get((t, c.col))
                # A delete is an expiry for a view that holds it in a final bucket.
                retiring = self._retiring(t, c.col)
                finals = [(v.retention, v._final_latest()) for v in retiring if v.retention]
                bad, expired, latest[(t, c.col)] = _retention.check_batch(ch, c, before, finals)
                if bad is not None and bad.nulls:
                    raise PreconditionError(
                        f"{bad.nulls} changed row(s) of {t} violate {label(c)}: {c.col} is "
                        "NULL; the batch was rejected, nothing was applied",
                        source=t,
                        condition=c,
                        rows=_rows(self._late_rows, kept, moves, ch, c.col, None),
                    )
                if bad is not None and bad.open:
                    raise PreconditionError(
                        f"{bad.open} deleted row(s) of {t} violate {label(c)}: {c.col} before "
                        f"the watermark {_retention.show_time(bad.final)}, in a time bucket "
                        "that is not final yet; the batch was rejected, nothing was applied",
                        source=t,
                        condition=c,
                    )
                mark = _retention._back(before, c.lateness)
                bounded = bad is not None and since is not None and since.all_after(c.col, mark)
                if bad is not None and since is not None and since.change is None and not bounded:
                    why = f" ({since.unknown})" if since.unknown else ""
                    raise PreconditionError(
                        f"{bad.late} row(s) of {t} have {c.col} before the watermark "
                        f"{_retention.show_time(bad.watermark)}, and may be old rows or late "
                        f"ones, which {label(c)} rules out: the files that this job last read "
                        f"are gone, and the source doesn't say which rows are new{why}. The batch "
                        "was rejected, nothing was applied. A restarted job computes the node from "
                        "the rows that the source has now; where its sink holds final buckets, "
                        "write the node to a new sink and keep this one as the record",
                        source=t,
                        condition=c,
                    )
                if bad is not None and not bounded:
                    raise PreconditionError(
                        f"{bad.late} inserted row(s) of {t} violate {label(c)}: {c.col} before "
                        f"the watermark {_retention.show_time(bad.watermark)} (the latest "
                        f"{c.col} seen, {_retention.show_time(before)}, minus "
                        f"{show_duration(c.lateness)}); the batch was rejected, nothing was "
                        "applied",
                        source=t,
                        condition=c,
                        rows=_rows(self._late_rows, kept, moves, ch, c.col, bad.watermark),
                    )
                if moves is not None:
                    seen = _retention.latest_of(positive(kept).column(c.col))
                    if seen is not None and (before is None or seen > before):
                        latest[(t, c.col)] = seen
                    ends = [spec.final_before(at) for spec, at in finals]
                    more = self._moved_final(moves, judged, c.col, ends)
                    expired = [a + b for a, b in zip(expired, more, strict=True)]
                wm = (
                    "no watermark yet"
                    if mark is None
                    else f"watermark {_retention.show_time(mark)}"
                )
                if any(expired):
                    wm += f", {max(expired)} expired row(s) deleted from final buckets"
                    # The same rows for each `arrives_within` on the column: counted once (#5872).
                    dropped |= {v.name: n for v, n in zip(retiring, expired, strict=True)}
                if since is not None and since.assumes:
                    wm += f"; {since.assumes}"
                if bounded:
                    wm += "; the rows added since trusted to be after it by the source's statistics"
                found.append(Discharged(t, label(c), f"{ON_DATA}, {wm}"))
        return found, latest, dropped

    def _judged(self, t: str, ch: pa.Table, moves: _quarantine.Moves | None) -> _quarantine.Judged:
        """The change `ch` of source `t`, or what a quarantine made of it (`moves`), for
        `arrives_within`. Only a batch that inserts and deletes can update a row, so only
        one is compared in the columns read."""
        given = ch if moves is None else moves.change
        names = rows_of(ch).schema.names
        read = None
        if has_negative(given) and positive(given).num_rows:
            read = self._read_columns(t, names)
        columns = None if read is None else [c for c in names if c in read]
        if moves is not None:
            return moves.judged(self.store, columns)
        if columns is not None:
            ch = self.store.consolidated(ch.select([*columns, WEIGHT]))
        none = ch.slice(0, 0)
        return _quarantine.Judged(ch, none, none, none)

    def _late_rows(
        self, ch: pa.Table, moves: _quarantine.Moves | None, late: pa.Table, col: str, mark: Any
    ) -> pa.Table:
        """Up to `ROWS_SHOWN` rows, with every column, that a batch inserts before `mark`
        (None: with `col` NULL) and that are in `late`, the change judged."""
        full = ch if moves is None else moves.judged(self.store).change
        rows = _retention.late_rows(full, col, mark)
        seen = self.store.weights_in(late, rows.select(rows_of(late).schema.names))
        return rows.filter(_call("greater", seen, 0)).slice(0, ROWS_SHOWN)

    def _moved_final(
        self, moves: _quarantine.Moves, judged: _quarantine.Judged, col: str, ends: Sequence[Any]
    ) -> list[int]:
        """Count, for the report, the rows of final buckets that a quarantine set aside
        or released, where the views' final buckets end at `ends`. Returns, for each,
        how many rows set aside the source deleted from final buckets: they are expired, as
        the bucket may hold them."""
        for end in ends:
            out = _retention.count_before(judged.out, col, end)
            moves.out_final = max(moves.out_final, out)
            back = _retention.count_before(judged.back, col, end)
            moves.back_final = max(moves.back_final, back)
        return [_retention.count_before(judged.gone, col, end) for end in ends]

    def _retiring(self, t: str, col: str | None = None) -> list[IncrementalView]:
        """The views that drop final buckets of source `t`'s time column `col`
        (default: any)."""
        return [
            v
            for v in self._views
            if v.retention is not None
            and v.retention.table == t
            and col in (None, v.retention.ts)
            and v._retires()
        ]

    @_on_own_store
    def retire(self) -> list[RetentionReport]:
        """Drop the final buckets from the state of every view that retires
        them (`sverify._retention`), where every sink of the view has written
        them; they stay in the sink. Returns what each such view holds."""
        out: list[RetentionReport] = []
        for v in self._views:
            spec = v.retention
            if (since := v.unchecked_since) is not None:
                kept = _retention.unchecked(since, rounded=_sums_doubles(v.query))
                warnings.warn(f"{v.name}: {kept}", SverifyWarning, 2)
            if spec is None:
                if v.retention_off is not None:
                    off = RetentionReport(v.name, "", 0, 0, 0, None, off=v.retention_off)
                    off.unchecked_since, off._rounded = since, _sums_doubles(v.query)
                    out.append(off)
                continue
            report = RetentionReport(v.name, spec.column, 0, 0, spec.bound, None)
            report.unchecked_since, report._rounded = since, _sums_doubles(v.query)
            out.append(report)
            if bad := [s for s in v._sinks if not s.keeps_retired]:
                report.off = (
                    f"sink {bad[0].name} may rewrite its whole table, which would drop "
                    "the retired buckets"
                )
                continue
            latest = v._latest_read()
            report.watermark = spec.watermark(latest)
            behind = [s.name for s in v._sinks if s._written != v.serial]
            if behind:
                report.waiting = f"sink {behind[0]} writes them"
            else:
                v.committed_latest = latest
                report.retired = self._drop_final(v)
            state = arrow_of(v.state)
            report.open = _retention.buckets(state, spec.column)
            report.rows = state.num_rows
            if v.groups is not None:
                report.rows += arrow_of(v.groups).num_rows
        return out

    @_on_own_store
    def _drop_final(self, v: IncrementalView) -> int:
        """Drop the buckets of `v` that are final (`_final_latest`) from its state, which
        may hold some since it resumed or since a refresh stopped. Returns how many rows
        left the state."""
        spec = v.retention
        cutoff = None if spec is None else spec.cutoff(v._final_latest())
        if spec is None or cutoff is None:
            return 0
        if v.retired_through is not None and cutoff <= v.retired_through:
            return 0
        # An engine that drops them in place has no way back.
        with _Changing(self, None):
            retired = v.store.retire(v, spec.column, cutoff)
            v.retired_rows += retired
            if v.groups is not None:
                v.groups = v._trimmed(v.groups, cutoff)
            v.retired_through = cutoff
            v._publish()
        return retired

    def _settle(self) -> None:
        """Before a batch: where the last refresh stopped after its commit landed, in the
        write or before `retire`, the buckets that the commit names are final (ruling 664).
        The sinks are read before the sources, so a sink that can't be read stops the refresh
        with nothing applied."""
        for v in self._views:
            for s in v._sinks:
                s._settle(v)
            if v._sinks and all(s._holds(v) for s in v._sinks):
                v.committed_latest = v._latest_read()
        at_sinks = [s._holds(v) for v in self._views for s in v._sinks]
        if at_sinks and all(at_sinks):
            self.aside_stored()

    def _check_batch(
        self,
        changes: Mapping[str, pa.Table],
        new_tables: Mapping[str, pa.Table | Native],
        facts: Mapping[str, Sequence[Fact]],
        compared: Collection[str],
    ) -> list[Discharged]:
        """Establish the base-table preconditions for a batch: row conditions
        on the inserted rows alone (from `facts` about them where possible),
        but keys of the inserted rows against the whole new table (a key an
        older file holds fails the batch), and row caps on the whole new
        table."""
        found: list[Discharged] = []
        for t, ch in changes.items():
            conds = self.requires.get(t, [])
            rowwise = [c for c in conds if not (isinstance(c, TableCondition) and c._batched)]
            inserts = rows_of(positive(ch))
            if t not in compared:
                self._refuse_rows(t, inserts)
            if rowwise and inserts.num_rows:
                found += self._discharge(
                    t, inserts, rowwise, facts.get(t), f"inserted row(s) of {t}"
                )
            for c in conds:
                if isinstance(c, TableCondition):
                    if isinstance(c, Unique):
                        self._refuse_stored(t, c, inserts)
                    p = c._check_batch(t, inserts, new_tables[t], store=self.store)
                    if p is not None and label(c) in self.unanswered.get(t, ()):
                        p = replace(p, source=f"{p.source}, {STILL_RETURNED}")
                    found += [] if p is None else [p]
        return found

    def _refuse_rows(self, t: str, rows: pa.Table) -> None:
        """Raise if `rows` of `t` differ from the schema that a view of it was verified for."""
        for v in self._views:
            if t in v.tables:
                _refuse_schema(v.plan, {t: rows}, t)

    def _refuse_stored(self, t: str, c: Unique, inserts: pa.Table) -> None:
        """Raise if `inserts` has a key that a stored row has (`stored_keys`)."""
        stored = self.stored_keys.get(t, {}).get(label(c))
        if stored is None or not inserts.num_rows:
            return
        if len(hits := self.store.key_indices(inserts, stored.column_names, stored)):
            raise PreconditionError(
                f"{len(hits)} inserted row(s) of {t} violate {label(c)}: a key is already "
                f"{KEY_STORED}{ROWS_ASIDE}",
                source=t,
                condition=c,
                rows=inserts.take(hits[:ROWS_SHOWN]),
            )

    @_on_own_store
    def apply(self, changes: Mapping[str, Changes]) -> None:
        """Apply changes to base tables and bring every view up to date."""
        sourced = set(changes) & set(self.sources)
        if sourced:
            raise ValueError(f"{sorted(sourced)} change through their source; call refresh()")
        self._check_changed(changes)
        self._apply({t: change_table(ch, self.con.schema(t)) for t, ch in changes.items()})
        self.retire()

    def _bind_context(self, view: IncrementalView, *, fresh: bool) -> None:
        """Bind the context `view` reads in the connection: once per refresh,
        one instant for every view (D80). `fresh` takes a new instant; a view
        added between refreshes reads the current one."""
        assert view.context is not None
        if fresh or self._context_at is None:
            self._context_at = datetime.now(UTC)
        row = _context.bind(view.context, self._context_at)
        self.con.put(_context.CONTEXT, row)
        bound_to = ", ".join(f"{c} = {row[c][0].as_py()}" for c in row.column_names)
        view.fallback = f"{_context.RECOMPUTES}, bound to {bound_to}"

    @_on_own_store
    def refresh(
        self,
        *,
        audit: bool = False,
        until: Mapping[str, int] | None = None,
        retire: bool = True,
    ) -> BatchRefresh:
        """Bring every source table to its latest version (or the version
        `until` names for it), and the views with it.

        Each source's change since the recorded version comes from its change
        feed (trusted, and the report says so) or, where the feed is
        unavailable, from diffing the new snapshot against the current state,
        in which case the views reading it are recomputed. The new versions
        are recorded in the same commit as the new state, so a failed refresh
        changes nothing and a retry does not apply a batch twice.

        A source whose schema changed is read in the old schema if its data
        fits (added columns are left out, but for a source that sets rows aside,
        and widened columns cast back). If not,
        the views reading it are planned again on the new schema and
        recomputed; a view with a contract cannot be (`SchemaError`).

        With `audit`, the batch is compared with the new snapshots and every
        view with its recomputation on the new tables, before anything is
        committed (`AuditError`): a mismatch changes nothing. The preconditions
        on rows are checked on each table in full. A wrong value in a column that no
        view or precondition reads isn't found where the pipeline keeps the rows
        itself: it leaves that column out. A view that
        resumed from a sink is compared first, before its first batch, with
        its recomputation on the tables as they are (`Stored`).

        With `retire` (the default), the views that retire time buckets drop
        the final ones afterwards (`retire`); a node passes False and retires
        once its sink has written.

        Where a read fails since files of an object store are gone, the refresh runs
        again as over local files that are gone (#5739)."""
        try:
            return self._refresh(audit, until, retire)
        except SverifyError:
            raise
        except Exception as e:
            if fired_check(e) is not None:
                raise
            found = {t: _found_lost(self.con.get(t)) for t in self.sources}
            if self.torn or not any(found.values()):
                raise
            for t, lost in found.items():
                if lost is not None:
                    put_table(self.con, t, lost)
            return self._refresh(audit, until, retire)

    def _refresh(self, audit: bool, until: Mapping[str, int] | None, retire: bool) -> BatchRefresh:
        """`refresh`, once."""
        self.seal()
        self._settle()
        if audit:
            for v in self._views:
                v._compare_resumed()
        changes: dict[str, pa.Table] = {}
        summed: set[str] = set()
        compared: set[str] = set()
        """The tables whose change is consolidated already."""
        vacuumed: dict[str, _Since] = {}
        """The tables whose files of the version the pipeline holds are gone, each with
        what its source says of the change since."""
        facts: dict[str, list[Fact]] = {}
        versions: dict[str, int] = {}
        snapshot_facts: dict[str, list[Fact]] = {}
        recompute: set[str] = set()
        rebuild: dict[str, tuple[pa.Table, SourceRefresh]] = {}
        grown: dict[str, _Rows] = {}
        whole: dict[str, pa.Table | Native] = {}
        report: list[SourceRefresh] = []
        moved: dict[str, _quarantine.Moves] = {}
        evolutions: dict[str, tuple[SchemaChange, int, int]] = {}
        read_ids: dict[str, str] = {}
        uncounted: set[str] = set()
        others: set[str] = set()
        """The sources that are another table than the one the pipeline holds: their
        rows are judged as a first read judges them, where none is late (ruling 649)."""
        unread: dict[str, dict[str, str]] = {t: {} for t in self.sources}
        """By table, the columns that this refresh can't read right (`_refuse_lost`)."""
        for t, src in self.sources.items():
            read = functools.partial(noting_lost, unread[t])
            start = self.versions[t]
            pin = (until or {}).get(t)
            span = (start,) if pin is None else (start, pin)
            if (reading := getattr(src, "_reading", None)) is None:
                batch = read(src.changes, *span)
            else:
                # Another node over this source object may have read the table
                # created again since, at this very version: the id this
                # pipeline read is the one to compare (#5729), and the id it
                # reads now is the one to remember. Both go through the call's
                # own context, which refreshes in other threads don't share.
                with reading(self.table_ids.get(t)) as box:
                    batch = read(src.changes, *span)
                if box["id"] is not None:
                    read_ids[t] = box["id"]
                    if (was := self.table_ids.get(t)) and table_changed(was, box["id"]):
                        others.add(t)
            if batch.start != start:
                # Ruling 325 V1: a change must start at the version the pipeline holds;
                # a source's deletes are valid against that version only.
                raise ValueError(
                    f"{t}: the source's change starts at version {batch.start}, and the "
                    f"pipeline holds version {start}"
                )
            self._refuse_lost({t: unread[t]})
            # A table dropped and created again can be back at the same
            # version: its batch is the new table in full, not "no change" (#3751).
            if batch.end == start and batch.snapshot is None:
                if audit and hasattr(src, "_reread"):
                    # A source that reads its table itself may have missed
                    # rows its batches assume away: read it again in full.
                    reread = src._reread(start)
                    _audit_source(t, src, self._unlike(t, reread, self._held_rows(t)), start, start)
                report.append(SourceRefresh(t, start, start, "unchanged"))
                continue
            schema = self._stated(t)
            evolved = SchemaChange.of(
                instants_schema(schema), instants_schema(batch.schema or schema)
            )
            note = schema_note = ""
            held = self._held_rows(t)
            if evolved:
                try:
                    if not evolved.compatible:
                        raise ValueError("the old schema cannot hold the new data")
                    how = "read in the old schema"
                    if grows := bool(evolved.added) and self._quarantining(t):
                        # Its rows are told apart by every column (ruling 666).
                        schema = _with_added(schema, instants_schema(batch.schema or schema))
                        how = "read from now on, and the rows judged with it"
                    batch = _conform_batch(batch, schema)
                    if grows:
                        held = grown[t] = held.grown(schema)
                    note = f"; schema: {evolved}, {how}"
                    schema_note = str(evolved)
                except (ValueError, pa.ArrowException) as e:
                    snap = batch.snapshot
                    if snap is None or batch.changes is not None:
                        snap = read(src.snapshot, batch.end).table
                    _refuse_nulls(t, arrow_of(snap), batch.schema or snap.schema)
                    entry = SourceRefresh(
                        t,
                        start,
                        batch.end,
                        "recomputed",
                        f"schema: {evolved} ({first_line(e)})",
                        schema=str(evolved),
                    )
                    rebuild[t] = (snap, entry)
                    evolutions[t] = (evolved, start, batch.end)
                    versions[t] = batch.end
                    snapshot_facts[t] = batch.snapshot_facts
                    report.append(entry)
                    continue
            current = self.con.get(t)
            scanned = isinstance(current, Scan)
            # A table held as files stays so: at `end`, it is the files of `end`.
            native = self._native(src, batch.end) if scanned and not evolved else None
            gone = _files_gone(current)
            # A table may give the rows it had a value in an added column, and no change.
            again = t in grown and not forgets(src)
            if batch.changes is None or gone or again:
                new = batch.snapshot if batch.changes is None else None
                if new is None:
                    new = read(src.snapshot, batch.end).table
                    new = _conform(new, schema) if evolved else new
                # The diff's inserts are rows of the new snapshot.
                facts[t] = batch.snapshot_facts
                mode = "recomputed"
                if gone:
                    # The files of the version the pipeline holds were
                    # removed (vacuumed): the views reading it are recomputed
                    # on the new snapshot, all of whose rows are inserts.
                    ch = weighted(new, 1)
                    own = batch.changes
                    if own is not None:
                        own_change = change_table(own, schema, batch.schema)
                        vacuumed[t] = _Since(self.store.consolidated(own_change), batch.assumes)
                    else:
                        cols = [c.col for c in self._lateness(t)]
                        bound = getattr(src, "_added_from", None) if cols else None
                        vacuumed[t] = _Since(
                            unknown=batch.fallback,
                            added_from=bound
                            and bound(start, batch.end, self.table_ids.get(t), cols),
                        )
                    whole[t] = new if native is None else native.scan
                    # Rows of final buckets may have gone with the files,
                    # unseen as deletes: how many the source expired is lost. A row
                    # of an open bucket is a delete, which the new snapshot shows (F464).
                    uncounted.update(
                        v.name
                        for v in self._retiring(t)
                        if v._final_cutoff(v._final_latest()) is not None
                    )
                    reason = f"{batch.fallback}; " if batch.fallback else ""
                    detail = f"{reason}the files of v{start} are gone; Δ = snapshot v{batch.end}"
                else:
                    if not self._quarantining(t):
                        # The change has NULL in the columns that no view reads.
                        self._refuse_rows(t, _in_order(arrow_of(new), schema.names))
                        compared.add(t)
                    ch = self._diff(t, new, held)
                    if native is not None:
                        whole[t] = native.scan
                    reason = f"{batch.fallback}; " if batch.fallback else ""
                    detail = f"{reason}Δ = snapshot v{batch.end} − state"
                if batch.changes is not None and not gone and t not in others:
                    mode = "snapshot_diff"  # the views take the difference
                elif gone or ch.num_rows or t in others:
                    # Vacuumed files leave no state to diff against, so even
                    # an empty snapshot recomputes the views (#4294). Another table
                    # with the same rows brings back the buckets that a view
                    # retired. Else an empty diff changes nothing.
                    recompute.add(t)
                if t in others and self._lateness(t):
                    detail += "; its watermark starts from the new table"
                given = ch
            else:
                into = schema if t in grown else self.con.schema(t)
                given = change_table(batch.changes, into, batch.schema)
                ch = self.store.consolidated(given)
                summed.add(t)
                facts[t] = batch.facts
                mode, detail = batch.mode, batch.assumes
                if native is not None:
                    if (lost := self.store.missing(current, ch)).num_rows:
                        (row,) = arrow_rows(rows_of(lost.slice(0, 1)))
                        # The files' reader kept the NULL.
                        self._refuse_lost({t: unread[t]}, whole=True)
                        raise ValueError(f"cannot delete {row!r} from {t}: no such row")
                    whole[t] = native.scan
            if audit and batch.changes is not None and not gone and not again:
                # A source that reads its table itself reads it again in full.
                reread = getattr(src, "_reread", None)
                want = reread(batch.end) if reread else read(src.snapshot, batch.end).table
                if evolved:
                    want = _conform(want, schema)
                try:
                    unlike = self._unlike(t, want, held, applying=ch)
                except ValueError:  # a delete found no row, as the files' reader kept the NULL
                    self._refuse_lost({t: unread[t]}, whole=True)
                    raise
                if unlike.num_rows:
                    self._refuse_lost({t: unread[t]}, whole=True)
                _audit_source(t, src, unlike, start, batch.end)
            if (
                _in_place(src)
                and t not in self.inputs
                and not evolved
                and not self._quarantining(t)
            ):
                # Read in place at the version consumed (rulings 328 P2, 333 S1): the
                # source's own table at `end`, never its table read later; no copy here.
                whole[t] = read(src.snapshot, batch.end).table
            counts = inserted_count(ch), deleted_count(ch)
            ch, aside, kept = self._brought_again(t, ch, given, held)
            if self._quarantining(t):
                moves = self._split_batch(t, ch, batch.end, aside, held)
                if t in grown:
                    whole[t] = _apply_change(_as_arrow(held.kept), moves.kept, t, self.store)
                    # The views' plans don't have the new column.
                    moves = moves.narrowed(self.con.schema(t).names, self.store)
                ch, moved[t] = moves.kept, moves
                summed.discard(t)
                # Facts about the batch's files say nothing of released rows.
                facts[t] = []
            changes[t], versions[t] = ch, batch.end
            snapshot_facts[t] = [] if self._quarantining(t) else batch.snapshot_facts
            report.append(
                SourceRefresh(
                    t,
                    start,
                    batch.end,
                    mode,
                    detail + note + kept,
                    *counts,
                    schema_note,
                    self._holding(t, src, whole.get(t), start, batch.end, mode),
                )
            )
        self._refuse_lost(unread)
        replan = self._reading(set(rebuild))
        if bad := [v.name for v in replan if v.contracted]:
            why = [
                line
                for t, (ev, a, b) in sorted(evolutions.items())
                for line in ev.explain(
                    t,
                    a,
                    b,
                    [v.name for v in self._reading({t}) if v.contracted],
                    self.requires.get(t, []),
                )
            ]
            raise SchemaError(
                "\n".join(
                    [
                        *why,
                        f"The schema of {', '.join(sorted(rebuild))} changed incompatibly; views "
                        f"{bad} have contracts proved against the old schema: build the pipeline "
                        "again.",
                    ]
                )
            )
        incremental = {t: n for t, n in versions.items() if t not in rebuild}
        self._read_ids = read_ids
        seen = self.latest
        self.latest = {k: v for k, v in seen.items() if k[0] not in others}
        try:
            pending = self._prepare(
                changes,
                facts=facts,
                recompute=recompute,
                versions=incremental,
                whole=whole,
                audit=audit,
                summed=summed,
                gone=vacuumed,
                moved=moved,
                others=others,
                compared=compared,
            )
        except PreconditionError as e:
            if (held := self._held(e)) is not None:
                raise held from e
            raise
        else:
            if audit:
                self._audit_rules(pending.new_tables, snapshot_facts)
                self._audit(pending)
        finally:
            self.latest = seen
        pending.expired.update(dict.fromkeys(uncounted))
        pending.others = others
        pending.grown = {t: rows for t, rows in grown.items() if t not in rebuild}
        pending.quarantined.update({t: moves.quarantined for t, moves in moved.items()})
        if not rebuild:
            self._commit(pending)
        else:
            backup = self._backup()
            with _Changing(self, lambda: self._restore(backup)):
                self._commit(pending)
                for t, (snap, _) in rebuild.items():
                    put_table(self.con, t, snap)
                    self.inputs.pop(t, None)
                    self.kept.pop(t, None)
                changed = set(rebuild)
                for v in replan:
                    v._replan(changed)
                    changed.add(v.name)
                for t in rebuild:
                    # A source's digest is its own code and may raise (#5696).
                    self.versions[t] = versions[t]
                    if t in read_ids:
                        self.table_ids[t] = read_ids[t]
                    self._digest(t)
            for t, (snap, entry) in rebuild.items():
                names = [v.name for v in self._reading({t})]
                entry.detail += (
                    f"; views planned again and recomputed: {', '.join(names) or 'none'}"
                )
                entry.inserts = snap.num_rows
        for t, fs in snapshot_facts.items():
            register_facts(self.con, t, fs)
        for t, columns in unread.items():
            self.lost.setdefault(t, {}).update(columns)
        return BatchRefresh(
            report,
            pending.found,
            {v.name: v.versions for v in self._views},
            audited=audit,
            retention=self.retire() if retire else [],
            postconditions=pending.checked,
            touched=pending.touched,
            framed=pending.framed,
            diffed=pending.diffed,
            assumed=pending.assumed,
            quarantine=[_quarantine.report(t, m) for t, m in moved.items()],
        )

    def _unlike(
        self, t: str, new: pa.Table, held: _Rows, applying: pa.Table | None = None
    ) -> pa.Table:
        """`_diff` for an audit: a row that the source had forgotten when the job
        started, and that the quarantine table had (`beyond`), is no difference."""
        diff = self._diff(t, new, held, applying)
        beyond, seed = held.beyond, held.seed
        if not beyond or seed is None or not has_negative(diff):
            return diff
        gone = negative(diff)
        forgot = seed.weighted(list(beyond), list(beyond.values()))
        known = self.store.weights_in(to_schema(forgot, gone.schema), rows_of(gone))
        known = _call("min_element_wise", known, _call("negate", gone.column(WEIGHT)))
        return self.store.consolidated(diff, _quarantine._moved(gone, known))

    def _diff(
        self, t: str, new: pa.Table, held: _Rows, applying: pa.Table | None = None
    ) -> pa.Table:
        """The change turning the rows `held` of source `t` (with `applying`, a change,
        added) into `new`, as a weighted table. A sealed source's rows are in the
        store: the store's merge adds `new` to their negation on the engine, and
        only the change comes back (#1329, C3 and C4); one held as files, or set
        aside by a quarantine, is read as Arrow, and so is one that gained a column."""
        if t not in self.inputs or held.kept is not self.con.get(t):
            current = held.every()
            if applying is not None:
                current = _apply_change(current, applying, t, self.store)
            return snapshot_diff(current, new, self.store)
        state, merge = self.inputs[t]
        store = self.store
        if applying is not None:
            state = merge(
                state, store.kept(to_schema(self._pruned(t, applying), merge.schema)), keep=True
            )
        q = self.quarantined.get(t)
        aside = q is not None and bool(q.entries)
        diff = merge(
            store.kept(
                to_schema(
                    weighted(
                        self._pruned(t, _in_order(arrow_of(new), self.con.schema(t).names)), 1
                    ),
                    merge.schema,
                )
            ),
            store.negated(state),
            keep=aside,
        )
        if q is not None and aside:
            aside_rows = self._pruned(t, negated(q.weighted()))
            diff = merge(diff, store.kept(to_schema(aside_rows, merge.schema)))
        return diff if t not in self.kept else self._masked(t, arrow_of(diff))

    def _masked(self, t: str, rows: pa.Table) -> pa.Table:
        """The weighted `rows` of source `t` as its views read them: every column of the table,
        those that its store doesn't keep NULL, as they are in the rows from the store
        (`_expanded`, `Rel.pruneRead`). So a rule reads one masked table, whether it reads the
        copy or the batch (`Rel.allowedI_mask`)."""
        if (kept := self.kept.get(t)) is None:
            return rows
        schema = self.con.schema(t)
        cols = [
            rows.column(f.name) if f.name in kept else pa.nulls(len(rows), f.type) for f in schema
        ]
        return pa.table([*cols, rows.column(WEIGHT)], names=[*schema.names, WEIGHT])

    def _split_batch(
        self, t: str, ch: pa.Table, version: int, q: Quarantined | None, held: _Rows
    ) -> _quarantine.Moves:
        """Split the source-level change `ch` of `t` into the base table's
        change and the rows set aside (`sverify._quarantine`). A row that
        breaks a condition whose policy raises raises `PreconditionError`;
        one that holds the batch, `Held`."""
        row_conds, keys = self._rules(t)
        current = _as_arrow(held.kept)
        q = q or Quarantined(current.schema)
        moves = _quarantine.split_batch(
            self.con,
            current,
            q,
            to_schema(ch, weighted(current, 1).schema),
            row_conds,
            keys,
            version,
            store=self.store,
            check=self._row_check(t),
            stored=self.stored_keys.get(t),
        )
        self._judge(t, moves.set_aside)
        if t in self.ahead and held.seed is not None:
            for k, e in moves.quarantined.entries.items():
                if (old := held.seed.entries.get(k)) is not None:
                    e = replace(e, version=min(old.version, version), at=old.at)
                    moves.quarantined.entries[k] = e
        return moves

    def _reading(self, tables: set[str]) -> list[IncrementalView]:
        """The views that read any of `tables`, directly or through other
        views, or name one in a checked condition, in pipeline order."""
        out: list[IncrementalView] = []
        seen = set(tables)
        for v in self._views:
            if seen & {*v.tables, *v._refers}:
                out.append(v)
                seen.add(v.name)
        return out

    def _backup(self) -> tuple:
        """What a refresh may change: tables, views, inputs, versions,
        digests and the quarantine. A state the refresh updates in place is copied, so
        a failed replan takes back the rows a commit added (#3749)."""
        tables = {t: self.con.get(t) for t in [*self.sources, *self.views]}
        views = {}
        for v in self._views:
            saved = dict(v.__dict__)
            saved["_log"] = list(v._log)
            if v.store.in_place(v.state):
                # A refresh updates the state in place: keep a copy.
                saved["state"] = v.store.copy(v.state)
                tables[v.name] = v.store.expanded(saved["state"])
            views[v.name] = saved
        inputs = dict(self.inputs)
        for t, (state, merge) in inputs.items():
            if self.store.in_place(state):
                inputs[t] = (self.store.copy(state), merge)
                tables[t] = self._expanded(t, inputs[t][0])
        return (
            tables,
            views,
            dict(self.versions),
            dict(self.latest),
            inputs,
            dict(self.table_ids),
            dict(self.kept),
            dict(self.quarantined),
            dict(self.digested),
            (dict(self.seed), dict(self.beyond), dict(self.waiting)),
        )

    def _restore(self, backup: tuple) -> None:
        tables, views, versions, latest, inputs, ids, kept, quarantined, digested, asides = backup
        _put_back(self.con, tables)
        for v in self._views:
            state = views[v.name]
            v.__dict__.clear()
            v.__dict__.update(state)
        self.versions, self.latest, self.inputs = versions, latest, inputs
        self.table_ids = ids
        self.kept, self.quarantined, self.digested = kept, quarantined, digested
        self.seed, self.beyond, self.waiting = asides

    def _audit_rules(
        self,
        new_tables: Mapping[str, pa.Table | Native],
        facts: Mapping[str, Sequence[Fact]],
    ) -> None:
        """Check each source's row conditions and row caps on every row it has after the batch,
        also those that the table's metadata proved (ruling 380), then or at an earlier refresh
        that wasn't audited (#5916). `facts` are those of the new snapshots."""
        for t, conds in self.requires.items():
            if checked := [c for c in conds if not isinstance(c, Unique | ArrivesWithin)]:
                known = facts[t] if t in facts else table_facts(self.con.table(t))
                with audited(True):
                    self._discharge(t, new_tables.get(t), checked, known, f"row(s) of {t}")

    def _audit(self, pending: _Commit) -> None:
        """Compare every view's new state with its recomputation on the new
        tables, before the commit."""
        for v in self._views:
            if v._differs(pending.states.get(v.name, v.state), pending.new_tables):
                if v._took is not None:
                    raise AuditError(
                        f"view {v.name} differs from its recomputation; nothing was applied. It "
                        f"goes on from rows that another job stored at {v._took}, and two jobs "
                        "may round a sum of doubles in different ways. A restart on a new sink "
                        "computes every row again; if the node adds no doubles up, the change "
                        f"feed or sverify is wrong: {_REPORT}"
                    )
                raise AuditError(
                    f"view {v.name} differs from its recomputation; nothing was applied. "
                    f"{_kept_by(v, pending)} The changes read now match their sources, so an "
                    "earlier refresh without an audit read a wrong change feed, or sverify is "
                    f"wrong. Check the sources' feeds, and if they are right, {_REPORT}"
                )

    def _check_changed(self, changes: Mapping[str, object]) -> None:
        """Raise unless every table in `changes` is a source, or a base table that a view
        reads or a condition of one names. A node's sources are all it takes, also one that
        its query doesn't read (#6105)."""
        bad = set(changes) & set(self.views)
        if bad:
            raise ValueError(f"views change only through their inputs: {sorted(bad)}")
        read = {*self.sources, *(t for v in self._views for t in (*v.tables, *v._refers))}
        unknown = set(changes) - read
        if unknown:
            raise ValueError(f"no view reads {sorted(unknown)}")

    def _apply(
        self,
        changes: Mapping[str, pa.Table],
        *,
        facts: Mapping[str, Sequence[Fact]] | None = None,
        recompute: set[str] | None = None,
        versions: Mapping[str, int] | None = None,
    ) -> list[Discharged]:
        pending = self._prepare(changes, facts=facts, recompute=recompute, versions=versions)
        self._commit(pending)
        return pending.found

    def _prepare(
        self,
        changes: Mapping[str, pa.Table],
        *,
        facts: Mapping[str, Sequence[Fact]] | None = None,
        recompute: set[str] | None = None,
        versions: Mapping[str, int] | None = None,
        whole: Mapping[str, pa.Table | Native] | None = None,
        audit: bool = False,
        summed: Collection[str] = (),
        gone: Mapping[str, _Since] | None = None,
        moved: Mapping[str, _quarantine.Moves] | None = None,
        others: Set[str] = frozenset(),
        compared: Collection[str] = (),
    ) -> _Commit:
        """Compute the new state of every table and view after `changes`
        (weighted tables), without replacing anything. Views reading a table
        in `recompute` (directly or through other views) are recomputed and
        diffed; `versions` are recorded with the commit. A table in `whole`
        (its source's snapshot at the new version) becomes that table; the
        caller checked that the change's deletes exist. A change of a table
        in `summed` is consolidated already, and is not added up again. Of a table
        in `gone` the old rows can't be read, and every new one is an insert; its value is
        what the source says of the change. `moved` has what a quarantine did to
        the change of a table. One in `others` is another table than it was, so its
        largest times are those of its rows. For one in `compared`, the caller checked the
        rows that its change comes from (`_refuse_rows`): the change has NULL in the columns
        that no view reads. A view with
        open ties over a table of `changes` is computed as a whole, also where no
        row changed: a compaction, or the store's own merge, gives the rows
        another order (ruling 559).

        A view whose state DuckDB holds is updated in place at the commit,
        at the cost of its change (`Store.apply`), unless its new
        contents are read before then: by a view recomputed on the new
        tables, or by the `audit`. Then its new state is a full merge."""
        if self.torn:
            raise RuntimeError("an earlier step stopped part-way: build the pipeline again")
        fresh = True
        for v in self._views:
            if v.context is not None:
                # One instant for every view of this run (D80).
                self._bind_context(v, fresh=fresh)
                fresh = False
        self._check_changed(changes)
        # New base tables first: this also checks that every delete exists.
        new_tables: dict[str, pa.Table | Native] = {}
        for t, ch in changes.items():
            given = (whole or {}).get(t)
            if given is None and t not in self.inputs:
                given = _apply_change(_as_arrow(self.con.get(t)), ch, t, self.store)
            if given is not None:
                new_tables[t] = given
        store = self.store
        deltas: dict[str, pa.Table] = {
            # Two rows that differ in a column no view reads are one row once it is masked.
            t: ch if t in summed and t not in self.kept else store.consolidated(self._masked(t, ch))
            for t, ch in changes.items()
        }
        stale = set(recompute or ())
        checked: list[Discharged] = []
        states: dict[str, State] = {}
        in_place: dict[str, pa.Table] = {}
        before: dict[str, pa.Table] = {}
        # The tables whose new contents a recomputed view reads.
        rerun = set(stale)
        read_new: set[str] = set()
        touched: dict[str, int] = {}
        framed: dict[str, int] = {}
        diffed: dict[str, str] = {}
        groups: dict[str, State] = {}
        shifted, retied = set(changes), set()
        for v in self._views:
            if shifted & set(v.tables):
                shifted.add(v.name)
                if v.ties_open:
                    retied.add(v.name)
            if v.recomputed or v.name in retied or rerun & set(v.tables):
                rerun.add(v.name)
                read_new.update(v.tables)
            elif v.touched is not None or (v.linear is not None and v.linear.regroup):
                # It recomputes the touched groups on the new inputs.
                read_new.update(v.tables)
            if v.margins or (v.assumed and shifted & set(v.tables)):
                # Its margins or assumed preconditions are checked on the new inputs.
                read_new.update(v.tables)
        # A sealed source: the store adds the change to its rows, and a delete
        # that finds no row leaves a negative weight. DuckDB's state changes
        # in place, at the cost of the change, unless a view or a check reads
        # the new rows.
        new_inputs: dict[str, tuple[State, Merger]] = {}
        input_updates: dict[str, tuple[State, pa.Table, pa.Table, pa.Table]] = {}
        for t, ch in changes.items():
            if t in new_tables:
                continue
            state, merge = self.inputs[t]
            store = self.store
            rows = to_schema(self._pruned(t, ch), merge.schema)
            if (
                store.in_place(state)
                and not audit
                and t not in read_new
                and not any(isinstance(c, TableCondition) for c in self.requires.get(t, []))
            ):
                old = store.matching(state, rows)
                merged = arrow_of(merge(old, rows))
                _refuse_missing(store, merged, f"cannot delete rows from {t}")
                input_updates[t] = (state, rows, merged, old)
                # Not the connection's: `con.rows` may hold a copy there (#5699, G11).
                new_tables[t] = self._expanded(t, state)
                continue
            if isinstance(state, Native) and _deletes(rows):
                new = _delete(store, state, merge, rows, f"cannot delete rows from {t}")
                new_inputs[t] = (new, merge)
                new_tables[t] = self._expanded(t, new)
                continue
            new = merge(state, store.kept(rows), keep=True)
            _refuse_missing(store, new, f"cannot delete rows from {t}")
            new_inputs[t] = (new, merge)
            new_tables[t] = self._expanded(t, new)
        judged = {t: ch for t, ch in changes.items() if t not in others}
        arrived, latest, expired = self._arrivals(judged, moved, gone)
        for t in others & changes.keys():
            with self._bound(t, t, _as_arrow(new_tables[t])) as table:
                first, marks = self._first_watermarks(t, table)
            arrived += first
            latest |= marks
        found = arrived + self._check_batch(changes, new_tables, facts or {}, compared)
        assumed: dict[str, str] = {}
        # Views read the *old* tables (and their inputs' changes), so nothing
        # is replaced until every view has its change.
        forced = set(stale)
        for v in self._views:
            if v.assumed and shifted & set(v.tables):
                # On the new rows of the views it reads too, which come before it (#5869).
                v._check_assumed(new_tables)
                assumed[v.name] = _assumed_text(v.assumed)
            if (
                v.context is None
                and v.name not in retied
                and not any(t in forced or (t in deltas and deltas[t].num_rows) for t in v.tables)
            ):
                continue
            v._check_margins(new_tables)
            v._refuse_gone(deltas, stale)
            rerun = v.recomputed or v.name in retied or any(t in stale for t in v.tables)
            if rerun:
                stale.add(v.name)
                diffed[v.name] = v.cause or "it reads a view that is recomputed"
                v._refuse_recomputed()
                result, g = v._recomputed(new_tables)
                if v._build_only:
                    # A recompute checked what only a build checks too
                    # (ruling 489 D9).
                    both = (assumed.get(v.name), _assumed_text(v._build_only))
                    assumed[v.name] = ", ".join(x for x in both if x)
                delta = v._diff(result)
                if g is not None:
                    # A recompute reads every group, final ones too: keep
                    # what `_diff` keeps, as `retire` trims only when the
                    # watermark moves (#4424).
                    spec = v.retention
                    cutoff = None if spec is None else spec.cutoff(v._final_latest())
                    if cutoff is not None:
                        g = v._trimmed(g, cutoff)
                    groups[v.name] = g
            elif v.linear is not None:
                delta, g = v._linear_change(deltas, new_tables)
                if g is not None:
                    groups[v.name] = g
            elif v.semi is not None:
                v._refuse_lost_joined(deltas)
                delta, g = v._semi_change(deltas)
                if g is not None:
                    groups[v.name] = g
            elif v.touched is not None:
                delta, n, how = v._touched_change(deltas, new_tables)
                if how == "diff":
                    diffed[v.name] = v.cause or "its touched groups fall back to a diff"
                else:
                    (framed if how == "frames" else touched)[v.name] = n
            else:
                v._refuse_lost_joined(deltas)
                delta = v._delta(deltas)
                if v.by_row and (unlike := v._unlike()) is not None:
                    v._refuse_rows(v.store.matching(unlike, delta))
            v._refuse_final(delta)
            deltas[v.name] = delta
            capped = any(map(_on_every_row, v.checked))
            updated = (
                v.store.in_place(v.state) and not audit and v.name not in read_new and not capped
            )
            if updated:
                # Only the state rows the change touches, merged with it.
                before[v.name] = v.store.matching(v.state, delta)
                merged = v._merge(before[v.name], delta)
            else:
                merged = v._merge(v.state, delta, keep=v.store.keep)
            if v.store.has_negative(merged):
                raise ValueError(f"changes delete rows that are not in the inputs of {v.name}")
            if updated:
                # The view's rows were published before the update, so the
                # rows it inserts get the read's check of values here (D32,
                # #4131), before anything is applied.
                check_values(rows_of(positive(delta)))
                checked += v._check_change(delta, None)
                in_place[v.name] = arrow_of(merged)
                continue
            new_tables[v.name] = v.store.expanded(merged)
            checked += v._check_change(delta, new_tables[v.name])
            states[v.name] = merged
        for v in self._views:
            checked += v._check_near(deltas, new_tables, gone or ())
        changed = {name: deltas[name] for name in [*states, *in_place]}
        return _Commit(
            changes,
            new_tables,
            dict(versions or {}),
            states,
            found,
            in_place,
            changed,
            inputs=new_inputs,
            input_updates=input_updates,
            before=before,
            latest=latest,
            checked=checked,
            touched=touched,
            framed=framed,
            diffed=diffed,
            assumed=assumed,
            groups=groups,
            expired=dict(expired),
        )

    def _commit(self, pending: _Commit) -> None:
        """Replace the tables, views and versions with their new state, all
        or nothing.

        The Python side changes first, with the old values kept (references,
        no copies); DuckDB's in-place update of the resident states runs
        last, in its own transaction. An exception anywhere restores the
        old values, and puts the state rows the change touched back
        (`_Commit.before`), so a retry in the same process applies the
        batch once (#515); one that stops this too leaves the pipeline
        `torn`."""
        views = self.views
        touched = [*pending.changes, *pending.in_place, *pending.states]
        tables = {t: self.con.get(t) for t in touched}
        versions, latest = dict(self.versions), dict(self.latest)
        ids, inputs, digested = dict(self.table_ids), dict(self.inputs), dict(self.digested)
        aside, ahead = dict(self.quarantined), dict(self.ahead)
        asides = dict(self.seed), dict(self.beyond), dict(self.waiting)
        names = {*pending.in_place, *pending.states, *pending.deltas, *pending.groups}
        anew = {v.name for t in pending.others for v in self._retiring(t)}
        retired = "expired_rows", "retired_through", "retired_rows", "committed_latest"
        parts = "state", "serial", "_log", "groups", *retired
        saved = {
            n: {part: getattr(views[n], part) for part in parts}
            for n in {*names, *pending.expired, *anew}
        }
        undo: list[tuple[State, pa.Table, pa.Table]] = []
        stores: list[_plugins.Store] = []
        # Read before the store commits: a source's digest is its own code,
        # and one that raises after the commit would leave the change applied.
        digests = {t: getattr(self.sources[t], "digest", None) for t in pending.versions}

        def back() -> None:
            if undo:
                # Committed or not, the rows the change touches go back to
                # the ones `_prepare` read.
                stores[0].apply(undo)
            _put_back(self.con, tables)
            self.versions, self.latest, self.inputs = versions, latest, inputs
            self.table_ids, self.digested, self.quarantined = ids, digested, aside
            self.ahead = ahead
            self.seed, self.beyond, self.waiting = asides
            for n, was in saved.items():
                vars(views[n]).update(was)

        with _Changing(self, back):
            for t in pending.changes:
                put_table(self.con, t, pending.new_tables[t])
            for t, rows in pending.grown.items():
                self.inputs.pop(t, None)  # sealed again, with the new column
                if rows.seed is not None:
                    self.seed[t] = rows.seed
                if rows.beyond is not None:
                    self.beyond[t] = rows.beyond
                if rows.waiting is not None:
                    self.waiting[t] = rows.waiting
            self.inputs.update(pending.inputs)
            self.versions.update(pending.versions)
            self.table_ids.update(
                {t: i for t, i in self._read_ids.items() if t in pending.versions}
            )
            self.latest.update(pending.latest)
            self.quarantined.update(pending.quarantined)
            self.ahead = {t: v for t, v in self.ahead.items() if t not in pending.versions}
            for name, n in pending.expired.items():
                known = views[name].expired_rows
                views[name].expired_rows = None if known is None or n is None else known + n
            for name in anew:
                # The state has every bucket of the new table again.
                v = views[name]
                v.expired_rows, v.retired_through, v.retired_rows = 0, None, 0
                v.committed_latest = None
            for name, state in pending.states.items():
                views[name].state = state
                put_table(self.con, name, pending.new_tables[name])
            for name, delta in pending.deltas.items():
                views[name]._record(delta)
            for name, g in pending.groups.items():
                views[name].groups = g
            if pending.in_place or pending.input_updates:
                # The published rows are a DuckDB view of the state table,
                # so they show the update once it commits.
                for name in pending.in_place:
                    views[name]._publish()
                # One transaction: every state changes, or none does.
                updates = [
                    (self.inputs[t][0], r, m) for t, (_, r, m, _) in pending.input_updates.items()
                ]
                before = [
                    (self.inputs[t][0], r, o) for t, (_, r, _, o) in pending.input_updates.items()
                ]
                for name, merged in pending.in_place.items():
                    state = views[name].state
                    assert views[name].store.in_place(state)
                    updates.append((state, pending.deltas[name], merged))
                    before.append((state, pending.deltas[name], pending.before[name]))
                # Every state in place is one its store changes so: an in-place
                # view's store applies them all, also where the pipeline's
                # first view runs on another engine (#4321).
                stores += [views[n].store for n in pending.in_place]
                stores += [self.store] * bool(pending.input_updates)
                if any(type(s) is not type(stores[0]) for s in stores):
                    raise RuntimeError(f"one commit updates states of two stores: {stores}")
                undo += before
                stores[0].apply(updates)
            for t, d in digests.items():
                self._pin_digest(t, d)


def _reads(view: IncrementalView, t: str, names: Sequence[str]) -> list[str]:
    """The columns of table `t` (named `names`) the view reads: its plan, and each check
    that a refresh or a build runs on the view's inputs (`_checks`). A check over a column
    that the store left out would see NULL and pass (#6969)."""
    own = _plan_reads(view.plan, t)
    found = list(names) if own is None else own
    found += [c for plan in _checks(view) for c in _plan_reads(plan, t) or ()]
    return list(dict.fromkeys(found))


def _checks(view: IncrementalView) -> list[str]:
    """The plans of the view's checks of its assumed preconditions (`_check_assumed`) and of
    its margins (`_check_margins`), reading each table under its name here."""
    plans = [
        (a.report._assumed_check[0], a.renamed)
        for a in (*view.assumed, *view._build_only)
        if a.report._assumed_check
    ]
    plans += [(c["plan"], renamed) for r, renamed in view.margins for c in r._margin_checks]
    return [json.dumps(_renamed(plan, renamed)) for plan, renamed in plans]


def _plan_reads(plan: str, t: str) -> list[str] | None:
    """The columns of table `t` that `plan` reads, by the checker
    (`substrait-check --reads`, `Rel.colsOf`); for a plan with a limit, a window, a
    left join or an `UNNEST` (`Rel.prunable`), those its reads of `t` name, which leave
    out a struct that the query doesn't mention (#6568). None where it doesn't read `t`."""
    # The checker's indices are positions in the plan's reads of `t` (ruling
    # 483, B2). The writer may leave out a column no plan mentions (a struct,
    # an opaque type), so the plan's reads name them; where reads name them
    # differently, a position names no column.
    if not (reads := _read_names(plan, t)):
        return None
    if all(r == reads[0] for r in reads):
        code, out, _ = run_checker(("--reads",), plan)
        cols = json.loads(out).get(t) if code == 0 else "all"
        if isinstance(cols, list):
            return [reads[0][i] for i in cols]
    return list(dict.fromkeys(c for r in reads for c in r))


def _read_names(plan: str, t: str) -> list[list[str]]:
    """The top-level column names of each read of table `t` in `plan`. A
    read's `baseSchema.names` lists a struct's fields after it, depth first."""
    return [
        column_names(o.get("baseSchema") or {})
        for o in objects(json.loads(plan))
        if (o.get("namedTable") or {}).get("names") == [t]
    ]


def _consumed(source: object, reader: object, version: int) -> None:
    """Tell `source` that `reader` has committed `version`, so its change log
    can drop what every reader has read (`ChangeLog.consumed`), where the
    source keeps one."""
    consumed = getattr(source, "consumed", None)
    if consumed is not None:
        consumed(reader, version)


@dataclass
class _Rows:
    """What a pipeline holds of a source: its rows, those set aside, and what the quarantine
    table said of them (`Pipeline.seed`, `beyond` and `waiting`)."""

    kept: pa.Table | Native
    quarantined: Quarantined | None
    seed: Quarantined | None
    beyond: dict[str, int] | None
    waiting: dict[str, int] | None

    def every(self) -> pa.Table:
        """The source's rows: those kept, and those set aside."""
        rows, q = _as_arrow(self.kept), self.quarantined
        if q is None or not q.entries:
            return rows
        return concat([rows, to_schema(expanded(q.weighted()), rows.schema)])

    def grown(self, schema: pa.Schema) -> _Rows:
        """The same in `schema`, which has columns more: NULL in each row (ruling 666)."""
        rows, seed = _as_arrow(self.kept), self.seed
        cols = [
            rows.column(f.name) if f.name in rows.schema.names else pa.nulls(len(rows), f.type)
            for f in schema
        ]
        renamed: dict[str, str] = {}
        if seed is not None:
            was, seed = seed, seed.fitted(schema)
            if len(seed.entries) == len(was.entries):
                renamed = dict(zip(was.entries, seed.entries, strict=True))
        return _Rows(
            pa.table(cols, schema=schema),
            None if self.quarantined is None else self.quarantined.fitted(schema),
            seed,
            None if self.beyond is None else {renamed[k]: n for k, n in self.beyond.items()},
            None if self.waiting is None else {renamed[k]: n for k, n in self.waiting.items()},
        )


@dataclass
class _Commit:
    """A pipeline's state after a batch, computed but not yet in place."""

    changes: Mapping[str, pa.Table]
    new_tables: dict[str, pa.Table | Native]
    versions: dict[str, int]
    states: dict[str, State]
    """The new contents of each view that changed, as weighted tables."""
    found: list[Discharged]
    in_place: dict[str, pa.Table] = field(default_factory=dict)
    """Views whose state DuckDB updates in place: the state rows the change
    touches, merged with it."""
    deltas: dict[str, pa.Table] = field(default_factory=dict)
    """Each changed view's change, as a weighted table."""
    before: dict[str, pa.Table] = field(default_factory=dict)
    """For each view in `in_place`, the state rows the change touches, as
    they are before the commit: what a failed commit puts back."""
    latest: dict[tuple[str, str], object] = field(default_factory=dict)
    """The largest time seen after the batch, per `arrives_within`."""
    expired: dict[str, int | None] = field(default_factory=dict)
    """By view, the rows that expired from its final buckets with the batch;
    None where how many is lost."""
    others: Set[str] = frozenset()
    """The sources that are another table than they were before the batch."""
    quarantined: dict[str, Quarantined] = field(default_factory=dict)
    """The rows of each source set aside after the batch, where it changed them."""
    grown: dict[str, _Rows] = field(default_factory=dict)
    """Each source that sets rows aside and gained columns with the batch, with what the
    pipeline held of it, in the new schema."""
    checked: list[Discharged] = field(default_factory=list)
    """The views' runtime-checked postconditions, checked on the batch."""
    touched: dict[str, int] = field(default_factory=dict)
    """The groups each view maintained by touched groups recomputed."""
    framed: dict[str, int] = field(default_factory=dict)
    """The output rows each framed window view recomputed (tested only)."""
    diffed: dict[str, str] = field(default_factory=dict)
    """The views recomputed and diffed, each with why."""
    assumed: dict[str, str] = field(default_factory=dict)
    """The views whose assumed preconditions were checked on every input row."""
    groups: dict[str, State] = field(default_factory=dict)
    """The new state per group of each view kept from one (`sverify._linear`)."""
    inputs: dict[str, tuple[Any, Any]] = field(default_factory=dict)
    """The new rows of each sealed source, in the store (`Pipeline.seal`)."""
    input_updates: dict[str, tuple[Any, pa.Table, pa.Table, pa.Table]] = field(default_factory=dict)
    """Each sealed source DuckDB updates in place: its state, the change, the
    state rows the change touches merged with it, and those rows as they are
    before the commit."""


def _in_place(src: object) -> str | None:
    """How source `src` vouches for its deletes, where the pipeline reads its
    table in place and keeps no copy (rulings 328, 333): `StaticSource` and
    every `sverify.io.Source`, which hold their table and check a change
    against it. None for the rest, which keep a store copy (S4)."""
    return getattr(src, "_vouches", None)


def _deletes(rows: pa.Table) -> bool:
    """Whether a weighted change deletes a row: a negative weight."""
    low = _call("min", rows.column(WEIGHT)).as_py() if rows.num_rows else None
    return low is not None and low < 0


def _delete(store: _plugins.Store, state: State, merge: Merger, rows: pa.Table, what: str) -> State:
    """`state` with the weighted change `rows`, which deletes, added in. The
    state's rows equal to the change's, found by a filter that streams on the
    engine, are added to it in the driver, so the driver holds the change's
    rows, never the whole state added up to look for a negative weight
    (#4125). Raise `ValueError`, as `_refuse_missing`, if a delete finds no
    row. A state of parts then keeps the change as a part of its own, checked
    (ruling 459): nothing is written but the change. Another state takes the
    rows left of the matched ones in place of them."""
    from sverify._parts import PartsState

    merged = arrow_of(merge(store.matching(state, rows), rows))
    _refuse_missing(store, merged, what)
    if isinstance(state, PartsState) and isinstance(tomb := store.kept(rows), PartsState):
        for part in tomb.parts:
            part.checked = True
        return merge(state, tomb, keep=True)
    cols = [c for c in merge.schema.names if c != WEIGHT]
    left = merged.filter(_call("greater", merged.column(WEIGHT), 0))
    rest = store.without_keys(state, cols, rows.select(cols))
    return merge(rest, store.kept(left), keep=True)


def _refuse_missing(store: _plugins.Store, merged: State, what: str) -> None:
    """Raise `ValueError` if a delete found no row: `merged` has a negative
    weight, and the message names the first such row."""
    if not store.has_negative(merged):
        return
    rows = arrow_of(merged)
    missing = rows.filter(_call("less", rows.column(WEIGHT), 0)).slice(0, 1).to_pylist()
    raise ValueError(f"{what}: no such row {missing[0] if missing else ''}")


def _kept_by(view: IncrementalView, pending: _Commit) -> str:
    """How the refresh maintained `view`, as an audit's error says it."""
    name = view.name
    if name not in pending.deltas:
        return f"This refresh didn't change it; its batches go by {view.strategy}."
    if (cause := pending.diffed.get(name)) is not None:
        return f"This refresh computed it again in full and stored the difference ({cause})."
    if name in pending.framed or name in pending.touched:
        rows = (
            "window rows near the change" if name in pending.framed else "groups the batch touches"
        )
        return f"This refresh computed the {rows} again."
    if view.strategy == "state per group":
        return "This refresh updated its state per group."
    return "This refresh ran its delta rules on the changes."


def _files_gone(table: object) -> bool:
    """Whether `table` is read from files of its source that were removed since."""
    return isinstance(table, Scan) and not table.readable()


def _audit_source(t: str, src: object, difference: pa.Table, start: int, end: int) -> None:
    """Raise unless `difference` (the change from the state after the change to
    the source's snapshot at `end`) is empty. A `Source` subclass is named with
    the assumption it states; a table format's feed points to sverify's tracker."""
    if not difference.num_rows:
        return
    at = f"{t}@v{start}" if start == end else f"{t}@v{start}→v{end}"
    if hasattr(src, "reread"):  # a `Source`: its batches are its author's
        assumes = getattr(src, "assumes", None)
        broke = f", so its assumption broke: {assumes}" if assumes else ""
        raise AuditError(
            f"{at}: the batches of source {t!r} do not match its table read again in "
            f"full{broke}; nothing was applied. Fix the source's batches, or the "
            f"assumption it states.{put_back([src])}"
        )
    if start == end:
        raise AuditError(
            f"{at} differs from the table read again in full: its batches missed "
            f"rows; nothing was applied. Check the source's batches, or {_REPORT}"
        )
    raise AuditError(
        f"{at}: the change feed does not turn the state into snapshot v{end}; "
        f"nothing was applied. Check the source's change feed, or {_REPORT}"
    )


def _conform_batch(batch: SourceBatch, schema: pa.Schema) -> SourceBatch:
    """A batch read in the new schema, in the old `schema` (`_conform`); facts
    about columns the old schema lacks are left out."""
    new = batch.schema or schema
    changes = batch.changes
    if changes is not None:
        changes = Changes(
            inserts=_conform(_as_table(changes.inserts, new), schema),
            deletes=_conform(_as_table(changes.deletes, new), schema),
        )
    return replace(
        batch,
        changes=changes,
        snapshot=None if batch.snapshot is None else _conform(batch.snapshot, schema),
        facts=_facts_within(batch.facts, schema.names),
        snapshot_facts=_facts_within(batch.snapshot_facts, schema.names),
        schema=schema,
    )


def first_line(e: BaseException) -> str:
    text = str(e).strip().splitlines()
    return f"{type(e).__name__}: {text[0] if text else ''}"


def _as_arrow(table: pa.Table | Native) -> pa.Table:
    return arrow_of(table)


def _apply_change(
    current: pa.Table, change: pa.Table, t: str, store: _plugins.Store | None = None
) -> pa.Table:
    """`current` with the rows of `change` (a weighted table) deleted (one
    occurrence each) and inserted, grouped by `store` or else the default
    engine's (`default_store`). Raises `ValueError`, naming a row, if a
    delete is not in `current`, even where the change also inserts it."""
    deletes = negative(change)
    inserts = positive(change)
    if not deletes.num_rows:
        return concat([current, expanded(inserts)])
    # Only the rows equal to a deleted row change, at the cost of the change.
    store = default_store(store)
    hit, rest = store.split_matching(current, deletes)
    kept = store.consolidated(weighted(hit, 1), deletes)
    missing = negative(kept)
    if missing.num_rows:
        (row,) = arrow_rows(rows_of(missing.slice(0, 1)))
        raise ValueError(f"cannot delete {row!r} from {t}: no such row")
    return concat([rest, expanded(store.consolidated(kept, inserts))])
