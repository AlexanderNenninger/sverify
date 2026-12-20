"""A decimal truncated toward zero at 38 digits in Spark, and its cast to
`BIGINT` (#4665, ruling 485).

The writer's `decimal_to_wide` gives `dtrunc` of a `DECIMAL(p, s)` as
`CAST(CASE WHEN floor(x) < 0 THEN ceil(x) ELSE floor(x) END AS DECIMAL(38,0))`, and
`narrow` tests the 64-bit range on that value before the cast to `BIGINT`,
which then cannot fail. Is that expression the exact truncation at every
precision and scale, and of which type are `floor` and `ceil`? And does a cast
of a decimal outside 64 bits to `BIGINT` raise Spark's own error, before a
guard of the plan around it can test the range?

Each `(p, s)` of the grid is probed with zero, the smallest step, values on
either side of a whole number, the largest value and NULL, each sign. Each
query runs with ANSI on and off, on the folded path (a query over `VALUES`)
and the codegen path (`ConvertToLocalRelation` and `ConstantFolding`
excluded). Prints each mismatch against Python's exact truncation, and a
count per run.
"""

import sys
from decimal import Decimal, localcontext

import pyspark
from pyspark.sql import SparkSession

SCALES = (0, 1, 2, 4, 10, 18, 19, 20, 30, 37, 38)


def grid() -> list[tuple[int, int]]:
    out = []
    for s in SCALES:
        for p in sorted({max(s, 1), s + 1, min(38, s + 19), 38}):
            if s <= p <= 38:
                out.append((p, s))
    return out


def values(p: int, s: int) -> list[Decimal]:
    with localcontext() as c:
        c.prec = 100
        ulp = Decimal(1).scaleb(-s)
        top = Decimal(10) ** (p - s) - ulp  # the largest DECIMAL(p, s)
        xs = {Decimal(0), ulp, top}
        if p - s >= 1:
            xs |= {Decimal(1) - ulp, Decimal(1), Decimal(1) + ulp, top - Decimal(1)}
            xs |= {Decimal(5) / 10 if s >= 1 else Decimal(0)}
        xs = {x for x in xs if 0 <= x <= top}
        return sorted({*xs, *(-x for x in xs)})


def trunc(x: Decimal) -> Decimal:
    with localcontext() as c:
        c.prec = 100
        return x.to_integral_value(rounding="ROUND_DOWN")


#: The truncation the writer gives. It tests the sign on `floor(x)`, an integer
#: at scale 0, which compares with 0 exactly: `x < 0` compares at the common
#: type of `DECIMAL(p, s)` and 0's `DECIMAL(10, 0)`, which past 38 digits rounds
#: `x` (spark-decimal-compare-scale), so -1E-38 of `DECIMAL(38,38)` is not
#: below 0 there, and `floor` gives -1 (`COMPARED`, printed as `steps`).
WIDE = "CAST(CASE WHEN floor(x) < 0 THEN ceil(x) ELSE floor(x) END AS DECIMAL(38,0))"
COMPARED = "CAST(CASE WHEN x < 0 THEN ceil(x) ELSE floor(x) END AS DECIMAL(38,0))"

BASE = {
    "spark.ui.enabled": "false",
    "spark.sql.shuffle.partitions": "2",
    "spark.sql.session.timeZone": "UTC",
}
CODEGEN = (
    "org.apache.spark.sql.catalyst.optimizer.ConvertToLocalRelation,"
    "org.apache.spark.sql.catalyst.optimizer.ConstantFolding"
)


def query(p: int, s: int, xs: list[Decimal]) -> str:
    rows = ", ".join(f"(CAST('{x}' AS DECIMAL({p},{s})))" for x in xs)
    rows += f", (CAST(NULL AS DECIMAL({p},{s})))"
    return (
        f"SELECT x, {WIDE}, typeof(floor(x)), typeof(ceil(x)), typeof({WIDE}) "
        f"FROM VALUES {rows} AS t(x)"
    )


#: The `(p, s)` whose values between -1 and 1 the edge sweep probes.
EDGES = ((38, 38), (37, 37), (38, 37), (36, 36), (38, 30), (30, 30), (20, 20), (19, 19), (18, 18))

#: The casts to `BIGINT`: in range at the bounds, and one past each.
BOUNDS = (2**63 - 1, -(2**63), 2**63, -(2**63) - 1)


def main() -> None:
    builder = SparkSession.builder.master("local[2]")
    for k, v in BASE.items():
        builder = builder.config(k, v)
    spark = builder.getOrCreate()
    spark.sparkContext.setLogLevel("OFF")
    java = spark.sparkContext._jvm.System.getProperty("java.version")
    print("pyspark", pyspark.__version__, "java", java, sys.platform)
    for ansi in ("true", "false"):
        spark.conf.set("spark.sql.ansi.enabled", ansi)
        for path, rules in (("folded", ""), ("codegen", CODEGEN)):
            spark.conf.set("spark.sql.optimizer.excludedRules", rules)
            checked = bad = 0
            types = set()
            for p, s in grid():
                xs = values(p, s)
                for r in spark.sql(query(p, s, xs)).collect():
                    x, wide, tf, tc, tw = r
                    checked += 1
                    want = None if x is None else trunc(x)
                    if wide != want:
                        bad += 1
                        print(f"ansi={ansi} {path} MISMATCH ({p},{s}) x={x}: {wide} != {want}")
                    types.add((p, s, tf, tc, tw))
            for p, s, tf, tc, tw in sorted(types):
                # Scale 0 keeps its type; else one more integer digit, at most 38.
                want = f"decimal({p if s == 0 else min(38, p - s + 1)},0)"
                if (tf, tc, tw) != (want, want, "decimal(38,0)"):
                    print(f"ansi={ansi} {path} TYPE ({p},{s}): floor {tf}, ceil {tc}, wide {tw}")
            print(f"ansi={ansi} {path} trunc: {checked} rows, {bad} mismatched, {len(types)} types")
            # Values above -1 and below +1, at many digits, where `ceil` and
            # `floor` must give 0: every m · 10^-k of the scales near 38.
            edge = []
            for p, s in EDGES:
                for k in range(1, s + 1):
                    for m in (1, 2, 5, 9):
                        sql = (
                            f"SELECT ceil(CAST('-{m}E-{k}' AS DECIMAL({p},{s}))), "
                            f"floor(CAST('{m}E-{k}' AS DECIMAL({p},{s}))), {WIDE} "
                            f"FROM VALUES (CAST('-{m}E-{k}' AS DECIMAL({p},{s}))) AS t(x)"
                        )
                        c, f, w = spark.sql(sql).collect()[0]
                        if (c, f, w) != (0, 0, 0):
                            edge.append(f"({p},{s}) -{m}E-{k}: ceil {c}, floor of + {f}, wide {w}")
            print(f"ansi={ansi} {path} edges: {len(edge)} off", *edge[:12], sep="\n  ")
            # The steps of the wide truncation, one by one, where it is off.
            for v in ("-1E-38", "-2E-38", "-5E-38"):
                parts = {
                    "ceil(x)": "ceil(x)",
                    "x < 0": "x < 0",
                    "floor(x) < 0": "floor(x) < 0",
                    "compared": COMPARED,
                    "wide": WIDE,
                }
                cols = ", ".join(parts.values())
                sql = f"SELECT {cols} FROM VALUES (CAST('{v}' AS DECIMAL(38,38))) AS t(x)"
                got = spark.sql(sql).collect()[0]
                shown = ", ".join(f"{k} {g}" for k, g in zip(parts, got, strict=True))
                print(f"ansi={ansi} {path} steps {v}: {shown}")
            for b in BOUNDS:
                sql = f"SELECT CAST(x AS BIGINT) FROM VALUES (CAST('{b}' AS DECIMAL(38,0))) AS t(x)"
                try:
                    got = str(spark.sql(sql).collect()[0][0])
                except Exception as e:  # noqa: BLE001 - Spark raises a variety
                    got = "error " + str(e).splitlines()[0][:160]
                print(f"ansi={ansi} {path} cast {b} to BIGINT: {got}")
    spark.stop()


if __name__ == "__main__":
    main()
