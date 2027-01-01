"""Snowflake's SQL through sverify's lift (`sverify_snowflake.sql`, #3262): what each
construct gives, computed by Lean's evaluator over small tables, and what is refused.
No test needs an account."""

from __future__ import annotations

import datetime
import hashlib
import json
from decimal import Decimal
from typing import Any

import ibis
import ibis.expr.datatypes as dt
import pyarrow as pa
import pytest
import sqlglot
import sqlglot.expressions as sge

import sverify as sv
from _sql_lift import NAME_QUERIES, ODD_NAMES, assert_names_are_only_names
from sverify import _plugins, openlineage
from sverify._lean_eval import LeanRaised, lean_values, with_tables
from sverify._unsupported import ConditionError, UnsupportedError
from sverify.conditions import PreconditionError
from sverify.engine import run_plan
from sverify.engines import dialect_tables
from sverify.engines.plan import settings_of
from sverify.io import StaticSource
from sverify.plan_json import Unsupported
from sverify.sql_lift import RULES as SHARED
from sverify_snowflake import ASSUMES, CARRIED, COUNTED, FRONT_END, PROFILE, SnowflakeType
from sverify_snowflake.sql import RULES, SYNTAX, TRANSLATIONS, lift_snowflake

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


def _day(*ymd: int) -> int:
    """A date as Lean's evaluator gives it: the days since 1970."""
    return (datetime.date(*ymd) - datetime.date(1970, 1, 1)).days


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
    "qualify by a column named with its table": (
        "SELECT o.id FROM orders o"
        " QUALIFY ROW_NUMBER() OVER (PARTITION BY o.cust ORDER BY o.id DESC) = 1 AND o.id > 2",
        [(3,), (4,)],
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
    "arithmetic of two scales": (
        "SELECT id + amount AS a, id - 0.25 AS b, amount * 0.19 AS c, -(amount * (1 - 0.1)) AS d"
        " FROM orders WHERE id < 3",
        [
            (D("-0.50"), D("1.75"), D("-0.4750"), D("2.250")),
            (D("2.50"), D("0.75"), D("0.2850"), D("-1.350")),
        ],
    ),
    # A type or a column named like a keyword ends an operand, as a name does.
    "a plus after a type or a keyword": (
        'WITH k AS (SELECT id AS date, id AS index, id AS "rows" FROM orders WHERE id = 2)'
        " SELECT date + 1 AS a, k.date + 1 AS b, index + 1 AS c, date::INT + 1 AS d,"
        " date::NUMBER + index::BIGINT + 1 AS e,"
        " ZEROIFNULL(date::INT + 1) AS f FROM k",
        [(3, 3, 3, 3, 5, 3)],
    ),
    "a sum of a product": (
        "SELECT cust, SUM(amount * (id + 1)) AS s, SUM(amount) + COUNT(*) AS t FROM orders"
        " GROUP BY cust",
        [(D(10), D("-4.50"), D("1.00")), (D(20), None, None), (None, D("0.25"), D("1.05"))],
    ),
    "a row number in arithmetic": (
        "SELECT id * 100 + ROW_NUMBER() OVER (ORDER BY id DESC) AS k FROM orders WHERE id > 2",
        [(D(302),), (D(401),)],
    ),
    # 38 digits and more after the point than Spark keeps
    "a product at 38 digits": (
        "SELECT id::NUMBER(38, 8) * cust AS p FROM orders WHERE id = 1",
        [(D("10.00000000"),)],
    ),
    "a NULL as a timestamp": (
        "SELECT NULL::TIMESTAMP AS a, CAST(NULL AS TIMESTAMP_NTZ(3)) AS b FROM cust WHERE id = 10",
        [(None, None)],
    ),
    "a cast rounds half away from zero": (
        "SELECT amount::NUMBER(10, 1) AS a, amount::INT AS b FROM orders WHERE id <> 3",
        [(D("-2.5"), -3), (D("0.1"), 0), (D("1.5"), 2)],
    ),
    "round of a number": (
        "SELECT ROUND(amount, 1) AS a, ROUND(amount) AS b, ROUND(amount, 2) AS c, ROUND(id) AS d,"
        " ROUND(-0.5) AS e FROM orders WHERE id <> 3",
        [
            (D("-2.5"), -3, D("-2.50"), 2, -1),
            (D("0.1"), 0, D("0.05"), 4, -1),
            (D("1.5"), 2, D("1.50"), 1, -1),
        ],
    ),
    "round past the column's digits": (
        "SELECT ROUND(amount::NUMBER(3, 2) + 7.45, 0) AS a, ROUND(9.99, 1) AS b FROM orders"
        " WHERE id = 1",
        [(D(9), D("10.0"))],
    ),
    "year": (
        "SELECT id, YEAR(d) AS y, YEAR(d) * 100 + 1 AS k, YEAR(DATE '0001-01-01') AS one"
        " FROM orders WHERE YEAR(d) = 2024 OR d IS NULL",
        [
            (1, 2024, 202401, 1),
            (2, None, None, 1),
            (3, 2024, 202401, 1),
            (4, 2024, 202401, 1),
        ],
    ),
    "a quotient has 6 more places": (
        "SELECT id, amount / 7 AS a, id / 7 AS b, amount / 0.35 AS c, amount / amount AS e"
        " FROM orders WHERE id < 4",
        [
            (1, Decimal("0.21428571"), Decimal("0.142857"), Decimal("4.28571429"), Decimal(1)),
            (2, Decimal("-0.35714286"), Decimal("0.285714"), Decimal("-7.14285714"), Decimal(1)),
            (3, None, Decimal("0.428571"), None, None),
        ],
    ),
    "a quotient is rounded half away from zero": (
        "SELECT 3 / 2000000 * 1000000 AS a, -3 / 2000000 * 1000000 AS b, ROUND(7 / 8, 2) AS c",
        [(Decimal(2), Decimal(-2), Decimal("0.88"))],
    ),
    "a divisor that isn't zero": (
        "SELECT id, amount / NULLIF(id - 1, 0) AS a, DIV0(amount, id - 1) AS b,"
        " CASE WHEN id = 1 OR id - 1 = 0 THEN 9 ELSE amount / (id - 1) END AS c"
        " FROM orders WHERE id <> 3",
        [
            (1, None, Decimal(0), Decimal(9)),
            (2, Decimal("-2.5"), Decimal("-2.5"), Decimal("-2.5")),
            (4, Decimal("0.01666667"), Decimal("0.01666667"), Decimal("0.01666667")),
        ],
    ),
    "avg": (
        "SELECT cust, AVG(amount) AS a, AVG(id) AS b,"
        " AVG(DISTINCT CASE WHEN flag THEN 4 ELSE 5 END) AS c"
        " FROM orders WHERE id < 4 GROUP BY cust",
        [(D(10), D("-0.5"), D("1.5"), D("4.5")), (D(20), None, D(3), D(5))],
    ),
    "avg of nothing": ("SELECT AVG(amount) AS a FROM orders WHERE id > 9", [(None,)]),
    "greatest and least are NULL with a NULL": (
        "SELECT id, GREATEST(id, 2) AS a, LEAST(amount, id, 1) AS b,"
        " GREATEST(d, DATE '2024-02-01') = d AS c FROM orders",
        [
            (1, 2, D(1), False),
            (2, 2, D("-2.5"), None),
            (3, 3, None, True),
            (4, 4, D("0.05"), False),
        ],
    ),
    "greatest and least of whole numbers": (
        "SELECT id, GREATEST(MONTH(d), DAY(d)) AS a, LEAST(MONTH(d), 7) AS b, LEAST(3, 2) AS c,"
        " GREATEST(ROW_NUMBER() OVER (ORDER BY id), 3) AS e, LEAST(YEAR(d), NULL) AS f"
        " FROM orders WHERE id < 4",
        [(1, 1, 1, 2, 3, None), (2, None, None, 2, 3, None), (3, 29, 2, 2, 3, None)],
    ),
    "date_trunc of a date is a date": (
        "SELECT id, DATE_TRUNC('MONTH', d) AS a, DATE_TRUNC(month, d::DATE) = d AS b FROM orders",
        [(1, 19723, True), (2, None, None), (3, 19754, False), (4, 19723, True)],
    ),
    "date_trunc of a timestamp": (
        "SELECT DATE_TRUNC('YEAR', t)::DATE AS a, DATE_TRUNC('QUARTER', t)::DATE AS b,"
        " DATE_TRUNC('day', t) = t AS c, MINUTE(t) + SECOND(t) AS e"
        " FROM (SELECT d::TIMESTAMP_NTZ(6) AS t FROM orders WHERE id = 3)",
        [(19723, 19723, True, 0)],
    ),
    "date parts": (
        "SELECT id, MONTH(d) AS a, DAY(d) AS b, DAYOFYEAR(d) AS c, DAYOFWEEKISO(d) AS e,"
        " QUARTER(d::TIMESTAMP_NTZ(6)) AS f, HOUR(d::TIMESTAMP_NTZ(6)) AS g FROM orders",
        [
            (1, 1, 1, 1, 1, 1, 0),
            (2, None, None, None, None, None, None),
            (3, 2, 29, 60, 4, 1, 0),
            (4, 1, 1, 1, 1, 1, 0),
        ],
    ),
    # Under WEEK_START = 0: Sunday is day 0, a week starts on Monday, and WEEK is the ISO week.
    "parts of a week": (
        "SELECT id, DAYOFWEEK(d) AS a, WEEK(d) AS b, WEEKISO(d) AS c,"
        " DATEDIFF(DAY, DATE_TRUNC('WEEK', d), d) AS e FROM orders",
        [(1, 1, 1, 1, 0), (2, None, None, None, None), (3, 4, 9, 9, 3), (4, 1, 1, 1, 0)],
    ),
    "a Sunday at the turn of a year": (
        "SELECT DAYOFWEEK(DATE '2023-01-01') AS a, WEEK(DATE '2023-01-01') AS b,"
        " DATE_TRUNC('WEEK', DATE '2023-01-01') = DATE '2022-12-26' AS c",
        [(0, 52, True)],
    ),
    "datediff in days": (
        "SELECT id, DATEDIFF(DAY, d, DATE '2024-03-05') AS a, DATEDIFF('day', DATE '2024-03-05', d)"
        " AS b FROM orders WHERE id > 1",
        [(2, None, None), (3, 5, -5), (4, 64, -64)],
    ),
    "rank and dense_rank": (
        "SELECT id, RANK() OVER (ORDER BY cust) AS a, DENSE_RANK() OVER (ORDER BY cust) AS b,"
        " RANK() OVER (PARTITION BY cust ORDER BY id DESC) AS c FROM orders",
        [(1, 1, 1, 2), (2, 1, 1, 1), (3, 3, 2, 1), (4, 4, 3, 1)],
    ),
    "an aggregate over a partition": (
        "SELECT id, COUNT(*) OVER () AS a, COUNT(amount) OVER (PARTITION BY cust) AS b,"
        " SUM(amount) OVER (PARTITION BY cust) AS c, MAX(amount) OVER (PARTITION BY cust) AS d"
        " FROM orders",
        [
            (1, 4, 2, Decimal("-1.00"), Decimal("1.50")),
            (2, 4, 2, Decimal("-1.00"), Decimal("1.50")),
            (3, 4, 0, None, None),
            (4, 4, 1, Decimal("0.05"), Decimal("0.05")),
        ],
    ),
    "a running aggregate counts the peers": (
        "SELECT id, SUM(amount) OVER (ORDER BY cust) AS a, COUNT(*) OVER (ORDER BY cust) AS b"
        " FROM orders",
        [
            (1, Decimal("-1.00"), 2),
            (2, Decimal("-1.00"), 2),
            (3, Decimal("-1.00"), 3),
            (4, Decimal("-0.95"), 4),
        ],
    ),
    "a ROWS frame": (
        "SELECT id, SUM(amount) OVER (ORDER BY id ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING) AS a,"
        " MIN(amount) OVER (ORDER BY id ROWS UNBOUNDED PRECEDING) AS b FROM orders",
        [
            (1, Decimal("-1.00"), Decimal("1.50")),
            (2, Decimal("-1.00"), Decimal("-2.50")),
            (3, Decimal("-2.45"), Decimal("-2.50")),
            (4, Decimal("0.05"), Decimal("-2.50")),
        ],
    ),
    "first_value and last_value take the whole partition": (
        "SELECT id, FIRST_VALUE(amount) OVER (PARTITION BY cust ORDER BY id) AS a,"
        " LAST_VALUE(amount) OVER (PARTITION BY cust ORDER BY id) AS b, LAST_VALUE(amount) OVER"
        " (PARTITION BY cust ORDER BY id ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS c"
        " FROM orders WHERE id < 3",
        [
            (1, Decimal("1.50"), Decimal("-2.50"), Decimal("1.50")),
            (2, Decimal("1.50"), Decimal("-2.50"), Decimal("-2.50")),
        ],
    ),
    "qualify over rank": (
        "SELECT id FROM orders QUALIFY RANK() OVER (ORDER BY cust) = 1",
        [(1,), (2,)],
    ),
    "concat is || and NULL with a NULL": (
        "SELECT CONCAT(status, ':', id) AS a, CONCAT_WS('/', id, status, 'z') AS b FROM orders"
        " WHERE id < 3",
        [("x:1", "1/x/z"), (None, None)],
    ),
    "|| of a sum in parentheses": (
        "SELECT 'n' || (id + 1) AS a, CONCAT('n', id + 1) AS b, 'n' || -id AS c"
        " FROM orders WHERE id = 1",
        [("n2", "n2", "n-1")],
    ),
    "SUBSTR from 00": ("SELECT SUBSTR('wxyz', 00, 2) AS a", [("wx",)]),
    "|| of a number and a boolean": (
        "SELECT 'n' || amount || flag AS a, 'k' || 2.70 || FALSE AS b, 'c' || 0.0000004 AS c"
        " FROM orders WHERE id = 1",
        [("n1.50true", "k2.7false", "c0.0000004")],
    ),
    "digests": (
        "SELECT MD5('order 7') AS a, MD5('größe') AS b, SHA2('order 7') AS c, MD5(status) AS d"
        " FROM orders WHERE id = 2",
        [
            (
                hashlib.md5(b"order 7").hexdigest(),
                hashlib.md5("größe".encode()).hexdigest(),
                hashlib.sha256(b"order 7").hexdigest(),
                None,
            )
        ],
    ),
    "a surrogate key": (
        "SELECT MD5(CAST(COALESCE(CAST(id AS TEXT), '_null_') || '-' ||"
        " COALESCE(CAST(status AS TEXT), '_null_') AS TEXT)) AS k FROM orders WHERE id = 2",
        [(hashlib.md5(b"2-_null_").hexdigest(),)],
    ),
    "substr": (
        "SELECT SUBSTR('größe', 3, 2) AS a, SUBSTR('order', 0, 3) AS b, SUBSTR('order', 4) AS c,"
        " SUBSTR('order', 7) AS d, SUBSTRING('order', 3, 0) AS e, SUBSTR(status, 1) AS f"
        " FROM orders WHERE id = 2",
        [("öß", "ord", "er", "", "", None)],
    ),
    "length": (
        "SELECT id, LENGTH('größe') + LEN('') AS a, LENGTH(status) + 1 AS c FROM orders"
        " WHERE id < 3",
        [(1, 5, 2), (2, 5, None)],
    ),
    "like": (
        "SELECT id FROM orders WHERE status NOT LIKE 'x%' OR (status LIKE '_' AND id = 1)"
        " OR ('Order' LIKE 'o%' AND id = 2) OR ('order' LIKE 'o_d%' AND id = 4)",
        [(1,), (3,), (4,)],
    ),
    "contains, startswith and endswith": (
        "SELECT id FROM orders WHERE (CONTAINS(status, 'x') AND id = 1)"
        " OR (CONTAINS('order', '') AND id = 2) OR (STARTSWITH('Order', 'o') AND id = 3)"
        " OR (ENDSWITH('order', 'der') AND id = 4)",
        [(1,), (2,), (4,)],
    ),
    # `::` binds tighter than the minus: -(1.5::INT)
    "a minus before ::": ("SELECT -2.5::INT AS a FROM cust WHERE id = 10", [(-3,)]),
    "a number as text": (
        "SELECT id::VARCHAR || '/' || amount::TEXT AS s FROM orders WHERE id < 3",
        [("1/1.50",), ("2/-2.50",)],
    ),
    # Spaces only, or any of the characters given; a tab stays.
    "trims": (
        "SELECT '<' || TRIM('  a b ') || '>' AS a, LTRIM('xyaxy', 'xy') AS b,"
        " RTRIM('aé é', ' é') AS c, TRIM('\ta ') AS d, TRIM('xx', 'x') AS e, TRIM('a', '') AS f"
        " FROM cust WHERE id = 10",
        [("<a b>", "axy", "a", "\ta", "", "a")],
    ),
    "a trim of NULL, and as a later argument": (
        "SELECT TRIM(status, 'x') AS a, COALESCE(status, TRIM(' z ')) AS b FROM orders"
        " WHERE id < 4",
        [("", "x"), ("y", "y"), (None, "z")],
    ),
    "upper and lower case": (
        "SELECT UPPER(status) AS a, LOWER('ABc1 ') AS b, UPPER('') AS c, UPPER(NULL) AS d,"
        " COALESCE(status, UPPER('z')) AS e FROM orders WHERE id < 4",
        [
            ("X", "abc1 ", "", None, "x"),
            ("Y", "abc1 ", "", None, "y"),
            (None, "abc1 ", "", None, "Z"),
        ],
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
    "a date part by its name": (
        "SELECT id, DATE_PART('month', d) AS m, EXTRACT(year FROM d) AS y, DATE_PART(dow, d) AS w"
        " FROM orders WHERE id > 1",
        [(2, None, None, None), (3, 2, 2024, 4), (4, DAY.month, DAY.year, DAY.isoweekday() % 7)],
    ),
    "to_date": (
        "SELECT id FROM orders WHERE TO_DATE(d) = '2024-02-29' OR DATE(d) IS NULL",
        [(2,), (3,)],
    ),
    "coalesce with a constant date": (
        "SELECT id, COALESCE(d, TO_DATE('2099-12-31')) AS u, NVL(d, '2099-12-31'::DATE) AS v"
        " FROM orders WHERE id IN (2, 3)",
        [(2, _day(2099, 12, 31), _day(2099, 12, 31)), (3, _day(2024, 2, 29), _day(2024, 2, 29))],
    ),
    "a constant of a type with a length": (
        "SELECT NULL::VARCHAR(3) AS a, 'ab'::VARCHAR(2) AS b, COALESCE(status, 'é'::CHAR) AS c"
        " FROM orders WHERE id < 3",
        [(None, "ab", "x"), (None, "ab", "é")],
    ),
    "abs": (
        "SELECT ABS(amount) AS a, ABS(-id) AS b FROM orders WHERE id < 4",
        [(D("1.50"), 1), (D("2.50"), 2), (None, 3)],
    ),
    "a comparison that NULL equals": (
        "SELECT id, EQUAL_NULL(status, NULL) AS a, amount IS DISTINCT FROM 1.5 AS b,"
        " NOT flag IS NOT DISTINCT FROM (cust IS NULL) AS c FROM orders",
        [
            (1, False, False, True),
            (2, True, True, True),
            (3, False, True, False),
            (4, False, True, False),
        ],
    ),
    "a string with escapes": (
        r"SELECT 'it\'s' AS a, 'C:\\tmp\\' AS b, 'a\tb\n' AS c, '\d\%' AS d, '\x41\102\u00e9' AS e"
        " FROM orders WHERE id = 1",
        [("it's", "C:\\tmp\\", "a\tb\n", "d%", "ABé")],
    ),
    "a comparison with an escape": (
        r"SELECT id FROM orders WHERE status = '\x78' OR id = 2",
        [(1,), (2,), (4,)],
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
    "dateadd of days": (
        "SELECT id, DATEADD(DAY, 1, d) AS a, DATEADD('day', -1, d) AS b FROM orders WHERE id > 1",
        [
            (2, None, None),
            (3, _day(2024, 3, 1), _day(2024, 2, 28)),
            (4, _day(2024, 1, 2), _day(2023, 12, 31)),
        ],
    ),
    "lag and lead": (
        "SELECT id, LAG(status) OVER (ORDER BY id) AS a, LEAD(id, 2) OVER (ORDER BY id) AS b,"
        " LAG(status, 1, '-') OVER (PARTITION BY cust ORDER BY id) AS c FROM orders",
        [(1, None, 3, "-"), (2, "x", 4, "x"), (3, None, None, "-"), (4, "y", None, "-")],
    ),
    "the day before the next row's": (
        "SELECT id, CASE WHEN LEAD(d) OVER (PARTITION BY flag ORDER BY id) IS NOT NULL"
        " THEN DATEADD(DAY, -1, LEAD(d) OVER (PARTITION BY flag ORDER BY id))"
        " ELSE DATE '2099-12-31' END AS until FROM orders WHERE flag",
        [(1, _day(2023, 12, 31)), (4, _day(2099, 12, 31))],
    ),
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
    "a trim by a column": (
        "SELECT TRIM(status, status) AS a FROM orders",
        "the characters to trim are read as a constant only",
    ),
    "a trim with a third argument": (
        "SELECT TRIM(status, 'a', 'b') AS a FROM orders",
        "TRIM takes at most two arguments",
    ),
    "a trim by NULL": (
        "SELECT LTRIM(status, NULL) AS a FROM orders",
        "the characters to trim are read as a constant only",
    ),
    "upper case of a number": ("SELECT UPPER(id) AS a FROM orders", r"(?i)upper"),
    "upper case under a collation": (
        "SELECT UPPER(status COLLATE 'tr') AS a FROM orders",
        "COLLATE",
    ),
    "initcap": ("SELECT INITCAP(status) AS a FROM orders", "INITCAP"),
    # What turns an error into a value: nothing states that `UPPER` never raises.
    "upper case in TRY_CAST": (
        "SELECT TRY_CAST(UPPER(status) AS NUMBER(9, 0)) AS a FROM orders",
        "TRY_CAST",
    ),
    "upper case in TRY_TO_NUMBER": (
        "SELECT TRY_TO_NUMBER(UPPER(status)) AS a FROM orders",
        "TRY_TO_NUMBER",
    ),
    "upper case in TRY_TO_DATE": (
        "SELECT TRY_TO_DATE(LOWER(status)) AS a FROM orders",
        "TRY_TO_DATE",
    ),
    "a trim of a number": ("SELECT TRIM(id) AS a FROM orders", r"(?i)trim"),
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
    "a quoted lower-case name": ('SELECT "id", ID FROM orders', "differ only in case"),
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
    "CONCAT of one value": ("SELECT CONCAT(status) AS e FROM orders", "joins one value"),
    "CONCAT_WS of one value": (
        "SELECT CONCAT_WS('-', status) AS e FROM orders",
        "joins one value",
    ),
    "CONCAT_WS with a column between": (
        "SELECT CONCAT_WS(status, 'a', 'b') AS e FROM orders",
        "a constant only",
    ),
    "|| of a date": (
        "SELECT status || d AS e FROM orders",
        "which is not read in Snowflake SQL yet",
    ),
    "|| of a double": ("SELECT 'a' || x AS e FROM raw", "which is not read in Snowflake SQL yet"),
    "|| beside a sum without parentheses": (
        "SELECT 'a' || id + 1 AS e FROM orders",
        r"in parentheses only; write \(",
    ),
    "a product without parentheses beside ||": (
        "SELECT id * 2 || 'a' AS e FROM orders",
        "in parentheses only",
    ),
    "|| without a text": ("SELECT id || amount AS e FROM orders", "without a text"),
    "MD5 of a number": ("SELECT MD5(id) AS e FROM orders", "md5 of a decimal"),
    "SHA2 of 512 bits": ("SELECT SHA2(status, 512) AS e FROM orders", "other than 256"),
    "SUBSTR from the end": ("SELECT SUBSTR(status, -2) AS e FROM orders", "from the end"),
    "SUBSTR to a column's length": (
        "SELECT SUBSTR(status, 1, id) AS e FROM orders",
        "constant whole numbers",
    ),
    "SUBSTR past 32 bits": (
        "SELECT SUBSTR(status, 2147483648) AS e FROM orders",
        "constant whole numbers",
    ),
    "SUBSTR of a number": ("SELECT SUBSTR(id, 1, 1) AS e FROM orders", "substring of a decimal"),
    "LENGTH of a number": ("SELECT LENGTH(id) AS e FROM orders", "length of a decimal"),
    "LIKE of a column": ("SELECT status LIKE status AS e FROM orders", "not a constant"),
    "LIKE with an escape": (
        "SELECT status LIKE 'a!_' ESCAPE '!' AS e FROM orders",
        "not read in Snowflake SQL yet",
    ),
    "LIKE ANY": (
        "SELECT status LIKE ANY ('a', 'b') AS e FROM orders",
        "not read in Snowflake SQL yet",
    ),
    "ILIKE": ("SELECT status ILIKE 'a' AS e FROM orders", "not read in Snowflake SQL yet"),
    "LEFT": ("SELECT LEFT(status, 1) AS e FROM orders", "not read in Snowflake SQL yet"),
    "ROUND of a double": ("SELECT ROUND(x) AS e FROM raw", "of a NUMBER only"),
    "ROUND to tens": ("SELECT ROUND(id, -1) AS e FROM orders", "tens or hundreds"),
    "ROUND past the scale": ("SELECT ROUND(amount, 3) AS e FROM orders", "leave ROUND out"),
    "ROUND to a column's places": (
        "SELECT ROUND(amount, id) AS e FROM orders",
        "a constant whole number only",
    ),
    "ROUND to a fraction of places": (
        "SELECT ROUND(amount, 1.5) AS e FROM orders",
        "a constant whole number only",
    ),
    "ROUND half to even": (
        "SELECT ROUND(amount, 0, 'HALF_TO_EVEN') AS e FROM orders",
        "a rounding mode",
    ),
    "YEAR of a text": ("SELECT YEAR(status) AS e FROM orders", "date parts of a string"),
    "YEAR of a timestamp with a zone": (
        "SELECT YEAR(tz) AS e FROM raw",
        "not read in Snowflake SQL",
    ),
    "DATE_TRUNC of a timestamp to a week": (
        "SELECT DATE_TRUNC('WEEK', d::TIMESTAMP_NTZ(6)) AS e FROM orders",
        r"write DATE_TRUNC\('WEEK', CAST\(t AS DATE\)\), which gives a DATE",
    ),
    "DATE_TRUNC to an ISO week": (
        "SELECT DATE_TRUNC('WEEK_ISO', d) AS e FROM orders",
        "to one of YEAR",
    ),
    "DATE_TRUNC to a week from a named day": (
        "SELECT DATE_TRUNC(WEEK(MONDAY), d) AS e FROM orders",
        "to one of YEAR",
    ),
    "DATE_TRUNC of a date to a year": (
        "SELECT DATE_TRUNC('YEAR', d) AS e FROM orders",
        r"write DATE_TRUNC\('YEAR', CAST\(d AS TIMESTAMP_NTZ\(6\)\)\)",
    ),
    "DATE_TRUNC of nanoseconds": (
        "SELECT DATE_TRUNC('MONTH', ntz) AS e FROM raw",
        r"has nanoseconds.*store the column as a DATE or a TIMESTAMP_NTZ\(6\)",
    ),
    "YEAR of nanoseconds": ("SELECT YEAR(ntz) AS e FROM raw", "has nanoseconds"),
    "a date of nanoseconds": ("SELECT ntz::DATE AS e FROM raw", "has nanoseconds"),
    "TRUNCATE of a date": ("SELECT TRUNCATE(d, 'MONTH') AS e FROM orders", "write DATE_TRUNC"),
    "TRUNC of a date": ("SELECT TRUNC(d, 'MONTH') AS e FROM orders", "write DATE_TRUNC"),
    "DATEDIFF in months": ("SELECT DATEDIFF(MONTH, d, d) AS e FROM orders", "in days only"),
    "DATEDIFF of a text": (
        "SELECT DATEDIFF(DAY, d, '2024-01-01') AS e FROM orders",
        "cast both to DATE",
    ),
    "a part that isn't read": (
        "SELECT DATE_PART(epoch_second, d) AS e FROM orders",
        "this date part is not read",
    ),
    "an hour of a date by DATE_PART": (
        "SELECT DATE_PART('hour', d) AS e FROM orders",
        "of a timestamp only",
    ),
    "TO_DATE of a text": ("SELECT TO_DATE(status) AS e FROM orders", "in many formats"),
    "TO_DATE with a format": (
        "SELECT TO_DATE(status, 'YYYY') AS e FROM orders",
        "a format and TRY_TO_DATE",
    ),
    "a constant longer than its type": (
        "SELECT 'abc'::VARCHAR(2) AS e FROM orders",
        "longer than the type",
    ),
    "a constant longer than CHAR": ("SELECT 'ab'::CHAR AS e FROM orders", "longer than the type"),
    "COALESCE with a constant that is too long": (
        "SELECT COALESCE(status, 'abc'::VARCHAR(2)) AS e FROM orders",
        "it may raise there",
    ),
    "COALESCE with no date of the calendar": (
        "SELECT COALESCE(d, '2023-02-29'::DATE) AS e FROM orders",
        "it may raise there",
    ),
    "ABS of a FLOAT": (
        "SELECT ABS(x) AS e FROM raw",
        "from float64, which is not read in Snowflake SQL yet",
    ),
    "EQUAL_NULL of FLOATs": (
        "SELECT EQUAL_NULL(x, x) AS e FROM raw",
        "from float64, which is not read in Snowflake SQL yet",
    ),
    "EQUAL_NULL of a text and a number": (
        "SELECT EQUAL_NULL(status, id) AS e FROM orders",
        "is not supported",
    ),
    "HOUR of a date": ("SELECT HOUR(d) AS e FROM orders", "of a timestamp only"),
    "DAYOFWEEK of a timestamp": (
        "SELECT DAYOFWEEK(d::TIMESTAMP_NTZ(6)) AS e FROM orders",
        "of a DATE only",
    ),
    "WEEKOFYEAR": ("SELECT WEEKOFYEAR(d) AS e FROM orders", "write WEEK, or WEEKISO"),
    "WEEK with a mode": ("SELECT WEEK(d, 1) AS e FROM orders", "WEEK"),
    "YEAROFWEEK": ("SELECT YEAROFWEEK(d) AS e FROM orders", "YEAROFWEEK"),
    "DATEADD of months": ("SELECT DATEADD(MONTH, 1, d) AS e FROM orders", "days only"),
    "DATEADD of a timestamp": ("SELECT DATEADD(DAY, 1, ntz) AS e FROM raw", "of a DATE only"),
    "DATEADD of a text": ("SELECT DATEADD(DAY, 1, '2024-01-01') AS e", "of a DATE only"),
    "DATEADD of a column's days": (
        "SELECT DATEADD(DAY, id, d) AS e FROM orders",
        "a constant whole number only",
    ),
    "DATEADD of a fraction": (
        "SELECT DATEADD(DAY, 1.5, d) AS e FROM orders",
        "a constant whole number only",
    ),
    "a COALESCE of DATEADD": (
        "SELECT COALESCE(d, DATEADD(DAY, 1, d)) AS e FROM orders",
        "it may raise there",
    ),
    "LEAD without an ORDER BY": (
        "SELECT LEAD(id) OVER (PARTITION BY cust) AS e FROM orders",
        "no ORDER BY",
    ),
    "LAG that skips NULLs": (
        "SELECT LAG(id) IGNORE NULLS OVER (ORDER BY id) AS e FROM orders",
        "IGNORE NULLS",
    ),
    "QUALIFY without a window": ("SELECT id FROM orders QUALIFY id = 1", "window function"),
    "ROW_NUMBER without an ORDER BY": (
        "SELECT ROW_NUMBER() OVER (PARTITION BY id) AS r FROM orders",
        "no ORDER BY",
    ),
    "another window function": (
        "SELECT NTILE(2) OVER (ORDER BY id) AS e FROM orders",
        "NTILE",
    ),
    "AVG over a window": (
        "SELECT AVG(amount) OVER (PARTITION BY cust) AS e FROM orders",
        "AVG",
    ),
    "RANK without an ORDER BY": (
        "SELECT RANK() OVER (PARTITION BY cust) AS e FROM orders",
        "no ORDER BY",
    ),
    "FIRST_VALUE without an ORDER BY": (
        "SELECT FIRST_VALUE(id) OVER (PARTITION BY cust) AS e FROM orders",
        "no ORDER BY",
    ),
    "FIRST_VALUE without its NULLs": (
        "SELECT FIRST_VALUE(id) IGNORE NULLS OVER (ORDER BY id) AS e FROM orders",
        "IGNORE NULLS",
    ),
    "RANK with a frame": (
        "SELECT RANK() OVER (ORDER BY id"
        " ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS e FROM orders",
        "a frame is not read here",
    ),
    "a frame without an ORDER BY": (
        "SELECT COUNT(*) OVER (PARTITION BY cust"
        " ROWS BETWEEN 1 PRECEDING AND CURRENT ROW) AS e FROM orders",
        "add an ORDER BY",
    ),
    "a RANGE frame": (
        "SELECT SUM(amount) OVER (ORDER BY id"
        " RANGE BETWEEN 1 PRECEDING AND CURRENT ROW) AS e FROM orders",
        "write a ROWS frame",
    ),
    "a running MAX without a frame": (
        "SELECT MAX(amount) OVER (ORDER BY id) AS e FROM orders",
        "write the frame",
    ),
    "DISTINCT over a window": (
        "SELECT COUNT(DISTINCT cust) OVER () AS e FROM orders",
        "DISTINCT in a window",
    ),
    "SUM of 20 digits over a window": (
        "SELECT SUM(id::NUMBER(20, 0)) OVER (PARTITION BY cust) AS e FROM orders",
        "a partial sum",
    ),
    "SUM of 38 digits over a window": (
        "SELECT SUM(id) OVER (PARTITION BY cust) AS e FROM orders",
        "a partial sum",
    ),
    "a zoned column": ("SELECT tz = tz AS e FROM raw", "the column TZ of RAW"),
    "a zoned column in a star": ("SELECT DISTINCT * FROM raw", "the column TZ of RAW"),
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
    "a double to a whole number": ("SELECT x::INT AS n FROM raw", "not read"),
    "the same in a condition": ("SELECT id FROM raw WHERE CAST(x AS BIGINT) = 2", "not read"),
    "a list of a group": ("SELECT cust, ARRAY_AGG(id) AS l FROM orders GROUP BY cust", "ARRAY_AGG"),
    "a list of no rows": ("SELECT ARRAY_AGG(id) AS l FROM orders WHERE FALSE", "ARRAY_AGG"),
    "the order of text": ("SELECT MAX(status) AS m FROM orders", "orders string"),
    "the order of text in a window": (
        "SELECT ROW_NUMBER() OVER (PARTITION BY cust ORDER BY status DESC) AS r FROM orders",
        "orders string",
    ),
    "the order of booleans in a window": (
        "SELECT id FROM orders QUALIFY ROW_NUMBER() OVER (ORDER BY id, flag) = 1",
        "orders boolean",
    ),
    "a product Snowflake rounds": (
        "SELECT amount::NUMBER(20, 8) * amount::NUMBER(20, 8) AS p FROM orders",
        "more than 12 digits after the point",
    ),
    "a double in arithmetic": ("SELECT x + 1 AS v FROM raw", "add of float64"),
    "a date in arithmetic": ("SELECT d + 1 AS v FROM orders", "add of date"),
    "a text in arithmetic": ("SELECT '1' * id AS v FROM orders", "multiply of string"),
    "NULL in arithmetic": ("SELECT id - NULL AS v FROM orders", "subtract of .* and null"),
    "COUNT of two columns": ("SELECT COUNT(id, cust) AS n FROM orders", "several arguments.*IFF"),
    "a CTE that reads a later one's name": (
        "WITH a AS (SELECT * FROM cust), cust AS (SELECT id FROM orders) SELECT * FROM a",
        "a CTE defined after it",
    ),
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
    "a NUL": (r"SELECT 'a\0' AS a FROM orders", "one of its escapes"),
    "an octal code of one digit": (r"SELECT 'a\1' AS a FROM orders", "one of its escapes"),
    "an octal code of two digits": (r"SELECT 'a\12' AS a FROM orders", "one of its escapes"),
    "a hexadecimal code of one digit": (r"SELECT '\x4' AS a FROM orders", "one of its escapes"),
    "a Unicode code of three digits": (r"SELECT '\u00e' AS a FROM orders", "one of its escapes"),
    "a code past ASCII": (r"SELECT '\xe9' AS a FROM orders", "one of its escapes"),
    "half of a surrogate pair": (r"SELECT '\ud83d' AS a FROM orders", "one of its escapes"),
    "LIKE with a backslash": (
        r"SELECT id FROM orders WHERE status LIKE 'x\\y%'",
        "backslash in the pattern",
    ),
    "a unary plus": ("SELECT +id AS a FROM orders", "unary"),
    "a unary plus after a binary one": ("SELECT id + +1 AS a FROM orders", "unary"),
    "a unary plus after a keyword": ("SELECT id FROM orders WHERE id BETWEEN +1 AND 2", "unary"),
    "a unary plus beside a plus after a type": ("SELECT id::INT + (+1) AS a FROM orders", "unary"),
    "a unary plus beside a copied one": (
        "SELECT ZEROIFNULL(id + 1) AS a, + id AS c FROM orders",
        "unary",
    ),
    "a unary plus after TOP": ("SELECT TOP 5 + id AS a FROM orders", "unary"),
    "a date plus a number": ("SELECT CURRENT_DATE + 1 AS a FROM orders", "(?i)(date|arithmetic)"),
    "a chain of comparisons": ("SELECT id = cust < 3 AS a FROM orders", "chains"),
    "IS TRUE": ("SELECT flag IS TRUE AS a FROM orders", "IS TRUE|not read"),
    "GREATEST of a text": ("SELECT GREATEST(status, 'a') AS a FROM orders", "GREATEST"),
    "GREATEST_IGNORE_NULLS": (
        "SELECT GREATEST_IGNORE_NULLS(id, 2) AS a FROM orders",
        "GREATEST_IGNORE_NULLS is not read",
    ),
    "LEAST_IGNORE_NULLS": (
        "SELECT LEAST_IGNORE_NULLS(id, 2) AS a FROM orders",
        "LEAST_IGNORE_NULLS is not read",
    ),
    "AVG of a quotient": (
        "SELECT AVG(amount / 7) AS a FROM orders",
        r"^AVG\(ORDERS.AMOUNT / 7\): a number with more than 6 digits",
    ),
    "a division by zero": ("SELECT amount / 0 AS a FROM orders", "divides by zero"),
    "a fourth division in a divisor": (
        "SELECT 1 / (id + 1 / (id + 1 / (id + 1 / id))) AS a FROM orders",
        "is in the divisor of a division 3 times over",
    ),
    "a division of a double": ("SELECT x / 2 AS a FROM raw", "write a NUMBER on both sides"),
    "a dividend with 7 places": (
        "SELECT amount::NUMBER(20, 7) / 3 AS a FROM orders",
        "more than 6 digits after the point",
    ),
    "DIV0NULL": ("SELECT DIV0NULL(amount, id) AS a FROM orders", r"write DIV0\(a, b\)"),
    "AVG of a double": ("SELECT AVG(x) AS a FROM raw", "float64"),
}


@pytest.mark.parametrize("name", REFUSED)
def test_what_snowflake_reads_otherwise_is_refused(name: str) -> None:
    query, match = REFUSED[name]
    with pytest.raises(Unsupported, match=match):
        lift_snowflake(query, SCHEMAS, "portable")


@pytest.mark.parametrize(
    "text",
    [
        "flag = flag IS NULL",
        "flag <> flag IS NOT NULL",
        "id < cust IS NULL",
        "NOT flag = flag IS NULL",
        "flag = flag IS TRUE",
        "flag = flag IS DISTINCT FROM flag",
        "flag IS DISTINCT FROM flag = flag",
        "id = 1 AND flag = flag IS NULL",
    ],
)
def test_is_beside_a_comparison_needs_parentheses(text: str) -> None:
    """Whether `IS` binds looser than `=`, as in standard SQL, Snowflake doesn't say."""
    for query in (
        f"SELECT id FROM orders WHERE {text}",
        f"SELECT * FROM (SELECT CASE WHEN {text} THEN 1 ELSE 0 END AS x FROM orders)",
    ):
        with pytest.raises(Unsupported, match="IS beside a comparison without parentheses"):
            lift_snowflake(query, SCHEMAS, "portable")


def test_is_beside_a_comparison_is_refused_beside_its_twin_with_parentheses() -> None:
    """`flag = (flag IS NULL)` elsewhere in the query doesn't say what the other one means."""
    for twin in ("flag = (flag IS NULL)", "(flag = flag) IS NULL"):
        with pytest.raises(Unsupported, match="IS beside a comparison without parentheses"):
            lift_snowflake(
                f"SELECT CASE WHEN flag = flag IS NULL THEN 1 ELSE 0 END AS x, {twin} AS y"
                " FROM orders",
                SCHEMAS,
                "portable",
            )


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("(flag = flag) IS NULL", [2]),
        ("flag = (cust IS NULL)", [3, 4]),
        ("(cust IS NULL) = flag", [3, 4]),
        ("cust IS NULL = flag", [3, 4]),
        ("NOT status IS NULL", [1, 3, 4]),
        ("id = 1 OR status IS NULL", [1, 2]),
        ("amount + 1 IS NULL AND id < 9", [3]),
        ("status = 'x' AND NOT cust IS NULL", [1]),
        ("(id BETWEEN 1 AND cust) IS NULL", [4]),
        ("(id NOT BETWEEN 1 AND cust) IS NULL", [4]),
        ("(status LIKE 'x%') IS NULL", [2]),
        ("(NOT status LIKE 'x%') IS NULL", [2]),
        ("status IN ('x', 'y') IS NULL", [2]),
        ("id BETWEEN 1 AND 2 AND status IS NULL", [2]),
    ],
)
def test_is_reads_where_its_operand_is_plain(text: str, want: list[int]) -> None:
    assert rows(f"SELECT id FROM orders WHERE {text}") == [(i,) for i in want]


@pytest.mark.parametrize(
    ("text", "word"),
    [
        ("id BETWEEN 1 AND cust IS NULL", "BETWEEN"),
        ("id NOT BETWEEN 1 AND cust IS NOT NULL", "BETWEEN"),
        ("id = 1 OR NOT id BETWEEN 1 AND cust ISNULL", "BETWEEN"),
        ("status LIKE 'x%' IS NULL", "LIKE"),
        ("status NOT LIKE 'x%' IS NULL", "LIKE"),
        ("id NOT BETWEEN 1 AND cust IS DISTINCT FROM flag", "BETWEEN"),
        ("status NOT LIKE 'x' IS DISTINCT FROM flag", "LIKE"),
        ("flag IS DISTINCT FROM flag IS NULL", "IS DISTINCT FROM"),
        ("flag IS DISTINCT FROM flag IS DISTINCT FROM flag", "IS DISTINCT FROM"),
    ],
)
def test_is_after_between_or_like_needs_parentheses(text: str, word: str) -> None:
    """Snowflake gives no precedence for `IS`: it may take the bound or the pattern alone."""
    with pytest.raises(UnsupportedError, match=f"IS after {word} without parentheses"):
        rows(f"SELECT id FROM orders WHERE {text}")


def test_no_division_reaches_the_shared_lift() -> None:
    """The shared lift divides as doubles, and Snowflake as decimals (F577)."""
    assert TRANSLATIONS[sge.Div] is not SHARED[sge.Div]
    assert not {"Avg", "IntDiv", "Mod"} & (RULES.keys() | SYNTAX)
    with pytest.raises(Unsupported, match="is not read in Snowflake SQL yet"):
        lift_snowflake("SELECT amount % 2 AS v FROM orders", SCHEMAS, "portable")
    plan = str(lift_snowflake("SELECT AVG(id / 3) AS v FROM orders", SCHEMAS, "portable").plan)
    assert "fp64" not in plan


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        ("a + b", (15, 4)),
        ("a - b", (15, 4)),
        ("a * b", (22, 6)),
        ("a + 1", (13, 2)),
        ("a * 2", (13, 2)),
        ("a * 0.19", (15, 4)),
        ("i + 1", (38, 0)),
        ("i * i", (38, 0)),
        ("i * a", (38, 2)),
        ("i + a", (38, 2)),
        ("i * c", (38, 20)),
        ("SUM(a)", (24, 2)),
        ("SUM(a * b)", (34, 6)),
    ],
)
def test_arithmetic_has_snowflakes_type(item: str, expected: tuple[int, int]) -> None:
    types = {"a": "NUMBER(12,2)", "b": "NUMBER(10,4)", "c": "NUMBER(30,20)", "i": "NUMBER(38,0)"}
    schemas = {"t": ibis.schema({k: SnowflakeType.from_string(v) for k, v in types.items()})}
    t = lift_snowflake(f"SELECT {item} AS v FROM t", schemas, "portable").schema["V"]
    assert t == dt.Decimal(*expected)


@pytest.mark.parametrize("item", ["id + 1", "id * 10", "id + 0.5"])
def test_arithmetic_past_38_digits_raises(item: str) -> None:
    """The plan raises; a proof on Snowflake reads its `overflow` option."""
    plan = lift_snowflake(f"SELECT {item} AS v FROM cust", SCHEMAS, "portable").plan
    big = {"cust": [(D("9" * 38), "ann")]}
    with pytest.raises(LeanRaised, match="overflow"):
        lean_values(json.dumps(with_tables(plan, big)))


@pytest.mark.parametrize("divisor", ["NUMBER(9,0)", "NUMBER(9,2)"])
def test_a_quotient_is_null_only_where_an_operand_is(divisor: str) -> None:
    """`a / k` wasn't proved not NULL for a `k >= 1` (#6873). A zero divisor still raises, in
    the model and on an engine, in columns without a NULL too."""
    types = {
        "a": SnowflakeType.from_string("NUMBER(12,2)"),
        "k": SnowflakeType.from_string(divisor),
    }
    tables = {"t": ibis.schema(types)}
    query = "SELECT a / k AS v FROM t"

    def proved(*requires: str) -> bool:
        report = sv.verify(
            query, tables=tables, requires={"t": list(requires)}, ensures=["v is not null"],
            dialect="snowflake", semantics="snowflake", on_inferred="ignore",
        )  # fmt: skip
        return report.verdict == sv.Verdict.PROVED

    given = ["a is not null", "k is not null"]
    assert proved(*given, "k >= 1")
    assert not proved("a is not null", "k >= 1")
    assert not proved("k is not null", "k >= 1")

    plan = json.dumps(lift_snowflake(query, tables, "portable").plan)
    schema = ibis.schema(types).to_pyarrow()
    for ks, want in {
        (2, 4): [D(3), D("1.5")], (2, None): [D(3), None], (): [], (2, 0): None, (None, 0): None,
    }.items():  # fmt: skip
        rows = [(D(6), None if k is None else D(k)) for k in ks]
        columns = (
            [pa.array(c, f.type) for c, f in zip(zip(*rows, strict=True), schema, strict=True)]
            if rows
            else None
        )
        table = pa.table(columns, schema=schema) if columns else schema.empty_table()
        con = sv.connect(engine="duckdb")
        con.put("t", table)
        given_rows = json.dumps(with_tables(json.loads(plan), {"t": rows}))
        if want is None:
            with pytest.raises(LeanRaised, match="ivi"):
                lean_values(given_rows)
            with pytest.raises(Exception, match="(?i)division by zero"):
                run_plan(con, plan, "duckdb")
        else:
            assert [v for (v,) in lean_values(given_rows)] == want
            assert run_plan(con, plan, "duckdb")[0].to_pylist() == want


def test_every_rule_has_a_query() -> None:
    """Each construct the front-end reads is in a query above whose rows are compared."""
    used: set[str] = set()
    for query, _ in READ.values():
        used |= {type(n).__name__ for n in sqlglot.parse_one(query, read="snowflake").walk()}
    assert set(RULES) - used == set()


@pytest.mark.parametrize(
    ("query", "names"),
    [
        ('SELECT "id", "id" + 1 AS "next", "id" * 2 AS twice FROM t', ["id", "next", "TWICE"]),
        ('SELECT x."id" FROM t AS x WHERE "id" > 1 ORDER BY "id"', ["id"]),
        ('WITH "c" AS (SELECT "id" AS k FROM t) SELECT k AS "Key" FROM "c"', ["Key"]),
        ('SELECT * EXCLUDE ("web") FROM t', ["id"]),
        ("SELECT * FROM t", ["id", "web"]),
    ],
)
def test_a_quoted_name_is_read(query: str, names: list[str]) -> None:
    schemas = {"t": ibis.schema({"id": "int64", "web": "string"})}
    assert list(lift_snowflake(query, schemas, "portable").schema) == names


@pytest.mark.parametrize(
    "query",
    [
        'SELECT "Id", 1 AS "ID" FROM t',
        'SELECT "Id", 1 AS id FROM t',
        'SELECT "Id" FROM t WHERE id > 1',
        'SELECT "ID" FROM t',
        "SELECT id FROM t",
        'WITH a AS (SELECT "Id" FROM t) SELECT id FROM a',
        'WITH "a" AS (SELECT 1 AS k) SELECT k FROM a',
        'SELECT 1 AS "k", 2 AS "K"',
        'SELECT "t"."Id" FROM t',
        "SELECT * FROM t NATURAL JOIN u",
        'SELECT u.id FROM t JOIN u ON t."Id" = u.id',
        "SELECT *, 1 AS id FROM t",
    ],
)
def test_names_that_differ_only_in_case_are_never_one(query: str) -> None:
    schemas = {"t": ibis.schema({"Id": "int64"}), "u": ibis.schema({"ID": "int64"})}
    with pytest.raises(Unsupported, match="differ only in case"):
        lift_snowflake(query, schemas, "portable")


def test_two_columns_that_differ_in_case_are_refused() -> None:
    schemas = {"t": ibis.schema({"id": "int64", "ID": "int64"})}
    with pytest.raises(Unsupported, match="differ only in case"):
        lift_snowflake("SELECT id FROM t", schemas, "portable")


def test_a_plan_keeps_the_names_of_its_tables() -> None:
    schemas = {"Sales.Orders": ibis.schema({"id": "int64"})}
    lifted = lift_snowflake("SELECT id FROM sales.orders", schemas, "portable")
    assert "'names': ['Sales.Orders']" in str(lifted.plan)


UPPER = {
    "T": ibis.schema({"ID": "decimal(38, 0)", "G": "string"}),
    "L": ibis.schema({"id": "decimal(38, 0)", "g": "string"}),
}


@pytest.mark.parametrize(
    ("query", "names"),
    [
        ("select g, count(*) c, sum(id) Total from t group by g", ["G", "C", "TOTAL"]),
        ('select id as "n", max(id) as m, id "Id_2" from t group by id', ["n", "M", "Id_2"]),
        ('select * from (select id a, g "q" from t)', ["A", "q"]),
        ('with c(a, "b") as (select id, g from t) select a, "b" from c', ["A", "b"]),
        ("select * rename id as k from t", ["K", "G"]),
        ("select id a from t union all select id b from t", ["A"]),
        ("select id k from t qualify row_number() over (partition by k order by id) = 1", ["K"]),
        # A column without an alias keeps the name its table is listed with.
        ("select id, g as x from l", ["id", "X"]),
    ],
)
def test_an_unquoted_alias_names_its_column_in_upper_case(query: str, names: list[str]) -> None:
    lifted = lift_snowflake(query, UPPER)
    assert list(lifted.schema.keys()) == names


def test_the_written_sql_has_snowflakes_output_names() -> None:
    r = sv.verify(
        'select g, max(id) m, min(id) "low" from t group by g', dialect="snowflake", tables=UPPER
    )
    text = r.to_sql("snowflake")
    assert '"M"' in text and '"low"' in text and '"m"' not in text


def test_two_tables_that_differ_in_case_are_refused() -> None:
    schema = ibis.schema({"id": "int64"})
    with pytest.raises(Unsupported, match="differ only in case"):
        lift_snowflake("SELECT id FROM t", {"t": schema, "T": schema}, "portable")


def test_a_timestamp_keeps_its_digits() -> None:
    lifted = lift_snowflake("SELECT ntz::TIMESTAMP AS a, ntz AS b FROM raw", SCHEMAS)
    assert [str(t) for t in lifted.schema.values()] == ["timestamp(9)", "timestamp(9)"]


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


def test_the_plugin_names_the_front_end() -> None:
    """`sverify.sql` and the command line find it by its dialect."""
    assert PROFILE.sql is FRONT_END
    assert _plugins.sql_front_end("snowflake") == (PROFILE, FRONT_END)


def test_the_reading_assumes_what_a_run_checks() -> None:
    """A parameter the reading rests on refuses a run where it differs (F577)."""
    settings = settings_of("snowflake")
    refused = {f"{s.name}={str(s.expected[0]).upper()}" for s in settings if s.action == "refuse"}
    named = {w.rstrip(",") for w in ASSUMES.split() if "=" in w}
    assert len(named) == 6 and named <= refused


@pytest.mark.parametrize("name", ["NUMBER", "number", "DECIMAL", "NUMERIC", "NUMBER NOT NULL"])
def test_a_column_listed_without_a_scale_is_refused(name: str) -> None:
    """A cast to `NUMBER` has scale 0, but a column listed as one may have any (F577).
    The refusal says what to write."""
    with pytest.raises(Unsupported, match=r"the column C of T is .*`data_type: number\(12,2\)`"):
        sv.verify("SELECT MAX(c) AS m FROM t", tables={"t": {"c": name}}, dialect="snowflake")


def test_a_double_is_compared_and_grouped() -> None:
    lift_snowflake("SELECT x, COUNT(*) AS n FROM raw WHERE x > x GROUP BY x", SCHEMAS, "portable")


#: Types the front-end doesn't read, as a schema names them.
UNREAD = ["VARIANT", "NUMBER", "OBJECT", "ARRAY", "GEOGRAPHY", "VECTOR(FLOAT, 3)", "BINARY"]
UNREAD += ["TIME", "TIMESTAMP_LTZ", "TIMESTAMP_TZ", "UUID", "DECFLOAT", "MAP(VARCHAR, INT)"]

#: Where such columns (`v`, `w`) may stand beside `a` and `b`.
PLACES = {
    "first": ("v", "a", "b"),
    "middle": ("a", "v", "b"),
    "last": ("a", "b", "v"),
    "two first": ("v", "w", "a", "b"),
    "two around": ("v", "a", "w", "b"),
    "two last": ("a", "b", "v", "w"),
}

#: Queries over `t` and `u` that use none of them.
LEFT_ALONE = {
    "names": "SELECT b, a FROM t WHERE a > 0",
    "another table": "SELECT id FROM orders",
    "a group": "SELECT a, COUNT(*) AS c, SUM(b) AS s FROM t GROUP BY 1",
    "a star in a CTE": (
        "WITH src AS (SELECT * FROM t), final AS (SELECT b, a FROM src) SELECT * FROM final"
    ),
    "a star in a FROM": "SELECT x.b FROM (SELECT * FROM t) AS x WHERE x.a = 1",
    "a star with a window": (
        "WITH s AS (SELECT *, ROW_NUMBER() OVER (PARTITION BY a ORDER BY b) AS r FROM t) "
        "SELECT b FROM s WHERE r = 1"
    ),
    "a star with QUALIFY": (
        "WITH s AS (SELECT * FROM t QUALIFY ROW_NUMBER() OVER (PARTITION BY a ORDER BY b) = 1) "
        "SELECT b FROM s"
    ),
    "another name": "WITH s AS (SELECT v AS p, b FROM t) SELECT b FROM s",
    "a star without them": "SELECT * EXCLUDE (v) FROM u",
    "a join": "SELECT t.b, u.a FROM t JOIN u ON t.a = u.b",
    "USING": "SELECT a, t.b FROM t LEFT JOIN u USING (a)",
    "a join of stars": (
        "WITH x AS (SELECT * FROM t), y AS (SELECT * FROM u) "
        "SELECT x.b, y.a FROM x JOIN y ON x.a = y.a"
    ),
    "EXISTS": "SELECT t.b FROM t WHERE EXISTS (SELECT * FROM u WHERE u.a = t.b)",
    "IN": "SELECT b FROM t WHERE a IN (SELECT b FROM u)",
    "a union of names": "SELECT a, b FROM t UNION SELECT b, a FROM u",
}

#: What a refusal says of a column listed as each.
WHY = {
    "GEOGRAPHY": "is of type GEOGRAPHY, which is not read .* leave the column out",
    "ARRAY(NUMBER)": r"is of type ARRAY\(NUMBER\), which is not read .* leave the column out",
    "VARIANT": "is of type VARIANT, which is not read .* only give it as an output",
    "NUMBER": r"is a NUMBER listed without its precision and scale; .*number\(12,2\)",
    "TIMESTAMP_LTZ": "is of type TIMESTAMP_LTZ, which is not read .* only give it as an output",
}

#: Queries that give one as an output, with the outputs that are one.
OUTPUTS = {
    "a name": ("SELECT v FROM t", "V"),
    "another name": ("SELECT v AS p, a FROM t WHERE a > 0", "P"),
    "a star": ("SELECT * FROM t", "V"),
    "a star through CTEs": (
        "WITH s AS (SELECT * FROM t), r AS (SELECT * FROM s) SELECT r.* FROM r",
        "V",
    ),
    "a join": ("SELECT t.v, u.v AS p FROM t LEFT JOIN u ON t.a = u.a", "VP"),
    "a sort by another column": ("SELECT v FROM t ORDER BY a LIMIT 1", "V"),
}

#: Queries that use one.
USED = {
    "IS NULL of a function": "SELECT a FROM t WHERE COALESCE(v, v) IS NULL",
    "through a CTE": "WITH s AS (SELECT v AS p, a FROM t) SELECT a FROM s WHERE p = 1",
    "a cast": "SELECT v::VARCHAR AS c FROM t",
    "CASE": "SELECT CASE WHEN a > 0 THEN v END AS c FROM t",
    "COUNT DISTINCT": "SELECT COUNT(DISTINCT v) AS c FROM t",
    "a group": "SELECT COUNT(*) AS c FROM t GROUP BY v",
    "a grouped output": "WITH s AS (SELECT v, COUNT(*) AS c FROM t GROUP BY 1) SELECT c FROM s",
    "DISTINCT": "SELECT a FROM (SELECT DISTINCT * FROM t) AS s",
    "UNION": "SELECT a FROM (SELECT * FROM t UNION SELECT * FROM t) AS s",
    "UNION ALL": "SELECT a FROM (SELECT * FROM t UNION ALL SELECT * FROM t) AS s",
    "a join": "SELECT t.a FROM t JOIN u ON t.v = u.v",
    "USING": "SELECT t.a FROM t JOIN u USING (v)",
    "IN": "SELECT a FROM t WHERE a IN (SELECT v FROM u)",
    "a partition": "SELECT ROW_NUMBER() OVER (PARTITION BY v ORDER BY a) AS r FROM t",
    "a window's order": "SELECT ROW_NUMBER() OVER (PARTITION BY a ORDER BY v) AS r FROM t",
    "a sort": "SELECT a FROM t ORDER BY v LIMIT 1",
}


def _placed(place: str, listed: str) -> dict[str, Any]:
    """`t` and `u`, whose columns stand as `PLACES` says, `v` and `w` of type `listed`.
    `u` has them in the opposite order."""
    columns = {c: listed if c in "vw" else "INT" for c in PLACES[place]}
    tables = {"t": columns, "u": dict(reversed(columns.items()))}
    return {n: t.schema() for n, t in dialect_tables("snowflake", tables).items()} | SCHEMAS


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("name", LEFT_ALONE)
def test_a_column_not_read_leaves_every_other_in_its_place(name: str, place: str) -> None:
    """The plan is the one of the table with text columns there, but for their type."""
    query = LEFT_ALONE[name]
    if "w" in PLACES[place]:
        query = query.replace("EXCLUDE (v)", "EXCLUDE (v, w)")
    text = json.dumps(lift_snowflake(query, _placed(place, "VARCHAR"), "portable").plan)
    for listed in ("VARIANT", "NUMBER"):
        plan = json.dumps(lift_snowflake(query, _placed(place, listed), "portable").plan)
        assert plan.replace('"binary"', '"string"') == text
        assert ('"binary"' in plan) == (name != "another table")


#: A name of each type of `CARRIED`, whose entry covers it as an output (ruling 635).
CARRIED_NAMES = {
    "TIMESTAMPLTZ": ("TIMESTAMP_LTZ", "sf-ev-060"),
    "TIMESTAMPTZ": ("TIMESTAMP_TZ", "sf-ev-065"),
    "VARIANT": ("VARIANT", "sf-ev-066"),
    "OBJECT": ("OBJECT", "sf-ev-067"),
    "ARRAY": ("ARRAY", "sf-ev-068"),
    "TIME": ("TIME", "sf-ev-069"),
    "BINARY": ("BINARY", "sf-ev-070"),
}


def test_each_carried_type_has_its_entry() -> None:
    assert {t: e for t, (_, e) in CARRIED_NAMES.items()} == CARRIED


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("name", OUTPUTS)
@pytest.mark.parametrize("listed", [n for n, _ in CARRIED_NAMES.values()])
def test_a_column_not_read_may_be_an_output(listed: str, name: str, place: str) -> None:
    """It is an opaque column of the result (D67) of the type as listed, and every other
    keeps its type."""
    query, opaque = OUTPUTS[name]
    schema = lift_snowflake(query, _placed(place, listed), "portable").schema
    assert {c.upper() for c, t in schema.items() if t.is_binary()} - {"W"} == set(opaque)
    assert {str(t) for t in schema.values() if t.is_binary()} == {listed}


@pytest.mark.parametrize("name", OUTPUTS)
@pytest.mark.parametrize("listed", ["GEOGRAPHY", "ARRAY(NUMBER)", "NUMBER"])
def test_a_column_of_another_type_not_read_is_refused_as_an_output(listed: str, name: str) -> None:
    query, _ = OUTPUTS[name]
    with pytest.raises(Unsupported, match=f"the column [VP] of [TURS] {WHY[listed]}"):
        lift_snowflake(query, _placed("middle", listed), "portable")


@pytest.mark.parametrize(
    "listed",
    [
        *("TIMESTAMP_LTZ(3)", "timestamp_ltz", "TIMESTAMPLTZ", "TIMESTAMP WITH LOCAL TIME ZONE"),
        *("TIMESTAMP_TZ(9)", "timestamptz", "TIMESTAMP WITH TIME ZONE", "TIME(3)", "BINARY(8)"),
    ],
)
def test_every_name_of_a_carried_type_is_carried(listed: str) -> None:
    schema = lift_snowflake("SELECT v FROM t", _placed("middle", listed), "portable").schema
    assert [str(t) for t in schema.values()] == [listed]


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("name", USED)
def test_a_use_of_a_column_not_read_is_refused(name: str, place: str) -> None:
    for listed, why in WHY.items():
        with pytest.raises(Unsupported, match=f"the column [VWP] of [TUSR] {why}"):
            lift_snowflake(USED[name], _placed(place, listed), "portable")


@pytest.mark.parametrize("place", PLACES)
def test_a_sort_by_the_position_of_a_column_not_read_is_refused(place: str) -> None:
    query = "SELECT a FROM (SELECT v, a FROM t ORDER BY 1 LIMIT 1) AS s"
    with pytest.raises(Unsupported, match="V orders VARIANT values"):
        lift_snowflake(query, _placed(place, "VARIANT"), "portable")


@pytest.mark.parametrize("listed", UNREAD)
def test_a_table_may_have_a_column_of_any_type(listed: str) -> None:
    schemas = _placed("middle", listed)
    lift_snowflake("SELECT b FROM t", schemas, "portable")
    with pytest.raises(Unsupported, match="the column V of T"):
        lift_snowflake("SELECT v = v AS e FROM t", schemas, "portable")
    if listed not in {name for name, _ in CARRIED_NAMES.values()}:
        with pytest.raises(Unsupported, match="the column V of T"):
            lift_snowflake("SELECT * FROM t", schemas, "portable")


@pytest.mark.parametrize("listed", ["json", "decimal", "timestamp('UTC')", "time", "array<int64>"])
def test_an_ibis_schema_may_have_a_type_that_is_not_read(listed: str) -> None:
    schemas = {"t": ibis.schema({"v": listed, "a": "int64"})}
    lift_snowflake("SELECT a FROM t", schemas, "portable")
    with pytest.raises(Unsupported, match="the column V of T"):
        lift_snowflake("SELECT v = v AS e FROM t", schemas, "portable")


CRATES = {
    "crates": {
        "crate_no": "number(38,0)",
        "tag": "varchar",
        "doc": "variant",
        "ripe": "boolean",
        "picked_on": "date",
    }
}


@pytest.mark.parametrize(
    ("select", "message"),
    [
        ("to_varchar(crate_no)", "TO_VARCHAR(crate_no) is not read"),
        ("to_char(crate_no)", "TO_CHAR(crate_no) is not read"),
        ("trim(to_varchar(crate_no))", "TO_VARCHAR(crate_no) is not read"),
        ("split_part(to_varchar(crate_no), '-', 1)", "SPLIT_PART(TO_VARCHAR(crate_no), '-', 1)"),
        ("doc:colour", "doc:colour is not read"),
        ("get_path(doc, 'colour')", "GET_PATH(doc, 'colour') is not read"),
        ("picked_on::varchar", "gives string from date, which is not read"),
        ("ripe is true", "ripe IS TRUE is not read in Snowflake SQL yet; write COALESCE(ripe, "),
        ("ripe is not false", "ripe IS FALSE is not read in Snowflake SQL yet; write COALESCE(NOT"),
    ],
)
def test_a_refusal_shows_the_querys_own_sql(select: str, message: str) -> None:
    with pytest.raises(Unsupported) as e:
        sv.verify(f"SELECT {select} AS a FROM crates", tables=CRATES, dialect="snowflake")
    assert message in str(e.value)
    assert e.value.sql is not None


@pytest.mark.parametrize("key", ["c.name", "name"])
def test_qualify_reads_the_column_beside_an_alias_of_its_name(key: str) -> None:
    query = (
        "SELECT id, UPPER(c.name) AS name FROM cust c"
        f" QUALIFY ROW_NUMBER() OVER (PARTITION BY {key} ORDER BY id) = 1"
    )
    plan = lift_snowflake(query, SCHEMAS, "portable").plan
    given = {"cust": [(D(1), "a"), (D(2), "A"), (D(3), "a")]}
    got = lean_values(json.dumps(with_tables(plan, given)))
    assert sorted(got) == [(D(1), "A"), (D(2), "A")]


NULL_TESTS = {
    "a filter": ("SELECT id, v FROM t WHERE v IS NOT NULL", "v IS NOT NULL"),
    "parentheses": ("SELECT id FROM t WHERE (v) IS NULL", "id IS NOT NULL"),
    "CASE": ("SELECT id, CASE WHEN v IS NULL THEN 0 ELSE 1 END AS f FROM t", "f IN (0, 1)"),
    "an outer join": (
        "SELECT t.id, u.v FROM t LEFT JOIN u ON t.id = u.id WHERE u.v IS NOT NULL",
        "v IS NOT NULL",
    ),
    "COUNT of a CASE": (
        "SELECT a, COUNT(CASE WHEN v IS NOT NULL THEN 1 END) AS n FROM t GROUP BY a",
        "n >= 0",
    ),
}


@pytest.mark.parametrize("name", NULL_TESTS)
@pytest.mark.parametrize("listed", [n for n, _ in CARRIED_NAMES.values()])
def test_whether_a_carried_column_is_null_is_read(listed: str, name: str) -> None:
    query, ensures = NULL_TESTS[name]
    columns = {"id": "INT", "a": "INT", "v": listed}
    r = sv.verify(
        query,
        tables={"t": columns, "u": columns},
        requires={"t": ["id IS NOT NULL"]},
        ensures=[ensures],
        dialect="snowflake",
        counterexamples=0,
    )
    assert r.verdict == "proved"


def test_is_null_of_another_type_is_refused() -> None:
    for listed in ("GEOGRAPHY", "NUMBER"):
        with pytest.raises(Unsupported, match=f"the column V of T {WHY[listed]}"):
            lift_snowflake("SELECT a FROM t WHERE v IS NULL", _placed("middle", listed), "portable")


@pytest.mark.parametrize("listed", ["TIMESTAMP_LTZ", "TIMESTAMP_TZ", "TIME", "BINARY"])
@pytest.mark.parametrize("arg", ["v", "(v)"])
def test_count_of_a_carried_column_counts_the_rows_where_it_is_not_null(
    listed: str, arg: str
) -> None:
    schemas = _placed("middle", listed)
    counted, written = (
        lift_snowflake(f"SELECT a, COUNT({x}) AS n FROM t GROUP BY a", schemas, "portable")
        for x in (arg, "CASE WHEN v IS NOT NULL THEN 1 END")
    )
    assert counted.plan == written.plan


@pytest.mark.parametrize("listed", ["VARIANT", "OBJECT", "ARRAY"])
def test_count_of_a_semi_structured_column_is_refused(listed: str) -> None:
    """Snowflake's COUNT leaves out a JSON null, and `IS NOT NULL` is true of it."""
    assert not COUNTED & {"VARIANT", "OBJECT", "ARRAY"} and set(CARRIED) > COUNTED
    schemas = _placed("middle", listed)
    for arg in ("v", "(v)"):
        with pytest.raises(Unsupported, match=f"a {listed}, .* leaves out a JSON null as well"):
            lift_snowflake(f"SELECT COUNT({arg}) AS c FROM t", schemas, "portable")
    lift_snowflake("SELECT COUNT(*) AS c, COUNT(a) AS d FROM t", schemas, "portable")


@pytest.mark.parametrize(
    "query",
    [
        "SELECT x.a FROM t x FULL OUTER JOIN t y ON x.a = y.b",
        "SELECT a, y.b FROM t x FULL JOIN t y USING (a)",
        "WITH s AS (SELECT * FROM t), j AS (SELECT s.a, y.b FROM s FULL JOIN t y ON s.a = y.a)"
        " SELECT a, b FROM j",
    ],
)
@pytest.mark.parametrize("listed", ["VARIANT", "TIMESTAMP_TZ", "TIMESTAMP_LTZ", "NUMBER"])
def test_a_full_join_beside_a_column_not_read(listed: str, query: str) -> None:
    tables = _placed("middle", listed)
    assert sv.verify(query, tables=tables, dialect="snowflake").verdict == "proved"


def test_a_full_join_says_which_column_it_cannot_carry() -> None:
    why = "X.V has the type timestamp_ltz.*can't be carried from the left side of a FULL JOIN"
    with pytest.raises(Unsupported, match=why):
        query = "SELECT x.v FROM t x FULL JOIN t y ON x.a = y.a"
        lift_snowflake(query, _placed("middle", "timestamp_ltz"), "portable")
    with pytest.raises(Unsupported, match="listed without its precision and scale"):
        query = "SELECT x.v FROM t x FULL JOIN t y ON x.a = y.a"
        lift_snowflake(query, _placed("middle", "NUMBER"), "portable")


# -- the clock (ruling 632) ---------------------------------------------------

STAMPS = ["CURRENT_TIMESTAMP", "CURRENT_TIMESTAMP()", "GETDATE()", "LOCALTIMESTAMP"]


@pytest.mark.parametrize("stamp", [*STAMPS, "LOCALTIMESTAMP()", "SYSTIMESTAMP()"])
def test_the_clock_is_an_opaque_output(stamp: str) -> None:
    lifted = lift_snowflake(f"SELECT id, {stamp} AS at FROM orders", SCHEMAS, "portable")
    assert lifted.schema["AT"].is_binary()
    assert lifted.context is not None and set(lifted.context) == {"now", "today"}


STAMPED = {
    "a load stamp": (
        "WITH r AS (SELECT *, CURRENT_TIMESTAMP() AS at FROM cust) SELECT * FROM r",
        1,
    ),
    "two in one SELECT": ("SELECT id, GETDATE() AS a, CURRENT_TIMESTAMP AS b FROM cust", 1),
    "one in each of two CTEs": (
        "WITH a AS (SELECT id, GETDATE() AS x FROM cust), b AS (SELECT id, GETDATE() AS y "
        "FROM orders) SELECT a.id, x, y FROM a JOIN b ON a.id = b.id",
        2,
    ),
    "beside a join": (
        "SELECT o.id, GETDATE() AS at FROM orders o LEFT JOIN cust c ON o.cust = c.id "
        "ORDER BY o.id LIMIT 3",
        1,
    ),
    "beside a window": (
        "SELECT id, GETDATE() AS at, ROW_NUMBER() OVER (PARTITION BY cust ORDER BY id) AS r "
        "FROM orders",
        1,
    ),
    "above an aggregate": (
        "WITH s AS (SELECT cust, COUNT(*) AS n FROM orders GROUP BY cust) "
        "SELECT *, GETDATE() AS at FROM s",
        1,
    ),
    "without a FROM": ("SELECT CURRENT_TIMESTAMP() AS at", 1),
    "two without a FROM": ("SELECT CURRENT_TIMESTAMP() AS a, GETDATE() AS b", 1),
}


@pytest.mark.parametrize("name", STAMPED)
def test_the_clocks_row_is_joined_once_to_each_select(name: str) -> None:
    query, reads = STAMPED[name]
    plan = json.dumps(lift_snowflake(query, SCHEMAS, "portable").plan)
    assert plan.count('"names": ["sverify_context"]') == reads
    assert '"max"' not in plan


COMPARED = {
    "a filter": "SELECT id FROM orders WHERE CURRENT_TIMESTAMP() > CURRENT_TIMESTAMP()",
    "a cast": "SELECT CURRENT_TIMESTAMP()::DATE AS d FROM orders",
    "a function": "SELECT COALESCE(CURRENT_TIMESTAMP(), NULL) AS d FROM orders",
    "an aggregate": "SELECT MAX(CURRENT_TIMESTAMP()) AS d FROM orders",
    "a grouped SELECT": (
        "SELECT cust, COUNT(*) AS n, CURRENT_TIMESTAMP() AS at FROM orders GROUP BY cust"
    ),
    "beside an aggregate": "SELECT COUNT(*) AS n, CURRENT_TIMESTAMP() AS at FROM orders",
    "DISTINCT": "SELECT DISTINCT id, CURRENT_TIMESTAMP() AS at FROM orders",
    "UNION ALL": (
        "SELECT id, CURRENT_TIMESTAMP() AS at FROM orders "
        "UNION ALL SELECT id, CURRENT_TIMESTAMP() AS at FROM cust"
    ),
    "a scalar subquery": "SELECT id, (SELECT CURRENT_TIMESTAMP()) AS at FROM orders",
    "IN": "SELECT id FROM orders WHERE id IN (SELECT CURRENT_TIMESTAMP())",
    "SYSDATE": "SELECT id, SYSDATE() AS at FROM orders",
    "a precision": "SELECT id, CURRENT_TIMESTAMP(3) AS at FROM orders",
}


@pytest.mark.parametrize("name", COMPARED)
def test_another_use_of_the_clock_is_refused(name: str) -> None:
    with pytest.raises(Unsupported, match="is not read") as e:
        lift_snowflake(COMPARED[name], SCHEMAS, "portable")
    assert e.value.reads_clock


@pytest.mark.parametrize(
    "query",
    [
        "WITH s AS (SELECT id, GETDATE() AS at FROM orders) SELECT id FROM s WHERE at > at",
        "WITH s AS (SELECT id, GETDATE() AS at FROM orders) SELECT at, COUNT(*) FROM s GROUP BY at",
        "SELECT id, GETDATE() AS at FROM orders ORDER BY at",
    ],
)
def test_a_stamp_is_carried_and_never_used(query: str) -> None:
    with pytest.raises(
        Unsupported, match=r"the column AT of S |AT orders \S*TIMESTAMP_LTZ\S* values"
    ):
        lift_snowflake(query, SCHEMAS, "portable")


def test_snowflake_has_no_now() -> None:
    with pytest.raises(Unsupported, match=r"no function NOW\(\)"):
        lift_snowflake("SELECT id, NOW() AS at FROM orders", SCHEMAS, "portable")


def test_tests_hold_through_round_and_year() -> None:
    report = sv.verify(
        "SELECT a, ROUND(a, 1) AS r, ROUND(w) AS q, YEAR(d) AS y FROM t",
        tables={"t": {"a": "NUMBER(12, 2)", "w": "NUMBER(38, 4)", "d": "DATE"}},
        requires={"t": ["a >= 0", "w IS NOT NULL", "d IS NOT NULL"]},
        ensures=["r = a", "r >= 0", "q IS NOT NULL", "y IS NOT NULL"],
        dialect="snowflake",
        counterexamples=0,
    )
    rounded, *held = [c.portable for c in report.ensures]
    assert all(held) and not rounded


def test_tests_hold_beside_text_functions() -> None:
    report = sv.verify(
        "SELECT id, MD5(COALESCE(name, '_') || '-' || id) AS k, LENGTH(name) AS n,"
        " SUBSTR(name, 1, 3) AS s FROM t WHERE name IS NOT NULL AND name LIKE 'a%'",
        tables={"t": {"id": "NUMBER(38, 0)", "name": "VARCHAR"}},
        requires={"t": ["id IS NOT NULL", sv.unique("id")]},
        ensures=[
            sv.unique("id"),
            "k IS NOT NULL",
            "n IS NOT NULL",
            "s IS NOT NULL",
            sv.unique("K"),
        ],
        dialect="snowflake",
        counterexamples=0,
    )
    *held, digest = report.ensures
    assert all(c.portable for c in held), report
    assert not digest.portable  # two texts may have one digest


def test_a_stamp_keeps_the_key_and_is_never_null() -> None:
    report = sv.verify(
        "WITH r AS (SELECT *, CURRENT_TIMESTAMP() AS _loaded_at FROM t) SELECT * FROM r",
        tables={"t": {"id": "INT"}},
        requires={"t": [sv.unique("id"), "id IS NOT NULL"]},
        ensures=[sv.unique("id"), "_loaded_at IS NOT NULL"],
        dialect="snowflake",
        counterexamples=0,
    )
    assert [c.portable for c in report.ensures] == [True, True]


def test_a_run_has_no_value_for_a_stamp() -> None:
    report = sv.verify(
        "SELECT id, CURRENT_TIMESTAMP() AS at FROM t",
        tables={"t": {"id": "INT"}},
        dialect="snowflake",
        counterexamples=0,
    )
    con = sv.connect()
    con.create("t", ibis.schema({"id": "decimal(38, 0)"}), [(Decimal(1),)])
    with pytest.raises(UnsupportedError, match="gives column AT as an output, of type TIMESTAMP"):
        report.run(con)


def _node(query: str) -> Any:
    t = pa.table({"id": pa.array([Decimal(1)], pa.decimal128(18, 0))})
    return StaticSource(t, name="t").pipe(sv.sql(query, dialect="snowflake"))


@sv.transform()
def _renamed(s: Any) -> Any:
    return s.rename(b="AT")


@pytest.mark.parametrize("rename", [False, True])
def test_a_node_never_stores_a_stamp(rename: bool) -> None:
    """A step after the stamp keeps its type, so it is refused there too."""
    node = _node("SELECT id, CURRENT_TIMESTAMP() AS at FROM t")
    node = node.pipe(_renamed) if rename else node
    with pytest.raises(UnsupportedError, match="as an output, of type TIMESTAMP_LTZ"):
        node.refresh()


def test_a_node_stores_the_date() -> None:
    node = _node("SELECT id, CURRENT_DATE AS a FROM t")
    node.refresh()
    assert str(node.table.schema()["A"]) == "date"


@pytest.mark.parametrize(
    "query",
    [
        "SELECT id, CURRENT_DATE AS a FROM t",
        "SELECT id, a FROM (SELECT id, CURRENT_DATE AS a, CURRENT_TIMESTAMP() AS at FROM t)",
    ],
)
def test_a_query_that_gives_only_the_date_runs(query: str) -> None:
    report = sv.verify(query, tables={"t": {"id": "INT"}}, dialect="snowflake", counterexamples=0)
    con = sv.connect()
    con.create("t", ibis.schema({"id": "decimal(38, 0)"}), [(Decimal(1),)])
    before = datetime.datetime.now(datetime.UTC).date()
    [row] = report.run(con).to_pylist()
    after = datetime.datetime.now(datetime.UTC).date()
    assert row["id"] == 1 and before <= row["A"] <= after
    assert "the last run bound today = " in report.details()


def test_the_date_is_read_in_the_clocks_range() -> None:
    report = sv.verify(
        "SELECT id, CURRENT_DATE AS d FROM t WHERE day <= CURRENT_DATE()",
        tables={"t": {"id": "INT", "day": "DATE"}},
        ensures=["d IS NOT NULL", "d >= DATE '1900-01-01'"],
        dialect="snowflake",
        counterexamples=0,
    )
    assert report.verdict == "proved"
    # The timestamp has no range: nothing computes with it.
    assert "now >=" not in report.details()
    assert "today >= DATE '1900-01-01'" in report.details()


@pytest.mark.parametrize("listed", ["VARIANT", "NUMBER"])
@pytest.mark.parametrize("place", PLACES)
def test_conditions_land_on_their_own_columns(place: str, listed: str) -> None:
    """A precondition on `a` proves a postcondition on `a`, and none on `b`: a column left
    out would move one to its neighbour."""
    columns = {c: listed if c in "vw" else "INT" for c in PLACES[place]}
    tables = {"t": columns, "u": dict(reversed(columns.items()))}

    def proved(query: str, requires: dict[str, list], ensures: list) -> list:
        """Those of `ensures` that are proved."""
        r = sv.verify(
            query,
            tables=tables,
            requires=requires,
            ensures=ensures,
            dialect="snowflake",
            on_inferred="ignore",
            counterexamples=0,
        )
        return [c for c, e in zip(ensures, r.ensures, strict=True) if e.proved]

    a, b = [sv.unique("a"), "a > 0"], [sv.unique("b"), "b > 0"]
    known = ["a IS NOT NULL", "b IS NOT NULL"]
    star = "WITH s AS (SELECT * FROM t) SELECT a, b FROM s"
    for query in ("SELECT a, b FROM t", star):
        assert proved(query, {"t": a}, a + b) == a
        assert proved(query, {"t": b}, a + b) == b
        # One on the column itself says nothing of its neighbours.
        assert not proved(query, {"t": ["v IS NOT NULL"]}, a + b + known)
    # `u` has the columns in the opposite order.
    join = "SELECT t.a, t.b, u.a AS ua, u.b AS ub FROM t JOIN u ON t.a = u.a"
    signs = ["a > 0", "b > 0", "ua > 0", "ub > 0"]
    assert proved(join, {"t": ["b > 0"]}, signs) == ["b > 0"]
    assert proved(join, {"u": ["b > 0"]}, signs) == ["ub > 0"]


@pytest.mark.parametrize("name", ['db."wide"', '"db".wide', '"db"."wide"'])
def test_a_quoted_part_of_a_table_name_in_another_case_is_refused(name: str) -> None:
    schemas = {"db.wide": ibis.schema({"id": "int64"})}
    with pytest.raises(Unsupported, match="differ only in case"):
        lift_snowflake(f"SELECT id FROM {name}", schemas, "portable")


def test_a_column_listed_with_its_scale_is_read() -> None:
    columns = {"a": "NUMBER(12,2)", "b": "number(12)", "c": "INT", "d": "TIMESTAMP_NTZ"}
    types = dialect_tables("snowflake", {"t": columns})["t"].schema().values()
    want = ["decimal(12, 2)", "decimal(12, 0)", "decimal(38, 0)", "timestamp(9)"]
    assert [str(t) for t in types] == want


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


#: A table with two columns the front-end doesn't read between two it does.
MIXED = {"t": {"id": "NUMBER(18,0)", "v": "VARIANT", "n": "NUMBER", "g": "TEXT"}}
MIXED_QUERY = "SELECT id, g FROM (SELECT * FROM t) WHERE id > 3"


def _mixed() -> sv.Connection:
    con = sv.connect()
    types = dialect_tables("snowflake", MIXED)["t"].schema()
    con.create("t", types, [(Decimal(1), b"p", b"q", "x"), (Decimal(5), None, b"r", "y")])
    return con


def test_a_table_with_unread_columns_is_verified_and_run() -> None:
    r = sv.verify(
        MIXED_QUERY,
        tables=MIXED,
        dialect="snowflake",
        requires={"t": ["id > 0", "n IS NOT NULL"]},
        ensures=["id > 3"],
    )
    assert r.verdict == "proved", r.details()
    assert r.run(_mixed()).to_pylist() == [{"id": Decimal(5), "g": "y"}]


@pytest.mark.parametrize(
    ("v", "n", "values"),
    [
        ("string", "decimal(38, 0)", ("{}", Decimal(3))),
        ("json", "int64", ("[1]", 3)),
        ("string", "float64", ("x", 3.5)),
    ],
)
def test_a_run_takes_an_unread_column_of_any_type(v: str, n: str, values: tuple) -> None:
    """The plan says `binary` of `v` and `n`; the table that is run holds something else."""
    con = sv.connect()
    types = ibis.schema({"id": "decimal(18, 0)", "v": v, "n": n, "g": "string"})
    con.create("t", types, [(Decimal(1), *values, "x"), (Decimal(5), *values, "y")])
    requires = {"t": ["v IS NOT NULL", "n IS NOT NULL"]}
    r = sv.verify(MIXED_QUERY, tables=MIXED, dialect="snowflake", requires=requires)
    assert r.run(con).to_pylist() == [{"id": Decimal(5), "g": "y"}]


@pytest.mark.parametrize("query", ["SELECT id, seen FROM t", "SELECT * FROM t WHERE id > 0"])
def test_an_unread_output_has_its_listed_type_and_no_run(query: str) -> None:
    """The report never calls it binary, and a run is refused by the column's name: no
    engine is known to return such a value unchanged (ruling 635)."""
    listed = {"t": {"id": "NUMBER(18,0)", "seen": "TIMESTAMP_LTZ(3)"}}
    r = sv.verify(query, tables=listed, dialect="snowflake")
    assert {c.lower(): str(t) for c, t in r.output.items()}["seen"] == "TIMESTAMP_LTZ(3)"
    assert "seen: a value of type TIMESTAMP_LTZ(3), which sverify doesn't read, or NULL" in str(r)
    assert "binary" not in str(r).lower() + r.details().lower()
    assert "TIMESTAMP_LTZ(3)" in sv.Report.from_json(r.to_json()).to_json()
    assert '"seen"' in r.to_sql("snowflake")
    con = sv.connect()
    at = datetime.datetime(2024, 1, 1, tzinfo=datetime.UTC)
    schema = ibis.schema({"id": "decimal(18, 0)", "seen": "timestamp('UTC')"})
    con.create("t", schema, [(Decimal(1), at)])
    with pytest.raises(UnsupportedError, match="gives column seen as an output, of type"):
        r.run(con)


def test_the_written_sql_names_no_unread_column() -> None:
    sql = sv.verify(MIXED_QUERY, tables=MIXED, dialect="snowflake").to_sql("snowflake")
    assert '"id"' in sql and '"g"' in sql, sql
    assert '"v"' not in sql and '"n"' not in sql, sql


@pytest.mark.parametrize(
    "where",
    [
        "EXISTS (SELECT v FROM u WHERE u.v = t.v)",
        "NOT EXISTS (SELECT 1 FROM u WHERE u.id = t.id AND t.n > u.id)",
        "id IN (SELECT n FROM u WHERE u.id = t.id)",
        "v IN (SELECT id FROM u WHERE u.id = t.id)",
    ],
)
def test_a_correlated_subquery_s_refusal_has_no_name_of_the_lift(where: str) -> None:
    with pytest.raises(Unsupported, match="a column in the condition of a corr") as e:
        lift_snowflake(
            f"SELECT id FROM t WHERE {where}",
            {
                n: t.schema()
                for n, t in dialect_tables("snowflake", MIXED | {"u": MIXED["t"]}).items()
            },
        )
    assert "__" not in str(e.value)


def test_a_precondition_on_an_unread_column_is_checked_on_the_data() -> None:
    r = sv.verify(MIXED_QUERY, tables=MIXED, dialect="snowflake", requires={"t": ["v IS NOT NULL"]})
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of t"):
        r.run(_mixed())


@pytest.mark.parametrize("column", ["v", "n"])
def test_a_condition_on_an_unread_column_s_value_is_refused(column: str) -> None:
    with pytest.raises(ConditionError, match=f"{column} > 5"):
        sv.verify(MIXED_QUERY, tables=MIXED, dialect="snowflake", requires={"t": [f"{column} > 5"]})


@pytest.mark.parametrize(("order", "first"), [("id", "1"), ("id DESC", "NULL")])
def test_nulls_sort_as_the_largest_value(order: str, first: str) -> None:
    """Where a key doesn't say, as `DEFAULT_NULL_ORDERING=LAST` has it."""
    sql = sv.verify(f"SELECT id FROM t ORDER BY {order}", tables=MIXED, dialect="snowflake").to_sql(
        "snowflake"
    )
    assert ("DESC NULLS FIRST" if first == "NULL" else "ASC NULLS LAST") in sql, sql


def _snowflake_query(amount: str) -> openlineage.Query:
    """An event's query over a table with a column `AMOUNT` of the type `amount`."""
    fields = [{"name": "ID", "type": "NUMBER(38,0)"}, {"name": "AMOUNT", "type": amount}]
    event = {
        "eventType": "COMPLETE",
        "job": {
            "namespace": "dbt",
            "name": "model.shop.big",
            "facets": {
                "sql": {
                    "query": "create table DB.S.big as (select id from DB.S.orders "
                    "where amount > 0.5)",
                    "dialect": "snowflake",
                }
            },
        },
        "inputs": [
            {
                "namespace": "snowflake://acct",
                "name": "DB.S.orders",
                "facets": {"schema": {"fields": fields}},
            }
        ],
        "outputs": [{"namespace": "snowflake://acct", "name": "DB.S.big"}],
    }
    (query,) = openlineage.read([event]).queries()
    return query


def test_a_snowflake_query_of_an_event_is_read_at_its_facets_types():
    """A `NUMBER` without its precision and scale is no type: its use is refused by the
    column's name, never read with scale 0 (#3262)."""
    assert list(sv.verify(_snowflake_query("NUMBER(12,2)")).output) == ["ID"]
    with pytest.raises(Unsupported, match=r"column AMOUNT .*NUMBER .*precision and scale"):
        sv.verify(_snowflake_query("NUMBER"))


@pytest.mark.parametrize("shape", [s for s in NAME_QUERIES if s not in {"window"}])
@pytest.mark.parametrize("name", ODD_NAMES)
def test_an_odd_name_is_only_a_name(name: str, shape: str) -> None:
    """SQLGlot parses the names of its schema, and read `$id` as `id` (#6359).
    The shapes left out are refused under any name."""
    assert_names_are_only_names(
        lambda q, s: lift_snowflake(q, s, "portable"), "snowflake", name, shape, "decimal(38, 0)"
    )
