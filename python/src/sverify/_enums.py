"""The marks of a type that Ibis names as another one: an `ENUM`, and a `TIMETZ`.

Ibis types an `ENUM` as `string`, and a plan holds it as one. Its engine
compares it by its values' positions, and only beside text by spelling
(duckdb-enum-order), so an order over the plan's text is another one (#5377).
`Enum` is `string` with that difference kept. Only the SQL lift reads it, and
refuses an order of it (`_Lift.ordered_by`); a schema that `verify` keeps, or a
user gets, holds `plain` types. Arrow has no such type, so a marked schema that
gets past the lift fails there instead of being read as text.

`ZonedTime` is `time` with the offset that Ibis leaves out. No plan holds one:
`plan_json.type_json` refuses it, as it does a UUID (#5651).

A front-end may give a column of a type it doesn't read a `binary` type of its own with
the name the schema gives it (`listed`, ruling 635). The plan and Arrow have it as binary.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

import ibis
import ibis.expr.datatypes as dt

from sverify._unsupported import UnsupportedError


class Enum(dt.String):
    """Text that its engine orders by other than its spelling."""


class ZonedTime(dt.Time):
    """A `TIME WITH TIME ZONE`, which its engine compares by time and offset."""


def _each(t: Any, leaf: Callable[[Any], Any]) -> Any:
    """`t` with `leaf` of every type in it, also inside a nested type."""
    if t.is_array():
        return t.copy(value_type=_each(t.value_type, leaf))
    if t.is_map():
        return t.copy(key_type=_each(t.key_type, leaf), value_type=_each(t.value_type, leaf))
    if t.is_struct():
        fields = [(n, _each(f, leaf)) for n, f in t.items()]
        return dt.Struct.from_tuples(fields, nullable=t.nullable)
    return leaf(t)


def _text(t: Any, kind: type[dt.String]) -> Any:
    return kind(length=t.length, nullable=t.nullable) if t.is_string() else t


def _time(t: Any, kind: type[dt.Time]) -> Any:
    return kind(nullable=t.nullable) if t.is_time() else t


def marked(t: Any) -> Any:
    """`t` with its text marked."""
    return _each(t, lambda x: _text(x, Enum))


def with_offsets(t: Any) -> Any:
    """`t` with its times as `ZonedTime`."""
    return _each(t, lambda x: _time(x, ZonedTime))


def plain(t: Any) -> Any:
    """`t` with its text as sverify and Ibis type it everywhere else."""
    return _each(t, lambda x: _text(x, dt.String))


def ibis_type(t: Any) -> Any:
    """`t` in Ibis's own types, for its mappers."""
    return _each(plain(t), lambda x: _time(x, dt.Time))


def holds_enum(t: Any) -> bool:
    """Whether `t` is marked text, or holds some."""
    return holds(t, lambda x: isinstance(x, Enum))


def holds(t: Any, leaf: Callable[[Any], bool]) -> bool:
    """Whether `leaf` is true of the type `t`, or of one inside a list, map or struct."""
    if t.is_array():
        inner = [t.value_type]
    elif t.is_map():
        inner = [t.key_type, t.value_type]
    elif t.is_struct():
        inner = t.types
    else:
        return leaf(t)
    return any(holds(x, leaf) for x in inner)


def listed(t: Any) -> str | None:
    """The name the schema gives `t`, a type that its SQL front-end doesn't read; None for
    every other type."""
    return getattr(t, "listed", None)


def refuse_unread(output: Mapping[str, Any]) -> None:
    """Refuse to compute a query with an output of a `listed` type. The plan has such a
    column as binary, and its table may hold another type, which no engine is known to
    return unchanged (D67, ruling 635); a clock's value is a placeholder (`_context.bind`).

    Raises:
        UnsupportedError: `output`, the types by column, has one.
    """
    for column, t in output.items():
        if (name := listed(t)) is not None:
            why = (
                f"the query gives column {column} as an output, of type {name}, which sverify "
                "doesn't read, so it can't tell whether a run returns the values unchanged"
            )
            hint = "run the SQL on its own engine, or leave the column out"
            raise UnsupportedError(f"{why}; {hint}", why=why, hint=hint, construct="COLUMN")


def plain_schema(s: ibis.Schema) -> ibis.Schema:
    return ibis.schema({c: plain(t) for c, t in s.items()})
