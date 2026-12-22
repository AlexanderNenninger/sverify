"""The shared SQL writer's operands and checks (#4359): an integer literal of a
decimal `%` at its own digits (U4), the finite check kept without guards
(U28), and NTILE's INT limit on Spark only (U47)."""

from __future__ import annotations

import dataclasses
from decimal import Decimal

import duckdb
import ibis
import pytest

from sverify.ibis_substrait import to_substrait_json
from sverify.sql import dialect_of
from sverify.sql.core import Unsupported, to_sql


def test_a_decimal_remainder_by_an_integer_literal_stays_exact() -> None:
    """U4: DuckDB computes `DECIMAL % BIGINT` in DOUBLE, which loses the
    digits of a DECIMAL(38, 20); the literal is written as a DECIMAL(1, 0)."""
    t = ibis.table({"a": "decimal(38,20)"}, name="t")
    sql = to_sql(to_substrait_json(t.select(r=t.a % 7)), dialect_of("duckdb"))
    con = duckdb.connect()
    con.sql(
        "CREATE TABLE t AS SELECT "
        "CAST('123456789012345678.12345678901234567891' AS DECIMAL(38, 20)) AS a"
    )
    got = con.sql(f"SELECT r FROM ({sql})").fetchall()
    assert got == [(Decimal("1.12345678901234567891"),)]


def test_the_finite_check_is_written_without_guards() -> None:
    """U28: `finite` asks for the overflow check, which `guards=False` keeps."""
    t = ibis.table({"x": "float64"}, name="t")
    plan = to_substrait_json(t.select(r=t.x * 2.0))
    d = dialect_of("duckdb")
    sql = to_sql(plan, dataclasses.replace(d, guards=False, finite=True))
    assert "Infinity" in sql


@pytest.mark.parametrize("engine", ["spark", "snowflake"])
def test_ntile_past_int_is_refused_where_it_is_not_established(engine: str) -> None:
    """U47: DuckDB's NTILE takes a BIGINT; Spark's an INT, and a count past
    INT is not established for Snowflake."""
    t = ibis.table({"x": "int64"}, name="t")
    plan = to_substrait_json(t.select(r=ibis.ntile(3_000_000_000).over(order_by=t.x)))
    assert "NTILE(3000000000)" in to_sql(plan, dialect_of("duckdb"))
    with pytest.raises(Unsupported, match="2147483647"):
        to_sql(plan, dialect_of(engine))
