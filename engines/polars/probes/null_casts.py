"""Does a cast of a column that is NULL on every row keep each NULL, to every type and back to
`Null`? (polars-null-casts, #7087)

    python engines/polars/probes/null_casts.py
"""

import os
import platform
import subprocess
import sys


def main():
    import polars as pl

    types = {
        "Int64": pl.Int64,
        "Float64": pl.Float64,
        "Boolean": pl.Boolean,
        "String": pl.String,
        "Date": pl.Date,
        "Time": pl.Time,
        "Datetime": pl.Datetime("us"),
        "Datetime UTC": pl.Datetime("us", "UTC"),
        "Duration": pl.Duration("us"),
        "Decimal": pl.Decimal(38, 2),
        "List": pl.List(pl.String),
        "Struct": pl.Struct({"a": pl.String, "b": pl.List(pl.Int64)}),
    }
    wrong = 0
    for engine in ("streaming", "in-memory"):
        for rows in (0, 1, 3, 20_000):
            null = pl.LazyFrame({"x": pl.Series([None] * rows, dtype=pl.Null)})
            whole = pl.LazyFrame({"x": pl.Series([None] * rows, dtype=pl.Int64)})
            held = pl.LazyFrame(
                {"x": [{"f": None, "l": [None, None]}] * rows},
                schema={"x": pl.Struct({"f": pl.Int64, "l": pl.List(pl.Int64)})},
            )
            for name, t in types.items():
                x, field = pl.col("x"), pl.col("x").struct.field
                shapes = {
                    "Null": (null, x.cast(t), t, None),
                    "Null and back": (null, x.cast(t).cast(pl.Null), pl.Null, None),
                    "Int64": (whole, x.cast(t), t, None),
                    "a field": (held, field("f").cast(t), t, None),
                    "elements": (
                        held,
                        field("l").list.eval(pl.element().cast(t)),
                        pl.List(t),
                        [None, None],
                    ),
                }
                for shape, (lf, e, dtype, want) in shapes.items():
                    got = lf.select(o=e).collect(engine=engine)["o"]
                    if got.dtype != dtype or got.to_list() != [want] * rows:
                        wrong += 1
                        print("WRONG", engine, rows, name, shape, got.dtype, got.to_list()[:3])
    print(f"{pl.__version__}: {len(types)} types, {wrong} wrong")


if __name__ == "__main__":
    if os.environ.get("POLARS_MAX_THREADS"):
        main()
    else:
        print(platform.system(), platform.machine())
        for threads, morsel in (("1", None), ("4", None), ("4", "64")):
            env = dict(os.environ, POLARS_MAX_THREADS=threads)
            if morsel:
                env["POLARS_IDEAL_MORSEL_SIZE"] = morsel
            print(f"== {threads} threads, morsels of {morsel or 'the default size'}", flush=True)
            subprocess.run([sys.executable, __file__], env=env, check=True)
