"""Casts of rows to a source's or a view's schema (`to_schema`).

Internal: not part of sverify's public API. It needs only pyarrow and imports nothing of
sverify's, so that each layer can use it.
"""

from __future__ import annotations

import pyarrow as pa
import pyarrow.compute as pc


def _is_list(t: pa.DataType) -> bool:
    return pa.types.is_list(t) or pa.types.is_large_list(t)


def times_in_micros(t: pa.DataType) -> pa.DataType:
    """`t` with its times of day in nanoseconds in microseconds, nested ones too, and `t`'s own
    fields otherwise."""
    if pa.types.is_time64(t):
        return pa.time64("us")
    if pa.types.is_struct(t):
        return pa.struct([f.with_type(times_in_micros(f.type)) for f in t])
    if pa.types.is_map(t):
        key, item = (f.with_type(times_in_micros(f.type)) for f in (t.key_field, t.item_field))
        return pa.map_(key, item, t.keys_sorted)
    if _is_list(t) or pa.types.is_fixed_size_list(t):
        held = t.value_field.with_type(times_in_micros(t.value_type))
        if pa.types.is_fixed_size_list(t):
            return pa.list_(held, t.list_size)
        return pa.large_list(held) if pa.types.is_large_list(t) else pa.list_(held)
    return t


def to_schema(table: pa.Table, schema: pa.Schema) -> pa.Table:
    """`table` cast to `schema`: every cast of rows to a source's or a view's schema.

    An engine marks the fields of a NULL struct NULL too, and Arrow's cast then refuses a
    field that the schema says is NOT NULL (#6614). Such a field has no value, so it stays
    unmarked here, as pyarrow builds it. A NULL in a NOT NULL field of a struct that is
    there still raises `pa.ArrowInvalid`."""
    try:
        return table.cast(schema)
    except pa.ArrowInvalid:
        if not any(_requires(f.type) for f in schema):
            raise
    rows = table.cast(pa.schema([f.with_type(_nullable(f.type)) for f in schema]))
    columns = [
        pa.chunked_array([_unmarked(c, f) for c in rows.column(i).chunks], f.type)
        for i, f in enumerate(schema)
    ]
    return pa.Table.from_arrays(columns, schema=schema)


def _parts(t: pa.DataType) -> list[pa.Field]:
    """The fields inside `t`, but for a map's keys, which are never NULL."""
    if pa.types.is_struct(t):
        return [*t]
    if _is_list(t):
        return [t.value_field]
    return [t.item_field] if pa.types.is_map(t) else []


def _requires(t: pa.DataType) -> bool:
    """Whether something inside `t` is NOT NULL."""
    return any(not f.nullable or _requires(f.type) for f in _parts(t))


def _nullable(t: pa.DataType) -> pa.DataType:
    """`t` with everything inside it nullable, but for a map's keys."""
    parts = [f.with_type(_nullable(f.type)).with_nullable(True) for f in _parts(t)]
    if pa.types.is_struct(t):
        return pa.struct(parts)
    if _is_list(t):
        return pa.large_list(parts[0]) if pa.types.is_large_list(t) else pa.list_(parts[0])
    return pa.map_(t.key_field, parts[0]) if pa.types.is_map(t) else t


def _unmarked(a: pa.Array, f: pa.Field) -> pa.Array:
    """The values `a` of the field `f`, whose type they have but for `_nullable`, in its own
    type. Where `f` is NOT NULL, a NULL in `a` lies under one of a struct around it."""
    t, marked = f.type, a.null_count > 0
    if not _requires(t) and (f.nullable or not marked):
        return a
    mask = a.is_null() if f.nullable and marked else None
    if pa.types.is_struct(t) and t.num_fields:
        parts = a.flatten()  # a NULL struct's fields are NULL in it
        _refuse_nulls(t, parts, a.null_count)
        fields = [_unmarked(x, g) for x, g in zip(parts, t, strict=True)]
        return pa.StructArray.from_arrays(fields, fields=[*t], mask=mask)
    if pa.types.is_map(t):
        entry = pa.struct([t.key_field, t.item_field])
        a = a.cast(pa.list_(_nullable(entry)))
    elif _is_list(t):
        entry = t.value_type
    elif pa.types.is_dictionary(t) or pa.types.is_nested(t):
        return a  # keeps its marks, which Arrow allows
    else:
        return pa.Array.from_buffers(t, len(a), [None, *a.buffers()[1:]], 0, a.offset)
    held = a.flatten()  # without what lies under a NULL list
    lengths = pc.call_function("list_value_length", [a]).fill_null(0)
    ends = pc.call_function("cumulative_sum", [lengths.cast(pa.int64())])
    offsets = pa.concat_arrays([pa.array([0], pa.int64()), ends])
    if pa.types.is_map(t):
        held = _unmarked(held, pa.field("entry", entry, nullable=False))
        keys, items = held.field(0), held.field(1)
        return pa.MapArray.from_arrays(offsets.cast(pa.int32()), keys, items, t, mask=mask)
    _refuse_nulls(t, [held], 0)
    held = _unmarked(held, t.value_field)
    if pa.types.is_large_list(t):
        return pa.LargeListArray.from_arrays(offsets, held, t, mask=mask)
    return pa.ListArray.from_arrays(offsets.cast(pa.int32()), held, t, mask=mask)


def _refuse_nulls(t: pa.DataType, parts: list[pa.Array], above: int) -> None:
    """Raise where a NOT NULL field in `parts`, those of `t`, has more NULLs than the
    `above` that come from the value around it."""
    for f, x in zip(_parts(t), parts, strict=True):
        if not f.nullable and x.null_count > above:
            raise pa.ArrowInvalid(f"the field {f.name!r} of {t} is NOT NULL and holds a NULL")
