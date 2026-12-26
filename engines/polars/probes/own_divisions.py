"""The divisions that sverify's Polars writer writes beside the query's own, and those inside
Polars's functions that it calls (#5996, ruling 574 D): does a result depend on how many rows are
computed together, or on a divisor held as one value? `python own_divisions.py` prints one line per
case; the fact polars-exact-division has the results for 2.2.0."""

import random
import struct
from decimal import Decimal
from fractions import Fraction

import polars as pl

F, c = pl.Float64, pl.col
ENGINES = ("in-memory", "streaming")
N, ONES = 4000, 400


def bits(v: object) -> object:
    return struct.pack("d", v) if isinstance(v, float) else v


def run(f: pl.DataFrame, e: pl.Expr, engine: str = "in-memory") -> list:
    return [bits(v) for v in f.lazy().select(e.alias("r")).collect(engine=engine)["r"]]


def fdiv(x: pl.Expr, y: pl.Expr) -> pl.Expr:
    return x / (y * (1.0 - x.is_null().cast(F)))


def differ(a: list, b: list) -> int:
    return sum(x != y for x, y in zip(a, b, strict=False))


def shares() -> None:
    """`cume_dist` and `percent_rank`: a rank by its partition's size, held as one value where
    there is one partition."""
    for parts in (1, 3):
        for name, off in (("cume_dist", 0), ("percent_rank", 1)):
            wrong = {"plain": 0, "fdiv": 0}
            for n in range(2, 300):
                f = pl.DataFrame(
                    {"i": list(range(1, n + 1)) * parts, "g": sorted([*range(parts)] * n)}
                )
                want = [bits((i - off) / (n - off)) for i in f["i"]]
                x, y = (c("i") - off).cast(F), (pl.len().over("g") - off).cast(F)
                for how, e in (("plain", x / y), ("fdiv", fdiv(x, y))):
                    for engine in ENGINES:
                        wrong[how] += run(f, e, engine) != want
            print(f"{name}, {parts} partition(s), wrong of 596 frames: {wrong}")


def per_value(f: pl.DataFrame) -> None:
    """Functions of one row: the whole table against each row alone, and on the streaming engine."""
    cases = {"control: x / 49.0": c("x") / 49.0, "log(2.0)": c("p").log(2.0)}
    cases |= {"log(column of one value)": c("p").log(c("one")), "log10": c("p").log10()}
    cases |= {"sqrt": c("p").sqrt(), "bigint to double": c("i").cast(F)}
    for d in (0, 1, 2, 3, 5, 9, 15, 22):
        for mode in ("half_to_even", "half_away_from_zero"):
            cases[f"round({d}, {mode})"] = c("x").round(d, mode=mode)
    for s in (1, 2, 5, 12, 18):
        cases[f"decimal({s}) to double"] = c("d").cast(pl.Decimal(38, s)).cast(F)
        cases[f"double to decimal({s})"] = c("x").cast(pl.Decimal(38, s), strict=False)
    for name, e in cases.items():
        whole = run(f, e)
        alone = [run(f[i : i + 1], e)[0] for i in range(ONES)]
        print(f"{name}: alone {differ(whole, alone)}/{ONES}", end=", ")
        print(f"streaming {differ(whole, run(f, e, 'streaming'))}/{N}")
    for s in (1, 2, 5, 12, 18):
        d = f.select(d=c("d").cast(pl.Decimal(38, s)))["d"]
        exact = [bits(float(Fraction(v))) for v in d]
        wrong = differ([bits(v) for v in d.cast(F)], exact)
        print(f"decimal({s}) to double, not the nearest: {wrong}")


def aggregates(f: pl.DataFrame) -> None:
    """Without a group, as the only group and beside others, in memory (streaming adds in another
    order). The mean of whole numbers, whose sum is exact, against IEEE's quotient on both."""
    x = c("x")
    aggs = {"avg": x.mean(), "var": x.var(ddof=1), "var_pop": x.var(ddof=0)}
    aggs |= {"std": x.std(ddof=1), "std_pop": x.std(ddof=0), "corr": pl.corr("x", "p")}
    aggs |= {"cov": pl.cov("x", "p", ddof=1), "cov_pop": pl.cov("x", "p", ddof=0)}

    def forms(e: pl.Expr, n: int, engine: str) -> list:
        one = f[:n].with_columns(g=pl.lit(1))
        many = pl.concat(
            [one, f[n : n + 9].with_columns(g=pl.lit(2)), f[-3:].with_columns(g=pl.lit(3))]
        )
        grouped = [
            t.lazy().group_by("g").agg(r=e).filter(c("g") == 1).select("r").collect(engine=engine)
            for t in (one, many)
        ]
        return run(f[:n], e, engine) + [bits(t["r"][0]) for t in grouped]

    for name, e in aggs.items():
        apart = sum(len(set(forms(e, n, "in-memory"))) > 1 for n in range(2, 302))
        print(f"{name}, sizes where the forms differ: {apart}/300")
    whole = [round(v) % 1_000_003 for v in f["x"]]
    f = f.with_columns(x=pl.Series([float(v) for v in whole]))
    wrong = 0
    for n in range(2, 302):
        for engine in ENGINES:
            wrong += set(forms(x.mean(), n, engine)) != {bits(sum(whole[:n]) / n)}
    print(f"avg of whole numbers, wrong: {wrong}/600")


if __name__ == "__main__":
    rng = random.Random(5)
    xs = [rng.uniform(-1, 1) * 10 ** rng.randint(-6, 9) for _ in range(N)]
    decimals = [Decimal(rng.getrandbits(70)) / 10**12 for _ in xs]
    data = {"x": xs, "p": [abs(x) + 1e-9 for x in xs], "one": [7.3] * N}
    frame = pl.DataFrame({**data, "i": [rng.getrandbits(62) for _ in xs]})
    frame = frame.with_columns(d=pl.Series(decimals, dtype=pl.Decimal(38, 12)))
    print("polars", pl.__version__, "threads", pl.thread_pool_size())
    shares()
    per_value(frame)
    aggregates(frame)
