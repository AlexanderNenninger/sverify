"""Spark 4.3.0 (ANSI): subqueries in expressions, as the Spark SQL lift reads them (#3499). Each
case prints its query, then Spark's columns and rows, or the error class Spark raises.

- in: `x [NOT] IN (SELECT …)` over NULLs on either side and over no row, as a filter and as a value.
- exists: `[NOT] EXISTS (SELECT …)`, correlated and not.
- scalar: a subquery of one row, of none (NULL) and of several (an error); correlated aggregates,
  a `count` over no matching row among them, in SELECT and in WHERE.

The tables are read from Parquet, so no optimizer rule folds them away; `spark` names the case
where a constant is on the left, which Spark folds on its own."""

import tempfile

from pyspark.sql import SparkSession

spark = (
    SparkSession.builder.master("local[2]")
    .config("spark.sql.ansi.enabled", "true")
    .config("spark.sql.caseSensitive", "true")
    .config("spark.ui.enabled", "false")
    .config("spark.ui.showConsoleProgress", "false")
    .config("spark.sql.shuffle.partitions", "2")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("OFF")
print("spark", spark.version)
root = tempfile.mkdtemp()
for name, rows, cols in (
    ("t", "(1, 10), (2, 20), (3, NULL), (NULL, 40)", "a, b"),
    ("u", "(1, 100), (1, 101), (2, 200), (NULL, 300)", "k, v"),
    ("w", "(1, 5), (2, 6)", "k, v"),
):
    spark.sql(f"SELECT * FROM VALUES {rows} AS s({cols})").write.parquet(f"{root}/{name}")
    spark.read.parquet(f"{root}/{name}").createOrReplaceTempView(name)

NONE = "SELECT k FROM u WHERE k > 9"
for sql in (
    # in
    "SELECT a, a IN (SELECT k FROM u) AS r FROM t",
    "SELECT a, a IN (SELECT k FROM w) AS r FROM t",
    "SELECT a, a NOT IN (SELECT k FROM u) AS r FROM t",
    "SELECT a, a NOT IN (SELECT k FROM w) AS r FROM t",
    f"SELECT a, a IN ({NONE}) AS r FROM t",
    f"SELECT a, a NOT IN ({NONE}) AS r FROM t",
    f"SELECT NULL IN ({NONE}) AS r",
    f"SELECT CAST(NULL AS INT) NOT IN ({NONE}) AS r",
    f"SELECT 1 IN ({NONE}) AS r",
    "SELECT 1 IN (SELECT k FROM u) AS r, 5 IN (SELECT k FROM u) AS s, 5 IN (SELECT k FROM w) AS q",
    "SELECT a FROM t WHERE a IN (SELECT k FROM u)",
    "SELECT a FROM t WHERE a NOT IN (SELECT k FROM u)",
    "SELECT a FROM t WHERE a NOT IN (SELECT k FROM w)",
    f"SELECT a FROM t WHERE a NOT IN ({NONE})",
    f"SELECT a FROM t WHERE a IN ({NONE}) IS NULL",
    "SELECT a FROM t WHERE a IN (SELECT k FROM u) OR b = 40",
    "SELECT a FROM t WHERE a IN (SELECT u.k FROM u WHERE u.v > t.b * 9)",
    "SELECT a FROM t WHERE a NOT IN (SELECT w.k FROM w WHERE w.v > t.b)",
    "SELECT a FROM t WHERE (a, b) IN (SELECT k, v FROM w)",
    "SELECT a FROM t WHERE a IN (SELECT k, v FROM w)",
    "SELECT a FROM t WHERE a IN (SELECT k FROM u ORDER BY v DESC LIMIT 1)",
    "SELECT a FROM t WHERE CAST(a AS BIGINT) IN (SELECT k FROM w)",
    # exists
    "SELECT a FROM t WHERE EXISTS (SELECT 1 FROM u WHERE u.k = t.a)",
    "SELECT a FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.k = t.a)",
    f"SELECT a FROM t WHERE EXISTS ({NONE})",
    "SELECT a, EXISTS (SELECT 1 FROM u WHERE u.k = t.a) AS r FROM t",
    # scalar
    "SELECT a, (SELECT max(k) FROM u) AS m FROM t",
    f"SELECT a, ({NONE}) AS m FROM t",
    "SELECT a, (SELECT k FROM w) AS m FROM t",
    "SELECT a, (SELECT k FROM w) AS m FROM t WHERE a > 9",
    "SELECT a FROM t WHERE b > (SELECT avg(k) FROM u)",
    "SELECT a FROM t WHERE b > (SELECT max(v) FROM w)",
    "SELECT a, (SELECT max(v) FROM u WHERE u.k = t.a) AS m FROM t",
    "SELECT a, (SELECT count(*) FROM u WHERE u.k = t.a) AS n FROM t",
    "SELECT a, (SELECT count(*) + 1 FROM u WHERE u.k = t.a) AS n FROM t",
    "SELECT a, (SELECT count(v) FROM u WHERE u.k = t.a GROUP BY u.k) AS n FROM t",
    "SELECT a FROM t WHERE (SELECT count(*) FROM u WHERE u.k = t.a) = 0",
    "SELECT a, (SELECT v FROM u WHERE u.k = t.a) AS v FROM t",
    "SELECT a, (SELECT v FROM w WHERE w.k = t.a) AS v FROM t",
    "SELECT a, (SELECT k, v FROM w) AS v FROM t",
    "SELECT a, b FROM t ORDER BY (SELECT max(k) FROM u), a",
    "SELECT a, count(*) AS n FROM t GROUP BY a HAVING count(*) > (SELECT min(v) - 100 FROM u)",
):
    print(f"== {sql}")
    try:
        df = spark.sql(sql)
        print("  ", [f"{f.name}:{f.dataType.simpleString()}" for f in df.schema], end=" ")
        print(sorted((tuple(r) for r in df.collect()), key=str))
    except Exception as e:  # noqa: BLE001 - the error class is the finding
        cls = getattr(e, "getErrorClass", lambda: None)()
        print("   raises", cls, str(e).splitlines()[0][:160])
