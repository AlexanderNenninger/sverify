"""Spark 4.3.0 (ANSI): date and timestamp literals, strings beside a date or a timestamp, and
casts between them, as the Spark SQL lift reads them (#3499). Each case prints its query, then
Spark's columns, types and rows, or the error class Spark raises.

- literal: `DATE '…'`, `TIMESTAMP_NTZ '…'` and `TIMESTAMP '…'`, by the spelling of the text.
- beside: a string constant compared with a DATE and a TIMESTAMP_NTZ column, by its spelling.
- types: a DATE compared with a TIMESTAMP_NTZ, in a CASE and in a UNION.
- cast: `CAST` of a constant, of a string column and between the types.
- setting: what a plain `TIMESTAMP` is under each `spark.sql.timestampType`, and the offsets.

The table is read from Parquet, so no optimizer rule folds the columns away."""

import tempfile

from pyspark.sql import SparkSession

spark = (
    SparkSession.builder.master("local[2]")
    .config("spark.sql.ansi.enabled", "true")
    .config("spark.sql.session.timeZone", "Europe/Berlin")
    .config("spark.ui.enabled", "false")
    .config("spark.ui.showConsoleProgress", "false")
    .config("spark.sql.shuffle.partitions", "2")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("OFF")
print("spark", spark.version)
root = tempfile.mkdtemp()
spark.sql(
    "SELECT id, CAST(d AS DATE) AS d, CAST(n AS TIMESTAMP_NTZ) AS n, s FROM VALUES"
    " (1, '2024-02-29', '2024-02-29 00:00:00', '2024-02-29'),"
    " (2, '2024-03-01', '2024-02-29 10:30:00.000001', '2024-03-01 10:30:00'),"
    " (3, NULL, NULL, NULL), (4, '0001-01-01', '9999-12-31 23:59:59.999999', ' 2024-2-29 ')"
    " AS s(id, d, n, s)"
).write.parquet(f"{root}/t")
spark.read.parquet(f"{root}/t").createOrReplaceTempView("t")

DATES = (
    ["2024-02-29", " 2024-02-29 ", "2024-2-29", "2024-02", "2024", "+2024-02-29", "20240229"]
    + ["2024-02-29T", "2024-02-29 10:30:00", "2024-02-29T10:30:00Z", "2024-02-30", "02-29-2024"]
    + ["0000-12-31", "9999-12-31", "+10000-01-01", "-0001-01-01", "epoch", "today", ""]
)
STAMPS = (
    [
        "2024-02-29 10:30:00",
        "2024-02-29T10:30:00",
        "2024-02-29",
        "2024-02-29 10:30",
        "2024-02-29 10",
    ]
    + ["2024-02-29 10:30:00.000001", "2024-02-29 10:30:00.0000019", "2024-02-29 10:30:00.5"]
    + [
        "2024-2-29 1:2:3",
        " 2024-02-29 10:30:00 ",
        "2024-02-29 10:30:00Z",
        "2024-02-29 10:30:00+02:00",
    ]
    + ["2024-02-29 24:00:00", "2024-02-29 10:30:60", "2024-02-30 00:00:00", "10:30:00", "now", ""]
)
CASES = [f"SELECT DATE '{x}' AS r" for x in DATES]
CASES += [f"SELECT {t} '{x}' AS r" for t in ("TIMESTAMP_NTZ", "TIMESTAMP") for x in STAMPS]
CASES += [f"SELECT id FROM t WHERE d = '{x}'" for x in DATES]
CASES += [f"SELECT id FROM t WHERE n = '{x}'" for x in STAMPS]
CASES += [f"SELECT CAST('{x}' AS DATE) AS r" for x in DATES]
CASES += [f"SELECT CAST('{x}' AS TIMESTAMP_NTZ) AS r" for x in STAMPS]
CASES += [
    "SELECT id FROM t WHERE d < '2024-03-01'",
    "SELECT id FROM t WHERE '2024-03-01' > d",
    "SELECT id FROM t WHERE d <=> '2024-02-29'",
    "SELECT id FROM t WHERE d <=> CAST(NULL AS STRING)",
    "SELECT id FROM t WHERE d IN ('2024-02-29', '2024-03-01')",
    "SELECT id FROM t WHERE d NOT IN ('2024-02-29', NULL)",
    "SELECT id FROM t WHERE d BETWEEN '2024-02-29' AND '2024-12-31'",
    "SELECT id FROM t WHERE n BETWEEN '2024-02-29' AND '2024-03-01'",
    "SELECT id, coalesce(d, '2024-01-01') AS r FROM t",
    "SELECT id, CASE WHEN id = 1 THEN d ELSE '2024-01-01' END AS r FROM t",
    "SELECT id, coalesce(n, '2024-01-01') AS r FROM t",
    "SELECT d AS r FROM t UNION ALL SELECT '2024-01-01'",
    "SELECT min('2024-01-01') AS r, max(d) AS m FROM t",
    # types
    "SELECT id FROM t WHERE d = n",
    "SELECT id FROM t WHERE d < n",
    "SELECT id FROM t WHERE d = TIMESTAMP_NTZ '2024-02-29 00:00:00'",
    "SELECT id FROM t WHERE d < TIMESTAMP_NTZ '2024-02-29 10:00:00'",
    "SELECT id FROM t WHERE n >= DATE '2024-02-29'",
    "SELECT id FROM t WHERE n = DATE '2024-02-29'",
    "SELECT id FROM t WHERE d IN (TIMESTAMP_NTZ '2024-02-29 00:00:00', DATE '2024-03-01')",
    "SELECT id, coalesce(d, n) AS r FROM t",
    "SELECT d AS r FROM t UNION ALL SELECT n FROM t",
    "SELECT id FROM t WHERE d = TIMESTAMP '2024-02-29 00:00:00'",
    "SELECT id FROM t WHERE n = TIMESTAMP '2024-02-29 00:00:00'",
    # cast
    "SELECT id, CAST(d AS TIMESTAMP_NTZ) AS r FROM t",
    "SELECT id, CAST(n AS DATE) AS r FROM t",
    "SELECT id, CAST(d AS TIMESTAMP) AS r FROM t",
    "SELECT id, CAST(s AS DATE) AS r FROM t",
    "SELECT id, CAST(s AS TIMESTAMP_NTZ) AS r FROM t",
    "SELECT id, CAST(d AS STRING) AS r, CAST(n AS STRING) AS q FROM t",
    "SELECT id, CAST(CAST('2024-02-29' AS DATE) AS TIMESTAMP_NTZ) AS r FROM t",
    "SELECT CAST(NULL AS DATE) AS r, CAST(NULL AS TIMESTAMP_NTZ) AS q",
    "SELECT id FROM t WHERE s = DATE '2024-02-29'",
    "SELECT id FROM t WHERE id < 2 AND s = d",
]
OFFSETS = ["10:30:00Z", "10:30:00+02", "10:30:00+0200", "10:30:00+02:00", "10:30:00+18:00"] + [
    "10:30:00+18:01",
    "10:30:00+02:60",
    "10:30+02:00",
    "10:30Z",
    "10:30:00 UTC",
]
SETTING = [
    f"SELECT {form} AS r"
    for x in (f"2024-02-29 {time}" for time in OFFSETS)
    for form in (f"TIMESTAMP '{x}'", f"CAST('{x}' AS TIMESTAMP)", f"CAST('{x}' AS TIMESTAMP_LTZ)")
]
SETTING += [
    "SELECT TIMESTAMP('2024-02-29 10:30:00') AS r",
    "SELECT TIMESTAMP('2024-02-29 10:30:00+02:00') AS r",
    "SELECT CAST(TIMESTAMP_LTZ '2024-02-29 10:30:00+02:00' AS TIMESTAMP) AS r",
    "SELECT CAST(DATE '2024-02-29' AS TIMESTAMP) AS r",
    "SELECT TIMESTAMP '2024-02-29 10:30:00' AS r",
    "SELECT DATE '\u00a02024-02-29' AS r",
]
setting = "spark.sql.timestampType"
runs = [("TIMESTAMP_LTZ", q) for q in CASES]
runs += [(kind, q) for kind in ("TIMESTAMP_LTZ", "TIMESTAMP_NTZ") for q in SETTING]
for kind, sql in runs:
    if spark.conf.get(setting) != kind:
        spark.conf.set(setting, kind)
        print("##", setting, kind)
    print("--", sql)
    try:
        df = spark.sql(sql)
        texts = df.selectExpr(*(f"CAST(`{c}` AS STRING) AS `{c}`" for c in df.columns))
        rows = sorted((tuple(r) for r in texts.collect()), key=str)
        print("  ", [f"{c}: {t}" for c, t in df.dtypes], rows)
    except Exception as e:  # noqa: BLE001 - the error class is what the probe records
        print("  ", str(e).strip().split("]")[0].split("[")[-1][:90])
