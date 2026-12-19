"""The types the Ibis producer computes mixed operands in are the ones Ibis's
DuckDB SQL computes them in (D74): Lean's rows of the plan are DuckDB's rows
of Ibis's SQL, or both raise. Where Ibis's type of the result and its SQL's
value part, the producer refuses."""

import datetime as dt
import json
from decimal import Decimal as D

import ibis
import pytest

from sverify._lean_eval import LeanRaised, inline_tables, lean_values
from sverify.engine import connect
from sverify.ibis_substrait import Unsupported, to_substrait
from sverify.testing import duckdb_ibis

pytestmark = pytest.mark.backend("duckdb")

NOON = dt.datetime(2026, 1, 1, 12)
INTS = ibis.table({"a": "int8", "b": "int8", "c": "int16"}, name="t")
TEMPORAL = ibis.table({"ts": "timestamp", "d": "date"}, name="t")
NUMBERS = ibis.table({"d": "decimal(5,2)", "f": "float64", "g": "float32"}, name="t")
DECIMALS = ibis.table({"a": "decimal(5,1)", "b": "decimal(6,2)"}, name="t")

#: (issue, table, its one row, expression)
CASES = [
    ("#4340", TEMPORAL, (NOON, NOON.date()), lambda t: t.select(r=t.ts == t.d)),
    ("#4340", TEMPORAL, (NOON, NOON.date()), lambda t: t.select(r=t.d == t.ts)),
    ("#4340", TEMPORAL, (NOON, NOON.date()), lambda t: t.select(r=t.ts.between(t.d, t.d))),
    ("#4341", NUMBERS, (D("1.00"), 1.004, 1.0), lambda t: t.select(r=t.d == t.f)),
    ("#4341", NUMBERS, (D("1.00"), 1.004, 1.0), lambda t: t.select(r=t.f == t.d)),
    ("#4341", NUMBERS, (D("1.00"), 1.004, 1.0), lambda t: t.select(r=t.g == t.d)),
    ("#4342", INTS, (100, 100, 1000), lambda t: t.select(r=t.a + 100)),
    ("#4342", INTS, (100, 100, 1000), lambda t: t.select(r=t.a + t.b)),
    ("#4342", INTS, (100, 100, 1000), lambda t: t.select(r=t.a - (-100))),
    ("#4342", INTS, (100, 100, 1000), lambda t: t.select(r=t.a * t.c)),
    ("#4342", INTS, (100, 100, 1000), lambda t: t.select(r=t.a + 1000)),
    ("#4342", INTS, (100, 100, 1000), lambda t: t.select(r=t.a % 7)),
    ("#4343", DECIMALS, (D("1.0"), D("1.04")), lambda t: t.select(r=t.a.nullif(t.b))),
    ("#4343", DECIMALS, (D("1.0"), D("1.00")), lambda t: t.select(r=t.a.nullif(t.b))),
]


def _rows(t: ibis.Table, row: tuple, expr: ibis.Table) -> tuple[object, object]:
    con = connect()
    con.create("t", t.schema(), [row])
    try:
        out = duckdb_ibis(con, expr)
        duck: object = list(zip(*(c.to_pylist() for c in out.columns), strict=True))
    except Exception:  # noqa: BLE001 - an overflow DuckDB raises
        duck = "raises"
    plan = inline_tables(to_substrait(expr), {"t": [dict(zip(t.columns, row, strict=True))]})
    try:
        lean: object = lean_values(json.dumps(plan))
    except LeanRaised:
        lean = "raises"
    return lean, duck


@pytest.mark.parametrize(("issue", "t", "row", "build"), CASES)
def test_mixed_operands_compute_as_ibiss_sql_does(issue, t, row, build):
    lean, duck = _rows(t, row, build(t))
    assert lean == duck, issue


@pytest.mark.parametrize(
    ("build", "message"),
    [
        # #4340: a date to Ibis, the timestamp to its SQL.
        (lambda t: t.select(r=ibis.ifelse(t.ts.hour() > 0, t.ts, t.d)), "a date and a timestamp"),
        # #4344: Ibis types the result an integer, its SQL a decimal.
        (lambda t: INTS.select(r=INTS.a.clip(upper=1.9)), "clip"),
    ],
)
def test_types_ibis_and_its_sql_part_on_are_refused(build, message):
    with pytest.raises(Unsupported, match=message):
        to_substrait(build(TEMPORAL))
