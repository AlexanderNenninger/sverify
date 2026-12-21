"""The Arrow type a plan reads for TIME, instant and list columns (#4355): a
column of another type is a mismatch, not passed on as the plan's own."""

import pyarrow as pa
import pytest

from sverify._plan_read import type_kind
from sverify._run_schema import Declared, problems

TIME6 = {"precisionTime": {"precision": 6}}
TIME9 = {"precisionTime": {"precision": 9}}
INSTANT6 = {"precisionTimestampTz": {"precision": 6}}
INTERVAL = {"intervalDayToSecond": {}}
LIST_I64 = {"list": {"type": {"i64": {}}}}


def _problems(declared: dict, actual: pa.DataType) -> list[str]:
    d = Declared("t", type_kind(declared), True)
    return problems([d], pa.schema([("t", actual)]), None)[0]


@pytest.mark.parametrize(
    ("declared", "actual"),
    [
        (TIME6, pa.time64("us")),
        (TIME9, pa.time64("ns")),
        (INSTANT6, pa.timestamp("us", "UTC")),
        (INSTANT6, pa.timestamp("us", "+00:00")),
        (INSTANT6, pa.timestamp("us", "utc")),
        (LIST_I64, pa.list_(pa.int64())),
        (LIST_I64, pa.large_list(pa.int32())),
        (INTERVAL, pa.month_day_nano_interval()),
        (INTERVAL, pa.duration("us")),
    ],
)
def test_a_column_of_the_declared_type_passes(declared: dict, actual: pa.DataType) -> None:
    assert _problems(declared, actual) == []


@pytest.mark.parametrize(
    ("declared", "actual"),
    [
        (TIME6, pa.string()),
        (TIME6, pa.time64("ns")),
        (TIME9, pa.time64("us")),
        (INSTANT6, pa.string()),
        (INSTANT6, pa.timestamp("us")),
        (INSTANT6, pa.timestamp("us", "Europe/Berlin")),
        (LIST_I64, pa.list_(pa.string())),
        (LIST_I64, pa.string()),
        (INTERVAL, pa.string()),
        (INTERVAL, pa.int64()),
    ],
)
def test_a_column_of_another_type_fails(declared: dict, actual: pa.DataType) -> None:
    assert len(_problems(declared, actual)) == 1
