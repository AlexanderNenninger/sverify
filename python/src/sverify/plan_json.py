"""Substrait plans as protobuf JSON: the types, literals, calls and
relations that sverify's producers write (the Ibis producer,
`sverify.ibis_substrait`, and the SQL lift, `sverify.sql_lift`), with the
functions and encodings `frontend/Sverify/Frontend/Parse.lean` reads.

Internal: not part of sverify's public API (`docs/stability.md`); it may
change in any release.

Moved here from `sverify.ibis_substrait` (derived from ibis-substrait, Apache
License 2.0; see `ibis_substrait/LICENSE`), so that both producers write
plans the same way. Function anchors are numbered per plan: `call` and
`anchor` use the `Compiler` that `compiling` sets.
"""

from __future__ import annotations

import base64
import contextlib
import contextvars
import datetime as dt_
import math
import struct
from collections.abc import Callable, Iterable, Iterator
from decimal import Decimal
from typing import Any

import ibis.expr.datatypes as dt

from sverify import black_box
from sverify._decimals import scaled
from sverify._dialect import DialectDifference
from sverify._enums import ZonedTime, holds, holds_enum, plain
from sverify._lean_tables import own_verdicts
from sverify._unsupported import MAKE_DATE_GUARD, MAKE_TIMESTAMP_GUARD, RANGE_GUARD
from sverify._unsupported import Unsupported as _Unsupported

Json = dict[str, Any]

EPOCH = dt_.datetime(1970, 1, 1)
NULLABLE = {"nullability": "NULLABILITY_NULLABLE"}
REQUIRED = {"nullability": "NULLABILITY_REQUIRED"}


_ISSUES = "https://github.com/AlexanderNenninger/sverify/issues"


class Unsupported(_Unsupported):
    """The expression uses something the Lean model does not cover
    (`sverify.errors.UnsupportedError`)."""


class SqlUnsupported(Unsupported):
    """The SQL lift does not read a construct (yet). The message ends with what
    the user can do: the `hint` (a rewrite the lift supports) where the site
    has one; otherwise write the step in Ibis, which `sv.sql` replaces
    one-to-one in a transform, and the `issue` that tracks the construct
    where an open one does."""

    def __init__(
        self,
        message: str,
        hint: str | None = None,
        issue: int | None = None,
        *,
        construct: str | None = None,
        sql: str | None = None,
    ):
        why = message
        if not hint and "#" not in message and "Ibis" not in message:
            where = f" ({_ISSUES}/{issue})" if issue else ""
            tracked = f"tracked in #{issue}{where}; until then, " if issue else ""
            hint = f"{tracked}write this step in Ibis"
        if hint:
            message = f"{message}; {hint}"
        super().__init__(message, construct=construct, sql=sql, issue=issue, hint=hint, why=why)


class ProducerUnsupported(Unsupported):
    """The Ibis producer (or the plan writer) does not read a construct (yet).
    The message ends with the `hint` where the site has one (the reason and
    what the user can do), with the `issue` that tracks the construct where an
    open one does, and otherwise with the general exit: rewrite the
    expression with a supported operation or a supported column type."""

    def __init__(
        self,
        message: str,
        hint: str | None = None,
        *,
        construct: str | None = None,
        issue: int | None = None,
    ):
        why = message
        if not hint and issue is None and "#" not in message:
            hint = "rewrite it with a supported operation or column type"
        if hint:
            message = f"{message}; {hint}"
        super().__init__(message, construct=construct, issue=issue, hint=hint, why=why)


# --------------------------------------------------------------------------
# Types and literals


#: What a refusal of a timestamp with a time zone (an instant) says it can do instead
#: (D53, #1725).
INSTANT_NOTE = (
    "(#1725): a timestamp with a time zone can be read, compared with other such columns, "
    "used as a key and written back, and converted to a timestamp at UTC (a cast to a "
    "timestamp, `x AT TIME ZONE 'UTC'` in SQL), which the calendar functions read (D69)"
)

#: The spellings of the time zone UTC the readers produce (Arrow, Delta, Ibis).
UTC_ZONES = frozenset({"UTC", "Etc/UTC", "+00:00", "Z", "utc"})


def is_utc(zone: str | None) -> bool:
    """Is `zone` UTC, in a spelling a reader produces?"""
    return zone in UTC_ZONES


def type_json(dtype: Any, nullable: bool = True) -> Json:
    """The Substrait type; computed values are typed nullable, as the Lean
    model's values all are, and only table schemas say otherwise."""
    t = _type_json(dtype)
    if not nullable:
        ((name, body),) = t.items()
        t = {name: {**body, **REQUIRED}}
    return t


def _type_json(dtype: Any) -> Json:
    if dtype.is_unsigned_integer():
        raise Unsupported(
            f"unsigned integers ({dtype}) are not supported yet (#350); cast the column to "
            "a signed integer before sverify reads the table",
            issue=350,
        )
    if dtype.is_integer():
        return {f"i{dtype.nbytes * 8}": NULLABLE}
    if dtype.is_float64():
        return {"fp64": NULLABLE}
    # Read and compared as their values, which doubles hold exactly; arithmetic
    # on them rounds to 32 bits, which the checker refuses (#417).
    if dtype.is_float32():
        return {"fp32": NULLABLE}
    if dtype.is_decimal():
        if dtype.precision is None or dtype.scale is None:
            raise Unsupported(
                "decimals of unknown precision are not supported; cast to DECIMAL(p, s)"
            )
        return {"decimal": {"precision": dtype.precision, "scale": dtype.scale, **NULLABLE}}
    if dtype.is_floating():
        raise Unsupported(f"{dtype} is not supported; use float64")
    if dtype.is_string():
        return {"string": NULLABLE}
    if dtype.is_boolean():
        return {"bool": NULLABLE}
    if dtype.is_date():
        return {"date": NULLABLE}
    if dtype.is_timestamp():
        if dtype.timezone is not None and not is_utc(dtype.timezone):
            raise Unsupported(
                f"timestamps with the time zone {dtype.timezone} are not supported yet "
                f"{INSTANT_NOTE}; only UTC is read, as an instant",
                issue=1725,
            )
        # Seconds and milliseconds are encodings of the source: the read widens
        # them to microseconds, exactly. Nanoseconds are a kind of their own,
        # 1677-09-21 to 2262-04-11 (D61).
        if dtype.scale not in (None, 0, 3, 6, 9):
            raise Unsupported(
                "only second, millisecond, microsecond and nanosecond timestamps are "
                "supported (#323); cast the column to microseconds before sverify reads it",
                issue=323,
            )
        precision = 9 if dtype.scale == 9 else 6
        if precision == 9 and dtype.timezone is not None:
            # DuckDB's TIMESTAMPTZ holds microseconds only.
            raise Unsupported(
                "timestamps with a time zone in nanoseconds are not supported; cast the column "
                "to microseconds, or drop its zone, before sverify reads it (#323)"
            )
        if dtype.timezone is not None:
            return {"precisionTimestampTz": {"precision": precision, **NULLABLE}}
        return {"precisionTimestamp": {"precision": precision, **NULLABLE}}
    if isinstance(dtype, ZonedTime):
        raise Unsupported(
            "TIME WITH TIME ZONE is not supported, since its order needs the offset; read it as "
            "text with CAST(column AS VARCHAR) in the source query to compare it for equality"
        )
    if dtype.is_time():
        return {"precisionTime": {"precision": 6, **NULLABLE}}
    if dtype.is_null():
        return {"i64": NULLABLE}
    if dtype.is_array():
        return {"list": {"type": type_json(dtype.value_type), **NULLABLE}}
    if dtype.is_struct():
        return {"struct": {"types": [type_json(t) for t in dtype.types], **NULLABLE}}
    # An opaque column (D67): carried, and never read.
    if dtype.is_binary():
        return {"binary": NULLABLE}
    if dtype.is_map():
        return {
            "map": {
                "key": type_json(dtype.key_type),
                "value": type_json(dtype.value_type),
                **NULLABLE,
            }
        }
    if dtype.is_uuid():
        raise Unsupported(
            "type uuid is not supported; read it as text with CAST(column AS VARCHAR) in the "
            "source query, and compare it with the lower-case hyphenated form"
        )
    raise Unsupported(
        f"type {dtype} is not supported; cast the column to a supported type in the source query"
    )


def struct_names(schema: Any) -> list[str]:
    """A `NamedStruct`'s names: each column's, followed by its struct
    fields' names, depth first, those of a struct inside a list or map too
    (Substrait's `NamedStruct`)."""

    def below(dtype: Any) -> list[str]:
        if dtype.is_struct():
            return [n for f, t in dtype.items() for n in (f, *below(t))]
        if dtype.is_array():
            return below(dtype.value_type)
        if dtype.is_map():
            return [*below(dtype.key_type), *below(dtype.value_type)]
        return []

    return [n for name, t in schema.items() for n in (name, *below(t))]


def _instant(value: dt_.datetime) -> str:
    """The microseconds since 1970-01-01 00:00 UTC of an instant literal (D53): a
    datetime with an offset or a zone is the instant it names, a naive one is read
    as UTC. (A named zone in the *text* of a SQL literal is refused by the lift.)"""
    at = value.astimezone(dt_.UTC) if value.tzinfo is not None else value.replace(tzinfo=dt_.UTC)
    return str((at - EPOCH.replace(tzinfo=dt_.UTC)) // dt_.timedelta(microseconds=1))


def literal(value: Any, dtype: Any) -> Json:
    """The plan's literal of `value` at the Ibis type `dtype`.

    Raises:
        UnsupportedError: The model has no literal of the type (a binary
            value, a timestamp in nanoseconds, a time with a time zone).
    """
    if dtype.is_binary():
        raise ProducerUnsupported(
            "sverify reads no binary values (#1918): it carries a binary column, but a binary "
            "constant is not modelled; encode it as text at the source (hex or base64)",
            issue=1918,
        )
    if dtype.is_null():  # an untyped NULL alone in its column is a TINYINT
        return {"literal": {"null": {"i8": NULLABLE}}}
    if value is None:
        return {"literal": {"null": type_json(dtype)}}
    if dtype.is_boolean():
        return {"literal": {"boolean": bool(value)}}
    if dtype.is_integer():
        key = type_json(dtype)
        name = next(iter(key))
        return {"literal": {name: str(value) if name == "i64" else int(value)}}
    if dtype.is_float64() or dtype.is_float32():
        x = float(value)  # raw (D31): -0.0 as the text "-0.0", a NaN as one below
        if dtype.is_float32():
            # The single's own value, whose round-trip digits the frontend reads
            # without rounding again (ruling 186 P4).
            try:
                x = struct.unpack("<f", struct.pack("<f", x))[0]
            except OverflowError as e:
                raise ProducerUnsupported(f"{value} does not fit {dtype}") from e
        text: Any = "NaN" if math.isnan(x) else "-0.0" if str(x) == "-0.0" else x
        if math.isinf(x):
            text = "Infinity" if x > 0 else "-Infinity"
        return {"literal": {"fp64" if dtype.is_float64() else "fp32": text}}
    if dtype.is_decimal():
        return decimal_literal(value, dtype)
    if dtype.is_string():
        return {"literal": {"string": str(value)}}
    if dtype.is_timestamp():
        type_json(dtype)
        if dtype.scale == 9:
            # A literal is microseconds (`datetime`); nanoseconds are read from a column (D61).
            raise ProducerUnsupported(
                "a literal timestamp in nanoseconds is not supported (#2318); nanoseconds "
                "(1677-09-21 to 2262-04-11) are read from a column",
                issue=2318,
            )
        if value.tzinfo is not None or dtype.timezone is not None:
            return {"literal": {"precisionTimestampTz": {"precision": 6, "value": _instant(value)}}}
        micros = (value - EPOCH) // dt_.timedelta(microseconds=1)
        return {"literal": {"precisionTimestamp": {"precision": 6, "value": str(micros)}}}
    if dtype.is_date():
        return {"literal": {"date": (value - EPOCH.date()).days}}
    if dtype.is_time():
        if value.tzinfo is not None:
            raise ProducerUnsupported("times with a time zone are not supported")
        micros = ((value.hour * 60 + value.minute) * 60 + value.second) * 1_000_000
        micros += value.microsecond
        return {"literal": {"precisionTime": {"precision": 6, "value": str(micros)}}}
    if dtype.is_interval():
        return interval_json(*interval_parts(value, dtype))
    if dtype.is_array():
        # The elements of a list literal are literals without the `literal` key.
        if not value:
            return {"literal": {"emptyList": {"type": type_json(dtype.value_type)}}}
        values = [literal(v, dtype.value_type)["literal"] for v in value]
        return {"literal": {"list": {"values": values}}}
    if dtype.is_struct():
        fields = [literal(value.get(f), t)["literal"] for f, t in dtype.items()]
        return {"literal": {"struct": {"fields": fields}}}
    raise ProducerUnsupported(f"literal of type {dtype} is not supported")


def same_type(a: Any, b: Any) -> bool:
    """Are the Ibis types `a` and `b` the same, nullability aside?"""
    a, b = a.copy(nullable=True), b.copy(nullable=True)
    return a == b or ((holds_enum(a) or holds_enum(b)) and plain(a) == plain(b))


def float_common(types: Iterable[Any]) -> Any:
    """The floating type DuckDB brings numbers of `types` to as one value: a
    DOUBLE if one is, else a REAL if one is, also beside integers and decimals
    (`duckdb-coerce-real`: `0.3::REAL = 0.3` is true). None without either."""
    ts = list(types)
    if any(t.is_float64() for t in ts):
        return dt.float64
    return dt.float32 if any(t.is_float32() for t in ts) else None


def decimal_dtype(p: int, s: int) -> Any:
    """`DECIMAL(p, s)`, its precision capped at DuckDB's 38."""
    return dt.Decimal(precision=min(p, 38), scale=s, nullable=True)


def decimal_type_of(value: Any) -> Any:
    """The narrowest `DECIMAL(p, s)` that holds `value` exactly."""
    d = Decimal(value)
    if not d.is_finite():
        raise ProducerUnsupported(f"decimal {d} is not supported")
    s = max(0, -int(d.as_tuple().exponent))
    digits = len(str(abs(int(scaled(d, s)))))
    return dt.Decimal(precision=max(digits, s, 1), scale=s, nullable=True)


def decimal_literal(value: Any, dtype: Any) -> Json:
    """A `DECIMAL(p, s)` literal: its unscaled value as 16 little-endian bytes
    of two's complement. A decimal of unknown precision (Ibis's constants) gets
    the narrowest type that holds it."""
    if dtype.precision is None or dtype.scale is None:
        dtype = decimal_type_of(value)
    unscaled = scaled(value, dtype.scale)
    if unscaled != unscaled.to_integral_value():
        raise ProducerUnsupported(f"{value} has more than {dtype.scale} decimal places")
    if len(str(abs(int(unscaled)))) > dtype.precision:
        raise ProducerUnsupported(f"{value} does not fit {dtype}")
    raw = int(unscaled).to_bytes(16, "little", signed=True)
    body = {"value": base64.b64encode(raw).decode(), "precision": dtype.precision}
    return {"literal": {"decimal": {**body, "scale": dtype.scale}}}


INTERVAL_MICROS = {
    "W": 7 * 86_400_000_000,
    "D": 86_400_000_000,
    "h": 3_600_000_000,
    "m": 60_000_000,
    "s": 1_000_000,
    "ms": 1_000,
    "us": 1,
}


#: Months in an interval of each calendar unit.
INTERVAL_MONTHS = {"Y": 12, "Q": 3, "M": 1}


def interval_parts(value: Any, dtype: Any) -> tuple[int, int]:
    """An interval constant as months and microseconds."""
    if isinstance(value, dt_.timedelta):
        return 0, value // dt_.timedelta(microseconds=1)
    if isinstance(value, tuple):
        # The SQL lift's constant, months and microseconds. An operand of its own reads
        # the pair itself: here it's a cell of `VALUES` or an element of a list (#6743).
        raise ProducerUnsupported(
            "an interval in a VALUES list or in a list constant is not supported yet",
            "write the interval where the query uses it, or list a number of one unit, such as "
            "3 for INTERVAL 3 DAY",
            construct="INTERVAL",
        )
    unit = dtype.unit.short
    if unit in INTERVAL_MONTHS:
        return int(value) * INTERVAL_MONTHS[unit], 0
    factor = INTERVAL_MICROS.get(unit)
    if factor is None:
        raise ProducerUnsupported(f"intervals in {dtype.unit.plural} are not supported")
    return 0, int(value) * factor


def interval_json(months: int, micros: int) -> Json:
    """`months` and `micros` as one interval literal: a compound one if it
    has months (Lean reads those only added to a date or timestamp). Days are
    written as seconds: a duration compares as microseconds, and the checker
    refuses a comparison with an interval of days or months."""
    seconds, sub = divmod(micros, 1_000_000)
    day_to_second = {"seconds": seconds, "subseconds": str(sub), "precision": 6}
    if months:
        compound = {"intervalYearToMonth": {"months": months}, "intervalDayToSecond": day_to_second}
        return {"literal": {"intervalCompound": compound}}
    return {"literal": {"intervalDayToSecond": day_to_second}}


# --------------------------------------------------------------------------
# Expressions


class Compiler:
    """Holds the function anchors of one plan, and the differences from DuckDB of the SQL in it
    (`Report.dialect_differences`)."""

    def __init__(self) -> None:
        self.functions: dict[str, int] = {}
        self.differences: list[DialectDifference] = []

    def anchor(self, name: str) -> int:
        return self.functions.setdefault(name, len(self.functions) + 1)

    def extensions(self) -> list[Json]:
        # A black box is sverify's own, under its URN (#325).
        return [
            {
                "extensionFunction": {
                    "functionAnchor": a,
                    "name": n,
                    **({"extensionUrnReference": 1} if n in black_box.NAMES else {}),
                }
            }
            for n, a in self.functions.items()
        ]

    def urns(self) -> list[Json]:
        if not black_box.NAMES & self.functions.keys():
            return []
        return [{"extensionUrnAnchor": 1, "urn": black_box.URN}]


#: The compiler of the plan being built (one per `to_substrait` call).
_COMPILER: contextvars.ContextVar[Compiler] = contextvars.ContextVar("_COMPILER")


def anchor(name: str) -> int:
    """The anchor of the function `name` in the plan being built."""
    return _COMPILER.get().anchor(name)


def sql_differences() -> list[DialectDifference]:
    """The differences from DuckDB of the SQL in the plan being built."""
    return _COMPILER.get().differences


def called(function: Json) -> str | None:
    """The name of the function that a call, a window function or a measure reads in the
    plan being built."""
    at = function["functionReference"]
    return next((n for n, a in _COMPILER.get().functions.items() if a == at), None)


def call(name: str, args: Iterable[Json]) -> Json:
    return {
        "scalarFunction": {
            "functionReference": anchor(name),
            "arguments": [{"value": a} for a in args],
        }
    }


#: The profile the plan being built is read under (`verify(semantics=...)`):
#: under `"polars"`, integer `//` and `%` are Polars's (`floor_call`).
_SEMANTICS: contextvars.ContextVar[str] = contextvars.ContextVar("_SEMANTICS", default="portable")


def semantics() -> str:
    """The profile the plan being built is read under."""
    return _SEMANTICS.get()


#: The semantics whose verdict a native run realizes: SQL lifted with the
#: engine's own meaning (D54) and checked under its own profile (ruling 375
#: S1). A frontend guard holds only where the run realizes it, and a native
#: run realizes only what the engine does, so under these the plan keeps the
#: core's eager AND and OR (D50): sound for any engine, as it allows more
#: raises, and exact for DuckDB's projections
#: (`engines/duckdb/facts/duckdb-exec-short-circuit.json`). Ruling 407. The
#: engine's profile states it in Lean (`EngineProfile.ownVerdict`, #5014).
NATIVE_VERDICT: tuple[str, ...] = own_verdicts()


def floor_call(name: str, args: Iterable[Json]) -> Json:
    """Integer `divide` or `modulus` with `division_type` = `FLOOR`: Polars's
    `//` and `%` (`Profile.polars`, `engines/polars/Sverify/Polars/Profile.lean`)."""
    j = call(name, args)
    j["scalarFunction"]["options"] = [{"name": "division_type", "preference": ["FLOOR"]}]
    return j


def substring_left(args: list[Json]) -> Json:
    """`substring` whose start may be below 1, which then lies left of the
    first character (`negative_start` = `LEFT_OF_BEGINNING`): the rules below
    compute such starts. A plan that omits the option counts a negative start
    from the end instead (`Text.substrWrap`)."""
    j = call("substring", args)
    j["scalarFunction"]["options"] = [
        {"name": "negative_start", "preference": ["LEFT_OF_BEGINNING"]}
    ]
    return j


def typed_call(name: str, args: Iterable[Json], out: Any) -> Json:
    """A call of `name` with its output type written out."""
    c = call(name, args)
    c["scalarFunction"]["outputType"] = type_json(out)
    return c


def ieee_divide(a: Json, b: Json) -> Json:
    """`a / b` with `on_division_by_zero` = IEEE: `±inf` or NaN by zero rather
    than an error."""
    c = call("divide", [a, b])
    c["scalarFunction"]["options"] = [{"name": "on_division_by_zero", "preference": ["IEEE"]}]
    return c


def field_ref(i: int) -> Json:
    return {"selection": {"directReference": {"structField": {"field": i}}, "rootReference": {}}}


def column_of(e: Json) -> int | None:
    """The input column `e` reads, if it is a plain column reference (not a
    reference into a value)."""
    sel = e.get("selection")
    if sel is None or "rootReference" not in sel:
        return None
    sf = sel.get("directReference", {}).get("structField")
    if sf is None or "child" in sf:
        return None
    return int(sf.get("field", 0))


def int_range(values: Any) -> tuple[int, int] | None:
    """The bounds of `values` if they are two or more integers that fill a
    range without gaps, as `[0, 1]` or `[3, 1, 2]` do; else None."""
    ints = set(values)
    if len(ints) < 2 or not all(type(v) is int for v in ints):
        return None
    lo, hi = min(ints), max(ints)
    return (lo, hi) if hi - lo + 1 == len(ints) else None


def between(x: Json, lo: Json, hi: Json, typed: bool = False) -> Json:
    """`x BETWEEN lo AND hi`: `x >= lo AND x <= hi`, NULLs as SQL has them.
    `typed` writes each call's boolean output type (as the SQL lift does)."""

    def fn(name: str, args: list[Json]) -> Json:
        c = call(name, args)
        if typed:
            c["scalarFunction"]["outputType"] = type_json(dt.boolean)
        return c

    return fn("and", [fn("gte", [x, lo]), fn("lte", [x, hi])])


def in_values(
    value: Json, options: list[Json], ints: list[Any] | None, typed: bool = False
) -> Json:
    """`value IN (options…)`. With `ints`, the options' integer values (None
    where one is not a constant), a list that fills a range of integers is
    `value BETWEEN lo AND hi`, NULLs included, and the checker reads a range
    as one; otherwise a `singularOrList`."""
    if ints is not None and (span := int_range(ints)) is not None:
        lo, hi = (options[ints.index(v)] for v in span)
        return between(value, lo, hi, typed)
    return {"singularOrList": {"value": value, "options": options}}


def if_then(ifs: list[tuple[Json, Json]], default: Json) -> Json:
    return {"ifThen": {"ifs": [{"if": c, "then": t} for c, t in ifs], "else": default}}


def cast_json(e: Json, to: Any, or_null: bool = False) -> Json:
    """`CAST(e AS to)`, or `TRY_CAST` (`or_null`: NULL where it fails)."""
    behavior = "RETURN_NULL" if or_null else "THROW_EXCEPTION"
    return {
        "cast": {
            "type": type_json(to),
            "input": e,
            "failureBehavior": f"FAILURE_BEHAVIOR_{behavior}",
        }
    }


def refuse_interval_cast(source: Any, to: Any) -> None:
    """Refuse a cast of an interval, or of a list or struct that holds one, to another type
    (#6055). The plan holds the interval as its
    microseconds, so the cast would be an integer's: DuckDB gives text such as `3 days`, and has
    no cast to a number or a timestamp. The checker can't tell such a column from an integer."""
    if source.is_interval() and to.is_interval() or same_type(source, to):
        return
    if holds(source, lambda t: t.is_interval()):
        raise ProducerUnsupported(
            f"a cast of an interval to {to} is not supported",
            hint="use date_diff in SQL for the time between two timestamps as a number, or "
            'b.delta(a, unit="second") in Ibis',
            construct="CAST",
        )


def _i64(k: int) -> Json:
    return literal(k, dt.int64)


def days_json(date: Json, n: Json) -> Json:
    """The DATE `n` days after `date` (`BinFn.dateAdd`)."""
    return call("add", [date, call("multiply", [n, interval_json(0, 86_400_000_000)])])


def month_length(y: Json, m: Json) -> Json:
    """The days of month `m` (1 to 12) of year `y`: 30 or 31 alternating, with
    the turn at August (`(m + m / 8) % 2`), and February's 28 or 29."""

    def divides(k: int) -> Json:
        return call("equal", [call("modulus", [y, _i64(k)]), _i64(0)])

    leap = call("or", [call("and", [divides(4), call("not", [divides(100)])]), divides(400)])
    feb = chain("add", [_i64(28), if_then([(leap, _i64(1))], _i64(0))])
    long = chain("add", [_i64(30), call("modulus", [chain("add", [m, call("divide", [m, _i64(8)])]),
                                                    _i64(2)])])  # fmt: skip
    return if_then([(call("equal", [m, _i64(2)]), feb)], long)


def add_months_json(x: Json, n: Json, timestamp: bool) -> Json:
    """`x + n months` of a date or `timestamp` (#1925), `n` an integer: the
    month `n` after, and the day cut to its length (`2024-01-31 + 1 month` is
    `2024-02-29`); a timestamp keeps its time of day. A year outside 1 to 9999
    raises, as `make_date_json` does."""
    day = cast_json(x, dt.date) if timestamp else x

    def part(name: str) -> Json:
        return call("date_part", [literal(name, dt.string), day])

    months = chain("add", [call("multiply", [part("year"), _i64(12)]),
                           call("subtract", [part("month"), _i64(1)]), n])  # fmt: skip
    # The floor of `months / 12`, and `months % 12`, for a negative count too.
    rest = call("modulus", [call("add", [call("modulus", [months, _i64(12)]), _i64(12)]), _i64(12)])
    year = call("divide", [call("subtract", [months, rest]), _i64(12)])
    month = call("add", [rest, _i64(1)])
    kept = call("least_skip_null", [part("day"), month_length(year, month)])
    moved = make_date_json(year, month, kept)
    if not timestamp:
        return moved
    return days_json(x, call("date_diff", [moved, day]))


def make_date_json(y: Json, m: Json, d: Json) -> Json:
    """`make_date(y, m, d)` of integers: the date by H. Hinnant's
    `days_from_civil`, NULL if an argument is. It raises for a month or day
    the calendar lacks, as DuckDB does, and for a year outside the
    portable profile's 1 to 9999."""

    def div(a: Json, k: int) -> Json:
        return call("divide", [a, _i64(k)])

    def mul(a: Json, k: int) -> Json:
        return call("multiply", [a, _i64(k)])

    def add(*xs: Json) -> Json:
        return chain("add", list(xs))

    def sub(a: Json, b: Json) -> Json:
        return call("subtract", [a, b])

    def clamp(a: Json, lo: int, hi: int) -> Json:
        return call("greatest_skip_null", [call("least_skip_null", [a, _i64(hi)]), _i64(lo)])

    def within(a: Json, lo: int, hi: int) -> Json:
        return call("and", [call("gte", [a, _i64(lo)]), call("lte", [a, _i64(hi)])])

    # The arguments clamped to their ranges, so that the arithmetic below is
    # bounded and its SQL needs no overflow guards; the comparisons after it
    # see the arguments as they are.
    yc, mc, dc = clamp(y, 1, 9999), clamp(m, 1, 12), clamp(d, 1, 31)
    # The year from March (January and February are the previous year's),
    # and the day of that year, without a CASE.
    yy = sub(yc, div(sub(_i64(14), mc), 12))
    doy = add(div(add(mul(call("modulus", [add(mc, _i64(9)), _i64(12)]), 153), _i64(2)), 5), dc)
    days = add(sub(add(mul(yy, 365), div(yy, 4)), div(yy, 100)), div(yy, 400), doy,
               _i64(-719469))  # fmt: skip
    date = days_json(literal(dt_.date(1970, 1, 1), dt.date), days)
    fail = call("sverify_raise", [m, literal(MAKE_DATE_GUARD, dt.string)])

    length = month_length(yc, mc)
    valid = chain("and", [within(y, 1, 9999), within(m, 1, 12), call("gte", [d, _i64(1)]),
                          call("lte", [d, length])])  # fmt: skip
    null = literal(None, dt.date)
    return if_then([(call("is_null", [a]), null) for a in (y, m, d)] + [(valid, date)], fail)


def int_bounds(t: Any) -> tuple[int, int]:
    """The least and the greatest value of the signed integer type `t`."""
    half = 2 ** (t.nbytes * 8 - 1)
    return -half, half - 1


def range_offsets(frame: Json) -> list[int]:
    """The offsets of the window function `frame`'s bounds, where it's a RANGE frame: also
    one without a `boundsType`, as the checker reads it (`parseFrame`)."""
    if frame.get("boundsType") == "BOUNDS_TYPE_ROWS":
        return []
    bounds = (frame.get("lowerBound", {}), frame.get("upperBound", {}))
    return [
        int(b[s].get("offset", 0)) for b in bounds for s in ("preceding", "following") if s in b
    ]


def range_guard(frame: Json, key: Json, t: Any) -> Json | None:
    """Where the engine raises computing a RANGE frame's bounds: it adds an
    offset to (subtracts it from) an integer key in the key's type `t`, and a
    bound that leaves the type is an overflow (`sql_export/range_frames.test`,
    spark-range-offset-cast). An offset past the type is added in the type
    DuckDB gives the literal, INTEGER, BIGINT or HUGEINT
    (duckdb-range-offset-widens). The condition on the sort `key` (of a
    column) that a row's bound overflows, or None for a frame without integer
    offsets or where no row overflows (`range_checked`)."""
    if not t.is_integer() or not range_offsets(frame):
        return None
    lo, hi = int_bounds(t)
    desc = "DESC" in key["direction"]
    conds = []
    for b in (frame.get("lowerBound", {}), frame.get("upperBound", {})):
        side = "preceding" if "preceding" in b else "following" if "following" in b else None
        if side is None:
            continue
        n = int(b[side].get("offset", 0))  # protobuf's JSON leaves out a 0
        wide = t if n <= hi else dt.int32 if n < 2**31 else dt.int64
        lo_w, hi_w = int_bounds(wide) if n < 2**63 else (-(2**127), 2**127 - 1)
        # ASC: `PRECEDING` subtracts, `FOLLOWING` adds; DESC the other way.
        # An edge past the key's type is one no key reaches: no row overflows.
        if (side == "preceding") != desc:
            edge, op = lo_w + n, "lt"
        else:
            edge, op = hi_w - n, "gt"
        if lo <= edge <= hi:
            conds.append(typed_call(op, [key["expr"], literal(edge, t)], dt.boolean))
    if not conds:
        return None
    out = conds[0]
    for c in conds[1:]:
        out = typed_call("or", [out, c], dt.boolean)
    return out


def range_checked(windowed: Json, guards: Iterable[Json | None]) -> Json:
    """`windowed`, a projection of window functions, under a filter that raises on the rows
    where one of its frames' `guards` (`range_guard`) holds; a NULL key computes no bound. An
    engine computes a frame's bound on every row, also on those whose value nothing reads, as
    in a `CASE` branch not taken (#6399). So the check isn't on the value, and `min` of
    doubles stays a column, whose value is determined. It is above the window, since the
    checker doesn't apply a filter's bound on the key to the condition of the next one."""
    one = literal(1, dt.int64)
    checks: list[Json] = []
    for guard in guards:
        if guard is None:
            continue
        ok = [typed_call(f, [guard], dt.boolean) for f in ("not", "is_null")]
        fail = typed_call("sverify_raise", [guard, literal(RANGE_GUARD, dt.string)], dt.int64)
        value = if_then([(typed_call("or", ok, dt.boolean), one)], fail)
        check = typed_call("equal", [value, one], dt.boolean)
        if check not in checks:  # windows over one frame
            checks.append(check)
    if not checks:
        return windowed
    return {"filter": {"input": windowed, "condition": logical("and", checks)}}


def make_timestamp_json(y: Json, m: Json, d: Json, h: Json, mi: Json, sec: Json) -> Json:
    """`make_timestamp(y, m, d, h, mi, s)` of integers (#1928): the date at
    midnight plus `h` hours, `mi` minutes and `s` seconds, NULL if an argument
    is. DuckDB accepts `h` from 0 to 24, `mi` from 0 to 59 and `s` from 0 to
    60, in all at most a day, and raises otherwise (`duckdb-make-timestamp-ranges`); the
    date is `make_date_json`'s."""

    def within(a: Json, lo: int, hi: int) -> Json:
        return call("and", [call("gte", [a, _i64(lo)]), call("lte", [a, _i64(hi)])])

    secs = chain("add", [call("multiply", [h, _i64(3600)]), call("multiply", [mi, _i64(60)]), sec])
    valid = chain("and", [within(h, 0, 24), within(mi, 0, 59), within(sec, 0, 60),
                          call("lte", [secs, _i64(86_400)])])  # fmt: skip
    ts = call("add", [cast_json(make_date_json(y, m, d), dt.timestamp),
                      call("multiply", [secs, interval_json(0, 1_000_000)])])  # fmt: skip
    fail = call("sverify_raise", [h, literal(MAKE_TIMESTAMP_GUARD, dt.string)])
    null = literal(None, dt.timestamp)
    nulls = [(call("is_null", [a]), null) for a in (h, mi, sec)]
    return if_then([*nulls, (valid, ts)], fail)


# --------------------------------------------------------------------------
# Relations


def common_emit(mapping: list[int]) -> Json:
    return {"emit": {"outputMapping": mapping}}


def project_rel(input: Json, width: int, exprs: list[Json]) -> Json:
    """Append `exprs` and keep only them."""
    return {
        "project": {
            "common": common_emit(list(range(width, width + len(exprs)))),
            "input": input,
            "expressions": exprs,
        }
    }


def emit_rel(input: Json, mapping: list[int]) -> Json:
    """Keep the columns `mapping` (an empty project holds the emit)."""
    return {"project": {"common": common_emit(mapping), "input": input, "expressions": []}}


def select(input: Json, width: int, exprs: list[Json]) -> Json:
    """`exprs` over the `width` columns of `input`: an emit when all of them
    are columns, a projection otherwise."""
    cols = [column_of(e) for e in exprs]
    if any(c is None for c in cols):
        return project_rel(input, width, exprs)
    fields = [c for c in cols if c is not None]
    return input if fields == list(range(width)) else emit_rel(input, fields)


#: The functions of a `plain` expression (`Expr.plain`, `Guard.lean`): they
#: raise on no row, so they guard the operands after them.
_PLAIN_FUNCTIONS = frozenset(
    {
        "equal", "not_equal", "lt", "lte", "gt", "gte", "is_null", "is_not_null", "not", "and",
        "or",
    }
)  # fmt: skip
#: More functions without an issue on any value (`tests/test_plain_operands.py`), which only a
#: join's condition reads (`join_condition`): a filter keeps its guards, since without them the
#: plan of a stored node would change (#5467).
_KEY_FUNCTIONS = _PLAIN_FUNCTIONS | {
    "btrim", "character_length", "coalesce", "ltrim", "nullif", "replace", "rtrim", "str_concat",
}  # fmt: skip
#: The types a `cast` reaches without an issue from every type it is written for: a text's cast
#: to a number is a function of its own.
_KEY_CASTS = frozenset({"fp64", "string"})


def is_plain(e: Json, key: bool = False) -> bool:
    """Is `e` built from columns and literals by `=`, `<`, `IS NULL`, `NOT`, `AND`
    and `OR` (and their spellings), a literal's cast or `IN` over such? Such an
    expression raises on no row, apart from a constant's cast, which D21 gives to
    the whole plan in the eager and in the lifted reading alike. A chain called plain
    is written eager (D19); this table decides only which chains are written with the lift
    (`Expr.plain` in `Guard.lean` is the narrower, proved one). With `key`, also by
    `_KEY_FUNCTIONS` and a cast to one of `_KEY_CASTS`."""
    if "literal" in e or "selection" in e:
        return True
    if (c := e.get("cast")) is not None:  # a constant's cast raises on every row or on none
        return "literal" in c["input"] or (
            key and not _KEY_CASTS.isdisjoint(c["type"]) and is_plain(c["input"], key)
        )
    if (ol := e.get("singularOrList")) is not None:  # `x IN (…)` parses to `=` and `OR`
        return is_plain(ol["value"], key) and all(is_plain(o, key) for o in ol.get("options", []))
    fn = e.get("scalarFunction")
    if fn is None:
        return False
    names = {a: n for n, a in _COMPILER.get().functions.items()}
    if names.get(fn["functionReference"]) not in (_KEY_FUNCTIONS if key else _PLAIN_FUNCTIONS):
        return False
    return all(is_plain(a["value"], key) for a in fn["arguments"])


def join_condition(e: Json) -> Json:
    """A join's condition without the guards that hide its keys: a chain of `sverify_and` whose
    operands raise on no row (`is_plain` with `key`) becomes the eager `AND`, whose equalities
    an engine hashes (#5467). It is checked as written, so a wrong entry could lose a proof,
    not make one."""
    fn = e.get("scalarFunction")
    names = {a: n for n, a in _COMPILER.get().functions.items()}
    if fn is None or names.get(fn["functionReference"]) != "sverify_and":
        return e
    operands = [a["value"] for a in fn["arguments"]]
    return chain("and", operands) if all(is_plain(o, key=True) for o in operands) else e


def logical(name: str, operands: list[Json], eager: bool = False) -> Json:
    """`AND` or `OR` (`name`) of `operands`, in order (D50). Where every operand
    is plain, the plan is read under a semantics a native run realizes
    (`NATIVE_VERDICT`), or the caller asks for it (`eager`), the eager connective
    (`chain`); otherwise `sverify_and` or `sverify_or`, which the checker reads as
    a guard: each operand runs only where the earlier ones do not decide the
    result (`Expr.andG`, `Guard.lean`). The checker's parser decides how deep a
    nest it lifts with the chain and binds the rest (D50-d, `Parse.liftLevels`)."""
    native = semantics() in NATIVE_VERDICT
    if eager or len(operands) == 1 or native or all(is_plain(o) for o in operands):
        return chain(name, operands)
    names = {a: n for n, a in _COMPILER.get().functions.items()}
    spliced: list[Json] = []
    for o in operands:
        fn = o.get("scalarFunction")
        if fn is not None and names.get(fn["functionReference"]) == f"sverify_{name}":
            spliced += [a["value"] for a in fn["arguments"]]  # a guard chain inside is one chain
        else:
            spliced.append(o)
    return call(f"sverify_{name}", spliced)


def chain(name: str, args: list[Json]) -> Json:
    """`args` combined left to right with the binary function `name`."""
    out = args[0]
    for a in args[1:]:
        out = call(name, [out, a])
    return out


def distinct_rel(input: Json, width: int) -> Json:
    groups = [field_ref(i) for i in range(width)]
    return {
        "aggregate": {
            "input": input,
            "groupingExpressions": groups,
            "groupings": [{"expressionReferences": list(range(width))}],
        }
    }


def numbered_rel(input: Json, width: int) -> Json:
    """`input` with a column numbering its equal rows 1, 2, …:
    `ROW_NUMBER() OVER (PARTITION BY` every column`)`. Equal rows are the
    same, so which gets which number does not matter."""
    return _row_number(input, list(range(width)), [])


def _row_number(input: Json, partitions: list[int], sorts: list[Json]) -> Json:
    function = {
        "functionReference": anchor("row_number"),
        "partitions": [field_ref(i) for i in partitions],
        "sorts": sorts,
        "arguments": [],
        "lowerBound": {"unbounded": {}},
        "upperBound": {"unbounded": {}},
        "boundsType": "BOUNDS_TYPE_ROWS",
    }
    return {"project": {"input": input, "expressions": [{"windowFunction": function}]}}


def asof_rel(
    left: Json, n: int, right: Json, m: int, on: Json, time: Json, *, latest: bool, outer: bool
) -> Json:
    """`left ASOF [LEFT] JOIN right ON on` (#805): each of `left`'s rows with
    the one row of `right` that `on` allows whose `time` is the greatest
    (`latest`), or the least. Written as `sverify.asof_join` writes it: the
    left rows numbered (equal rows apart), the inner (`outer`: left) join on
    `on`, ranked by `ROW_NUMBER` per left row, and the first kept. `on` and
    `time` (a value of `right`) read the `n` columns of `left`, their number
    at `n` and the `m` columns of `right` from `n + 1`; the output has the
    columns of `left`, then those of `right`."""
    kind = "JOIN_TYPE_LEFT" if outer else "JOIN_TYPE_INNER"
    out: Json = {
        "join": {"left": numbered_rel(left, n), "right": right, "expression": on, "type": kind}
    }
    width = n + 1 + m
    # `time` as a column, which the ranking sorts by.
    out = {"project": {"input": out, "expressions": [time]}}
    direction = f"SORT_DIRECTION_{'DESC' if latest else 'ASC'}_NULLS_LAST"
    out = _row_number(out, list(range(n + 1)), [{"expr": field_ref(width), "direction": direction}])
    first = call("equal", [field_ref(width + 1), literal(1, dt.int64)])
    out = {"filter": {"input": out, "condition": first}}
    return emit_rel(out, [*range(n), *range(n + 1, width)])


def read_rel(name: str, schema: Any) -> Json:
    """A read of the named table `name`, of the Ibis schema `schema`."""
    types = []
    for column, t in schema.items():
        try:
            types.append(type_json(t, t.nullable))
        except Unsupported as e:
            raise Unsupported(
                f"column {column!r} of {name!r}: {e}; "
                "only a column the query never reads is left out"
            ) from e
    struct = {"types": types, "nullability": "NULLABILITY_REQUIRED"}
    return {
        "read": {
            "baseSchema": {"names": struct_names(schema), "struct": struct},
            "namedTable": {"names": [name]},
        }
    }


#: The most rows a `range` or `generate_series` of constants is written as (#321).
SERIES_ROWS = 10_000


def series(
    start: Any, end: Any, advance: Callable[[Any], Any], *, forward: bool, closed: bool = False
) -> list[Any] | None:
    """The values of `range(start, end, step)` with constant bounds, or of
    `generate_series` (`closed`: `end` included), each `advance` of the one
    before, as DuckDB steps; None past `SERIES_ROWS`."""
    values: list[Any] = []
    at = start
    while (at < end if forward else at > end) or (closed and at == end):
        values.append(at)
        if len(values) > SERIES_ROWS:
            return None
        try:
            at = advance(at)
        except OverflowError:  # past year 9999, so past `end` too (#4351, L69)
            break
    return values


def values_rel(schema: Any, rows: list[list[Json]]) -> Json:
    base = {
        "names": struct_names(schema),
        "struct": {
            "types": [type_json(t) for t in schema.types],
            "nullability": "NULLABILITY_REQUIRED",
        },
    }
    table = {"expressions": [{"fields": r} for r in rows]}
    return {"read": {"baseSchema": base, "virtualTable": table}}


@contextlib.contextmanager
def compiling(semantics: str = "portable") -> Iterator[Compiler]:
    """A fresh `Compiler` for the plan built inside the block, read under
    `semantics`.

    Raises:
        EngineMissingError: `semantics` is an engine's whose package is not
            installed: its profile decides what the producer writes.
    """
    from sverify import _plugins

    _plugins.need(semantics)
    compiler = Compiler()
    token = _COMPILER.set(compiler)
    sem = _SEMANTICS.set(semantics)
    try:
        yield compiler
    finally:
        _SEMANTICS.reset(sem)
        _COMPILER.reset(token)


def plan(compiler: Compiler, root: Json, names: list[str]) -> Json:
    """The plan of the relation `root`, with one name per output column
    (sverify reads them as the columns; Substrait would add struct fields'
    names, depth first)."""
    urns = compiler.urns()
    return {
        **({"extensionUrns": urns} if urns else {}),
        "extensions": compiler.extensions(),
        "relations": [{"root": {"input": root, "names": names}}],
    }
