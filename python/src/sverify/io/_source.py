"""Sources you write yourself: one `read(since)` method that returns the
new rows and a cursor, as in data-warehousing-with-polars.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release. The
public names (`Source`, `Batch`, `from_query`, `from_frame`, `from_files`)
are re-exported by `sverify.io`.

A `Source` turns its batches into the versioned model the pipeline runs on
(`VersionedSource`): each batch that changes something is a new version, the
source keeps the table as of its latest version in memory, and it gives
the change between two versions as an append (trusted), a change (trusted)
or the diff of two full reads (exact). It has no metadata, so preconditions
on it are checked on the rows.
"""

from __future__ import annotations

import copy
import json
import os
import weakref
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, ClassVar, Literal

import pyarrow as pa
import pyarrow.compute as pc

from sverify._cursor import same_cursor
from sverify._pipe import Pipeable
from sverify._retention import SinkKept
from sverify._store import default_store
from sverify._to_schema import to_schema
from sverify._weighted import ChangeLog, change_of, split, weightless
from sverify.engine import plain_schema
from sverify.incremental import (
    Snapshot,
    SourceBatch,
    _apply_change,
    _check_fits,
    content_digest,
    snapshot_diff,
)
from sverify.io._common import UNRECORDED, cursor_json, cursor_value
from sverify.io._credentials import Credentials, declared
from sverify.io._secrets import Secret
from sverify.io._storage import Storage

Kind = Literal["append", "snapshot", "changes"]

KEEP = 64
"""Batches a source keeps, so nodes that fell behind by more read the
latest table instead (and are recomputed)."""


@dataclass(frozen=True, kw_only=True)
class Batch:
    """What a `Source` read: new rows and the cursor to read from next time.

    Built by keyword: a source of your own returns one.

    Attributes:
        table: The rows, as an Arrow table, a record batch reader or an Arrow
            stream (read once), a Polars or pandas DataFrame, a Polars
            LazyFrame, or anything else `pyarrow.table` accepts. What
            they are depends on `kind`.
        cursor: Where the next read starts: `read(since=cursor)`. Any value,
            such as the greatest timestamp read or the files read so far.
            Default: None.
        kind: `"append"`: `table` is rows added since the last read (the
            default). `"snapshot"`: `table` is the whole table; the source
            diffs it against the last read. `"changes"`: `table` is rows
            added and `deletes` rows removed (one copy each).
        deletes: With `kind="changes"`, the rows removed, in the same forms
            as `table`. Default: None.
    """

    table: Any
    cursor: Any = None
    kind: Kind = "append"
    deletes: Any = None

    def __post_init__(self) -> None:
        if self.kind not in ("append", "snapshot", "changes"):
            raise ValueError(f"unknown batch kind {self.kind!r}: append, snapshot or changes")
        if self.deletes is not None and self.kind != "changes":
            # The source would drop them while its cursor moves past them (#4271).
            raise ValueError(
                f'a batch of kind "{self.kind}" carries no deletes: return '
                'Batch(kind="changes", table=..., deletes=...)'
            )


def as_arrow(data: Any) -> pa.Table:
    """`data` as an Arrow table: an Arrow table or record batch reader, a
    Polars DataFrame or LazyFrame, a pandas DataFrame, or what
    `pyarrow.table` accepts."""
    if isinstance(data, pa.Table):
        return data
    if isinstance(data, pa.RecordBatchReader):
        return data.read_all()
    # Which library made the data, read from its type: a frame's own
    # conversion, not a branch on the engine that runs the plan.
    module = type(data).__module__.split(".")[0]
    if module == "polars":  # the library that made `data`, not an engine
        if hasattr(data, "collect"):
            # Polars's streaming engine, whatever the settings say
            # (`polars_engine.collect_streaming`).
            data = data.collect(engine="streaming")
        return data.to_arrow()
    if module == "pandas":
        return pa.Table.from_pandas(data, preserve_index=False)
    return pa.table(data)


@dataclass
class _Entry:
    inserts: pa.Table
    deletes: pa.Table
    kind: Kind | None
    """None: a version that changes nothing (`_resume_after`)."""
    cursor: Any = None
    """The cursor read at this version."""


@dataclass
class _State:
    version: int
    table: pa.Table
    cursor: Any = None
    log: ChangeLog[_Entry] = field(default_factory=lambda: ChangeLog(KEEP))
    oldest: int = 0
    """The oldest version `snapshot` gives: versions below it are an
    earlier process's, or the table before the first read."""
    restored: bool = False
    """The table is what `restore` returned."""
    start: Any = UNRECORDED
    """The cursor `restore` was given, at version `oldest`."""
    restored_digest: str | None = None
    """The content digest at version `oldest`, if the source restored by it."""
    named: Any = UNRECORDED
    """The cursor the latest version was read at. `cursor` is past it once a
    batch without rows came: that moves the cursor and not the version, and
    the nodes of a job must record one cursor for one version."""
    fresh: bool = True
    """Nothing but the schema was handed out yet: no version was read."""
    gone: str = ""
    """What the source no longer had of the restored table (`_gone`)."""
    absent: frozenset[str] = frozenset()
    """The files that this was (`Source._absent`)."""
    digest: tuple[int, str] | None = None
    """The version and `content_digest` of its table, once computed."""
    committed: weakref.WeakKeyDictionary[object, tuple[int, int]] = field(
        default_factory=weakref.WeakKeyDictionary
    )
    """The version each reader committed before its latest one, and that one,
    in a restored state (`consumed`)."""


def _numbered(st: _State, version: int, *, keeps: bool = False) -> _State:
    """`st` numbered `version + 1`, if it is not above (`Source._above`)."""
    if st.version > version:
        return st
    empty = st.table.schema.empty_table()
    log = st.log.plus(version + 1, _Entry(empty, empty, None, st.named))
    return replace(st, version=version + 1, log=log, oldest=st.oldest if keeps else version + 1)


class Source(Pipeable, ABC):
    """A table you read yourself: subclass it and implement `read`.

    `read(since)` returns what is new since the cursor of the last read (a
    `Batch`), or None if nothing is. The first read gets `since=None` and
    returns the whole table. Each batch that changes something is a new
    version of the source (1, 2, ...), and a refresh gives the nodes reading
    it exactly the change between their version and the latest:

    - `kind="append"` batches are the rows added. That rests on an
      assumption, such as "rows are only ever appended, in order of `ts`":
      state it as `assumes`, and the refresh report repeats it.
      `refresh(audit=True)` reads the whole table again (`reread`) and
      raises `AuditError` where the assumption broke. A restarted job's
      first audited refresh also compares the rows its sink stored with the
      nodes' recomputation on the restored table, over the buckets a node
      still maintains: a row that changed at or below the cursor shows
      there if the stored rows would differ with it. A late row that every
      node filters out is not found, nor is one that arrived late into a
      final bucket.
    - `kind="snapshot"` batches are the whole table. The source diffs each
      against the last, so the change is exact and nothing is assumed.
    - `kind="changes"` batches are rows added and removed, trusted as read.

    The source keeps the whole table (all columns) as of its latest version
    in memory, in the Python process. It needs it for `snapshot`, to diff
    `kind="snapshot"` batches and to digest what a restarted job reads; the
    views' joins and keys read the pipeline's own copy in the engine's
    store. That table is state sverify holds, of the size of the input, and
    the 1.0 size bar of #1329 does not cover it. It has no metadata:
    preconditions on it are checked on the rows. Versions count reads, and a
    sink records the version of each source next to its cursor. A restarted
    job reads the whole table again, unless the source implements `restore`:
    then it starts from the table as of the cursor its sink recorded, and
    the first refresh reads only what is new since (`read(cursor)`). A
    source that cannot restore has its sink record a digest of its contents:
    a restarted job whose first read has the recorded digest resumes there,
    and writes nothing. Otherwise its stored nodes are recomputed and
    written again in full, with versions above the ones their sink recorded,
    so the sink still writes exactly once; a sink that holds other contents
    at a version this process also reached is written over.

    Args:
        name: The table's name in the plans that read it.
        schema: The table's schema. With it, building a node proves the
            transform's contract without reading the source, so the first
            read happens at the first refresh; it is needed when the first
            read may return nothing. Default: the first batch's.
        assumes: What the batches rest on, such as `"rows are only
            appended, in order of ts"`. Default: None.
        on_violation: What a refresh does with a batch that breaks a
            precondition on this source, for transforms that set no
            `on_violation` of their own: `"error"`, `"quarantine"` or
            `"hold"` (see `sverify.transform`). Default: None,
            `"error"`.
        credentials: The credentials `read` uses, so reports list them:
            secrets by name or reference (`sverify.io.Secret`), or a
            `Storage`, whose scope says whether the table is inside.
            sverify never opens anything with them. Default: none.

    Attributes:
        name: The table's name in the plans that read it.
        assumes: What the batches rest on, or None.
        credentials: The credentials declared, as secrets and `Storage`s.
        on_violation: What a refresh does with a batch that breaks a
            precondition, for transforms that set none: `"error"`,
            `"quarantine"`, `"hold"`, or None (`"error"`).

    Examples:
        A source reading new rows from a list, by an increasing id:

        ```python
        import pyarrow as pa
        import sverify as sv
        from sverify.io import Batch, Source

        rows = [{"id": 1, "amount": 30}, {"id": 2, "amount": 5}]


        class Orders(Source):
            def read(self, since):
                new = [r for r in rows if since is None or r["id"] > since]
                if not new:
                    return None
                return Batch(table=pa.Table.from_pylist(new), cursor=new[-1]["id"])


        @sv.transform()
        def big_orders(orders):
            return orders.filter(orders.amount > 10)


        big = big_orders(Orders("orders", assumes="ids only grow"))
        big.refresh()
        rows.append({"id": 3, "amount": 50})
        print(big.refresh())
        # big_orders:
        #   orders@v1→v2: 1 insert(s), 0 delete(s); Δ trusted as rows appended
        #   to orders v1→v2, assuming ids only grow; reads orders in place at v2,
        #   its deletes found against the table it holds
        #   view big_orders: orders@v2
        ```
    """

    name: str = "table"
    _forgets: ClassVar[bool] = True
    """Whether rows can leave the source without a delete, so that a stored
    node may hold rows no recompute gives back (#5137). A source's snapshots
    and reported deletes say what left; a source that only appends doesn't.
    True unless a kind says otherwise. A source without `restore` isn't asked:
    a restart reads it whole and replaces the sink, on an upgrade as ever."""

    _adds_only: ClassVar[bool] = False
    """Whether every batch only adds rows, by construction. False where it is
    not known: rows may leave such a source."""

    assumes: str | None = None
    credentials: tuple[Secret | Storage, ...] = ()
    """The secrets the source reads with, by name (#778)."""
    _declared: pa.Schema | None = None
    _state: _State | None = None
    _base: int = 0
    _unrestored: bool = False
    """A resume at `_base` did not restore: the first read is numbered
    above it, empty or not, so no node resumes over it (#4320)."""
    _vouches: str | None = "its deletes found against the table it holds"
    """A pipeline reads the source's table in place, at the version it
    consumed (ruling 333): `_take` diffs a snapshot against the table it
    holds, and checks a change batch's deletes against it (`_changed`)."""

    def __init__(
        self,
        name: str,
        *,
        schema: pa.Schema | None = None,
        assumes: str | None = None,
        on_violation: Literal["error", "quarantine", "hold"] | None = None,
        credentials: Credentials = None,
    ):
        from sverify._quarantine import check_policy

        self.name = name
        self.credentials = declared(credentials)
        self.on_violation = check_policy(on_violation)
        self._declared = schema
        if assumes is not None:
            self.assumes = assumes

    _caught_up = False
    """This is a node's own copy, which took over the state the others read."""
    _absent: frozenset[str] = frozenset()
    """The files of the cursor that the last `restore` found gone, for a source
    that reads files: the cursor has them, and the table lacks their rows."""

    _at_cursors: dict[str, tuple[pa.Table, frozenset[str]]] | None = None
    """During a refresh, the table at each cursor asked for, and what it lacks (`_restored`):
    `restore` is called once for each, whatever the number of nodes."""

    _restarts = 0
    """How often the source started over (`_start_over`): a node whose state
    was built before it started over last starts over too."""

    def _start_over(self) -> None:
        """Forget what was read, as a new process does: another job wrote a
        sink from another read of this source (#4315)."""
        self._state, self._base, self._unrestored = None, 0, False
        self._restarts += 1

    @abstractmethod
    def read(self, since: Any) -> Batch | None:
        """What is new since the last read.

        Args:
            since: The cursor of the last batch read, or None on the first
                read (and after a batch whose cursor is None).

        Returns:
            The new rows (`Batch`), or None if nothing is new.
        """

    def reread(self, cursor: Any) -> Any:
        """The whole table as of `cursor`, read again from scratch, for
        `refresh(audit=True)`. Override it to read only up to `cursor`, so
        rows that arrive meanwhile are not reported as a mismatch.

        Args:
            cursor: The cursor of the latest batch.

        Returns:
            The rows, in any form `Batch.table` takes. Default: the table of
            `read(None)`, or no rows.
        """
        batch = self.read(None)
        return self._st().table.schema.empty_table() if batch is None else batch.table

    def restore(self, cursor: Any) -> Any:
        """The whole table as of `cursor`, a cursor that a sink recorded in
        an earlier process, so a restarted job resumes from its sinks.
        Override it for a source whose cursors last: a log's sequence
        number, a high-water mark, the files read. Then `read(cursor)` must
        return what is new since, and the next refresh is incremental. A
        sink records the cursor if it has a JSON form (see
        `Batch.cursor`). It stores it in clear, in the table's own metadata,
        where every reader of the table can read it: a cursor must not be a
        credential, a signed URL or a token that grants access.

        The restored table is trusted to be the table the stored nodes were
        computed from. `refresh(audit=True)` reads the whole table again on
        later batches, and compares the rows a restarted job's sink stored
        with the recomputation (`AuditError`).

        It may be called between two reads, too, on a shallow copy of the
        source, which shares its consumer or connection: a node that is at
        another read than the job's source catches up from the table at its
        own cursor, and its stored rows are compared with it. So `read` must
        start at the cursor it is given, and not where a consumer stands after
        its last call.

        Args:
            cursor: The cursor the sink recorded, as `read` returned it
                (datetimes, dates, decimals, bytes and tuples come back as
                they were).

        Returns:
            The rows, in any form `Batch.table` takes, or None if the
            cursor is no longer valid (the rows it points to are gone):
            then the job reads the whole table, `read(None)`, and recomputes.
            Default: None.
        """
        return None

    # -- the versioned source the pipeline reads -----------------------------

    def schema(self) -> pa.Schema:
        """The table's schema: `schema=` without reading, else the first
        batch's."""
        if self._state is None and self._declared is not None:
            return plain_schema(self._declared)
        return self._st().table.schema

    def latest(self) -> int:
        """Read what is new, and return the latest version."""
        if self._state is None:
            return self._st().version
        self._state.fresh = False
        # A copy: a reader that moves its cursor and then raises leaves the committed
        # one as it was (#5748).
        self._take(self.read(_copied(self._state.cursor)))
        return self._state.version

    def snapshot(self, version: int | None = None) -> Snapshot:
        """The table as of a version: the latest read, or an earlier
        version whose batches the source still keeps.

        Args:
            version: The version, or None for the latest.

        Returns:
            The version and the rows, with no facts.

        Raises:
            ValueError: The source no longer keeps `version`'s batches, or
                `version` is newer than the latest.
        """
        st = self._st()
        st.fresh = False
        if version is None or version == st.version:
            return Snapshot(version=st.version, table=st.table, facts=[])
        if not max(st.log.floor, st.oldest) <= version < st.version:
            raise ValueError(f"{self.name} no longer keeps v{version} (latest: v{st.version})")
        entries = st.log.since(version)
        if not entries:
            return Snapshot(version=version, table=st.table, facts=[])
        change = pa.concat_tables([change_of(e.deletes, e.inserts) for e in entries])
        if any(e.deletes.num_rows for e in entries):
            # Added up: a row that one batch added and a later one removed isn't there to undo.
            change = default_store().consolidated(change)
        return Snapshot(version=version, table=_apply_change(st.table, change, self.name), facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        """The change from version `since` to the latest, as a refresh reads
        it: the batches read in between.

        Args:
            since: The version the node's state was computed from.
            until: The latest version, or None for it.

        Returns:
            The rows the batches added and removed, or, if they are no
            longer kept, the latest table.

        Raises:
            ValueError: `until` is not the latest version.
        """
        st = self._st()
        st.fresh = False
        if until not in (None, st.version):
            raise ValueError(f"{self.name} keeps only its latest read, v{st.version}")
        if since == st.version:
            return SourceBatch.unchanged(since, schema=st.table.schema)
        entries = st.log.since(since)
        if entries is None:
            return SourceBatch.from_snapshot(
                since, st.version, st.table, why=f"{self.name}'s batches since v{since} are gone"
            )
        kinds = {e.kind for e in entries if e.kind is not None}
        span = f"{self.name} v{since}→v{st.version}"
        texts = []
        if "append" in kinds:
            texts.append(f"Δ trusted as rows appended to {span}")
        if "changes" in kinds:
            texts.append(f"Δ trusted as the changes read from {span}")
        if "snapshot" in kinds:
            texts.append(f"Δ = the difference of full reads of {span}")
        trusted = "; ".join(texts)
        if self._caught_up:
            trusted = f"Δ = the latest read of {self.name} − its table at the recorded cursor"
        if texts and not self._caught_up and self.assumes and kinds != {"snapshot"}:
            trusted += f", assuming {self.assumes}"
        schema = st.table.schema
        return SourceBatch.from_changes(
            since,
            st.version,
            inserts=pa.concat_tables([e.inserts for e in entries] or [schema.empty_table()]),
            deletes=pa.concat_tables([e.deletes for e in entries] or [schema.empty_table()]),
            assumes=trusted,
            mode="snapshot_diff" if kinds == {"snapshot"} else "change_feed",
            schema=schema,
        )

    # -- internals ------------------------------------------------------------

    def consumed(self, reader: object, version: int) -> None:
        """`reader` has committed `version`: the log drops the batches every
        reader has read (`ChangeLog.consumed`). A source that a restarted job
        restored stays one version behind each reader: a node commits before
        the next one resumes, at the version its own sink recorded, and the
        log may not know that one yet (#5356)."""
        st = self._state
        if st is None:
            return
        if st.restored:
            before, now = st.committed.get(reader, (version, version))
            if version != now:
                before = now
            st.committed[reader] = before, version
            version = before
        st.log.consumed(reader, version)

    def _awaits(self, node: object, version: int) -> None:
        """`node` resumes at `version`, as its sink recorded: the log keeps
        what came after it until the node has (`_resumed`), also over
        refreshes in which it is held or fails."""
        if self._state is not None:
            self._state.log.readers[node] = version

    def _resumed(self, node: object) -> None:
        """`node` has its state: from here on its pipeline is the reader."""
        if self._state is not None:
            self._state.log.readers.pop(node, None)

    def _st(self) -> _State:
        """The state, reading the table the first time."""
        if self._state is None:
            batch = self.read(None)
            schema = self._declared
            if schema is None:
                if batch is None:
                    raise ValueError(
                        f"{self.name}: the first read returned nothing; give the source schema="
                    )
                # Read once: a record batch reader or an Arrow stream is used up by the
                # schema, and the rows are then taken from nothing (#5728).
                batch = replace(batch, table=as_arrow(batch.table))
                schema = batch.table.schema
            schema = plain_schema(schema)
            st = self._next(_State(self._base, schema.empty_table()), batch)
            st.oldest = st.version
            self._state = _numbered(st, self._base) if self._unrestored else st
        return self._state

    def _fit(self, data: Any, schema: pa.Schema | None = None) -> pa.Table:
        schema = schema or self._st().table.schema
        table = as_arrow(data)
        try:
            picked = table.select(schema.names)
            fitted = to_schema(picked, schema)
            for col, back, f in zip(picked.columns, fitted.columns, schema, strict=True):
                if pa.types.is_floating(col.type):  # text and decimals are cast as before
                    _check_fits(col, back, f)  # Arrow rounds a double to a float (#5747)
            return fitted
        except (KeyError, ValueError, pa.ArrowException) as e:
            raise ValueError(
                f"{self.name}: a batch does not fit the source's schema "
                f"({', '.join(f'{f.name}: {f.type}' for f in schema)}): {e}"
            ) from e

    def _take(self, batch: Batch | None) -> None:
        """Make `batch` the next version, if it changes anything."""
        assert self._state is not None
        self._state = self._next(self._state, batch)

    def _next(self, st: _State, batch: Batch | None) -> _State:
        """The state after `batch`. `st` stays as it is: the cursor moves on
        together with the rows it passed, or not at all (#6089)."""
        if batch is None:
            return st
        empty = st.table.schema.empty_table()
        cursor = _copied(batch.cursor)  # the reader may go on moving its own (#5748)
        rows = self._fit(batch.table, st.table.schema)
        if batch.kind == "append":
            inserts, deletes = rows, empty
            table = pa.concat_tables([st.table, rows]) if rows.num_rows else st.table
        elif batch.kind == "snapshot":
            if rows.equals(st.table):
                inserts = deletes = empty
            elif not st.table.num_rows:
                # A snapshot over an empty table is all new. A node's schema may be read from
                # it before any engine is named, so it asks for none (#5003).
                inserts, deletes = weightless(rows), empty
            else:
                inserts, deletes = split(snapshot_diff(st.table, rows))
            table = rows
        else:
            inserts = rows
            deletes = empty if batch.deletes is None else self._fit(batch.deletes, st.table.schema)
            table = self._changed(st.table, inserts, deletes)
        if not inserts.num_rows and not deletes.num_rows:
            named = cursor if st.named is UNRECORDED else st.named
            return replace(st, cursor=cursor, named=named)
        return replace(
            st,
            version=st.version + 1,
            table=table,
            cursor=cursor,
            named=cursor,
            log=st.log.plus(st.version + 1, _Entry(inserts, deletes, batch.kind, cursor)),
        )

    def _changed(self, table: pa.Table, inserts: pa.Table, deletes: pa.Table) -> pa.Table:
        """`table` after a batch of kind `"changes"`: `deletes` removed (one
        copy each) and `inserts` added. A delete that finds no row raises, so
        the deletes a pipeline gets are rows of the table the source holds
        (`_vouches`). A source that knows the result without the work
        overrides it, and its docstring says how its deletes are vouched for."""
        return _apply_change(table, change_of(inserts, deletes), self.name)

    def _fingerprint(self) -> str | None:
        """What identifies the source where it has no table id, for a sink
        to record (`Contract.fingerprints`): such as a server's location and
        a table's name on it. None (the default) where the source names no
        place, and a sink cannot tell it from another."""
        return None

    def _durable(self) -> bool:
        """Whether the source's cursors last across processes (`restore`)."""
        return type(self).restore is not Source.restore

    def _by_cursor(self) -> bool:
        """Whether the cursor names what was read, for a sink to record. Else
        the content digest does, as for a source that can't restore: a cursor
        of None names nothing, and one without a JSON form (a NaN, a duration)
        can't be recorded (ruling 526, amendment A)."""
        if not self._durable():
            return False
        cursor = None if self._state is None else cursor_json(self._state.cursor)
        return self._state is None or (cursor is not None and cursor is not UNRECORDED)

    def _cursor_at(self, version: int) -> Any:
        """The cursor read at `version`, for a sink to record, or
        `UNRECORDED` (the cursors do not last, or `version` is not kept)."""
        st = self._state
        if st is None or not self._durable():
            return UNRECORDED
        if version == st.version:
            return st.named
        entry = st.log.at(version)
        return UNRECORDED if entry is None else entry.cursor

    def _restored_as(self, cursor: Any) -> int | None:
        """The version this process restored the source at, if a sink's record
        with `cursor` (its JSON form) names that very state: the source was
        restored with this cursor, so a source object of the node's own would
        have been given the same table. The record's number doesn't matter
        (#5384, ruling 534). None for another cursor, or once the log has
        dropped the state."""
        st = self._state
        if st is None or st.start is UNRECORDED or cursor is UNRECORDED:
            return None
        if st.log.floor > st.oldest or not same_cursor(cursor_json(st.start), cursor):
            return None
        return st.oldest

    def _at(self, version: int, cursor: Any, digest: str | None) -> Source | None:
        """A copy of this source that stands where a node's record says, as a
        source object of the node's own would (ruling 538). None where the
        source can't be restored there."""
        own = copy.copy(self)
        own._start_over()
        own._resume_after(version, cursor, digest=digest)
        return own if own._state is not None and own._state.restored else None

    def _lacked_by(self, shared: Source) -> str:
        """The rows of this copy at a record that the latest read of `shared`
        lacks, for a source whose rows never leave it; "" without one."""
        st, now = self._state, shared._state
        if not self._adds_only or st is None or now is None:
            return ""
        return self._lacks(split(snapshot_diff(st.table, now.table))[1])

    def _lacks(self, gone: pa.Table) -> str:
        if not gone.num_rows or not self._adds_only:
            return ""
        return (
            f"{self.name}'s table at the recorded cursor has {gone.num_rows} row(s) that its "
            "latest read lacks"
        )

    def _catch_up(self, shared: Source) -> str | None:
        """Take over the state of `shared`, which this is a copy of: one batch,
        the difference of the two tables. Never the batches `shared` holds
        since this version, whose number is another read's (#4315). Why not, if
        it can't."""
        st, now = self._state, shared._state
        if st is None or now is None or not st.restored or st.version > now.version:
            return "the source has no later read"
        if st.version == now.version and same_cursor(
            cursor_json(st.cursor), cursor_json(now.cursor)
        ):
            return None  # `shared` stands at this record: another source is apart
        inserts, deletes = split(snapshot_diff(st.table, now.table))
        if lacks := self._lacks(deletes):
            return f"{lacks}: rows below the cursor changed, or the read hasn't got there yet"
        self._state = replace(
            st,
            version=now.version,
            table=now.table,
            cursor=now.cursor,
            named=now.named,
            log=st.log.plus(now.version, _Entry(inserts, deletes, "snapshot", now.named)),
        )
        self._caught_up = True
        return None

    def _unread(self, shared: Source) -> str:
        """What `shared` counts as read and can't give this copy, whose record
        lacks it, in words; "" for a source that can't tell."""
        return ""

    def _stands_at(self, version: int, cursor: Any, digest: str | None) -> bool:
        """Whether a sink's record is this source's state at `version`, for a
        source this process restored: whether it had the `cursor` recorded (its
        JSON form) there, or, for a source whose cursors don't last, contents
        with the `digest`. The number alone says nothing: two processes, or two
        nodes of one job refreshed apart, number their reads independently
        (#4315, #5368). A record without either is no state of it."""
        if self._restored_as(cursor) is not None:
            return True
        st = self._state
        if st is None or not st.restored or not max(st.log.floor, st.oldest) <= version:
            return False
        if version > st.version:
            return False
        if cursor is not UNRECORDED:
            entry = st.log.at(version)
            read = [st.start if version == st.oldest else UNRECORDED]
            read += [] if entry is None else [entry.cursor]
            # An earlier release recorded the cursor after batches without rows.
            read += [st.named, st.cursor] if version == st.version else []
            return any(c is not UNRECORDED and same_cursor(cursor_json(c), cursor) for c in read)
        if digest is None:
            return False
        if version == st.oldest and st.restored_digest is not None:
            return st.restored_digest == digest
        return content_digest(self.snapshot(version).table) == digest

    def _read_otherwise(self, version: int, cursor: Any, digest: str | None) -> bool:
        """Whether a restored source has something else at `version` than a
        sink's record says (`_stands_at`). False for a version it no longer
        keeps: reading that fails by itself, and says so."""
        st = self._state
        if st is None or not st.restored or version < max(st.log.floor, st.oldest):
            return False
        return not self._stands_at(version, cursor, digest)

    @property
    def digest(self) -> str | None:
        """The content digest of the table as of the latest version, for a
        source whose cursors do not last (`restore`): its versions count
        this process's reads, so a sink records the digest with the version
        and tells other contents at the same version. None where the cursor
        does (`_by_cursor`)."""
        st = self._state
        if st is None or self._by_cursor():
            return None
        if st.digest is None or st.digest[0] != st.version:
            st.digest = (st.version, content_digest(st.table))
        return st.digest[1]

    def _resume_after(
        self, version: int, cursor: Any = UNRECORDED, digest: str | None = None
    ) -> None:
        """A sink recorded this source at `version` in an earlier process,
        with `cursor` (its JSON form, `cursor_json`) if it recorded one.

        If no version was read yet and `restore` gives the table as of the
        cursor, the source starts at `version` with that table: a stored
        node resumes from its sink, and the next read is `read(cursor)`. A
        read made only for the schema is dropped. Else number the versions
        of this process above `version`, so that they keep growing: the
        table read so far (or the first read) becomes version `version +
        1`, unless the record is a state it has (`_stands_at`). Of several
        sinks' records, only the greatest version restores, and of equal
        versions the first in the run's order.

        A source that cannot restore restores by `digest`, the content digest
        the sink recorded: if its first read has it, that read is the table
        at `version`, and the node resumes from its sink (#889)."""
        if digest is not None and cursor is UNRECORDED and self._digest_restores(version, digest):
            return
        st = self._state
        if st is not None and not st.fresh:
            if not self._stands_at(version, cursor, digest):
                self._above(version, keeps=st.restored)
            elif version >= st.version:
                # The record's number may be the higher one. A later write of
                # its node must be above it; the read it names may be at it.
                latest = version == st.version
                if cursor is not UNRECORDED:
                    latest = any(same_cursor(cursor_json(c), cursor) for c in (st.named, st.cursor))
                self._above(version - 1 if latest else version, keeps=True)
            return
        highest = version >= self._base
        self._base = max(self._base, version)
        if not highest or (st is not None and st.restored and st.oldest >= version):
            if st is not None and st.restored and not self._stands_at(version, cursor, digest):
                # The node is computed again: at the number its sink has, the
                # write would be taken for the one it holds (#5368).
                self._above(version, keeps=True)
            return
        restored = self._restored(version, cursor)
        self._unrestored = restored is None
        if restored is not None:
            if st is not None:
                # A node whose record came first still waits (`_awaits`).
                restored.log.readers.update(st.log.readers)
            self._state = restored
        elif st is not None and st.restored:
            self._state = None  # read the whole table, above `version`
        elif st is not None:
            self._above(version)

    def _digest_restores(self, version: int, digest: str) -> bool:
        """Take the first read as the table at `version` if its content
        digest is `digest`."""
        st = self._state
        if st is not None and (not st.fresh or st.restored):
            return False
        if version < self._base:
            return False
        self._base = version
        st = self._st()
        if content_digest(st.table) != digest:
            return False
        self._state = _State(
            version,
            st.table,
            st.cursor,
            ChangeLog(KEEP, floor=version),
            oldest=version,
            restored=True,
            restored_digest=digest,
            named=st.named,
            digest=(version, digest),
        )
        return True

    def _number(self) -> int | None:
        """The version read last, without a look for new rows (`latest`)."""
        return None if self._state is None else self._state.version

    def _above(self, version: int, *, keeps: bool = False) -> int:
        """Number the table read so far `version + 1`, if it is not above. The
        versions before it are then an earlier process's, unless it `keeps`
        them: this process read them, and only the number moves on (`_align`)."""
        assert self._state is not None
        self._state = _numbered(self._state, version, keeps=keeps)
        return self._state.version

    def _restored(self, version: int, cursor: Any) -> _State | None:
        """The state at `version` from `restore(cursor)`, or None."""
        if cursor is UNRECORDED or not self._durable():
            return None
        value = cursor_value(cursor)
        held, key = self._at_cursors, json.dumps(cursor, sort_keys=True)
        if held is not None and key in held:
            table, absent = held[key]
        else:
            data = self.restore(value)
            if data is None:
                return None
            table, absent = as_arrow(data), self._absent
            if held is not None:
                held[key] = table, absent
        schema = self._declared if self._declared is not None else table.schema
        rows = self._fit(table, plain_schema(schema))
        log: ChangeLog[_Entry] = ChangeLog(KEEP, floor=version)
        return _State(
            version,
            rows,
            value,
            log,
            oldest=version,
            restored=True,
            start=value,
            named=value,
            gone=self._gone(value, absent),
            absent=absent,
        )

    def _gone(self, cursor: Any, absent: frozenset[str] | None = None) -> str:
        """What the source no longer has of its rows as of `cursor`, in words,
        for a source that can tell; "" where nothing is known (ruling 548, R3).
        Of `absent` files where given, else of those that are gone now."""
        return ""

    def _lost(self) -> str:
        """What the table lacked of the restored cursor, in words: this process
        never had those rows, also once they are back (`_gone`)."""
        return "" if self._state is None else self._state.gone

    def _gone_line(self, since: int | None, version: int) -> str:
        """The report's line on rows that the source no longer has, for a node
        that went from its version `since` to `version`: None for a node that
        a restarted job resumed."""
        gone = self._lost() if since is None else ""
        return f"{gone}, {STAYS}" if gone else ""

    def _gone_now(self) -> str:
        return "" if self._state is None else self._gone(self._state.cursor)

    def _reread(self, version: int) -> pa.Table:
        """For an audit: the whole table at `version`, read again."""
        st = self._st()
        assert version == st.version
        return self._fit(self.reread(_copied(st.cursor)))


def _copied(cursor: Any) -> Any:
    """A copy of a cursor for a reader to move, or the cursor itself where it has no copy."""
    try:
        return copy.deepcopy(cursor)
    except Exception:
        return cursor


class _Query(Source):
    _adds_only = True  # a cursor that only grows

    def __init__(
        self,
        fn: Callable[[Any], Any],
        cursor_on: str,
        name: str,
        schema: pa.Schema | None,
    ):
        assumes = f"rows only arrive with a greater {cursor_on}"
        super().__init__(name, schema=schema, assumes=assumes)
        self.fn, self.cursor_on = fn, cursor_on
        self._unnamed = False
        """Whether it was restored from a cursor without its column's name."""

    # The cursor names its column, `{"on": cursor_on, "value": greatest}`: a
    # job restarted on another column reads the whole table (#4320, H18).

    def read(self, since: Any) -> Batch | None:
        data = self.fn(None if since is None else since["value"])
        if data is None:
            return None
        table = as_arrow(data)
        if not table.num_rows:
            return None
        column = table.column(self.cursor_on)
        if column.null_count:
            # No later read returns the row: `fn(since)` keeps only rows
            # greater than `since` (#4320, H52).
            raise ValueError(
                f"{self.name}: {column.null_count} row(s) have a NULL {self.cursor_on}, "
                "which no high-water mark reads: give every row one, or read the "
                "table whole (`from_frame`)"
            )
        if pa.types.is_floating(column.type) and (
            nans := pc.call_function("sum", [pc.call_function("is_nan", [column])]).as_py()
        ):
            # Greater than nothing, and no more than nothing: `max` skips it, and a restart
            # reads only the rows `<=` the mark, so the row is lost or read again (#5754).
            raise ValueError(
                f"{self.name}: {nans} row(s) have a NaN {self.cursor_on}, which no high-water "
                "mark reads: give every row a number, or read the table whole (`from_frame`)"
            )
        value = pc.call_function("max", [column]).as_py()
        return Batch(table=table, cursor={"on": self.cursor_on, "value": value})

    def reread(self, cursor: Any) -> Any:
        data = self.fn(None)
        table = self._st().table.schema.empty_table() if data is None else as_arrow(data)
        if cursor is None:
            return table.schema.empty_table()
        column = table.column(self.cursor_on)
        return table.filter(pc.call_function("less_equal", [column, cursor["value"]]))

    def restore(self, cursor: Any) -> Any:
        if not isinstance(cursor, dict):
            return self._restore_unnamed(cursor)
        return self.reread(cursor) if cursor.get("on") == self.cursor_on else None

    def _restore_unnamed(self, value: Any) -> Any:
        """The table up to a cursor of 0.11 or earlier, a value without its
        column's name, taken as `cursor_on`'s. A node of that release is
        computed again, and its stored rows are compared with this table's
        (`nodes._may_replace`), which another column's value doesn't pass."""
        try:
            return self.reread({"on": self.cursor_on, "value": value})
        except pa.ArrowException:  # a value of another type
            return None

    def _restored(self, version: int, cursor: Any) -> _State | None:
        st = super()._restored(version, cursor)
        if st is not None and not isinstance(st.cursor, dict):
            # Go on from the rows it gave, not from the value: were it another
            # column's, no later row might ever pass it.
            value = None
            if self.cursor_on in st.table.column_names:
                value = pc.call_function("max", [st.table.column(self.cursor_on)]).as_py()
            st.cursor = {"on": self.cursor_on, "value": st.cursor if value is None else value}
            st.named = st.cursor
            self._unnamed = True
        return st


def from_query(
    fn: Callable[[Any], Any],
    *,
    cursor_on: str,
    name: str,
    schema: pa.Schema | None = None,
    credentials: Credentials = None,
) -> Source:
    """A source that reads new rows by a high-water mark: `fn(since)`
    returns the rows whose `cursor_on` column is greater than `since` (all
    rows when `since` is None), and the next read starts from the greatest
    value it returned.

    This assumes rows only arrive with a greater `cursor_on` than any read
    before; a late or corrected row is missed. The refresh report says so,
    and `refresh(audit=True)` catches it: it reads `fn(None)` up to the
    cursor and compares. After a restart, an audited refresh also compares
    the rows the sink stored with the recomputation over the buckets the
    node still maintains, which finds a row that arrived below the cursor
    while the job was down if the stored rows would differ with it. A late
    row that the node filters out, or one in a final bucket, is not found. A
    row with a NULL `cursor_on` is refused: no later read would return it.
    A sink records the cursor with its column, so a job restarted with
    another `cursor_on` reads the whole table.

    If old rows are purged from the table, an aggregate, window or join over
    it is right after a restart only where every group or key that still
    changes keeps all its rows. A refresh that would replace a stored row the
    view no longer gives raises `SinkKept`. It can't see every purge: an
    average of 2, 4 and 6 is that of 4 alone, and a purged row that had no
    match in a join left nothing in the sink.

    Args:
        fn: Called with the last cursor, or None; returns the new rows (an
            Arrow table, a Polars or pandas DataFrame, ...) or None.
        cursor_on: The column whose greatest value is the cursor.
        name: The table's name in the plans that read it.
        schema: The table's schema, if `fn(None)` may return nothing.
            Default: that of the first rows.

        credentials: The secrets `fn` reads, by name or reference
            (`sverify.io.Secret`) or a `Storage`, so reports list them. Read one
            inside `fn` with `Secret(name).value()`. Default: none.
    Returns:
        The source.

    Examples:
        ```python
        import pyarrow as pa
        import pyarrow.compute as pc
        import sverify as sv
        from sverify.io import from_query

        payments = pa.table({"id": [1, 2], "ts": [10, 20], "amount": [30, 5]})


        def new_payments(since):
            if since is None:
                return payments
            return payments.filter(pc.greater(payments["ts"], since))


        @sv.transform()
        def big(payments):
            return payments.filter(payments.amount > 10)


        node = big(from_query(new_payments, cursor_on="ts", name="payments"))
        node.refresh()
        ```
    """
    out = _Query(fn, cursor_on, name, schema)
    out.credentials = declared(credentials)
    return out


class _Frame(Source):
    _forgets = False  # each read is the whole table

    def __init__(self, fn: Callable[[], Any], name: str, schema: pa.Schema | None):
        super().__init__(name, schema=schema)
        self.fn = fn

    def read(self, since: Any) -> Batch | None:
        data = self.fn()
        return None if data is None else Batch(table=data, kind="snapshot")


def from_frame(
    fn: Callable[[], Any],
    *,
    name: str,
    schema: pa.Schema | None = None,
    credentials: Credentials = None,
) -> Source:
    """A source that reads the whole table on every refresh: `fn()` returns
    it. Each read is diffed against the last, so the nodes reading it get
    the exact change and nothing is assumed; a read that changes nothing is
    no new version.

    Args:
        fn: Returns the table (an Arrow table, a Polars or pandas DataFrame,
            ...), or None if it is not there.
        name: The table's name in the plans that read it.
        schema: The table's schema, if `fn()` may return None. Default:
            that of the first read.

        credentials: The secrets `fn` reads, by name or reference
            (`sverify.io.Secret`) or a `Storage`, so reports list them. Read one
            inside `fn` with `Secret(name).value()`. Default: none.
    Returns:
        The source.

    Examples:
        ```python
        import pyarrow as pa
        from sverify.io import from_frame

        regions = from_frame(
            lambda: pa.table({"customer": ["ada"], "region": ["eu"]}), name="regions"
        )
        ```
    """
    out = _Frame(fn, name, schema)
    out.credentials = declared(credentials)
    return out


FILES_SHOWN = 3
"""How many removed files a message names."""

STAYS = "and what was computed from them stays"


#: The formats that store the type of a column.
TYPED = frozenset({"parquet", "feather", "ipc", "arrow"})


def _drift(
    expected: pa.DataType, actual: pa.DataType, declared: pa.Schema | None, typed: bool
) -> str:
    """What differs between a column of the dataset (`expected`) and the file's (`actual`):
    a double the dataset would read as a float, and, where no schema is declared, the
    fields of a struct (also inside lists and maps). `typed` is whether the format stores
    its types: of text, Arrow's `actual` is a guess (a double for every decimal number).
    The empty string where nothing differs."""
    if pa.types.is_floating(expected) and pa.types.is_floating(actual):
        if not typed:
            return ""
        wider = actual.bit_width > expected.bit_width
        return f"{actual} read as {expected}, which rounds it" if wider else ""
    if pa.types.is_struct(expected) and pa.types.is_struct(actual):
        have, want = {f.name: f.type for f in actual}, {f.name: f.type for f in expected}
        if declared is None and set(have) != set(want):
            missing = ", ".join(sorted(set(want) - set(have))) or "none"
            extra = ", ".join(sorted(set(have) - set(want))) or "none"
            return f"struct fields missing: {missing}; new: {extra}"
        for name in have.keys() & want.keys():
            if problem := _drift(want[name], have[name], declared, typed):
                return f"field {name}: {problem}"
        return ""
    if pa.types.is_list(expected) and pa.types.is_list(actual):
        return _drift(expected.value_type, actual.value_type, declared, typed)
    if pa.types.is_map(expected) and pa.types.is_map(actual):
        return _drift(expected.item_type, actual.item_type, declared, typed)
    return ""


class _Files(Source):
    _adds_only = True  # files are only added

    def __init__(
        self,
        path: str,
        format: str,
        name: str,
        schema: pa.Schema | None,
        filesystem: Any,
    ):
        super().__init__(name, schema=schema, assumes="files are only added, never changed")
        if filesystem is None and "://" not in path:
            # A local path, read from the directory it named when built.
            path = os.path.abspath(path)
        self.path, self.format = path, format
        self.filesystem = filesystem
        self._told: set[str] = set()
        """The removed files that a report's line has named (`_moves`)."""
        self._moves: tuple[int, str] | None = None
        """The latest version whose read found files gone and new ones, with
        the report's line: they may be the same files, moved."""

    def _root(self) -> tuple[Any, str]:
        """The filesystem, and the directory as the listed paths begin."""
        import pyarrow.fs as pafs

        if self.filesystem is not None:
            return self.filesystem, self.path
        return pafs.FileSystem.from_uri(self.path)

    def _files(self) -> tuple[Any, list[str]]:
        import pyarrow.fs as pafs

        fs, root = self._root()
        try:
            infos = fs.get_file_info(pafs.FileSelector(root, recursive=True))
        except FileNotFoundError as e:
            raise FileNotFoundError(
                f"{self.name}: the directory {root}, which the source reads, isn't there. "
                "A relative path is read from the working directory"
            ) from e
        suffix = f".{self.format}"
        paths = [i.path for i in infos if i.type == pafs.FileType.File and i.path.endswith(suffix)]
        return fs, sorted(paths)

    def _scan(self, fs: Any, paths: list[str]) -> pa.Table:
        import pyarrow.dataset as ds

        schema = self._declared if self._state is None else self._state.table.schema
        if not paths and schema is not None:
            return schema.empty_table()
        dataset = ds.dataset(paths, format=self.format, filesystem=fs, schema=schema)
        self._same_columns(dataset)
        return dataset.to_table()

    def _same_columns(self, dataset: Any) -> None:
        """Refuse a file that the dataset would read into other rows than it holds. Without
        a declared `schema=`, its columns, and the fields of its structs, are those of the
        files read before: a renamed column would be NULL and a new one dropped, and a
        restart could take its schema from another file (#5746). Under any schema, a double
        isn't cast to a float, which rounds it (#5747)."""
        from concurrent.futures import ThreadPoolExecutor

        fragments = list(dataset.get_fragments())
        with ThreadPoolExecutor(min(16, len(fragments)) or 1) as pool:
            physical = list(pool.map(lambda f: f.physical_schema, fragments))
        for fragment, schema in zip(fragments, physical, strict=True):
            for column in schema:
                if column.name not in dataset.schema.names:
                    continue
                kind = dataset.schema.field(column.name).type
                if problem := _drift(kind, column.type, self._declared, self.format in TYPED):
                    raise ValueError(self._drift_message(fragment.path, column.name, problem))
            if self._declared is None and set(schema.names) != set(dataset.schema.names):
                missing = ", ".join(sorted(set(dataset.schema.names) - set(schema.names))) or "none"
                extra = ", ".join(sorted(set(schema.names) - set(dataset.schema.names))) or "none"
                raise ValueError(
                    self._drift_message(fragment.path, "", f"missing: {missing}; new: {extra}")
                )

    def _drift_message(self, path: str, column: str, problem: str) -> str:
        where = f"column {column} of {path}" if column else path
        if self._declared is not None:
            return (
                f"{self.name}: {where} can't be read into the declared schema ({problem}). "
                "Declare the column double in schema=, or cast it in the reader"
            )
        return (
            f"{self.name}: {where} differs from the files read before ({problem}). Give the "
            "source schema= to read the files under a schema of your own, which also reads a JSON "
            "file that leaves out an optional key"
        )

    def read(self, since: Any) -> Batch | None:
        fs, paths = self._files()
        seen = set(since or [])
        new = [p for p in paths if p not in seen]
        if not new:
            return None
        gone = seen - set(paths)
        self._check_archived(gone, new)
        if gone := gone - self._told:
            self._told = self._told | gone  # a copy (`_at`) has the set too
            self._found = f"{self._gone(since)}, {STAYS}; {_maybe_moved(sorted(gone), new)}"
        return Batch(table=self._scan(fs, new), cursor=sorted(seen | set(new)))

    def latest(self) -> int:
        self._found = ""
        version = super().latest()
        if self._found:
            self._moves = version, self._found
        return version

    def _gone_line(self, since: int | None, version: int) -> str:
        if self._moves is not None and (since is None or since < self._moves[0] <= version):
            return self._moves[1]
        return super()._gone_line(since, version)

    def reread(self, cursor: Any) -> Any:
        """The rows of the files in `cursor` that are left. A removed file isn't
        told from one that `refresh(audit=True)` should find changed (`_gone`)."""
        fs, paths = self._files()
        return self._scan(fs, sorted(set(cursor or []) & set(paths)))

    def restore(self, cursor: Any) -> Any:
        """As `reread`: a node goes on from its stored rows after files it was
        computed from are gone, as over a purged query (ruling 548)."""
        if not cursor:
            return None
        self._check_directory(cursor)
        fs, paths = self._files()
        self._absent = frozenset(cursor).difference(paths)
        left = sorted(set(cursor) & set(paths))
        if left or self._declared is not None:
            return self._scan(fs, left)
        # None is left to take the schema from: a new one has it, if there is one.
        return self._scan(fs, paths[:1]).slice(0, 0) if paths else None

    def _catch_up(self, shared: Source) -> str | None:
        """As a source's, unless this record has files that `shared` hasn't
        read, being gone. With the cursor of `shared` the node would forget
        them, and store their rows again when they come back."""
        st, now = self._state, shared._state
        there = () if now is None else now.cursor or ()
        if st is not None and (apart := sorted(set(st.cursor or ()).difference(there))):
            return f"{self.name}'s latest read hasn't {_named(apart)}, which the record has"
        return super()._catch_up(shared)

    def _unread(self, shared: Source) -> str:
        st, now = self._state, shared._state
        if st is None or now is None:
            return ""
        unread = sorted(now.absent.difference(st.cursor or ()))
        return f"another node of the job had {self.name} read {_named(unread)}" if unread else ""

    def _check_directory(self, cursor: Sequence[str]) -> None:
        """Refuse to go on from files of another directory. Each file there
        would count as removed, and each one here as new (ruling 548 A)."""
        root = self._root()[1].rstrip("/")
        outside = [p for p in cursor if root and not p.startswith(root + "/")]
        if outside:
            folders = [p.rpartition("/")[0] + "/" for p in outside]
            other = os.path.commonprefix(folders).rpartition("/")[0]
            raise SinkKept(
                f"{self.name}: the source reads the directory {root}, and a sink was computed "
                f"from the files in {other}. Nothing was written. Were the files moved, their rows "
                f"would be stored a second time. Give the source the directory {other} again, or "
                "write to a new sink. A relative path is read from the working directory"
            )

    def _check_archived(self, gone: set[str], new: Sequence[str]) -> None:
        """Refuse a new file below the folder of a removed one of its name: most
        likely that file, archived where the source reads it again (ruling 548 B)."""
        for path in new:
            above = path.split("/")[:-1]
            for i in range(len(above)):
                old = "/".join([*above[:i], os.path.basename(path)])
                if old in gone:
                    raise SinkKept(
                        f"{self.name} has read {old}, which is gone, and {path} is new. Nothing "
                        "was written. The source reads subfolders too, so if this is the same "
                        "file, its rows would be stored a second time. Move it out of the "
                        "directory, or put it back. If it is another file, give it another name"
                    )

    def _gone(self, cursor: Any, absent: frozenset[str] | None = None) -> str:
        if absent is None:
            absent = frozenset(cursor or []).difference(self._files()[1])
        gone = sorted(absent)
        if not gone:
            return ""
        read = f"{len(cursor)} files that {self.name} had read"
        return f"{len(gone)} of the {read} are gone ({_named(gone)})"


def _named(paths: Sequence[str]) -> str:
    """The names of the first `FILES_SHOWN` files."""
    names = ", ".join(os.path.basename(p) for p in paths[:FILES_SHOWN])
    return names + (", …" if len(paths) > FILES_SHOWN else "")


def _maybe_moved(gone: Sequence[str], new: Sequence[str]) -> str:
    """What the report says where files are gone and others are new."""
    names = {os.path.basename(p): p for p in gone}
    pairs = [(names[n], p) for p in new if (n := os.path.basename(p)) in names]
    text = (
        f"{len(new)} other file(s) are new. A file that was renamed or moved inside the "
        "directory counts as both, and its rows are stored a second time"
    )
    if pairs:
        text += ": " + ", ".join(f"{b} has the name of {a}" for a, b in pairs[:FILES_SHOWN])
        text += ", …" if len(pairs) > FILES_SHOWN else ""
    return text


def from_files(
    path: str,
    *,
    format: str = "parquet",
    name: str,
    schema: pa.Schema | None = None,
    filesystem: Any = None,
    credentials: Credentials = None,
) -> Source:
    """A source that reads the files dropped in a directory: each refresh
    reads the files that are new since the last, and appends their rows.
    The cursor is the list of files read.

    This assumes files are only added, and never changed: a file changed after
    it was read is not noticed, except by `refresh(audit=True)`, which reads
    the files read so far again and compares.

    A file may be deleted, or archived outside the directory, once every node
    that reads the source has stored it.
    One that is renamed, merged or moved inside it counts as new, and its rows
    are stored a second time. A read raises `SinkKept` where a file was moved to a
    subfolder of its folder, as subfolders are read too. After a file is gone, the nodes keep what
    was computed from it, also after a restart, whose report counts such files.
    Without them a node can go on, but it can't be built again, so these raise
    an error and write nothing: new rows for a group that has rows of a removed
    file, a restart that has to compute the node again from its record's files,
    a restart over a file that went before each node of the job had read it,
    and `refresh(audit=True)`. Put the files back to go on. A file that comes
    back isn't read twice. If the whole directory moved, a restart raises
    `SinkKept`.

    Args:
        path: The directory, as a path or a URI such as `s3://bucket/drop`.
        format: The files' format and suffix, as `pyarrow.dataset` names it:
            `"parquet"` (the default), `"csv"`, `"feather"`, `"json"`.
        name: The table's name in the plans that read it.
        schema: The table's schema, if the directory may start empty, or if the
            files differ: without it a file with other columns than the first
            files (also fields of a struct), such as a JSON file that leaves out
            an optional key, raises `ValueError`, and so does a double in a file
            where the first files had a float. Default: that of the first files.
        filesystem: A `pyarrow.fs.FileSystem` to read `path` with, such as
            one with credentials. Default: the one `path`'s URI names, with
            its default credentials (environment, profile, role).

        credentials: The secrets `filesystem` was built with, by name or
            reference (`sverify.io.Secret`) or a `Storage`, so reports list them.
            Default: none.
    Returns:
        The source.
    """
    out = _Files(path, format, name, schema, filesystem)
    out.credentials = declared(credentials)
    return out
