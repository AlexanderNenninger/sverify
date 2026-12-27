"""A stored node goes on from its record although its transform takes a table that
the query doesn't read (#6227)."""

from __future__ import annotations

import shutil
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from sverify.conditions import PreconditionError
from sverify.nodes import SinkKept
from sverify.report import PostconditionError

pytest.importorskip("deltalake")

from deltalake import DeltaTable, write_deltalake

from sverify.io import DeltaSink, DeltaSource, from_query

ENGINES = ("duckdb", "polars")
EVENTS = pa.schema([("k", pa.int64())])


@sv.transform()
def unread(events, names):
    return events.filter(events.k > 0)


@sv.transform()
def alone(events):
    return events.filter(events.k > 0)


@sv.transform()
def both(events, names):
    return events.filter(events.k > 0).union(names.select(k=names.x))


class Job:
    """`out` from the live rows of a source, and `names`, a Delta table or a source that
    numbers its reads too."""

    def __init__(self, path: Any, names: str = "delta"):
        self.path, self.names, self.live, self.others = path, names, [1, 2, 3], [100]
        self.write_names()

    def write_names(self, *more: int) -> None:
        self.others += more
        rows = pa.table({"x": pa.array(self.others, pa.int64())})
        write_deltalake(str(self.path / "names"), rows, mode="overwrite")

    def query(self, rows: str, column: str) -> Any:
        schema = pa.schema([(column, pa.int64())])

        def since(n: Any) -> pa.Table:
            return pa.table(
                {column: [k for k in getattr(self, rows) if n is None or k > n]}, schema
            )

        return since

    def start(self, step: Any = unread) -> Any:
        """The node, as a new process of the job has it."""
        source = from_query(self.query("live", "k"), cursor_on="k", name="events", schema=EVENTS)
        inputs: list[Any] = [source]
        if step is not alone:
            schema = pa.schema([("x", pa.int64())])
            inputs.append(
                DeltaSource(str(self.path / "names"), name="names")
                if self.names == "delta"
                else from_query(
                    self.query("others", "x"), cursor_on="x", name="names", schema=schema
                )
            )
        return step(*inputs).write(DeltaSink(str(self.path / "out")))

    def out(self) -> tuple[list[int], int]:
        snap = DeltaSink(str(self.path / "out")).source().snapshot()
        return sorted(snap.table["k"].to_pylist()), snap.version


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("names", ["delta", "query"])
def test_a_restart_goes_on_beside_an_unread_table(tmp_path, names, engine):
    job = Job(tmp_path, names)
    job.start().refresh(engine=engine)
    assert "resumed" in job.start().refresh(engine=engine).nodes[0].started
    job.live = [3, 4]  # the source purged 1 and 2
    job.write_names(200)
    node = job.start()
    assert "resumed" in node.refresh(engine=engine).nodes[0].started
    assert job.out()[0] == [1, 2, 3, 4]
    job.live, version = [5], job.out()[1]
    node.refresh(engine=engine)
    assert job.out() == ([1, 2, 3, 4, 5], version + 1)
    job.write_names(300)  # no row of the node's
    node.refresh(engine=engine)
    job.start().refresh(engine=engine)
    job.live = [1, 2, 3, 4, 5]  # as an audit reads the source again
    job.start().refresh(engine=engine, audit=True)
    assert job.out() == ([1, 2, 3, 4, 5], version + 1)


@pytest.mark.parametrize("names", ["delta", "query"])
def test_two_nodes_refreshed_apart_go_on_beside_an_unread_table(tmp_path, names):
    """The second node's record is behind what the job has read (`_caught_up`)."""

    def nodes():
        first = job.start()
        return first, unread(*first.upstream._inputs).write(DeltaSink(str(tmp_path / "second")))

    job = Job(tmp_path, names)
    first, second = nodes()
    first.refresh(engine="duckdb")
    second.refresh(engine="duckdb")
    job.live = [1, 2, 3, 4]
    first.refresh(engine="duckdb")
    job.live, (first, second) = [3, 4, 5], nodes()
    first.refresh(engine="duckdb")
    second.refresh(engine="duckdb")
    rows = DeltaSink(str(tmp_path / "second")).source().snapshot().table
    assert sorted(rows["k"].to_pylist()) == [1, 2, 3, 4, 5] == job.out()[0]


@pytest.mark.parametrize(("before", "after"), [(alone, unread), (unread, alone)])
def test_a_table_added_or_removed_unread_changes_nothing(tmp_path, before, after):
    job = Job(tmp_path)
    job.start(before).refresh(engine="duckdb")
    job.live = [3, 4]
    assert "resumed" in job.start(after).refresh(engine="duckdb").nodes[0].started
    assert job.out()[0] == [1, 2, 3, 4]


@pytest.mark.parametrize(
    ("before", "after", "why"),
    [(unread, both, "it was stored from events"), (both, unread, "the plan changed")],
)
def test_a_query_that_starts_or_stops_reading_the_table_is_another(tmp_path, before, after, why):
    job = Job(tmp_path)
    job.start(before).refresh(engine="duckdb")
    stored = job.out()
    job.live = [3, 4]
    with pytest.raises(SinkKept, match=why):
        job.start(after).refresh(engine="duckdb")
    assert job.out() == stored


def test_the_unread_table_s_precondition_still_holds_the_node(tmp_path):
    @sv.transform(requires={"names": [sv.unique("x")]})
    def step(events, names):
        return events.filter(events.k > 0)

    job = Job(tmp_path)
    job.start(step).refresh(engine="duckdb")
    job.live = [3, 4]
    job.write_names(100)  # twice now
    with pytest.raises(PreconditionError, match="names"):
        job.start(step).refresh(engine="duckdb")
    assert job.out()[0] == [1, 2, 3]


@pytest.mark.parametrize("how", ["removed", "vacuumed", "created again"])
def test_a_reference_to_the_unread_table_is_checked_again_at_a_restart(tmp_path, how):
    """The stored rows were checked against the parent rows of then."""

    @sv.transform(ensures=[sv.references("k", to=("names", "x"))], on_unproved="check")
    def step(events, names):
        return events.filter(events.k > 0)

    job = Job(tmp_path)
    job.write_names(1, 2, 3, 4)
    job.start(step).refresh(engine="duckdb")
    assert "resumed" in job.start(step).refresh(engine="duckdb").nodes[0].started
    if how == "created again":
        shutil.rmtree(tmp_path / "names")
        job.others = [1, 3, 4]
        job.write_names()
    else:
        names = DeltaTable(str(tmp_path / "names"))
        names.delete("x = 2")
        if how == "vacuumed":
            names.vacuum(0, enforce_retention_duration=False, dry_run=False)
    job.live = [3, 4]
    with pytest.raises(PostconditionError, match="references"):
        job.start(step).refresh(engine="duckdb")
    assert job.out()[0] == [1, 2, 3]
