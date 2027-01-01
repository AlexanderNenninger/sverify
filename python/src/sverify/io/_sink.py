"""Sinks: where `Node.write` stores a node. sverify decides what to write
and when (exactly once per state, with the contract); a sink only writes.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release. The
public names (`Sink`, `SinkChange`, `sink_from`) are re-exported by
`sverify.io`.
"""

from __future__ import annotations

import json
import uuid
import warnings
from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING, Any, ClassVar, Protocol

import pyarrow as pa
import pyarrow.parquet as pq

from sverify._cursor import cursor_json, same_cursor
from sverify._plugins import SQL_DIALECT
from sverify._retention import (
    READ_BACK,
    SinkKept,
    final_end,
    may_have_dropped,
    refuse_unread_final,
)
from sverify._scan import Native, Scan, leafwise, widens
from sverify._state import arrow_of
from sverify._to_schema import to_schema
from sverify._unsupported import SverifyWarning, UnsupportedError
from sverify._weighted import (
    ChangeLog,
    _call,
    after,
    expanded,
    negative,
    split,
    through,
    total,
    weighted,
)
from sverify.incremental import (
    ResumeRefused,
    Snapshot,
    SourceBatch,
    Stored,
    VersionedSource,
    _kind,
    content_digest,
    first_line,
    fitted,
    other_kind,
    remarked,
)
from sverify.io._common import (
    COMMIT_KEY,
    FIELDS_KEY,
    ConcurrentWriteError,
    Contract,
    FieldIds,
    SinkWrite,
    _TableSource,
    check_same_sources,
    check_same_state,
    other_tables,
    public_uri,
    rolled_back,
    sink_schema,
    view_contract_record,
)
from sverify.io._credentials import Credentials, declared
from sverify.io._secrets import Secret
from sverify.io._storage import Storage
from sverify.observation import PLAN_BOUND, Lenses

if TYPE_CHECKING:
    import ibis.expr.datatypes as dt

    from sverify import _quarantine
    from sverify.incremental import IncrementalView

KEEP = 64
"""Writes the in-memory table of a sink keeps for the nodes reading it."""

ROWS_CHANGED = "another writer changed the table's rows"


class _SinkWriter(Protocol):
    """An engine's writer of a sink's Parquet files for a change, from tables
    it holds (`Store.sink_writer`, #173): DuckDB's (`sverify_duckdb.sink`) is
    the one, a recorded debt (#4113). A replace is `Store.write_files`.
    `rows`, `change` and `delta` are tables the engine holds (`Native`), `sql`
    a query of its SQL over them; a change is weighted (`sverify._weighted`).
    Internal, outside `PLUGIN_API`."""

    def copy(
        self, sql: str, path: str, schema: pa.Schema, field_ids: dict[str, int] | None = None
    ) -> int: ...
    def rewrite(
        self, path: str, gone: pa.Table, new: str, field_ids: dict[str, int] | None = None
    ) -> int: ...
    def inserts_sql(self, change: Any, schema: pa.Schema) -> str: ...
    def counts(self, change: Any) -> tuple[int, int]: ...
    def positions(self, scan: Scan, change: Any) -> pa.Table | None: ...
    def deletes_by_file(self, scan: Scan | None, change: Any) -> dict[str, list[int]] | None: ...
    def breaking(self, sql: str, conditions: dict[str, str]) -> dict[str, int] | None: ...
    def breaking_rows(
        self, rows: pa.Table, conditions: dict[str, str]
    ) -> dict[str, int] | None: ...


def breaking_rows(
    rows: pa.Table, conditions: dict[str, str], store: Any = None
) -> dict[str, int] | None:
    """How many of the Arrow `rows` break each of `conditions` (`_SinkWriter`),
    by the writer of `store`, the store of the view the sink writes, or else
    of the default engine's store (ruling 403, E-2, as ruling 514 amends
    it). None where there is none, or it cannot evaluate a condition."""
    from sverify._store import optional

    writer = optional(lambda s: s.sink_writer(), store)
    return None if writer is None else writer.breaking_rows(rows, conditions)


def row_checks(contract: Contract) -> dict[str, str]:
    """What a sink's table promises of every row it holds, by constraint
    name: the contract's CHECK constraints and its NOT NULL columns."""
    import sqlglot as sg

    out = dict(contract.checks)
    for col in contract.not_null:
        out[f"{col} NOT NULL"] = f"{sg.exp.column(col, quoted=True).sql(SQL_DIALECT)} IS NOT NULL"
    return out


def breaks_constraints(location: str, contract: Contract, broken: dict[str, int]) -> Exception:
    """The error for rows that break the constraints the sink would commit."""
    from sverify.report import PostconditionError

    checks = row_checks(contract)
    what = "; ".join(f"{n} row(s) break {checks[k]}" for k, n in broken.items())
    return PostconditionError(
        f"{location}: {what}, which the table would promise of every row; nothing "
        "was committed. The proof rests on what the sources say of their rows: "
        "check that each source's files meet its constraints and statistics"
    )


def _width(t: pa.DataType) -> int:
    """How many Parquet leaves a column of type `t` has."""
    if not pa.types.is_nested(t):
        return 1
    return sum(_width(t.field(i).type) for i in range(t.num_fields))


def file_leaves(meta: pq.FileMetaData) -> dict[str, range]:
    """The leaves of each top-level column of a file, by position. Their paths don't say it:
    `a.b` is a column of that name, or the field `b` of a struct `a`."""
    out, at = {}, 0
    for f in meta.schema.to_arrow_schema():
        out[f.name] = range(at, at := at + _width(f.type))
    return out


def _group_nulls(meta: pq.FileMetaData, group: int, leaf: int) -> int | None:
    """The NULLs that a file's footer counts in a leaf of a row group; None without a count."""
    stats = meta.row_group(group).column(leaf).statistics
    return stats.null_count if stats is not None and stats.has_null_count else None


def _file_nulls(
    path: str, meta: pq.FileMetaData, field: pa.Field, leaves: dict[str, range]
) -> int | None:
    """The NULLs of the top-level column `field` in the file `path`, whose footer `meta` has
    the `leaves`; None where the footer has no count for a column that isn't nested.

    A leaf of a nested column counts a NULL list, an empty one and a NULL element alike, so
    its count decides only where it is 0: then no value above it is NULL. The other row groups
    of the column are read, and its own NULLs are counted (#6592)."""
    at = leaves.get(field.name)
    if at is None:
        return None
    groups = range(meta.num_row_groups)
    if not pa.types.is_nested(field.type):
        counts = [_group_nulls(meta, g, at.start) for g in groups]
        return None if None in counts else sum(n for n in counts if n is not None)
    unsure = [g for g in groups if all(_group_nulls(meta, g, j) != 0 for j in at)]
    if not unsure:
        return 0
    with pq.ParquetFile(path, metadata=meta) as file:
        return sum(
            batch.column(batch.schema.get_field_index(field.name)).null_count
            for batch in file.iter_batches(row_groups=unsure, columns=[field.name])
        )


class SinkChange:
    """What a sink writes for one state of its node: the change since the
    state it wrote last, or the whole table.

    The tables are built when first used, so a sink that reads only
    `inserts` and `deletes` does not build `table`.

    Attributes:
        contract: What to record with the write (`Contract`): the node, the
            plan, the source versions and what the node proved about every
            row. `contract.epoch` grows with every state; a sink that stores
            it can tell the state it holds (`Sink.contract`).
        schema: The table's schema: the node's columns, NOT NULL where the
            node proves it, with the integer and float types that its report gives.
        replace: True if the sink's contents must be replaced by `table`:
            the first write, contents this process did not write, or
            contents another plan wrote. Then `inserts` is `table` and
            `deletes` is empty.
    """

    def __init__(
        self,
        *,
        view: IncrementalView,
        contract: Contract,
        schema: pa.Schema,
        change: pa.Table | None,
    ):
        self.contract, self._engine = contract, schema
        self.replace = change is None
        self._view, self._change = view, change
        self.schema = sink_types(None, schema, self._reported)

    @cached_property
    def table(self) -> pa.Table:
        """The node's whole state."""
        return fitted(expanded(arrow_of(self._view.state)), self.schema)

    @property
    def change(self) -> pa.Table:
        """The weighted change from the state written last to this one
        (`sverify._weighted`): the copies each row gains or loses, as the
        view's changes since then add up."""
        assert self._change is not None
        return self._change

    @cached_property
    def _reported(self) -> Mapping[str, dt.DataType]:
        """The types the node's report gives its columns; none without a report, or once
        a table it reads holds a number column at a type the reports don't cover: the
        reports are those of the schemas that the node was built over. An Iceberg table holds
        a SMALLINT or TINYINT as INTEGER, its smallest integer, so INTEGER covers them there
        (#6618); in another format it says that the column has been widened."""
        view = self._view
        if view._prov is None:
            return {}
        steps = [view._prov]
        for p in steps:
            steps += [u for u in p.upstream if all(u is not q for q in steps)]
            for name, schema in p.report.inputs.items():
                if not view.con.has(table := p.inputs.get(name, name)):
                    continue  # another step's result
                now = view.con.schema(table)
                least = getattr(view.pipeline.sources.get(table), "_least_integer", None)
                for c, t in schema.items():
                    want = _at_least(t.to_pyarrow(), least)
                    if not any(_number(x) for (x,) in _plain(want)):
                        continue
                    if c not in now.names or not widens(now.field(c).type, want):
                        return {}
        return view._prov.report.output

    @cached_property
    def _writer(self) -> _SinkWriter | None:
        """The sink writer of the view's engine (`Store.sink_writer`); None:
        write the Arrow tables."""
        return self._view.store.sink_writer()

    @cached_property
    def _native(self) -> tuple[Native, Native] | None:
        """The state and the change as tables the view's engine holds, where
        it writes the sink's files (`_writer`): the new state's rows, and the
        weighted change since the state written last (with `replace`, the
        whole state), computed by the view's merge plan on the engine. None
        otherwise, or where the state is an Arrow table: write the Arrow
        tables."""
        view = self._view
        state = view.state
        if self._writer is None or isinstance(state, pa.Table):
            return None
        rows = view.store.expanded(state)
        if self._change is None:
            return rows, state
        return rows, view.store.kept(self._change)

    def _write_files(self, directory: str, schema: pa.Schema | None = None) -> list[str] | None:
        """The state's rows as Parquet files the view's engine writes in
        `directory`, in `schema` (default: the table's) with the field ids
        its metadata gives (`Store.write_files`); None where the engine
        writes none, and the Arrow tables are written."""
        view = self._view
        return view.store.write_files(view.state, schema or self.schema, directory)

    def _checks_broken(self) -> dict[str, int]:
        """How many of the state's rows break each of the contract's CHECK
        constraints, by name, where any do: each guarantee's plan, run by
        the view's engine over the view's rows (`violations`, F219), so no
        row reaches the process (#3122, ruling 449)."""
        from sverify.io._common import condition_sql
        from sverify.report import violations

        view = self._view
        names = {sql: name for name, sql in self.contract.checks.items()}
        schema = view.table.schema()
        out: dict[str, int] = {}
        for c in view.guarantees:
            name = names.get(condition_sql(c, schema) or "")
            if name is not None and (n := violations(view.table, c, view.engine)):
                out[name] = n
        return out

    def _broken(self, rows: pa.Table) -> dict[str, int]:
        """How many of the Arrow `rows` to write break each constraint of the
        contract, by name, where any do. Where no engine reads one of them as
        SQL, each guarantee's plan runs over the state (`_checks_broken`,
        #5768)."""
        broken = breaking_rows(rows, row_checks(self.contract), self._view.store)
        if broken is not None:
            return broken
        nulls = {f"{c} NOT NULL": rows.column(c).null_count for c in self.contract.not_null}
        return self._checks_broken() | {name: n for name, n in nulls.items() if n}

    def _nulls_broken(self, files: dict[str, pq.FileMetaData], location: str) -> dict[str, int]:
        """How many NULLs each NOT NULL column of the contract has in the
        files that the engine wrote, whose footers `files` has by path, by
        constraint name, where any do.
        Raises `ValueError` where a footer records no NULL count of one."""
        out: dict[str, int] = {}
        for path, meta in files.items():
            leaves = file_leaves(meta)
            for col in self.contract.not_null:
                n = _file_nulls(path, meta, self.schema.field(col), leaves)
                if n is None:
                    raise ValueError(
                        f"{location}: the files the engine wrote record no NULL count of "
                        f"{col}, which the table holds NOT NULL"
                    )
                if n:
                    out[f"{col} NOT NULL"] = out.get(f"{col} NOT NULL", 0) + n
        return out

    def _scan(self, scan: Scan | None) -> Scan | None:
        """`scan` where the view's engine reaches its files (`Store.reads`), else None."""
        view = self._view
        return scan if scan is not None and view.store.reads(scan, view.engine) else None

    @cached_property
    def _split(self) -> tuple[pa.Table, pa.Table]:
        if self._change is None:
            return self.table, self.schema.empty_table()
        inserts, deletes = split(self.change)
        return fitted(inserts, self.schema), fitted(deletes, self.schema)

    def _retype(self, schema: pa.Schema) -> None:
        """Take `schema` for the change's rows. Raises on a value that doesn't fit it."""
        inserts, deletes = self._split
        self.schema, self._split = schema, (fitted(inserts, schema), fitted(deletes, schema))

    @property
    def inserts(self) -> pa.Table:
        """The rows to add (with `replace`, every row)."""
        return self._split[0]

    @property
    def deletes(self) -> pa.Table:
        """The rows to remove, one copy each (with `replace`, none)."""
        return self._split[1]


class Sink:
    """Where `node.write(sink)` stores a node: subclass it and implement
    `write`.

    Every refresh passes `write` the node's new state as a `SinkChange`: the
    rows added and removed since the last write, or the whole table, with
    the contract to record. sverify writes each state exactly once: it skips
    a state whose `contract.epoch` the sink has already committed
    (`contract`), unless another plan (`contract.plan`) committed it, or
    the committed state was computed from other tables (a source with
    another table id, `contract.table_ids`, or at a lower version: dropped
    and created again): then the whole table replaces those rows. By default that record is
    kept in memory; override `contract` to read it back from the sink, so
    a restarted job does not write a state again. The nodes reading the stored node read what this
    process wrote, with its exact changes, unless `source` returns a source
    that reads the sink. A restarted job writes its first state in full, from
    what its sources return then: rows that a source has purged since are
    then removed from the sink, and a warning says so.

    When two processes refresh the same sink, `write` must fail for the one
    that commits second: raise `sverify.errors.ConcurrentWriteError` if the
    sink no longer holds what `contract` returned. If the sink then holds the
    state this refresh was writing, the refresh reports it as already
    committed; otherwise the error reaches the caller, and the next refresh
    writes the whole table.

    Args:
        name: The stored table's name in the plans that read it.
        app_id: Identifies the writer in what the sink records. Default:
            `"sverify:<name>"`.
        location: Where the table is, for reports and errors. Default:
            `name`.
        reproducible: What a rerun of a state must reproduce
            (`sv.equivalent(...)`): the sink commits each epoch
            once, so a rerun has to give the same rows up to this. Default:
            rows and list elements as multisets, one zero and one NaN
            (`zeros="canon"`), doubles within the bound the checker proves
            for the plan (the bound `report.lenses` prints) and other values
            exact (`sverify.observation.PLAN_BOUND`). A sink whose consumers need the same bits
            on a rerun states `sv.equivalent()`; one with a fixed tolerance
            states it, for example `sv.equivalent(floats=sv.within(rel=1e-12))`.
        credentials: The credentials `write` uses, so reports list them:
            secrets by name or reference (`sverify.io.Secret`), or a
            `Storage`, whose scope says whether `location` is inside.
            sverify never opens anything with them. Default: none.

    Attributes:
        name: The stored table's name in the plans that read it.
        app_id: Identifies the writer.
        location: Where the table is.
        reproducible: What a rerun must reproduce.
        credentials: The credentials declared, as secrets and `Storage`s.

    Examples:
        A sink that writes each state as a Parquet file, and keeps the
        contract next to it:

        ```python
        import tempfile
        from pathlib import Path

        import pyarrow as pa
        import pyarrow.parquet as pq
        import sverify as sv
        from sverify.io import Contract, Sink, StaticSource


        class ParquetSink(Sink):
            def __init__(self, path):
                super().__init__(Path(path).stem, location=str(path))
                self.path = Path(path)
                self.record = self.path.with_suffix(".contract.json")

            def contract(self, version=None):
                if not self.record.exists():
                    return None
                return Contract.from_json(self.record.read_text(encoding="utf-8"))

            def write(self, change):
                pq.write_table(change.table, self.path)
                self.record.write_text(change.contract.to_json(), encoding="utf-8")


        @sv.transform()
        def big_orders(orders):
            return orders.filter(orders.amount > 10)


        orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")
        out = Path(tempfile.mkdtemp()) / "big_orders.parquet"
        big = big_orders(orders).write(ParquetSink(out))
        print(big.refresh().writes[0])  # big_orders from orders@v0: overwrite, 1 row(s) ...
        print(big.refresh().writes[0])  # big_orders from orders@v0: already committed
        ```
    """

    name: str
    app_id: str
    location: str
    reproducible: Lenses = PLAN_BOUND
    _view: IncrementalView | None = None
    _written: int | None = None
    credentials: tuple[Secret | Storage, ...] = ()
    """The credentials the sink writes with, by name (#778)."""
    writes_atomically: ClassVar[bool] = False
    """Whether every write commits its rows and its contract together, so
    the table never holds one state's rows beside another's record. A
    sink that sets it also promises what every sink is trusted for: nothing
    else writes its table. Then a restarted job resumes the stored node from
    the rows `source()` reads, under the record `contract()` reads, instead
    of computing it again. If either promise is false, the node's state is
    wrong and no error says so. Default False: a restarted job computes the
    node again, and the sink's record only decides whether a write is
    skipped."""
    keeps_retired: ClassVar[bool] = False
    """Whether the sink keeps the rows a view drops from its state
    (`sverify.arrives_within`): it writes each change, and the whole table
    only when `SinkChange.replace`. A view with a sink that does not retires
    nothing.

    A sink with no `source()` can't be read back. If its sources have
    expired rows of its final buckets, a restarted job that has something to
    write raises `SinkKept` rather than replace them. Rows that expire while
    the job is down are lost with that write, which warns."""
    """The view's serial (`IncrementalView.serial`) at the state written
    last; None: the sink's contents are replaced on the next write."""
    _last: Contract | None = None
    _anew = False
    """The view was computed again over the state that the sink stored, and the sink hasn't
    taken its rows yet: they replace the stored ones, final buckets too."""
    _marks_commits = False
    """Whether a write stores `_drawn` with its commit, and `contract()` reads
    it back as `_read_id`."""
    _drawn: str | None = None
    """The random id of the write under way. It tells its commit from another
    job's of the same state, whose rows may differ in the last digits of a
    double. Kept beside the record, since a release may hash that (ruling 571)."""
    _fields: Mapping[str, FieldIds] = {}
    """By source, the field ids that the write under way keeps beside the record."""
    _read_id: str | None = None
    """The id of the commit whose record `contract()` read last, or None: a
    release before the ids wrote it, or the sink keeps none."""
    _base_id: str | None | object = None
    """The id of the commit of `_base`, `_UNREAD` where it isn't known."""
    _base: Contract | Stored | None = None
    """The record that this process's state goes on from: the one it wrote,
    skipped to, resumed from or was computed to replace. A change is written
    only on top of it; another one there is another job's commit (#963)."""
    _noted: tuple[Contract | None, Contract | None, str | None] | None = None
    """What `contract()` and `_record()` gave when this refresh began, and the commit's id
    (`_note`)."""
    _seen: Mapping[str, Any] | None = None
    """The cursors (`Contract.cursors`) of the record this process knows: the
    one it wrote last, skipped to or started from; `{}` where it started from
    none, None where no source of the node has a cursor. Two processes number
    their reads of such a source independently, so a record with other
    cursors is another job's, whatever its versions say (#4315)."""
    _kept: _Kept | None = None
    _moved: str | None = None
    """`IncrementalView.engine_moved`, until this process has written the sink."""
    _pending: tuple[int, Contract, str] | None = None
    """The view's serial, the contract and the id of a write that raised: its commit
    may have landed before the error (reading the version back, say)."""

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if "_keeps_retired" in vars(cls):  # 0.8's spelling, read by a property 0.9.0 removed
            raise TypeError(
                f"{cls.__name__} sets _keeps_retired, which sverify no longer reads: "
                "set the class attribute keeps_retired = True"
            )
        if "committed" in vars(cls) and "contract" not in vars(cls):
            # 0.10's spelling: nothing calls it, so the sink would write twice (#4271).
            raise TypeError(
                f"{cls.__name__} defines committed(), which sverify no longer calls: "
                "override contract(self, version=None) -> Contract | None instead"
            )

    def __init__(
        self,
        name: str,
        *,
        app_id: str | None = None,
        location: str | None = None,
        reproducible: Lenses | None = None,
        credentials: Credentials = None,
    ):
        self.name = name
        self.credentials = declared(credentials)
        self.app_id = app_id or f"sverify:{name}"
        self.location = public_uri(location) if location else name
        if reproducible is not None:
            self.reproducible = reproducible

    # -- what a sink implements ---------------------------------------------

    def write(self, change: SinkChange) -> SinkWrite | None:
        """Write one state of the node.

        Args:
            change: The change since the last write, or the whole table
                (`change.replace`), with the contract to record.

        Returns:
            What the write did, or None: then the refresh report says the
            sink wrote `change.inserts` and `change.deletes`.
        """
        raise NotImplementedError(f"{type(self).__name__} does not implement write()")

    def contract(self, version: int | None = None) -> Contract | None:
        """The contract of the last state the sink committed, so that a
        state is written once. Override it to read the contract back from
        the sink (see the example).

        Args:
            version: The sink's version to look at, where it keeps a
                history (`DeltaSink`, `IcebergSink`). Default: the latest.

        Returns:
            The contract the last write recorded, or None if there is none.
            Default: the one this process wrote last.

        Raises:
            ValueError: A `version` for a sink that keeps no history.
        """
        if version is not None:
            raise ValueError(f"{type(self).__name__} keeps no history: contract(version=None)")
        return self._last

    def _record(self, own: Contract | None = None) -> Contract | None:
        """The contract of the state that `_stored` reads, whoever wrote it.
        `own` is what `contract()` just gave, if it was asked."""
        return own or self.contract()

    def source(self) -> VersionedSource | None:
        """The stored table as a versioned source, for the nodes reading the
        stored node.

        Returns:
            A source that reads the sink, or None (the default): they read
            what this process wrote.
        """
        return None

    # -- what `Node.write` and `refresh` call --------------------------------

    def _attach(
        self,
        view: IncrementalView,
        stored: Stored | None = None,
        base: Contract | Stored | None = None,
    ) -> None:
        """Write `view` from now on; `stored` is what the view resumed from, or
        `base` the record whose rows it replaces. Refused where a restart could leave a row
        in the sink twice: it keeps retired rows, so it is never replaced, none of them can be
        read, and two computations of the view may differ (#5222, ruling 654)."""
        if self.keeps_retired and view.stored_rows_vary and not self._reads_back():
            raise UnsupportedError(
                f"{view.name}: two computations of the node may differ, such as in the last "
                f"digits of a double, and the sink {self.location} keeps retired rows but can't "
                "be read back, so a restart, or a second job, could leave a row in it twice. "
                "Nothing was written. Write `source()` and `writes_atomically = True` on the "
                "sink's class"
            )
        self._view = view
        record: Any = stored or base
        self._base = None if record is None else view._as_now(record, self.keeps_retired)
        self._base_id = _UNREAD if stored is None else stored._commit_id
        view._sinks.append(self)
        self._written, self._pending = None, None
        self._moved = view.engine_moved
        if view.stored is not None and view.stored[0] == self.location and stored is not None:
            self._written = view.serial
        if stored is not None:  # the view is at its versions; a `base`'s rows are all replaced
            view.committed_latest = view._latest_read()
        self._anew = stored is not None and view.computed_for is not None

    def _foreign(self) -> bool:
        """Whether another writer changed rows after the commit `contract()`
        read last (#966): then the sink does not hold the state its record
        names. False by default: the sink is trusted as its only writer."""
        return False

    _changed = ROWS_CHANGED
    """Why the sink is `_foreign`, for the report."""

    def _stored(self) -> Stored | None:
        """The state a restarted job resumes from: for a sink that sets
        `writes_atomically`, the rows `source()` reads under the record
        `contract()` reads, if the record is the same before and after the
        rows are read (and, where the sink keeps a history, at the rows'
        version); none otherwise."""
        source = self.source() if self.writes_atomically else None
        record = None if source is None else self.contract()
        if source is None or record is None:
            return None
        version = source.latest()
        rows = source.snapshot(version).table
        try:
            at = self.contract(version)
        except ValueError:  # a sink that keeps no history
            at = record
        if at != record or self.contract() != record:
            return None  # written between the reads
        return Stored.of(f"{self.location}@v{version}", self.location, record, rows)

    def _source(self) -> VersionedSource:
        source = self.source()
        if source is not None:
            return source
        if self._kept is None:
            self._kept = _Kept(self.name)
        return self._kept

    def _version(self) -> int | None:
        """The version that a refresh made or found, for its report."""
        return None

    def _without_foreign(self, reader: Any, latest: int) -> int:
        """`latest`, or the version this refresh made or found where a writer other than
        sverify has changed rows since (#6272). Default: `latest`, as a sink that keeps no
        versions has no other."""
        return latest

    def _version_to_read(self, reader: Any, contract: Contract, beside_sources: bool) -> int:
        """The version of the stored table, which `reader` opens, for a node to read after
        this refresh has committed or found the state `contract`. With `beside_sources`,
        the node reads it beside the sources that `contract` names (#5927). Another job may
        have brought the table to other versions of them since: then the two show two
        states."""
        version = reader.latest()
        if self._view is None or isinstance(reader, _Kept):
            return version  # the rows this process wrote
        version = self._without_foreign(reader, version)
        if not beside_sources:
            return version
        try:
            now = self.contract(version)
        except ValueError:  # a sink that keeps no history
            now = self.contract()
        if now is None:
            return version
        now = self._view._as_now(now, self.keeps_retired)
        at_cursor = _at_cursor(self._view, now, contract)
        if now.plan == contract.plan and _same_contents(self._view, now, contract, at_cursor):
            return version
        if now.plan != contract.plan:
            raise self._replanned()
        raise ConcurrentWriteError(
            f"{self.location}: another job wrote the stored node {self.name} during this refresh, "
            "from other versions of its sources than the refresh reads. No node that reads "
            f"{self.name} was written; call refresh() again"
        )

    def _replanned(self) -> ConcurrentWriteError:
        """The error where another plan's rows are in the sink by now, as after
        a deploy: this job may be the older one, so the refresh doesn't try again."""
        stop = ConcurrentWriteError(
            f"{self.location}: another plan committed to the sink during this refresh, as after a "
            "deploy. Nothing was written after that. If this job runs the newer plan, call "
            "refresh() again"
        )
        stop._final = True
        return stop

    def _overtaken(self, view: IncrementalView, now: Stored) -> ConcurrentWriteError:
        """The error where another job stored `now` in a sink that had no state when this
        refresh began to load `view` (ruling 643)."""
        if view._as_now(now, self.keeps_retired).plan != view.digest:
            return self._replanned()
        return ConcurrentWriteError(
            f"{self.location}: another sverify job committed to the sink while this refresh read "
            "its sources. Nothing was written; the next refresh starts from that job's commit"
        )

    # -- the quarantine table (#184) ------------------------------------------

    def _quarantine_default(self) -> Sink | None:
        """Where the rows a node sets aside go when `write` names no
        `quarantine`: a table next to this one, or None (kept in memory)."""
        return None

    def _found_quarantine(self) -> _quarantine.Found | None:
        """The table that `_write_quarantine` would replace, or None."""
        return None

    def _write_quarantine(self, rows: pa.Table, record: dict[str, Any]) -> None:
        """Replace the table's rows by `rows` (`_quarantine.TABLE_SCHEMA`),
        recording `record` with the commit."""
        raise TypeError(f"{type(self).__name__} cannot hold a node's quarantine")

    def _read_quarantine(self) -> tuple[pa.Table, dict[str, Any]] | None:
        """The rows and the record of the last quarantine write, or None."""
        return None

    def _landed(self, view: IncrementalView, done: Contract | None) -> None:
        """Continue from the last write if it raised after its commit landed: the sink's
        record, `done`, names that state, as a restarted job finds it."""
        pending = self._pending
        if (
            pending is None
            or done is None
            or (done.plan, done.epoch, done.digests)
            != (pending[1].plan, pending[1].epoch, pending[1].digests)
            or not same_cursor(done.cursors, pending[1].cursors)
        ):
            return
        if self._same_rows(view, done, *pending[1:]):
            self._wrote(*pending, done.cursors)
        else:
            self._written, self._seen = None, done.cursors
        self._pending = None

    def _settle(self, view: IncrementalView) -> None:
        """`_landed`, before a batch is read; without a write that stopped, nothing is read."""
        if self._pending is not None:
            done = self.contract()
            self._landed(view, None if done is None else view._as_now(done, self.keeps_retired))

    def _note(self) -> None:
        """Keep which record the sink has, before a refresh reads its sources: the refresh
        writes over no other (`_refuse_unread_record`)."""
        own = self.contract()
        self._noted = own, self._record(own), self._read_id

    def _noted_own(self) -> Contract | None:
        """This sink's own record as this refresh began: `_commit` looks for a later one."""
        return self.contract() if self._noted is None else self._noted[0]

    def _unread_plan(self, view: IncrementalView, own: Contract | None) -> str | None:
        """The plan of the record that another job has committed since `_note`, unless it is one
        of this sink's and this plan's, which `_commit` compares source by source: `own`, as
        `contract()` just gave it. The state of this refresh may be older than the one there,
        and the versions alone can't always tell (ruling 567, R2, #6772)."""
        now = self._record(own)
        if self._noted is None or now is None or (now, self._read_id) == self._noted[1:]:
            return None
        plan = view._as_now(now, self.keeps_retired).plan
        return None if plan == view.digest and now == own else plan

    def _refuse_unread_record(self, view: IncrementalView, own: Contract | None) -> None:
        """Raise where `_unread_plan` finds a record: nothing of this refresh is written."""
        if (plan := self._unread_plan(view, own)) is None:
            return
        self._written = None
        if plan != view.digest:
            raise self._replanned()
        raise ConcurrentWriteError(
            f"{self.location}: another job committed to the sink during this refresh, under "
            "another app_id. Nothing was written; the next refresh reads the sources again"
        )

    def _holds(self, view: IncrementalView) -> bool:
        """Whether this job's last commit of the sink is of the state that the view has, at
        the versions it has read."""
        base = self._base
        return self._written == view.serial and base is not None and base.sources == view.versions

    def _commit(self) -> SinkWrite:
        """Write the attached view's state, unless the sink has it."""
        view = self._view
        if view is None:
            raise ValueError(f"no node is stored in {self.location}: node.write(sink) attaches one")
        contract = view_contract_record(view)
        done = own = self.contract()
        if done is not None:
            done = view._as_now(done, self.keeps_retired)
            check_same_sources(self.location, done, contract)
        self._landed(view, done)
        self._pending = None
        self._refuse_unread_record(view, own)
        rolled: list[str] = []
        at_cursor = _at_cursor(view, done, contract)
        local = _snapshot_sources(view).keys() | at_cursor
        other = [] if done is None else other_tables(done, contract, local, _gone(view, rolled))
        foreign = self._foreign()
        if done is not None and self._read_apart(done, contract.plan, contract.cursors):
            self._written = None
            raise ConcurrentWriteError(
                f"{self.location}: another job wrote the sink during this refresh, from another "
                f"read of {', '.join(sorted(done.cursors))}. Nothing was written; "
                "call refresh() again: the next refresh starts over from the sink and reads on "
                "from there"
            )
        cause: str | None = None
        apart = done is not None and (
            done.conditions != contract.conditions or foreign or view.context is not None
        )
        if done is not None and done.plan == contract.plan:
            if not other:
                contract = _align(view, done, contract, kept=not foreign)
            behind = _behind(done, contract, local | set(other))
            if behind and (apart or other or not _at_or_after(done, contract, at_cursor)):
                # No skip, and a commit would return these sources to an earlier version
                # (ruling 567).
                # Of `other`, another table under the name, no version is later.
                self._written = None
                raise ConcurrentWriteError(
                    f"{self.location}: the sink holds a later state of {', '.join(behind)} than "
                    "this refresh read, as another job wrote it. Nothing was written; the next "
                    "refresh reads the sources again"
                )
        if left := _left(view, contract, other):
            self._written = None
            raise ConcurrentWriteError(
                f"{self.location}: {', '.join(left)} is no longer the table that this refresh "
                "read, as after a drop and a create, and another job may have written the sink "
                "from the new one. Nothing was written; the next refresh reads the sources again"
            )
        if done is not None and (apart or done.plan != contract.plan or other):
            # Another plan's rows, rows kept by other conditions (#3688),
            # rows computed from other tables (a source dropped and created
            # again, #516, or read with another `where`, #3752), rows another
            # writer changed since (#966), or rows of a view that reads the
            # context, which recomputes on every run (D80, #3752): neither
            # skip this epoch, which says nothing about these rows, nor write
            # a change on top of them; replace them.
            self._written = None
            changed = self._changed if foreign else None
            cause = _cause(done, contract, bool(other), rolled, changed, view.context is not None)
        elif done is not None and self._of_other_engine(view, done, contract, at_cursor):
            # The view was computed again as these rows may have other doubles than this
            # engine gives. A skip would leave them, and each restart would compute it again.
            self._written, cause = None, self._moved
        elif (
            done is not None
            and (
                _at_or_after(done, contract, at_cursor)
                or _same_contents(view, done, contract, at_cursor)
            )
            and not self._owes_end(view, done, contract)
        ):
            check_same_state(self.location, done, contract)
            # The sink holds this view's state only if it was computed from
            # the same source versions (or the same contents of a source that
            # cannot restore); else (another writer is ahead, #517) the next
            # write replaces it.
            same = done.sources == contract.sources or _same_contents(
                view, done, contract, at_cursor
            )
            # Where this process neither wrote the commit nor resumed from it,
            # another job did, and its rows for the same state may differ.
            own = self._written is not None and self._same_rows(
                view, done, self._base, self._base_id
            )
            knows = same and (own or self._takes(view, done))
            seen = None if self._seen is None else done.cursors
            base, base_id = (done, self._read_id) if knows else (self._base, self._base_id)
            at = view.serial if knows else None, base, base_id, seen
            self._written, self._base, self._base_id, self._seen = at
            if same:
                self._keep(view)
            elif self._kept is not None:
                # Another writer's rows, which this process cannot read: its
                # own would be older ones (#4322).
                self._kept.ahead(self.location)
            return SinkWrite(mode="skipped", version=self._version(), contract=contract)
        elif self._written is not None and not self._same_rows(
            view, done, self._base, self._base_id
        ):
            # Another commit than the one this process wrote, skipped to or
            # resumed from, or none (the table was dropped and created
            # again, #3751): a change since `_written` would land on a state
            # it was not computed from (a second writer, or the late commit
            # of a crashed one). Replace the rows (#963).
            self._written = None
        since = None if self._written is None else view.changes_since(self._written)
        erased: str | None = None
        if since is None and self._final_elsewhere(view, done):
            raise ConcurrentWriteError(
                f"{self.location}: another job wrote the sink during this refresh, and {view.name} "
                "can't write the final buckets there again. Nothing was written; call refresh() "
                "again: the next refresh starts over from the sink"
            )
        if (
            other
            and done is not None
            and self.keeps_retired
            and (self._reads_back() or self._base is not None)
        ):
            # The sink's final buckets are of the table that the source was, whatever the
            # view holds of the new one (#5917). A restarted job asks the same, but over a
            # sink that can't be read back, which `refuse_unread_final` decides (F573).
            record = Stored.of(self.location, self.location, done, pa.table({}))
            _refuse_over_final(view, self, record, cause or "")
        # Rows of another table are replaced whole: they may be in a bucket that closed for
        # this view without a row, and `_onto_retired` leaves such buckets alone. So are those
        # of another plan where no bucket was final: their columns may be others (#6704).
        replanned = done is not None and done.plan != contract.plan and not foreign
        none_final = done is not None and _last_final(done, False) is None
        whole = (other or replanned and none_final) and not view.retired_rows
        if since is None and not whole and not self._anew and self.source() is not None:
            # The state has buckets that the record names final, since the job resumed or a
            # refresh stopped: the sink's rows of them stay (#6626).
            view.pipeline._drop_final(view)
        if since is None and view.retired_through is not None and not whole:
            since, erased = self._onto_retired(view, foreign)
            cause = erased or cause
        if since is None and done is not None and self.keeps_retired and not self._reads_back():
            refuse_unread_final(view, self, done)
        change = SinkChange(
            view=view,
            contract=contract,
            schema=sink_schema(view, contract.not_null),
            change=since,
        )
        if erased is not None:
            # Before the write: once it lands, no later refresh can tell, and a lost answer or
            # an interrupt may come in between (#6607).
            warnings.warn(f"{view.name}: {erased}", SverifyWarning, stacklevel=2)
        self._drawn = drawn = uuid.uuid4().hex
        read = {t: (view.pipeline.sources.get(t), n) for t, n in contract.sources.items()}
        self._fields = {
            t: ids
            for t, (src, n) in read.items()
            if isinstance(src, _TableSource) and (ids := src._field_ids_at(n))
        }
        self._pending = (view.serial, contract, drawn)
        try:
            out = self.write(change)
        except ConcurrentWriteError as e:
            # Not committed: the sink holds another writer's state, so the
            # next write replaces it (or skips, if it is this state).
            self._pending, self._written = None, None
            now = self.contract()
            if now is not None:
                now = view._as_now(now, self.keeps_retired)
                if now.plan != contract.plan:  # a deploy's: this job may be the older one
                    raise self._replanned() from e
            if (
                now is None
                or _state_key(now) != _state_key(contract)
                # The plan, versions and digests alone don't make it this
                # state: rows kept by other conditions, or computed from
                # other tables of the same names, are another (#4319), and so
                # are rows of another read of a source with a cursor (#5914).
                or now.conditions != contract.conditions
                or now.cursors != contract.cursors
                or other_tables(now, contract, _snapshot_sources(view))
            ):
                raise
            # The other writer committed this very state: nothing is left to
            # write, and this refresh reports what the next one would.
            if self._takes(view, now):
                seen = None if self._seen is None else now.cursors
                at = view.serial, now, self._read_id, seen
                self._written, self._base, self._base_id, self._seen = at
            self._keep(view)
            return SinkWrite(mode="skipped", version=self._version(), contract=contract)
        if out is None:
            mode = "overwrite" if change.replace else "update"
            n_in, n_out = change.inserts.num_rows, change.deletes.num_rows
            out = SinkWrite(
                mode=mode, version=self._version(), contract=contract, inserts=n_in, deletes=n_out
            )
        seen = None if self._seen is None else contract.cursors
        self._wrote(view.serial, contract, drawn, seen)
        self._pending = None  # stopped before this, the next refresh finds the commit by it
        self._keep(view, replaced=change.replace)
        if cause is not None:
            out = replace(out, cause=cause)
        return out

    def _owes_end(self, view: IncrementalView, done: Contract, contract: Contract) -> bool:
        """Whether the record `done` of this very state, which the job goes on from, lacks the
        end of its final time, and `contract` has it. A skip would leave a source without new
        rows no way to store it, and a changed query needs it (ruling 671, C3)."""
        return (
            not _names_end(done)
            and _names_end(contract)
            and done.sources == contract.sources
            and self._written is not None
            and self._same_rows(view, done, self._base, self._base_id)
        )

    def _of_other_engine(
        self, view: IncrementalView, done: Contract, contract: Contract, at_cursor: Any
    ) -> bool:
        """Whether the view was computed again since the engine changed, and `done` still
        names another one, over the same source versions."""
        return (
            self._moved is not None
            and (done.engine, done.engine_version) != (contract.engine, contract.engine_version)
            and _same_contents(view, done, contract, at_cursor)
        )

    def _wrote(
        self, serial: int, contract: Contract, drawn: str, seen: dict[str, Any] | None
    ) -> None:
        """The sink holds the view's state `serial`, under `contract`, by the
        write that drew the id `drawn`. In one statement, since a
        `KeyboardInterrupt` can come between two (#6089)."""
        written = serial, contract, contract, drawn if self._marks_commits else None, seen, None
        self._written, self._last, self._base, self._base_id, self._seen, self._moved = written
        self._anew = False

    def _read_apart(self, done: Contract, plan: str, cursors: Mapping[str, Any]) -> bool:
        """Whether `done` is another job's record of `plan`, from another read
        of a source with a cursor than this process's: neither the record it
        knows (`_seen`) nor at the `cursors` it has read up to (ruling 526,
        C1). Another plan's record is replaced, as ever."""
        return (
            self._seen is not None
            and done.plan == plan
            and not same_cursor(done.cursors, self._seen)
            and not same_cursor(done.cursors, cursors)
        )

    def _other_job(self, view: IncrementalView) -> bool:
        """Whether another job wrote the sink since this process did, from
        another read of a source with a cursor than the source stands at."""
        from sverify.io._source import Source

        if self._seen is None or (done := self._noted_own()) is None:
            return False
        done = view._as_now(done, self.keeps_retired)
        if self._pending is not None and same_cursor(done.cursors, self._pending[1].cursors):
            return False  # the write that raised had landed
        now = {
            t: cursor_json(src._cursor_at(src._state.version))
            for t, src in view.pipeline.sources.items()
            if t in done.cursors and isinstance(src, Source) and src._state is not None
        }
        return self._read_apart(done, view.digest, now)

    def _newest(self, view: IncrementalView) -> Contract | None:
        """The record in the sink as this refresh began, or None if there is none or it is of
        this process's last write, which raised after its commit landed."""
        done = self._noted_own()
        if done is None:
            return None
        done = view._as_now(done, self.keeps_retired)
        if self._pending is None:
            return done
        return None if self._same_rows(view, done, *self._pending[1:]) else done

    def _same_rows(
        self,
        view: IncrementalView,
        done: Contract | None,
        known: Contract | Stored | None,
        known_id: str | None | object,
    ) -> bool:
        """Whether the sink's rows, under the record `done` that `contract()`
        read last, are those of `known`, the commit `known_id` that this process
        wrote or read. Where two computations of a state can differ, or two
        engines made them, only the same commit has the same rows (#5896,
        #5972). A sink that alone holds retired rows and can't be read back
        can't be replaced, so there the state is enough, as in `_takes`. A source
        table dropped and created again has the same versions with other rows, so
        its id is compared too (#5731)."""
        if done is None or known is None or _state_key(done) != _state_key(known):
            return False
        ids = known.table_ids or {}
        if any(ids.get(t, i) != i for t, i in (done.table_ids or {}).items()):
            return False
        if self.keeps_retired and not self._reads_back():
            return not view.may_differ_on(done.engine)
        if known_id is _UNREAD or known_id == self._read_id:
            return True
        engines = [(c.engine, c.engine_version) for c in (done, known)]
        return not view.reruns_vary and engines[0] == engines[1]

    def _final_elsewhere(self, view: IncrementalView, done: Contract | None) -> bool:
        """Whether `done` is another job's commit since this process's, and
        final buckets are in the way of replacing its rows by the view's state
        (#5864). Under the same plan, conditions and tables, those that `done`
        names and this process doesn't know: it may read the expiry of their
        rows as an ordinary delete. Otherwise any: this process no longer has
        its own, and `done`'s may be the only copy."""
        base = self._base
        if not self.keeps_retired or done is None:
            return False
        if (
            base is not None
            and self._same_rows(view, done, self._base, self._base_id)
            and done.conditions == base.conditions
        ):
            return False
        ends = base is None or _names_end(done) and _names_end(base)
        last, known = _last_final(done, ends), None if base is None else _last_final(base, ends)
        ids = None if base is None else base.table_ids
        mine = view_contract_record(view)
        if (
            done.plan == mine.plan
            and done.conditions == mine.conditions
            and (ids is None or done.table_ids is None or ids == done.table_ids)
        ):
            return last is not None and (known is None or last > known)
        return last is not None or known is not None

    def _reads_back(self) -> bool:
        """Whether a restarted job can read the sink's rows: `DeltaSink` and
        `IcebergSink` have a `_stored` of their own, another sink a `source()`
        and `writes_atomically`."""
        if type(self)._stored is not Sink._stored:
            return True
        return self.writes_atomically and self.source() is not None

    def _takes(self, view: IncrementalView, done: Contract) -> bool:
        """Whether this process knows the sink's rows from here on, which
        another job wrote under the record `done` for the view's state. They
        may differ from the view's in a double, so the view takes them as its
        state: a change is then computed from the rows the sink holds (#5217).

        A sink that can't be read back (no `source()`, or not
        `writes_atomically`) is replaced at the next write, but for one that
        keeps retired buckets: it may hold the only copy of some, so this
        process goes on as if the rows were its own. Rows that another engine may have
        rounded otherwise are replaced too: a table with rows of both has no engine that a
        restarted job could go on with (ruling 654)."""
        if view.may_differ_on(done.engine):
            return False
        stored = self._stored()
        if stored is None:
            # A sink that reads back gives none where another writer changed rows.
            if not self.keeps_retired or self._reads_back():
                return False
            view._take_retention(done, self.location)
            if may_have_dropped(view, self, done):
                view.expired_rows = None  # the record can't say
            return True
        if _state_key(view._as_now(stored, self.keeps_retired)) != _state_key(done):
            return False  # written again since `done` was read
        view._take(self._change_onto(view, stored.table), stored)
        return True

    def _change_onto(self, view: IncrementalView, rows: pa.Table) -> pa.Table:
        """The change from the sink's `rows` in the view's open buckets to
        its state, as a weighted table."""
        rows = to_schema(rows.select(view.schema.names), view.schema)
        if view.retired_through is not None:
            assert view.retention is not None
            rows = after(rows, view.retention.column, view.retired_through)
        state = to_schema(expanded(arrow_of(view.state)), view.schema)
        return arrow_of(view._merge(weighted(state, 1), weighted(rows, -1)))

    def _onto_retired(
        self, view: IncrementalView, foreign: bool = False
    ) -> tuple[pa.Table | None, str | None]:
        """The change from the sink's rows in the open buckets to the state,
        where the sink's rows must be replaced but the view retired buckets:
        the state no longer holds them, and the sink keeps them (#4302). None
        for a sink without a `source()` where no bucket had rows to drop: the
        state has every row, and replaces the sink's (#6275). With
        `foreign`, another writer changed the sink's rows, and nobody can
        replace those of the retired buckets: `_check_retired` stops the
        refresh, or gives the text returned beside the change."""
        source = self.source()
        if source is None:
            if not view.retired_rows:
                return None, None
            raise ValueError(
                f"{self.location}: the sink must be rewritten, and {view.name} retired the "
                f"buckets through {view.retired_through}, which only the sink holds and it "
                "cannot be read"
            )
        rows = source.snapshot(source.latest()).table
        erased = self._check_retired(view, source, rows) if foreign else None
        return self._change_onto(view, rows), erased

    def _check_retired(self, view: IncrementalView, source: Any, rows: pa.Table) -> str | None:
        """Raise `SinkKept` if the retired buckets in `rows`, the table's as
        another writer left it, have a row that sverify's last commit lacks: the
        record would name that writer's row as the node's (#5759). A row less is
        no such row, and may be a person's that the user deleted for good, so the
        refresh goes on, and this returns what to say of it (ruling 621)."""
        assert view.retention is not None
        column, last = view.retention.column, view.retired_through
        why = "changed"
        try:
            version, own = source._recorded_rows()
            old, new = (
                through(to_schema(t.select(view.schema.names), view.schema), column, last)
                for t in (own, rows)
            )
        except Exception:  # noqa: BLE001 - its files were vacuumed, or a column is gone
            why = "may have changed"
        else:
            apart = arrow_of(view._merge(weighted(old, 1), weighted(new, -1)))
            if not negative(apart).num_rows:
                if not apart.num_rows:
                    return None
                return (
                    f"another writer deleted {total(apart)} row(s) from final buckets of {column} "
                    f"in the sink {self.location} after sverify's last commit, v{version}. The "
                    f"refresh records the table without them, and v{version} still has them until "
                    "its old files are removed, as by a VACUUM"
                )
        raise SinkKept(
            f"{view.name}: another writer {why} final buckets of {column} in the sink "
            f"{self.location} after sverify's last commit (the newest: {source._last_change()}). "
            "Nothing was written: the node no longer holds those buckets, and the source may no "
            "longer have their rows. Restore the table to sverify's last commit and refresh again, "
            "or write the node to a new sink and keep this one as the record"
        )

    def _keep(self, view: IncrementalView, *, replaced: bool = False) -> None:
        """Pass the written state to the nodes reading the stored node, when
        they read it from this process: the change since the state they have,
        whichever refresh wrote it. `replaced`: a write just replaced all rows
        of the sink."""
        kept = self._kept
        if kept is None:
            return
        table, before = view.con._arrow[view.name], kept.table
        # The sink's record of this state, None where this process doesn't know that it is one.
        base = self._base if self._written == view.serial else None
        at = view, view.serial, None if base is None else _state_key(base)
        ours = kept.at is not None and kept.at[0] is view
        if (
            self.keeps_retired
            and not ours
            and not replaced
            and (view.retired_through is not None or view.expired_rows != 0)
        ):
            if kept.at is not None and kept.at[2] == at[2] is not None:
                # The readers have this state, from the view before this one.
                kept.at, kept.other = at, None
            else:
                # The sink alone has some final buckets at this state, also
                # where the readers have an earlier one of another view (a
                # node computed again): they would drop them from their own
                # sinks.
                kept.without(self.location)
            return
        if before is None:
            kept.put(table, None, at)
            return
        since = view.changes_since(kept.at[1]) if kept.at is not None and ours else None
        if since is None:
            since = self._change_onto(view, before)
        if not since.num_rows:
            kept.at, kept.other = at, None
            return
        if view.retired_through is not None:
            # The view's rows are its open buckets; the kept table has them all.
            old = weighted(to_schema(before, table.schema), 1)
            table = to_schema(expanded(view.store.consolidated(old, since)), table.schema)
        kept.put(table, split(since), at)


_UNREAD = object()
"""`_TableSink._read` before `contract` ran."""


class _TableSink[T](Sink, ABC):
    """What `DeltaSink` and `IcebergSink` share: the contract and epoch read
    back from the table (`contract`), the write (create or open the table,
    then DuckDB's files, else Arrow, then read the version back), the check
    that no other writer committed in between (#517, #534), and maintenance
    after every `compact_every` writes.

    A subclass implements the hooks on its table `T`: `_open`, `_epoch_of`,
    `_contract_of`, `_create`, `_write_native`, `_write_arrow`, `_maintain`
    and `_version`, and may override `_opened`."""

    _marks_commits = True

    _create_errors: ClassVar[tuple[type[Exception], ...]] = ()
    """What `_create` raises when another writer created the table first."""
    _commit_errors: ClassVar[tuple[type[Exception], ...]] = ()
    """What a commit raises when another writer committed first."""

    def __init__(
        self,
        name: str,
        *,
        app_id: str | None,
        location: str,
        compact_every: int | None,
        reproducible: Lenses | None = None,
    ):
        super().__init__(name, app_id=app_id, location=location, reproducible=reproducible)
        if compact_every is not None and compact_every < 1:
            raise ValueError(f"compact_every must be at least 1, got {compact_every}")
        self.compact_every = compact_every
        self._writes = 0
        """Writes since the last compaction, read back from the record
        (`Contract.writes`) so that the count outlives the process (#4323)."""
        self._read: int | None | object = _UNREAD
        """The epoch of this sink's `app_id` that `committed` read last: a
        write commits only on top of it (#517, #534)."""
        self._read_kept = True
        """Whether every commit after the app's last one, when `contract()`
        read it, kept its rows (`last_record(...).kept`)."""
        self._read_table: T | None = None
        """The table `contract()` read, which the next write goes through: the
        table format's own conflict check then covers every commit since the
        read. An epoch's value can come back (another plan's commit at the
        same epoch, #964), so comparing it alone lets a stale write through."""
        self._made: tuple[int | None, str | None] = (None, None)
        """The version that the last commit read (None: there was no table), and the
        commit's id (None: it skipped)."""

    # -- what a table format implements --------------------------------------

    @abstractmethod
    def _open(self) -> T | None:
        """The table as it is now, or None if there is none."""

    @abstractmethod
    def _epoch_of(self, table: T) -> int | None:
        """The epoch of the last commit of `app_id` in `table`, or None."""

    def _beside(self) -> dict[str, str]:
        """What a commit says beside its record, which a release may hash (ruling 571):
        the write's id, and what the sources' column names stood for (#5853)."""
        out = {} if self._drawn is None else {COMMIT_KEY: self._drawn}
        return out | ({FIELDS_KEY: json.dumps(self._fields)} if self._fields else {})

    @abstractmethod
    def _contract_of(self, table: T) -> Contract | None:
        """The contract `table` records, or None."""

    @abstractmethod
    def _head_of(self, table: T) -> tuple[int | None, Contract | None, bool, str | None]:
        """The epoch of the app's last commit in `table` (or None), the
        contract `table` records, whether every commit after the app's last
        one keeps its rows, and that commit's id (`_drawn`)."""

    @abstractmethod
    def _schema_of(self, table: T) -> pa.Schema:
        """The table's columns, as Arrow types."""

    @abstractmethod
    def _create(self, change: SinkChange) -> T:
        """Create the table for `change`, empty or with its rows; raises one
        of `_create_errors` if it exists by then."""

    def _opened(self, table: T, created: bool, change: SinkChange) -> T:
        """Get the table ready for the write, once it exists. Default: as
        it is."""
        return table

    @abstractmethod
    def _write_native(self, table: T, change: SinkChange) -> SinkWrite | None:
        """Commit the files DuckDB writes (`change._native`), the change. None
        if only `_write_arrow` can write it. The version is filled in
        afterwards."""

    def _replace_native(self, table: T, created: bool, change: SinkChange) -> SinkWrite | None:
        """Commit the state as files the view's engine writes
        (`SinkChange._write_files`): the table created, or its rows
        replaced. None where only `_write_arrow` can write it. Default:
        None."""
        return None

    @abstractmethod
    def _write_arrow(self, table: T, created: bool, change: SinkChange) -> SinkWrite:
        """Commit the Arrow tables of `change`: the state, if `created` or
        `change.replace`, else the change."""

    @abstractmethod
    def _maintain(self) -> None:
        """The maintenance every `compact_every` writes."""

    # -- the shared skeleton ---------------------------------------------------

    def contract(self, version: int | None = None) -> Contract | None:
        """The contract of the last commit with this sink's `app_id`, with
        its epoch, or None if there is none. Where a sink with another `app_id`
        committed since, `DeltaSink` gives that commit's contract, as the table
        has its rows, still with this sink's epoch.

        Args:
            version: The table's version to look at (a Delta version, an
                Iceberg snapshot's sequence number): the contract recorded
                up to it by any `app_id`, with its own epoch, as the table
                as a source reads it (`source().contract(version)`).
                Default: the latest.
        """
        if version is not None:
            return self.source().contract(version)  # type: ignore[union-attr]
        table = self._open()
        done, contract, kept, commit_id = (
            (None, None, True, None) if table is None else self._head_of(table)
        )
        self._read, self._read_kept, self._read_table = done, kept, table
        self._read_id = commit_id
        self._writes = (contract.writes or 0) if contract is not None else 0
        if done is None or contract is None:
            return None
        return replace(contract, epoch=done)

    def _record(self, own: Contract | None = None) -> Contract | None:
        """`contract`, or where another `app_id` wrote the table last, as before
        the sink was moved or given another name, its record: `_stored` resumes
        from any sverify commit, and the sources go on from the same (#6207)."""
        own = own or self.contract()
        table = self._read_table
        if table is None or (self._read is not None and (own is None or self._read_kept)):
            return own
        return self._contract_of(table) or own

    def _foreign(self) -> bool:
        return not self._read_kept

    def write(self, change: SinkChange) -> SinkWrite:
        """Create the table, overwrite it, or write the change, in a commit
        that records the contract and the epoch.

        The commit is conditional: it is made only on the table version
        `contract` read, with no commit of any writer since but the write's
        own, through the format's optimistic concurrency (#3687). Otherwise
        the losing writer raises `ConcurrentWriteError`."""
        try:
            return self._write(change)
        except self._commit_errors as e:
            raise self._conflict(change.contract, self._commit_error(e)) from e

    def _commit_error(self, e: Exception) -> str:
        """Why a commit failed, for `ConcurrentWriteError`."""
        return first_line(e)

    def _conflict(self, contract: Contract, why: str) -> ConcurrentWriteError:
        read = "none" if self._read in (None, _UNREAD) else f"epoch {self._read}"
        return ConcurrentWriteError(
            f"{self.location}: another writer committed to the sink ({self.app_id}) while this "
            f"refresh wrote epoch {contract.epoch}, after it read {read} ({why}); this state "
            "was not committed. Is another process refreshing the same sink? The next "
            "refresh writes the whole table, or skips the state the other writer committed."
        )

    @abstractmethod
    def _version_of(self, table: T) -> int:
        """The version `table` was opened at."""

    @abstractmethod
    def _since(self, reader: Any, latest: int, own: str | int) -> tuple[int | None, bool]:
        """The version of the commit `own` (its id or its version), or None where the log up
        to version `latest` doesn't have it, and whether a commit after it that isn't
        sverify's may have changed rows."""

    def _version(self) -> int | None:
        # A skipped write found the table that `contract()` has just read.
        table = self._open() if self._read_table is None else self._read_table
        return None if table is None else self._version_of(table)

    def _without_foreign(self, reader: Any, latest: int) -> int:
        found, drawn = self._made
        if found is not None and latest == found + (drawn is not None):
            return latest  # a commit lands only on the version it read, so this is its own
        own, changed = self._since(reader, latest, drawn or found or 0)
        if own is not None and not changed:
            return latest
        if own is None or not _readable(reader, own):
            raise ConcurrentWriteError(
                f"{self.location}: another writer changed the stored node {self.name} during "
                "this refresh, and the version that the refresh left can't be read any more. No "
                f"node that reads {self.name} was written; call refresh() again"
            )
        return own

    def _version_after(self, table: T) -> int | None:
        """The sink's version after a write through `table`. Default: read
        again (`_version`)."""
        return self._version()

    def _check(self, table: T, contract: Contract, then: int | None | object) -> None:
        """Raise unless `table` still has the epoch `then`: what `committed`
        read, or what this write committed last."""
        if then is _UNREAD:
            return
        now = self._epoch_of(table)
        if now != then:
            raise self._conflict(contract, f"the table now has epoch {now}")

    def _counted(self) -> int | None:
        """This write's place since the last compaction (`Contract.writes`):
        the first after a compaction is 1, and the `compact_every`th compacts."""
        if self.compact_every is None:
            return None
        return 1 if self._writes >= self.compact_every else self._writes + 1

    def _write(self, change: SinkChange) -> SinkWrite:
        change.contract = replace(change.contract, writes=self._counted())
        contract, read = change.contract, self._read
        table, self._read_table = self._read_table, None
        if table is None:
            table = self._open()
        self._made = None if table is None else self._version_of(table), self._drawn
        created = table is None
        if table is None:
            if read not in (None, _UNREAD):
                raise self._conflict(contract, "the table is gone")
            try:
                table = self._create(change)
            except self._create_errors as e:
                if self._open() is not None:
                    raise self._conflict(contract, "it created the table") from e
                raise
        else:
            self._check(table, contract, read)
            stored = self._schema_of(table)
            change.schema = sink_types(stored, change._engine, change._reported)
            if not change.replace:
                _fit_kinds(self.location, stored, change)
                _fit_values(self.location, stored, change)
        table = self._opened(table, created, change)
        if created or change.replace:
            out = self._replace_native(table, created, change)
        elif change._native is not None:
            out = self._write_native(table, change)
        else:
            out = None
        if out is None:
            out = self._write_arrow(table, created, change)
        return replace(out, version=self._version_after(table))

    def _commit(self) -> SinkWrite:
        out = super()._commit()
        if out.mode == "skipped":
            self._made = out.version, None
        if out.mode == "skipped" or self.compact_every is None:
            return out
        self._writes = self._counted() or 0
        if self._writes >= self.compact_every:
            try:
                self._maintain()
            except Exception as e:  # noqa: BLE001 - the write is committed
                warnings.warn(
                    f"{self.location}: maintenance failed: {first_line(e)}",
                    SverifyWarning,
                    stacklevel=2,
                )
        return out


def _readable(reader: Any, version: int) -> bool:
    """Whether the table can still be read at `version`."""
    try:
        native = reader._native(version)
        if native is None:
            return reader.snapshot(version) is not None
        return native.scan.readable() and native.scan._found_lost() is None
    except Exception:  # noqa: BLE001 - whatever stops the read stops a node's read too
        return False


def _number(t: pa.DataType) -> str | None:
    """`int` for a signed integer, `float` for a float32 or a float64: the kinds whose width
    an engine may give otherwise than the report."""
    if pa.types.is_floating(t):
        return "float"
    return "int" if pa.types.is_signed_integer(t) else None


def _plain(*types: pa.DataType) -> list[tuple[pa.DataType, ...]]:
    """The plain types in `types`, side by side, at any depth (`leafwise`)."""
    out: list[tuple[pa.DataType, ...]] = []

    def leaf(*ts: pa.DataType) -> pa.DataType:
        out.append(ts)
        return ts[0]

    leafwise(leaf, *types)
    return out


def _at_least(t: pa.DataType, least: pa.DataType | None) -> pa.DataType:
    """`t` as a format holds it whose smallest integer is `least`, at any depth."""
    if least is None:
        return t
    return leafwise(lambda x: least if _number(x) == "int" and widens(x, least) else x, t)


def sink_types(
    stored: pa.Schema | None, engine: pa.Schema, reported: Mapping[str, dt.DataType]
) -> pa.Schema:
    """The schema a sink writes, from `engine`, the types the engine returns, for each path
    that creates a table or adds to one.

    A column the table doesn't hold yet takes the type the node's report gives, for integers
    and floats, also inside lists, structs and maps: the same on every engine (ruling 660).
    One it holds (`stored`) keeps its type where that holds every value of the node: where
    it widens the engine's type (`_scan.widens`: a decimal of greater precision at the same
    scale), or its numbers widen the `reported` ones. sverify's typing changed, not the data
    (rulings 339 and 644 C). Else it takes the engine's. The write casts the values, raising
    on one that doesn't fit."""
    have = {} if stored is None else {f.name: f.type for f in stored}

    def of(name: str, given: pa.DataType) -> pa.DataType:
        held = have.get(name)
        if held is not None and widens(given, held):
            return held
        if name not in reported:
            return given
        want = reported[name].to_pyarrow()
        if not any(_number(x) for (x,) in _plain(want)):
            return given
        if held is None:
            return leafwise(follow, given, want)
        return held if all(keeps(*ts) for ts in _plain(given, want, held)) else given

    def follow(given: pa.DataType, want: pa.DataType) -> pa.DataType:
        return want if (kind := _number(given)) and _number(want) == kind else given

    def keeps(given: pa.DataType, want: pa.DataType, held: pa.DataType) -> bool:
        kind = _number(given)
        same = kind is not None and kind == _number(want) == _number(held)
        return widens(given, held) or (same and widens(want, held))

    return pa.schema([f.with_type(of(f.name, f.type)) for f in engine], engine.metadata)


def _fit_kinds(where: str, stored: pa.Schema, change: SinkChange) -> None:
    """Refuse to change a table that holds a column as another kind of value than the node
    gives now, such as a text in a table of integers: the write would cast the rows without an
    error (#5575, ruling 654). Another width, unit or encoding is no other kind, and a column
    of NULLs alone takes the table's type."""
    have = {f.name: f.type for f in stored}
    nulls = {}
    for f in change.schema:
        held, given = have.get(f.name), f.type
        given = given.value_type if pa.types.is_dictionary(given) else given
        if held is None or _kind(held) == _kind(given):
            continue
        columns = [rows.column(f.name) for rows in (change.inserts, change.deletes)]
        if any(c.null_count < len(c) for c in columns):
            raise other_kind(where, f.name, held, f.type)
        nulls[f.name] = held
    if nulls:
        change._retype(pa.schema([f.with_type(nulls.get(f.name, f.type)) for f in change.schema]))


def _fit_values(where: str, stored: pa.Schema, change: SinkChange) -> None:
    """Take the types of the table, `stored`, for a change that keeps them, and refuse one
    with a value that doesn't fit. A Delta table of `DECIMAL(9, 2)` took 1.2345 as 1.23,
    and an Iceberg one took a file that nobody could read (#6581, ruling 654). The kinds
    are the same (`_fit_kinds`), and `change.schema` has the table's type already where that
    is the wider one (`sink_types`)."""
    have = {f.name: f.type for f in stored}
    for i, f in enumerate(change.schema):
        held = have.get(f.name, f.type)
        if held == f.type:
            continue
        try:
            change._retype(change.schema.set(i, f.with_type(held)))
        except ValueError as e:  # Arrow's own too
            raise ResumeRefused(
                f"{where}: the table holds column {f.name!r} as {held}, and the node now gives "
                f"{f.type}, with a value that doesn't fit ({first_line(e)}). Nothing was "
                "written; write the node to a new sink"
            ) from e


def _state_key(record: Contract | Stored) -> tuple:
    """What identifies the state a sink's record names: the plan, the source
    versions and the static tables' digests. The versions are one process's
    where a source has a cursor: `Sink._read_apart` tells two jobs apart."""
    return record.plan, sorted(record.sources.items()), sorted(record.digests.items())


def _names_end(record: Contract | Stored) -> bool:
    """Whether `record` says where its final time ends, if it has any."""
    kept = record.retention
    return kept is None or kept["final_through"] is None or final_end(kept) is not None


def _last_final(record: Contract | Stored, end: bool) -> datetime | None:
    """The end of the final time that `record` names, or without `end` the start of its last
    final bucket. The latest there is where it may hold some and can't say which; None if it
    holds none."""
    kept = record.retention
    if kept is None or (kept["final_through"] is None and kept["expired"] == 0):
        return None
    if kept["final_through"] is None:
        return datetime.max.replace(tzinfo=UTC)
    last = (final_end(kept) if end else None) or datetime.fromisoformat(kept["final_through"])
    return last.replace(tzinfo=UTC) if last.tzinfo is None else last


def _cause(
    done: Contract,
    contract: Contract,
    other: bool,
    rolled: list[str],
    changed: str | None,
    context: bool,
) -> str:
    """Why the sink's rows are replaced, in a few words (`SinkWrite.cause`)."""
    if done.plan != contract.plan:
        return "the table holds another plan's rows"
    if done.conditions != contract.conditions:
        changed = remarked(done.conditions or {}, contract.conditions or {})
        return changed or "the table holds rows kept by other conditions"
    if rolled:
        return (
            f"source {', '.join(sorted(rolled))} no longer holds the version the table's rows read"
        )
    if other:
        return "the table holds rows computed from another table of a source's name"
    if changed is not None:
        return changed
    if context:
        return "the view reads the context, which it recomputes on every run"
    raise RuntimeError("a sink's rows are replaced for no reason `_commit` gives")


def _gone(view: IncrementalView, rolled: list[str]) -> Callable[[str, int], bool]:
    """`other_tables`' question to the view's table sources: whether source
    `t` no longer holds version `n` (ruling 515). Each that doesn't goes into
    `rolled`, for the report. Other sources hold every version they read."""

    def gone(t: str, n: int) -> bool:
        if rolled_back(view.pipeline.sources.get(t), n):
            rolled.append(t)
            return True
        return False

    return gone


def _left(view: IncrementalView, contract: Contract, other: Collection[str]) -> list[str]:
    """Which of `other`, the sources whose rows in the sink are of another table, are by now
    another table than `contract` read. No version orders two tables, but an id never comes
    back: asked after the sink's record was read, a source that still is the table read is
    the newer of the two (ruling 650). An error reading an id is raised."""
    out = []
    for t in other:
        src, read = view.pipeline.sources.get(t), contract.table_ids.get(t)
        if read is not None and isinstance(src, _TableSource):
            now = src._id_at(None)
            if now is None or src._named(now) != read:
                out.append(t)
    return out


def _refuse_over_final(
    view: IncrementalView, sink: Sink, stored: Stored, why: str = "", *, foreign: bool = False
) -> None:
    """Refuse to compute `view` again over a sink that may hold final buckets
    (ruling 464): they may be the only copy of their history, as the source
    can have expired their rows. The record decides (`Contract.retention`): it
    names the last bucket final at the commit. A record of 0.11 or earlier has
    no such field, so where the user declared a lateness it is refused too
    (`may_have_dropped`). With `foreign`, another writer changed the sink's rows since the
    record, perhaps on purpose, and no version of the source changes that."""
    from sverify.io._source import Source

    record = stored.retention
    if record is not None and record.get("final_through") is None and record.get("expired") == 0:
        return  # no bucket was final
    if record is None and not may_have_dropped(view, sink, stored):
        return  # the record predates the field, and the view kept every bucket
    if record is not None and record["final_through"] is None:
        # The source's old files were gone at a commit, or the record before said less.
        holds = "may hold final buckets, as its record can't say that the source had every row"
    elif record is not None:
        holds = f"holds final buckets of {record['column']}, through {record['final_through']}"
    else:
        holds = "has a record that predates the field naming its final buckets, so it may hold some"
        if (certain := _certainly_final(view, stored)) is not None:
            holds += f" (at least those starting at or before {certain})"
    if foreign:
        raise SinkKept(
            f"{view.name}: the sink {stored.location} {holds}, and the job cannot resume from it: "
            "another writer changed its rows after sverify's last commit. Nothing was written, and "
            "the table is as that writer left it. Computed from the source as it is now, the view "
            "would replace those buckets, and the source may no longer have their rows. Write the "
            "node to a new sink instead, and keep this table for its final buckets. The new sink "
            "starts from what the source holds, without that writer's change: to delete rows for "
            "good, delete them from the source too"
        )
    why = why.removeprefix("computed: ")
    # A source with a cursor has no versions that a user could bring back.
    cursors = all(isinstance(src, Source) for src in view.pipeline.sources.values())
    back = "" if cursors else ", or bring back the version of the source the sink recorded"
    raise SinkKept(
        f"{view.name}: the sink {stored.location} {holds}, and the job cannot resume from "
        f"it ({why}). Computed from the source as it is now, the view would replace them, "
        "and the source may no longer have their rows. Write the node to a new sink instead, "
        f"and keep this one as the record{back}."
    )


def _certainly_final(view: IncrementalView, stored: Stored) -> Any:
    """The start of the last stored bucket that is certainly final, from the
    sink's rows alone: one starting at least the lateness and a bucket's width
    before the latest stored bucket, as every row's time is at or after its
    bucket's start. None where no stored bucket is. It can miss final buckets
    (the watermark can run ahead of the rows the view keeps), so it names
    buckets in a message and decides nothing."""
    spec = view.retention
    if spec is None or spec.column not in stored.table.column_names:
        return None
    column = stored.table.column(spec.column)
    latest = _call("max", column).as_py()
    if latest is None:
        return None
    final = latest - spec.lateness - spec.width
    return final if _call("min", column).as_py() <= final else None


def with_beside(stored: Stored, commit: Mapping[str, Any]) -> Stored:
    """`stored` with what `commit`, which wrote it, says beside its record
    (`_TableSink._beside`)."""
    fields = json.loads(commit.get(FIELDS_KEY) or "{}")
    return replace(stored, _commit_id=commit.get(COMMIT_KEY), _fields=fields)


def _snapshot_sources(view: IncrementalView) -> dict[str, Any]:
    """The sources of `view` whose versions count this process's reads, and
    whose digest names what they read: those that can't restore (`Source`
    without `restore`), or whose cursor can't be recorded, and a stored node's
    table in memory (`_Kept`)."""
    from sverify.io._source import Source

    sources = view.pipeline.sources.items()
    return {t: s for t, s in sources if isinstance(s, (Source, _Kept)) and not s._by_cursor()}


def _at_cursor(view: IncrementalView, done: Contract | None, contract: Contract) -> set[str]:
    """The sources that this process read up to the cursor `done` records,
    which names their contents whatever the versions are (ruling 526, C1). Not
    one that couldn't restore its table at a cursor: rows before it may be
    gone. A cursor of None names nothing."""
    if done is None:
        return set()
    return {
        t
        for t, src in view.pipeline.sources.items()
        if (cursor := contract.cursors.get(t)) is not None
        and same_cursor(cursor, done.cursors.get(t))
        and not getattr(src, "_unrestored", False)
    }


def _at_or_after(done: Contract, contract: Contract, same: Collection[str] = ()) -> bool:
    """Whether the record `done` is the state `contract` describes or a later
    one: every source at the version this state read or later, or one of
    `same` (`_at_cursor`). The epoch, a
    sum of versions, doesn't tell two states of several sources apart
    (#4321): `a@2, b@1` is neither `a@1, b@2` nor ahead of it."""
    return done.sources.keys() == contract.sources.keys() and all(
        done.sources[t] >= n or t in same for t, n in contract.sources.items()
    )


def _behind(done: Contract, contract: Contract, same: Collection[str] = ()) -> list[str]:
    """The sources that the record `done` read at a later version than
    `contract`, but for those whose versions each job counts for itself: `same`
    (`_snapshot_sources`, `_at_cursor`), and those at another cursor. The same
    contents under a higher version aren't later."""
    return sorted(
        t
        for t, n in contract.sources.items()
        if t not in same
        and t not in contract.cursors
        and done.sources.get(t, n) > n
        and (contract.digests.get(t) is None or contract.digests[t] != done.digests.get(t))
    )


def _same_contents(
    view: IncrementalView, done: Contract, contract: Contract, same: Collection[str] = ()
) -> bool:
    """Whether `done` names the state `contract` does: the same versions,
    one of `same` (`_at_cursor`), or for a source that cannot restore, the
    same content digest."""
    if done.sources.keys() != contract.sources.keys():
        return False
    snapshots = _snapshot_sources(view)
    return all(
        n == done.sources[t]
        or t in same
        or (
            t in snapshots
            and contract.digests.get(t) is not None
            and contract.digests.get(t) == done.digests.get(t)
        )
        for t, n in contract.sources.items()
    )


def _align(view: IncrementalView, done: Contract, contract: Contract, *, kept: bool) -> Contract:
    """Number a source that cannot restore above the version `done`
    records, where `done` records other contents at a version not below
    this process's: two processes number their reads independently, so an
    equal or higher version says nothing about which contents are newer
    (#965). The renumbered version changes nothing (`Source._above`); the
    contract to write is then above `done`'s. Where `done` records the same
    contents at a higher version, the process takes that version, as
    `RefreshSnap.next`'s skip does (ruling 470, #4322); a lower one it keeps,
    since the source's change log is numbered for every reader. So too for a
    source at the record's cursor. Where another writer changed the rows
    since the record (not `kept`), there is no skip: the process replaces
    them at its own version, as `next` does."""
    from sverify.io._source import Source

    moved = False
    at_cursor = _at_cursor(view, done, contract)
    versions = view.pipeline.versions
    for t, src in view.pipeline.sources.items():
        if not isinstance(src, (Source, _Kept)):
            continue
        theirs, ours = done.sources.get(t), contract.sources.get(t)
        if theirs is None or ours is None or theirs < ours:
            continue
        digest = contract.digests.get(t)
        same = digest is not None and digest == done.digests.get(t)
        if src._by_cursor():
            same = t in at_cursor
            if not same:  # the numbers are this process's (`Sink._read_apart`)
                continue
        if same and (theirs == ours or not kept):
            continue
        if src._number() != ours or versions.get(t) != ours:
            continue
        versions[t] = src._above(theirs - 1 if same else theirs, keeps=True)
        moved = True
    return view_contract_record(view) if moved else contract


@dataclass
class _Write:
    inserts: pa.Table | None
    deletes: pa.Table | None


class _Kept:
    """A stored node's table as this process wrote it: the source of the
    nodes reading it when the sink has none. Each write is a version. Another
    job counts its own, so a sink downstream records `digest` as well (#6086)."""

    _forgets = False

    def __init__(self, name: str):
        self.name = name
        self.version = 0
        self.at: tuple[IncrementalView, int, tuple | None] | None = None
        """The view whose state it holds, that state's serial, and the sink's
        record of it (`_state_key`), None where that isn't known."""
        self.table: pa.Table | None = None
        self.log: ChangeLog[_Write] = ChangeLog(KEEP)
        self.other: str | None = None
        """Why this process doesn't have the sink's rows: they are read from
        nowhere until it writes them (`ahead`, `without`)."""
        self._digest: str | None = None

    @property
    def digest(self) -> str | None:
        """The content digest of the table, computed once a node reads it."""
        if self._digest is None and self.table is not None:
            self._digest = content_digest(self.table)
        return self._digest

    def _by_cursor(self) -> bool:
        return False

    def _number(self) -> int:
        """The version it holds now (`Source._number`)."""
        return self.version

    def put(
        self,
        table: pa.Table,
        change: tuple[pa.Table, pa.Table] | None,
        at: tuple[IncrementalView, int, tuple | None],
    ) -> None:
        """The next version: `table`, the state `at`, which `change` (inserts,
        deletes) made from the last, or which replaces it (None). It takes
        effect in one statement, as an interrupt can come between two."""
        version = self.version + 1
        log = (
            self.log.emptied(version) if change is None else self.log.plus(version, _Write(*change))
        )
        self._digest = None  # first, so that no new rows ever have an old digest
        self.version, self.log, self.table, self.at, self.other = version, log, table, at, None

    def _resume_after(self, version: int, cursor: object = None, digest: object = None) -> None:
        """Number the versions above `version`, which a sink downstream
        recorded in an earlier process (`sverify.io.Source._resume_after`;
        a stored node records no cursor)."""
        if self.table is None:
            self.version = max(self.version, version)
        else:
            self._above(version)

    def _above(self, version: int, *, keeps: bool = True) -> int:
        """Number the table `version + 1`, if it is not above (`Source._above`)."""
        if self.version <= version:
            log = self.log.plus(version + 1, _Write(None, None))
            self.version, self.log = version + 1, log
        return self.version

    def ahead(self, location: str) -> None:
        """Another writer committed newer rows to `location` than this
        process computed: the nodes reading this one have no rows to read."""
        self.other = (
            f"another writer is ahead of this process in {location}, "
            "and the sink has no reader for its rows (`Sink.source`); "
            "refresh the node again once its sources reach that writer's versions"
        )

    def without(self, location: str) -> None:
        """This process has no row of some final buckets that `location` holds:
        an earlier one or another job wrote them."""
        self.other = (
            f"the sink {location} holds final buckets that this process doesn't have, and they "
            "can't be read back, so a node that reads it would miss them. Nothing was written "
            f"for that node. To let it read them, {READ_BACK}; or write both nodes to new sinks"
        )

    def _table(self) -> pa.Table:
        if self.other is not None:
            raise RuntimeError(f"{self.name}: {self.other}")
        if self.table is None:
            raise RuntimeError(f"{self.name} has not been written yet")
        return self.table

    def schema(self) -> pa.Schema:
        return self._table().schema

    def latest(self) -> int:
        self._table()
        return self.version

    def snapshot(self, version: int | None = None) -> Snapshot:
        if version not in (None, self.version):
            raise ValueError(f"{self.name} keeps only its latest write, v{self.version}")
        return Snapshot(version=self.version, table=self._table(), facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        table = self._table()
        if until not in (None, self.version):
            raise ValueError(f"{self.name} keeps only its latest write, v{self.version}")
        if since == self.version:
            return SourceBatch.unchanged(since)
        writes = self.log.since(since)
        if writes is None:
            return SourceBatch.from_snapshot(
                since, self.version, table, why=f"{self.name} was rewritten since v{since}"
            )
        empty = table.schema.empty_table()

        def rows(tables: list[pa.Table | None]) -> pa.Table:
            kept = [to_schema(t, table.schema) for t in tables if t is not None]
            return pa.concat_tables([*kept, empty])

        return SourceBatch.from_changes(
            since,
            self.version,
            inserts=rows([w.inserts for w in writes]),
            deletes=rows([w.deletes for w in writes]),
            assumes=f"Δ as written to {self.name} v{since}→v{self.version}",
            schema=table.schema,
        )


class _FnSink(Sink):
    def __init__(self, fn: Callable[[pa.Table], Any], name: str, credentials: Credentials):
        super().__init__(name, credentials=credentials)
        self.fn = fn
        self._handed: tuple[IncrementalView, int] | None = None
        """The view and serial of the state `fn` holds."""

    def write(self, change: SinkChange) -> SinkWrite:
        view, held = change._view, self._handed
        # It records no contract, so `change` is always the whole table: ask
        # the view whether any row differs from what `fn` got (#4323, K84).
        since = view.changes_since(held[1]) if held and held[0] is view else None
        same = since is not None and not since.num_rows
        if not same:
            self._handed = None  # if `fn` raises, it may hold these rows or the last ones
            self.fn(change.table)
        self._handed = view, view.serial
        return SinkWrite(
            mode="update" if same else "overwrite",
            version=None,
            contract=change.contract,
            inserts=0 if same else change.table.num_rows,
            deletes=0,
        )


def sink_from(
    fn: Callable[[pa.Table], Any],
    *,
    name: str,
    credentials: Credentials = None,
) -> Sink:
    """A sink that passes the node's whole table to `fn` whenever it
    changes: `node.write(sink_from(save, name="paid"))`.

    Each state is written once per process: a refresh that changes nothing
    does not call `fn`. A restarted job calls it again with the table it
    computes.

    Args:
        fn: Called with the table (an Arrow table) to store; what it returns
            is ignored.
        name: The stored table's name in the plans that read it.
        credentials: The credentials `fn` writes with, as for `Sink`:
            secrets by name or reference, or a `Storage`. Read a secret
            inside `fn` with `Secret(name).value()`. Default: none.

    Returns:
        The sink.

    Examples:
        ```python
        import pyarrow as pa
        import sverify as sv
        from sverify.io import StaticSource, sink_from

        orders = StaticSource(pa.table({"id": [1, 2], "amount": [30, 5]}), name="orders")


        @sv.transform()
        def big_orders(orders):
            return orders.filter(orders.amount > 10)


        big = big_orders(orders).write(
            sink_from(lambda t: t.to_pandas().to_csv("big.csv"), name="big")
        )
        ```
    """
    return _FnSink(fn, name, credentials)
