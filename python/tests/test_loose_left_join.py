"""Where a filter may run (D50's loose plan): a left join's loose form is every
pair of its sides' loose rows and every left row padded with NULLs (D81), so the
issue analysis reads the right columns as nullable whatever the join's condition
(ruling 442), and keeps no fact of the condition (#3993)."""

import duckdb
import ibis
import pytest
from ibis import _

import sverify as sv

pytestmark = pytest.mark.backend("duckdb")

TABLES = {
    "a": ibis.schema({"k": "!int64"}),
    "b": ibis.schema({"k": "!int64", "v": "!int64"}),
    "t": ibis.schema({"x": "!int64"}),
}


def _issues(sql: str) -> list[str]:
    return [str(i) for i in sv.verify(sql, tables=TABLES, ensures=[]).issues]


def _raises_on_duckdb(sql: str) -> None:
    con = duckdb.connect()
    con.execute(
        "create table a (k bigint not null); insert into a values (1);"
        "create table b (k bigint not null, v bigint not null); insert into b values (1, -1);"
        "create table t (x bigint not null)"
    )
    with pytest.raises(duckdb.Error, match="(?i)division by zero"):
        con.execute(sql).fetchall()


def test_a_having_that_empties_the_right_side_keeps_its_zero_divisor() -> None:
    """On `t` empty the `HAVING` leaves no row, the join pads `b.one` with NULL,
    and the divisor is 0. Before ruling 442 the report proved the plan."""
    sql = (
        "SELECT a.k FROM a LEFT JOIN "
        "(SELECT count(*) AS c, 1 AS one FROM t HAVING count(*) > 5) b ON TRUE "
        "WHERE 1 // coalesce(b.one, 0) >= 0"
    )
    assert any("division by zero" in i for i in _issues(sql))
    _raises_on_duckdb(sql)


def test_a_filter_that_empties_the_right_side_keeps_its_zero_divisor() -> None:
    """Fable's FM round 9 example: the join pads `(1)`, since `b`'s one row
    fails `v > 0`."""
    sql = (
        "SELECT a.k FROM a LEFT JOIN (SELECT * FROM b WHERE v > 0) b ON a.k = b.k "
        "WHERE 1 // coalesce(b.v, 0) > 0"
    )
    assert any("division by zero" in i for i in _issues(sql))
    _raises_on_duckdb(sql)


def test_a_scalar_subquery_without_a_filter_stays_never_null() -> None:
    """Ruling 391 stands: a global aggregate has one row, so its scalar
    subquery is never NULL."""
    report = sv.verify(
        "SELECT k, (SELECT count(*) FROM t) AS n FROM a",
        tables=TABLES,
        ensures=[_.n.notnull()],
        counterexamples=0,
    )
    assert report.ensures[0].proved


@pytest.mark.parametrize(
    "right",
    ["SELECT 1 AS y WHERE FALSE", "SELECT count(*) AS y FROM t HAVING FALSE"],
)
def test_a_null_test_on_an_emptied_right_side_keeps_its_branch(right: str) -> None:
    """Ruling 443: the right side's one row is filtered away, so `r.y` is NULL
    and the branch that divides by `b.v` runs. Before ruling 442 the report
    proved the plan; now it needs `b.v` nonzero (a column's precondition) or
    lists the division."""
    sql = (
        f"SELECT b.k FROM b LEFT JOIN ({right}) r ON TRUE "
        "WHERE CASE WHEN r.y IS NULL THEN 1 // b.v ELSE 1 END > 0"
    )
    report = sv.verify(sql, tables=TABLES, ensures=[])
    assert report.verdict == sv.Verdict.UNPROVED
    assert any("division by zero" in str(i) for i in report.issues) or any(
        "v" in n.code for n in report.needs
    )


# D81 (#3993, #4019): the loose reading keeps no fact of a left join's condition.
# Spark runs a left join under a NULL-rejecting filter as an inner join and may
# evaluate the filter on pairs the condition rejects, so the condition guards
# nothing above the join.
D81_TABLES = {
    "a": ibis.schema({"k": "!int64"}),
    "b": ibis.schema({"k": "!int64", "d": "!int64", "s": "!string"}),
}


def _d81_issues(sql: str) -> list[str]:
    report = sv.verify(sql, tables=D81_TABLES, ensures=[], on_inferred="off")
    return [str(i) for i in report.issues]


def test_a_guard_in_a_left_joins_condition_does_not_guard_the_filter_above() -> None:
    """The probe's plan: before D81 the condition's `b.d <> 0` ruled the
    division out, and the report proved it."""
    sql = "SELECT a.k FROM a LEFT JOIN b ON a.k = b.k AND b.d <> 0 WHERE 10 // b.d > 1"
    assert any("division by zero" in i for i in _d81_issues(sql))


def test_a_guard_in_a_left_joins_condition_does_not_guard_a_cast_above() -> None:
    """The probe's cast form: the condition's guard does not reach the cast."""
    sql = "SELECT a.k FROM a LEFT JOIN b ON a.k = b.k AND b.s = '7' WHERE CAST(b.s AS BIGINT) > 1"
    assert any("cast" in i or "domain error" in i for i in _d81_issues(sql))


def test_an_inner_joins_condition_guards_nothing_as_before() -> None:
    """An inner join's loose form was already every pair."""
    sql = "SELECT a.k FROM a JOIN b ON a.k = b.k AND b.d <> 0 WHERE 10 // b.d > 1"
    assert any("division by zero" in i for i in _d81_issues(sql))


def test_ruling_442s_emptied_right_side_lists_the_division() -> None:
    """Ruling 442's plan, by construction now: the padded branch reads `r.y`
    as NULL and the cross branch as a value, so the `CASE` has both branches."""
    sql = (
        "SELECT b.k FROM b LEFT JOIN (SELECT 1 AS y WHERE FALSE) r ON TRUE "
        "WHERE CASE WHEN r.y IS NULL THEN 1 // b.d ELSE 1 END > 0"
    )
    assert any("division by zero" in i for i in _d81_issues(sql))
