"""Sorts, semi/anti/outer joins, `IN` subqueries and `DISTINCT` set operations.

* Lean's semantics (`Rel.eval`) agrees with DuckDB on random tables,
  including NULLs: as bags, and for sorts also in the order of the sort keys
  (ties may come out either way).
* `FULL OUTER JOIN`, `IN (subquery)` and `IS NOT DISTINCT FROM` are parser
  rewrites (trusted code); these tests check them.
* Contracts and runtime errors carry through the new operators, and sorted
  views are maintained incrementally.
"""

import json

import ibis
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from sverify._lean_eval import inline_tables, lean_values
from sverify.engine import connect, substrait_json
from sverify.incremental import IncrementalView
from sverify.io import Changes
from sverify.testing import canonical, duckdb_sql

T = ibis.schema({"a": "int64", "b": "int64"})
U = ibis.schema({"a": "int64", "s": "string"})

small = st.one_of(st.none(), st.integers(-2, 3))
t_rows = st.lists(st.tuples(small, small), max_size=7)
u_rows = st.lists(st.tuples(small, st.sampled_from(["x", "y", None])), max_size=5)

BAGS = [
    "SELECT * FROM t SEMI JOIN u ON t.a = u.a",
    "SELECT * FROM t ANTI JOIN u ON t.a = u.a",
    "SELECT * FROM t SEMI JOIN u ON t.b < u.a",
    "SELECT * FROM u SEMI JOIN t ON t.a = u.a",
    # `u.a` takes an alias: the lift refuses two output columns named `a`.
    "SELECT t.*, u.a AS ua, u.s FROM t FULL OUTER JOIN u ON t.a = u.a",
    "SELECT t.*, u.a AS ua, u.s FROM t FULL OUTER JOIN u ON t.a = u.a AND t.b > 0",
    "SELECT * FROM t WHERE a IN (SELECT a FROM u) AND b > 0",
    "SELECT * FROM t WHERE b IN (SELECT a FROM u WHERE s = 'x')",
    "SELECT DISTINCT a FROM t",
    "SELECT DISTINCT * FROM t",
    "SELECT a FROM t UNION SELECT a FROM u",
    "SELECT a FROM t INTERSECT SELECT a FROM u",
    "SELECT a FROM t EXCEPT SELECT a FROM u",
    "SELECT a, b FROM t ORDER BY a DESC NULLS FIRST, b",
]


def both(sql: str, t: list, u: list) -> tuple[list, list]:
    con = connect()
    con.create("t", T, t)
    con.create("u", U, u)
    out = duckdb_sql(con, sql)
    expected = list(zip(*(c.to_pylist() for c in out.columns), strict=True))
    plan = inline_tables(json.loads(substrait_json(con, sql, semantics="duckdb")), {"t": t, "u": u})
    return lean_values(json.dumps(plan)), expected


@pytest.mark.slow
@pytest.mark.parametrize("sql", BAGS)
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(t=t_rows, u=u_rows)
def test_bags_match_duckdb(sql, t, u):
    got, expected = both(sql, t, u)
    assert canonical(got) == canonical(expected)


SORTS = [
    ("SELECT a, b FROM t ORDER BY a", 1),
    ("SELECT a, b FROM t ORDER BY a DESC, b NULLS FIRST", 2),
    ("SELECT b, a FROM t ORDER BY b DESC NULLS LAST LIMIT 3", 1),
    ("SELECT a, b FROM t ORDER BY a NULLS FIRST, b DESC LIMIT 4 OFFSET 1", 2),
]


@pytest.mark.parametrize(("sql", "keys"), SORTS)
@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(t=t_rows)
def test_sort_keys_come_out_in_order(sql, keys, t):
    got, expected = both(sql, t, [])
    # Ties may come out in either order, but the sort keys may not.
    assert [r[:keys] for r in got] == [r[:keys] for r in expected]
    if "LIMIT" not in sql:
        assert canonical(got) == canonical(expected)


t = ibis.table(T, name="t")
u = ibis.table(U, name="u")


def test_contracts_through_new_operators():
    expr = (
        t.filter(t.a > 0)
        .semi_join(u, t.a == u.a)
        .order_by(t.b.desc())
        .select("a")
        .distinct()
        .union(t.filter(t.a > 5).select("a"), distinct=True)
    )
    report = sv.verify(expr, ensures=[_.a > 0])
    assert report.verdict == sv.Verdict.PROVED, str(report)


def test_semi_join_condition_issues_are_reported():
    report = sv.verify(t.semi_join(u, (t.b // u.a) == 1), on_inferred="off")
    assert {i.kind for i in report.errors} == {"division by zero", "overflow"}


def test_distinct_rows_are_a_key():
    # After `DISTINCT`, `ROW_NUMBER` over all columns has no ties.
    report = sv.verify(t.distinct().mutate(n=ibis.row_number().over(order_by=["a", "b"])))
    assert report.verdict == sv.Verdict.PROVED, str(report)


@settings(max_examples=30, deadline=None)
@given(rows=t_rows, more=t_rows)
def test_sorted_views_are_maintained(rows, more):
    con = connect()
    con.create("t", T, rows)
    view = IncrementalView(con, t.filter(t.a > 0).order_by(t.b), "v")
    view.apply({"t": Changes(inserts=more, deletes=[])})
    assert view.rows() == view.recompute()
