"""Columns an equality ties together are one column for keys (#694).

An inner join's output rows satisfy its condition, so after
`JOIN customers c ON c.customer_id = p.customer_id` the two copies of
`customer_id` are equal on every row: a key on one is a key on the other, and
a window ordered by either one is ordered by the key (`KeyOn.eqVariants`). A
filter's equality does the same. A left join's unmatched rows have NULL in the
right side's copy, so there the copies differ.
"""

import ibis
import pytest

import sverify as sv

TABLES = {
    "orders": ibis.schema({"order_id": "int64", "customer_id": "int64", "amount": "int64"}),
    "customers": ibis.schema({"customer_id": "int64", "name": "string"}),
}
REQUIRES = {
    "orders": ["customer_id IS NOT NULL", sv.unique("order_id")],
    "customers": ["customer_id IS NOT NULL", sv.unique("customer_id")],
}
PER_CUSTOMER = (
    "(SELECT customer_id, count(*) AS n, sum(amount) AS revenue FROM orders GROUP BY customer_id)"
)


def _verify(sql, ensures):
    return sv.verify(sql, tables=TABLES, requires=REQUIRES, ensures=ensures)


@pytest.mark.parametrize("side", ["p", "c"])
def test_a_key_survives_from_either_copy_of_the_join_column(side):
    sql = (
        f"SELECT {side}.customer_id, c.name FROM {PER_CUSTOMER} p "
        "JOIN customers c ON c.customer_id = p.customer_id"
    )
    report = _verify(sql, [sv.unique("customer_id")])
    assert report.verdict == sv.Verdict.PROVED_WITH_CHECKS, str(report)


def test_a_rank_broken_by_the_other_copy_is_determined():
    sql = (
        "SELECT c.customer_id, c.name, p.revenue, "
        "rank() OVER (ORDER BY p.revenue DESC, c.customer_id) AS revenue_rank "
        f"FROM {PER_CUSTOMER} p JOIN customers c ON c.customer_id = p.customer_id"
    )
    report = _verify(sql, [sv.unique("customer_id"), "revenue_rank >= 1"])
    assert report.deterministic, str(report)
    assert report.verdict == sv.Verdict.PROVED_WITH_CHECKS, str(report)


def test_a_filters_equality_ties_the_columns():
    sql = "SELECT o2.order_id AS id FROM orders o, orders o2 WHERE o.order_id = o2.order_id"
    report = _verify(sql, [sv.unique("id")])
    assert report.verdict == sv.Verdict.PROVED, str(report)


def test_a_left_joins_right_copy_is_no_key():
    sql = (
        f"SELECT c.customer_id FROM {PER_CUSTOMER} p "
        "LEFT JOIN customers c ON c.customer_id = p.customer_id"
    )
    assert _verify(sql, [sv.unique("customer_id")]).verdict == sv.Verdict.UNPROVED


DEDUP = (
    "WITH s AS (SELECT id, {number} AS r FROM t) SELECT id FROM s WHERE r = 1",
    "row_number() OVER (PARTITION BY id ORDER BY n DESC)",
)


def _dedup(number, dialect="duckdb", requires=(), first="r = 1", semantics="portable"):
    sql = DEDUP[0].format(number=number.format(DEDUP[1])).replace("r = 1", first)
    return sv.verify(
        sql,
        dialect=dialect,
        semantics=semantics,
        tables={"t": {"id": "int64", "n": "int64"}},
        requires={"t": list(requires)},
        ensures=[sv.unique("id")],
    )


@pytest.mark.parametrize(
    ("dialect", "number", "first"),
    [
        ("spark", "{}", "r = 1"),  # an INT on Spark: the lift casts it
        ("duckdb", "{}", "r = 1"),
        ("duckdb", "CAST({} AS BIGINT)", "r = 1"),
        ("duckdb", "CAST({} AS INT)", "r = 1"),
        ("duckdb", "CAST({} AS INT) - 1", "r = 0"),
    ],
)
def test_a_deduplication_is_unique_under_a_cast_to_int(dialect, number, first):
    """At most 1000 rows, so the number fits an INT and the cast keeps it (#5299)."""
    report = _dedup(number, dialect, [sv.max_rows(1000)], first)
    assert report.verdict == sv.Verdict.PROVED, str(report)


@pytest.mark.parametrize(
    ("dialect", "number", "requires"),
    [
        ("spark", "{}", []),
        ("spark", "{}", [sv.max_rows(2**31)]),
        ("duckdb", "CAST({} AS INT)", []),
        ("duckdb", "CAST({} AS INT)", [sv.max_rows(2**31)]),
        ("duckdb", "CAST({} AS TINYINT)", [sv.max_rows(1000)]),
    ],
)
def test_a_number_that_may_not_fit_its_cast_is_no_key(dialect, number, requires):
    """Past the type the cast raises, and two such rows are both NULL in the model."""
    report = _dedup(number, dialect, requires)
    assert not report.ensures[0].proved, str(report)


@pytest.mark.parametrize(("engine", "number"), [("spark", "{}"), ("duckdb", "CAST({} AS INT)")])
def test_a_deduplication_is_unique_under_the_engines_own_profile(engine, number):
    """As sverify-dbt verifies a model (`keys_sound_profile`)."""
    pytest.importorskip(f"sverify_{engine}")
    report = _dedup(number, engine, [sv.max_rows(1000)], semantics=engine)
    assert report.verdict == sv.Verdict.PROVED, str(report)
    assert report.meaning is not None and report.meaning.semantics == engine
    assert report.meaning.verdict == sv.Verdict.PROVED and not report.meaning.open
    assert not _dedup(number, engine, semantics=engine).ensures[0].proved
