# ruff: noqa: E501 - the probes are SQL strings, one per line where they fit
"""Does a `CASE` in a subquery compute its arm only on the rows that take the arm (#6724)?

The writer computes an operand that an arm of a `CASE` repeats in a column of a
subquery below, under the arm's own conditions. Each query here comes in both forms,
the direct one and that one, over operands that raise on every row that doesn't take the
arm. Both have to give the same rows, or raise both. Where a second condition raises as
well (`SECOND`), a case is printed only where the two forms differ. The controls are queries
that have to raise. `written` has queries as sverify's writer writes them, with and
without such columns. `python case_in_subquery.py duckdb|spark` prints a count for each
configuration, and each case that differs.
"""

import itertools
import sys

RULES = ",".join(
    f"org.apache.spark.sql.catalyst.optimizer.{r}"
    for r in (
        "CollapseProject", "PushDownPredicates", "PushPredicateThroughNonJoin", "ColumnPruning",
        "ConvertToLocalRelation", "ConstantFolding", "SimplifyConditionals", "NullPropagation",
        "BooleanSimplification", "PushFoldableIntoBranches", "InferFiltersFromConstraints",
    )
)  # fmt: skip

# g: takes the first arm; h: takes the second; bad: takes no arm that reads the operand.
ROWS = [
    # id, g, h, bad, a, a2, i, s
    "(1, TRUE, TRUE, FALSE, NULL, NULL, 1, '5')",
    "(2, TRUE, FALSE, FALSE, NULL, NULL, 2, '7')",
    "(3, FALSE, TRUE, FALSE, NULL, NULL, 3, '9')",
    "(4, FALSE, FALSE, TRUE, 1, NULL, 0, 'x')",
    "(5, NULL, FALSE, TRUE, NULL, 1, 0, 'x')",
    "(6, FALSE, NULL, TRUE, 1, 1, 0, '')",
    "(7, NULL, NULL, TRUE, 0, 0, 0, 'x')",
]
TABLES = {"mixed": ROWS, "none takes it": ROWS[3:], "one row": ROWS[3:4], "empty": []}


def operands(engine: str) -> dict[str, str]:
    fail = "error('no')" if engine == "duckdb" else "raise_error('no')"
    return {
        "cast": "CAST(s AS INTEGER)",
        "guard": f"(CASE WHEN i = 0 THEN {fail} ELSE i END)",
        "overflow": "(CASE WHEN i = 0 THEN 2147483647 ELSE i END + CAST(1 AS INTEGER))",
        "log": "CAST(ln(i) * 10 AS INTEGER)" if engine == "duckdb" else "CAST(sqrt(9 / i) AS INT)",
    }


def shapes(r: str) -> dict[str, tuple[str, list[str], str]]:
    """Per shape: the direct value, the columns below, and the value over them; `{0}` is
    a column of the layer below. A column reading an earlier one goes a layer higher."""
    two = lambda x: f"({x} * 2 + {x})"  # noqa: E731
    return {
        "then": (f"CASE WHEN g THEN {two(r)} ELSE 0 END",
                 [f"CASE WHEN g THEN {r} ELSE NULL END"], f"CASE WHEN g THEN {two('b0')} ELSE 0 END"),
        "else": (f"CASE WHEN bad THEN 0 ELSE {two(r)} END",
                 [f"CASE WHEN bad THEN NULL ELSE {r} END"],
                 f"CASE WHEN bad THEN 0 ELSE {two('b0')} END"),
        "case in case": (f"CASE WHEN g THEN CASE WHEN h THEN {two(r)} ELSE 1 END ELSE 0 END",
                 [f"CASE WHEN g THEN CASE WHEN h THEN {r} ELSE NULL END ELSE NULL END"],
                 f"CASE WHEN g THEN CASE WHEN h THEN {two('b0')} ELSE 1 END ELSE 0 END"),
        "coalesce of three": (f"CASE WHEN a IS NOT NULL THEN a ELSE CASE WHEN a2 IS NOT NULL THEN a2 ELSE {two(r)} END END",
                 [f"CASE WHEN a IS NOT NULL THEN NULL ELSE CASE WHEN a2 IS NOT NULL THEN NULL ELSE {r} END END"],
                 f"CASE WHEN a IS NOT NULL THEN a ELSE CASE WHEN a2 IS NOT NULL THEN a2 ELSE {two('b0')} END END"),
        "two arms": (f"CASE WHEN g THEN {two(r)} ELSE CASE WHEN h THEN {r} - {r} ELSE 0 END END",
                 [f"CASE WHEN g THEN {r} ELSE NULL END",
                  f"CASE WHEN g THEN NULL ELSE CASE WHEN h THEN {r} ELSE NULL END END"],
                 f"CASE WHEN g THEN {two('b0')} ELSE CASE WHEN h THEN b1 - b1 ELSE 0 END END"),
        "condition with AND": (f"CASE WHEN NOT bad AND {r} > 5 THEN {two(r)} ELSE 0 END",
                 [f"CASE WHEN NOT bad AND {r} > 5 THEN {r} ELSE NULL END"],
                 f"CASE WHEN NOT bad AND {r} > 5 THEN {two('b0')} ELSE 0 END"),
        "arm and every row": (f"CASE WHEN g THEN {two(r)} ELSE 0 END + {r}",
                 [f"CASE WHEN g THEN {r} ELSE NULL END"],
                 f"CASE WHEN g THEN {two('b0')} ELSE 0 END + {r}"),
        "layer on layer": (f"CASE WHEN g THEN {two(two(r))} ELSE 0 END",
                 [f"CASE WHEN g THEN {r} ELSE NULL END", f"CASE WHEN g THEN {two('b0')} ELSE NULL END"],
                 f"CASE WHEN g THEN {two('b1')} ELSE 0 END"),
    }  # fmt: skip


def below(columns: list[str]) -> str:
    """The table with a column for each of `columns`, in layers where one reads another."""
    src, layered = "t", len(columns) == 2 and "b0" in columns[1]
    for group in [[(0, columns[0])], [(1, columns[1])]] if layered else [list(enumerate(columns))]:
        src = f"(SELECT s0.*, {', '.join(f'{c} AS b{j}' for j, c in group)} FROM {src} AS s0)"
    return src


PLACES = {
    "projection": "SELECT id, {v} AS v FROM {src} AS s1",
    "aggregate": "SELECT SUM({v}) AS v FROM {src} AS s1",
    "grouped": "SELECT id % 2 AS k, MAX({v}) AS v FROM {src} AS s1 GROUP BY id % 2",
    "filter": "SELECT id FROM {src} AS s1 WHERE ({v}) > 3",
    "filter above": "SELECT id FROM (SELECT id, {v} AS v FROM {src} AS s1) AS s2 WHERE v > 3",
    "filter on the condition above": (
        "SELECT id, v FROM (SELECT id, bad, {v} AS v FROM {src} AS s1) AS s2 WHERE bad"
    ),
}
# Two conditions, the second of which raises on the rows that take no arm: in one filter
# and in two, with a first condition that is false on those rows and one that is NULL.
RAISING = "CAST(s AS INTEGER) > 0"
NULLED = "CASE WHEN g THEN ({v}) > 3 ELSE NULL END"
STACKED = "SELECT id FROM (SELECT id, s FROM {{src}} AS s1 WHERE {}) AS s2 WHERE {}"
SECOND = {
    "two conditions": f"SELECT id FROM {{src}} AS s1 WHERE ({{v}}) > 3 AND {RAISING}",
    "two conditions, NULL first": f"SELECT id FROM {{src}} AS s1 WHERE {NULLED} AND {RAISING}",
    "two filters": STACKED.format("({v}) > 3", RAISING),
    "two filters, NULL first": STACKED.format(NULLED, RAISING),
}


def typed(engine: str) -> list[str]:
    """A value of each type the writer has, at the narrowest and widest number."""
    both = [
        "CAST(1 AS TINYINT)", "CAST(1 AS SMALLINT)", "CAST(1 AS INTEGER)", "CAST(1 AS BIGINT)",
        "CAST(1 AS FLOAT)", "CAST(1 AS DOUBLE)", "CAST(1 AS DECIMAL(1, 0))",
        "CAST(0 AS DECIMAL(1, 1))", "CAST(1 AS DECIMAL(18, 4))", "CAST(1 AS DECIMAL(38, 0))",
        "CAST(0 AS DECIMAL(38, 38))", "TRUE", "'a'", "DATE '2024-01-01'",
    ]  # fmt: skip
    if engine == "spark":
        return both + [
            "TIMESTAMP_NTZ '2024-01-01 00:00:00'", "TIMESTAMP '2024-01-01 00:00:00'",
            "TIME '01:02:03'", "INTERVAL '1' DAY", "array(1, NULL)", "array(CAST(1 AS DECIMAL(38, 2)))",
            "named_struct('a', 1, 'b', 'x')", "array(named_struct('a', 1))", "X'00'",
        ]  # fmt: skip
    return both + [
        "CAST(1 AS UTINYINT)", "CAST(1 AS UBIGINT)", "CAST(1 AS HUGEINT)", "CAST('a' AS ENUM('a', 'b'))",
        "TIMESTAMP '2024-01-01'", "TIMESTAMPTZ '2024-01-01'", "TIME '01:02:03'", "INTERVAL 1 DAY",
        "[1, NULL]", "[CAST(1 AS DECIMAL(38, 2))]", "[CAST('a' AS ENUM('a', 'b'))]",
        "{'a': 1, 'b': 'x'}", "[{'a': 1}]", "CAST('a' AS BLOB)", "CAST([1, 2] AS INTEGER[2])",
    ]  # fmt: skip


def written(engine: str) -> dict[str, tuple[str, str]]:
    """Per query: sverify's SQL without a column below for an arm's operand, and with it."""
    import copy
    import json
    from importlib import import_module

    import ibis

    from sverify.ibis_substrait import to_substrait_json
    from sverify.sql import to_sql

    binds = getattr(import_module(f"sverify_{engine}.dialect"), engine.upper())
    stays = copy.copy(binds)
    unbound = type("Unbound", (type(binds),), {"binds_in_arms": False})
    object.__setattr__(stays, "__class__", unbound)
    t = ibis.table(
        {"id": "int64", "g": "boolean", "h": "boolean", "x": "float64", "y": "float64"}, name="w"
    )
    deep = (t.x * 2.0).log10()  # nested once more, the form without fills Spark's heap (#6483)
    first = ibis.cases((t.g, deep), (t.h, deep + 1.0), else_=ibis.null().cast("float64")) > -9.0
    second = t.y.log10() > 0
    queries = {
        "one filter": t.filter(first),
        "two filters": t.filter(first).filter(second),
        "two conditions": t.filter(first & second),
        "projection": t.select("id", v=ibis.ifelse(t.g, deep, 0.0)),
    }
    out = {}
    for k, q in queries.items():
        # The checker gives the writer Substrait's own `and` for the producer's.
        plan = json.loads(to_substrait_json(q).replace("sverify_and", "and"))
        out[k] = to_sql(plan, stays), to_sql(plan, binds)
    return out


def check_written(engine: str, name: str, run) -> None:
    """The rows: two that take an arm, and three where the first condition is NULL and
    the second one's `log10` raises, and on two of them the first one's as well."""
    rows = "(1, TRUE, FALSE, 1e3, 1e1), (2, FALSE, TRUE, 1e3, 1e2), (3, FALSE, FALSE, -1e0, -1e0), "
    rows += "(4, NULL, NULL, -1e0, -1e0), (5, FALSE, NULL, 1e3, -1e0)"
    w = f"WITH w AS (SELECT * FROM (VALUES {rows}) AS v(id, g, h, x, y)) "
    for k, texts in written(engine).items():
        got = []
        for q in texts:
            try:
                got.append(sorted(map(tuple, run(w + q)), key=repr))
            except Exception as e:
                got.append(f"raises {type(e).__name__}")
        sizes = (
            "same text" if texts[0] == texts[1] else f"{len(texts[0])} and {len(texts[1])} bytes"
        )
        print(
            "written",
            engine,
            name,
            k,
            sizes,
            "agree" if got[0] == got[1] else "DIFFERS",
            *got,
            flush=True,
        )


def check(engine: str, name: str, run) -> None:
    def outcome(q: str):
        try:
            return sorted(map(tuple, run(q)), key=repr)
        except Exception:
            return "raises"

    n = raised = 0
    for table, rows in TABLES.items():
        cols = "id, g, h, bad, a, a2, i, s"
        values = ", ".join(rows or ROWS[:1])
        t = f"SELECT * FROM (VALUES {values}) AS v({cols})" + ("" if rows else " WHERE id < 0")
        for op, r in operands(engine).items():
            for (shape, (direct, columns, over)), (place, q) in itertools.product(
                shapes(r).items(), {**PLACES, **SECOND}.items()
            ):
                got = []
                for v, src in ((direct, "t"), (over, below(columns))):
                    got.append(outcome(f"WITH t AS ({t}) " + q.format(v=v, src=src)))
                n += 1
                raised += got[0] == "raises"
                lazy = shape != "arm and every row" and place not in SECOND
                if got[0] != got[1] or (lazy and got[0] == "raises"):
                    print("DIFFERS", engine, name, table, op, shape, place, *got, flush=True)
            unguarded = outcome(f"WITH t AS ({t}) SELECT {r} FROM t")
            if (unguarded == "raises") != bool(rows):
                print("CONTROL", engine, name, table, op, unguarded, flush=True)
    for v in typed(engine):
        q = f"SELECT typeof({v}), typeof(CASE WHEN g THEN {v} ELSE NULL END), "
        q += f"typeof(CASE WHEN g THEN NULL ELSE CASE WHEN h THEN {v} ELSE NULL END END) "
        got = outcome(q + "FROM (SELECT id < 9 AS g, id > 0 AS h FROM (SELECT 1 AS id) AS a) AS b")
        if got == "raises" or len(set(got[0])) != 1:
            print("TYPE", engine, name, v, got, flush=True)
    print(f"{engine} {name}: {n} pairs, {raised} raise in both, {len(typed(engine))} types")


def duckdb_runs():
    import duckdb

    for name, sets in {
        "optimizer on": [],
        "optimizer off": ["PRAGMA disable_optimizer"],
        "no common subexpressions": ["SET disabled_optimizers = 'common_subexpressions'"],
        "no filter pushdown": ["SET disabled_optimizers = 'filter_pushdown'"],
        "verified": ["PRAGMA enable_verification"],
    }.items():
        con = duckdb.connect()
        for s in sets:
            con.execute(s)
        yield f"{duckdb.__version__} {name}", lambda q, con=con: con.execute(q).fetchall()


def spark_runs():
    from pyspark.sql import SparkSession

    spark = (
        SparkSession.builder.master("local[2]")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.shuffle.partitions", "1")
        .getOrCreate()
    )
    spark.sparkContext.setLogLevel("OFF")
    codegen = {"spark.sql.codegen.wholeStage": "true", "spark.sql.codegen.factoryMode": "FALLBACK"}
    interpreted = {"spark.sql.codegen.wholeStage": "false", "spark.sql.codegen.factoryMode": "NO_CODEGEN"}  # fmt: skip
    local = "org.apache.spark.sql.catalyst.optimizer.ConvertToLocalRelation"
    for name, conf in {
        "folded": {**codegen, "spark.sql.optimizer.excludedRules": ""},
        "generated": {**codegen, "spark.sql.optimizer.excludedRules": local},
        "interpreted": {**interpreted, "spark.sql.optimizer.excludedRules": local},
        "generated, rules off": {**codegen, "spark.sql.optimizer.excludedRules": RULES},
        "interpreted, rules off": {**interpreted, "spark.sql.optimizer.excludedRules": RULES},
    }.items():
        for k, v in {
            **conf,
            "spark.sql.ansi.enabled": "true",
            "spark.sql.timeType.enabled": "true",
        }.items():
            spark.conf.set(k, v)
        yield f"{spark.version} {name}", lambda q: spark.sql(q).collect()


if __name__ == "__main__":
    for name, run in {"duckdb": duckdb_runs, "spark": spark_runs}[sys.argv[1]]():
        check_written(sys.argv[1], name, run)
        check(sys.argv[1], name, run)
