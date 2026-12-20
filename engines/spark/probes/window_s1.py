"""Spark 4.3.0 (ANSI): what Spark does with the window constructs the Spark SQL lift reads
in #4637's first slice (ruling 481, F1, F2, F4, F5, F6 and F7). Each case prints its query,
then Spark's output schema and rows, or the error class Spark raises.

- F1: what Spark rejects at analysis: a ranking function, `lag` or `lead` with no ORDER BY
  or with an explicit frame; a frame whose lower bound lies after its upper bound; a
  negative bound; a RANGE offset over two order keys or a string key.
- F2: ROWS frames with literal bounds: an empty frame (NULL, or 0 for `count`), and frames
  at the partition's edges.
- F4: `lag` and `lead`: the default's type against the column's, a NULL default, offset 0,
  and an offset past the partition.
- F5: `first_value`, `last_value` and `nth_value` with IGNORE NULLS, Spark's two-argument
  boolean form, `nth_value` past the frame, and `first` and `last` over an ordered window.
- F6: each window function's result type, and `row_number` over a TINYINT key.
- F7: named windows: `OVER w`, `OVER (w)`, and `OVER (w ORDER BY …)`, which adds a part.
- F1b: a GROUP BY query with a window function and an aggregate in its ORDER BY, which
  Spark's golden files record as rejected (window-with-aggregates): which shapes Spark
  takes, with the window and without, by alias and by aggregate."""

from pyspark.sql import SparkSession

spark = (
    SparkSession.builder.master("local[2]")
    .config("spark.sql.ansi.enabled", "true")
    .config("spark.ui.enabled", "false")
    .config("spark.ui.showConsoleProgress", "false")
    .config("spark.sql.shuffle.partitions", "2")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("OFF")
print("spark", spark.version)

# g: partition; o: a unique order key; x: an INT with a NULL; d: a DOUBLE; s: a STRING.
spark.sql(
    "CREATE OR REPLACE TEMP VIEW t AS SELECT * FROM VALUES "
    "(1, 1, 10, 1.5D, 'a'), (1, 2, NULL, 2.5D, 'b'), (1, 3, 30, NULL, 'c'), "
    "(2, 1, 40, 4.5D, 'd') AS t(g, o, x, d, s)"
)


def run(label: str, sql: str) -> None:
    print(f"== {label}\n   {sql}")
    try:
        df = spark.sql(sql)
        print("   schema", ", ".join(f"{f.name}:{f.dataType.simpleString()}" for f in df.schema))
        for row in df.collect():
            print("   ", tuple(row))
    except Exception as e:  # noqa: BLE001 - the error class is the finding
        cls = getattr(e, "getErrorClass", lambda: None)()
        print("   raises", cls, str(e).splitlines()[0][:200])


W = "PARTITION BY g ORDER BY o"

# F1: analysis
for f in (
    "row_number()",
    "rank()",
    "dense_rank()",
    "percent_rank()",
    "cume_dist()",
    "ntile(2)",
    "lag(x)",
    "lead(x)",
):
    run(f"F1 {f} without ORDER BY", f"SELECT g, {f} OVER (PARTITION BY g) FROM t")
    run(
        f"F1 {f} with a ROWS frame",
        f"SELECT g, o, {f} OVER ({W} ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) FROM t",
    )
run(
    "F1 ROWS lower after upper",
    f"SELECT g, o, sum(x) OVER ({W} ROWS BETWEEN 1 FOLLOWING AND 1 PRECEDING) FROM t",
)
run(
    "F1 ROWS CURRENT ROW to 1 PRECEDING",
    f"SELECT g, o, sum(x) OVER ({W} ROWS BETWEEN CURRENT ROW AND 1 PRECEDING) FROM t",
)
run(
    "F1 ROWS negative bound",
    f"SELECT g, o, sum(x) OVER ({W} ROWS BETWEEN -1 PRECEDING AND CURRENT ROW) FROM t",
)
run(
    "F1 RANGE offset over two keys",
    "SELECT g, o, sum(x) OVER (PARTITION BY g ORDER BY o, x "
    "RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) FROM t",
)
run(
    "F1 RANGE offset over a string key",
    "SELECT g, s, count(*) OVER (ORDER BY s RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) FROM t",
)
run(
    "F1 RANGE UNBOUNDED over two keys",
    "SELECT g, o, count(*) OVER (PARTITION BY g ORDER BY o, x "
    "RANGE BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) FROM t",
)

# F2: ROWS frames with literal bounds
for f in (
    "sum(x)",
    "avg(x)",
    "min(x)",
    "max(x)",
    "count(x)",
    "count(*)",
    "first_value(x)",
    "last_value(x)",
    "nth_value(x, 1)",
    "sum(d)",
    "avg(d)",
):
    run(
        f"F2 {f} empty frame",
        f"SELECT g, o, {f} OVER ({W} ROWS BETWEEN 3 FOLLOWING AND 5 FOLLOWING) FROM t",
    )
    run(
        f"F2 {f} edges",
        f"SELECT g, o, {f} OVER ({W} ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) FROM t",
    )

# F4: lag and lead
run("F4 lag default of another type", f"SELECT g, o, lag(x, 1, 1.5D) OVER ({W}) FROM t")
run("F4 lag BIGINT default", f"SELECT g, o, lag(x, 1, 9000000000) OVER ({W}) FROM t")
run("F4 lag string default", f"SELECT g, o, lag(x, 1, 'z') OVER ({W}) FROM t")
run("F4 lag NULL default", f"SELECT g, o, lag(x, 1, NULL) OVER ({W}) FROM t")
run("F4 lag offset 0", f"SELECT g, o, lag(x, 0) OVER ({W}), lead(x, 0) OVER ({W}) FROM t")
run(
    "F4 lag past the partition",
    f"SELECT g, o, lag(x, 5) OVER ({W}), lead(x, 5, -1) OVER ({W}) FROM t",
)
run("F4 lag negative offset", f"SELECT g, o, lag(x, -1) OVER ({W}), lead(x, -1) OVER ({W}) FROM t")
run("F4 lag IGNORE NULLS", f"SELECT g, o, lag(x) IGNORE NULLS OVER ({W}) FROM t")

# F5: value functions
whole = f"{W} ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"
run(
    "F5 IGNORE NULLS",
    f"SELECT g, o, first_value(x) IGNORE NULLS OVER ({W}), last_value(x) IGNORE NULLS OVER ({W}),"
    f" nth_value(x, 2) IGNORE NULLS OVER ({whole}) FROM t",
)
run(
    "F5 boolean form",
    f"SELECT g, o, first_value(x, true) OVER ({W}), last_value(x, true) OVER ({W}),"
    f" first_value(x, false) OVER ({W}) FROM t",
)
run("F5 nth_value past the frame", f"SELECT g, o, nth_value(x, 9) OVER ({whole}) FROM t")
run("F5 nth_value 0", f"SELECT g, o, nth_value(x, 0) OVER ({W}) FROM t")
run(
    "F5 first and last over an ordered window",
    f"SELECT g, o, first(x) OVER ({W}), last(x) OVER ({W}), first_value(x) OVER ({W}),"
    f" last_value(x) OVER ({W}) FROM t",
)
run(
    "F5 first and last ignoreNulls",
    f"SELECT g, o, first(x, true) OVER ({W}), last(x, true) OVER ({W}) FROM t",
)

# F6: result types
run(
    "F6 types",
    f"SELECT row_number() OVER ({W}) rn, rank() OVER ({W}) r, dense_rank() OVER ({W}) dr,"
    f" percent_rank() OVER ({W}) pr, cume_dist() OVER ({W}) cd, ntile(2) OVER ({W}) nt,"
    f" count(x) OVER ({W}) c, sum(x) OVER ({W}) s, avg(x) OVER ({W}) a, min(x) OVER ({W}) mn,"
    f" max(d) OVER ({W}) mx, lag(x) OVER ({W}) lg FROM t",
)
run(
    "F6 row_number over a TINYINT key",
    "SELECT max(rn) FROM (SELECT row_number() OVER (ORDER BY CAST(id % 100 AS TINYINT)) rn"
    " FROM range(300))",
)

# F7: named windows
named = "WINDOW w AS (PARTITION BY g ORDER BY o)"
run("F7 OVER w", f"SELECT g, o, sum(x) OVER w FROM t {named}")
run("F7 OVER (w)", f"SELECT g, o, sum(x) OVER (w) FROM t {named}")
run(
    "F7 OVER (w ORDER BY) adds an order",
    "SELECT g, o, sum(x) OVER (w ORDER BY o) FROM t WINDOW w AS (PARTITION BY g)",
)
run(
    "F7 OVER (w ROWS) adds a frame",
    f"SELECT g, o, sum(x) OVER (w ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) FROM t {named}",
)
run("F7 OVER w undefined", "SELECT g, sum(x) OVER w FROM t")
run("F7 a window from another", f"SELECT g, sum(x) OVER v FROM t {named}, v AS w")

# F1b: an aggregate in ORDER BY beside a window function
G = "FROM t GROUP BY g"
run("F1b no window, ORDER BY sum(x)", f"SELECT g, sum(x) AS s {G} ORDER BY sum(x)")
run(
    "F1b window, ORDER BY sum(x)",
    f"SELECT g, sum(x) AS s, rank() OVER (ORDER BY g) AS r {G} ORDER BY sum(x)",
)
run(
    "F1b window, ORDER BY the alias s",
    f"SELECT g, sum(x) AS s, rank() OVER (ORDER BY g) AS r {G} ORDER BY s",
)
run(
    "F1b window, ORDER BY g", f"SELECT g, sum(x) AS s, rank() OVER (ORDER BY g) AS r {G} ORDER BY g"
)
run(
    "F1b window over the aggregate, ORDER BY max(x)",
    f"SELECT g, max(x) AS m, rank() OVER (ORDER BY max(x)) AS r {G} ORDER BY max(x)",
)
run(
    "F1b window over the aggregate, ORDER BY r",
    f"SELECT g, max(x) AS m, rank() OVER (ORDER BY max(x)) AS r {G} ORDER BY r",
)
run(
    "F1b window, ORDER BY count(*) not in SELECT",
    f"SELECT g, rank() OVER (ORDER BY g) AS r {G} ORDER BY count(*)",
)
run(
    "F1b aggregate window over the whole result, ORDER BY sum(x)",
    f"SELECT g, sum(x) AS s, max(sum(x)) OVER () AS m {G} ORDER BY sum(x)",
)
run(
    "F1b window, ORDER BY sum(x) + 1",
    f"SELECT g, sum(x) AS s, rank() OVER (ORDER BY g) AS r {G} ORDER BY sum(x) + 1",
)
