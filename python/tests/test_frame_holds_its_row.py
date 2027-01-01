"""A window's frame that always holds its own row is not empty (`Frame.holdsSelf`), so an aggregate
over it of a column without NULLs is not NULL (#7002), and no engine meets a sum of no values there
(#6941, ruling 692)."""

from __future__ import annotations

from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED

T = ibis.table({"k": "int64", "i": "int64", "v": "int64", "m": "int64", "x": "float64"}, name="t")
#: `m` may be NULL; the others can't.
REQUIRES = {
    "t": [
        _.k.notnull(),
        _.i.between(0, 1000),
        _.v.between(-100, 100),
        _.m.isnull() | _.m.between(-100, 100),
        _.x.between(-100.0, 100.0),
        sv.unique("i"),
        sv.max_rows(1000),
    ]
}


def over(**frame: Any) -> Any:
    return ibis.window(group_by="k", **frame)


WHOLE = over()
RUNNING = over(order_by="i", rows=(None, 0))
#: Frames that hold their own row.
HELD = {
    "whole": WHOLE,
    "running": RUNNING,
    "last three": over(order_by="i", rows=(-2, 0)),
    "from the row on": over(order_by="i", rows=(0, None)),
    "peers": over(order_by="i", range=(None, 0)),
}
#: Aggregates that stay open: what may be empty, or may hold no value. A window aggregate with a
#: filter has no plan yet, and `Measure.nonEmptyAbsorbs`'s `#guard` holds its case.
OPEN = {
    "the two rows before": T.v.sum().over(over(order_by="i", rows=(-2, -1))),
    "a column with NULLs": T.m.sum().over(WHOLE),
    "a range with an offset": T.v.sum().over(over(order_by="i", range=(-5, 0))),
}
AGGREGATES = {
    "sum": T.v.sum(),
    "min": T.v.min(),
    "max": T.v.max(),
    "mean": T.v.mean(),
}


def verified(value: Any, semantics: str, ensures: bool = True) -> sv.Report:
    return sv.verify(
        T.select("k", "i", s=value),
        requires=REQUIRES,
        ensures=[_.s.notnull()] if ensures else [],
        semantics=semantics,
        counterexamples=0,
    )


def verdict(report: sv.Report) -> sv.Verdict:
    return report.verdict if report.meaning is None else report.meaning.verdict


@pytest.mark.parametrize("semantics", ["portable", *PROFILED])
@pytest.mark.parametrize("frame", HELD)
def test_an_aggregate_over_a_frame_with_its_own_row_is_not_null(frame: str, semantics: str) -> None:
    for name, value in AGGREGATES.items():
        report = verified(value.over(HELD[frame]), semantics)
        if semantics != "portable" and name == "mean":
            # An engine's mean is some double, NULL as well, to its profile (`WinFn.absA`).
            continue
        assert verdict(report) == sv.Verdict.PROVED, (name, str(report))


@pytest.mark.parametrize("semantics", ["portable", *PROFILED])
@pytest.mark.parametrize("name", OPEN)
def test_what_may_be_null_stays_unproved(name: str, semantics: str) -> None:
    assert verdict(verified(OPEN[name], semantics)) == sv.Verdict.UNPROVED


@pytest.mark.parametrize("semantics", PROFILED)
def test_a_sliding_double_sum_stays_any_value(semantics: str) -> None:
    """Where the table opens `window_sum_algo`, the model takes the sum for any value."""
    report = verified(T.x.sum().over(RUNNING), semantics)
    opens = report.meaning is not None and "window_sum_algo" in report.meaning.open
    if opens:
        assert verdict(report) == sv.Verdict.UNPROVED, str(report)


def test_polars_meets_no_sum_of_no_values() -> None:
    """The basis is the group's, and the report no longer names the option as a dependency."""
    pytest.importorskip("sverify_polars")
    for frame in HELD.values():
        meaning = verified(T.v.sum().over(frame), "polars", ensures=False).meaning
        assert meaning is not None and meaning.verdict == sv.Verdict.PROVED, meaning
        assert meaning.bases.get("empty_group_aggregates") == "non-empty", meaning
    for name, value in OPEN.items():
        meaning = verified(value, "polars", ensures=False).meaning
        assert meaning is not None and "empty_group_aggregates" in meaning.open, (name, meaning)


def test_the_report_and_the_decision_read_one_condition() -> None:
    """A filter below gives the fact that the argument isn't NULL, which the decision reads; the
    list of what the plan depends on read the columns alone and named the option."""
    pytest.importorskip("sverify_polars")
    below = T.filter(_.m.notnull())
    plan = below.select("k", s=below.m.sum().over(WHOLE))
    report = sv.verify(plan, requires=REQUIRES, semantics="polars", counterexamples=0)
    assert report.meaning is not None and report.meaning.verdict == sv.Verdict.PROVED, str(report)
    assert "empty_group_aggregates" not in {d["option"] for d in report._depends or ()}


@pytest.mark.parametrize("engine", PROFILED)
def test_the_first_and_last_row_of_a_partition_have_a_value(engine: str) -> None:
    rows = [
        {"k": k, "i": 10 * k + j, "v": j - 1, "m": None, "x": 0.0} for k in (1, 2) for j in range(3)
    ]
    con = sv.connect()
    con.put("t", pa.Table.from_pylist(rows, T.schema().to_pyarrow()))
    for name, frame in HELD.items():
        report = verified(T.v.sum().over(frame), "portable")
        out = report.run(con, engine=engine).to_pylist()
        assert len(out) == len(rows) and all(r["s"] is not None for r in out), (name, out)
