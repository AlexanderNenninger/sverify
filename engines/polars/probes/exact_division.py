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
SUBNORMALS = [5e-324, -5e-324, 2.225073858507201e-308, 1e-310, -1e-310]  # least and greatest too
DIVISORS = [49.0, 3.0, 0.1, 49 / 64, 1e-300, 7e200, -13.7, math.inf, math.nan, 0.0, -0.0]
DIVISORS += SUBNORMALS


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


def in_lists(pl, engine, form, c, values):
    """The shapes inside a list's evaluation, where a lambda's body runs (`Exprs.higher_order`)."""
    # Lists of 0 to 6 elements, a NULL list and one of NULLs only among them.
    lists, at = [None, [], [None, None], [values[0]]], 0
    while at < len(values):
        k = len(lists) % 7
        lists.append(values[at : at + k])
        at += k
    each = lambda f: [None if one is None else [f(v) for v in one] for one in lists]  # noqa: E731
    e = pl.element()
    of = pl.List(pl.Float64)
    f = pl.LazyFrame(
        {"i": range(len(lists)), "l": lists, "n": [[one, one] for one in lists]},
        schema={"i": pl.Int64, "l": of, "n": pl.List(of)},
    )
    quotients = each(lambda v: ieee(v, c))
    shapes = {
        "literal": (pl.col("l").list.eval(form(e, pl.lit(c))), quotients),
        "case": (
            pl.col("l").list.eval(form(e, pl.when(e.is_null()).then(c).otherwise(pl.lit(c)))),
            quotients,
        ),
        "itself": (pl.col("l").list.eval(form(e, e)), each(lambda v: ieee(v, v))),
        "one value by it": (pl.col("l").list.eval(form(pl.lit(c), e)), each(lambda v: ieee(c, v))),
        "nested": (
            pl.col("n").list.eval(e.list.eval(form(pl.element(), pl.lit(c)))).list.last(),
            quotients,
        ),
    }
    bad = []
    for shape, (q, want) in shapes.items():
        got = f.select("i", q=q).collect(engine=engine).sort("i")["q"].to_list()
        flat = [None if one is None else bits(one) for one in got]
        if flat != [None if one is None else bits(one) for one in want]:
            bad.append(f"in a list, {shape} by {c!r}")
    return bad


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
    full = [BIG, -BIG, math.inf, -math.inf, 0.0, -0.0, math.nan, *SUBNORMALS]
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
                bad += in_lists(pl, engine, form, c, holes)
            shapes = list(dict.fromkeys(b.rsplit(" by ", 1)[0] for b in bad))
            shown = f"{len(bad)} differ: {'; '.join(shapes)}" if bad else ""
            print(f"{pl.__version__} {engine:9} {name:7} {shown or 'exact in every shape'}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        main()
    else:
        runs = []  # side by side: each takes a quarter of a minute
        for threads in ("1", "4"):
            for morsel in ("", "64"):
                env = os.environ | {"POLARS_MAX_THREADS": threads}
                env |= {"POLARS_IDEAL_MORSEL_SIZE": morsel} if morsel else {}
                one = subprocess.Popen(
                    [sys.executable, __file__, "one"], env=env, stdout=subprocess.PIPE, text=True
                )
                runs.append((f"{threads} threads, morsels of {morsel or 'the default size'}", one))
        for name, one in runs:
            print(f"== {name}\n{one.communicate()[0]}", end="", flush=True)
        sys.exit(any(one.returncode for _, one in runs))
