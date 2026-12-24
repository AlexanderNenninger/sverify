"""Spark 4.3.0 (ANSI): equality of two columns of the type `void`, such as `NULL AS n` (#5471).
Each case prints its query and, for each kind of table, Spark's rows.

- set: `EXCEPT` and `INTERSECT`, distinct and ALL, with a void column on one side and on both.
- join: `<=>` and `=` of two void columns as a join's condition and in a correlated EXISTS,
  and other ways to write `<=>`.
- group: `UNION`, `DISTINCT`, `GROUP BY` and `IN`, which match the NULLs.

The table is `VALUES`, which Spark reads as a local relation, and the same rows in Parquet,
where the optimizer folds the NULL away before the join."""

import tempfile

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
root = tempfile.mkdtemp()
rows = spark.sql("SELECT * FROM VALUES (1, CAST(NULL AS INT)), (2, 3), (NULL, NULL) AS t(a, b)")
rows.createOrReplaceTempView("local")
rows.write.parquet(f"{root}/t")
spark.read.parquet(f"{root}/t").createOrReplaceTempView("file")

VOID = "(SELECT a, NULL AS n FROM {t})"
PADDED = f"SELECT x.a, y.n FROM {{t}} x LEFT JOIN {VOID} y ON x.a = y.a"
BOTH = "(x.n IS NULL AND y.n IS NULL)"
CASES = (
    # set
    "SELECT a, NULL AS n FROM {t} EXCEPT SELECT a, NULL AS n FROM {t}",
    "SELECT a, NULL AS n FROM {t} INTERSECT SELECT a, NULL AS n FROM {t}",
    "SELECT a, NULL AS n FROM {t} EXCEPT ALL SELECT a, NULL AS n FROM {t}",
    "SELECT a, NULL AS n FROM {t} INTERSECT ALL SELECT a, NULL AS n FROM {t}",
    "SELECT a, NULL AS n FROM {t} EXCEPT SELECT a, CAST(NULL AS INT) AS n FROM {t}",
    f"{PADDED} EXCEPT {PADDED}",
    # join
    f"SELECT count(*) AS c FROM {VOID} x JOIN {VOID} y ON x.n <=> y.n",
    f"SELECT count(*) AS c FROM {VOID} x JOIN {VOID} y ON x.n = y.n",
    f"SELECT a FROM {VOID} x WHERE EXISTS (SELECT 1 FROM {VOID} y WHERE x.n <=> y.n)",
    f"SELECT count(*) AS c FROM {VOID} x JOIN {VOID} y ON NOT (x.n IS DISTINCT FROM y.n)",
    f"SELECT count(*) AS c FROM {VOID} x JOIN {VOID} y ON x.n = y.n OR {BOTH}",
    f"SELECT count(*) AS c FROM {VOID} x JOIN {VOID} y ON NOT (x.n <> y.n) OR {BOTH}",
    f"SELECT count(*) AS c FROM {VOID} x JOIN {VOID} y ON x.n IN (y.n) OR {BOTH}",
    f"SELECT a, n <=> NULL AS r FROM {VOID} x",
    # group
    "SELECT a, NULL AS n FROM {t} UNION SELECT a, NULL AS n FROM {t}",
    "SELECT DISTINCT NULL AS n FROM {t}",
    f"SELECT n, count(*) AS c FROM {VOID} x GROUP BY n",
    f"SELECT a FROM {VOID} x WHERE n IN (SELECT n FROM {VOID} y)",
)
for sql in CASES:
    print("--", sql)
    for table in ("local", "file"):
        got = sorted((tuple(r) for r in spark.sql(sql.format(t=table)).collect()), key=str)
        print(f"   {table}:", got)
