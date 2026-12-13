"""A column alias list on a base table, `FROM t AS p(a, b)` (#3773): the
names rename the table's columns by position, as DuckDB does, and a
postcondition reads the renamed columns."""

import pytest

import sverify as sv
from _sql_lift import TABLES
from sverify.errors import UnsupportedError
from sverify_dev.lift import check

pytestmark = pytest.mark.backend("duckdb")

PAYMENTS = {"payments": {"id": "BIGINT NOT NULL", "cents": "INTEGER"}}


@pytest.mark.parametrize("semantics", ["portable", "duckdb"])
@pytest.mark.parametrize(
    "sql",
    [
        "SELECT id FROM payments AS p(cents, id)",
        "SELECT p.id FROM payments AS p(cents, id)",
        "SELECT * FROM payments AS p(cents, id)",
        "SELECT id FROM payments p(cents, id) WHERE cents > 0",
    ],
)
def test_the_renamed_column_is_the_one_read(sql, semantics):
    """`id` is the table's `cents` under the alias list, and may be NULL."""
    report = sv.verify(
        sql,
        tables=PAYMENTS,
        ensures=["id IS NOT NULL"],
        semantics=semantics,
        counterexamples=0,
    )
    assert not report.ensures[0].portable, sql


def test_the_kept_name_still_proves():
    report = sv.verify(
        "SELECT cents FROM payments AS p(cents, id)",
        tables=PAYMENTS,
        ensures=["cents IS NOT NULL"],
        counterexamples=0,
    )
    assert report.ensures[0].portable


@pytest.mark.parametrize(
    "query",
    [
        "SELECT a, b FROM customers AS c(a, b) ORDER BY a NULLS FIRST, b",
        "SELECT c.b FROM customers c(b, a) WHERE c.a = 'eu' ORDER BY c.b",
        "SELECT * FROM customers AS c(who) ORDER BY who NULLS FIRST, region",
        "SELECT o.k, c.n FROM orders AS o(k, n) JOIN customers c(n) ON c.n = o.n ORDER BY o.k",
    ],
)
def test_renamed_columns_evaluate_as_duckdb_does(query):
    # Fewer names than columns rename the first ones; the rest keep theirs.
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


def test_more_names_than_columns_are_refused():
    with pytest.raises(UnsupportedError, match="names 3 columns"):
        sv.verify("SELECT * FROM payments AS p(a, b, c)", tables=PAYMENTS)
