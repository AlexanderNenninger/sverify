"""Two jobs that refresh one node on the same source versions (#5217): the second
skips its write, and its own rows may differ from the stored ones in a double
`SUM`, which each engine adds in an order of its own."""

from __future__ import annotations

from dataclasses import replace

import pyarrow as pa
import pytest

import sverify as sv

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake
from ibis import _

from sverify.io import DeltaSink, DeltaSource

REQUIRES = [_.x.between(-1e17, 1e17), sv.max_rows(1000)]


@sv.transform(requires={"t": REQUIRES})
def tops(t):
    """The MAX keeps the SUM from the store's exact state, and with the filters
    every column is nullable, so no NOT NULL check of the table stops a wrong row."""
    return t.group_by("g").aggregate(s=t.x.sum(where=t.keep > 0), top=t.x.max(where=t.keep > 0))


class Backwards(DeltaSource):
    """The same table, its rows read last to first, as another job's threads may."""

    def _native(self, version=None):
        return None

    def snapshot(self, version=None):
        snap = super().snapshot(version)
        rows = snap.table
        return replace(snap, table=rows.take(list(reversed(range(rows.num_rows)))))


def _put(tmp_path, rows):
    table = pa.table(
        {
            "g": pa.array([g for g, _x in rows], pa.int64()),
            "x": pa.array([x for _g, x in rows], pa.float64()),
            "keep": pa.array([1] * len(rows), pa.int64()),
        }
    )
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(str(tmp_path / "t"), table, mode="append", configuration=feed)


def _job(tmp_path, source=DeltaSource):
    return tops(source(str(tmp_path / "t"), name="t")).write(DeltaSink(str(tmp_path / "out")))


def _rows(tmp_path):
    rows = DeltaTable(str(tmp_path / "out")).to_pyarrow_table().to_pylist()
    return sorted((r["g"], r["s"], r["top"]) for r in rows)


def _race(tmp_path, monkeypatch, second):
    """`second` computes its rows, then another job commits the same epoch first."""
    commit, raced = DeltaSink._commit, []

    def racing(self):
        if not raced:
            raced.append(True)
            _job(tmp_path).refresh()
        return commit(self)

    monkeypatch.setattr(DeltaSink, "_commit", racing)
    write = second.refresh().nodes[0].write
    monkeypatch.setattr(DeltaSink, "_commit", commit)
    assert write is not None and write.mode == "skipped"


def test_a_skipped_job_does_not_take_another_jobs_rows_for_its_own(tmp_path, monkeypatch):
    _put(tmp_path, [(1, 1.0), (1, 1e16), (1, -1e16), (2, 5.0)])
    late = _job(tmp_path, Backwards)
    _race(tmp_path, monkeypatch, late)
    first = _rows(tmp_path)
    assert late._stage is not None
    assert first != sorted(late._stage.view.rows()), "the two jobs must differ in a sum"

    _put(tmp_path, [(1, 2.0), (3, 7.0)])
    late.refresh()
    assert [g for g, *_ in _rows(tmp_path)] == [1, 2, 3]
    assert _rows(tmp_path) == sorted(late._stage.view.rows())
    late.refresh(audit=True)


def test_a_skipped_job_with_the_same_rows_goes_on_with_changes(tmp_path, monkeypatch):
    _put(tmp_path, [(1, 1.0), (2, 5.0)])
    late = _job(tmp_path)
    _race(tmp_path, monkeypatch, late)
    _put(tmp_path, [(1, 2.0)])
    write = late.refresh().nodes[0].write
    assert write is not None and write.mode != "overwrite"
    assert _rows(tmp_path) == [(1, 3.0, 2.0), (2, 5.0, 5.0)]
