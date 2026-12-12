"""DuckDB's `AVG` of integers in the declared type (`AggFn.iavg`, the writer's
`int_avg`): `CAST(SUM(v) // COUNT(v) AS BIGINT)`, the exact HUGEINT sum
truncated toward zero by the count, against the reference over its edge
classes (ruling 329, F4): negative sums with a remainder, sums past 2⁶³, one
row, no values, NULLs among the values, at each integer width."""

from __future__ import annotations

import json
from typing import Any

import ibis
import pytest

from sverify._lean_eval import inline_tables, lean_rows
from sverify.engine import connect, run_plan, substrait_json, written_plan

#: Each width's bounds, by its Ibis and Substrait names.
WIDTHS = {
    "int8": ("i8", -(2**7), 2**7 - 1),
    "int16": ("i16", -(2**15), 2**15 - 1),
    "int32": ("i32", -(2**31), 2**31 - 1),
    "int64": ("i64", -(2**63), 2**63 - 1),
}


def _rows(lo: int, hi: int) -> list[tuple[int, int | None]]:
    """The edge classes, one group each."""
    return [
        (1, -7), (1, 2), (1, 2),  # -3 / 3 = -1; and below, -7 / 2 truncates to -3, not -4
        (2, -7), (2, 0),
        (3, None),  # no values: NULL
        (4, 5),  # one row
        (5, hi), (5, hi), (5, 1),  # a sum past the type's bound (past 2⁶³ at 64 bits)
        (6, lo), (6, lo + 1),  # and below it, with a remainder
        (7, None), (7, -3), (7, None), (7, -4),  # NULLs among the values
    ]  # fmt: skip


def _measures(node: Any) -> list[dict]:
    """The plan's aggregate measures and window functions."""
    found, stack = [], [node]
    while stack:
        n = stack.pop()
        if isinstance(n, dict):
            found += [m["measure"] for m in n.get("measures", [])]
            if "windowFunction" in n:
                found.append(n["windowFunction"])
            stack.extend(n.values())
        elif isinstance(n, list):
            stack.extend(n)
    return found


def _iavg_plan(con: Any, sql: str, out: str) -> dict:
    """The plan of `sql` with its `AVG` declared to give the integer type
    `out` (`AggFn.iavg`), as a producer states it; no lift writes it from SQL."""
    plan = json.loads(written_plan(substrait_json(con, sql, "portable")))
    (measure,) = _measures(plan)
    arg = measure["arguments"][0]["value"]
    if "cast" in arg:
        measure["arguments"][0]["value"] = arg["cast"]["input"]
    measure["outputType"] = {out: {"nullability": "NULLABILITY_NULLABLE"}}
    return plan


@pytest.mark.parametrize("width", list(WIDTHS))
def test_the_integer_mean_is_the_references(width: str) -> None:
    out, lo, hi = WIDTHS[width]
    rows = _rows(lo, hi)
    con = connect("duckdb")
    con.create("r", ibis.schema({"g": "int64", "a": width}), rows)
    plan = _iavg_plan(con, "SELECT g, AVG(a) AS m FROM r GROUP BY g", out)
    lean = sorted(lean_rows(json.dumps(inline_tables(plan, {"r": rows}))))
    duck = sorted(tuple(r.values()) for r in run_plan(con, json.dumps(plan), "duckdb").to_pylist())
    assert duck == lean
    got = dict(duck)
    assert (got[1], got[2], got[3], got[4], got[7]) == (-1, -3, None, 5, -3)
    assert got[5] == (2 * hi + 1) // 3  # the exact mean, not a wrapped or rounded one
    assert got[6] == -((-(2 * lo + 1)) // 2)  # truncated toward zero


def test_the_window_mean_is_the_references() -> None:
    """`int_avg`'s window form, under the same row: a partition with a negative
    remainder, one whose sum passes 2⁶³, and one of only NULLs."""
    _, lo, hi = WIDTHS["int64"]
    rows = [(1, -7), (1, 0), (2, hi), (2, hi), (2, 1), (3, None), (3, None), (4, lo), (4, lo + 1)]
    con = connect("duckdb")
    con.create("r", ibis.schema({"g": "int64", "a": "int64"}), rows)
    plan = _iavg_plan(con, "SELECT g, AVG(a) OVER (PARTITION BY g) AS m FROM r", "i64")
    lean = sorted(lean_rows(json.dumps(inline_tables(plan, {"r": rows}))), key=repr)
    duck = run_plan(con, json.dumps(plan), "duckdb").to_pylist()
    assert sorted((tuple(r.values()) for r in duck), key=repr) == lean
    got = {tuple(r.values())[0]: tuple(r.values())[1] for r in duck}
    assert (got[1], got[2], got[3], got[4]) == (-3, (2 * hi + 1) // 3, None, lo + 1)


def test_no_rows_give_null() -> None:
    con = connect("duckdb")
    con.create("r", ibis.schema({"g": "int64", "a": "int64"}), [(1, 5)])
    plan = _iavg_plan(con, "SELECT AVG(a) AS m FROM r WHERE g < 0", "i64")
    lean = lean_rows(json.dumps(inline_tables(plan, {"r": [(1, 5)]})))
    duck = [tuple(r.values()) for r in run_plan(con, json.dumps(plan), "duckdb").to_pylist()]
    assert duck == lean == [(None,)]
