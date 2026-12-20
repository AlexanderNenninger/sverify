"""A constant the parser folds means what the same value means read from a
column (#4441): the folded negation of the least integer of a cast's width
wraps, a `TRY_CAST` without a value is NULL, a folded negative double casts to
an integer, and an integer outside the calendar overflows as a timestamp."""

import json
from subprocess import CalledProcessError
from typing import cast

import ibis
import ibis.expr.types as ir
import pytest

from sverify._lean_eval import inline_tables, lean_values
from sverify.ibis_substrait import to_substrait
from sverify.testing import LeanRaised

T = ibis.table({"z": "int64"}, name="t")


def num(value: ibis.Value) -> ir.NumericValue:
    """`value`, typed as the number it is."""
    return cast(ir.NumericValue, value)


def values(expr) -> list[tuple]:
    plan = json.loads(json.dumps(to_substrait(T.select(c=expr))))
    return lean_values(json.dumps(inline_tables(plan, {"t": [(0,)]})))


def test_negating_the_least_integer_of_a_casts_width_wraps():
    """W12: `-CAST(-128 AS TINYINT)` folded to 128 in a TINYINT column, and the
    plan was proved. The bare literal's form already raised."""
    for e in (
        -num(ibis.literal(-128, "int8")),
        -num(ibis.literal(-128, "int32").cast("int8")),
    ):
        with pytest.raises(LeanRaised):
            values(e)


def test_a_try_cast_without_a_value_is_null():
    """W35: `TRY_CAST(1000 AS TINYINT)` failed to parse."""
    assert values(ibis.literal(1000).try_cast("int8")) == [(None,)]


def test_a_try_cast_of_a_timestamp_to_an_integer_stays_refused():
    """W35 reads only a number's `TRY_CAST` as of a column: DuckDB's
    `TRY_CAST` of a timestamp to an integer is NULL, where a column's cast
    is its microseconds, so the fold's refusal stands (batch #4774)."""
    ts = ibis.literal("2023-01-01 00:00:00", "timestamp")
    with pytest.raises(CalledProcessError):
        values(ts.try_cast("int64"))


def test_a_folded_negative_double_casts_to_an_integer():
    """W44: `CAST(-(2.5) AS BIGINT)` was refused, where `CAST(-2.5 AS BIGINT)` is -2."""
    assert values((-num(ibis.literal(2.5))).cast("int64")) == [(-2,)]


def test_an_integer_outside_the_calendar_overflows_as_a_timestamp():
    """W13: a constant's cast to a timestamp skipped the calendar's range (D32)."""
    plan = json.loads(json.dumps(to_substrait(T.select(c=ibis.literal(2**63 - 1, "int64")))))
    exprs = plan["relations"][0]["root"]["input"]["project"]["expressions"]
    exprs[0] = {
        "cast": {
            "type": {"precisionTimestamp": {"precision": 6, "nullability": "NULLABILITY_NULLABLE"}},
            "input": exprs[0],
            "failureBehavior": "FAILURE_BEHAVIOR_THROW_EXCEPTION",
        }
    }
    with pytest.raises(LeanRaised):
        lean_values(json.dumps(inline_tables(plan, {"t": [(0,)]})))
