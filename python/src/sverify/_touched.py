"""Touched-group recompute: an aggregate without delta rules, maintained at
the cost of the groups a batch touches.

Internal: not part of sverify's public API.

A view that ends in an aggregate (under filters, projections and sorts of
its output rows that read only their own row, and keep the group keys) and
whose input has delta rules is maintained in three steps per batch:

1. the input's change, from the input's delta plans;
2. the group keys of the rows it inserts or deletes (`keys`);
3. the view over the new input rows with those keys, a semi-join on the
   keys with NULLs equal (`recompute`). These rows replace the view's rows
   of the same keys.

Groups are independent, so this is the full recomputation for any measure
(`TouchedGroups.touched_sound` and `TouchedGroups.touched_eval` in
`analysis/Sverify/Analysis/TouchedGroups.lean`). Filters and projections over the
aggregate act on each output row, and keep the group keys, so they keep the
split. This module is trusted glue: it recognises the shape on the Ibis
expression and builds the three plans, which Lean checks as it checks any
plan.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import ibis
import ibis.expr.operations as ops
import ibis.expr.types as ir

from sverify._linear import equal_or_both_null, held_schema, held_table
from sverify._meta import fresh
from sverify._retention import (
    OTHER_GROUPS,
    _aggregate,
    _bucket,
    _group_local,
    _own_tree,
    _row_local,
    _step_names,
    _under,
)

SQL = "the view is SQL; touched groups need an Ibis expression"
#: The columns of `<view>$range`: the input rows' first and last time, and the output rows'.
_FRAME = ("__lo", "__hi", "__olo", "__ohi")
NOT_AGGREGATE = "not an aggregate or a window under filters and projections of its rows"


@dataclass(frozen=True)
class Touched:
    """The plans that maintain a view by touched groups."""

    columns: list[str]
    """The view's columns that hold the group keys, in key order."""
    deltas: list[str]
    """The delta plans of the aggregate's input."""
    input_names: list[str]
    """The input's columns."""
    keys: str | None
    """The distinct group keys `k0, k1, …` of the rows of table `<view>$in`
    (the input's columns); None for a window without PARTITION BY."""
    recompute: str | None
    """The view over the input rows whose keys are rows of `<view>$keys`;
    None for a window without PARTITION BY."""
    ranged: Ranged | None = None
    """With a time bucket among the keys: `recompute` that reads only the
    input rows in the touched buckets' time range."""
    framed: Framed | None = None
    """For windows with bounded RANGE frames over one time column: the rows
    near the change, recomputed (`TouchedFrames.framed_batch`)."""
    rows: ir.Table | None = None
    """The input rows `recompute` reads."""
    view: Callable[[ir.Table], ir.Table] | None = None
    """The view over a table of input rows: `recompute` is that of `rows`."""


@dataclass(frozen=True)
class Framed:
    """Windows whose frames are bounded RANGE frames over the time column
    `ts` of the input, from `start` to `end` around each row (signed: a
    frame of 10 minutes preceding to the current row is `-10 min, 0`).

    A row inserted or deleted at time `t` lies in the frames of the output
    rows from `t - end` to `t - start`. So for a batch whose changed rows
    span `[t0, t1]`, `plan` recomputes the output rows of the touched
    partitions with time in `[t0 - end, t1 - start]` (`olo`, `ohi` of
    the one-row table `<view>$range`, whose columns are `bounds`) from the
    input rows in that span widened by the frame (`lo`, `hi`), and these
    rows replace the state's rows of those partitions and times.

    That the other output rows keep their values, and the recomputed ones
    get their full values, is `TouchedFrames.framed_batch` in
    `analysis/Sverify/Analysis/TouchedFrames.lean`: a window value depends only on the
    rows of its partition in its frame (`TouchedFrames.outRow_local`). It
    assumes no two input rows tie on the partition columns and `ts`, and
    `start ≤ 0 ≤ end`, so `_frame` widens the span to hold the row itself.
    A batch with a NULL time recomputes whole partitions instead."""

    ts: str
    """The input's time column."""
    column: str
    """The view's column that is it unchanged."""
    start: timedelta
    end: timedelta
    plan: str
    rows: ir.Table
    """The input rows `plan` reads."""
    bounds: tuple[str, ...]
    """The names of `lo`, `hi`, `olo` and `ohi`: none of the user's columns'."""


@dataclass(frozen=True)
class Ranged:
    """`Touched.recompute` over the input rows whose time column lies in the
    range of the one-row table `<view>$range` (`bounds`: `lo`, `hi`): the rows of
    the buckets from `lo` up to `hi`, a superset of the touched buckets' rows,
    since a bucket starting at `b` holds the times in `[b, b + width)`
    (`Retention.bucket_le`, `Retention.lt_bucket_add`). The semi-join on the
    keys still picks the exact rows; the range lets the engine skip the
    others while it scans."""

    key: int
    """Which key is the bucket."""
    width: timedelta
    plan: str
    rows: ir.Table
    """The input rows `plan` reads."""
    bounds: tuple[str, ...]
    """The names of `lo` and `hi`: none of the user's columns'."""


def _bounds(
    name: str, stems: Sequence[str], dtype: Any, *taken: Sequence[str]
) -> tuple[ir.Table, tuple[str, ...]]:
    """The one-row table `<view>$range` with a column for each of `stems`, none
    of them named as a user's column of `taken` (#5807), and those names."""
    names = tuple(fresh(s, itertools.chain(*taken)) for s in stems)
    return ibis.table(dict.fromkeys(names, dtype), name=f"{name}$range"), names


def names_a_bound(query: ir.Table | str) -> bool:
    """Whether a step of `query`, a table it reads and its output included, has a column
    with the name of a bound of a range (#5807). SQL is never kept by touched groups."""
    return any(c.lower() in _FRAME for c in _step_names(query))


def plan(name: str, query: ir.Table | str) -> Touched | str:
    """How to maintain the view `name` of `query` by touched groups, or why
    it cannot be."""
    from sverify._unsupported import UnsupportedError

    try:
        return _planned(name, query, lambda a, b: a.identical_to(b))
    except UnsupportedError:
        return _planned(name, query, equal_or_both_null)


def _planned(name: str, query: ir.Table | str, same: Callable[[Any, Any], Any]) -> Touched | str:
    """`plan`, with `same` for the join of a row's keys with the touched ones."""
    from sverify.engine import NotIncrementalError, delta_plans, plan_json, written_plan
    from sverify.ibis_substrait.prune import narrowed

    if isinstance(query, str):
        return SQL
    found = _split(query.op())
    if isinstance(found, str):
        return found
    node, by, names, what = found
    if missing := [g for g in by if g not in names]:
        key = "group" if what == "aggregate" else "partition"
        return f"the view does not output the {key} key {missing[0]} unchanged"
    parent = narrowed(node.parent.to_expr())  # type: ignore[attr-defined]
    try:
        deltas = delta_plans(plan_json(None, parent))  # type: ignore[arg-type]
    except NotIncrementalError as e:
        return f"the {what}'s input has no delta rules ({e})"
    groups = list(by.values())
    agg: Any = node
    hole = ibis.table(parent.schema(), name=f"{name}$hole").op()

    def view_over(narrowed: ir.Table) -> ir.Table:
        # Through a placeholder: `narrowed` holds the input itself.
        return query.op().replace({agg.parent: hole}).replace({hole: narrowed.op()}).to_expr()  # type: ignore[attr-defined]

    def over(narrowed: ir.Table) -> str:
        return written_plan(plan_json(None, view_over(narrowed)))  # type: ignore[arg-type]

    keys = recompute = ranged = touched = near = None
    if groups:
        rows = held_table(parent, f"{name}$in")
        k = rows.select(
            **{f"k{i}": g.replace({agg.parent: rows.op()}).to_expr() for i, g in enumerate(groups)}
        ).distinct()
        keys = written_plan(plan_json(None, k))  # type: ignore[arg-type]
        touched = ibis.table(held_schema(k), name=f"{name}$keys")
        on = [same(g.to_expr(), touched[f"k{i}"]) for i, g in enumerate(groups)]  # type: ignore[union-attr]
        near = parent.semi_join(touched, on)
        recompute = over(near)
        ranged = _ranged(name, agg, groups, touched, over, same)
    framed = None
    if what == "window" and (frame := _frame(agg)) is not None:
        f, start, end = frame
        col = next((names[n] for n, v in agg.values.items() if v == f and n in names), None)
        if col is not None:
            over_columns = (view_over, query.columns)
            framed = _framed(name, agg, groups, touched, *over_columns, same, f, col, start, end)
    if recompute is None and framed is None:
        return "the windows have no PARTITION BY and no bounded RANGE frame over a time column"
    return Touched(
        columns=[names[g] for g in by],
        deltas=deltas,
        input_names=list(parent.columns),
        keys=keys,
        recompute=recompute,
        ranged=ranged,
        framed=framed,
        rows=near,
        view=view_over,
    )


def _frame(proj: Any) -> tuple[ops.Field, timedelta, timedelta] | None:
    """The time column, start and end of the windows' frames, if each is a
    window aggregate over a bounded RANGE frame ordered by the same input
    timestamp column ascending."""
    from sverify.ibis_substrait.windows import _interval_offset
    from sverify.plan_json import Unsupported

    wins = [w for v in proj.values.values() for w in v.find(ops.WindowFunction, filter=_own_tree)]
    fields, starts, ends = set(), [], []
    for w in wins:
        if not isinstance(w.func, ops.Reduction) or w.how != "range" or len(w.order_by) != 1:
            return None
        key = w.order_by[0]
        if not key.ascending or not isinstance(key.arg, ops.Field):
            return None
        dtype: Any = key.arg.dtype
        if key.arg.rel != proj.parent or not dtype.is_timestamp():
            return None
        if w.start is None or w.end is None:
            return None
        try:
            s, e = (_interval_offset(b.value) for b in (w.start, w.end))
        except Unsupported:
            return None
        starts.append(timedelta(microseconds=-s if w.start.preceding else s))
        ends.append(timedelta(microseconds=-e if w.end.preceding else e))
        fields.add(key.arg)
    if len(fields) != 1:
        return None
    # The span holds the row itself (`TouchedFrames.framed_sound` needs
    # `start ≤ 0 ≤ end`): the recompute must read the rows it outputs.
    return fields.pop(), min(*starts, timedelta(0)), max(*ends, timedelta(0))


def _framed(name, proj, groups, touched, view_over, columns, same, f, col, start, end) -> Framed:
    """`Framed` for windows over the input's time column `f`; `columns` are the view's."""
    from sverify.engine import plan_json, written_plan

    parent = proj.parent.to_expr()
    dtype = f.dtype
    bounds, names = _bounds(name, _FRAME, dtype, parent.columns, columns)
    lo, hi, olo, ohi = names
    j = parent.cross_join(bounds)
    inside = j.filter(j[f.name] >= j[lo], j[f.name] <= j[hi]).select(*parent.columns)
    if groups:
        on = [
            same(g.replace({proj.parent: inside.op()}).to_expr(), touched[f"k{i}"])
            for i, g in enumerate(groups)
        ]
        inside = inside.semi_join(touched, on)
    q = view_over(inside)
    jq = q.cross_join(bounds)
    out = jq.filter(jq[col] >= jq[olo], jq[col] <= jq[ohi]).select(*q.columns)
    return Framed(f.name, col, start, end, written_plan(plan_json(None, out)), inside, names)  # type: ignore[arg-type]


def _split(
    op: ops.Relation,
) -> tuple[ops.Relation, dict[str, ops.Value], dict[str, str], str] | str:
    """The relation a view ends in whose rows split by key: an aggregate
    (its GROUP BY), or a projection whose window functions all share one
    PARTITION BY. Returns it, its keys by the name of the column that holds
    each, the view's column for each of its columns, and what it is; or why
    the view has no such relation."""
    found = _aggregate(op)
    if found is not None:
        agg, names = found
        if not agg.groups:
            return "the aggregate has no GROUP BY"
        if not _row_local(list(agg.groups.values()), agg.parent):
            return "a grouping key reads other rows"
        if not _group_local(list(agg.metrics.values()), agg.parent):
            # A change to another relation alone touches no group (#4322).
            return OTHER_GROUPS
        return agg, dict(agg.groups), names, "aggregate"
    found = _under(op, _windowed)
    if found is None:
        return NOT_AGGREGATE
    proj, names, _filtered = found
    assert isinstance(proj, ops.Project)
    wins = [w for v in proj.values.values() for w in v.find(ops.WindowFunction, filter=_own_tree)]
    parts = {tuple(w.group_by) for w in wins}
    if len(parts) != 1:
        return "the window functions do not share one PARTITION BY"
    part = next(iter(parts))
    if not part and _frame(proj) is None:
        return "the windows have no PARTITION BY and no bounded RANGE frame over a time column"
    if not _group_local(list(proj.values.values()), proj.parent):
        return "a window reads another relation"
    if any(isinstance(w.func, ops.Analytic) and not w.order_by for w in wins):
        return "an analytic window function has no ORDER BY"
    by = {}
    for p in part:
        name = next((n for n, v in proj.values.items() if v == p), None)
        if name is None:
            return "the view does not output its PARTITION BY keys"
        by[name] = p
    return proj, by, names, "window"


def _windowed(op: ops.Relation) -> bool:
    return isinstance(op, ops.Project) and any(
        v.find(ops.WindowFunction, filter=_own_tree) for v in op.values.values()
    )


def _ranged(name, agg, groups, touched, over, same) -> Ranged | None:
    """`Ranged` for the first key that is a fixed-width time bucket of an
    input column, if one is."""
    for i, g in enumerate(groups):
        b = _bucket(g)
        if isinstance(b, str) or b[0].rel != agg.parent:
            continue
        f, width, _origin, naive = b
        if naive:
            # A bucket of an instant's UTC wall clock: its bounds are naive
            # and the column an instant, which no comparison takes (#4321).
            # The recompute then reads every row.
            continue
        parent = agg.parent.to_expr()
        dtype = touched[f"k{i}"].type()
        bounds, names = _bounds(name, _FRAME[:2], dtype, parent.columns)
        lo, hi = names
        joined = parent.cross_join(bounds)
        col = joined[f.name]
        inside = joined.filter(col >= joined[lo], col < joined[hi]).select(*parent.columns)
        on = [
            same(g.replace({agg.parent: inside.op()}).to_expr(), touched[f"k{j}"])  # type: ignore[union-attr]
            for j, g in enumerate(groups)
        ]
        near = inside.semi_join(touched, on)
        return Ranged(i, width, over(near), near, names)
    return None
