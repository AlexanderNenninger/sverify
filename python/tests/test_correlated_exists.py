"""A correlated `[NOT] EXISTS` and `[NOT] IN` run on every engine (#345, #1608 item 11).

The lift writes it as a semi or anti join (`sql_lift`, the eval and round-trip checks in
`test_sql_lift_relations.py`); here the verified query runs on each engine
and gives the rows SQL gives: a NULL key matches nothing, so `EXISTS` is false
and `NOT EXISTS` true for it."""

import json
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


MAX = 2**63 - 1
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
    # In two steps: the key and the constant give `t.i + t.i = 2`.
    "u.v = t.i + t.i AND u.v = 2",
    "u.v = t.i + 1 AND u.v <> 7",
)
JOINED = {
    "inner": "SELECT t.i, u.v FROM t JOIN u ON t.i = u.k AND {}",
    "left": "SELECT t.i, u.v FROM t LEFT JOIN u ON t.i = u.k AND {}",
    "full": "SELECT t.i, u.v FROM t FULL JOIN u ON t.i = u.k AND {}",
    "two keys": "SELECT t.i, u.v FROM t JOIN u ON t.i = u.k AND t.j = u.v AND {}",
    "where": "SELECT t.i, u.v FROM t JOIN u ON t.i = u.k WHERE {}",
    # No key of two columns: only the first key may stay plain.
    "expression key": "SELECT t.i, u.v FROM t JOIN u ON t.i = u.w + 1 AND {}",
    "exists": "SELECT i FROM t WHERE EXISTS (SELECT 1 FROM u WHERE u.k = t.i AND {})",
    "not exists": "SELECT i FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.k = t.i AND {})",
}


@pytest.mark.parametrize(
    ("shape", "engine", "semantics"),
    [(shape, engine, "portable") for shape in JOINED for engine in DUCKDB_POLARS]
    + [(shape, "duckdb", "duckdb") for shape in JOINED]
    + [("exists", "spark", "portable"), ("not exists", "spark", "portable")],
)
def test_a_proved_condition_raises_on_no_row_that_the_join_drops(engine, shape, semantics):
    """From `t.i = u.k AND t.i + t.i = 2` DuckDB makes `u.k + u.k = 2` and evaluates it on all of
    `u`, where it overflows (#5464). Spark does it over a join, where it needs a setting (#5151).
    The last condition is written as `(CASE …) = 1` for its guard, which says nothing of `t.i`."""
    tables = {
        "t": pa.table({"i": [1, 2], "j": [1, 2]}),
        "u": pa.table(
            {"k": [1, 1, MAX, 0, -MAX], "v": [1, 2, 2, 2, 2], "w": [0, 0, MAX - 1, -1, -MAX]}
        ),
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
            requires={
                "t": ["i BETWEEN 1 AND 100"],
                "u": ["v BETWEEN 1 AND 100", f"w < {MAX}"],
            },
            semantics=semantics,
        )
        assert report.verdict is sv.Verdict.PROVED, query
        own = db.execute(query).fetchall()
        got = [tuple(row.values()) for row in report.run(con, engine).to_pylist()]
        assert canonical(got) == canonical(own), query


def test_the_terms_an_engine_joins_on_are_plain():
    """A key of two columns, or without one the first key with an expression."""
    types = {"t": {"i": "int64"}, "u": {"k": "int64", "v": "int64"}}
    needs = {"t": ["i BETWEEN 1 AND 100"]}

    def written(condition):
        query = f"SELECT t.i FROM t JOIN u ON {condition}"
        report = sv.verify(query, tables=types, requires=needs, semantics="duckdb")
        return report.to_sql("duckdb").count("THEN TRUE ELSE FALSE END")

    assert written("u.k = t.i + 1") == 0
    assert written("u.k = t.i + 1 AND u.v = t.i + 2") == 1
    assert written("t.i = u.k AND u.v = t.i + 2") == 1
    assert written("t.i = u.k AND u.v <> 7") == 0
    # An order across the sides stays, for a range join.
    assert written("t.i = u.k AND u.v >= t.i - 10 AND u.v < t.i + 10") == 0
    assert written("t.i = u.k AND t.i + 1 < 7") == 1
    # Beside a key with an expression no term that stays reads a column of the key (ruling
    # 537): over an equality of such a column DuckDB would copy the key's expression.
    assert written("u.k = t.i + 1 AND u.k = u.v AND t.i = 1") == 2
    assert written("u.k = t.i + 1 AND u.v = 2") == 0


#: Filters above a join, whose terms DuckDB must leave on their own side.
FILTERED = {
    "projection": "SELECT p FROM (SELECT t.i + t.i AS p FROM t JOIN u ON t.i = u.k) q WHERE p = 2",
    "two filters": "SELECT i FROM (SELECT * FROM (SELECT t.i, u.k FROM t JOIN u ON t.i = u.k) q "
    "WHERE i = k) r WHERE i + i = 2",
    "one side's equality": "SELECT i FROM (SELECT * FROM (SELECT t.i, t.j FROM t JOIN u "
    "ON t.i = u.k) q WHERE i = j) r WHERE i + i = 2",
    "grouping key": "SELECT i, n FROM (SELECT t.i, count(*) AS n FROM t JOIN u ON t.i = u.k "
    "GROUP BY t.i) q WHERE i + i = 2",
    "left join": "SELECT i FROM (SELECT t.i, u.v FROM t LEFT JOIN u ON t.i = u.k) q "
    "WHERE i + i = 2 AND v = 1",
    "union": "SELECT i FROM (SELECT t.i FROM t JOIN u ON t.i = u.k UNION ALL SELECT i FROM t) q "
    "WHERE i + i <> 7",
    "constant for the key": "SELECT i FROM (SELECT t.i, u.v FROM t JOIN u ON t.i + t.i = u.v) q "
    "WHERE v = 2",
    "another join below": "SELECT q.i FROM (SELECT t.i FROM t JOIN w ON t.i = w.k) q JOIN u "
    "ON q.i + q.i = u.v AND u.v = 2",
    "another join above": "SELECT q.i FROM (SELECT t.i, u.v FROM t JOIN u ON t.i + t.i = u.v) q "
    "JOIN w ON q.i = w.k WHERE q.v = 2",
}


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize("shape", FILTERED)
def test_a_proved_filter_above_a_join_raises_on_no_row_that_it_drops(shape, semantics):
    query, big = FILTERED[shape], {"k": [1, MAX, -MAX], "v": [1, 2, 2]}
    tables = {"t": pa.table({"i": [1, 2], "j": [1, MAX]}), "u": pa.table(big), "w": pa.table(big)}
    schemas = {name: table.schema for name, table in tables.items()}
    needs = {"t": ["i BETWEEN 1 AND 100"]}
    report = sv.verify(query, tables=schemas, requires=needs, semantics=semantics)
    assert report.verdict is sv.Verdict.PROVED
    con = sv.connect()
    for name, table in tables.items():
        con.put(name, table)
    assert report.run(con, "duckdb").num_rows > 0
    # A run without a raise shows little: DuckDB evaluates what can't raise first. Its plan has
    # the filter once for each input of the union, and no copy of it for another column.
    doubled = re.findall(r"\((\w+) \+ \1\) (?:=|!=) \d", plan_of(report.to_sql("duckdb"), tables))
    assert len(doubled) <= (2 if shape == "union" else 1)


def plan_of(sql: str, tables: dict[str, pa.Table]) -> str:
    """The conditions in DuckDB's plan of `sql` on tables of its own, but those in a CASE."""
    db = duckdb.connect()
    for name, table in tables.items():
        db.register("source", table)
        db.execute(f"CREATE TABLE {name} AS SELECT * FROM source")
        db.unregister("source")
    todo = json.loads(db.execute(f"EXPLAIN (FORMAT JSON) {sql}").fetchall()[0][1])
    found = []
    while todo:
        node = todo.pop()
        todo += node.get("children", [])
        info = node.get("extra_info", {})
        found += [str(info[k]) for k in ("Filters", "Expression", "Conditions") if k in info]
    return " ".join(text for text in found if "CASE" not in text)


@pytest.mark.parametrize(
    ("sql", "copied"),
    [
        ("SELECT t.i FROM t JOIN u ON t.i = u.k AND t.i + t.i = 2", "(k + k) = 2"),
        ("SELECT t.i FROM t JOIN u ON t.i = u.w - 9 AND u.w = u.k AND t.i = 1", "(k - 9) = 1"),
        (
            "SELECT t.i FROM t JOIN w ON t.i = w.k JOIN u ON t.i - 9 = u.v AND u.v = 2",
            "(k - 9) = 2",
        ),
        # Both terms in filters above the join, where `IS TRUE` hides nothing (#5469).
        (
            "SELECT i FROM (SELECT t.i, u.w, u.k FROM t JOIN u ON t.i = u.w - 9) q "
            "WHERE (w = k) IS TRUE AND (i = 1) IS TRUE",
            "(k - 9) = 1",
        ),
        # An order across the sides is not copied, nor a CASE.
        ("SELECT t.i FROM t JOIN u ON t.i = u.k AND u.v >= t.i - 9 AND u.v <= 5", None),
        ("SELECT t.i FROM t JOIN u ON t.i = u.k AND u.v >= t.i - 9 AND u.v = 5", None),
        (
            "SELECT t.i FROM t JOIN u ON t.i = u.k AND "
            "CASE WHEN t.i - 9 = 1 THEN TRUE ELSE FALSE END",
            None,
        ),
    ],
)
def test_what_duckdb_copies_over_a_key(sql, copied):
    """The rule of duckdb-exec-filter-pushdown, by DuckDB's plan: one that copies more or less
    fails here, on the engine canary's run of a new release too."""
    some = list(range(20))
    columns = {"t": ("i",), "u": ("k", "v", "w"), "w": ("k",)}
    tables = {name: pa.table(dict.fromkeys(cs, some)) for name, cs in columns.items()}
    plan = plan_of(sql, tables)
    assert copied in plan if copied else "(k - 9)" not in plan, plan


def test_a_filter_carries_no_key_that_can_raise_to_another_column():
    """A filter equates two columns of `u` above a join on `u.w + 5` (#5469). From the tables as
    they are DuckDB computes `u.x + 5` too, and raises. sverify puts the equality in a CASE, and
    the plan has no such expression."""
    db = duckdb.connect()
    db.execute("CREATE TABLE t AS SELECT range::BIGINT AS i FROM range(200)")
    db.execute(
        "CREATE TABLE u AS SELECT (range % 100)::BIGINT AS w, CASE WHEN range % 3 = 0 "
        f"THEN range % 100 ELSE {MAX} - range % 5 END::BIGINT AS x FROM range(5000)"
    )
    joined = "SELECT t.i, u.w, u.x FROM t JOIN u ON t.i = u.w + 5"
    query = f"SELECT i FROM (SELECT * FROM ({joined}) q WHERE {{}}) r WHERE {{}}"
    with pytest.raises(duckdb.OutOfRangeException):
        db.execute(query.format("(w = x) IS TRUE", "(i = 6) IS TRUE")).fetchall()
    schemas = {"t": {"i": "int64"}, "u": {"w": "int64", "x": "int64"}}
    needs = {"u": ["w BETWEEN 0 AND 100"]}
    report = sv.verify(query.format("w = x", "i = 6"), tables=schemas, requires=needs)
    assert report.verdict is sv.Verdict.PROVED
    assert set(db.execute(report.to_sql("duckdb")).fetchall()) == {(6,)}
    plan = plan_of(report.to_sql("duckdb"), {n: db.table(n).to_arrow_table() for n in schemas})
    assert "+ 5)" in plan and "+ 5) = 6" not in plan, plan


@pytest.mark.parametrize("statistics", [True, False], ids=["tables", "arrow"])
def test_a_key_carried_to_a_third_table_does_not_raise(statistics):
    """From `t.i = 2`, `t.i = u.w - 1` and `u.w = z.n` DuckDB makes `z.n - 1 = 2` (#5525) and
    evaluates it on `z` alone, where it raises. In the form sverify writes it stands above the join
    of `u` and `z`, whose rows have `z.n = u.w`. No rule of DuckDB is known that says so: where
    this fails, on a new release's canary run too, a proved plan can raise."""
    tables = {
        "t": pa.table({"i": range(200)}),
        "u": pa.table({"w": range(200)}),
        "z": pa.table({"n": [n if i % 5 else -MAX - 1 for i, n in enumerate(range(3000))]}),
    }
    db = duckdb.connect()
    for name, rows in tables.items():
        if statistics:
            db.execute(f"CREATE TABLE {name} AS SELECT * FROM rows")
        else:
            db.register(name, rows)

    def places(sql: str) -> set[int]:
        """The number of tables below each comparison of a difference with 2."""
        found = set()

        def tables_below(node: dict) -> int:
            below = sum(map(tables_below, node["children"])) + ("SCAN" in node["name"])
            info = node["extra_info"]
            if "- 1) = 2" in f"{info.get('Filters')} {info.get('Expression')}":
                found.add(below)
            return below

        tables_below(json.loads(db.execute(f"EXPLAIN (FORMAT JSON) {sql}").fetchall()[0][1])[0])
        return found

    query = "SELECT t.i FROM u JOIN z ON u.w = z.n JOIN t ON t.i = u.w - 1 WHERE t.i = 2"
    assert places(query) == {1}  # in the scans of `u` and `z`
    schemas = {"t": {"i": "int64"}, "u": {"w": "int64"}, "z": {"n": "int64"}}
    report = sv.verify(query, tables=schemas, requires={"u": ["w BETWEEN 0 AND 1000"]})
    assert report.verdict is sv.Verdict.PROVED
    written = report.to_sql("duckdb")
    assert places(written) == {2}  # above their join
    assert db.execute(written).fetchall() == [(2,)]
    if statistics:
        with pytest.raises(duckdb.OutOfRangeException):
            db.execute(query).fetchall()


def test_a_key_of_two_widths_is_carried_in_the_wider_one():
    """Above the join `z.n` is `u.w`, but `z.n - 1` would leave an INTEGER where `u.w - 1`
    doesn't leave a BIGINT. DuckDB carries `CAST(z.n AS BIGINT)` (#5525)."""
    least = -(2**31)
    db = duckdb.connect()
    db.execute(f"CREATE TABLE t AS SELECT unnest([{least - 1}, 5])::BIGINT AS i")
    db.execute(f"CREATE TABLE u AS SELECT unnest([{least}, 6])::BIGINT AS w")
    db.execute(f"CREATE TABLE z AS SELECT unnest([{least}, 6, 7])::INTEGER AS n")
    report = sv.verify(
        "SELECT t.i, z.n FROM u JOIN z ON u.w = z.n JOIN t ON t.i = u.w - 1 "
        f"WHERE t.i = {least - 1}",
        tables={"t": {"i": "int64"}, "u": {"w": "int64"}, "z": {"n": "int32"}},
        requires={"u": [f"w BETWEEN {least} AND 100"]},
    )
    assert report.verdict is sv.Verdict.PROVED
    written = report.to_sql("duckdb")
    assert db.execute(written).fetchall() == [(least - 1, least)]
    plan = db.execute(f"EXPLAIN (FORMAT JSON) {written}").fetchall()[0][1]
    assert re.search(r"CAST\(c\d+ AS BIGINT\) - 1\) = ", plan), plan


PAIR = {"t": {"i": "int64", "j": "int64"}, "u": {"k": "int64", "v": "int64"}}
BOUNDED = {"t": ["i BETWEEN 0 AND 100", "j BETWEEN 0 AND 100"]}


@pytest.mark.parametrize(
    "where", ["t.i = u.k AND t.j = u.v", "t.i = u.k AND t.j > 5", "t.i = u.k AND t.i + t.i = 2"]
)
def test_a_join_written_with_commas_is_hashed(where):
    """Its filter stands over a cross join, and DuckDB finds no key under `IS TRUE` (#5519). A term
    that can raise is in a CASE: over the key DuckDB would compute `u.k + u.k`."""
    query = f"SELECT t.i FROM t, u WHERE {where}"
    report = sv.verify(query, tables=PAIR, requires=BOUNDED)
    assert report.verdict is sv.Verdict.PROVED
    tables = {
        "t": pa.table({"i": [1, 2, 7], "j": [1, 2, 7]}),
        "u": pa.table({"k": [1, 7, MAX], "v": [1, 7, 0]}),
    }
    db = duckdb.connect()
    for name, table in tables.items():
        db.register(name, table)
    written = report.to_sql("duckdb")
    explained = db.execute(f"EXPLAIN (FORMAT JSON) {written}").fetchall()[0][1]
    assert "HASH_JOIN" in explained and " + " not in plan_of(written, tables), explained
    expected = {"t.j = u.v": {(1,), (7,)}, "t.j > 5": {(7,)}, "t.i + t.i = 2": {(1,)}}
    assert set(db.execute(written).fetchall()) == expected[where.split(" AND ")[1]]


@pytest.mark.parametrize(
    ("query", "hidden"),
    [
        ("SELECT i FROM t WHERE i + 1 > 5", False),
        ("SELECT i FROM t WHERE i + 1 > 5 AND i = j", True),
        ("SELECT i FROM (SELECT * FROM t WHERE i = j) q WHERE i + 1 > 5", True),
        ("SELECT i FROM (SELECT i, i = j AS b FROM t) q WHERE b AND i + 1 > 5", True),
        ("SELECT i FROM (SELECT i, i + 1 AS n, i = j AS b FROM t) q WHERE b AND n > 5", True),
        ("SELECT i FROM (SELECT i, i + j AS n FROM t) q WHERE i + 1 > 5", False),
        ("SELECT i FROM (SELECT i, i + 1 AS n FROM t) q WHERE n > 5", False),
        ("SELECT t.j FROM t JOIN u ON t.i = u.k WHERE t.j + 1 > 5", False),
        ("SELECT t.j FROM t JOIN u ON t.i = u.k WHERE t.i + 1 > 5", True),
    ],
)
def test_a_term_that_can_raise_is_hidden_only_where_its_column_is_equated(query, hidden):
    """DuckDB compares `i + 1 > 5` with a file's statistics, and not a CASE. With `i = j` in the
    plan it would compute `j + 1` too."""
    report = sv.verify(query, tables=PAIR, requires=BOUNDED)
    assert ("THEN TRUE ELSE FALSE END" in report.to_sql("duckdb")) == hidden


@pytest.mark.parametrize(
    "query",
    [
        "SELECT i FROM (SELECT i, i = j AS b, i * i AS s FROM t) q WHERE b AND s = 9",
        "SELECT i FROM (SELECT * FROM (SELECT i, i = j AS b, i * i AS s FROM t) z WHERE b) q "
        "WHERE s = 9",
        "SELECT i FROM (SELECT i, i = j AS b FROM t) q JOIN u ON u.k = q.i * q.i AND q.b "
        "WHERE u.k = 9",
        "SELECT i FROM (SELECT i, j, i * i AS s FROM t) q JOIN u ON u.k = q.s AND q.i = q.j "
        "WHERE u.k = 9",
        "SELECT i FROM (SELECT i = j AS b, i * i AS s, i FROM t GROUP BY 1, 2, 3) q "
        "WHERE b AND s = 9",
    ],
)
def test_a_computed_column_hides_no_equality_and_no_product(query):
    """DuckDB puts a column's expression in its place: from `b`, which is `i = j`, and `s = 9`,
    which is `i * i = 9`, it would compute `j * j` too, which no condition bounds."""
    tables = {"t": pa.table({"i": [3, 3, 4], "j": [3, MAX, 4]}), "u": pa.table({"k": [9, 16, 1]})}
    schemas = {n: {c: "int64" for c in t.column_names} for n, t in tables.items()}
    report = sv.verify(query, tables=schemas, requires={"t": ["i BETWEEN 0 AND 100"]})
    assert report.verdict is sv.Verdict.PROVED
    db = duckdb.connect()
    for name, table in tables.items():
        db.register(name, table)
    written = report.to_sql("duckdb")
    assert db.execute(written).fetchall() == [(3,)]
    products = set(re.findall(r"\((\w+) \* (\w+)\)", plan_of(written, tables)))
    assert len(products) <= 1, products
