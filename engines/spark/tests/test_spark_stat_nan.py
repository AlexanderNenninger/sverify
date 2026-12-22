"""Spark's variance of finite doubles near the maximum is NaN; the written
query raises (spark-nonfinite-aggregates, #4863)."""

import json

import ibis
import pytest

from sverify.ibis_substrait import to_substrait_json
from sverify.sql.core import to_sql
from sverify_spark.dialect import SPARK

pytestmark = pytest.mark.backend("spark")


@pytest.mark.parametrize("guards", [True, False])
def test_an_overflowing_variance_raises(spark, guards: bool) -> None:
    t = ibis.table({"x": "float64"}, name="t")
    plan = json.loads(to_substrait_json(t.aggregate(v=t.x.var(how="pop"))))
    rows = [(1.7e308,), (1.7e308,), (-1.7e308,)]
    spark.createDataFrame(rows, "x DOUBLE").createOrReplaceTempView("t")
    with pytest.raises(Exception, match="overflow to infinity"):
        spark.sql(to_sql(plan, SPARK, guards=guards)).collect()
