"""Spark 4.3.0 (ANSI): derived tables, `FROM (SELECT …) s`, as the Spark SQL lift reads them
(#3499). Each case prints its query, then Spark's columns and rows, or the error class.

- names: the alias, its column list and its length, no alias, duplicate names, exact case.
- scope: a table or CTE of the same name, a nested WITH, a read of the sibling relation.
- rows: ORDER BY with and without LIMIT inside, DISTINCT, a set operation, a parenthesized one."""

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
spark.sql(
    "CREATE OR REPLACE TEMP VIEW t AS SELECT * FROM VALUES (1, 10), (2, 20), (2, 30) AS v(a, b)"
)
spark.sql("CREATE OR REPLACE TEMP VIEW u AS SELECT * FROM VALUES (1, 100), (2, 200) AS v(a, c)")

for sql in (
    "SELECT s.a FROM (SELECT a, b FROM t) s",
    "SELECT a FROM (SELECT a, b FROM t)",
    "SELECT x, y FROM (SELECT a, b FROM t) s(x, y)",
    "SELECT x FROM (SELECT a, b FROM t) s(x)",
    "SELECT x FROM (SELECT a FROM t) s(x, y)",
    "WITH s(x) AS (SELECT a, b FROM t) SELECT x FROM s",
    "WITH s(x, y) AS (SELECT a FROM t) SELECT x FROM s",
    "WITH s(x, y) AS (SELECT a, b FROM t) SELECT x, y FROM s",
    "SELECT a FROM (SELECT a, b FROM t) s(x, y)",
    "SELECT t.a FROM (SELECT a FROM t) s",
    "SELECT S.a FROM (SELECT a FROM t) s",
    "SELECT A FROM (SELECT a FROM t) s",
    "SELECT * FROM (SELECT a, a FROM t) s",
    "SELECT 1 AS r FROM (SELECT a, a FROM t) s",
    "SELECT a FROM (SELECT a, a FROM t) s",
    "SELECT u.a FROM (SELECT 7 AS a) u",
    "SELECT s.a, t.a FROM (WITH t AS (SELECT 9 AS a) SELECT a FROM t) s, t",
    "WITH t AS (SELECT 9 AS a) SELECT a FROM (SELECT a FROM t) s",
    "WITH q AS (SELECT 1 AS a) SELECT a FROM (WITH q AS (SELECT 2 AS a) SELECT a FROM q) s",
    "SELECT * FROM t, (SELECT max(c) AS m FROM u WHERE u.a = t.a) s",
    "SELECT * FROM t JOIN (SELECT c FROM u WHERE u.a = t.a) s ON true",
    "SELECT s.a, r.c FROM (SELECT a FROM t) s JOIN (SELECT a, c FROM u) r ON s.a = r.a",
    "SELECT * FROM (SELECT a FROM t) s JOIN (SELECT a, c FROM u) r USING (a)",
    "SELECT s.a, r.c FROM (SELECT a + 1 AS a FROM t) s LEFT JOIN (SELECT a, c FROM u) r"
    " ON s.a = r.a",
    "SELECT a, b FROM (SELECT a, b FROM t ORDER BY b DESC LIMIT 1) s",
    "SELECT sum(a) AS n FROM (SELECT a FROM t ORDER BY b) s",
    "SELECT count(*) AS n FROM (SELECT DISTINCT a FROM t) s",
    "SELECT a FROM (SELECT a FROM t UNION ALL SELECT a FROM u) s",
    "SELECT a FROM ((SELECT a FROM t)) s",
    "SELECT a FROM ((SELECT a FROM t) UNION (SELECT a FROM u)) s",
    "(SELECT a FROM t ORDER BY a LIMIT 1) UNION ALL SELECT c FROM u",
    "(SELECT a FROM t) EXCEPT (SELECT 1)",
    # A clause after the parentheses.
    "SELECT b FROM ((SELECT b FROM t) ORDER BY b DESC LIMIT 1) s",
    "SELECT b FROM ((SELECT b FROM t ORDER BY b LIMIT 2) ORDER BY b DESC LIMIT 1) s",
    "SELECT b FROM ((SELECT b FROM t ORDER BY b) OFFSET 1) s",
    "SELECT a FROM t UNION ALL ((SELECT c FROM u) LIMIT 0)",
    "SELECT x FROM (SELECT * FROM t) s(x)",
    "SELECT a FROM t UNION ALL (SELECT c FROM u ORDER BY c DESC LIMIT 1)",
    "SELECT m FROM (SELECT a, max(b) AS m FROM t GROUP BY a) s WHERE m > 10",
    "SELECT r FROM (SELECT b, row_number() OVER (PARTITION BY a ORDER BY b DESC) AS r FROM t) s"
    " WHERE r = 1",
    "SELECT s.x FROM (SELECT a AS x, x + 1 AS y FROM t) s",
):
    print(f"== {sql}")
    try:
        df = spark.sql(sql)
        print("  ", df.columns, sorted((tuple(r) for r in df.collect()), key=str))
    except Exception as e:  # noqa: BLE001 - the error class is the finding
        cls = getattr(e, "getErrorClass", lambda: None)()
        print("   raises", cls, str(e).splitlines()[0][:160])
