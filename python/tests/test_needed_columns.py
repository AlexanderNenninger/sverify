"""The writer writes only the columns something reads (#2821).

`needed_columns` prunes each relation's `SELECT` to the columns above it read.
These tests write the same plans with and without it
(`sql.core._base.PRUNE_COLUMNS`) and run both on DuckDB: the rows are the
same, as a multiset, or in order where the query orders them, and a plan that
raises raises either way. The queries are the nightly fuzzer's (joins of every
kind, set operations, `DISTINCT`, `ORDER BY` with `LIMIT`, aggregates), and a
fixed set for windows, filtered aggregates, correlated subqueries and emits.
"""

from __future__ import annotations

import collections
from typing import Any

import duckdb
import ibis
import pytest
from hypothesis import HealthCheck, assume, given, settings

from _repo import needs_repo
from sverify.engine import written_plan
from sverify.errors import UnsupportedError
from sverify.sql.core import _base
from sverify_dev import fuzz

pytestmark = needs_repo

#: What the fuzzer's queries leave out.
EXTRA = (
    "SELECT i, ROW_NUMBER() OVER (PARTITION BY s ORDER BY j, i) AS n FROM t",
    "SELECT s, SUM(j) OVER (PARTITION BY s) AS w, d FROM t",
    "SELECT s, COUNT(*) FILTER (WHERE j > 0) AS c, MAX(i) FILTER (WHERE b) AS m FROM t GROUP BY s",
    "SELECT i, s FROM t WHERE EXISTS (SELECT 1 FROM u WHERE u.k = t.i)",
    "SELECT i, s FROM t WHERE NOT EXISTS (SELECT 1 FROM u WHERE u.k = t.j AND u.v = t.s)",
    "SELECT i FROM t WHERE j IN (SELECT k FROM u WHERE v IS NOT NULL)",
    "SELECT s, i FROM (SELECT i, j, s, d FROM t) AS q WHERE j > 0",
    "SELECT DISTINCT s FROM (SELECT i, s, j FROM t ORDER BY j LIMIT 3) AS q",
    "SELECT v, i FROM t JOIN u ON t.i = u.k ORDER BY v, i",
    "SELECT x FROM (SELECT i AS x, s FROM t UNION ALL SELECT k, v FROM u"
    " UNION ALL SELECT j, s FROM t) AS q",
    # Sorted by columns the output leaves out: a top-N sorts its rows again (TPC-DS q36).
    "SELECT i, s FROM t ORDER BY j DESC, d, i LIMIT 3",
    "SELECT s FROM t ORDER BY j, i, s",
    "SELECT s, n FROM (SELECT s, i, RANK() OVER (PARTITION BY s ORDER BY j) AS n FROM t) AS q"
    " ORDER BY i, n LIMIT 4",
    "SELECT s, ROW_NUMBER() OVER (ORDER BY s) AS n"
    " FROM (SELECT s, i FROM t ORDER BY j, i LIMIT 3) AS q",
    "SELECT string_agg(s, ',') AS a FROM (SELECT s FROM t ORDER BY j, i LIMIT 3) AS q",
)


def _db(s: fuzz.Session) -> duckdb.DuckDBPyConnection:
    """The session's tables as DuckDB tables, with the `rowid` a written plan
    reads for its rows' order (an Arrow view has none)."""
    db = duckdb.connect()
    for name, table in s.con._arrow.items():
        db.register("arrow", table)
        db.execute(f'CREATE TABLE "{name}" AS SELECT * FROM arrow')
        db.unregister("arrow")
    return db


def _run(db: duckdb.DuckDBPyConnection, plan: str, prune: bool) -> tuple[str, Any]:
    _base.PRUNE_COLUMNS = prune
    try:
        sql = _base.to_sql(written_plan(plan), "duckdb")
    finally:
        _base.PRUNE_COLUMNS = True
    try:
        return "rows", db.sql(sql).fetchall()
    except Exception as e:  # noqa: BLE001 - a raise must raise either way
        return "raise", type(e).__name__


def _same(query: str, ordered: bool, tables: dict) -> None:
    s = fuzz.Session(tables)
    try:
        plan = s.plan(query)
        # The writer may refuse a step the model does not cover yet (#27).
        written_plan(plan)
    except (fuzz.Refused, UnsupportedError):
        assume(False)
        return
    db = _db(s)
    pruned, full = _run(db, plan, True), _run(db, plan, False)
    assert "Binder" not in str(pruned[1]), (query, pruned)
    assert pruned[0] == full[0], (query, pruned, full)
    if pruned[0] == "raise":
        assert pruned[1] == full[1], (query, pruned, full)
    if pruned[0] == "rows":
        a, b = pruned[1], full[1]
        if ordered:
            assert [fuzz._key(r) for r in a] == [fuzz._key(r) for r in b], query
        else:
            key = lambda rs: collections.Counter(tuple(map(fuzz._key, r)) for r in rs)  # noqa: E731
            assert key(a) == key(b), query


@settings(deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much])
@given(q=fuzz.queries(), t=fuzz.rows_of("t"), u=fuzz.rows_of("u"))
def test_pruned_sql_gives_the_same_rows_on_fuzzed_queries(q, t, u):
    _same(q.sql, q.ordered, {"t": t, "u": u})


@pytest.mark.parametrize("query", EXTRA)
@settings(deadline=None, max_examples=10, suppress_health_check=[HealthCheck.too_slow])
@given(t=fuzz.rows_of("t"), u=fuzz.rows_of("u"))
def test_pruned_sql_gives_the_same_rows_on_windows_filters_and_subqueries(query, t, u):
    _same(query, "ORDER BY" in query and "LIMIT" not in query, {"t": t, "u": u})


def test_a_wide_read_writes_only_the_columns_read():
    """A read of 50 columns under a projection of one writes that column."""
    s = fuzz.Session({})
    s.con.create("w", ibis.schema({f"c{i}": "int64" for i in range(50)}), [])
    plan = s.plan("SELECT c7 + 1 AS x FROM w WHERE c3 > 0")
    sql = _base.to_sql(written_plan(plan), "duckdb")
    _base.PRUNE_COLUMNS = False
    try:
        full = _base.to_sql(written_plan(plan), "duckdb")
    finally:
        _base.PRUNE_COLUMNS = True
    assert '"c7"' in sql and '"c3"' in sql and '"c20"' not in sql
    assert '"c20"' in full and len(sql) < len(full) / 3


def test_a_wide_virtual_table_writes_only_the_columns_read():
    """An inlined table (a memtable's `VALUES`) is pruned as a read is, with
    the same rows: Ibis's `describe` of one has two assumed sites per column,
    each over the table (#2821)."""
    import sverify as sv
    from sverify.engine import connect

    t = ibis.memtable({f"col_{i}": [i, -i] for i in range(40)})
    report = sv.verify(t.filter(t.col_3 > 0).select("col_7"), on_inferred="warn")
    con = connect()
    sql, pruned = report.to_sql("duckdb"), report.run(con, "duckdb")
    _base.PRUNE_COLUMNS = False
    try:
        full_sql, full = report.to_sql("duckdb"), report.run(con, "duckdb")
    finally:
        _base.PRUNE_COLUMNS = True
    assert pruned.equals(full)
    assert '"c20"' in full_sql and '"c20"' not in sql
