"""A `Decimal` of a condition keeps its value where Ibis writes or runs it
(#5146, IB-25): Ibis writes a bare one as a `DECIMAL(18, 3)` on DuckDB."""

from decimal import Decimal as D

import ibis
import pyarrow as pa
import pytest
from ibis import _

from sverify.conditions import exact_decimals
from sverify.errors import UnsupportedError
from sverify.io._common import condition_sql
from sverify.report import violating_rows, violations

PRICE = pa.decimal128(12, 4)


def _table(values, type_=PRICE):
    return ibis.memtable(pa.table({"h": pa.array(values, type_)}))


@pytest.mark.parametrize(
    ("values", "cond", "broken"),
    [
        ([D("1.1234"), D("1.1231")], _.h >= D("1.1234"), 1),
        ([D("1.1234"), D("1.1235")], _.h <= D("1.1234"), 1),
        ([D("1.1234"), D("1.1230")], _.h == D("1.1234"), 1),
        ([D("1.1234"), D("1.1230")], _.h.isin([D("1.1234"), D("7")]), 1),
        # Finer than the column, which is widened.
        ([D("1.1234"), D("1.1235")], _.h >= D("1.12345"), 1),
        ([D("1.1233"), D("2.0006"), D("2.0007")], _.h.between(D("1.1234"), D("2.00065")), 2),
        ([D("1.1234"), None], _.h >= D("1.1234"), 1),
        ([D("1.1234"), D("1.1231")], _.h + D("0.0001") >= D("1.1235"), 1),
    ],
)
def test_a_check_on_an_ibis_table_reads_the_bound_as_written(values, cond, broken):
    assert violations(_table(values), cond) == broken


@pytest.mark.parametrize(
    ("type_", "values", "bound"),
    [
        (pa.float64(), [1.1234, 1.1231], D("1.1234")),
        (pa.int64(), [2, 1], D("1.0001")),
        (
            pa.decimal128(38, 4),
            [D("9999999999999999999999.1234"), D("9999999999999999999999.1230")],
            D("9999999999999999999999.1234"),
        ),
    ],
)
def test_a_bound_on_a_column_of_another_type(type_, values, bound):
    assert violations(_table(values, type_), _.h >= bound) == 1


def test_the_rows_shown_are_the_rows_counted():
    rows = violating_rows(_table([D("1.1234"), D("1.1231")]), _.h >= D("1.1234"))
    assert rows is not None and rows.to_pylist() == [{"h": D("1.1231")}]


def test_a_number_ibis_takes_at_no_exact_type_is_refused():
    with pytest.raises(UnsupportedError, match="rounded") as e:
        violations(_table([D("1.1234")]), _.h + D("0.00001") >= 1)
    assert e.value.hint and "ibis.literal" in e.value.hint
    assert str(e.value).endswith(e.value.hint)


@pytest.mark.parametrize(
    ("cond", "sql"),
    [
        (_.h <= D("1.1234"), "h <= CAST(1.1234 AS DECIMAL(5, 4))"),
        (_.h <= D("1.12345"), "CAST(h AS DECIMAL(13, 5)) <= CAST(1.12345 AS DECIMAL(6, 5))"),
        # What DuckDB's default type holds keeps the text sinks have stored.
        (_.h <= D("1.1"), "h <= CAST(1.1 AS DECIMAL(18, 3))"),
        (_.h <= 100, "h <= 100"),
    ],
)
def test_a_condition_written_as_sql_keeps_the_bound(cond, sql):
    """The ODCS export, the OpenLineage facet and a sink's contract."""
    assert condition_sql(cond, ibis.schema({"h": "decimal(12, 4)"})) == sql


@pytest.mark.parametrize("dialect", ["mysql", "trino", "postgres", "snowflake"])
def test_each_dialect_writes_the_number_at_a_type_that_holds_it(dialect):
    t = ibis.table({"h": "decimal(12, 4)"}, name="t")
    assert "DECIMAL(5, 4)" in ibis.to_sql(exact_decimals(t.h >= D("1.1234")), dialect=dialect)
