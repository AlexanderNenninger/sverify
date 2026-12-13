"""Spark 4.3.0 (ANSI): an as-of join written as a union of both sides and one window,
in the shape sverify's Spark dialect writes it (`Spark.asof_join`, #3933, ruling 440),
against Spark's own `ASOF JOIN`: the grid of spark-asof-join (ties, NULL keys, NULL
`t`, doubles, the column types, two keys, no key), the zeros by themselves, sides of
two integer or float widths, a matched row of NULLs, a chained join, shuffled sides,
the type of every carried column (binary and map among them), the operators Spark
plans, how the time of each form grows with the rows of a key group, and where Spark
computes the form's rows over a table the driver holds."""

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

Casts = dict[str, str]


def asof(left: str, right: str, keys: list[str], inner: bool = False) -> str:
    """Spark's own join as a FROM clause over `la` and `ra`."""
    on = f" ON {' AND '.join(f'la.{k} = ra.{k}' for k in keys)}" if keys else ""
    kind = "ASOF JOIN" if inner else "LEFT ASOF JOIN"
    return f"({left}) la {kind} ({right}) ra MATCH_CONDITION (la.t >= ra.t){on}"


def window(
    left: str, right: str, keys: list[str], inner: bool = False, casts: Casts | None = None
) -> str:
    """The same join as one sort, as a FROM clause: one derived table `la` that holds
    the left side's columns and a struct column `ra`, the matched right row.

    Both sides go into one relation, each row whole in a struct of its side, beside its
    key and time at the type they are compared at (`casts`). The right rows sort first at
    equal times, and each left row takes the last right row before it."""
    casts = casts or {}
    col = lambda a, c: f"CAST({a}.{c} AS {casts[c]})" if c in casts else f"{a}.{c}"  # noqa: E731
    lk = "".join(f"{col('la', k)} AS _k{i}, " for i, k in enumerate(keys))
    rk = "".join(f"{col('ra', k)} AS _k{i}, " for i, k in enumerate(keys))
    usable = " AND ".join(f"ra.{c} IS NOT NULL" for c in [*keys, "t"])
    part = f"PARTITION BY {', '.join(f'_k{i}' for i in range(len(keys)))} " if keys else ""
    return (
        "(SELECT _l.*, _m AS ra FROM (SELECT _side, _l, last_value(_r, true) OVER ("
        f"{part}ORDER BY _t ASC NULLS FIRST, _side ASC "
        "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS _m FROM ("
        f"SELECT 1 AS _side, {lk}{col('la', 't')} AS _t, struct(la.*) AS _l, NULL AS _r "
        f"FROM ({left}) AS la UNION ALL "
        f"SELECT 0 AS _side, {rk}{col('ra', 't')} AS _t, NULL AS _l, struct(ra.*) AS _r "
        f"FROM ({right}) AS ra WHERE {usable})) WHERE _side = 1"
        + (" AND _m IS NOT NULL" if inner else "")
        + ") AS la"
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

Case = tuple[str, str, list[str], Casts]


def typed(left: str, right: str, casts: Casts | None = None) -> Case:
    return values(left, "t,id"), values(right, "t,v"), [], casts or {}


BIG = {"k": "BIGINT", "t": "BIGINT"}
CASES: dict[str, Case] = {
    "grid by k": (L, R, ["k"], BIG),
    "grid, no key": (L, R, [], BIG),
    "grid by k, both sides shuffled": (
        f"SELECT * FROM ({L}) ORDER BY hash(id, 7)",
        f"SELECT * FROM ({R}) ORDER BY hash(v, 3)",
        ["k"],
        BIG,
    ),
    "empty right": (L, f"SELECT * FROM ({R}) WHERE false", ["k"], BIG),
    "empty left": (f"SELECT * FROM ({L}) WHERE false", R, ["k"], BIG),
    "equal left rows": typed("(5,1),(5,1)", "(5,100)"),
    "doubles by k": (LF, RF, ["k"], {"k": "DOUBLE", "t": "DOUBLE"}),
    "doubles, no key": (LF, RF, [], {"t": "DOUBLE"}),
    # The zeros by themselves: the only candidate of a left zero is the other zero.
    "left -0.0, right 0.0, in t": typed("(-0D,1)", "(0D,100)", {"t": "DOUBLE"}),
    "left 0.0, right -0.0, in t": typed("(0D,1)", "(-0D,100)", {"t": "DOUBLE"}),
    "left -0.0, right 0.0, in k": (
        values("(-0D,5,1)", "k,t,id"),
        values("(0D,4,100)", "k,t,v"),
        ["k"],
        {"k": "DOUBLE"},
    ),
    "left 0.0, right -0.0, in k": (
        values("(0D,5,1)", "k,t,id"),
        values("(-0D,4,100)", "k,t,v"),
        ["k"],
        {"k": "DOUBLE"},
    ),
    "left NaN, right NaN, in k and t": (
        values("(double('nan'),double('nan'),1)", "k,t,id"),
        values("(double('nan'),double('nan'),100),(double('nan'),double('inf'),101)", "k,t,v"),
        ["k"],
        {"k": "DOUBLE", "t": "DOUBLE"},
    ),
    "two keys": (L2, R2, ["k", "j"], {"k": "BIGINT", "j": "STRING", "t": "BIGINT"}),
    # Sides of two widths: the key and the time are cast to the wider on both sides.
    "INT left, BIGINT right": (
        values(
            "(CAST(1 AS INT),CAST(5 AS INT),1),(CAST(2 AS INT),CAST(2147483647 AS INT),2)", "k,t,id"
        ),
        values("(1L,4L,100),(2L,2147483648L,101),(2L,2147483647L,102)", "k,t,v"),
        ["k"],
        BIG,
    ),
    "FLOAT left, DOUBLE right": (
        values(
            "(CAST(0.1 AS FLOAT),CAST(0.1 AS FLOAT),1),"
            "(CAST(2 AS FLOAT),CAST(16777216 AS FLOAT),2)",
            "k,t,id",
        ),
        values(
            "(CAST(CAST(0.1 AS FLOAT) AS DOUBLE),0.1D,100),(0.1D,0D,101),(2D,16777217D,102),"
            "(2D,16777215D,103)",
            "k,t,v",
        ),
        ["k"],
        {"k": "DOUBLE", "t": "DOUBLE"},
    ),
    "a matched right row of NULLs": (
        values("(1,5,1),(2,5,2)", "k,t,id"),
        f"SELECT k, t, CAST(NULL AS INT) AS v FROM ({values('(1,4,0)', 'k,t,v')})",
        ["k"],
        BIG,
    ),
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
        {},
    ),
    "string key, case and spaces": (
        values("('a',5,1),('A',5,2),('a ',5,3),('',5,4)", "k,t,id"),
        values("('a',4,10),('A',3,11),('a ',2,12),('',1,13)", "k,t,v"),
        ["k"],
        {},
    ),
}
ITEMS = "la.id, ra.v, ra.t AS rt"


def rows(sql: str) -> list[tuple] | str:
    """The rows of `sql`, sorted as text (a NaN is not equal to itself as a float); what
    Spark raises otherwise."""
    try:
        return sorted((tuple(r) for r in spark.sql(sql).collect()), key=repr)
    except Exception as e:  # noqa: BLE001 - a probe records what Spark raises
        return f"{type(e).__name__}: {' '.join(str(e).split())[:160]}"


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


def compare(name: str, own_sql: str, form_sql: str) -> None:
    global differ
    own, form = rows(own_sql), rows(form_sql)
    ok = same(own, form) if len(ITEMS.split(",")) == 3 else repr(own) == repr(form)
    differ += not ok
    print(f"{name}: {'same' if ok else 'DIFFERS'}: {form}")
    if not ok:
        print(f"  ASOF JOIN gives: {own}")


for name, (left, right, keys, casts) in CASES.items():
    for inner in (False, True):
        compare(
            f"{name}, {'INNER' if inner else 'LEFT'}",
            f"SELECT {ITEMS} FROM {asof(left, right, keys, inner)}",
            f"SELECT {ITEMS} FROM {window(left, right, keys, inner, casts)}",
        )

# A chained join: one as-of join's output is the left side of the next.
THIRD = values("(1,3,1000),(1,9,1001),(2,7,1002)", "k,t,v")


def chain(form) -> str:  # noqa: ANN001 - `asof` or `window`
    first = f"SELECT la.k, la.t, la.id, ra.v AS v1 FROM {form(L, R, ['k'])}"
    return f"SELECT la.id, la.v1 AS v, ra.t AS rt FROM {form(first, THIRD, ['k'])}"


compare("chained, LEFT", chain(asof), chain(window))

# The type and the value of every carried column, binary and map among them (D67).
WIDE = (
    "CAST({n} AS TINYINT) AS a, CAST({n} AS SMALLINT) AS b, CAST({n} AS INT) AS c, "
    "CAST({n} AS BIGINT) AS d, CAST({n} AS FLOAT) AS e, CAST({n} AS DOUBLE) AS f, "
    "CAST({n} AS DECIMAL(5,2)) AS g, CAST({n} AS DECIMAL(38,10)) AS h, 's{n}' AS i, "
    "DATE '2024-01-0{n}' AS j, TIMESTAMP '2024-01-0{n} 01:02:03.456789' AS k2, "
    "TIMESTAMP_NTZ '2024-01-0{n} 01:02:03.456789' AS l2, array({n}, NULL) AS m2, "
    "CAST('b{n}' AS BINARY) AS n2, map('k{n}', {n}) AS o, {n} > 1 AS p, "
    "named_struct('x', {n}, 'y', 's') AS q, INTERVAL '{n}' DAY AS r2"
)
WL = (
    f"SELECT 1 AS k, 5 AS t, {WIDE.format(n=1)} UNION ALL "
    f"SELECT 1 AS k, 9 AS t, {WIDE.format(n=2)} UNION ALL "
    f"SELECT 7 AS k, 9 AS t, {WIDE.format(n=3)}"
)
WR = (
    f"SELECT 1 AS k, 4 AS t, {WIDE.format(n=4)} UNION ALL SELECT 1 AS k, 8 AS t, {WIDE.format(n=5)}"
)
COLS = [
    "a",
    "b",
    "c",
    "d",
    "e",
    "f",
    "g",
    "h",
    "i",
    "j",
    "k2",
    "l2",
    "m2",
    "n2",
    "o",
    "p",
    "q",
    "r2",
]
for form, label in ((asof, "ASOF JOIN"), (window, "union and window")):
    frm = form(WL, WR, ["k"])
    types = spark.sql(
        "SELECT DISTINCT "
        + ", ".join(f"typeof(la.{c}), typeof(ra.{c})" for c in COLS)
        + f" FROM {frm}"
    ).collect()
    out = rows("SELECT " + ", ".join(f"la.{c}, ra.{c}" for c in COLS) + f" FROM {frm}")
    print(f"carried columns, {label}: types {[tuple(r) for r in types]}")
    print(f"carried columns, {label}: rows {out}")

# Opaque values by themselves (D67), the ones spark-opaque-carry lists: each row of
# `o` on the left and on the right of the form, matched with itself, against `o` as it is.
OPAQUE = " UNION ALL ".join(
    f"SELECT {i} AS k, 5 AS t, {i} AS id, {b} AS b, {m} AS m"
    for i, (b, m) in enumerate(
        [
            ("CAST('ab' AS BINARY)", "map('a', 1L)"),
            ("CAST(NULL AS BINARY)", "CAST(NULL AS MAP<STRING, BIGINT>)"),
            ("CAST('' AS BINARY)", "CAST(map() AS MAP<STRING, BIGINT>)"),
            ("X'00'", "map(concat('z', chr(0)), 0L)"),
            (
                "CAST(repeat('x', 1048576) AS BINARY)",
                "map_from_arrays(transform(sequence(1, 1000), i -> CAST(i AS STRING)), "
                "sequence(1L, 1000L))",
            ),
        ],
        start=1,
    )
)
spark.sql(OPAQUE).createOrReplaceTempView("o")
carried = spark.sql(
    "SELECT la.id, la.b AS lb, ra.b AS rb, la.m AS lm, ra.m AS rm, "
    "typeof(la.b), typeof(ra.b), typeof(la.m), typeof(ra.m) "
    f"FROM {window('SELECT * FROM o', 'SELECT * FROM o', ['k'])} ORDER BY la.id"
).collect()
given = {r.id: (r.b, r.m) for r in spark.sql("SELECT id, b, m FROM o").collect()}
unchanged = all((r.lb, r.lm) == given[r.id] and (r.rb, r.rm) == given[r.id] for r in carried)
print(
    f"opaque values through the form: {len(carried)} rows, every binary and map equal to "
    f"the input's on both sides: {unchanged}; NULL rows: "
    f"{[r.id for r in carried if r.lb is None and r.rb is None and r.lm is None]}; "
    f"types {sorted({tuple(r)[5:] for r in carried})}"
)

# Where the union's rows are computed. Over a table Spark's tasks read (`range`) the
# form's projection is an operator of the plan. Over a table the driver holds, as an
# Arrow table passed to `createDataFrame` is, the optimizer has evaluated it already:
# the scan's columns are the form's (`ConvertToLocalRelation`).
import pyarrow as pa  # noqa: E402

for name, value in (("dl", "id"), ("dr", "v")):
    held = pa.table({"k": [1, 1, 2], "t": [5, 9, 7], value: [0, 1, 2]})
    spark.createDataFrame(held).createOrReplaceTempView(name)
    spark.range(3).selectExpr("id % 2 AS k", "id AS t", f"id AS {value}").createOrReplaceTempView(
        name.replace("d", "t")
    )
for label, lt, rt in (("tasks' tables", "tl", "tr"), ("driver-held tables", "dl", "dr")):
    frm = window(f"SELECT * FROM {lt}", f"SELECT * FROM {rt}", ["k"])
    tree = spark.sql(f"SELECT {ITEMS} FROM {frm}")._jdf.queryExecution().executedPlan().toString()
    below = [
        ln.strip(" +-:")[:78]
        for ln in tree.splitlines()[
            tree.splitlines().index(next(ln for ln in tree.splitlines() if "Union" in ln)) + 1 :
        ]
    ]
    print(f"below the union, {label}: {below}")

plan = spark.sql(f"SELECT {ITEMS} FROM {window(L, R, ['k'], False, BIG)}")
tree = plan._jdf.queryExecution().executedPlan().toString()
print("operators, union and window:", [ln.strip(" +-:").split(" ")[0] for ln in tree.splitlines()])
print("cases that differ:", differ)


def timed(form, groups: int, n: int, heavy: bool = False) -> tuple[tuple, float]:  # noqa: ANN001
    """`n` rows a side in `groups` key groups; `heavy` puts half the rows in one group."""
    key = f"CASE WHEN id % 2 = 0 THEN 0 ELSE 1 + id % {groups} END" if heavy else f"id % {groups}"
    spark.range(n).selectExpr(
        f"{key} AS k", "(id * 7919) % 1000003 AS t", "id"
    ).createOrReplaceTempView("pl")
    spark.range(n).selectExpr(
        f"{key} AS k", "(id * 104729) % 1000003 AS t", "id AS v"
    ).createOrReplaceTempView("pr")
    keys = ["k"] if groups else []
    t0 = time.time()
    q = f"SELECT {ITEMS} FROM {form('SELECT * FROM pl', 'SELECT * FROM pr', keys)}"
    row = spark.sql(f"SELECT count(*), count(v), sum(v), sum(rt) FROM ({q})").first()
    return tuple(row), time.time() - t0


# The time of each form against the rows of one key group: two groups, n rows a side.
for n in [int(a) for a in sys.argv[1:] if not a.startswith("--")]:
    own, form = timed(asof, 2, n), timed(window, 2, n)
    print(
        f"{n} rows a side, {n // 2} a group: ASOF JOIN {own[1]:.2f} s, "
        f"union and window {form[1]:.2f} s, same result: {own[0] == form[0]}"
    )
if "--large" in sys.argv:
    # At size, the form alone: 100 groups; half the rows in one group; no key at all,
    # where the window has no partition and Spark sorts every row in one task.
    for label, groups, heavy in (("100 groups", 100, False), ("half in one group", 100, True)):
        res, secs = timed(window, groups, 1_000_000, heavy)
        print(f"1,000,000 rows a side, {label}: union and window {secs:.2f} s, {res}")
    spark.range(1_000_000).selectExpr("(id * 7919) % 1000003 AS t", "id").createOrReplaceTempView(
        "pl"
    )
    spark.range(1_000_000).selectExpr(
        "(id * 104729) % 1000003 AS t", "id AS v"
    ).createOrReplaceTempView("pr")
    t0 = time.time()
    q = f"SELECT {ITEMS} FROM {window('SELECT * FROM pl', 'SELECT * FROM pr', [])}"
    res = tuple(spark.sql(f"SELECT count(*), count(v), sum(v), sum(rt) FROM ({q})").first())
    print(f"1,000,000 rows a side, no key: union and window {time.time() - t0:.2f} s, {res}")
spark.stop()
