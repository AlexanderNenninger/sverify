"""Spark 4.3.0 (ANSI): `[LEFT] ASOF JOIN ... MATCH_CONDITION (l.t >= r.t) ON eqs` against
the reference's as-of shape (#3824): the setting that turns it on, ties, NULL keys, NULL
`t`, a second conjunct in `ON`, doubles, the column types, the bounds of BIGINT, and the
physical operator."""

from pyspark.sql import SparkSession

FLAG = "spark.sql.join.asofJoin.enabled"
spark = (
    SparkSession.builder.master("local[2]")
    .config("spark.sql.ansi.enabled", "true")
    .config("spark.ui.enabled", "false")
    .config("spark.sql.shuffle.partitions", "2")
    .getOrCreate()
)
spark.sparkContext.setLogLevel("OFF")
print("spark", spark.version, FLAG, "defaults to", spark.conf.get(FLAG))

# The grid of duckdb-asof-join: NULL keys and NULL `t` on both sides, a tie on the
# right (101, 102), repeated left times, a key without right rows.
L = (
    "(SELECT * FROM VALUES (1,5,1),(1,10,2),(1,10,3),(1,4,4),(2,7,5),(NULL,7,6),(3,NULL,7),"
    "(4,9,8),(1,NULL,9) AS l(k,t,id)) l"
)
R = (
    "(SELECT * FROM VALUES (1,5,100),(1,8,101),(1,8,102),(2,7,103),(2,9,104),(NULL,7,105),"
    "(3,NULL,106),(3,1,107),(1,NULL,108) AS r(k,t,v)) r"
)
# Doubles: NaN, both zeros, both infinities, in the key and in `t`.
LF = (
    "(SELECT * FROM VALUES (1D,double('nan'),1),(1D,double('inf'),2),(double('nan'),5D,3),"
    "(0D,0D,4),(-0D,-0D,5),(1D,-0D,6),(1D,1e308D,7),(1D,double('-inf'),8) AS l(k,t,id)) l"
)
RF = (
    "(SELECT * FROM VALUES (1D,double('nan'),100),(1D,double('inf'),101),(1D,-0D,102),"
    "(double('nan'),4D,103),(0D,0D,104),(-0D,-1D,105),(1D,0D,106) AS r(k,t,v)) r"
)
MATCH = "MATCH_CONDITION (l.t >= r.t)"


def one(left: str, right: str) -> str:
    """One probe of a column type: left rows `(t, id)`, right rows `(t, v)`."""
    return (
        f"SELECT l.id, r.v FROM (SELECT * FROM VALUES {left} AS l(t,id)) l LEFT ASOF JOIN "
        f"(SELECT * FROM VALUES {right} AS r(t,v)) r {MATCH} ORDER BY l.id"
    )


def by_k(left: str, right: str, join: str = "LEFT ASOF JOIN", on: str = "ON l.k = r.k") -> str:
    return f"SELECT l.id, r.v FROM {left} {join} {right} {MATCH} {on} ORDER BY l.id"


CASES = {
    "grid LEFT by k": by_k(L, R),
    "grid INNER by k": by_k(L, R, "ASOF JOIN"),
    "grid LEFT, no ON": by_k(L, R, on=""),
    "the tie's row, whole": (
        f"SELECT l.id, r.v, r.t FROM {L} LEFT ASOF JOIN {R} {MATCH} ON l.k = r.k"
        " WHERE l.id IN (1, 2, 3) ORDER BY l.id"
    ),
    "a second conjunct in ON (r.t >= l.t - 1)": by_k(L, R, on="ON l.k = r.k AND r.t >= l.t - 1"),
    "empty right": (
        f"SELECT l.id, r.v FROM {L} LEFT ASOF JOIN (SELECT * FROM {R} WHERE false) r {MATCH}"
        " ON l.k = r.k ORDER BY l.id"
    ),
    "empty left": (
        f"SELECT count(*) FROM (SELECT * FROM {L} WHERE false) l ASOF JOIN {R} {MATCH} ON l.k = r.k"
    ),
    "count LEFT": f"SELECT count(*) FROM {L} LEFT ASOF JOIN {R} {MATCH} ON l.k = r.k",
    "equal left rows": one("(5,1),(5,1)", "(5,100)"),
    "doubles by k": by_k(LF, RF),
    "doubles, no ON": by_k(LF, RF, on=""),
    "BIGINT bounds": one(
        "(9223372036854775807L,1),(-9223372036854775808L,2),(0L,3)",
        "(-9223372036854775808L,10),(9223372036854775807L,11)",
    ),
    "INT bounds": one("(2147483647,1),(0,2)", "(-2147483648,10),(-5,11)"),
    "string t": one("('b',1),('a',2),('c',3)", "('a',1),('bb',2),('b',3)"),
    "date t": one(
        "(DATE '2024-01-02',1),(DATE '0001-01-01',2),(DATE '9999-12-31',3)",
        "(DATE '2024-01-01',1),(DATE '0001-01-01',2)",
    ),
    "timestamp t": one(
        "(TIMESTAMP '2024-01-02 00:00:00',1),(TIMESTAMP '9999-12-31 23:59:59',2)",
        "(TIMESTAMP '2024-01-01 00:00:00',1),(TIMESTAMP '0001-01-01 00:00:00',2)",
    ),
    "timestamp_ntz t": one(
        "(TIMESTAMP_NTZ '2024-01-02 00:00:00',1)",
        "(TIMESTAMP_NTZ '2024-01-01 00:00:00',1),(TIMESTAMP_NTZ '2024-01-03 00:00:00',2)",
    ),
    "decimal t": one(
        "(5.50BD,1),(9999999999.99BD,2)",
        "(5.49BD,1),(5.51BD,2),(-9999999999.99BD,3)",
    ),
    "bool key with a NULL": (
        "SELECT l.id, r.v FROM (SELECT * FROM VALUES (true,5,1),(false,5,2),"
        "(CAST(NULL AS BOOLEAN),5,3) AS l(k,t,id)) l LEFT ASOF JOIN (SELECT * FROM VALUES"
        " (true,4,1),(false,5,2),(CAST(NULL AS BOOLEAN),5,3) AS r(k,t,v)) r"
        f" {MATCH} ON l.k = r.k ORDER BY l.id"
    ),
}


def run(sql: str) -> str:
    try:
        return str([tuple(r) for r in spark.sql(sql).collect()])
    except Exception as e:  # noqa: BLE001 - a probe records what Spark raises
        return f"{type(e).__name__}: {' '.join(str(e).split())[:110]}"


print("setting off:", run(CASES["grid LEFT by k"]))
spark.conf.set(FLAG, "true")
for name, sql in CASES.items():
    print(f"{name}: {run(sql)}")
for name in ("grid LEFT by k", "grid LEFT, no ON", "a second conjunct in ON (r.t >= l.t - 1)"):
    plan = spark.sql(CASES[name])._jdf.queryExecution().executedPlan().toString()
    print(f"operator, {name}:", next(ln.strip(" +-:") for ln in plan.splitlines() if "AsOf" in ln))
