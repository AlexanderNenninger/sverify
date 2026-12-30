"""Does `struct.with_fields` compute a value once beside others, with the bits of the value written
out, on columns and inside a list's evaluation? (polars-struct-with-fields, #6713)

    python engines/polars/probes/struct_with_fields.py
"""

import math
import os
import platform
import random
import struct
import subprocess
import sys


def bits(v):
    if isinstance(v, list):
        return [bits(x) for x in v]
    if isinstance(v, float):
        return "nan" if v != v else struct.pack("d", v)
    return v


def main():
    import polars as pl

    field, e = pl.field, pl.element()

    def two(x, other):
        """Two bound values, the second reading the first, and a result reading both twice."""
        row = pl.struct(x.alias("e")).struct.with_fields((field("e") * 0.1 + other).alias("a"))
        row = row.struct.with_fields((field("a") / field("e")).alias("b"))
        out = pl.when(field("a") > field("b")).then(field("a")).otherwise(field("b"))
        return row.struct.with_fields(out.alias("out")).struct.field("out")

    def written(x, other):
        a = x * 0.1 + other
        return pl.when(a > a / x).then(a).otherwise(a / x)

    rng = random.Random(6713)
    n = 20_000
    values = [0.0, -0.0, math.nan, math.inf, -math.inf, 5e-324, None]
    values += [rng.uniform(-1, 1) * 10.0 ** rng.randint(-300, 300) for _ in range(n - 7)]
    rng.shuffle(values)
    lists, i = [], 0
    while i < n:
        k = rng.randint(0, 6)
        lists.append(values[i : i + k])
        i += k
    lists += [None, [None], []]
    nested = [None if v is None else [v, None, []] for v in lists]
    half, column = pl.lit(0.5), pl.col("l")
    for engine in ("streaming", "in-memory"):
        flat = pl.LazyFrame({"x": values})
        held = pl.DataFrame({"l": lists}, schema={"l": pl.List(pl.Float64)}).lazy()
        deep = pl.DataFrame({"l": nested}, schema={"l": pl.List(pl.List(pl.Float64))}, strict=False)
        shapes = {
            "column": (flat, lambda f: f(pl.col("x"), half)),
            "list": (held, lambda f: column.list.eval(f(e, half))),
            "filter": (
                held,
                lambda f: column.list.eval(e.filter((f(e, half) > 1).fill_null(False))),
            ),
            "list of lists": (deep.lazy(), lambda f: column.list.eval(e.list.eval(f(e, half)))),
        }
        for name, (lf, q) in shapes.items():
            got, want = (
                lf.select(q=q(f)).collect(engine=engine)["q"].to_list() for f in (two, written)
            )
            print(f"{pl.__version__} {engine:9} {name:14}", bits(got) == bits(want), len(got))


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
