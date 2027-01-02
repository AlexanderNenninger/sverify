"""Window functions of the Ibis producer (`window`), which projections use.

Part of the Ibis producer (`sverify.ibis_substrait`), derived from
ibis-substrait (Apache License 2.0); `__init__.py` notes the changes.
"""

from __future__ import annotations

import datetime as dt_
from collections.abc import Iterable
from typing import Any

import ibis.expr.datatypes as dt
import ibis.expr.operations as ops

from sverify.ibis_substrait._base import CONSTANT_FIX, Exprs, _sort_key, exact
from sverify.ibis_substrait._constructs import op_construct
from sverify.ibis_substrait.aggregates import measure
from sverify.ibis_substrait.temporal import _const_interval
from sverify.plan_json import (
    INTERVAL_MICROS,
    Json,
    ProducerUnsupported,
    Unsupported,
    literal,
    range_guard,
)
from sverify.plan_json import anchor as _anchor


def _window_functions(values: Iterable[Any]) -> list[Any]:
    found: list[Any] = []

    def walk(node: Any) -> None:
        if isinstance(node, ops.WindowFunction):
            if node not in found:
                found.append(node)
            return
        if isinstance(node, ops.Value):
            for a in node.__args__:
                for v in a if isinstance(a, tuple) else (a,):
                    walk(v)

    for v in values:
        walk(v)
    return found


def _ordered_pick(func: Any) -> bool:
    """`first(order_by=)` / `last(order_by=)` as a window function: the value
    of the first (last) non-NULL row of the partition in the aggregate's own
    order (#1913). With `where=` Ibis itself has no window form."""
    return isinstance(func, ops.First | ops.Last) and bool(func.order_by)


def window_inputs(w: Any) -> list[Any]:
    """The expressions of the window `w` that the Lean parser reads as
    columns: the partitions and the sort keys. The producer projects those
    that are not columns first (#1930)."""
    return [*w.group_by, *(o.arg for o in w.order_by)]


_US_PER_DAY = 86_400_000_000


def _frame_offset(op: Any, b: Any) -> int:
    """A frame bound's offset: rows, or for a RANGE frame the sort key's unit
    (microseconds of a timestamp, days of a date)."""
    v = b.value
    if v.dtype.is_interval():
        key = op.order_by[0].arg.dtype if len(op.order_by) == 1 else None
        if key is None or not key.is_temporal():
            # DuckDB can't subtract an interval from a number (#4352, M37).
            raise ProducerUnsupported(
                "an interval bound of a RANGE frame needs one date or timestamp sort key",
                construct="FRAME",
            )
        micros = _interval_offset(v)
        if key.is_date():
            if micros % _US_PER_DAY:
                raise ProducerUnsupported(
                    "a RANGE frame over a date needs whole days", construct="FRAME"
                )
            return micros // _US_PER_DAY
        return micros
    if isinstance(v, ops.Cast):
        v = v.arg
    if isinstance(v, ops.Negate) and isinstance(v.arg, ops.Literal):
        v = ops.Literal(-v.arg.value, v.arg.dtype) if isinstance(v.arg.value, int) else v
    if not isinstance(v, ops.Literal) or not isinstance(v.value, int) or isinstance(v.value, bool):
        raise ProducerUnsupported(
            "frame offsets must be integer constants (a column or expression offset "
            "makes each row's frame its own)",
            CONSTANT_FIX,
            construct="FRAME",
        )
    return v.value


def _interval_offset(v: Any) -> int:
    """A constant interval of days or less, in microseconds (Ibis writes a
    zero bound as a cast of an integer)."""
    c = _const_interval(v)
    if c is not None and not c[0]:
        return c[1]
    dtype = v.dtype
    if isinstance(v, ops.Cast):
        v = v.arg
    if isinstance(v, ops.Literal) and v.value is not None:
        if isinstance(v.value, dt_.timedelta):
            return v.value // dt_.timedelta(microseconds=1)
        factor = INTERVAL_MICROS.get(dtype.unit.short)
        if factor is not None and isinstance(v.value, int):
            return v.value * factor
    raise ProducerUnsupported(
        "frame offsets must be constant intervals of days or less",
        CONSTANT_FIX,
        construct="FRAME",
    )


def _bound(op: Any, b: Any) -> Json:
    if b is None:
        return {"unbounded": {}}
    k = _frame_offset(op, b)
    if k == 0:
        return {"currentRow": {}}
    # A negative offset counts the other way, as Ibis's signed offsets mean
    # (`following=-1` is `1 PRECEDING`); Ibis's own SQL writes it as given,
    # which DuckDB refuses (docs/upstream/bugs/IB-4.json).
    side = "preceding" if b.preceding == (k > 0) else "following"
    return {side: {"offset": str(abs(k))}}


#: Ibis's ranking functions, by Substrait name.
_RANKS = {
    ops.MinRank: "rank",
    ops.DenseRank: "dense_rank",
    ops.PercentRank: "percent_rank",
    ops.CumeDist: "cume_dist",
}


def _ordered_first_last(x: Exprs, op: Any) -> Json:
    """`FIRST_VALUE(x) OVER (… ORDER BY o <the window's frame>)`, as Ibis
    writes it: a NULL first value stays NULL, whatever `include_null` says
    (IB-13; as for the unordered form below). In a window with no order,
    Ibis's SQL drops the aggregate's order and leaves the rows' order to the
    engine; the aggregate's order picks one of the values it may give."""
    func = op.func
    name = "first_value" if isinstance(func, ops.First) else "last_value"
    if op.order_by and tuple(op.order_by) != tuple(func.order_by):
        raise ProducerUnsupported(
            "first/last(order_by=) in a window with another order is not supported",
            construct="function " + name.removesuffix("_value"),
        )
    return {
        "windowFunction": {
            "functionReference": _anchor(name),
            "partitions": [x(g) for g in op.group_by],
            "sorts": [_sort_key(x, k) for k in func.order_by],
            "arguments": [{"value": x(func.arg)}],
            # The window's own frame, a current-row bound included (#4339).
            **_frame(op),
        }
    }


def _default_fits(name: str, column: Any, default: Any) -> None:
    """Refuse a default of `lag` or `lead` that its conversion to the column's type changes."""
    ty = default.dtype
    if column.is_null():
        # The plan holds a column of NULLs as 8-bit integers, and the default with it. Of a
        # default that isn't a literal, `-ibis.literal(300)`, the value isn't known here.
        value = default.value if isinstance(default, ops.Literal) else 128
        if ty.is_null() or ty.is_integer() and (value is None or -128 <= value < 128):
            return
        what = "of a column of NULLs without a type"
        hint = f'give the column that type where it is made: ibis.null("{ty}")'
    else:
        fraction = (ty.is_floating() or ty.is_decimal()) and (
            not isinstance(default, ops.Literal) or (default.value or 0) % 1 != 0
        )
        if not (column.is_integer() and fraction or column.is_temporal() and ty.is_integer()):
            return
        what = f"of a column of type {column}"
        hint = "write a default of the column's type, or cast the column in an earlier step"
    raise ProducerUnsupported(
        f"{name} {what}, with a default of type {ty}", hint, construct=f"function {name}"
    )


def window(x: Exprs, op: Any) -> Json:
    func = op.func
    args: list[Json] = []
    if _ordered_pick(func) and func.where is None:
        return _ordered_first_last(x, op)
    if isinstance(func, ops.RowNumber):
        name = "row_number"
    elif type(func) in _RANKS:
        name = _RANKS[type(func)]
    elif isinstance(func, ops.NTile):
        name, args = "ntile", [x(func.buckets, dt.int64)]
    elif isinstance(func, ops.Lag | ops.Lead):
        name = "lag" if isinstance(func, ops.Lag) else "lead"
        if not isinstance(func.arg, ops.Field):
            raise Unsupported(
                f"{name} of an expression is not supported; use a column",
                construct=f"function {name}",
            )
        offset = 1 if func.offset is None else func.offset
        if isinstance(offset, ops.Literal) and offset.dtype.is_integer():
            offset = offset.value
        if not isinstance(offset, int):
            # A column's offset or an interval (#4352, M36, M46): Ibis on
            # DuckDB refuses the interval, and the plan states a constant.
            raise ProducerUnsupported(
                f"{name} by an offset that is not an integer constant",
                CONSTANT_FIX,
                construct=f"function {name}",
            )
        args = [x(func.arg), literal(offset, dt.int64)]
        if func.default is not None:
            _default_fits(name, func.arg.dtype, func.default)
            args.append(x(func.default, exact(func)))
    elif isinstance(func, ops.First | ops.Last | ops.NthValue):
        if getattr(func, "where", None) is not None:
            raise ProducerUnsupported(
                "first/last with where= in a window is not supported",
                construct=op_construct(func),
            )
        if not isinstance(func.arg, ops.Field):
            raise Unsupported(
                "first/last/nth of an expression is not supported; use a column",
                construct="function first",
            )
        if isinstance(func, ops.First | ops.Last):
            # The frame's first or last value, NULL included: a plain
            # FIRST_VALUE/LAST_VALUE, as Ibis on DuckDB gives it with either
            # `include_null`.
            name = "first_value" if isinstance(func, ops.First) else "last_value"
            args = [x(func.arg)]
        else:
            nth = func.nth.value if isinstance(func.nth, ops.Literal) else None
            if not isinstance(nth, int) or nth < 0:
                raise ProducerUnsupported(
                    "nth must be a non-negative integer constant",
                    CONSTANT_FIX,
                    construct="function nth",
                )
            name, args = "nth_value", [x(func.arg), literal(nth + 1, dt.int64)]
    elif isinstance(func, ops.Reduction):
        m = measure(x, func)
        if m["measure"].get("sorts"):
            raise ProducerUnsupported(
                "window aggregates with their own order_by are not supported",
                construct=op_construct(func),
            )
        if "filter" in m or m["measure"]["invocation"] != "AGGREGATION_INVOCATION_ALL":
            raise ProducerUnsupported(
                "window aggregates with where= or DISTINCT are not supported", construct="WINDOW"
            )
        fn = m["measure"]
        return {
            "windowFunction": {
                "functionReference": fn["functionReference"],
                "partitions": [x(g) for g in op.group_by],
                "sorts": [_sort_key(x, k) for k in op.order_by],
                "arguments": fn["arguments"],
                # A variance's distribution (`Parse.parseWindow`).
                **({"options": fn["options"]} if "options" in fn else {}),
                **_frame(op),
            }
        }
    else:
        raise ProducerUnsupported(
            f"window function {type(func).__name__} is not supported",
            construct=op_construct(func),
        )
    return {
        "windowFunction": {
            "functionReference": _anchor(name),
            "partitions": [x(g) for g in op.group_by],
            "sorts": [_sort_key(x, k) for k in op.order_by],
            "arguments": [{"value": a} for a in args],
            **_frame(op),
        }
    }


def frame_guard(op: Any, function: Json) -> Json | None:
    """The guard of the window `op`'s RANGE frame over an integer key
    (`plan_json.range_guard`), read from its `function` in the plan."""
    w = function["windowFunction"]
    keys = op.func.order_by if _ordered_pick(op.func) else op.order_by
    if len(keys) != 1:
        return None
    return range_guard(w, w["sorts"][0], keys[0].arg.dtype)


def _frame(op: Any) -> Json:
    return {
        "lowerBound": _bound(op, op.start),
        "upperBound": _bound(op, op.end),
        "boundsType": "BOUNDS_TYPE_RANGE" if op.how == "range" else "BOUNDS_TYPE_ROWS",
    }
