"""The rows of a `VALUES` are written in the plan, so they bound its columns (#5415)."""

import ibis
import pytest

import sverify as sv

PROVED = {
    "range": "SELECT r + 100 AS j FROM range(100) t(r)",
    "values": "SELECT r + 100 AS j FROM (VALUES (0), (1)) t(r)",
    "a NULL row": "SELECT r + 100 AS j FROM (VALUES (0), (NULL), (1)) t(r)",
    "each column its own": "SELECT a + 1 AS j, b FROM (VALUES (1, 2147483647), (2, 5)) t(a, b)",
}


@pytest.mark.parametrize("name", PROVED)
def test_arithmetic_over_written_rows_is_proved(name):
    assert sv.verify(sv.sql(PROVED[name])).verdict == sv.Verdict.PROVED


@pytest.mark.parametrize("rows", ["(2147483647)", "(1), (2147483647), (2)"])
def test_a_row_that_overflows_is_reported(rows):
    """One row at the largest INT is enough, wherever it stands."""
    query = sv.sql(f"SELECT r + CAST(1 AS INTEGER) AS j FROM (VALUES {rows}) t(r)")
    assert sv.verify(query).verdict != sv.Verdict.PROVED


def test_a_null_row_keeps_the_column_nullable():
    query = sv.sql("SELECT r FROM (VALUES (0), (NULL)) t(r)")
    assert sv.verify(query, ensures=["r IS NOT NULL"]).verdict != sv.Verdict.PROVED
    query = sv.sql("SELECT r FROM (VALUES (0), (1)) t(r)")
    assert sv.verify(query, ensures=["r IS NOT NULL", "r <= 1"]).verdict == sv.Verdict.PROVED


def test_an_ibis_memtable_is_bounded_by_its_rows():
    t = ibis.memtable({"i": [0, 1, 2]})
    assert sv.verify(t.select(j=t.i + 100)).verdict == sv.Verdict.PROVED
