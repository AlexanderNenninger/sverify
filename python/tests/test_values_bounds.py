"""The rows of a `VALUES` are written in the plan, so they bound its columns (#5415)."""

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.report import violations


def check(query, **contract):
    """The report of a query that reads no table."""
    return sv.verify(query, dialect="duckdb", tables={}, **contract)


PROVED = {
    "range": "SELECT r + 100 AS j FROM range(100) t(r)",
    "values": "SELECT r + 100 AS j FROM (VALUES (0), (1)) t(r)",
    "a NULL row": "SELECT r + 100 AS j FROM (VALUES (0), (NULL), (1)) t(r)",
    "each column its own": "SELECT a + 1 AS j, b FROM (VALUES (1, 2147483647), (2, 5)) t(a, b)",
}


@pytest.mark.parametrize("name", PROVED)
def test_arithmetic_over_written_rows_is_proved(name):
    assert check(PROVED[name]).verdict == sv.Verdict.PROVED


@pytest.mark.parametrize("rows", ["(2147483647)", "(1), (2147483647), (2)"])
def test_a_row_that_overflows_is_reported(rows):
    """One row at the largest INT is enough, wherever it stands."""
    query = f"SELECT r + CAST(1 AS INTEGER) AS j FROM (VALUES {rows}) t(r)"
    assert check(query).verdict != sv.Verdict.PROVED


def test_a_null_row_keeps_the_column_nullable():
    query = "SELECT r FROM (VALUES (0), (NULL)) t(r)"
    assert check(query, ensures=["r IS NOT NULL"]).verdict != sv.Verdict.PROVED
    query = "SELECT r FROM (VALUES (0), (1)) t(r)"
    assert check(query, ensures=["r IS NOT NULL", "r <= 1"]).verdict == sv.Verdict.PROVED


def test_an_ibis_memtable_is_bounded_by_its_rows():
    t = ibis.memtable({"i": [0, 1, 2]})
    assert sv.verify(t.select(j=t.i + 100)).verdict == sv.Verdict.PROVED


def test_a_condition_in_sql_counts_the_rows_of_a_memtable_nobody_has_run():
    """Its check is raw SQL, which doesn't register a memtable by itself."""
    table = ibis.memtable(pa.table({"x": pa.array([1, 5], pa.int64())}))
    assert violations(table, '"x" < 3') == 1
