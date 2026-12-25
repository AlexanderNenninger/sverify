"""The first read of a source without a declared schema is read once (#5728): data that can be
read only once, a record batch reader or an Arrow stream, gives its rows to the table and its
schema alike, and the cursor moves with the rows."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest

from sverify.io import Batch, Source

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
