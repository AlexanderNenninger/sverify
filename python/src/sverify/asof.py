"""ASOF joins, built from a join, a window and a filter.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.

Ibis's `asof_join` compiles to DuckDB's syntax. `asof_join` here states the
join as a plan the checker checks like any other, a range join plus
`ROW_NUMBER`:

1. join each left row with the right rows of the same `by` values whose `on`
   is at or before the left row's, at most `tolerance` earlier;
2. rank them per left row, latest first, and keep the first. A left row is
   a numbered row (`ROW_NUMBER()` ordered by `by` and `on`, an identity only), so rows
   that share their `by` and `on` values, or have a NULL `on`, each keep
   their own match.

That plan is what sverify proves. The checker reads the as-of join off the
plan (`Rel.asofSite`), and each engine's writer runs it in a sorted form
(#3824): DuckDB's `ASOF JOIN` and Polars's `join_asof` (`duckdb-asof-join`,
`polars-join-asof`), and on Spark a union of both sides and one window
(`spark-asof-union-window`), since Spark 4.3's own `ASOF JOIN` scans a `by`
group once per left row (`spark-asof-join-scan`, #3933). The range join's
pairs, each left row with every right row of its `by` group, are never
formed. At a tie on the right an engine picks one of the tied rows; the
report already says `deterministic` is false there.

No engine's as-of join takes a `tolerance`. DuckDB runs a join with one as
the plan's range join, which skips most pairs. Polars and Spark run their
sorted form, then the tolerance's condition on each matched pair: a left row's
latest earlier row is within the tolerance, or none is. They do so where the
tolerance needs no check, which a bound on the `on` column gives
(`on - tolerance` then cannot overflow; `verify` names the bound to state),
and refuse the join otherwise. Until #3833 Spark asks for more: a plan in which the checker
finds no runtime error at all.

An engine also refuses a join on a column type its as-of join is not probed
on: cast the column, or run the plan on another engine.

The plan is proved as any plan is. What an
ASOF join promises, stated in `ensures`, is proved for each plan by the
theorems every contract rests on (`docs/proofs.md`): `on_right <= on` and
`on - on_right <= tolerance` (`contract_sound`); `tests/test_asof.py` proves
the two. The plan computes one output row per left row. Sverify proves at most
one: a key of the left table is a key of the output (#1992), so
`unique(*by, on)` on the left gives it of the output. A `how="left"` join keeps
every left row: every result has as many rows as the left rows it numbers
(`AsofSite.left_exactly_one`, #1992). The ranking is only
determined when no two right rows tie: without a key on `(*by, on)` on the
right side these guarantees still hold for every pick of the tied rows,
and the report is not `deterministic`.
"""

from collections.abc import Sequence
from typing import Any, Literal

import ibis
import ibis.expr.types as ir

ROW = "_asof_row"
RANK = "_asof_rank"


def asof_join(
    left: ir.Table,
    right: ir.Table,
    on: str,
    by: str | Sequence[str] = (),
    tolerance: Any = None,
    *,
    how: Literal["left", "inner"] = "left",
) -> ir.Table:
    """Match each left row with the latest right row at or before it.

    `on` is the time column of both tables; rows match only when their `by`
    columns are equal and `left.on - tolerance <= right.on <= left.on`.
    The output has one row per left row, whatever its `by` and `on` values
    (an inner join drops the rows without a match). With `how="left"`, left
    rows without a match are kept with NULLs. A key of `left` that `requires`
    states is proved a key of the output. The output has the left columns,
    then the right ones except `by`, with clashing names suffixed `_right`
    (so `on_right` is the time of the match).

    Args:
        left: The table whose rows are matched; one output row per left row.
        right: The table to take the latest earlier row from. For the result
            to be determined, `requires` must give it a key on `(*by, on)`.
        on: The time column, of the same name in both tables.
        by: Columns that must be equal for rows to match, as one name or a
            sequence. Default: none.
        tolerance: How much earlier than the left row a match may be (an
            Ibis interval, or a number for numeric time columns). Default
            None: no limit. The join computes `on - tolerance`, which
            overflows at the type's smallest value; a contract infers the
            lower bound on the left `on` column that rules it out. On
            Polars and Spark a join with a tolerance runs under that bound,
            stated in `requires`.
        how: `"left"` (the default) keeps left rows without a match, with
            NULLs; `"inner"` drops them.

    Returns:
        An Ibis table expression, built from a range join and `ROW_NUMBER`,
        which each engine runs as its own as-of join.

    """
    by = [by] if isinstance(by, str) else list(by)
    # Names neither input has, so no user column is replaced or dropped (#4271).
    taken = {*left.columns, *right.columns}
    row, rank = _fresh(ROW, taken), _fresh(RANK, taken)
    # The number is an identity only, ordered by `by` and `on` so that a left
    # table keyed on them has no tie there and the report can stay deterministic.
    left = left.mutate(**{row: ibis.row_number().over(order_by=[left[c] for c in (*by, on)])})
    preds = [left[c] == right[c] for c in by] + [right[on] <= left[on]]
    if tolerance is not None:
        preds.append(right[on] >= left[on] - tolerance)
    joined = left.join(right, preds, how=how)
    # Ibis renames the right side's clashing columns to `<name>_right`.
    latest = ibis.window(group_by=[joined[row]], order_by=ibis.desc(joined[f"{on}_right"]))
    ranked = joined.mutate(**{rank: ibis.row_number().over(latest)})
    first = ranked.filter(ranked[rank] == 0)
    return first.drop(row, rank, *[f"{c}_right" for c in by if f"{c}_right" in first.columns])


def _fresh(name: str, taken: set[str]) -> str:
    """`name`, with `_` appended until no column in `taken` has it."""
    while name in taken:
        name += "_"
    return name
