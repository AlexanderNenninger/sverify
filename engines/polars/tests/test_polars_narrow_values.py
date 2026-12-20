"""A SUM over a virtual table's narrow integer column runs on Polars: the
integers widen to Int64 before the DECIMAL cast (#4359, U31)."""

import pyarrow as pa

import sverify as sv
from sverify.engine import written_plan  # noqa: F401  (the checker writes the plan)


def test_sum_of_a_smallint_values_column() -> None:
    sql = "SELECT SUM(v) AS s FROM (VALUES (CAST(1 AS SMALLINT)), (CAST(2 AS SMALLINT))) AS q(v)"
    report = sv.verify(sql, tables={"t": {"x": "int64"}})
    con = sv.connect()
    con.put("t", pa.table({"x": [1]}))
    assert report.run(con, "polars").column(0).to_pylist() == [3]
