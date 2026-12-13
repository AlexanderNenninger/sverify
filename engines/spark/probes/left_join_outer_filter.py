"""Does Spark (ANSI) evaluate a WHERE over a left join on a pair that fails
`on`? (#3993)

A filter that rejects NULLs lets the optimizer run the left join as an inner
join (`EliminateOuterJoin`), and then `on` and the WHERE are filters side by
side, which predicate pushdown may move into the right input. Each query is
safe under the plan as written: the pairs that fail `on` carry NULLs into
the WHERE.
"""

import tempfile

from pyspark.sql import SparkSession

WAREHOUSE = tempfile.mkdtemp()

spark = (
    SparkSession.builder.master("local[2]")
    .config("spark.sql.ansi.enabled", "true")
    .config("spark.ui.enabled", "false")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("ERROR")
print("spark", spark.version)


def tables(n: int, stored: bool) -> None:
    # a: n rows, keys 0..n-1. b: one row per key; key 0 has d = 0 and
    # s = 'bad', the rest d = 1 and s = '7'.
    a = spark.range(n).selectExpr("id AS k", "id + 5 AS x")
    b = spark.range(n).selectExpr(
        "id AS k",
        "CAST(IF(id = 0, 0, 1) AS BIGINT) AS d",
        "IF(id = 0, 'bad', '7') AS s",
    )
    if stored:
        # Parquet tables: no expression of the view to fold into the filter.
        for name, df in (("a", a), ("b", b)):
            df.write.mode("overwrite").parquet(f"{WAREHOUSE}/{name}")
            spark.read.parquet(f"{WAREHOUSE}/{name}").createOrReplaceTempView(name)
    else:
        a.createOrReplaceTempView("a")
        b.createOrReplaceTempView("b")


QUERIES = {
    "mixed div": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 "
    "WHERE a.x div b.d > 1",
    "mixed div, on swapped": "SELECT count(*) FROM a LEFT JOIN b ON b.d <> 0 AND a.k = b.k "
    "WHERE a.x div b.d > 1",
    "right cast": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.k AND b.s <> 'bad' "
    "WHERE CAST(b.s AS INT) > 1",
    "right div": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 "
    "WHERE 10 div b.d > 1",
    "range join": "SELECT count(*) FROM a LEFT JOIN b ON a.k <= b.k AND a.k + 1 > b.k "
    "AND b.d <> 0 WHERE a.x div b.d > 1",
    "is not null first": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 "
    "WHERE b.k IS NOT NULL AND a.x div b.d > 1",
    "subquery": "SELECT count(*) FROM (SELECT a.x, b.d FROM a LEFT JOIN b "
    "ON a.k = b.k AND b.d <> 0) t WHERE t.x div t.d > 1",
}

for stored in (False, True):
    for n in (5, 100_000):
        tables(n, stored)
        for name, q in QUERIES.items():
            try:
                (r,) = spark.sql(q).collect()[0]
                out = f"ok {r}"
            except Exception as e:
                out = f"RAISES {type(e).__name__}: {str(e).splitlines()[0][:90]}"
            print(f"stored={stored} n={n} {name} | {out}")
            if n == 100_000:
                plan = spark.sql("EXPLAIN " + q).collect()[0][0]
                print(plan.split("== Physical Plan ==")[-1].strip())
spark.stop()
