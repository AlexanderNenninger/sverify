"""#609, D21: a constant subexpression that raises raises for the whole plan.
Polars evaluates a constant `when` branch once for the query, so it raises on
any data, an empty frame included, whichever branch the rows take
(polars-raising-constant, ruling 303); a raise that depends on no data needs
no precondition. DuckDB 2.0.0 raised too, folding a `CASE`'s constant
conditions when it planned the query (DD-7, fixed in 2.0.1). The reference
counts every such constant as raising, and no precondition rules it out."""

from __future__ import annotations

import functools

import duckdb
import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.engine import connect, put_table, run_plan, substrait_json, written_plan
from sverify.report import CONSTANT_HINT

#: These tests are about inferred preconditions: assume them, as before
#: `on_inferred` (#655); `test_on_inferred.py` tests the default.
verify = functools.partial(sv.verify, on_inferred="ignore")


T = ibis.table({"x": "int64"}, name="t")
LATER_WHEN = "SELECT CASE WHEN x > 0 THEN 1 WHEN 1 // 0 = 1 THEN 2 END AS v FROM t"


@pytest.mark.parametrize(
    "sql",
    [
        LATER_WHEN,
        # Stricter than DuckDB, which does not fold a constant ELSE or WHERE.
        "SELECT CASE WHEN x > 0 THEN 1 ELSE 1 // 0 END AS v FROM t",
        "SELECT x FROM t WHERE 1 // 0 = 1",
    ],
)
def test_a_constant_that_raises_is_reported_whatever_the_preconditions(sql):
    report = verify(sql, tables={"t": T}, requires={"t": ["x > 0"]})
    assert report.verdict == sv.Verdict.UNPROVED
    [issue] = report.errors
    assert issue.kind == "division by zero" and issue.constant
    assert issue.hint == CONSTANT_HINT
    assert not report._guard_free


def test_a_constant_without_an_error_is_nothing():
    report = verify("SELECT x + 6 // 3 AS v FROM t", tables={"t": T})
    assert report.verdict == sv.Verdict.PROVED and report.errors == []


@pytest.mark.parametrize("rows", [[], [5, 7]])
def test_duckdb_raises_on_the_issues_query_on_any_data(rows):
    """The probe of #609: every row takes the first branch, or there are no
    rows, and DuckDB below 2.0.1 still raises (DD-7)."""
    t = pa.table({"x": pa.array(rows, pa.int64())})
    native = duckdb.connect()
    native.register("t", t)
    con = connect()
    put_table(con, "t", t)
    plan = written_plan(substrait_json(con, LATER_WHEN, "portable"))
    if tuple(map(int, duckdb.__version__.split(".")[:3])) < (2, 0, 1):
        with pytest.raises(Exception, match="(?i)division by zero"):
            native.sql(LATER_WHEN).fetchall()
        with pytest.raises(Exception, match="(?i)division by zero"):
            run_plan(con, plan, "duckdb")
    else:
        # DD-7 is fixed upstream in 2.0.1: the `CASE` is lazy. The portable semantics still raises
        # (D21), so a plan with such a constant is never verified.
        assert native.sql(LATER_WHEN).fetchall() == [(1,)] * len(rows)
        assert len(run_plan(con, plan, "duckdb").to_pylist()) == len(rows)


def test_an_integer_cast_of_a_constant_string_is_refused():
    """`CAST('a' AS INTEGER) = 1` in a later `WHEN` (DD-7): the checker refuses
    the plan outright."""
    sql = "SELECT CASE WHEN x > 0 THEN 1 WHEN CAST('a' AS INTEGER) = 1 THEN 2 END AS v FROM t"
    with pytest.raises(ValueError, match="cannot cast"):
        verify(sql, tables={"t": T})


def test_a_constant_that_raises_in_a_lambdas_body_is_reported_too():
    """K5 of ruling 100: `Expr.constIssues` read a lambda's list and not its body, so a raising
    constant under a guard that no row passes was proved."""
    xs = ibis.table({"id": "int64", "xs": "array<int64>"}, name="t")
    zero = ibis.literal(0, "int64")
    body = xs.xs.map(lambda e: e + (1 // zero))  # type: ignore[operator]
    guarded = xs.select(r=ibis.ifelse(xs.id > 5, body, None))
    report = verify(guarded, requires=[ibis._.id < 0])
    assert report.verdict == sv.Verdict.UNPROVED
    assert "division by zero" in [i.kind for i in report.errors]
