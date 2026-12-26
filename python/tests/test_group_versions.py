"""A refresh of several nodes reads one state of a source, whatever another job
brings a stored node they share to in the meantime (#5927)."""

from __future__ import annotations

import random

import pyarrow as pa
import pytest

import sverify as sv
from sverify.errors import ConcurrentWriteError

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake

from sverify.io import DeltaSink, DeltaSource, from_query

SCHEMA = pa.schema([("id", pa.int64())])


@sv.transform()
def copy(t):
    return t.select("id")


@sv.transform()
def count(t):
    return t.aggregate(n=t.count())


@sv.transform()
def missing(t, s):
    return t.anti_join(s, "id").union(s.anti_join(t, "id")).select("id")


class Lake:
    """Source t, `shared` as its stored copy, and the job under test."""

    def __init__(self, path, kind: str):
        self.path, self.kind = path, kind
        self.ids: list[int] = []
        self.add(1)
        self.source = self.read()
        self.shared = copy(self.source).write(self.sink("shared"))

    def read(self):
        """t, as each job opens it. Jobs number their reads of a query each for itself."""
        if self.kind == "delta":
            return DeltaSource(str(self.path / "t"), name="t")

        def query(since):
            return pa.table({"id": [i for i in self.ids if since is None or i > since]}, SCHEMA)

        return from_query(query, cursor_on="id", name="t", schema=SCHEMA)

    def add(self, i: int) -> None:
        self.ids.append(i)
        write_deltalake(str(self.path / "t"), pa.table({"id": [i]}), mode="append")

    def sink(self, name: str) -> DeltaSink:
        return DeltaSink(str(self.path / name), name=name)

    def rows(self, name: str) -> list[dict]:
        return DeltaTable(str(self.path / name)).to_pyarrow_table().to_pylist()

    def other_job(self, i: int) -> None:
        """Another job sees a new row of t first, and brings `shared` to it."""
        self.add(i)
        copy(self.read()).write(self.sink("shared")).refresh()


@pytest.fixture
def lake(tmp_path, request):
    return Lake(tmp_path, getattr(request, "param", "delta"))


either_source = pytest.mark.parametrize("lake", ["delta", "from_query"], indirect=True)


@pytest.fixture
def meanwhile(lake, monkeypatch):
    """Runs the other job around the next `times` commits of `shared` here."""

    def patch(when: str, times: int = 1) -> None:
        commit, new = DeltaSink._commit, iter(range(10, 10 + times))

        def around(self):
            i = next(new, None) if self is lake.shared.sink else None
            if when == "before" and i is not None:
                lake.other_job(i)
            out = commit(self)
            if when == "after" and i is not None:
                lake.other_job(i)
            return out

        monkeypatch.setattr(DeltaSink, "_commit", around)

    return patch


@either_source
@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("first", ["the stored node's reader", "the source's reader"])
def test_two_nodes_of_a_group_agree(lake, meanwhile, when, first):
    readers = [
        count(lake.shared).write(lake.sink("through")),
        count(lake.source).write(lake.sink("straight")),
    ]
    group = sv.group(*(readers if first == "the stored node's reader" else reversed(readers)))
    group.refresh()
    lake.add(2)
    meanwhile(when)
    group.refresh()
    assert lake.rows("through") == lake.rows("straight") == [{"n": 3}]


@either_source
@pytest.mark.parametrize("when", ["before", "after"])
def test_a_node_that_reads_both_sees_one_state(lake, meanwhile, when):
    node = missing(lake.source, lake.shared).write(lake.sink("missing"))
    node.refresh()
    lake.add(2)
    meanwhile(when)
    node.refresh()
    assert lake.rows("missing") == []


def test_a_job_that_always_comes_between_stops_the_refresh(lake, meanwhile):
    node = missing(lake.source, lake.shared).write(lake.sink("missing"))
    node.refresh()
    meanwhile("after", times=2)
    lake.add(2)
    with pytest.raises(
        ConcurrentWriteError, match="stored node shared.*No node that reads shared was written"
    ):
        node.refresh()
    assert lake.rows("missing") == []
    node.refresh()
    assert lake.rows("missing") == []
    assert len(lake.rows("shared")) == 4


def test_another_plan_in_the_shared_table_stops_the_refresh(lake, monkeypatch):
    """As after a deploy: this job may be the older one, so it doesn't try again."""
    node = missing(lake.source, lake.shared).write(lake.sink("missing"))
    node.refresh()
    commit = DeltaSink._commit

    @sv.transform()
    def deployed(t):
        return t.filter(t.id > 1).select("id")

    def around(self):
        out = commit(self)
        if self is lake.shared.sink:
            deployed(lake.read()).write(lake.sink("shared")).refresh()
        return out

    monkeypatch.setattr(DeltaSink, "_commit", around)
    lake.add(2)
    with pytest.raises(ConcurrentWriteError, match="another plan committed.*newer plan"):
        node.refresh()
    assert lake.rows("missing") == []
    assert lake.rows("shared") == [{"id": 2}]


def test_a_chain_goes_on_with_the_other_jobs_rows(lake, meanwhile):
    """Nothing here reads t beside `shared`, so the newer rows are as good."""
    node = count(lake.shared).write(lake.sink("through"))
    node.refresh()
    meanwhile("after", times=2)
    lake.add(2)
    node.refresh()
    assert lake.rows("through") == [{"n": 3}]


def test_no_mixed_result_whenever_another_job_comes(lake, monkeypatch):
    """Two jobs in a random order, at a fixed seed."""
    at, commit, ids = random.Random(5927), DeltaSink._commit, iter(range(2, 1000))

    def around(self):
        ours = self is lake.shared.sink
        if ours and at.random() < 0.3:
            lake.other_job(next(ids))
        out = commit(self)
        if ours and at.random() < 0.3:
            lake.other_job(next(ids))
        return out

    monkeypatch.setattr(DeltaSink, "_commit", around)
    group = sv.group(
        count(lake.shared).write(lake.sink("through")),
        count(lake.source).write(lake.sink("straight")),
        missing(lake.source, lake.shared).write(lake.sink("missing")),
    )
    ended = {"ran": 0, "stopped": 0}
    for _ in range(12):
        lake.add(next(ids))
        try:
            group.refresh()
        except ConcurrentWriteError:
            ended["stopped"] += 1
            continue
        ended["ran"] += 1
        assert lake.rows("through") == lake.rows("straight")
        assert lake.rows("missing") == []
    assert min(ended.values()) > 0
