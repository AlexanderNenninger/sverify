"""On the caller's own Spark connection, a text column with a collation is refused where the
transform compares it (#6984, spark-column-collation)."""

import ibis
import pytest

import sverify as sv
from sverify.errors import UnsupportedError


@pytest.fixture(scope="module")
def table(spark):
    spark.sql("DROP TABLE IF EXISTS collated")
    spark.sql(
        "CREATE TABLE collated (y STRING COLLATE UTF8_LCASE, u STRING COLLATE UNICODE, "
        "r STRING COLLATE UTF8_BINARY_RTRIM, z STRING, n INT) USING parquet"
    )
    spark.sql("INSERT INTO collated VALUES ('A', 'A', 'A', 'A', 1), ('a', 'a', 'a', 'a', 2)")
    # Ibis sets options of the session it gets.
    yield ibis.pyspark.connect(spark.newSession()).table("collated")
    spark.sql("DROP TABLE collated")


@pytest.mark.parametrize("column", ["y", "u", "r"])
def test_a_collated_column_is_refused(table, column):
    """`y = 'a'` was proved, and returned `A` too."""
    go = sv.transform()(lambda t: t.filter(t[column] == "a").select("n"))
    with pytest.raises(UnsupportedError, match=f"how it compares {column} ") as e:
        go(table)
    assert "\n" not in str(e.value)


def test_plain_and_passed_on_columns_run(table):
    go = sv.transform(ensures=[lambda t: t.z == "a"])(
        lambda t: t.filter(t.z == "a").select("z", "n", "y")
    )
    assert go(table).count().execute() == 1
    assert go.report and go.report.verdict == "proved"


@pytest.mark.parametrize("collation", ["COLLATE UTF8_LCASE", ""])
def test_a_field_and_an_element_with_a_collation_are_refused(spark, collation):
    """`s.a = 'a'` was proved, and returned `A`."""
    text = f"STRING {collation}"
    spark.sql("DROP TABLE IF EXISTS nested")
    spark.sql(f"CREATE TABLE nested (s STRUCT<a: {text}>, l ARRAY<{text}>, n INT) USING parquet")
    spark.sql("INSERT INTO nested VALUES (struct('A'), array('A'), 1)")
    table = ibis.pyspark.connect(spark.newSession()).table("nested")
    for name, read in {"s.a": lambda t: t.s.a, "l": lambda t: t.l[0]}.items():
        go = sv.transform(ensures=[lambda t: t.z == "a"])(
            lambda t, read=read: t.select(z=read(t)).filter(lambda t: t.z == "a")
        )
        if collation:
            with pytest.raises(UnsupportedError, match=f"how it compares {name} "):
                go(table)
        else:
            assert go(table).count().execute() == 0
    spark.sql("DROP TABLE nested")
