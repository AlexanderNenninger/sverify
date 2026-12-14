"""A time of day (TIME) on Spark (#2540, F287): with `spark.sql.timeType.enabled`,
which sverify's session sets, against DuckDB, the oracle; and a session
without it, where a plan with a TIME is refused before the run and a plan
without one runs as before (spark-time-type)."""

import datetime as dt
import warnings

import ibis
import pyarrow as pa
import pytest

from sverify.engine import connect, plan_json, put_table, run_plan, written_plan
from sverify.errors import UnsupportedError
from sverify_spark.engine import TIME_TYPE

T = ibis.table({"i": "!int64", "ts": "timestamp"}, name="t")
TS = [
    dt.datetime(2024, 1, 2, 3, 4, 5, 123456),
    dt.datetime(2024, 6, 1, 0, 0),
    dt.datetime(2024, 6, 1, 0, 0, 0, 1),
    dt.datetime(2024, 6, 1, 23, 30),
    dt.datetime(9999, 12, 31, 23, 59, 59, 999999),
    None,
]
ROWS = pa.table({"i": list(range(len(TS))), "ts": pa.array(TS, pa.timestamp("us"))})
TOD = T.ts.time()


def plan_of(expr) -> tuple:
    con = connect()
    put_table(con, "t", ROWS)
    return con, written_plan(plan_json(con, expr))


def rows(con, plan, engine) -> list[tuple]:
    out = run_plan(con, plan, engine, tie_free=False).to_pylist()
    return sorted((tuple(r.values()) for r in out), key=lambda r: r[0])


@pytest.mark.parametrize(
    "build",
    [lambda: T.select("i", o=TOD),
     lambda: T.select("i", h=TOD.hour(), m=TOD.minute(), s=TOD.second(), ms=TOD.millisecond(),
                      us=TOD.microsecond()),
     lambda: T.select("i", o=ibis.time("12:00:00") > TOD),
     lambda: T.select("i", o=TOD + ibis.interval(hours=1)),
     lambda: T.select("i", o=TOD + ibis.interval(microseconds=1)),
     lambda: T.select("i", h=TOD.truncate("h"), m=TOD.truncate("m"), s=TOD.truncate("s"),
                      ms=TOD.truncate("ms"))],
)  # fmt: skip
def test_a_time_of_day_is_duckdbs(spark, build):
    """Parts and the wrap past midnight in integer microseconds, where Spark's
    own `TIME + INTERVAL` raises (spark-time-type)."""
    con, plan = plan_of(build())
    assert rows(con, plan, spark) == rows(con, plan, "duckdb")


def test_a_time_column_reads_from_arrow(spark):
    """An Arrow `time64[us]` column is a `TIME` on Spark, microseconds kept."""
    times = [dt.time(0, 0), dt.time(0, 0, 0, 1), dt.time(23, 59, 59, 999999), None]
    table = pa.table({"i": [0, 1, 2, 3], "t": pa.array(times, pa.time64("us"))})
    con = connect()
    put_table(con, "a", table)
    a = ibis.table({"i": "!int64", "t": "time"}, name="a")
    plan = written_plan(plan_json(con, a.select("i", o=a.t + ibis.interval(hours=1))))
    assert rows(con, plan, spark) == rows(con, plan, "duckdb")


def test_without_the_setting_a_time_is_refused_and_the_rest_runs(spark):
    con, plan = plan_of(T.select("i", o=TOD))
    _, plain = plan_of(T.select("i", y=T.ts.year()))
    old = spark.conf.get(TIME_TYPE)
    spark.conf.set(TIME_TYPE, "false")
    try:
        with pytest.raises(UnsupportedError, match=r'spark\.conf\.set\("spark\.sql\.timeType'):
            run_plan(con, plan, spark, tie_free=False)
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            assert rows(con, plain, spark) == rows(con, plain, "duckdb")
    finally:
        spark.conf.set(TIME_TYPE, old)


@pytest.mark.parametrize("fmt", ["%%", "x", ""])
def test_a_format_without_a_field_is_null_for_a_null_timestamp(spark, fmt):
    """The writer renders a format that reads no field as its text, kept NULL for a NULL
    timestamp (#2837)."""
    con, plan = plan_of(T.select("i", s=T.ts.strftime(fmt)))
    want = [(i, None if TS[i] is None else fmt.replace("%%", "%")) for i in range(len(TS))]
    assert rows(con, plan, spark) == rows(con, plan, "duckdb") == want


@pytest.mark.parametrize(("ts", "x"), [(775806, 2**63 - 2), (775807, None)])
def test_a_timestamp_moved_past_its_last_count_raises(spark, ts, x):
    """D82: Spark holds a timestamp at 2⁶³ − 1 µs as a value, where the reference
    raises, so the written plan checks the sum: 2⁶³ − 2 runs, 2⁶³ − 1 raises."""
    n = (2**63 - 2) // 1_000_000
    con = connect()
    put_table(con, "t", pa.table({"ts": pa.array([ts], pa.timestamp("us")), "n": [n]}))
    expr = ibis.table({"ts": "timestamp", "n": "int64"}, name="t")
    plan = written_plan(plan_json(con, expr.select(x=expr.ts + expr.n.as_interval("s"))))
    if x is None:
        with pytest.raises(Exception, match="sverify"):
            run_plan(con, plan, spark)
        return
    out = run_plan(con, plan, spark)
    assert out.column("x").cast(pa.int64()).to_pylist() == [x]
