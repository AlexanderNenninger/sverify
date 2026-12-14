"""How an Arrow table reaches Spark (#4117, ruling 450).

A table of more than `LOCAL_RELATION_BYTES` becomes rows Spark's executors
build, so the optimizer cannot evaluate a projection over it on the driver
(`ConvertToLocalRelation`); a smaller one stays a relation the driver holds.
The caller's session keeps its own threshold."""

import pyarrow as pa
import pytest

from sverify_spark import engine


def _plan(table: pa.Table) -> str:
    frame = engine.arrow_frame(table, engine.session())
    return frame.selectExpr("x + 1 AS y")._jdf.queryExecution().optimizedPlan().toString()


def test_a_large_table_is_not_held_by_the_driver():
    n = engine.LOCAL_RELATION_BYTES // 8 + 1
    big = pa.table({"x": pa.array(range(n), pa.int64())})
    assert big.nbytes > engine.LOCAL_RELATION_BYTES
    plan = _plan(big)
    assert "LocalRelation" not in plan, plan
    rows = engine.arrow_frame(big, engine.session()).selectExpr("count(*)", "sum(x)").collect()
    assert tuple(rows[0]) == (n, n * (n - 1) // 2)


KEY = "spark.sql.execution.arrow.localRelationThreshold"


def test_a_small_table_stays_on_the_driver():
    plan = _plan(pa.table({"x": pa.array([1, 2, 3], pa.int64())}))
    assert "LocalRelation" in plan, plan


def test_the_caller_s_threshold_is_restored(monkeypatch):
    """A threshold the caller set survives the hand-off, also when it raises."""
    spark = engine.session()
    small = pa.table({"x": pa.array([1], pa.int64())})
    with engine.setting(spark, KEY, "7MB"):
        engine.arrow_frame(small, spark)
        assert spark.conf.get(KEY) == "7MB"

        def fail(*args, **kwargs):
            raise RuntimeError("createDataFrame failed")

        monkeypatch.setattr(spark, "createDataFrame", fail)
        with pytest.raises(RuntimeError, match="createDataFrame failed"):
            engine.arrow_frame(small, spark)
        assert spark.conf.get(KEY) == "7MB"
