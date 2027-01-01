"""The NULL lists and maps that the installed pyiceberg loses (`PI-3`, #5794).

pyiceberg reads and writes rows through one projection, which rebuilds a list whose elements
are structs, and a map whose values are, without its NULLs: a NULL becomes an empty one.
Fixed upstream for lists (apache/iceberg-python#4065) and maps (#4118), in no release yet.
Until then sverify refuses what would lose one (ruling 653). It asks the installed pyiceberg,
not its version (`loses`), so a release with both fixes ends the refusal;
`test_the_pinned_pyiceberg_loses_nulls` then fails, and this module is removed, with its uses."""

import functools
from typing import Any

import pyarrow as pa
from pyiceberg.io.pyarrow import (
    _pyarrow_to_schema_without_ids,
    _to_requested_schema,
)
from pyiceberg.schema import assign_fresh_schema_ids

from sverify._unsupported import UnsupportedError
from sverify._weighted import _call

FIXES = "apache/iceberg-python#4065 for lists, #4118 for maps"


def _is_list(t: pa.DataType) -> bool:
    return pa.types.is_list(t) or pa.types.is_large_list(t) or pa.types.is_fixed_size_list(t)


def _keys(t: pa.DataType, n: int) -> list[Any]:
    """`n` different values of type `t`."""
    numbers = pa.array(range(n), pa.int32())
    for given in (numbers, numbers.cast(pa.int64()), numbers.cast(pa.string())):
        try:
            return given.cast(t).to_pylist()
        except pa.ArrowException:
            continue
    raise TypeError(f"no sample of {t}")


def _sample(t: pa.DataType) -> list[Any]:
    """Values of type `t` that have a NULL at each list, map and struct in it, beside an empty
    one and one that is filled."""
    if pa.types.is_struct(t):
        parts = [_sample(f.type) for f in t]
        rows = range(max(map(len, parts), default=0))
        names = [f.name for f in t]
        filled = [dict(zip(names, (p[i % len(p)] for p in parts), strict=True)) for i in rows]
        return [None, *filled]
    if pa.types.is_map(t):
        items = _sample(t.item_type)
        return [None, [], list(zip(_keys(t.key_type, len(items)), items, strict=True))]
    if pa.types.is_fixed_size_list(t):
        return [None, [None] * t.list_size]
    if _is_list(t):
        return [None, [], _sample(t.value_type)]
    return [None]


def same_values(a: pa.Array, b: pa.Array) -> bool:
    """Whether two arrays hold the same values, a NaN being itself. Arrow's `equals` says
    otherwise of a NaN, and of two types that differ in the width of their offsets."""
    if len(a) != len(b) or not a.is_null().equals(b.is_null()):
        return False
    a, b = a.drop_null(), b.drop_null()
    if pa.types.is_struct(a.type):
        parts = zip(a.flatten(), b.flatten(), strict=True)
        return all(same_values(x, y) for x, y in parts)
    if pa.types.is_map(a.type):
        a, b = (x.cast(pa.list_(pa.struct([*_entry(x.type)]))) for x in (a, b))
    if _is_list(a.type):
        lengths = [_call("list_value_length", x).cast(pa.int64()) for x in (a, b)]
        return lengths[0].equals(lengths[1]) and same_values(a.flatten(), b.flatten())
    b = b.cast(a.type)
    if pa.types.is_floating(a.type):
        nan = _call("is_nan", a)
        if not nan.equals(_call("is_nan", b)):
            return False
        a, b = (_call("if_else", nan, pa.scalar(0, a.type), x) for x in (a, b))
    return a.equals(b)


def _entry(t: pa.MapType) -> tuple[pa.Field, pa.Field]:
    return pa.field("key", t.key_type), pa.field("value", t.item_type)


def kept(column: pa.Array) -> bool:
    """Whether pyiceberg's projection gives the values of `column` back as they are; not where
    it raises."""
    given = pa.record_batch({"c": column})
    try:
        schema = assign_fresh_schema_ids(
            _pyarrow_to_schema_without_ids(given.schema, downcast_ns_timestamp_to_us=True)
        )
        got = _to_requested_schema(schema, schema, given, downcast_ns_timestamp_to_us=True)
        return same_values(column, got.column(0))
    except Exception:  # noqa: BLE001 - of any kind: what can't be asked isn't trusted
        return False


@functools.lru_cache(maxsize=256)
def loses(t: pa.DataType) -> bool:
    """Whether the installed pyiceberg loses a NULL in a column of type `t`, or can't be asked."""
    if not pa.types.is_nested(t):
        return False
    try:
        return not kept(pa.array(_sample(t), t))
    except Exception:  # noqa: BLE001 - no sample of the type
        return True


def _chunks(column: pa.ChunkedArray | pa.Array) -> list[pa.Array]:
    return column.chunks if isinstance(column, pa.ChunkedArray) else [column]


def refuse_lost(rows: pa.Table, where: str) -> None:
    """Refuse rows that pyiceberg would write, or find by a delete, as others (R7)."""
    for f in rows.schema:
        if loses(f.type) and not all(map(kept, _chunks(rows.column(f.name)))):
            raise UnsupportedError(
                f"{where}: the installed pyiceberg would store other values in column {f.name!r} "
                f"({f.type}) than the node computes: it makes a NULL list of structs, or a NULL "
                f"map with struct values, an empty one ({FIXES}, not in a release yet). Nothing "
                "was written. Filter such rows out in the query, or write the node to a "
                "DeltaSink, which keeps the NULL."
            )
