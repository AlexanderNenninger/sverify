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
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import pyarrow as pa
import pyarrow.compute as pc

from sverify.engines import Scan
from sverify.engines import UnsupportedError as Unsupported
from sverify_spark.engine import arrow_type, spark_type

if TYPE_CHECKING:
    from pyspark.sql import DataFrame, SparkSession
    from pyspark.sql.types import DataType, StructType

    from sverify.engines import EqualityDelete

_FILE, _POS, _HIT = "__sverify_file", "__sverify_pos", "__sverify_hit"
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


def _missing_filesystem(e: BaseException) -> str | None:
    """The scheme Hadoop has no filesystem for, if that is what `e` says."""
    m = re.search(r'No FileSystem for scheme "?([A-Za-z][\w+.-]*)', str(e))
    return m.group(1) if m else None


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
        empty = ", ".join(f"`{n}` {types[n]}" for n in names)
        return spark.createDataFrame([], empty)
    deleted: dict[str, list[int]] = {}
    if scan.deleted is not None:
        for f, p in zip(
            scan.deleted.column("file").to_pylist(),
            scan.deleted.column("pos").to_pylist(),
            strict=True,
        ):
            deleted.setdefault(f, []).append(p)
    constant = _constant(scan)
    values = _partition_values(scan, constant)
    schema, physical = _read_schema(scan, constant)
    pieces = []
    for files in _runs(scan, deleted, values):
        # The file is tagged with the descriptor's own string: no match between
        # it and the URI the session reports (`s3a://`, percent-encoding, `file:`
        # with one or three slashes) can fail silently. A file an equality
        # delete applies to is read alone, so the tag names it.
        tag = F.lit(files[0] if len(files) == 1 else None).cast("string")
        df = (
            spark.read.schema(schema)
            .parquet(*files)
            .select(
                tag.alias(_FILE),
                F.col("_metadata.row_index").alias(_POS),
                *(F.col(f"`{p}`").alias(c) for c, p in physical.items()),
            )
        )
        if files[0] in deleted:
            gone = deleted[files[0]]
            if len(gone) <= POSITIONS_IN_PLAN:
                df = df.filter(~F.col(_POS).isin(gone))
            else:
                pos = spark.createDataFrame(pa.table({"p": pa.array(gone, pa.int64())}))
                df = df.join(pos, df[_POS] == pos["p"], "left_anti")
        here = dict(zip(constant, values.get(files[0], ()), strict=False))
        pieces.append(
            df.select(
                F.col(_FILE),
                *(
                    (
                        # nullable, as every column of the Arrow route is
                        F.when(F.col(_POS).isNotNull(), F.lit(here[c]))
                        if c in here
                        else F.col(f"`{c}`")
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
        out = _equality(spark, out, e, scan.schema, types)
    out = out.drop(_FILE)
    # Doubles are read raw, as on the Arrow route: canon applies only where values
    # meet as keys (D31, ruling 411). `nanvl(x, x)` is `x`, through which Spark
    # pushes no filter to the Parquet statistics, which leave NaN out (the
    # Spark side of docs/upstream/bugs/DD-4.json): on a bare column, `x > 100.0`
    # skips a row group whose only value above 100 is a NaN.
    doubles = [f.name for f in scan.schema if pa.types.is_floating(f.type)]
    return out.select(
        *(
            F.nanvl(F.col(f"`{c}`"), F.col(f"`{c}`")).alias(c) if c in doubles else F.col(f"`{c}`")
            for c in names
        )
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


def _constant(scan: Scan) -> list[str]:
    """The partition columns: their values are the log's, one set per file."""
    return (
        [] if scan.partitions is None else [c for c in scan.partitions.column_names if c != "file"]
    )


def _partition_values(scan: Scan, constant: list[str]) -> dict[str, tuple[Any, ...]]:
    """Each file's partition values, in the order of `constant`."""
    if scan.partitions is None:
        return {}
    cols = [scan.partitions.column(c).to_pylist() for c in constant]
    out = dict(
        zip(scan.partitions.column("file").to_pylist(), zip(*cols, strict=True), strict=True)
    )
    # A file without values would read its partition columns as NULL.
    if missing := [f for f in scan.files if f not in out]:
        raise ValueError(f"{scan.origin}: no partition values for {missing[0]}")
    return out


def _runs(
    scan: Scan, deleted: dict[str, list[int]], values: dict[str, tuple[Any, ...]]
) -> list[list[str]]:
    """The files in the descriptor's order, in runs that one read covers:
    files partitioned alike, none with deleted positions or under an equality
    delete, which are read alone."""
    alone = set(deleted).union(*(e.applies_to for e in scan.equality))
    out: list[list[str]] = []
    for f in scan.files:
        if (
            out
            and f not in alone
            and out[-1][0] not in alone
            and values.get(f) == values.get(out[-1][0])
        ):
            out[-1].append(f)
        else:
            out.append([f])
    return out


def _equality(
    spark: SparkSession, df: DataFrame, e: EqualityDelete, table: pa.Schema, types: dict[str, str]
) -> DataFrame:
    """Rows of `e.applies_to` that match a row of the delete file on `e.columns`
    (NULLs equal) leave. The delete file is read by field id."""
    from pyspark.sql import functions as F
    from pyspark.sql.types import StructField, StructType

    schema = StructType(
        [
            StructField(f"__d_{c}", _read_type(table.field(c).type), True, {"parquet.field.id": i})
            for i, c in zip(e.ids, e.columns, strict=True)
        ]
    )
    keys = spark.read.schema(schema).parquet(e.file)
    keys = keys.select(
        *(F.col(f"__d_{c}").cast(types[c]).alias(f"__d_{c}") for c in e.columns)
    ).dropDuplicates()
    keys = keys.withColumn(_HIT, F.lit(True))
    same: Any = None
    for c in e.columns:
        eq = F.col(f"`{c}`").eqNullSafe(F.col(f"__d_{c}"))
        same = eq if same is None else same & eq
    joined = df.join(keys, same, "left")
    gone = F.col(_FILE).isin(list(e.applies_to)) & F.col(_HIT).isNotNull()
    return joined.filter(~gone).drop(_HIT, *(f"__d_{c}" for c in e.columns))
