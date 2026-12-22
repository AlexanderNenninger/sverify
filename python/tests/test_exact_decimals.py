"""A `Decimal` of a condition keeps its value where Ibis writes or runs it
(#5146, IB-25): Ibis writes a bare one as a `DECIMAL(18, 3)` on DuckDB."""

import json
from decimal import Decimal as D
from typing import Any

import duckdb
import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import odcs
from sverify._context import Stated
from sverify._quarantine import row_failures
from sverify.errors import PreconditionError, UnsupportedError
from sverify.ibis_substrait.numbers import exact_decimals
from sverify.io import StaticSource
from sverify.io._common import condition_sql
from sverify.openlineage import contract_facet
from sverify.report import violating_rows, violations

PRICE = pa.decimal128(12, 4)


def _memtable(values, type_=PRICE):
    return ibis.memtable(pa.table({"h": pa.array(values, type_)}))


def _own_backend(values, type_=PRICE):
    """A table of the user's own Ibis DuckDB connection."""
    con = duckdb.connect()
    con.register("rows", pa.table({"h": pa.array(values, type_)}))
    con.execute("CREATE TABLE t AS SELECT * FROM rows")
    return ibis.duckdb.from_connection(con).table("t")


@pytest.fixture(params=[_memtable, _own_backend], ids=["memtable", "own-backend"])
def table(request):
    return request.param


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
        ([D("-1.1234"), D("-1.1238")], _.h >= D("-1.1234"), 1),
        ([D("1.1234"), D("1.1235")], _.h >= D("1.1234000001"), 1),  # ten decimals
        # Ibis types a product with its column's places: 1.1234² is 1.26202756.
        ([D("1.1234")], _.h * _.h >= D("1.262028"), 1),
        ([D("1.1234")], _.h * _.h >= D("1.262027"), 0),
        ([D("1.1234")], _.h * _.h <= D("1.262027"), 1),
        ([D("3.0000"), D("4.0000")], _.h * _.h >= D("1E+1"), 1),
        # No decimal beside the comparison, and a number below it.
        ([D("4.0000"), D("3.0000")], (_.h * D("1.5")).cast("int64") > 5, 1),
        ([D("4.0000"), D("0.5000")], (_.h > D("1")) == (_.h > 1), 0),
    ],
)
def test_a_check_on_an_ibis_table_reads_the_bound_as_written(table, values, cond, broken):
    assert violations(table(values), cond) == broken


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
def test_a_bound_on_a_column_of_another_type(table, type_, values, bound):
    assert violations(table(values, type_), _.h >= bound) == 1


def test_a_small_number_with_many_digits_keeps_them_all():
    """Ibis writes it with an exponent, which DuckDB reads as a double."""
    small, type_ = D("1.2345678901234567891E-7"), pa.decimal128(38, 26)
    assert violations(_memtable([small, small - D("1E-26")], type_), _.h >= small) == 1


WIDE = D("-3932721618445104956891906963.97218134")


def test_a_negative_number_of_36_digits_keeps_them_all(table):
    """SQLGlot negates it to write it, in Python's 28 digits by default."""
    below = D("-3932721618445104956891906963.97218135")
    rows, type_ = [WIDE, below], pa.decimal128(38, 10)
    assert violations(table(rows, type_), _.h >= WIDE) == 1
    typed = ibis.literal(WIDE, type="decimal(38, 10)")
    assert violations(table(rows, type_), _.h >= typed) == 1


def test_a_negative_number_of_36_digits_is_written_whole():
    schema = ibis.schema({"h": "decimal(38, 10)"})
    assert condition_sql(_.h >= WIDE, schema) == f"h >= CAST({WIDE} AS DECIMAL(36, 8))"
    p: Any = ibis.param(ibis.dtype("decimal(38, 10)"))
    assert str(WIDE) in Stated(p >= WIDE, {p.op(): "param1"}).__name__


@pytest.mark.parametrize(
    ("number", "text"),
    [
        ("158444026813430", "158444026813430"),
        ("-158444026813430", "-158444026813430"),
        ("1500000000", "1.5E+9"),  # read exactly, so the stored text stays
    ],
)
def test_a_whole_number_ending_in_zeros_is_written_as_duckdb_reads_it(number, text):
    """DuckDB reads `1.5844402681343E+14` as a double, 158444026813430.016."""
    written = condition_sql(_.h >= D(number), ibis.schema({"h": "decimal(18, 3)"}))
    assert written == f"h >= CAST({text} AS DECIMAL(18, 3))"
    read = f"SELECT CAST({text} AS DECIMAL(18, 3))"
    assert duckdb.connect().execute(read).fetchall() == [(D(number),)]


def test_the_rows_shown_are_the_rows_counted():
    rows = violating_rows(_memtable([D("1.1234"), D("1.1231")]), _.h >= D("1.1234"))
    assert rows is not None and rows.to_pylist() == [{"h": D("1.1231")}]


def test_quarantine_sets_aside_the_rows_that_break_the_bound():
    """Also on a `sv.connect()` table: the split runs through Ibis."""
    rows = pa.table({"h": pa.array([D("1.1234"), D("1.1231"), D("1")], PRICE)})
    [(name, broken)] = row_failures(sv.connect("duckdb"), rows, [_.h >= D("1.1234")])
    assert broken.to_pylist() == [1, 2] and "1.1234" in name


def test_two_conditions_on_a_parameter_keep_two_labels():
    p: Any = ibis.param(ibis.dtype("decimal(12, 4)"))
    names = [Stated(p >= D(v), {p.op(): "param1"}).__name__ for v in ("1.1234", "1.1231")]
    assert names == [
        "param1 >= CAST(1.1234 AS DECIMAL(5, 4))",
        "param1 >= CAST(1.1231 AS DECIMAL(5, 4))",
    ]


def test_a_transform_refuses_a_row_below_the_bound(table):
    @sv.transform(requires={"t": [_.h >= D("1.1234")]})
    def keep(t):
        return t.select("h")

    keep(table([D("1.1234")]))
    with pytest.raises(PreconditionError, match="1 row"):
        keep(table([D("1.1231")]))


def test_the_exports_state_the_bound_that_was_proved():
    @sv.transform(requires={"t": [_.h <= D("1.1234")]}, ensures=[_.h <= D("1.1234")])
    def keep(t):
        return t.select("h")

    rows = pa.table({"h": pa.array([D("1.1234")], PRICE)})
    node = StaticSource(rows, name="t").pipe(keep)
    exact = "h <= CAST(1.1234 AS DECIMAL(5, 4))"
    assert exact in json.dumps(odcs.export(node))
    facet = contract_facet(node, plan=False)
    assert facet is not None and exact in [e.get("sql") for e in facet["ensures"]]


@pytest.mark.parametrize(
    ("type_", "cond"),
    [
        (PRICE, _.h + D("0.00001") >= 1),
        (PRICE, _.h.fill_null(D("0.00001")) >= 1),
        # 36 digits before the point and four after it are past 38.
        (pa.decimal128(38, 2), _.h >= D("1.1234")),
        (PRICE, _.h >= D("1e-40")),
    ],
)
def test_a_number_ibis_takes_at_no_exact_type_is_refused(type_, cond):
    """Never rounded, and never an engine's own error at the run."""
    with pytest.raises(UnsupportedError) as e:
        violations(_memtable([D("1.10")], type_), cond)
    assert e.value.construct
    assert e.value.hint and str(e.value).endswith(e.value.hint)


@pytest.mark.parametrize(
    ("cond", "sql"),
    [
        (_.h <= D("1.1234"), "h <= CAST(1.1234 AS DECIMAL(5, 4))"),
        (_.h <= D("1.12345"), "h <= CAST(1.12345 AS DECIMAL(6, 5))"),
        (_.h >= D("-1.1234"), "h >= CAST(-1.1234 AS DECIMAL(5, 4))"),
        (_.h * _.h <= D("1.262028"), "(h * h) <= CAST(1.262028 AS DECIMAL(7, 6))"),
        # Ibis writes it as 1.234567890123456789E+18, a double to DuckDB.
        (
            _.h * _.h <= D("1234567890123456789"),
            "(h * h) <= CAST(1234567890123456789 AS DECIMAL(19, 0))",
        ),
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
