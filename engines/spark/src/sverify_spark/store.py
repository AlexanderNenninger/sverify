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
import json
import os
import time
from collections.abc import Callable, Collection, Iterator, Sequence
from typing import Any

import pyarrow as pa

from sverify.engines import Scan
from sverify.engines.parts import (
    MERGE_A,
    MERGE_B,
    WEIGHT,
    Backend,
    Lazy,
    Part,
    PartsRows,
    PartsStore,
    double_of,
    fresh,
    misfit,
    part_files,
    probed_footer_type,
    to_schema,
)
from sverify_duckdb.scan import read_scan
from sverify_duckdb.weighted import WeightedSQL


def col(name: str) -> Any:
    """`sverify_spark.dialect.col`, imported where used: the dialect imports the
    SQL writers, which cannot load while sverify is loading this plugin."""
    from sverify_spark.dialect import col as whole

    return whole(name)


def _quote(name: str) -> str:
    from sverify_spark.dialect import SPARK

    return SPARK.quote(name)


#: The bytes of state one shuffle partition of a consolidation holds.
PARTITION_BYTES = 128 * 2**20

#: The most shuffle partitions a consolidation asks for.
MAX_PARTITIONS = 4096
#: Spark's own default of `spark.sql.shuffle.partitions`.
_SHUFFLE_PARTITIONS = 200


#: How long `_rows_written` waits for the count of a write that has ended, in seconds.
_COUNT_WAIT = 60.0


def _rows_written(count: Any) -> int:
    """What the observation `count` of a write that has ended says. Spark
    delivers it on its listener bus, a moment after the write returns; on a
    Spark Connect session it came with the write's answer.

    Raises:
        OSError: Spark delivered no count. An overloaded bus drops events, and
            `Observation.get` alone would wait for this one without end.
    """
    if (delivered := getattr(count, "_jo", None)) is not None:
        end = time.monotonic() + _COUNT_WAIT
        while not delivered.future().isCompleted():
            if time.monotonic() > end:
                raise OSError(
                    f"Spark did not say within {_COUNT_WAIT:.0f} s how many rows it wrote, so "
                    "the state it wrote can't be checked: refresh again"
                )
            time.sleep(0.001)
    if "rows" not in (said := count.get):
        raise OSError("Spark did not say how many rows it wrote: refresh again")
    return int(said["rows"])


def _has_type(t: pa.DataType) -> bool:
    """Whether Spark has a type for the Arrow type `t` (`spark_type`)."""
    from sverify_spark.engine import spark_type

    try:
        spark_type(t)
    except TypeError:
        return False
    return True


def _holds(t: pa.DataType) -> bool:
    """Whether a state on Spark can hold a column of the Arrow type `t`: Spark has a type for
    it and compares its values, as a delete does with every column (#5891)."""
    return _has_type(t) and not _holds_map(t)


def _stand_ins(rows: pa.Table, columns: Collection[str]) -> pa.Table:
    """`rows`, whose `columns` are all NULL, with those Spark can't hold in a state as
    BOOLEAN: no plan reads them (`sverify_spark.engine._typed`), and a state holds its
    columns by name (#6533)."""
    for i, f in enumerate(rows.schema):
        if f.name in columns and not _holds(f.type):
            rows = rows.set_column(i, f.name, pa.nulls(len(rows), pa.bool_()))
    return rows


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

    def parallelism(self) -> int:
        """The session's parallelism. A Spark Connect client has no
        `sparkContext` (#4321): its shuffle partitions are used instead."""
        from sverify_spark.scan import is_connect

        if is_connect(self.spark):
            # "auto" on Databricks, where Spark picks the number per query.
            n = str(self.spark.conf.get("spark.sql.shuffle.partitions"))
            return int(n) if n.isdigit() else _SHUFFLE_PARTITIONS
        return int(self.spark.sparkContext.defaultParallelism)

    def remove(self, path: str) -> None:
        if "://" not in path:
            return super().remove(path)
        # A part that is gone already, or a Spark Connect session, which has no JVM to
        # delete with. Never an error: it would hide that of the write before (#5827).
        with contextlib.suppress(Exception):
            target = self.spark._jvm.org.apache.hadoop.fs.Path(path)
            fs = target.getFileSystem(self.spark._jsc.hadoopConfiguration())
            fs.delete(target, True)

    def shuffle_partitions(self, parts: Sequence[Part]) -> int | None:
        """How many shuffle partitions adding `parts` up wants: one per
        `PARTITION_BYTES` of their files, at least the session's parallelism.
        None where the driver cannot see the files."""
        if any("://" in p.path for p in parts):
            return None
        try:
            size = sum(os.path.getsize(f) for p in parts for f in part_files(p.path))
        except OSError:
            return None
        wanted = -(-size // PARTITION_BYTES)
        return int(min(MAX_PARTITIONS, max(self.parallelism(), wanted)))

    @contextlib.contextmanager
    def sized(self, parts: Sequence[Part]) -> Iterator[None]:
        """Sets `spark.sql.shuffle.partitions` on the session while the parts are added
        up and restores it after. The session is shared: a query that runs at the
        same time sees the setting too."""
        n = self.shuffle_partitions(parts)
        if n is None:
            yield
            return
        from sverify_spark.engine import setting

        with setting(self.spark, "spark.sql.shuffle.partitions", str(n)):
            yield

    def write(self, frame: Any, schema: pa.Schema, path: str, *, merged: bool = False) -> int:
        from pyspark.sql import Observation
        from pyspark.sql import functions as F

        # `coalesce` keeps the writer to a few files: a change from Arrow has a
        # task per 10,000 rows, and a file each costs more than the rows do.
        # The plan's own guard raises a weight sum that leaves 64 bits.
        # A frame of an Iceberg scan has the table's field ids, which Spark
        # writes with its schema: a part without them can't be read beside it.
        names = (col(n).alias(n, metadata={}) for n in schema.names)
        out = frame.toDF(*schema.names).select(*names).coalesce(self.parallelism())
        # Counted while it is written, in the tasks that write: no second pass (#5855).
        count = Observation()
        counted = out.observe(count, F.count(F.lit(1)).alias("rows"))
        counted.write.mode("overwrite").parquet(path)
        return _rows_written(count)

    def write_files(self, frame: Any, schema: pa.Schema, directory: str) -> list[str]:
        from pyspark.sql import DataFrame
        from pyspark.sql import functions as F
        from pyspark.sql.pandas.types import from_arrow_type

        from sverify_spark.scan import shares_filesystem

        if not shares_filesystem(self.spark):
            # The files would be written to the cluster's filesystem, not the sink's.
            raise ValueError(
                "a Spark cluster or Spark Connect session cannot write a sink's files where "
                "the driver commits them: run on a local session"
            )
        cols = []
        for n, f in zip(frame.columns, schema, strict=True):
            # The sink's own types: Spark's columns are 64-bit (`spark_type`).
            c = col(n).cast(from_arrow_type(f.type))
            if (double := double_of(f.type)) != f.type:  # a cast to FLOAT rounds
                _refuse_maps(pa.schema([f]))  # `eqNullSafe` takes no map
                wide = from_arrow_type(double)
                error = F.raise_error(F.lit(misfit(f)))
                c = F.when(c.cast(wide).eqNullSafe(col(n).cast(wide)), c).otherwise(error)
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
        out = out.coalesce(self.parallelism())
        # Microsecond timestamps: Spark's default writes an instant as INT96,
        # which no Delta or Iceberg reader takes for it (`spark-parquet-writer`).
        from sverify_spark.engine import setting

        with setting(self.spark, "spark.sql.parquet.outputTimestampType", "TIMESTAMP_MICROS"):
            # The default mode refuses a directory that exists: never
            # `overwrite`, which would clear it.
            out.write.parquet(directory)
        return part_files(directory, "part-")

    def read(self, parts: Sequence[Part], schema: pa.Schema) -> Any:
        from sverify_spark.scan import literal_path

        return self.spark.read.parquet(*[literal_path(p.path) for p in parts]).select(
            *map(col, schema.names)
        )

    def run(self, plan: str, schema: pa.Schema, a: Any, b: Any) -> Any:
        from sverify.engines.plan import engine_plan
        from sverify_spark import engine

        # The checker's engine plan, with the shims Spark's writer relies on
        # (`Rel.aggShims`), as every other route to the writer takes (#2902).
        p = json.loads(engine_plan(plan, "spark"))
        tables = {MERGE_A: Lazy(a, schema, self), MERGE_B: Lazy(b, schema, self)}
        # Not `run_df`: a merge's guards raise whatever `spark.sql.ansi.enabled`
        # says, so the store's session is not checked.
        df = engine._start(
            p, tables, self.spark, deterministic=False, finite=True, issue_free=False
        )
        return df.toDF(*schema.names)

    def arrow(self, frame: Any, schema: pa.Schema, *, merged: bool = False) -> pa.Table:
        rows = frame.toArrow().select(schema.names)
        for i, f in enumerate(schema):
            if not _holds(f.type) and rows.column(i).null_count == len(rows):  # `_stand_ins`
                rows = rows.set_column(i, f, pa.nulls(len(rows), f.type))
        return to_schema(rows, schema)

    def frame(self, table: pa.Table) -> Any:
        from sverify_spark import engine

        nulls = {
            f.name
            for f, c in zip(table.schema, table.columns, strict=True)
            if c.null_count == len(c)
        }
        return engine.arrow_frame(_stand_ins(table, nulls), self.spark)

    def measure(self, path: str, weighted: bool) -> tuple[int, int | None, int | None]:
        from pyspark.sql import functions as F

        weights = [F.min(WEIGHT), F.max(WEIGHT)] if weighted else [F.lit(None), F.lit(None)]
        from sverify_spark.scan import literal_path

        df = self.spark.read.parquet(literal_path(path))
        rows, low, high = df.agg(F.count(F.lit(1)), *weights).first()
        return rows, low, high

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
        tag = fresh("__copy", [*names, WEIGHT])
        copies = F.explode(F.sequence(F.lit(1), F.col(WEIGHT))).alias(tag)
        return frame.select(*map(col, names), copies).drop(tag)

    def filtered(
        self, left: Any, schema: pa.Schema, columns: Sequence[str], keys: Any, *, anti: bool
    ) -> Any:
        # Spark's joins make every NaN one value and `-0.0` equal to `0.0`
        # (`NormalizeFloatingNumbers`), and `<=>` makes NULLs equal.
        right = keys.toDF(*[f"__k{i}" for i in range(len(columns))])
        on = None
        for i, c in enumerate(columns):
            cond = left[_quote(c)].eqNullSafe(right[f"__k{i}"])
            on = cond if on is None else on & cond
        return left.join(right.dropDuplicates(), on, "left_anti" if anti else "left_semi")

    def split(self, frame: Any, column: str, cutoff: Any) -> tuple[int, Any]:

        key = col(column)
        gone = frame.filter(key <= cutoff).select(key).distinct().count()
        return int(gone), frame.filter(key > cutoff)

    def duplicates(
        self, frame: Any, schema: pa.Schema, cols: Sequence[str], limit: int
    ) -> tuple[int, pa.Table]:
        from pyspark.sql import functions as F

        # Spark's grouping makes NULLs one key, every NaN one value and `-0.0`
        # equal to `0.0` (`NormalizeFloatingNumbers`).
        count = fresh("__n", cols)
        repeated = frame.groupBy(*map(col, cols)).agg(F.count(F.lit(1)).alias(count))
        repeated = repeated.filter(F.col(count) > 1)
        n = repeated.agg(F.sum(F.col(count) - 1)).first()[0]
        rows = schema.empty_table()
        if n and limit:
            dup = self.filtered(frame, schema, cols, repeated.select(*map(col, cols)), anti=False)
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
        _refuse_maps(rows.schema)
        return super().weighted(rows, weight)

    def kept(self, table: pa.Table) -> Any:
        """Refuses a source whose copy keeps a column Spark has no type for, before anything
        runs: no stand-in will do for a column that something reads (#6587)."""
        _refuse_copy(table.schema, _has_type)
        return super().kept(table)

    def refuse_uncompared(self, schema: pa.Schema) -> None:
        _refuse_copy(schema, _holds)

    def prune(self, rows: pa.Table, keep: frozenset[str]) -> pa.Table:
        rows = super().prune(rows, keep)
        return _stand_ins(rows, {c for c in rows.schema.names if c not in keep and c != WEIGHT})

    def widen(self, rows: Any, schema: pa.Schema) -> Any:
        """`rows` in the table's own types: a stand-in (`prune`) is NULL in every row, which
        reads as a NULL of any type (`SparkBackend.arrow`)."""
        return rows.retyped(schema)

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


def _refuse_copy(schema: pa.Schema, holds: Callable[[pa.DataType], bool]) -> None:
    """Raises on a column that the pipeline's copy of a source can't have on Spark: one whose
    type fails `holds`."""
    for f in schema:
        if not holds(f.type):
            from sverify.engines import UnsupportedError

            why = "compares no map values" if _has_type(f.type) else "has no type for it here"
            raise UnsupportedError(
                f"column `{f.name}` ({f.type}): Spark {why}, and the pipeline's copy of the "
                "source keeps it; drop the column before the source, or run on DuckDB or Polars"
            )


def _refuse_maps(schema: pa.Schema) -> None:
    """Raises on a column with a map, whose values Spark doesn't compare."""
    for f in schema:
        if _holds_map(f.type):
            from sverify.engines import UnsupportedError

            raise UnsupportedError(
                f"column `{f.name}` ({f.type}): a maintained view on Spark can't hold a "
                "map column, since Spark compares no map values; drop the column from "
                "the view and join it back by key downstream, or run on DuckDB or Polars"
            )


def _holds_map(t: pa.DataType) -> bool:
    """Whether the Arrow type `t` holds a map anywhere."""
    if pa.types.is_map(t):
        return True
    if pa.types.is_struct(t):
        return any(_holds_map(t.field(i).type) for i in range(t.num_fields))
    if pa.types.is_list(t) or pa.types.is_large_list(t) or pa.types.is_fixed_size_list(t):
        return _holds_map(t.value_type)
    return False
