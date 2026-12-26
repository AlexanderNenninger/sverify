"""Tables DuckDB reads or holds itself (#173): Parquet files, and tables
it keeps between calls.

Internal: not part of sverify's public API.

A `Native` table is one that DuckDB reads where it is, instead of an Arrow
table handed to it. A connection holds one like an Arrow table
(`sverify.engine.Connection.get`); DuckDB attaches it to the cursor that
runs a plan (`attach`), and every other consumer reads it into Arrow
(`to_arrow`). There are two kinds: a `Scan` of Parquet files, and a
`Resident` table in the process's database (`sverify._duckdb`).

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
import uuid
import weakref
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote, urlparse

import pyarrow as pa

from sverify import _duckdb

if TYPE_CHECKING:
    import duckdb

    from sverify.contracts import Fact
    from sverify.io._storage import Storage


def local_path(uri: str) -> str | None:
    """The local path a table location or file URI names, or None for
    object stores, and for a `file:` URI on another host outside Windows
    (which reads that host as a UNC share)."""
    parsed = urlparse(uri)
    if parsed.scheme == "file":
        path = file_uri_path(uri)
        if path.startswith("//") and os.name != "nt":
            return None
        return os.path.abspath(path)
    if parsed.scheme == "" or (len(parsed.scheme) == 1 and os.name == "nt"):
        return os.path.abspath(uri)
    return None


#: A Windows drive: `C:`, alone or before a slash of either kind.
_DRIVE = re.compile(r"^[A-Za-z]:(?:[\\/]|$)")


def file_uri_path(uri: str) -> str:
    """The path of a `file:` URI, on any platform's rules: `file:///tmp/t` is
    `/tmp/t`, `file:///C:/t` is `C:/t`, and `file://C:/t` or `file://C:\\t`
    (pyarrow and pyiceberg accept a drive in the host, as an f-string of a
    Windows path writes it) is `C:/t` or `C:\\t`. Another host is a UNC
    share (`//server/share/t`)."""
    parsed = urlparse(uri)
    path = unquote(parsed.path)
    host = unquote(parsed.netloc)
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


class Resident(Native):
    """A table DuckDB holds between calls, in the main schema of the
    process's database (`sverify._duckdb`), such as a view's state. An
    operation on it makes a new one, except that a refresh updates a view's
    state in place (`sverify._state.DuckDBStore.apply`). Its table is dropped
    once nothing refers to the `Resident`.

    Attributes:
        name: The table's (or view's) name in the main schema.
        schema: Its schema, as DuckDB gives it to Arrow.
        kind: `"TABLE"`, or `"VIEW"` for a view of other residents, which
            it keeps alive (`reads`).
    """

    def __init__(
        self,
        name: str,
        schema: pa.Schema,
        kind: str = "TABLE",
        reads: tuple[Resident, ...] = (),
    ):
        self.name, self.schema, self.kind, self.reads = name, schema, kind, reads
        weakref.finalize(self, _duckdb.forget, name, kind)

    @staticmethod
    def new_name() -> str:
        return f"__sverify_resident_{uuid.uuid4().hex}"

    @property
    def ref(self) -> str:
        """The table's qualified name, for SQL."""
        return f"main.{_q(self.name)}"

    def attach(
        self, db: duckdb.DuckDBPyConnection, name: str, *, table: bool = False
    ) -> Callable[[], None]:
        kind = "TABLE" if table else "VIEW"
        db.execute(f"CREATE OR REPLACE TEMP {kind} {_q(name)} AS SELECT * FROM {self.ref}")

        def drop() -> None:
            db.execute(f"DROP {kind} IF EXISTS {_q(name)}")

        return drop

    def to_arrow(self) -> pa.Table:
        db = _duckdb.cursor()
        try:
            return db.sql(f"SELECT * FROM {self.ref}").to_arrow_table().cast(self.schema)
        finally:
            db.close()

    def __repr__(self) -> str:
        return f"Resident({self.name!r}, {self.kind})"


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
        of old versions); a file in an object store is not looked up."""
        return all(os.path.exists(f) for f in self.files if local_path(f) is not None)

    def local(self) -> bool:
        """Whether every file the scan reads, data and equality-delete files
        both, is a local path, with no object store's options."""
        files = (*self.files, *(e.file for e in self.equality))
        return self.storage is None and all(local_path(f) is not None for f in files)

    @staticmethod
    def local_path(uri: str) -> str | None:
        """The local path a table location or file URI names, or None for
        object stores (`file:` URIs on another host included, outside Windows)."""
        return local_path(uri)

    @staticmethod
    def widens(actual: pa.DataType, expected: pa.DataType) -> bool:
        """Whether a file's column of type `actual` is read as the schema's
        `expected` by every engine without changing a value: the same type, a
        signed integer to a wider one, `float32` to `float64`, a decimal to a
        greater precision at the same scale, a list whose element widens, or
        one string, binary or list type to another of its family."""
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
    amendment A)."""
    types = pa.types
    if actual == expected:
        return True
    if types.is_signed_integer(actual) and types.is_signed_integer(expected):
        return actual.bit_width < expected.bit_width
    if types.is_float32(actual) and types.is_float64(expected):
        return True
    if types.is_decimal(actual) and types.is_decimal(expected):
        return actual.scale == expected.scale and actual.precision <= expected.precision
    if _is_list(actual) and _is_list(expected):
        return widens(actual.value_type, expected.value_type)
    return any(family(actual) and family(expected) for family in (_is_text, _is_binary))


def _is_text(t: pa.DataType) -> bool:
    return pa.types.is_string(t) or pa.types.is_large_string(t) or pa.types.is_string_view(t)


def _is_binary(t: pa.DataType) -> bool:
    return pa.types.is_binary(t) or pa.types.is_large_binary(t) or pa.types.is_binary_view(t)


def _is_list(t: pa.DataType) -> bool:
    return pa.types.is_list(t) or pa.types.is_large_list(t)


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
