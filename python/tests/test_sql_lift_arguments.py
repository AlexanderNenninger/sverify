"""The guard over SQLGlot's arguments (`sverify.sql_lift.arguments`): the lift reads
each argument of a node it accepts, or refuses the query. A clause that hangs on a
node where nothing looks was lost, and the plan proved (#5329, #5376)."""

from __future__ import annotations

import json
import sys

import duckdb
import ibis
import pyarrow as pa
import pytest
import sqlglot.expressions as sge

from _repo import ROOT, needs_repo
from _sql_lift import SCHEMAS
from sverify.plan_json import Unsupported as Refused
from sverify.sql_lift.arguments import ARGUMENTS, unread_argument
from sverify_dev.lift import check
from sverify_duckdb.sql import lift_duckdb as lift


def test_every_node_type_the_lift_has_a_rule_for_is_listed() -> None:
    """A type with a rule and no entry would lose its arguments unseen."""
    import sverify.sql_lift  # noqa: F401 - its modules register the rules

    ruled = {
        node.__name__
        for name, module in list(sys.modules.items())
        if name.startswith("sverify.sql_lift")
        for table in vars(module).values()
        if isinstance(table, dict)
        for node in table
        if isinstance(node, type) and issubclass(node, sge.Expr)
    }
    assert len(ruled) > 100
    assert ruled <= ARGUMENTS.keys()


@pytest.mark.parametrize("name", sorted(ARGUMENTS))
def test_an_argument_that_is_not_listed_is_refused(name: str) -> None:
    """Each argument SQLGlot declares is on the list or refused where it is set;
    the list names none that SQLGlot doesn't know."""
    node = getattr(sge, name)
    assert ARGUMENTS[name] <= set(node.arg_types)
    for argument in [*node.arg_types, "from_a_later_sqlglot"]:
        found = unread_argument(node(**{argument: sge.Literal.number(1)}))
        assert found == (None if argument in ARGUMENTS[name] else argument)


@pytest.mark.parametrize(
    ("query", "says"),
    [
        # #5376, #5377: each was proved with other rows than DuckDB's.
        ("SELECT count(*) AS n FROM (VALUES (1, 2)) v(a, b) PIVOT (sum(b) FOR a IN (1))", "PIVOT"),
        (
            "SELECT count(*) AS n FROM (VALUES (1, 2)) v(a, b) UNPIVOT (x FOR k IN (a, b))",
            "UNPIVOT",
        ),
        ("SELECT max(CAST(name AS ENUM('b', 'a'))) AS r FROM customers", "a cast to an ENUM"),
        ("SELECT id FROM orders ORDER BY name::ENUM('b', 'a') LIMIT 1", "a cast to an ENUM"),
        # #5362: these ended in an AssertionError.
        ("SELECT count(*) AS n FROM (PIVOT orders ON id USING sum(qty)) x", "PIVOT in parentheses"),
        ("SELECT count(*) AS n FROM (SUMMARIZE orders) x", "SUMMARIZE in parentheses"),
        ("SELECT count(*) AS n FROM (DESCRIBE orders) x", "DESCRIBE in parentheses"),
        # DuckDB rejects these; the lift read past the argument.
        ("SELECT string_agg(name, ',', 'z') AS r FROM customers", "ON OVERFLOW"),
        ("SELECT ceil(price, 1) AS r FROM orders", "DECIMALS"),
        ("SELECT rank(id) OVER (ORDER BY id) AS r FROM orders", "ranking function"),
        # A join on FROM's own subquery, which the message about parentheses didn't fit.
        ("FROM (SELECT id FROM orders) o JOIN customers c ON true", "starts with FROM"),
        # A constant after VALUES and TABLE too (#5336).
        ("WITH q AS (VALUES (1), (2) ORDER BY +1 DESC LIMIT 1) SELECT * FROM q", "the plus"),
        ("SELECT * FROM (TABLE orders ORDER BY +2 LIMIT 1) r", "the plus"),
        # An interval in a constant (#6743): these ended in a TypeError.
        ("SELECT 1 AS n FROM (VALUES (INTERVAL 3 DAY)) v(c)", "interval in a VALUES list"),
        ("SELECT n FROM (VALUES (2, INTERVAL 1 MONTH), (1, NULL)) v(n, c)", "interval in a VALUES"),
        ("SELECT n FROM (VALUES (1, [INTERVAL 3 DAY])) v(n, c)", "interval in a VALUES list"),
        ("SELECT len([INTERVAL 3 DAY]) AS n", "in a list constant"),
        ("SELECT list_contains([INTERVAL 1 DAY], INTERVAL 24 HOUR) AS r", "in a list constant"),
    ],
)
def test_what_the_guard_found_is_refused(query: str, says: str) -> None:
    with pytest.raises(Refused, match=says):
        lift(query, SCHEMAS)


def test_a_list_of_one_scalar_subquery_is_read() -> None:
    """SQLGlot flags it, to tell it from `ARRAY(SELECT …)`, the list of every row."""
    result = check("SELECT [(SELECT a FROM u ORDER BY d LIMIT 1)] AS r", FORMS)
    assert result.ok, result.detail
    with pytest.raises(Refused):
        lift("SELECT ARRAY(SELECT id FROM orders) AS r", SCHEMAS)


@pytest.mark.parametrize(
    "sql",
    [
        'SELECT a, count(*) AS n FROM t GROUP BY GROUPING SETS (("a"), (a))',
        'SELECT "A" AS k, b, count(*) AS n FROM t GROUP BY GROUPING SETS ((a, b), ("A"))',
        'SELECT t.a AS k, count(*) AS n FROM t GROUP BY GROUPING SETS (("T".a), (t.a))',
        'SELECT a, count(*) AS n FROM t GROUP BY ROLLUP ("A", a)',
        "SELECT count(*) AS n FROM t GROUP BY ROLLUP (coalesce(b, 'k'), coalesce(\"b\", 'k'))",
        'SELECT "a", GROUPING("A") AS g, count(*) AS n FROM t GROUP BY CUBE (a)',
        'SELECT "a" + 1 AS r, count(*) AS n FROM t GROUP BY a + 1 HAVING count("b") > 0',
    ],
)
def test_quotes_make_no_second_column(sql: str) -> None:
    """DuckDB reads `"A"`, `"a"` and `a` as one name (#5382)."""
    result = check(sql, FORMS)
    assert result.ok, result.detail


#: Stars over a table, a join, a CTE and derived tables, `zz` no column of any.
STARS = [
    "SELECT * {} FROM t",
    "SELECT t.* {} FROM t",
    "SELECT t.* {}, d FROM t JOIN u ON t.a = u.a",
    "SELECT * {} FROM t JOIN u USING (a)",
    "SELECT * {} FROM t SEMI JOIN u USING (a)",
    "WITH q AS (SELECT a, b FROM t) SELECT * {} FROM q",
    "WITH q AS (SELECT * {} FROM t) SELECT a FROM q",
    "SELECT * {} FROM (SELECT a, b AS z FROM t) q",
    "SELECT * {} FROM t QUALIFY row_number() OVER (ORDER BY c) = 1",
    "SELECT a AS zz, * {} FROM t",
    # The list around the query names its output `zz`, not the star's columns.
    "SELECT zz FROM (SELECT * {} FROM t) q(zz, y, x)",
    "WITH q(zz, y, x) AS (SELECT * {} FROM t UNION ALL SELECT * FROM t) SELECT zz FROM q",
]


def _runs(sql: str) -> bool:
    with duckdb.connect() as con:
        for name, table in FORMS.items():
            con.register(name, table)
        try:
            con.execute(sql)
        except duckdb.Error:
            return False
    return True


def _refused(sql: str, says: str) -> None:
    with pytest.raises(Refused, match=says):
        lift(sql, {n: ibis.Schema.from_pyarrow(t.schema) for n, t in FORMS.items()})


@pytest.mark.parametrize("names", ["EXCLUDE (zz)", "REPLACE (0 AS zz)", "RENAME (zz AS y)"])
@pytest.mark.parametrize("star", STARS)
def test_a_name_the_star_does_not_give_is_refused(star: str, names: str) -> None:
    """It was ignored, so a misspelt column stayed in the output (#5408). DuckDB
    rejects it, but in a RENAME, which changes nothing there."""
    sql = star.format(names)
    assert _runs(sql) == names.startswith("RENAME")
    _refused(sql, "gives no column zz")


@pytest.mark.parametrize(
    ("sql", "says"),
    [
        ("SELECT * EXCLUDE (bb) FROM t", "no column bb; check the name; did you mean 'b'"),
        ("SELECT t.* EXCLUDE (d) FROM t JOIN u ON t.a = u.a", "no column d"),
        ("SELECT * EXCLUDE (a) FROM (SELECT * EXCLUDE (a) FROM t) q", "no column a"),
        ("SELECT t.* EXCLUDE (u.a) FROM t JOIN u ON t.a = u.a", "no column u.a; check the name"),
        ("SELECT * EXCLUDE (z.a) FROM t", "no column z.a; check the name"),
        ("SELECT * EXCLUDE (a, A) FROM t", "lists A twice"),
        ("SELECT * EXCLUDE (a) REPLACE (1 AS a) FROM t", "lists a twice"),
        ("SELECT * EXCLUDE (t.a) REPLACE (1 AS a) FROM t", "lists a twice"),
        ("SELECT * EXCLUDE (a, t.a) FROM t", "lists a twice"),
        ("SELECT * EXCLUDE (a) RENAME (a AS z) FROM t", "lists a twice"),
        ("SELECT * REPLACE (1 AS a) RENAME (t.a AS z) FROM t", "lists a twice"),
    ],
)
def test_a_stars_list_names_its_columns_once(sql: str, says: str) -> None:
    assert not _runs(sql)
    _refused(sql, says)


@pytest.mark.parametrize("join", ["JOIN u", "LEFT JOIN u", "FULL JOIN u"])
@pytest.mark.parametrize("names", ["u.a AS z", "t.a AS z, u.a AS y", "u.a AS z, a AS y"])
def test_a_rename_of_the_right_sides_key_is_refused(join: str, names: str) -> None:
    """DuckDB gives the key as `t.a` and passes over the `RENAME` of `u.a` (#5550)."""
    sql = f"SELECT * RENAME ({names}) FROM t {join} USING (a)"
    assert _runs(sql)
    _refused(sql, r"the \* gives the join's key a as t.a, and DuckDB renames nothing")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * RENAME (a AS z) FROM t JOIN u USING (a)",
        "SELECT * RENAME (t.a AS z) FROM t FULL JOIN u USING (a)",
        "SELECT * EXCLUDE (t.a) RENAME (u.a AS z) FROM t JOIN u USING (a)",
        'SELECT * EXCLUDE ("A") FROM t',
        "SELECT * EXCLUDE (t.a, b) FROM t JOIN u ON t.a = u.a",
        "SELECT * EXCLUDE (t.a, u.a) FROM t JOIN u ON t.a = u.a",
        "SELECT * EXCLUDE (u.a) RENAME (t.a AS z) FROM t JOIN u ON t.a = u.a",
        "SELECT * EXCLUDE (a) FROM t LEFT JOIN u USING (a)",
        "SELECT * EXCLUDE (z) FROM t q(z, y, x)",
        "SELECT * EXCLUDE (b) FROM t QUALIFY row_number() OVER (ORDER BY c) = 1",
        "SELECT * EXCLUDE (a) REPLACE (c + 1 AS c) FROM t",
        "SELECT t.* RENAME (a AS k), d FROM t JOIN u ON t.a = u.a",
        # A key on a CTE that isn't recursive says nothing in DuckDB.
        "WITH q(a) USING KEY (a) AS (SELECT a FROM t) SELECT a FROM q",
        "SELECT y FROM (SELECT * EXCLUDE (a) FROM t) q(y, x)",
        "WITH q(y, x) AS (SELECT * EXCLUDE (a) FROM t) SELECT y FROM q",
        "WITH q(y, x) AS (SELECT b, c FROM t UNION SELECT * EXCLUDE (a) FROM t) SELECT x FROM q",
        "SELECT x FROM (SELECT * REPLACE (c + 1 AS c) FROM t) q(z, y, x)",
        "SELECT * EXCLUDE (t.a) FROM t LEFT JOIN u USING (a)",
        "SELECT x.* EXCLUDE (x.a) FROM t x JOIN u ON x.a = u.a",
    ],
)
def test_a_stars_list_of_its_columns_is_read(sql: str) -> None:
    result = check(sql, FORMS)
    assert result.ok, result.detail


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT b, count(CASE WHEN a < (SELECT max(d) FROM u) THEN 1 END) AS n FROM t GROUP BY b",
        "SELECT sum(a + (SELECT min(d) FROM u)) AS n, max((SELECT min(d) FROM u)) AS m FROM t",
        "SELECT b, count(a) FILTER (WHERE a < (SELECT max(d) FROM u)) AS n FROM t GROUP BY b",
        "SELECT b, count(CASE WHEN a IN (SELECT a FROM u) THEN 1 END) AS n FROM t GROUP BY b",
        "SELECT a < (SELECT min(d) FROM u) AS k, count(*) AS n FROM t GROUP BY 1",
        "SELECT b, sum(CASE WHEN a > (SELECT min(d) FROM u) THEN c END) AS n "
        "FROM t GROUP BY ROLLUP (b)",
    ],
)
def test_an_aggregate_reads_a_subquery(sql: str) -> None:
    """In its argument, its FILTER and its keys: a subquery's aggregate is its own, and
    the plan computes it below the grouping (#5549)."""
    result = check(sql, FORMS)
    assert result.ok, result.detail


def test_equal_subqueries_of_an_aggregate_are_computed_once() -> None:
    top = "(SELECT max(d) FROM u)"
    sql = (
        f"SELECT count(CASE WHEN a < {top} THEN 1 END) AS n, "
        f"sum(CASE WHEN a > {top} THEN a END) AS m FROM t"
    )
    plan = lift(sql, {n: ibis.Schema.from_pyarrow(t.schema) for n, t in FORMS.items()}).plan
    assert str(plan).count("'subquery'") == 1


#: L3's tables: a tie, a NULL in each column and no order.
FORMS = {
    "t": pa.table(
        {
            "a": pa.array([1, 2, 2, 3, None, 5], pa.int32()),
            "b": ["x", "y", "x", None, "z", "y"],
            "c": pa.array([10, 20, 30, 40, 50, None], pa.int64()),
        }
    ),
    "u": pa.table(
        {
            "a": pa.array([2, 3, 3, 7, None], pa.int32()),
            "d": pa.array([5, 1, 4, 2, 9], pa.int64()),
            "e": ["y", "x", "q", None, "z"],
        }
    ),
}


def _forms() -> list[tuple[str, str]]:
    path = ROOT / "python/tests/sql_lift_forms.json"
    pinned = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    return [(outcome, query) for outcome, queries in pinned.items() for query in queries]


@needs_repo
@pytest.mark.parametrize(("outcome", "query"), _forms())
def test_a_form_of_the_random_search_keeps_its_outcome(outcome: str, query: str) -> None:
    """Forms a random search and its neighbours turned up while clauses were lost:
    DuckDB's rows (`same`), or refused. One that changes either way is looked at."""
    result = check(query, FORMS)
    assert result.stage == {"same": "agree", "refused": "lift"}[outcome], result.detail
