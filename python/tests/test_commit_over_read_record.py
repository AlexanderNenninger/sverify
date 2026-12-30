"""A refresh writes over no record but the one it read before its sources, where another plan
or another `app_id` wrote it (ruling 567, R2, #6772): two versions of a job around a deploy."""

from __future__ import annotations

from typing import Any

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify import nodes
from sverify.errors import ConcurrentWriteError
from sverify.io import DeltaSink, DeltaSource, Sink

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

CDF = {"delta.enableChangeDataFeed": "true"}


class Lake:
    """A source, a chain of two nodes, and the sinks of one format."""

    def __init__(self, path: Any, kind: str) -> None:
        self.path, self.catalog = path, None
        if kind == "iceberg":
            sql = pytest.importorskip("pyiceberg.catalog.sql")
            uri = f"sqlite:///{path}/catalog.db"
            self.catalog = sql.SqlCatalog("c", uri=uri, warehouse=f"file://{path}/warehouse")
            self.catalog.create_namespace("db")
        self.add(1)

    def add(self, *ids: int | None) -> None:
        rows = pa.table({"id": pa.array(ids, pa.int64())})
        write_deltalake(str(self.path / "t"), rows, mode="append", configuration=CDF)

    def sink(self, name: str, app_id: str | None = None) -> Sink:
        if self.catalog is None:
            return DeltaSink(str(self.path / name), app_id=app_id)
        from sverify.io import IcebergSink

        return IcebergSink(self.catalog, f"db.{name}", app_id=app_id)

    def rows(self, name: str = "o") -> list[Any]:
        if self.catalog is None:
            table = DeltaTable(str(self.path / name)).to_pyarrow_table()
        else:
            table = self.catalog.load_table(f"db.{name}").scan().to_arrow()
        return sorted((tuple(r.values()) for r in table.to_pylist()), key=str)

    def job(self, z: int, name: str = "o", app_id: str | None = None, **source: Any) -> Any:
        """Version `z` of the job."""

        @sv.transform(requires={"t": source.pop("rules", [])})
        def step(t):
            return t.mutate(z=z)

        src = DeltaSource(str(self.path / "t"), name="t", **source)
        return step(src).write(self.sink(name, app_id))


@pytest.fixture(params=["delta", "iceberg"])
def lake(request, tmp_path):
    return Lake(tmp_path, request.param)


def meanwhile(monkeypatch: Any, sink: Sink, act: Any) -> None:
    """`act` runs once, when the refresh that writes `sink` has its rows and is about to
    commit."""
    commit = type(sink)._commit

    def around(self):
        if self is sink:
            monkeypatch.setattr(type(sink), "_commit", commit)
            act()
        return commit(self)

    monkeypatch.setattr(type(sink), "_commit", around)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("late", ["new", "old"])
@pytest.mark.parametrize("running", [False, True], ids=["started", "running"])
def test_the_job_that_commits_second_does_not_take_the_table_back(
    lake, monkeypatch, engine, late, running
):
    lake.job(1).refresh(engine=engine)
    z = {"new": 2, "old": 1}
    first, second = lake.job(z["old" if late == "new" else "new"]), lake.job(z[late])
    if running:
        first.refresh(engine=engine)
        second.refresh(engine=engine)

    def act() -> None:
        lake.add(2, None)
        first.refresh(engine=engine)

    lake.add(5)
    meanwhile(monkeypatch, second.sink, act)
    with pytest.raises(ConcurrentWriteError, match="another plan committed"):
        second.refresh(engine=engine)
    other = z["old" if late == "new" else "new"]
    assert lake.rows() == sorted([(i, other) for i in (1, 5, 2, None)], key=str)
    # Called again, it has read that record, and then the sources.
    assert second.refresh(engine=engine).outcome == "ok"
    assert lake.rows() == sorted([(i, z[late]) for i in (1, 5, 2, None)], key=str)
    assert second.refresh(engine=engine).nodes[0].write.mode == "skipped"


@pytest.mark.parametrize("engine", PROFILED)
def test_a_commit_of_the_same_source_version_counts_too(lake, monkeypatch, engine):
    """No source goes back, but the other plan may be the newer one."""
    lake.job(1).refresh(engine=engine)
    old, new = lake.job(1), lake.job(2)
    lake.add(2)
    meanwhile(monkeypatch, new.sink, lambda: lake.job(3).refresh(engine=engine))
    with pytest.raises(ConcurrentWriteError, match="another plan committed"):
        new.refresh(engine=engine)
    assert lake.rows() == [(1, 3), (2, 3)]
    old.refresh(engine=engine)
    assert lake.rows() == [(1, 1), (2, 1)]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("z", [1, 2], ids=["same plan", "another plan"])
def test_a_job_with_another_app_id_counts_too(lake, monkeypatch, engine, z):
    lake.job(1).refresh(engine=engine)
    renamed = lake.job(z, app_id="sverify:renamed")
    old = lake.job(1)

    def act() -> None:
        lake.add(2)
        old.refresh(engine=engine)

    meanwhile(monkeypatch, renamed.sink, act)
    if z == 1:  # tried once more
        assert renamed.refresh(engine=engine).outcome == "ok"
    else:
        with pytest.raises(ConcurrentWriteError, match="another plan committed"):
            renamed.refresh(engine=engine)
        assert lake.rows() == [(1, 1), (2, 1)]
        renamed.refresh(engine=engine)
    assert lake.rows() == [(1, z), (2, z)]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("nth", [1, 2], ids=["before the commit", "after the commit"])
def test_the_other_jobs_quarantine_table_stays(lake, monkeypatch, engine, nth):
    """A refresh writes the table before its commit, and again after it where a row left."""
    rule: dict[str, Any] = {"rules": [_.id < 100], "on_violation": "quarantine"}
    lake.add(100)
    old, new = lake.job(1, **rule), lake.job(2, **rule)
    for leaf in new._leaves():
        leaf.source._forgets = True  # so a row leaves the table only after the commit
    new.refresh(engine=engine)
    DeltaTable(str(lake.path / "t")).delete("id = 100")
    lake.add(101)

    def aside() -> list[str]:
        found = new.quarantine_table._read_quarantine()
        assert found is not None
        return sorted(str(r["row"]) for r in found[0].to_pylist())

    write, calls = nodes._write_quarantine, []

    def around(node, *args):
        if node is new:
            calls.append(len(aside()))
            if len(calls) == nth:
                lake.add(102, 2)
                old.refresh(engine=engine)
        return write(node, *args)

    monkeypatch.setattr(nodes, "_write_quarantine", around)
    if nth == 1:
        with pytest.raises(ConcurrentWriteError, match="another plan committed"):
            new.refresh(engine=engine)
        assert calls == [1]
    else:
        assert new.refresh(engine=engine).outcome == "quarantined"
        assert calls == [1, 2]
    assert ["101" in aside()[0], "102" in aside()[1], len(aside())] == [True, True, 2]
    assert lake.rows() == [(1, 1), (2, 1)]
    new.refresh(engine=engine)
    assert ["101" in aside()[0], "102" in aside()[1], len(aside())] == [True, True, 2]
    assert lake.rows() == [(1, 2), (2, 2)]


@pytest.mark.parametrize("engine", PROFILED)
def test_the_second_node_of_a_chain_does_not_go_back(lake, monkeypatch, engine):
    def chain(z: int) -> Any:
        @sv.transform()
        def total(o):
            return o.group_by("z").aggregate(n=o.count()).mutate(v=z)

        return total(lake.job(1, "first")).write(lake.sink("o"))

    chain(1).refresh(engine=engine)
    old, new = chain(1), chain(2)

    def act() -> None:
        lake.add(2)
        old.refresh(engine=engine)

    meanwhile(monkeypatch, new.sink, act)
    with pytest.raises(ConcurrentWriteError, match="another plan committed"):
        new.refresh(engine=engine)
    assert lake.rows() == [(1, 2, 1)]
    new.refresh(engine=engine)
    assert lake.rows() == [(1, 2, 2)]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_rollback_during_the_refresh(lake, monkeypatch, engine):
    """An Iceberg table then has another record. A Delta one keeps its last, over rows that
    changed since, and is replaced from the versions that the refresh read."""
    job = lake.job(1)
    job.refresh(engine=engine)
    lake.add(2)
    job.refresh(engine=engine)
    new = lake.job(2)

    def act() -> None:
        if lake.catalog is None:
            table = DeltaTable(str(lake.path / "o"))
            table.restore(table.version() - 1)
        else:
            table = lake.catalog.load_table("db.o")
            first = table.history()[0].snapshot_id
            table.manage_snapshots().rollback_to_snapshot(first).commit()
        assert lake.rows() == [(1, 1)]

    meanwhile(monkeypatch, new.sink, act)
    if lake.catalog is None:
        new.refresh(engine=engine)
    else:
        with pytest.raises(ConcurrentWriteError, match="another plan committed"):
            new.refresh(engine=engine)
        assert lake.rows() == [(1, 1)]
        new.refresh(engine=engine)
    assert lake.rows() == [(1, 2), (2, 2)]
