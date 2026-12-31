"""A stored table goes on under another directory name or `app_id`, with the rows
its sources got since (#6207)."""

from __future__ import annotations

import shutil
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake

from sverify.io import DeltaSink, DeltaSource, IcebergSink, Source, from_files, from_query
from sverify.nodes import SinkKept

SCHEMA = pa.schema([("id", pa.int64())])


@sv.transform()
def kept(t):
    return t.filter(t.id > 0).select("id")


@sv.transform()
def counted(t):
    return t.group_by(p=t.id % 1).aggregate(n=t.count())


class Lake:
    def __init__(self, path, kind: str, table_format: str):
        self.path, self.kind, self.ids = path, kind, []
        self.catalog: Any = None
        (path / "in").mkdir()
        if table_format == "iceberg":
            sql = pytest.importorskip("pyiceberg.catalog.sql")
            db = f"sqlite:///{path}/catalog.db"
            self.catalog = sql.SqlCatalog("test", uri=db, warehouse=f"file://{path}/warehouse")
            self.catalog.create_namespace("db")

    def add(self, *ids: int) -> None:
        self.ids += ids
        pq.write_table(self.table(ids), self.path / "in" / f"{ids[0]}.parquet")

    def table(self, ids: Iterable[int]) -> pa.Table:
        return pa.table({"id": list(ids)}, SCHEMA)

    def source(self) -> Source:
        """t, as a job opens it when it starts."""
        if self.kind == "from_files":
            return from_files(str(self.path / "in"), name="t")

        def query(since: Any) -> pa.Table:
            return self.table(i for i in self.ids if since is None or i > since)

        return from_query(query, cursor_on="id", name="t", schema=SCHEMA)

    def job(self, node: Any, name: str, app_id: str | None = None) -> Any:
        sink = (
            DeltaSink(str(self.path / name), app_id=app_id)
            if self.catalog is None
            else IcebergSink(self.catalog, f"db.{name}", app_id=app_id)
        )
        return node(self.source()).write(sink)

    def move(self, old: str, new: str) -> None:
        if self.catalog is None:
            shutil.move(self.path / old, self.path / new)
        else:
            self.catalog.rename_table(f"db.{old}", f"db.{new}")

    def rows(self, name: str) -> list[dict]:
        if self.catalog is None:
            rows = DeltaTable(str(self.path / name)).to_pyarrow_table()
        else:
            rows = self.catalog.load_table(f"db.{name}").scan().to_arrow()
        return sorted(rows.to_pylist(), key=lambda r: r.get("id", 0))


@pytest.fixture(params=["delta", "iceberg"])
def table_format(request):
    return request.param


@pytest.fixture(params=["from_query", "from_files"])
def lake(tmp_path, request, table_format):
    return Lake(tmp_path, request.param, table_format)


def _want(node: Any, n: int) -> list[dict]:
    """The rows of `node` over the ids 1 to `n`."""
    return [{"id": i} for i in range(1, n + 1)] if node is kept else [{"p": 0, "n": n}]


@pytest.mark.parametrize("change", ["moved", "another app_id"])
@pytest.mark.parametrize("node", [kept, counted], ids=["projection", "grouped"])
def test_the_new_rows_arrive(lake, node, change):
    lake.add(1, 2, 3)
    lake.job(node, "out").refresh()
    name, app_id = ("moved", None) if change == "moved" else ("out", "sverify:renamed")
    if change == "moved":
        lake.move("out", "moved")
    lake.add(4)
    job = lake.job(node, name, app_id)
    assert job.refresh().nodes[0].started.startswith("resumed from")
    assert lake.rows(name) == _want(node, 4)
    lake.add(5)
    job.refresh(audit=True)
    assert lake.rows(name) == _want(node, 5)
    lake.add(6)
    lake.job(node, name, app_id).refresh(audit=True)
    assert lake.rows(name) == _want(node, 6)


@pytest.mark.parametrize("node", [kept, counted], ids=["projection", "grouped"])
def test_an_app_id_that_comes_back_goes_on_from_the_last_record(lake, node):
    """Not from its own, which is older than the rows."""
    for i, app_id in enumerate([None, "sverify:renamed", None, "sverify:renamed"], 1):
        lake.add(i)
        lake.job(node, "out", app_id).refresh(audit=True)
        assert lake.rows("out") == _want(node, i)


def test_a_delta_sinks_contract_is_of_the_rows_in_the_table(tmp_path):
    """#5834: with this sink's own epoch, also where another `app_id` wrote last."""
    lake = Lake(tmp_path, "from_query", "delta")
    first, other = (lake.job(kept, "out", f"sverify:{a}") for a in "ab")
    for i, job in enumerate([first, first, other], 1):
        lake.add(i)
        job.refresh()
    mine, theirs = first.sink.contract(), other.sink.contract()
    assert mine is not None and theirs is not None
    assert (mine.sources, mine.epoch) == (theirs.sources, 2)
    assert first.sink.contract(first.sink.source().latest()) == theirs
    # The table has this job's state, so it writes nothing.
    assert first.refresh(audit=True).nodes[-1].write.mode == "skipped"
    assert lake.rows("out") == _want(kept, 3)


@pytest.mark.parametrize("engine", PROFILED)
def test_final_buckets_of_another_app_stay(tmp_path, engine):
    """The table's last record says which hours are final. This app's own, which a
    fix of #5834 took instead, may have them open still: their delete would go on."""
    samples, day = str(tmp_path / "samples"), datetime(2026, 11, 3)

    class Samples(Lake):
        def source(self) -> Any:
            return DeltaSource(samples, name="t")

    lake = Samples(tmp_path, "samples", "delta")

    def add(hour: int) -> None:
        ts = pa.array([day + timedelta(hours=hour)], pa.timestamp("us"))
        write_deltalake(samples, pa.table({"ts": ts}), mode="append")

    times = [_.ts >= datetime(2000, 1, 1), _.ts < datetime(2100, 1, 1)]

    @sv.transform(requires={"t": [sv.arrives_within("ts", timedelta(hours=1)), *times]})
    def hourly(t):
        return t.group_by(b=t.ts.truncate("h")).aggregate(n=t.count())

    add(1)
    jobs = [lake.job(hourly, "out", f"sverify:{a}") for a in "ab"]
    for job, hour in zip([*jobs, *jobs], [5, None, 9, None], strict=True):
        job.refresh(engine=engine)
        if hour is not None:
            add(hour)
    DeltaTable(samples).delete("ts < timestamp'2026-11-03 09:00:00'")
    for job in jobs:
        job.refresh(engine=engine)
        assert sorted(r["b"].hour for r in lake.rows("out")) == [1, 5, 9]


def test_rows_that_the_source_no_longer_returns_stay(tmp_path, table_format):
    lake = Lake(tmp_path, "from_query", table_format)
    lake.add(1, 2, 3)
    lake.job(kept, "out").refresh()
    lake.move("out", "moved")
    lake.ids = [3]
    lake.add(4)
    lake.job(kept, "moved").refresh()
    assert lake.rows("moved") == _want(kept, 4)


@pytest.mark.parametrize("change", ["moved", "another app_id"])
def test_a_changed_node_does_not_replace_rows_that_only_a_moved_sink_has(
    tmp_path, table_format, change
):
    """The guard (`nodes._may_replace`) reads the last record, whoever wrote it."""

    @sv.transform()
    def changed(t):
        return t.filter(t.id > -1).select("id")

    lake = Lake(tmp_path, "from_query", table_format)
    lake.add(1, 2, 3)
    lake.job(kept, "out").refresh()
    name, app_id = ("moved", None) if change == "moved" else ("out", "sverify:renamed")
    if change == "moved":
        lake.move("out", "moved")
    lake.ids = [3]
    lake.add(4)
    for _again in range(2):
        with pytest.raises(SinkKept, match="holds 2 row"):
            lake.job(changed, name, app_id).refresh()
        assert lake.rows(name) == _want(kept, 3)
    lake.ids = [1, 2, 3, 4]
    lake.job(changed, name, app_id).refresh()
    assert lake.rows(name) == _want(kept, 4)
