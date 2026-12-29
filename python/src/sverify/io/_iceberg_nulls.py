"""The NULL lists and maps that the installed pyiceberg loses (`PI-3`, #5794).

pyiceberg reads and writes rows through one projection, which rebuilds a list whose elements
are structs, and a map whose values are, without its NULLs: a NULL becomes an empty one.
Fixed upstream for lists (apache/iceberg-python#4065) and maps (#4118), in no release yet.
Until then sverify refuses what would lose one (ruling 653). It asks the installed pyiceberg,
not its version (`loses`), so a release with both fixes ends the refusal;
`test_the_pinned_pyiceberg_loses_nulls` then fails, and this module goes, with its uses."""

import functools
from collections.abc import Iterable
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
from pyiceberg.io.pyarrow import (
    _pyarrow_to_schema_without_ids,
    _to_requested_schema,
    pyarrow_to_schema,
    schema_to_pyarrow,
)
from pyiceberg.manifest import DataFile, FileFormat
from pyiceberg.schema import assign_fresh_schema_ids
from pyiceberg.table import Table, TableProperties

from sverify._unsupported import UnsupportedError, note_lost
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


def _same(a: pa.Array, b: pa.Array) -> bool:
    """Whether two arrays hold the same values, a NaN being itself. Arrow's `equals` says
    otherwise of a NaN, and of two types that differ in the width of their offsets."""
    if len(a) != len(b) or not a.is_null().equals(b.is_null()):
        return False
    a, b = a.drop_null(), b.drop_null()
    if pa.types.is_struct(a.type):
        parts = zip(a.flatten(), b.flatten(), strict=True)
        return all(_same(x, y) for x, y in parts)
    if pa.types.is_map(a.type):
        a, b = (x.cast(pa.list_(pa.struct([*_entry(x.type)]))) for x in (a, b))
    if _is_list(a.type):
        lengths = [_call("list_value_length", x).cast(pa.int64()) for x in (a, b)]
        return lengths[0].equals(lengths[1]) and _same(a.flatten(), b.flatten())
    b = b.cast(a.type)
    if pa.types.is_floating(a.type):
        nan = _call("is_nan", a)
        if not nan.equals(_call("is_nan", b)):
            return False
        a, b = (_call("if_else", nan, pa.scalar(0, a.type), x) for x in (a, b))
    return a.equals(b)


def _entry(t: pa.MapType) -> tuple[pa.Field, pa.Field]:
    return pa.field("key", t.key_type), pa.field("value", t.item_type)


def _kept(column: pa.Array) -> bool:
    """Whether pyiceberg's projection gives the values of `column` back as they are; not where
    it raises."""
    given = pa.record_batch({"c": column})
    try:
        schema = assign_fresh_schema_ids(
            _pyarrow_to_schema_without_ids(given.schema, downcast_ns_timestamp_to_us=True)
        )
        got = _to_requested_schema(schema, schema, given, downcast_ns_timestamp_to_us=True)
        return _same(column, got.column(0))
    except Exception:  # noqa: BLE001 - of any kind: what can't be asked isn't trusted
        return False


@functools.lru_cache(maxsize=256)
def loses(t: pa.DataType) -> bool:
    """Whether the installed pyiceberg loses a NULL in a column of type `t`, or can't be asked."""
    if not pa.types.is_nested(t):
        return False
    try:
        return not _kept(pa.array(_sample(t), t))
    except Exception:  # noqa: BLE001 - no sample of the type
        return True


def _chunks(column: pa.ChunkedArray | pa.Array) -> list[pa.Array]:
    return column.chunks if isinstance(column, pa.ChunkedArray) else [column]


def refuse_lost(rows: pa.Table, where: str) -> None:
    """Refuse rows that pyiceberg would write, or find by a delete, as others (R7)."""
    for f in rows.schema:
        if loses(f.type) and not all(map(_kept, _chunks(rows.column(f.name)))):
            raise UnsupportedError(
                f"{where}: the installed pyiceberg would store other values in column {f.name!r} "
                f"({f.type}) than the node computes: it makes a NULL list of structs, or a NULL "
                f"map with struct values, an empty one ({FIXES}, not in a release yet). Nothing "
                "was written. Filter such rows out in the query, or write the node to a "
                "DeltaSink, which keeps the NULL."
            )


_LOOKED: dict[tuple[str, str | None, str, int], str | None] = {}
"""What `_look` found, by table, name mapping, data file and field id: a file never changes
(R6), but two tables can share one, and the mapping says which of its columns has the id. Only
the files of tables with such a column are in it."""


def _look(t: Table, f: DataFile, field_id: int) -> str | None:
    """Why pyiceberg may read the column `field_id` of a data file wrong, or None where it
    reads it right. The column is found as pyiceberg finds it, by its id, or through the
    table's name mapping for a file without ids; a file older than the column has none, and
    pyiceberg gives NULL for it. A footer that counts no NULL in the leaves of the column rules
    one out above them; else the column is read."""
    if f.file_format != FileFormat.PARQUET:
        return f"is {f.file_format.value}, which sverify can't look into"
    with t.io.new_input(f.file_path).open() as stream:
        file = pq.ParquetFile(stream)
        try:
            fields = pyarrow_to_schema(file.schema_arrow, t.name_mapping()).fields
        except ValueError:
            return "has no field ids, and the table no name mapping for them"
        name = next((x.name for x in fields if x.field_id == field_id), None)
        if name is None:
            return None
        meta = file.metadata
        leaves = [
            j for j in range(meta.num_columns) if meta.schema.column(j).path.startswith(f"{name}.")
        ]
        stats = [
            meta.row_group(i).column(j).statistics
            for i in range(meta.num_row_groups)
            for j in leaves
        ]
        if all(s is not None and s.has_null_count and s.null_count == 0 for s in stats):
            return None
        for batch in file.iter_batches(columns=[name]):
            if not _kept(batch.column(batch.schema.get_field_index(name))):
                return "holds one, perhaps in a row that was deleted or that is left out"
    return None


def refuse_lost_in(t: Table, files: Iterable[DataFile]) -> None:
    """Refuse to read the columns of `t` in which pyiceberg would lose a NULL that one of
    `files` holds: raises, or tells a caller that knows which columns are read (`note_lost`)."""
    files = list(files)
    table = str(t.metadata.table_uuid), t.properties.get(TableProperties.DEFAULT_NAME_MAPPING)
    for field in t.schema().fields:
        if not loses(schema_to_pyarrow(field.field_type, include_field_ids=False)):
            continue
        for f in files:
            key = (*table, f.file_path, field.field_id)
            if key not in _LOOKED:
                _LOOKED[key] = _look(t, f, field.field_id)
            if (why := _LOOKED[key]) is not None:
                note_lost(
                    field.name,
                    f"{'.'.join(t.name())}: the installed pyiceberg reads a NULL list of structs, "
                    f"or a NULL map with struct values, as an empty one ({FIXES}, not in a "
                    f"release yet), and column {field.name!r} may have one: {f.file_path} {why}. "
                    "Install a pyiceberg release with the fix once there is one. Until then, store "
                    "a node that selects the other columns, and read that one. A `distinct()` in "
                    "Ibis reads every column of the table: without this one, write it as SQL's "
                    "SELECT DISTINCT, or as a `group_by` with a count.",
                )
                break
