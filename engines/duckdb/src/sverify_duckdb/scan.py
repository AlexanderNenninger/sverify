"""DuckDB reads a `sverify._scan.Scan` (#173): the descriptor's files as a
`read_parquet` view or table in a connection.

`Scan` is plain data. This module is the DuckDB engine's one function from a
descriptor to its scan (the Polars and Spark plugins own theirs), and holds the
SQL that does it. The files are read by column name, by physical name or by field
id (`Scan.physical`, `Scan.field_ids`); a column no file has is NULL, and every
column is cast to the type DuckDB gives the schema's Arrow type, so a plan sees
the types it sees on the Arrow table of the same rows. The partition columns come
from the descriptor's `partitions`, a small table joined on the file name.
"""

from __future__ import annotations

import functools
import gc
import hashlib
import re
import threading
import uuid
from collections.abc import Callable, Iterable, Sequence
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import pyarrow as pa

from sverify.engines import Native, Scan
from sverify.engines import UnsupportedError as Unsupported
from sverify.engines.parts import fresh, holding, to_schema
from sverify_duckdb import database
from sverify_duckdb.database import _q

if TYPE_CHECKING:
    import duckdb
else:
    from sverify_duckdb.database import lazy as duckdb

if TYPE_CHECKING:
    from sverify.engines import EqualityDelete


#: The option names of `Storage` (delta-rs's) and the fields of DuckDB's S3 secret: the one
#: table from a storage option to this engine.
S3_SECRET = {
    "AWS_ACCESS_KEY_ID": "KEY_ID",
    "AWS_SECRET_ACCESS_KEY": "SECRET",
    "AWS_SESSION_TOKEN": "SESSION_TOKEN",
    "AWS_REGION": "REGION",
}

ROW_NUMBER = "file_row_number"
"""The column in which `read_parquet` numbers a file's rows. It takes no other
name, so a file that has such a column itself is read under names of ours."""


def lit(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def attach_scan(
    scan: Scan,
    db: duckdb.DuckDBPyConnection,
    name: str,
    *,
    table: bool = False,
    positions: tuple[str, str] | None = None,
    shared: bool = True,
) -> Callable[[], None]:
    """Make `name` a temporary view of the scan's rows in `db`, or with `table`
    a temporary table holding them (whose `rowid` numbers the rows in file
    order: the files' order in `scan.files`, then each row's place in its file,
    which a table made from a join or an anti join is ordered by, since DuckDB
    inserts such rows in any order, #6109). `positions` names two more columns,
    none of the scan's: each row's file and its position there. Returns the function
    that drops it again."""
    tag = uuid.uuid4().hex
    deleted, parts = f"__sverify_deleted_{tag}", f"__sverify_partitions_{tag}"
    registered = []
    if scan.deleted is not None:
        registered.append((deleted, scan.deleted))
    if scan.partitions is not None:
        registered.append((parts, scan.partitions))
    for n, t in registered:
        db.register(n, t)
    kind = "TABLE" if table else "VIEW"
    secret = (
        attach_secret(db, scan, f"__sverify_s3_{tag}", claim=shared)
        if scan.storage is not None
        else None
    )

    def unregister() -> None:
        for n, _ in registered:
            db.unregister(n)
        if secret is not None:
            try:
                db.execute(f"DROP TEMPORARY SECRET IF EXISTS {secret}")
            finally:
                _release(secret)

    try:
        if (
            table
            and positions is None
            and (scan.deleted is not None or scan.partitions is not None or scan.equality)
        ):
            sql = _in_file_order(
                scan,
                scan_sql(
                    scan, db, deleted, parts, (f"__sverify_file_{tag}", f"__sverify_pos_{tag}")
                ),
                tag,
            )
        else:
            sql = scan_sql(scan, db, deleted, parts, positions)
        db.execute(f"CREATE OR REPLACE TEMP {kind} {_q(name)} AS {sql}")
    except BaseException:
        unregister()
        raise

    def drop() -> None:
        try:
            db.execute(f"DROP {kind} IF EXISTS {_q(name)}")
        finally:
            unregister()

    return drop


def _in_file_order(scan: Scan, sql: str, tag: str) -> str:
    """`sql`, a scan numbered with its `positions` columns, without them and in the
    order of `scan.files`, then of each file's rows."""
    file, pos = f"__sverify_file_{tag}", f"__sverify_pos_{tag}"
    files = "[" + ", ".join(map(lit, scan.files)) + "]"
    return (
        f"SELECT * EXCLUDE ({file}, {pos}) FROM ({sql}) "
        f"ORDER BY list_position({files}, {file}), {pos}"
    )


def _store_scheme(uri: str) -> str:
    return urlparse(uri).scheme


def readable_here(options: dict[str, str]) -> bool:
    """Whether DuckDB can read an S3 table opened with `options`: `httpfs` loads,
    and the default credential chain (no explicit key) has the `aws` extension.
    Sverify installs nothing. The answer is cached for the process: an extension
    installed later in the same process is seen at the next start."""
    return _loadable("httpfs") and ("AWS_ACCESS_KEY_ID" in options or _loadable("aws"))


def reaches(scan: Scan) -> bool:
    """Whether DuckDB reaches the scan's files, data and equality-delete files
    both: local ones, or files in S3 where `readable_here` says so for the
    scan's storage options."""
    if scan.storage is None:
        return True
    files = (*scan.files, *(e.file for e in scan.equality))
    schemes = {_store_scheme(f) for f in files} - {"", "file"}
    return schemes <= {"s3"} and readable_here(scan.storage.options())


def attach(
    native: Native, db: duckdb.DuckDBPyConnection, name: str, **kw: Any
) -> Callable[[], None]:
    """`native` as a view in `db` (`Native.attach`), a `Scan` by `attach_scan`."""
    if isinstance(native, Scan):
        return attach_scan(native, db, name, **kw)
    return native.attach(db, name, **kw)


@functools.cache
def _loadable(extension: str) -> bool:
    db = duckdb.connect()
    try:
        db.execute(f"LOAD {extension}")
        return True
    except duckdb.Error:
        return False
    finally:
        db.close()


#: The secrets of the database that attached scans hold, by name: the scope, the scan's
#: `Storage` and the credentials' digest. A DuckDB secret belongs to the database, and for
#: a path DuckDB takes the secret of the longest scope that matches it, and of two with one
#: scope the same one every time, by its name (#6238). Scans whose scopes are one prefix of
#: the other, and whose credentials differ, are never attached at once.
_HELD: dict[str, tuple[str, object, str]] = {}
#: Reentrant: a garbage collection can run a connection's finalizer, which releases, in the
#: thread that holds it.
_HELD_LOCK = threading.RLock()


def _conflict(scope: str, storage: object, digest: str) -> str | None:
    """The scope of a held secret that contains `scope` or lies in it, with other
    credentials of another `Storage`, or None."""
    for other, owner, held in list(_HELD.values()):
        overlaps = scope.startswith(other) or other.startswith(scope)
        if overlaps and held != digest and owner is not storage:
            return other
    return None


@holding(lambda *_: _HELD_LOCK)
def _claim(secret: str, scope: str, storage: object, credentials: object) -> None:
    """Hold `scope` under `secret`, or refuse if a scan that is attached holds a scope
    that contains it or that it contains, with other credentials. Scans that share one
    `Storage` share its credentials, though its function may return new ones each time.
    A connection that was forgotten holds its scans until Python collects it, so a
    conflict is looked at again after one collection."""
    digest = hashlib.sha256(repr(credentials).encode()).hexdigest()
    other = _conflict(scope, storage, digest)
    if other is not None:
        gc.collect()
        other = _conflict(scope, storage, digest)
    if other is not None:
        raise RuntimeError(
            f"another read of {other} is using other S3 credentials for a directory that "
            f"contains {scope} or lies in it, and DuckDB would give one read the "
            "other's: wait until that read ends, or read it with one set of credentials"
        )
    _HELD[secret] = (scope, storage, digest)


@holding(lambda _: _HELD_LOCK)
def _release(secret: str) -> None:
    _HELD.pop(secret, None)


def attach_secret(
    db: duckdb.DuckDBPyConnection, scan: Scan, name: str, *, claim: bool = True
) -> str | None:
    """A temporary, in-memory DuckDB secret `name` in `db` for the S3 prefix of
    the scan's files, from the scan's `storage` as it is now, or None where its
    files are local. The values are bound, never written into SQL text. The
    secret exists as long as the view `attach_scan` makes, which drops it."""
    assert scan.storage is not None
    files = (*scan.files, *(e.file for e in scan.equality))
    schemes = {_store_scheme(f) for f in files} - {"", "file"}
    if not schemes:
        return None
    if schemes != {"s3"}:
        raise ValueError(f"DuckDB reads s3:// files here, not {sorted(schemes)}")
    options = scan.storage.options()
    for ext in ("httpfs", *(() if "AWS_ACCESS_KEY_ID" in options else ("aws",))):
        try:
            db.execute(f"LOAD {ext}")
        except duckdb.Error as e:
            raise RuntimeError(
                f"DuckDB needs its `{ext}` extension to read an object store: run "
                f"`INSTALL {ext}` (sverify installs nothing)"
            ) from e
    fields: dict[str, str | bool] = {S3_SECRET[k]: v for k, v in options.items() if k in S3_SECRET}
    endpoint = options.get("AWS_ENDPOINT_URL")
    if endpoint:
        parsed = urlparse(endpoint)
        fields["ENDPOINT"] = parsed.netloc or parsed.path
        fields["USE_SSL"] = parsed.scheme != "http" and not _truthy(options, "AWS_ALLOW_HTTP")
        fields["URL_STYLE"] = "path"
    chain = "KEY_ID" not in fields
    # DuckDB looks a secret up by the pattern it lists and by each key it opens.
    scope = _prefix((*files, *map(_exact, files)))
    if claim:
        _claim(name, scope, scan.storage, "credential_chain" if chain else fields)
    try:
        if chain:
            db.execute(
                f"CREATE OR REPLACE TEMPORARY SECRET {name} "
                "(TYPE s3, PROVIDER credential_chain, SCOPE ?)",
                [scope],
            )
        else:
            columns = ", ".join(f"{n} ?" for n in fields)
            db.execute(
                f"CREATE OR REPLACE TEMPORARY SECRET {name} (TYPE s3, SCOPE ?, {columns})",
                [scope, *fields.values()],
            )
    except BaseException:
        _release(name)
        raise
    return name


def _truthy(options: dict[str, str], key: str) -> bool:
    return options.get(key, "").lower() == "true"


def _prefix(files: tuple[str, ...]) -> str:
    """The longest directory prefix the files share."""
    parts = [f.split("/") for f in files]
    common = parts[0][:-1]
    for p in parts[1:]:
        while common and p[: len(common)] != common:
            common.pop()
    return "/".join(common) + "/"


def read_scan(scan: Scan) -> pa.Table:
    """The scan's rows as an Arrow table in its schema, read with the session's time zone
    UTC, as a `where` is on every path (ruling 581, #5677)."""
    db = duckdb.connect()
    try:
        db.execute("SET TimeZone = 'UTC'")
        attach_scan(scan, db, "t", shared=False)
        return to_schema(db.sql("SELECT * FROM t").to_arrow_table(), scan.schema)
    finally:
        db.close()


def _exact(file: str) -> str:
    """The pattern that matches only `file`: DuckDB reads `*`, `?` and `[` in a name as one.
    A backslash escapes them in an object's key. A local path with a backslash is taken as
    it is, and without one a character is escaped as a set of one. A local path with both
    stays a pattern: DuckDB takes the backslash for `/` there."""
    if Scan.local_path(file) is None:
        return re.sub(r"[*?[\\]", r"\\\g<0>", file)
    return file if "\\" in file else re.sub(r"[*?[]", r"[\g<0>]", file)


def scan_sql(
    scan: Scan,
    db: duckdb.DuckDBPyConnection,
    deleted: str,
    partitions: str,
    positions: tuple[str, str] | None = None,
) -> str:
    """The SELECT over the scan's files: `deleted` names the registered table of
    deleted positions, `partitions` that of the partition values."""
    types = duckdb_types(scan.schema)
    names = scan.schema.names
    if not scan.files:
        cols = ", ".join(f"CAST(NULL AS {t}) AS {_q(c)}" for c, t in zip(names, types, strict=True))
        if positions:
            file, pos = map(_q, positions)
            cols += f", CAST(NULL AS VARCHAR) AS {file}, CAST(NULL AS BIGINT) AS {pos}"
        return f"SELECT {cols} WHERE FALSE"
    files = "[" + ", ".join(lit(_exact(f)) for f in scan.files) + "]"
    constant = set(scan.partition_columns())
    stored = scan.physical or tuple(names)
    path = fresh("__sverify_filename", [*names, *stored])
    # An equality delete names the row and its partition values inside an `EXISTS`, where
    # a struct or map column of the delete file would hide a table alias of its name (#6604).
    row, part = (fresh(a, names) for a in ("__sverify_s", "__sverify_p"))
    numbered = scan.deleted is not None or positions is not None
    # The names the reader gives the files' columns.
    if numbered and any(n.lower() == ROW_NUMBER for n in (*names, *stored)):
        read = tuple(f"c{i}" for i in range(len(names)))
    else:
        read = stored if scan.field_ids is None else tuple(names)
    if scan.field_ids is None and read == stored:
        options = "union_by_name = true"
    else:
        # By field id, or by the name in the files: a column a file lacks is
        # NULL, and a type a file has that DuckDB cannot read as the schema's raises.
        by = map(lit, stored) if scan.field_ids is None else scan.field_ids
        options = parquet_schema(
            [
                (key, as_, t)
                for key, as_, c, t in zip(by, read, names, types, strict=True)
                if c not in constant
            ]
        )
        if scan.field_ids is not None:
            _refuse_without_ids(scan, db)
    # Parquet writers leave NaN out of a double's min/max, which DuckDB trusts by
    # default (docs/upstream/bugs/DD-4.json): `can_have_nan` makes it not.
    options += ", can_have_nan = true"
    if numbered or scan.equality or constant:
        options += f", filename = {lit(path)}"
    if numbered:
        options += f", {ROW_NUMBER} = true"
    source = read_parquet(files, options)
    present = {r[0] for r in database.fetched(db, f"DESCRIBE SELECT * FROM {source}")}
    # Each column's value, as the scan's rows have it: the partition's, the
    # file's by its physical name, or NULL. An equality delete reads these.
    values = {}
    for i, (f, t) in enumerate(zip(scan.schema, types, strict=True)):
        if f.name in constant:
            values[f.name] = _column(t, f"{part}.{_q(f.name)}", True)
        else:
            values[f.name] = _column(t, f"{row}.{_q(read[i])}", read[i] in present)
    select = ", ".join(f"{v} AS {_q(n)}" for n, v in values.items())
    if positions:
        file, pos = map(_q, positions)
        select += f", {row}.{path} AS {file}, {row}.{ROW_NUMBER} AS {pos}"
    sql = f"SELECT {select} FROM {source} {row}"
    if constant:
        assert scan.partitions is not None
        file_name = _q(scan.partitions.column_names[0])
        sql += f" LEFT JOIN {partitions} {part} ON {part}.{file_name} = {row}.{path}"
    conds = []
    if scan.deleted is not None:
        conds.append(
            f"NOT EXISTS (SELECT 1 FROM {deleted} d"
            f" WHERE d.file = {row}.{path} AND d.pos = {row}.{ROW_NUMBER})"
        )
    for e in scan.equality:
        conds.append(_equality(e, scan.schema, types, values, f"{row}.{path}"))
    if conds:
        sql += " WHERE " + " AND ".join(conds)
    if scan.where is not None:
        sql = f"SELECT * FROM ({sql}) WHERE {scan.where}"
    return sql


def read_parquet(files: str, *options: str) -> str:
    """The call that reads `files` (SQL: a literal or a list) with `options`, every one of
    this package. By default DuckDB takes a folder `name=value` anywhere in a path for a
    partition, whose value hides the file's own column of that name (`duckdb-hive-folders`,
    #7123). A scan has its partition values from the table's log."""
    return f"read_parquet({', '.join([files, *options, 'hive_partitioning = false'])})"


def parquet_schema(columns: Iterable[tuple[int | str, str, str]]) -> str:
    """`read_parquet`'s `schema`: for each column its field id or its name in the
    file (a SQL literal), the name to read it under, and its type."""
    fields = ", ".join(
        f"{key}: {{name: {lit(as_)}, type: {lit(t)}, default_value: NULL}}"
        for key, as_, t in columns
    )
    return f"schema = map {{{fields}}}"


def without_ids(scan: Scan, file: str) -> Unsupported:
    """The refusal of a scan by field id whose `file` has none (#5922)."""
    return Unsupported(
        f"{scan.origin}: {file} has no Parquet field ids, so its columns can't be matched to the "
        "table's. Rewrite the file, or, for an Iceberg table, set the property "
        "schema.name-mapping.default to the names its files use"
    )


def _refuse_without_ids(scan: Scan, db: duckdb.DuckDBPyConnection) -> None:
    """Refuse a scan by field id with a file that has none: `read_parquet`
    would give NULL in each of its columns (#5922)."""
    files = (*scan.files, *(e.file for e in scan.equality))
    every = "[" + ", ".join(lit(_exact(f)) for f in files) + "]"
    bare = db.execute(
        f"SELECT min(file_name) FROM (SELECT file_name FROM parquet_schema({every}) "
        "GROUP BY 1 HAVING count(field_id) = 0)"
    ).fetchall()[0][0]
    if bare is not None:
        raise without_ids(scan, bare)


def _equality(
    e: EqualityDelete, schema: pa.Schema, types: Sequence[str], values: dict[str, str], path: str
) -> str:
    """The condition that a row of the data files `e` applies to (its file is the
    column `path`) matches none of the delete file's rows on its columns (NULLs
    equal)."""
    by_name = dict(zip(schema.names, types, strict=True))
    fields = parquet_schema([(i, c, by_name[c]) for i, c in zip(e.ids, e.columns, strict=True)])
    same = " AND ".join(f"d.{_q(c)} IS NOT DISTINCT FROM {values[c]}" for c in e.columns)
    files = ", ".join(map(lit, e.applies_to))
    keys = read_parquet(lit(_exact(e.file)), fields, "can_have_nan = true")
    return f"NOT ({path} IN ({files}) AND EXISTS (SELECT 1 FROM {keys} d WHERE {same}))"


def _column(t: str, ref: str, present: bool) -> str:
    """A column as type `t` from the SQL reference `ref`, NULL where no file has
    it. Doubles are read raw, a zero's sign and a NaN's bits as the file holds
    them: canon applies only where values meet as keys (D31, ruling 411)."""
    if not present:
        return f"CAST(NULL AS {t})"
    return f"CAST({ref} AS {t})"


_TYPES: dict[bytes, tuple[str, ...]] = {}
"""`duckdb_types` by serialized schema, which has the fields' metadata too."""


def duckdb_types(schema: pa.Schema) -> tuple[str, ...]:
    """The DuckDB type of each column of an Arrow table with `schema`. DuckDB is
    asked once for each schema: a source's is needed at every refresh."""
    key = schema.serialize().to_pybytes()
    if (types := _TYPES.get(key)) is not None:
        return types
    with database.shared_cursor("sverify_duckdb.scan") as db:
        db.register("__sverify_schema", schema.empty_table())
        try:
            rows = db.execute("DESCRIBE __sverify_schema").fetchall()
        finally:
            db.unregister("__sverify_schema")
    if len(_TYPES) >= 256:
        _TYPES.clear()
    _TYPES[key] = types = tuple(r[1] for r in rows)
    return types
