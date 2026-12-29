"""Stored quotients of doubles on Polars (#5996): it multiplied many rows by the divisor's
reciprocal and divided a single row, so a small change could not take back a stored row."""

from __future__ import annotations

import importlib.util
import shutil
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.nodes import SinkKept

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

from sverify.io import DeltaSink, DeltaSource  # noqa: E402

DATA = Path(__file__).parent / "data" / "polars_division"
IDS = (1, 2, 3, 4, 6, 7, 8, 12, 13, 14)
N = 5000


def stored(path: Path) -> dict[int, float]:
    """The sink's rows by id, each id once."""
    table = pa.table(DeltaTable(str(path)).to_pyarrow_table())
    ids, values = (c.to_pylist() for c in table.columns)
    assert len(set(ids)) == len(ids)
    return dict(zip(ids, values, strict=True))


@pytest.mark.parametrize("size", [1, 3, N // 2])
@pytest.mark.parametrize("change", ["update", "delete"])
@pytest.mark.backend("polars")
def test_a_change_takes_back_its_rows(tmp_path: Path, change: str, size: int) -> None:
    """After a build of many rows, whose quotients the reciprocal would round otherwise."""
    x = [49.0 * i for i in range(N)]
    source, sink = str(tmp_path / "in"), tmp_path / "out"
    table = pa.table({"i": pa.array(range(N), pa.int64()), "x": x})
    write_deltalake(source, table, configuration={"delta.enableChangeDataFeed": "true"})

    @sv.transform()
    def quotient(t: Any) -> Any:
        return t.select("i", q=t.x / 49.0)

    node = DeltaSource(source, name="t").pipe(quotient).write(DeltaSink(str(sink)))
    node.refresh(engine="polars")
    want = {i: float(i) for i in range(N)}
    assert stored(sink) == want
    for start in (0, N // 2):
        ids = range(start, start + size)
        where = f"i >= {ids.start} AND i < {ids.stop}"
        if change == "update":
            DeltaTable(source).update(updates={"x": "x + 1.0"}, predicate=where)
            want |= {i: (49.0 * i + 1.0) / 49.0 for i in ids}
        else:
            DeltaTable(source).delete(where)
            want = {i: q for i, q in want.items() if i not in ids}
        (done,) = node.refresh(engine="polars").nodes
        assert done.started is None  # the running node goes on
        assert stored(sink) == want


@pytest.fixture
def nodes() -> Any:
    spec = importlib.util.spec_from_file_location("division_nodes", DATA / "nodes.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """Sinks that 0.12.1 stored on Polars."""
    shutil.copytree(DATA / "tables-0.12.1", tmp_path / "t")
    return tmp_path / "t"


#: What each node gives, by the engine and the name.
EXACT = {
    "quotient": {i: float(i) for i in IDS},
    "forgets": {i: float(i) for i in IDS},
    "share": {i: i / 49 for i in range(1, 49)},
    "aside": {i: i * 49.0 for i in IDS if i >= 7},
}


@pytest.mark.parametrize("stored_on", DUCKDB_POLARS)
@pytest.mark.parametrize("name", ["quotient", "share", "aside"])
def test_a_sink_from_0_12_1_is_computed_again_once_on_polars(
    nodes: Any, root: Path, name: str, stored_on: str
) -> None:
    """Whichever engine stored it: a record names only the last one. `share` holds a row that the
    query leaves out (#6039); `aside` divides in the condition that sets rows aside."""
    sink = root / nodes.place(name, stored_on)
    assert (stored(sink) == EXACT[name]) == (stored_on == "duckdb" or name == "aside")
    (done,) = nodes.node(name, root, stored_on=stored_on).refresh(engine="polars").nodes
    assert "sverify changed what" in str(done.started) and "(#5996)" in str(done.started)
    assert stored(sink) == EXACT[name]
    (done,) = nodes.node(name, root, stored_on=stored_on).refresh(engine="polars").nodes
    assert str(done.started).startswith("resumed")


@pytest.mark.parametrize("change", ["update", "delete"])
def test_a_change_after_the_upgrade(nodes: Any, root: Path, change: str) -> None:
    want = dict(EXACT["quotient"])
    if change == "update":
        DeltaTable(str(root / "in")).update(updates={"x": "98.0"}, predicate="i = 3")
        want[3] = 2.0
    else:
        DeltaTable(str(root / "in")).delete("i = 3")
        del want[3]
    for stored_on in DUCKDB_POLARS:
        nodes.node("quotient", root, stored_on=stored_on).refresh(engine=stored_on)
        assert stored(root / nodes.place("quotient", stored_on)) == want


@pytest.mark.parametrize("name", ["quotient", "forgets", "share", "aside"])
def test_a_sink_on_duckdb_resumes(nodes: Any, root: Path, name: str) -> None:
    """DuckDB always divided exactly (#6034), so the node goes on, also over a source that lost
    rows. A second run finds the same."""
    sink = root / nodes.place(name, "duckdb")
    for _ in range(2):
        node = nodes.node(name, root, held=nodes.IDS[2:], stored_on="duckdb")
        (done,) = node.refresh(engine="duckdb").nodes
        assert str(done.started).startswith("resumed")
        assert stored(sink) == EXACT[name]


@pytest.mark.parametrize("changed", [False, True])
def test_a_sink_moved_off_polars_is_computed_again_once(
    nodes: Any, root: Path, changed: bool
) -> None:
    """Polars and DuckDB may round a quotient differently, so the node doesn't go on from the
    reciprocal's (ruling 654). It did, and a change to one of those rows stopped every refresh."""
    want = dict(EXACT["quotient"])
    assert stored(root / "quotient") != want
    if changed:
        DeltaTable(str(root / "in")).update(updates={"x": "98.0"}, predicate="i = 3")
        want[3] = 2.0
    for started in ("computed: the engine changed", "resumed"):
        (done,) = nodes.node("quotient", root).refresh(engine="duckdb").nodes
        assert str(done.started).startswith(started)
        assert stored(root / "quotient") == want


@pytest.mark.parametrize("lost", [0, 2])
def test_a_sink_moved_off_polars_stops_over_a_source_that_may_forget(
    nodes: Any, root: Path, lost: int
) -> None:
    """Computed again, the node could lose rows that only the sink has: it goes to a new sink."""
    before = stored(root / "forgets")
    for _ in range(2):
        with pytest.raises(SinkKept, match="the engine changed.*may round a double differently"):
            nodes.node("forgets", root, held=nodes.IDS[lost:]).refresh(engine="duckdb")
        assert stored(root / "forgets") == before


@pytest.mark.parametrize("below", ["", "WHERE g = 1"])
@pytest.mark.parametrize(("fn", "n"), [("cume_dist", 1000), ("percent_rank", 1001)])
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_share_of_one_partition_is_exact(engine: str, fn: str, n: int, below: str) -> None:
    """Polars holds the size of a window's only partition as one value (#6039)."""
    groups = range(3) if below else range(1)
    of = [g for g in groups for _ in range(n)]
    table = pa.table({"i": pa.array(range(len(of)), pa.int64()), "g": of})
    shares = f"SELECT i, {fn}() OVER (PARTITION BY g ORDER BY i) AS p FROM t {below}"
    query = sv.sql(
        f"SELECT i FROM ({shares}) s WHERE p <= 0.7",
        tables={"t": ibis.table({"i": "int64", "g": "int64"}, name="t")},
    )
    con = sv.connect()
    con.put("t", table)
    report = sv.verify(query, requires={"t": [sv.unique("i")]})
    want = sum((i if fn == "percent_rank" else i + 1) / 1000 <= 0.7 for i in range(n))
    assert report.run(con, engine).num_rows == want


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_node_that_does_not_divide_resumes(nodes: Any, root: Path, engine: str) -> None:
    (done,) = nodes.node("plain", root).refresh(engine=engine).nodes
    assert str(done.started).startswith("resumed")


@pytest.mark.backend("polars")
def test_a_source_that_may_forget(nodes: Any, root: Path) -> None:
    """The refresh stops before it writes, also where the source still has every row: a division
    gives the same digits on every run, so no rounding is allowed for, and a corrected quotient
    looks like a lost row. The message names both causes."""
    before = stored(root / "forgets")
    for held in (nodes.IDS[2:], nodes.IDS):
        with pytest.raises(SinkKept, match="or a fix since sverify 0.12.1 corrects them") as e:
            nodes.node("forgets", root, held=held).refresh(engine="polars")
        assert e.value.rows is not None and "new sink" in str(e.value)
        assert stored(root / "forgets") == before
