"""Spark's runs over a session they share (#4492, Y8 to Y10): a run reads
the tables it was given, not another run's views; a session whose settings
the written SQL assumes otherwise is refused."""

import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify._scan import Scan
from sverify.engine import connect, plan_json, put_table, run_plan, written_plan
from sverify.errors import EngineSettingsError
from sverify_spark import engine as spark_engine

pytestmark = pytest.mark.backend("spark")

T = ibis.table({"i": "!int64"}, name="t")


def plan_over(table: pa.Table, expr=None):
    con = connect()
    put_table(con, "t", table)
    return con, written_plan(plan_json(con, T.select("i") if expr is None else expr))


def ints(out: pa.Table) -> list[int]:
    return sorted(out["i"].to_pylist())


def test_a_run_started_during_another_reads_its_own_table(spark, monkeypatch):
    """Y9: two runs on one session each read the table they were given, also
    when the second runs between the first's registering and parsing."""
    con1, plan = plan_over(pa.table({"i": [1]}))
    con2, _ = plan_over(pa.table({"i": [2]}))
    parse, inner = spark_engine.parse_sql, []

    def interleaved(session, sql):
        if not inner:
            inner.append(None)
            inner[0] = ints(run_plan(con2, plan, spark))
        return parse(session, sql)

    monkeypatch.setattr(spark_engine, "parse_sql", interleaved)
    assert ints(run_plan(con1, plan, spark)) == [1]
    assert inner == [[2]]


def test_a_view_replaced_between_runs_is_not_read(spark):
    """Y8: a table the session already holds is read from the view its own
    run registered, not from one another run put under the same name."""
    t = pa.table({"i": [1]})
    con, plan = plan_over(t)
    assert ints(run_plan(con, plan, spark)) == [1]
    for name in [f"__sverify_{i}" for i in range(3)]:
        spark.createDataFrame([(99,)], "i BIGINT").createOrReplaceTempView(name)
    assert ints(run_plan(con, plan, spark)) == [1]


def test_a_scan_is_read_again_after_its_files_change(spark, tmp_path):
    """Y8: the same `Scan` over a file written again reads the new rows."""
    f = tmp_path / "f.parquet"
    schema = pa.schema([pa.field("i", pa.int64(), nullable=False)])
    pq.write_table(pa.table({"i": [1]}, schema), f)
    con = connect()
    put_table(con, "t", Scan((str(f),), schema))
    plan = written_plan(plan_json(con, T.select("i")))
    assert ints(run_plan(con, plan, spark)) == [1]
    f2 = tmp_path / "g.parquet"
    pq.write_table(pa.table({"i": [2]}, schema), f2)
    f.unlink()
    f2.rename(f)
    assert ints(run_plan(con, plan, spark)) == [2]


def test_a_session_with_other_settings_is_refused(spark):
    """Y10: the written SQL assumes ANSI mode; a session without it is refused
    where `run_plan` takes it, not run."""
    other = spark.newSession()
    other.conf.set("spark.sql.ansi.enabled", "false")
    con, plan = plan_over(pa.table({"i": [1]}))
    with pytest.raises(EngineSettingsError, match="ansi.enabled"):
        run_plan(con, plan, other)


def test_the_catalog_does_not_grow_with_fresh_tables(spark, tmp_path):
    """A view lasts as long as its Arrow table; a run's other views go at once."""

    def views() -> int:
        return sum(t.name.startswith("__sverify_") for t in spark.catalog.listTables())

    _, plan = plan_over(pa.table({"i": [0]}))
    spark_engine.run(plan, {"t": pa.table({"i": [0]})}, spark)
    before = views()
    for n in range(5):
        assert ints(spark_engine.run(plan, {"t": pa.table({"i": [n]})}, spark)) == [n]
    assert views() <= before + 1
    f = tmp_path / "f.parquet"
    schema = pa.schema([pa.field("i", pa.int64(), nullable=False)])
    pq.write_table(pa.table({"i": [7]}, schema), f)
    kept = views()
    df = spark_engine.run_df(plan, {"t": Scan((str(f),), schema)}, spark)
    assert views() <= kept
    assert [r["i"] for r in df.collect()] == [7]
