"""Spark's `substring` takes INT arguments; the plan's are BIGINT, so one past
the INT range is cut to it, not cast, and a NULL stays NULL (#4359, U25)."""

import pytest

from sverify_spark.dialect import SPARK

pytestmark = pytest.mark.backend("spark")


@pytest.mark.parametrize(
    ("start", "length", "want"),
    [
        ("3000000000", "2", ""),
        ("2", "3000000000", "bc"),
        ("CAST(NULL AS BIGINT)", "2", None),
        ("1", "CAST(NULL AS BIGINT)", None),
    ],
)
def test_substring_past_the_int_range(spark, start: str, length: str, want: str | None) -> None:
    sql = SPARK.substring("'abc'", start, length)
    assert spark.sql(f"SELECT {sql} AS r").collect()[0]["r"] == want
