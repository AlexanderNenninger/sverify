"""Relation rules of the Ibis producer: reads, filters, projections,
aggregations, sorts, limits, joins, set operations, subqueries and SQL strings.

Part of the Ibis producer (`sverify.ibis_substrait`), derived from
ibis-substrait (Apache License 2.0); `__init__.py` notes the changes.
"""

from __future__ import annotations

import calendar
import functools
from collections.abc import Callable, Iterable, Mapping
from datetime import datetime, timedelta
from typing import Any

import ibis
import ibis.expr.datatypes as dt
import ibis.expr.operations as ops
import sqlglot.expressions as sge
from ibis.backends.sql.datatypes import DuckDBType

from sverify import _decimals, _decorrelation
from sverify._plan_read import function_names
from sverify._plugins import SQL_DIALECT
from sverify.ibis_substrait._base import (
    AsIbis,
    Exprs,
    _common_exact,
    _field_exact,
    _sort_key,
    at_types,
    exact,
    register,
    register_rels,
    rel,
    same_type,
    untyped,
)
from sverify.ibis_substrait.aggregates import keep_nulls, measure, split_multi_quantiles
from sverify.ibis_substrait.prune import drop_unmentioned, step_mentions
from sverify.ibis_substrait.sql_step import SQLModel as SQLModel
from sverify.ibis_substrait.temporal import _const_interval
from sverify.ibis_substrait.windows import (
    _window_functions,
    frame_guard,
    window,
    window_inputs,
)
from sverify.plan_json import (
    SERIES_ROWS,
    Json,
    ProducerUnsupported,
    Unsupported,
    asof_rel,
    call,
    chain,
    distinct_rel,
    emit_rel,
    field_ref,
    literal,
    logical,
    numbered_rel,
    project_rel,
    range_checked,
    read_rel,
    select,
    semantics,
    series,
    values_rel,
)
from sverify.plan_json import anchor as _anchor

# Subqueries are uncorrelated here (a column of the outer query is outside
# their input); the checker lifts them into joins. A correlated EXISTS in a
# filter becomes a semi or anti join (`_filter`), and a correlated scalar
# subquery of aggregates a left join with them grouped (`_decorrelated`).


def _scalar_subquery(x: Exprs, op: Any) -> Json:
    return {"subquery": {"scalar": {"input": rel(op.rel)}}}


def _exists_subquery(x: Exprs, op: Any) -> Json:
    tuples = rel(op.rel)
    return {"subquery": {"setPredicate": {"predicateOp": "PREDICATE_OP_EXISTS", "tuples": tuples}}}


def _in_subquery(x: Exprs, op: Any) -> Json:
    (column,) = op.rel.schema.types
    if not same_type(op.needle.dtype, column):
        raise ProducerUnsupported(
            f"IN of {op.needle.dtype} in a subquery of {column}", construct="IN"
        )
    (name,) = op.rel.schema.names
    haystack = rel(op.rel)
    meets = [op.needle, ops.Field(op.rel, name)]
    decimals = [exact(m) for m in meets] if column.is_decimal() else []
    aligned = column.is_floating() or len({d.scale for d in decimals}) > 1
    t = _common_exact(meets) if aligned else None
    needle = x(op.needle, t)
    haystack = at_types(haystack, op.rel, {} if t is None else {name: t})
    return {"subquery": {"inPredicate": {"needles": [needle], "haystack": haystack}}}


#: Ibis's reductions that a correlated scalar subquery may compute, as the
#: aggregates of `_decorrelation.AGGREGATES`.
_AS_SQL: dict[type, type] = {
    ops.CountStar: sge.Count,
    ops.Count: sge.Count,
    ops.Sum: sge.Sum,
    ops.Mean: sge.Avg,
    ops.Min: sge.Min,
    ops.Max: sge.Max,
}


def _correlation(sq: Any) -> tuple[Any, Any] | None:
    """The filter and the aggregation of `sq`, a scalar subquery of an
    aggregation over a filter, if the filter's predicates or the aggregates
    read a relation outside it: a correlated scalar subquery. `None` for any
    other subquery, which `_scalar_subquery` plans as it stands."""
    agg = sq.rel
    if not isinstance(agg, ops.Aggregate) or not isinstance(agg.parent, ops.Filter):
        return None
    f = agg.parent
    return (f, agg) if _reads_outside(f, [*f.predicates, *agg.metrics.values()]) else None


def _reads_outside(f: Any, values: Iterable[Any]) -> bool:
    """Whether `values`, over the filter `f`, read a relation other than `f`
    and its input: a column of an enclosing query."""
    return any(
        c.rel not in (f, f.parent) for v in values for c in v.find(ops.Field, filter=ops.Value)
    )


def _conjuncts(p: Any) -> list[Any]:
    return [*_conjuncts(p.left), *_conjuncts(p.right)] if isinstance(p, ops.And) else [p]


def _subqueries(values: Iterable[Any]) -> dict[Any, bool]:
    """The scalar subqueries in `values`, outside the relations they read,
    each with whether it is inside an aggregate or a window. A walk of the
    values alone: most hold none, and Ibis's `find` builds a graph of each."""
    found: dict[Any, bool] = {}

    def walk(node: Any, inside: bool) -> None:
        if isinstance(node, ops.ScalarSubquery):
            found[node] = found.get(node, False) or inside
        elif isinstance(node, ops.Value):
            inside = inside or isinstance(node, ops.Reduction | ops.WindowFunction)
            for a in node.__args__:
                for v in a if isinstance(a, tuple) else (a,):
                    walk(v, inside)

    for v in values:
        walk(v, False)
    return found


def _decorrelated(op: Any) -> Any | None:
    """`op`, a filter or a projection, with each correlated scalar subquery
    in its predicates or values read from a left join of its input with the
    subquery's aggregates grouped by the correlated keys (#813), as the SQL
    lift rewrites one (`sql_lift.parse._decorrelate`, ruling 388):

        t.filter(t.x > u.filter(u.k == t.a).y.mean().as_scalar())

    reads `t.x > g.a0` over `t LEFT JOIN (u GROUP BY k: a0 = mean(y)) AS g ON
    g.k0 = t.a`. The grouped side has one row per key, so each row of `t` is
    kept once; a key with no rows reads NULL, or 0 for a count, and the
    expression around the aggregates is evaluated per row of `t`. The grouped
    side reads every row of `u` the subquery's other predicates keep, so it
    raises on no fewer inputs than the subquery. `None` if `op` has no
    correlated scalar subquery; one of another shape is refused by name."""
    outer = op.parent
    values = list(op.predicates if isinstance(op, ops.Filter) else op.values.values())
    subqueries = _subqueries(values)
    found = [(s, c) for s in subqueries if (c := _correlation(s)) is not None]
    if not found:
        return None
    for p in values if isinstance(op, ops.Filter) else ():
        sub = (_exists(p) or (None,))[0]
        if isinstance(sub, ops.Filter) and _reads_outside(sub, sub.predicates):
            raise _unlifted("beside a correlated EXISTS in one filter")
    left = outer.to_expr()
    taken = set(outer.schema.names)

    def fresh(name: str) -> str:
        while name in taken:
            name = f"_{name}"
        taken.add(name)
        return name

    groups: list[tuple[Any, list[Any]]] = []
    for n, (sq, (f, agg)) in enumerate(found):
        if subqueries[sq]:
            raise _unlifted("inside an aggregate or a window")
        if _window_functions(f.predicates):
            # Ibis numbers the rows of one key, which the join below would
            # read only after the window (`WHERE`, then `QUALIFY`).
            raise _unlifted("with a window function in its filter")
        (metric,) = agg.metrics.values()
        reductions = _reductions([metric])
        if not reductions or any(type(r) not in _AS_SQL for r in reductions):
            raise _unlifted(
                f"of {metric.name} (an expression of count, sum, mean, min and max lifts)"
            )
        inner = f.parent
        kept: list[Any] = []
        keys: dict[str, Any] = {}  # the inner key's name, its column of the outer query
        pairs: list[tuple[str, Any]] = []
        for p in (c for q in f.predicates for c in _conjuncts(q)):
            fields = p.find(ops.Field, filter=ops.Value)
            if all(c.rel is inner for c in fields):
                kept.append(p)
                continue
            sides = [p.left, p.right] if isinstance(p, ops.Equals) else []
            mine = [s for s in sides if isinstance(s, ops.Field) and s.rel is inner]
            theirs = [s for s in sides if isinstance(s, ops.Field) and s.rel is outer]
            if len(mine) != 1 or len(theirs) != 1:
                raise _unlifted(
                    f"with the predicate {p.name} (only an equality of a column of the "
                    "subquery and one of the outer table may read the outer table)"
                )
            a, b = (DuckDBType.from_ibis(s.dtype) for s in (mine[0], theirs[0]))  # pyrefly: ignore
            if not _decorrelation.keys_agree(a, b):
                why = _decorrelation.key_mismatch(a, b)
                raise _unlifted(f"with the predicate {p.name}, {why}")
            keys.setdefault(mine[0].name, mine[0])
            pairs.append((mine[0].name, theirs[0]))
        kept_rel = ops.Filter(inner, tuple(kept)) if kept else inner
        names = {k: fresh(f"__sq{n}_k{i}") for i, k in enumerate(keys)}
        aggs = {r: fresh(f"__sq{n}_a{j}") for j, r in enumerate(reductions)}
        grouped = ops.Aggregate(
            kept_rel,
            {names[k]: ops.Field(kept_rel, k) for k in keys},
            {a: r.replace({f: kept_rel}) for r, a in aggs.items()},
        ).to_expr()
        left = left.left_join(grouped, [left[o.name] == grouped[names[k]] for k, o in pairs])
        groups.append((sq, list(aggs.items())))
    joined = left.select(*outer.schema.names, *(a for _, rs in groups for _, a in rs)).op()
    # Each subquery's value over the grouped columns, and the input's columns.
    reads: dict[Any, Any] = {ops.Field(outer, c): ops.Field(joined, c) for c in outer.schema.names}
    for sq, rs in groups:
        (metric,) = sq.rel.metrics.values()
        to = {}
        for r, a in rs:
            col: Any = ops.Field(joined, a)
            if (empty := _decorrelation.AGGREGATES[_AS_SQL[type(r)]]) is not None:
                col = ops.Coalesce((col, ops.Literal(empty, r.dtype)))
            to[r] = col
        reads[sq] = metric.replace(to)
    # Not inside a subquery's relation, which reads its own columns.
    rebuilt = [v.replace(reads, filter=ops.Value) for v in values]
    if isinstance(op, ops.Project):
        return ops.Project(joined, dict(zip(op.values, rebuilt, strict=True)))
    kept_rows = ops.Filter(joined, tuple(rebuilt))
    return ops.Project(kept_rows, {c: ops.Field(kept_rows, c) for c in outer.schema.names})


def _unlifted(why: str) -> ProducerUnsupported:
    return ProducerUnsupported(
        _decorrelation.unlifted(why),
        hint="filter the subquery's table only by equalities with the outer table's columns "
        "and reduce it with count, sum, mean, min or max, or aggregate it per key and join it",
        construct="CORRELATED SUBQUERY",
        issue=813,
    )


def _read(op: Any) -> Json:
    return read_rel(op.name, op.schema)


def _exists(p: Any) -> tuple[Any, bool] | None:
    """The subquery of `EXISTS (…)` or `NOT EXISTS (…)`, and whether it is negated."""
    if isinstance(p, ops.ExistsSubquery):
        return p.rel, False
    if isinstance(p, ops.Not) and isinstance(p.arg, ops.ExistsSubquery):
        return p.arg.rel, True
    return None


def _filter(op: Any) -> Json:
    # `[NOT] EXISTS (SELECT … FROM s WHERE c)` conjuncts become semi (anti)
    # joins with `s` on `c`, which may refer to the outer row.
    if (plain := _decorrelated(op)) is not None:
        return rel(plain)
    if any(_window_functions([p]) for p in op.predicates):
        return _qualify(op)
    input = rel(op.parent)  # before the conditions, as in `_set_op`
    x = Exprs({op.parent: 0})
    n = len(op.parent.schema)
    conds: list[Json] = []
    joins: list[tuple[Any, Json, str]] = []
    for p in op.predicates:
        if (found := _exists(p)) is None:
            conds.append(x(p))
            continue
        sub, anti = found
        inner, preds = (sub.parent, sub.predicates) if isinstance(sub, ops.Filter) else (sub, ())
        y = Exprs({op.parent: 0, inner: n})
        on = chain("and", [y(q) for q in preds] or [literal(True, dt.boolean)])
        joins.append((inner, on, "JOIN_TYPE_LEFT_ANTI" if anti else "JOIN_TYPE_LEFT_SEMI"))
    for inner, on, kind in joins:
        input = {"join": {"left": input, "right": rel(inner), "expression": on, "type": kind}}
    if not conds:
        return input
    return {"filter": {"input": input, "condition": logical("and", conds)}}


def _qualify(op: Any) -> Json:
    """A filter with window functions in its predicates, as Ibis writes it
    (`partition_predicates`): the predicates without one are the `WHERE`,
    whatever their place, so the windows read only the rows they keep; the
    others are the `QUALIFY`."""
    over = [p for p in op.predicates if _window_functions([p])]
    where = tuple(p for p in op.predicates if p not in over)
    input = _filter(ops.Filter(op.parent, where)) if where else rel(op.parent)
    windowed, _, y = _windowed(input, op.parent, _window_functions(over))
    kept: Json = {"filter": {"input": windowed, "condition": logical("and", [y(p) for p in over])}}
    return emit_rel(kept, list(range(len(op.parent.schema))))


def _pivoted(v: Any, to: Any) -> Any:
    """`v`, a value of a `pivot_longer`, as Ibis's SQL casts it to `to`, the column's type.
    Of a decimal the plan holds at other digits than Ibis's type for it, such as a product,
    the cast rounds to Ibis's places and keeps the whole digits: DuckDB raises where they are
    too many for `to`, and D74 has the plan give the value (#6782)."""
    t = exact(v)
    if same_type(t, v.dtype) and untyped(v) is None:
        return v.to_expr().cast(to).op()
    if not (to.is_decimal() and t.is_decimal() and untyped(v) is None):
        # Not `.cast`, which drops a cast to Ibis's type of `v` (#6753).
        return ops.Cast(v, to)
    places = 3 if to.scale is None else to.scale  # DuckDB's default type is DECIMAL(18, 3)
    if t.scale != places:
        digits = min(t.precision - t.scale + 1 + places, _decimals.MAX_DIGITS)
        v = ops.Cast(v, dt.Decimal(digits, places))
    return AsIbis(v, to)


def _pivot_longer(op: Any) -> Any | None:
    """Ibis's `pivot_longer` (#804) as the `UNION ALL` it means: Ibis writes
    a projection of `UNNEST([{name: 'q1', value: q1}, …])` read field by
    field; here it is one branch per struct, each with the struct's fields
    as columns, and the outer projection reads those columns. `None` for
    any other projection."""
    inner = op.parent
    if not isinstance(inner, ops.Project):
        return None
    unnests = [(k, v) for k, v in inner.values.items() if isinstance(v, ops.Unnest)]
    if len(unnests) != 1:
        return None
    name, unnest = unnests[0]
    arr = unnest.arg.arg if isinstance(unnest.arg, ops.Cast) else unnest.arg
    lt: Any = unnest.arg.to if isinstance(unnest.arg, ops.Cast) else unnest.arg.dtype
    elem = lt.value_type
    if not isinstance(arr, ops.Array) or not arr.exprs:
        return None
    structs: list[Any] = list(arr.exprs)
    if not all(isinstance(s, ops.StructColumn) for s in structs):
        return None
    fields = list(structs[0].names)
    if any(list(s.names) != fields for s in structs):
        return None
    pivoted = ops.Field(inner, name)
    reads_struct = {
        n for v in op.values.values() for n in v.find(ops.StructField) if n.arg == pivoted
    }
    base = inner.parent.to_expr()
    others = {k: v.to_expr() for k, v in inner.values.items() if k != name}
    col = {f: f"__{name}_{f}" for f in fields}
    branches = []
    for s in structs:
        vals = {}
        for f, v in zip(s.names, s.values, strict=True):
            vals[col[f]] = _pivoted(v, elem.fields[f]).to_expr()
        branches.append(base.select(**others, **vals))
    union = ibis.union(*branches, distinct=False)
    u = union.op()
    swap: dict[Any, Any] = {sf: ops.Field(u, col[sf.field]) for sf in reads_struct}
    swap.update({ops.Field(inner, k): ops.Field(u, k) for k in others})
    values = {k: v.replace(swap) for k, v in op.values.items()}
    if any(pivoted in v.find(ops.Field) for v in values.values()):
        return None  # the struct read whole
    return union.select(**{k: v.to_expr() for k, v in values.items()}).op()


def _staged(parent: Any, exprs: Iterable[Any]) -> dict[Any, int]:
    """The expressions among `exprs` that are not columns of `parent`, each
    with the column it gets when `_stage` appends them after `parent`'s: the
    Lean parser reads partitions, sort keys and `mode`'s argument as columns."""
    width = len(parent.schema)
    found: dict[Any, int] = {}
    for e in exprs:
        if isinstance(e, ops.Field) and e.rel == parent:
            continue
        found.setdefault(e, width + len(found))
    return found


def _stage(input: Json, parent: Any, staged: dict[Any, int]) -> Json:
    if not staged:
        return input
    x = Exprs({parent: 0})
    return {"project": {"input": input, "expressions": [x(e) for e in staged]}}


def _project(op: Any) -> Json:
    if (unpivot := _pivot_longer(op)) is not None:
        return rel(unpivot)
    if (plain := _decorrelated(op)) is not None:
        return rel(plain)
    input = rel(op.parent)
    values = list(op.values.values())
    wins = _window_functions(values)
    if not wins:
        x = Exprs({op.parent: 0})
        return select(input, len(op.parent.schema), [x(v) for v in values])
    windowed, width, y = _windowed(input, op.parent, wins)
    return project_rel(windowed, width, [y(v) for v in values])


def _windowed(input: Json, parent: Any, wins: list[Any]) -> tuple[Json, int, Exprs]:
    """`input`, with the rows of `parent`, and the window functions `wins`
    appended to its columns: that relation, its width, and the writer of
    values over it. The windows get a projection of their own (the Lean parser
    reads them only as whole expressions), and a partition or sort key that is
    an expression is projected before them (#1930)."""
    width = len(parent.schema)
    staged = _staged(parent, [k for w in wins for k in window_inputs(w)])
    x = Exprs({parent: 0}, staged)
    functions = [window(x, w) for w in wins]
    windowed: Json = {"project": {"input": _stage(input, parent, staged), "expressions": functions}}
    windowed = range_checked(windowed, map(frame_guard, wins, functions))
    width += len(staged)
    cols = {w: width + i for i, w in enumerate(wins)}
    return windowed, width + len(wins), Exprs({parent: 0}, cols)


def _count_distinct_rows(op: Any, x: Exprs) -> Json:
    """`nunique()` of a table (`COUNT(DISTINCT (a, b, …))`, #1912) as the rows
    left after a `DISTINCT` over the group keys and every column, counted
    (NULLs are equal there, as in the struct). `where=` filters the rows
    first, so it needs no group keys: a group with no matching row would
    vanish."""
    cd = next(iter(op.metrics.values()))
    if len(op.metrics) != 1 or not isinstance(cd, ops.CountDistinctStar):
        raise Unsupported(
            "nunique() of rows beside other aggregates is not supported; "
            "take it in an aggregation of its own and join the results",
            construct="function nunique",
        )
    if cd.where is not None and op.groups:
        raise Unsupported(
            "nunique(where=) of rows under group_by is not supported; filter the table first",
            construct="function nunique",
        )
    input = rel(op.parent)
    if cd.where is not None:
        input = {"filter": {"input": input, "condition": x(cd.where)}}
    groups = [x(g) for g in op.groups.values()]
    n = len(op.parent.schema)
    cols = [field_ref(i) for i in range(n)]
    distinct = distinct_rel(project_rel(input, n, groups + cols), len(groups) + n)
    # Of one column, Ibis writes COUNT(DISTINCT (x)), and DuckDB reads the
    # one-tuple as x: a NULL is no value (#4337). Of more, the row tuple
    # of NULLs is a value.
    if n == 1:
        counted = ops.Count(ops.Field(op.parent, op.parent.schema.names[0]), None)  # pyrefly: ignore
    else:
        counted = ops.CountStar(op.parent, None)  # pyrefly: ignore
    return {
        "aggregate": {
            "input": distinct,
            "groupingExpressions": [field_ref(i) for i in range(len(groups))],
            "groupings": ([{"expressionReferences": list(range(len(groups)))}] if groups else []),
            "measures": [measure(Exprs({op.parent: len(groups)}), counted)],  # pyrefly: ignore
        }
    }


def _aggregate(op: Any) -> Json:
    if any(isinstance(m, ops.CountDistinctStar) for m in op.metrics.values()):
        return _count_distinct_rows(op, Exprs({op.parent: 0}))
    metrics = [split_multi_quantiles(keep_nulls(m)) for m in op.metrics.values()]
    # Arithmetic over reductions (`a.sum() / b.sum()`, #67): each reduction
    # is a measure of its own, and a projection computes the metrics from them.
    reductions = _reductions(metrics)
    # `mode` of an expression reads a column projected before it (#1909).
    staged = _staged(op.parent, [r.arg for r in reductions if isinstance(r, ops.Mode)])
    x = Exprs({op.parent: 0}, staged)
    groups = [x(g) for g in op.groups.values()]
    body: Json = {
        "input": _stage(rel(op.parent), op.parent, staged),
        "groupingExpressions": groups,
        "groupings": [{"expressionReferences": list(range(len(groups)))}] if groups else [],
        "measures": [measure(x, m) for m in reductions],
    }
    if reductions == metrics:
        return {"aggregate": body}
    g = len(groups)
    cols = {v: i for i, v in enumerate(op.groups.values())}
    cols |= {r: g + i for i, r in enumerate(reductions)}
    y = Exprs({}, cols)
    exprs = [field_ref(i) for i in range(g)] + [y(m) for m in metrics]
    return project_rel({"aggregate": body}, g + len(reductions), exprs)


def _reductions(metrics: Iterable[Any]) -> list[Any]:
    """The reductions in `metrics`, each once, in order of appearance."""
    found: list[Any] = []

    def walk(node: Any) -> None:
        if isinstance(node, ops.Reduction):
            if node not in found:
                found.append(node)
            return
        if isinstance(node, ops.Value):
            for a in node.__args__:
                for v in a if isinstance(a, tuple) else (a,):
                    walk(v)

    for m in metrics:
        walk(m)
    return found


def _sort(op: Any) -> Json:
    # Sort keys that are expressions are projected first, and dropped after.
    width = len(op.parent.schema)
    x = Exprs({op.parent: 0})
    input = rel(op.parent)
    extra: list[Json] = []
    keys: list[Json] = []
    for k in op.keys:
        if isinstance(k.arg, ops.Alias):  # `topk()` sorts by its named count
            k = k.copy(arg=k.arg.arg)
        if isinstance(k.arg, ops.Field) and k.arg.rel == op.parent:
            keys.append(_sort_key(x, k))
            continue
        extra.append(x(k.arg))
        key = _sort_key(x, k)
        key["expr"] = field_ref(width + len(extra) - 1)
        keys.append(key)
    if extra:
        input = {"project": {"input": input, "expressions": extra}}
    out: Json = {"sort": {"input": input, "sorts": keys}}
    return emit_rel(out, list(range(width))) if extra else out


def _limit(op: Any) -> Json:
    # Ibis writes any other LIMIT as a subquery over the table (one row per
    # row, NULL when it is empty), which the model does not read.
    if not isinstance(op.offset, int) or not (op.n is None or isinstance(op.n, int)):
        raise Unsupported(
            "LIMIT and OFFSET must be integers (Ibis writes a subquery otherwise)",
            construct="LIMIT",
        )
    body: Json = {"input": rel(op.parent), "offsetExpr": literal(op.offset, dt.int64)}
    if op.n is not None:
        body["countExpr"] = literal(op.n, dt.int64)
    return {"fetch": body}


def _distinct(op: Any) -> Json:
    return distinct_rel(rel(op.parent), len(op.schema))


def _drop_null(op: Any) -> Json:
    x = Exprs({op.parent: 0})
    cols = (
        op.subset
        if op.subset is not None
        else [ops.Field(op.parent, n) for n in op.parent.schema.names]
    )
    tests = [call("is_not_null", [x(c)]) for c in cols]
    # No column to test: `any` of none is vacuous (every row stays), `all` of none keeps no row.
    cond = chain(
        "and" if op.how == "any" else "or", tests or [literal(op.how == "any", dt.boolean)]
    )
    return {"filter": {"input": rel(op.parent), "condition": cond}}


def _drop_columns(op: Any) -> Json:
    names = list(op.parent.schema.names)
    keep = [i for i, n in enumerate(names) if n not in op.columns_to_drop]
    return emit_rel(rel(op.parent), keep)


_JOIN_TYPES = {
    "inner": "JOIN_TYPE_INNER",
    "left": "JOIN_TYPE_LEFT",
    "right": "JOIN_TYPE_RIGHT",
    "outer": "JOIN_TYPE_OUTER",
    "semi": "JOIN_TYPE_LEFT_SEMI",
    "anti": "JOIN_TYPE_LEFT_ANTI",
}


def _join_chain(op: Any) -> Json:
    offsets: dict[Any, int] = {op.first: 0}
    width = len(op.first.schema)
    current = rel(op.first.parent)
    for link in op.rest:
        right = rel(link.table.parent)
        if link.how == "cross":
            if link.predicates:
                # `join(how="cross")` keeps them, and Ibis's DuckDB SQL fails on
                # them (#4352, M30): a product without them is another query.
                raise ProducerUnsupported(
                    "a cross join with predicates; join with how='inner' instead",
                    construct="JOIN",
                )
            current = {"cross": {"left": current, "right": right}}
            offsets[link.table] = width
            width += len(link.table.schema)
            continue
        if link.how == "asof":
            m = len(link.table.schema)
            current = _asof(current, offsets, width, right, m, link)
            offsets[link.table] = width
            width += m
            continue
        if link.how not in _JOIN_TYPES:
            raise ProducerUnsupported(f"{link.how} joins are not supported", construct="JOIN")
        x = Exprs({**offsets, link.table: width})
        conds = [x(p) for p in link.predicates] or [literal(True, dt.boolean)]
        current = {
            "join": {
                "left": current,
                "right": right,
                "expression": chain("and", conds),
                "type": _JOIN_TYPES[link.how],
            }
        }
        if link.how not in ("semi", "anti"):
            offsets[link.table] = width
            width += len(link.table.schema)
    x = Exprs(offsets)
    return select(current, width, [x(v) for v in op.values.values()])


def _asof(left: Json, offsets: dict[Any, int], n: int, right: Json, m: int, link: Any) -> Json:
    """The as-of link of a join chain: `ASOF LEFT JOIN`, as Ibis on DuckDB
    writes it, with the plan the SQL lift gives that join. Ibis's `tolerance=`
    is further joins and filters of its own, which arrive here as such."""

    def side(e: Any) -> bool | None:
        """Whether `e` reads the right table (False: the left ones)."""
        rels = {f.rel == link.table for f in e.find(ops.Field, filter=ops.Value)}
        return rels.pop() if len(rels) == 1 else None

    order = ops.GreaterEqual | ops.Greater | ops.LessEqual | ops.Less
    predicates = [c for p in link.predicates for c in _conjuncts(p)]
    times = [p for p in predicates if isinstance(p, order)]
    if len(times) != 1:
        raise ProducerUnsupported(
            "asof_join needs exactly one of >=, >, <= and <, on the time",
            "pass the time's column or comparison as `on`, and the keys as `predicates`",
            construct="ASOF JOIN",
        )
    (on,) = times
    a, b = side(on.left), side(on.right)
    if {a, b} != {True, False}:
        raise ProducerUnsupported(
            "asof_join needs its time comparison between the left and the right table",
            construct="ASOF JOIN",
        )
    # Is the right table's time at or before the left's (keep the latest)?
    latest = isinstance(on, ops.GreaterEqual | ops.Greater) == (b is True)
    x = Exprs({**offsets, link.table: n + 1})
    return asof_rel(
        left,
        n,
        right,
        m,
        chain("and", [x(p) for p in predicates]),
        x(on.right if b else on.left),
        latest=latest,
        outer=True,
    )


def _set_op(op: Any) -> Json:
    whole = op
    leaves = [op.left, op.right]
    if isinstance(op, ops.Union) and not op.distinct:
        # A left-deep chain `((a ∪ b) ∪ c) ∪ d`, as `a.union(b).union(c)` builds
        # it, is one SetRel of its leaves: the checker folds a SetRel's inputs
        # from the left, so the plan it reads is the same, and no step here
        # recurses per input (#2769).
        rights = []
        while isinstance(op.left, ops.Union) and not op.left.distinct:
            rights.append(op.right)
            op = op.left
        leaves = [op.left, op.right, *reversed(rights)]
    # The inputs before the types: `exact` then knows the columns they compute.
    plans = [rel(x) for x in leaves]
    types = {
        n: _field_exact(whole, n)
        for n, t in whole.schema.items()
        if t.is_floating() or t.is_decimal()
    }
    inputs = [at_types(p, x, types) for p, x in zip(plans, leaves, strict=True)]
    if isinstance(op, ops.Union):
        kind = "DISTINCT" if op.distinct else "ALL"
        return {"set": {"inputs": inputs, "op": f"SET_OP_UNION_{kind}"}}
    left, right = inputs
    # INTERSECT and EXCEPT are a semi or anti join on all columns, NULLs
    # equal: DISTINCT of it, or with ALL the k-th
    # copy of a row matching the k-th copy on the right, which keeps
    # min(m, n) or max(m - n, 0) copies (SQL's bag semantics, as DuckDB
    # computes them).
    n = len(op.schema)
    width = n if op.distinct else n + 1
    if not op.distinct:
        left, right = numbered_rel(left, n), numbered_rel(right, n)
    same = [call("is_not_distinct_from", [field_ref(i), field_ref(width + i)]) for i in range(n)]
    if not op.distinct:
        same.append(call("equal", [field_ref(n), field_ref(width + n)]))
    kind = "JOIN_TYPE_LEFT_SEMI" if isinstance(op, ops.Intersection) else "JOIN_TYPE_LEFT_ANTI"
    join = {"join": {"left": left, "right": right, "expression": chain("and", same), "type": kind}}
    return distinct_rel(join, n) if op.distinct else emit_rel(join, list(range(n)))


def _fill_null(op: Any) -> Json:
    # Ibis's rewrite (`fill_null_to_select`): COALESCE each column with its
    # replacement; a scalar replaces in every nullable column.
    if isinstance(op.replacements, Mapping):
        mapping = op.replacements
    else:
        mapping = {n: op.replacements for n, t in op.parent.schema.items() if t.nullable}
    x = Exprs({op.parent: 0})
    exprs = []
    for name in op.parent.schema.names:
        col = ops.Field(op.parent, name)
        value = mapping.get(name)
        exprs.append(x(col if value is None else ops.Coalesce((col, value))))
    return select(rel(op.parent), len(op.parent.schema), exprs)


def _memtable(op: Any) -> Json:
    # A virtual table of literal rows, in the memtable's row order.
    data = op.data.to_pyarrow(op.schema)
    cols = [c.to_pylist() for c in data.columns]
    rows = (
        [
            [literal(v, t) for v, t in zip(row, op.schema.types, strict=True)]
            for row in zip(*cols, strict=True)
        ]
        if cols
        else [[] for _ in range(data.num_rows)]
    )
    return values_rel(op.schema, rows)


def _bound(op: Any) -> Any:
    """A constant bound of a range: an integer, or a timestamp without a zone
    (a constant date cast to one too); None for anything else."""
    if isinstance(op, ops.Cast) and op.to.is_timestamp() and op.arg.dtype.is_date():
        day = op.arg.value if isinstance(op.arg, ops.Literal) else None
        return None if day is None else datetime(day.year, day.month, day.day)
    if not isinstance(op, ops.Literal) or getattr(op.dtype, "timezone", None) is not None:
        return None
    return op.value


def _months_later(at: datetime, months: int) -> datetime:
    """`at` plus `months`, on the month's last day where it has no such day."""
    year, month = divmod(at.year * 12 + at.month - 1 + months, 12)
    if not 1 <= year <= 9999:
        raise OverflowError
    day = min(at.day, calendar.monthrange(year, month + 1)[1])
    return at.replace(year=year, month=month + 1, day=day)


def _range_values(op: Any) -> list[Any]:
    """The values of `ibis.range(start, stop, step)` of constants, as DuckDB's
    `range` lists them: `stop` left out, months stepped one after another (31
    January, 29 February, 29 March), and none for a step of 0."""
    start, stop = _bound(op.start), _bound(op.stop)
    if start is None or stop is None:
        raise ProducerUnsupported(
            "ibis.range() with bounds that are not constants is not supported",
            "write constant bounds: the relation's size cannot depend on the data",
            construct="function range",
            issue=60,
        )
    advance: Callable[[Any], Any]
    if isinstance(op, ops.TimestampRange):
        step = _const_interval(op.step)
        if step is None or all(step):
            raise ProducerUnsupported(
                "ibis.range() of timestamps needs a constant step in one unit",
                "write the step as ibis.interval(days=1), or in another single unit",
                construct="function range",
                issue=60,
            )
        months, micros = step
        forward = (months or micros) > 0
        if months:
            advance = functools.partial(_months_later, months=months)
        else:
            advance = lambda at: at + timedelta(microseconds=micros)  # noqa: E731
    else:
        by = _bound(op.step)
        if by is None:
            raise ProducerUnsupported(
                "ibis.range() needs a constant step",
                "write the step as a number",
                construct="function range",
                issue=60,
            )
        months, micros, forward = 0, by, by > 0
        advance = lambda at: at + by  # noqa: E731
    if not (months or micros):
        return []
    values = series(start, stop, advance, forward=forward)
    if values is None:
        raise ProducerUnsupported(
            f"ibis.range() lists more than {SERIES_ROWS} rows, which is not supported",
            "read a longer range from a table",
            construct="function range",
            issue=60,
        )
    return values


def _spine(op: Any, unnests: list[Any]) -> Json:
    """`ibis.range(…).unnest().as_table()`, the usual number or date spine
    (#321): the rows its constant bounds list, and the values over them."""
    (unnest, *more) = unnests
    if more or not isinstance(unnest.arg, ops.IntegerRange | ops.TimestampRange):
        raise ProducerUnsupported(
            "unnest() outside a table is only supported of one ibis.range()",
            "put the values in a table (ibis.memtable), or cross join two ranges",
            construct="function unnest",
            issue=60,
        )
    t = unnest.dtype
    schema = ibis.schema({"range": t})
    if values := _range_values(unnest.arg):
        rows = values_rel(schema, [[literal(v, t)] for v in values])
    else:
        rows = {
            "filter": {
                "input": values_rel(schema, [[literal(None, t)]]),
                "condition": literal(False, dt.boolean),
            }
        }
    x = Exprs({}, {unnest: 0})
    return select(rows, 1, [x(v) for v in op.values.values()])


def _dummy_table(op: Any) -> Json:
    unnests: list[Any] = []
    for v in op.values.values():
        unnests += [u for u in v.find(ops.Unnest, filter=ops.Value) if u not in unnests]
    if unnests:
        return _spine(op, unnests)
    # `SELECT <values>` without FROM: one row of the values, as literals, or
    # computed over one row of no columns.
    x = Exprs({})
    exprs = [x(v) for v in op.values.values()]
    if all("literal" in e for e in exprs):
        return values_rel(op.schema, [exprs])
    return project_rel(values_rel(ibis.schema({}), [[]]), 0, exprs)


# SQL strings (`sv.sql`, `Table.sql`, `Backend.sql`) are lifted by the SQL
# front-end of their dialect over tables of the right schemas, and the lifted
# plan is spliced in: reads of the inputs (a view's alias) become their plans,
# and function anchors are renumbered into this plan's. `sv.sql` names its
# dialect and semantics; `Table.sql` and `Backend.sql` are read in their
# backend's dialect under the plan's semantics (`_backend_sql`).


def _physical_tables(op: Any) -> dict[str, Any]:
    """The named tables below `op`, by name, and the views' aliases."""
    found: dict[str, Any] = {}
    for node in op.find((ops.PhysicalTable,)):
        if isinstance(node, ops.InMemoryTable):
            continue
        found[node.name] = node.schema
    return found


def _lift(
    query: str, tables: Mapping[str, Any], semantics: str = "portable", dialect: str = SQL_DIALECT
) -> Any:
    """The lift of `query` by the installed front-end of `dialect`, once per
    query, inputs and semantics: a `sverify.sql` step is read for its schema,
    its plan and its context (`sverify._context`), each from one lift. The
    plan is shared, and its readers (`_splice`) copy what they change."""
    from sverify._plugins import lift_sql, sql_front_end

    lift = sql_front_end(dialect)[1].lift
    key = tuple(tables.items())
    try:
        hash(key)
    except TypeError:  # an input given as something other than a schema
        return lift_sql(dialect, query, tables, semantics)
    return _lifted(lift, dialect, query, key, semantics)


@functools.lru_cache(maxsize=256)
def _lifted(
    lift: Callable[..., Any], dialect: str, query: str, tables: tuple, semantics: str
) -> Any:
    """`lift_sql`, cached by the front-end's lift itself, so that another
    installed front-end of the dialect is not served this one's plan."""
    from sverify._plugins import lift_sql

    return lift_sql(dialect, query, dict(tables), semantics)


def _backend_sql(backends: Iterable[Any]) -> tuple[str, str]:
    """The semantics and the dialect a SQL string bound to `backends`
    (`Table.sql`, `Backend.sql`) is lifted with. The dialect is the SQL
    front-end of the backend's engine, found by the engine's name or a module
    it runs on (`_engines.MODULES`: Spark's backend is `pyspark`). Ibis stores
    the backend's SQL only (`Table.sql(dialect=X)` keeps Ibis's transpilation
    of the query into it), and that is the SQL the backend runs. With no
    backend (tables built without one), `SQL_DIALECT`, as for `sverify.sql`.
    The semantics is the plan's (`semantics()`), which a front-end reads
    under `"portable"` or its own engine's.

    Raises:
        ProducerUnsupported: The tables are bound to two backends, the
            backend's engine has no installed SQL front-end or two that run on
            its module, or the plan's
            semantics is another engine's.
    """
    from sverify import _engines, _plugins

    names = sorted({b.name for b in backends if getattr(b, "name", None)})
    if len(names) > 1:
        raise ProducerUnsupported(
            f"SQL over tables of two Ibis backends ({', '.join(names)}) is not supported",
            "bind its tables to one backend",
            construct="function sql",
        )
    if not names:
        plugin, _ = _plugins.sql_front_end(SQL_DIALECT)
        where = "on tables bound to no backend"
    else:
        (name,) = names
        where = f"on the Ibis backend {name}"
        reads = {e: p for e, p in _plugins.plugins().items() if p.sql is not None}
        # The engine of that name, whose SQL is its own even where it has no
        # front-end; else the engines that run on a module of it.
        found = (
            [reads[name]]
            if name in reads
            else []
            if name in _plugins.plugins()
            else [p for e, p in reads.items() if name in _engines.MODULES.get(e, ())]
        )
        if len(found) > 1:
            raise ProducerUnsupported(
                f"SQL {where} is ambiguous: the engines "
                f"{', '.join(sorted(p.engine for p in found))} all run on {name}",
                "write the step with Ibis expressions",
                construct="function sql",
            )
        if not found:
            reads = ", ".join(sorted(_plugins.sql_front_ends())) or "none"
            raise ProducerUnsupported(
                f"SQL {where} is not supported: no installed SQL front-end reads its "
                f"dialect (installed: {reads})",
                "write the step with Ibis expressions",
                construct="function sql",
            )
        (plugin,) = found
    assert plugin.sql is not None
    dialect, wanted = plugin.sql.read, semantics()
    if wanted not in ("portable", plugin.engine):
        raise ProducerUnsupported(
            f"SQL {where} is {dialect} SQL, which sverify reads under semantics "
            f"'portable' or {plugin.engine!r}, not {wanted!r}",
            "verify under one of those, or write the step with Ibis expressions",
            construct="function sql",
        )
    return wanted, dialect


def _view_sql(parent: Any) -> tuple[str, str]:
    """`_backend_sql` of the tables below `parent`."""
    return _backend_sql(t.source for t in parent.find((ops.DatabaseTable,)))


def sql_view_schema(parent: Any, query: str) -> Any:
    """The schema of `query` over `parent` (an aliased relation)."""
    tables = {**_physical_tables(parent), parent.name: parent.schema}
    return _lift(query, tables, *_view_sql(parent)).schema


def _splice(plan: Json, views: Mapping[str, Any]) -> Json:
    """The root relation of a lifted plan, with its function anchors in this
    plan's numbering and reads of `views` replaced by their plans."""
    names = function_names(plan, Unsupported)

    def walk(j: Any) -> Any:
        if isinstance(j, list):
            return [walk(v) for v in j]
        if not isinstance(j, dict):
            return j
        if "read" in j and "namedTable" in j["read"]:
            name = ".".join(j["read"]["namedTable"]["names"])
            if name in views:
                return walk_view(j["read"], views[name])
        out = {}
        for k, v in j.items():
            if k in ("scalarFunction", "windowFunction", "measure"):
                # Protobuf JSON leaves out anchor 0.
                v = {**v, "functionReference": _anchor(names[v.get("functionReference", 0)])}
                out[k] = {f: (a if f == "functionReference" else walk(a)) for f, a in v.items()}
            else:
                out[k] = walk(v)
        return out

    def walk_view(read: Json, view: Any) -> Json:
        common = read.get("common", {})
        if set(common) - {"direct", "emit"}:
            raise ProducerUnsupported(
                f"a read of a view with {sorted(common)} is not supported", construct="VIEW"
            )
        out = rel(view)
        if "filter" in read:
            out = {"filter": {"input": out, "condition": walk(read["filter"])}}
        if "projection" in read:
            items = read["projection"]["select"].get("structItems", [])
            out = emit_rel(out, [i.get("field", 0) for i in items])
        if "emit" in common:
            # A read may map its output columns with an emit.
            out = emit_rel(out, list(common["emit"].get("outputMapping", [])))
        return out

    (root,) = [r["root"] for r in plan["relations"] if "root" in r]
    return walk(root["input"])


def sql_model_schema(
    query: str, tables: Mapping[str, Any], semantics: str = "portable", dialect: str = SQL_DIALECT
) -> Any:
    """The schema of `query` over tables of these (Ibis) schemas."""
    return _lift_alone(query, tables, semantics, dialect).schema


def _lift_alone(query: str, tables: Mapping[str, Any], semantics: str, dialect: str) -> Any:
    """The lift of a step for what it says beside its plan. As in the plan, a column that no
    plan holds is left out where the query doesn't mention it (`prune`)."""
    read = drop_unmentioned(tables, step_mentions(query, dialect, tables))
    return _lift(query, read, semantics, dialect)


def lifted(op: Any) -> Any:
    """The lift of the `sverify.sql` step `op` (`SQLModel`), for its context and partial
    sums (`_lift_alone`)."""
    tables = {n: i.schema for n, i in zip(op.names, op.inputs, strict=True)}
    return _lift_alone(op.query, tables, op.semantics or "portable", op.dialect or SQL_DIALECT)


def _sql_model(op: Any) -> Json:
    inputs = dict(zip(op.names, op.inputs, strict=True))
    tables = {n: i.schema for n, i in inputs.items()}
    lift = _lift(op.query, tables, op.semantics or "portable", op.dialect or SQL_DIALECT)
    return _splice(lift.plan, inputs)


def _sql_string_view(op: Any) -> Json:
    if not isinstance(op.parent, ops.AliasedRelation):
        raise Unsupported(
            "SQL over a table needs an alias to refer to it: use t.alias(name).sql",
            construct="function sql",
        )
    parent = op.parent
    tables = {**_physical_tables(parent), parent.name: parent.schema}
    lifted = _lift(op.query, tables, *_view_sql(parent))
    return _splice(lifted.plan, {parent.name: parent.parent})


def _sql_query_result(op: Any) -> Json:
    import sqlglot as sg
    import sqlglot.expressions as sge

    wanted, dialect = _backend_sql([op.source])
    tables = {}
    for t in sg.parse_one(op.query, read=dialect).find_all(sge.Table):
        try:
            tables[t.name] = op.source.get_schema(t.name)
        except Exception:  # noqa: BLE001 - a CTE's name, say
            continue
    return _splice(_lift(op.query, tables, wanted, dialect).plan, {})


register(
    {
        ops.ScalarSubquery: _scalar_subquery,
        ops.ExistsSubquery: _exists_subquery,
        ops.InSubquery: _in_subquery,
    }
)


register_rels(
    {
        ops.UnboundTable: _read,
        ops.DatabaseTable: _read,
        ops.Filter: _filter,
        ops.Project: _project,
        ops.Aggregate: _aggregate,
        ops.Sort: _sort,
        ops.Limit: _limit,
        ops.Distinct: _distinct,
        ops.DropNull: _drop_null,
        ops.DropColumns: _drop_columns,
        ops.JoinChain: _join_chain,
        ops.Union: _set_op,
        ops.Intersection: _set_op,
        ops.Difference: _set_op,
        ops.SelfReference: lambda op: rel(op.parent),
        ops.JoinReference: lambda op: rel(op.parent),
        ops.AliasedRelation: lambda op: rel(op.parent),
        ops.FillNull: _fill_null,
        ops.InMemoryTable: _memtable,
        ops.DummyTable: _dummy_table,
        ops.SQLStringView: _sql_string_view,
        SQLModel: _sql_model,
        ops.SQLQueryResult: _sql_query_result,
    }
)
