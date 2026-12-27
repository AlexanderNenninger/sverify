"""What a source accepts of a read must not change its rows without a word: a file whose
columns differ from the source's (#5746), a double rounded to a float (#5747), a cursor
that a failed read moved (#5748)."""

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from sverify.io import Batch, Source, from_files


def _write(path, **columns):
    pq.write_table(pa.table(columns), path)


def test_a_file_that_renames_a_column_is_refused_not_read_as_null(tmp_path):
    _write(tmp_path / "b.parquet", id=[1], amount=[10.0])
    source = from_files(str(tmp_path), name="f")
    assert source.snapshot().table.num_rows == 1
    _write(tmp_path / "c.parquet", id=[2], total=[20.0])
    with pytest.raises(ValueError, match="other columns.*missing: amount; new: total"):
        source.latest()
    assert source.snapshot().table.to_pylist() == [{"id": 1, "amount": 10.0}]


def test_a_restart_does_not_take_its_schema_from_a_file_that_sorts_first(tmp_path):
    _write(tmp_path / "z.parquet", id=[1], amount=[10.0])
    _write(tmp_path / "a.parquet", id=[2], other=[1])
    source = from_files(str(tmp_path), name="f")
    with pytest.raises(ValueError, match="other columns"):
        source.restore([str(tmp_path / "a.parquet"), str(tmp_path / "z.parquet")])


def test_a_declared_schema_reads_files_that_differ(tmp_path):
    _write(tmp_path / "b.parquet", id=[1], amount=[10.0])
    _write(tmp_path / "c.parquet", id=[2], total=[20.0])
    schema = pa.schema([("id", pa.int64()), ("amount", pa.float64())])
    source = from_files(str(tmp_path), name="f", schema=schema)
    assert source.snapshot().table.to_pylist() == [
        {"id": 1, "amount": 10.0},
        {"id": 2, "amount": None},
    ]


class _Moving(Source):
    """A reader that moves the cursor it is given and then raises."""

    def __init__(self, schema, first, second=None):
        super().__init__("m", schema=schema)
        self.batches = [first] if second is None else [first, second]
        self.cursor = {"offset": 10}

    def read(self, since):
        if since is None:
            return Batch(table=self.batches.pop(0), cursor=self.cursor)
        since["offset"] = 20
        raise RuntimeError("boom")


def test_a_failed_read_leaves_the_committed_cursor_as_it_was():
    source = _Moving(None, pa.table({"id": [1]}))
    source.snapshot()
    with pytest.raises(RuntimeError, match="boom"):
        source.latest()
    assert source._st().cursor == {"offset": 10}


def test_a_cursor_the_reader_goes_on_moving_is_not_the_committed_one():
    source = _Moving(None, pa.table({"id": [1]}))
    source.snapshot()
    source.cursor["offset"] = 99
    assert source._st().cursor == {"offset": 10}


def test_a_malformed_first_batch_is_read_again_once_it_is_right():
    schema = pa.schema([("id", pa.int64())])
    source = _Moving(schema, pa.table({"other": [1]}), pa.table({"id": [1]}))
    with pytest.raises(ValueError, match="does not fit"):
        source.snapshot()
    assert source.snapshot().table.to_pylist() == [{"id": 1}]


def test_a_double_that_a_float_cannot_hold_is_refused_not_rounded():
    schema = pa.schema([("x", pa.float32())])
    source = _Moving(schema, pa.table({"x": pa.array([1.0], pa.float32())}))
    source.snapshot()
    source.read = lambda since: Batch(
        table=pa.table({"x": pa.array([1 + 2**-30], pa.float64())}), cursor={"offset": 11}
    )
    with pytest.raises(ValueError, match="does not fit float"):
        source.latest()
