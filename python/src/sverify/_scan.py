"""Tables an engine reads itself (#173): a table format's version as its
Parquet files.

Internal: not part of sverify's public API.

A `Native` table is one that DuckDB reads where it is, instead of an Arrow
table handed to it. A connection holds one like an Arrow table
(`sverify.engine.Connection.get`); DuckDB attaches it to the cursor that
runs a plan (`attach`), and every other consumer reads it into Arrow
(`to_arrow`). There are two kinds: a `Scan` of Parquet files, and a table
DuckDB holds between calls (`sverify_duckdb.database.Resident`).

A `Scan` is a table format's snapshot as sverify chose its rows: the data
files to read, after sverify's own pruning (#81, #108), the positions
deleted in them (Delta deletion vectors, Iceberg position deletes), the
table's schema and the source's filter. DuckDB reads it with `read_parquet`
(`attach`), so the table never passes through Python; any other consumer gets
the same rows as an Arrow table (`to_arrow`).

The files are read by column name, or by Parquet field id where the scan has
`field_ids` (Iceberg, Delta's `columnMapping` mode `id`), or by the table's
physical names where it has `physical` (`columnMapping` mode `name`). A column
no file has is NULL, and every column is cast to the type DuckDB gives the
schema's Arrow type, so a plan sees the types it sees on the Arrow table of the
same rows. Partition columns are not in the files: `partitions` holds each
file's values, from the table's log.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlparse

import pyarrow as pa
import pyarrow.compute as pc

if TYPE_CHECKING:
    import duckdb
    from pyarrow.fs import S3FileSystem

    from sverify.contracts import Fact
    from sverify.io._storage import Storage


def local_path(uri: str, *, encoded: bool = True) -> str | None:
    """The local path a table location or file URI names, or None for
    object stores, and for a `file:` URI on another host outside Windows
    (which reads that host as a UNC share). `encoded`: see `file_uri_path`."""
    parsed = urlparse(uri)
    if parsed.scheme == "file":
        path = file_uri_path(uri, encoded=encoded)
        if path.startswith("//") and os.name != "nt":
            return None
        return os.path.abspath(path)
    if parsed.scheme == "" or (len(parsed.scheme) == 1 and os.name == "nt"):
        return os.path.abspath(uri)
    return None


#: A Windows drive: `C:`, alone or before a slash of either kind.
_DRIVE = re.compile(r"^[A-Za-z]:(?:[\\/]|$)")


def file_uri_path(uri: str, *, encoded: bool = True) -> str:
    """The path of a `file:` URI, on any platform's rules: `file:///tmp/t` is
    `/tmp/t`, `file:///C:/t` is `C:/t`, and `file://C:/t` or `file://C:\\t`
    (pyarrow and pyiceberg accept a drive in the host, as an f-string of a
    Windows path writes it) is `C:/t` or `C:\\t`. Another host is a UNC
    share (`//server/share/t`). `encoded`: `%20` stands for a space."""
    parsed = urlparse(uri)
    path, host = parsed.path, parsed.netloc
    if encoded:
        path, host = unquote(path), unquote(host)
    if _DRIVE.match(host):
        return host + path
    if host and host != "localhost":
        return f"//{host}{path}"
    if _DRIVE.match(path[1:]):
        return path[1:]
    return path


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class Native:
    """A table DuckDB reads where it is, with its Arrow `schema`."""

    schema: pa.Schema
    """The table's schema."""

    def attach(
        self, db: duckdb.DuckDBPyConnection, name: str, *, table: bool = False
    ) -> Callable[[], None]:
        """Make `name` a temporary view of the rows in `db`, or with `table`
        a temporary table holding them (whose `rowid` numbers the rows in
        order). Returns the function that drops it again."""
        raise NotImplementedError

    def to_arrow(self) -> pa.Table:
        """The rows as an Arrow table in the table's schema."""
        raise NotImplementedError

    def readable(self) -> bool:
        """Whether the rows can still be read."""
        return True


@dataclass(frozen=True)
class EqualityDelete:
    """An Iceberg equality delete file: the rows of `applies_to` (data files,
    as local paths) that match one of its rows on `columns` are deleted, NULL
    matching NULL. The Iceberg table spec ("Equality Delete Files", "Scan
    Planning") applies an equality delete to a data file of a strictly lower
    data sequence number in the same partition, and says "null values in an
    equality-delete column match null values"; `applies_to` lists the data
    files of a lower sequence number than the delete file.

    Attributes:
        file: The delete file, a local path.
        ids: The Iceberg field ids the file's rows are compared on.
        columns: The table's column of each id, by name in `Scan.schema`.
        applies_to: The data files it applies to.
    """

    file: str
    ids: tuple[int, ...]
    columns: tuple[str, ...]
    applies_to: tuple[str, ...]


@dataclass(eq=False)
class Scan(Native):
    """The rows of a table at one version, as files to read.

    Whoever builds a scan meets its precondition: each file stores each column
    of `schema` at the column's type or at a type `widens` to it. An engine's
    read is claimed only for files that meet it. Delta's and Iceberg's sources
    meet it from the format's protocol, which sverify trusts
    (docs/trusted-base.md); Spark reads the files at `schema`'s types without
    comparing each file's own.

    Attributes:
        files: The Parquet files, as local paths.
        schema: The table's schema.
        deleted: The deleted rows: a table with a `file` (one of `files`)
            and a `pos` (int64, the row's position in the file) column, or
            None.
        where: A SQL condition on the columns: the rows are those on which
            it is TRUE. None: every row.
        origin: Where the rows come from, such as `orders@v3`.
        field_ids: The Parquet field id of each column of `schema`, in order
            (Iceberg, Delta's column mapping by id): the files are read by id,
            so a column renamed since a file was written is still found. None:
            by name.
        physical: The name each column of `schema` has in the files (Delta's
            column mapping by name), in order. None: the column's own name.
        partitions: The partition columns' values: a table whose first column
            is the file (one of `files`), under any other name, and with a
            column, named and typed as in `schema`, for each partition column,
            one row per file. Those columns are not read from the files. None:
            no partition columns.
        equality: Iceberg equality deletes, applied to their data files.
        storage: How to open the files when they are URIs of an object store
            (`s3://...`): its options and credentials, by name. Resolved where
            the scan is attached, never kept in the descriptor. None: local files.
    """

    files: tuple[str, ...]
    schema: pa.Schema
    deleted: pa.Table | None = None
    where: str | None = None
    origin: str = ""
    field_ids: tuple[int, ...] | None = None
    equality: tuple[EqualityDelete, ...] = ()
    physical: tuple[str, ...] | None = None
    partitions: pa.Table | None = None
    storage: Storage | None = None
    _lost: bool = False
    """Whether files in an object store were found to be gone (`_found_lost`)."""

    def __post_init__(self) -> None:
        if self.partitions is not None:
            file, *columns = self.partitions.column_names
            if file in self.schema.names or not {*columns} <= {*self.schema.names}:
                raise ValueError(
                    f"Scan.partitions has the columns {[file, *columns]}: its first column is the "
                    "file, under a name that the table doesn't have, and the others are the "
                    "table's partition columns"
                )

    def readable(self) -> bool:
        """Whether every local file is still there (a vacuum removes the files
        of old versions). A file in an object store is looked up only once a read
        has failed: each takes a request."""
        return not self._lost and all(
            os.path.exists(f) for f in self._read if local_path(f) is not None
        )

    def _found_lost(self) -> Scan | None:
        """The scan as one that can't be read, where a file of it is gone from an
        object store; None where all are there, or are local. Raises what the
        lookup raises."""
        at = [f.split("://", 1)[1] for f in self._read if local_path(f) is None]
        found = self._s3().get_file_info(at) if at else []
        return None if all(i.is_file for i in found) else replace(self, _lost=True)

    def _s3(self) -> S3FileSystem:
        """The object store of the scan's files, with its options as they are now."""
        from pyarrow.fs import S3FileSystem

        given = {} if self.storage is None else self.storage.options()
        o = {k.lower(): v for k, v in given.items()}
        endpoint = urlparse(o.get("aws_endpoint_url", ""))
        return S3FileSystem(
            access_key=o.get("aws_access_key_id"),
            secret_key=o.get("aws_secret_access_key"),
            session_token=o.get("aws_session_token"),
            region=o.get("aws_region"),
            endpoint_override=endpoint.netloc or None,
            scheme=endpoint.scheme or "https",
        )

    def local(self) -> bool:
        """Whether every file the scan reads is a local path, with no object
        store's options."""
        return self.storage is None and all(local_path(f) is not None for f in self._read)

    @property
    def _read(self) -> tuple[str, ...]:
        """The files the scan reads: data and equality-delete files both."""
        return (*self.files, *(e.file for e in self.equality))

    @staticmethod
    def local_path(uri: str) -> str | None:
        """The local path a table location or file URI names, or None for
        object stores (`file:` URIs on another host included, outside Windows)."""
        return local_path(uri)

    @staticmethod
    def widens(actual: pa.DataType, expected: pa.DataType) -> bool:
        """Whether a file's column of type `actual` is read as the schema's
        `expected` by every engine without changing a value: the rule of
        `sverify._scan.widens`."""
        return widens(actual, expected)

    def partition_columns(self) -> list[str]:
        """The partition columns, in `partitions`' order: their values are the
        log's, one set per file, and are not read from the files."""
        if self.partitions is None:
            return []
        return self.partitions.column_names[1:]

    def partition_values(self) -> dict[str, tuple[Any, ...]]:
        """Each file's partition values, in the order of `partition_columns`,
        keyed by the descriptor's own file string.

        Raises:
            ValueError: A file has no values: its partition columns would read
                as NULL.
        """
        if self.partitions is None:
            return {}
        cols = [self.partitions.column(c).to_pylist() for c in self.partition_columns()]
        files = self.partitions.column(0).to_pylist()
        out = dict(zip(files, zip(*cols, strict=True), strict=True))
        if missing := [f for f in self.files if f not in out]:
            raise ValueError(f"{self.origin}: no partition values for {missing[0]}")
        return out

    def deleted_by_file(self) -> dict[str, list[int]]:
        """The deleted positions of each file that lost rows, grouped in Arrow."""
        if self.deleted is None or not self.deleted.num_rows:
            return {}
        grouped = self.deleted.group_by("file", use_threads=False).aggregate([("pos", "list")])
        return dict(
            zip(
                grouped.column("file").to_pylist(),
                grouped.column("pos_list").to_pylist(),
                strict=True,
            )
        )

    def runs(self, key: Callable[[str], object] = lambda _: None) -> list[list[str]]:
        """The files in the descriptor's order, in runs that one read covers:
        consecutive files partitioned alike and with equal `key`s. A file with
        deleted positions or under an equality delete is a run of its own, so
        an engine can tag its rows with the descriptor's own file string."""
        alone = set(self.deleted_by_file()).union(*(e.applies_to for e in self.equality))
        values = self.partition_values()
        out: list[list[str]] = []
        last: tuple[object, object] = (None, None)
        for f in self.files:
            here = (key(f), values.get(f))
            if out and here == last and f not in alone and out[-1][0] not in alone:
                out[-1].append(f)
            else:
                out.append([f])
            last = here
        return out

    def to_arrow(self) -> pa.Table:
        """The rows as an Arrow table in the scan's schema: the reader of the portable semantics,
        what an engine's scan of this descriptor must equal, as the default
        engine's store reads it (`Store.read`)."""
        from sverify._store import default_store

        return default_store().read(self)


@dataclass(frozen=True)
class Mismatch:
    """One way a table's schema differs from the schema a plan expects."""

    column: str
    what: str  # "missing", "type" or "nullability"
    expected: str
    actual: str

    def __str__(self) -> str:
        if self.what == "missing":
            return f"column {self.column!r} is missing (expected {self.expected})"
        return f"column {self.column!r} is {self.actual}, the plan expects {self.expected}"


def widens(actual: pa.DataType, expected: pa.DataType) -> bool:
    """Whether a column of type `actual` is read as `expected` by every engine
    without changing a value (design note #173, section 5.2): the same type;
    a signed integer to a wider signed one (unsigned integers do not widen);
    `float32` to `float64`; a decimal to a greater precision at the same scale;
    a list whose element widens; one string, binary or list type to another of
    the same family, since a Parquet file stores no offset width (ruling 420
    amendment A), also within a struct or a map, whose numbers do not widen."""
    types = pa.types
    if _same_values(actual, expected):
        return True
    if types.is_signed_integer(actual) and types.is_signed_integer(expected):
        return actual.bit_width < expected.bit_width
    if types.is_float32(actual) and types.is_float64(expected):
        return True
    if types.is_decimal(actual) and types.is_decimal(expected):
        return actual.scale == expected.scale and actual.precision <= expected.precision
    if _is_list(actual) and _is_list(expected):
        return widens(actual.value_type, expected.value_type)
    return False


def _same_values(actual: pa.DataType, expected: pa.DataType) -> bool:
    """Whether the two types hold the same values and differ at most in how Arrow lays out
    a text, a binary or a list, at any depth. A struct has the same fields in the same
    order, and none that may be NULL only in `actual`."""
    if actual == expected:
        return True
    if _is_list(actual) and _is_list(expected):
        return _same_values(actual.value_type, expected.value_type)
    if pa.types.is_map(actual) and pa.types.is_map(expected):
        return _same_values(actual.key_type, expected.key_type) and _same_values(
            actual.item_type, expected.item_type
        )
    if pa.types.is_struct(actual) and pa.types.is_struct(expected):
        return [f.name for f in actual] == [f.name for f in expected] and all(
            _same_values(a.type, e.type) and a.nullable <= e.nullable
            for a, e in zip(actual, expected, strict=True)
        )
    return any(family(actual) and family(expected) for family in (_is_text, _is_binary))


def _is_text(t: pa.DataType) -> bool:
    return pa.types.is_string(t) or pa.types.is_large_string(t) or pa.types.is_string_view(t)


def _is_binary(t: pa.DataType) -> bool:
    return pa.types.is_binary(t) or pa.types.is_large_binary(t) or pa.types.is_binary_view(t)


def _is_list(t: pa.DataType) -> bool:
    return pa.types.is_list(t) or pa.types.is_large_list(t)


def to_schema(table: pa.Table, schema: pa.Schema) -> pa.Table:
    """`table` cast to `schema`: every cast of rows to a source's or a view's schema.

    An engine marks the fields of a NULL struct NULL too, and Arrow's cast then refuses a
    field that the schema says is NOT NULL (#6614). Such a field has no value, so it stays
    unmarked here, as pyarrow builds it. A NULL in a NOT NULL field of a struct that is
    there still raises `pa.ArrowInvalid`."""
    try:
        return table.cast(schema)
    except pa.ArrowInvalid:
        if not any(_requires(f.type) for f in schema):
            raise
    rows = table.cast(pa.schema([f.with_type(_nullable(f.type)) for f in schema]))
    columns = [
        pa.chunked_array([_unmarked(c, f) for c in rows.column(i).chunks], f.type)
        for i, f in enumerate(schema)
    ]
    return pa.Table.from_arrays(columns, schema=schema)


def _parts(t: pa.DataType) -> list[pa.Field]:
    """The fields inside `t`, but for a map's keys, which are never NULL."""
    if pa.types.is_struct(t):
        return [*t]
    if _is_list(t):
        return [t.value_field]
    return [t.item_field] if pa.types.is_map(t) else []


def _requires(t: pa.DataType) -> bool:
    """Whether something inside `t` is NOT NULL."""
    return any(not f.nullable or _requires(f.type) for f in _parts(t))


def _nullable(t: pa.DataType) -> pa.DataType:
    """`t` with everything inside it nullable, but for a map's keys."""
    parts = [f.with_type(_nullable(f.type)).with_nullable(True) for f in _parts(t)]
    if pa.types.is_struct(t):
        return pa.struct(parts)
    if _is_list(t):
        return pa.large_list(parts[0]) if pa.types.is_large_list(t) else pa.list_(parts[0])
    return pa.map_(t.key_field, parts[0]) if pa.types.is_map(t) else t


def _unmarked(a: pa.Array, f: pa.Field) -> pa.Array:
    """The values `a` of the field `f`, whose type they have but for `_nullable`, in its own
    type. Where `f` is NOT NULL, a NULL in `a` lies under one of a struct around it."""
    t, marked = f.type, a.null_count > 0
    if not _requires(t) and (f.nullable or not marked):
        return a
    mask = a.is_null() if f.nullable and marked else None
    if pa.types.is_struct(t) and t.num_fields:
        parts = a.flatten()  # a NULL struct's fields are NULL in it
        _refuse_nulls(t, parts, a.null_count)
        fields = [_unmarked(x, g) for x, g in zip(parts, t, strict=True)]
        return pa.StructArray.from_arrays(fields, fields=[*t], mask=mask)
    if pa.types.is_map(t):
        entry = pa.struct([t.key_field, t.item_field])
        a = a.cast(pa.list_(_nullable(entry)))
    elif _is_list(t):
        entry = t.value_type
    elif pa.types.is_dictionary(t) or pa.types.is_nested(t):
        return a  # keeps its marks, which Arrow allows
    else:
        return pa.Array.from_buffers(t, len(a), [None, *a.buffers()[1:]], 0, a.offset)
    held = a.flatten()  # without what lies under a NULL list
    lengths = pc.call_function("list_value_length", [a]).fill_null(0)
    ends = pc.call_function("cumulative_sum", [lengths.cast(pa.int64())])
    offsets = pa.concat_arrays([pa.array([0], pa.int64()), ends])
    if pa.types.is_map(t):
        held = _unmarked(held, pa.field("entry", entry, nullable=False))
        keys, items = held.field(0), held.field(1)
        return pa.MapArray.from_arrays(offsets.cast(pa.int32()), keys, items, t, mask=mask)
    _refuse_nulls(t, [held], 0)
    held = _unmarked(held, t.value_field)
    if pa.types.is_large_list(t):
        return pa.LargeListArray.from_arrays(offsets, held, t, mask=mask)
    return pa.ListArray.from_arrays(offsets.cast(pa.int32()), held, t, mask=mask)


def _refuse_nulls(t: pa.DataType, parts: list[pa.Array], above: int) -> None:
    """Raise where a NOT NULL field in `parts`, those of `t`, has more NULLs than the
    `above` that come from the value around it."""
    for f, x in zip(_parts(t), parts, strict=True):
        if not f.nullable and x.null_count > above:
            raise pa.ArrowInvalid(f"the field {f.name!r} of {t} is NOT NULL and holds a NULL")


def schema_mismatches(expected: pa.Schema, actual: pa.Schema) -> list[Mismatch]:
    """How `actual`, a table's schema, fails to be the `expected` one, column
    by column (#1540): a column missing, a type that is not `widens`, a column
    that may hold NULL where the plan reads it as non-null. Columns the plan does
    not read are ignored. One rule for every engine, checked on metadata before
    any engine opens a file."""
    out = []
    for f in expected:
        i = actual.get_field_index(f.name)
        if i < 0:
            out.append(Mismatch(f.name, "missing", str(f.type), ""))
            continue
        a = actual.field(i)
        if not widens(a.type, f.type):
            out.append(Mismatch(f.name, "type", str(f.type), str(a.type)))
        elif a.nullable and not f.nullable:
            out.append(Mismatch(f.name, "nullability", "non-null", "nullable"))
    return out


@dataclass
class ScanSnapshot:
    """A source's snapshot as a scan: what a source's `_native` returns."""

    version: int
    scan: Scan
    facts: list[Fact] = field(default_factory=list)
