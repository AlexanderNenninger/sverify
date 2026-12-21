"""Durations: a `timedelta`, or an ISO 8601 duration string (`"PT15M"`,
`"P1D"`, `"P2W"`), as every duration parameter takes them (API review L6).
Years and months have no fixed length, so they are refused, and so is a
fraction finer than a microsecond, which a `timedelta` would round (#4475 X38)."""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal

Duration = timedelta | str
"""A `timedelta`, or an ISO 8601 duration such as `"PT15M"` or `"P1DT12H"`."""

_ISO = re.compile(
    r"P(?:(?P<weeks>\d+(?:\.\d+)?)W)?(?:(?P<days>\d+(?:\.\d+)?)D)?"
    r"(?:T(?:(?P<hours>\d+(?:\.\d+)?)H)?(?:(?P<minutes>\d+(?:\.\d+)?)M)?"
    r"(?:(?P<seconds>\d+(?:\.\d+)?)S)?)?"
)

_MICROS = {
    "weeks": 7 * 86_400_000_000,
    "days": 86_400_000_000,
    "hours": 3_600_000_000,
    "minutes": 60_000_000,
    "seconds": 1_000_000,
}


def duration(value: Duration, what: str = "a duration") -> timedelta:
    """`value` as a `timedelta`.

    Raises:
        ValueError: A string that is not an ISO 8601 duration of weeks,
            days, hours, minutes and seconds, or not a whole number of
            microseconds.
        TypeError: Neither a `timedelta` nor a string.
    """
    if isinstance(value, timedelta):
        return value
    if not isinstance(value, str):
        raise TypeError(f"{what} is a timedelta or an ISO 8601 string, not {value!r}")
    m = _ISO.fullmatch(value.strip().upper())
    if m is None or value.strip().upper() in ("P", "PT") or value.strip().upper().endswith("T"):
        raise ValueError(
            f"{what} {value!r} is not an ISO 8601 duration of weeks, days, hours, minutes "
            'and seconds, such as "PT15M" or "P1DT12H" (years and months have no fixed length)'
        )
    micros = sum(
        (Decimal(v) * _MICROS[k] for k, v in m.groupdict().items() if v is not None), Decimal(0)
    )
    if micros != micros.to_integral_value():
        raise ValueError(
            f"{what} {value!r} is not a whole number of microseconds, the finest "
            "duration sverify keeps: round it yourself, down for an allowance"
        )
    return timedelta(microseconds=int(micros))
