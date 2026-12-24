"""`Report.to_sql`'s binding of the context on Spark (ruling 395): the CTE
`sverify_context` over `current_timestamp()` and `current_date()` runs, and
every read of it is one value."""

import pyarrow as pa

import sverify as sv
from sverify import _context, _plugins
from sverify.sql import dialect_of
from sverify_spark.sql import spark_sql


def _report() -> sv.Report:
    """A report whose context has Spark's types (the Spark SQL lift reads no
    temporal values yet, so the context is set as the lift would)."""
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
