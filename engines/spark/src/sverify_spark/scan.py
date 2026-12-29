"""Spark reads a `sverify._scan.Scan` (#173, native scans N5 and N12): the
descriptor's Parquet files as a DataFrame on the session, without the table
passing through Arrow in the driver.

Route A of the design note (section 3.4), with public API that classic and Spark
Connect sessions share: one `spark.read.schema(...).parquet(...)` over each run
of files, in a schema built from the descriptor alone, so the driver opens no
data file and the files can sit anywhere the session reads (a local disk, a
cluster's shared filesystem, `s3://`). The schema names each column as the
files do: by Parquet field id for Iceberg and Delta's column mapping by id
(`parquet.field.id`, which Spark follows on a session with `FIELD_IDS` on, as
`SPARK_CONF` has it), by the table's physical names for Delta's mapping by name,
else by name. A column a file lacks is NULL. Each column is read at the table's
own width and cast to the type the Arrow route gives it afterwards. Spark reads
the files at those types and does not compare them with each file's own: a
file column `Scan.widens` refuses can read as other values without raising
(`spark-parquet-read-widths`). The read rests on `Scan`'s precondition, that
each file stores each column at its type or one that widens to it, which Delta's
and Iceberg's protocols meet (ruling 420).

Partition values are constants from the log (`Scan.partitions`), the positions
a file lost are dropped by `_metadata.row_index`, and equality deletes are a
null-safe left join. The session reads with its own identity and settings: the
source's `Storage` never reaches it (ruling 4), so a session reads `s3://` only
where it is configured to (`spark.hadoop.fs.s3.impl`, and the store's
credentials, as for any of its reads).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import pyarrow as pa
import pyarrow.compute as pc

from sverify.engines import Scan
from sverify.engines import UnsupportedError as Unsupported
from sverify.engines.parts import fresh
from sverify_spark.dialect import SPARK, col
from sverify_spark.engine import arrow_type, spark_type

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession
    from pyspark.sql.types import DataType, StructType

    from sverify.engines import EqualityDelete

FIELD_IDS = "spark.sql.parquet.fieldId.read.enabled"
"""The session setting under which Spark's Parquet reader finds a column by
field id. Spark reads it from the session's conf when the plan runs, so it
cannot be scoped to one read: a reader option of that name is not seen."""
IGNORE_MISSING_IDS = "spark.sql.parquet.fieldId.read.ignoreMissing"
"""With it on, a file without field ids reads as NULLs instead of raising."""

POSITIONS_IN_PLAN = 10_000
"""Deleted positions of one file up to this many go into the plan as a literal
list; above it they are a DataFrame the file's rows are anti-joined with, so a
large deletion vector does not bloat a plan (sent over gRPC on Spark Connect)."""


def is_connect(spark: Any) -> bool:
    """Whether `spark` is a Spark Connect client (it has no JVM and does not see
    the server's filesystem)."""
    return type(spark).__module__.startswith("pyspark.sql.connect")


def shares_filesystem(spark: Any) -> bool:
    """Whether the driver and the session share a filesystem, as far as the
    session says: a classic session with a `local` master. A Connect client
    cannot say, and a cluster master is not local."""
    if is_connect(spark):
        return False
    return str(spark.sparkContext.master).startswith("local")


def reads(spark: Any, scan: Scan) -> bool:
    """Whether `spark` reads the scan's files itself. A scan by field id needs
    `FIELD_IDS` on. Then local files: where the session shares the driver's
    filesystem. Files in an object store: a Connect or cluster session reads
    them as it is configured to; a local session where it has a filesystem for
    each scheme (no file is opened to decide), else the scan stays on the Arrow
    route."""
    if _needs_ids(scan) and not by_id(spark):
        return False
    if scan.local():
        return shares_filesystem(spark)
    return not shares_filesystem(spark) or _has_filesystems(spark, scan)


def _needs_ids(scan: Scan) -> bool:
    """Whether some file of the scan is read by field id: its data files, or
    an equality delete file."""
    return scan.field_ids is not None or bool(scan.equality)


POSITIONS_IN_PLANS = 100_000
"""Deleted positions of a scan up to this many in all go into the plan, on a
session that doesn't share the driver's filesystem. As int64 literals of the
plan Spark Connect sends over gRPC that is an estimated 1 to 2 MB, at 10 to 20
bytes a literal (ruling 445, amendment A)."""

_POSITIONS_OFF_DRIVER = (
    "its deleted positions don't fit in the plan, and a Spark cluster or Spark Connect "
    "session reads no table through the driver: read it on a local Spark session, or "
    "compact the table so it has fewer deleted rows"
)


def positions_off_driver(spark: Any, scan: Scan) -> str | None:
    """Why `spark` doesn't read the scan, if the session doesn't share the
    driver's filesystem and the scan's deleted positions would reach it as a
    table built in the driver: more than `POSITIONS_IN_PLAN` in one file, or
    more than `POSITIONS_IN_PLANS` in all (ruling 445, P2 and amendment A).
    Fewer go into the plan as literals. None where it reads it."""
    if scan.deleted is None or scan.deleted.num_rows == 0 or shares_filesystem(spark):
        return None
    counts = pc.call_function("value_counts", [scan.deleted.column("file")]).field("counts")
    most = pc.call_function("max", [counts]).as_py()
    if scan.deleted.num_rows <= POSITIONS_IN_PLANS and most <= POSITIONS_IN_PLAN:
        return None
    return _POSITIONS_OFF_DRIVER


def by_id(spark: Any) -> bool:
    """Whether the session's Parquet reader finds columns by field id, and
    raises on a file without field ids: `FIELD_IDS` on and `IGNORE_MISSING_IDS`
    off (with it on, such a file reads as NULLs; spark-parquet-field-ids)."""

    def on(key: str) -> bool:
        return str(spark.conf.get(key, "false")).strip().lower() == "true"

    return on(FIELD_IDS) and not on(IGNORE_MISSING_IDS)


def why_not(spark: Any, scan: Scan) -> str | None:
    """The setting a session that shares the driver's filesystem lacks to read
    the scan itself, None where it reads it or the reason is not a setting."""
    if scan.where is not None:
        return None
    if _needs_ids(scan) and not by_id(spark):
        return f"{FIELD_IDS} on and {IGNORE_MISSING_IDS} off"
    if not scan.local() and not _has_filesystems(spark, scan):
        return "a Hadoop filesystem for the files' scheme (spark.hadoop.fs.<scheme>.impl)"
    return None


def _has_filesystems(spark: Any, scan: Scan) -> bool:
    """Whether a classic session has a Hadoop filesystem for every scheme of
    the scan's files (`s3` needs `spark.hadoop.fs.s3.impl`, `s3a` hadoop-aws)."""
    files = (*scan.files, *(e.file for e in scan.equality))
    schemes = {urlparse(f).scheme for f in files if Scan.local_path(f) is None}
    conf = spark._jsparkSession.sessionState().newHadoopConf()
    fs = spark._jvm.org.apache.hadoop.fs.FileSystem
    try:
        for s in schemes:
            fs.getFileSystemClass(s, conf)
    except Exception:  # py4j's error for Hadoop's UnsupportedFileSystemException
        return False
    return True


def spark_scan(spark: Any, scan: Scan) -> DataFrame:
    """The scan's rows as a DataFrame of `spark_type` columns. A scan with a
    `where` is refused: a source's `where` is DuckDB SQL, not Spark's. A scan
    by field id on a session without `FIELD_IDS`, and a session with no Hadoop
    filesystem for the files' scheme, raise `Unsupported` naming the setting
    that is missing (ruling 413)."""
    try:
        df = _scan(spark, scan)
        if is_connect(spark):
            df.schema  # noqa: B018  # Connect resolves the files only when asked
    except Exception as e:
        if (scheme := _missing_filesystem(e)) is None:
            raise
        raise Unsupported(
            f"{scan.origin}: the Spark session has no filesystem for `{scheme}://`; give it one "
            f"with `spark.hadoop.fs.{scheme}.impl` (for S3, "
            "`org.apache.hadoop.fs.s3a.S3AFileSystem` from hadoop-aws), with the store's "
            "endpoint and credentials"
        ) from e
    return df


def narrowed(scan: Scan, kept: Sequence[int]) -> Scan:
    """The scan with only the columns `kept` of its schema, by position, among
    them every column an equality delete compares."""
    schema = pa.schema([scan.schema.field(i) for i in kept])
    rows = scan.partitions
    if rows is not None:
        rows = rows.select(
            [rows.column_names[0], *(c for c in scan.partition_columns() if c in schema.names)]
        )
    return replace(
        scan,
        schema=schema,
        field_ids=scan.field_ids and tuple(scan.field_ids[i] for i in kept),
        physical=scan.physical and tuple(scan.physical[i] for i in kept),
        partitions=rows,
    )


def _missing_filesystem(e: BaseException) -> str | None:
    """The scheme Hadoop has no filesystem for, if that is what `e` says."""
    m = re.search(r'No FileSystem for scheme "?([A-Za-z][\w+.-]*)', str(e))
    return m.group(1) if m else None


def literal_path(path: str) -> str:
    """`path` as Hadoop's glob reads it literally: a folder or file named with `[`, `*`,
    `?` or `{` is not a pattern, which would read the files of every name it matches
    (#4321, #6338)."""
    return re.sub(r"([\\\[\]{}*?])", r"\\\1", path)


def _scan(spark: Any, scan: Scan) -> DataFrame:
    from pyspark.sql import functions as F

    if scan.where is not None:
        raise Unsupported(f"{scan.origin}: a `where` is DuckDB SQL, which Spark does not read")
    if positions_off_driver(spark, scan) is not None:
        raise Unsupported(f"{scan.origin}: " + _POSITIONS_OFF_DRIVER)
    if _needs_ids(scan) and not by_id(spark):
        raise Unsupported(
            f"{scan.origin}: its files are read by Parquet field id, which Spark does only "
            f"with {FIELD_IDS} on and {IGNORE_MISSING_IDS} off: "
            f'`spark.conf.set("{FIELD_IDS}", "true")`'
        )
    names = scan.schema.names
    types = {f.name: spark_type(f.type) for f in scan.schema}
    if not scan.files:
        empty = ", ".join(f"{SPARK.quote(n)} {types[n]}" for n in names)
        return spark.createDataFrame([], empty)
    deleted = scan.deleted_by_file()
    constant = scan.partition_columns()
    values = scan.partition_values()
    schema, physical = _read_schema(scan, constant)
    file, at = (fresh(f"__sverify_{c}", names) for c in ("file", "pos"))
    pieces = []
    for files in scan.runs():
        # The file is tagged with the descriptor's own string: no match between
        # it and the URI the session reports (`s3a://`, percent-encoding, `file:`
        # with one or three slashes) can fail silently. A file an equality
        # delete applies to is read alone, so the tag names it.
        tag = F.lit(files[0] if len(files) == 1 else None).cast("string")
        df = (
            spark.read.schema(schema)
            .parquet(*map(literal_path, files))
            .select(
                tag.alias(file),
                F.col("_metadata.row_index").alias(at),
                *(col(p).alias(c) for c, p in physical.items()),
            )
        )
        if files[0] in deleted:
            gone = deleted[files[0]]
            if len(gone) <= POSITIONS_IN_PLAN:
                df = df.filter(~F.col(at).isin(gone))
            else:
                pos = spark.createDataFrame(pa.table({"p": pa.array(gone, pa.int64())}))
                df = df.join(pos, df[at] == pos["p"], "left_anti")
        here = dict(zip(constant, values.get(files[0], ()), strict=False))
        pieces.append(
            df.select(
                F.col(file),
                *(
                    (
                        # nullable, as every column of the Arrow route is
                        F.when(F.col(at).isNotNull(), F.lit(here[c])) if c in here else col(c)
                    )
                    .cast(types[c])
                    .alias(c)
                    for c in names
                ),
            )
        )
    out = pieces[0]
    for p in pieces[1:]:
        out = out.unionAll(p)
    for e in scan.equality:
        out = _equality(spark, out, e, scan.schema, types, file)
    out = out.drop(file)
    # Doubles are read raw, as on the Arrow route: canon applies only where values
    # meet as keys (D31, ruling 411). `nanvl(x, x)` is `x`, through which Spark
    # pushes no filter to the Parquet statistics, which leave NaN out (the
    # Spark side of docs/upstream/bugs/DD-4.json): on a bare column, `x > 100.0`
    # skips a row group whose only value above 100 is a NaN.
    doubles = [f.name for f in scan.schema if pa.types.is_floating(f.type)]
    return out.select(
        *(F.nanvl(col(c), col(c)).alias(c) if c in doubles else col(c) for c in names)
    )


def _read_schema(scan: Scan, constant: list[str]) -> tuple[StructType, dict[str, str]]:
    """The schema the files are read in, from the descriptor alone: each
    column the files hold under its name there, at the table's width, with
    its field id; and `{logical: name in that schema}`."""
    from pyspark.sql.types import StructField, StructType

    ids = scan.field_ids or (None,) * len(scan.schema)
    stored = scan.physical or scan.schema.names
    fields, physical = [], {}
    for f, name, i in zip(scan.schema, stored, ids, strict=True):
        if f.name in constant:
            continue
        meta = {} if i is None else {"parquet.field.id": i}
        fields.append(StructField(name, _read_type(f.type), True, meta))
        physical[f.name] = name
    return StructType(fields), physical


def _read_type(t: pa.DataType) -> DataType:
    """The Spark type a file column is read as for a table column of type `t`:
    the table's own width, so Spark's reader widens a narrower file column and
    refuses a wider one (an `int64` file column of an `int32` table)."""
    from pyspark.sql import types as T
    from pyspark.sql.pandas.types import from_arrow_type

    types = pa.types
    if types.is_uint64(t):
        # Spark's reader reads an unsigned 64-bit column as DECIMAL(20,0); as
        # BIGINT it wraps 2^64-1 to -1 (spark-parquet-read-widths). The cast to
        # BIGINT then raises past 64 bits, as the Arrow route does.
        return T.DecimalType(20, 0)
    if types.is_integer(t):
        width = t.bit_width + (1 if types.is_unsigned_integer(t) else 0)
        return (
            T.ByteType()
            if width <= 8
            else T.ShortType()
            if width <= 16
            else T.IntegerType()
            if width <= 32
            else T.LongType()
        )
    if types.is_float32(t):
        return T.FloatType()
    if types.is_list(t) or types.is_large_list(t):
        return T.ArrayType(_read_type(t.value_type))
    if types.is_map(t):
        return T.MapType(_read_type(t.key_type), _read_type(t.item_type))
    return from_arrow_type(arrow_type(t))


def _equality(
    spark: SparkSession,
    df: DataFrame,
    e: EqualityDelete,
    table: pa.Schema,
    types: dict[str, str],
    file: str,
) -> DataFrame:
    """Rows of `e.applies_to` (by their file, the column `file`) that match a row of
    the delete file on `e.columns` (NULLs equal) leave. The delete file is read by
    field id."""
    from pyspark.sql import functions as F
    from pyspark.sql.types import StructField, StructType

    hit = fresh("__sverify_hit", table.names)
    key = [fresh(f"__d_{n}", table.names) for n in range(len(e.columns))]
    schema = StructType(
        [
            StructField(key[n], _read_type(table.field(c).type), True, {"parquet.field.id": i})
            for n, (i, c) in enumerate(zip(e.ids, e.columns, strict=True))
        ]
    )
    keys = spark.read.schema(schema).parquet(literal_path(e.file))
    keys = keys.select(
        *(F.col(k).cast(types[c]).alias(k) for k, c in zip(key, e.columns, strict=True))
    ).dropDuplicates()
    keys = keys.withColumn(hit, F.lit(True))
    same: Any = None
    for k, c in zip(key, e.columns, strict=True):
        eq = col(c).eqNullSafe(F.col(k))
        same = eq if same is None else same & eq
    joined = df.join(keys, same, "left")
    # A run of several unaffected files has no file tag: NULL is not in the list.
    applies = F.coalesce(F.col(file).isin(list(e.applies_to)), F.lit(False))
    gone = applies & F.col(hit).isNotNull()
    return joined.filter(~gone).drop(hit, *key)
