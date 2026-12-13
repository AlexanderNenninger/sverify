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
        "SELECT * FROM (SELECT empid, Jan AS Jan, Feb AS Feb FROM monthly_sales) "
        "UNPIVOT(sales FOR month IN (jan, feb))",
        "WITH s AS (SELECT empid, jan AS Jan, feb AS Feb FROM monthly_sales) "
        "SELECT * FROM s UNPIVOT(sales FOR month IN (JAN, feb))",
        # A select without an alias over one source: DuckDB spells the column as the source
        # declares it, not as the select spells it.
        "SELECT * FROM (SELECT empid, jan, feb FROM monthly_sales) "
        "UNPIVOT(sales FOR month IN (jan, feb))",
        "SELECT * FROM (SELECT monthly_sales.jan, monthly_sales.feb FROM monthly_sales) "
        "UNPIVOT(sales FOR month IN (jan, feb))",
        "WITH s AS (SELECT jan, feb FROM monthly_sales) "
        "SELECT * FROM (SELECT JAN, FEB FROM s) UNPIVOT(sales FOR month IN (jan, feb))",
        # A CTE that shadows the table it reads (dbt's staging shape): in its own body the
        # name is the table's.
        "WITH monthly_sales AS (SELECT empid, jan, feb FROM monthly_sales) "
        "SELECT * FROM monthly_sales UNPIVOT(sales FOR month IN (jan, feb))",
        # The coverage target's shape (relations: UNPIVOT).
        "SELECT empid, month, sales FROM (SELECT empid, jan, Feb FROM monthly_sales) "
        "UNPIVOT (sales FOR month IN (jan, feb))",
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


def test_an_alias_names_the_column_as_written() -> None:
    sql = (
        "SELECT * FROM (SELECT empid, Jan AS jan, Feb AS feb FROM monthly_sales) "
        "UNPIVOT(sales FOR month IN (JAN, FEB))"
    )
    assert {r[-2] for r in _duckdb(sql)} == {"jan", "feb"}
    assert sv.verify(sql, tables=SALES, ensures=[_.month.isin(["jan", "feb"])]).ensures[0].proved


@pytest.mark.parametrize(
    "sql",
    [
        # A `*`: the names are not read.
        "SELECT * FROM (SELECT * FROM monthly_sales) UNPIVOT(sales FOR month IN (jan, feb))",
        # A select without an alias over a join: its source is not read.
        "SELECT * FROM (SELECT a.empid, a.jan, b.feb FROM monthly_sales a "
        "JOIN monthly_sales b ON a.empid = b.empid) UNPIVOT(sales FOR month IN (jan, feb))",
        # Two CTEs named `s`: DuckDB takes the innermost in scope (`jAN`).
        "WITH s AS (SELECT Jan AS Jan, Feb AS Feb FROM monthly_sales) SELECT * FROM "
        "(WITH s AS (SELECT Jan AS jAN, Feb AS fEB FROM monthly_sales) "
        "SELECT * FROM s UNPIVOT(sales FOR month IN (jan, feb)))",
        # A CTE of the table's name in another branch: out of scope, DuckDB reads the table.
        "SELECT * FROM monthly_sales UNPIVOT(sales FOR month IN (jan, feb)) UNION ALL "
        "(WITH monthly_sales AS (SELECT empid, dept, Jan AS jan, Feb AS feb FROM monthly_sales) "
        "SELECT empid, dept, 'x', 0 FROM monthly_sales)",
        # A recursive WITH: not read.
        "WITH RECURSIVE s AS (SELECT empid, Jan AS jAN, Feb AS fEB FROM monthly_sales) "
        "SELECT * FROM s UNPIVOT(sales FOR month IN (jan, feb))",
    ],
)
def test_an_input_whose_names_cannot_be_read_is_refused(sql: str) -> None:
    assert {r[-2] for r in _duckdb(sql)} != {"jan", "feb"}
    with pytest.raises(Refused, match="UNPIVOT of jan"):
        sv.verify(sql, tables=SALES, ensures=[])
