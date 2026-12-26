"""The mark of text that has an order of its own: a column declared as an `ENUM`.

Ibis types an `ENUM` as `string`, and a plan holds it as one. Its engine
compares it by its values' positions, and only beside text by spelling
(duckdb-enum-order), so an order over the plan's text is another one (#5377).
`Enum` is `string` with that difference kept. Only the SQL lift reads it, and
refuses an order of it (`_Lift.ordered_by`); a schema that `verify` keeps, or a
user gets, holds `plain` types. Arrow has no such type, so a marked schema that
gets past the lift fails there instead of being read as text.
"""

from __future__ import annotations

from typing import Any

import ibis
import ibis.expr.datatypes as dt


class Enum(dt.String):
    """Text that its engine orders by other than its spelling."""


def _each_text(t: Any, text: type[dt.String]) -> Any:
    """`t` with every string in it, also inside a nested type, as a `text`."""
    if t.is_array():
        return t.copy(value_type=_each_text(t.value_type, text))
    if t.is_map():
        return t.copy(
            key_type=_each_text(t.key_type, text), value_type=_each_text(t.value_type, text)
        )
    if t.is_struct():
        fields = [(n, _each_text(f, text)) for n, f in t.items()]
        return dt.Struct.from_tuples(fields, nullable=t.nullable)
    return text(length=t.length, nullable=t.nullable) if t.is_string() else t


def marked(t: Any) -> Any:
    """`t` with its text marked."""
    return _each_text(t, Enum)


def plain(t: Any) -> Any:
    """`t` as sverify and Ibis type it everywhere else."""
    return _each_text(t, dt.String)


def holds_enum(t: Any) -> bool:
    """Whether `t` is marked text, or holds some."""
    if t.is_array():
        return holds_enum(t.value_type)
    if t.is_map():
        return holds_enum(t.key_type) or holds_enum(t.value_type)
    if t.is_struct():
        return any(map(holds_enum, t.types))
    return isinstance(t, Enum)


def plain_schema(s: ibis.Schema) -> ibis.Schema:
    return ibis.schema({c: plain(t) for c, t in s.items()})
