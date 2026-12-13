"""An UNPIVOT row is named as its input declares the column, not as the `IN`
list spells it: DuckDB resolves names without case (#4076)."""

import duckdb
import ibis
import pytest
from ibis import _

import sverify as sv
from sverify.plan_json import Unsupported as Refused

pytestmark = pytest.mark.backend("duckdb")

SALES = {
    "monthly_sales": ibis.schema(
        {"empid": "!int64", "dept": "!string", "Jan": "!int64", "Feb": "!int64"}
    )
}


def _duckdb(sql: str) -> list[tuple]:
    con = duckdb.connect()
    con.execute(
        "create table monthly_sales "
        "(empid bigint not null, dept varchar not null, Jan bigint not null, Feb bigint not null);"
        "insert into monthly_sales values (1, 'x', 10, 20)"
    )
    return con.execute(sql).fetchall()


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM monthly_sales UNPIVOT(sales FOR month IN (jan, feb))",
        "SELECT * FROM (SELECT empid, Jan, Feb FROM monthly_sales) "
        "UNPIVOT(sales FOR month IN (jan, feb))",
        "WITH s AS (SELECT empid, Jan, Feb FROM monthly_sales) "
        "SELECT * FROM s UNPIVOT(sales FOR month IN (JAN, feb))",
    ],
)
def test_the_row_is_named_as_the_input_declares_the_column(sql: str) -> None:
    assert {r[-2] for r in _duckdb(sql)} == {"Jan", "Feb"}
    proved = sv.verify(sql, tables=SALES, ensures=[_.month.isin(["Jan", "Feb"])])
    assert proved.ensures[0].proved
    wrong = sv.verify(sql, tables=SALES, ensures=[_.month.isin(["jan", "feb"])])
    assert not wrong.ensures[0].proved


def test_a_label_names_the_row() -> None:
    sql = "SELECT * FROM monthly_sales UNPIVOT(sales FOR month IN (jan AS 'j', feb AS 'f'))"
    assert {r[-2] for r in _duckdb(sql)} == {"j", "f"}
    assert sv.verify(sql, tables=SALES, ensures=[_.month.isin(["j", "f"])]).ensures[0].proved


def test_an_input_whose_names_cannot_be_read_is_refused() -> None:
    sql = "SELECT * FROM (SELECT * FROM monthly_sales) UNPIVOT(sales FOR month IN (jan, feb))"
    with pytest.raises(Refused, match="UNPIVOT of jan"):
        sv.verify(sql, tables=SALES, ensures=[])
