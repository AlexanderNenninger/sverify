"""What a backend of the caller's runs for `sv.sql(query, tables=…)`: each name reads its own
input. An input was a CTE of the name the query gives it, after the query's own CTEs, so a CTE
could read the database's table of that name instead (#6987), and on SQLite a nested CTE of
another's name (#7006)."""

import ibis
import pytest
from ibis import _

import sverify as sv


def connect(backend):
    con = getattr(ibis, backend).connect()
    for name, k in (("s", 1), ("u", 2), ("orders", 3)):
        con.raw_sql(f"CREATE TABLE {name} (k INTEGER)")
        con.raw_sql(f"INSERT INTO {name} VALUES ({k}), ({k * 10}), (NULL)")
    con.raw_sql("CREATE TABLE none (k INTEGER)")
    return con


#: A query, its tables and the values it gives.
CASES = {
    "its own name": ("SELECT k FROM s", {"s": lambda con: con.table("s")}, [1, 10, None]),
    "its own name, filtered": (
        "SELECT k FROM s",
        {"s": lambda con: con.table("s").filter(_.k < 5)},
        [1],
    ),
    "swapped": (
        "SELECT s.k FROM s CROSS JOIN (SELECT max(k) AS m FROM u) x",
        {"u": lambda con: con.table("s"), "s": lambda con: con.table("u")},
        [2, 20, None],
    ),
    "swapped, in a UNION": (
        "SELECT k FROM s UNION ALL SELECT k FROM u WHERE k IS NOT NULL",
        {"s": lambda con: con.table("u"), "u": lambda con: con.table("s")},
        [1, 2, 10, 20, None],
    ),
    "swapped, in a subquery": (
        "SELECT k FROM s WHERE EXISTS (SELECT 1 FROM u WHERE u.k < s.k)",
        {"s": lambda con: con.table("u"), "u": lambda con: con.table("s")},
        [2, 20],
    ),
    "a CTE over it": (
        "WITH x AS (SELECT k FROM orders) SELECT k FROM x",
        {"orders": lambda con: con.table("orders").filter(_.k < 5)},
        [3],
    ),
    "a CTE over it, of another table": (
        "WITH x AS (SELECT k FROM orders) SELECT k FROM x",
        {"orders": lambda con: con.table("s")},
        [1, 10, None],
    ),
    "a CTE over it, and no table of its name": (
        "WITH x AS (SELECT k FROM src) SELECT k FROM x",
        {"src": lambda con: con.table("orders")},
        [3, 30, None],
    ),
    "a CTE of its name": (
        "WITH orders AS (SELECT k FROM orders WHERE k < 5) SELECT k FROM orders",
        {"orders": lambda con: con.table("orders")},
        [3],
    ),
    "a CTE of its table's name": (
        "WITH s AS (SELECT 5 AS k) SELECT o.k FROM o CROSS JOIN s",
        {"o": lambda con: con.table("s")},
        [1, 10, None],
    ),
    "a CTE of the name sverify takes": (
        "WITH sverify_cte AS (SELECT k FROM s) SELECT k FROM sverify_cte",
        {"s": lambda con: con.table("u")},
        [2, 20, None],
    ),
    "a nested CTE": (
        "SELECT k FROM (WITH s AS (SELECT k FROM s WHERE k < 5) SELECT k FROM s) z",
        {"s": lambda con: con.table("u")},
        [2],
    ),
    "a nested CTE of an outer one's name": (
        "WITH c AS (SELECT k FROM s WHERE k < 5) SELECT k FROM "
        "(WITH x AS (SELECT k FROM c), c AS (SELECT 99 AS k) SELECT k FROM x) z",
        {"s": lambda con: con.table("s")},
        [1],
    ),
    "a nested CTE that reads an outer one of its name": (
        "WITH c AS (SELECT k FROM s) SELECT k FROM "
        "(WITH c AS (SELECT k FROM c WHERE k < 5) SELECT k FROM c) z",
        {"s": lambda con: con.table("s")},
        [1],
    ),
    "a CTE that names its columns": (
        "WITH c(a) AS (SELECT k FROM s) SELECT c.a AS k FROM c",
        {"s": lambda con: con.table("u")},
        [2, 20, None],
    ),
    "twice": (
        "SELECT a.k FROM s a JOIN s b ON a.k = b.k",
        {"s": lambda con: con.table("u")},
        [2, 20],
    ),
    "in another case": ("SELECT S.k FROM S", {"s": lambda con: con.table("u")}, [2, 20, None]),
    "quoted": ('SELECT "s".k FROM "s"', {"s": lambda con: con.table("u")}, [2, 20, None]),
    "a name that needs quotes": (
        'SELECT "my orders".k FROM "my orders"',
        {"my orders": lambda con: con.table("u")},
        [2, 20, None],
    ),
    "a name with a schema": (
        "WITH x AS (SELECT k FROM main.orders) SELECT k FROM x",
        {"main.orders": lambda con: con.table("u")},
        [2, 20, None],
    ),
    "a name read with its schema": (
        "SELECT k FROM main.orders",
        {"orders": lambda con: con.table("u")},
        [2, 20, None],
    ),
    "a column read with its schema": (
        "SELECT main.orders.k FROM main.orders WHERE main.orders.k < 5",
        {"main.orders": lambda con: con.table("u")},
        [2],
    ),
    "a column read with its schema, of a table without": (
        "SELECT MAIN.Orders.k FROM orders JOIN s ON main.orders.k = s.k OR s.k = 1",
        {"orders": lambda con: con.table("u"), "s": lambda con: con.table("s")},
        [2, 20, None],
    ),
    "a column of an outer table read with its schema": (
        "SELECT a.orders.k FROM a.orders WHERE EXISTS (SELECT 1 FROM s WHERE s.k < a.orders.k)",
        {"a.orders": lambda con: con.table("u"), "s": lambda con: con.table("s")},
        [2, 20],
    ),
    "a CTE's column read with its schema": (
        "WITH x AS (SELECT a.orders.k FROM a.orders) SELECT x.k FROM x JOIN b.orders "
        "ON x.k = 2 * b.orders.k",
        {"a.orders": lambda con: con.table("u"), "b.orders": lambda con: con.table("s")},
        [2, 20],
    ),
    "one name in two schemas": (
        "SELECT p.k FROM a.orders p LEFT JOIN b.orders q ON p.k = q.k WHERE q.k IS NULL",
        {"a.orders": lambda con: con.table("u"), "b.orders": lambda con: con.table("s")},
        [2, 20, None],
    ),
    "a CTE of its name in another case": (
        "WITH Orders AS (SELECT k FROM orders WHERE k < 5) SELECT k FROM ORDERS",
        {"orders": lambda con: con.table("orders")},
        [3],
    ),
    "empty": (
        "WITH x AS (SELECT k FROM s) SELECT k FROM x",
        {"s": lambda con: con.table("none")},
        [],
    ),
}


@pytest.mark.parametrize("backend", ["duckdb", "sqlite"])
@pytest.mark.parametrize("case", CASES)
def test_each_name_reads_its_input(case, backend):
    query, tables, want = CASES[case]
    con = connect(backend)
    got = sv.sql(query, tables={n: table(con) for n, table in tables.items()})
    assert sorted(got.to_pyarrow()["k"].to_pylist(), key=lambda k: (k is None, k)) == want


def test_a_name_that_may_be_two_inputs():
    """The plan reads `main.orders`. The SQL for Ibis is written without the dialect's default."""
    con = connect("duckdb")
    step = sv.sql(
        "SELECT k FROM orders", tables={"main.orders": con.table("u"), "a.orders": con.table("s")}
    )
    with pytest.raises(sv.errors.UnsupportedError, match="either of two inputs"):
        step.to_pyarrow()


def test_a_step_over_a_step():
    con = connect("duckdb")
    inner = sv.sql("SELECT k FROM s WHERE k > 5", tables={"s": con.table("u")})
    outer = sv.sql("WITH s AS (SELECT k FROM u) SELECT k FROM s", tables={"u": inner})
    assert outer.filter(_.k > 0).to_pyarrow()["k"].to_pylist() == [20]


#: Ways to read a table of the name that a step's first input gets.
TAKEN = {
    "a table": lambda con: con.table("sverify_cte"),
    "a table in another case": lambda con: con.table("SVERIFY_CTE"),
    "a step": lambda con: sv.sql("SELECT k FROM s", tables={"s": con.table("sverify_cte")}),
}


@pytest.mark.parametrize("backend", ["duckdb", "sqlite"])
@pytest.mark.parametrize("case", TAKEN)
def test_a_table_of_the_name_sverify_takes(case, backend):
    """Read twice, it is a CTE of Ibis's own beside the step's, which SQLite lets read those."""
    con = connect(backend)
    con.raw_sql("CREATE TABLE sverify_cte (k INTEGER)")
    con.raw_sql("INSERT INTO sverify_cte VALUES (50), (NULL)")
    some = TAKEN[case](con).filter(_.k > 5)
    out = sv.sql("SELECT k FROM o", tables={"z": con.table("u"), "o": some.union(some)})
    assert out.to_pyarrow()["k"].to_pylist() == [50, 50]


@sv.transform(ensures=[lambda t: t.k < 5])
def few(orders):
    return sv.sql(
        "WITH x AS (SELECT k FROM orders) SELECT k FROM x",
        tables={"orders": orders.filter(orders.k < 5)},
    )


@sv.transform(ensures=["k = 1"])
def one(o):
    return sv.sql(
        "WITH c AS (SELECT 1 AS k) SELECT k FROM "
        "(WITH x AS (SELECT k FROM c), c AS (SELECT k FROM o) SELECT k FROM x) z",
        tables={"o": o},
    )


@pytest.mark.parametrize("backend", ["duckdb", "sqlite"])
@pytest.mark.parametrize("name", ["o", "s"])
def test_a_nested_cte_hides_no_outer_one(backend, name):
    """SQLite read the input's rows, 7, for the outer CTE's 1."""
    con = connect(backend)
    con.raw_sql("CREATE TABLE o (k INTEGER)")
    con.raw_sql("INSERT INTO o VALUES (7)")
    out = one(con.table(name))
    assert one.report and one.report.verdict == "proved"
    assert out.to_pyarrow()["k"].to_pylist() == [1]


def test_a_proved_condition_holds_of_the_rows():
    """It was proved, and returned 30 too."""
    import pyarrow as pa

    con = sv.connect("duckdb")
    con.put("orders", pa.table({"k": pa.array([3, 30], pa.int32())}))
    mine = con.table("orders")
    for table in (mine, connect("duckdb").table("orders")):
        out = few(table)
        assert few.report and few.report.verdict == "proved"
        assert out.to_pyarrow()["k"].to_pylist() == [3]
        if table is mine:  # the plan, which was right before too
            assert few.report.run(con)["k"].to_pylist() == [3]
