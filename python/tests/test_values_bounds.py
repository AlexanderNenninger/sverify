"""The rows of a `VALUES` are written in the plan, so they bound its columns (#5415)."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify.errors import PreconditionError
from sverify.report import violating_rows, violations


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


def fresh(*values):
    """A memtable nothing has run yet, so that Ibis has not registered it."""
    return ibis.memtable(pa.table({"x": pa.array(values, pa.int64())}))


def test_a_condition_in_sql_reads_a_memtable_nothing_has_run():
    """Its check is raw SQL on the memtable's own backend, which registers no memtable by itself."""
    assert violations(fresh(1, 5), '"x" < 3') == 1
    rows = violating_rows(fresh(1, 5), '"x" < 3')
    assert rows is not None and rows.to_pydict() == {"x": [5]}


def test_a_transform_checks_an_inferred_bound_on_a_fresh_memtable():
    double = sv.transform(requires={"t": [_.x >= 0]}, ensures=[_.y >= 0], on_inferred="ignore")(
        lambda t: t.mutate(y=_.x * 2)
    )
    assert double(fresh(1, 5)).to_pyarrow().column("y").to_pylist() == [2, 10]
    with pytest.raises(PreconditionError, match="1 row"):
        double(fresh(2**62 + 5))
