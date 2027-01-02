"""The columns of an Iceberg table that the installed pyiceberg may read wrong from a data file:
it loses a NULL (`_iceberg_nulls`) or misses a renamed field (`_iceberg_renames`). What reads one
is refused, and a compaction leaves the file as it is (rulings 653 and 657)."""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass

import pyarrow.parquet as pq
from pyiceberg.io.pyarrow import pyarrow_to_schema, schema_to_pyarrow
from pyiceberg.manifest import DataFile, FileFormat
from pyiceberg.table import Table, TableProperties
from pyiceberg.types import NestedField

from sverify._unsupported import UnsupportedError, note_lost
from sverify.conditions import names_in
from sverify.io._iceberg_nulls import FIXES, kept, loses
from sverify.io._iceberg_renames import at_risk, misreads


@dataclass(frozen=True)
class _Look:
    """What a data file has of a column."""

    field: NestedField | None = None
    """The column as the file has it; None where it has none."""
    null: bool = False
    """Whether it may hold a NULL that pyiceberg loses."""
    unknown: str | None = None
    """Why the file can't tell."""


_LOOKED: dict[tuple[str, str | None, str, int], _Look] = {}
"""What `_look` found, by table, name mapping, data file and field id: a file never changes
(R6), but two tables can share one, and the mapping says which of its columns has the id. Only
the files of tables with a column that pyiceberg may read wrong are in it."""


def _look(t: Table, f: DataFile, columns: Mapping[int, bool]) -> dict[int, _Look]:
    """The `columns` of a data file by field id; those marked True may lose a NULL, and are
    searched for one. A column is found as pyiceberg finds it, by its id, or through the table's
    name mapping for a file without ids; a file older than the column has none, and pyiceberg
    gives NULL for it."""
    if f.file_format != FileFormat.PARQUET:
        why = f"is {f.file_format.value}, which sverify can't look into"
        return dict.fromkeys(columns, _Look(unknown=why))
    with t.io.new_input(f.file_path).open() as stream:
        file = pq.ParquetFile(stream)
        try:
            fields = pyarrow_to_schema(file.schema_arrow, t.name_mapping()).fields
        except ValueError:
            why = "has no field ids, and the table no name mapping for them"
            return dict.fromkeys(columns, _Look(unknown=why))
        except Exception as e:  # noqa: BLE001 - of any kind: what can't be read isn't trusted
            why = f"has a schema that pyiceberg can't read ({e})"
            return dict.fromkeys(columns, _Look(unknown=why))
        found = {x.field_id: x for x in fields if x.field_id in columns}
        return {
            i: _Look(x := found.get(i), x is not None and nulls and _holds_null(file, x.name))
            for i, nulls in columns.items()
        }


def _holds_null(file: pq.ParquetFile, name: str) -> bool:
    """Whether the column `name` of a data file holds a NULL that pyiceberg loses. A footer that
    counts no NULL in the leaves of the column rules one out above them; else it is read."""
    meta = file.metadata
    leaves = [
        j for j in range(meta.num_columns) if meta.schema.column(j).path.startswith(f"{name}.")
    ]
    stats = [
        meta.row_group(i).column(j).statistics for i in range(meta.num_row_groups) for j in leaves
    ]
    if all(s is not None and s.has_null_count and s.null_count == 0 for s in stats):
        return False
    return any(
        not kept(batch.column(batch.schema.get_field_index(name)))
        for batch in file.iter_batches(columns=[name])
    )


_NULLS = (
    "reads a NULL list of structs, or a NULL map with struct values, as an empty one "
    f"({FIXES}, not in a release yet), and column {{column!r}} may have one: {{file}} {{why}}"
)
_RENAMES = (
    "reads a field inside a list or map by its name, where that list or map is in another one, so "
    "that a renamed field is NULL or has another field's values (#6578), and in column "
    "{column!r}, {file} {why}"
)


def lost_in(t: Table, files: Iterable[DataFile]) -> Iterator[tuple[str, str, str]]:
    """The columns of `t` that pyiceberg may read wrong from one of `files`, each with the file
    and what it does: a NULL lost (ruling 653), or a renamed field (ruling 657)."""
    table = str(t.metadata.table_uuid), t.properties.get(TableProperties.DEFAULT_NAME_MAPPING)
    nulls = {
        x.field_id: loses(schema_to_pyarrow(x.field_type, include_field_ids=False))
        for x in t.schema().fields
    }
    columns = [x for x in t.schema().fields if nulls[x.field_id] or at_risk(x)]
    for f in files if columns else ():
        new = [x.field_id for x in columns if (*table, f.file_path, x.field_id) not in _LOOKED]
        if new:
            for i, look in _look(t, f, {i: nulls[i] for i in new}).items():
                _LOOKED[*table, f.file_path, i] = look
        for field in columns:
            look = _LOOKED[*table, f.file_path, field.field_id]
            if why := look.unknown:
                what = _NULLS if nulls[field.field_id] else _RENAMES
            elif look.null:
                what = _NULLS
                why = "holds one, perhaps in a row that was deleted or that is left out"
            elif look.field is not None and misreads(look.field, field):
                what, why = _RENAMES, "has other fields or other names for them than the table"
            else:
                continue
            yield field.name, f.file_path, what.format(column=field.name, file=f.file_path, why=why)


def refuse_lost_in(t: Table, files: Iterable[DataFile], where: str | None = None) -> None:
    """Refuse to read the columns of `t` that pyiceberg would read wrong from one of `files`:
    raises for a column that the source's `where` reads (#7129), and for another, raises or
    tells a caller that knows which columns are read (`note_lost`)."""
    said = set()
    filtered = names_in(where)
    for column, _file, what in lost_in(t, files):
        if column in said:
            continue
        said.add(column)
        if filtered is None or column.lower() in filtered:
            raise UnsupportedError(
                f"{'.'.join(t.name())}: the installed pyiceberg {what}. The source's where reads "
                "that column, so it would pass or drop the wrong rows. Leave the column out of "
                "the where, or install a pyiceberg release with the fix once there is one."
            )
        note_lost(
            column,
            f"{'.'.join(t.name())}: the installed pyiceberg {what}. "
            "Install a pyiceberg release with the fix once there is one. Until then, store "
            "a node that selects the other columns, and read that one.",
        )
