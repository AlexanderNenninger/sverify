"""Where a filter may run (D50's loose plan), a left join's right side may lose
the filter that empties it, so the issue analysis reads its columns as
nullable whatever the join's condition (ruling 442)."""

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
