"""Windows, aggregates and grouping sets for the lift (`sverify.sql_lift`):
named windows, frames and their bounds, the ranking functions, the aggregates
and `GROUPING` calls of a select, and the grouping sets of `ROLLUP`, `CUBE` and
`GROUPING SETS`."""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from typing import TYPE_CHECKING, Any, cast

import ibis.expr.datatypes as dt
import sqlglot.expressions as sge

from sverify.plan_json import (
    Json,
    SqlUnsupported,
    Unsupported,
    anchor,
    if_then,
    literal,
    type_json,
)
from sverify.sql_lift.surface import _current, _function, _normalized, _shown, interval_terms
from sverify.sql_lift.toolkit import _AGGREGATES, PARSE_REWRITES, Bound, E, _option, fn

if TYPE_CHECKING:
    from sverify.sql_lift._base import _Lift


def _any_value(tree: sge.Expr) -> sge.Expr:
    """SQLGlot reads DuckDB's `any_value(x)` as `IgnoreNulls(AnyValue(x))`; it
    skips NULLs, so it is the `AnyValue` node (#319)."""

    def unwrap(n: sge.Expr) -> sge.Expr:
        if isinstance(n, sge.IgnoreNulls) and isinstance(n.this, sge.AnyValue):
            return n.this
        return n

    return tree.transform(unwrap, copy=False)


_WINDOW_PARTS = {"partition_by": "a PARTITION BY", "order": "an ORDER BY", "spec": "a frame"}


def _named_windows(tree: sge.Expr) -> sge.Expr:
    """`WINDOW w AS (…)`: each `OVER w` or `OVER (w ORDER BY …)` of the same
    SELECT written out (#319). A window that adds a PARTITION BY, a second
    ORDER BY or a second frame to the named one is refused, as SQL does."""
    for sel in list(tree.find_all(sge.Select)):
        defs = sel.args.get("windows")
        if not defs:
            continue
        named = {}
        for d in defs:
            if d.args.get("alias") is not None:
                raise SqlUnsupported(
                    f"WINDOW {d.this.name} is defined from another named window; write it out",
                    construct="WINDOW",
                )
            if _normalized(d.this) in named:  # DuckDB refuses it (#4351, L40)
                raise SqlUnsupported(
                    f"the window {d.this.name} is defined twice",
                    hint="give each window its own name",
                    construct="WINDOW",
                )
            named[_normalized(d.this)] = d
        sel.set("windows", None)
        for w in list(sel.find_all(sge.Window)):
            if w.find_ancestor(sge.Select) is not sel or w.args.get("alias") is None:
                continue
            base = named.get(_normalized(w.args["alias"]))
            if base is None:
                raise SqlUnsupported(
                    f"the window {w.args['alias'].name} is not defined in this SELECT",
                    hint="write the window in its OVER (…), or name one this SELECT defines",
                    construct="WINDOW",
                )
            for key in ("partition_by", "order", "spec"):
                mine, theirs = w.args.get(key), base.args.get(key)
                if mine and theirs:
                    raise SqlUnsupported(
                        f"OVER ({w.args['alias'].name} …) adds {_WINDOW_PARTS[key]} to the "
                        "named window, which SQL refuses",
                        hint="write the whole window in its OVER (…)",
                        construct="WINDOW",
                    )
                if theirs:
                    w.set(key, theirs.copy())
            w.set("alias", None)
    return tree


PARSE_REWRITES.extend([(_any_value, (sge.IgnoreNulls,)), (_named_windows, (sge.Window,))])


def _nan_corr(
    args: list[E], out: Any, invocation: str, where: Json | None
) -> tuple[list[tuple[Json, Any]], Callable[[list[Json]], E]]:
    """DuckDB's `CORR` (`duckdb-corr`): the portable profile's, but NaN where that
    is NULL and some pair has no NULL (one pair, or a side whose values are
    all equal). Two measures: the correlation, and a count of those pairs."""
    pair = fn(
        "and",
        [fn("not", [fn("is_null", [a.json], dt.boolean)], dt.boolean) for a in args],
        dt.boolean,
    )
    corr = {
        "functionReference": anchor("corr"),
        "arguments": [{"value": a.json} for a in args],
        "outputType": type_json(out),
        "invocation": invocation,
    }
    pairs = {
        "functionReference": anchor("count"),
        "arguments": [],
        "outputType": type_json(dt.int64),
        "invocation": "AGGREGATION_INVOCATION_ALL",
    }
    both = pair if where is None else fn("and", [where, pair], dt.boolean)
    measures = [
        ({"measure": corr, **({"filter": where} if where is not None else {})}, out),
        ({"measure": pairs, "filter": both}, dt.int64),
    ]

    def finish(refs: list[Json]) -> E:
        r, n = refs
        degenerate = fn(
            "and",
            [
                fn("is_null", [r], dt.boolean),
                fn("gt", [n, literal(0, dt.int64)], dt.boolean),
            ],
            dt.boolean,
        )
        return E(if_then([(degenerate, literal(float("nan"), dt.float64))], r), out)

    return measures, finish


def _distribution(population: bool) -> Json:
    """The variance family's `distribution`: a sample's or a population's."""
    return _option("distribution", "POPULATION" if population else "SAMPLE")


def _bool_json(lf: _Lift, e: E) -> Json:
    if not (e.type.is_boolean() or e.type.is_null()):
        raise SqlUnsupported(f"NOT of a {e.type} is not supported", construct="NOT")
    return lf.to(e, dt.boolean).json


def _own(nodes: Sequence[sge.Expression | None], kind: type[sge.Expression]) -> list[Any]:
    """The `kind` nodes in `nodes`, in order: the query's own, not those of
    its subqueries (#4351, L12: a scalar subquery's `UNNEST` is not one of
    the outer SELECT's)."""

    def nested(x: sge.Expression, top: sge.Expression) -> bool:
        return x is not top and isinstance(x, sge.Subquery | sge.Select)

    return [
        x
        for n in nodes
        if n is not None
        for x in n.walk(prune=lambda x, n=n: nested(x, n))
        if isinstance(x, kind)
    ]


def _explodes(parts: list[sge.Expression | None]) -> list[sge.Explode]:
    """The `UNNEST`s of the select list (SQLGlot's `Explode`)."""
    return _own(parts, sge.Explode)


#: Ranking window functions: the Substrait name and the type (DuckDB's).
_RANKING: dict[type, tuple[str, Any]] = {
    sge.RowNumber: ("row_number", dt.int64),
    sge.Rank: ("rank", dt.int64),
    sge.DenseRank: ("dense_rank", dt.int64),
    sge.PercentRank: ("percent_rank", dt.float64),
    sge.CumeDist: ("cume_dist", dt.float64),
    sge.Ntile: ("ntile", dt.int64),
}


def _frame(w: sge.Window, ordered: bool, lf: _Lift | None = None, key: Any = None) -> Json:
    """The frame: the one written, else DuckDB's default, from the start of
    the partition to the current row and its peers with an ORDER BY (RANGE),
    the whole partition without. A RANGE offset over a timestamp or a date
    may be a constant `INTERVAL` of days or less (#811): the model counts it
    in microseconds (days for a date), the unit of its one sort key."""
    spec = w.args.get("spec")
    if spec is None:
        upper = {"currentRow": {}} if ordered else {"unbounded": {}}
        return {
            "lowerBound": {"unbounded": {}},
            "upperBound": upper,
            "boundsType": "BOUNDS_TYPE_RANGE",
        }
    if spec.args.get("exclude"):
        raise SqlUnsupported(
            "a window frame with EXCLUDE is not supported", construct="WINDOW FRAME"
        )
    kind = (spec.args.get("kind") or "").upper()
    if kind not in ("ROWS", "RANGE"):
        raise SqlUnsupported(f"{kind} frames are not supported", construct="WINDOW FRAME")

    def bound(value: Any, side: str | None, start: bool) -> Json:
        if isinstance(value, str) and value.upper() == "UNBOUNDED":
            # Only the start PRECEDING and the end FOLLOWING; DuckDB refuses
            # the others (#4351, L39).
            if (side or "").upper() != ("PRECEDING" if start else "FOLLOWING"):
                raise SqlUnsupported(
                    f"a frame {'start' if start else 'end'} of UNBOUNDED {side or ''}".rstrip()
                    + " is not valid SQL",
                    hint="write UNBOUNDED PRECEDING as the start, or UNBOUNDED FOLLOWING as "
                    "the end, instead",
                    construct="WINDOW FRAME",
                )
            return {"unbounded": {}}
        if value is None or (isinstance(value, str) and value.upper() == "CURRENT ROW"):
            return {"currentRow": {}}
        if isinstance(value, sge.Interval) and lf is not None:
            n = _interval_offset(lf, value, kind, key)
        elif not (isinstance(value, sge.Literal) and not value.is_string and value.this.isdigit()):
            raise Unsupported(
                f"frame offset {value} is not supported; use an integer constant",
                construct="WINDOW FRAME",
            )
        else:
            n = int(value.this)
            _check_integer_offset(value, kind, key)
        if n == 0:
            return {"currentRow": {}}
        return {(side or "preceding").lower(): {"offset": str(n)}}

    return {
        "lowerBound": bound(spec.args.get("start"), spec.args.get("start_side"), start=True),
        "upperBound": bound(spec.args.get("end"), spec.args.get("end_side"), start=False),
        "boundsType": f"BOUNDS_TYPE_{kind}",
    }


def _check_integer_offset(value: sge.Literal, kind: str, key: Any) -> None:
    """Refuse a RANGE frame's integer offset over a key that isn't a number, such
    as a timestamp, which the engines reject. Over a date it counts days, which
    only DuckDB's lift reads (`Surface.range_offset_widens`): Spark's `date_add`
    waits for a fact."""
    if kind != "RANGE" or key is None:
        return
    if not (key.is_numeric() or (key.is_date() and _current().range_offset_widens)):
        raise SqlUnsupported(
            f"frame offset {value} over a key of type {key} is not supported",
            hint="order the window by an integer key",
            construct="WINDOW FRAME",
        )


def _interval_offset(lf: _Lift, value: sge.Interval, kind: str, key: Any) -> int:
    """A RANGE frame's `INTERVAL` offset in the unit of its sort key (#811):
    microseconds for a timestamp, days for a date."""
    if kind != "RANGE" or key is None or not (key.is_timestamp() or key.is_date()):
        raise SqlUnsupported(
            f"frame offset {_shown(value)} needs a RANGE frame over one timestamp or date",
            construct="WINDOW FRAME",
        )
    months, micros = lf.expr(value, [], Bound()).value
    day = 86_400_000_000
    if months or micros < 0:
        raise Unsupported(
            f"frame offset {_shown(value)}: months and years have no fixed length; "
            "use days or less",
            construct="WINDOW FRAME",
        )
    days = any(n and u in ("day", "week") for n, u in interval_terms(value))
    if key.is_timestamp() and key.timezone is not None and days:
        # DuckDB adds a day in the session's time zone, which a daylight
        # saving change makes 23 or 25 hours; hours and smaller units are
        # exact (#4351, L23).
        raise SqlUnsupported(
            f"frame offset {_shown(value)} over a TIMESTAMPTZ: a day follows the session "
            "time zone in DuckDB",
            hint="order by the timestamp AT TIME ZONE 'UTC', or use an offset in hours",
            issue=1725,
            construct="WINDOW FRAME",
        )
    if key.is_date():
        if micros % day:
            raise SqlUnsupported(
                f"frame offset {_shown(value)} over a DATE must be whole days",
                construct="WINDOW FRAME",
            )
        return micros // day
    return micros


def _bound_guard(fr: Json, key: Json, t: Any) -> Json | None:
    """Where the engine raises computing a RANGE frame's bounds: it adds an
    offset to (subtracts it from) an integer key in the key's type, and a
    bound that leaves the type is an overflow (`sql_export/range_frames.test`,
    spark-range-offset-cast). An offset the key's type cannot hold widens the
    arithmetic to the offset's type where the dialect does
    (`Surface.range_offset_widens`), and is refused otherwise. The condition
    on the key (a column) that a row's bound overflows, or None for a frame
    without integer offsets or where no row overflows."""
    if fr.get("boundsType") != "BOUNDS_TYPE_RANGE" or not t.is_integer():
        return None
    bits = t.nbytes * 8
    lo, hi = -(2 ** (bits - 1)), 2 ** (bits - 1) - 1
    desc = "DESC" in key["direction"]
    k = key["expr"]
    conds = []
    for b in (fr["lowerBound"], fr["upperBound"]):
        side = "preceding" if "preceding" in b else "following" if "following" in b else None
        if side is None:
            continue
        n = int(b[side]["offset"])
        # The bound is computed in the key's type, or past it in the type
        # DuckDB gives the literal: INTEGER, BIGINT or HUGEINT.
        lo_w, hi_w = lo, hi
        if n > hi:
            wide = 32 if n < 2**31 else 64 if n < 2**63 else 128
            if not _current().range_offset_widens or n >= 2**127:
                raise SqlUnsupported(
                    f"a RANGE frame offset of {n} over a key of type {t}: the engine casts "
                    "the offset to the key's type, which cannot hold it",
                    hint="cast the ORDER BY key to a wider integer type",
                    construct="RANGE",
                )
            lo_w, hi_w = -(2 ** (wide - 1)), 2 ** (wide - 1) - 1
        # ASC: `PRECEDING` subtracts, `FOLLOWING` adds; DESC the other way.
        # An edge past the key's type is one no key reaches: no row overflows.
        if (side == "preceding") != desc:
            edge, op = lo_w + n, "lt"
        else:
            edge, op = hi_w - n, "gt"
        if lo <= edge <= hi:
            conds.append(fn(op, [k, literal(edge, t)], dt.boolean))
    if not conds:
        return None
    out = conds[0]
    for c in conds[1:]:
        out = fn("or", [out, c], dt.boolean)
    return out


def _windows(nodes: list[sge.Expression | None]) -> list[sge.Window]:
    """The window functions in `nodes`, each once, in order; not those of
    subqueries."""
    found: list[sge.Window] = []
    for w in _own(nodes, sge.Window):
        if w not in found:
            found.append(w)
    return found


def _aggregates(nodes: list[sge.Expression | None]) -> list[sge.Expression]:
    """The aggregate calls in `nodes`, each once, in order; not those of
    subqueries."""
    found: list[sge.Expression] = []

    def walk(n: sge.Expression) -> None:
        if isinstance(n, sge.Window):
            # The window's own function is not an aggregate of the query; an
            # aggregate in its arguments, partitions or order is.
            f = n.this.this if isinstance(n.this, sge.IgnoreNulls | sge.RespectNulls) else n.this
            for child in [*f.iter_expressions(), *n.iter_expressions()]:
                if child is not n.this:
                    walk(child)
            return
        if isinstance(n, sge.Subquery | sge.Select):
            return
        if isinstance(n, sge.Filter) and type(n.this) in _AGGREGATES:
            if n not in found:
                found.append(n)
            return
        if type(n) in _AGGREGATES:
            # A scalar subquery's aggregate is its own: the clock is one (#5549).
            if any(a is not n for a in _own([n], sge.Expression) if type(a) in _AGGREGATES):
                raise SqlUnsupported(
                    f"nested aggregates ({_shown(n)}) are not allowed",
                    hint="compute the inner aggregate in a subquery",
                    construct=_function(n),
                )
            if n not in found:
                found.append(n)
            return
        if isinstance(n, sge.Grouping):
            return  # a column of the grouping sets, not a measure
        if isinstance(n, sge.AggFunc):
            raise SqlUnsupported(
                f"aggregate {n.sql_name()}() is not supported yet",
                construct=_function(n),
            )
        for child in n.iter_expressions():
            walk(child)

    for n in nodes:
        if n is not None:
            walk(n)
    return found


def _groupings(select: sge.Select, nodes: list[sge.Expression | None]) -> list[sge.Grouping]:
    """The `GROUPING(…)` calls of `select` in `nodes`, each once, in order;
    not those of subqueries."""
    found: list[sge.Grouping] = []
    for n in nodes:
        for g in n.find_all(sge.Grouping) if n is not None else ():
            if g.find_ancestor(sge.Select) in (select, None) and g not in found:
                found.append(g)
    return found


def _grouping_sets(
    group: sge.Group | None, outputs: Sequence[sge.Expression] = ()
) -> tuple[list[sge.Expression], list[list[int]]]:
    """GROUP BY's keys, each once, and its grouping sets, as indices into
    them: one set for a plain GROUP BY; ROLLUP, CUBE and GROUPING SETS give
    several, and several of those listed give their cross product. A key
    that is an integer constant is a position in the select list `outputs`,
    as DuckDB reads it; `qualify` writes the alias of a constant so
    (`GROUPING SETS ((k), ())` with `7 AS k` is `GROUPING SETS ((1), ())`).
    Parentheses around a key say nothing (#5351). One key under two names, such as
    `b` and `t.b`, is refused where there are several sets: DuckDB counts two
    grouping columns, the lift one (#5338)."""
    keys: list[sge.Expression] = []
    written = [] if group is None else group.meta.get(WRITTEN_KEYS)
    unnamed = iter(written or [])
    names: list[set[str | None]] = []

    def index(e: sge.Expression) -> int:
        e = cast(sge.Expression, e.unnest())
        name = next(unnamed, None)
        if name is None and written is not None:
            raise RuntimeError("a grouping key has no written name")
        if (
            isinstance(e, sge.Literal)
            and not e.is_string
            and e.this.isdigit()
            and 1 <= int(e.this) <= len(outputs)
        ):
            e = cast(sge.Expression, outputs[int(e.this) - 1].unalias())
        for i, k in enumerate(keys):
            if k == e:
                names[i].add(name)
                return i
        keys.append(e)
        names.append({name})
        return len(keys) - 1

    def element(e: sge.Expression) -> list[int]:
        # An element of ROLLUP, CUBE or GROUPING SETS: a key, or a tuple of keys.
        e = cast(sge.Expression, e.unnest())
        return [index(x) for x in e.expressions] if isinstance(e, sge.Tuple) else [index(e)]

    def sets_of(item: sge.Expression) -> list[list[int]]:
        if isinstance(item, sge.Rollup):
            es = [element(e) for e in item.expressions]
            return [[k for e in es[:n] for k in e] for n in range(len(es), -1, -1)]
        if isinstance(item, sge.Cube):
            es = [element(e) for e in item.expressions]
            n = len(es)
            return [
                [k for j, e in enumerate(es) if not mask >> (n - 1 - j) & 1 for k in e]
                for mask in range(2**n)
            ]
        if isinstance(item, sge.GroupingSets):
            return [s for x in item.expressions for s in sets_of(x)]
        return [element(item)]

    # SQLGlot lists ROLLUP, CUBE and GROUPING SETS with the keys.
    items = [] if group is None else group.expressions
    sets: list[list[int]] = [[]]
    for item in items:
        listed = sets_of(item)
        sets = [a + [k for k in b if k not in a] for a in sets for b in listed]
    if next(unnamed, None) is not None:
        raise RuntimeError("a written name has no grouping key")
    twice = next((i for i, n in enumerate(names) if len(n) > 1), None)
    if len(sets) > 1 and twice is not None:
        raise SqlUnsupported(
            f"the grouping sets name {_shown(keys[twice])} in two ways: "
            f"{', '.join(sorted(n for n in names[twice] if n))}",
            hint="write the column in one way, under one name",
            construct="GROUPING SETS",
        )
    return keys, sets


#: Where a `Group` keeps its keys as the query writes them, in `grouping_keys`'s order.
WRITTEN_KEYS = "sverify_written_keys"


def grouping_keys(group: sge.Expr) -> Iterator[sge.Expr]:
    """The keys of a GROUP BY in the order `_grouping_sets` looks them up."""
    for item in group.expressions:
        if isinstance(item, sge.Rollup | sge.Cube | sge.GroupingSets):
            yield from grouping_keys(item)
        else:
            inner = item.unnest()
            yield from inner.expressions if isinstance(inner, sge.Tuple) else (inner,)


def _grouping_value(node: sge.Grouping, keys: list[sge.Expression], s: list[int]) -> int:
    """`GROUPING(a, b, …)` in the grouping set `s`: a bit per argument, the
    first the highest, set where the set leaves the key out."""
    value = 0
    for a in node.expressions:
        i = next((i for i, k in enumerate(keys) if k == a.unnest()), None)
        if i is None:
            raise SqlUnsupported(
                f"{_shown(node)}: GROUPING of {_shown(a)}, which is not a key", construct="GROUPING"
            )
        value = value * 2 + (i not in s)
    return value


def _count_star() -> Json:
    return {
        "measure": {
            "functionReference": anchor("count"),
            "arguments": [],
            "outputType": type_json(dt.int64),
            "invocation": "AGGREGATION_INVOCATION_ALL",
        }
    }
