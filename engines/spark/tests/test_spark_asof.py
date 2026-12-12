"""An as-of join on Spark (#3824, ruling 424): Spark runs it as its own
`ASOF JOIN` (spark-asof-join), with `spark.sql.join.asofJoin.enabled`, which
sverify's session sets; on a session without the setting the plan is refused
with the setting named; and a join with a tolerance is refused until the
checker writes it as a condition on the matched pair (#3833)."""

import json

import ibis
import pytest

import sverify as sv
from sverify.engine import connect, run_plan, written_plan
from sverify.errors import UnsupportedError
from sverify.ibis_substrait import to_substrait_json
from sverify.sql import to_sql
from sverify.testing import canonical, inline_tables, lean_rows
from sverify_spark.engine import ASOF_JOIN

# The grid of spark-asof-join, without its tie on the right: NULL keys and
# NULL times on both sides, repeated left times, a key without right rows.
LEFT = [(1, 5, 1), (1, 10, 2), (1, 10, 3), (1, 4, 4), (2, 7, 5), (None, 7, 6), (3, None, 7),
        (4, 9, 8), (1, None, 9)]  # fmt: skip
RIGHT = [(1, 5, 100), (1, 8, 101), (2, 7, 103), (2, 9, 104), (None, 7, 105), (3, None, 106),
         (3, 1, 107), (1, None, 108)]  # fmt: skip


def _tables(con):
    con.create("l", ibis.schema({"k": "int64", "t": "int64", "id": "int64"}), LEFT)
    con.create("r", ibis.schema({"k": "int64", "t": "int64", "v": "int64"}), RIGHT)
    return con.table("l"), con.table("r")


@pytest.mark.parametrize("how", ["left", "inner"])
@pytest.mark.parametrize("by", ["k", ()], ids=["by", "no by"])
def test_spark_runs_an_as_of_join_as_its_own(spark, how, by):
    """The rows are `Rel.eval`'s of the plan's range join, and the SQL is
    Spark's `ASOF JOIN`."""
    con = connect()
    lt, rt = _tables(con)
    expr = sv.asof_join(lt, rt, on="t", by=by, how=how)
    report = sv.verify(expr)
    assert report.internal_plan is not None
    sql = to_sql(json.loads(written_plan(report.internal_plan)), "spark")
    assert ("LEFT ASOF JOIN" if how == "left" else " ASOF JOIN") in sql
    assert "MATCH_CONDITION" in sql
    plan = inline_tables(json.loads(to_substrait_json(expr)), {"l": LEFT, "r": RIGHT})
    rows = report.run(con, "spark").to_pylist()
    assert canonical(tuple(r.values()) for r in rows) == canonical(lean_rows(json.dumps(plan)))


def test_a_session_without_the_setting_refuses_the_plan(spark):
    """Spark 4.3 reads `ASOF JOIN` only with the setting on. Sverify changes no
    setting of a caller's session: the plan is refused, with the setting named."""
    con = connect()
    lt, rt = _tables(con)
    report = sv.verify(sv.asof_join(lt, rt, on="t", by="k"))
    assert report.internal_plan is not None
    plan = written_plan(report.internal_plan)
    old = spark.conf.get(ASOF_JOIN)
    spark.conf.set(ASOF_JOIN, "false")
    try:
        with pytest.raises(
            UnsupportedError, match=r'spark\.conf\.set\("spark\.sql\.join\.asofJoin'
        ):
            run_plan(con, plan, spark)
    finally:
        spark.conf.set(ASOF_JOIN, old)
    assert run_plan(con, plan, spark).num_rows == len(LEFT)


def test_a_tolerance_is_refused_with_its_exit_named(spark):
    """Spark's `ASOF JOIN` takes no tolerance: a further condition in its `ON`
    makes it look back past the latest row (spark-asof-join). The plan is
    refused until the checker writes the tolerance as a condition on the
    matched pair (#3833)."""
    con = connect()
    lt, rt = _tables(con)
    report = sv.verify(sv.asof_join(lt, rt, on="t", by="k", tolerance=2), on_inferred="ignore")
    with pytest.raises(UnsupportedError, match=r"tolerance.*engine='duckdb'.*#3833"):
        report.run(con, "spark")
