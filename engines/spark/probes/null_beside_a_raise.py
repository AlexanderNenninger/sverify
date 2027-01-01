"""Does `+` skip its right side on a row whose left side is NULL (#6724, F681 B)?

It does, but not where the right side repeats a text: Spark's elimination of common
subexpressions computes that text before the `+`. `abs` repeats its operand in a `CASE`,
so whether the guarded cast below raises depends on whether its copies have one text. Each
query runs as sverify writes it, with and without `binds_in_arms`, which computes a repeated
operand once. The reference raises on the row in every case.

`python null_beside_a_raise.py` prints what each form gives in each configuration."""

import dataclasses
import json
import tempfile

import ibis
from pyspark.sql import SparkSession

from sverify.ibis_substrait import to_substrait_json
from sverify.sql import to_sql
from sverify_spark.dialect import SPARK, SPARK_CONF


class _Direct(type(SPARK)):
    binds_in_arms = False


DIRECT = _Direct(**{f.name: getattr(SPARK, f.name) for f in dataclasses.fields(SPARK)})
ROWS = "(1e300D, CAST(NULL AS BIGINT)), (1.0D, 1L)"
CONFIGURATIONS = {  # whole-stage code, factory mode, elimination of common subexpressions
    "default": ("true", "FALLBACK", "true"),
    "no elimination": ("true", "FALLBACK", "false"),
    "interpreted": ("false", "NO_CODEGEN", "true"),
}


def queries() -> dict[str, ibis.Table]:
    t = ibis.table({"x": "float64", "k": "int64"}, name="t")
    cast = (t.x + 1.0).cast("int64")
    return {
        "k + abs(CAST(x + 1.0 AS BIGINT))": t.select(q=t.k + cast.abs()),
        "k + abs(CAST(x AS BIGINT))": t.select(q=t.k + t.x.cast("int64").abs()),
        "k + CAST(x + 1.0 AS BIGINT)": t.select(q=t.k + cast),
    }


def answer(spark: SparkSession, query: str) -> str:
    try:
        return str([r[0] for r in spark.sql(query).collect()])
    except Exception as e:
        text = " ".join(str(e).split())
        return "raises: out of range" if "out of range" in text else f"OTHER {text[:200]}"


def main() -> None:
    builder = SparkSession.builder.master("local[1]").config("spark.ui.enabled", "false")
    for name, value in dict(SPARK_CONF).items():
        builder = builder.config(name, value)
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("OFF")
    # From a file: over VALUES, the optimizer would compute the query itself.
    path = f"{tempfile.mkdtemp()}/t"
    spark.sql(f"SELECT * FROM VALUES {ROWS} AS v(x, k)").write.parquet(path)
    spark.read.parquet(path).createOrReplaceTempView("t")
    for name, expr in queries().items():
        plan = json.loads(to_substrait_json(expr).replace("sverify_and", "and"))
        direct, bound = to_sql(plan, DIRECT), to_sql(plan, SPARK)
        print(f"{name}{' (one text)' if direct == bound else ''}")
        for configuration, (whole, mode, eliminate) in CONFIGURATIONS.items():
            spark.conf.set("spark.sql.codegen.wholeStage", whole)
            spark.conf.set("spark.sql.codegen.factoryMode", mode)
            spark.conf.set("spark.sql.subexpressionElimination.enabled", eliminate)
            print(f"  {configuration}: {answer(spark, direct)} | {answer(spark, bound)}")


if __name__ == "__main__":
    main()
