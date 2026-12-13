"""Does Polars evaluate a filter over a left join on a pair that fails the
join's condition? (#3993)

Per case: sverify's shape (an inner join on the key, the rest of `on` as a
filter, a left join back on the row index, then the outer filter), collected
with sverify's flags (predicate pushdown and common subexpressions off) and
with pushdown on, and Polars's own SQL; each on the streaming and the
in-memory engine. A strict cast raises (Polars's integer division by zero is
NULL). Each case is safe under the plan as written: the pairs that fail `on`
carry NULLs into the outer filter.
"""

import polars as pl

print("polars", pl.__version__)


def tables(n: int) -> tuple[pl.LazyFrame, pl.LazyFrame]:
    # a: n rows, keys 0..n-1. b: one row per key; key 0 has s = 'bad', the
    # rest s = '7'.
    a = pl.LazyFrame({"k": range(n), "x": [i + 5 for i in range(n)]})
    b = pl.LazyFrame({"bk": range(n), "s": ["bad"] + ["7"] * (n - 1)})
    return a, b


def sverify_shape(a: pl.LazyFrame, b: pl.LazyFrame, outer: pl.Expr) -> pl.LazyFrame:
    left = a.with_row_index("_l").cache()
    matches = (
        left.join(b.with_row_index("_r"), left_on="k", right_on="bk", how="inner", coalesce=False)
        .filter(pl.col("s") != "bad")
        .select("_l", "_r", "bk", "s")
    )
    joined = left.join(matches, on="_l", how="left")
    return joined.filter(outer).select(pl.len())


OUTER = {
    "right cast": pl.col("s").cast(pl.Int64, strict=True) > 1,
    "mixed cast": (pl.col("x") + pl.col("s").cast(pl.Int64, strict=True)) > 1,
    "is not null first": pl.col("bk").is_not_null()
    & ((pl.col("x") + pl.col("s").cast(pl.Int64, strict=True)) > 1),
}
SQL = {
    "right cast": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.bk AND b.s <> 'bad' "
    "WHERE CAST(b.s AS BIGINT) > 1",
    "mixed cast": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.bk AND b.s <> 'bad' "
    "WHERE a.x + CAST(b.s AS BIGINT) > 1",
    "is not null first": "SELECT count(*) FROM a LEFT JOIN b ON a.k = b.bk AND b.s <> 'bad' "
    "WHERE b.bk IS NOT NULL AND a.x + CAST(b.s AS BIGINT) > 1",
}


def run(label: str, plan: pl.LazyFrame, **opts) -> None:
    try:
        r = plan.collect(**opts).item()
        out = f"ok {r}"
    except Exception as e:
        out = f"RAISES {type(e).__name__}: {str(e).splitlines()[0][:90]}"
    print(f"{label} | {out}")


for n in (5, 100_000):
    a, b = tables(n)
    for name, outer in OUTER.items():
        plan = sverify_shape(a, b, outer)
        for pushdown in (False, True):
            flags = pl.QueryOptFlags(predicate_pushdown=pushdown, comm_subexpr_elim=False)
            for engine in ("streaming", "in-memory"):
                run(
                    f"n={n} sverify shape, pushdown={pushdown} {engine} {name}",
                    plan,
                    optimizations=flags,
                    engine=engine,
                )
        if n == 100_000:
            flags = pl.QueryOptFlags(predicate_pushdown=False, comm_subexpr_elim=False)
            print(plan.explain(optimizations=flags))
    ctx = pl.SQLContext(a=a, b=b)
    for name, q in SQL.items():
        plan = ctx.execute(q)
        for engine in ("streaming", "in-memory"):
            run(f"n={n} Polars SQL {engine} {name}", plan, engine=engine)
        if n == 100_000:
            print(plan.explain())
