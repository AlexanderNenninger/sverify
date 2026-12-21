"""Windows Spark runs without an ORDER BY, and the variance over a frame
(#2540), against DuckDB, the oracle."""

import math

import ibis
import pyarrow as pa
import pytest

from _oracle import engine_rows, written
from sverify.engine import run_plan
from sverify.errors import UnsupportedError

#: A frame of the row and its neighbours in `k`.
NEAR = ibis.window(group_by="k", order_by="i", preceding=1, following=1)
T = ibis.table({"k": "string", "q": "int64", "x": "float64", "i": "!int64"}, name="t")
ROWS = pa.table(
    {
        "k": ["a", "a", "b", "a", None, "b", "c"],
        "q": [1, None, 5, -3, 7, 2, None],
        "x": [1.5, 3.25, None, -2.0, 0.5, 8.0, 4.0],
        "i": [0, 1, 2, 3, 4, 5, 6],
    }
)


def both(spark, expr) -> list[list[tuple]]:
    """DuckDB's rows and Spark's, in the order of `i`."""
    return engine_rows({"t": ROWS}, expr, ("duckdb", spark), key=lambda r: r[3])


@pytest.mark.parametrize(
    "build",
    [lambda: T.q.sum().over(group_by="k"),
     lambda: (T.q * 2).sum().over(group_by="k"),
     lambda: T.q.count().over(group_by="k")],
)  # fmt: skip
def test_an_aggregate_over_the_whole_partition_needs_no_order(spark, build):
    duck, got = both(spark, T.mutate(o=build()))
    assert got == duck


@pytest.mark.parametrize(
    "build",
    [lambda: T.x.std().over(group_by="k"),
     lambda: T.x.var(how="pop").over(group_by="k"),
     lambda: T.x.var(how="pop").over(ibis.window(order_by="i", preceding=2, following=0)),
     lambda: T.x.std(how="pop").over(NEAR)],
)  # fmt: skip
def test_the_variance_over_a_frame_is_duckdbs(spark, build):
    """Spark's own `VAR_*` and `STDDEV_*` (spark-var-stddev), clamped as
    DuckDB's are: equal up to rounding, NULL for no values or a sample of one."""
    duck, got = both(spark, T.mutate(o=build()))
    assert [r[:4] for r in got] == [r[:4] for r in duck]
    for g, d in zip(got, duck, strict=True):
        assert (g[4] is None) == (d[4] is None)
        if d[4] is not None:
            assert math.isclose(g[4], d[4], rel_tol=1e-12, abs_tol=1e-12)


def test_row_number_without_an_order_stays_refused(spark):
    con, plan = written({"t": ROWS}, T.mutate(o=ibis.row_number().over(group_by="k")))
    with pytest.raises(UnsupportedError, match="ORDER BY"):
        run_plan(con, plan, spark, tie_free=False)


@pytest.mark.parametrize(
    ("dtype", "spark_type", "rows", "preceding", "following"),
    [("int8", "TINYINT", [-128, 0, 127, None], 0, 128),
     ("int8", "TINYINT", [-128, 0, 127, None], 128, 0),
     ("int32", "INT", [-(2**31), 0, 2**31 - 1, None], 0, 2**31),
     ("int8", "TINYINT", [-1, 0, 5], 2**63 - 1, 0)],
)  # fmt: skip
def test_a_range_offset_past_a_narrow_key_runs_as_in_duckdb(
    spark, dtype, spark_type, rows, preceding, following
):
    """Spark computes a RANGE bound in the key's own type: an offset past it
    raises CAST_OVERFLOW on every input, and an edge row overflows where the
    plan's bound does not (spark-range-offset-cast). The writer orders by the
    key as a BIGINT, where any plan's offset fits, and agrees with DuckDB over
    a table whose column has the narrow type."""
    import json

    from sverify.sql import dialect_of, to_sql

    t = ibis.table({"r": dtype, "i": "!int64"}, name="t")
    data = pa.table({"r": pa.array(rows, getattr(pa, dtype)()), "i": range(len(rows))})
    w = ibis.range_window(preceding=preceding, following=following, order_by="r")
    expr = t.mutate(n=t.i.count().over(w))
    con, plan = written({"t": data}, expr)
    duck = sorted(run_plan(con, plan, "duckdb").to_pylist(), key=lambda r: r["i"])
    values = ", ".join(f"({'NULL' if r is None else r}, {i})" for i, r in enumerate(rows))
    spark.sql(
        f"SELECT CAST(r AS {spark_type}) AS r, CAST(i AS BIGINT) AS i "
        f"FROM VALUES {values} AS v(r, i)"
    ).createOrReplaceTempView("t")
    got = spark.sql(to_sql(json.loads(plan), dialect_of("spark"), deterministic=True)).collect()
    assert sorted((r.asDict() for r in got), key=lambda r: r["i"]) == duck


def test_a_bigint_range_key_overflows_where_duckdb_does(spark):
    """A BIGINT key stays a BIGINT: the bound below its minimum overflows on
    Spark at the row DuckDB raises on, and nowhere else."""
    t = ibis.table({"r": "int64", "i": "!int64"}, name="t")
    w = ibis.range_window(preceding=1, following=0, order_by="r")
    expr = t.mutate(n=t.i.count().over(w))
    edge = pa.table({"r": [-(2**63), 0], "i": [0, 1]})
    for e in ("duckdb", spark):
        con, plan = written({"t": edge}, expr)
        with pytest.raises(Exception, match="(?i)overflow"):
            run_plan(con, plan, e)
    inner = pa.table({"r": [-(2**63) + 1, 0, 2**63 - 1], "i": [0, 1, 2]})
    duck, got = engine_rows({"t": inner}, expr, ("duckdb", spark), key=lambda r: r[1])
    assert got == duck
