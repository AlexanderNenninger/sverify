"""A stored node moves, and the nodes that read it are computed again from what
its new table holds (#5249, ruling 525). No stored row goes without a word:
the report counts those that the result lacks, and where a node upstream may
have lost what they came from, the refresh stops."""

import warnings
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from sverify._retention import SinkKept
from sverify._unsupported import SverifyWarning
from sverify.io import Changes, DeltaSink, DeltaSource, Sink, StaticSource, from_query

T0 = datetime(2026, 11, 3)
CDF = {"delta.enableChangeDataFeed": "true"}
MOVES = ["another name", "another folder", "moved away"]


def at(hours) -> pa.Table:
    return pa.table({"ts": pa.array([T0 + timedelta(hours=h) for h in hours], pa.timestamp("us"))})


def by_hour(samples):
    return samples.group_by(samples.ts.truncate("h").name("hour")).aggregate(n=samples.count())


late = sv.transform(requires={"samples": [sv.arrives_within("ts", timedelta(hours=2))]})(by_hour)


@sv.transform()
def busy(inner):
    return inner.filter(inner.n > 0)


def hours(path) -> list[int]:
    rows = DeltaTable(str(path)).to_pyarrow_table().to_pylist()
    return sorted(r["hour"].hour for r in rows)


def _source(tmp_path, *, expired=True):
    """Hours 0 to 5, of which the source then deletes two."""
    path = str(tmp_path / "samples")
    write_deltalake(path, at(range(6)), configuration=CDF)

    def expire():
        if expired:
            DeltaTable(path).delete(f"ts < '{T0 + timedelta(hours=2)}'")

    return path, expire


def _move(tmp_path, how) -> str:
    """Where `inner` goes; "moved away" keeps its place."""
    if how == "moved away":
        (tmp_path / "inner").rename(tmp_path / "inner_old")
        return "inner"
    return "inner2" if how == "another name" else "new/inner"


def _job(tmp_path, inner="inner", node=late, outer: Any = None, mid=None):
    """`node` over the samples in `inner`, `busy` over it, in `mid` or `outer`."""
    samples = DeltaSource(str(tmp_path / "samples"), name="samples")
    stored = samples.pipe(node).write(DeltaSink(str(tmp_path / inner)))
    if mid is not None:
        stored = stored.pipe(busy).write(DeltaSink(str(tmp_path / mid)))
    return stored.pipe(busy).write(outer or DeltaSink(str(tmp_path / "outer")))


@pytest.mark.parametrize("how", MOVES)
def test_the_node_after_a_moved_one_keeps_its_rows(tmp_path, how):
    _, expire = _source(tmp_path)
    _job(tmp_path).refresh()
    expire()
    _job(tmp_path).refresh()
    inner = _move(tmp_path, how)
    for _again in range(2):
        with pytest.raises(SinkKept, match=r"holds 2 row\(s\) that the node's result") as e:
            _job(tmp_path, inner).refresh()
        assert "new sink" in str(e.value) and "The nodes that read it" in str(e.value)
        assert e.value.rows is not None
        assert sorted(t.hour for t in e.value.rows["hour"].to_pylist()) == [0, 1]
        assert (hours(tmp_path / inner), hours(tmp_path / "outer")) == ([2, 3, 4, 5], [*range(6)])
    # The way on that the message names.
    _job(tmp_path, inner, outer=DeltaSink(str(tmp_path / "outer2"))).refresh()
    assert hours(tmp_path / "outer2") == [2, 3, 4, 5]


def test_a_chain_of_three_stops_at_each_node(tmp_path):
    """`mid` stops and gets a new sink, as told. Its record names no final
    bucket, and `outer` stops too."""
    _, expire = _source(tmp_path)
    _job(tmp_path, mid="mid").refresh()
    expire()
    _job(tmp_path, mid="mid").refresh()
    with pytest.raises(SinkKept, match="mid"):
        _job(tmp_path, "inner2", mid="mid").refresh()
    with pytest.raises(SinkKept, match="outer"):
        _job(tmp_path, "inner2", mid="mid2").refresh()
    assert hours(tmp_path / "mid") == hours(tmp_path / "outer") == [*range(6)]


@pytest.mark.parametrize("expired", [True, False])
def test_a_node_after_one_that_loses_nothing_is_replaced(tmp_path, expired):
    """`inner` drops no bucket, and its Delta source forgets nothing: rows
    that `outer` had and the result lacks are the source's own deletes. The
    report counts them, and a warning says so only where there are some."""
    _, expire = _source(tmp_path, expired=expired)
    _job(tmp_path, node=by_hour).refresh()
    expire()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        entry = _job(tmp_path, "inner2", node=by_hour).refresh()["outer"]
    said = [str(w.message) for w in caught if issubclass(w.category, SverifyWarning)]
    lacking = 2 if expired else 0
    assert f"6 row(s) before, {lacking} of them not in the result" in str(entry.started)
    assert len(said) == (1 if expired else 0), said
    assert hours(tmp_path / "outer") == [*range(2 if expired else 0, 6)]


def test_a_node_after_one_over_a_table_in_memory_is_replaced(tmp_path):
    """Its versions start over with each process: no loss of rows."""

    def job(table, inner):
        stored = StaticSource(table, name="samples").pipe(by_hour)
        stored = stored.write(DeltaSink(str(tmp_path / inner)))
        return stored.pipe(busy).write(DeltaSink(str(tmp_path / "outer")))

    job(at(range(6)), "inner").refresh()
    with pytest.warns(SverifyWarning, match="6 row.s. before, 2 of them not in the result"):
        job(at(range(2, 6)), "inner2").refresh()
    assert hours(tmp_path / "outer") == [2, 3, 4, 5]


def test_a_table_in_memory_may_change_at_each_restart_without_a_word(tmp_path):
    def job(table):
        return (
            StaticSource(table, name="samples")
            .pipe(by_hour)
            .write(DeltaSink(str(tmp_path / "out")))
        )

    source = StaticSource(at(range(6)), name="samples")
    node = source.pipe(by_hour).write(DeltaSink(str(tmp_path / "out")))
    node.refresh()
    source.apply(Changes(inserts=at([7])))
    node.refresh()
    with warnings.catch_warnings():
        warnings.simplefilter("error", SverifyWarning)
        job(at([3])).refresh()
    assert hours(tmp_path / "out") == [3]


def test_an_iceberg_sink_after_a_moved_node_keeps_its_rows(tmp_path):
    pytest.importorskip("pyiceberg")
    from pyiceberg.catalog.sql import SqlCatalog

    from sverify.io import IcebergSink

    where = f"file://{Path(tmp_path) / 'w'}"
    cat = SqlCatalog("t", uri=f"sqlite:///{tmp_path / 'c.db'}", warehouse=where)
    cat.create_namespace("db")

    def rows():
        return cat.load_table("db.outer").scan().to_arrow().num_rows

    _, expire = _source(tmp_path)
    _job(tmp_path, outer=IcebergSink(cat, "db.outer")).refresh()
    expire()
    _job(tmp_path, outer=IcebergSink(cat, "db.outer")).refresh()
    with pytest.raises(SinkKept, match=r"holds 2 row\(s\)"):
        _job(tmp_path, "inner2", outer=IcebergSink(cat, "db.outer")).refresh()
    assert rows() == 6


class Unread(Sink):
    """A sink whose record can be read and whose rows can't."""

    def __init__(self, held: dict[str, Any]):
        super().__init__("outer")
        self.held = held

    def contract(self, version=None):
        return self.held.get("record")

    def write(self, change):
        self.held["record"] = change.contract


def test_a_sink_that_cannot_be_read_says_that_nothing_was_compared(tmp_path):
    _, expire = _source(tmp_path)
    held: dict[str, Any] = {}
    _job(tmp_path, outer=Unread(held)).refresh()
    expire()
    with pytest.warns(SverifyWarning, match="can't be read back, so they weren't compared"):
        entry = _job(tmp_path, "new/inner", outer=Unread(held)).refresh()["outer"]
    assert "weren't compared" in str(entry.started)


def test_a_node_computed_again_counts_what_its_own_source_forgot(tmp_path):
    """Two nodes of one source, refreshed one by one: after a restart the
    second one's record is of another read, so it is computed again, and the
    rows purged since leave its sink. The report counts them (#5412)."""
    ks = list(range(1, 11))

    def job():
        def since(c):
            return pa.table({"k": pa.array([k for k in ks if c is None or k > c], pa.int64())})

        source = from_query(since, cursor_on="k", name="events")
        node = source.pipe(lambda e: e.select("k"))
        return [node.write(DeltaSink(str(tmp_path / n))) for n in "ab"]

    first, second = job()
    first.refresh()
    second.refresh()
    ks.append(11)
    second.refresh()
    del ks[:5]
    ks.append(12)
    first, second = job()
    first.refresh()
    with pytest.warns(SverifyWarning, match="11 row.s. before, 5 of them not in the result"):
        started = str(second.refresh().nodes[0].started)
    assert "it was stored from another read of events" in started
    assert "11 row(s) before, 5 of them not in the result" in started
