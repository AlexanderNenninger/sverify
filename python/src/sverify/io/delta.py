"""Delta Lake tables (delta-rs) as change sources and sinks.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.

A `DeltaSource` gives the nodes reading it Arrow tables: the snapshot at a version,
and the change between two versions from the Change Data Feed, where
`insert` and `update_postimage` rows have weight +1 and `delete` and
`update_preimage` rows weight -1. Its metadata gives facts about every row:
schema nullability (enforced by writers), CHECK constraints
(`delta.constraints.*`, enforced by writers) and per-file statistics from the
add actions (trusted).

A `DeltaSink` stores a node (`node.write(DeltaSink(uri))`) in a Delta
table, one commit per state, exactly once (Delta's transaction identifiers),
with the node's proved guarantees as NOT NULL columns and CHECK constraints,
and the contract in the commit metadata. A restarted job resumes from it
(`DeltaSource.stored`), and nodes downstream read it through its Change Data
Feed.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import tempfile
import time
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from itertools import takewhile
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import TYPE_CHECKING, Any, Literal
from urllib.parse import unquote, urlparse

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.dataset as ds
import pyarrow.fs as pafs
import pyarrow.parquet as pq
import sqlglot as sg

try:
    from deltalake import (
        CommitProperties,
        DeltaTable,
        QueryBuilder,
        Transaction,
        write_deltalake,
    )
    from deltalake.exceptions import CommitFailedError, DeltaError, TableNotFoundError
    from deltalake.fs import DeltaStorageHandler
    from deltalake.transaction import AddAction, RemoveAction
except ImportError as e:
    raise ImportError("sverify.io.delta needs delta: pip install 'sverify[delta]'") from e

from sverify import _quarantine
from sverify._duration import Duration, duration
from sverify._meta import fresh
from sverify._quarantine import Policy
from sverify._scan import Native, Scan, ScanSnapshot, local_path
from sverify._threads import in_threads
from sverify._to_schema import to_schema
from sverify._weighted import WEIGHT, arrow_of, expanded, rows_of
from sverify.contracts import Fact
from sverify.incremental import Snapshot, SourceBatch, Stored, first_line, fitted
from sverify.io._common import (
    COMMIT_KEY,
    FIELDS_KEY,
    ColumnStats,
    Contract,
    LastRecord,
    SinkWrite,
    _TableSource,
    filter_rows,
    public_uri,
    q,
)
from sverify.io._credentials import Access, CredentialUse, store_uses
from sverify.io._sink import (
    ROWS_CHANGED,
    SinkChange,
    _TableSink,
    breaks_constraints,
    file_leaves,
    row_checks,
    with_beside,
)
from sverify.io._storage import Options, Storage, resolve
from sverify.observation import Lenses

CONSTRAINT = "Delta constraint"
INSERT = ("insert", "update_postimage")
DELETE = ("delete", "update_preimage")
_CHANGE_TYPES = ("insert", "delete", "update_preimage", "update_postimage")
#: The commitInfo key of the sink's contract record, as Iceberg's table
#: property (K3).
METADATA_KEY = "sverify.contract"
#: The key of the records written before 1.0, which `_last_contract` reads too.
LEGACY_METADATA_KEY = "sverify"
# Delta keeps timestamp statistics in milliseconds, truncated.
TIMESTAMP_SLACK = timedelta(microseconds=999)

if TYPE_CHECKING:
    from sverify._plugins import Store


def _arrow_schema(dt: DeltaTable) -> pa.Schema:
    return pa.schema(dt.schema().to_arrow())


def _deletion_vectors(dt: DeltaTable) -> bool:
    return "deletionVectors" in (dt.protocol().reader_features or [])


def _mapping(dt: DeltaTable) -> str:
    """The table's `delta.columnMapping.mode`: `none`, `name` or `id`."""
    return dt.metadata().configuration.get("delta.columnMapping.mode", "none")


def _refuse_mapped(dt: DeltaTable, location: str) -> None:
    """Refuse to replace the rows of a column-mapped table. The new schema would lack the
    mapping's annotations (#5526), or, from deltalake 1.8.0, get a mapping that delta-rs
    chooses. Up to 1.7.0 delta-rs refused it, and sverify left the check to it."""
    if (mode := _mapping(dt)) != "none":
        raise DeltaError(
            f"{location}: the table is column-mapped (delta.columnMapping.mode = {mode!r}), and "
            "sverify can't replace the rows of such a table; nothing was written. Write to a new "
            "table, or drop this one if its rows can be computed again"
        )


def _physical(dt: DeltaTable) -> dict[str, str]:
    """Each column's name in the files and the log's statistics and partition
    values: the column mapping's physical name, or the column's own."""
    fields = json.loads(dt.schema().to_json())["fields"]
    if _mapping(dt) == "none":
        return {f["name"]: f["name"] for f in fields}
    return {f["name"]: f["metadata"]["delta.columnMapping.physicalName"] for f in fields}


def _columns(dt: DeltaTable) -> tuple[Any, ...]:
    """What the metadata says of the values a read gives: the columns, in order,
    with their types, the names of their values in the files, and which of them
    the paths give. A column dropped and added again under a column mapping keeps
    its name and type, and has none of its values (#5516, reviewer B)."""
    schema = _arrow_schema(dt)
    return schema.names, schema.types, _physical(dt), dt.metadata().partition_columns


def _read(dt: DeltaTable) -> pa.Table:
    if _deletion_vectors(dt) or _mapping(dt) != "none":
        # delta-rs's Arrow reader refuses deletion vectors, and reads a column
        # mapping's columns as NULL; its DataFusion reader gets both right.
        reader = QueryBuilder().register("t", dt).execute("SELECT * FROM t")
        return to_schema(pa.table(reader.read_all()), _arrow_schema(dt))
    return to_schema(dt.to_pyarrow_table(), _arrow_schema(dt))


def _add_actions(dt: DeltaTable) -> pa.Table:
    """The table's files as `get_add_actions(flatten=True)` lists them, with a
    column `min.<name>` and so on, but not their deletion vectors: deltalake
    1.7.0 can't flatten those where a file with one comes before one without
    (docs/upstream/bugs/DL-7.json)."""
    actions = pa.table(dt.get_add_actions())
    if "deletion_vector" in actions.column_names:
        actions = actions.drop_columns(["deletion_vector"])
    while any(pa.types.is_struct(t) for t in actions.schema.types):
        actions = actions.flatten()
    return actions


def _stored_constraints(dt: DeltaTable) -> dict[str, str]:
    """The table's CHECK constraints as stored, by name."""
    prefix = "delta.constraints."
    config = dt.metadata().configuration
    return {k.removeprefix(prefix): v for k, v in sorted(config.items()) if k.startswith(prefix)}


def _added_constraints(dt: DeltaTable, have: Mapping[str, str], epoch: int | None) -> set[str]:
    """Which of the constraints `have` a `DeltaSink` added: those the table's
    last contract records, by name and condition (#5769). A log that was cleaned
    up may have lost the record, or have only an `_outdated` one left (`epoch`):
    then the names it gives, `sverify_1` and so on, decide."""
    last = _last_commit(dt)
    c = last.record
    if c is not None and not _outdated(last, epoch):
        return {k for k, v in have.items() if _same_sql(c.checks.get(k), v, c.not_null)}
    if c is None and last.walked and last.walked[-1]["version"] == 0:
        return set()  # the whole log, and no sink wrote the table
    return {k for k in have if re.fullmatch(r"sverify_\d+", k)}


def constraint_facts(dt: DeltaTable) -> list[Fact]:
    return [Fact(sql, CONSTRAINT) for sql in _stored_constraints(dt).values()]


def file_stats(dt: DeltaTable) -> dict[str, dict[str, ColumnStats]]:
    """Per data file (by path), the statistics of each top-level column.

    With deletion vectors, a file's statistics describe all its physical
    rows, deleted ones included (`tightBounds: false`): bounds and NULL
    counts of a superset are still correct, but the row count is left out,
    as the protocol does not say that it counts the same rows as the NULL
    count."""
    actions = _add_actions(dt).to_pylist()
    physical = _physical(dt)
    exact = not _deletion_vectors(dt)
    return {
        a["path"]: {
            c: ColumnStats(
                a.get(f"min.{p}"),
                a.get(f"max.{p}"),
                a.get(f"null_count.{p}"),
                a.get("num_records") if exact else None,
            )
            for c, p in physical.items()
        }
        for a in actions
    }


CDF_KEY = "delta.enableChangeDataFeed"
# The actions of a commit that touch no row. A kind that isn't here may.
_FILES = {"add", "remove", "cdc"}
_ROWLESS = {"commitInfo", "metaData", "protocol", "txn", "domainMetadata"}


#: Why a maintenance's record names no state of the table (`_last_commit`).
_OUTDATED = "a compaction or a vacuum by sverify 0.12.1 or older left an outdated record (#5766)"


def _history(dt: DeltaTable, upto: int | None = None) -> Iterator[dict[str, Any]]:
    """The commits of the log up to version `upto` (default: the latest), from
    the latest back: the `commitInfo` of each, with its `version` and its
    `actions`. The latest alone is read first, which is the sink's own on a
    write after its own, then twice as many each time, up to 16 at once: an
    object store takes as long for each as for all. Read from the log's entries,
    as delta-rs's `history` leaves out a commit without a `commitInfo` and
    misnumbers the others (docs/upstream/bugs/DL-2.json)."""
    log = pafs.PyFileSystem(DeltaStorageHandler.from_table(dt._table))

    def read(version: int) -> list[dict[str, Any]] | None:
        try:
            with log.open_input_stream(f"_delta_log/{version:020d}.json") as f:
                return [json.loads(line) for line in f.read().splitlines() if line.strip()]
        except FileNotFoundError:
            return None  # the log was cleaned up to here

    version, n = dt.version() if upto is None else min(upto, dt.version()), 1
    while version >= 0:
        batch = range(version, max(version - n, -1), -1)
        for v, actions in zip(batch, in_threads(read, batch, 16), strict=True):
            if actions is None:
                return
            info = next((a["commitInfo"] for a in actions if "commitInfo" in a), {})
            yield {**info, "version": v, "actions": actions}
        version, n = version - n, min(2 * n, 16)


def _may_name(root: str, read: int, directory: str) -> bool:
    """Whether a commit after version `read` of the table at `root` names files of
    `directory`. A commit's call can raise though it landed, as with a Ctrl-C that
    arrives while delta-rs commits (#6026). True also where the log can't be read:
    files that no commit names do no harm, and a commit without its files does."""
    log, name = os.path.join(root, "_delta_log"), os.path.basename(directory)
    try:
        commits = [n for n in os.listdir(log) if re.fullmatch(r"\d{20}\.json", n)]
        later = [os.path.join(log, n) for n in commits if int(n[:20]) > read]
        return any(name.encode() in Path(c).read_bytes() for c in later)
    except OSError:
        return True


def _recorded(commit: Mapping[str, Any]) -> Contract | None:
    """The contract a commit records, under its key or the key of the
    records written before 1.0."""
    for key in (METADATA_KEY, LEGACY_METADATA_KEY):
        if isinstance(commit.get(key), str):
            return Contract.from_json(commit[key])
    return None


def _transaction(commit: Mapping[str, Any]) -> Transaction | None:
    """The transaction `(app_id, epoch)` of a commit that wrote a sink's rows, or
    None."""
    txn = next((a["txn"] for a in commit["actions"] if "txn" in a), None)
    return None if txn is None else Transaction(txn["appId"], txn["version"])


def _last_commit(dt: DeltaTable, upto: int | None = None) -> LastRecord[dict[str, Any], Contract]:
    """The last commit up to version `upto` (default: every commit) that recorded
    a contract with its transaction, as every write of a sink does. A compaction
    or a vacuum by 0.12.1 or older recorded the contract it had read before, also
    over what another job wrote since (#5766), and has no transaction. Only where
    the log has no other record is the newest of those taken (`_outdated`)."""
    walked: list[dict[str, Any]] = []
    found = None
    for commit in _history(dt, upto):
        walked.append(commit)
        if (record := _recorded(commit)) is None:
            continue
        found = found or LastRecord(record, list(walked), kept=True)
        if _transaction(commit) is not None:
            return LastRecord(record, walked, kept=True)
    return found or LastRecord(None, walked, kept=True)


def _outdated(last: LastRecord[dict[str, Any], Contract], epoch: int | None) -> bool:
    """Whether `last` is a maintenance's record from before the table's last
    write, whose transaction has `epoch` (None: not known)."""
    if last.record is None or epoch is None or _transaction(last.walked[-1]) is not None:
        return False
    return last.record.epoch != epoch


def _last_state(
    dt: DeltaTable, at: Callable[[int], DeltaTable], epoch: int | None = None
) -> tuple[Contract | None, str | None, dict[str, Any]]:
    """The contract the last sverify commit recorded, why the table may no longer
    hold the state it names (None: it does, since every later commit changes no
    rows), and that commit's metadata. `at` opens the table at a version, and `epoch` is
    its last transaction's, where the sink is known."""
    last = _last_commit(dt)
    if last.record is None:
        return None, None, {}
    if _outdated(last, epoch):
        return last.record, _OUTDATED, {}
    *later, own = last.walked
    return last.record, _changed_since(dt, own["version"], later, at), own


def _changed_since(
    dt: DeltaTable, own: int, later: Iterable[dict[str, Any]], at: Callable[[int], DeltaTable]
) -> str | None:
    """Why the commits `later` than sverify's, version `own`, may have changed
    rows; None if they didn't. A commit's actions say so, and not its
    operation's name, which is the writer's own (ruling 541, #5516). Delta's
    protocol: "The `dataChange` flag on either an `add` or a `remove` can be
    set to `false` to indicate that an action when combined with other actions
    in the same atomic version only rearranges existing data or adds new
    statistics." """
    later = list(later)
    for commit in later:
        for kind, _action in _may_change(commit):
            if kind in _FILES:
                return ROWS_CHANGED
            version = commit["version"]
            return f"another writer's commit v{version} may have changed rows ({kind!r})"
    try:
        same = _same_columns(dt, own, later, at)
    except (DeltaError, OSError) as e:
        return f"the table can't be read at v{own}, sverify's last commit ({first_line(e)})"
    return None if same else "another writer changed the table's columns"


def _may_change(commit: Mapping[str, Any]) -> Iterator[tuple[str, Any]]:
    """The actions of a commit, each with its kind, that may change rows (ruling 541)."""
    for kind, action in (item for a in commit["actions"] for item in a.items()):
        rearranges = kind in _FILES and action.get("dataChange") is False
        if not rearranges and kind not in _ROWLESS:
            yield kind, action


def _same_columns(
    dt: DeltaTable, since: int, later: Iterable[dict[str, Any]], at: Callable[[int], DeltaTable]
) -> bool:
    """Whether the commits `later` than version `since` left the columns as they were."""
    metadata = any("metaData" in a for commit in later for a in commit["actions"])
    return not metadata or _columns(dt) == _columns(at(since))


def _table_id(dt: DeltaTable) -> str:
    return str(dt.metadata().id)  # a UUID; the stubs say int


def _cdf_on(configuration: Mapping[str, str | None]) -> bool:
    return (configuration.get(CDF_KEY) or "false").lower() == "true"


def _is_catalog(uri: str) -> bool:
    """Whether `uri` names a table in Unity Catalog (`uc://catalog.schema.table`)."""
    return urlparse(uri).scheme.lower() == "uc"


#: A Windows path: a drive letter (`C:\\`, `C:/`) or a UNC share (`\\\\server`).
_WINDOWS_PATH = re.compile(r"^(?:[A-Za-z]:[\\/]|\\\\)")


def _basename(uri: str) -> str:
    """The default name of the table at `uri`: the last part of the path,
    with dots replaced by underscores, or the table's own name for
    `uc://catalog.schema.table`. Plans name a table by its dotted parts
    (catalog.schema.table), so a dot in the name would make DuckDB look for
    a table in another schema (#451). Userinfo and a query string are no
    part of it (`public_uri`). A Windows path (`C:\\lake\\orders`, a UNC
    `\\\\server\\share\\orders`) is split at either slash."""
    uri = public_uri(uri)
    path = PureWindowsPath(uri) if _WINDOWS_PATH.match(uri) else PurePosixPath(uri.rstrip("/"))
    base = path.name or uri
    if _is_catalog(uri):
        return base.rsplit(".", 1)[-1]
    return base.replace(".", "_")


#: The writer features under which sverify commits files of its own (`_takes_files`). delta-rs
#: refuses a feature that it doesn't implement, but one that a later release implements in its
#: own writer, such as row tracking, would say nothing of these files.
_NATIVE_WRITES = {
    "appendOnly",
    "catalogManaged",
    "changeDataFeed",
    "checkConstraints",
    "checkpointProtection",
    "deletionVectors",
    "domainMetadata",
    "generatedColumns",
    "inCommitTimestamp",
    "invariants",
    "timestampNtz",
    "v2Checkpoint",
    "vacuumProtocolCheck",
}


def _takes_files(dt: DeltaTable) -> bool:
    """Whether sverify may commit files that an engine wrote to the table `dt`. Else delta-rs
    writes them: the engine's have a mapped table's logical names and no field ids."""
    features = set(dt.protocol().writer_features or ()) - {"columnMapping"}
    return _mapping(dt) == "none" and features <= _NATIVE_WRITES


def _has_deleted(dt: DeltaTable) -> bool:
    """Whether a file of the table has a deletion vector. The log names a file by its path and
    its vector, and deltalake's `RemoveAction` only by the path: the file would stay (#6909)."""
    return _deletion_vectors(dt) and pa.table(dt.deletion_vectors()).num_rows > 0


# Reader features `_native` reads: deletion vectors itself, the others change no
# row.
_NATIVE_FEATURES = {"deletionVectors", "timestampNtz", "v2Checkpoint", "vacuumProtocolCheck"}


def _features(schema: pa.Schema) -> set[str]:
    """The table features that `schema` needs, such as `timestampNtz` for a
    timestamp without a time zone, nested ones too: Delta says so itself, of an
    empty table in a folder of its own. Raises delta-rs's error for a schema
    that Delta can't hold (#5503)."""
    with tempfile.TemporaryDirectory() as folder:
        protocol = DeltaTable.create(folder, schema).protocol()
    return {*(protocol.reader_features or ()), *(protocol.writer_features or ())}


def _in_micros(t: pa.DataType) -> pa.DataType:
    """`t` with its timestamps in nanoseconds in microseconds, nested ones too."""
    if pa.types.is_timestamp(t) and t.unit == "ns":
        return pa.timestamp("us", t.tz)
    if pa.types.is_list(t):
        return pa.list_(_in_micros(t.value_type))
    if pa.types.is_large_list(t):  # as Polars gives one
        return pa.large_list(_in_micros(t.value_type))
    if pa.types.is_fixed_size_list(t):
        return pa.list_(_in_micros(t.value_type), t.list_size)
    if pa.types.is_struct(t):
        return pa.struct([f.with_type(_in_micros(f.type)) for f in t])
    if pa.types.is_map(t):
        return pa.map_(_in_micros(t.key_type), _in_micros(t.item_type))
    return t


def _micros(change: SinkChange, location: str) -> pa.Schema:
    """The change's schema with microseconds for nanoseconds: readers of Delta,
    sverify's own included, don't read those. Raises `ValueError` where a row to
    write has finer digits, which the writers would cut without an error (#5512)."""
    schema = pa.schema([f.with_type(_in_micros(f.type)) for f in change.schema])
    fine = [n for n in schema.names if schema.field(n).type != change.schema.field(n).type]
    if fine:
        rows = arrow_of(change._view.state) if change.replace else change.change
        for n in fine:
            try:
                to_schema(rows.select([n]), pa.schema([schema.field(n)]))
            except pa.ArrowInvalid as e:
                raise ValueError(
                    f"{location}: column {n!r} has timestamps finer than a microsecond, and a "
                    f"Delta table holds microseconds ({first_line(e)}). Nothing was written. Cast "
                    "the column to microseconds before sverify reads it: a query can't"
                ) from e
    return schema


def _file_uris(root: str, paths: Iterable[str]) -> dict[str, str] | None:
    """Each add action's path, to the file's local path, or to its URI in an
    object store (`root` is the table's URI there); None if one is somewhere
    else: outside the table's directory, for a local table, or outside its
    bucket, for a remote one. A log can name any path, and a reader would
    read another table's or the machine's own files (#3706).

    The log and the table's URI are percent-encoded. A file is named as it is
    stored, so an object's URI holds its key, with any `%`, `?` or `#` (#6300)."""
    out: dict[str, str] = {}
    local_root = local_path(root)
    under = None if local_root is None else os.path.join(os.path.abspath(local_root), "")
    store = urlparse(root)
    for p in paths:
        if under is None:
            at = urlparse(p)
            key = unquote(at.path if at.scheme else f"{store.path.rstrip('/')}/{p}")
            if (at.scheme and at[:2] != store[:2]) or ".." in key.split("/"):
                return None
            uri = f"{store.scheme}://{store.netloc}{key}"
        else:
            uri = local_path(p) if urlparse(p).scheme else os.path.join(under, unquote(p))
            if uri is None or not os.path.abspath(uri).startswith(under):
                return None
        out[p] = uri
    return out


def _storage(options: Options) -> Storage:
    return options if isinstance(options, Storage) else Storage(options)


def _constant_type(t: pa.DataType) -> bool:
    """Whether the log's partition value of a column of type `t` is the value
    the rows have (Delta partitions by these types)."""
    return (
        pa.types.is_integer(t)
        or pa.types.is_string(t)
        or pa.types.is_boolean(t)
        or pa.types.is_date32(t)
    )


def _partitions(
    dt: DeltaTable, schema: pa.Schema, physical: dict[str, str], paths: dict[str, str]
) -> pa.Table:
    """The partition columns' value in each kept file (`Scan.partitions`), from
    the add actions: a first column of local paths, `file` where no column of
    the table has that name, and one per partition column."""
    actions = _add_actions(dt)
    actions = actions.filter(
        pa.array([p in paths for p in actions["path"].to_pylist()], pa.bool_())
    )
    file = fresh("file", schema.names)
    cols = {file: pa.array([paths[p] for p in actions["path"].to_pylist()], pa.string())}
    for c in dt.metadata().partition_columns:
        # delta-rs names the column by its logical name, the log's keys are physical.
        key = (
            f"partition.{c}"
            if f"partition.{c}" in actions.column_names
            else f"partition.{physical[c]}"
        )
        cols[c] = actions[key].cast(schema.field(c).type)
    return pa.table(cols)


def _deleted(dt: DeltaTable, paths: dict[str, str]) -> pa.Table | None:
    """The rows the deletion vectors delete from the files `paths` (from
    each add action's path to the file's local path): the file and the
    row's position in it."""
    if not _deletion_vectors(dt):
        return None
    dvs = pa.table(dt.deletion_vectors())
    # A file by its whole path: an add action's path is relative to the table's
    # root unless it is a URI. A suffix would match another file whose path ends
    # alike, `a/x.parquet` and `x.parquet` (#4354, T2).
    root = unquote(urlparse(dt.table_uri).path).rstrip("/")

    def whole(p: str) -> str:
        if urlparse(p).scheme:
            return unquote(urlparse(p).path)
        return f"{root}/{unquote(p).lstrip('/')}"

    by_path = {whole(p): local for p, local in paths.items()}
    files, positions = [], []
    for uri, sel in zip(dvs.column("filepath"), dvs.column("selection_vector"), strict=True):
        path = unquote(urlparse(uri.as_py()).path)
        local = by_path.get(path)
        if local is None:
            if not path.startswith(root + "/"):
                # Skipping it would bring its deleted rows back.
                raise ValueError(
                    f"the deletion vector of {uri.as_py()!r} names a file outside the "
                    f"table's root {dt.table_uri!r}: its rows can't be matched to a file"
                )
            continue  # a file the scan does not read
        # A row beyond the selection vector's end is kept.
        gone = pc.call_function("indices_nonzero", [pc.call_function("invert", [sel.values])])
        files.append(pa.repeat(pa.scalar(local), len(gone)))
        positions.append(gone.cast(pa.int64()))
    if not files:
        return pa.table({"file": pa.array([], pa.string()), "pos": pa.array([], pa.int64())})
    return pa.table({"file": pa.concat_arrays(files), "pos": pa.concat_arrays(positions)})


class _Pin:
    """A slot for the table `DeltaSource.latest` opened, shared by the
    source and its shallow copies; a pickled or deep-copied source starts
    with an empty one."""

    def __init__(self) -> None:
        self.at: tuple[int, DeltaTable] | None = None

    def __reduce__(self) -> tuple[Any, ...]:
        return (_Pin, ())


class DeltaSource(_TableSource):
    """A Delta table read by version, as the input of transforms.

    With `where` (a SQL condition on the columns), the source is the rows on
    which it is TRUE: snapshots read only the files whose statistics do not
    rule it out, and changes are filtered. `name` is the table's name in the
    plans that read it (default: the last part of `uri`).

    A `uri` of the form `uc://catalog.schema.table` reads the table through
    Unity Catalog, which delta-rs asks for the table's location and
    temporary keys. Its options in `storage_options` are lowercase
    (`unity_workspace_url`, `unity_access_token`, `unity_allow_http_url`):
    delta-rs refuses the uppercase spellings with "Failed to get a
    credential from UnityCatalog client configuration". The keys the
    catalog vends have no endpoint, so a MinIO or other S3-compatible
    endpoint goes in the same options (`aws_endpoint_url`, `aws_region`,
    `aws_allow_http`).

    A refresh reads the Change Data Feed (`delta.enableChangeDataFeed`)
    between the version a node's state was computed from and the latest;
    where the feed is off or its files are gone, the new snapshot is diffed
    instead. Its metadata gives facts about every row, which can establish
    a transform's preconditions without reading the data: NOT NULL columns,
    CHECK constraints and file statistics.

    Args:
        uri: The table's location: a path, or a URI such as `s3://...` or
            `uc://catalog.schema.table`.
        storage_options: Options for delta-rs's object store (credentials,
            region): a `Storage` shared with other tables, a mapping, or a
            function returning one, called whenever the table is opened.
            Default: None, delta-rs's default chain (environment, profiles,
            roles).
        where: A SQL condition on the columns, which it names without the
            table: `s.id` is a field of the column `s`. The source is the rows on
            which it is TRUE; files are skipped only where Lean proves from
            their statistics that it is TRUE on none of their rows. Default:
            None, every row.
        name: The table's name in the plans that read it. Default: the last
            part of `uri`, with dots replaced by underscores (`a.b` →
            `a_b`), or the table's name for `uc://catalog.schema.table`.
        on_violation: What a refresh does with a batch that breaks a
            precondition on this source, for transforms that set no
            `on_violation` of their own: `"error"`, `"quarantine"` or
            `"hold"` (see `sverify.transform`). Default: None,
            `"error"`.
        schema: The table's schema. With it, building a node and `sverify
            check` prove the transform without opening the table (no
            credentials, no network); every refresh reads the table's schema
            and raises `SchemaError` if it is not this one. Default: the
            table's.

    Attributes:
        uri: The table's location.
        name: The table's name in the plans that read it.
        where: The SQL condition, or None.
        on_violation: What a refresh does with a batch that breaks a
            precondition, for transforms that set none: `"error"`,
            `"quarantine"`, `"hold"`, or None (`"error"`).

    Examples:
        A node over a Delta table, updated from its Change Data Feed:

        ```python
        import tempfile
        from pathlib import Path

        import pyarrow as pa
        import sverify as sv
        from deltalake import write_deltalake
        from sverify.io import DeltaSource

        lake = Path(tempfile.mkdtemp())
        write_deltalake(lake / "orders", pa.table({"id": [1, 2], "amount": [30, 5]}),
                        configuration={"delta.enableChangeDataFeed": "true"})


        @sv.transform()
        def big_orders(orders):
            return orders.filter(orders.amount > 10)


        big = big_orders(DeltaSource(str(lake / "orders")))
        big.refresh()
        write_deltalake(lake / "orders", pa.table({"id": [3], "amount": [50]}), mode="append")
        print(big.refresh())
        # big_orders:
        #   orders@v0→v1: 1 insert(s), 0 delete(s); Δ trusted as coming from Delta CDF v0→v1;
        #     orders read as its v1 files; deletes valid by the change log of orders, v0→v1
        #   view big_orders: orders@v1
        ```
    """

    _hi_slack = TIMESTAMP_SLACK

    def __init__(
        self,
        uri: str,
        *,
        storage_options: Options = None,
        where: str | None = None,
        name: str | None = None,
        on_violation: Policy | None = None,
        schema: pa.Schema | None = None,
    ):
        self.uri, self.storage_options = str(uri), storage_options
        self.on_violation = _quarantine.check_policy(on_violation)
        super().__init__(name or _basename(self.uri), where, schema)
        self._pinned = _Pin()
        """The table `latest` opened, at its version: a refresh reads that
        version's changes and files from it, where opening the table again
        would read the log again (and resolve the credentials again). One
        slot, shared with the restricted copies a node's stage reads
        through (`_restricted`)."""

    def _at(self, version: int | None) -> DeltaTable:
        """The table at `version` (the latest for None), the one `latest`
        opened when it is that version. A version's snapshot never changes;
        a table created again under the same URI is told apart by its id
        (`_other_table`) as before."""
        pinned = self._pinned.at
        if version is not None and pinned is not None and pinned[0] == version:
            return pinned[1]
        return self.table(version)

    def _partitioned_by(self, version: int | None = None) -> list[str]:
        """The table's partition columns, as its metadata names them at `version`, or now;
        none before the table is there."""
        if version is not None:
            return self._at(version).metadata().partition_columns
        pinned = self._pinned.at
        try:
            dt = self.table() if pinned is None else pinned[1]
        except TableNotFoundError:
            return []
        return dt.metadata().partition_columns

    def _id_at(self, version: int | None) -> str:
        return _table_id(self.table(version))

    def _read_at(self, dt: DeltaTable) -> DeltaTable:
        """Remember the id of the table at `dt`'s version (`metaData.id`), and
        check its schema is the declared one."""
        self._verify_schema(_arrow_schema(dt))
        self._seen(dt.version(), _table_id(dt))
        return dt

    def _facts(
        self, dt: DeltaTable, files: dict[str, dict[str, ColumnStats]], source: str
    ) -> list[Fact]:
        return self._facts_of(constraint_facts(dt), list(files.values()), _arrow_schema(dt), source)

    def _rows(self, dt: DeltaTable) -> tuple[pa.Table, dict[str, dict[str, ColumnStats]]]:
        """The source's rows at `dt`'s version, and the files they come from."""
        files = file_stats(dt)
        if self.where is None:
            return _read(dt), files
        keep = self._keep(files, _arrow_schema(dt))
        if _deletion_vectors(dt) or _mapping(dt) != "none":
            table = _read(dt)  # delta-rs reads deletion vectors and column mapping only whole
        else:
            dataset = dt.to_pyarrow_dataset()
            frags = [f for f in dataset.get_fragments() if any(f.path.endswith(p) for p in keep)]
            table = ds.FileSystemDataset(
                frags, dataset.schema, dataset.format, dataset.filesystem
            ).to_table()
        rows = filter_rows(to_schema(table, _arrow_schema(dt)), self.where)
        return rows, {p: s for p, s in files.items() if p in keep}

    def _native(self, version: int | None = None) -> ScanSnapshot | None:
        """The snapshot at `version` as the Parquet files DuckDB reads
        itself (#173): the files `where` does not rule out, with their
        deletion vectors, and the same facts as `snapshot`. None where
        reading the files may not give delta-rs's rows: other reader
        features, partition columns of types the log's values do not give
        exactly, and column mapping over nested columns. Whether an engine
        reaches the files in object storage is its store's question
        (`Store.reads`)."""
        root = local_path(self.uri)
        remote = root is None
        dt = self._read_at(self._at(version))
        meta = dt.metadata()
        features = set(dt.protocol().reader_features or [])
        if features - _NATIVE_FEATURES or (remote and "deletionVectors" in features):
            return None
        schema = _arrow_schema(dt)
        mode = _mapping(dt)
        if mode != "none" and any(pa.types.is_nested(f.type) for f in schema):
            return None  # nested fields have physical names of their own
        if any(not _constant_type(schema.field(c).type) for c in meta.partition_columns):
            return None
        files = file_stats(dt)
        keep = self._keep(files, schema)
        paths = _file_uris(root or self.uri, keep)
        if paths is None:
            return None
        physical = _physical(dt)
        fields = json.loads(dt.schema().to_json())["fields"]
        v = dt.version()
        scan = Scan(
            tuple(sorted(paths.values())),
            schema,
            _deleted(dt, paths),
            self.where,
            f"{self.name}@v{v}",
            field_ids=(
                tuple(f["metadata"]["delta.columnMapping.id"] for f in fields)
                if mode == "id"
                else None
            ),
            physical=tuple(physical.values()) if mode == "name" else None,
            partitions=_partitions(dt, schema, physical, paths) if meta.partition_columns else None,
            storage=_storage(self.storage_options) if remote else None,
        )
        kept = {p: s for p, s in files.items() if p in keep}
        return ScanSnapshot(v, scan, self._facts(dt, kept, f"file stats @v{v}"))

    def table(self, version: int | None = None) -> DeltaTable:
        """The table as delta-rs opens it.

        Args:
            version: The version to load. Default: the latest.

        Returns:
            A `deltalake.DeltaTable`.
        """
        dt = DeltaTable(self.uri, storage_options=resolve(self.storage_options))
        if version is not None:
            dt.load_as_version(version)
        return dt

    def schema(self) -> pa.Schema:
        """The table's schema at its latest version, as Arrow; the declared
        one (`schema=`) without opening the table."""
        if self._declared is not None:
            return self._declared
        return _arrow_schema(self.table())

    def latest(self) -> int:
        """The table's latest version."""
        dt = self.table()
        self._pinned.at = (dt.version(), dt)
        return dt.version()

    def snapshot(self, version: int | None = None) -> Snapshot:
        """The table's rows at a version, with what its metadata says about
        every row (schema nullability, CHECK constraints, file statistics).

        Args:
            version: The version to read. Default: the latest.

        Returns:
            The version, the rows (those passing `where`, if given) and the
            facts.
        """
        dt = self._read_at(self.table(version))
        v = dt.version()
        rows, files = self._rows(dt)
        return Snapshot(version=v, table=rows, facts=self._facts(dt, files, f"file stats @v{v}"))

    def contract(self, version: int | None = None) -> Contract | None:
        """The contract the last sverify commit up to `version` recorded.

        Args:
            version: The latest version to look at. Default: the latest.

        Returns:
            The contract a `DeltaSink` stored in the commit metadata, or None
            if no commit has one.
        """
        return _last_commit(self.table(), version).record

    def _credential_uses(self, access: Access) -> list[CredentialUse]:
        return store_uses(self, self.storage_options, access)

    def stored(self) -> Stored | None:
        """The node state the table holds, if a `DeltaSink` stored it: the
        last commit is the sink's, or the commits after the sink's last one
        change no rows (`OPTIMIZE`, `VACUUM`, a property, a constraint, a
        table feature, a comment or a description, by another writer or
        `DeltaSink.maintain`). A restarted
        job's first refresh resumes the sink's node from it, when it was
        stored by the same plan from the same sources.

        Returns:
            The stored state, or None if another writer changed rows after
            the sink's last commit.
        """
        return self._stored(self.table())

    def _stored(self, dt: DeltaTable, epoch: int | None = None) -> Stored | None:
        """`stored`, of the table `dt`. With the `epoch` of its last transaction,
        a record from before it is none."""
        c, changed, own = _last_state(dt, self.table, epoch)
        if c is None or changed is not None:
            return None
        where_key = public_uri(self.uri)
        where = f"{where_key}@v{dt.version()}"
        return with_beside(Stored.of(where, where_key, c, _read(dt)), own)

    def _recorded_rows(self) -> tuple[int, pa.Table] | None:
        last = _last_commit(self.table())
        if last.record is None:
            return None
        version = last.walked[-1]["version"]
        return version, self.snapshot(version).table

    def _last_change(self) -> str:
        dt = self.table()
        *later, own = _last_commit(dt).walked
        at = own["version"]
        changes = (c for c in later if _changed_since(dt, at, [c], self.table))
        c = next(changes, later[0] if later else own)
        if "operation" not in c or "timestamp" not in c:  # both are the writer's to give
            return f"v{c['version']}"
        when = datetime.fromtimestamp(c["timestamp"] / 1000, UTC)
        return f"v{c['version']}, {c['operation']}, {when:%Y-%m-%d %H:%M:%S} UTC"

    def _added_from(
        self, since: int, until: int, table_id: str | None, columns: Sequence[str]
    ) -> dict[str, Any] | None:
        """Where the commits after version `since` up to `until` only added rows, none
        of them NULL in `columns`: a lower bound of each column over those rows, by the
        log and its statistics alone, as the files may be gone (ruling 637). Without a
        column if no row was added. None where the log can't show that, or where the
        table at `until` isn't the one of `table_id`."""
        lowest: dict[str, Any] = {}
        try:
            dt = self._at(until)
            if _table_id(dt) != table_id:
                return None
            later = list(takewhile(lambda c: c["version"] > since, _history(dt, until)))
            if len(later) != until - since or not _same_columns(dt, since, later, self._at):
                return None
            for commit in later:
                changing = list(_may_change(commit))
                if any(kind != "add" for kind, _action in changing):
                    return None
                files = file_stats(self._at(commit["version"])) if changing else {}
                for _kind, action in changing:
                    stats = files.get(action["path"], {})
                    for c in columns:
                        s = stats.get(c)
                        if s is None or s.lo is None or s.nulls != 0:
                            return None
                        lowest[c] = min(lowest.get(c, s.lo), s.lo)
        except (DeltaError, OSError, ValueError):
            return None
        return lowest

    def _read_cdf(
        self, dt: DeltaTable, since: int, end: int, files: Mapping[str, int | None]
    ) -> pa.Table:
        """The feed of the commits after `since` up to `end`. Raise unless each
        wrote all its changes to it. delta-rs reads appends of a table without CDF
        as inserts, and a delete as whole-file changes (DL-4). `files` has the number
        of rows of each file at `since`, None if unknown."""
        commits = list(takewhile(lambda c: c["version"] > since, _history(dt, end)))
        ops = {c["version"]: c.get("operation") for c in commits}
        versions = range(since + 1, end + 1)
        if any(ops.get(v) is None for v in versions):
            raise ValueError(f"the log lacks commits between v{since} and v{end}")
        # Only a commit that sets the table's metadata can change the setting.
        later = [a["metaData"] for c in commits for a in c["actions"] if "metaData" in a]
        first = self.table(since + 1) if later else dt
        settings = [first.metadata().configuration, *(m.get("configuration") or {} for m in later)]
        if not all(map(_cdf_on, settings)):
            raise ValueError(f"{CDF_KEY} is not set for every commit")
        _refuse_writer(commits)
        cdf = pa.table(dt.load_cdf(starting_version=since + 1, ending_version=end).read_all())
        _refuse_incomplete(cdf, commits, files)
        return cdf

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        """The change from version `since` to `until`, as a refresh reads it.

        Args:
            since: The version the node's state was computed from.
            until: The version to read up to. Default: the latest.

        Returns:
            The net change from the Change Data Feed, with facts from the
            statistics of the files added since; or, where the feed is
            unavailable for some commit, the snapshot at `until` and the
            reason.
        """
        dt = self._at(until)
        end = dt.version()
        now = _table_id(dt)
        was = self._other_table(since, now)
        self._read_at(dt)
        files = file_stats(dt)
        snapshot_facts = self._facts(dt, files, f"file stats @v{end}")
        schema = _arrow_schema(dt)
        if was is not None or end < since:
            # Dropped and created again: v`since` was another table's (#516).
            why = f"table id {was} → {now}" if was is not None else f"now at v{end}"
            return self._full(
                since,
                end,
                self._rows(dt)[0],
                f"{self.uri} was created again since v{since} ({why})",
                snapshot_facts,
                schema,
            )
        if end == since:
            return SourceBatch.unchanged(since, snapshot_facts, schema)
        try:
            old: DeltaTable | None = self.table(since)
        except Exception:
            old = None  # its log is gone: no statistics for the batch
        before = {} if old is None or _has_deleted(old) else file_stats(old)
        records = {path: next(iter(s.values())).rows for path, s in before.items()}
        try:
            cdf = self._read_cdf(dt, since, end, records)
        except Exception as e:
            return self._full(
                since,
                end,
                self._rows(dt)[0],
                f"Delta CDF v{since}→v{end} unavailable: {first_line(e)}",
                snapshot_facts,
                schema,
            )
        if self.where is not None:
            cdf = filter_rows(cdf, self.where)
        kind = cdf.column("_change_type").cast(pa.string())
        rows = to_schema(cdf.select(schema.names), schema)
        # The net inserts are rows at `end` written after `since`, so they
        # lie in the files `end` has and `since` had not; or in one whose deletion
        # vector was removed, as a `RESTORE` does, and then any file may be it.
        if old is not None:
            new_files = {p: s for p, s in files.items() if p not in before}
            facts = self._facts(dt, new_files, f"file stats @v{end} (new files)")
        else:
            facts = self._facts(dt, {}, "")
        return SourceBatch.from_changes(
            since,
            end,
            inserts=rows.filter(_is_in(kind, INSERT)),
            deletes=rows.filter(_is_in(kind, DELETE)),
            assumes=f"Δ trusted as coming from Delta CDF v{since}→v{end}",
            facts=facts,
            snapshot_facts=snapshot_facts,
            schema=schema,
        )


#: The oldest deltalake whose change files are trusted, by the operation as its log entry
#: names it (ruling 694). Each row stands on random commits run on this version, 1.6.6, 1.7.0
#: and 1.8.0. An UPDATE by an older one leaves rows out, or gives others than the table (DL-9).
#: Another writer comes in once tables it wrote have been run (#7103).
_TRUSTED_FEED = {
    "UPDATE": (1, 8, 0),
    "MERGE": (1, 5, 0),
    "DELETE": (1, 5, 0),
    "WRITE": (1, 5, 0),  # an overwrite with a predicate
}

#: How delta-rs's log entries name the number of rows that an UPDATE and a MERGE updated.
_UPDATED = ("num_updated_rows", "num_target_rows_updated")


def _refuse_writer(commits: Iterable[Mapping[str, Any]]) -> None:
    """Raise where a commit's change file isn't by a writer, operation and version of
    `_TRUSTED_FEED`: no number in the log shows a feed with other values than the table.

    A commit without a change file has no such fault: its feed is read from the whole files
    that it added and removed. `engineInfo` is delta-rs's own text, which a caller can't
    set, unlike `clientVersion`."""
    for c in commits:
        if not any("cdc" in a for a in c["actions"]):
            continue
        writer, operation = c.get("engineInfo"), c.get("operation")
        by = re.fullmatch(r"delta-rs:py-(\d+)\.(\d+)\.(\d+)", str(writer), re.ASCII)
        oldest = _TRUSTED_FEED.get(str(operation))
        if by is None or oldest is None or tuple(map(int, by.groups())) < oldest:
            raise ValueError(
                f"v{c['version']} is {operation} by {writer}, "
                "whose change feed isn't trusted (DL-9)"
            )


def _records(add: Mapping[str, Any]) -> int | None:
    """How many rows the file of an `add` action holds, by its statistics."""
    n = json.loads(add.get("stats") or "{}").get("numRecords")
    return None if n is None else n - (add.get("deletionVector") or {}).get("cardinality", 0)


def _refuse_incomplete(
    cdf: pa.Table, commits: Iterable[Mapping[str, Any]], files: Mapping[str, int | None]
) -> None:
    """Raise where the feed `cdf` and the log give different numbers of rows for one of
    `commits`: a second guard, for a fault in a trusted writer that nobody has seen yet
    (ruling 694). `files` has the number of rows of each file before them, None if unknown.

    The feed has the old and the new one of each updated row, and the log counts those. What
    is missing can add up to none, so the net number of rows alone doesn't show it."""
    by = ["_commit_version", "_change_type"]
    counted = cdf.select(by).group_by(by).aggregate([([], "count_all")]).to_pylist()
    rows = {(r["_commit_version"], r["_change_type"]): r["count_all"] for r in counted}
    held = dict(files)
    for c in sorted(commits, key=lambda c: c["version"]):
        v = c["version"]
        # A file whose deletion vector changed is removed and added under one path.
        gone = [held.pop(a["remove"]["path"], None) for a in c["actions"] if "remove" in a]
        new = {a["add"]["path"]: _records(a["add"]) for a in c["actions"] if "add" in a}
        held.update(new)
        if not any("cdc" in a for a in c["actions"]):
            continue
        ins, dele, pre, post = (rows.get((v, k), 0) for k in _CHANGE_TYPES)
        metrics = c.get("operationMetrics") or {}
        updated = next((int(metrics[k]) for k in _UPDATED if k in metrics), None)
        if not (updated or 0) == pre == post:
            raise ValueError(
                f"v{v} updated {updated} row(s) by the log, and its feed has {pre} old "
                f"and {post} new ones"
            )
        if None not in [*gone, *new.values()]:
            net = sum(n for n in new.values() if n) - sum(n for n in gone if n)
            if ins + post - dele - pre != net:
                raise ValueError(
                    f"v{v} changed the number of rows by {net}, and its feed by "
                    f"{ins + post - dele - pre}"
                )


def _refuse_misread(
    location: str, schema: pa.Schema, checks: dict[str, str], not_null: Sequence[str]
) -> None:
    """Refuse CHECK constraints delta-rs would store as another condition
    (DL-6: it drops a decimal literal's scale, so `price >= 1.50` on a
    decimal(12, 2) column is stored as `price >= 150`. DL-8: it drops the
    parentheses of `q = (p IS NOT DISTINCT FROM r)`). They are added to an
    empty table of `schema` first, in a scratch directory, and read back, so
    nothing is written to the sink."""
    if not checks:
        return
    import shutil
    import tempfile

    scratch = tempfile.mkdtemp(prefix="sverify-constraints-")
    try:
        dt = DeltaTable.create(scratch, schema)
        dt.alter.add_constraint(checks)
        stored = _stored_constraints(DeltaTable(scratch))
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    wrong = {k: v for k, v in checks.items() if not _same_sql(stored.get(k), v, not_null)}
    if wrong:
        from sverify._unsupported import UnsupportedError

        said = "; ".join(f"{v} as {stored.get(k)}" for k, v in wrong.items())
        raise UnsupportedError(
            f"{location}: delta-rs would store the CHECK constraint {said}, another "
            "condition (DL-6 for a decimal literal, DL-8 for lost parentheses, "
            "docs/upstream/bugs/); nothing was written. Compare "
            "the column with a literal of another type, such as a double, or drop the "
            "condition from the view's `ensures`",
            construct="CHECK constraint",
        )


def _add_action(
    name: str, path: str, schema: pa.Schema, bounded: Callable[[pa.DataType], bool]
) -> AddAction:
    """The add action of a file written at `path` (`name` in the table's
    directory), with its statistics from its footer (`footer_stats`)."""
    return AddAction(
        name,
        os.path.getsize(path),
        {},
        int(time.time() * 1000),
        True,
        footer_stats(path, schema, bounded),
    )


def _bound(v: Any, t: pa.DataType) -> Any:
    """A footer's bound in Delta's JSON statistics as delta-rs writes them,
    or None for none: NaN and infinities, which JSON cannot hold, and
    decimals, which a JSON number would round."""
    if isinstance(v, Decimal):
        return None
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, datetime):
        if pa.types.is_timestamp(t) and t.tz is not None:  # type: ignore[attr-defined]
            utc = v.astimezone(UTC) if v.tzinfo else v.replace(tzinfo=UTC)
            return utc.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        return v.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
    if isinstance(v, date):
        return v.isoformat()
    return v


def footer_stats(
    path: str,
    schema: pa.Schema,
    bounded: Callable[[pa.DataType], bool],
    meta: pq.FileMetaData | None = None,
) -> str:
    """A Delta add action's statistics for the Parquet file `path`, from
    its footer alone (`meta`, where the caller has read it): the row count,
    each top-level column's NULL count where every row group has one, and
    its bounds where every row group has them and `bounded` takes its type
    (the engine's writer fact says its footer bounds bound the values,
    ruling 449). The driver reads no data page."""
    if meta is None:
        meta = pq.ParquetFile(path).metadata
    leaves = file_leaves(meta)
    stats: dict[str, Any] = {"numRecords": meta.num_rows, "minValues": {}, "maxValues": {}}
    nulls: dict[str, int] = {}
    for f in schema:
        if f.name not in leaves or pa.types.is_nested(f.type):
            continue
        j = leaves[f.name].start
        groups = [meta.row_group(g).column(j).statistics for g in range(meta.num_row_groups)]
        if all(g is not None and g.has_null_count for g in groups):
            nulls[f.name] = sum(g.null_count for g in groups)  # type: ignore[union-attr]
        if not bounded(f.type):
            continue
        ranged = [g for g in groups if g is not None and g.num_values]
        if not ranged or not all(g.has_min_max for g in ranged):
            continue
        lo = _bound(min(g.min for g in ranged), f.type)
        hi = _bound(max(g.max for g in ranged), f.type)
        if lo is not None and hi is not None:
            stats["minValues"][f.name], stats["maxValues"][f.name] = lo, hi
    stats["nullCount"] = nulls
    return json.dumps(stats)


def _is_in(column: pa.ChunkedArray, values: tuple[str, ...]) -> pa.ChunkedArray:
    return pc.call_function("is_in", [column], pc.SetLookupOptions(pa.array(values)))


def _same_sql(a: str | None, b: str, not_null: Sequence[str] = ()) -> bool:
    """The same condition, up to parentheses and the spelling of numbers:
    Delta stores a constraint as it reads it (`(x IS NULL) OR (x > 0)` as
    `x IS NULL OR x > 0`, `x >= 0.0` as `x >= 0`, `x BETWEEN 0 AND 10` as
    `x >= 0 AND x <= 10`, `hi >= lo` as `lo <= hi`, and on a NOT NULL column
    `x IS NULL OR x > 0` as `x > 0`)."""
    if a is None:
        return False

    def unwrap(n: sg.exp.Expression) -> sg.exp.Expression:
        return n.this if isinstance(n, sg.exp.Paren) else n

    def number(n: sg.exp.Expression) -> sg.exp.Expression:
        if (  # `'1.50'::decimal(12, 2)`, as Delta stores a decimal literal
            isinstance(n, sg.exp.Cast)
            and isinstance(n.this, sg.exp.Literal)
            and n.this.is_string
            and n.to.is_type("decimal")
        ):
            # Only a cast that keeps the value is the number: one to a float
            # type, or to a decimal too narrow for it, rounds (#4354, T23).
            try:
                v = Decimal(n.this.this)
                p, s = (int(e.sql()) for e in n.to.expressions)
                exact = v == v.quantize(Decimal(1).scaleb(-s)) and v.adjusted() < p - s
            except (ArithmeticError, ValueError):
                return n
            return sg.exp.Literal.number(str(v.normalize())) if exact else n
        if isinstance(n, sg.exp.Literal) and n.is_number:
            return sg.exp.Literal.number(str(Decimal(n.this).normalize()))
        return n

    def between(n: sg.exp.Expression) -> sg.exp.Expression:
        if isinstance(n, sg.exp.Between):
            x = n.this
            return sg.exp.And(
                this=sg.exp.GTE(this=x.copy(), expression=n.args["low"]),
                expression=sg.exp.LTE(this=x.copy(), expression=n.args["high"]),
            )
        return n

    def orient(n: sg.exp.Expression) -> sg.exp.Expression:
        if isinstance(n, sg.exp.GT):
            return sg.exp.LT(this=n.expression, expression=n.this)
        if isinstance(n, sg.exp.GTE):
            return sg.exp.LTE(this=n.expression, expression=n.this)
        if isinstance(n, (sg.exp.EQ, sg.exp.NEQ)) and n.this.sql() > n.expression.sql():
            return type(n)(this=n.expression, expression=n.this)
        return n

    def never_null(n: sg.exp.Expression) -> sg.exp.Expression:
        if isinstance(n, sg.exp.Or):
            for side, other in ((n.this, n.expression), (n.expression, n.this)):
                if (
                    isinstance(side, sg.exp.Is)
                    and isinstance(side.expression, sg.exp.Null)
                    and isinstance(side.this, sg.exp.Column)
                    and side.this.name in not_null
                ):
                    return other
        return n

    def tree(sql: str) -> sg.exp.Expression:
        n = sg.parse_one(sql, read="postgres").transform(unwrap).transform(between)
        n = n.transform(never_null).transform(unwrap)
        return n.transform(number).transform(orient)

    return a == b or tree(a) == tree(b)


OP = "__sverify_op"


_ONCE = CommitProperties(max_commit_retries=0)
"""The commit properties of a `DeltaSink` write's commits without a record:
delta-rs commits each only on the version the table was at, never on top of
another writer's commit. Each write runs on the table `contract()` read, which
moves only with the write's own commits, so the write lands only while no
other writer committed since that read (#3687)."""


class DeltaSink(_TableSink[DeltaTable]):
    """Stores a node in a Delta table, exactly once per state:
    `node.write(DeltaSink(uri))`, written by every `refresh`.

    Each commit records the transaction `(app_id, epoch)`, where the epoch is
    the sum of the node's source versions; a state whose epoch the table has
    already committed is skipped, unless another plan committed it, or it
    was computed from a source table that has since been dropped and created
    again (`Contract.table_ids`): then the table is overwritten, schema and
    constraints included. The first write creates the table with
    Change Data Feed enabled, NOT NULL columns and CHECK constraints for the
    node's proved guarantees; later writes MERGE the change (each changed row
    deleted and re-inserted with its new multiplicity) in one commit. A new
    sink on an existing table first overwrites it, unless it resumes from it.
    `name` is the table's name in the plans that read the stored node
    (default: the last part of `uri`); `app_id` defaults to
    `sverify:<name>`.

    A `uri` of the form `uc://catalog.schema.table` writes a table Unity
    Catalog has registered, with the options described in `DeltaSource`.
    The sink cannot create one: delta-rs writes files and registers no
    table, so register it in the catalog first, and write its first version
    at its storage location (`write_deltalake` with the catalog's READ_WRITE
    keys), or write to its storage location.

    The node `write` returns reads the table as a `DeltaSource`, through its
    Change Data Feed, and builds on the contract the stored node proved. A
    restarted job that builds the same nodes resumes from the table on its
    first refresh. The refresh's report includes what each write did
    (`SinkWrite`). It raises `ValueError` if the table has CHECK constraints
    the node does not guarantee, or holds this state's epoch from other
    contents of a `StaticSource`.

    Every write adds a commit and small files, which readers replay and
    open. `checkpoint_interval` and `log_retention` set the table's
    checkpoint interval and how long its log is kept; `compact_every`
    compacts the table (`maintain`) after every so many writes, and
    `vacuum_retention` then removes the files it replaced. A restarted
    job resumes past these commits, as it does past another writer's
    `OPTIMIZE` or `VACUUM`.

    Args:
        uri: The sink table's location: a path, or a URI such as `s3://...`
            or `uc://catalog.schema.table` for a registered table.
        app_id: The transaction's application id. Default:
            `"sverify:<name>"`.
        storage_options: Options for delta-rs's object store, as for
            `DeltaSource`. Default: None.
        name: The table's name in the plans that read the stored node.
            Default: the last part of `uri`, as for `DeltaSource`.
        checkpoint_interval: Commits between checkpoints
            (`delta.checkpointInterval`). Default: None, the table's
            setting (delta-rs: 100).
        log_retention: How long the log keeps a commit
            (`delta.logRetentionDuration`); older commits are deleted when a
            checkpoint is written. Keep it longer than the gap between two
            writes of the sink, since the contract is read from the log.
            Default: None, the table's setting (30 days).
        compact_every: Compact the table after every this many writes
            (`maintain`), also counted across restarts. Default: None, never.
        vacuum_retention: With `compact_every`, then remove the files that
            no version newer than this needs (`maintain(vacuum_retention=...)`).
            Nodes reading the stored node that fell further behind read the
            whole table. Default: None, no vacuum.
        reproducible: What a rerun of a state must reproduce
            (`sv.equivalent(...)`). Default: rows and list elements as
            multisets, one zero and one NaN (`zeros="canon"`), doubles within
            the plan's bound and other values exact
            (`sverify.observation.PLAN_BOUND`); `sv.equivalent()` asks for the
            same bits.

    Attributes:
        uri: The sink table's location.
        name: The table's name in the plans that read the stored node.
        compact_every: Writes between compactions, or None.
        vacuum_retention: The vacuum's retention after a compaction, or None.

    Examples:
        A node written to a Delta table and refreshed:

        ```python
        import tempfile
        from pathlib import Path

        import pyarrow as pa
        import sverify as sv
        from deltalake import write_deltalake
        from ibis import _
        from sverify.io import DeltaSink, DeltaSource

        lake = Path(tempfile.mkdtemp())
        write_deltalake(lake / "orders", pa.table({"id": [1, 2], "amount": [30, 5]}),
                        configuration={"delta.enableChangeDataFeed": "true"})


        @sv.transform(ensures=[_.amount > 10])
        def big_orders(orders):
            return orders.filter(orders.amount > 10)


        orders = DeltaSource(str(lake / "orders"))
        big = big_orders(orders).write(DeltaSink(str(lake / "big_orders")))
        big.refresh()  # creates the table, with a CHECK constraint for `amount > 10`

        write_deltalake(lake / "orders", pa.table({"id": [3], "amount": [50]}), mode="append")
        print(big.refresh())  # reads the Change Data Feed, writes one MERGE commit
        # big_orders:
        #   orders@v0→v1: 1 insert(s), 0 delete(s); Δ trusted as coming from Delta CDF v0→v1;
        #     orders read as its v1 files; deletes valid by the change log of orders, v0→v1
        #   view big_orders: orders@v1
        #   wrote big_orders from orders@v1: merge v3, 1 row(s) written, 0 deleted
        print(DeltaSource(str(lake / "big_orders")).contract().checks)
        # {'sverify_1': 'amount > 10'}
        ```
    """

    keeps_retired = True
    # Writes MERGE the change; it overwrites only on `SinkChange.replace`.
    _create_errors = (DeltaError,)
    _commit_errors = (CommitFailedError,)

    def __init__(
        self,
        uri: str,
        *,
        app_id: str | None = None,
        storage_options: Options = None,
        name: str | None = None,
        checkpoint_interval: int | None = None,
        log_retention: Duration | None = None,
        compact_every: int | None = None,
        vacuum_retention: Duration | None = None,
        reproducible: Lenses | None = None,
    ):
        self.uri, self.storage_options = str(uri), storage_options
        if checkpoint_interval is not None and checkpoint_interval < 1:
            raise ValueError(f"checkpoint_interval must be at least 1, got {checkpoint_interval}")
        super().__init__(
            name or _basename(self.uri),
            app_id=app_id,
            location=self.uri,
            compact_every=compact_every,
            reproducible=reproducible,
        )
        self._properties: dict[str, str] = {}
        if checkpoint_interval is not None:
            self._properties["delta.checkpointInterval"] = str(checkpoint_interval)
        if log_retention is not None:
            seconds = math.ceil(duration(log_retention, "log_retention").total_seconds())
            self._properties["delta.logRetentionDuration"] = f"interval {seconds} seconds"
        self.vacuum_retention = (
            None if vacuum_retention is None else duration(vacuum_retention, "vacuum_retention")
        )
        self._missing: dict[str, str] = {}
        self._stale: list[str] = []
        """The contract's CHECK constraints the table lacks, during a write."""

    def source(self) -> DeltaSource:
        """The table as a source, for the nodes that read the stored node."""
        return DeltaSource(self.uri, storage_options=self.storage_options, name=self.name)

    def _credential_uses(self, access: Access) -> list[CredentialUse]:
        return store_uses(self, self.storage_options, access)

    def _stored(self) -> Stored | None:
        dt = self._table()
        if dt is None:
            return None
        source = self.source()
        return source._stored(dt, self._epoch_of(dt))

    def _table(self) -> DeltaTable | None:
        options = resolve(self.storage_options)
        if _is_catalog(self.uri):
            # delta-rs 1.6.6's `is_deltatable` never returns for `uc://`
            # (#451, DL-5), and a sink can't register a table in the catalog.
            try:
                return DeltaTable(self.uri, storage_options=options)
            except DeltaError as e:
                # The catalog's 404 comes as a DeltaError: "Invalid table
                # error: TABLE_NOT_FOUND: …" (or SCHEMA_/CATALOG_NOT_FOUND).
                if "_NOT_FOUND" in str(e):
                    raise ValueError(
                        f"{self.uri} is not a table Unity Catalog has: register it in the "
                        "catalog first, since DeltaSink can't create a table through it"
                    ) from e
                # A registered table whose location has no Delta log yet:
                # delta-rs's "No files in log segment" (#512).
                if isinstance(e, TableNotFoundError):
                    raise ValueError(
                        f"{self.uri} is registered in Unity Catalog, but its storage location "
                        f"has no Delta table yet ({first_line(e)}): write its first version "
                        "there, for example with write_deltalake and the catalog's READ_WRITE "
                        "keys, since DeltaSink can't create a table through the catalog"
                    ) from e
                raise
        try:
            # One read of the log, where `is_deltatable` first would read it twice.
            return DeltaTable(self.uri, storage_options=options)
        except TableNotFoundError:
            return None
        except DeltaError as e:
            if "does not have the required" not in str(e):
                raise
            raise DeltaError(
                f"{self.location} can't be opened: {first_line(e)}. If sverify 0.12.0 wrote it "
                "last, no row is lost: stop its writers, move the last file of its _delta_log "
                "away and refresh again "
                "(https://github.com/AlexanderNenninger/sverify/issues/5503)"
            ) from e

    def _quarantine_default(self) -> DeltaSink | None:
        if _is_catalog(self.uri):
            return None
        return DeltaSink(
            self.uri.rstrip("/") + "_quarantine",
            storage_options=self.storage_options,
            name=self.name + "_quarantine",
        )

    def _found_quarantine(self) -> _quarantine.Found | None:
        dt = self._table()
        if dt is None:
            return None
        record, first = None, dt.version()
        for c in _history(dt):
            first = c["version"]
            if (record := c.get(_quarantine.RECORD_KEY)) is not None:
                break
        names = [f.name for f in dt.schema().fields]
        return _quarantine.Found(names, not dt.file_uris(), record, first == 0)

    def _write_quarantine(self, rows: pa.Table, record: dict[str, Any]) -> None:
        dt = self._table()
        if dt is not None:
            _refuse_mapped(dt, self.location)
        write_deltalake(
            self.uri if dt is None else dt,
            rows,
            mode="overwrite",
            schema_mode="overwrite",
            commit_properties=CommitProperties(
                custom_metadata={_quarantine.RECORD_KEY: json.dumps(record)}
            ),
            storage_options=resolve(self.storage_options),
        )

    def _read_quarantine(self) -> tuple[pa.Table, dict[str, Any]] | None:
        dt = self._table()
        if dt is None:
            return None
        for c in _history(dt):
            if _quarantine.RECORD_KEY in c:
                record = _quarantine.read_record(json.loads(c[_quarantine.RECORD_KEY]))
                return _read(dt), record
        return None

    def _write(self, change: SinkChange) -> SinkWrite:
        change.schema = _micros(change, self.location)
        return super()._write(change)

    def _open(self) -> DeltaTable | None:
        return self._table()

    def _version_after(self, table: DeltaTable) -> int | None:
        # The table the write went through: read the log's new entries
        # only, where `_version` would open the table again.
        table.update_incremental()
        return table.version()

    def _version_of(self, table: DeltaTable) -> int:
        return table.version()

    def _since(self, reader: DeltaSource, latest: int, own: str | int) -> tuple[int | None, bool]:
        dt, foreign = reader._at(latest), []
        for commit in _history(dt):
            wrote = _recorded(commit) is not None and _transaction(commit) is not None
            if own == commit["version"] or (wrote and own == commit.get(COMMIT_KEY)):
                version = commit["version"]
                return version, _changed_since(dt, version, foreign, reader.table) is not None
            if not wrote:
                foreign.append(commit)
        return None, True

    def _epoch_of(self, table: DeltaTable) -> int | None:
        return table.transaction_version(self.app_id)

    def _contract_of(self, table: DeltaTable) -> Contract | None:
        return _last_commit(table).record

    def _head_of(self, table: DeltaTable) -> tuple[int | None, Contract | None, bool, str | None]:
        done = self._epoch_of(table)
        if done is None:
            return None, None, True, None
        record, changed, own = _last_state(table, self.source().table, done)
        self._changed = changed or ROWS_CHANGED
        return done, record, changed is None, own.get(COMMIT_KEY)

    def maintain(
        self,
        *,
        vacuum_retention: Duration | None = None,
    ) -> dict[str, object]:
        """Compact the table's small files, and with `vacuum_retention`,
        remove the files no version newer than that needs. A restarted job
        resumes past these commits, as they change no rows. A commit before them
        records the contract of the sink's last commit again, if no other writer
        changed rows since, so that the log keeps it (`log_retention`).

        Args:
            vacuum_retention: How old a version may be and still be read, a
                `timedelta` or an ISO 8601 duration (`"P7D"`), as the
                constructor's `vacuum_retention`. Nodes reading the stored
                node from an older version read the whole table. Default:
                None, no vacuum.

        Returns:
            delta-rs's metrics of the compaction (`"optimize"`) and the
            files the vacuum removed (`"vacuumed"`); empty if the table does
            not exist.
        """
        self._record_again()
        return self._compacted(vacuum_retention)

    def _compacted(self, vacuum_retention: Duration | None) -> dict[str, object]:
        """`maintain` without the record. Its commits record none: delta-rs puts a
        compaction on top of what another job committed meanwhile, whatever its
        `max_commit_retries`, and the older record would then name the newer rows
        (#5766)."""
        retention = None if vacuum_retention is None else duration(vacuum_retention)
        dt = self._table()
        if dt is None:
            return {}
        out: dict[str, object] = {"optimize": dt.optimize.compact()}
        if retention is not None:
            dt = DeltaTable(self.uri, storage_options=resolve(self.storage_options))
            out["vacuumed"] = dt.vacuum(
                retention_hours=math.ceil(retention.total_seconds() / 3600),
                dry_run=False,
                enforce_retention_duration=False,
            )
        return out

    def _record_again(self) -> None:
        """Commit the sink's last record again, on the very version it was read
        with: where a commit of the maintenance writes a checkpoint, delta-rs
        drops the log's commits past `log_retention`, the record's among them."""
        if (dt := self._table()) is None:
            return
        last, epoch = _last_commit(dt), self._epoch_of(dt)
        if last.record is None or _outdated(last, epoch):
            return
        *later, own = last.walked
        if later and _changed_since(dt, own["version"], later, self.source().table):
            return
        txn = _transaction(own)
        if txn is None and epoch is not None:
            txn = Transaction(self.app_id, epoch)
        beside = {k: own[k] for k in (COMMIT_KEY, FIELDS_KEY) if own.get(k)}
        with contextlib.suppress(CommitFailedError):  # another writer committed: its commit counts
            dt.create_write_transaction(
                [],
                mode="append",
                schema=dt.schema(),
                commit_properties=CommitProperties(
                    custom_metadata={METADATA_KEY: last.record.to_json(), **beside},
                    app_transactions=None if txn is None else [txn],
                    max_commit_retries=0,
                ),
            )

    def _maintain(self) -> None:
        self._compacted(self.vacuum_retention)  # the write before it has the record

    def _set_properties(self, dt: DeltaTable) -> DeltaTable:
        """Give the table the sink's table properties, where it lacks them;
        returns the table as it is then."""
        have = dt.metadata().configuration
        missing = {k: v for k, v in self._properties.items() if have.get(k) != v}
        if not missing:
            return dt
        dt.alter.set_table_properties(missing, commit_properties=_ONCE)
        return dt

    def _commit_error(self, e: Exception) -> str:
        return f"delta-rs: {first_line(e)}"

    def _schema_of(self, table: DeltaTable) -> pa.Schema:
        return _arrow_schema(table)

    def _create(self, change: SinkChange) -> DeltaTable:
        _features(change.schema)  # raises before there is a table nobody can open (#5503)
        return DeltaTable.create(
            self.uri,
            change.schema,
            configuration={"delta.enableChangeDataFeed": "true", **self._properties},
            storage_options=resolve(self.storage_options),
        )

    def _opened(self, table: DeltaTable, created: bool, change: SinkChange) -> DeltaTable:
        if change.replace and not created:
            _refuse_mapped(table, self.location)
        dt = table if created else self._set_properties(table)
        self._missing, self._stale = self._constraints(
            dt, change.contract, replace=created or change.replace
        )
        _refuse_misread(self.location, change.schema, self._missing, change.contract.not_null)
        return dt

    def _drop_stale(self, dt: DeltaTable) -> None:
        """Drop the constraints that the new rows need not meet. Each is a commit of
        its own, so a replace calls this last before its commit of the rows: a write
        that is refused leaves the table's constraints as they were (#5767)."""
        for k in self._stale:
            dt.alter.drop_constraint(k, commit_properties=_ONCE)

    def _promise(self, dt: DeltaTable, contract: Contract) -> None:
        """Before a change is written to an existing table: add the CHECKs of `contract` that
        it lacks, and let the columns be NULL that `contract` no longer rules it out for.
        delta-rs refuses a NULL there, and a native commit would write it into a column that
        readers take for free of NULLs (#6762). Each is a commit of its own, as delta-rs has
        no other way; where the write stops in between, the next one goes on from them."""
        if self._missing:
            dt.alter.add_constraint(self._missing, commit_properties=_ONCE)
        for f in dt.schema().fields:
            if not f.nullable and f.name not in contract.not_null:
                dt.alter.drop_column_not_null(f.name, commit_properties=_ONCE)

    def _commit_properties(self, contract: Contract) -> CommitProperties:
        """What a commit records: the contract and the transaction
        `(app_id, epoch)`; delta-rs's conflict check covers the latter
        (#517). Like every commit of a write, it is never retried (`_ONCE`)."""
        return CommitProperties(
            custom_metadata={METADATA_KEY: contract.to_json(), **self._beside()},
            app_transactions=[Transaction(self.app_id, contract.epoch)],
            max_commit_retries=0,
        )

    def _replacing(self, contract: Contract) -> CommitProperties:
        """The properties of a replace's commit of the rows. Where the table
        lacks CHECKs, they hold only once the rows are in, so that commit
        records no contract and `_add_missing` commits it after them: a job
        that stops in between writes the state again. The transaction
        has the version read (-1 for none), for delta-rs's conflict
        check (#517)."""
        if not self._missing:
            return self._commit_properties(contract)
        kept = self._read if isinstance(self._read, int) else -1
        return CommitProperties(
            app_transactions=[Transaction(self.app_id, kept)], max_commit_retries=0
        )

    def _add_missing(self, dt: DeltaTable, contract: Contract, replaced: int) -> None:
        """A replace's last commit: the CHECKs the table lacks, with the
        contract, on the rows `_replacing` committed at version `replaced`.
        The table is pinned there, not reloaded, and the commit is never
        retried: a commit of another writer since makes it fail and raise
        `ConcurrentWriteError`, where a reload would take the foreign rows for
        the replace's and certify them (#5889)."""
        if not self._missing:
            return
        dt.load_as_version(replaced)
        self._check(dt, contract, self._read if isinstance(self._read, int) else -1)
        commit = self._commit_properties(contract)
        dt.alter.add_constraint(self._missing, commit_properties=commit)

    def _write_native(self, table: DeltaTable, change: SinkChange) -> SinkWrite | None:
        root = local_path(self.uri)
        if root is None or not _takes_files(table) or _has_deleted(table):
            return None
        commit = self._commit_properties(change.contract)
        done = self._commit_files(table, root, change, commit)
        if done is None:
            return None
        contract = change.contract
        inserted, deleted = done
        return SinkWrite(
            mode="merge",
            version=None,
            contract=contract,
            inserts=inserted,
            deletes=deleted,
            constraints=contract.checks,
        )

    def _replace_native(
        self, table: DeltaTable, created: bool, change: SinkChange
    ) -> SinkWrite | None:
        """Have the view's engine write the state's files in a directory of
        their own in the table's (`SinkChange._write_files`), and commit them
        in place of the table's rows with the contract and the epoch, as
        `_write_arrow` commits the Arrow table (#3746, ruling 449). The rows
        never pass through the process: the constraints are checked by the
        engine and from the footers, and the statistics come from the
        footers. None where the engine writes no files, the table is not on a
        local path, or its protocol lacks a feature the new schema needs."""
        root = local_path(self.uri)
        if root is None:
            return None
        if not created:
            if not _takes_files(table):
                return None
            # `create_write_transaction` writes the new schema and leaves the
            # protocol: nobody could open the table again (#5503). The Arrow
            # path adds the features.
            have = table.protocol()
            held = {*(have.reader_features or ()), *(have.writer_features or ())}
            if not _features(change.schema) <= held:
                return None
        directory = os.path.join(root, f"sverify-{uuid.uuid4()}")
        files = change._write_files(directory)
        if files is None:
            return None
        read = table.version()
        try:
            out = self._commit_replace(table, created, change, root, files)
        except BaseException:
            if not _may_name(root, read, directory):
                import shutil

                shutil.rmtree(directory, ignore_errors=True)
            raise
        # The files are the table's from here: a CHECK whose commit fails
        # leaves them, and the next refresh adds it (#4320).
        if self._missing:
            # `create_write_transaction` leaves `table` at the version it wrote on,
            # which `_drop_stale` moved past `read`.
            self._add_missing(table, change.contract, table.version() + 1)
        return out

    def _commit_replace(
        self, dt: DeltaTable, created: bool, change: SinkChange, root: str, files: list[str]
    ) -> SinkWrite:
        started = time.monotonic()
        contract, schema, read = change.contract, change.schema, self._read
        footers = {f: pq.ParquetFile(f).metadata for f in files}
        broken = change._checks_broken() | change._nulls_broken(footers, self.location)
        if broken:
            raise breaks_constraints(self.location, contract, broken)
        rows = sum(m.num_rows for m in footers.values())
        now = int(time.time() * 1000)
        actions: list[AddAction | RemoveAction] = [
            AddAction(
                os.path.relpath(f, root).replace(os.sep, "/"),
                os.path.getsize(f),
                {},
                now,
                True,
                footer_stats(f, schema, change._view.store.footer_bounds, m),
            )
            for f, m in footers.items()
        ]
        mode: Literal["created", "overwrite"] = "created" if created else "overwrite"
        first = self._replacing(contract)
        metrics = _native_metrics(mode, rows, 0, 0, len(actions), 0, started)
        self._check(dt, contract, read)
        self._drop_stale(dt)
        dt.create_write_transaction(
            actions,
            mode="overwrite",
            schema=schema,
            commit_properties=CommitProperties(
                custom_metadata={
                    **(first.custom_metadata or {}),
                    "operationParameters": {"sverify": mode},
                    "operationMetrics": metrics,
                },
                app_transactions=first.app_transactions,
                max_commit_retries=0,
            ),
        )
        return SinkWrite(
            mode=mode,
            version=None,
            contract=contract,
            inserts=rows,
            deletes=0,
            constraints=contract.checks,
        )

    def _write_arrow(self, table: DeltaTable, created: bool, change: SinkChange) -> SinkWrite:
        assert self._view is not None
        dt, contract, schema = table, change.contract, change.schema
        options = resolve(self.storage_options)
        commit = self._commit_properties(contract)
        read = self._read
        mode: Literal["created", "overwrite", "merge"]

        def refuse_broken(rows: pa.Table) -> None:
            # As the native path does, before anything is committed. delta-rs checks a
            # merge's rows after `_promise`, and a replace's only once they are in.
            if broken := change._broken(rows):
                raise breaks_constraints(self.location, contract, broken)

        if not created and not change.replace:
            mode = "merge"
            refuse_broken(change.inserts)
            self._promise(dt, contract)
            self._check(dt, contract, read)
            inserted, deleted = self._merge(
                dt, schema, change.change, self._view.state, commit, self._view.store
            )
        else:
            mode = "created" if created else "overwrite"
            # The rows may come from another plan, with other columns: the
            # schema becomes the rows'.
            rows = change.table
            refuse_broken(rows)
            self._check(dt, contract, read)
            self._drop_stale(dt)
            before = dt.version()
            write_deltalake(
                dt,
                rows,
                mode="overwrite",
                schema_mode="overwrite",
                commit_properties=self._replacing(contract),
                storage_options=options,
            )
            self._add_missing(dt, contract, before + 1)
            inserted, deleted = rows.num_rows, 0
        return SinkWrite(
            mode=mode,
            version=None,
            contract=contract,
            inserts=inserted,
            deletes=deleted,
            constraints=contract.checks,
        )

    def _commit_files(
        self,
        dt: DeltaTable,
        root: str,
        change: SinkChange,
        commit: CommitProperties,
    ) -> tuple[int, int] | None:
        """Have DuckDB write the files of the change, and commit them in one transaction with the
        contract and the epoch: the files holding rows the change deletes
        are rewritten without them, and the rows it inserts are a new file,
        as delta-rs's MERGE does. The constraints are the node's proved
        guarantees, so they hold on the rows without delta-rs checking them.
        Returns the rows written and deleted; None if the table's files do
        not hold the rows the change deletes (another writer changed it, or
        a layout `DeltaSource` does not scan): then the Arrow path writes.

        delta-rs logs the commit as a `WRITE` (it refuses another operation
        name); its `operationMetrics` are a write's and, for a change, those
        delta-rs's MERGE records, so the history reads the same whatever the
        storage (#453). The rows inserted are checked against the table's
        CHECK constraints and NOT NULL columns first: rows that break one
        raise `PostconditionError`, and nothing is committed."""
        assert change._native is not None
        started = time.monotonic()
        _, delta = change._native
        writer = change._writer
        assert writer is not None
        schema = change.schema
        actions: list[AddAction | RemoveAction] = []
        copied = 0

        def add(sql: str) -> None:
            name = f"part-{uuid.uuid4()}-sverify.parquet"
            path = os.path.join(root, name)
            n = writer.copy(sql, path, schema)
            if n:
                actions.append(_add_action(name, path, schema, change._view.store.footer_bounds))
            else:
                os.remove(path)

        # The rows to insert must meet every constraint the table holds after
        # the commit: a proof can rest on a source fact the files contradict
        # (#3122). DuckDB checks them in one scan; where it cannot read one,
        # the Arrow path writes, and checks them (`SinkChange._broken`).
        broken = writer.breaking(writer.inserts_sql(delta, schema), row_checks(change.contract))
        if broken is None:
            return None
        if broken:
            raise breaks_constraints(self.location, change.contract, broken)
        # No change still commits the record: the table then holds this
        # state's epoch, and the next refresh need not replace it (#3756).
        inserted, deleted = writer.counts(delta)
        gone: dict[str, list[int]] = {}
        if deleted:
            # The files of the version `contract()` read, which the commit
            # is conditional on: another writer's compaction since makes
            # the commit fail, not the lookup below (#3745).
            source = DeltaSource(self.uri, storage_options=self.storage_options)
            snap = source._native(dt.version())
            found = writer.deletes_by_file(change._scan(None if snap is None else snap.scan), delta)
            if found is None:
                return None
            gone = found
        self._promise(dt, change.contract)
        if gone:
            logged = _file_uris(root, file_stats(dt)) or {}
            by_local = {v: k for k, v in logged.items()}
            for file, at in gone.items():
                name = f"part-{uuid.uuid4()}-sverify.parquet"
                path = os.path.join(root, name)
                pos = pa.table({"pos": pa.array(at, pa.int64())})
                kept = writer.rewrite(file, pos, path)
                copied += kept
                if kept:
                    actions.append(
                        _add_action(name, path, schema, change._view.store.footer_bounds)
                    )
                else:
                    os.remove(path)
                now = int(time.time() * 1000)
                actions.append(RemoveAction(by_local[file], True, now, os.path.getsize(file), {}))
        if inserted:
            add(writer.inserts_sql(delta, schema))
        self._check(dt, change.contract, self._read)
        added = sum(isinstance(a, AddAction) for a in actions)
        metrics = _native_metrics(
            "merge", inserted, deleted, copied, added, len(actions) - added, started
        )
        logged: dict[str, Any] = {
            **(commit.custom_metadata or {}),
            "operationParameters": {"sverify": "merge"},
            "operationMetrics": metrics,
        }
        dt.create_write_transaction(
            actions,
            mode="append",
            schema=dt.schema(),
            commit_properties=CommitProperties(
                custom_metadata=logged,
                app_transactions=commit.app_transactions,
                max_commit_retries=0,
            ),
        )
        return inserted, deleted

    def _constraints(
        self, dt: DeltaTable, contract: Contract, *, replace: bool
    ) -> tuple[dict[str, str], list[str]]:
        """The contract's CHECK constraints the table lacks, and the names of those to
        drop, which this changes nothing of. A constraint of an earlier contract that this
        one does not prove is an error: the table would promise what the view no longer
        guarantees. Unless the rows are replaced (`replace`): then the constraints a
        `DeltaSink` added (`_added_constraints`) are dropped."""
        have = _stored_constraints(dt)
        stale = {
            k: v
            for k, v in have.items()
            if not _same_sql(contract.checks.get(k), v, contract.not_null)
        }
        ours = _added_constraints(dt, stale, self._epoch_of(dt)) if replace and stale else set()
        foreign = {k: v for k, v in stale.items() if k not in ours}
        if foreign:
            old = [k for k in foreign if re.fullmatch(r"sverify_\d+", k)]
            wrote = (
                f". An older release of sverify may have written {', '.join(old)} for a condition "
                f'of this view: then drop it, `DeltaTable(...).alter.drop_constraint("{old[0]}")`'
                if old
                else ""
            )
            raise ValueError(
                f"{self.uri} has constraints the view does not guarantee: {foreign}; "
                "add them to the view's `ensures`, or drop them from the table" + wrote
            )
        return {k: v for k, v in contract.checks.items() if k not in have or k in stale}, list(
            stale
        )

    def _merge(
        self,
        dt: DeltaTable,
        schema: pa.Schema,
        change: pa.Table,
        state: pa.Table | Native,
        commit: CommitProperties,
        store: Store,
    ) -> tuple[int, int]:
        """Replace every row whose multiplicity `change` changed (a weighted
        table) with its copies in the view's `state`, in one commit."""
        changed, old_, new_ = _multiplicities(change, state, store=store)
        if not changed.num_rows:
            # Commit the record alone, as the native path does (#3756).
            dt.create_write_transaction(
                [], mode="append", schema=dt.schema(), commit_properties=commit
            )
            return 0, 0
        n_old, n_new = changed.column(old_), changed.column(new_)
        rows = rows_of(changed.drop_columns([old_, new_]))
        gone = rows.filter(pc.call_function("greater", [n_old, 0]))
        came = expanded(rows.append_column(WEIGHT, n_new))
        nullable = pa.schema([f.with_nullable(True) for f in schema])
        op = fresh(OP, schema.names)
        source = pa.concat_tables(
            [
                fitted(t, nullable).append_column(op, pa.repeat(pa.scalar(kind), t.num_rows))
                for t, kind in ((gone, "d"), (came, "i"))
            ]
        )
        names = schema.names
        same = " AND ".join(f"(t.{q(c)} IS NOT DISTINCT FROM s.{q(c)})" for c in names)
        (
            dt.merge(
                source,
                predicate=f"(s.{q(op)} = 'd') AND {same}",
                source_alias="s",
                target_alias="t",
                commit_properties=commit,
            )
            .when_matched_delete()
            .when_not_matched_insert_all(predicate=f"s.{q(op)} = 'i'", except_cols=[op])
            .execute()
        )
        total = [pc.call_function("sum", [n]).as_py() for n in (n_new, n_old)]
        return total[0], total[1]


_OLD, _NEW = "__sverify_old", "__sverify_new"


def _native_metrics(
    mode: str, inserted: int, deleted: int, copied: int, added: int, removed: int, started: float
) -> dict[str, int]:
    """The `operationMetrics` of a native commit (#453): what delta-rs logs
    for a write (`num_added_rows`, …), and for a change (`merge`) also what
    it logs for a MERGE (`num_target_rows_inserted`, …). `copied` rows were
    kept from the files the change rewrote."""
    out = {
        "num_added_files": added,
        "num_removed_files": removed,
        "num_partitions": 0,
        "num_added_rows": inserted + copied,
        "execution_time_ms": int((time.monotonic() - started) * 1000),
    }
    if mode == "merge":
        out |= {
            "num_source_rows": inserted + deleted,
            "num_target_rows_inserted": inserted,
            "num_target_rows_updated": 0,
            "num_target_rows_deleted": deleted,
            "num_target_rows_copied": copied,
            "num_output_rows": inserted + copied,
            "num_target_files_added": added,
            "num_target_files_removed": removed,
        }
    return out


def _multiplicities(
    change: pa.Table, state: pa.Table | Native, *, store: Store
) -> tuple[pa.Table, str, str]:
    """The rows `change` (a weighted table) changes, with their number of
    copies before and after it (their weight in the view's `state`), and the
    difference (`WEIGHT`); and the names of the two counts, which no column of
    the rows has (#4322)."""
    w = change.column(WEIGHT).combine_chunks()
    new = store.weights_in(state, change)
    old = pc.call_function("subtract", [new, w])
    rows = rows_of(change)
    old_ = fresh(_OLD, rows.column_names)
    new_ = fresh(_NEW, [*rows.column_names, old_])
    out = rows.append_column(old_, old).append_column(new_, new).append_column(WEIGHT, w)
    return out, old_, new_
