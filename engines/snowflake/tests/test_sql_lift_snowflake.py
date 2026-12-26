"""Snowflake's SQL through sverify's lift (`sverify_snowflake.sql`, #3262): what each
construct gives, computed by Lean's evaluator over small tables, and what is refused.
No test needs an account."""

from __future__ import annotations

import datetime
import json
from decimal import Decimal
from typing import Any

import ibis
import pytest
import sqlglot
import sqlglot.expressions as sge

import sverify as sv
from sverify import _plugins
from sverify._lean_eval import lean_values, with_tables
from sverify.engines import dialect_tables
from sverify.plan_json import Unsupported
from sverify_snowflake import ASSUMES, FRONT_END, PROFILE, SnowflakeColumn, SnowflakeType
from sverify_snowflake.sql import RULES, SYNTAX, lift_snowflake

SCHEMAS = {
    "orders": ibis.schema(
        {
            "id": "decimal(38, 0)",
            "cust": "decimal(38, 0)",
            "status": "string",
            "amount": "decimal(12, 2)",
            "d": "date",
            "flag": "boolean",
        }
    ),
    "cust": ibis.schema({"id": "decimal(38, 0)", "name": "string"}),
    "raw": ibis.schema(
        {"id": "int64", "ntz": "timestamp(9)", "tz": "timestamp('UTC')", "x": "float64"}
    ),
}
D = Decimal
DAY = datetime.date(2024, 1, 1)
ROWS: dict[str, list[tuple]] = {
    "orders": [
        (D(1), D(10), "x", D("1.50"), DAY, True),
        (D(2), D(10), None, D("-2.50"), None, None),
        (D(3), D(20), "y", None, datetime.date(2024, 2, 29), False),
        (D(4), None, "x", D("0.05"), DAY, True),
    ],
    "cust": [(D(10), "ann"), (D(30), "bob")],
}


def rows(query: str) -> list[tuple]:
    """The rows Lean's evaluator gives for `query` over `ROWS`, sorted."""
    plan = lift_snowflake(query, SCHEMAS, "portable").plan
    return sorted(lean_values(json.dumps(with_tables(plan, ROWS))), key=repr)


READ: dict[str, tuple[str, list[tuple]]] = {
    "names": ('SELECT o.ID, "STATUS" AS s FROM Orders o WHERE Id < 3', [(1, "x"), (2, None)]),
    "where drops NULL": ("SELECT id FROM orders WHERE status <> 'x'", [(3,)]),
    "iff takes ELSE for NULL": (
        "SELECT id, IFF(status = 'x', 1, 0) AS f FROM orders",
        [(1, 1), (2, 0), (3, 0), (4, 1)],
    ),
    "nvl and zeroifnull": (
        "SELECT NVL(status, '-') AS s, ZEROIFNULL(amount) AS a FROM orders WHERE id IN (2, 3)",
        [("-", D("-2.50")), ("y", D(0))],
    ),
    "case of two scales": (
        "SELECT CASE WHEN flag THEN id ELSE amount END AS v FROM orders WHERE id < 3",
        [(D("-2.50"),), (D("1.00"),)],
    ),
    "qualify": (
        "SELECT id FROM orders QUALIFY ROW_NUMBER() OVER (PARTITION BY cust ORDER BY id DESC) = 1",
        [(2,), (3,), (4,)],
    ),
    "qualify by an alias": (
        "SELECT id, ROW_NUMBER() OVER (ORDER BY id DESC) AS rn FROM orders QUALIFY rn <= 2",
        [(3, 2), (4, 1)],
    ),
    # NULLs are the largest: first under DESC.
    "null placement": (
        "SELECT id FROM orders QUALIFY ROW_NUMBER() OVER (ORDER BY amount DESC) = 1",
        [(3,)],
    ),
    "order by takes the alias": (
        "SELECT amount AS id FROM orders ORDER BY id LIMIT 1",
        [(D("-2.50"),)],
    ),
    "left join": (
        "SELECT o.id, c.name FROM orders o LEFT JOIN cust c ON o.cust = c.id",
        [(1, "ann"), (2, "ann"), (3, None), (4, None)],
    ),
    "right join using": (
        "SELECT id, amount FROM orders RIGHT JOIN cust USING (id)",
        [(10, None), (30, None)],
    ),
    "join without on": ("SELECT o.id FROM orders o JOIN cust c WHERE o.id = 1", [(1,), (1,)]),
    "union of two scales": (
        "SELECT id FROM orders WHERE id = 1 UNION ALL SELECT amount FROM orders WHERE id = 1",
        [(D("1.00"),), (D("1.50"),)],
    ),
    "intersect before union": (
        "SELECT id FROM orders WHERE id = 1 UNION ALL SELECT id FROM cust"
        " INTERSECT SELECT cust FROM orders",
        [(1,), (10,)],
    ),
    "group by an alias": (
        "SELECT IFF(flag, 'a', 'b') AS g, COUNT(*) AS n, SUM(id) AS t FROM orders GROUP BY g",
        [("a", 2, 5), ("b", 2, 5)],
    ),
    "group by all": (
        "SELECT cust, COUNT(status) AS n, MIN(amount) AS lo FROM orders GROUP BY ALL",
        [(10, 1, D("-2.50")), (20, 1, None), (None, 1, D("0.05"))],
    ),
    "no rows": (
        "SELECT COUNT(*) AS n, SUM(id) AS s FROM orders WHERE id > 9",
        [(0, None)],
    ),
    "a cast rounds half away from zero": (
        "SELECT amount::NUMBER(10, 1) AS a, amount::INT AS b FROM orders WHERE id <> 3",
        [(D("-2.5"), -3), (D("0.1"), 0), (D("1.5"), 2)],
    ),
    # `::` binds tighter than the minus: -(1.5::INT)
    "a minus before ::": ("SELECT -2.5::INT AS a FROM cust WHERE id = 10", [(-3,)]),
    "a number as text": (
        "SELECT id::VARCHAR || '/' || amount::TEXT AS s FROM orders WHERE id < 3",
        [("1/1.50",), ("2/-2.50",)],
    ),
    # A literal has no zeros after its last digit: `1.50` has the type of `1.5`.
    "a literal's zeros as text": (
        "SELECT NVL(cust, 0.0)::VARCHAR AS a, 1.50::VARCHAR AS b, 0.050::VARCHAR AS c,"
        " (-2.0)::VARCHAR AS e, NVL(amount, 0.00)::VARCHAR AS f FROM orders WHERE id IN (3, 4)",
        [("20", "1.5", "0.05", "-2", "0.00"), ("0", "1.5", "0.05", "-2", "0.05")],
    ),
    "a number past 64 bits": (
        "SELECT 99999999999999999999 AS a, -99999999999999999999 AS b FROM cust WHERE id = 10",
        [(D(99999999999999999999), D(-99999999999999999999))],
    ),
    "case with an operand": (
        "SELECT id, CASE status WHEN 'x' THEN 1 WHEN NULL THEN 2 ELSE 0 END AS c FROM orders",
        [(1, 1), (2, 0), (3, 0), (4, 1)],
    ),
    "an alias of a CTE is not one of the query around it": (
        "WITH a AS (SELECT id AS cust FROM cust WHERE cust = 10)"
        " SELECT o.id FROM orders o JOIN a ON o.cust = a.cust",
        [(1,), (2,)],
    ),
    "in a subquery": (
        "SELECT id, cust IN (SELECT id FROM cust) AS a FROM orders",
        [(1, True), (2, True), (3, False), (4, None)],
    ),
    "a text beside a date": (
        "SELECT id FROM orders WHERE d BETWEEN '2024-01-01' AND '2024-01-31'",
        [(1,), (4,)],
    ),
    "a later item reads an alias": (
        "SELECT id AS k, k AS j FROM orders WHERE k = 1",
        [(1, 1)],
    ),
    # A name that is an alias and a column is the column, but for ORDER BY.
    "where reads the column": ("SELECT cust AS id FROM orders WHERE id = 1", [(10,)]),
    "a later item reads the column": (
        "SELECT amount AS id, id AS j FROM orders WHERE id = 1",
        [(D("1.50"), 1)],
    ),
    "group by reads the column": (
        "SELECT NULLIF(status, 'y') AS status, COUNT(*) AS n FROM orders GROUP BY status",
        [("x", 2), (None, 1), (None, 1)],
    ),
    "the column of a CTE's star": (
        "WITH s AS (SELECT * FROM orders), r AS (SELECT * EXCLUDE (d) FROM s)"
        " SELECT IFF(status = 'x', 'a', 'b') AS status, id FROM r WHERE status = 'y'",
        [("b", 3)],
    ),
    "not in a subquery": (
        "SELECT id FROM orders WHERE id NOT IN (SELECT id FROM cust)",
        [(1,), (2,), (3,), (4,)],
    ),
    "and, or and the comparisons": (
        "SELECT id FROM orders WHERE (id >= 2 AND id <= 3 AND flag = FALSE) OR amount > 1",
        [(1,), (3,)],
    ),
    "a condition's three values": (
        "SELECT id, flag OR TRUE AS a, flag AND TRUE AS b FROM orders WHERE id IN (1, 2)",
        [(1, True, True), (2, True, None)],
    ),
    "exists": (
        "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM cust c WHERE c.id = o.cust)",
        [(1,), (2,)],
    ),
    "having by an alias": (
        "SELECT status, MAX(id) AS top FROM orders GROUP BY status HAVING top > 3",
        [("x", 4)],
    ),
    "except": ("SELECT cust FROM orders EXCEPT SELECT id FROM cust", [(20,), (None,)]),
    "distinct": ("SELECT DISTINCT cust FROM orders", [(10,), (20,), (None,)]),
    "count distinct": ("SELECT COUNT(DISTINCT cust) AS n FROM orders", [(2,)]),
    "in with a NULL": ("SELECT id FROM orders WHERE NOT id IN (1, NULL)", []),
    "star": (
        "WITH s AS (SELECT * EXCLUDE (d, flag, amount) RENAME (cust AS c) FROM orders)"
        " SELECT * FROM s WHERE c = 20",
        [(3, 20, "y")],
    ),
}


@pytest.mark.parametrize("name", READ)
def test_a_query_gives_snowflakes_rows(name: str) -> None:
    query, want = READ[name]
    assert rows(query) == sorted(want, key=repr)


REFUSED: dict[str, tuple[str, str]] = {
    "a nested CTE of an outer one's name": (
        "WITH a AS (SELECT id FROM orders), b AS (WITH a AS (SELECT id FROM cust)"
        " SELECT id FROM a) SELECT id FROM b",
        "reads the outer one",
    ),
    "the same in a subquery": (
        "WITH a AS (SELECT id FROM orders)"
        " SELECT id FROM (WITH A AS (SELECT id FROM cust) SELECT id FROM a)",
        "reads the outer one",
    ),
    "a CTE that reads its own name": (
        "WITH cust AS (SELECT id FROM cust) SELECT id FROM cust",
        "the CTE itself or a table",
    ),
    "COALESCE of a division": ("SELECT COALESCE(x, 1 / x) AS v FROM raw", "may raise there"),
    "NVL of a cast": ("SELECT NVL(id, amount::INT) AS v FROM orders", "may raise there"),
    "COALESCE of a number that may not fit": (
        "SELECT COALESCE(amount, id) AS v FROM orders",
        "also where an earlier argument has a value",
    ),
    "COALESCE of one argument": ("SELECT COALESCE(id) AS v FROM orders", "one argument"),
    "an alias of the name of a USING key": (
        "SELECT id::VARCHAR AS id FROM orders JOIN cust USING (id) WHERE id = 1",
        "input column too",
    ),
    "an alias of the name of two inputs' column": (
        "SELECT o.amount AS id FROM orders o JOIN cust c ON o.cust = c.id WHERE id = 1",
        "input column too",
    ),
    "a group by the column an alias hides": (
        "SELECT IFF(flag, 'a', 'b') AS status, COUNT(*) AS n FROM orders GROUP BY status",
        "must be in GROUP BY",
    ),
    "in an ORDER BY's expression": (
        "SELECT amount AS id FROM orders ORDER BY -id",
        "input column too",
    ),
    "a subquery's alias of an outer column's name": (
        "SELECT id FROM orders o WHERE EXISTS (SELECT c.id AS cust FROM cust c WHERE cust = 10)",
        "a name of the query around it",
    ),
    "a subquery's alias of an outer alias's name": (
        "SELECT id AS n FROM orders WHERE EXISTS (SELECT name AS n FROM cust WHERE n = 'ann')",
        "a name of the query around it",
    ),
    "a quoted lower-case name": ('SELECT "id" FROM orders', "differ only in case"),
    "a sort by a double": ("SELECT id FROM raw ORDER BY x, id", "orders float64 values"),
    "a sort by a double in a comparison": (
        "SELECT x < (SELECT r.x FROM raw AS r ORDER BY r.x LIMIT 1) AS a FROM raw",
        "orders float64 values",
    ),
    "a window ordered by a double": (
        "SELECT ROW_NUMBER() OVER (ORDER BY x, id) AS r FROM raw",
        "a window ordered by",
    ),
    "a window partitioned by a double": (
        "SELECT ROW_NUMBER() OVER (PARTITION BY id, x ORDER BY id) AS r FROM raw",
        "a window partitioned by",
    ),
    "QUALIFY without a window": ("SELECT id FROM orders QUALIFY id = 1", "window function"),
    "ROW_NUMBER without an ORDER BY": (
        "SELECT ROW_NUMBER() OVER (PARTITION BY id) AS r FROM orders",
        "no ORDER BY",
    ),
    "another window function": ("SELECT RANK() OVER (ORDER BY id) AS r FROM orders", "RANK"),
    "a zoned column": ("SELECT tz FROM raw", "timestamp"),
    "a zoned column in a star": ("SELECT * FROM raw", "timestamp"),
    "a text to a number": ("SELECT status::INT AS i FROM orders", "cast of a string"),
    "a text beside a number": ("SELECT id FROM orders WHERE id = status", "not supported"),
    "a text with a length": ("SELECT status::VARCHAR(1) AS s FROM orders", "longer than the type"),
    "another date format": ("SELECT id FROM orders WHERE d > '01/02/2024'", "YYYY-MM-DD"),
    "a text beside a timestamp": ("SELECT id FROM raw WHERE ntz > '2024-01-01'", "timestamp"),
    "a cast that drops digits of a second": (
        "SELECT ntz::TIMESTAMP_NTZ(3) AS t FROM raw",
        "not read",
    ),
    "a comparison past 38 digits": ("SELECT id FROM orders WHERE id = amount", "38 digits"),
    "the same in CASE": (
        "SELECT CASE id WHEN amount THEN 1 END AS v FROM orders",
        "38 digits",
    ),
    "the same in the operand of a CASE": (
        "SELECT CASE CASE id WHEN amount THEN 1 END WHEN 1 THEN 1 END AS v FROM orders",
        "38 digits",
    ),
    "the same in IN": (
        "SELECT id FROM orders WHERE id IN (SELECT amount FROM orders)",
        "38 digits",
    ),
    "the same in NOT IN": (
        "SELECT id FROM orders WHERE id NOT IN (SELECT amount FROM orders)",
        "38 digits",
    ),
    "the same in a correlated IN": (
        "SELECT id FROM orders o"
        " WHERE id IN (SELECT i.amount::NUMBER(38, 2) FROM orders i WHERE i.id = o.id)",
        "38 digits",
    ),
    "a number of more than 38 digits": (f"SELECT 0.{'0' * 38}1 AS a FROM orders", "38 digits"),
    "CASE of a date and another text": (
        "SELECT CASE d WHEN '01/02/2024' THEN 1 END AS v FROM orders",
        "YYYY-MM-DD",
    ),
    "a number as a condition": ("SELECT id FROM orders WHERE id", "not a condition"),
    "a double to a number": ("SELECT x::NUMBER(10, 2) AS n FROM raw", "not read"),
    "the order of text": ("SELECT MAX(status) AS m FROM orders", "orders string"),
    "the order of text in a window": (
        "SELECT ROW_NUMBER() OVER (PARTITION BY cust ORDER BY status DESC) AS r FROM orders",
        "orders string",
    ),
    "the order of booleans in a window": (
        "SELECT id FROM orders QUALIFY ROW_NUMBER() OVER (ORDER BY id, flag) = 1",
        "orders boolean",
    ),
    "a sum of a scaled number": ("SELECT SUM(amount) AS s FROM orders", "not read"),
    "COUNT of two columns": ("SELECT COUNT(id, cust) AS n FROM orders", "several arguments.*IFF"),
    "FOR UPDATE": ("SELECT id FROM orders FOR UPDATE", "FOR UPDATE"),
    "FILTER": ("SELECT COUNT(*) FILTER (WHERE flag) AS n FROM orders", "not read"),
    "a semi join": ("SELECT o.id FROM orders o SEMI JOIN cust c ON o.id = c.id", "SEMI JOIN"),
    "EXCEPT ALL": ("SELECT cust FROM orders EXCEPT ALL SELECT id FROM cust", "no EXCEPT ALL"),
    "MINUS ALL": ("SELECT cust FROM orders MINUS ALL SELECT id FROM cust", "no EXCEPT ALL"),
    "INTERSECT ALL": (
        "SELECT cust FROM orders INTERSECT ALL SELECT id FROM cust",
        "no INTERSECT ALL",
    ),
    "UNION BY NAME": (
        "SELECT id FROM orders UNION ALL BY NAME SELECT id FROM cust",
        "BY NAME",
    ),
    "an exponent": ("SELECT 1e3 AS a FROM orders", "exponent"),
    "a backslash": (r"SELECT 'a\n' AS a FROM orders", "backslash"),
    "a unary plus": ("SELECT +id AS a FROM orders", "unary"),
    "a chain of comparisons": ("SELECT id = cust < 3 AS a FROM orders", "chains"),
    "IS TRUE": ("SELECT flag IS TRUE AS a FROM orders", "IS TRUE|not read"),
    "GREATEST": ("SELECT GREATEST(id, 2) AS a FROM orders", "GREATEST"),
}


@pytest.mark.parametrize("name", REFUSED)
def test_what_snowflake_reads_otherwise_is_refused(name: str) -> None:
    query, match = REFUSED[name]
    with pytest.raises(Unsupported, match=match):
        lift_snowflake(query, SCHEMAS, "portable")


@pytest.mark.parametrize(
    "item",
    [
        "id / 2",
        "amount / 100",
        "DIV0(amount, id)",
        "AVG(id)",
        "AVG(amount)",
        "amount * 2",
        "id + 1",
    ],
)
def test_no_arithmetic_reaches_the_shared_lift(item: str) -> None:
    """The shared lift divides as doubles, and Snowflake as decimals: `/` and `AVG` are
    refused by name (F577)."""
    assert not {"Div", "Avg", "IntDiv", "Add", "Sub", "Mul", "Mod"} & (RULES.keys() | SYNTAX)
    with pytest.raises(Unsupported, match="is not read in Snowflake SQL yet"):
        lift_snowflake(f"SELECT {item} AS v FROM orders", SCHEMAS, "portable")


def test_every_rule_has_a_query() -> None:
    """Each construct the front-end reads is in a query above whose rows are compared."""
    used: set[str] = set()
    for query, _ in READ.values():
        used |= {type(n).__name__ for n in sqlglot.parse_one(query, read="snowflake").walk()}
    assert set(RULES) - used == set()


def test_two_columns_that_differ_in_case_are_refused() -> None:
    schemas = {"t": ibis.schema({"id": "int64", "ID": "int64"})}
    with pytest.raises(Unsupported, match="differ only in case"):
        lift_snowflake("SELECT id FROM t", schemas, "portable")


def test_a_plan_keeps_the_names_of_its_tables() -> None:
    schemas = {"Sales.Orders": ibis.schema({"id": "int64"})}
    lifted = lift_snowflake("SELECT id FROM sales.orders", schemas, "portable")
    assert "'names': ['Sales.Orders']" in str(lifted.plan)


def test_two_tables_that_differ_in_case_are_refused() -> None:
    schema = ibis.schema({"id": "int64"})
    with pytest.raises(Unsupported, match="differ only in case"):
        lift_snowflake("SELECT id FROM t", {"t": schema, "T": schema}, "portable")


def test_a_timestamp_keeps_its_digits() -> None:
    lifted = lift_snowflake("SELECT ntz::TIMESTAMP AS a, ntz::DATE AS b FROM raw", SCHEMAS)
    assert [str(t) for t in lifted.schema.values()] == ["timestamp(9)", "date"]


@pytest.mark.parametrize(
    ("name", "want"),
    [
        ("NUMBER", "decimal(38, 0)"),
        ("NUMBER(12, 2)", "decimal(12, 2)"),
        ("NUMBER(10)", "decimal(10, 0)"),
        ("INT", "decimal(38, 0)"),
        ("BIGINT", "decimal(38, 0)"),
        ("TEXT", "string"),
        ("FLOAT", "float64"),
        ("TIMESTAMP_NTZ", "timestamp(9)"),
    ],
)
def test_a_number_is_the_decimal_it_is(name: str, want: str) -> None:
    got: Any = SnowflakeType.to_ibis(sge.DataType.build(name, dialect="snowflake"))
    assert str(got) == want


@pytest.fixture
def registered(monkeypatch: pytest.MonkeyPatch) -> None:
    """Snowflake's front-end found by its dialect, which `PROFILE` doesn't name yet."""
    monkeypatch.setitem(_plugins._registry().fronts, "snowflake", (PROFILE, FRONT_END))


def test_the_front_end_is_not_registered() -> None:
    """Nothing outside these tests reads Snowflake SQL yet: `sverify.sql`, the command
    line and sverify-dbt all find a front-end through the plugin (#3262)."""
    assert PROFILE.sql is None
    assert "snowflake" not in _plugins.sql_front_ends()


@pytest.mark.usefixtures("registered")
@pytest.mark.parametrize("name", ["NUMBER", "number", "DECIMAL", "NUMERIC", "NUMBER NOT NULL"])
def test_a_column_listed_without_a_scale_is_refused(name: str) -> None:
    """A cast to `NUMBER` has scale 0, but a column listed as one may have any (F577).
    The refusal says what to write."""
    with pytest.raises(Unsupported, match=r"the column c of T is .*`data_type: number\(12,2\)`"):
        sv.verify("SELECT c FROM t", tables={"t": {"c": name}}, dialect="snowflake")


@pytest.mark.usefixtures("registered")
def test_a_double_is_compared_and_grouped() -> None:
    lift_snowflake("SELECT x, COUNT(*) AS n FROM raw WHERE x > x GROUP BY x", SCHEMAS, "portable")


#: A table with columns of types the lift doesn't read: `v` a VARIANT, `n` a NUMBER alone.
WIDE = SCHEMAS | {
    "s1.wide": ibis.schema(
        {"id": "decimal(38, 0)", "v": "json", "n": "decimal", "status": "string", "z": "binary"}
    ),
    "s2.wide": ibis.schema({"id": "decimal(38, 0)", "v": "string", "n": "decimal(12, 2)"}),
    "blob": ibis.schema({"v": "json"}),
}

#: Queries that use no such column.
UNREAD_LEFT = {
    "no table": "SELECT 1 AS a",
    "another table": "SELECT * FROM orders",
    "the table without them": "SELECT id, COUNT(*) AS c FROM s1.wide GROUP BY 1",
    "a star in a CTE": (
        "WITH src AS (SELECT * FROM s1.wide), final AS (SELECT id, status FROM src) "
        "SELECT * FROM final"
    ),
    "a star in a FROM": "SELECT w.id FROM (SELECT * FROM s1.wide) AS w WHERE w.status = 'x'",
    "a star without them": "SELECT * EXCLUDE (v, n, z) FROM s1.wide",
    "a star without one beside its namesake": (
        "SELECT * EXCLUDE (id, v, n, z, status) FROM s1.wide a CROSS JOIN cust b"
    ),
    "EXISTS": "SELECT id FROM orders o WHERE EXISTS (SELECT * FROM s1.wide w WHERE w.id = o.id)",
    "the same name of a CTE": (
        "WITH a AS (SELECT id, amount AS n FROM orders) "
        "SELECT a.n FROM a JOIN s1.wide w ON a.id = w.id"
    ),
    "the same name of another schema": "SELECT v, n FROM s2.wide",
    "a CTE of the table's name": "WITH blob AS (SELECT id FROM orders) SELECT * FROM blob",
}

#: Queries that use one, each in its own way, with what the refusal names.
UNREAD_USED = {
    "a name": ("SELECT n FROM s1.wide", "NUMBER without its precision.*number\\(12,2\\)"),
    "a name in a filter": ("SELECT id FROM s1.wide WHERE v IS NULL", "column v of S1.WIDE"),
    "a path": ("SELECT v:a::VARCHAR AS a FROM s1.wide", "column v of S1.WIDE"),
    "a quoted name": ('SELECT w."V" FROM s1.wide w', "column v of S1.WIDE"),
    "a table named in part": ("SELECT v FROM wide", "column v of S1.WIDE"),
    "a name through CTEs": (
        "WITH a AS (SELECT * FROM s1.wide), b AS (SELECT * FROM a) SELECT b.n FROM b",
        "column n of S1.WIDE",
    ),
    "a name in a subquery": (
        "SELECT id FROM s1.wide WHERE id IN (SELECT id FROM orders WHERE status = z)",
        "column z of S1.WIDE",
    ),
    "a star": ("SELECT * FROM s1.wide", "brings it into the result"),
    "a star through CTEs": (
        "WITH a AS (SELECT * FROM s1.wide) SELECT a.* FROM a",
        "brings it into the result",
    ),
    "DISTINCT": (
        "SELECT COUNT(*) AS c FROM (SELECT DISTINCT * FROM s1.wide)",
        "into DISTINCT",
    ),
    "a set operation": (
        "SELECT COUNT(*) AS c FROM (SELECT * FROM s1.wide UNION SELECT * FROM s1.wide)",
        "into a set operation",
    ),
    "a position": (
        "SELECT id FROM (SELECT * FROM s1.wide ORDER BY 2 LIMIT 1)",
        "named by its position",
    ),
    "columns named by position": (
        "WITH a (p, q, r, s, t) AS (SELECT * FROM s1.wide) SELECT p FROM a",
        "WITH names the columns by their positions",
    ),
    "an alias's columns": (
        "SELECT p FROM (SELECT * FROM s1.wide) AS a (p, q, r, s, t)",
        "alias names the columns by their positions",
    ),
    "a natural join": (
        "SELECT a.id FROM s1.wide a NATURAL JOIN s2.wide b",
        "a natural join may compare it",
    ),
    "USING": ("SELECT a.id FROM s1.wide a JOIN s2.wide b USING (id, v)", "column v of S1.WIDE"),
    "COUNT of a star": ("SELECT COUNT(w.*) AS c FROM s1.wide w", "reads it"),
    "a table of no other column": ("SELECT COUNT(*) AS c FROM blob", "has no column that is"),
}


@pytest.mark.usefixtures("registered")
@pytest.mark.parametrize("name", UNREAD_LEFT)
def test_a_column_of_an_unread_type_stops_no_query_that_leaves_it(name: str) -> None:
    lift_snowflake(UNREAD_LEFT[name], WIDE, "portable")


@pytest.mark.usefixtures("registered")
@pytest.mark.parametrize("name", UNREAD_USED)
def test_a_query_that_uses_a_column_of_an_unread_type_is_refused(name: str) -> None:
    query, match = UNREAD_USED[name]
    with pytest.raises(Unsupported, match=match):
        lift_snowflake(query, WIDE, "portable")


@pytest.mark.usefixtures("registered")
def test_exclude_takes_a_read_column_out_beside_an_unread_one_of_its_name() -> None:
    schemas = {"a": ibis.schema({"i": "int64", "v": "json"}), "b": ibis.schema({"v": "int64"})}
    query = "SELECT * EXCLUDE (v) FROM a CROSS JOIN b"
    assert lift_snowflake(query, schemas, "portable").schema.names == ("i",)


@pytest.mark.parametrize(
    "type_",
    ["VARIANT", "OBJECT", "ARRAY", "GEOGRAPHY", "GEOMETRY", "VECTOR(FLOAT, 3)", "BINARY", "TIME"]
    + ["TIMESTAMP_LTZ", "TIMESTAMP_TZ", "UUID", "DECFLOAT", "FILE", "MAP(VARCHAR, NUMBER)"],
)
@pytest.mark.usefixtures("registered")
def test_a_table_may_have_a_column_of_any_type(type_: str) -> None:
    schemas = {"t": ibis.schema({"id": "int64", "c": SnowflakeColumn.from_string(type_)})}
    lift_snowflake("SELECT id FROM t", schemas, "portable")
    with pytest.raises(Unsupported, match="column c of T has a type"):
        lift_snowflake("SELECT c FROM t", schemas, "portable")


@pytest.mark.usefixtures("registered")
def test_a_column_listed_with_its_scale_is_read() -> None:
    columns = {"a": "NUMBER(12,2)", "b": "number(12)", "c": "INT", "d": "TIMESTAMP_NTZ"}
    types = dialect_tables("snowflake", {"t": columns})["t"].schema().values()
    want = ["decimal(12, 2)", "decimal(12, 0)", "decimal(38, 0)", "timestamp(9)"]
    assert [str(t) for t in types] == want


@pytest.mark.usefixtures("registered")
def test_verify_reads_snowflake_sql() -> None:
    con = sv.connect()
    con.create("orders", SCHEMAS["orders"], [])
    query = (
        "SELECT cust, id FROM orders QUALIFY ROW_NUMBER() OVER (PARTITION BY cust ORDER BY id) = 1"
    )
    body = sv.sql(query, dialect="snowflake", tables={"orders": con.table("orders")})
    r = sv.verify(body, ensures=[sv.unique("cust")])
    assert r.verdict == "proved", r.details()
    assert ASSUMES in r.details()
