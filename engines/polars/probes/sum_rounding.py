"""Is each addition of Polars's `Float64` `sum` and `mean` one binary64 addition (#5230)?

A model of the kernel (`polars-compute/src/float_sum.rs` at py-2.2.0), written with numpy's
`float64` scalars, whose `+` is IEEE 754 addition to nearest even and nothing wider: blocks of 128
values summed in 16 lanes and folded (`vector_horizontal_sum`), pairwise over the blocks, the
remainder by a plain fold, then `main + rest`. Per input it compares the model's bits with
Polars's, for the in-memory `Series.sum`, the streaming ungrouped `sum` and `mean` (one thread,
the morsels of `POLARS_IDEAL_MORSEL_SIZE` added in turn to the running sum), and the streaming
grouped `sum` of one group. Run: `python sum_rounding.py`; it prints one line per case and the count of
inputs whose bits differ (0 for each, or the line says which).
"""

import os

os.environ["POLARS_MAX_THREADS"] = "1"
os.environ["POLARS_IDEAL_MORSEL_SIZE"] = "1000"

import numpy as np
import polars as pl

F = np.float64
STRIPE, BLOCK = 16, 128


def block(a):
    v = [F(0.0)] * STRIPE
    for c in range(0, BLOCK, STRIPE):
        for j in range(STRIPE):
            v[j] = v[j] + a[c + j]
    w = STRIPE
    while w > 4:
        for j in range(w // 2):
            v[j] = v[j] + v[w // 2 + j]
        w //= 2
    return (v[0] + v[2]) + (v[1] + v[3])


def pairwise(a):
    if len(a) == BLOCK:
        return block(a)
    left = (len(a) // BLOCK // 2) * BLOCK
    return pairwise(a[:left]) + pairwise(a[left:])


def model(a):
    """`FloatSum::sum` of one array: the bits of its sum."""
    a = [F(x) for x in a]
    rem = len(a) % BLOCK
    rest, main = a[:rem], a[rem:]
    main_sum = pairwise(main) if main else F(0.0)
    rest_sum = F(-0.0)
    for x in rest:
        rest_sum = rest_sum + x
    return main_sum + rest_sum


def morsel_sizes(n):
    """Polars cuts a frame into `max(1, n // POLARS_IDEAL_MORSEL_SIZE)` equal morsels (the last
    one shorter), not into morsels of that size."""
    z = -(-n // max(1, n // 1000))
    return [z] * (n // z) + ([n % z] if n % z else [])


def morsels(a):
    """The streaming ungrouped sum on one thread: each morsel's kernel sum added in turn."""
    state = F(0.0)
    i = 0
    for z in morsel_sizes(len(a)):
        state = state + model(a[i : i + z])
        i += z
    return state


def bits(x):
    return np.float64(x).view(np.uint64) if x is not None else None


def inputs(rng, n):
    """A mixture that makes an addition's rounding visible and keeps the sum finite: magnitudes
    over 40 orders, cancelling terms of 1e16, small integers and subnormals."""
    kinds = rng.integers(0, 4, n)
    x = rng.standard_normal(n) * 10.0 ** rng.integers(-20, 20, n)
    x[kinds == 1] = 1e16 * rng.choice([-1.0, 1.0], (kinds == 1).sum())
    x[kinds == 2] = rng.integers(-3, 4, (kinds == 2).sum()).astype(float)
    x[kinds == 3] = 5e-324 * rng.integers(-5, 6, (kinds == 3).sum())
    return x


def run():
    rng = np.random.default_rng(5230)
    cases = {
        "in-memory sum": 0,
        "streaming sum": 0,
        "streaming mean": 0,
        "streaming grouped sum": 0,
    }
    total = finite = 0
    for n in (1, 5, 127, 128, 129, 300, 1000, 1001, 2500, 4097, 20000):
        for _ in range(40):
            x = inputs(rng, n)
            total += 1
            finite += bool(np.isfinite(model(list(x))))
            s = pl.Series("x", x)
            want = bits(model(list(x)))
            cases["in-memory sum"] += bits(s.sum()) != want
            lf = pl.LazyFrame({"x": x})
            want_stream = bits(morsels(list(x)))
            got = lf.select(pl.col("x").sum()).collect(engine="streaming")["x"][0]
            cases["streaming sum"] += bits(got) != want_stream
            gm = lf.select(pl.col("x").mean()).collect(engine="streaming")["x"][0]
            with np.errstate(all="ignore"):
                cases["streaming mean"] += bits(gm) != bits(morsels(list(x)) / F(n))
            g = (
                lf.group_by(pl.lit(0).alias("k"))
                .agg(pl.col("x").sum())
                .collect(engine="streaming")["x"][0]
            )
            cases["streaming grouped sum"] += bits(g) != want_stream
    print(f"Polars {pl.__version__}, {total} inputs per case, {finite} with a finite sum")
    for name, bad in cases.items():
        print(f"{name}: {bad} inputs differ from the model")


if __name__ == "__main__":
    run()
