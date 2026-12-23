"""A `LIMIT` without `ORDER BY` in the SQL DuckDB runs (DD-27)."""

from __future__ import annotations

import duckdb
import pytest

import sverify as sv


@pytest.mark.parametrize(
    "source",
    [
        "a LEFT JOIN b ON a.k = b.k AND b.w < 0",
        "b RIGHT JOIN a ON a.k = b.k AND b.w < 0",
        "a LEFT JOIN (SELECT * FROM b WHERE w < 0) b ON a.k = b.k",
        "v AS a",
    ],
)
def test_a_bare_limit_holds_where_statistics_empty_a_join_side(source: str) -> None:
    """DuckDB 2.0 drops the LIMIT there (DD-27, #5352): the proved plan gave every
    row of `a`. Only stored tables have the statistics, and `v` hides the join."""
    con = duckdb.connect()
    con.execute("CREATE TABLE a AS SELECT i AS k FROM range(5) r(i)")
    con.execute("CREATE TABLE b AS SELECT i AS k, i AS w FROM range(5) r(i)")
    con.execute("CREATE VIEW v AS SELECT a.k FROM a LEFT JOIN b ON a.k = b.k AND b.w < 0")
    tables = {"a": {"k": "int64"}, "b": {"k": "int64", "w": "int64"}, "v": {"k": "int64"}}
    report = sv.verify(f"SELECT a.k FROM {source} LIMIT 2", tables=tables)
    assert report.verdict is sv.Verdict.PROVED, report
    assert len(con.execute(str(report.to_sql("duckdb"))).fetchall()) == 2
