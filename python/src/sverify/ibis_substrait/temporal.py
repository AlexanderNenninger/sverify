"""Temporal rules of the Ibis producer: dates, timestamps, times and intervals.

Part of the Ibis producer (`sverify.ibis_substrait`), derived from
ibis-substrait (Apache License 2.0); `__init__.py` notes the changes.
"""

from __future__ import annotations

import datetime as dt_
from collections.abc import Callable
from typing import Any

import ibis.expr.datatypes as dt
import ibis.expr.operations as ops

from sverify.ibis_substrait._base import CONSTANT_FIX, Exprs, register, register_refusals
from sverify.ibis_substrait._constructs import class_construct
from sverify.plan_json import (
    EPOCH,
    Json,
    ProducerUnsupported,
    Unsupported,
    add_months_json,
    between,
    call,
    cast_json,
    if_then,
    interval_json,
    interval_parts,
    literal,
    make_date_json,
    make_timestamp_json,
)


def _date_part(part: str) -> Callable[[Exprs, Any], Json]:
    return lambda x, op: call("date_part", [literal(part, dt.string), x(op.arg)])


def _date(x: Exprs, op: Any) -> Json:
    # A date, as Ibis types it.
    return cast_json(x(op.arg), dt.date)


def _truncate(x: Exprs, op: Any) -> Json:
    unit = op.unit.name.lower()
    if unit == "nanosecond":
        raise ProducerUnsupported(
            "truncating to nanoseconds is not supported; timestamps have microseconds",
            construct="function truncate",
        )
    return call("date_trunc", [literal(unit, dt.string), x(op.arg)])


# Dates, timestamps and intervals (`core/Sverify/Core/Time.lean`): an interval is
# months plus microseconds, and Lean reads month intervals only as constants
# added to a date or timestamp; days added to a date may be a column's count.


#: The units an integer cast to an interval may have (ruling 186 T1). Weeks
#: are refused: Ibis's DuckDB compiler raises on them (#4352, M41, ruling 467).
_CAST_UNITS = frozenset({"D", "h", "m", "s"})


def _from_integer(op: Any) -> Any:
    """`op`, with a cast of an integer to an interval of weeks, days, hours,
    minutes or seconds read as the `IntervalFromInteger` it means
    (`i.cast("interval('D')")`, #1926). Months and years stay refused."""
    match op:
        case ops.Cast(arg=arg, to=dt.Interval(unit=unit)) if (
            arg.dtype.is_integer() and unit.short in _CAST_UNITS
        ):
            return ops.IntervalFromInteger(arg, unit=unit)
        case ops.Cast(arg=arg, to=dt.Interval(unit=unit)) if (
            arg.dtype.is_integer() and unit.short == "W"
        ):
            raise ProducerUnsupported(
                "a cast of an integer to an interval of weeks, which Ibis's DuckDB "
                'compiler refuses; use n.as_interval("W")',
                construct="CAST",
            )
    return op


def _const_interval(op: Any) -> tuple[int, int] | None:
    """An interval expression of constants, as months and microseconds."""
    op = _from_integer(op)
    match op:
        case ops.Literal(value=v, dtype=t) if v is not None:
            return interval_parts(v, t)
        case ops.IntervalFromInteger(arg=ops.Literal(value=n), unit=u) if n is not None:
            return interval_parts(n, dt.Interval(unit=u))
        case ops.IntervalAdd() | ops.IntervalSubtract():
            a, b = _const_interval(op.left), _const_interval(op.right)
            if a is None or b is None:
                return None
            sign = 1 if isinstance(op, ops.IntervalAdd) else -1
            return a[0] + sign * b[0], a[1] + sign * b[1]
        case ops.IntervalMultiply(left=iv, right=ops.Literal(value=int(n))):
            a = _const_interval(iv)
            return None if a is None else (a[0] * n, a[1] * n)
        case ops.Negate(arg=iv):
            a = _const_interval(iv)
            return None if a is None else (-a[0], -a[1])
    return None


def _interval(x: Exprs, op: Any) -> Json:
    """An interval expression: a constant, or a column's count of a unit of
    days or less (`multiply(n, INTERVAL '1' unit)`)."""
    c = _const_interval(op)
    if c is not None:
        return interval_json(*c)
    op = _from_integer(op)
    if isinstance(op, ops.IntervalFromInteger):
        months, micros = interval_parts(1, dt.Interval(unit=op.unit))
        if months:
            raise ProducerUnsupported(
                "a column's count of months or years is not supported", construct="INTERVAL"
            )
        return call("multiply", [x(op.arg, dt.int64), interval_json(0, micros)])
    if isinstance(op, ops.IntervalBinary):
        raise ProducerUnsupported(
            f"{type(op).__name__} of non-constant intervals is not supported", construct="INTERVAL"
        )
    return x(op)


def _interval_value(x: Exprs, op: Any) -> Json:
    # An interval on its own: microseconds (Lean refuses months there).
    return _interval(x, op)


def _temporal_add(name: str) -> Callable[[Exprs, Any], Json]:
    """`DateAdd`, `DateSub`, `TimestampAdd`, `TimestampSub`."""

    def rule(x: Exprs, op: Any) -> Json:
        if op.left.dtype.is_interval():
            left, right = op.right, op.left
        else:
            left, right = op.left, op.right
        if (
            isinstance(right, ops.IntervalFromInteger)
            and interval_parts(1, dt.Interval(unit=right.unit))[0]
        ):
            # A column's count of months or years (#1925).
            months, _ = interval_parts(1, dt.Interval(unit=right.unit))
            n = x(right.arg, dt.int64)
            if months != 1:
                n = call("multiply", [n, literal(months, dt.int64)])
            if name == "subtract":
                n = call("negate", [n])
            return add_months_json(x(left), n, op.left.dtype.is_timestamp())
        iv = _interval(x, right)
        return call(name, [x(left), iv])

    return rule


def _date_diff(x: Exprs, op: Any) -> Json:
    # An interval (microseconds) of whole days.
    days = call("date_diff", [x(op.left), x(op.right)])
    return call("multiply", [days, literal(86_400_000_000, dt.int64)])


def _delta_unit(op: Any) -> str:
    """A delta's unit, which must be a constant (#4352, M48)."""
    if not isinstance(op.part, ops.Literal):
        raise ProducerUnsupported(
            "a delta whose unit comes from a column; give the unit as a constant",
            construct="function delta",
        )
    return op.part.value


def _date_delta(x: Exprs, op: Any) -> Json:
    if _delta_unit(op) != "day":
        raise Unsupported(
            f"delta in {op.part.value}s is not supported; use days", construct="function delta"
        )
    return call("date_diff", [x(op.left), x(op.right)])


def _day_of_week_index(x: Exprs, op: Any) -> Json:
    # Monday is 0: `(date_part('dow', x) + 6) % 7`.
    dow = call("date_part", [literal("dow", dt.string), x(op.arg)])
    return call("modulus", [call("add", [dow, literal(6, dt.int64)]), literal(7, dt.int64)])


def _day_of_week_name(x: Exprs, op: Any) -> Json:
    index = _day_of_week_index(x, op)
    names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    ifs = [(call("equal", [index, literal(i, dt.int64)]), literal(n, dt.string))
           for i, n in enumerate(names)]  # fmt: skip
    return if_then(ifs, literal(None, dt.string))


def _as_date(x: Exprs, arg: Any) -> Json:
    return x(arg) if arg.dtype.is_date() else cast_json(x(arg), dt.date)


def _iso_year(x: Exprs, op: Any) -> Json:
    # The ISO year: the year of the week's Thursday.
    d = _as_date(x, op.arg)
    monday_index = _day_of_week_index(x, ops.DayOfWeekIndex(op.arg))
    to_thursday = call("subtract", [literal(3, dt.int64), monday_index])
    day = interval_json(0, 86_400_000_000)
    thursday = call("add", [d, call("multiply", [to_thursday, day])])
    return call("date_part", [literal("year", dt.string), thursday])


def _epoch_seconds(x: Exprs, op: Any) -> Json:
    """Whole seconds since 1970-01-01, rounded toward zero."""
    i64 = dt.int64

    def part(p: str) -> Json:
        return call("date_part", [literal(p, dt.string), x(op.arg)])

    days = call("date_diff", [_as_date(x, op.arg), literal(dt_.date(1970, 1, 1), dt.date)])
    secs = call("multiply", [days, literal(86400, i64)])
    if op.arg.dtype.is_date():
        return secs
    for p, k in (("hour", 3600), ("minute", 60), ("second", 1)):
        secs = call("add", [secs, call("multiply", [part(p), literal(k, i64)])])
    # Floor to truncation: before 1970, a fraction of a second rounds up.
    frac = call("modulus", [part("microsecond"), literal(1_000_000, i64)])
    before = call("lt", [x(op.arg), literal(EPOCH, dt.timestamp)])
    up = call("and", [before, call("not_equal", [frac, literal(0, i64)])])
    return call("add", [secs, if_then([(up, literal(1, i64))], literal(0, i64))])


def _sub_second(divisor: int) -> Callable[[Exprs, Any], Json]:
    """Ibis's millisecond (0-999) and microsecond (0-999999) of the second;
    `date_part` counts them within the minute."""

    def rule(x: Exprs, op: Any) -> Json:
        us = call("date_part", [literal("microsecond", dt.string), x(op.arg)])
        within = call("modulus", [us, literal(1_000_000, dt.int64)])
        return within if divisor == 1 else call("divide", [within, literal(divisor, dt.int64)])

    return rule


def _date_truncate(x: Exprs, op: Any) -> Json:
    unit = op.unit.name.lower()
    if unit not in ("day", "week", "month", "quarter", "year"):
        raise ProducerUnsupported(
            f"truncating a date to a {unit} is not supported", construct="function truncate"
        )
    return call("date_trunc", [literal(unit, dt.string), x(op.arg)])


# Constructors, formatting and times of day.


def _constants(*args: Any) -> list[int] | None:
    """The values of integer literals, or None if one is not a constant."""
    values: list[int] = []
    for a in args:
        v = a.value if isinstance(a, ops.Literal) else None
        if not isinstance(v, int) or isinstance(v, bool):
            return None
        values.append(v)
    return values


def _from_parts(build: Callable[..., Any], dtype: Any, what: str) -> Callable[[Exprs, Any], Json]:
    """`DateFromYMD` and friends: of constants, a literal; a bad date is an
    error. A date or timestamp of columns is `make_date_json` or
    `make_timestamp_json`; the others of columns are refused."""

    def rule(x: Exprs, op: Any) -> Json:
        values = _constants(*op.args)
        if values is None and isinstance(op, ops.DateFromYMD):
            # `make_date` of columns (#809), which raises outside the calendar.
            return make_date_json(*(x(a, dt.int64) for a in op.args))
        if values is None and isinstance(op, ops.TimestampFromYMDHMS):
            if not all(a.dtype.is_integer() for a in op.args):
                raise ProducerUnsupported(
                    f"{what} of columns is only supported of integers",
                    construct="function make_timestamp",
                )
            return make_timestamp_json(*(x(a, dt.int64) for a in op.args))
        if values is None:
            raise ProducerUnsupported(
                f"{what} of columns is not supported, only of constants",
                CONSTANT_FIX,
                construct=class_construct(what),
            )
        try:
            value = build(*values)
        except (ValueError, OverflowError) as e:
            raise ProducerUnsupported(
                f"{what} of {values}: {e}", construct=class_construct(what)
            ) from e
        return literal(value, dtype)

    return rule


_UNIX_MICROS = {"s": 1_000_000, "ms": 1_000, "us": 1}


def from_unix(x: Exprs, arg: Any, unit: str, to: dt.DataType = dt.timestamp) -> Json:
    """The integer `arg`, a count of `unit` (s, ms or us) since 1970-01-01, as
    the timestamp `to`: Substrait's cast reads microseconds."""
    us, k = x(arg, dt.int64), _UNIX_MICROS[unit]
    return cast_json(us if k == 1 else call("multiply", [us, literal(k, dt.int64)]), to)


def _from_unix(x: Exprs, op: Any) -> Json:
    if op.unit.short not in _UNIX_MICROS:
        raise ProducerUnsupported(
            f"timestamps from {op.unit.plural} are not supported",
            construct="function to_timestamp",
        )
    return from_unix(x, op.arg, op.unit.short)


def _strftime(x: Exprs, op: Any) -> Json:
    if not (op.arg.dtype.is_timestamp() or op.arg.dtype.is_date()):
        raise ProducerUnsupported(
            "strftime is only supported of timestamps and dates", construct="function strftime"
        )
    if not isinstance(op.format_str, ops.Literal):
        raise ProducerUnsupported(
            "strftime formats must be constants",
            CONSTANT_FIX,
            construct="function strftime",
        )
    # A date is its midnight, as in DuckDB.
    arg = x(op.arg, dt.timestamp) if op.arg.dtype.is_date() else x(op.arg)
    return call("strftime", [arg, literal(op.format_str.value, dt.string)])


def _bucket(x: Exprs, op: Any) -> Json:
    """`date_bin`: buckets of a constant interval of days or less, counted
    from 1970-01-01 plus the offset (Ibis's origin)."""
    c = _const_interval(op.interval)
    o = (0, 0) if op.offset is None else _const_interval(op.offset)
    if c is None or c[0] or c[1] <= 0 or o is None or o[0]:
        raise ProducerUnsupported(
            "bucket needs constant intervals of days or less",
            CONSTANT_FIX,
            construct="function bucket",
        )
    origin = {"literal": {"precisionTimestamp": {"precision": 6, "value": str(o[1])}}}
    return call("date_bin", [interval_json(0, c[1]), x(op.arg), origin])


#: The microseconds of the units of a timestamp's delta (D58).
_DELTA_MICROS = {
    "microsecond": 1, "millisecond": 1_000, "second": 1_000_000,
    "minute": 60_000_000, "hour": 3_600_000_000, "day": 86_400_000_000,
}  # fmt: skip


def _timestamp_delta(x: Exprs, op: Any) -> Json:
    """`a.delta(b, unit)` is the units crossed from `b` to `a` (D58): each
    side floored to its unit (`date_bin` from the epoch), the difference
    divided by the unit."""
    unit = _delta_unit(op)
    if unit not in _DELTA_MICROS:
        raise Unsupported(
            f"delta in {unit}s is not supported; use days or a shorter unit",
            construct="function delta",
        )
    us = _DELTA_MICROS[unit]
    origin = {"literal": {"precisionTimestamp": {"precision": 6, "value": "0"}}}

    def floor(e: Any) -> Json:
        return call("date_bin", [interval_json(0, us), x(e), origin])

    diff = call("subtract", [floor(op.left), floor(op.right)])
    return call("divide", [diff, literal(us, dt.int64)])


def _time_add(name: str) -> Callable[[Exprs, Any], Json]:
    """`TimeAdd`, `TimeSub`: a time of day plus a constant interval, which
    wraps around midnight (`duckdb-time-plus-interval`)."""

    def rule(x: Exprs, op: Any) -> Json:
        c = _const_interval(op.right)
        if c is None:
            raise ProducerUnsupported(
                "a time of day plus an interval needs a constant interval",
                CONSTANT_FIX,
                construct="INTERVAL",
            )
        if c[0]:
            raise ProducerUnsupported(
                "a time of day plus months or years is not supported", construct="INTERVAL"
            )
        return call(name, [x(op.left), interval_json(0, c[1])])

    return rule


def _time_truncate(x: Exprs, op: Any) -> Json:
    unit = op.unit.name.lower()
    if unit not in ("hour", "minute", "second", "millisecond", "microsecond"):
        raise ProducerUnsupported(
            f"truncating a time of day to a {unit} is not supported",
            construct="function truncate",
        )
    return call("date_trunc", [literal(unit, dt.string), x(op.arg)])


def _between_time(x: Exprs, op: Any) -> Json:
    t = cast_json(x(op.arg), dt.time)
    lo, hi = x(op.lower_bound, dt.time), x(op.upper_bound, dt.time)
    return between(t, lo, hi)


def wall_clock(x: Exprs) -> Callable[..., Json]:
    """`x`, reading an instant at UTC as its UTC wall clock (D69, #1725): the
    cast to a naive timestamp, written once per argument, so a rule that
    reads its argument several times sees one kind."""

    def on(e: Any, *rest: Any) -> Json:
        j = x(e, *rest)
        t = e.dtype
        return cast_json(j, dt.timestamp) if t.is_timestamp() and t.timezone else j

    return on


def _wall_clock(rule: Callable[[Any, Any], Json]) -> Callable[[Exprs, Any], Json]:
    return lambda x, op: rule(wall_clock(x), op)


#: The operations whose result is not an instant (D69): a date, a time, a part,
#: a string, or a naive timestamp. Arithmetic and differences of instants stay
#: refused.
_ON_WALL_CLOCK = (
    ops.ExtractYear, ops.ExtractQuarter, ops.ExtractMonth, ops.ExtractDay, ops.ExtractDayOfYear,
    ops.ExtractHour, ops.ExtractMinute, ops.ExtractSecond, ops.ExtractWeekOfYear,
    ops.ExtractMillisecond, ops.ExtractMicrosecond, ops.ExtractIsoYear,
    ops.ExtractEpochSeconds, ops.DayOfWeekIndex, ops.DayOfWeekName, ops.Date, ops.Time,
    ops.TimestampTruncate, ops.TimestampBucket, ops.Strftime, ops.BetweenTime,
)  # fmt: skip

_TEMPORAL: dict[Any, Callable[[Exprs, Any], Json]] = {
    ops.ExtractYear: _date_part("year"),
    ops.ExtractQuarter: _date_part("quarter"),
    ops.ExtractMonth: _date_part("month"),
    ops.ExtractDay: _date_part("day"),
    ops.ExtractDayOfYear: _date_part("doy"),
    ops.ExtractHour: _date_part("hour"),
    ops.ExtractMinute: _date_part("minute"),
    ops.ExtractSecond: _date_part("second"),
    ops.Date: _date,
    ops.TimestampTruncate: _truncate,
    ops.TimestampAdd: _temporal_add("add"),
    ops.TimestampSub: _temporal_add("subtract"),
    ops.TimestampDiff: lambda x, op: call("subtract", [x(op.left), x(op.right)]),
    ops.DateAdd: _temporal_add("add"),
    ops.DateSub: _temporal_add("subtract"),
    ops.DateDiff: _date_diff,
    ops.DateDelta: _date_delta,
    ops.DateTruncate: _date_truncate,
    ops.DayOfWeekIndex: _day_of_week_index,
    ops.DayOfWeekName: _day_of_week_name,
    ops.ExtractIsoYear: _iso_year,
    ops.ExtractEpochSeconds: _epoch_seconds,
    ops.ExtractMillisecond: _sub_second(1000),
    ops.ExtractMicrosecond: _sub_second(1),
    ops.IntervalFromInteger: _interval_value,
    ops.IntervalAdd: _interval_value,
    ops.IntervalSubtract: _interval_value,
    ops.IntervalMultiply: _interval_value,
    ops.DateFromYMD: _from_parts(dt_.date, dt.date, "DateFromYMD"),
    ops.TimestampFromYMDHMS: _from_parts(dt_.datetime, dt.timestamp, "TimestampFromYMDHMS"),
    ops.TimeFromHMS: _from_parts(dt_.time, dt.time, "TimeFromHMS"),
    ops.TimestampFromUNIX: _from_unix,
    ops.Strftime: _strftime,
    ops.Time: lambda x, op: cast_json(x(op.arg), dt.time),
    ops.BetweenTime: _between_time,
    ops.TimeAdd: _time_add("add"),
    ops.TimeSub: _time_add("subtract"),
    ops.TimeTruncate: _time_truncate,
    ops.TimestampBucket: _bucket,
    ops.TimestampDelta: _timestamp_delta,
    ops.ExtractWeekOfYear: _date_part("week"),
}

register({k: _wall_clock(v) if k in _ON_WALL_CLOCK else v for k, v in _TEMPORAL.items()})


register_refusals(
    {
        "TimestampNow": "the time differs between runs; pass the time in as a column or constant",
        "DateNow": "the date differs between runs; pass the date in as a column or constant",
    }
)
