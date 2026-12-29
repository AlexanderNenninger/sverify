"""The nested fields that the installed pyiceberg reads wrong after a rename (`PI-4`, #6578).

pyiceberg finds the fields of a data file by their ids, except inside a list or map that is
itself in a list or map, or in the key of a map with a plain value: those it casts by name. A
renamed field is then NULL, or has the values of the field that had its name before. sverify
refuses what reads one, by the file's schema and not its values (ruling 657). It asks the
installed pyiceberg, not its version (`misreads`), so a release with a fix ends the refusal;
`test_the_pinned_pyiceberg_misreads_a_rename` then fails, and this module goes, with its uses."""

import functools
from collections.abc import Callable, Iterable, Mapping
from decimal import Decimal

import pyarrow as pa
from pyiceberg.io.pyarrow import _to_requested_schema, schema_to_pyarrow
from pyiceberg.schema import Schema, index_by_id, prune_columns
from pyiceberg.types import (
    IcebergType,
    ListType,
    MapType,
    NestedField,
    PrimitiveType,
    StructType,
)

from sverify.io._iceberg_nulls import same_values


def _arrow(t: IcebergType) -> pa.DataType:
    return schema_to_pyarrow(t, include_field_ids=False)


def _two(t: pa.DataType) -> pa.Array:
    """Two different values of type `t`, neither NULL."""
    if isinstance(t, pa.BaseExtensionType):
        return pa.ExtensionArray.from_storage(t, _two(t.storage_type))
    if pa.types.is_decimal(t):
        return pa.array([Decimal((0, (i,), -t.scale)) for i in (0, 1)], t)
    if pa.types.is_fixed_size_binary(t):
        return pa.array([bytes([i]) * t.byte_width for i in (0, 1)], t)
    numbers = pa.array([0, 1], pa.int32())
    for given in (numbers, numbers.cast(pa.int64()), numbers.cast(pa.string())):
        try:
            return given.cast(t)
        except pa.ArrowException:
            continue
    raise TypeError(f"no sample of {t}")


def _values(fields: Mapping[int, NestedField]) -> dict[int, pa.Array]:
    """A column of values for each primitive field of `fields`, by id, none NULL. Each is its
    type's second value in one row, where every other field has its first: so no two fields
    have the same column, not even two booleans."""
    leaves = [i for i, f in fields.items() if isinstance(f.field_type, PrimitiveType)]
    rows = range(len(leaves))
    return {
        i: _two(_arrow(fields[i].field_type)).take(pa.array([int(r == k) for r in rows]))
        for k, i in enumerate(leaves)
    }


def _column(
    f: NestedField, values: Mapping[int, pa.Array], known: Mapping[int, object]
) -> pa.Array:
    """The field `f` with, in each field inside it, the values of its id: what a right reader
    gives for a file whose fields `known` has. One that the file lacks is its default, or NULL.
    Each list and map has one element."""
    n = len(next(iter(values.values())))
    t, arrow = f.field_type, _arrow(f.field_type)
    if f.field_id not in known:
        return pa.repeat(pa.scalar(f.initial_default, arrow), n)
    if isinstance(t, StructType):
        parts = [_column(x, values, known) for x in t.fields]
        return pa.StructArray.from_arrays(parts, fields=[*arrow])
    ends = pa.array(range(n + 1), pa.int32())
    if isinstance(t, ListType):
        element = _column(t.element_field, values, known)
        return pa.LargeListArray.from_arrays(ends.cast(pa.int64()), element, arrow)
    if isinstance(t, MapType):
        parts = [_column(x, values, known) for x in (t.key_field, t.value_field)]
        return pa.MapArray.from_arrays(ends, *parts, arrow)
    return values[f.field_id].cast(arrow)


@functools.lru_cache(maxsize=1024)
def misreads(had: NestedField, want: NestedField) -> bool:
    """Whether the installed pyiceberg reads the column `had` of a data file otherwise than by
    its field ids, as the table's column `want`; also where it can't be asked."""
    if had.field_type == want.field_type:
        return False
    try:
        fields = index_by_id(Schema(had))
        values, asked = _values(fields), Schema(want)
        # As `ArrowScan` picks a file's fields: a list or map comes with what is inside it.
        lists = (ListType, MapType)
        ids = {i for i in asked.field_ids if not isinstance(asked.find_type(i), lists)}
        file = prune_columns(Schema(had), ids, select_full_types=False)
        given = pa.record_batch({had.name: _column(had, values, fields)})
        got = _to_requested_schema(asked, file, given, downcast_ns_timestamp_to_us=True)
        return not same_values(_column(want, values, fields), got.column(0))
    except Exception:  # noqa: BLE001 - of any kind: what can't be asked isn't trusted
        return True


def _named(t: IcebergType, names: Callable[[StructType], Iterable[str]]) -> IcebergType:
    """`t` with the names that `names` gives for the fields of each struct in it, and the same
    ids."""
    if isinstance(t, StructType):
        inside = zip(t.fields, names(t), strict=True)
        return StructType(
            *(
                NestedField(f.field_id, n, _named(f.field_type, names), required=f.required)
                for f, n in inside
            )
        )
    if isinstance(t, ListType):
        element = _named(t.element_type, names)
        return ListType(t.element_id, element, element_required=t.element_required)
    if isinstance(t, MapType):
        key, value = _named(t.key_type, names), _named(t.value_type, names)
        return MapType(t.key_id, key, t.value_id, value, value_required=t.value_required)
    return t


def _fresh(t: StructType) -> list[str]:
    """A name for each field that no field of `t` has."""
    longest = max((len(f.name) for f in t.fields), default=0)
    return [f"{i}".rjust(longest + 1, "_") for i in range(len(t.fields))]


def _turned(t: StructType) -> list[str]:
    """The names of the fields of `t`, each at the next field."""
    return [f.name for f in (*t.fields[1:], *t.fields[:1])]


@functools.lru_cache(maxsize=256)
def at_risk(column: NestedField) -> bool:
    """Whether the installed pyiceberg misreads `column` from a file where the fields inside it
    have fresh names, or each other's: a reader by name finds none, or another's. Also where it
    can't be asked. Only then is a data file's schema looked at. This assumes that whether
    pyiceberg goes by name depends on how the column's lists, maps and structs nest, and not on
    the file."""
    if isinstance(column.field_type, PrimitiveType):
        return False
    try:
        olds = [_named(column.field_type, names) for names in (_fresh, _turned)]
    except Exception:  # noqa: BLE001 - of any kind: what can't be asked isn't trusted
        return True
    return any(misreads(NestedField(column.field_id, column.name, old), column) for old in olds)
