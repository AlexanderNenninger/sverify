"""Spark 4.3.0 (ANSI): RANGE frames with an offset, as the Spark SQL lift reads them in
#4637's second slice (ruling 481, F3). Each case prints its query, then Spark's output
schema and rows, or the error class Spark raises.

- types: the offset's type against the key's: which pairs Spark takes at analysis.
- nulls: NULL keys, their peers and their own frame, in each direction and NULL order.
- shapes: both bounds on one side, a zero offset, reversed and negative bounds, no ORDER BY.
- edges: a bound that leaves the key's type: DATE, TIMESTAMP_NTZ and the integer types.
- lazy: a bound past the type that Spark does not compute, since no row is left to compare.
- functions: each function the lift reads over a window, at a RANGE frame with offsets."""

from pyspark.sql import SparkSession

spark = (
    SparkSession.builder.master("local[2]")
    .config("spark.sql.ansi.enabled", "true")
    .config("spark.sql.timestampType", "TIMESTAMP_NTZ")
    .config("spark.sql.session.timeZone", "UTC")
    .config("spark.ui.enabled", "false")
    .config("spark.ui.showConsoleProgress", "false")
    .config("spark.sql.shuffle.partitions", "2")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("OFF")
print("spark", spark.version)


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


# id: unique; the keys hold a tie, a gap and a NULL.
spark.sql(
    "CREATE OR REPLACE TEMP VIEW t AS SELECT id, CAST(k AS TINYINT) AS ti, CAST(k AS SMALLINT)"
    " AS si, k AS i, CAST(k AS BIGINT) AS bi, CAST(k AS DECIMAL(10, 2)) AS dc, CAST(k AS DOUBLE)"
    " AS d, DATE '2024-01-31' + k AS dt, TIMESTAMP_NTZ '2024-01-31 12:00:00'"
    " + make_dt_interval(k) AS ts, TIMESTAMP_LTZ '2024-01-31 12:00:00' + make_dt_interval(k)"
    " AS tz, CAST(k AS STRING) AS s, k > 1 AS b, id * 10 AS x, id * 0.5D AS f"
    " FROM VALUES (1, 1), (2, 2), (3, 2), (4, 4), (5, NULL), (6, NULL), (7, 7) AS v(id, k)"
)

KEYS = ("ti", "si", "i", "bi", "dc", "d", "dt", "ts", "tz", "s", "b")
OFFSETS = (
    "1", "1L", "1S", "1.0", "1.5", "1D", "INTERVAL 1 DAY", "INTERVAL '1' DAY",
    "INTERVAL '1 day'", "INTERVAL 36 HOURS", "INTERVAL '1 12' DAY TO HOUR", "INTERVAL 1 WEEK",
    "INTERVAL 1 MONTH", "INTERVAL 0 DAYS", "INTERVAL -1 DAY", "1 + 1",
)  # fmt: skip
for key in KEYS:
    for off in OFFSETS:
        run(
            f"types {key} {off}",
            f"SELECT id, count(*) OVER (ORDER BY {key} RANGE BETWEEN {off} PRECEDING AND"
            " CURRENT ROW) AS n FROM t ORDER BY id",
        )

FRAMES = (
    "1 PRECEDING AND CURRENT ROW",
    "CURRENT ROW AND 2 FOLLOWING",
    "1 PRECEDING AND 1 FOLLOWING",
    "UNBOUNDED PRECEDING AND 1 FOLLOWING",
    "UNBOUNDED PRECEDING AND 1 PRECEDING",
    "1 FOLLOWING AND UNBOUNDED FOLLOWING",
    "1 PRECEDING AND UNBOUNDED FOLLOWING",
    "2 PRECEDING AND 1 PRECEDING",
    "1 FOLLOWING AND 3 FOLLOWING",
    "0 PRECEDING AND 0 FOLLOWING",
    "1 PRECEDING AND 2 PRECEDING",
    "2 FOLLOWING AND 1 FOLLOWING",
    "1 FOLLOWING AND 1 PRECEDING",
    "CURRENT ROW AND 1 PRECEDING",
    "1 FOLLOWING AND CURRENT ROW",
    "-1 PRECEDING AND 1 FOLLOWING",
)
for order in ("i", "i NULLS LAST", "i DESC", "i DESC NULLS FIRST", "dt", "dt DESC"):
    for frame in FRAMES:
        run(
            f"nulls {order} {frame}",
            f"SELECT id, count(*) OVER (ORDER BY {order} RANGE BETWEEN {frame}) AS n,"
            f" sort_array(collect_list(id) OVER (ORDER BY {order} RANGE BETWEEN {frame})) AS ids"
            " FROM t ORDER BY id",
        )
run(
    "shapes one bound", "SELECT id, count(*) OVER (ORDER BY i RANGE 1 PRECEDING) FROM t ORDER BY id"
)
run("shapes no ORDER BY", "SELECT count(*) OVER (RANGE BETWEEN 1 PRECEDING AND 1 FOLLOWING) FROM t")
run(
    "shapes constant key",
    "SELECT count(*) OVER (ORDER BY 1 RANGE BETWEEN 1 PRECEDING AND 1 FOLLOWING) FROM t",
)

for typ, lo, hi in (
    ("TINYINT", -128, 127),
    ("SMALLINT", -32768, 32767),
    ("INT", -(2**31), 2**31 - 1),
    ("BIGINT", -(2**63), 2**63 - 1),
):
    for x in (lo, hi):
        for frame in (
            "1 PRECEDING AND CURRENT ROW",
            "CURRENT ROW AND 1 FOLLOWING",
            "UNBOUNDED PRECEDING AND 1 FOLLOWING",
            "1 PRECEDING AND UNBOUNDED FOLLOWING",
            "1 FOLLOWING AND UNBOUNDED FOLLOWING",
            "UNBOUNDED PRECEDING AND 1 PRECEDING",
        ):
            for desc in ("", " DESC"):
                lit = f"'{x}'"
                run(
                    f"edges {typ} {x}{desc} {frame}",
                    f"SELECT k, count(*) OVER (ORDER BY k{desc} RANGE BETWEEN {frame}) AS n"
                    f" FROM (SELECT CAST(s AS {typ}) AS k FROM VALUES ({lit}), ('0') AS v(s))",
                )
for keys in ("(126), (127)", "(126), (127), (127)", "(127)", "(0), (127)", "(-128), (-127)"):
    for frame in ("CURRENT ROW AND 1 FOLLOWING", "1 PRECEDING AND CURRENT ROW"):
        for desc in ("", " DESC"):
            run(
                f"lazy {keys}{desc} {frame}",
                f"SELECT k, count(*) OVER (ORDER BY k{desc} RANGE BETWEEN {frame}) AS n"
                f" FROM (SELECT CAST(x AS TINYINT) AS k FROM VALUES {keys} AS v(x))",
            )
for n in ("1", "100", "2147480000", "2147483647", "2147483648"):
    for frame in (f"{n} PRECEDING AND CURRENT ROW", f"CURRENT ROW AND {n} FOLLOWING"):
        for desc in ("", " DESC"):
            run(
                f"edges DATE {n}{desc}",
                f"SELECT k, count(*) OVER (ORDER BY k{desc} RANGE BETWEEN {frame}) AS n FROM VALUES"
                " (DATE '0001-01-01'), (DATE '2024-01-01'), (DATE '9999-12-31') AS v(k)",
            )
for n in ("INTERVAL 1 DAY", "INTERVAL 1000 DAYS", "INTERVAL 106751990 DAYS"):
    for frame in (f"{n} PRECEDING AND CURRENT ROW", f"CURRENT ROW AND {n} FOLLOWING"):
        for desc in ("", " DESC"):
            run(
                f"edges TIMESTAMP_NTZ {n}{desc}",
                f"SELECT k, count(*) OVER (ORDER BY k{desc} RANGE BETWEEN {frame}) AS n FROM VALUES"
                " (TIMESTAMP_NTZ '0001-01-01 00:00:00'), (TIMESTAMP_NTZ '2024-01-01 00:00:00'),"
                " (TIMESTAMP_NTZ '9999-12-31 23:59:59') AS v(k)",
            )

for f in (
    "sum(f)", "avg(f)", "min(x)", "max(x)", "count(x)", "first_value(x)", "last_value(x)",
    "nth_value(x, 2)", "first_value(x) IGNORE NULLS", "rank()", "lag(x)",
):  # fmt: skip
    run(
        f"functions {f}",
        f"SELECT id, {f} OVER (PARTITION BY id % 2 ORDER BY i RANGE BETWEEN 2 PRECEDING AND"
        " 1 FOLLOWING) AS v FROM t ORDER BY id",
    )
