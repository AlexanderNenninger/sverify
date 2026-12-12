"""Polars's `guard` raises natively, with no Python callback per batch
(#3825): a strict cast fails on a flagged row, and `collect` and
`sink_parquet` raise the issue it stands for."""

import polars as pl
import pytest

from sverify_polars import engine as E

A = pl.col("a")
LF = pl.LazyFrame({"a": list(range(300_000))})


def guarded(*found: E.Issue) -> pl.LazyFrame:
    return E.guard(LF, [E.Val(A, pl.Int64, found)])


def test_a_guard_runs_no_python() -> None:
    """The guard's plan has no Python UDF (`map_batches`, `map_elements`), on
    either engine, and the streaming plan runs it natively."""
    lf = guarded(E.issue(A < 0, E.DivisionByZero, "division by zero"))
    for engine in ("streaming", "in-memory"):
        plan = lf.explain(engine=engine, optimizations=E._OPTIMIZATIONS)
        assert "python_udf" not in plan, plan
    assert E.disallowed_fallbacks(lf) == []


def test_a_clean_frame_passes_whole() -> None:
    lf = guarded(E.issue(A < 0, E.DivisionByZero, "division by zero"))
    assert E.collect(lf).equals(LF.collect())


@pytest.mark.parametrize("sink", [False, True])
def test_a_flagged_row_raises_its_issue(sink: bool, tmp_path) -> None:
    lf = guarded(
        E.issue(A == -1, E.IntegerOverflow, "+ leaves 64 bits"),
        E.issue(A == 299_999, E.DivisionByZero, "division by zero"),
    )
    with pytest.raises(E.DivisionByZero, match=r"^division by zero \(1 flagged row\(s\)\)$"):
        if sink:
            E.sink_parquet(lf, str(tmp_path / "out.parquet"))
        else:
            E.collect(lf)


def test_a_row_raises_its_first_issue() -> None:
    """A row flagged twice raises the issue listed first, as an operator
    evaluating it would."""
    lf = guarded(
        E.issue(A == 7, E.IntegerOverflow, "* leaves 64 bits"),
        E.issue(A == 7, E.DivisionByZero, "division by zero"),
    )
    with pytest.raises(E.IntegerOverflow, match=r"^\* leaves 64 bits \(1 flagged row\(s\)\)$"):
        E.collect(lf)


def test_a_later_filter_does_not_hide_a_flagged_row() -> None:
    """The rows the operator evaluates stay checked when a filter after the
    guard drops them (no predicate pushdown past the guard)."""
    lf = guarded(E.issue(A == 5, E.DivisionByZero, "division by zero")).filter(A > 10)
    with pytest.raises(E.DivisionByZero):
        E.collect(lf)


def test_another_failed_cast_stays_polars_s_error() -> None:
    with pytest.raises(pl.exceptions.InvalidOperationError):
        E.collect(LF.select(pl.lit(1000, pl.Int64).cast(pl.Int8, strict=True) + A))
