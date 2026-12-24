"""A correlated `[NOT] EXISTS` and `[NOT] IN` run on every engine (#345, #1608 item 11).

The lift writes it as a semi or anti join (`sql_lift`, the eval and round-trip checks in
`test_sql_lift_relations.py`); here the verified query runs on each engine
and gives the rows SQL gives: a NULL key matches nothing, so `EXISTS` is false
and `NOT EXISTS` true for it."""

import re

import duckdb
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from sverify.testing import canonical

SCHEMAS = {
    "orders": pa.schema([("id", pa.int64()), ("customer", pa.string())]),
    "customers": pa.schema([("name", pa.string()), ("region", pa.string())]),
}
ORDERS = pa.table(
    {"id": [1, 2, 3, 4], "customer": ["ada", "bob", None, "zed"]}, schema=SCHEMAS["orders"]
)
CUSTOMERS = pa.table({"name": ["ada", "bob"], "region": ["eu", "us"]}, schema=SCHEMAS["customers"])


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize(
    ("query", "ids"),
    [
        (
            "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM customers c"
            " WHERE c.name = o.customer)",
            [1, 2],
        ),
        (
            "SELECT id FROM orders o WHERE NOT EXISTS (SELECT 1 FROM customers c"
            " WHERE c.name = o.customer)",
            [3, 4],
        ),
        (
            "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM customers c"
            " WHERE c.name = o.customer AND c.region = 'eu') AND o.id > 0",
            [1],
        ),
        # IN and NOT IN: a NULL needle or NULL in the subquery makes NOT IN NULL.
        (
            "SELECT id FROM orders o WHERE o.customer IN (SELECT c.name FROM customers c"
            " WHERE c.region = 'eu' AND c.name = o.customer)",
            [1],
        ),
        (
            "SELECT id FROM orders o WHERE o.customer NOT IN (SELECT c.name FROM customers c"
            " WHERE c.region = 'eu' AND c.name = o.customer)",
            [2, 3, 4],
        ),
    ],
)
def test_the_semi_and_anti_joins_agree_on_every_engine(engine, query, ids):
    report = sv.verify(query, tables=SCHEMAS, on_inferred="warn")
    con = sv.connect()
    con.put("orders", ORDERS)
    con.put("customers", CUSTOMERS)
    got = report.run(con, engine)
    assert sorted(r["id"] for r in got.to_pylist()) == ids


#: The conditions of an `EXISTS` over `t` and `u`, and whether each has an equality to hash on.
CONDITIONS = {
    "one equality": ("u.a = t.a", True),
    "two equalities": ("u.a = t.a AND u.b = t.b", True),
    "an equality and an inequality": ("u.a = t.a AND u.b <> t.b", True),
    "an inequality": ("u.b < t.b", False),
    "an equality under OR": ("u.a = t.a OR u.b = t.b", False),
    "an equality under NOT": ("NOT (u.a = t.a)", False),
}
PAIRS = pa.schema([("a", pa.int64()), ("b", pa.string())])
FULL = [(1, "x"), (1, "y"), (2, "x"), (3, "z")]
NULLS = [(None, "x"), (2, None), (None, None)]


def pairs(rows: list[tuple]) -> pa.Table:
    return pa.table({n: [r[i] for r in rows] for i, n in enumerate(PAIRS.names)}, schema=PAIRS)


def exists(condition: str, anti: bool) -> str:
    return f"SELECT a, b FROM t WHERE {'NOT ' * anti}EXISTS (SELECT 1 FROM u WHERE {condition})"


def query_itself(engine: str, query: str, tables: dict[str, pa.Table]) -> list[tuple]:
    """The rows the engine itself gives for `query`."""
    if engine == "duckdb":
        db = duckdb.connect()
        for name, table in tables.items():
            db.register(name, table)
        return db.execute(query).fetchall()
    from sverify_spark.engine import session

    spark = session().newSession()  # its views are its own
    for name, table in tables.items():
        spark.createDataFrame(table).createOrReplaceTempView(name)
    return [tuple(row) for row in spark.sql(query).collect()]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("anti", [False, True], ids=["exists", "not exists"])
@pytest.mark.parametrize("condition", CONDITIONS)
def test_null_keys_give_the_rows_of_the_query_itself(engine, anti, condition):
    """The written condition stands in the `EXISTS`'s `WHERE` without `IS TRUE` (#5244): the row
    stays or goes for NULL as for FALSE, with NULLs on either side, on both, and beside no row."""
    query = exists(CONDITIONS[condition][0], anti)
    report = sv.verify(query, tables={"t": PAIRS, "u": PAIRS}, on_inferred="off")
    for left, right in (
        (FULL, FULL[1:]),
        (FULL + NULLS, FULL[1:]),
        (FULL, FULL[1:] + NULLS),
        (FULL + NULLS, FULL[1:] + NULLS),
        (FULL + NULLS, NULLS),
        (FULL + NULLS, []),
    ):
        tables = {"t": pairs(left), "u": pairs(right)}
        con = sv.connect()
        for name, table in tables.items():
            con.put(name, table)
        own = query_itself("spark" if engine == "spark" else "duckdb", query, tables)
        got = [tuple(row.values()) for row in report.run(con, engine).to_pylist()]
        assert canonical(got) == canonical(own), (left, right)


#: The join operators of an `EXPLAIN`, DuckDB's and Spark's.
JOINS = r"(?:hash|nested ?loop|blockwise nl|merge|cartesian|cross) ?(?:join|product)"


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
@pytest.mark.parametrize("anti", [False, True], ids=["exists", "not exists"])
@pytest.mark.parametrize("condition", [c for c, (_, hashed) in CONDITIONS.items() if hashed])
def test_an_equality_is_hashed(engine, anti, condition):
    """The engine's own plan of the written SQL has the joins of the query itself, hash joins.
    Comparing every pair of rows took TPC-H's q18 over ten minutes on Spark and q21 over a minute
    on DuckDB (#5244)."""
    pytest.importorskip(f"sverify_{engine}")
    query = exists(CONDITIONS[condition][0], anti)
    sql = sv.verify(query, tables={"t": PAIRS, "u": PAIRS}, on_inferred="off").to_sql(engine)
    tables = {name: pairs(FULL * 50) for name in ("t", "u")}
    written, own = (
        re.findall(JOINS, str(query_itself(engine, f"EXPLAIN {text}", tables)).lower())
        for text in (sql, query)
    )
    assert written == own and {j.replace(" ", "") for j in written} == {"hashjoin"}


#: Conditions that hold for some row of `t`, raise on none, and would raise on `u`'s keys.
COPIED = (
    "t.i + t.i = 2",
    "t.i + t.i <> 7",
    "t.i + t.i > 1",
    "10 // t.i = 10",
    "10 % t.i = 0",
    "abs(t.i) = 1",
    "t.i + u.v = 2",
    "t.j > 0 AND 10 % t.i = 0",
)
JOINED = {
    "inner": "SELECT t.i, u.v FROM t JOIN u ON t.i = u.k AND {}",
    "left": "SELECT t.i, u.v FROM t LEFT JOIN u ON t.i = u.k AND {}",
    "full": "SELECT t.i, u.v FROM t FULL JOIN u ON t.i = u.k AND {}",
    "two keys": "SELECT t.i, u.v FROM t JOIN u ON t.i = u.k AND t.j = u.v AND {}",
    "where": "SELECT t.i, u.v FROM t JOIN u ON t.i = u.k WHERE {}",
    "exists": "SELECT i FROM t WHERE EXISTS (SELECT 1 FROM u WHERE u.k = t.i AND {})",
    "not exists": "SELECT i FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.k = t.i AND {})",
}


@pytest.mark.parametrize(
    ("shape", "engine"),
    [(shape, engine) for shape in JOINED for engine in DUCKDB_POLARS]
    + [("exists", "spark"), ("not exists", "spark")],
)
def test_a_proved_condition_raises_on_no_row_that_the_join_drops(engine, shape):
    """From `t.i = u.k AND t.i + t.i = 2` DuckDB makes `u.k + u.k = 2` and evaluates it on all of
    `u`, where it overflows (#5464). Spark does it over a join, where it needs a setting (#5151).
    The last condition is written as `(CASE …) = 1` for its guard, which says nothing of `t.i`."""
    tables = {
        "t": pa.table({"i": [1, 2], "j": [1, 2]}),
        "u": pa.table({"k": [1, 2**63 - 1, 0, -(2**63)], "v": [1, 1, 2, 2]}),
    }
    con = sv.connect()
    db = duckdb.connect()
    db.execute("SET disabled_optimizers = 'filter_pullup,filter_pushdown'")  # it copies nothing
    for name, table in tables.items():
        con.put(name, table)
        db.register(name, table)
    for condition in COPIED:
        query = JOINED[shape].format(condition)
        report = sv.verify(
            query,
            tables={name: table.schema for name, table in tables.items()},
            requires={"t": ["i BETWEEN 1 AND 100"], "u": ["v BETWEEN 1 AND 100"]},
        )
        assert report.verdict is sv.Verdict.PROVED, query
        own = db.execute(query).fetchall()
        got = [tuple(row.values()) for row in report.run(con, engine).to_pylist()]
        assert canonical(got) == canonical(own), query
