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
    with pytest.raises(
        ValueError, match="differs from the files read before.*missing: amount; new: total"
    ):
        source.latest()
    assert source.snapshot().table.to_pylist() == [{"id": 1, "amount": 10.0}]


def test_a_restart_does_not_take_its_schema_from_a_file_that_sorts_first(tmp_path):
    _write(tmp_path / "z.parquet", id=[1], amount=[10.0])
    _write(tmp_path / "a.parquet", id=[2], other=[1])
    source = from_files(str(tmp_path), name="f")
    with pytest.raises(ValueError, match="differs from the files read before"):
        source.restore([str(tmp_path / "a.parquet"), str(tmp_path / "z.parquet")])


def test_nested_fields_are_compared_too(tmp_path):
    first = pa.table({"id": [1], "s": [{"a": 1, "amount": 1.0}]})
    pq.write_table(first, tmp_path / "b.parquet")
    source = from_files(str(tmp_path), name="f")
    source.snapshot()
    pq.write_table(pa.table({"id": [2], "s": [{"a": 1, "total": 2.0}]}), tmp_path / "c.parquet")
    with pytest.raises(ValueError, match="struct fields missing: amount; new: total"):
        source.latest()


def test_a_double_in_a_file_is_not_rounded_to_the_float_of_the_first_files(tmp_path):
    for schema in (None, pa.schema([("id", pa.int64()), ("x", pa.float32())])):
        d = tmp_path / ("declared" if schema else "inferred")
        d.mkdir()
        _write(d / "b.parquet", id=pa.array([1], pa.int64()), x=pa.array([1.0], pa.float32()))
        source = from_files(str(d), name="f", schema=schema)
        source.snapshot()
        _write(
            d / "c.parquet", id=pa.array([2], pa.int64()), x=pa.array([1 + 2**-30], pa.float64())
        )
        with pytest.raises(ValueError, match="double read as float, which rounds it"):
            source.latest()


def test_a_json_file_that_leaves_out_an_optional_key_is_refused_and_read_with_a_schema(tmp_path):
    (tmp_path / "b.json").write_text('{"id": 1, "note": "a"}\n')
    source = from_files(str(tmp_path), format="json", name="f")
    source.snapshot()
    (tmp_path / "c.json").write_text('{"id": 2}\n')
    with pytest.raises(ValueError, match="missing: note"):
        source.latest()
    schema = pa.schema([("id", pa.int64()), ("note", pa.string())])
    declared = from_files(str(tmp_path), format="json", name="f", schema=schema)
    assert declared.snapshot().table.to_pylist() == [
        {"id": 1, "note": "a"},
        {"id": 2, "note": None},
    ]


@pytest.mark.parametrize("value", ["0.10", "1e3"])
def test_text_for_a_double_column_is_cast_as_before(value):
    source = _Moving(pa.schema([("x", pa.float64())]), pa.table({"x": [value]}))
    assert source.snapshot().table.to_pylist() == [{"x": float(value)}]


def test_a_decimal_for_a_double_column_is_cast_as_before():
    from decimal import Decimal

    batch = pa.table({"x": pa.array([Decimal("12345678901234567.89")])})
    source = _Moving(pa.schema([("x", pa.float64())]), batch)
    assert source.snapshot().table.num_rows == 1


def test_an_audit_gives_the_reader_a_copy_of_the_cursor():
    source = _Moving(None, pa.table({"id": [1]}))
    source.snapshot()
    seen = []
    source.reread = lambda cursor: (
        seen.append(cursor),
        cursor.update(offset=99),
        pa.table({"id": [1]}),
    )[2]
    source._reread(source._st().version)
    assert seen and source._st().cursor == {"offset": 10}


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


def test_a_job_with_a_sink_goes_on_once_the_source_gets_a_schema(tmp_path):
    """Files that differ stop the refresh and write nothing; `schema=` is the way on."""
    pytest.importorskip("deltalake")
    from sverify.io import DeltaSink

    drop = tmp_path / "drop"
    drop.mkdir()
    pq.write_table(
        pa.table({"i": pa.array([1, 2], pa.int64()), "g": pa.array([0, 0], pa.int64())}),
        drop / "a.parquet",
    )

    def job(schema=None):
        source = from_files(str(drop), name="events", schema=schema)
        return source.pipe(lambda e: e.select("i", "g")).write(DeltaSink(str(tmp_path / "out")))

    job().refresh(engine="duckdb")
    pq.write_table(
        pa.table({"i": pa.array([3], pa.int64()), "h": pa.array([1], pa.int64())}),
        drop / "b.parquet",
    )
    with pytest.raises(ValueError, match="differs from the files read before"):
        job().refresh(engine="duckdb")
    schema = pa.schema([("i", pa.int64()), ("g", pa.int64())])
    job(schema).refresh(engine="duckdb")
    from deltalake import DeltaTable

    rows = sorted(
        zip(*DeltaTable(str(tmp_path / "out")).to_pyarrow_table().to_pydict().values(), strict=True)
    )
    assert rows == [(1, 0), (2, 0), (3, None)]


@pytest.mark.parametrize(
    ("format", "text"),
    [("csv", "n,x\n1,0.5\n"), ("json", '{"n": 1, "x": 0.5}\n')],
)
def test_text_files_are_read_into_a_declared_float_column(tmp_path, format, text):
    """Of text, Arrow's guess for a decimal number is a double, so no width is compared."""
    (tmp_path / f"a.{format}").write_text(text)
    schema = pa.schema([("n", pa.int64()), ("x", pa.float32())])
    source = from_files(str(tmp_path), format=format, name="f", schema=schema)
    assert source.snapshot().table.to_pylist() == [{"n": 1, "x": 0.5}]


def test_a_double_in_a_map_is_not_rounded_either_and_a_declared_schema_is_named(tmp_path):
    kind = pa.map_(pa.string(), pa.float64())
    pq.write_table(pa.table({"m": pa.array([[("k", 1 + 2**-30)]], kind)}), tmp_path / "a.parquet")
    schema = pa.schema([("m", pa.map_(pa.string(), pa.float32()))])
    source = from_files(str(tmp_path), name="f", schema=schema)
    with pytest.raises(ValueError, match="declared schema.*double read as float"):
        source.snapshot()
