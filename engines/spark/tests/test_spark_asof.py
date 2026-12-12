"""An as-of join on Spark (#3824, ruling 424): Spark runs it as its own
`ASOF JOIN` (spark-asof-join), with `spark.sql.join.asofJoin.enabled`, which
sverify's session sets; on a session without the setting the plan is refused
with the setting named; a join with a tolerance runs as that join and a
condition on the matched pair for a plan without runtime errors, and is
refused otherwise (#3833)."""

import json
import warnings

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify._lean_eval import inline_tables, lean_rows
from sverify.engine import connect, run_plan, written_plan
from sverify.errors import UnsupportedError
from sverify.ibis_substrait import to_substrait_json
from sverify.sql import to_sql
from sverify.testing import canonical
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
    # Without `by` two right rows of one time would tie: keep one of each.
    right = RIGHT if by else list({r[1]: r for r in RIGHT}.values())
    con = connect()
    con.create("l", ibis.schema({"k": "int64", "t": "int64", "id": "int64"}), LEFT)
    con.create("r", ibis.schema({"k": "int64", "t": "int64", "v": "int64"}), right)
    expr = sv.asof_join(con.table("l"), con.table("r"), on="t", by=by, how=how)
    report = sv.verify(expr)
    assert report.internal_plan is not None
    sql = to_sql(json.loads(written_plan(report.internal_plan)), "spark")
    assert ("LEFT ASOF JOIN" if how == "left" else " ASOF JOIN") in sql
    assert "MATCH_CONDITION" in sql
    plan = inline_tables(json.loads(to_substrait_json(expr)), {"l": LEFT, "r": right})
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


def _bounded(con):
    """The grid without its NULL left times, which a stated range excludes."""
    left = [r for r in LEFT if r[1] is not None]
    con.create("l", ibis.schema({"k": "int64", "t": "int64", "id": "int64"}), left)
    con.create("r", ibis.schema({"k": "int64", "t": "int64", "v": "int64"}), RIGHT)
    return left, con.table("l"), con.table("r")


@pytest.mark.parametrize("how", ["left", "inner"])
@pytest.mark.parametrize("tolerance", [2, 0, -1])
def test_spark_checks_a_tolerance_on_the_pair_its_join_matched(spark, how, tolerance):
    """For a plan in which the checker finds no runtime error (the left times
    are in a stated range), Spark runs a tolerance as its `ASOF JOIN`, then
    the tolerance's condition on each matched pair, and the rows are
    `Rel.eval`'s (ruling 424, amendment G). Its checks are written as ever."""
    con = connect()
    left, lt, rt = _bounded(con)
    expr = sv.asof_join(lt, rt, on="t", by="k", how=how, tolerance=tolerance)
    report = sv.verify(expr, requires={"l": [_.t >= 0, _.t <= 100]})
    assert not report.issues
    plan = inline_tables(json.loads(to_substrait_json(expr)), {"l": left, "r": RIGHT})
    rows = report.run(con, "spark").to_pylist()
    assert canonical(tuple(r.values()) for r in rows) == canonical(lean_rows(json.dumps(plan)))


def test_a_tolerance_in_a_plan_with_a_check_left_is_refused_with_its_exits_named(spark):
    """Where the run keeps a runtime check (the overflow of `on - tolerance`:
    an unverified run of a plan with no range stated, so not proved), Spark
    refuses a tolerance: a further condition in `ASOF JOIN`'s `ON` makes it
    look back past the latest row (spark-asof-join), and its range join would
    compare every pair. The refusal leads with the `requires` line and names
    #3833. `on_inferred="ignore"` is no such run: it checks the inferred
    bound on the data, and the join runs."""
    con = connect()
    left, lt, rt = _bounded(con)
    joined = sv.asof_join(lt, rt, on="t", by="k", tolerance=2)
    assert sv.verify(joined, on_inferred="ignore").run(con, "spark").num_rows == len(left)
    report = sv.verify(joined)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(UnsupportedError, match=r"tolerance.*requires.*engine='duckdb'.*#3833"):
            report.run(con, "spark", unverified=True)


def test_a_tolerance_beside_an_assumed_sum_is_refused(spark):
    """A `SUM` that the report assumes to fit keeps a check that is live on
    the run. Spark's writer is told one thing for the whole plan, so it takes
    the tolerance form only where nothing is assumed either (ruling 424,
    amendment G): this plan is refused, its tolerance's range stated or not."""
    con = connect()
    _left, lt, rt = _bounded(con)
    joined = sv.asof_join(lt, rt, on="t", by="k", tolerance=2)
    expr = joined.group_by("k").aggregate(total=joined.v.sum())
    report = sv.verify(expr, requires={"l": [_.t >= 0, _.t <= 100]})
    assert not report.issues and report.assumed
    with pytest.raises(UnsupportedError, match=r"tolerance.*requires.*#3833"):
        report.run(con, "spark")
