"""Spark's store (#173 N6b, #1329, N14): a view's state as parts of Parquet
files that Spark writes and reads, never as a table in the Python process.

The parts, their lifetimes, the compaction rule and the exits that add them up
are `sverify._parts`; this module is what Spark supplies to it (`SparkBackend`).
Spark writes a frame with `df.write.parquet`, so on a cluster the rows stay on
the cluster.

A view with no merge plan (an opaque column, `sverify._state.Merger`) is
added up in the driver's memory on a local session, and refused on a cluster
or Spark Connect session, where that would pull its whole state through the
driver (ruling 438). A view with a map column is refused on any session
(`SparkStore.weighted`): Spark compares no map values.
"""

from __future__ import annotations

import contextlib
import glob
import json
import os
from collections.abc import Iterator, Sequence
from typing import Any

import pyarrow as pa

from sverify.engines import Scan
from sverify.engines.parts import Backend, Lazy, Part, PartsRows, PartsStore
from sverify.profiles import MERGE_A, MERGE_B, WEIGHT, probed_footer_type
from sverify_duckdb.scan import read_scan
from sverify_duckdb.weighted import WeightedSQL

#: The bytes of state one shuffle partition of a consolidation holds.
PARTITION_BYTES = 128 * 2**20

#: The most shuffle partitions a consolidation asks for.
MAX_PARTITIONS = 4096


@contextlib.contextmanager
def _conf(spark: Any, key: str, value: str) -> Iterator[None]:
    """The session's setting `key` at `value` for a write, then as it was."""
    before = spark.conf.get(key, None)
    spark.conf.set(key, value)
    try:
        yield
    finally:
        if before is None:
            spark.conf.unset(key)
        else:
            spark.conf.set(key, before)


def _files(directory: str) -> list[str]:
    """The data files Spark wrote in `directory`, without its markers and
    checksums."""
    return sorted(glob.glob(os.path.join(directory, "part-*.parquet")))


class SparkBackend(Backend):
    """Spark's frames (`DataFrame`) over one session."""

    def __init__(self, spark: Any):
        self.spark = spark

    def kept_off_driver(self) -> str | None:
        from sverify_spark.scan import shares_filesystem

        if shares_filesystem(self.spark):
            return None
        return (
            "a Spark cluster or Spark Connect session keeps the state off the driver: "
            "run on a local session"
        )

    def remove(self, path: str) -> None:
        if "://" not in path:
            return super().remove(path)
        jvm = self.spark._jvm
        target = jvm.org.apache.hadoop.fs.Path(path)
        fs = target.getFileSystem(self.spark._jsc.hadoopConfiguration())
        with contextlib.suppress(Exception):  # a part that is gone already
            fs.delete(target, True)

    def shuffle_partitions(self, parts: Sequence[Part]) -> int | None:
        """How many shuffle partitions adding `parts` up wants: one per
        `PARTITION_BYTES` of their files, at least the session's parallelism.
        None where the driver cannot see the files."""
        if any("://" in p.path for p in parts):
            return None
        size = sum(
            os.path.getsize(f) for p in parts for f in glob.glob(os.path.join(p.path, "*.parquet"))
        )
        wanted = -(-size // PARTITION_BYTES)
        return int(min(MAX_PARTITIONS, max(self.spark.sparkContext.defaultParallelism, wanted)))

    @contextlib.contextmanager
    def sized(self, parts: Sequence[Part]) -> Iterator[None]:
        """Sets `spark.sql.shuffle.partitions` on the session while the parts are added
        up and restores it after. The session is shared: a query that runs at the
        same time sees the setting too."""
        key = "spark.sql.shuffle.partitions"
        n = self.shuffle_partitions(parts)
        before = self.spark.conf.get(key, None)
        if n is not None:
            self.spark.conf.set(key, str(n))
        try:
            yield
        finally:
            if n is not None:
                if before is None:
                    self.spark.conf.unset(key)
                else:
                    self.spark.conf.set(key, before)

    def write(self, frame: Any, schema: pa.Schema, path: str, *, merged: bool = False) -> None:
        # `coalesce` keeps the writer to a few files: a change from Arrow has a
        # task per 10,000 rows, and a file each costs more than the rows do.
        # The plan's own guard raises a weight sum that leaves 64 bits.
        out = frame.toDF(*schema.names).coalesce(self.spark.sparkContext.defaultParallelism)
        out.write.mode("overwrite").parquet(path)

    def write_files(self, frame: Any, schema: pa.Schema, directory: str) -> list[str]:
        from pyspark.sql import DataFrame
        from pyspark.sql import functions as F
        from pyspark.sql.pandas.types import from_arrow_type

        from sverify_spark.scan import shares_filesystem

        if not shares_filesystem(self.spark):
            # The files would land on the cluster's filesystem, not the sink's.
            raise ValueError(
                "a Spark cluster or Spark Connect session cannot write a sink's files where "
                "the driver commits them: run on a local session"
            )
        cols = []
        for n, f in zip(frame.columns, schema, strict=True):
            # The sink's own types: Spark's columns are 64-bit (`spark_type`).
            c = F.col(f"`{n}`").cast(from_arrow_type(f.type))
            fid = (f.metadata or {}).get(b"PARQUET:field_id")
            meta = {} if fid is None else {"parquet.field.id": int(fid)}
            cols.append(c.alias(f.name, metadata=meta))
        out = frame.select(*cols)
        if not all(f.nullable for f in schema):
            # NOT NULL as the schema says, on the JVM: a cast keeps a column
            # nullable, and Iceberg refuses a file whose required field is not.
            struct = out.schema
            for sf, f in zip(struct.fields, schema, strict=True):
                sf.nullable = f.nullable
            jvm = self.spark._jsparkSession
            jdf = jvm.createDataFrame(out._jdf.rdd(), jvm.parseDataType(struct.json()))
            out = DataFrame(jdf, self.spark)
        out = out.coalesce(self.spark.sparkContext.defaultParallelism)
        # Microsecond timestamps: Spark's default writes an instant as INT96,
        # which no Delta or Iceberg reader takes for it (`spark-parquet-writer`).
        with _conf(self.spark, "spark.sql.parquet.outputTimestampType", "TIMESTAMP_MICROS"):
            # The default mode refuses a directory that exists: never
            # `overwrite`, which would clear it.
            out.write.parquet(directory)
        return _files(directory)

    def read(self, parts: Sequence[Part], schema: pa.Schema) -> Any:
        return self.spark.read.parquet(*[p.path for p in parts]).select(*schema.names)

    def run(self, plan: str, schema: pa.Schema, a: Any, b: Any) -> Any:
        from sverify.engines.plan import engine_plan, rename_tables
        from sverify_spark import engine

        names = {MERGE_A: "__sverify_a", MERGE_B: "__sverify_b"}
        # The checker's engine plan, with the shims Spark's writer relies on
        # (`Rel.aggShims`), as every other route to the writer takes (#2902).
        p = json.loads(engine_plan(plan, "spark"))
        rename_tables(p, names)
        tables = {names[MERGE_A]: Lazy(a, schema, self), names[MERGE_B]: Lazy(b, schema, self)}
        return engine.run_df(p, tables, self.spark).toDF(*schema.names)

    def arrow(self, frame: Any, schema: pa.Schema, *, merged: bool = False) -> pa.Table:
        return frame.toArrow().select(schema.names).cast(schema)

    def frame(self, table: pa.Table) -> Any:
        from sverify_spark import engine

        return engine.arrow_frame(table, self.spark)

    def measure(self, path: str, weighted: bool) -> tuple[int, int | None, int | None]:
        from pyspark.sql import functions as F

        df = self.spark.read.parquet(path)
        if not weighted:
            return df.count(), None, None
        r = df.agg(F.count(F.lit(1)), F.min(WEIGHT), F.max(WEIGHT)).first()
        return (
            int(r[0]),
            (None if r[1] is None else int(r[1])),
            (None if r[2] is None else int(r[2])),
        )

    def with_weight(self, frame: Any, weight: int) -> Any:
        from pyspark.sql import functions as F

        return frame.withColumn(WEIGHT, F.lit(weight).cast("bigint"))

    def negate(self, frame: Any) -> Any:
        from pyspark.sql import functions as F

        return frame.withColumn(WEIGHT, -F.col(WEIGHT))

    def union(self, a: Any, b: Any) -> Any:
        return a.unionByName(b)

    def copies(self, frame: Any, names: Sequence[str]) -> Any:
        from pyspark.sql import functions as F

        # `sequence(1, w)` has w copies for w >= 1.
        copies = F.explode(F.sequence(F.lit(1), F.col(WEIGHT))).alias("__copy")
        return frame.select(*names, copies).drop("__copy")

    def filtered(
        self, left: Any, schema: pa.Schema, columns: Sequence[str], keys: Any, *, anti: bool
    ) -> Any:
        # Spark's joins make every NaN one value and `-0.0` equal to `0.0`
        # (`NormalizeFloatingNumbers`), and `<=>` makes NULLs equal.
        right = keys.toDF(*[f"__k{i}" for i in range(len(columns))])
        on = None
        for i, c in enumerate(columns):
            cond = left[c].eqNullSafe(right[f"__k{i}"])
            on = cond if on is None else on & cond
        return left.join(right.dropDuplicates(), on, "left_anti" if anti else "left_semi")

    def split(self, frame: Any, column: str, cutoff: Any) -> tuple[int, Any]:
        from pyspark.sql import functions as F

        gone = frame.filter(F.col(column) <= cutoff).select(column).distinct().count()
        return int(gone), frame.filter(F.col(column) > cutoff)

    def duplicates(
        self, frame: Any, schema: pa.Schema, cols: Sequence[str], limit: int
    ) -> tuple[int, pa.Table]:
        from pyspark.sql import functions as F

        # Spark's grouping makes NULLs one key, every NaN one value and `-0.0`
        # equal to `0.0` (`NormalizeFloatingNumbers`).
        repeated = frame.groupBy(*cols).count().filter(F.col("count") > 1)
        n = repeated.agg(F.sum(F.col("count") - 1)).first()[0]
        rows = schema.empty_table()
        if n and limit:
            dup = self.filtered(frame, schema, cols, repeated.select(*cols), anti=False)
            rows = self.arrow(dup.limit(limit), schema)
        return int(n or 0), rows


def lazy_plan(df: Any, spark: Any) -> Lazy:
    """The result of a plan, to be written by the merge that adds it to the
    state: its Arrow schema from the frame's own (an empty collect)."""
    return Lazy(df, df.limit(0).toArrow().schema, SparkBackend(spark))


class SparkStore(PartsRows, WeightedSQL, PartsStore):
    """A view's state as parts of Parquet files that Spark writes."""

    def footer_bounds(self, t: pa.DataType) -> bool:
        # `spark-parquet-writer`: a double column's footer has NaN as its
        # maximum where it holds one, so no double bounds.
        return probed_footer_type(t) and not pa.types.is_floating(t)

    def default_backend(self) -> Backend:
        from sverify_spark import engine

        return SparkBackend(engine.session())

    def weighted(self, rows: Any, weight: int = 1) -> Any:
        """Refuses a view with a map column: Spark compares no map values
        (`SET_OPERATION_ON_MAP_TYPE`), and looking a state's rows up (a delete,
        a sink's merge) compares every column (ruling 438, C2)."""
        for f in rows.schema:
            if _holds_map(f.type):
                from sverify.engines import UnsupportedError

                raise UnsupportedError(
                    f"column `{f.name}` ({f.type}): a maintained view on Spark can't hold a "
                    "map column, since Spark compares no map values; drop the column from "
                    "the view and join it back by key downstream, or run on DuckDB or Polars"
                )
        return super().weighted(rows, weight)

    def read(self, scan: Scan) -> pa.Table:
        return read_scan(scan)

    def ibis(self) -> Any:
        from sverify_duckdb.engine import ibis_tables

        return ibis_tables()

    def reads(self, scan: Scan, engine: object) -> bool:
        """The session the view runs on (`engine`, or sverify's own session for
        the name "spark") reads a `Scan` itself (`sverify_spark.scan.reads`):
        local files when it shares the driver's filesystem, files in an object
        store when it has a filesystem for them and the scan has no `where`
        (DuckDB SQL, which reaches Spark only as Arrow from a local scan).
        Elsewhere the pipeline keeps its store copy."""
        from sverify_spark import _is_session
        from sverify_spark import engine as spark
        from sverify_spark.scan import reads

        session = engine if _is_session(engine) else spark.session()
        return (scan.where is None or scan.local()) and reads(session, scan)


def _holds_map(t: pa.DataType) -> bool:
    """Whether the Arrow type `t` holds a map anywhere."""
    if pa.types.is_map(t):
        return True
    if pa.types.is_struct(t):
        return any(_holds_map(t.field(i).type) for i in range(t.num_fields))
    if pa.types.is_list(t) or pa.types.is_large_list(t) or pa.types.is_fixed_size_list(t):
        return _holds_map(t.value_type)
    return False
