"""DuckDB's window `first` and `last` without NULLs (`AggFn.pick` over a frame, the
writer's `window_pick`), against the reference, which skips NULLs (`Measure.inputs`,
D78). DuckDB's own `FIRST_VALUE` keeps them (duckdb-first-last-rendering), so the
checker writes the `nulls` shim's skip into the plan as `null_handling: IGNORE_NULLS`
(ruling 353), and the writer renders `IGNORE NULLS` from it, and only from it."""

from __future__ import annotations

import pyarrow as pa
import pytest

import _oracle
from _oracle import reference_rows
from sverify.engine import engine_plan, run_plan
from sverify.sql import Unsupported

#: Partition 1: NULLs before and after the first value in `o`'s order; 2: only
#: NULLs; 3: one value among NULLs; 4: no NULL.
ROWS = [
    (1, None, 1), (1, "b", 2), (1, None, 3), (1, "c", 4), (1, None, 5),
    (2, None, 1), (2, None, 2),
    (3, None, 1), (3, "z", 2), (3, None, 3),
    (4, "p", 1), (4, "q", 2),
]  # fmt: skip
TABLES = {"t": pa.table({c: [r[i] for r in ROWS] for i, c in enumerate("kxo")})}
WHOLE = "ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING"


def written(query: str) -> str:
    return _oracle.written(TABLES, query)[1]


def lean_and_duckdb(query: str) -> tuple[list, list]:
    return reference_rows(TABLES, query, "duckdb")


@pytest.mark.parametrize(
    "frame",
    [WHOLE, "ROWS BETWEEN 1 PRECEDING AND 1 FOLLOWING", "ROWS BETWEEN CURRENT ROW AND CURRENT ROW"],
    ids=["whole", "sliding", "one-row"],
)
def test_first_and_last_skip_nulls(frame: str) -> None:
    lean, duck = lean_and_duckdb(
        "SELECT k, o, first_value(x IGNORE NULLS) OVER (PARTITION BY k ORDER BY o "
        f"{frame}) AS f, last_value(x IGNORE NULLS) OVER (PARTITION BY k ORDER BY o {frame})"
        " AS l FROM t"
    )
    assert duck == lean
    got = {(r[0], r[1]): r[2:] for r in duck}
    assert got[(2, 1)] == (None, None)  # a frame of only NULLs: NULL
    if frame == WHOLE:
        assert got[(1, 1)] == ("b", "c")  # never the NULL at the frame's start or end
    if frame.startswith("ROWS BETWEEN CURRENT"):
        assert got[(1, 1)] == (None, None)  # the one row is NULL


def test_last_value_default_frame() -> None:
    """The default frame, RANGE to the current row's last peer, over keys the
    caller promises are unique together (`o` within `k`, `tie_free` with
    `rows="multiset"`, as `Report.run` passes them): the last peer is the row
    itself (ruling 476 C, T3)."""
    lean, duck = reference_rows(
        TABLES,
        "SELECT k, o, last_value(x IGNORE NULLS) OVER (PARTITION BY k ORDER BY o) AS l FROM t",
        "duckdb",
        rows_mode="multiset",
        tie_free=True,
    )
    assert duck == lean
    got = {(r[0], r[1]): r[2] for r in duck}
    assert got[(1, 3)] == "b"  # the last non-NULL so far, carried over the NULL


def test_last_value_default_frame_over_tied_keys_is_refused() -> None:
    """Without that promise the frame's last peer among tied keys is the
    engine's, so the writer refuses and names the fill-forward's ROWS frame
    (ruling 476 C, T1 and T2)."""
    con, plan = _oracle.written(
        TABLES, "SELECT k, last_value(x IGNORE NULLS) OVER (PARTITION BY k ORDER BY k) AS l FROM t"
    )
    with pytest.raises(Unsupported, match="last over a RANGE frame .* fill-forward"):
        run_plan(con, plan, "duckdb")


def test_ties_pick_a_non_null_value() -> None:
    _, duck = lean_and_duckdb(
        f"SELECT k, o, first_value(x IGNORE NULLS) OVER (PARTITION BY k ORDER BY k {WHOLE})"
        " AS f FROM t"
    )
    values = {k: {x for kk, x, _ in ROWS if kk == k and x is not None} for k, _, _ in ROWS}
    for k, _, f in duck:
        assert f in values[k] if values[k] else f is None  # within tie_pick's allowed set


def test_the_plan_states_the_skip() -> None:
    plan = engine_plan(
        written(f"SELECT k, first_value(x IGNORE NULLS) OVER (ORDER BY o {WHOLE}) AS f FROM t"),
        "duckdb",
    )
    assert "IGNORE_NULLS" in plan
