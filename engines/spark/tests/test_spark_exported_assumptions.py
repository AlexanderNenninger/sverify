"""SQL from `Report.to_sql` on Spark, on a row that breaks what the report assumes (#6944)."""

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify.errors import PreconditionError

T = ibis.table({"id": "!int64", "f": "float64", "x": "!float64"}, name="t")
TABLE = pa.table({"id": [1], "f": pa.array([None], pa.float64()), "x": [1e300]})


def test_spark_returns_the_row_that_a_run_refuses(spark, tmp_path) -> None:
    """Spark doesn't compute the right side of `<` beside a NULL, so the SQL's own check of
    the product doesn't run: the comment says so, and doesn't get in a statement's way."""
    import pyarrow.parquet as pq

    report = sv.verify(
        T.select("id", q=T.f < T.x * 1e10),
        requires={"t": [_.x.between(-1e301, 1e301), _.f.isnull() | _.f.between(-1.0, 1.0)]},
        ensures=[_.id.notnull()],
    )
    assert report.assumed
    con = sv.connect("duckdb")
    con.create("t", T.schema(), [tuple(r.values()) for r in TABLE.to_pylist()])
    with pytest.raises(PreconditionError, match="assumed"):
        report.run(con, "spark")
    sql = report.to_sql("spark")
    assert sql.startswith("-- the proof holds where ") and "(over t)" in sql.splitlines()[0]
    pq.write_table(TABLE, tmp_path / "t.parquet")
    spark.read.parquet(str(tmp_path / "t.parquet")).createOrReplaceTempView("t")
    spark.sql(f"CREATE OR REPLACE TEMPORARY VIEW exported AS {sql}")
    assert [tuple(r) for r in spark.sql("SELECT * FROM exported").collect()] == [(1, None)]
