"""A double SUM and AVG whose finite partial sum overflows beside an infinity
(#3802, ruling 417).

Run: python sum_partial_overflow.py [duckdb|polars|spark ...]

The reference's sum is the exact sum rounded once (D25): with an infinity of
one sign among the values, that infinity (`floatSumCR`). An engine that adds
the finite values first overflows to the other infinity on the way, and
`+inf + -inf` is NaN. Each case runs every order of its values, as a table
of one group, ungrouped, grouped and as a window over the whole table, and
prints each order's result. Polars runs under its streaming engine at
1, 2, 4 and 8 threads (`POLARS_MAX_THREADS`, one process each) and in memory.
"""

import itertools
import json
import math
import os
import subprocess
import sys

INF = math.inf
CASES = {
    "partial-overflow": [1.7e308, 1.7e308, -INF],
    "mirrored": [-1.7e308, -1.7e308, INF],
    "same-sign": [1.7e308, 1.7e308, INF],
    "finite-only": [1.7e308, 1.7e308],
}
THREADS = (1, 2, 4, 8)


def orders(xs):
    return sorted(set(itertools.permutations(xs)))


def show(v):
    return "NULL" if v is None else repr(v)


def duckdb_rows():
    import duckdb

    con = duckdb.connect()
    print("duckdb", duckdb.__version__)
    for name, xs in CASES.items():
        for order in orders(xs):
            con.execute("DROP TABLE IF EXISTS t")
            con.execute("CREATE TABLE t (i INTEGER, g INTEGER, x DOUBLE)")
            con.executemany("INSERT INTO t VALUES (?, 1, ?)", list(enumerate(order)))
            for what, q in [
                ("sum", "SELECT SUM(x) FROM t"),
                ("avg", "SELECT AVG(x) FROM t"),
                ("sum grouped", "SELECT SUM(x) FROM t GROUP BY g"),
                ("sum window", "SELECT SUM(x) OVER () FROM t LIMIT 1"),
            ]:
                yield name, order, what, show(con.execute(q).fetchall()[0][0])


def polars_once(engine):
    """One process's rows: Polars reads its thread count at start."""
    import polars as pl

    for name, xs in CASES.items():
        for order in orders(xs):
            lf = pl.LazyFrame({"g": [1] * len(order), "x": list(order)})
            for what, q in [
                ("sum", lf.select(pl.col("x").sum())),
                ("avg", lf.select(pl.col("x").mean())),
                ("sum grouped", lf.group_by("g").agg(pl.col("x").sum())),
                ("sum window", lf.select(pl.col("x").sum().over("g")).head(1)),
            ]:
                out = q.collect(engine=engine)
                yield name, order, what, show(out[out.columns[-1]][0])


def polars_rows():
    import polars as pl

    print("polars", pl.__version__)
    runs = [("streaming", n) for n in THREADS] + [("in-memory", None)]
    for engine, n in runs:
        env = {**os.environ, **({"POLARS_MAX_THREADS": str(n)} if n else {})}
        out = subprocess.run(
            [sys.executable, __file__, "--polars-once", engine],
            env=env, capture_output=True, text=True, check=True,
        ).stdout  # fmt: skip
        for line in out.splitlines():
            name, order, what, got = json.loads(line)
            tag = f"{engine}, {n} threads" if n else engine
            yield name, tuple(order), f"{what} [{tag}]", got


def spark_rows():
    from pyspark.sql import SparkSession

    spark = SparkSession.builder.master("local[2]").getOrCreate()
    print("spark", spark.version, "ansi", spark.conf.get("spark.sql.ansi.enabled"))
    for name, xs in CASES.items():
        for order in orders(xs):
            spark.createDataFrame(
                [(i, 1, x) for i, x in enumerate(order)], "i INT, g INT, x DOUBLE"
            ).coalesce(1).createOrReplaceTempView("t")
            for what, q in [
                ("sum", "SELECT SUM(x) FROM t"),
                ("avg", "SELECT AVG(x) FROM t"),
                ("sum grouped", "SELECT SUM(x) FROM t GROUP BY g"),
                ("sum window", "SELECT SUM(x) OVER () FROM t LIMIT 1"),
            ]:
                try:
                    got = show(spark.sql(q).collect()[0][0])
                except Exception as e:  # noqa: BLE001 - an engine's raise is a result
                    got = f"raises {type(e).__name__}"
                yield name, order, what, got


if __name__ == "__main__":
    if sys.argv[1:2] == ["--polars-once"]:
        for row in polars_once(sys.argv[2]):
            print(json.dumps(row))
        sys.exit(0)
    for engine in sys.argv[1:] or ["duckdb", "polars"]:
        for name, order, what, got in {"duckdb": duckdb_rows, "polars": polars_rows,
                                       "spark": spark_rows}[engine]():  # fmt: skip
            print(f"{engine}\t{name}\t{order}\t{what}\t{got}")
