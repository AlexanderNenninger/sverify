"""Iceberg tables (pyiceberg) as change sources and sinks.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.

Versions are snapshot sequence numbers. An `IcebergSource` reads the
change between two versions from the data files the snapshots in between
added, when all of them are appends (trusted, like a Delta change feed).
Otherwise (row-level deletes, overwrites) it diffs the two snapshots on the
data files that changed between them: a file removed or added, or one whose
delete files changed. Files with the same path and delete files are the same
rows in both (Iceberg files are immutable), so they cancel out of the diff
(`ChangeFeed.of_changed_files`), and only the changed files are read. Facts:
`required` fields (the schema) and per-file statistics from the manifests.

Iceberg has no CHECK constraints, so an `IcebergSink` stores the node's
contract in the table properties and the summary of every snapshot it
writes. A reader trusts that contract only while every snapshot of the
table was written under it (no other writer appended in between). The sink
writes a change as position delete files and data files of the new rows,
one commit the size of the change. In a partitioned table, it reads only
the data files of the partitions the deleted rows fall in, each delete file
has the partition of the data file it applies to, and the new rows go to
one data file per partition.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import json
import os
import uuid
import warnings
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Literal
from urllib.parse import urlparse

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

try:
    from pyiceberg.catalog import Catalog
    from pyiceberg.exceptions import CommitFailedException, TableAlreadyExistsError
    from pyiceberg.expressions import AlwaysTrue
    from pyiceberg.io import FileIO
    from pyiceberg.io.pyarrow import (
        ArrowScan,
        _dataframe_to_data_files,
        _get_field_from_arrow_table,
        _pyarrow_schema_ensure_small_types,
        bin_pack_arrow_table,
        parquet_file_to_data_file,
        pyarrow_to_schema,
        write_file,
    )
    from pyiceberg.manifest import (
        DataFile,
        DataFileContent,
        FileFormat,
        ManifestContent,
        ManifestEntry,
        ManifestEntryStatus,
        ManifestFile,
        ManifestWriter,
        ManifestWriterV2,
    )
    from pyiceberg.partitioning import (
        PartitionFieldValue,
        PartitionKey,
        PartitionSpec,
        _to_partition_representation,
    )
    from pyiceberg.schema import Schema, _index_parents, index_by_id, index_name_by_id
    from pyiceberg.table import FileScanTask, Table, TableProperties, Transaction, WriteTask
    from pyiceberg.table.metadata import TableMetadata
    from pyiceberg.table.snapshots import Operation, Summary
    from pyiceberg.table.snapshots import Snapshot as IcebergSnapshot
    from pyiceberg.table.update.snapshot import _FastAppendFiles
    from pyiceberg.transforms import Transform, UnknownTransform, parse_transform
    from pyiceberg.typedef import Record
except ImportError as e:
    raise ImportError("sverify.io.iceberg needs iceberg: pip install 'sverify[iceberg]'") from e

from sverify import _quarantine
from sverify._duration import Duration, duration
from sverify._lineage import same_table
from sverify._scan import EqualityDelete, Scan, ScanSnapshot, local_path
from sverify._to_schema import to_schema
from sverify._unsupported import SverifyWarning
from sverify._weighted import _call, _indices, _is_in, split
from sverify.conditions import names_in
from sverify.contracts import Fact
from sverify.incremental import (
    IncrementalView,
    Snapshot,
    SourceBatch,
    Stored,
    arrow_rows,
    first_line,
    snapshot_diff,
)
from sverify.io._common import (
    COMMIT_KEY,
    FIELDS_KEY,
    IDS_KEPT,
    ColumnStats,
    Contract,
    FieldIds,
    LastRecord,
    SinkWrite,
    _TableSource,
    filter_rows,
    last_record,
    q,
)
from sverify.io._credentials import Access, CredentialUse, use
from sverify.io._iceberg_files import lost_in, refuse_lost_in
from sverify.io._iceberg_nulls import loses, refuse_lost
from sverify.io._iceberg_renames import miswritten, refuse_miswritten
from sverify.io._sink import (
    ROWS_CHANGED,
    SinkChange,
    _TableSink,
    breaks_constraints,
    row_checks,
    with_beside,
)
from sverify.io._storage import Storage
from sverify.observation import Lenses

CONTRACT = "Iceberg contract"
KEY = "sverify.contract"
PLAN = "sverify.plan"
EPOCH = "sverify.epoch"
APP = "sverify.app"
WRITE = "sverify.contract-sha256"
"""The digest of the contract a write recorded, in its snapshot's summary:
it names that write's contract among the table's earlier properties (#4308)."""


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _data_file(io: Any, metadata: Any, uri: str, change: SinkChange) -> DataFile:
    """The data file at `uri`, its metrics read from its footer by
    pyiceberg; its bounds only where the engine's writer fact says the
    footer's bound the values (`Store.footer_bounds`, ruling 449)."""
    f = parquet_file_to_data_file(io, metadata, uri)
    types = {field.name: field.type for field in change.schema}
    bounded = change._view.store.footer_bounds
    for field in metadata.schema().fields:
        t = types.get(field.name)
        if t is None or not bounded(t):
            f.lower_bounds.pop(field.field_id, None)
            f.upper_bounds.pop(field.field_id, None)
    return f


class _NoFiles(Exception):
    """The engine writes no sink files (`Store.write_files`): the Arrow
    path writes, and the transaction is not committed."""


def _arrow_schema(t: Table) -> pa.Schema:
    return pa.schema([f.remove_metadata() for f in t.schema().as_arrow()])


def _field_ids(t: Table) -> tuple[int, ...]:
    """The field id of each column of `_arrow_schema(t)`."""
    return tuple(f.field_id for f in t.schema().fields)


def _layout(schema: pa.Schema) -> list[tuple[str, bool, pa.DataType]]:
    return [(f.name, f.nullable, f.type) for f in _pyarrow_schema_ensure_small_types(schema)]


def _replace_schema(tx: Transaction, old: pa.Schema, new: pa.Schema) -> None:
    """Make the table's schema `new` in `tx`, for rows that replace the
    table's (of another plan, maybe): drop the columns whose name or type is
    not in `new`, then add the ones it lacks. A column whose nullability alone
    changes stays the field it is, so that a rollback finds its values."""
    if _layout(old) == _layout(new):
        return
    nullable = {(name, kind): null for name, null, kind in _layout(new)}
    with tx.update_schema(allow_incompatible_changes=True) as update:
        for name, null, kind in _layout(old):
            if (name, kind) not in nullable:
                update.delete_column(name)
            elif nullable[name, kind] != null:
                update.update_column(name, required=null)
    with tx.update_schema(allow_incompatible_changes=True) as update:
        update.union_by_name(new)


def _allow_nulls(tx: Transaction, t: Table, contract: Contract) -> None:
    """Let the columns of `t` be NULL, in `tx`, that `contract` no longer rules it out for:
    readers would take them for free of NULLs, and refuse the files that aren't (#6762). An
    identifier field that another writer named stays, as Iceberg wants it required."""
    keep = t.schema().identifier_field_ids
    may = (f for f in t.schema().fields if f.required and f.field_id not in keep)
    if loose := [f.name for f in may if f.name not in contract.not_null]:
        with tx.update_schema(allow_incompatible_changes=True) as update:
            for name in loose:
                update.update_column((name,), required=False)


def _ancestry(t: Table, s: IcebergSnapshot | None = None) -> list[IcebergSnapshot]:
    """Snapshot `s` (default: the current one) and its ancestors, newest first."""
    out = []
    by_id = {x.snapshot_id: x for x in t.metadata.snapshots}
    s = t.current_snapshot() if s is None else s
    while s is not None:
        out.append(s)
        s = None if s.parent_snapshot_id is None else by_id.get(s.parent_snapshot_id)
    return out


def _at(t: Table, version: int) -> IcebergSnapshot | None:
    return next((s for s in _ancestry(t) if s.sequence_number == version), None)


def _fields(schema: Schema) -> dict[str, int]:
    """The field id each column name of `schema` stands for, nested ones dotted."""
    return {name: i for i, name in index_name_by_id(schema).items()}


def _whole_history(t: Table) -> bool:
    """Whether the metadata still lists every schema the table had. Their ids
    count up from 0; an expiry may drop those no snapshot reads."""
    ids = {s.schema_id for s in t.metadata.schemas}
    return ids == set(range(len(ids)))


def _meant(t: Table, known: FieldIds | None = None) -> dict[str, set[int]]:
    """The ids of the fields that each current column name has stood for: today's,
    those of the schemas in the metadata, and those of `known`, which this job or
    the one that wrote its sink read. A clean-up of the metadata drops the schemas
    that no snapshot names (`_whole_history`), and with them the sign that a name
    was used again (#5853)."""
    then = [_fields(s) for s in t.metadata.schemas]
    known = known or {}
    return {
        n: {i, *(f[n] for f in then if n in f), *known.get(n, ())}
        for n, i in _fields(t.schema()).items()
    }


def _reused(t: Table, known: FieldIds | None = None) -> dict[str, int]:
    """The current columns whose name stood for another field before (`_meant`),
    with their field ids: dropped and added again, or renamed onto each other.
    Older rows may hold the other field's values under the name."""
    now = _fields(t.schema())
    return {n: now[n] for n, ids in _meant(t, known).items() if len(ids) > 1}


def _same_fields(t: Table, snapshots: Iterable[IcebergSnapshot]) -> bool:
    """Whether every column of the schemas `snapshots` were written under
    stands for the same field now. What was said of a column by its name then
    (a contract, a sink's record) still holds of it."""
    now = _fields(t.schema())
    schemas = {s.schema_id: s for s in t.metadata.schemas}
    for i in {s.schema_id for s in snapshots}:
        if i is None or i not in schemas:
            if _reused(t) or not _whole_history(t):
                return False
        elif any(now.get(n) != f for n, f in _fields(schemas[i]).items()):
            return False
    return True


def _wrote_in(t: Table, s: IcebergSnapshot) -> Schema:
    """The schema `s` was written under; today's where the metadata has lost it."""
    return t.schema() if s.schema_id is None else t.schemas().get(s.schema_id, t.schema())


def _moved(t: Table, s: IcebergSnapshot) -> str:
    """What happened to the columns of a sink's table `t` since its write `s`
    (not `_same_fields`), for the report."""
    now = _fields(t.schema())
    names = [n for n, i in _fields(_wrote_in(t, s)).items() if now.get(n) != i]
    what = f"the column {', '.join(names)}" if names else "a column"
    return f"another writer dropped or renamed {what} (replacing the rows restores it)"


def _in_schema(t: Table, schema: Schema) -> Table:
    """`t` as it would be read with `schema` as its current one."""
    schemas = {**t.schemas(), schema.schema_id: schema}
    out = copy.copy(t)
    out.metadata = t.metadata.model_copy(
        update={"current_schema_id": schema.schema_id, "schemas": list(schemas.values())}
    )
    return out


def _as_of(
    t: Table,
    s: IcebergSnapshot | None,
    read: str | None = None,
    known: FieldIds | None = None,
) -> Table:
    """`t` with the schema its snapshot `s` is read in: today's, so that a
    renamed column is found by its field id; and the one `s` was written
    under, as Iceberg's time travel has it, for an older snapshot where a
    name of today's stood for another field, unless a state that goes on was
    computed from it as today's table (its id then, `read`, is today's). A
    column that is NOT NULL only since an older snapshot is nullable in it."""
    if s is None or s.snapshot_id == t.metadata.current_snapshot_id:
        return t
    then, now = _wrote_in(t, s), _fields(t.schema())
    if read == _table_id(t, known) or all(now.get(n, i) == i for n, i in _fields(then).items()):
        held = {f.field_id for f in then.fields if f.required}
        if all(f.field_id in held for f in t.schema().fields if f.required):
            return t
        then = Schema(
            *(
                f.model_copy(update={"required": f.required and f.field_id in held})
                for f in t.schema().fields
            ),
            schema_id=max(t.schemas()) + 1,
        )
    return _in_schema(t, then)


def _table_id(t: Table, known: FieldIds | None = None) -> str:
    """The table's UUID, and the field ids of the names that stood for other
    fields before (`_reused`): rows read before such a change are not rows of
    the table as it is, as if it had been created again (#5732)."""
    reused = _reused(t, known)
    uuid = str(t.metadata.table_uuid)
    return f"{uuid} fields {json.dumps(reused, sort_keys=True)}" if reused else uuid


def _version(s: IcebergSnapshot | None) -> int:
    return 0 if s is None else int(s.sequence_number or 0)


def _read(t: Table, s: IcebergSnapshot | None) -> pa.Table:
    """The rows of snapshot `s` in `t`'s schema, by field id (pyiceberg's
    scan of a snapshot has the schema it was written under)."""
    return to_schema(_scan(t, _tasks(t, s)), _arrow_schema(t))


def _live_entries(t: Table, s: IcebergSnapshot | None) -> list[dict[str, Any]]:
    """Manifest entries of the data and delete files in snapshot `s`."""
    if s is None:
        return []
    return [e for e in t.inspect.entries(snapshot_id=s.snapshot_id).to_pylist() if e["status"] != 2]


def _data_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [e for e in entries if e["data_file"]["content"] == DataFileContent.DATA]


def _live_files(t: Table, s: IcebergSnapshot | None) -> list[dict[str, Any]]:
    """Manifest entries of the data files in snapshot `s`."""
    return _data_entries(_live_entries(t, s))


def _stats(entry: dict[str, Any], names: list[str]) -> dict[str, ColumnStats]:
    """A data file's statistics. With delete files, they describe all its
    physical rows, which is still correct (`ColStats.Correct`)."""
    metrics = entry.get("readable_metrics") or {}
    rows = entry["data_file"].get("record_count")
    out = {}
    for c in names:
        m = metrics.get(c) or {}
        out[c] = ColumnStats(
            m.get("lower_bound"),
            m.get("upper_bound"),
            m.get("null_value_count"),
            rows,
            m.get("nan_value_count"),
        )
    return out


def _tasks(t: Table, s: IcebergSnapshot | None) -> list[FileScanTask]:
    """The data files of snapshot `s`, each with the delete files it reads. A table may hold
    one file twice (`add_files`), and then has its rows twice (#7125)."""
    return [] if s is None else list(t.scan(snapshot_id=s.snapshot_id).plan_files())


def _twice(paths: Iterable[str]) -> set[str]:
    """Those of `paths` that are there more than once."""
    return {p for p, n in Counter(paths).items() if n > 1}


def _deletes_of(task: FileScanTask) -> frozenset[str]:
    return frozenset(d.file_path for d in task.delete_files)


def _changed_tasks(
    t: Table, old: IcebergSnapshot | None, new: IcebergSnapshot | None
) -> tuple[list[FileScanTask], list[FileScanTask]]:
    """The data files of `old` and of `new` that are not in the other with
    the same delete files: everything else is the same rows in both."""
    before, after = _tasks(t, old), _tasks(t, new)

    def less(tasks: list[FileScanTask], others: list[FileScanTask]) -> list[FileScanTask]:
        """`tasks` without one for each of `others` with the same file and delete files."""
        left = Counter((x.file.file_path, _deletes_of(x)) for x in others)
        out = []
        for x in tasks:
            key = x.file.file_path, _deletes_of(x)
            if left[key]:
                left[key] -= 1
            else:
                out.append(x)
        return out

    return less(before, after), less(after, before)


def _scan(t: Table, tasks: Sequence[FileScanTask], where: str | None = None) -> pa.Table:
    """The rows of `tasks` (data files with their deletes applied), for a source with `where`,
    which reads its columns whatever the node reads."""
    if not tasks:
        return _arrow_schema(t).empty_table()
    refuse_lost_in(t, (task.file for task in tasks), where)
    # pyiceberg applies a file's deletes by its path, to each time a table holds the file,
    # also one added after the delete: each time is read apart (#7125).
    times: list[dict[str, FileScanTask]] = []
    for task in tasks:
        path = task.file.file_path
        if (into := next((x for x in times if path not in x), None)) is None:
            times.append(into := {})
        into[path] = task
    scan = ArrowScan(t.metadata, t.io, t.schema(), AlwaysTrue())
    return pa.concat_tables([scan.to_table(x.values()) for x in times])


def _not_by_id(t: Table) -> str | None:
    """Why the Parquet field ids don't tell the columns' values for DuckDB, or None
    where they do: no name mapping (for files without field ids), no partition
    fields in any spec (whose values files added from elsewhere may lack), no field with a
    value for the files that lack it (the engines would read NULL), and no
    nested field that had another name in some schema, or whose name was another
    field's (the engines map the top-level columns by id and what is inside them by
    name)."""
    for f in index_by_id(t.schema()).values():
        if f.initial_default is not None:
            return f"the field {f.name!r} has a default for the files written before it"
    if t.properties.get(TableProperties.DEFAULT_NAME_MAPPING):
        return "the table has a default name mapping, for files without field ids"
    if any(spec.fields for spec in t.specs().values()):
        return "the table has or had partition fields"
    inner: set[tuple[int, int, str]] = set()
    for schema in t.metadata.schemas:
        parents, names = _index_parents(schema), index_name_by_id(schema)
        inner |= {(p, i, names[i].rsplit(".", 1)[-1]) for i, p in parents.items()}
    nested = "a nested field had another name, or its name was another field's"
    if inner and not _whole_history(t):
        return f"{nested}, and the table's schema history is not all kept"
    ids, names_in = {i for _, i, _ in inner}, {(p, name) for p, _, name in inner}
    return None if len(inner) == len(ids) == len(names_in) else nested


def _by_id(t: Table) -> bool:
    """Whether the Parquet field ids tell the columns apart for DuckDB (`_not_by_id`)."""
    return _not_by_id(t) is None


def _applies_to(delete: Mapping[str, Any], live: Mapping[str, int]) -> list[str]:
    """The data files that an equality delete's manifest entry applies to, of `live`
    (their sequence numbers by path): those written before it (spec, unpartitioned)."""
    return [p for p, n in live.items() if n < delete["sequence_number"]]


def _equality_unread(
    t: Table, entries: Iterable[dict[str, Any]], live: Mapping[str, int]
) -> str | None:
    """Why an equality delete that applies to a file of `live` can't be read, or None:
    a scan looks its keys up among the table's top-level columns."""
    ids = {
        i
        for e in entries
        if e["data_file"]["content"] == DataFileContent.EQUALITY_DELETES and _applies_to(e, live)
        for i in e["data_file"]["equality_ids"]
    }
    if not (lost := ids - set(_field_ids(t))):
        return None
    i, names = min(lost), index_name_by_id(t.schema())
    where = f"the nested field {names[i]}" if i in names else "a column the table dropped"
    return f"an equality delete is on {where} (field id {i})"


def _held_twice(live: Iterable[dict[str, Any]]) -> str | None:
    """Why the files of `live` can't be read by their paths alone, or None: a table that holds
    a file twice has its rows twice, and a delete may be on one of them only (#7125)."""
    twice = _twice(e["data_file"]["file_path"] for e in live)
    return f"the table holds the file {min(twice)} more than once" if twice else None


def _sequence_numbers(live: Iterable[dict[str, Any]]) -> dict[str, int]:
    return {e["data_file"]["file_path"]: e["sequence_number"] for e in live}


def _deleted_rows(
    io: FileIO, deletes: Iterable[tuple[str, int]], files: Mapping[str, tuple[str, int]]
) -> pa.Table:
    """The rows the position delete files `deletes` delete from the data
    files `files` (each manifest path, to the file as `Scan.files` names it),
    as `Scan.deleted`. Each file comes with its data sequence number: a delete
    leaves a data file of a higher one as it is, which was added again since
    (spec, #5735). The files are read through the table's FileIO, wherever
    they are, and narrowed with Arrow compute alone (ruling 445, P1)."""
    paths = pa.array(list(files), pa.string())
    named = pa.array([f for f, _n in files.values()], pa.string())
    written = pa.array([n for _f, n in files.values()], pa.int64())
    parts = []
    for d, until in deletes:
        with io.new_input(d).open() as f:
            rows = pq.read_table(f, columns=["file_path", "pos"])
        at = pc.call_function("index_in", [rows.column("file_path")], pc.SetLookupOptions(paths))
        # NULL where the file is none of `files`, which `filter` drops.
        kept = pc.call_function("less_equal", [pc.take(written, at), pa.scalar(until, pa.int64())])
        parts.append(
            pa.table(
                {
                    "file": pc.take(named, at.filter(kept)),
                    "pos": rows.column("pos").filter(kept).cast(pa.int64()),
                }
            )
        )
    if not parts:
        return pa.table({"file": pa.array([], pa.string()), "pos": pa.array([], pa.int64())})
    return pa.concat_tables(parts)


#: pyiceberg's FileIO properties for S3, to the object store options a `Scan`
#: takes (`Storage`); the `client.` ones are pyiceberg's fallback for every
#: store. Only S3 is mapped: a table in another store is read through the
#: driver (ruling 445, C4).
_S3_OPTIONS = {
    "client.access-key-id": "AWS_ACCESS_KEY_ID",
    "client.secret-access-key": "AWS_SECRET_ACCESS_KEY",
    "client.session-token": "AWS_SESSION_TOKEN",
    "client.region": "AWS_REGION",
    "s3.access-key-id": "AWS_ACCESS_KEY_ID",
    "s3.secret-access-key": "AWS_SECRET_ACCESS_KEY",
    "s3.session-token": "AWS_SESSION_TOKEN",
    "s3.region": "AWS_REGION",
    "s3.endpoint": "AWS_ENDPOINT_URL",
}


#: FileIO properties that choose how to reach S3 in ways the options above
#: don't cover: a catalog that signs each request (`s3.signer`), a role, a
#: named profile, unsigned requests, virtual-host addressing. A table whose
#: FileIO sets one is read through its FileIO, in the driver, which honours it.
_S3_UNMAPPED = (
    "s3.signer",
    "s3.role-arn",
    "s3.role-session-name",
    "client.role-arn",
    "client.role-session-name",
    "s3.profile-name",
    "client.profile-name",
    "s3.anonymous",
    "s3.force-virtual-addressing",
)


def _s3_unmapped(properties: Mapping[str, str]) -> list[str]:
    """The properties of `_S3_UNMAPPED` the FileIO sets (`s3.signer.uri`
    counts as `s3.signer`)."""
    return sorted(k for k in properties if k.startswith(_S3_UNMAPPED) and properties[k])


def _s3_options(properties: Mapping[str, str]) -> dict[str, str]:
    """The object store options of a FileIO's `properties` (`_S3_OPTIONS`,
    the `s3.` ones over the `client.` ones), with `AWS_ALLOW_HTTP` for an
    endpoint over plain HTTP."""
    out = {o: properties[k] for k, o in _S3_OPTIONS.items() if properties.get(k)}
    if out.get("AWS_ENDPOINT_URL", "").startswith("http://"):
        out["AWS_ALLOW_HTTP"] = "true"
    return out


def _catalog_name(catalog: Catalog) -> str:
    return getattr(catalog, "name", type(catalog).__name__)


def _local(location: str) -> str | None:
    """The local path of a table's or a file's location, None in an object store. An
    Iceberg location is no encoded URI: pyiceberg writes the folder `a%20b` as it is, and
    decoded it names the folder `a b` (#6413)."""
    return local_path(location, encoded=False)


def _file_uris(paths: Iterable[str]) -> dict[str, str] | None:
    """Each manifest path, to the file as a `Scan` names it: a local path, or
    the `s3://` URI itself. None where one is in another store (ruling 445,
    C4), or the files are both local and in S3."""
    out = {p: _local(p) or p for p in paths}
    if any(urlparse(u).scheme not in ("", "s3") for u in out.values()):
        return None
    if len({local_path(u) is None for u in out.values()}) > 1:
        return None
    return out


def _last_record[R](
    t: Table,
    record: Callable[[Summary], R | None],
    keeps: Callable[[Summary], bool],
    s: IcebergSnapshot | None = None,
) -> LastRecord[IcebergSnapshot, R]:
    """The newest snapshot whose summary is a `record`, walking the ancestry
    of snapshot `s` (default: the current one) back through snapshots that
    `keep` what it recorded (`last_record`); a snapshot without a summary
    keeps nothing."""
    return last_record(
        _ancestry(t, s),
        lambda s: None if s.summary is None else record(s.summary),
        lambda s: s.summary is not None and keeps(s.summary),
        stop=True,
    )


def _write_of(c: Contract) -> Callable[[Summary], Summary | None]:
    """A `_last_record` record: the summary of the write that recorded `c`.
    A write by sverify 0.11 or earlier names no digest, so its plan and
    epoch decide."""
    digest = _digest(c.to_json())

    def record(m: Summary) -> Summary | None:
        same = m.get(PLAN) == c.plan and m.get(EPOCH) == str(c.epoch)
        return m if same and m.get(WRITE) in (None, digest) else None

    return record


def _emptied(c: Contract) -> dict[str, str]:
    """The summary of the snapshot that empties the table before a
    replacement's rows: its plan, which every snapshot under `c` names
    (`contract_facts`), and no epoch, app or digest, so that the empty table,
    rolled back to, is no write."""
    return {PLAN: c.plan}


def _empty(s: IcebergSnapshot) -> bool:
    """Whether the summary says that snapshot `s` has no data file."""
    return s.summary is not None and s.summary.get("total-data-files") == "0"


def _rewrites(summary: Summary) -> bool:
    """Whether the snapshot only rewrites files (`replace`, a compaction)."""
    return summary.operation == Operation.REPLACE


def _metadata(t: Table) -> Iterable[Any]:
    """The table's metadata files that can still be read, newest first."""
    from pyiceberg.serializers import FromInputFile

    yield t.metadata
    for e in reversed(t.metadata.metadata_log):
        try:
            yield FromInputFile.table_metadata(t.io.new_input(e.metadata_file))
        except (OSError, ValueError):
            continue


def _contract_at(t: Table, version: int | None) -> Contract | None:
    """The contract `IcebergSource.contract` describes."""
    if version is None:
        text = t.properties.get(KEY)
        return None if text is None else Contract.from_json(text)
    for meta in _metadata(t):
        s = meta.snapshot_by_id(meta.current_snapshot_id) if meta.current_snapshot_id else None
        if _version(s) <= version:
            text = meta.properties.get(KEY)
            return None if text is None else Contract.from_json(text)
    return None


def _contract_of(t: Table, s: IcebergSnapshot, version: int | None) -> Contract | None:
    """The contract the write snapshot `s` holds recorded: the one whose
    digest that write's summary names, in the table's properties now or in
    earlier metadata; None where that metadata is gone. A write that names no
    digest (sverify 0.11 or earlier) takes `_contract_at`."""
    w = _last_record(t, lambda m: m.get(WRITE), _rewrites, s).record
    if w is None:
        return _contract_at(t, version)
    for meta in _metadata(t):
        text = meta.properties.get(KEY)
        if text is not None and _digest(text) == w:
            return Contract.from_json(text)
    return None


def contract_facts(t: Table, version: int | None = None) -> list[Fact]:
    """What the contract recorded at snapshot `version` (default: the current
    one) promises of that snapshot's rows. Only where the contract is the
    record of the write the snapshot holds: the snapshot, or the one whose
    files it only rewrites, was written at the contract's plan and epoch (a
    contract of another write promises what these rows may never have met,
    #4308). Every snapshot back from it was written under that plan, and the
    record names the conditions that set its rows aside: an earlier one may
    promise what a restart under other conditions never checked (#3688), and
    its promises are checked on the data instead. So are those of a contract
    whose column names stand for other fields now (#5732)."""
    s = now = t.current_snapshot()
    if version is not None and (now is None or _version(now) != version):
        s = _at(t, version)
    else:
        version = None  # the table's properties hold the current snapshot's contract
    c = None if s is None else _contract_of(t, s, version)
    if s is None or c is None or c.conditions is None:
        return []
    run = _ancestry(t, s)
    if _last_record(t, _write_of(c), _rewrites, s).record is None or any(
        x.summary is None or x.summary.get(PLAN) != c.plan for x in run
    ):
        return []
    # The rows are from after the table was last empty. An expired snapshot, one
    # before the oldest left, may have had any earlier schema.
    empty = next((i for i, x in enumerate(run) if _empty(x)), None)
    cut = empty is None and _version(run[-1]) > 1
    if not _same_fields(t, run[:empty]) or (cut and _reused(t)):
        return []
    return [Fact(f"{q(col)} IS NOT NULL", CONTRACT) for col in c.not_null] + [
        Fact(sql, CONTRACT) for sql in c.checks.values()
    ]


def _default_reads(scan: Scan) -> bool:
    """Whether the store of the engine the call runs on, else the default
    engine's, reaches the files of `scan` (`Store.reads`): a source's own
    read is that store's (ruling 403, E-2, as ruling 514 amends it)."""
    from sverify._store import engineless

    engine, store = engineless()
    return store.reads(scan, engine)


class IcebergSource(_TableSource):
    """An Iceberg table of a catalog, read by snapshot sequence number, as
    the input of transforms. `name` is the table's name in the plans that
    read it (default: the last part of `identifier`).

    A refresh reads the files that appends added since the version a node's
    state was computed from; after row-level deletes or overwrites it diffs
    the data files that changed. A table dropped and created again under
    `identifier` (a new table UUID) is read in full. Equality deletes are read
    on local or S3 Parquet files, of a table that has no default name mapping and
    never had partition fields, whose nested fields keep their names, and whose
    deletes that still apply to a file are on top-level columns it has; otherwise
    the read raises and says which. A table
    of format version 1 is refused: its snapshots have no sequence numbers.

    With `where` (a SQL condition on the columns), the source is the rows on
    which it is TRUE: snapshots read only the data files whose statistics do
    not rule it out, and changes are filtered.

    Args:
        catalog: A pyiceberg catalog.
        identifier: The table's identifier in it, e.g. `"db.readings"`.
        where: A SQL condition on the columns, which it names without the
            table: `s.id` is a field of the column `s`. The source is the rows on
            which it is TRUE; data files are skipped only where Lean proves
            from their statistics that it is TRUE on none of their rows
            (`Rel.eval_pruned` in `analysis/Sverify/Analysis/Pruning.lean`). Default:
            None, every row.
        name: The table's name in the plans that read it. Default: the last
            part of `identifier`.
        on_violation: What a refresh does with a batch that breaks a
            precondition on this source, for transforms that set no
            `on_violation` of their own: `"error"`, `"quarantine"` or
            `"hold"` (see `sverify.transform`). Default: None,
            `"error"`.
        schema: The table's schema. With it, building a node and `sverify
            check` prove the transform without loading the table (no
            credentials, no network); every refresh reads the table's schema
            and raises `SchemaError` if it is not this one. Default: the
            table's.

    Attributes:
        catalog: The catalog.
        identifier: The table's identifier.
        where: The SQL condition, or None.
        name: The table's name in the plans that read it.
        skipped: The data files the last snapshot did not read.
        on_violation: What a refresh does with a batch that breaks a
            precondition, for transforms that set none: `"error"`,
            `"quarantine"`, `"hold"`, or None (`"error"`).
    """

    _least_integer = pa.int32()

    _by_pyiceberg = True
    """Its rows may have come through pyiceberg's projection (`known_changes`, #5794, #6578)."""

    def __init__(
        self,
        catalog: Catalog,
        identifier: str,
        *,
        where: str | None = None,
        name: str | None = None,
        on_violation: _quarantine.Policy | None = None,
        schema: pa.Schema | None = None,
    ):
        self.catalog, self.identifier = catalog, identifier
        self.on_violation = _quarantine.check_policy(on_violation)
        super().__init__(name or identifier.rsplit(".", 1)[-1], where, schema)
        self._names: dict[str, dict[str, set[int]]] = {}
        """By table UUID, the field ids each column name stood for (`_known`)."""
        self._to_keep: dict[int, FieldIds] = {}
        """By version read, those that a sink keeps (`_field_ids_at`)."""
        self._read_as: dict[tuple[str, int], pa.Schema] = {}
        """The schema that a version of a table was first read with, by table id: another
        node over this source may read it again with a changed one (#7130)."""
        self._forgot = -1
        """The last version that was dropped from `_read_as`."""

    def _credential_uses(self, access: Access) -> list[CredentialUse]:
        return [use(self, f"catalog {_catalog_name(self.catalog)}", access)]

    def table(self) -> Table:
        """The table as the catalog loads it now (a `pyiceberg.table.Table`).

        Raises:
            ValueError: The table has format version 1. Its snapshots have
                no sequence numbers, so a refresh couldn't tell them apart.
        """
        t = self.catalog.load_table(self.identifier)
        if t.metadata.format_version < 2:
            raise ValueError(
                f"{self.identifier} has Iceberg format version 1, whose snapshots carry no "
                "sequence numbers, so a refresh can't tell one from the next; upgrade it "
                "to format version 2 first (in pyiceberg, "
                "`with table.transaction() as tx: tx.upgrade_table_version(2)`)"
            )
        self._io_properties = dict(t.io.properties)
        return t

    def _fileio_storage(self) -> Storage:
        """The table's S3 options as the FileIO of its latest load has them,
        credentials a REST catalog vends included (ruling 445, Q1). A scan
        outlives the load it was made from (a refresh keeps the one of an
        unchanged input), so they are looked up where it is attached, and
        renewed by each load (#4323, K30). `repr` and reports show the name
        alone (C1)."""

        def fileio() -> dict[str, str]:
            return _s3_options(self._io_properties)

        return Storage(fileio, name=f"catalog {_catalog_name(self.catalog)}'s FileIO")

    def schema(self) -> pa.Schema:
        """The table's current schema, as Arrow; the declared one (`schema=`)
        without opening the table."""
        if self._declared is not None:
            return self._declared
        return _arrow_schema(self.table())

    def latest(self) -> int:
        """The current snapshot's sequence number (0 before the first)."""
        return _version(self.table().current_snapshot())

    def _id_at(self, version: int | None) -> str:
        # A catalog loads only the table it has now. Its UUID is the id at
        # every version: a version the table never had is another table's,
        # which `other_tables` tells by the version going down.
        t = self.table()
        return _table_id(t, self._known(t))

    def _known(self, t: Table) -> dict[str, set[int]]:
        """The field ids each column name of `t` stood for when it was read."""
        return self._names.setdefault(str(t.metadata.table_uuid), {})

    def _know(self, table_id: str, fields: FieldIds) -> None:
        known = self._names.setdefault(table_id.split(" ")[0], {})
        for name, ids in fields.items():
            known.setdefault(name, set()).update(ids)

    def _field_ids_at(self, version: int) -> FieldIds:
        return self._to_keep.get(version, {})

    def _read_at(self, t: Table, version: int) -> None:
        """Remember the id of the table read at `version` and what its column names
        stand for, and check its schema is the declared one."""
        schema, table_id = _arrow_schema(t), _table_id(t, self._known(t))
        self._verify_schema(schema)
        self._seen(version, table_id)
        if (table_id, version) not in self._read_as:
            if len(self._read_as) >= IDS_KEPT:
                oldest = next(iter(self._read_as))
                del self._read_as[oldest]
                self._forgot = max(self._forgot, oldest[1])
            self._read_as[table_id, version] = schema
        meant = _meant(t, self._known(t))
        self._know(str(t.metadata.table_uuid), meant)
        # The table keeps the schema of each snapshot it has, so what that one shows
        # needs no copy: for most tables that's all of it. A snapshot may name no schema,
        # and then shows nothing (`_wrote_in` would give today's).
        s = _at(t, version)
        wrote = None if s is None or s.schema_id is None else t.schemas().get(s.schema_id)
        shown = {} if wrote is None else _fields(wrote)
        keep = {n: sorted(ids) for n, ids in meant.items() if ids != {shown.get(n)}}
        self._to_keep = {v: f for v, f in self._to_keep.items() if v in self._ids}
        self._to_keep[version] = keep

    def _retyped(self, table_id: str, since: int, now: pa.Schema) -> str | None:
        """Why `where` may pass other rows than it did of the files there were at `since`, or
        None: a column that it reads had another type when they were read, which makes no
        snapshot (#7130), or this source no longer knows."""
        if self.where is None:
            return None
        then = self._read_as.get((table_id, since))
        if then is None:
            lost = since <= self._forgot
            return f"the column types read at v{since} are forgotten" if lost else None
        read = names_in(self.where)
        retyped = [
            f.name
            for f in now
            if (read is None or f.name.lower() in read)
            and f.name in then.names
            and then.field(f.name).type != f.type
        ]
        if not retyped:
            return None
        return (
            f"the type of {', '.join(retyped)}, which the source's where reads, changed since "
            f"v{since}; each refresh reads the table again until its next commit or a restart"
        )

    def _facts(
        self, t: Table, version: int | None, files: list[dict[str, Any]], source: str
    ) -> list[Fact]:
        schema = _arrow_schema(t)
        stats = [_stats(e, schema.names) for e in files]
        return self._facts_of(contract_facts(t, version), stats, schema, source)

    def _keep_entries(
        self, t: Table, files: list[dict[str, Any]], *, record: bool = True
    ) -> list[dict[str, Any]]:
        """The manifest entries of the data files that may hold rows passing
        `where` (`_keep`)."""
        if self.where is None:
            return files
        schema = _arrow_schema(t)
        stats = {e["data_file"]["file_path"]: _stats(e, schema.names) for e in files}
        keep = self._keep(stats, schema, record=record)
        return [e for e in files if e["data_file"]["file_path"] in keep]

    def _filter(self, rows: pa.Table) -> pa.Table:
        return rows if self.where is None else filter_rows(rows, self.where)

    def _rows(self, t: Table, s: IcebergSnapshot | None) -> tuple[pa.Table, list[dict[str, Any]]]:
        """The source's rows at snapshot `s`, and the manifest entries of the
        files they come from."""
        entries = _live_entries(t, s)
        files = _data_entries(entries)
        if any(e["data_file"]["content"] == DataFileContent.EQUALITY_DELETES for e in entries):
            # pyiceberg reads none: the descriptor's reader does.
            snap = self._native(_version(s))
            if snap is None or not _default_reads(snap.scan):
                why = (
                    _not_by_id(t)
                    or _held_twice(files)
                    or _equality_unread(
                        t, entries, _sequence_numbers(self._keep_entries(t, files, record=False))
                    )
                    or "a file is not Parquet, is in a store the engine can't read, or has a "
                    "struct with other fields than the table's"
                )
                raise ValueError(
                    f"{self.identifier} has equality deletes that sverify cannot read: {why}"
                )
            return snap.scan.to_arrow(), files
        if self.where is None:
            return _read(t, s), files
        keep = self._keep_entries(t, files)
        paths = {e["data_file"]["file_path"] for e in keep}
        tasks = [task for task in _tasks(t, s) if task.file.file_path in paths]
        return self._filter(to_schema(_scan(t, tasks, self.where), _arrow_schema(t))), keep

    def snapshot(self, version: int | None = None) -> Snapshot:
        """The table's rows at a snapshot, with what its metadata says about
        every row (`required` fields, file statistics, and the contract of
        an `IcebergSink` that wrote every snapshot). The columns are today's,
        found by field id. Where a column name has been another field's since
        an older snapshot, that snapshot has the columns it was written with.

        Args:
            version: A snapshot sequence number of the current snapshot's
                ancestry; 0 is the empty table before the first snapshot.
                Default: the current snapshot.

        Returns:
            The version, the rows and the facts.

        Raises:
            ValueError: No ancestor has that sequence number.
        """
        t = self.table()
        s = t.current_snapshot() if version is None else _at(t, version)
        if version is not None and s is None and version != 0:
            raise ValueError(f"{self.identifier} has no snapshot with sequence number {version}")
        v = _version(s)
        t = _as_of(t, s, self._ids.get(v), self._known(t))
        self._read_at(t, v)
        rows, files = self._rows(t, s)
        return Snapshot(version=v, table=rows, facts=self._facts(t, v, files, f"file stats @v{v}"))

    def _native(self, version: int | None = None) -> ScanSnapshot | None:
        """The snapshot at `version` as the Parquet files the engines read
        themselves (#173), by field id, with their position and equality
        deletes, and the same facts as `snapshot`. The files are local, or in
        S3 with the options of the table's FileIO (#3760). None where a file
        is not Parquet or in another store, the FileIO reaches S3 in a way
        those options don't cover (`_S3_UNMAPPED`), a file is there twice
        (`_held_twice`), or `_by_id` is False."""
        t = self.table()
        s = t.current_snapshot() if version is None else _at(t, version)
        if (version is not None and s is None and version != 0) or not _by_id(t):
            return None
        t = _as_of(t, s, self._ids.get(_version(s)), self._known(t))
        entries = _live_entries(t, s)
        if any(e["data_file"]["file_format"] != "PARQUET" for e in entries):
            return None
        uris = _file_uris(e["data_file"]["file_path"] for e in entries)
        if uris is None or (
            any(local_path(u) is None for u in uris.values()) and _s3_unmapped(t.io.properties)
        ):
            return None
        live = self._keep_entries(t, _data_entries(entries))
        kept = _sequence_numbers(live)
        if _held_twice(live) or _equality_unread(t, entries, kept) is not None:
            return None
        names = {i: n for n, i in zip(_arrow_schema(t).names, _field_ids(t), strict=True)}
        deletes: list[tuple[str, int]] = []
        equality: list[EqualityDelete] = []
        for e in entries:
            d = e["data_file"]
            if d["content"] == DataFileContent.DATA:
                continue
            if d["content"] == DataFileContent.POSITION_DELETES:
                deletes.append((d["file_path"], e["sequence_number"]))
            else:
                before = tuple(sorted(uris[p] for p in _applies_to(e, kept)))
                ids = tuple(d["equality_ids"])
                if before:
                    equality.append(
                        EqualityDelete(
                            uris[d["file_path"]], ids, tuple(names[i] for i in ids), before
                        )
                    )
        v = _version(s)
        self._read_at(t, v)
        files = {p: uris[p] for p in kept}
        remote = any(local_path(u) is None for u in uris.values())
        scan = Scan(
            tuple(sorted(files.values())),
            _arrow_schema(t),
            _deleted_rows(t.io, deletes, {p: (uris[p], n) for p, n in kept.items()})
            if deletes
            else None,
            self.where,
            f"{self.name}@v{v}",
            _field_ids(t),
            tuple(equality),
            storage=self._fileio_storage() if remote else None,
        )
        return ScanSnapshot(v, scan, self._facts(t, v, live, f"file stats @v{v}"))

    def contract(self, version: int | None = None) -> Contract | None:
        """The contract the table property `sverify.contract` records.

        Args:
            version: A snapshot's sequence number: the contract the table
                recorded while that snapshot was current, read from the
                metadata files the table's metadata log keeps. Default: the
                current one.

        Returns:
            The contract, or None if the table had none then (or its
            metadata file is gone).
        """
        return _contract_at(self.table(), version)

    def stored(self) -> Stored | None:
        """The node state the current snapshot holds, if an `IcebergSink`
        wrote it under the table's contract: the current snapshot is the
        sink's, or the snapshots after the sink's last one only rewrite
        files (`replace`, as compaction does). A restarted job's first
        refresh resumes the sink's node from it, when it was stored by the
        same plan from the same sources.

        Returns:
            The stored state, or None if a snapshot after the sink's last
            one changed rows, or a column of that write is another field now.
        """
        t = self.table()
        s, text = t.current_snapshot(), t.properties.get(KEY)
        if s is None or text is None:
            return None
        c = Contract.from_json(text)
        mine = _last_record(t, _write_of(c), _rewrites)
        if mine.record is None or not _same_fields(t, mine.walked[-1:]):
            return None
        where = f"{self.identifier}@v{_version(s)}"
        # A column added beside the sink's since is no part of its state.
        wrote = _wrote_in(t, mine.walked[-1])
        rows = _read(t, s).select([f.name for f in wrote.fields])
        stored = Stored.of(where, self.identifier, c, rows)
        return with_beside(stored, mine.record)

    def _recorded_rows(self) -> tuple[int, pa.Table] | None:
        t = self.table()
        last = _last_record(t, lambda m: m.get(APP), lambda m: True)
        if last.record is None:
            return None
        wrote = last.walked[-1]
        return _version(wrote), self._filter(_read(_in_schema(t, _wrote_in(t, wrote)), wrote))

    def _last_change(self) -> str:
        t = self.table()
        *later, mine = _last_record(t, lambda m: m.get(APP), lambda m: True).walked
        if not _same_fields(t, [mine]):
            return "a schema change, which adds no snapshot"
        s = next((s for s in later if s.summary is None or not _rewrites(s.summary)), later[0])
        operation = "unknown" if s.summary is None else s.summary.operation.value
        when = datetime.fromtimestamp(s.timestamp_ms / 1000, UTC)
        return f"v{_version(s)}, {operation}, {when:%Y-%m-%d %H:%M:%S} UTC"

    def _gone(self, version: int) -> bool:
        # Sequence numbers grow along the current snapshot's ancestry, newest
        # first. Where it reaches back past `version` without it, a rollback
        # removed it (ruling 515); where expiry cut it above `version`,
        # nothing says so.
        history = [_version(s) for s in _ancestry(self.table())]
        return version not in history and (not history or history[-1] < version)

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        """The change from sequence number `since` to `until`, as a refresh
        reads it.

        Args:
            since: The version the node's state was computed from.
            until: A snapshot sequence number to read up to. Default: the
                current snapshot.

        Returns:
            The rows of the files appends added (trusted), or the diff of
            the data files that changed (exact); or, where snapshot `since`
            is gone or unreadable, the snapshot at `until` and the reason.

        Raises:
            ValueError: No ancestor has sequence number `until`, or it is
                before `since` and the table still has `since`: the change
                back would keep the newer rows.
        """
        t = self.table()
        current = t.current_snapshot() if until is None else _at(t, until)
        if until is not None and current is None and until != 0:
            raise ValueError(f"{self.identifier} has no snapshot with sequence number {until}")
        end = _version(current)
        t = _as_of(t, current, self._ids.get(end), self._known(t))
        now = _table_id(t, self._known(t))
        was = self._other_table(since, now)
        self._read_at(t, end)
        retyped = self._retyped(now, since, _arrow_schema(t))
        files = _live_files(t, current)
        snapshot_facts = self._facts(
            t, end, self._keep_entries(t, files, record=False), f"file stats @v{end}"
        )
        schema = _arrow_schema(t)
        if was is not None:
            # Dropped and created again: v`since` was another table's (#533).
            # Or its names are other fields' now, so rows changed without a
            # snapshot (#5732).
            return self._full(
                since,
                end,
                self._rows(t, current)[0],
                f"{self.identifier} was created again since v{since} (table uuid {was} → {now})"
                if not same_table(was, now)
                else f"a column name of {self.identifier} stands for another field since v{since}",
                snapshot_facts,
                schema,
            )
        if retyped:
            return self._full(
                since,
                end,
                self._rows(t, current)[0],
                retyped,
                snapshot_facts,
                schema,
            )
        if end == since:
            return SourceBatch.unchanged(since, snapshot_facts)
        old = _at(t, since)
        if end < since and old is not None:
            # The table still holds `since`: a change back to an older version
            # would add no file and keep the newer rows (#4320).
            raise ValueError(
                f"{self.identifier}: version {end} is before version {since}, which the reader "
                "holds and the table still has: a refresh only moves forward"
            )
        between = [s for s in _ancestry(t) if since < _version(s) <= end]
        if since != 0 and old is None:
            return self._full(
                since,
                end,
                self._rows(t, current)[0],
                f"Iceberg snapshot v{since} is not an ancestor of v{end} (expired?)",
                snapshot_facts,
                schema,
            )
        appends = all(
            s.summary is not None and s.summary.operation == Operation.APPEND for s in between
        )
        if not appends:
            ops = sorted({str(s.summary.operation.value) for s in between if s.summary})
            try:
                gone, came = _changed_tasks(t, old, current)
                before = self._filter(to_schema(_scan(t, gone, self.where), schema))
                after = self._filter(to_schema(_scan(t, came, self.where), schema))
            except Exception as e:
                return self._full(
                    since,
                    end,
                    self._rows(t, current)[0],
                    f"Iceberg snapshots v{since}→v{end} unreadable: {first_line(e)}",
                    snapshot_facts,
                    schema,
                )
            paths = {task.file.file_path for task in came}
            changed = [e for e in files if e["data_file"]["file_path"] in paths]
            # Outside the `try`: a refusal for want of an engine is no unreadable file.
            inserts, deletes = split(snapshot_diff(before, after))
            return SourceBatch.from_changes(
                since,
                end,
                inserts=inserts,
                deletes=deletes,
                facts=self._facts(t, end, changed, f"file stats @v{end} (changed files)"),
                snapshot_facts=snapshot_facts,
                mode="snapshot_diff",
                schema=schema,
                assumes=(
                    f"Δ = snapshot v{end} − snapshot v{since} on the {len(gone)} + "
                    f"{len(came)} data file(s) that changed (not append-only: "
                    f"{', '.join(ops)}); only the snapshots are trusted"
                ),
            )
        # Appended files whose statistics rule `where` out add no rows.
        added = self._keep_entries(
            t, [e for e in files if int(e["sequence_number"]) > since], record=False
        )
        paths = {e["data_file"]["file_path"] for e in added}
        # A file that was there before may be added again (#7125).
        again = _twice(e["data_file"]["file_path"] for e in files)
        new = _changed_tasks(t, old, current)[1] if again & paths else _tasks(t, current)
        inserted = _scan(t, [x for x in new if x.file.file_path in paths], self.where)
        return SourceBatch.from_changes(
            since,
            end,
            inserts=self._filter(to_schema(inserted, schema)),
            facts=self._facts(t, end, added, f"file stats @v{end} (new files)"),
            snapshot_facts=snapshot_facts,
            assumes=f"Δ trusted as the files Iceberg appends v{since}→v{end} added",
            schema=schema,
        )


# Field ids of a position delete file's columns (Iceberg spec).
PATH_ID, POS_ID = 2147483546, 2147483545
POSITIONS = pa.schema(
    [
        pa.field(
            "file_path", pa.string(), nullable=False, metadata={"PARQUET:field_id": str(PATH_ID)}
        ),
        pa.field("pos", pa.int64(), nullable=False, metadata={"PARQUET:field_id": str(POS_ID)}),
    ]
)


class _DeleteManifestWriter(ManifestWriterV2):
    def content(self) -> ManifestContent:
        return ManifestContent.DELETES

    @property
    def _meta(self) -> dict[str, str]:
        return {**super()._meta, "content": "deletes"}


class _RowLevel(_FastAppendFiles):
    """A snapshot that adds data files and position delete files: pyiceberg
    0.12 writes no delete files itself (its deletes rewrite whole files)."""

    def __init__(self, deletes: list[DataFile], **kwargs: Any):
        super().__init__(**kwargs)
        self._deletes = deletes

    def _manifests(self) -> list[ManifestFile]:
        out = super()._manifests()
        if self._deletes:
            writer = _DeleteManifestWriter(
                spec=self._transaction.table_metadata.spec(),
                schema=self.schema(),
                output_file=self.new_manifest_output(),
                snapshot_id=self._snapshot_id,
                avro_compression=self._compression,
            )
            with writer:
                for f in self._deletes:
                    writer.add(
                        ManifestEntry.from_args(
                            status=ManifestEntryStatus.ADDED,
                            snapshot_id=self._snapshot_id,
                            sequence_number=None,
                            file_sequence_number=None,
                            data_file=f,
                        )
                    )
            out.append(writer.to_manifest_file())
        return out


def _partition_keys(spec: PartitionSpec, schema: Schema, rows: pa.Table) -> list[Record]:
    """The partition of each row of `rows` under `spec`, as the manifests
    record it. Transforms run on each value in Python: pyiceberg 0.12 needs
    `pyiceberg-core` for the Arrow kernels of every transform but `identity`."""
    if not spec.fields:
        return [Record()] * rows.num_rows
    columns = []
    for f in spec.fields:
        source = schema.find_field(f.source_id).field_type
        name = schema.find_column_name(f.source_id)
        assert name is not None
        fn = f.transform.transform(source)
        values = _get_field_from_arrow_table(rows, name).to_pylist()
        columns.append([fn(_to_partition_representation(source, v)) for v in values])
    return [Record(*vals) for vals in zip(*columns, strict=True)]


def _data_files(metadata: TableMetadata, rows: pa.Table, io: Any) -> list[DataFile]:
    """Data files of `rows` under the table's current spec: one or more per
    partition."""
    spec = metadata.spec()
    if not rows.num_rows:
        return []
    if spec.is_unpartitioned():
        return list(_dataframe_to_data_files(metadata, rows, io))
    schema = metadata.schema()
    groups: dict[Record, list[int]] = {}
    for i, key in enumerate(_partition_keys(spec, schema, rows)):
        groups.setdefault(key, []).append(i)
    target = int(
        metadata.properties.get(
            TableProperties.WRITE_TARGET_FILE_SIZE_BYTES,
            TableProperties.WRITE_TARGET_FILE_SIZE_BYTES_DEFAULT,
        )
    )
    task_schema = pyarrow_to_schema(
        rows.schema, name_mapping=schema.name_mapping, format_version=metadata.format_version
    )
    write_uuid, tasks = uuid.uuid4(), []
    for key, at in groups.items():
        partition = PartitionKey(
            field_values=[
                PartitionFieldValue(field=f, value=key[i]) for i, f in enumerate(spec.fields)
            ],
            partition_spec=spec,
            schema=schema,
        )
        part = rows.take(pa.array(at, pa.int64())).combine_chunks()
        for batches in bin_pack_arrow_table(part, target):
            tasks.append(
                WriteTask(
                    write_uuid=write_uuid,
                    task_id=len(tasks),
                    record_batches=batches,
                    partition_key=partition,
                    schema=task_schema,
                )
            )
    return list(write_file(io=io, table_metadata=metadata, tasks=iter(tasks)))


def _positions(
    t: Table, schema: pa.Schema, removed: pa.Table
) -> tuple[dict[str, list[int]], dict[str, DataFile]] | None:
    """Positions in the current snapshot's data files of the rows of
    `removed` (each removes one copy), skipping deleted positions, with the
    data files they are in; None if the table does not hold them all, or
    holds some in a data file of an older partition spec or in one that it holds twice
    (a position delete is on both), or if a column is a
    list, struct or map, which Arrow can't group by (#5734). Only files of the
    partitions the removed rows fall in, whose bounds admit a removed row,
    are read. Rows match as `row_key` compares them, in Arrow compute."""
    if any(pa.types.is_nested(f.type) for f in schema):
        return None
    # A deleted row may have a NULL where the node's rows no longer do (#6777).
    schema = pa.schema([f.with_nullable(True) for f in schema])
    keys = [str(i) for i in range(len(schema))]
    need = _copies(_model_values(removed.cast(schema), keys), keys)
    out: dict[str, list[int]] = {}
    files: dict[str, DataFile] = {}
    current = t.current_snapshot()
    spec = t.spec()
    stats = {e["data_file"]["file_path"]: _stats(e, schema.names) for e in _live_files(t, current)}
    touched: set[Record] | None = None
    if not spec.is_unpartitioned():
        try:
            touched = set(_partition_keys(spec, t.schema(), removed))
        except Exception:
            touched = None  # A transform pyiceberg can't run here: read every file.
    tasks = _tasks(t, current)
    twice = _twice(x.file.file_path for x in tasks)
    for task in tasks:
        if not need.num_rows:
            break
        path = task.file.file_path
        if (
            touched is not None
            and task.file.spec_id == spec.spec_id
            and task.file.partition not in touched
        ):
            continue
        wanted = arrow_rows(need.select(keys))
        if not any(_admits(stats.get(path, {}), schema, row) for row in wanted):
            continue
        # Every row of the file, deleted ones too, by field id.
        data = _scan(t, [FileScanTask(task.file)]).select(schema.names).cast(schema)
        rows = _model_values(data, keys).append_column("pos", _indices(data.num_rows))
        if task.delete_files:
            # The scan's plan gives only the deletes that apply to the file.
            applied = ((d.file_path, 0) for d in task.delete_files)
            gone = _deleted_rows(t.io, applied, {path: (path, 0)})
            deleted = gone.column("pos")
            rows = rows.filter(_call("invert", _is_in(rows.column("pos"), deleted)))
        taken, need = _take(need, rows, keys)
        if len(taken):
            if path in twice:
                return None
            out[path] = taken.to_pylist()
            files[path] = task.file
    if need.num_rows or any(f.spec_id != spec.spec_id for f in files.values()):
        return None
    return out, files


def _model_values(table: pa.Table, names: list[str]) -> pa.Table:
    """`table`'s columns renamed to `names`, with each double as the model
    compares it (`row_key`): one NaN and one zero, so grouping matches rows."""
    cols = []
    for c in table.columns:
        if pa.types.is_floating(c.type):
            c = _call("add", c, pa.scalar(0.0, c.type))  # -0.0 + 0.0 is 0.0
            c = _call("if_else", _call("is_nan", c), pa.scalar(float("nan"), c.type), c)
        cols.append(c)
    return pa.table(cols, names=names)


def _copies(rows: pa.Table, keys: list[str]) -> pa.Table:
    """Each distinct row of `rows` (grouping nulls) with how many copies it
    has, as `need`."""
    counted = rows.group_by(keys, use_threads=False).aggregate([([], "count_all")])
    return counted.select(keys).append_column("need", counted.column("count_all"))


def _take(need: pa.Table, rows: pa.Table, keys: list[str]) -> tuple[pa.Array, pa.Table]:
    """The positions (`rows`' `pos`) of the first copies of each row `need`
    asks for, in file order, and what `need` still asks for after them.

    `need` and `rows` are grouped together: each group holds the need row
    first (its position null), then the file's rows of that key."""
    both = pa.concat_tables(
        [
            need.append_column("pos", pa.nulls(need.num_rows, pa.int64())),
            rows.select(keys)
            .append_column("need", pa.nulls(rows.num_rows, pa.int64()))
            .append_column("pos", rows.column("pos")),
        ]
    )
    groups = both.group_by(keys, use_threads=False).aggregate([("need", "max"), ("pos", "list")])
    groups = groups.filter(_call("is_valid", groups.column("need_max")))
    lists = groups.column("pos_list").combine_chunks()
    wants = groups.column("need_max").combine_chunks()
    # Index of each position in its group's list; the need row is at 0.
    parent = _call("list_parent_indices", lists)
    index = _call("subtract", _indices(len(parent)), pc.take(lists.offsets, parent))
    first = _call(
        "and", _call("greater", index, 0), _call("less_equal", index, pc.take(wants, parent))
    )
    taken = _call("filter", _call("list_flatten", lists), first)
    found = _call("subtract", _call("list_value_length", lists), 1)
    left = _call("subtract", wants, _call("min_element_wise", wants, found))
    rest = groups.select(keys).append_column("need", left)
    return taken, rest.filter(_call("greater", left, 0))


def _admits(stats: dict[str, ColumnStats], schema: pa.Schema, row: tuple) -> bool:
    """Whether a file with these statistics may hold `row`: every integer,
    date or timestamp value lies within the file's bounds. (Bounds of a file
    with deletes cover its physical rows, so they still bound.)"""
    for f, v in zip(schema, row, strict=True):
        s = stats.get(f.name)
        if (
            s is None
            or v is None
            or not (pa.types.is_integer(f.type) or pa.types.is_temporal(f.type))
        ):
            continue
        try:
            if (s.lo is not None and v < s.lo) or (s.hi is not None and v > s.hi):
                return False
        except TypeError:
            continue
    return True


def _position_deletes(
    t: Table, positions: dict[str, list[int]], files: dict[str, DataFile]
) -> list[DataFile]:
    """One position delete file per data file (of the current spec), in the
    data file's partition, with its path as both bounds of `file_path`, so
    readers apply it to that file only."""
    out = []
    for path, pos in positions.items():
        data = files[path]
        name = t.location_provider().new_data_location(f"{uuid.uuid4()}-deletes.parquet")
        table = pa.table({"file_path": [path] * len(pos), "pos": sorted(pos)}, schema=POSITIONS)
        with t.io.new_output(name).create(overwrite=True) as f:
            pq.write_table(table, f)
        out.append(
            DataFile.from_args(
                content=DataFileContent.POSITION_DELETES,
                file_path=name,
                file_format=FileFormat.PARQUET,
                partition=data.partition,
                record_count=len(pos),
                file_size_in_bytes=len(t.io.new_input(name)),
                column_sizes={},
                value_counts={PATH_ID: len(pos), POS_ID: len(pos)},
                null_value_counts={PATH_ID: 0, POS_ID: 0},
                nan_value_counts={},
                lower_bounds={PATH_ID: path.encode()},
                upper_bounds={PATH_ID: path.encode()},
                spec_id=data.spec_id,
            )
        )
    return out


def _commit_rows(
    tx: Transaction,
    t: Table,
    rows: pa.Table | list[DataFile],
    deletes: list[DataFile],
    props: dict[str, str],
) -> None:
    """One snapshot that deletes by position and appends `rows` (or data
    files already written)."""
    snapshot = _RowLevel(
        deletes,
        operation=Operation.OVERWRITE if deletes else Operation.APPEND,
        transaction=tx,
        io=t.io,
        snapshot_properties=props,
    )
    added = rows if isinstance(rows, list) else _data_files(tx.table_metadata, rows, t.io)
    for f in added:
        snapshot.append_data_file(f)
    snapshot.commit()


PartitionField = tuple[str, str | Transform[Any, Any]] | tuple[str, str | Transform[Any, Any], str]
"""A partition field of `IcebergSink(partition_by=...)`: a column, a
transform (`"identity"`, `"day"`, `"bucket[16]"`, … or a pyiceberg
`Transform`) and optionally the field's name."""


def _partition_fields(
    fields: Sequence[PartitionField],
) -> list[tuple[str, Transform[Any, Any], str | None]]:
    out: list[tuple[str, Transform[Any, Any], str | None]] = []
    for f in fields:
        column, transform = f[0], f[1]
        name = f[2] if len(f) > 2 else None
        t = parse_transform(transform) if isinstance(transform, str) else transform
        if isinstance(t, UnknownTransform) or not isinstance(t, Transform):
            raise ValueError(f"partition_by: unknown transform {transform!r} of {column!r}")
        out.append((column, t, name))
    return out


def _spec_fields(t: Table) -> list[tuple[str | None, str]]:
    """The current spec's fields as (source column, transform)."""
    schema = t.schema()
    return [(schema.find_column_name(f.source_id), str(f.transform)) for f in t.spec().fields]


EMPTY: dict[str, str] = {}


class _Rewrite(_FastAppendFiles):
    """A `replace` snapshot: it removes data files and delete files and adds
    data files of the same rows (compaction). pyiceberg 0.12 has no
    compaction, writes no delete manifests, and refuses the summary of a
    `replace`."""

    def __init__(self, removed: list[DataFile], **kwargs: Any):
        super().__init__(operation=Operation.OVERWRITE, **kwargs)
        self._removed = {f.file_path for f in removed}
        for f in removed:
            self.delete_data_file(f)

    def _validate_concurrency(self) -> None:
        # A retry on top of another writer's snapshot would drop delete files
        # that writer added for the files this one rewrites: fail instead.
        if self._commit_window is not None and not self._commit_window.is_empty():
            raise CommitFailedException("the table changed during the compaction")

    def _existing_manifests(self) -> list[ManifestFile]:
        """The parent's manifests, without the removed files: rewritten (as
        `existing` entries) where they held one, dropped where they held
        nothing else."""
        out = []
        for manifest in super()._existing_manifests():
            entries = manifest.fetch_manifest_entry(io=self._io, discard_deleted=True)
            kept = [e for e in entries if e.data_file.file_path not in self._removed]
            if len(kept) == len(entries):
                out.append(manifest)
                continue
            if not kept:
                continue
            spec = self.spec(manifest.partition_spec_id)
            writer: ManifestWriter = (
                _DeleteManifestWriter(
                    spec=spec,
                    schema=self.schema(),
                    output_file=self.new_manifest_output(),
                    snapshot_id=self._snapshot_id,
                    avro_compression=self._compression,
                )
                if manifest.content == ManifestContent.DELETES
                else self.new_manifest_writer(spec)
            )
            with writer:
                for e in kept:
                    writer.add_entry(
                        ManifestEntry.from_args(
                            status=ManifestEntryStatus.EXISTING,
                            snapshot_id=e.snapshot_id,
                            sequence_number=e.sequence_number,
                            file_sequence_number=e.file_sequence_number,
                            data_file=e.data_file,
                        )
                    )
            out.append(writer.to_manifest_file())
        return out

    def _summary(self, snapshot_properties: dict[str, str] = EMPTY) -> Summary:
        out = super()._summary(snapshot_properties)
        return Summary(Operation.REPLACE, **out.additional_properties)


def _picked(group: Sequence[FileScanTask], target: int) -> list[FileScanTask]:
    """The files of a partition that a compaction rewrites: those with deletes, and those under
    the size `target` where there are two or more."""
    small = [x for x in group if x.file.file_size_in_bytes < target]
    deleted = [x for x in group if x.delete_files]
    return list({x.file.file_path: x for x in deleted + small * (len(small) > 1)}.values())


def _left(t: Table, tasks: Iterable[FileScanTask]) -> set[str]:
    """The files of `tasks` whose rows pyiceberg would read wrong, or write back wrong: a
    compaction would store that, and remove the file with the right values, so it leaves them
    (rulings 653, 657 and 659). What it writes wrong depends on the table alone, so all are left.
    Warns once, and names them."""
    files = [x.file for x in tasks]
    lost: dict[str, str] = {}
    for column in _arrow_schema(t):
        if names := miswritten(column):
            what = (
                f"would write NULL in column {column.name!r} for a field whose name isn't plain, "
                f"here {', '.join(map(repr, names))} (#6595)"
            )
            lost = {f.file_path: what for f in files}
            break
    else:
        for _column, file, what in lost_in(t, files):
            lost.setdefault(file, what)
    if lost:
        warnings.warn(
            f"{'.'.join(t.name())}: the compaction leaves {', '.join(sorted(lost))} as they are. "
            f"The installed pyiceberg {next(iter(lost.values()))}.",
            SverifyWarning,
            stacklevel=2,
        )
    return set(lost)


def _compaction(t: Table) -> tuple[list[FileScanTask], list[DataFile]]:
    """What a compaction of the current snapshot rewrites: in each partition
    of the current spec, the data files with position deletes and, if there
    are two or more, the files under the target file size, but none that
    pyiceberg reads or writes wrong (`_left`); and the delete files that no data file
    it keeps reads."""
    s = t.current_snapshot()
    if s is None:
        return [], []
    spec = t.spec()
    target = int(
        t.properties.get(
            TableProperties.WRITE_TARGET_FILE_SIZE_BYTES,
            TableProperties.WRITE_TARGET_FILE_SIZE_BYTES_DEFAULT,
        )
    )
    groups: dict[Record, list[FileScanTask]] = {}
    tasks = _tasks(t, s)
    twice = _twice(x.file.file_path for x in tasks)
    for task in tasks:
        if task.file.file_path in twice:
            continue  # a file is removed by its path, each time the table holds it
        if task.file.spec_id == spec.spec_id and task.file.file_format == FileFormat.PARQUET:
            groups.setdefault(task.file.partition, []).append(task)
    whole = [
        group
        for group in groups.values()
        if all(d.content == DataFileContent.POSITION_DELETES for x in group for d in x.delete_files)
    ]
    left = _left(t, (x for group in whole for x in _picked(group, target)))
    rewrite = [
        x
        for group in whole
        for x in _picked([x for x in group if x.file.file_path not in left], target)
    ]
    chosen = {x.file.file_path for x in rewrite}
    read = {d.file_path for x in tasks if x.file.file_path not in chosen for d in x.delete_files}
    gone: dict[str, DataFile] = {}
    for x in tasks:
        for d in x.delete_files:
            if d.file_path not in read:
                gone[d.file_path] = d
    return rewrite, list(gone.values())


def _compact(t: Table, props: dict[str, str]) -> dict[str, int]:
    """Rewrite what `_compaction` picks as one `replace` snapshot with the
    snapshot properties `props`; the counts of files it removed and added."""
    rewrite, deletes = _compaction(t)
    if not rewrite and not deletes:
        return {"data_files_removed": 0, "delete_files_removed": 0, "data_files_added": 0}
    rows = _scan(t, rewrite)
    with t.transaction() as tx:
        added = _data_files(tx.table_metadata, rows, t.io)
        snapshot = _Rewrite(
            [x.file for x in rewrite] + deletes,
            transaction=tx,
            io=t.io,
            snapshot_properties=props,
        )
        for f in added:
            snapshot.append_data_file(f)
        snapshot.commit()
    return {
        "data_files_removed": len(rewrite),
        "delete_files_removed": len(deletes),
        "data_files_added": len(added),
    }


def _files(t: Table, snapshots: Sequence[IcebergSnapshot], seen: dict[str, set[str]]) -> set[str]:
    """Every file the snapshots reference: manifest lists, manifests, and
    the data and delete files of their entries. `seen` caches manifests."""
    out: set[str] = set()
    for s in snapshots:
        out.add(s.manifest_list)
        for m in s.manifests(t.io):
            if m.manifest_path not in seen:
                entries = m.fetch_manifest_entry(io=t.io, discard_deleted=False)
                seen[m.manifest_path] = {e.data_file.file_path for e in entries}
            out.add(m.manifest_path)
            out |= seen[m.manifest_path]
    return out


def _expire(t: Table, keep: set[int], older_than: datetime) -> tuple[int, int]:
    """Expire the snapshots older than `older_than` that are not in `keep`
    nor a branch or tag head, and delete the files only they referenced.
    The numbers of snapshots expired and files deleted."""
    protected = {ref.snapshot_id for ref in t.metadata.refs.values()}
    cutoff = older_than.timestamp() * 1000
    gone = [
        s
        for s in t.snapshots()
        if s.timestamp_ms < cutoff and s.snapshot_id not in keep | protected
    ]
    if not gone:
        return 0, 0
    ids = {s.snapshot_id for s in gone}
    seen: dict[str, set[str]] = {}
    before = _files(t, gone, seen)
    t.maintenance.expire_snapshots().by_ids(sorted(ids)).commit()
    t = t.refresh()
    unused = before - _files(t, t.snapshots(), seen)
    for path in sorted(unused):
        with contextlib.suppress(FileNotFoundError):
            t.io.delete(path)
    return len(gone), len(unused)


class _Conflict(CommitFailedException):
    """Another writer of the sink committed while this one did (#534)."""


class _Guarded(Transaction):
    """A transaction whose commit is made only on the snapshot it was built
    on: where pyiceberg would retry it on top of another writer's snapshot,
    `refuse` raises `_Conflict` instead. A retry on top of another writer
    of the sink would write the change a second time (#534), and one on top
    of any other commit would record the contract over rows it never
    checked (#3687)."""

    def __init__(self, table: Table, refuse: Callable[[Table], None]):
        super().__init__(table)
        self._refuse = refuse

    def _rebuild_snapshot_updates(self) -> None:
        self._refuse(self._table)
        super()._rebuild_snapshot_updates()


class IcebergSink(_TableSink[Table]):
    """Stores a node in an Iceberg table, exactly once per state:
    `node.write(IcebergSink(catalog, identifier))`, written by every
    `refresh`.

    After the first write, each state is one snapshot the size of the change:
    position delete files for the removed rows (one copy each, so
    duplicates are exact) and a data file of the added rows. In a
    partitioned table, the deletes and the new rows go to the partitions
    the change touches, and the other partitions keep their files. A new sink
    on an existing table, or a table that does not hold the rows the sink
    wrote, is overwritten. Every snapshot records the contract's plan hash,
    the epoch (sum of source versions) and the app id; a state whose epoch
    the last snapshot of this app already has is skipped, unless another
    plan wrote it: then the table is overwritten, schema included. The
    contract is also the table property `sverify.contract`, and columns the
    view proves NOT NULL are `required`. `name` is the table's name in the
    plans that read the stored node (default: the last part of
    `identifier`); `app_id` defaults to `sverify:<name>`.

    The node `write` returns reads the table as an `IcebergSource` and builds
    on the contract the stored node proved. A restarted job that builds the
    same nodes resumes from the table on its first refresh. The refresh's
    report includes what each write did (`SinkWrite`). It raises
    `ValueError` if the table holds this state's epoch from other contents
    of a `StaticSource`.

    The first write creates the table with `location`, the partition fields
    of `partition_by` and the table `properties` beside the sink's own, in
    one commit. A catalog without a default location, such as Unity
    Catalog's Iceberg REST catalog on a schema without a managed storage
    root, needs `location`. They only apply to a table the sink creates: an
    overwrite keeps the table's location, spec and properties, and a sink on
    an existing table that differs from them warns once
    (`IcebergSink._create_options_ignored`).

    Every write adds a snapshot and small files: a refresh that deletes rows
    adds a position delete file and a data file, which readers open and the
    sink's next write searches. `compact_every` compacts the table
    (`maintain`) after every so many writes: in each partition, it rewrites
    the data files with position deletes, and the small files where there
    are two or more, as data files of their live rows, and drops the delete
    files no remaining data file reads, in one `replace` snapshot. With
    `snapshot_retention`, it then expires the snapshots older than that
    (keeping the `min_snapshots` newest and the sink's own last snapshot)
    and deletes the files only they referenced. A compaction snapshot
    records the contract, and a restarted job resumes past it, as it does
    past another writer's compaction. pyiceberg rewrites the table's
    metadata file on every commit; the table properties
    `write.metadata.delete-after-commit.enabled` and
    `write.metadata.previous-versions-max` (`properties`) bound those.

    Args:
        catalog: A pyiceberg catalog.
        identifier: The sink table's identifier; the first write creates it.
        app_id: The application id recorded in each snapshot. Default:
            `"sverify:<name>"`.
        name: The table's name in the plans that read the stored node.
            Default: the last part of `identifier`.
        location: The location of the table the first write creates.
            Default: None, the catalog's default.
        partition_by: The partition fields of the table the first write
            creates, each `(column, transform)` or `(column, transform,
            name)`; a transform is `"identity"`, `"year"`, `"month"`,
            `"day"`, `"hour"`, `"bucket[N]"`, `"truncate[W]"` or a pyiceberg
            `Transform`. Default: None, unpartitioned.
        properties: Table properties of the table the first write creates,
            such as `"write.target-file-size-bytes"`, besides the sink's own
            (`sverify.*`). Default: None.
        compact_every: Compact the table after every this many writes
            (`maintain`), also counted across restarts. Default: None, never.
        snapshot_retention: With `compact_every`, then expire the snapshots
            older than this and delete the files only they referenced
            (`maintain(snapshot_retention=...)`). Nodes reading the stored node from an
            expired snapshot read the whole table, so keep it longer than
            the gap between their refreshes. Default: None, no expiry.
        min_snapshots: The newest snapshots of the table's history an
            expiry keeps, however old. Default: 1.
        reproducible: What a rerun of a state must reproduce
            (`sv.equivalent(...)`). Default: rows and list elements as
            multisets, one zero and one NaN (`zeros="canon"`), doubles within
            the plan's bound and other values exact
            (`sverify.observation.PLAN_BOUND`); `sv.equivalent()` asks for the
            same bits.

    Raises:
        ValueError: A transform of `partition_by` is unknown, or
            `properties` sets a `sverify.*` property, or `compact_every` or
            `min_snapshots` is below 1.

    Attributes:
        catalog: The catalog.
        identifier: The sink table's identifier.
        name: The table's name in the plans that read the stored node.
        table_location: `location`, or None.
        partition_by: The partition fields, as `(column, Transform, name or
            None)`.
        properties: `properties`, or an empty dict.
        compact_every: Writes between compactions, or None.
        snapshot_retention: The expiry's retention after a compaction, or
            None.
        min_snapshots: The newest snapshots an expiry keeps.

    Examples:
        A sink partitioned by day, at a location of its own:

        ```python
        IcebergSink(
            catalog,
            "lake.daily",
            location="s3://lake/daily",
            partition_by=[("day", "day"), ("host", "identity")],
            properties={"write.target-file-size-bytes": str(64 << 20)},
        )
        ```
    """

    _create_options_ignored = "create options ignored"
    """The start of the warning a sink on an existing table gives when the
    table differs from its `location`, `partition_by` or `properties`."""
    _create_errors = (TableAlreadyExistsError, CommitFailedException)
    _commit_errors = (_Conflict,)

    def __init__(
        self,
        catalog: Catalog,
        identifier: str,
        *,
        app_id: str | None = None,
        name: str | None = None,
        location: str | None = None,
        partition_by: Sequence[PartitionField] | None = None,
        properties: Mapping[str, str] | None = None,
        compact_every: int | None = None,
        snapshot_retention: Duration | None = None,
        min_snapshots: int = 1,
        reproducible: Lenses | None = None,
    ):
        self.catalog, self.identifier = catalog, identifier
        name = name or identifier.rsplit(".", 1)[-1]
        if min_snapshots < 1:
            raise ValueError(f"min_snapshots must be at least 1, got {min_snapshots}")
        super().__init__(
            name,
            app_id=app_id,
            location=identifier,
            compact_every=compact_every,
            reproducible=reproducible,
        )
        self.table_location = location
        self.partition_by = _partition_fields(partition_by or [])
        self.properties = {str(k): str(v) for k, v in (properties or {}).items()}
        if mine := sorted(k for k in self.properties if k.startswith("sverify.")):
            raise ValueError(f"properties: {mine} are the sink's own")
        self._checked = False
        """Whether an existing table was compared with the create options."""
        self.snapshot_retention = (
            None
            if snapshot_retention is None
            else duration(snapshot_retention, "snapshot_retention")
        )
        self.min_snapshots = min_snapshots

    def _credential_uses(self, access: Access) -> list[CredentialUse]:
        return [use(self, f"catalog {_catalog_name(self.catalog)}", access)]

    def source(self) -> IcebergSource:
        """The table as a source, for the nodes that read the stored node."""
        return IcebergSource(self.catalog, self.identifier, name=self.name)

    def _stored(self) -> Stored | None:
        table = self._open()
        if table is None:
            return None
        refuse_miswritten(_arrow_schema(table), self.identifier)  # with the sink's own way out
        return self.source().stored()

    def _open(self) -> Table | None:
        if not self.catalog.table_exists(self.identifier):
            return None
        return self.catalog.load_table(self.identifier)

    def _attach(
        self,
        view: IncrementalView,
        stored: Stored | None = None,
        base: Contract | Stored | None = None,
    ) -> None:
        """Refuse a column that pyiceberg would write wrong before the node goes on, also over
        rows that an earlier release stored, and where nothing changed (ruling 659)."""
        refuse_miswritten(view.schema, self.identifier)
        super()._attach(view, stored, base)

    def _quarantine_default(self) -> IcebergSink:
        return IcebergSink(
            self.catalog, self.identifier + "_quarantine", name=self.name + "_quarantine"
        )

    def _found_quarantine(self) -> _quarantine.Found | None:
        t = self._open()
        if t is None:
            return None
        run = _ancestry(t)
        records = (s.summary.get(_quarantine.RECORD_KEY) for s in run if s.summary is not None)
        whole = not run or _version(run[-1]) == 1
        return _quarantine.Found(
            [f.name for f in t.schema().fields],
            next(iter(t.scan().plan_files()), None) is None,
            next((r for r in records if r is not None), None),
            whole,
        )

    def _write_quarantine(self, rows: pa.Table, record: dict[str, Any]) -> None:
        table = self._open()
        if table is None:
            table = self.catalog.create_table(self.identifier, schema=rows.schema)
        props = {_quarantine.RECORD_KEY: json.dumps(record)}
        refuse_lost(rows, self.identifier)
        table.overwrite(rows, snapshot_properties=props)

    def _read_quarantine(self) -> tuple[pa.Table, dict[str, Any]] | None:
        table = self._open()
        if table is None:
            return None
        # A compaction after the write keeps the rows it recorded (#5781).
        text = _last_record(table, lambda m: m.get(_quarantine.RECORD_KEY), _rewrites).record
        if text is None:
            return None
        rows = _read(table, table.current_snapshot())
        return rows, _quarantine.read_record(json.loads(text))

    def _version_of(self, table: Table) -> int:
        return _version(table.current_snapshot())

    def _since(self, reader: IcebergSource, latest: int, own: str | int) -> tuple[int | None, bool]:
        t, changed = reader.table(), False
        for s in _ancestry(t, _at(t, latest)):
            m = s.summary
            if own == _version(s) or (m is not None and own == m.get(COMMIT_KEY)):
                return _version(s), changed
            # A replacement's emptying snapshot names its plan alone (`_emptied`).
            sverify = m is not None and (m.get(APP) or m.get(PLAN)) is not None
            changed |= not sverify and (m is None or not _rewrites(m))
        return (0, changed) if own == 0 else (None, True)

    def _epoch_of(self, table: Table) -> int | None:
        """The epoch of the last snapshot this sink's `app_id` wrote."""
        for s in _ancestry(table):
            if s.summary is not None and s.summary.get(APP) == self.app_id:
                return int(s.summary.get(EPOCH, "-1"))
        return None

    def _contract_of(self, table: Table) -> Contract | None:
        """The table property `sverify.contract`."""
        text = table.properties.get(KEY)
        return None if text is None else Contract.from_json(text)

    def _head_of(self, table: Table) -> tuple[int | None, Contract | None, bool, str | None]:
        """In one walk of the current snapshot's ancestry: the app's last
        epoch, the contract, whether the snapshots after the app's last one
        only rewrite files (a compaction keeps the rows) and its columns are
        still the fields that write had, and that commit's id. The contract is
        the one that write recorded, by its digest: after a rollback the
        table's properties still hold a later write's (#4320)."""
        kept = True
        for s in _ancestry(table):
            if s.summary is not None and s.summary.get(APP) == self.app_id:
                same = _same_fields(table, [s])
                self._changed = ROWS_CHANGED if same else _moved(table, s)
                epoch = int(s.summary.get(EPOCH, "-1"))
                record = _contract_of(table, s, _version(s))
                return epoch, record, kept and same, s.summary.get(COMMIT_KEY)
            if s.summary is None or not _rewrites(s.summary):
                kept = False
        return None, None, True, None

    def _transaction(self, t: Table) -> Transaction:
        """A transaction on `t`, the table `contract()` read: its commit
        asserts `t`'s snapshot, and pyiceberg's retry on a newer one
        (`_Guarded`) is refused (#3687)."""

        def refuse(now: Table) -> None:
            raise _Conflict(f"the table moved to snapshot {now.metadata.current_snapshot_id}")

        return _Guarded(t, refuse)

    def _own(self, t: Table) -> tuple[list[IcebergSnapshot], dict[str, str]]:
        """The current snapshot's ancestry down to the sink's last snapshot,
        and that snapshot's sverify properties, if the snapshots after it only
        rewrite files (`replace`); else nothing."""
        text = t.properties.get(KEY)
        if text is None:
            return [], {}
        plan = Contract.from_json(text).plan
        mine = _last_record(
            t, lambda m: m if m.get(APP) == self.app_id and m.get(PLAN) == plan else None, _rewrites
        )
        if mine.record is None or not _same_fields(t, mine.walked[-1:]):
            return [], {}
        own = {k: mine.record.get(k) for k in (PLAN, EPOCH, APP, WRITE, COMMIT_KEY, FIELDS_KEY)}
        return mine.walked, {k: v for k, v in own.items() if v is not None}

    def maintain(
        self,
        *,
        snapshot_retention: Duration | None = None,
        min_snapshots: int | None = None,
    ) -> dict[str, int]:
        """Compact the table, and with `snapshot_retention`, expire the
        snapshots older than that and delete the files only they referenced. The compaction
        rewrites, in each partition of the current spec, the data files with
        position deletes, and the files under `write.target-file-size-bytes`
        where there are two or more, as data files of their live rows, and
        drops the delete files that no remaining data file reads, in one
        `replace` snapshot. It records the sverify properties of the sink's
        last snapshot, if no other writer changed rows since, so a restarted
        job resumes past it. The expiry keeps the `min_snapshots` newest
        snapshots, the sink's last snapshot and the ones after it, and branch
        and tag heads.

        Args:
            snapshot_retention: How old a snapshot may be and still be read,
                a `timedelta` or an ISO 8601 duration (`"P7D"`), as the
                constructor's `snapshot_retention`. Nodes reading the stored
                node from an older snapshot read the whole table. Default:
                None, no expiry.
            min_snapshots: The newest snapshots the expiry keeps. Default:
                the sink's `min_snapshots`.

        Returns:
            The counts of data files the compaction removed and added
            (`"data_files_removed"`, `"data_files_added"`) and of delete
            files it removed (`"delete_files_removed"`), and with
            `snapshot_retention`,
            of snapshots expired (`"snapshots_expired"`) and files deleted
            (`"files_deleted"`); empty if the table does not exist.

        Raises:
            CommitFailedException: Another writer committed to the table
                during the compaction (pyiceberg's).
        """
        expire = None if snapshot_retention is None else duration(snapshot_retention)
        if not self.catalog.table_exists(self.identifier):
            return {}
        t = self.catalog.load_table(self.identifier)
        out: dict[str, int] = dict(_compact(t, self._own(t)[1]))
        if expire is not None:
            t = self.catalog.load_table(self.identifier)
            run, _ = self._own(t)
            keep = {
                s.snapshot_id for s in run + _ancestry(t)[: min_snapshots or self.min_snapshots]
            }
            now = datetime.now(UTC)
            out["snapshots_expired"], out["files_deleted"] = _expire(t, keep, now - expire)
        return out

    def _maintain(self) -> None:
        self.maintain(snapshot_retention=self.snapshot_retention)

    def _schema_of(self, table: Table) -> pa.Schema:
        return _arrow_schema(table)

    def _create(self, change: SinkChange) -> Table:
        """Create the table with the create options and the contract, in
        one commit."""
        self._refuse_lost(change, whole=True)
        self._checked = True
        schema = change.schema
        props = {**self.properties, KEY: change.contract.to_json()}
        if not self.partition_by:
            return self.catalog.create_table(
                self.identifier, schema=schema, location=self.table_location, properties=props
            )
        tx = self.catalog.create_table_transaction(
            self.identifier, schema=schema, location=self.table_location, properties=props
        )
        with tx.update_spec() as update:
            for column, transform, field in self.partition_by:
                update.add_field(column, transform, field)
        return tx.commit_transaction()

    def _refuse_lost(self, change: SinkChange, *, whole: bool) -> None:
        """Refuse a change that pyiceberg would write as other rows, before anything is. With
        a delete, such a table is written anew (`_positions`), so its rows are asked too."""
        if any(loses(f.type) for f in change.schema):
            parts = [] if whole else [change.inserts, change.deletes]
            if whole or change.deletes.num_rows:
                parts.append(change.table)
            for rows in parts:
                refuse_lost(rows, self.identifier)

    def _opened(self, table: Table, created: bool, change: SinkChange) -> Table:
        if not created:
            self._refuse_lost(change, whole=change.replace)
            self._check_existing(table)
        return table

    def _check_existing(self, t: Table) -> None:
        """Warn, once, where an existing table differs from the create
        options, which apply only to a table the sink creates."""
        if self._checked:
            return
        self._checked = True
        differs = []
        if self.table_location is not None and (
            t.location().rstrip("/") != self.table_location.rstrip("/")
        ):
            differs.append(f"location {t.location()!r}, not {self.table_location!r}")
        if self.partition_by:
            want = [(c, str(tr)) for c, tr, _ in self.partition_by]
            if _spec_fields(t) != want:
                differs.append(f"partition fields {_spec_fields(t)}, not {want}")
        other = {k: v for k, v in self.properties.items() if t.properties.get(k) != v}
        if other:
            differs.append(f"other values of the properties {sorted(other)}")
        if differs:
            warnings.warn(
                f"{self.identifier}: {self._create_options_ignored}: the existing table has "
                + "; ".join(differs),
                SverifyWarning,
                stacklevel=2,
            )

    def _props(self, contract: Contract) -> dict[str, str]:
        """The sverify properties of the snapshot of `contract`."""
        text = contract.to_json()
        return {
            PLAN: contract.plan,
            EPOCH: str(contract.epoch),
            APP: self.app_id,
            WRITE: _digest(text),
            **self._beside(),
        }

    def _write_native(self, table: Table, change: SinkChange) -> SinkWrite | None:
        """Have DuckDB write the data file of the rows the change inserts,
        find the positions of the rows it deletes, and commit them as one
        snapshot with the contract. None where only
        the Arrow path writes: partitioned tables, nested columns, object
        stores, or a table that does not hold the rows the change deletes."""
        t = table
        assert change._native is not None
        contract, props = change.contract, self._props(change.contract)
        _, delta = change._native
        writer = change._writer
        assert writer is not None
        schema = change.schema
        fields = t.schema().fields
        if not t.spec().is_unpartitioned() or any(pa.types.is_nested(f.type) for f in schema):
            return None
        ids = {f.name: f.field_id for f in fields}

        def data_file(sql: str, metadata: TableMetadata) -> list[DataFile]:
            uri = t.location_provider().new_data_location(f"{uuid.uuid4()}-sverify.parquet")
            local = _local(uri)
            assert local is not None
            os.makedirs(os.path.dirname(local), exist_ok=True)
            if not writer.copy(sql, local, schema, ids):
                os.remove(local)
                return []
            return [_data_file(t.io, metadata, uri, change)]

        if _local(t.location()) is None:
            return None
        # A proof can rest on a source fact the files contradict (#5768).
        # Where DuckDB cannot read a constraint, the Arrow path writes.
        broken = writer.breaking(writer.inserts_sql(delta, schema), row_checks(contract))
        if broken is None:
            return None
        if broken:
            raise breaks_constraints(self.location, contract, broken)
        inserted, deleted = writer.counts(delta)
        deletes: list[DataFile] = []
        if deleted:
            # The snapshot the transaction is on, whose files it deletes from (#3745).
            snap = self.source()._native(_version(t.current_snapshot()))
            gone = writer.deletes_by_file(change._scan(None if snap is None else snap.scan), delta)
            if gone is None:
                return None
            tasks = {x.file.file_path: x for x in _tasks(t, t.current_snapshot())}
            uris = {_local(p): p for p in tasks}
            by_file = {uris[f]: pos for f, pos in gone.items()}
            data = {p: tasks[p].file for p in by_file}
            deletes = _position_deletes(t, by_file, data)
        with self._transaction(t) as tx:
            tx.set_properties({KEY: contract.to_json()})
            _allow_nulls(tx, t, contract)
            rows = writer.inserts_sql(delta, schema)
            added = data_file(rows, tx.table_metadata) if inserted else []
            _commit_rows(tx, t, added, deletes, props)
        return SinkWrite(
            mode="row_level" if deleted else "append",
            version=None,
            contract=contract,
            inserts=inserted,
            deletes=deleted,
        )

    def _replace_native(self, table: Table, created: bool, change: SinkChange) -> SinkWrite | None:
        """Have the view's engine write the state's data files, with the
        table's field ids, in a directory of their own under the table's
        data, and commit them in place of its rows as one snapshot with the
        contract, as `_write_arrow` does (#3746, ruling 449). The rows never
        pass through the process: the NOT NULL columns are checked from the
        footers, and the metrics come from them. None where only the Arrow
        path writes: partitioned tables, nested columns, object stores, or
        an engine that writes no files."""
        t = table
        contract, schema = change.contract, change.schema
        if (
            not t.spec().is_unpartitioned()
            or any(pa.types.is_nested(f.type) for f in schema)
            or _local(t.location()) is None
        ):
            return None
        uri = t.location_provider().new_data_location(f"sverify-{uuid.uuid4()}")
        directory = _local(uri)
        if directory is None:
            return None
        try:
            metas = self._commit_files(t, created, change, uri, directory)
        except _NoFiles:
            return None
        return SinkWrite(
            mode="created" if created else "overwrite",
            version=None,
            contract=contract,
            inserts=sum(m.num_rows for m in metas),
            deletes=0,
        )

    def _commit_files(
        self, t: Table, created: bool, change: SinkChange, uri: str, directory: str
    ) -> list[pq.FileMetaData]:
        """`_replace_native`'s snapshot: the schema replaced, the files
        written with its field ids, the table's rows deleted and the files
        appended. Raises `_NoFiles`, committing nothing, where the engine
        writes none."""
        contract, schema, props = change.contract, change.schema, self._props(change.contract)
        with self._transaction(t) as tx:
            tx.set_properties({KEY: contract.to_json()})
            if not created:
                _replace_schema(tx, _arrow_schema(t), schema)
            ids = {f.name: f.field_id for f in tx.table_metadata.schema().fields}
            target = pa.schema(
                [f.with_metadata({b"PARQUET:field_id": str(ids[f.name]).encode()}) for f in schema]
            )
            try:
                files = change._write_files(directory, target)
                if files is None:
                    raise _NoFiles
                footers = {f: pq.ParquetFile(f).metadata for f in files}
                broken = change._checks_broken() | change._nulls_broken(footers, self.location)
                if broken:
                    raise breaks_constraints(self.location, contract, broken)
                added = []
                for f, meta in footers.items():
                    if not meta.num_rows:  # a file DuckDB may leave optional columns in
                        os.remove(f)
                        continue
                    added.append(
                        _data_file(t.io, tx.table_metadata, f"{uri}/{os.path.basename(f)}", change)
                    )
                if t.current_snapshot() is not None and not created:
                    tx.delete(AlwaysTrue(), snapshot_properties=_emptied(contract))
                _commit_rows(tx, t, added, [], props)
            except BaseException:
                import shutil

                shutil.rmtree(directory, ignore_errors=True)
                raise
        return list(footers.values())

    def _write_arrow(self, table: Table, created: bool, change: SinkChange) -> SinkWrite:
        """Create or overwrite the table, or write the change as position
        deletes and new rows, in one snapshot that records the contract."""
        t = table
        contract, schema, props = change.contract, change.schema, self._props(change.contract)
        found: tuple[dict[str, list[int]], dict[str, DataFile]] | None = None
        if not created and not change.replace:
            removed = change.deletes
            found = _positions(t, schema, removed) if removed.num_rows else ({}, {})
        mode: Literal["created", "append", "row_level", "overwrite"]
        if found is None:
            mode = "created" if created else "overwrite"
            rows = change.table
            deleted = 0
            deletes: list[DataFile] = []
        else:
            positions, files = found
            mode = "row_level" if positions else "append"
            rows = change.inserts
            deleted = sum(len(p) for p in positions.values())
            deletes = _position_deletes(t, positions, files)
        broken = change._broken(rows)
        if broken:
            raise breaks_constraints(self.location, contract, broken)
        with self._transaction(t) as tx:
            tx.set_properties({KEY: contract.to_json()})
            if found is None:
                if not created:
                    _replace_schema(tx, _arrow_schema(t), schema)
                # Delete, then append ours, the record on the append only:
                # the empty table between, rolled back to, is no write
                # (#4320). pyiceberg's overwrite records both, and splits
                # rows by partition with Arrow kernels that need
                # `pyiceberg-core` for `day()` and the other transforms.
                if t.current_snapshot() is not None:
                    tx.delete(AlwaysTrue(), snapshot_properties=_emptied(contract))
                _commit_rows(tx, t, rows, [], props)
            else:
                _allow_nulls(tx, t, contract)
                _commit_rows(tx, t, rows, deletes, props)
        return SinkWrite(
            mode=mode, version=None, contract=contract, inserts=rows.num_rows, deletes=deleted
        )
