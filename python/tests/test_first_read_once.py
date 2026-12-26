"""The first read of a source without a declared schema is read once (#5728): data that can be
read only once, a record batch reader or an Arrow stream, gives its rows to the table and its
schema alike, and the cursor moves with the rows."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify.errors import AuditError
from sverify.io import Batch, DeltaSink, Source, from_frame

pytest.importorskip("deltalake")
import deltalake  # noqa: E402

ROWS = pa.table({"i": pa.array(range(1, 101), pa.int64())})


def _reader() -> pa.RecordBatchReader:
    return pa.RecordBatchReader.from_batches(ROWS.schema, ROWS.to_batches(max_chunksize=30))


class _Stream:
    """An Arrow stream (`__arrow_c_stream__`) that a consumer uses up, as a database cursor's is."""

    def __init__(self) -> None:
        self._reader: pa.RecordBatchReader | None = _reader()

    def __arrow_c_stream__(self, requested_schema: Any = None) -> Any:
        assert self._reader is not None, "the stream was read twice"
        reader, self._reader = self._reader, None
        return reader.__arrow_c_stream__(requested_schema)


class Once(Source):
    def __init__(self, make: Any, **kw: Any) -> None:
        super().__init__("once", **kw)
        self._make = make

    def read(self, since: Any) -> Batch | None:
        return Batch(table=self._make(), cursor=100) if since is None else None


@pytest.mark.parametrize("make", [_reader, _Stream], ids=["reader", "arrow stream"])
def test_the_first_batch_is_read_once(make: Any) -> None:
    got = Once(make).snapshot()
    assert got.table.num_rows == 100 and got.table["i"].to_pylist() == list(range(1, 101))


@pytest.mark.parametrize("make", [_reader, _Stream], ids=["reader", "arrow stream"])
def test_a_declared_schema_reads_it_once_too(make: Any) -> None:
    got = Once(make, schema=ROWS.schema).snapshot()
    assert got.table.num_rows == 100


def _rows(a: int, b: int) -> pa.Table:
    return pa.table({"i": pa.array(range(a, b), pa.int64())})


def _read(a: int, b: int) -> pa.RecordBatchReader:
    t = _rows(a, b)
    return pa.RecordBatchReader.from_batches(t.schema, t.to_batches(max_chunksize=30))


@sv.transform(ensures=[_.i > 0], requires={"t": [_.i > 0]})
def keep(t: Any) -> Any:
    return t.select("i")


def _ids(path: Path) -> list[int]:
    return sorted(deltalake.DeltaTable(str(path)).to_pyarrow_table()["i"].to_pylist())


def test_from_frame_reads_a_reader_once(tmp_path: Path) -> None:
    """`from_frame` hands `fn()`'s value on as it is: a reader meets the fault there too. The
    sink holds the rows after the build's refresh, a second one and a restart."""
    out = tmp_path / "out"
    upto = [101]

    def node() -> Any:
        return from_frame(lambda: _read(1, upto[0]), name="t").pipe(keep).write(DeltaSink(str(out)))

    node().refresh()
    assert _ids(out) == list(range(1, 101))
    upto[0] = 111
    node().refresh()  # a restart: a new source object, the same sink
    assert _ids(out) == list(range(1, 111))
    n = node()
    n.refresh()
    n.refresh()
    assert _ids(out) == list(range(1, 111))


class Restoring(Source):
    """A source whose restart takes its table from `restore`, which returns a reader."""

    def __init__(self, upto: list[int]) -> None:
        super().__init__("t")
        self.upto = upto

    def read(self, since: Any) -> Batch | None:
        if since is None:
            return Batch(table=_read(1, 101), cursor=100)
        return (
            Batch(table=_rows(101, self.upto[0]), cursor=self.upto[0] - 1)
            if (self.upto[0] - 1 > since)
            else None
        )

    def restore(self, cursor: Any) -> Any:
        return _read(1, cursor + 1)

    def reread(self, cursor: Any) -> Any:
        return _read(1, cursor + 1)


def test_restore_and_reread_may_return_a_reader(tmp_path: Path) -> None:
    out = tmp_path / "out"
    upto = [101]

    def node() -> Any:
        return Restoring(upto).pipe(keep).write(DeltaSink(str(out)))

    node().refresh()
    assert _ids(out) == list(range(1, 101))
    upto[0] = 111
    node().refresh(audit=True)  # a restart: restored from a reader, then audited
    assert _ids(out) == list(range(1, 111))


def test_an_audit_finds_a_table_stored_without_its_first_batch(tmp_path: Path) -> None:
    """What the fault left: a sink whose first batch is missing and whose cursor moved on. The
    first audited refresh after a restart compares it with the restored table."""
    out = tmp_path / "out"

    class Lost(Restoring):
        def read(self, since: Any) -> Batch | None:
            if since is None:  # the rows the old schema inference used up
                return Batch(table=_rows(1, 1), cursor=100)
            return None

    Lost([101]).pipe(keep).write(DeltaSink(str(out))).refresh()
    assert _ids(out) == []
    with pytest.raises(AuditError):
        Restoring([101]).pipe(keep).write(DeltaSink(str(out))).refresh(audit=True)
