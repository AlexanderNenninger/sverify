"""Does `x / (y * (1.0 - x.is_null()))` divide exactly, however Polars holds `x` and `y`? (#5996)

Prints one line for each configuration (engine, threads, morsel) with the shapes that differ from
IEEE's quotient, for sverify's form (none may) and for the forms that fail, which show that the
probe tells the two kernels apart: `python exact_division.py` runs every configuration.
"""

import math
import os
import random
import struct
import subprocess
import sys
import tempfile

BIG = 49 * 2.0**1018  # by 49/64: infinity, and the largest double through the reciprocal
DIVISORS = [49.0, 3.0, 0.1, 49 / 64, 1e-300, 7e200, -13.7, math.inf, math.nan, 0.0, -0.0, 1e-310]


def ieee(a, b):
    if a is None or b is None:
        return None
    if b == 0.0:
        return (
            math.nan if a != a or a == 0.0 else math.copysign(math.inf, a) * math.copysign(1.0, b)
        )
    return a / b


def bits(values):
    return [None if v is None else "nan" if v != v else struct.pack("d", v) for v in values]


def main():
    import polars as pl

    col, lit = pl.col, pl.lit
    is_null = lambda x: x.is_null().cast(pl.Float64)  # noqa: E731
    forms = {
        "exact": lambda x, y: x / (y * (1.0 - is_null(x))),
        "plain": lambda x, y: x / y,
        "case": lambda x, y: x / pl.when(x.is_null()).then(None).otherwise(y),
        "repeat": lambda x, y: x / (pl.repeat(0.0, pl.len()) + y),
        "minus": lambda x, y: x / (y - is_null(x)),
    }
    rng = random.Random(5996)
    n = 20_000
    full = [BIG, -BIG, math.inf, -math.inf, 0.0, -0.0, math.nan, 5e-324]
    full += [rng.uniform(-1, 1) * 10.0 ** rng.randint(-290, 290) for _ in range(n - len(full))]
    holes = [None if i % 11 == 3 else v for i, v in enumerate(full)]
    root = tempfile.mkdtemp()
    frame = pl.DataFrame({"i": range(n), "x": full, "h": holes, "g": [i % 7 for i in range(n)]})
    for engine in ("streaming", "in-memory"):
        for name, form in forms.items():
            bad = []
            for c in DIVISORS:
                f = frame.lazy()
                one = pl.LazyFrame({"d": [c]})
                hive = f"{root}/{name}-{engine}-{c!r}"
                os.makedirs(f"{hive}/p={c!r}")
                frame.write_parquet(f"{hive}/p={c!r}/a.parquet")
                scan = pl.scan_parquet(f"{hive}/**/*.parquet", hive_schema={"p": pl.Float64})
                held = frame.with_columns(w=lit(c)).lazy()  # a caller's frame, `w` one value
                for x, xs in (("x", full), ("h", holes)):
                    shapes = {
                        "literal": f.select("i", q=form(col(x), lit(c))),
                        "projected": f.with_columns(w=lit(c)).select("i", q=form(col(x), col("w"))),
                        "caller": held.select("i", q=form(col(x), col("w"))),
                        "partition": scan.select("i", q=form(col(x), col("p"))),
                        "window": held.select("i", q=form(col(x), col("w").max().over("g"))),
                        "one-row join": f.join(one, how="cross").select(
                            "i", q=form(col(x), col("d"))
                        ),
                        "in a group": held.group_by("g")
                        .agg("i", q=form(col(x), col("w").max()))
                        .explode("i", "q"),
                    }
                    for shape, lf in shapes.items():
                        got = lf.select("i", "q").collect(engine=engine).sort("i")["q"].to_list()
                        if bits(got) != bits(ieee(v, c) for v in xs):
                            bad.append(f"{shape}/{x} by {c!r}")
                # The dividend one value, by a column and by one value.
                for shape, lf, want in (
                    (
                        "column",
                        scan.select("i", q=form(col("p"), col("x"))),
                        [ieee(c, v) for v in full],
                    ),
                    (
                        "constant",
                        scan.select("i", q=form(col("p"), lit(49.0))),
                        [ieee(c, 49.0)] * n,
                    ),
                    (
                        "partition",
                        scan.select("i", q=form(lit(49.0), col("p"))),
                        [ieee(49.0, c)] * n,
                    ),
                ):
                    got = lf.collect(engine=engine).sort("i")["q"].to_list()
                    if bits(got) != bits(want):
                        bad.append(f"one value {c!r} by a {shape}")
            shown = "; ".join(bad[:3]) + (f"; … {len(bad)} in all" if len(bad) > 3 else "")
            print(f"{pl.__version__} {engine:9} {name:7} {shown or 'exact in every shape'}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main()
    else:
        for threads in ("1", "4"):
            for morsel in ("", "64"):
                env = os.environ | {"POLARS_MAX_THREADS": threads}
                env |= {"POLARS_IDEAL_MORSEL_SIZE": morsel} if morsel else {}
                print(
                    f"== {threads} threads, morsels of {morsel or 'the default size'}", flush=True
                )
                subprocess.run([sys.executable, __file__, "one"], env=env, check=True)
