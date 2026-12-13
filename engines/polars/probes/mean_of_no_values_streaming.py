"""Polars's `mean` of no values, under streaming (#3741, ruling 414 E1).

Run: python mean_of_no_values_streaming.py

For an integer, a double and a decimal argument: a group whose values are all
NULL, no rows at all, a window partition of NULLs, and a rolling frame of NULLs.
"""

import polars as pl

print("polars", pl.__version__)
types = {"int": pl.Int64, "double": pl.Float64, "decimal": pl.Decimal(10, 2)}


def run(lf):
    return lf.collect(engine="streaming")


for name, dt in types.items():
    # A group whose values are all NULL, beside one with values.
    df = pl.DataFrame({"k": [1, 1, 2], "v": pl.Series([None, None, 3], dtype=pl.Int64).cast(dt)})
    g = run(df.lazy().group_by("k").agg(pl.col("v").mean().alias("m")).sort("k"))
    # No rows at all.
    e = run(df.lazy().filter(pl.col("k") == 9).select(pl.col("v").mean().alias("m")))
    # Window: an all-NULL partition, and an empty rolling frame.
    w = run(df.lazy().with_columns(pl.col("v").mean().over("k").alias("m")).sort("k"))
    r = run(
        df.lazy()
        .with_row_index("i")
        .with_columns(pl.col("v").rolling_mean(window_size=2, min_samples=1).alias("m"))
    )
    print(
        name,
        "group",
        g["m"].to_list(),
        g["m"].dtype,
        "| no rows",
        e["m"].to_list(),
        "| over",
        w["m"].to_list(),
        "| rolling",
        r["m"].to_list(),
    )
