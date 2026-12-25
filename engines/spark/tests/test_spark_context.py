"""`Report.to_sql`'s binding of the context on Spark (ruling 395): the CTE
`sverify_context` over `current_timestamp()` and `current_date()` runs, and
every read of it is one value."""

import datetime

import pyarrow as pa
import pytest

import sverify as sv
from sverify import _context, _plugins
from sverify.errors import UnsupportedError
from sverify.sql import dialect_of
from sverify_spark.sql import spark_sql


def _report() -> sv.Report:
    """A report whose context has both columns at Spark's types."""
    report = sv.verify("select 1 as x", tables={}, semantics="duckdb", counterexamples=0)
    report._context = pa.schema(
        [
            pa.field("now", pa.timestamp("us", "UTC"), nullable=False),
            pa.field("today", pa.date32(), nullable=False),
        ]
    )
    return report


def test_the_bound_context_runs_and_every_read_is_one_value(spark) -> None:
    sql = _report()._bind_context(
        "SELECT a.now = b.now AS same, a.now IS NOT NULL AS has_now, "
        "a.today IS NOT NULL AS has_today, a.today = to_date(b.now) AS date_of_now "
        "FROM sverify_context a CROSS JOIN sverify_context b",
        dialect_of("spark"),
    )
    assert sql.startswith("-- sverify_context is the engine's own")
    assert "current_timestamp() AS" in sql and "CAST(" not in sql
    assert [tuple(r) for r in spark.sql(sql).collect()] == [(True, True, True, True)]


def test_the_native_types_are_the_ones_the_spark_lift_reads() -> None:
    context = spark_sql().context
    assert context is not None
    read = _context.schema(context).to_pyarrow()
    native = _plugins.plugins()["spark"].dialect().context_native  # type: ignore[misc]
    assert {f.name: str(f.type) for f in read} == {c: t for c, (_, t) in native.items()}


@pytest.mark.parametrize("semantics", ["spark", "portable"])
@pytest.mark.parametrize(
    "query",
    [
        "SELECT id FROM t WHERE d <= current_date()",
        "SELECT id, CASE WHEN current_date() > d THEN 'past' ELSE 'not' END AS r FROM t",
        "SELECT id FROM t WHERE z BETWEEN '2000-01-01 00:00:00Z' AND now()",
        "SELECT count(*) AS n FROM (SELECT d, current_date() AS c FROM t) q WHERE d < c",
        "SELECT current_date() = current_date() AS r",
        "SELECT id, count(CASE WHEN d < current_date() THEN 1 END) AS n FROM t GROUP BY id",
        "SELECT count(CASE WHEN z < now() THEN 1 END) AS n FROM t",
        "SELECT d < current_date() AS past, count(*) AS n FROM t WHERE d IS NOT NULL "
        "GROUP BY d < current_date()",
    ],
)
def test_a_query_of_the_clock_runs_as_on_spark(spark, query: str, semantics: str) -> None:
    """Its own text, a run of the proved plan and the plan's text agree, over days far
    enough from today for a midnight in between."""
    now = datetime.datetime.now(datetime.UTC)
    days = [now + datetime.timedelta(days=n) for n in (-9, 9)]
    table = pa.table(
        {
            "id": pa.array([1, 2, 3], pa.int64()),
            "d": pa.array([*(x.date() for x in days), None], pa.date32()),
            "z": pa.array([*days, None], pa.timestamp("us", "UTC")),
        }
    )
    types = {"t": {"id": "BIGINT", "d": "DATE", "z": "TIMESTAMP"}}
    report = sv.verify(query, tables=types, dialect="spark", semantics=semantics)
    assert report.verdict == sv.Verdict.PROVED
    spark.createDataFrame(table).createOrReplaceTempView("t")
    want = sorted(tuple(r) for r in spark.sql(query).collect())
    assert sorted(tuple(r) for r in spark.sql(report.to_sql("spark")).collect()) == want
    con = sv.connect("duckdb")
    con.put("t", table)
    assert sorted(tuple(r.values()) for r in report.run(con, "spark").to_pylist()) == want


@pytest.mark.parametrize(
    "query",
    [
        "SELECT id FROM t WHERE n < now()",
        "SELECT id FROM t WHERE d < now()",
        "SELECT CAST(now() AS DATE) AS r",
        "SELECT id FROM t WHERE n > '2024-01-01 00:00:00Z'",
    ],
)
def test_a_conversion_in_the_session_s_zone_is_refused_in_spark_s_words(query: str) -> None:
    """The message named DuckDB and its `AT TIME ZONE`, which Spark lacks (#5549)."""
    types = {"t": {"id": "BIGINT", "d": "DATE", "n": "TIMESTAMP_NTZ"}}
    with pytest.raises(UnsupportedError, match=r"current_date\(\)") as e:
        sv.verify(query, tables=types, dialect="spark")
    assert "DuckDB" not in str(e.value) and "AT TIME ZONE" not in str(e.value)
