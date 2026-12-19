"""Spark's `substring` and `repeat` take INT arguments; the plan's are BIGINT, so
a count past the INT range is cut to it, not cast, and a NULL stays NULL
(#4359, U22, U23, U25)."""

from sverify_spark.dialect import SPARK


def test_substring_arguments_are_cut_to_int() -> None:
    sql = SPARK.substring("s", "a", "n")
    assert sql.count("LEAST(GREATEST(") == 2 and sql.count("IS NULL THEN NULL") == 2


def test_repeat_count_is_cut_to_int_and_floored_at_zero() -> None:
    sql = SPARK.repeat("s", "n")
    assert "GREATEST(n, 0)" in sql and "n IS NULL THEN NULL" in sql
