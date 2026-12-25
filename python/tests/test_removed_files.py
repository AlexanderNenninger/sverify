"""Files that a `from_files` source has read are removed, such as moved to an
archive: a restarted node goes on from its stored rows, and stops where it
needs what the files held (#5612, ruling 548)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from _engines import PROFILED
from sverify.io import DeltaSink, from_files
from sverify.nodes import AuditError, SinkKept
from test_own_source_forgot import held

pytest.importorskip("deltalake")

SCHEMA = pa.schema([("i", pa.int64()), ("g", pa.int64())])
GONE = "1 of the 2 files that events had read are gone (a.parquet)"
BACK = "put them back, and run the job again"


def rows(e: Any) -> Any:
    return e.select("i", "g")


def counts(e: Any) -> Any:
    return e.group_by("g").aggregate(n=e.count())


def late(e: Any) -> Any:
    return e.filter(e.i > 3).select("i")


def top(e: Any) -> Any:
    return e.aggregate(m=e.i.max())


class Drop:
    """A directory with 1 to 3 (group 0) in `a`, and 4 to 6 (group 1) in `b`."""

    def __init__(self, tmp: Path, engine: str, schema: pa.Schema | None = None) -> None:
        self.tmp, self.engine, self.schema = tmp, engine, schema
        (tmp / "drop").mkdir()
        self.put("a", {1: 0, 2: 0, 3: 0})
        self.put("b", {4: 1, 5: 1, 6: 1})

    def put(self, name: str, ids: dict[int, int]) -> None:
        table = pa.table({"i": list(ids), "g": list(ids.values())}, schema=SCHEMA)
        pq.write_table(table, self.tmp / "drop" / f"{name}.parquet")

    def remove(self, *names: str) -> None:
        for name in names:
            (self.tmp / "drop" / f"{name}.parquet").unlink()

    def job(self, *nodes: Any) -> list[Any]:
        """Each run of a job builds its nodes, over one source."""
        source = from_files(str(self.tmp / "drop"), name="events", schema=self.schema)
        return [source.pipe(n).write(DeltaSink(str(self.tmp / n.__name__))) for n in nodes]

    def run(self, node: Any, **kw: Any) -> str:
        (built,) = self.job(node)
        return str(built.refresh(engine=self.engine, **kw).nodes[0].started)

    def held(self, node: Any) -> list[tuple[Any, ...]]:
        return held(self.tmp / node.__name__)


@pytest.fixture(params=PROFILED)
def drop(tmp_path: Path, request: pytest.FixtureRequest) -> Drop:
    return Drop(tmp_path, request.param)


@pytest.mark.parametrize("node", [rows, counts, late, top])
def test_the_rows_stay(drop: Drop, node: Any) -> None:
    drop.run(node)
    before = drop.held(node)
    drop.remove("a")
    started = drop.run(node)
    assert started.startswith("resumed")
    assert f"{GONE}, and what was computed from them stays" in started
    assert drop.held(node) == before


def test_a_new_file_goes_on(drop: Drop) -> None:
    drop.run(rows)
    drop.remove("a")
    drop.put("c", {7: 0})
    assert drop.run(rows).startswith("resumed")
    assert [r[0] for r in drop.held(rows)] == [1, 2, 3, 4, 5, 6, 7]


def test_a_group_stops_where_it_lost_rows(drop: Drop) -> None:
    drop.run(counts)
    drop.remove("a")
    drop.put("c", {7: 1})
    drop.run(counts)
    assert drop.held(counts) == [(0, 3), (1, 4)]
    drop.put("d", {8: 0})
    with pytest.raises(SinkKept) as e:
        drop.run(counts)
    assert "1 of the 4 files that events had read are gone (a.parquet)" in str(e.value)
    assert BACK in str(e.value)
    assert drop.held(counts) == [(0, 3), (1, 4)]


def test_a_file_that_comes_back(drop: Drop) -> None:
    drop.run(counts)
    drop.remove("a")
    drop.run(counts)
    drop.put("a", {1: 0, 2: 0, 3: 0})
    drop.put("c", {7: 0})
    started = drop.run(counts, audit=True)
    assert started.startswith("resumed") and "gone" not in started
    assert drop.held(counts) == [(0, 4), (1, 3)]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("schema", [SCHEMA, None], ids=["declared", "found"])
def test_no_file_is_left(tmp_path: Path, engine: str, schema: pa.Schema | None) -> None:
    drop = Drop(tmp_path, engine, schema)
    drop.run(rows)
    before = drop.held(rows)
    drop.remove("a", "b")
    if schema is None:
        with pytest.raises(ValueError, match="give the source schema="):
            drop.run(rows)
    else:
        assert "2 of the 2 files that events had read are gone" in drop.run(rows)
    assert drop.held(rows) == before
    drop.put("c", {7: 0})
    assert drop.run(rows).startswith("resumed")
    assert drop.held(rows) == [*before, (7, 0)]


@pytest.mark.parametrize("restart", [False, True])
def test_an_audit_names_the_files(drop: Drop, restart: bool) -> None:
    (node,) = drop.job(rows)
    node.refresh(engine=drop.engine)
    before = drop.held(rows)
    drop.remove("a")
    if restart:
        (node,) = drop.job(rows)
    with pytest.raises(AuditError) as e:
        node.refresh(engine=drop.engine, audit=True)
    assert GONE in str(e.value) and BACK in str(e.value)
    assert drop.held(rows) == before


def behind(drop: Drop, node: Any, group: int) -> Any:
    """`late` is a read behind `node`, so after a restart the source stands at
    a read that isn't `node`'s. A file is gone by then, and one is new."""
    first, second = drop.job(late, node)
    first.refresh(engine=drop.engine)
    drop.put("c", {7: 1})
    second.refresh(engine=drop.engine)
    drop.remove("a")
    drop.put("d", {8: group})
    first, second = drop.job(late, node)
    first.refresh(engine=drop.engine)
    return second


@pytest.mark.parametrize("node, group", [(rows, 0), (counts, 1)])
def test_a_node_at_another_read_catches_up(drop: Drop, node: Any, group: int) -> None:
    second = behind(drop, node, group)
    assert "caught up from its own record" in str(second.refresh(engine=drop.engine))
    want = [(0, 3), (1, 5)] if node is counts else 8
    got = drop.held(node)
    assert (got if node is counts else len(got)) == want


def test_a_node_at_another_read_stops_until_the_file_is_back(drop: Drop) -> None:
    second = behind(drop, counts, 0)
    with pytest.raises(SinkKept) as e:
        second.refresh(engine=drop.engine)
    assert "1 of the 3 files that events had read are gone (a.parquet)" in str(e.value)
    assert BACK in str(e.value)
    assert drop.held(counts) == [(0, 3), (1, 4)]
    drop.put("a", {1: 0, 2: 0, 3: 0})
    drop.run(counts)
    assert drop.held(counts) == [(0, 4), (1, 4)]


def test_other_sources_say_nothing_of_it(tmp_path: Path) -> None:
    from sverify.io import from_query

    source = from_query(lambda since: None, cursor_on="i", name="e", schema=SCHEMA)
    assert source._gone(["a"]) == ""
