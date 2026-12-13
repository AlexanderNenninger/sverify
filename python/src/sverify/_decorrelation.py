"""What a correlated scalar subquery may hold to be decorrelated (#3119,
ruling 388): its aggregates, each with its value over no rows, and its keys.
The SQL lift (`sql_lift.parse._decorrelate`) and the Ibis producer
(`ibis_substrait.relations._decorrelated`) both rewrite such a subquery as a
left join with its aggregates grouped by the keys, and both read these rules,
in SQLGlot's terms (the Ibis producer maps its operations and types to them)."""

from __future__ import annotations

import sqlglot.expressions as sge

#: The aggregates a correlated scalar subquery may compute, each with its
#: value over no rows where that is not NULL: a key no inner row has reads it.
AGGREGATES: dict[type, int | None] = {
    sge.Count: 0,
    sge.Sum: None,
    sge.Avg: None,
    sge.Min: None,
    sge.Max: None,
}


def unlifted(why: str) -> str:
    """The message refusing a correlated scalar subquery `why`."""
    return f"a correlated scalar subquery {why} is not supported yet"


def keys_agree(a: sge.DataType | None, b: sge.DataType | None) -> bool:
    """Whether grouping by a key of type `a` and comparing it with `=` to one
    of type `b` agree: one type, or integers and decimals, but not floats
    (-0.0 and 0.0, and integers that round to one double, are `=`)."""
    exact = sge.DataType.INTEGER_TYPES | {sge.DataType.Type.DECIMAL}
    if a is None or b is None or sge.DataType.Type.UNKNOWN in (a.this, b.this):
        return False
    if a.this in sge.DataType.FLOAT_TYPES or b.this in sge.DataType.FLOAT_TYPES:
        return False
    return a.this == b.this or (a.this in exact and b.this in exact)


def key_mismatch(a: sge.DataType | None, b: sge.DataType | None) -> str:
    """Why keys of types `a` and `b` do not decorrelate (`keys_agree`)."""
    return f"a key of {_shown(a)} and {_shown(b)} (keys of one type, not a float, lift)"


def _shown(t: sge.DataType | None) -> str:
    return t.sql() if t is not None else "unknown type"
