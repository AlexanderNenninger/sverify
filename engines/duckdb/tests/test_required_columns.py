"""A NOT NULL column is `required` in the file DuckDB writes for an Iceberg table (#6414)."""

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify_duckdb import database
from sverify_duckdb.sink import copy

VALUES = ["1::BIGINT", "'v'", "1.5::DOUBLE", "2.25::DECIMAL(38, 2)", "TIMESTAMP '2026-01-01'"]
SCHEMA = pa.schema(
    [
        pa.field("a", pa.int64(), nullable=False),
        pa.field("B b", pa.string(), nullable=False),
        pa.field("c", pa.float64(), nullable=False),
        pa.field("d", pa.decimal128(38, 2), nullable=False),
        pa.field("e", pa.timestamp("us"), nullable=False),
        pa.field("free", pa.int64()),
    ]
)
IDS = {name: i for i, name in enumerate(SCHEMA.names, 1)}


@pytest.fixture
def held_a_null():
    """A table of two rows that held one with a NULL in each column."""
    row = ", ".join(VALUES)
    with database.shared_cursor("test_required_columns") as db:
        names = ", ".join(f'"{n}"' for n in SCHEMA.names)
        db.execute(
            f"CREATE TABLE main.held AS SELECT * FROM (VALUES ({row}, 1), ({row}, NULL), "
            f"(NULL, NULL, NULL, NULL, NULL, 3)) v({names})"
        )
        db.execute("DELETE FROM main.held WHERE a IS NULL")
        yield db
        db.execute("DROP TABLE main.held")


def _nullable(path) -> list[str]:
    return [f.name for f in pq.read_schema(path) if f.nullable]


def test_a_table_that_held_a_null_gives_required_columns(held_a_null, tmp_path) -> None:
    path = str(tmp_path / "f.parquet")
    assert copy("SELECT * FROM main.held", path, SCHEMA) == 2
    assert _nullable(path) == SCHEMA.names  # as DuckDB writes it; Delta doesn't mind
    assert copy("SELECT * FROM main.held", path, SCHEMA, IDS) == 2
    assert _nullable(path) == ["free"]
    assert pq.read_table(path)["free"].to_pylist() == [1, None]
    assert [f.metadata[b"PARQUET:field_id"] for f in pq.read_schema(path)] == [
        str(i).encode() for i in IDS.values()
    ]


@pytest.mark.parametrize("nulls", ["a", "a, c"])
def test_a_null_is_written_for_the_caller_to_find(held_a_null, tmp_path, nulls: str) -> None:
    """The caller refuses the file by its footer, so no row may be left out."""
    path = str(tmp_path / "f.parquet")
    sql = (
        f"SELECT * REPLACE ({', '.join(f'NULL AS {c}' for c in nulls.split(', '))}) FROM main.held"
    )
    assert copy(sql, path, SCHEMA, IDS) == 2
    assert pq.read_table(path)["a"].null_count == 2


def test_no_rows(held_a_null, tmp_path) -> None:
    path = str(tmp_path / "f.parquet")
    assert copy("SELECT * FROM main.held WHERE free = 7", path, SCHEMA, IDS) == 0
    assert pq.read_metadata(path).num_rows == 0
