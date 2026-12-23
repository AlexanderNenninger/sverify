"""A Spark Connect frame resolves its views when it runs, so a run's views
live as long as its frames (#4492, Y8, Y9)."""

import os
import subprocess
import sys
import textwrap

import pytest

pytestmark = pytest.mark.backend("spark")

SCRIPT = textwrap.dedent(
    """
    import gc, ibis, pyarrow as pa
    from pyspark.sql import SparkSession
    from sverify.engine import connect, plan_json, put_table, written_plan
    from sverify_spark import engine
    from sverify_spark.dialect import SPARK_CONF

    builder = SparkSession.builder.remote("local[2]")
    for key, value in SPARK_CONF.items():
        builder = builder.config(key, value)
    spark = builder.getOrCreate()
    T = ibis.table({"i": "!int64"}, name="t")
    con = connect("duckdb")
    put_table(con, "t", pa.table({"i": [0]}))
    plan = written_plan(plan_json(con, T.select("i")))

    def views():
        return sum(t.name.startswith("__sverify_") for t in spark.catalog.listTables())

    # The frame, and one derived from it, outlive the run and the table.
    df = engine.run_df(plan, {"t": pa.table({"i": [1]})}, spark).filter("i > 0")
    gc.collect()
    engine.run(plan, {"t": pa.table({"i": [2]})}, spark)
    assert [r["i"] for r in df.collect()] == [1]
    for n in range(5):
        assert engine.run(plan, {"t": pa.table({"i": [n]})}, spark)["i"].to_pylist() == [n]
    del df
    gc.collect()
    engine.run(plan, {"t": pa.table({"i": [9]})}, spark)
    assert views() <= 2, views()
    print("ok")
    """
)


def test_views_on_spark_connect() -> None:
    pytest.importorskip("grpc")
    pytest.importorskip("grpc_status")
    env = {k: v for k, v in os.environ.items() if k not in ("SPARK_REMOTE", "PYSPARK_GATEWAY_PORT")}
    env.pop("PYSPARK_GATEWAY_SECRET", None)
    env["PYTHONPATH"] = os.pathsep.join(p for p in sys.path if p)
    out = subprocess.run(
        [sys.executable, "-c", SCRIPT], capture_output=True, text=True, env=env, timeout=600
    )
    assert out.stdout.strip().endswith("ok"), out.stderr[-4000:]
