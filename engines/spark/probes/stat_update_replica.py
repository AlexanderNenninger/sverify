"""Spark's VAR_POP, COVAR_POP and CORR against replicas of their update in Python doubles (#5240).

One partition, 300 random groups of 3 to 40 pairs. Each form is a replica of the update; the
count is how many groups Spark matched bit for bit. Run: python stat_update_replica.py
"""

import math
import random

from pyspark.sql import SparkSession


def welford(pairs, form):
    """The Welford update. `model`: `d * (z - m')`; `spark`: `d * (d - d / n)` for the variances."""
    n = c = vx = vy = mx = my = 0.0
    for a, b in pairs:
        n += 1.0
        dx, dy = a - mx, b - my
        mx2, my2 = mx + dx / n, my + dy / n
        c += dx * (b - my2)
        if form == "model":
            vx += dx * (a - mx2)
            vy += dy * (b - my2)
        else:
            vx += dx * (dx - dx / n)
            vy += dy * (dy - dy / n)
        mx, my = mx2, my2
    return n, c, vx, vy


def main() -> None:
    rng = random.Random(5)
    data = []
    for _ in range(300):
        scale = 10.0 ** rng.randint(0, 14)
        data.append(
            [
                (scale + rng.uniform(-5, 5), rng.uniform(-3, 9) * scale**0.5)
                for _ in range(rng.randint(3, 40))
            ]
        )
    spark = (
        SparkSession.builder.master("local[1]")
        .config("spark.sql.shuffle.partitions", "1")
        .config("spark.ui.enabled", "false")
        .getOrCreate()
    )
    print("spark", spark.version)
    rows = [(i, a, b) for i, group in enumerate(data) for a, b in group]
    spark.createDataFrame(rows, "g int, x double, y double").createOrReplaceTempView("t")
    out = spark.sql(
        "select var_pop(x), var_pop(y), covar_pop(x, y), corr(x, y) from t group by g order by g"
    ).collect()
    for form in ("model", "spark"):
        replicas = [welford(group, form) for group in data]
        variances = sum(
            (r[0] == v[2] / v[0]) and (r[1] == v[3] / v[0])
            for r, v in zip(out, replicas, strict=True)
        )
        covar = sum(r[2] == v[1] / v[0] for r, v in zip(out, replicas, strict=True))
        corr = sum(
            r[3] == v[1] / math.sqrt(v[2] * v[3]) for r, v in zip(out, replicas, strict=True)
        )
        print(f"{form}: var_pop {variances} covar_pop {covar} corr {corr} of {len(data)}")


if __name__ == "__main__":
    main()
