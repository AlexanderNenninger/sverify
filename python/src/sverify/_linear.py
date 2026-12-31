"""Delta rules for `COUNT`, `SUM`, `AVG`, `MIN`, `MAX` and `DISTINCT`
(#248, stages 1 and 2).

Internal: not part of sverify's public API.

`COUNT` and exact `SUM` per group are linear over Z-sets, so a view that
ends in such an aggregate keeps a state beside its rows, one row per group:
the group's keys `k0, k1, …`, its number of input rows (`__count`), and for
each measure the number of values it adds up (`__n0`, …: rows that pass its
`FILTER`, with a non-NULL argument) and their sum (`__s0`, …). `DISTINCT` is
the same with every column a key and no measures: a count per row. A
`DECIMAL` `AVG` keeps the sum and the count of its values, and divides them
when it finishes, as the model computes it (`Parse.decimalAvgs`). A `MIN`
or `MAX` keeps the extreme of its values in `__s`. A `SUM`, `AVG`, `VAR`,
`STDDEV`, `COVAR` or `CORR` of doubles keeps its exact moments as limb rows
of the state (`sverify._exact_sum`, `LinearAgg.no_drift`): `contrib` adds
each changed row's limbs to its group's (`__l` the limb's code, `__v` its
value), and `__s` is the value finished from them.

A batch updates the state at the cost of the change. Only two steps
read the view's input, step 1 where the input is a join, and step 4:

1. the input's change, from the input's delta plans (`deltas`);
2. each changed row's contribution to its group, its weight times its
   values, or for `MIN` and `MAX` the value itself (`contrib`);
3. the touched groups' old state plus the contributions, added up per group
   (`merge`; `MIN` and `MAX` take the extreme): the new state of those
   groups;
4. with a `MIN` or `MAX`, the groups the change deletes from are recomputed
   on the new input instead (`regroup`): a deleted extreme leaves no trace
   of the next one in the state;
5. the view's rows of the touched groups that still have rows, from the new
   state (`finish`). These replace the view's rows of the same keys.

Lean proves that the state of the old input plus the state of the change
finishes to the aggregate (or `DISTINCT`) of the new input, groups appearing
and disappearing included (`LinearAgg.aggregate_maintained` and
`LinearAgg.distinct_maintained` in `analysis/Sverify/Analysis/IncrementalAgg.lean`), and
with `MIN` and `MAX`, that merging the groups a batch only inserts into and
recomputing the others gives the aggregate too
(`ExtremeAgg.extreme_maintained` in `analysis/Sverify/Analysis/IncrementalMinMax.lean`).
A projection that finishes an `AVG` keeps that (`ExtremeAgg.map_maintained`).
This module is trusted glue: it recognises the shape on the Ibis expression
and builds the plans. The checker parses and writes them (`written_plan`) and
does not contract-check them, so a view's report is its batch query's. A refresh
can raise where the report lists no issue; it then applies nothing.

The maintained sum is the exact sum of the group's values. An integer
`SUM`'s state is BIGINT, and the batch's arithmetic is wide (`WIDE`, ruling
485): `contrib` multiplies each value by its row's weight at 38 digits,
`merge` adds the old state and the contributions up at 38 digits, and the
group's sum is narrowed back to BIGINT where it becomes the state (`init`,
`merge`, `regroup`). The narrowing raises exactly when the group's sum over
the new input leaves 64 bits: the check a full recompute makes on the data
(`Report.assumed`). A product of two 64-bit integers is below 2^126 <
10^38, so the wide product never raises; the wide sum raises only past 38
digits, which takes changed rows of one group, counted with their weights,
of more than about 1.08 * 10^19 (more than 2^63): two rows of weight near
2^63 reach it.

A decimal `SUM`'s state is held at its state's type, DECIMAL(min(38, p + 10),
s), in every plan that reads or writes it. Where that type has fewer than 38
digits (p of 27 or fewer), the state decides the sum's overflow on a batch,
as for an integer `SUM` (ruling 489): `contrib` gives each contribution, and
`merge` and `regroup` each group's sum, at DECIMAL(38, s), and the store
tests the sum against the state's type where a batch makes the state
(`fitted`), so a refresh that maintains the view takes no whole-input check
for it. A build (`init`: a first run, a replan, a recompute) reads the whole
input anyway: it checks the sum there first, then `init` narrows it to the
state's type in its plan, and the state stays on the engine (ruling 489 D9).

The product of a value and its weight is computed at the plan's type for
DECIMAL(q, s) times the weight, as before; a product at 38 digits would pass
38 with the weight's, where Spark rounds it and the writer refuses the plan.
Its unscaled value is below 10^(p + 19), and its type has at least
min(38, p + 29) digits: below 20 digits (p of 19 or fewer) it cannot leave its
type, and from 20 to 27 digits it leaves it only with a weight of
10^(38 - p) or more, one row counted that many times. There the statement
stops, as a SUM at DECIMAL(38, s) past 38 digits does; neither wraps or
rounds (duckdb-decimal-arith, polars-decimal-arith, spark-decimal-arith
under ANSI, which the Spark profile sets). `finish` still casts the sum to
Ibis's type for it, DECIMAL(38, max(s, 2)), before the query above the
aggregate reads it: where the scale is below 2 and the state has more than 36
integer digits, a group's sum of 10^36 or more stops the refresh in `finish`,
and nothing is committed (#4759). One decided case is under that limit,
DECIMAL(27, 0): its state, DECIMAL(37, 0), can hold a sum the store's test
accepts and `finish` stops.

A decimal `SUM` whose state is already 38 digits has no wider type: a batch
whose product with a weight, or whose sum of terms, passes 38 digits stops
the refresh though the group's sum may fit, and nothing is committed
(#4739, ruling 487). Polars holds on a fired check; DuckDB stops with its
own error in `contrib`'s product, and Spark in the whole-input check of the
assumed preconditions, whose decimal `SUM` overflows on a partial sum.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

import ibis
import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import ibis.expr.types as ir
import pyarrow as pa

from sverify import _decimals, _exact_sum
from sverify._meta import WEIGHT, fresh
from sverify._retention import _aggregate, _own_tree, _row_local, _under
from sverify._unsupported import UnsupportedError

COUNT = "__count"


@dataclass(frozen=True)
class Linear:
    """The plans that maintain a view from its group state."""

    what: str
    """"aggregate" or "distinct"."""
    keys: list[str]
    """The state's key columns `k0, k1, …`."""
    columns: list[str]
    """The view's columns that hold the keys, in key order."""
    deltas: list[str]
    """The delta plans of the aggregate's (or `DISTINCT`'s) input."""
    input_names: list[str]
    """The columns of the input's change: the input's, then the weight's, under a name
    that none of them has (#5870)."""
    init: str
    """The state, from the whole input."""
    contrib: str
    """Each row of `<view>$in` (the input's columns, then `__weight`) as its
    contribution to its group's state."""
    merge: str
    """The rows of `<view>$old` (state rows) and `<view>$contrib`
    (contributions), added up per group."""
    finish: str
    """The view's rows of the groups in `<view>$state` with rows."""
    regroup: str | None = None
    """With a `MIN` or `MAX`: the state of the groups in `<view>$keys`, from
    the whole (new) input. A batch that deletes from a group recomputes its
    state with it; the others merge."""
    exact: tuple[_exact_sum.Exact, ...] = ()
    """The `SUM`s, `AVG`s and statistical aggregates of doubles: their exact
    moments are limb rows of the state (`sverify._exact_sum`), and their
    `__s` is the finished value."""
    decided: frozenset[str] = frozenset()
    """The columns of the sums whose type the state decides (`decides`), by
    name: an integer `SUM`'s on every path, and a decimal `SUM` or `AVG`'s
    below 38 digits on a batch only (ruling 489 B5, D10). A refresh that
    maintains a view whose every sum is among them takes no whole-input
    check for a sum's overflow; a build (`init`: a first run, a replan, a
    recompute) still checks a decimal sum on the whole input first, and
    `init` narrows it to the state's type in its plan, so the state stays on
    the engine (D9)."""
    wide: dict[str, dt.DataType] = field(default_factory=dict)
    """The state's `__s` columns that `contrib`, `merge` and `regroup` give
    at a wider type than the state holds (`_at`), by the state's type: an
    integer `SUM`'s, which the plans narrow to BIGINT, and a decided decimal
    sum's, which `init` narrows in its plan and the store tests and narrows
    after `merge` and `regroup` (`fitted`, ruling 489 B3, D10)."""
    sums: dict[str, str] = field(default_factory=dict)
    """What each integer and decimal sum the state keeps assumes, as a report
    names it (`sum(x) fits 64 bits in every group`), by its `__s` column. A
    check that fires while `init`, `merge` or `regroup` runs breaks one of
    them (ruling 485)."""


def _model_type(op: ops.Value) -> Any:
    """`exact(op)`, refused where it may not hold every value of `op`: a state would round them."""
    from sverify.ibis_substrait._base import exact, untyped

    if (found := untyped(op)) is not None:
        raise UnsupportedError(
            f"sverify doesn't know the decimal places of {type(found).__name__}; "
            "cast it to DECIMAL(p, s)",
            construct="CAST",
        )
    return exact(op)


def held_type(op: ops.Value) -> dt.DataType:
    """The type of a table's column that holds the values of `op`: Ibis's, but the model's
    where a decimal of Ibis's type can't hold them all. Ibis types `d * d` with the scale of
    `d`, and the product has more: a refresh that read or wrote it at Ibis's type rounded
    it (#5678). Refused where `exact` doesn't know the model's."""
    from sverify.ibis_substrait._base import holds

    ours, model = op.dtype, _model_type(op)
    return ours if holds(ours, model) else model.copy(nullable=ours.nullable)


def held_schema(rows: ir.Table) -> dict[str, dt.DataType]:
    """The schema of a table that holds `rows` (`held_type`)."""
    return {c: held_type(ops.Field(rows.op(), c)) for c in rows.columns}


def equal_or_both_null(a: Any, b: Any) -> Any:
    """`a.identical_to(b)` in the form that is written back beside decimal
    arithmetic, where `identical_to` is refused (#2508)."""
    return (a == b) | (a.isnull() & b.isnull())


def held_table(rows: ir.Table, name: str, weight: str | None = None) -> ir.Table:
    """The table `name` of `rows`: their columns, each at the type that holds it, then
    `weight`, where a name is given. An expression over `rows` reads it with the types it
    was written for."""
    from sverify.ibis_substrait._base import AsIbis

    held = held_schema(rows)
    table = ibis.table({**held, weight: "int64"} if weight else held, name=name)
    seen = {c: AsIbis(table[c].op(), t) for c, t in rows.schema().items() if held[c] != t}  # type: ignore[abstract]
    return table.mutate(**{c: v.to_expr() for c, v in seen.items()}) if seen else table


WIDE = dt.Decimal(38, 0)
"""The type an integer `SUM`'s contributions and sums are computed in."""

MAX_DIGITS = 38
"""The most digits a decimal has on every engine."""


#: Why a view has no state per group when it is not one this module keeps:
#: the checker's refusal of its delta rules says more (`IncrementalView`).
SQL = "the view is SQL"
NOT_AGGREGATE = "not an aggregate or DISTINCT under filters and projections of its rows"


def plan(name: str, query: ir.Table | str) -> Linear | str:
    """How to maintain the view `name` of `query` from a group state, or why
    it cannot be."""
    from sverify.engine import NotIncrementalError, delta_plans, plan_json, written_plan
    from sverify.ibis_substrait._base import AsFloat, AsIbis, holds
    from sverify.ibis_substrait._base import exact as exact_type
    from sverify.ibis_substrait.core import DecimalDiv
    from sverify.ibis_substrait.prune import narrowed

    if isinstance(query, str):
        return SQL
    found = _split(query.op())
    if isinstance(found, str):
        return found
    node, groups, measures, names, what = found
    if missing := [g for g in groups if g not in names]:
        return f"the view does not output the key {missing[0]} unchanged"
    parent = narrowed(node.parent.to_expr())
    try:
        deltas = delta_plans(plan_json(None, parent))  # type: ignore[arg-type]
    except NotIncrementalError as e:
        return f"the {what}'s input has no delta rules ({e})"

    def write(expr: ir.Table) -> str:
        return written_plan(plan_json(None, expr))  # type: ignore[arg-type]

    keys = [f"k{i}" for i in range(len(groups))]
    if any(g.dtype.is_floating() and exact_type(g).is_decimal() for g in groups.values()):
        # The state would hold the key as a double, which two keys may share.
        return "a grouping key is a decimal that Ibis types float64"

    exact = tuple(
        _exact_sum.Exact(i, m.kind, m.sample, m.sqrt, _shown(m), _arg_names(m))
        for i, m in enumerate(measures)
        if m.kind in EXACT_KINDS
    )
    if exact and any(m.kind in ("min", "max") for m in measures):
        return (
            "a SUM, AVG or statistical aggregate of doubles beside a MIN or MAX: the touched "
            "groups are recomputed"
        )
    for m in measures:
        if m.kind in ("min", "max") and not m.state.nullable:
            # The state would be NULL where no row counts (#5225).
            return f"{m.name} is a {m.kind.upper()} of a column that is never NULL"

    def contributions(rows: ir.Table, weight: Any = None) -> ir.Table:
        """Each row's contribution, times its `weight` (None: 1)."""

        def own(v: ops.Value) -> ir.Value:
            return v.replace({node.parent: rows.op()}).to_expr()  # type: ignore[attr-defined]

        cols: dict[str, Any] = {k: own(g) for k, g in zip(keys, groups.values(), strict=True)}
        one = ibis.literal(1, "int64")
        cols[COUNT] = one if weight is None else weight
        for i, m in enumerate(measures):
            cond: Any = ibis.literal(True) if m.arg is None else own(m.arg).notnull()
            if m.arg2 is not None:
                cond = cond & own(m.arg2).notnull()
            if m.where is not None:
                passes: Any = own(m.where)
                cond = cond & passes.fill_null(False)
            zero = ibis.literal(0, "int64")
            cols[f"__n{i}"] = ibis.ifelse(cond, cols[COUNT], zero)
            if m.kind == "count" or m.arg is None:
                value = zero
            elif m.kind in ("min", "max"):
                # The extreme of the values; a delete recomputes the group.
                value = ibis.ifelse(cond, own(m.arg).cast(m.state), ibis.null(m.state))
            elif m.kind in EXACT_KINDS:
                # The value itself (a pair's second in `__t`): the weight is in
                # `__n`, and the exact moments are added up outside the engine
                # (`sverify._exact_sum`).
                value = ibis.ifelse(cond, own(m.arg).cast(m.state), ibis.null(m.state))
                if m.arg2 is not None:
                    second = ibis.ifelse(cond, own(m.arg2).cast(m.state), ibis.null(m.state))
                    cols[f"__t{i}"] = second
            else:
                # An integer SUM's product is wide (ruling 485); a decimal's is
                # at the state's type, as before, and only its sum is wide
                # (ruling 489): a product at 38 digits is past 38 with the
                # weight's, where Spark rounds it and the writer refuses it.
                t = _at(m)
                v = own(m.arg).cast(t if _wide(m) else m.state)
                v = v if weight is None else v * weight
                value = ibis.ifelse(cond, v.cast(t), ibis.literal(0, t))
            cols[f"__s{i}"] = value
            if m.arg2 is not None:
                # `__t` after `__s`, as the state's columns are.
                cols[f"__t{i}"] = cols.pop(f"__t{i}")
        main = rows.select(**cols)
        if not exact:
            return main
        # A double SUM, AVG or statistical aggregate: its exact moments as limb
        # rows beside the group's own row (`sverify._exact_sum`).
        main = main.mutate(
            **{
                _exact_sum.CODE: ibis.null("int32"),
                _exact_sum.VALUE: ibis.literal(Decimal(0), _exact_sum.LIMB_TYPE),
            }
        )
        pre: dict[str, Any] = {k: cols[k] for k in keys}
        pre["__w"] = cols[COUNT]
        specs = []
        for e in exact:
            m = measures[e.index]
            pre[f"__ok{e.index}"] = ibis.ifelse(cols[f"__n{e.index}"] != 0, 1, 0)
            pre[f"__x{e.index}"] = cols[f"__s{e.index}"]
            second = None
            if m.arg2 is not None:
                pre[f"__y{e.index}"] = cols[f"__t{e.index}"]
                second = f"__y{e.index}"
            specs.append((e, f"__x{e.index}", second, f"__ok{e.index}"))
        parts = _exact_sum.limbs(rows.select(**pre), keys, specs)
        schema = main.schema()
        filler = {
            c: ibis.literal(0, t) if c == COUNT or c.startswith("__n") else ibis.null(t)
            for c, t in schema.items()
            if c not in (*keys, _exact_sum.CODE, _exact_sum.VALUE)
        }
        for i, m in enumerate(measures):
            if m.kind not in EXACT_KINDS and f"__s{i}" in filler:
                filler[f"__s{i}"] = ibis.literal(0, schema[f"__s{i}"])
        parts = parts.select(
            **{c: filler[c] if c in filler else parts[c].cast(t) for c, t in schema.items()}
        )
        return main.union(parts, distinct=False)

    def added(rows: ir.Table) -> ir.Table:
        sums: dict[str, Any] = {COUNT: rows[COUNT].sum()}
        for i, m in enumerate(measures):
            s = rows[f"__s{i}"]
            sums[f"__n{i}"] = rows[f"__n{i}"].sum()
            # An exact measure's `__s` is replaced by its finished value. Ibis
            # types a decimal's SUM wider than the state: keep the state's type,
            # which the plans that read the state declare (ruling 489 A).
            if m.kind == "min":
                sums[f"__s{i}"] = s.min()
            elif m.kind in ("max", *EXACT_KINDS):
                sums[f"__s{i}"] = s.max()
            elif m.state is not None and m.state.is_decimal():
                sums[f"__s{i}"] = s.sum().cast(_at(m))
            else:
                sums[f"__s{i}"] = s.sum()
            if m.arg2 is not None:
                sums[f"__t{i}"] = rows[f"__t{i}"].max()
        if not exact:
            return rows.group_by(keys).aggregate(**sums)
        # `SUM` skips a NULL, so a limb with one is made NULL (#5876). Ibis types a
        # decimal's SUM wider than the plan does: keep the limb's.
        v = rows[_exact_sum.VALUE]
        sums[_exact_sum.VALUE] = ibis.ifelse(
            rows.count() == v.count(), v.sum(), ibis.null(v.type())
        ).cast(_exact_sum.LIMB_TYPE)
        out = rows.group_by([*keys, _exact_sum.CODE]).aggregate(**sums)
        # A limb that adds up to 0 is no row: the state is the same for the
        # same rows, whatever came and went. A NULL limb, where an engine
        # let a value overflow, stays for the finish to refuse.
        limb = out[_exact_sum.VALUE]
        out = out.filter(out[_exact_sum.CODE].isnull() | limb.isnull() | (limb != 0))
        return out.select(*rows.columns)

    wide = {f"__s{i}": m.state for i, m in enumerate(measures) if _at(m) != m.state}
    ints = [c for c, t in wide.items() if t == dt.int64]

    def narrowed(rows: ir.Table) -> ir.Table:
        """`rows` with each integer `SUM` narrowed to the state's BIGINT,
        which raises where a group's sum left 64 bits. A decided decimal
        sum stays wide: the store tests it (`fitted`, ruling 489 B4)."""
        return rows.mutate(**{c: rows[c].cast("int64") for c in ints}) if ints else rows

    def built(rows: ir.Table) -> ir.Table:
        """`init`'s rows at the state's types: a decided decimal sum narrowed
        too, after the whole-input check a build makes (ruling 489 D9)."""
        rows = narrowed(rows)
        decimals = {c: t for c, t in wide.items() if c not in ints}
        return (
            rows.mutate(**{c: rows[c].cast(t) for c, t in decimals.items()}) if decimals else rows
        )

    init = built(added(contributions(parent)))
    weight = fresh(WEIGHT, parent.columns)
    changed = held_table(parent, f"{name}$in", weight)
    contrib = contributions(changed, changed[weight])
    if exact:
        # Added up per group and limb in the engine: what reaches the driver
        # is bounded by the touched groups, not the changed rows (#1447).
        contrib = added(contrib)
    if wide:
        # Each wide sum at its own type, as the store gives it (`wide_type`):
        # Ibis types a decimal's SUM wider than the plan does.
        widened = {c: dt.Decimal(MAX_DIGITS, getattr(t, "scale", 0) or 0) for c, t in wide.items()}
        contrib = contrib.mutate(**{c: contrib[c].cast(t) for c, t in widened.items()})
    # The state's schema: the contributions', each wide sum at its state's type.
    at = held_schema(contrib)
    held = {c: wide.get(c, t) for c, t in at.items()}
    old = ibis.table(held, name=f"{name}$old")
    new = ibis.table(at, name=f"{name}$contrib")
    old = old.mutate(**{c: old[c].cast(at[c]) for c in wide}) if wide else old
    merge = write(narrowed(added(old.union(new, distinct=False))))
    regroup = None
    if any(m.kind in ("min", "max") for m in measures):
        # The groups a batch deletes from, recomputed on the new input.
        touched = ibis.table({k: at[k] for k in keys}, name=f"{name}$keys")
        whole = contributions(parent)

        on = [equal_or_both_null(whole[k], touched[k]) for k in keys]
        regroup = write(narrowed(added(whole.semi_join(touched, on))))
    state = ibis.table(held, name=f"{name}$state")
    live = state.filter(state[COUNT] > 0)
    schema = node.schema  # type: ignore[attr-defined]
    out: dict[str, Any] = {}
    for k, g in zip(keys, groups, strict=True):
        out[g] = live[k]
    for i, m in enumerate(measures):
        n, s = live[f"__n{i}"], live[f"__s{i}"]
        if m.kind == "count":
            out[m.name] = n
        elif m.kind in ("min", "max"):
            out[m.name] = s
        elif m.kind in EXACT_KINDS:
            # Finished from the exact moments, NULL where Lean's is
            # (`sverify._exact_sum.finish`).
            out[m.name] = s
        elif m.kind == "avg":
            # The sum and count are table columns here, so the parser reads the quotient as
            # the checked decimal, and the check cannot fire on a maintained state.
            mean = DecimalDiv(s.op(), n.op(), m.to).to_expr()  # type: ignore[abstract]
            out[m.name] = ibis.ifelse(n == 0, ibis.null(m.to), mean)
        else:
            out[m.name] = ibis.ifelse(n == 0, ibis.null(m.state), s)
        if isinstance(m.state, dt.Decimal) and schema[m.name].is_floating():
            # `sum(i * 0.1)`: a decimal still to what the view computes from it.
            out[m.name] = AsFloat(out[m.name].op()).to_expr()  # type: ignore[abstract]
    # A decimal AVG keeps its exact type (Ibis's is the argument's), and so does any other
    # decimal that Ibis's type can't hold: a cast to it would round (#5678).
    kept = {m.name for m in measures if m.kind == "avg"}
    kept |= {c for c in schema.names if not holds(schema[c], out[c].type())}
    rel = live.select(
        **{
            c: AsIbis(out[c].op(), t).to_expr() if c in kept else out[c].cast(t)  # type: ignore[abstract]
            for c, t in schema.items()
        }
    )
    hole = ibis.table(schema, name=f"{name}$hole").op()
    view = query.op().replace({node: hole}).replace({hole: rel.op()}).to_expr()  # type: ignore[attr-defined]
    return Linear(
        what=what,
        keys=keys,
        columns=[names[g] for g in groups],
        deltas=deltas,
        input_names=list(changed.columns),
        init=write(init),
        contrib=write(contrib),
        merge=merge,
        finish=write(view),
        regroup=regroup,
        exact=exact,
        decided=frozenset(name for m in measures if decides(m) and (name := _arg_names(m)[0])),
        wide=wide,
        sums={f"__s{i}": _sum_label(m) for i, m in enumerate(measures) if m.kind in ("sum", "avg")},
    )


def wide_type(t: dt.DataType) -> pa.DataType:
    """The Arrow type a state column of type `t` in `Linear.wide` is
    computed at (`_at`)."""
    return pa.decimal128(MAX_DIGITS, (t.scale or 0) if isinstance(t, dt.Decimal) else 0)


def fitted(rows: pa.Table, spec: Linear, schema: pa.Schema) -> pa.Table:
    """`rows`, a result of `init`, `merge` or `regroup` whose decided decimal
    sums are wide (`Linear.wide`), at the state's `schema`: the store's test
    that each group's sum fits the state's type, where it becomes the state
    (ruling 489 B3). A sum that does not raises the store's own check, named
    as the report names the assumption; nothing else narrows it."""
    from sverify._unsupported import CheckFired
    from sverify._weighted import _call
    from sverify.report import SUM_OVERFLOW

    for c, t in spec.wide.items():
        if not isinstance(t, dt.Decimal) or t.precision is None:
            continue
        col = rows.column(c)
        bound = pa.scalar(Decimal(10) ** (t.precision - (t.scale or 0)), col.type)
        if _call("any", _call("greater_equal", _call("abs_checked", col), bound)).as_py():
            raise CheckFired(SUM_OVERFLOW, spec.sums[c])
    return rows.cast(schema)


def _sum_label(m: _Measure) -> str:
    """What an integer or decimal sum the state keeps assumes: its type, as
    `Report.assumed` names it."""
    arg = m.arg.name if isinstance(m.arg, ops.Field) else m.name
    width = "64 bits" if _wide(m) else f"DECIMAL({m.state.precision}, {m.state.scale})"
    return f"{m.kind}({arg}) fits {width} in every group"


def _wide(m: _Measure) -> bool:
    """An integer `SUM`: computed at `WIDE`, held as BIGINT."""
    return m.kind == "sum" and m.state == dt.int64


def decides(m: _Measure) -> bool:
    """Whether the state decides `m`'s sum leaving its type: an integer
    `SUM`, or a decimal `SUM` or `AVG` whose state has fewer than 38 digits
    and so room above it (ruling 489 B1). A 38-digit sum has none."""
    if _wide(m):
        return True
    t = m.state
    return (
        m.kind in ("sum", "avg")
        and isinstance(t, dt.Decimal)
        and t.precision is not None
        and t.precision < MAX_DIGITS
    )


def _at(m: _Measure) -> dt.DataType | None:
    """The type `m`'s contributions and sums are computed at: `WIDE` for an
    integer `SUM`, DECIMAL(38, s) for a decimal sum the state decides,
    else the state's."""
    if _wide(m):
        return WIDE
    if decides(m) and isinstance(m.state, dt.Decimal):
        return dt.Decimal(MAX_DIGITS, m.state.scale)
    return m.state


@dataclass(frozen=True)
class _Measure:
    name: str
    kind: str
    """"count", "sum", "avg", "min", "max", or one of `EXACT_KINDS` for a
    `SUM`, an `AVG`, a `VAR`/`STDDEV`, a `COVAR` or a `CORR` of doubles."""
    arg: ops.Value | None
    """None for `COUNT(*)`."""
    where: ops.Value | None
    state: Any = None
    """The type of the state's `__s` column: the sum's (64-bit integers, or
    for decimals ten more digits at the argument's scale, as `SUM` has), or
    the argument's for `MIN` and `MAX`; None for `COUNT`."""
    to: Any = None
    """A decimal `AVG`'s type: four more digits and decimal places."""
    arg2: ops.Value | None = None
    """A `COVAR`'s or `CORR`'s second argument."""
    sample: bool = False
    """A sample's `VAR`, `STDDEV` or `COVAR` (else the population's)."""
    sqrt: bool = False
    """`STDDEV` (the root of `VAR`)."""


EXACT_KINDS = ("fsum", "favg", "var", "cov", "corr")
"""The measures kept from exact moments (`sverify._exact_sum`)."""

_SHOWN = {"fsum": "sum", "favg": "avg", "var": "var", "cov": "covar", "corr": "corr"}


def _arg_names(m: _Measure) -> tuple[str | None, ...]:
    """The columns a measure reads, by name; None for an expression."""
    return tuple(a.name if isinstance(a, ops.Field) else None for a in (m.arg, m.arg2) if a)


def _shown(m: _Measure) -> str:
    """An exact measure as a report shows the aggregate, `sum(x)`: by its
    argument's column, or by the measure where the argument is computed."""
    fn = "stddev" if m.sqrt else _SHOWN[m.kind]
    args = [a.name if isinstance(a, ops.Field) else m.name for a in (m.arg, m.arg2) if a]
    return f"{fn}({', '.join(args)})"


def _measure(name: str, v: ops.Value) -> _Measure | str:
    """The measure `v` as the state keeps it, or why it cannot."""
    from sverify.ibis_substrait._base import exact

    match v:
        case ops.CountStar(where=where):
            return _Measure(name, "count", None, where)
        case ops.Count(arg=arg, where=where):
            return _Measure(name, "count", arg, where)
        case ops.Sum(arg=arg, where=where) | ops.Mean(arg=arg, where=where):
            t = _model_type(arg)
            mean = isinstance(v, ops.Mean)
            if mean and arg.dtype.is_floating() and t.is_decimal():
                t = dt.float64  # DuckDB averages `i * 0.1` as doubles
            if t.is_integer() and not mean:
                return _Measure(name, "sum", arg, where, dt.int64)
            if t.is_decimal():
                # The type of the decimal's SUM: ten more digits.
                state = dt.Decimal(*_decimals.sum_digits((t.precision, t.scale)))
                if not mean:
                    return _Measure(name, "sum", arg, where, state)
                to = dt.Decimal(*_decimals.avg_digits((t.precision, t.scale)))
                return _Measure(name, "avg", arg, where, state, to)
            if t.is_float64():
                # D25: the exact sum rounded once, kept exactly (#918).
                return _Measure(name, "favg" if mean else "fsum", arg, where, dt.float64)
            what = "AVG" if mean else "SUM"
            return (
                f"{name} is a {what} of {t}: only integer SUMs and DECIMAL and DOUBLE SUMs "
                "and AVGs are kept"
            )
        case ops.Min(arg=arg, where=where) | ops.Max(arg=arg, where=where):
            kind = "min" if isinstance(v, ops.Min) else "max"
            t = _model_type(arg) if arg.dtype.is_floating() else held_type(arg)
            state = t.copy(nullable=arg.dtype.nullable) if t.is_decimal() else arg.dtype
            return _Measure(name, kind, arg, where, state)
        case (
            ops.Variance(arg=arg, how=how, where=where)
            | ops.StandardDev(arg=arg, how=how, where=where)
        ):
            # D30: the exact moments rounded once, kept exactly (#918).
            t = exact(arg)
            if not (t.is_float64() or (t.is_decimal() and arg.dtype.is_floating())):
                return f"{name} is a variance of {exact(arg)}: only DOUBLE variances are kept"
            sqrt = isinstance(v, ops.StandardDev)
            return _Measure(name, "var", arg, where, dt.float64, sample=how != "pop", sqrt=sqrt)
        case (
            ops.Covariance(left=x, right=y, how=how, where=where)
            | ops.Correlation(left=x, right=y, how=how, where=where)
        ):
            kind = "corr" if isinstance(v, ops.Correlation) else "cov"
            return _Measure(name, kind, x, where, dt.float64, arg2=y, sample=how != "pop")
    return f"{name} is not COUNT, SUM, AVG, MIN, MAX or a statistical aggregate"


def _split(
    op: ops.Relation,
) -> tuple[Any, dict[str, ops.Value], list[_Measure], dict[str, str], str] | str:
    """The aggregate or `DISTINCT` a view ends in (under filters,
    projections and sorts of its rows), its keys by name, its measures, the
    view's column for each of its columns, and what it is; or why the view
    has none with delta rules."""
    found = _aggregate(op)
    if found is not None:
        agg, names = found
        if not agg.groups:
            return "the aggregate has no GROUP BY"
        parent = agg.parent
        if not _row_local(list(agg.groups.values()), parent):
            return "a grouping key reads other rows"
        measures = []
        for m, v in agg.metrics.items():
            got = _measure(m, v)
            if isinstance(got, str):
                return got
            parts = [p for p in (got.arg, got.arg2, got.where) if p is not None]
            if not _row_local(parts, parent) or any(
                p.find(ops.Reduction, filter=_own_tree) for p in parts
            ):
                return f"{m} reads other rows"
            measures.append(got)
        return agg, dict(agg.groups), measures, names, "aggregate"
    found = _under(op, lambda o: isinstance(o, ops.Distinct))
    if found is None:
        return NOT_AGGREGATE
    node, names, _filtered = found
    parent = node.parent  # type: ignore[attr-defined]
    groups = {c: ops.Field(parent, c) for c in parent.schema.names}
    return node, groups, [], names, "distinct"  # type: ignore[return-value]
