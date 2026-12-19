"""Spark's `substring` and `repeat` take INT arguments; the plan's are BIGINT, so
a count past the INT range is cut to it, not cast (#4359, U22, U23, U25)."""

from sverify_spark.dialect import SPARK


def test_substring_arguments_are_cut_to_int() -> None:
    sql = SPARK.substring("s", "a", "n")
    assert sql.count("CAST(LEAST(GREATEST(") == 2 and "AS INT)" in sql


def test_repeat_count_is_cut_to_int_and_floored_at_zero() -> None:
    assert "GREATEST(n, 0)" in SPARK.repeat("s", "n")
