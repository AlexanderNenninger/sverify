"""How many aggregate operators Spark nests above a statistic's rows (#5240, ruling 523).

Each case is a plan the Spark writer emits SQL for (`sverify_spark.engine.run`), or a raw
statement that says so. The physical plan of the executed statement is read back, adaptive
execution's final plan included, and its aggregate operators are counted: `HashAggregate`,
`ObjectHashAggregate` and `SortAggregate`, and the shuffles between them. Run:
`python stat_merge_depth.py`. Prints one line per case: its operator count by mode.
"""

import re

import ibis
import pyarrow as pa

from sverify.ibis_substrait import to_substrait_json
from sverify_spark import engine as E

AGG = re.compile(r"(HashAggregate|ObjectHashAggregate|SortAggregate)\((.*?)functions=\[(.*?)\]\)")
SEEN: list = []
_orig = E.parse_sql


def spy(spark, sql):
    df = _orig(spark, sql)
    SEEN.append((sql, df))
    return df


E.parse_sql = spy

T = ibis.table({"g": "!int64", "x": "!float64", "y": "!float64", "k": "!int64"}, name="t")
G = T.group_by("g")
FNS = {
    "var_samp": lambda t, **kw: t.x.var(how="sample", **kw),
    "var_pop": lambda t, **kw: t.x.var(how="pop", **kw),
    "std_samp": lambda t, **kw: t.x.std(how="sample", **kw),
    "covar_samp": lambda t, **kw: t.x.cov(t.y, how="sample", **kw),
    "covar_pop": lambda t, **kw: t.x.cov(t.y, how="pop", **kw),
    "corr": lambda t, **kw: t.x.corr(t.y, **kw),
}


def cases():
    for name, f in FNS.items():
        yield f"{name} per group", G.aggregate(v=f(T))
        yield f"{name} global", T.aggregate(v=f(T))
        yield f"{name} with a filter", G.aggregate(v=f(T, where=T.k > 1))
        yield f"{name} beside count distinct", G.aggregate(v=f(T), d=T.k.nunique())
        yield (
            f"{name} beside two count distincts",
            G.aggregate(v=f(T), d=T.k.nunique(), e=T.y.nunique()),
        )
        yield (
            f"{name} beside a filtered distinct",
            G.aggregate(v=f(T), d=T.k.nunique(where=T.k > 1)),
        )
    yield (
        "all six, a filter each",
        G.aggregate(**{n: f(T, where=T.k > i) for i, (n, f) in enumerate(FNS.items())}),
    )
    yield (
        "all six, two distincts",
        G.aggregate(**{n: f(T) for n, f in FNS.items()}, d=T.k.nunique(), e=T.y.nunique()),
    )
    u = T.union(T)
    yield "var over a union", u.group_by("g").aggregate(v=u.x.var())
    j = T.join(T.view(), "g")
    yield "var over a join", j.group_by("g").aggregate(v=j.x.var())


def operators(plan: str) -> dict:
    found: dict = {}
    for kind, _args, functions in AGG.findall(plan):
        mode = "partial" if "partial_" in functions else "merge/final"
        found.setdefault(kind, []).append(mode)
    return {
        "aggregates": sum(len(v) for v in found.values()),
        "by_kind": found,
        "shuffles": plan.count("Exchange hashpartitioning")
        + plan.count("Exchange SinglePartition"),
    }


def main() -> None:
    import random

    rng = random.Random(1)
    # Skewed: one group holds most rows, many hold a few.
    rows = [
        (
            0 if rng.random() < 0.9 else rng.randint(1, 500),
            rng.random(),
            rng.random(),
            rng.randint(0, 9),
        )
        for _ in range(20000)
    ]
    tbl = pa.table(
        {
            c: pa.array([r[i] for r in rows], pa.int64() if c in "gk" else pa.float64())
            for i, c in enumerate("gxyk")
        },
        schema=pa.schema(
            [pa.field(c, pa.int64() if c in "gk" else pa.float64(), False) for c in "gxyk"]
        ),
    )
    spark = E.session()
    print("spark", spark.version)
    for aqe in ("true", "false"):
        spark.conf.set("spark.sql.adaptive.enabled", aqe)
        for parts in ("1", "7", "200"):
            spark.conf.set("spark.sql.shuffle.partitions", parts)
            print(f"-- adaptive={aqe} shuffle.partitions={parts}")
            for label, q in cases():
                SEEN.clear()
                try:
                    E.run(to_substrait_json(q), {"t": tbl}, spark)
                except Exception as e:  # a plan the writer refuses
                    print(f"{label}: refused: {type(e).__name__}: {str(e)[:80]}")
                    continue
                best = {}
                for _text, df in SEEN:
                    plan = df._jdf.queryExecution().executedPlan().toString()
                    ops = operators(plan)
                    if ops["aggregates"] > best.get("aggregates", -1):
                        best = ops
                print(f"{label}: {best}")


if __name__ == "__main__":
    main()
