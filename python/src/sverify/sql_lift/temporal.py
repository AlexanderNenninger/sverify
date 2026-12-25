"""The lift's rules of dates, timestamps, intervals and date parts."""

from __future__ import annotations

import calendar
import datetime as dt_
import re
from collections.abc import Callable
from typing import Any

import ibis.expr.datatypes as dt
import sqlglot.expressions as sge
from ibis.common.temporal import IntervalUnit

from sverify.plan_json import (
    INSTANT_NOTE,
    Json,
    SqlUnsupported,
    Unsupported,
    call,
    cast_json,
    days_json,
    if_then,
    interval_json,
    literal,
    make_date_json,
)
from sverify.sql_lift._base import _Lift
from sverify.sql_lift.strings import _ANONYMOUS_STRINGS
from sverify.sql_lift.surface import (
    _INTERVAL_UNITS,
    _KNOWN,
    CONSTANT_FIX,
    _shown,
    _sql,
    _zone_exit,
    interval_terms,
)
from sverify.sql_lift.toolkit import ANONYMOUS, Column, E, Sub, _overflow, fn, register


def _temporal_literals(es: list[E], issue: int | None) -> list[E]:
    """String constants next to a date, timestamp or time of day read as one,
    as DuckDB casts them. A string the lift cannot read waits on `issue`, the
    surface's."""
    temporal = [e.type for e in es if e.type.is_date() or e.type.is_timestamp() or e.type.is_time()]
    if not temporal:
        return es
    es = [_temporal(e, temporal[0], issue) if e.type.is_string() and e.constant else e for e in es]
    # Next to a DATE column, a timestamp constant at midnight compares as its
    # date (exactly); at another time, the column is cast to a timestamp. One
    # with a time zone is no date: DuckDB takes the column's midnight in the
    # session's zone, which `_Lift.common` refuses (#4351).
    if any(e.type.is_date() and not e.constant for e in es):
        es = [
            _as_date(e)
            if e.type.is_timestamp() and e.constant and (e.type.timezone is None or e.value is None)
            else e
            for e in es
        ]
    return es


def _as_date(e: E) -> E:
    v = e.value
    if v is None:
        return E(literal(None, dt.date), dt.date, None)
    if v.time() != dt_.time():
        return e
    return E(literal(v.date(), dt.date), dt.date, v.date())


#: A time of day as DuckDB reads one: `H:MM`, `H:MM:SS` or `H:MM:SS.ffffff`.
_TIME = re.compile(r"\s*(\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?\s*")


def _time(e: E, issue: int | None) -> E:
    """A string constant as a TIME literal, in microseconds since midnight
    (#386). What DuckDB raises on, and what it reads that the model has no
    value for (`24:00:00`, an offset, digits past microseconds), is refused."""
    m = _TIME.fullmatch(e.value) if isinstance(e.value, str) else None
    if m is None:
        raise Unsupported(
            f"cannot read {e.value!r} as a TIME; write it as HH:MM:SS[.ffffff]",
            issue=issue,
            construct="CAST",
        )
    h, mi, sec = int(m[1]), int(m[2]), int(m[3] or 0)
    if h > 23 or mi > 59 or sec > 59:
        raise Unsupported(
            f"cannot read {e.value!r} as a TIME: out of range (00:00:00 to 23:59:59.999999)",
            issue=issue,
            construct="CAST",
        )
    v = dt_.time(h, mi, sec, int((m[4] or "0").ljust(6, "0")))
    return E(literal(v, dt.time), dt.time, v)


#: The dates and timestamps both DuckDB and `fromisoformat` read, alike:
#: `YYYY-MM-DD`, then a time after a space or `T`, then an offset. Of the
#: rest, `fromisoformat` reads some that DuckDB rejects (`2024-01-01x10:00`,
#: `20240101`, an hour alone, a week date) (#4599).
_DATE = r"\d{4}-\d{2}-\d{2}"
#: An offset only after a time: DuckDB raises on `2024-01-01+05`, which
#: `fromisoformat` reads as 05:00.
_TIMESTAMP = _DATE + r"(?:[ T]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}(?::?\d{2}){0,2})?)?"


_SPACES = " \t\n\r\v\f"


def read_temporal(text: Any, t: Any, issue: int | None) -> Any:
    """The string constant `text` as the date or timestamp of type `t` it is
    in DuckDB, refused where DuckDB raises or the model has no reading."""
    # DuckDB reads a date with spaces around it, and a timestamp with spaces
    # before it, or after it if it has a time of day (DD-16).
    if isinstance(text, str):
        # The spaces are ASCII's, as the digits are: neither engine trims another.
        if t.is_date() or re.search(r"\d[ T]\d", text.strip(_SPACES)):
            text = text.strip(_SPACES)
        elif text != text.rstrip(_SPACES):
            raise Unsupported(
                f"cannot read {text!r} as a {t}: it ends in a space",
                issue=issue,
                construct="CAST",
            )
        text = text.lstrip(_SPACES)
    shape = _DATE if t.is_date() else _TIMESTAMP
    try:
        if not isinstance(text, str) or not re.fullmatch(shape, text, re.ASCII):
            raise ValueError(text)
        if t.is_date():
            return dt_.date.fromisoformat(text)
        v = dt_.datetime.fromisoformat(text)
    except ValueError as err:
        raise Unsupported(f"cannot read {text!r} as a {t}", issue=issue, construct="CAST") from err
    if t.is_timestamp() and t.timezone is None and v.tzinfo is not None:
        raise SqlUnsupported(
            f"{text!r} has a time zone, which a timestamp without one does not: "
            + _zone_exit("write TIMESTAMPTZ or the timestamp's AT TIME ZONE 'UTC'"),
            issue=1725,
            construct="TIMESTAMP",
        )
    return v


def _temporal(e: E, t: Any, issue: int | None) -> E:
    if t.is_time():
        return _time(e, issue)
    v = read_temporal(e.value, t, issue)
    text = e.value.strip()
    if t.is_date():
        return E(literal(v, dt.date), dt.date, v)
    if t.is_timestamp() and t.timezone is not None:
        # A TIMESTAMPTZ literal (D53): an instant only where its text says which, by an offset.
        if v.tzinfo is None:
            raise SqlUnsupported(
                f"{text!r} as a TIMESTAMPTZ reads the session time zone; "
                + _zone_exit(
                    "write an offset ('2024-01-01 12:00:00+00') or the timestamp's "
                    "AT TIME ZONE 'UTC'"
                ),
                issue=1725,
                construct="TIMESTAMPTZ",
            )
        it = dt.Timestamp(timezone="UTC", scale=6)
        return E(literal(v, it), it, v.astimezone(dt_.UTC))
    ts = dt.timestamp(scale=6)
    return E(literal(v, ts), ts, v)


#: The units `date_trunc` truncates a timestamp to (`core/Sverify/Core/Time.lean`).
_TRUNC_UNITS = ("second", "minute", "hour", "day", "week", "month", "quarter", "year")


def _date_trunc(
    lf: _Lift, node: sge.TimestampTrunc | sge.DateTrunc, sub: Sub, scope: list[Column]
) -> E:
    # DuckDB returns a timestamp, of a date too (the timestamp at its
    # midnight); weeks start on Monday. SQLGlot reads `date_trunc` of a
    # written DATE as `DateTrunc`, the same function (#4351, L56).
    unit = node.args.get("unit")
    name = unit.name.lower() if isinstance(unit, sge.Var | sge.Literal) else None
    if name not in _TRUNC_UNITS:
        raise SqlUnsupported(
            f"date_trunc to {_shown(unit) if unit is not None else '?'} is not supported; "
            f"the unit must be one of {', '.join(_TRUNC_UNITS)}",
            construct="function date_trunc",
        )
    a = sub(node.this)
    ts = dt.timestamp(scale=6)
    if a.type.is_date():
        # A DATE truncates to a date: to a day or less it is itself.
        if name in ("second", "minute", "hour", "day"):
            return E(a.json, dt.date, a.value, midnight=True)
        out = fn("date_trunc", [literal(name, dt.string), a.json], dt.date)
        return E(out, dt.date, midnight=True)
    if not (a.type.is_timestamp() or a.type.is_null()):
        raise SqlUnsupported(
            f"date_trunc of a {a.type} is not supported", construct="function date_trunc"
        )
    if a.type.is_timestamp() and a.type.timezone is not None:
        raise SqlUnsupported(
            "timestamps with a time zone are not supported", construct="TIMESTAMP WITH TIME ZONE"
        )
    return E(fn("date_trunc", [literal(name, dt.string), lf.to(a, ts).json], ts), ts)


def _at_time_zone(lf: _Lift, node: sge.AtTimeZone, sub: Sub, scope: list[Column]) -> E:
    """`x AT TIME ZONE 'UTC'` (D53): a timestamp as the instant at that wall clock in UTC,
    an instant as its UTC wall clock; the same microseconds. No other zone is read."""
    zone = node.args.get("zone")
    text = zone.name if isinstance(zone, sge.Literal) and zone.is_string else None
    if text is None or text.upper() not in {"UTC", "ETC/UTC", "Z"}:
        raise SqlUnsupported(
            f"AT TIME ZONE {_sql(zone) if zone is not None else '?'}: only 'UTC' is "
            f"read, in the same way as a timestamp with a time zone {INSTANT_NOTE}",
            issue=1725,
            construct="AT TIME ZONE",
        )
    a = sub(node.this)
    naive, instant = dt.timestamp(scale=6), dt.Timestamp(timezone="UTC", scale=6)
    if a.type.is_timestamp() and a.type.timezone is None:
        out, value = instant, a.value
        if a.constant and value is not None:
            value = value.replace(tzinfo=dt_.UTC)
            return E(literal(value, instant), instant, value)
    elif a.type.is_timestamp():
        out, value = naive, a.value
        if a.constant and value is not None:
            value = value.astimezone(dt_.UTC).replace(tzinfo=None)
            return E(literal(value, naive), naive, value)
    else:
        raise SqlUnsupported(
            f"AT TIME ZONE 'UTC' of a {a.type} is not supported {INSTANT_NOTE}",
            issue=1725,
            construct="AT TIME ZONE",
        )
    return E(cast_json(a.json, out), out, None if a.value is None else a.value)


def _interval(lf: _Lift, node: sge.Interval, sub: Sub, scope: list[Column]) -> E:
    """A constant interval: `INTERVAL '10' MILLISECONDS`, `INTERVAL 1 DAY`,
    `INTERVAL '1 month 2 days'`."""
    unit, value = node.args.get("unit"), node.this
    if isinstance(unit, sge.Var) and not isinstance(value, sge.Literal):
        # `INTERVAL (n) DAY`, dbt's `dateadd` on DuckDB: n of the unit.
        one = _interval(lf, sge.Interval(this=sge.Literal.string("1"), unit=unit), sub, scope)
        return _count_times(lf, sub(value.unnest()), one)
    parts = (0, 0)
    for n, u in interval_terms(node):
        months, micros = _INTERVAL_UNITS[u]
        parts = (parts[0] + n * months, parts[1] + n * micros)
    return E(interval_json(*parts), dt.Interval(unit=IntervalUnit.MICROSECOND), parts)


_DAY = 86_400_000_000


def _count_times(lf: _Lift, n: E, iv: E) -> E:
    """`n * INTERVAL 1 DAY`: an integer count of a constant interval of days
    and smaller units, which the plan holds as microseconds, as a difference
    of timestamps (`_timestamp_diff`). Months take a constant count. DuckDB
    raises beyond its timestamps' range, where the model's range has already
    raised (years 1 to 9999)."""
    if n.type.is_interval():
        n, iv = iv, n
    if not (iv.type.is_interval() and iv.constant) or not n.type.is_integer():
        raise SqlUnsupported(
            f"multiply of {n.type} and {iv.type} is not supported yet; an interval is "
            "multiplied by an integer",
            construct="INTERVAL",
        )
    months, micros = iv.value
    if n.constant:
        if n.value is None:
            raise SqlUnsupported("an interval times NULL is not supported", construct="INTERVAL")
        parts = (n.value * months, n.value * micros)
        return E(interval_json(*parts), iv.type, parts)
    if months:
        raise SqlUnsupported(
            "a count of months or years that is not a constant is not supported yet",
            construct="INTERVAL",
        )
    count = n.json if n.type.is_int64() else cast_json(n.json, dt.int64)
    return E(
        fn("multiply", [count, literal(micros, dt.int64)], dt.int64, _overflow(lf, dt.int64)),
        iv.type,
        whole_days=micros % _DAY == 0,
    )


def _add_months(d: dt_.date, months: int) -> dt_.date:
    """`d` plus `months`, clamped to the month's last day, as DuckDB adds
    (`DATE '2024-01-31' + INTERVAL 1 MONTH` is February 29)."""
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return dt_.date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


def _microseconds(*xs: E) -> None:
    """Refuse a timestamp at another precision than microseconds: DuckDB's
    difference of `TIMESTAMP_NS` truncates to microseconds, and the model holds
    the result as microseconds (#323)."""
    for x in xs:
        if x.type.is_timestamp() and x.type.scale not in (None, 6):
            raise SqlUnsupported(
                f"an interval from a {x.type} column: only microsecond timestamps are "
                "supported yet",
                issue=323,
                construct="INTERVAL",
            )


def _timestamp_diff(a: E, b: E) -> E:
    """`TIMESTAMP - TIMESTAMP`, an interval (#342): the plan holds it as
    microseconds, as the Ibis producer's timestamp delta does. DuckDB's is days
    and microseconds, which compare and add to a timestamp as that many
    microseconds; the value is not an output column (#338)."""
    _microseconds(a, b)
    # No output type, as the Ibis producer writes it: Substrait's interval types
    # are not the model's microseconds.
    return E(call("subtract", [a.json, b.json]), dt.Interval(unit=IntervalUnit.MICROSECOND))


def _temporal_plus(name: str, a: E, b: E) -> E:
    """A timestamp or date plus or minus an interval: a constant, or on a
    timestamp one computed from columns, `ts - lag(ts)` (#342). DuckDB's
    `DATE ± INTERVAL` is a TIMESTAMP; of whole days or months it is the date
    at midnight, which the plan holds as a date (`E.midnight`)."""
    if name == "add" and a.type.is_interval():
        a, b = b, a
    if name == "multiply" or not b.type.is_interval():
        raise SqlUnsupported(
            f"{name} of {a.type} and {b.type} is not supported yet", construct="INTERVAL"
        )
    if not b.constant:
        # An interval from columns is microseconds (`_timestamp_diff`): on a
        # timestamp it adds as DuckDB's days and microseconds do.
        if a.type.is_date() and not a.constant and b.whole_days:
            # `DATE + n * INTERVAL 1 DAY`: the date at midnight, as a constant's (#807).
            return E(fn(name, [a.json, b.json], dt.date), dt.date, midnight=True)
        if a.type.is_date() and not a.constant:
            ts = dt.timestamp(scale=6)
            return E(fn(name, [cast_json(a.json, ts), b.json], ts), ts)
        if not a.type.is_timestamp() or a.type.timezone is not None:
            raise SqlUnsupported(
                f"{name} of {a.type} and an interval that is not a constant is not supported yet",
                issue=342,
                construct="INTERVAL",
            )
        _microseconds(a)
        ts = dt.timestamp(scale=6)
        return E(fn(name, [a.json, b.json], ts), ts)
    months, micros = b.value
    if a.type.is_time() and not -(2**63) <= micros < 2**63:
        raise SqlUnsupported(
            "an interval beyond 64-bit microseconds: DuckDB raises", issue=342, construct="INTERVAL"
        )
    if a.type.is_time() and name == "subtract" and micros == -(2**63):
        # DuckDB negates the interval, which overflows (`duckdb-time-plus-interval`).
        raise SqlUnsupported(
            "TIME minus an interval of -2^63 microseconds: DuckDB raises",
            issue=342,
            construct="INTERVAL",
        )
    if name == "subtract":
        months, micros = -months, -micros
    ts = dt.timestamp(scale=6)
    if a.type.is_date():
        if a.constant:
            if a.value is None:
                return E(literal(None, ts), ts, None)
            try:
                d = _add_months(a.value, months)
                if micros % _DAY == 0:
                    d += dt_.timedelta(days=micros // _DAY)
                    return E(literal(d, dt.date), dt.date, d, midnight=True)
                v = dt_.datetime.combine(d, dt_.time()) + dt_.timedelta(microseconds=micros)
            except (ValueError, OverflowError) as e:  # #4351, L68
                raise SqlUnsupported(
                    "a date outside the years 1 to 9999 is not supported",
                    construct="INTERVAL",
                ) from e
            return E(literal(v, ts), ts, v)
        if micros % _DAY != 0:
            # A TIMESTAMP: the date's midnight plus the interval (#807).
            return E(fn(name, [cast_json(a.json, ts), b.json], ts), ts)
        return E(fn(name, [a.json, b.json], dt.date), dt.date, midnight=True)
    if a.type.is_time():
        # TIME ± INTERVAL wraps around midnight, and DuckDB drops the
        # interval's months (`duckdb-time-plus-interval`).
        return E(fn("add", [a.json, interval_json(0, micros)], dt.time), dt.time)
    if not a.type.is_timestamp() or a.type.timezone is not None:
        raise SqlUnsupported(
            f"{name} of {a.type} and an interval is not supported yet",
            issue=342,
            construct="INTERVAL",
        )
    return E(fn(name, [a.json, b.json], ts), ts)


#: Date parts, by the names DuckDB's SQL gives them, as `Time.DatePart`'s.
_DATE_PARTS = {
    "year": "year",
    "quarter": "quarter",
    "month": "month",
    "week": "week",
    "weekofyear": "week",
    "day": "day",
    "dayofmonth": "day",
    "dow": "dow",
    "dayofweek": "dow",
    "weekday": "dow",
    "doy": "doy",
    "dayofyear": "doy",
    "hour": "hour",
    "minute": "minute",
    "second": "second",
    "millisecond": "millisecond",
    "milliseconds": "millisecond",
    "microsecond": "microsecond",
    "microseconds": "microsecond",
}
_TIME_PARTS = ("hour", "minute", "second", "millisecond", "microsecond")


def _date_part(lf: _Lift, part: str, a: E) -> E:
    """`date_part(part, a)`, a BIGINT: DuckDB's parts, which Lean's are
    (ISO weeks, Sunday as day 0 of the week)."""
    if part.lower() in _DERIVED_PARTS:
        return _DERIVED_PARTS[part.lower()](lf, a)
    p = _DATE_PARTS.get(part.lower())
    if p is None:
        raise SqlUnsupported(
            f"the date part {part} is not supported yet", construct="function date_part"
        )
    if a.type.is_date() and p in _TIME_PARTS:
        raise SqlUnsupported(f"the {p} of a DATE is not supported", construct="function date_part")
    if not (a.type.is_date() or a.type.is_timestamp() or a.type.is_null()):
        raise SqlUnsupported(
            f"date parts of a {a.type} are not supported", construct="function date_part"
        )
    if a.type.is_timestamp() and a.type.timezone is not None:
        raise SqlUnsupported(
            "timestamps with a time zone are not supported", construct="TIMESTAMP WITH TIME ZONE"
        )
    return E(fn("date_part", [literal(p, dt.string), a.json], dt.int64), dt.int64)


def _extract(lf: _Lift, node: sge.Extract, sub: Sub, scope: list[Column]) -> E:
    return _date_part(lf, node.this.name, sub(node.expression))


def _part_fn(part: str) -> Callable[..., E]:
    """`year(d)`, `month(d)`, …"""
    return lambda lf, node, sub, scope: _date_part(lf, part, sub(node.this))


def _anonymous(lf: _Lift, node: sge.Anonymous, sub: Sub, scope: list[Column]) -> E:
    """The functions SQLGlot does not know but DuckDB has (`_KNOWN`)."""
    name = node.name.lower()
    if (rule := ANONYMOUS.get(name)) is not None:
        return rule(lf, node, sub, scope)
    args = node.expressions
    if name in _ANONYMOUS_STRINGS and len(args) == 2:
        return _ANONYMOUS_STRINGS[name](lf, [sub(a) for a in args])
    if name in ("date_part", "datepart") and len(args) == 2:
        part = args[0]
        if not (isinstance(part, sge.Literal) and part.is_string):
            raise SqlUnsupported(
                f"{name} needs a constant part",
                CONSTANT_FIX,
                construct=f"function {name.lower()}",
            )
        return _date_part(lf, part.this, sub(args[1]))
    if name in ("isoyear", "epoch_us") and len(args) == 1:
        a = _when(sub(args[0]))
        if name == "epoch_us":
            return E(_micros(lf, a), dt.int64)
        return _isoyear(lf, a)
    if name == "weekday" and len(args) == 1:
        # DuckDB's `weekday(d)` is `dayofweek(d)`, Sunday 0 (#328).
        return _date_part(lf, "dow", sub(args[0]))
    raise SqlUnsupported(
        f"unknown function {node.name}(): DuckDB SQL here has no such function",
        hint="check the name against DuckDB's functions, or write the step in Ibis",
        construct=f"function {node.name.lower()}",
    )


_KNOWN.update({"weekday", "isoyear", "epoch_us"})


_TS = dt.timestamp(scale=6)


def _i64(k: int) -> Json:
    return literal(k, dt.int64)


def _when(e: E) -> E:
    """A date or timestamp argument; a time zone is refused."""
    if not (e.type.is_date() or e.type.is_timestamp() or e.type.is_null()):
        raise SqlUnsupported(f"a {e.type} is not a date or a timestamp", construct="DATE")
    if e.type.is_timestamp() and e.type.timezone is not None:
        raise SqlUnsupported(
            "timestamps with a time zone are not supported", construct="TIMESTAMP WITH TIME ZONE"
        )
    return e


def _day(lf: _Lift, e: E) -> Json:
    """The DATE of a date or timestamp (`CAST(ts AS DATE)` rounds down)."""
    if e.type.is_date():
        return e.json
    if e.constant:
        return literal(None if e.value is None else e.value.date(), dt.date)
    return lf.to(e, dt.date).json


def _micros(lf: _Lift, e: E) -> Json:
    """`epoch_us`: a timestamp's microseconds since 1970-01-01, or a DATE's
    midnight's (`UnFn.epochUs`, `UnFn.dateTime`; #809). A constant's are
    counted here."""
    if e.constant:
        v = e.value
        if v is not None and type(v) is dt_.date:
            v = dt_.datetime.combine(v, dt_.time())
        us = None if v is None else (v - dt_.datetime(1970, 1, 1)) // dt_.timedelta(microseconds=1)
        return literal(us, dt.int64)
    return cast_json(lf.to(e, _TS).json, dt.int64)


def _part(p: str, x: Json) -> Json:
    return call("date_part", [literal(p, dt.string), x])


def _monday_index(lf: _Lift, e: E) -> Json:
    """The day of the week, Monday 0."""
    dow = _part("dow", _day(lf, e))
    return call("modulus", [call("add", [dow, _i64(6)]), _i64(7)])


def _isodow(lf: _Lift, e: E) -> E:
    # Monday 1 to Sunday 7.
    return E(call("add", [_monday_index(lf, _when(e)), _i64(1)]), dt.int64)


def _isoyear(lf: _Lift, e: E) -> E:
    # The year of the week's Thursday.
    d = _day(lf, _when(e))
    to_thursday = call("subtract", [_i64(3), _monday_index(lf, e)])
    return E(_part("year", days_json(d, to_thursday)), dt.int64)


def _epoch(lf: _Lift, e: E) -> E:
    """`epoch(ts)` and `date_part('epoch', ts)`: the seconds since
    1970-01-01, a DOUBLE: the microseconds as a double, divided by 10⁶."""
    us = cast_json(_micros(lf, _when(e)), dt.float64)
    return E(fn("divide", [us, literal(1e6, dt.float64)], dt.float64), dt.float64)


_DERIVED_PARTS: dict[str, Callable[[_Lift, E], E]] = {
    "epoch": _epoch,
    "isodow": _isodow,
    "isoyear": _isoyear,
}

_DAY_NAMES = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
_MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August",
                "September", "October", "November", "December")  # fmt: skip


def _named(part: str, names: tuple[str, ...], first: int) -> Callable[..., E]:
    """`dayname(d)`, `monthname(d)`: English names, as DuckDB's."""

    def rule(lf: _Lift, node: sge.Expression, sub: Sub, scope: list[Column]) -> E:
        k = _part(part, _day(lf, _when(sub(node.this))))
        ifs = [(call("equal", [k, _i64(i + first)]), literal(n, dt.string))
               for i, n in enumerate(names)]  # fmt: skip
        return E(if_then(ifs, literal(None, dt.string)), dt.string)

    return rule


def _last_day(lf: _Lift, node: sge.LastDay, sub: Sub, scope: list[Column]) -> E:
    # The month's first day, a month on, a day back: a DATE.
    if node.args.get("unit") is not None:
        raise SqlUnsupported(f"{_shown(node)} is not supported", construct="function last_day")
    d = _day(lf, _when(sub(node.this)))
    first = fn("date_trunc", [literal("month", dt.string), d], dt.date)
    next_month = fn("add", [first, interval_json(1, 0)], dt.date)
    return E(fn("subtract", [next_month, interval_json(0, _DAY)], dt.date), dt.date)


def _make_date(lf: _Lift, node: sge.DateFromParts, sub: Sub, scope: list[Column]) -> E:
    # DuckDB raises for a month or day outside the calendar.
    es = [sub(node.args[k]) for k in ("year", "month", "day")]
    for e in es:
        if not (e.type.is_integer() or e.type.is_null()):
            raise SqlUnsupported(
                f"make_date of a {e.type} is not supported", construct="function make_date"
            )
    if all(e.constant for e in es):
        if any(e.value is None for e in es):
            return E(literal(None, dt.date), dt.date, None)
        try:
            v = dt_.date(*(e.value for e in es))
        except ValueError as err:
            raise SqlUnsupported(
                f"make_date{tuple(e.value for e in es)}: DuckDB raises",
                construct="function make_date",
            ) from err
        return E(literal(v, dt.date), dt.date, v)
    y, m, d = (lf.to(e, dt.int64).json for e in es)
    return E(make_date_json(y, m, d), dt.date)


#: `date_diff`'s units of a fixed length, in microseconds.
_FIXED_UNITS = {"hour": 3_600_000_000, "minute": 60_000_000, "second": 1_000_000,
                "millisecond": 1_000}  # fmt: skip
#: DuckDB's other names of the units.
_UNIT_NAMES = {
    "us": "microsecond", "usec": "microsecond", "microseconds": "microsecond",
    "ms": "millisecond", "msec": "millisecond", "milliseconds": "millisecond",
    "s": "second", "sec": "second", "secs": "second", "seconds": "second",
    "m": "minute", "min": "minute", "mins": "minute", "minutes": "minute",
    "h": "hour", "hr": "hour", "hrs": "hour", "hours": "hour",
    "d": "day", "days": "day", "dayofmonth": "day",
    "w": "week", "weeks": "week", "mon": "month", "mons": "month", "months": "month",
    "q": "quarter", "quarters": "quarter", "y": "year", "yr": "year", "yrs": "year",
    "years": "year",
}  # fmt: skip


def _floor_div(x: Json, k: int) -> Json:
    """`⌊x / k⌋` for `k > 0`: the remainder taken toward -∞ first."""
    floor_mod = call("modulus", [call("add", [call("modulus", [x, _i64(k)]), _i64(k)]), _i64(k)])
    return call("divide", [call("subtract", [x, floor_mod]), _i64(k)])


def _date_diff(lf: _Lift, node: sge.DateDiff, sub: Sub, scope: list[Column]) -> E:
    """`date_diff(unit, a, b)`, a BIGINT: the boundaries of `unit` from `a`
    to `b`, as DuckDB counts them (#809), flooring before 1970 too; a week
    is 7 of the days, toward zero. A DATE is its midnight."""
    unit = node.args.get("unit")
    if unit is not None and not isinstance(unit, sge.Var | sge.Literal):
        # `'m' || s` names its first part, 'm' (#4598), as `_date_trunc` refuses.
        raise SqlUnsupported(
            f"date_diff in the unit {_shown(unit)} is not supported",
            hint="write the unit as a string constant, such as 'day'",
            construct="function datediff",
        )
    name = unit.name.lower() if unit is not None else "day"
    name = _UNIT_NAMES.get(name, name)
    later, earlier = _when(sub(node.this)), _when(sub(node.expression))
    pair = (later, earlier)
    dates = all(e.type.is_date() or e.type.is_null() for e in pair)

    def days(a: Json, b: Json) -> Json:
        return fn("date_diff", [a, b], dt.int64)

    if name == "day":
        return E(days(*(_day(lf, e) for e in pair)), dt.int64)
    if name == "week":
        # Whole weeks of the days, toward zero.
        return E(call("divide", [days(*(_day(lf, e) for e in pair)), _i64(7)]), dt.int64)
    if name in ("month", "quarter", "year"):

        def index(e: E) -> Json:
            d = _day(lf, e)
            y = _part("year", d)
            if name == "year":
                return y
            k, p = (12, "month") if name == "month" else (4, "quarter")
            return call("add", [call("multiply", [y, _i64(k)]), _part(p, d)])

        return E(call("subtract", [index(later), index(earlier)]), dt.int64)
    if name in _FIXED_UNITS:
        k = _FIXED_UNITS[name]
        if dates:
            n = days(*(_day(lf, e) for e in pair))
            return E(call("multiply", [n, _i64(_DAY // k)]), dt.int64)
        a, b = (_floor_div(_micros(lf, e), k) for e in pair)
        return E(call("subtract", [a, b]), dt.int64)
    if name == "microsecond":
        return E(call("subtract", [_micros(lf, later), _micros(lf, earlier)]), dt.int64)
    raise SqlUnsupported(f"datediff in {name} is not supported yet", construct="function datediff")


def _strftime(lf: _Lift, node: sge.TimeToStr, sub: Sub, scope: list[Column]) -> E:
    """`strftime(ts, fmt)` for a constant format (#1991): the directives of
    `Time.parseFormat`; the checker refuses any other. A date is its midnight."""
    fmt = node.args.get("format")
    if not (isinstance(fmt, sge.Literal) and fmt.is_string):
        raise SqlUnsupported(
            "strftime needs a constant format",
            CONSTANT_FIX,
            construct="function strftime",
        )
    # `%F` and `%T` are the model's (chrono's), but DuckDB rejects them.
    if bad := [d for d in re.findall(r"%(.?)", fmt.this) if d not in "YmdHMSj%" or not d]:
        raise SqlUnsupported(
            f"strftime format '{fmt.this}': %{bad[0]} is not supported; "
            "only %Y %m %d %H %M %S %j and %% are",
            construct="function strftime",
        )
    a = lf.to(_when(sub(node.this)), _TS)
    return E(fn("strftime", [a.json, literal(fmt.this, dt.string)], dt.string), dt.string)


#: DuckDB's default origin of `time_bucket` (Monday 2000-01-03) in microseconds.
_BUCKET_ORIGIN = 946_857_600_000_000


def _time_bucket(lf: _Lift, node: sge.DateBin, sub: Sub, scope: list[Column]) -> E:
    """`time_bucket(width, ts[, origin])` for a constant width (#347). A width of days or less is
    `date_bin` from DuckDB's default origin (2000-01-03), a constant timestamp or date origin, or
    the default plus a constant interval. A width of months floors the month count from the
    origin's month (default 2000-01) to a multiple of the width. A DATE gives a DATE unless the
    origin is a timestamp, and takes a width of whole days or months."""
    width = sub(node.this)
    if (
        not (width.constant and isinstance(width.value, tuple))
        or (width.value[0] and width.value[1])
        or width.value[0] + width.value[1] <= 0
    ):
        raise SqlUnsupported(
            f"{_shown(node)}: time_bucket needs a constant width of months, or of days or less",
            hint="use a width such as INTERVAL 7 DAY or INTERVAL 3 MONTH, or write it in Ibis",
            construct="function time_bucket",
        )
    months, width_us = width.value
    ts = _when(sub(node.expression))
    is_date = ts.type.is_date()
    if is_date and width_us % _DAY:
        raise SqlUnsupported(
            f"{_shown(node)}: time_bucket of a DATE needs a width of whole days or months",
            hint="cast the date to TIMESTAMP, or use a width in days or months",
            construct="function time_bucket",
        )
    o = None
    if (o_node := node.args.get("unit")) is not None:
        o = sub(o_node)
        # An offset of months shifts by a calendar, not a width's multiple:
        # DuckDB buckets `ts - offset` and adds it back (#4351, L28).
        fixed_offset = o.constant and o.type.is_interval() and not months and not o.value[0]
        if not (o.constant and (_origin_micros(o) is not None or fixed_offset)):
            raise SqlUnsupported(
                f"{_shown(node)}: time_bucket needs a constant origin",
                hint="give a constant timestamp or date as the origin, or an offset of days "
                "or less, or leave it out",
                construct="function time_bucket",
            )
    if months:
        return _month_bucket(lf, months, ts, o)
    origin = _BUCKET_ORIGIN
    stamp = False
    if o is not None:
        if o.type.is_interval():
            origin += o.value[1]
        else:
            origin, stamp = _origin_micros(o), o.type.is_timestamp()
    origin_json = {"literal": {"precisionTimestamp": {"precision": 6, "value": str(origin)}}}
    a = lf.to(ts, _TS)
    out = fn("date_bin", [interval_json(0, width_us), a.json, origin_json], _TS)
    if is_date and not stamp:
        return E(lf.to(E(out, _TS), dt.date).json, dt.date)
    return E(out, _TS)


def _month_bucket(lf: _Lift, months: int, ts: E, origin: E | None) -> E:
    """The first of the month, `months` wide, counted from the origin's month: with the month
    count `t` since year 0 and the origin's `c`, `c + ⌊(t - c) / months⌋ · months`. A year
    outside 1 to 9999 raises, where DuckDB goes below year 1. Each step is a column of its
    own where the SELECT list binds one (`_Lift.share`): `make_date_json` names the year and
    month many times."""
    c = 2000 * 12
    if origin is not None:
        c = _origin_date(origin).year * 12 + _origin_date(origin).month - 1
    d = _day(lf, ts)
    t = call("add", [call("multiply", [_part("year", d), _i64(12)]), _part("month", d)])
    t = lf.share(call("subtract", [t, _i64(1 + c)]))
    b = lf.share(call("add", [call("multiply", [_floor_div(t, months), _i64(months)]), _i64(c)]))
    year = lf.share(_floor_div(b, 12))
    month = lf.share(
        call("add", [call("subtract", [b, call("multiply", [year, _i64(12)])]), _i64(1)])
    )
    first = make_date_json(year, month, _i64(1))
    if ts.type.is_date() and not (origin is not None and origin.type.is_timestamp()):
        return E(first, dt.date)
    return lf.to(E(first, dt.date), _TS)


def _origin_date(e: E) -> dt_.date:
    v = e.value
    return v.date() if isinstance(v, dt_.datetime) else v


def _origin_micros(e: E) -> int | None:
    """The microseconds of a constant timestamp or date origin."""
    if e.type.is_timestamp():
        return _timestamp_micros(e)
    if e.type.is_date() and isinstance(e.value, dt_.date):
        return (e.value - dt_.date(1970, 1, 1)).days * _DAY
    return None


def _timestamp_micros(e: E) -> int | None:
    """The microseconds of a constant timestamp, read from its literal."""
    v = e.json.get("literal", {}).get("precisionTimestamp", {}).get("value")
    return int(v) if v is not None else None


def _to_unix(lf: _Lift, node: sge.TimeToUnix, sub: Sub, scope: list[Column]) -> E:
    return _epoch(lf, sub(node.this))


def _isodow_rule(lf: _Lift, node: sge.DayOfWeekIso, sub: Sub, scope: list[Column]) -> E:
    return _isodow(lf, sub(node.this))


def _epoch_ms(lf: _Lift, node: sge.UnixToTime, sub: Sub, scope: list[Column]) -> E:
    """`epoch_ms(n)`: the TIMESTAMP n milliseconds after 1970-01-01, which
    is the epoch plus n times a millisecond (`_count_times`)."""
    scale = node.args.get("scale")
    n = sub(node.this)
    if not (isinstance(scale, sge.Literal) and scale.this == "3") or not n.type.is_integer():
        raise SqlUnsupported(f"{_shown(node)} is not supported yet", construct="function epoch_ms")
    epoch = dt_.datetime(1970, 1, 1)
    ts = dt.timestamp(scale=6)
    ms = E(interval_json(0, 1000), dt.Interval(unit=IntervalUnit.MICROSECOND), (0, 1000))
    return _temporal_plus("add", E(literal(epoch, ts), ts, epoch), _count_times(lf, n, ms))


register(
    {
        sge.UnixToTime: _epoch_ms,
        sge.TimestampTrunc: _date_trunc,
        sge.DateTrunc: _date_trunc,
        sge.AtTimeZone: _at_time_zone,
        sge.Interval: _interval,
        sge.Extract: _extract,
        sge.Anonymous: _anonymous,
        sge.DateDiff: _date_diff,
        sge.TimeToUnix: _to_unix,
        sge.TimeToStr: _strftime,
        sge.DateBin: _time_bucket,
        sge.DayOfWeekIso: _isodow_rule,
        sge.Dayname: _named("dow", _DAY_NAMES, 0),
        sge.Monthname: _named("month", _MONTH_NAMES, 1),
        sge.LastDay: _last_day,
        sge.DateFromParts: _make_date,
        **{
            cls: _part_fn(part)
            for cls, part in (
                (getattr(sge, n, None), part)
                for n, part in (
                    ("Year", "year"),
                    ("Quarter", "quarter"),
                    ("Month", "month"),
                    ("Week", "week"),
                    ("WeekOfYear", "week"),
                    ("Day", "day"),
                    ("DayOfMonth", "day"),
                    ("DayOfWeek", "dow"),
                    ("DayOfYear", "doy"),
                    ("Hour", "hour"),
                    ("Minute", "minute"),
                    ("Second", "second"),
                )
            )
            if cls is not None
        },
    }
)
