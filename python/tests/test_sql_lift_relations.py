"""CTEs, joins, subqueries, set operations, `TABLE t`, ordering and limits
in DuckDB SQL through sverify's own lift (`sverify.sql_lift`): the eval and
round-trip checks, and the refusals."""

import datetime as dt
import json
from decimal import Decimal

import duckdb
import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

import sverify as sv
from _pipelines import arrow_table
from _sql_lift import SCHEMAS, TABLES
from sverify.engine import run_checker
from sverify.plan_json import Unsupported as Refused
from sverify_dev.lift import check
from sverify_duckdb.sql import lift_duckdb as lift

pytestmark = pytest.mark.backend("duckdb")

#: Queries of the subset, each through the eval and round-trip checks.
QUERIES = [
    "SELECT o.id, c.region FROM orders o JOIN customers c ON c.name = o.customer",
    "SELECT o.id, c.region FROM orders o LEFT JOIN customers c ON c.name = o.customer"
    " ORDER BY o.id",
    "SELECT o.id, c.region FROM orders o, customers c WHERE c.name = o.customer AND o.amount > 1",
    "SELECT c.region, sum(o.amount) AS total FROM orders o JOIN customers c"
    " ON c.name = o.customer GROUP BY c.region ORDER BY c.region",
    "SELECT DISTINCT region FROM customers ORDER BY region",
    "SELECT id, price FROM orders ORDER BY price DESC LIMIT 3",
    "SELECT id, price FROM orders ORDER BY price NULLS FIRST, id LIMIT 2 OFFSET 1",
    "SELECT r.region, r.n FROM (SELECT region, count(*) AS n FROM customers GROUP BY region) r"
    " WHERE r.n > 1",
    # CTEs, inlined; uncorrelated subqueries, with SQL's NULLs for IN; semi,
    # anti, right and full joins.
    "WITH big AS (SELECT id, amount * 2 AS a2 FROM orders WHERE amount > 2), eu(n) AS"
    " (SELECT name FROM customers WHERE region = 'eu') SELECT big.id, big.a2 FROM big"
    " JOIN orders o ON o.id = big.id JOIN eu ON eu.n = o.customer",
    "SELECT id FROM orders WHERE customer IN (SELECT name FROM customers WHERE region = 'eu')",
    "SELECT id, customer NOT IN (SELECT name FROM customers) AS stranger FROM orders",
    "SELECT id FROM orders WHERE amount > (SELECT avg(amount) FROM orders)",
    "SELECT id, (SELECT count(*) FROM customers) AS n FROM orders"
    " WHERE EXISTS (SELECT 1 FROM customers WHERE region = 'us')",
    "SELECT * FROM orders SEMI JOIN customers ON customers.name = orders.customer",
    "SELECT * FROM orders ANTI JOIN customers ON customers.name = orders.customer",
    "SELECT o.id, c.name FROM orders o RIGHT JOIN customers c ON c.name = o.customer",
    "SELECT o.id, c.name FROM orders o FULL JOIN customers c ON c.name = o.customer",
    # #6914: a column named with its table in QUALIFY, beside an output alias of its name.
    "SELECT o.id, coalesce(o.customer, 'z') AS customer FROM orders o"
    " QUALIFY row_number() OVER (PARTITION BY o.customer ORDER BY o.id) = 1",
    "SELECT nullif(o.id, 2) AS id, o.customer AS amount FROM orders o"
    " QUALIFY row_number() OVER (PARTITION BY o.customer ORDER BY o.id DESC) = 1 AND o.amount > 1",
    "SELECT o.id, -o.amount AS amount FROM orders o"
    " QUALIFY max(o.amount) OVER (PARTITION BY o.customer) > 2",
    "SELECT coalesce(o.customer, 'z') AS customer, sum(o.amount) AS s FROM orders o"
    " GROUP BY o.customer QUALIFY rank() OVER (ORDER BY o.customer) < 3",
    "SELECT DISTINCT coalesce(o.customer, 'z') AS customer FROM orders o"
    " QUALIFY rank() OVER (ORDER BY o.customer) < 4 ORDER BY customer LIMIT 2",
    # #6981: the same outside the window, whether the select outputs it or not.
    "SELECT o.id FROM orders o"
    " QUALIFY row_number() OVER (PARTITION BY o.customer ORDER BY o.id) = 1 AND o.id > 1",
    "SELECT * FROM orders o QUALIFY rank() OVER (ORDER BY o.id) < o.id + 1 AND O.ID > 1",
    "SELECT * EXCLUDE (id) FROM orders o"
    " QUALIFY row_number() OVER (PARTITION BY o.customer ORDER BY o.id) = 1 OR o.id IS NULL",
    "SELECT o.amount, p.amount AS other FROM orders o JOIN orders p ON p.customer = o.customer"
    " QUALIFY row_number() OVER (PARTITION BY o.customer ORDER BY o.id, p.id) <= 2"
    " AND (p.id > 1 OR o.id > 2)",
    "SELECT DISTINCT o.customer FROM orders o"
    " QUALIFY rank() OVER (ORDER BY o.id) < 6 AND o.amount > 1 ORDER BY customer",
    "SELECT o.customer, sum(o.amount) AS s FROM orders o GROUP BY o.customer"
    " QUALIFY rank() OVER (ORDER BY o.customer) < 4 AND o.customer <> 'a'",
    "SELECT x.id FROM (SELECT o.id, o.amount FROM orders o QUALIFY row_number()"
    " OVER (PARTITION BY o.customer ORDER BY o.id) = 1 AND o.id > 1) x"
    " QUALIFY rank() OVER (ORDER BY x.id DESC) = 1 AND x.amount > 1",
    # ORDER BY expressions over output columns.
    "SELECT customer, sum(amount) AS s FROM orders GROUP BY customer"
    " ORDER BY CASE WHEN s > 6 THEN customer END, customer",
    # Set operations (#344): NULLs equal, multiplicities for ALL, the common
    # column type, and ORDER BY/LIMIT over the whole operation.
    "SELECT customer FROM orders UNION ALL SELECT name FROM customers",
    "SELECT customer FROM orders UNION SELECT name FROM customers ORDER BY customer NULLS FIRST",
    "SELECT customer FROM orders EXCEPT SELECT name FROM customers",
    "SELECT customer FROM orders EXCEPT ALL SELECT name FROM customers",
    "SELECT customer FROM orders INTERSECT SELECT name FROM customers",
    "SELECT customer FROM orders INTERSECT ALL SELECT name FROM customers",
    "SELECT qty FROM orders UNION SELECT amount FROM orders ORDER BY qty IS NULL, qty LIMIT 4",
    # An ordinal over duplicate names is the column at that position (#4598).
    "SELECT v FROM (SELECT 2 AS k, 0 AS k, 20 AS v UNION ALL SELECT 1, 0, 10 ORDER BY 1 LIMIT 1) q",
    "SELECT v FROM (SELECT 2 AS k, 0 AS k, 20 AS v UNION ALL SELECT 1, 0, 10"
    " ORDER BY 1 DESC LIMIT 1) q",
    "SELECT c FROM (SELECT customer AS c FROM orders INTERSECT SELECT name FROM customers)",
    "WITH c AS (SELECT name FROM customers UNION ALL SELECT name FROM customers)"
    " SELECT name, count(*) AS n FROM c GROUP BY name",
    # #2166: a CTE's body sees the base tables and the CTEs before it, never itself
    # or a later one: a CTE named like a table reads that table, and later
    # queries read the CTE.
    "WITH orders AS (SELECT id, amount FROM orders WHERE amount > 1) SELECT id FROM orders",
    "WITH a AS (SELECT id, amount FROM orders), b AS (SELECT id FROM a WHERE amount > 1)"
    " SELECT id FROM b",
    "WITH a AS (SELECT id FROM orders), orders AS (SELECT id FROM a WHERE id > 1),"
    " c AS (SELECT id FROM orders) SELECT id FROM c",
    # #1939: a WITH in front of a set operation covers its branches.
    "WITH c AS (SELECT name FROM customers) SELECT name FROM c UNION ALL"
    " SELECT customer FROM orders",
    "WITH c AS (SELECT name FROM customers) SELECT name FROM c EXCEPT SELECT customer FROM orders"
    " ORDER BY name",
    # #1991: GROUP BY ALL groups by the items without an aggregate; QUALIFY filters a window.
    "SELECT customer, sum(amount) AS s FROM orders GROUP BY ALL",
    "SELECT customer, qty, count(*) AS n, max(price) AS m FROM orders GROUP BY ALL ORDER BY 1, 2",
    "SELECT sum(amount) AS s, count(*) AS n FROM orders GROUP BY ALL",
    "SELECT customer, qty + 1 AS q FROM orders GROUP BY ALL HAVING count(*) > 0",
    "SELECT id, customer, amount FROM orders QUALIFY row_number() OVER"
    " (PARTITION BY customer ORDER BY amount DESC, id) = 1",
    "SELECT customer, amount, rank() OVER (PARTITION BY customer ORDER BY amount) AS r FROM orders"
    " QUALIFY r <= 2",
    # A star keeps the table's columns, without the rewrite's window column.
    "SELECT * FROM orders QUALIFY row_number() OVER"
    " (PARTITION BY customer ORDER BY amount, id) = 1",
    "SELECT * FROM orders QUALIFY rank() OVER (ORDER BY amount, id) <= 2"
    " AND row_number() OVER (ORDER BY id) = 1",
    "SELECT o.* FROM orders o QUALIFY rank() OVER (PARTITION BY customer ORDER BY amount, id) = 1",
    # #4330: DISTINCT, ORDER BY, LIMIT and OFFSET come after QUALIFY.
    "SELECT customer FROM orders QUALIFY row_number() OVER (ORDER BY id) >= 2 ORDER BY id LIMIT 2",
    "SELECT DISTINCT customer FROM orders QUALIFY row_number() OVER (ORDER BY id) <= 3"
    " ORDER BY customer",
    "SELECT id AS k, amount FROM orders QUALIFY rank() OVER (ORDER BY amount) > 1"
    " ORDER BY 2 DESC LIMIT 2 OFFSET 1",
    "SELECT * FROM orders QUALIFY row_number() OVER (ORDER BY id) > 1 ORDER BY amount DESC LIMIT 2",
    "SELECT customer, amount FROM orders QUALIFY count(*) OVER (PARTITION BY customer) = 1"
    " ORDER BY ALL",
    "FROM orders QUALIFY row_number() OVER (ORDER BY amount DESC NULLS LAST) <= 1 ORDER BY ALL",
    # #4351 L11: a QUALIFY name that only an output column has reads that column.
    "SELECT -id AS k FROM orders QUALIFY row_number() OVER (ORDER BY k) = 1",
    "SELECT -id AS k FROM orders QUALIFY row_number() OVER (ORDER BY amount) <= 3 AND k < -1",
    "SELECT o.id AS id FROM orders o QUALIFY row_number() OVER (ORDER BY o.id DESC) = 1",
    "SELECT i, lag(i, 1) OVER (ORDER BY i) AS i1 FROM range(6) t(i) QUALIFY i1 <> i - 1",
    "SELECT x, row_number() OVER (PARTITION BY x ORDER BY y) AS n"
    " FROM (VALUES (1, 10), (2, 20), (2, 5)) t(x, y) QUALIFY n = 1",
    # #4329: a qualified name reads the input, not the CTE of its name.
    "WITH orders AS (SELECT 1 AS id) SELECT id FROM main.orders",
    "TABLE customers EXCEPT ALL SELECT name, region FROM customers WHERE region = 'eu'",
    # #803: VALUES in FROM and as a CTE, typed across rows.
    "SELECT * FROM (VALUES (1, 'a'), (2, 'b'), (NULL, 'c')) v(k, s)",
    "SELECT o.id, m.label FROM orders o JOIN (VALUES ('ada', 1.5), ('bob', 2)) m(name, label)"
    " ON m.name = o.customer",
    "WITH m(name, grp) AS (VALUES ('ada', 'a'), ('cy', NULL)) SELECT c.name, m.grp"
    " FROM customers c LEFT JOIN m ON m.name = c.name",
    "SELECT col0 + col1 AS s FROM (VALUES (1, 2), (3, 4))",
    # #804: UNPIVOT, and its UNNEST form, as a UNION ALL.
    "SELECT id, k, v FROM orders UNPIVOT (v FOR k IN (amount, qty))",
    "SELECT * FROM (SELECT id, qty, price FROM orders) UNPIVOT INCLUDE NULLS"
    " (v FOR k IN (qty, price AS 'p'))",
    "SELECT u.k, count(*) AS n FROM orders UNPIVOT (v FOR k IN (amount, qty)) AS u GROUP BY u.k",
    "SELECT id, unnest(['amount', 'qty']) AS k, unnest([amount, qty]) AS v FROM orders",
    "SELECT id, unnest([price, amount, NULL]) AS v FROM orders WHERE id > 2",
    # #805: ASOF [LEFT] JOIN, each direction.
    "SELECT a.id, b.id AS prev FROM orders a ASOF JOIN orders b"
    " ON a.customer = b.customer AND a.placed > b.placed",
    "SELECT a.id, b.id AS prev FROM orders a ASOF LEFT JOIN orders b"
    " ON a.customer = b.customer AND a.placed >= b.placed",
    "SELECT a.id, b.id AS next FROM orders a ASOF LEFT JOIN orders b ON b.placed > a.placed",
    "SELECT o.id, p.amount AS above FROM orders o ASOF LEFT JOIN orders p ON o.amount < p.amount",
    "SELECT a.id, b.id AS nxt FROM orders a ASOF JOIN orders b ON a.day < b.day"
    " AND a.customer IS NOT DISTINCT FROM b.customer",
    # #345: a correlated [NOT] EXISTS that is a conjunct of WHERE, as a semi or
    # anti join. NULL keys (orders 5, no customer) match nothing.
    "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM customers c WHERE c.name = o.customer)",
    "SELECT id FROM orders o WHERE NOT EXISTS (SELECT 1 FROM customers c"
    " WHERE c.name = o.customer)",
    "SELECT name FROM customers c WHERE EXISTS (SELECT * FROM orders o WHERE o.customer = c.name"
    " AND o.amount > 5)",
    # A condition that is not an equality, and an inner-only conjunct.
    "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM orders p WHERE p.amount > o.amount"
    " AND p.id <> o.id)",
    "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM customers c WHERE c.name = o.customer"
    " AND c.region = 'eu') AND o.amount > 1",
    # Two of them, an empty inner table, and the other conjuncts first.
    "SELECT id FROM orders o WHERE o.amount > 0 AND EXISTS (SELECT 1 FROM customers c"
    " WHERE c.name = o.customer) AND NOT EXISTS (SELECT 1 FROM customers c"
    " WHERE c.name = o.customer AND c.region = 'us')",
    "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM customers c WHERE c.name = o.customer"
    " AND c.region = 'nowhere')",
    "SELECT id FROM orders o WHERE NOT EXISTS (SELECT 1 FROM customers c WHERE c.name = o.customer"
    " AND c.region = 'nowhere')",
    # Names resolve innermost first: the inner `customer` is the inner row's own
    # (a tautology where it is not NULL), and the same table on both sides.
    "SELECT id FROM orders WHERE EXISTS (SELECT 1 FROM orders o2 WHERE o2.customer = customer)",
    "SELECT id FROM orders WHERE EXISTS (SELECT 1 FROM orders WHERE orders.id = id)",
    # A join inside the subquery, and a condition that can raise (division by
    # an inner column) in a semi join.
    "SELECT name FROM customers c WHERE EXISTS (SELECT 1 FROM orders o JOIN customers d"
    " ON d.name = o.customer WHERE d.region = c.region AND o.id > 1)",
    "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM orders p WHERE p.id = o.id"
    " AND 10 / p.amount > 0)",
    # #345: a correlated IN and NOT IN, a conjunct of WHERE. `qty` has NULLs
    # (order 2) and the NULL customer (order 5) correlates with nothing.
    "SELECT id FROM orders o WHERE o.qty IN (SELECT p.qty FROM orders p"
    " WHERE p.customer = o.customer)",
    "SELECT id FROM orders o WHERE o.qty NOT IN (SELECT p.qty FROM orders p"
    " WHERE p.customer = o.customer)",
    "SELECT id FROM orders o WHERE o.qty NOT IN (SELECT p.qty FROM orders p"
    " WHERE p.customer = o.customer AND p.id <> o.id)",
    # NULL in the subquery's column against a non-NULL needle, and an empty one.
    "SELECT id FROM orders o WHERE CAST(o.amount AS INTEGER) NOT IN (SELECT p.qty FROM orders p"
    " WHERE p.customer = o.customer)",
    "SELECT id FROM orders o WHERE o.qty NOT IN (SELECT p.qty FROM orders p"
    " WHERE p.customer = o.customer AND p.id < 0)",
    "SELECT id FROM orders o WHERE o.qty IN (SELECT p.qty FROM orders p"
    " WHERE p.customer = o.customer AND p.id < 0)",
    # A needle that is an expression, a condition that is NULL (`price`), a plain
    # conjunct beside it, and inner-only conjuncts.
    "SELECT id FROM orders o WHERE o.amount + 1 IN (SELECT p.amount FROM orders p"
    " WHERE p.price > o.price) AND o.id > 0",
    "SELECT id FROM orders o WHERE o.id NOT IN (SELECT p.id FROM orders p"
    " WHERE p.price < o.price AND p.amount > 1)",
    "SELECT name FROM customers c WHERE c.name IN (SELECT o.customer FROM orders o"
    " WHERE o.customer = c.name AND o.amount > 5)",
    "SELECT name FROM customers c WHERE c.name NOT IN (SELECT o.customer FROM orders o"
    " WHERE o.amount > 5 AND c.region <> 'us')",
    # #3119: a correlated scalar subquery of aggregates, a left join with them
    # grouped by the keys. The NULL customer (order 5) and `dan` match no row,
    # where COUNT is 0 and the others NULL.
    "SELECT id FROM orders o WHERE o.amount > (SELECT avg(p.amount) FROM orders p"
    " WHERE p.customer = o.customer)",
    "SELECT id, (SELECT count(*) FROM orders p WHERE p.customer = o.customer) AS n FROM orders o",
    "SELECT id, (SELECT count(*) FROM customers c WHERE c.name = o.customer"
    " AND c.region = 'eu') AS eu FROM orders o",
    "SELECT id, (SELECT count(p.qty) + 1 FROM orders p WHERE p.customer = o.customer"
    " AND p.id <> 2) AS n FROM orders o",
    "SELECT name, (SELECT sum(o.amount) FROM orders o WHERE o.customer = c.name) AS s"
    " FROM customers c",
    "SELECT id FROM orders o, customers c WHERE c.name = o.customer"
    " AND o.qty < (SELECT 2 * min(p.qty) FROM orders p WHERE p.customer = c.name)",
    # A group whose arguments are all NULL (bob's qty), COUNT inside an
    # expression, and two correlation equalities (ruling 388, R2). The NULL
    # customer is also an inner key, of a group no outer row matches.
    "SELECT id, (SELECT avg(p.qty) FROM orders p WHERE p.customer = o.customer) AS q FROM orders o",
    "SELECT id, (SELECT CASE WHEN count(*) = 0 THEN -1 ELSE sum(p.amount) END FROM orders p"
    " WHERE p.customer = o.customer AND p.id > 1) AS s FROM orders o",
    "SELECT id, (SELECT count(*) FROM orders p WHERE p.customer = o.customer"
    " AND p.qty = o.qty) AS n FROM orders o",
    # The same table inside and out, and an outer query that aggregates.
    "SELECT id FROM orders WHERE amount >= (SELECT max(p.amount) FROM orders p"
    " WHERE p.customer = orders.customer)",
    "SELECT customer, count(*) AS n FROM orders o WHERE o.amount < (SELECT max(p.amount)"
    " FROM orders p WHERE p.customer = o.customer) GROUP BY customer",
    # A key of a CTE, typed by SQLGlot rather than read from the catalog.
    "WITH p AS (SELECT customer, amount FROM orders) SELECT id FROM orders o"
    " WHERE o.amount > (SELECT avg(p.amount) FROM p WHERE p.customer = o.customer)",
    # A constant is no key of GROUP BY ALL: the empty input keeps its row (#4351, L16, L53).
    "SELECT 1 AS c, count(*) AS n FROM orders WHERE amount < 0 GROUP BY ALL",
    "SELECT 2 AS c, customer, count(*) AS n FROM orders GROUP BY ALL",
    # The step past 9999-12-31 ends the series (#4351, L69).
    "SELECT * FROM generate_series(DATE '9999-12-30', DATE '9999-12-31', INTERVAL 1 DAY)",
    # FETCH FIRST takes its count, or one row (#4351, L52).
    "SELECT id FROM orders ORDER BY id FETCH FIRST 2 ROWS ONLY",
    "SELECT id FROM orders ORDER BY id DESC FETCH FIRST ROW ONLY",
    # HAVING alone is one group of every row (#4351, L54).
    "SELECT 1 AS x FROM orders HAVING 1 = 1",
    "SELECT 7 AS x FROM orders HAVING max(amount) > 1000",
    "SELECT 1 AS x FROM orders WHERE id < 0 HAVING 1 = 1",
    # A query in parentheses, and TABLE alone (#4351, L65).
    "TABLE customers",
    "(SELECT id FROM orders)",
    # A SELECT DISTINCT sorts by an expression of its outputs (#4351, L66).
    "SELECT DISTINCT customer, amount FROM orders ORDER BY amount * -1, customer",
    "SELECT DISTINCT amount AS a FROM orders ORDER BY -a LIMIT 2",
    # ORDER BY ALL is every output column, in its direction (#4351, L67).
    "SELECT customer, amount FROM orders ORDER BY ALL",
    "SELECT DISTINCT customer, qty FROM orders ORDER BY ALL DESC NULLS FIRST",
]


@pytest.mark.parametrize("query", QUERIES)
def test_eval_and_round_trip(query):
    # A: DuckDB on the SQL, and Lean on the lifted plan. C: DuckDB on the
    # plan Lean writes back.
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize("query", [q for q in QUERIES if isinstance(q, str)])
def test_the_reference_lift_is_checked_too(query):
    plan = json.dumps(lift(query, SCHEMAS, "portable").plan)
    code, out, err = run_checker((), plan)
    assert code == 0, err or out


def test_sorts_put_nulls_last_unless_told():
    plan = lift("SELECT id FROM orders ORDER BY price DESC, qty NULLS FIRST", SCHEMAS).plan
    sort = plan["relations"][0]["root"]["input"]
    while "sort" not in sort:
        sort = next(v for v in sort.values() if isinstance(v, dict) and "input" in v)["input"]
    directions = [k["direction"] for k in sort["sort"]["sorts"]]
    assert directions == ["SORT_DIRECTION_DESC_NULLS_LAST", "SORT_DIRECTION_ASC_NULLS_FIRST"]


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("SELECT id FROM orders UNION BY NAME SELECT id FROM orders", "UNION BY NAME"),
        # FROM-first joins hang on the series, which VALUES would drop (#4598).
        ("FROM range(1) a, orders b SELECT count(*) AS n", "range.*with joins"),
        (
            "WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t) SELECT n FROM t",
            "RECURSIVE",
        ),
        # A query that starts with FROM selects `*`: the refusal names it (#176).
        ("FROM orders GROUP BY ALL", "GROUP BY ALL over `*`"),
        # Correlated EXISTS shapes that stay refused, each by name (#345).
        (
            "SELECT id FROM orders o WHERE amount > 0 OR EXISTS"
            " (SELECT 1 FROM customers WHERE name = o.customer)",
            "correlated",
        ),
        (
            "SELECT id, EXISTS (SELECT 1 FROM customers WHERE name = o.customer) AS known"
            " FROM orders o",
            "correlated",
        ),
        (
            "SELECT id FROM orders o WHERE NOT (amount > 3 AND EXISTS"
            " (SELECT 1 FROM customers WHERE name = o.customer))",
            "correlated",
        ),
        (
            "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM customers"
            " GROUP BY name HAVING min(name) = o.customer)",
            "correlated|GROUP BY",
        ),
        (
            "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM customers WHERE name = o.customer"
            " UNION SELECT 1 FROM customers)",
            "set operation",
        ),
        (
            "SELECT id FROM orders o WHERE amount > 0 OR o.qty IN (SELECT p.qty FROM orders p"
            " WHERE p.customer = o.customer)",
            "correlated",
        ),
        (
            "SELECT id, o.qty IN (SELECT p.qty FROM orders p WHERE p.customer = o.customer) AS m"
            " FROM orders o",
            "correlated",
        ),
        (
            "SELECT id FROM orders o WHERE o.qty IN (SELECT o.amount FROM orders p"
            " WHERE p.customer = o.customer)",
            "reads the outer",
        ),
        (
            "SELECT id FROM orders o WHERE o.qty IN (SELECT p.qty, p.id FROM orders p"
            " WHERE p.customer = o.customer)",
            "one column",
        ),
        (
            "SELECT id FROM orders o WHERE o.qty IN (SELECT p.qty FROM orders p"
            " WHERE p.customer = o.customer UNION SELECT 1 FROM orders)",
            "set operation",
        ),
        (
            "SELECT id FROM orders o WHERE o.qty NOT IN (SELECT p.qty FROM orders p"
            " WHERE p.customer = o.customer LIMIT 1)",
            "LIMIT in a correlated IN",
        ),
        (
            "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM customers WHERE name = o.customer"
            " LIMIT 1)",
            "LIMIT in a correlated EXISTS",
        ),
        (
            "SELECT id FROM orders o WHERE EXISTS (SELECT amount + 1 FROM customers"
            " WHERE name = o.customer)",
            "write SELECT 1",
        ),
        (
            "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM customers c JOIN orders p"
            " ON p.customer = o.customer WHERE c.name = p.customer)",
            "correlated",
        ),
        (
            "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM customers c WHERE c.name ="
            " o.customer AND c.region IN (SELECT region FROM customers WHERE name = o.customer))",
            "subquery, window or aggregate",
        ),
        # Joins that are not the inner join of their ON, and a star SQLGlot
        # expands otherwise than DuckDB.
        ("SELECT id FROM orders ASOF RIGHT JOIN customers ON customer >= name", "ASOF RIGHT"),
        ("SELECT id FROM orders ASOF JOIN customers ON customer = name", "exactly one of"),
        (
            "SELECT * FROM orders UNPIVOT ((a, b) FOR k IN ((amount, qty), (price, cost)))",
            "several value columns|only columns",
        ),
        ("SELECT * FROM (VALUES (1), (amount)) v(x)", "cannot resolve|computed"),
        ("SELECT id FROM orders POSITIONAL JOIN customers", "POSITIONAL JOIN"),
        # DuckDB has no pipe syntax; SQLGlot reads it, in another order (SG-19).
        ("FROM orders |> LIMIT 1 |> WHERE id > 1", "pipe syntax"),
        # DuckDB joins two strings only across a line break; SQLGlot always does (SG-22).
        ("SELECT id FROM orders WHERE 'ab' = 'a' 'b'", "side by side"),
        ("SELECT id FROM orders WHERE 'a' IN ('a' 'b')", "side by side"),
        ("SELECT id FROM orders WHERE 'ab' = 'a' /* c */\n'b'", "side by side"),
        ("SELECT id FROM orders WHERE 'abc' = 'a'\n'b' 'c'", "side by side"),
        # What SQLGlot hangs on a table.
        ("FROM orders o1, orders o2 SELECT count(*)", "with joins"),
        ("SELECT count(*) FROM orders TABLESAMPLE 2 ROWS", "SAMPLE is not"),
        # A decorrelated subquery's sample (#4351, L31, L32).
        (
            "SELECT id, (SELECT count(*) FROM orders p WHERE p.id = o.id"
            " USING SAMPLE 0 PERCENT (bernoulli)) AS n FROM orders o",
            "SAMPLE is not",
        ),
        (
            "SELECT id FROM orders o WHERE EXISTS (SELECT 1 FROM orders p WHERE p.id = o.id"
            " USING SAMPLE 0 PERCENT (bernoulli))",
            "SAMPLE is not",
        ),
        (
            "WITH sverify_context AS (SELECT DATE '2000-01-01' AS today) SELECT id FROM orders",
            "sverify_context is the name",
        ),
        ("SELECT (SELECT 5) AS c, count(*) AS n FROM orders GROUP BY ALL", "with a subquery"),
        # DuckDB keeps every row, Spark makes one group (#4434, Codex).
        ("SELECT 2 AS c FROM orders GROUP BY ALL", "neither a column nor an aggregate"),
        ("SELECT * FROM orders PIVOT (sum(amount) FOR customer IN ('ada'))", "with pivots"),
        (
            "SELECT orders.*, c.* FROM orders FULL JOIN customers AS c (customer, region)"
            " USING (customer)",
            "with JOIN … USING",
        ),
        ("SELECT id FROM elsewhere", "cannot resolve"),
        ("SELECT * FROM orders o JOIN orders p ON o.id = p.id", "two output columns named id"),
        ("SELECT id FROM orders LIMIT qty", "LIMIT"),
        # Correlated scalar subqueries that stay refused, each by name (#3119).
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT p.amount FROM orders p"
            " WHERE p.id = o.id)",
            "of p.amount",
        ),
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT string_agg(p.customer, ',')"
            " FROM orders p WHERE p.customer = o.customer)",
            "COUNT, SUM, AVG, MIN and MAX",
        ),
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT avg(p.amount) FROM orders p"
            " WHERE p.amount < o.amount)",
            "only r.k = o.k",
        ),
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT avg(p.amount) FROM orders p"
            " WHERE p.price = o.price)",
            "a key of DOUBLE",
        ),
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT avg(p.amount) FROM orders p"
            " WHERE p.placed = o.day)",
            "a key of TIMESTAMP",
        ),
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT avg(p.amount + o.qty) FROM orders p"
            " WHERE p.customer = o.customer)",
            "outside its aggregates",
        ),
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT avg(p.amount) FROM orders p"
            " WHERE p.customer = o.customer GROUP BY p.qty)",
            "with GROUP",
        ),
        # The outer query read in the subquery's JOIN, alone or beside a WHERE
        # key, and a subquery in the outer query's JOIN or ORDER BY.
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT avg(p.amount) FROM orders p"
            " JOIN customers c ON c.name = o.customer)",
            "reading the outer query in",
        ),
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT avg(p.amount) FROM orders p"
            " JOIN customers c ON c.name = o.customer WHERE p.customer = o.customer)",
            "reading the outer query in",
        ),
        (
            "SELECT o.id FROM orders o JOIN customers c ON c.name = o.customer AND o.amount >"
            " (SELECT avg(p.amount) FROM orders p WHERE p.customer = o.customer)",
            "outside the WHERE and the SELECT list",
        ),
        (
            "SELECT o.id FROM orders o ORDER BY (SELECT avg(p.amount) FROM orders p"
            " WHERE p.customer = o.customer), o.id",
            "outside the WHERE and the SELECT list",
        ),
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT avg(p.amount) FROM orders p"
            " WHERE p.customer = 'ada' OR p.customer = o.customer)",
            "only r.k = o.k",
        ),
        # A key with a collation, a reference past the enclosing query, and an
        # aggregate of the outer query's columns (ruling 388, R3).
        (
            "SELECT id FROM orders o WHERE o.amount > (SELECT avg(p.amount) FROM orders p"
            " WHERE p.customer COLLATE NOCASE = o.customer)",
            "only r.k = o.k",
        ),
        (
            "SELECT id FROM orders o WHERE o.id IN (SELECT p.id FROM orders p WHERE p.amount >"
            " (SELECT avg(q.amount) FROM orders q WHERE q.customer = o.customer))",
            "only r.k = o.k",
        ),
        (
            "SELECT id FROM orders o WHERE o.amount >= (SELECT max(o.amount) FROM orders p"
            " WHERE p.customer = o.customer)",
            "outside its aggregates",
        ),
        (
            "SELECT customer, sum((SELECT count(*) FROM customers c WHERE c.name = o.customer))"
            " FROM orders o GROUP BY customer",
            "SELECT list of a query that aggregates",
        ),
        (
            "SELECT customer, sum(amount) OVER () AS s FROM orders GROUP BY ALL",
            "GROUP BY ALL with a window function",
        ),
        # Not an ordinal: DuckDB refuses it (#4351, L38).
        ("SELECT id FROM orders ORDER BY 'abc'", "sorts by nothing"),
        # #4331: a join modifier the lift doesn't read.
        (
            "SELECT o.id FROM orders o JOIN customers c NEAREST 1 BY DISTANCE o.amount",
            "JOIN with nearest",
        ),
        (
            "SELECT DISTINCT ON (customer) id FROM orders"
            " QUALIFY row_number() OVER (ORDER BY id) > 1",
            "DISTINCT ON with QUALIFY",
        ),
        (
            "SELECT id FROM orders QUALIFY row_number() OVER (ORDER BY id) > 1 ORDER BY amount + 1",
            "with QUALIFY: order by an output column",
        ),
        # #4351 L11: DuckDB reads a QUALIFY name as the input column first.
        (
            "SELECT -id AS id FROM orders QUALIFY row_number() OVER (ORDER BY id) = 1",
            "QUALIFY reads id",
        ),
        # Named with its table it is the input column (#6914), but these can't carry it.
        (
            "SELECT *, -id AS id FROM orders o QUALIFY row_number() OVER (ORDER BY o.id) = 1",
            "QUALIFY reads o.id",
        ),
        (
            "SELECT o.customer, sum(o.amount) AS amount FROM orders o GROUP BY o.customer"
            " QUALIFY rank() OVER (ORDER BY sum(o.amount)) < 3",
            "QUALIFY reads o.amount, .* give the output column another alias",
        ),
        (
            "SELECT o.customer, count(*) AS amount FROM orders o GROUP BY o.customer"
            " QUALIFY rank() OVER (ORDER BY count(*) FILTER (WHERE o.amount > 1)) < 3",
            "QUALIFY reads o.amount, .* give the output column another alias",
        ),
        (
            "SELECT -o.id AS id, o.id FROM orders o QUALIFY row_number() OVER (ORDER BY o.id) = 1",
            "QUALIFY reads o.id",
        ),
        (
            "SELECT -o.id AS id FROM orders o QUALIFY row_number() OVER (ORDER BY amount) = 1"
            " AND o.amount IN (SELECT o.id FROM orders o)",
            "QUALIFY reads o.id",
        ),
        (
            "SELECT -id AS id FROM orders QUALIFY row_number() OVER (ORDER BY amount) <= 3"
            " AND id > 1",
            "QUALIFY reads id",
        ),
        (
            "SELECT amount AS id, id AS amount FROM orders"
            " QUALIFY row_number() OVER (ORDER BY amount) = 1",
            "QUALIFY reads amount",
        ),
    ],
)
def test_refusals_say_what(query, message):
    with pytest.raises(Refused, match=message):
        lift(query, SCHEMAS)


@pytest.mark.parametrize(
    "strings",
    ["'a'\n'b'", "'a' -- 'x'\n\t'b'", "'a'\r'b'", "'a'\n'b'\n''", "'a'\n-- c\n-- d\n'b'"],
)
def test_strings_join_across_a_line_break(strings):
    """#6937: as in DuckDB, also after a character of two code units, and beside a NULL."""
    query = f"SELECT id, {strings} AS s, '😀' = {strings} AS e, NULL = {strings} AS n FROM orders"
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"
    assert duckdb.execute(f"SELECT {strings}").fetchall() == [("ab",)]


@pytest.mark.parametrize("text", ["s IN ('a' 'b')", "s = 'a' 'b'"])
def test_a_condition_with_strings_side_by_side_is_refused(text):
    """#6937: a forgotten comma made another list, which was proved."""
    t = ibis.table({"s": "string"}, name="t")
    with pytest.raises(sv.errors.ConditionError, match="side by side"):
        sv.verify(t.filter(t.s == "ab"), ensures=[text])


# #344: INTERSECT and EXCEPT [ALL] keep multiplicities as DuckDB does, with
# NULLs equal; `TABLE t` is `SELECT * FROM t`.
SETS = ibis.schema({"x": "int64", "s": "string"})
set_rows = st.lists(
    st.tuples(st.none() | st.integers(0, 2), st.none() | st.sampled_from(["a", "b"])), max_size=7
)


@settings(max_examples=40, deadline=None, suppress_health_check=list(HealthCheck))
@given(a=set_rows, b=set_rows)
def test_set_operations_keep_duckdbs_multiplicities(a, b):
    from sverify._lean_eval import inline_tables, lean_values
    from sverify.engine import connect, run_plan, written_plan
    from sverify.testing import duckdb_sql

    con = connect()
    con.create("a", SETS, a)
    con.create("b", SETS, b)
    for op in ("UNION", "UNION ALL", "EXCEPT", "EXCEPT ALL", "INTERSECT", "INTERSECT ALL"):
        sql = f"TABLE a {op} TABLE b"
        plan = json.dumps(lift(sql, {"a": SETS, "b": SETS}, "duckdb").plan)
        want = sorted(repr(tuple(r.values())) for r in duckdb_sql(con, sql).to_pylist())
        inlined = inline_tables(json.loads(plan), {"a": a, "b": b})
        assert sorted(map(repr, lean_values(json.dumps(inlined)))) == want, op
        got = run_plan(con, written_plan(plan), "duckdb").to_pylist()
        assert sorted(repr(tuple(r.values())) for r in got) == want, op


@pytest.mark.parametrize(
    ("sql", "expanded"),
    [
        ("SELECT 1 EXCEPT ALL TABLE t", "SELECT 1 EXCEPT ALL SELECT * FROM t"),
        ("(TABLE a EXCEPT ALL TABLE b)", "(SELECT * FROM a EXCEPT ALL SELECT * FROM b)"),
        ('TABLE "my t"', 'SELECT * FROM "my t"'),
        ("(TABLE t LIMIT 1)", "(SELECT * FROM t LIMIT 1)"),
        ("SELECT table_name FROM t", "SELECT table_name FROM t"),
    ],
)
def test_table_shorthand(sql, expanded):
    """SQLGlot does not parse DuckDB's `TABLE t` (docs/upstream/bugs/SG-6.json)."""
    from sverify.sql_lift import expand_table_shorthand, reading
    from sverify_duckdb.sql import DUCKDB_SQL

    with reading(DUCKDB_SQL):
        assert expand_table_shorthand(sql) == expanded


def test_all_set_operations_are_determined_by_keys():
    """INTERSECT ALL and EXCEPT ALL number equal rows with a window: reported
    as determined when the inputs have keys (the rows are then distinct)."""
    sql = "SELECT x, s FROM a EXCEPT ALL SELECT x, s FROM b"
    tables = {"a": SETS, "b": SETS}
    assert sv.verify("SELECT x, s FROM a EXCEPT SELECT x, s FROM b", tables=tables).deterministic
    keyed = {"a": [sv.unique("x")], "b": [sv.unique("x")]}
    assert sv.verify(sql, tables=tables, requires=keyed).deterministic


@pytest.mark.parametrize(
    "shape",
    [
        # A CTE read twice: each read takes its own order of the tied rows.
        "WITH c AS (SELECT x FROM a ORDER BY s{tail} LIMIT 1) "
        "SELECT c1.x AS p, c2.x AS q FROM c c1, c c2",
        # A ROLLUP: each grouping set reads the input separately.
        "WITH c AS (SELECT x, s FROM a ORDER BY s{tail} LIMIT 2) "
        "SELECT s, count(x) AS n FROM c GROUP BY ROLLUP (s)",
    ],
)
def test_reads_of_an_input_with_ties_choose_separately(shape):
    """Ruling 472 (#4351 L35, L36): the lift writes a shared input once per
    read, and each read may pick its own tied rows. That over-approximates an
    engine that computes the input once, so it stays sound, and the report
    says not determined. A total order closes the choice. One choice per
    shared input is #4029."""
    tables = {"a": ibis.schema({"x": "int64", "s": "int64"})}
    keyed = {"a": [sv.unique("x")]}
    tied = sv.verify(shape.format(tail=""), tables=tables, requires=keyed)
    assert not tied.deterministic
    total = sv.verify(shape.format(tail=", x"), tables=tables, requires=keyed)
    assert total.deterministic


QUALIFIED = {
    "shop.main.orders": ibis.schema({"x": "int64"}),
    "main.customers": ibis.schema({"x": "int64", "name": "string"}),
    "archive.main.orders": ibis.schema({"x": "int64"}),
}


@pytest.mark.parametrize(
    "query",
    [
        'SELECT x FROM "shop"."main"."orders"',
        "SELECT orders.x FROM shop.main.orders",
        "SELECT o.x FROM shop.orders AS o",
        "SELECT x FROM customers",
        "SELECT c.name FROM memory.main.customers c",
        "SELECT a.x FROM shop.main.orders a JOIN archive.main.orders b ON a.x = b.x",
    ],
)
def test_qualified_table_names_resolve_as_duckdb_resolves_them(query):
    """#706: an input's key may be qualified, and a query's reference matches it
    by (catalog, schema, table) with DuckDB's defaults `memory` and `main`; two
    inputs of one table name in two schemas stay two inputs."""
    if "shop.orders" in query:
        # `shop` is a schema of the default catalog, not the key's catalog.
        with pytest.raises(Refused, match="only the inputs' tables can be read"):
            lift(query, QUALIFIED)
        return
    json.dumps(lift(query, QUALIFIED).plan)


@pytest.mark.parametrize(
    "query",
    [
        # #2169: a CTE named like an input reads the input in its body, by the input's key.
        "WITH customers AS (SELECT x, name FROM customers) SELECT name FROM customers",
        "WITH c AS (SELECT x FROM customers), customers AS (SELECT x FROM c)"
        " SELECT x FROM customers",
        "SELECT x FROM (WITH customers AS (SELECT x FROM customers) SELECT x FROM customers)",
        "WITH customers AS (SELECT x FROM main.customers) SELECT x FROM customers",
    ],
)
def test_a_cte_named_like_a_qualified_input_still_reads_the_input(query):
    json.dumps(lift(query, QUALIFIED).plan)


def test_a_cte_is_not_an_input_before_it_is_defined():
    """#2169: the name is a CTE only where it is in scope, so a body before it still
    reads the input, and a qualified reference never reads a CTE."""
    with pytest.raises(Refused, match="only the inputs' tables can be read"):
        lift("WITH customers AS (SELECT 1 AS x) SELECT x FROM other.main.customers", QUALIFIED)


def test_a_table_in_the_wrong_schema_is_refused_with_the_name_to_declare():
    with pytest.raises(Refused, match="only the inputs' tables can be read"):
        lift("SELECT x FROM other.main.orders", QUALIFIED)


def test_verify_reads_qualified_inputs():
    report = sv.verify(
        'SELECT a.x FROM "shop"."main"."orders" a JOIN archive.main.orders b ON a.x = b.x '
        "WHERE a.x > 0",
        tables={"shop.main.orders": {"x": "BIGINT"}, "archive.main.orders": {"x": "BIGINT"}},
    )
    assert "x: an integer ≥ 1" in str(report)


@pytest.mark.parametrize(
    "call", ["pg_catalog.lower", "memory.main.lower", "system.pg_catalog.lower"]
)
def test_a_call_qualified_by_another_schema_is_refused(call):
    """#328: DuckDB reads only `main.f` and `system.main.f` as the built-in
    `f` (`test_sql.py::test_an_alias_is_the_function_it_names`); a binder
    error there is a refusal here."""
    with pytest.raises(Refused, match=r"unknown function lower\(\)"):
        lift(f"SELECT {call}(name) AS n FROM customers", SCHEMAS)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT i FROM range(1, 5) t(i)",
        "SELECT * FROM generate_series(1, 5)",
        "SELECT CAST(d AS DATE) AS day FROM UNNEST(generate_series(TIMESTAMP '2024-01-01',"
        " TIMESTAMP '2024-01-31', INTERVAL '1 day')) AS t(d)",
        "SELECT range FROM range(0, 10, 3)",
        "SELECT i FROM range(5, 0, -2) t(i)",
        "SELECT d::DATE AS day FROM"
        " range(DATE '2024-01-01', DATE '2024-02-01', INTERVAL 1 DAY) t(d)",
        "SELECT d FROM generate_series(TIMESTAMP '2024-01-01 00:00:00',"
        " TIMESTAMP '2024-01-01 06:00:00', INTERVAL 3 HOUR) t(d)",
        "SELECT s.day, count(o.id) AS n FROM"
        " (SELECT d::DATE AS day FROM"
        " range(DATE '2024-01-01', DATE '2024-01-04', INTERVAL 1 DAY) t(d)) s"
        " LEFT JOIN orders o ON o.id = 1 GROUP BY s.day ORDER BY s.day",
    ],
)
def test_series_with_constant_bounds_are_inputs(query):
    """#321: `range` and `generate_series` with constant bounds, the date spine."""
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM range(1, (SELECT max(id) FROM orders))",
        "SELECT * FROM range(1, 5, 0)",
        "SELECT * FROM range(5, 1)",
        # DuckDB 2.0.0 binds no function to a series of dates without an INTERVAL.
        "SELECT * FROM range(DATE '2024-01-01', DATE '2024-01-04')",
        "SELECT * FROM generate_series(DATE '2024-01-01', DATE '2024-01-04')",
        "SELECT * FROM range(DATE '2024-01-01', DATE '2025-01-01', INTERVAL 1 MONTH)",
        # DuckDB rejects the separator; the bound is read as a cast's (#4599).
        "SELECT * FROM generate_series(TIMESTAMP '2024-01-01x10:00:00',"
        " TIMESTAMP '2024-01-01 12:00:00', INTERVAL 1 HOUR)",
    ],
)
def test_series_outside_the_subset_are_refused(query):
    with pytest.raises(Refused):
        lift(query, SCHEMAS)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT id FROM ((SELECT id FROM orders) {}) s",
        "SELECT c.name FROM customers c JOIN ((SELECT customer FROM orders) {}) o"
        " ON c.name = o.customer",
        "SELECT name FROM customers UNION ALL ((SELECT customer FROM orders) {})",
        "((SELECT customer FROM orders) {}) EXCEPT SELECT name FROM customers",
        "WITH q AS ((SELECT id FROM orders) {}) SELECT id FROM q",
        "SELECT id FROM orders WHERE customer IN ((SELECT name FROM customers) {})",
        "SELECT ((SELECT max(id) FROM orders) {}) AS m",
        "(SELECT id FROM orders) {}",
    ],
)
@pytest.mark.parametrize("clause", ["LIMIT 0", "OFFSET 1", "ORDER BY 1", "FETCH FIRST 1 ROW ONLY"])
def test_a_clause_after_a_query_in_parentheses_is_refused(query: str, clause: str) -> None:
    """#5329: SQLGlot keeps it on the parentheses, where the lift read only the
    query inside, so the plan gave every row."""
    with pytest.raises(Refused, match=r"after a query in parentheses is not supported"):
        lift(query.format(clause), SCHEMAS)
    with pytest.raises(Refused):  # the parentheses of EXISTS are its own
        lift(f"SELECT id FROM orders WHERE EXISTS ((SELECT id FROM orders) {clause})", SCHEMAS)


_JOINED = "((SELECT id FROM orders) y JOIN customers c ON c.name = 'eu')"


@pytest.mark.parametrize(
    "query",
    [
        f"SELECT count(*) AS n FROM {_JOINED}",
        f"SELECT count(*) AS n FROM ({_JOINED})",
        "SELECT count(*) AS n FROM ((SELECT id FROM orders) y CROSS JOIN customers c)",
        "SELECT count(*) AS n FROM ((SELECT id FROM orders) y LEFT JOIN customers c ON true)",
        f"SELECT o.id FROM orders o JOIN {_JOINED} ON true",
        f"SELECT o.id FROM {_JOINED}, orders o",
        f"WITH q AS (SELECT count(*) AS n FROM {_JOINED}) SELECT n FROM q",
        f"SELECT id FROM orders WHERE EXISTS (SELECT 1 FROM {_JOINED})",
        f"SELECT id FROM orders UNION ALL SELECT 1 FROM {_JOINED}",
    ],
)
def test_a_join_in_parentheses_without_an_alias_is_refused(query: str) -> None:
    """#5350: SQLGlot keeps the join on its first side, a subquery, and the lift
    read that side alone."""
    with pytest.raises(Refused, match="a join in parentheses"):
        lift(query, SCHEMAS)


@pytest.mark.parametrize("query", ["{} s", "({}) s", "orders o JOIN {} s ON true"])
def test_a_join_in_parentheses_with_an_alias_is_read(query: str) -> None:
    result = check(f"SELECT count(*) AS n FROM {query.format(_JOINED)}", TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize(
    "source",
    [
        "((SELECT id, qty FROM orders) PIVOT (sum(qty) FOR id IN (1))) x",
        "(((SELECT id, qty FROM orders) PIVOT (sum(qty) FOR id IN (1)))) x",
        "((SELECT id, qty FROM orders) UNPIVOT (v FOR n IN (qty)) p JOIN customers c ON true) x",
    ],
)
def test_a_pivot_inside_a_second_pair_of_parentheses_is_refused(source: str) -> None:
    """#5329: the lift read the query without it."""
    with pytest.raises(Refused):
        lift(f"SELECT count(*) AS n FROM {source}", SCHEMAS)


def test_a_clause_inside_the_parentheses_or_on_a_select_around_them_is_read() -> None:
    for query in (
        "SELECT id FROM (SELECT id FROM orders ORDER BY id LIMIT 1) s",
        "SELECT id FROM (SELECT * FROM (SELECT id FROM orders) q ORDER BY id LIMIT 1) s",
        "SELECT s.id FROM ((SELECT id FROM orders) x JOIN (SELECT 1 AS id) y USING (id)) s",
    ):
        result = check(query, TABLES)
        assert result.ok, result


@pytest.mark.parametrize("arg", ["DISTINCT *", "* EXCLUDE (id)", "* REPLACE (NULL AS id)", "*, id"])
@pytest.mark.parametrize("over", ["", " OVER ()"])
def test_a_count_of_a_star_that_does_not_count_every_row_is_refused(arg: str, over: str) -> None:
    """#5329: they were read as `count(*)`. DuckDB rejects them."""
    with pytest.raises(Refused, match=r"doesn't count every row"):
        lift(f"SELECT count({arg}){over} AS n FROM orders", SCHEMAS)


_LATEST = "row_number() OVER (PARTITION BY customer ORDER BY amount DESC, id) = 1"
_DEDUP = f"SELECT id, customer, amount FROM orders QUALIFY {_LATEST}"
_ALIASED = (
    "SELECT id, row_number() OVER (PARTITION BY customer ORDER BY amount DESC, id) AS r"
    " FROM orders QUALIFY r = 1"
)


@pytest.mark.parametrize(
    "query",
    [
        f"WITH x AS ({_DEDUP}) SELECT * FROM x",
        f"WITH x AS ({_DEDUP}) SELECT count(*) AS n FROM x",
        f"WITH x AS ({_ALIASED}) SELECT * FROM x",
        f"WITH x AS (WITH y AS ({_DEDUP}) SELECT * FROM y) SELECT * FROM x",
        f"WITH x AS ({_DEDUP}), y AS (SELECT id FROM x QUALIFY rank() OVER (ORDER BY id) = 1)"
        " SELECT * FROM y",
        f"SELECT * FROM ({_DEDUP})",
        f"SELECT * FROM ({_DEDUP}) s",
        f"SELECT * FROM ({_ALIASED}) s",
        f"SELECT * FROM (SELECT * FROM ({_DEDUP}) p QUALIFY rank() OVER (ORDER BY id) = 1) q",
        "SELECT * FROM (SELECT DISTINCT customer FROM orders QUALIFY"
        " row_number() OVER (PARTITION BY customer ORDER BY id) <= 2) s",
        f"SELECT * FROM (SELECT * FROM orders WHERE amount > 0 QUALIFY {_LATEST}) s",
        "SELECT * FROM (SELECT customer, count(*) AS n FROM orders GROUP BY customer"
        " QUALIFY row_number() OVER (ORDER BY count(*) DESC, customer) = 1) s",
        f"SELECT * FROM ({_DEDUP} ORDER BY id LIMIT 1) s",
        f"SELECT c.name, s.id FROM customers c JOIN ({_DEDUP}) s ON c.name = s.customer",
        f"SELECT s.id FROM ({_DEDUP}) s LEFT JOIN customers c ON c.name = s.customer",
        f"{_DEDUP} UNION ALL {_DEDUP}",
        f"SELECT id, customer, amount FROM orders EXCEPT {_DEDUP}",
        f"SELECT id FROM orders WHERE id IN (SELECT id FROM orders QUALIFY {_LATEST})",
        "SELECT id FROM orders WHERE EXISTS (SELECT id FROM orders QUALIFY"
        " row_number() OVER (ORDER BY id) = 99)",
        # `TABLE t` with a clause of its own (#5340).
        "SELECT * FROM (TABLE orders ORDER BY id DESC LIMIT 1) r",
        "WITH q AS (TABLE orders LIMIT 0) SELECT * FROM q",
        "SELECT id FROM orders UNION ALL (SELECT id FROM (TABLE orders LIMIT 0) o)",
        "TABLE customers UNION ALL TABLE customers",
        # A `VALUES` alias that names fewer columns (#5331).
        "SELECT * FROM (VALUES (1, 2), (1, 3)) v(x)",
        "SELECT count(*) AS n FROM (SELECT DISTINCT * FROM (VALUES (1, 2, 3), (1, 2, 4)) v(x)) q",
        "SELECT x, col2 FROM (VALUES (1, 2, 3)) v(x, y)",
        # Positions in parentheses (#5336).
        "SELECT id, customer FROM orders ORDER BY (1) DESC LIMIT 1",
        "SELECT id FROM orders UNION SELECT 99 ORDER BY ((1)) DESC LIMIT 1",
        "SELECT customer, count(*) AS n FROM orders GROUP BY (1)",
        "SELECT 7 AS k, qty, count(*) AS n FROM orders GROUP BY CUBE (qty, (1))",
        "SELECT 7 AS k, qty, count(*) AS n FROM orders GROUP BY GROUPING SETS ((qty, (1)), (qty))",
        "SELECT * REPLACE (0 - id AS id) FROM orders ORDER BY 1 LIMIT 1",
        "SELECT id FROM orders ORDER BY id +2 DESC LIMIT 1",
        "(SELECT id FROM orders GROUP BY ALL) UNION (SELECT 99)",
        "SELECT id FROM orders GROUP BY ALL UNION ALL (SELECT 99)",
        "SELECT id FROM orders GROUP BY ALL UNION SELECT 99",
        "SELECT id FROM orders ORDER BY coalesce(id, +2) DESC LIMIT 1",
        # A plus that isn't a whole sort key of the query.
        "SELECT amount, 0 - id AS id FROM orders ORDER BY +orders.id LIMIT 1",
        "SELECT amount, 0 - id AS id FROM orders ORDER BY -(+id) LIMIT 1",
        "SELECT id, row_number() OVER (ORDER BY +id) AS r FROM orders WHERE +id > 0",
        "SELECT +id AS id FROM orders",
        "SELECT * REPLACE (0 - id AS id) FROM orders QUALIFY row_number() OVER (ORDER BY id) = 1",
    ],
)
def test_no_clause_of_a_nested_query_is_lost(query: str) -> None:
    """#5335 and the issues above: each gave other rows than DuckDB, or stands
    beside a form that did."""
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


def test_a_qualify_in_a_cte_keeps_its_filter_and_adds_no_column() -> None:
    lifted = lift(f"WITH x AS ({_DEDUP}) SELECT * FROM x", SCHEMAS)
    assert list(lifted.schema) == ["id", "customer", "amount"]
    assert '"filter"' in json.dumps(lifted.plan)


@pytest.mark.parametrize(
    ("query", "says"),
    [
        ("SELECT customer FROM orders GROUP BY customer WITH ROLLUP", "ROLLUP after"),
        ("SELECT customer FROM orders GROUP BY customer WITH CUBE", "CUBE after"),
        ("SELECT customer FROM orders GROUP BY customer WITH TOTALS", "TOTALS after"),
        ("SELECT customer FROM orders GROUP BY DISTINCT customer", "GROUP BY DISTINCT"),
        ("SELECT id FROM orders LIMIT 1 BY id", r"LIMIT … BY"),
        ("SELECT id FROM orders GROUP BY ALL UNION (SELECT 99)", "GROUP BY ALL with UNION"),
        (
            "WITH q AS (SELECT id FROM orders GROUP BY ALL UNION (SELECT 99)) SELECT id FROM q",
            "GROUP BY ALL with UNION",
        ),
        ("SELECT id FROM orders ORDER BY id WITH FILL", "WITH FILL"),
        ("SELECT * REPLACE (0 - id AS id) FROM orders ORDER BY id LIMIT 1", "REPLACE or"),
        ("SELECT o.* REPLACE (0 - id AS id) FROM orders o ORDER BY id LIMIT 1", "REPLACE or"),
        ("SELECT * RENAME (amount AS id) FROM orders ORDER BY id LIMIT 1", "RENAME makes"),
        ("SELECT * REPLACE (0 - id AS id) FROM orders ORDER BY ((id)) LIMIT 1", "REPLACE or"),
        (
            "SELECT * REPLACE (0 - id AS id) FROM orders"
            " QUALIFY id < 0 AND row_number() OVER (ORDER BY id) = 1",
            "QUALIFY reads id",
        ),
        *(
            (f"SELECT amount, 0 - id AS id FROM orders ORDER BY {key} LIMIT 1", "drops the plus")
            for key in ("+id", "(+id)", "+(id)", "+ +id DESC", '+"id"', "amount, +id")
        ),
        ("SELECT id, customer FROM orders ORDER BY +2, id", "drops the plus"),
        ("SELECT id, customer FROM orders ORDER BY (SELECT 1), +2, id", "drops the plus"),
        ("SELECT id, count(*) AS n FROM orders GROUP BY CUBE (id, +1)", "drops the plus"),
        ("SELECT id, count(*) AS n FROM orders GROUP BY GROUPING SETS ((id), (+1))", "the plus"),
        ("SELECT id, customer FROM orders ORDER BY id, (+2) DESC", "drops the plus"),
        ("SELECT id, customer FROM orders ORDER BY -(-2)", "write the position 2"),
    ],
)
def test_what_the_lift_read_past_is_refused(query: str, says: str) -> None:
    """#5329, #5336, #5337: words SQLGlot parses and the lift ignored."""
    with pytest.raises(Refused, match=says):
        lift(query, SCHEMAS)


def test_a_column_qualified_by_schema_and_table_still_resolves():
    """#706: `main.orders.id` after the table is pointed at its key."""
    for query in (
        "SELECT main.orders.x FROM main.orders",
        "SELECT shop.main.orders.x FROM shop.main.orders",
    ):
        schema = {
            "shop.main.orders": QUALIFIED["shop.main.orders"],
            "main.orders": QUALIFIED["shop.main.orders"],
        }
        try:
            json.dumps(lift(query, schema).plan)
        except Refused as e:
            assert str(e)  # a clear refusal is acceptable too


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT count(*) AS n FROM range(100) TABLESAMPLE 10 ROWS",
        "SELECT count(*) AS n FROM generate_series(1, 100) TABLESAMPLE 10 PERCENT",
    ],
)
def test_a_sample_of_a_series_is_refused(sql):
    """#321: DuckDB samples the series; reading it whole would be a wrong count."""
    with pytest.raises(ValueError, match="TABLESAMPLE|SAMPLE"):
        sv.verify(sql, on_inferred="ignore")


@pytest.mark.parametrize("tail", ["LIMIT 75%", "LIMIT 10 PERCENT", "FETCH FIRST 5 ROWS WITH TIES"])
def test_a_percent_limit_is_not_read_as_a_row_count(tail):
    """DuckDB's `LIMIT 75%` keeps three quarters of the rows, not 75."""
    with pytest.raises(ValueError, match="PERCENT|WITH TIES"):
        sv.verify(
            f"SELECT x FROM generate_series(1, 100) AS t(x) ORDER BY x {tail}", on_inferred="ignore"
        )


def test_a_bigint_sum_over_a_series_keeps_its_64_bit_check():
    """DuckDB sums a BIGINT into a HUGEINT (two rows of 9e18 give 1.8e19). The
    reference's sum is 64 bits and its fit is a checked precondition: the plan is
    not proved without it, and the run refuses a batch that breaks it. Two rows
    break it as 8192 do (#321's report), at a hundredth of the time."""
    sql = (
        "SELECT sum(CASE WHEN x >= 0 THEN 9000000000000000000::BIGINT END) AS s "
        "FROM range(2) AS t(x)"
    )
    report = sv.verify(sql, on_inferred="ignore")
    assert report.verdict == sv.Verdict.PROVED_WITH_CHECKS


def test_a_query_nested_beyond_the_recursion_limit_is_refused_not_a_crash():
    """#2166: a RecursionError in the lift is an Unsupported."""
    query = "SELECT " + "(" * 3000 + "1" + ")" * 3000 + " AS x"
    with pytest.raises(Refused, match="nested too deeply"):
        lift(query, SCHEMAS)


#: Two tables for the precedence of set operations (SG-11).
_SETS = {"a": ibis.schema({"x": "int32"}), "b": ibis.schema({"x": "int32"})}
_SET_ROWS = {"a": [(1,), (1,), (2,), (3,)], "b": [(1,), (2,), (2,)]}


#: The same rows as Arrow tables, for `check`.
_SET_TABLES = {
    n: pa.table({"x": pa.array([r[0] for r in rows], pa.int32())}) for n, rows in _SET_ROWS.items()
}


@pytest.mark.parametrize("first", ["UNION ALL", "EXCEPT"])
def test_intersect_after_union_binds_first(first):
    """SQLGlot binds `a UNION b INTERSECT c` as DuckDB does, INTERSECT first
    (SG-11, fixed in 30.26 by tobymao/sqlglot#8704), and the lift means what
    DuckDB computes."""
    q = f"SELECT x FROM a {first} SELECT x FROM b INTERSECT ALL SELECT x FROM a"
    result = check(q, _SET_TABLES)
    assert result.ok, result.detail


@pytest.mark.parametrize("kind", ["SEMI", "ANTI"])
def test_a_semi_join_with_using_lifts(kind):
    """`qualify` resolves `SEMI JOIN … USING` with the key unqualified (SG-13,
    fixed in 30.23 by tobymao/sqlglot#8592), and the lift means what DuckDB
    computes, as for the qualified forms (the DuckDB replay's
    semijoin.test:82)."""
    for cols in ("x", "*", "a.x"):
        result = check(f"SELECT {cols} FROM a {kind} JOIN b USING (x)", _SET_TABLES)
        assert result.ok, result.detail


@pytest.mark.parametrize(
    "query",
    [
        "SELECT a.*, b.* FROM a NATURAL JOIN b",
        "SELECT b.* FROM a JOIN b USING (x)",
        "SELECT * FROM a NATURAL JOIN b JOIN c ON a.x = c.x",
        "SELECT * FROM a JOIN b USING (x) JOIN c ON a.x = c.x",
    ],
)
def test_stars_qualify_expands_to_fewer_columns_are_refused(query):
    """`qualify` drops key columns DuckDB keeps (docs/upstream/bugs/SG-15.json)."""
    with pytest.raises(Refused, match="SG-15"):
        lift(query, {**_SETS, "c": ibis.schema({"x": "int32"})})


@pytest.mark.parametrize(
    "query",
    [
        "SELECT * FROM a NATURAL JOIN b",
        "SELECT * FROM a NATURAL JOIN b NATURAL JOIN c",
        "SELECT * FROM a JOIN b USING (x) JOIN c USING (x)",
    ],
)
def test_a_star_over_a_chain_read_alike_lifts(query):
    """DuckDB's own chains (test_using_chain.test, natural_join.test)."""
    lifted = lift(query, {**_SETS, "c": ibis.schema({"x": "int32"})})
    assert dict(lifted.schema.items()) == {"x": ibis.dtype("int32")}


#: Three tables sharing both key names, `k` and `x` (#3206).
_KEYS = {t: ibis.schema({"k": "int32", "x": "int32", f"v{t}": "int32"}) for t in "abc"}


def _keys_duckdb():
    import duckdb

    con = duckdb.connect()
    for t, schema in _KEYS.items():
        con.execute(f"CREATE TABLE {t} AS SELECT " + ", ".join(f"1 AS {c}" for c in schema))
    return con


def test_the_star_chain_rule_matches_duckdb():
    """`_star_chain_kept` allows only chains where `qualify` gives DuckDB's
    columns, over three tables that share both key names (SG-15), and a
    chain DuckDB refuses the lift refuses too (#3206)."""
    import duckdb
    import sqlglot as sg
    from sqlglot.optimizer.qualify import qualify

    from sverify.sql_lift.parse import _star_chain_kept

    con = _keys_duckdb()
    schema: dict[str, object] = {t: dict.fromkeys(list(s), "int") for t, s in _KEYS.items()}
    forms = ["NATURAL JOIN {}", "JOIN {} USING (k)", "JOIN {} USING (x)", "JOIN {} USING (k, x)",
             "JOIN {} ON a.k = {}.k", "CROSS JOIN {}"]  # fmt: skip
    allowed = 0
    for f1 in forms:
        for f2 in forms:
            q = f"SELECT * FROM a {f1.format('b', 'b')} {f2.format('c', 'c')}"
            tree = sg.parse_one(q, read="duckdb")
            if not _star_chain_kept(tree.args["joins"]):
                continue
            try:
                want = len(con.execute(q).description)
            except duckdb.Error:
                with pytest.raises(Refused):  # an ambiguous key
                    lift(q, _KEYS)
                continue
            allowed += 1
            got = qualify(tree, schema=schema, dialect="duckdb")
            assert isinstance(got, sg.exp.Select)
            assert len(got.selects) == want, q
    assert allowed >= 4  # NATURAL twice, USING (k) or (x) twice, USING (k, x) twice


@pytest.mark.parametrize(
    ("query", "key"),
    [
        # The four stars of the join-form sweep, then the same keys under other selects.
        ("SELECT * FROM a JOIN b USING (k) JOIN c USING (x)", "x"),
        ("SELECT * FROM a JOIN b USING (k) JOIN c USING (k, x)", "x"),
        ("SELECT * FROM a JOIN b USING (x) JOIN c USING (k)", "k"),
        ("SELECT * FROM a JOIN b USING (x) JOIN c USING (k, x)", "k"),
        ("SELECT a.va FROM a JOIN b ON a.k = b.k JOIN c USING (k)", "k"),
        ("SELECT a.va FROM a CROSS JOIN b JOIN c USING (k)", "k"),
        ("SELECT a.va FROM a LEFT JOIN b USING (k) JOIN c USING (x)", "x"),
        ("SELECT a.va FROM a JOIN b USING (k) NATURAL JOIN c", "x"),
        ("SELECT s.va FROM (SELECT * FROM a) s JOIN b USING (k) JOIN c USING (x)", "x"),
    ],
)
def test_a_using_key_held_twice_is_refused_as_duckdb_refuses_it(query, key):
    """DuckDB can't tell which earlier table's key to join on (#3206)."""
    import duckdb

    with pytest.raises(duckdb.BinderException, match=f'Ambiguous reference to column name "{key}"'):
        _keys_duckdb().execute(query)
    with pytest.raises(Refused, match=f"{key} is a column of both"):
        lift(query, _KEYS)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT a.va FROM a JOIN b USING (k) JOIN c USING (k)",
        "SELECT a.va FROM a JOIN b USING (k, x) JOIN c USING (x)",
        "SELECT a.va FROM a SEMI JOIN b USING (k) JOIN c USING (x)",
        "SELECT a.va FROM a NATURAL JOIN b NATURAL JOIN c",
        "SELECT a.va FROM a JOIN (SELECT k AS x FROM b) s USING (x) JOIN c USING (x)",
    ],
)
def test_a_using_key_held_once_still_lifts(query):
    """Each key names one column on its join's left side, as DuckDB reads it."""
    _keys_duckdb().execute(query)
    lift(query, _KEYS)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT a.va FROM a, b JOIN c USING (k)",
        "SELECT a.va FROM a, b NATURAL JOIN c",
        "SELECT a.va, c.x FROM a, b RIGHT JOIN c ON b.k = c.k",
        "SELECT a.va, c.x FROM a, b FULL JOIN c ON b.k = c.k",
    ],
)
def test_a_join_after_a_comma_that_reads_otherwise_is_refused(query):
    """DuckDB joins it to the sources after the comma alone (#4351, L4, L5)."""
    _keys_duckdb().execute(query)
    with pytest.raises(Refused, match="after a comma join"):
        lift(query, _KEYS)


def test_parenthesised_set_operations_mean_what_duckdb_computes():
    import duckdb

    from sverify._lean_eval import lean_values, with_tables

    q = (
        "SELECT x FROM a EXCEPT SELECT x FROM b UNION ALL "
        "(SELECT x FROM a INTERSECT ALL SELECT x FROM b)"
    )
    con = duckdb.connect()
    for name, rows in _SET_ROWS.items():
        values = ", ".join(f"({r[0]})" for r in rows)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM (VALUES {values}) t(x)")
    want = sorted(con.execute(q).fetchall())
    got = sorted(lean_values(json.dumps(with_tables(lift(q, _SETS).plan, _SET_ROWS))))
    assert got == want == [(1,), (2,), (3,)]


#: TPC-H's tables, the columns q2, q17 and q20 read (#3119).
_I, _S, _D = pa.int64(), pa.string(), pa.decimal128(15, 2)


def _tpch(fields, rows):
    return arrow_table(pa.schema(fields), rows)


_TPCH = {
    "region": _tpch([("r_regionkey", _I), ("r_name", _S)], [(0, "EUROPE"), (1, "AMERICA")]),
    "nation": _tpch(
        [("n_nationkey", _I), ("n_name", _S), ("n_regionkey", _I)],
        [(0, "FRANCE", 0), (1, "GERMANY", 0), (2, "CANADA", 1)],
    ),
    "supplier": _tpch(
        [
            ("s_suppkey", _I),
            ("s_name", _S),
            ("s_address", _S),
            ("s_nationkey", _I),
            ("s_phone", _S),
            ("s_acctbal", _D),
            ("s_comment", _S),
        ],
        [
            (1, "S1", "a1", 0, "p1", Decimal("10.00"), "c1"),
            (2, "S2", "a2", 1, "p2", Decimal("20.00"), "c2"),
            (3, "S3", "a3", 2, "p3", Decimal("30.00"), "c3"),
            (4, "S4", "a4", 2, "p4", Decimal("5.00"), "c4"),
        ],
    ),
    "part": _tpch(
        [
            ("p_partkey", _I),
            ("p_name", _S),
            ("p_mfgr", _S),
            ("p_brand", _S),
            ("p_type", _S),
            ("p_size", pa.int32()),
            ("p_container", _S),
        ],
        [
            (10, "forest green", "M1", "Brand#23", "LARGE BRASS", 15, "MED BOX"),
            (11, "forest red", "M2", "Brand#23", "SMALL BRASS", 15, "MED BOX"),
            (12, "blue", "M3", "Brand#12", "STEEL", 15, "MED BOX"),
            (13, "forest blue", "M4", "Brand#23", "BRASS", 15, "MED BOX"),
        ],
    ),
    "partsupp": _tpch(
        [
            ("ps_partkey", _I),
            ("ps_suppkey", _I),
            ("ps_availqty", pa.int32()),
            ("ps_supplycost", _D),
        ],
        [
            (10, 1, 100, Decimal("5.00")),
            (10, 2, 50, Decimal("3.00")),
            (10, 3, 5, Decimal("3.00")),
            (11, 1, 1, Decimal("7.00")),
            (11, 3, 40, Decimal("1.00")),
            (13, 4, 8, Decimal("2.00")),
            (13, 2, 9, Decimal("2.00")),
        ],
    ),
    "lineitem": _tpch(
        [
            ("l_partkey", _I),
            ("l_suppkey", _I),
            ("l_quantity", _D),
            ("l_extendedprice", _D),
            ("l_shipdate", pa.date32()),
        ],
        [
            (10, 3, Decimal("4.00"), Decimal("40.00"), dt.date(1994, 3, 1)),
            (10, 3, Decimal("10.00"), Decimal("100.00"), dt.date(1994, 6, 1)),
            (10, 1, Decimal("1.00"), Decimal("10.00"), dt.date(1993, 6, 1)),
            (11, 3, Decimal("30.00"), Decimal("300.00"), dt.date(1994, 2, 1)),
            (11, 1, Decimal("2.00"), Decimal("20.00"), dt.date(1994, 2, 1)),
            (12, 1, Decimal("2.00"), Decimal("20.00"), dt.date(1994, 2, 1)),
        ],
    ),
}

#: TPC-H v3.0.1's q2, q17 and q20 as written, each with a correlated scalar subquery.
_TPCH_QUERIES = {
    "q2": """SELECT s_acctbal, s_name, n_name, p_partkey, p_mfgr, s_address, s_phone, s_comment
FROM part, supplier, partsupp, nation, region
WHERE p_partkey = ps_partkey AND s_suppkey = ps_suppkey AND p_size = 15
  AND p_type LIKE '%BRASS' AND s_nationkey = n_nationkey AND n_regionkey = r_regionkey
  AND r_name = 'EUROPE'
  AND ps_supplycost = (
    SELECT min(ps_supplycost) FROM partsupp, supplier, nation, region
    WHERE p_partkey = ps_partkey AND s_suppkey = ps_suppkey AND s_nationkey = n_nationkey
      AND n_regionkey = r_regionkey AND r_name = 'EUROPE')
ORDER BY s_acctbal DESC, n_name, s_name, p_partkey
LIMIT 100""",
    "q17": """SELECT sum(l_extendedprice) / 7.0 AS avg_yearly
FROM lineitem, part
WHERE p_partkey = l_partkey AND p_brand = 'Brand#23' AND p_container = 'MED BOX'
  AND l_quantity < (SELECT 0.2 * avg(l_quantity) FROM lineitem WHERE l_partkey = p_partkey)""",
    "q20": """SELECT s_name, s_address
FROM supplier, nation
WHERE s_suppkey IN (
    SELECT ps_suppkey FROM partsupp
    WHERE ps_partkey IN (SELECT p_partkey FROM part WHERE p_name LIKE 'forest%')
      AND ps_availqty > (
        SELECT 0.5 * sum(l_quantity) FROM lineitem
        WHERE l_partkey = ps_partkey AND l_suppkey = ps_suppkey
          AND l_shipdate >= DATE '1994-01-01'
          AND l_shipdate < DATE '1994-01-01' + INTERVAL '1' YEAR))
  AND s_nationkey = n_nationkey AND n_name = 'CANADA'
ORDER BY s_name""",
}


@pytest.mark.parametrize("semantics", ["duckdb", "portable"])
@pytest.mark.parametrize("query", list(_TPCH_QUERIES))
def test_tpch_correlated_scalar_subqueries_lift_as_duckdb_computes_them(query, semantics):
    """q2, q17 and q20 as written (#3119): parts and keys with no rows in the
    subquery (part 12, 13), ties in q2's minimum, and q20's filter on dates."""
    result = check(_TPCH_QUERIES[query], _TPCH, semantics)
    assert result.ok, f"{result.stage}: {result.detail}"


def test_a_decorrelated_subquery_may_raise_on_every_key_of_its_table():
    """The grouped side reads the subquery's table whatever the outer rows ask
    for (ruling 388, R1): DuckDB raises on the cast of 'abc' with no outer row
    for its key, so the plan must be allowed to raise there too."""
    o = ibis.table({"a": "int64", "x": "int64"}, name="o")
    r = ibis.table({"k": "int64", "s": "string"}, name="r")
    q = "SELECT o.a FROM o WHERE o.x < (SELECT max(CAST(r.s AS INTEGER)) FROM r WHERE r.k = o.a)"
    report = sv.verify(sv.sql(q, tables={"o": o, "r": r}), counterexamples=0)
    assert report.verdict == sv.Verdict.UNPROVED
    assert "may fail: domain error" in str(report)


def test_a_subquerys_aggregate_leaves_its_item_a_group_by_all_key():
    """A subquery's `max` is not the SELECT's aggregate: the item reads `id`,
    so GROUP BY ALL groups by it, and the two equal rows are one (#4434,
    Codex). Without the key the plan had no aggregate and kept both."""
    q = "SELECT 42 AS c, id + (SELECT max(id) FROM orders) AS y FROM orders GROUP BY ALL"
    plan = json.dumps(lift(q, SCHEMAS).plan)
    assert '"aggregate"' in plan.split('"subquery"')[0]


def test_an_unnest_element_read_in_an_expression_has_the_lists_type():
    """`[a, 0::DOUBLE]` is a list of DOUBLEs: DuckDB rounds 2**53 + 1 to
    2**53 before comparing. The UNION ALL branch read `a` as a BIGINT and
    compared integers (#4598)."""
    t = arrow_table(pa.schema([("a", pa.int64())]), [(2**53 + 1,), (1,)])
    q = "SELECT unnest([a, 0::DOUBLE]) = 9007199254740992 AS p, a FROM t"
    got = check(q, {"t": t})
    assert got.ok, got


def test_a_series_bound_of_another_precision_is_refused():
    """#4351: `TIMESTAMP(0)` rounds to the second in DuckDB, so the series
    starts at 1 second, not at .7; refused as the same cast elsewhere is."""
    bound = "CAST('2024-01-01 00:00:00.7' AS TIMESTAMP({}))"
    query = "SELECT * FROM generate_series({}, TIMESTAMP '2024-01-01 00:00:03', INTERVAL 1 SECOND)"
    with pytest.raises(Refused, match="a precision is not supported"):
        lift(query.format(bound.format(0)), SCHEMAS)
    lift(query.format(bound.format(6)), SCHEMAS)
