"""A refresh of several nodes reads one state of a source, whatever another job
brings a stored node they share to in the meantime (#5927)."""

from __future__ import annotations

import pyarrow as pa
import pytest

import sverify as sv
from sverify.errors import ConcurrentWriteError

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake

from sverify.io import DeltaSink, DeltaSource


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

    def __init__(self, path):
        self.path = path
        self.add(1)
        self.source = DeltaSource(str(path / "t"), name="t")
        self.shared = copy(self.source).write(self.sink("shared"))

    def add(self, i: int) -> None:
        write_deltalake(str(self.path / "t"), pa.table({"id": [i]}), mode="append")

    def sink(self, name: str) -> DeltaSink:
        return DeltaSink(str(self.path / name), name=name)

    def rows(self, name: str) -> list[dict]:
        return DeltaTable(str(self.path / name)).to_pyarrow_table().to_pylist()

    def other_job(self, i: int) -> None:
        """Another job sees a new row of t first, and brings `shared` to it."""
        self.add(i)
        copy(DeltaSource(str(self.path / "t"), name="t")).write(self.sink("shared")).refresh()


@pytest.fixture
def lake(tmp_path):
    return Lake(tmp_path)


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
    with pytest.raises(ConcurrentWriteError, match="shared.*from other versions of its sources"):
        node.refresh()
    assert lake.rows("missing") == []
    node.refresh()
    assert lake.rows("missing") == []
    assert len(lake.rows("shared")) == 4


def test_a_chain_goes_on_with_the_other_jobs_rows(lake, meanwhile):
    """Nothing here reads t beside `shared`, so the newer rows are as good."""
    node = count(lake.shared).write(lake.sink("through"))
    node.refresh()
    meanwhile("after", times=2)
    lake.add(2)
    node.refresh()
    assert lake.rows("through") == [{"n": 3}]
