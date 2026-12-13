"""Spark 4.3.0 (ANSI): an as-of join written as a union of both sides and one window,
against Spark's own `ASOF JOIN` on the grid of spark-asof-join (#3933): ties, NULL keys,
NULL `t`, doubles, the column types, two keys, no key, and how the time of each form
grows with the rows of a key group."""

import sys
import time

from pyspark.sql import SparkSession

spark = (
    SparkSession.builder.master("local[2]")
    .config("spark.sql.ansi.enabled", "true")
    .config("spark.sql.join.asofJoin.enabled", "true")
    .config("spark.ui.enabled", "false")
    .config("spark.ui.showConsoleProgress", "false")
    .config("spark.sql.shuffle.partitions", "2")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("OFF")
print("spark", spark.version)


def asof(left: str, right: str, keys: list[str], inner: bool = False) -> str:
    """Spark's own join: each left row `(keys, t, id)` with its right row `(keys, t, v)`."""
    on = f" ON {' AND '.join(f'l.{k} = r.{k}' for k in keys)}" if keys else ""
    kind = "ASOF JOIN" if inner else "LEFT ASOF JOIN"
    return (
        f"SELECT l.id, r.v, r.t AS rt FROM ({left}) l {kind} ({right}) r "
        f"MATCH_CONDITION (l.t >= r.t){on}"
    )


def window(left: str, right: str, keys: list[str], inner: bool = False) -> str:
    """The same join as one sort: both sides in one relation, the right rows first at
    equal times, and each left row takes the last right row before it."""
    ks = "".join(f"{k}, " for k in keys)
    usable = " AND ".join(f"{c} IS NOT NULL" for c in [*keys, "t"])
    part = f"PARTITION BY {', '.join(keys)} " if keys else ""
    return (
        "SELECT id, m.v AS v, m.t AS rt FROM (SELECT side, id, "
        "last_value(CASE WHEN side = 0 THEN named_struct('t', t, 'v', v) END, true) OVER ("
        f"{part}ORDER BY t ASC NULLS FIRST, side ASC "
        "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS m FROM ("
        f"SELECT 1 AS side, {ks}t, id, NULL AS v FROM ({left}) UNION ALL "
        f"SELECT 0 AS side, {ks}t, NULL AS id, v FROM ({right}) WHERE {usable})) "
        "WHERE side = 1" + (" AND m IS NOT NULL" if inner else "")
    )


def values(rows: str, cols: str) -> str:
    return f"SELECT * FROM VALUES {rows} AS x({cols})"


# The grid of spark-asof-join: NULL keys and NULL `t` on both sides, a tie on the right
# (101, 102), repeated left times, a key without right rows.
L = values(
    "(1,5,1),(1,10,2),(1,10,3),(1,4,4),(2,7,5),(NULL,7,6),(3,NULL,7),(4,9,8),(1,NULL,9)", "k,t,id"
)
R = values(
    "(1,5,100),(1,8,101),(1,8,102),(2,7,103),(2,9,104),(NULL,7,105),(3,NULL,106),(3,1,107),"
    "(1,NULL,108)",
    "k,t,v",
)
# Doubles: NaN, both zeros, both infinities, in the key and in `t`.
LF = values(
    "(1D,double('nan'),1),(1D,double('inf'),2),(double('nan'),5D,3),(0D,0D,4),(-0D,-0D,5),"
    "(1D,-0D,6),(1D,1e308D,7),(1D,double('-inf'),8),(-0D,0D,9),(0D,-0D,10),"
    "(double('nan'),double('nan'),11)",
    "k,t,id",
)
RF = values(
    "(1D,double('nan'),100),(1D,double('inf'),101),(1D,-0D,102),(double('nan'),4D,103),"
    "(0D,0D,104),(-0D,-1D,105),(1D,0D,106),(double('nan'),double('nan'),107)",
    "k,t,v",
)
# Two keys, one of them NULL on some rows.
L2 = values("(1,'a',5,1),(1,'b',5,2),(1,NULL,5,3),(NULL,'a',5,4),(2,'a',1,5)", "k,j,t,id")
R2 = values("(1,'a',4,100),(1,'b',6,101),(1,NULL,1,102),(NULL,'a',1,103),(2,'a',1,104)", "k,j,t,v")


def typed(left: str, right: str) -> tuple[str, str, list[str]]:
    return values(left, "t,id"), values(right, "t,v"), []


CASES: dict[str, tuple[str, str, list[str]]] = {
    "grid by k": (L, R, ["k"]),
    "grid, no key": (L, R, []),
    "empty right": (L, f"SELECT * FROM ({R}) WHERE false", ["k"]),
    "empty left": (f"SELECT * FROM ({L}) WHERE false", R, ["k"]),
    "equal left rows": typed("(5,1),(5,1)", "(5,100)"),
    "doubles by k": (LF, RF, ["k"]),
    "doubles, no key": (LF, RF, []),
    "two keys": (L2, R2, ["k", "j"]),
    "BIGINT bounds": typed(
        "(9223372036854775807L,1),(-9223372036854775808L,2),(0L,3)",
        "(-9223372036854775808L,10),(9223372036854775807L,11)",
    ),
    "INT bounds": typed("(2147483647,1),(0,2)", "(-2147483648,10),(-5,11)"),
    "string t": typed("('b',1),('a',2),('c',3),('',4)", "('a',1),('bb',2),('b',3),('',4)"),
    "date t": typed(
        "(DATE '2024-01-02',1),(DATE '0001-01-01',2),(DATE '9999-12-31',3)",
        "(DATE '2024-01-01',1),(DATE '0001-01-01',2)",
    ),
    "timestamp t": typed(
        "(TIMESTAMP '2024-01-02 00:00:00',1),(TIMESTAMP '9999-12-31 23:59:59',2)",
        "(TIMESTAMP '2024-01-01 00:00:00',1),(TIMESTAMP '0001-01-01 00:00:00',2)",
    ),
    "timestamp_ntz t": typed(
        "(TIMESTAMP_NTZ '2024-01-02 00:00:00',1)",
        "(TIMESTAMP_NTZ '2024-01-01 00:00:00',1),(TIMESTAMP_NTZ '2024-01-03 00:00:00',2)",
    ),
    "decimal t": typed(
        "(5.50BD,1),(9999999999.99BD,2)", "(5.49BD,1),(5.51BD,2),(-9999999999.99BD,3)"
    ),
    "float t": typed(
        "(float('nan'),1),(float('inf'),2),(CAST(-0.0 AS FLOAT),3),(CAST(0.0 AS FLOAT),4)",
        "(float('nan'),10),(CAST(0.0 AS FLOAT),11),(float('-inf'),12)",
    ),
    "bool key with a NULL": (
        values("(true,5,1),(false,5,2),(CAST(NULL AS BOOLEAN),5,3)", "k,t,id"),
        values("(true,4,1),(false,5,2),(CAST(NULL AS BOOLEAN),5,3)", "k,t,v"),
        ["k"],
    ),
    "string key, case and spaces": (
        values("('a',5,1),('A',5,2),('a ',5,3),('',5,4)", "k,t,id"),
        values("('a',4,10),('A',3,11),('a ',2,12),('',1,13)", "k,t,v"),
        ["k"],
    ),
}


def rows(sql: str) -> list[tuple] | str:
    """The rows of `sql`, sorted as text (a NaN is not equal to itself as a float); what
    Spark raises otherwise."""
    try:
        return sorted((tuple(r) for r in spark.sql(sql).collect()), key=repr)
    except Exception as e:  # noqa: BLE001 - a probe records what Spark raises
        return f"{type(e).__name__}: {' '.join(str(e).split())[:110]}"


def same(a: list[tuple] | str, b: list[tuple] | str) -> bool:
    """Equal as text; a tie on the right may give another tied row, so the matched value
    is left out where the matched times agree."""
    if repr(a) == repr(b):
        return True
    if isinstance(a, str) or isinstance(b, str):
        return False
    return repr(sorted(((i, t) for i, _, t in a), key=repr)) == repr(
        sorted(((i, t) for i, _, t in b), key=repr)
    )


differ = 0
for name, (left, right, keys) in CASES.items():
    for inner in (False, True):
        own = rows(asof(left, right, keys, inner))
        form = rows(window(left, right, keys, inner))
        ok = same(own, form)
        differ += not ok
        kind = "INNER" if inner else "LEFT"
        print(f"{name}, {kind}: {'same' if ok else 'DIFFERS'}: {form}")
        if not ok:
            print(f"  ASOF JOIN gives: {own}")
print("cases that differ:", differ)

plan = spark.sql(window(L, R, ["k"]))._jdf.queryExecution().executedPlan().toString()
print("operators, union and window:", [ln.strip(" +-:").split(" ")[0] for ln in plan.splitlines()])

# The time of each form against the rows of one key group: two groups, n rows a side.
for n in [int(a) for a in sys.argv[1:]]:
    spark.range(n).selectExpr(
        "id % 2 AS k", "(id * 7919) % 1000003 AS t", "id"
    ).createOrReplaceTempView("pl")
    spark.range(n).selectExpr(
        "id % 2 AS k", "(id * 104729) % 1000003 AS t", "id AS v"
    ).createOrReplaceTempView("pr")
    out = {}
    for label, form_of in (("ASOF JOIN", asof), ("union and window", window)):
        t0 = time.time()
        q = form_of("SELECT * FROM pl", "SELECT * FROM pr", ["k"])
        row = spark.sql(f"SELECT count(*), count(v), sum(v), sum(rt) FROM ({q})").first()
        out[label] = (tuple(row), time.time() - t0)
    agree = out["ASOF JOIN"][0] == out["union and window"][0]
    print(
        f"{n} rows a side, {n // 2} a group: ASOF JOIN {out['ASOF JOIN'][1]:.2f} s, "
        f"union and window {out['union and window'][1]:.2f} s, same result: {agree}"
    )
spark.stop()
