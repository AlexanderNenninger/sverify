"""Whether a record without `retention` can say that the sources expired no row of a final bucket
(#6223). One of 0.11 or earlier can't, and a write that goes on from it doesn't claim so. One of
0.12 or later says it: the node had no `arrives_within`, so no bucket was dropped."""

from datetime import UTC, datetime, timedelta

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _

import sverify as sv
from sverify import _meta
from sverify._retention import SinkKept
from sverify.io import DeltaSink, DeltaSource, _common

DAY = datetime(2026, 5, 4, tzinfo=UTC)
# No bucket of a time with a zone is dropped, so that node keeps every one.
ZONES = pytest.mark.parametrize("zone", [UTC, None], ids=["keeps", "drops"])


def _rows(zone, *hours: int) -> pa.Table:
    day = DAY.replace(tzinfo=zone)
    return pa.table({"ts": pa.array([day + timedelta(hours=h) for h in hours])})


def _job(path, zone, *, lateness=True, **more):
    bounds = [_.ts >= datetime(2000, 1, 1, tzinfo=zone), _.ts < datetime(2100, 1, 1, tzinfo=zone)]
    late = [sv.arrives_within("ts", timedelta(hours=2))] if lateness else []

    @sv.transform(requires={"s": [*late, *bounds]})
    def hourly(s):
        out = s.group_by(s.ts.truncate("h").name("hour")).aggregate(n=s.count())
        return out.mutate(**more) if more else out

    return DeltaSource(str(path / "s")).pipe(hourly).write(DeltaSink(str(path / "out")))


def _expired(path):
    record = DeltaSource(str(path / "out")).contract()
    assert record is not None
    return record.retention and record.retention["expired"]


def _append(path, zone, hour: int) -> None:
    write_deltalake(str(path / "s"), _rows(zone, hour), mode="append")


def _resumes(node) -> None:
    (entry,) = node.refresh().nodes
    assert entry.started is not None and entry.started.startswith("resumed from"), entry
    assert entry.write is not None and entry.write.mode == "merge", entry


def _as_0_11(patch) -> None:
    patch.setattr(_common, "_retention", lambda view: None)
    patch.setattr(_meta, "VERSION", "0.11.0")


@ZONES
def test_a_write_onto_an_old_record_keeps_the_count_unknown(zone, tmp_path, monkeypatch):
    write_deltalake(str(tmp_path / "s"), _rows(zone, 0, 5, 9))
    with monkeypatch.context() as patch:
        _as_0_11(patch)
        _job(tmp_path, zone).refresh()
    _append(tmp_path, zone, 10)
    _resumes(_job(tmp_path, zone))
    assert _expired(tmp_path) is None

    # The source loses the first bucket, and another plan computes the node again.
    DeltaTable(str(tmp_path / "s")).delete("ts < '2026-05-04 01:00:00'")
    before = DeltaTable(str(tmp_path / "out")).version()
    with pytest.raises(SinkKept, match="the sources may have expired some of their rows"):
        _job(tmp_path, zone, one=1).refresh()
    assert DeltaTable(str(tmp_path / "out")).version() == before


@ZONES
@pytest.mark.parametrize("row", [True, False], ids=["a row between", "at once"])
def test_a_node_that_gets_its_lateness_later_is_computed_again(zone, row, tmp_path):
    write_deltalake(str(tmp_path / "s"), _rows(zone, 0, 5, 9))
    _job(tmp_path, zone, lateness=False).refresh()
    assert _expired(tmp_path) is None
    if row:
        _append(tmp_path, zone, 10)
        _resumes(_job(tmp_path, zone))
        assert _expired(tmp_path) == 0
    _job(tmp_path, zone, one=1).refresh()
    assert set(DeltaSource(str(tmp_path / "out")).snapshot().table["one"].to_pylist()) == {1}
