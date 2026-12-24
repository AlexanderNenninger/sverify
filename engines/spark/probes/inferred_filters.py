"""Filters that Spark infers across a join's equality (spark-exec-evaluation-order, #5151,
ruling 519): from `t.i = u.k` and a filter on `t.i`, `InferFiltersFromConstraints` makes the
same filter of `u.k` and evaluates it on `u`, also on rows the join drops. For each kind of
join, equality and place of the filter, and for queries whose join Spark makes itself (`IN`,
`EXISTS`): the predicates of the optimised plan that the query does not have, and whether the
query raises where only `u.k` overflows. With today's defaults, with
`spark.sql.constraintPropagation.enabled` off, and with the rule excluded. One line per case."""

import re
import shutil
import tempfile

from pyspark.sql import SparkSession

RULE = "org.apache.spark.sql.catalyst.optimizer.InferFiltersFromConstraints"
CONFS = {
    "default": {},
    "propagation off": {"spark.sql.constraintPropagation.enabled": "false"},
    "rule excluded": {"spark.sql.optimizer.excludedRules": RULE},
}
JOINS = ("INNER", "LEFT", "RIGHT", "FULL", "LEFT SEMI", "LEFT ANTI")
EQUALITIES = {"column": "t.i = u.k", "expression": "t.i + 0 = u.k", "null-safe": "t.i <=> u.k"}

builder = SparkSession.builder.master("local[2]")
spark = builder.config("spark.sql.ansi.enabled", "true").getOrCreate()
spark.sparkContext.setLogLevel("OFF")
# Files, so that the plan reads nullable columns by their names.
data = tempfile.mkdtemp()
spark.range(1, 3).selectExpr("id AS i", "id AS x").write.parquet(f"{data}/t")
big = "SELECT IF(id = 1, 1, 9223372036854775807) AS k, id AS v FROM range(1, 3)"
spark.sql(big).write.parquet(f"{data}/u")
for view in ("t", "u"):
    spark.read.parquet(f"{data}/{view}").createOrReplaceTempView(view)


def predicates(plan: str) -> list[str]:
    """The filters and join conditions of an optimised plan, without expression ids."""
    lines = [re.sub(r"#\d+L?", "", line) for line in plan.splitlines()]
    return [line.strip(" :+-|") for line in lines if re.search(r"\b(Filter|Join)\b", line)]


#: Queries without a join in their text, or with more between the filter and the join.
OTHERS = {
    "above NOT IN": "SELECT i FROM (SELECT i FROM t WHERE i NOT IN (SELECT k FROM u)) q "
    "WHERE i + i > 1",
    "beside NOT IN": "SELECT i FROM t WHERE i NOT IN (SELECT k FROM u) AND i + i > 1",
    "above IN": "SELECT i FROM (SELECT i FROM t WHERE i IN (SELECT k FROM u)) q WHERE i + i > 1",
    "above EXISTS": "SELECT i FROM (SELECT i FROM t WHERE EXISTS (SELECT 1 FROM u WHERE u.k = t.i))"
    " q WHERE i + i > 1",
    "above NOT EXISTS": "SELECT i FROM (SELECT i FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE "
    "u.k = t.i)) q WHERE i + i > 1",
    "on a grouping key": "SELECT i FROM (SELECT t.i, count(*) AS n FROM t JOIN u ON t.i = u.k "
    "GROUP BY t.i) q WHERE i + i > 1",
    "above an IN, joined": "SELECT q.i FROM (SELECT i FROM t WHERE i IN (SELECT k FROM u)) q "
    "JOIN u ON u.k = q.i WHERE q.i + q.i > 1",
}

queries = {
    f"{join:9} | {name:10} | {place:16}": f"SELECT t.i, t.x FROM t {join} JOIN u ON {on} "
    f"{'WHERE' if place == 'above' else 'AND'} t.i + t.i > 1"
    for join in JOINS
    for name, on in EQUALITIES.items()
    for place in ("above", "in the condition")
} | {f"{name:41}": q for name, q in OTHERS.items()}

for shape, query in queries.items():
    for conf, settings in CONFS.items():
        for k, v in settings.items():
            spark.conf.set(k, v)
        df = spark.sql(query)
        found = predicates(df._jdf.queryExecution().optimizedPlan().toString())
        other = [p for p in found if p.startswith("Filter") and "(k + k)" in p]
        nulls = [p for p in found if p.startswith("Filter") and "isnotnull" in p]
        try:
            result = f"{len(df.collect())} rows"
        except Exception as e:  # noqa: BLE001 - the probe's result
            codes = re.findall(r"\[([A-Z_]+)", str(e))
            result = f"raises {codes[0] if codes else type(e).__name__}"
        for k in settings:
            spark.conf.unset(k)
        print(
            f"{shape} | {conf:15} | copied to u: {bool(other)!s:5} "
            f"| IS NOT NULL added: {len(nulls)} | {result}"
        )
shutil.rmtree(data)
