"""A writer other than sverify commits to a stored node's table during a refresh, before
the node that reads it (#6272, ruling 620's amendment A)."""

from __future__ import annotations

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import ConcurrentWriteError
from sverify.io import DeltaSink, DeltaSource, IcebergSink

pytest.importorskip("pyiceberg")

from pyiceberg.catalog.sql import SqlCatalog

SCHEMA = pa.schema([("id", pa.int64()), ("v", pa.int64())])


def table(*ids):
    return pa.table({"id": ids, "v": [i % 7 for i in ids]}, schema=SCHEMA)


@sv.transform()
def stored(t):
    return t.filter(t.id > 0)


@sv.transform()
def reading(big):
    return big.filter(big.v < 1000)


class Lake:
    """A source, `big` as its stored copy, and `out`, which reads `big`."""

    def __init__(self, path, kind):
        self.path, self.kind = path, kind
        if kind == "iceberg":
            uri = f"sqlite:///{path}/catalog.db"
            self.catalog = SqlCatalog("c", uri=uri, warehouse=f"file://{path}/wh")
            self.catalog.create_namespace("db")
        self.arrive(1, 2)
        self.big = self.job()
        self.out = reading(self.big).write(self.sink("out"))

    def arrive(self, *ids):
        feed = {"delta.enableChangeDataFeed": "true"}
        write_deltalake(f"{self.path}/t", table(*ids), mode="append", configuration=feed)

    def job(self):
        return stored(DeltaSource(f"{self.path}/t", name="t")).write(self.sink("big"))

    def sink(self, name):
        if self.kind == "delta":
            return DeltaSink(f"{self.path}/{name}", name=name)
        return IcebergSink(self.catalog, f"db.{name}", name=name)

    def ids(self, name):
        if self.kind == "delta":
            rows = DeltaTable(f"{self.path}/{name}").to_pyarrow_table()
        else:
            rows = self.catalog.load_table(f"db.{name}").scan().to_arrow()
        return sorted(rows["id"].to_pylist())

    def other(self, what):
        """What a writer that isn't sverify does to `big`."""
        if self.kind == "delta":
            big = DeltaTable(f"{self.path}/big")
            if what == "append":
                write_deltalake(big, table(99), mode="append")
            elif what == "delete":
                big.delete("id = 1")
            else:
                big.optimize.compact()
        else:
            big = self.catalog.load_table("db.big")
            if what == "append":
                big.append(table(99).cast(big.schema().as_arrow()))
            else:
                big.delete("id = 1")


@pytest.fixture(params=["delta", "iceberg"])
def lake(tmp_path, request):
    return Lake(tmp_path, request.param)


@pytest.fixture
def after_big(lake, monkeypatch):
    """Runs `then` right after the next commit of `big` here, or skip."""

    def patch(then):
        kind = type(lake.big.sink)
        commit, todo = kind._commit, [then]

        def around(self):
            out = commit(self)
            if self is lake.big.sink and todo:
                todo.pop()()
            return out

        monkeypatch.setattr(kind, "_commit", around)

    return patch


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("what", ["append", "delete"])
@pytest.mark.parametrize("big", ["created", "changed", "unchanged"])
def test_the_reading_node_leaves_a_foreign_change_out(lake, after_big, big, what, engine):
    if big == "changed":
        lake.out.refresh(engine=engine)
        lake.arrive(3)
    elif big == "unchanged":
        lake.big.refresh(engine=engine)
    want = [1, 2, 3] if big == "changed" else [1, 2]
    after_big(lambda: lake.other(what))
    read = lake.out.refresh(engine=engine).nodes[-1].write.contract.sources["big"]
    assert lake.ids("out") == want
    # The record names the version read: the one before the foreign commit.
    assert read < lake.big.sink.source().latest()
    lake.arrive(4)
    lake.out.refresh(engine=engine)
    assert lake.ids("out") == lake.ids("big") == [*want, 4]


def test_another_jobs_commit_after_it_hides_no_foreign_change(lake, after_big):
    """The other job's rows may hold the foreign ones too, and nothing says whether."""
    lake.out.refresh()
    lake.arrive(3)

    def then():
        lake.other("append")
        lake.arrive(4)
        lake.job().refresh()

    after_big(then)
    lake.out.refresh()
    assert lake.ids("out") == [1, 2, 3]
    lake.out.refresh()
    assert lake.ids("out") == lake.ids("big") == [1, 2, 3, 4]


def test_another_jobs_commits_alone_are_read(lake, after_big):
    """Two jobs over a plain chain (ruling 620, R5)."""
    lake.out.refresh()
    lake.arrive(3)

    def then():
        for i in (4, 5):
            lake.arrive(i)
            lake.job().refresh()

    after_big(then)
    lake.out.refresh()
    assert lake.ids("out") == [1, 2, 3, 4, 5]


def test_a_node_beside_the_sources_reads_the_own_version(lake, after_big):
    """The foreign change comes with another job's commit, and stops nothing (#5927)."""

    @sv.transform()
    def missing(t, big):
        return t.anti_join(big, "id").union(big.anti_join(t, "id"))

    source = lake.big.upstream._leaves()[0]
    both = missing(source, lake.big).write(lake.sink("both"))
    both.refresh()
    lake.arrive(3)

    def then():
        lake.other("append")
        lake.arrive(4)
        lake.job().refresh()

    after_big(then)
    both.refresh()
    assert lake.ids("both") == []


@pytest.mark.parametrize("lake", ["delta"], indirect=True)
def test_a_compaction_in_between_is_no_change(lake, after_big):
    for i in (3, 4):
        lake.out.refresh()
        lake.arrive(i)
    after_big(lambda: lake.other("compact"))
    read = lake.out.refresh().nodes[-1].write.contract.sources["big"]
    assert read == lake.big.sink.source().latest()
    assert lake.ids("out") == [1, 2, 3, 4]


@pytest.mark.parametrize("lake", ["delta"], indirect=True)
def test_an_own_version_that_is_gone_is_tried_once_more(lake, after_big):
    lake.out.refresh()
    lake.arrive(3)

    def gone():
        big = DeltaTable(f"{lake.path}/big")
        big.update({"v": "v + 1"})
        big.vacuum(retention_hours=0, dry_run=False, enforce_retention_duration=False)

    after_big(gone)
    lake.out.refresh()
    assert lake.ids("out") == lake.ids("big") == [1, 2, 3]
    rows = DeltaTable(f"{lake.path}/out").to_pyarrow_table().to_pylist()
    assert sorted(r["v"] for r in rows) == [1, 2, 3]


@pytest.mark.parametrize("lake", ["delta"], indirect=True)
def test_an_own_version_that_is_gone_twice_stops_the_refresh(lake, monkeypatch):
    lake.out.refresh()
    lake.arrive(3)
    commit = DeltaSink._commit

    def around(self):
        out = commit(self)
        if self is lake.big.sink:
            big = DeltaTable(f"{lake.path}/big")
            big.update({"v": "v + 1"})
            big.vacuum(retention_hours=0, dry_run=False, enforce_retention_duration=False)
        return out

    with monkeypatch.context() as m:
        m.setattr(DeltaSink, "_commit", around)
        with pytest.raises(ConcurrentWriteError, match="stored node big.*can't be read any more"):
            lake.out.refresh()
    assert lake.ids("out") == [1, 2]
    lake.out.refresh()
    assert lake.ids("out") == lake.ids("big") == [1, 2, 3]
