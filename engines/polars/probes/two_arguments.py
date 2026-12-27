"""Polars's floating functions of two arguments, as sverify writes them: does a row computed alone
get the bits it has among many rows (#6045, ruling 574 E)? `python two_arguments.py` prints per
function the cases that differ, then how far `power` is from the exact value; the fact
polars-elem-rounding has the results for 2.2.0."""

import math
import random
import struct
from collections.abc import Callable
from fractions import Fraction

import polars as pl

N, ALONE = 4000, 800
c, F = pl.col, pl.Float64
Fn = Callable[[pl.Expr, pl.Expr], pl.Expr]

FUNCTIONS: dict[str, Fn] = {
    "add": lambda x, y: x + y,
    "subtract": lambda x, y: x - y,
    "multiply": lambda x, y: x * y,
    "divide, plain /": lambda x, y: x / y,
    "divide, as sverify writes it": lambda x, y: x / (y * (1.0 - x.is_null().cast(F))),
    "power": lambda x, y: x.pow(y),
    "atan2": pl.arctan2,
    "logb": lambda x, y: x.log(y),
    "greatest": lambda x, y: pl.max_horizontal(x, y),
    "least": lambda x, y: pl.min_horizontal(x, y),
    "nullif": lambda x, y: pl.when(x != y).then(x),
}


def bits(v: object) -> object:
    return struct.pack("d", v) if isinstance(v, float) else v


def run(f: pl.DataFrame, e: pl.Expr, engine: str = "in-memory") -> list:
    return [bits(v) for v in f.lazy().select(e.alias("r")).collect(engine=engine)["r"]]


def differ(a: list, b: list) -> int:
    return sum(x != y for x, y in zip(a, b, strict=False))


def compare(name: str, fn: Fn, pos: list[float], signed: list[float]) -> dict:
    """The cases with a difference: by the argument held constant and its value, how many of
    `ALONE` rows differ alone from the table as (column, literal), and of `N` the literal from
    the column, and the streaming engine from the in-memory one as (column, literal)."""
    xs = pos if name in ("power", "logb") else signed
    powers = [2.0, 3.0, 4.0, 5.0, 9.0, 10.0, 100.0, 0.5, 1.7, -1.0, -2.0]
    out = {}
    for v in powers if name == "power" else [2.0, 3.0, 10.0, 7.3, 0.1, 49.0, 1e-3]:
        for held in ("y", "x"):
            if held == "x" and (name == "logb" or (name == "power" and v <= 0)):
                continue
            f = pl.DataFrame({"x": xs, "y": [v] * N} if held == "y" else {"x": [v] * N, "y": pos})
            column = fn(c("x"), c("y"))
            literal = fn(c("x"), pl.lit(v)) if held == "y" else fn(pl.lit(v), c("y"))
            many = [run(f, e) for e in (column, literal)]
            alone = [[run(f[i : i + 1], e)[0] for i in range(ALONE)] for e in (column, literal)]
            stream = [run(f, e, "streaming") for e in (column, literal)]
            found = (
                *map(differ, many, alone),
                differ(*many),
                *map(differ, many, stream),
            )
            if any(found):
                out[held, v] = found
    return out


def distance(rng: random.Random) -> None:
    """The largest error of `power` in ulps, by how the exponent is given."""
    for n in (2, 3, 9, 10, 16, 17, 32, 100, 1000):
        near_one = n >= 100
        xs = [
            rng.uniform(0.6, 1.9) if near_one else rng.uniform(0.01, 50)
            for _ in range(1500 if n < 1000 else 250)
        ]
        f = pl.DataFrame({"x": xs, "y": [float(n)] * len(xs)})
        column = c("x").pow(c("y"))
        given = {
            "literal": f.select(c("x").pow(float(n)))["x"].to_list(),
            "column": f.select(column)["x"].to_list(),
            "one row": [f[i : i + 1].select(column)["x"][0] for i in range(len(xs))],
        }
        off = {
            k: max(
                float(abs(Fraction(r) - Fraction(x) ** n) / Fraction(math.ulp(r)))
                for r, x in zip(v, xs, strict=True)
            )
            for k, v in given.items()
        }
        print(f"power {n}, ulps: " + ", ".join(f"{k} {v:.3f}" for k, v in off.items()))


def main() -> None:
    rng = random.Random(8)
    pos = [rng.uniform(0.01, 50) for _ in range(N)]
    signed = [rng.uniform(-1, 1) * 10 ** rng.randint(-6, 9) for _ in range(N)]
    print("polars", pl.__version__)
    for name, fn in FUNCTIONS.items():
        print(f"{name}: {compare(name, fn, pos, signed) or 'no difference'}", flush=True)
    distance(rng)


if __name__ == "__main__":
    main()
