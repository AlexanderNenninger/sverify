"""Polars 2.2.0: `join_asof(strategy="backward")` against the reference's as-of shape
(#3824): ties, NULL keys, NULL `on`, `by`, `tolerance`, doubles, the column types and
the bounds of Int64, on the in-memory and the streaming engine."""

import datetime as dt
import decimal

import polars as pl

print("polars", pl.__version__)
nan, inf = float("nan"), float("inf")
HI, LO = 2**63 - 1, -(2**63)
UTC = dt.UTC

# The grid of duckdb-asof-join: NULL keys and NULL `t` on both sides, a tie on the
# right (101, 102), repeated left times, a key without right rows.
L = pl.LazyFrame(
    {"k": [1, 1, 1, 1, 2, None, 3, 4, 1], "t": [5, 10, 10, 4, 7, 7, None, 9, None]}
).with_row_index("id", 1)
R = pl.LazyFrame(
    {"k": [1, 1, 1, 2, 2, None, 3, 3, 1], "t": [5, 8, 8, 7, 9, 7, None, 1, None]}
).with_columns(v=pl.int_range(100, 109))
# Doubles: NaN, both zeros, both infinities, in the key and in `t`.
LF = pl.LazyFrame(
    {
        "k": [1.0, 1.0, nan, 0.0, -0.0, 1.0, 1.0, 1.0],
        "t": [nan, inf, 5.0, 0.0, -0.0, -0.0, 1e308, -inf],
    }
).with_row_index("id", 1)
RF = pl.LazyFrame(
    {"k": [1.0, 1.0, 1.0, nan, 0.0, -0.0, 1.0], "t": [nan, inf, -0.0, 4.0, 0.0, -1.0, 0.0]}
).with_columns(v=pl.int_range(100, 107))


def asof(left: pl.LazyFrame, right: pl.LazyFrame, **kw) -> pl.LazyFrame:
    """Both sides sorted by `t`, as `join_asof` asks."""
    return left.sort("t").join_asof(right.sort("t"), on="t", strategy="backward", **kw)


def frame(t: list, **cols: list) -> pl.LazyFrame:
    return pl.LazyFrame({"t": t, **cols})


CASES = {
    "grid by k": lambda: asof(L, R, by="k"),
    "grid, no by": lambda: asof(L, R),
    "grid by k, right reversed (the tie's pick)": lambda: asof(L, R.reverse(), by="k"),
    "grid by k, sides unsorted": lambda: L.join_asof(R, on="t", by="k", strategy="backward"),
    "grid by k, sides sorted descending": lambda: L.sort("t", descending=True).join_asof(
        R.sort("t", descending=True), on="t", by="k", strategy="backward"
    ),
    "grid, no by, sides unsorted": lambda: L.join_asof(R, on="t", strategy="backward"),
    "grid by k, tolerance=0": lambda: asof(L, R, by="k", tolerance=0),
    "grid by k, tolerance=2": lambda: asof(L, R, by="k", tolerance=2),
    "grid by k, tolerance=-1": lambda: asof(L, R, by="k", tolerance=-1),
    "empty right": lambda: asof(L, R.filter(pl.lit(False)), by="k"),
    "empty left": lambda: asof(L.filter(pl.lit(False)), R, by="k"),
    "doubles by k": lambda: asof(LF, RF, by="k"),
    "doubles, no by": lambda: asof(LF, RF),
    "Int64 bounds": lambda: asof(
        frame([HI, 2**62, LO, 0], id=[1, 2, 3, 4]), frame([LO, -(2**62), HI], v=[10, 11, 12])
    ),
    "Int64 bounds, tolerance=5": lambda: asof(
        frame([HI, 2**62, LO, 0], id=[1, 2, 3, 4]),
        frame([LO, -(2**62), HI], v=[10, 11, 12]),
        tolerance=5,
    ),
    "string t, string key with a NULL": lambda: asof(
        frame(["b", "a", "c"], k=["a", "b", None], id=[1, 2, 3]),
        frame(["a", "a", "a"], k=["a", "b", None], v=[1, 2, 3]),
        by="k",
    ),
    "bool key with a NULL": lambda: asof(
        frame([5, 5, 5], k=[True, False, None], id=[1, 2, 3]),
        frame([4, 5, 5], k=[True, False, None], v=[1, 2, 3]),
        by="k",
    ),
    "two keys with NULLs": lambda: asof(
        frame([5, 5, 5], a=["x", "x", None], b=[1, None, 1], id=[1, 2, 3]),
        frame([1, 2, 3], a=["x", "x", None], b=[1, None, 1], v=[1, 2, 3]),
        by=["a", "b"],
    ),
    "decimal t": lambda: asof(
        frame([decimal.Decimal("5.50")], id=[1]),
        frame([decimal.Decimal("5.49"), decimal.Decimal("5.51")], v=[1, 2]),
    ),
    "date t": lambda: asof(
        frame([dt.date(2024, 1, 2), dt.date(1, 1, 1)], id=[1, 2]),
        frame([dt.date(2024, 1, 1), dt.date(1, 1, 1)], v=[1, 2]),
    ),
    "timestamp t (UTC)": lambda: asof(
        frame([dt.datetime(2024, 1, 2, tzinfo=UTC)], id=[1]),
        frame([dt.datetime(2024, 1, 1, tzinfo=UTC), dt.datetime(2024, 1, 3, tzinfo=UTC)], v=[1, 2]),
    ),
    "timestamp t (naive)": lambda: asof(
        frame([dt.datetime(2024, 1, 2), dt.datetime(1, 1, 1)], id=[1, 2]),
        frame(
            [dt.datetime(2024, 1, 1), dt.datetime(1, 1, 1), dt.datetime(2024, 1, 3)], v=[1, 2, 3]
        ),
    ),
    "equal left rows": lambda: asof(frame([5, 5], id=[1, 1]), frame([5], v=[100])),
}

for name, case in CASES.items():
    rows = {}
    for engine in ("in-memory", "streaming"):
        try:
            rows[engine] = case().select("id", "v").collect(engine=engine).sort("id", "v").rows()
        except Exception as e:  # noqa: BLE001 - a probe records what Polars raises
            rows[engine] = f"{type(e).__name__}: {str(e).splitlines()[0][:120]}"
    same = (
        "both engines"
        if rows["in-memory"] == rows["streaming"]
        else f"streaming: {rows['streaming']}"
    )
    print(f"{name}: {rows['in-memory']} ({same})")
