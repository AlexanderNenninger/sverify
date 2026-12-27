"""A record that can't say whether the sources expired rows of final buckets (#6223): a write
that goes on from it doesn't claim that they expired none."""

from datetime import UTC, datetime, timedelta

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from sverify._retention import SinkKept
from sverify.io import DeltaSink, DeltaSource, _common

DAY = datetime(2026, 5, 4, tzinfo=UTC)
BOUNDS = [_.ts >= datetime(2000, 1, 1, tzinfo=UTC), _.ts < datetime(2100, 1, 1, tzinfo=UTC)]


def _rows(*hours: int) -> pa.Table:
    return pa.table({"ts": pa.array([DAY + timedelta(hours=h) for h in hours])})


def _job(path, **more):
    """A node that keeps every bucket: its time has a zone, which no bucket is dropped by."""

    @sv.transform(requires={"s": [sv.arrives_within("ts", timedelta(hours=2)), *BOUNDS]})
    def hourly(s):
        out = s.group_by(s.ts.truncate("h").name("hour")).aggregate(n=s.count())
        return out.mutate(**more) if more else out

    return DeltaSource(str(path / "s")).pipe(hourly).write(DeltaSink(str(path / "out")))


def _recorded(path):
    record = DeltaSource(str(path / "out")).contract()
    assert record is not None
    return record.retention


@pytest.mark.parametrize("old", [True, False], ids=["an old record", "today's record"])
def test_a_write_onto_an_old_record_keeps_the_expiry_unknown(old, tmp_path, monkeypatch):
    write_deltalake(str(tmp_path / "s"), _rows(0, 5, 9))
    with monkeypatch.context() as patch:
        if old:  # as a release before the field `retention` wrote it
            patch.setattr(_common, "_retention", lambda view: None)
        _job(tmp_path).refresh()
    none = {"column": "ts", "final_through": None, "expired": 0}
    assert _recorded(tmp_path) == (None if old else none)

    write_deltalake(str(tmp_path / "s"), _rows(10), mode="append")
    (entry,) = _job(tmp_path).refresh().nodes  # a restarted job
    assert entry.started is not None and entry.started.startswith("resumed from"), entry
    assert entry.write is not None and entry.write.mode == "merge", entry
    assert _recorded(tmp_path) == {**none, "expired": None if old else 0}

    # The source loses the first bucket, and another plan computes the node again.
    DeltaTable(str(tmp_path / "s")).delete("ts < '2026-05-04 01:00:00'")
    before = DeltaTable(str(tmp_path / "out")).version()
    changed = _job(tmp_path, one=1)
    if old:
        with pytest.raises(SinkKept, match="the sources may have expired some of their rows"):
            changed.refresh()
        assert DeltaTable(str(tmp_path / "out")).version() == before
    else:
        changed.refresh()
