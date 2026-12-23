"""Spark's merge of partitions for VAR_POP, COVAR_POP and CORR, bit for bit (#5240).

300 random groups of 4 to 48 pairs over 4 partitions, against replicas of the update and the
merge in Python doubles. The order in which the partitions reach the merge isn't fixed, so a
group matches where one of the 24 orders gives Spark's value. `duckdb` multiplies the merge's
term as DuckDB does, `dx * dy * n2 * n1 / n`. Run: python stat_merge_replica.py
"""

import itertools
import math
import random

from pyspark.sql import SparkSession

EMPTY = (0.0,) * 7


def update(s, x, y):
    """`(n, mx, my, sxx, sxy, syy)` as `CORR` and `COVAR_POP` keep them, and `VAR_POP`'s `m2`."""
    n, mx, my, sxx, sxy, syy, m2 = s
    n += 1.0
    dx, dy = x - mx, y - my
    dxn, dyn = dx / n, dy / n
    mx, my = mx + dxn, my + dyn
    return (
        n,
        mx,
        my,
        sxx + dx * (x - mx),
        sxy + dx * (y - my),
        syy + dy * (y - my),
        m2 + dx * (dx - dxn),
    )


def merge(left, right, form):
    n1, n2 = left[0], right[0]
    if n1 == 0:
        return right
    if n2 == 0:
        return left
    n = n1 + n2
    dx, dy = right[1] - left[1], right[2] - left[2]

    def term(a, b):
        return a * (b / n) * n1 * n2 if form == "spark" else a * b * n2 * n1 / n

    return (
        n,
        left[1] + dx / n * n2,
        left[2] + dy / n * n2,
        left[3] + right[3] + term(dx, dx),
        left[4] + right[4] + term(dx, dy),
        left[5] + right[5] + term(dy, dy),
        left[6] + right[6] + term(dx, dx),
    )


def results(s):
    return s[6] / s[0], s[4] / s[0], s[4] / math.sqrt(s[3] * s[5])


def main(groups=300, partitions=4):
    rng = random.Random(5240)
    data = []
    for _ in range(groups):
        a, b = 10.0 ** rng.randint(-3, 14), 10.0 ** rng.randint(-3, 8)
        data.append(
            [
                [
                    (a + rng.uniform(-5, 5), b + rng.uniform(-9, 9))
                    for _ in range(rng.randint(1, 12))
                ]
                for _ in range(partitions)
            ]
        )
    parts = [
        [(g, x, y) for g, group in enumerate(data) for x, y in group[p]] for p in range(partitions)
    ]
    spark = (
        SparkSession.builder.master(f"local[{partitions}]")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.sql.adaptive.enabled", "false")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    rows = spark.sparkContext.parallelize(range(partitions), partitions).flatMap(parts.__getitem__)
    spark.createDataFrame(rows, "g int, x double, y double").createOrReplaceTempView("t")
    print("spark", spark.version, "partitions", spark.table("t").rdd.getNumPartitions())
    stats = "var_pop(x), covar_pop(x, y), corr(x, y)"
    for name, extra in (("alone", ""), ("beside a DISTINCT", ", count(DISTINCT y)")):
        out = spark.sql(f"SELECT g, {stats}{extra} FROM t GROUP BY g").collect()
        got = {r[0]: tuple(r[1:4]) for r in out}
        for form in ("spark", "duckdb"):
            hits, every = [0, 0, 0], 0
            for g, group in enumerate(data):
                states = []
                for pairs in group:
                    s = EMPTY
                    for x, y in pairs:
                        s = update(s, x, y)
                    states.append(s)
                found = set()
                for order in itertools.permutations(states):
                    s = EMPTY
                    for part in order:
                        s = merge(s, part, form)
                    found.add(results(s))
                every += got[g] in found
                for i in range(3):
                    hits[i] += any(f[i] == got[g][i] for f in found)
            print(
                f"{name}, {form}: var_pop {hits[0]} covar_pop {hits[1]} corr {hits[2]},"
                f" all three in one order {every}, of {groups}"
            )


if __name__ == "__main__":
    main()
