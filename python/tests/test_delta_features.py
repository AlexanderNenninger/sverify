"""A node whose query gives new types leaves a Delta table that opens again
(#5503): some types need a table feature, which a commit of files that an
engine wrote doesn't add."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.io import DeltaSink, StaticSource, from_query
from sverify.io.delta import _features

pytest.importorskip("deltalake")
from deltalake import DeltaTable, TableFeatures, write_deltalake  # noqa: E402
from deltalake.exceptions import DeltaError  # noqa: E402

DAY = datetime(2024, 1, 1)
NTZ = pa.timestamp("us")
TYPES = {
    "ntz": (NTZ, DAY),
    "utc": (pa.timestamp("us", "UTC"), DAY),
    "day": (pa.date32(), DAY.date()),
    "money": (pa.decimal128(38, 5), None),
}


def table() -> pa.Table:
    columns = {n: pa.array([v, None], t) for n, (t, v) in TYPES.items()}
    text = pa.array(["2024-01-01", None], pa.string())
    return pa.table({"a": pa.array([1, 2], pa.int64()), "s": text, **columns})


def job(path: Path, engine: str, select: Any) -> Any:
    node = StaticSource(table(), name="t").pipe(sv.transform()(select)).write(DeltaSink(str(path)))
    return node.refresh(engine=engine)


def opens(path: Path) -> pa.Table:
    """Read by deltalake alone, as any other reader would."""
    return DeltaTable(str(path)).to_pyarrow_table()


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", TYPES)
@pytest.mark.parametrize("how", ["added", "changed", "new"])
def test_a_table_opens_after_a_column_of_each_type(
    tmp_path: Path, engine: str, name: str, how: str
) -> None:
    path = tmp_path / "out"
    if how != "new":
        job(path, engine, lambda t: t.select("a", x=t.s) if how == "changed" else t.select("a"))
    for _ in range(2):  # and the node goes on, also in a new process
        job(path, engine, lambda t: t.select("a", x=t[name]))
        got = opens(path).sort_by("a")
        assert got.column_names == ["a", "x"]
        assert got["x"].to_pylist() == table()[name].to_pylist()
    job(path, engine, lambda t: t.select("a"))  # and back
    assert opens(path).column_names == ["a"]


@pytest.mark.parametrize(
    "kind",
    [
        NTZ,
        pa.list_(NTZ),
        pa.list_(pa.list_(NTZ)),
        pa.struct([("x", pa.struct([("y", NTZ)]))]),
        pa.timestamp("ns", "UTC"),
    ],
    ids=str,
)
def test_a_nested_type_needs_its_feature_too(kind: pa.DataType) -> None:
    assert "timestampNtz" in _features(pa.schema([("a", pa.int64()), ("x", kind)]))
    assert not _features(pa.schema([("a", pa.int64()), ("x", pa.timestamp("us", "UTC"))]))


@pytest.mark.parametrize("engine", [e for e in PROFILED if e != "spark"])
@pytest.mark.parametrize("kind", [pa.timestamp("ns"), pa.map_(pa.string(), NTZ)], ids=str)
def test_a_change_to_a_rarer_type_leaves_a_table_that_opens(
    tmp_path: Path, engine: str, kind: pa.DataType
) -> None:
    """deltalake 1.6.6 refuses the map, which 1.7.0 stores: the refresh may
    stop, and the table opens either way."""
    path, value = tmp_path / "out", DAY if pa.types.is_timestamp(kind) else [("k", DAY)]
    rows = pa.table({"a": pa.array([1], pa.int64()), "x": pa.array([value], kind)})

    def refresh(select: Any) -> None:
        node = StaticSource(rows, name="t").pipe(sv.transform()(select))
        node.write(DeltaSink(str(path))).refresh(engine=engine)

    refresh(lambda t: t.select("a"))
    try:
        refresh(lambda t: t.select("a", "x"))
    except DeltaError:
        assert opens(path).column_names == ["a"]
    else:
        assert opens(path).column_names == ["a", "x"]


def test_a_schema_delta_refuses_leaves_no_table(tmp_path: Path) -> None:
    """deltalake 1.6.6's own `create` leaves a table that nobody can open
    (a map of timestamps)."""
    path = tmp_path / "out"
    rows = pa.table({"x": pa.array([[("k", DAY)]], pa.map_(pa.string(), NTZ))})
    node = StaticSource(rows, name="t").pipe(sv.transform()(lambda t: t.select("x")))
    try:
        node.write(DeltaSink(str(path))).refresh(engine="duckdb")
    except DeltaError:
        assert not DeltaTable.is_deltatable(str(path))
    else:
        assert opens(path).num_rows == 1


@pytest.mark.parametrize("engine", PROFILED)
def test_the_feature_joins_those_of_the_table(tmp_path: Path, engine: str) -> None:
    """A table with a CHECK and a change feed, whose protocol is a legacy one
    until the first feature."""
    path = tmp_path / "out"

    def node(select: Any) -> Any:
        made = sv.transform(requires={"t": [ibis._.a > 0]}, ensures=[ibis._.a > 0])(select)
        source = StaticSource(table(), name="t")
        return source.pipe(made).write(DeltaSink(str(path)))

    node(lambda t: t.select("a")).refresh(engine=engine)
    before = DeltaTable(str(path)).protocol()
    assert before.reader_features is None
    changed = node(lambda t: t.select("a", x=t.ntz))
    changed.refresh(engine=engine)
    dt = DeltaTable(str(path))
    assert "timestampNtz" in (dt.protocol().reader_features or ())
    checks = [k for k in dt.metadata().configuration if k.startswith("delta.constraints.")]
    assert checks  # its CHECK is still there
    assert opens(path).num_rows == 2
    # Other writers may append.
    more = pa.table({"a": pa.array([9], pa.int64()), "x": pa.array([DAY], NTZ)})
    write_deltalake(str(path), more, mode="append")
    assert opens(path).num_rows == 3


@pytest.mark.parametrize("engine", PROFILED)
def test_an_engine_writes_the_files_where_nothing_is_missing(
    tmp_path: Path, engine: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rows go through the process once, for the feature, and not after."""
    path, arrow = tmp_path / "out", []
    write = DeltaSink._write_arrow
    monkeypatch.setattr(
        DeltaSink, "_write_arrow", lambda self, *a: arrow.append(1) or write(self, *a)
    )
    job(path, engine, lambda t: t.select("a"))
    first = len(arrow)
    job(path, engine, lambda t: t.select("a", x=t.day))
    assert len(arrow) == 2 * first
    job(path, engine, lambda t: t.select("a", x=t.ntz))
    assert len(arrow) == 2 * first + 1
    job(path, engine, lambda t: t.select("a", x=t.ntz, y=t.ntz))
    assert len(arrow) == 3 * first + 1


def test_a_table_that_0_12_0_broke_names_its_repair(tmp_path: Path) -> None:
    path = tmp_path / "out"
    job(path, "duckdb", lambda t: t.select("a"))
    with pytest.raises(DeltaError):  # as 0.12.0 committed the new schema
        DeltaTable(str(path)).create_write_transaction(
            [], mode="overwrite", schema=pa.schema([("a", pa.int64()), ("x", NTZ)])
        )
    with pytest.raises(DeltaError, match="move the last file of its _delta_log away"):
        job(path, "duckdb", lambda t: t.select("a", x=t.ntz))
    max((path / "_delta_log").glob("*.json")).rename(tmp_path / "moved.json")
    job(path, "duckdb", lambda t: t.select("a", x=t.ntz))
    assert opens(path).column_names == ["a", "x"]


@pytest.mark.parametrize("engine", PROFILED)
def test_a_node_keeps_its_rows_after_add_feature(tmp_path: Path, engine: str) -> None:
    """The commit changes no row, so the record below it still stands. A node
    that forgot it would be computed again from a source that has purged half
    of the rows (#5513, reviewer B)."""
    path, held = tmp_path / "out", list(range(1, 11))

    def read(since: int | None) -> pa.Table:
        return pa.table({"a": pa.array([a for a in held if a > (since or 0)], pa.int64())})

    def restart() -> Any:
        node = from_query(read, cursor_on="a", name="t").pipe(sv.transform()(lambda t: t))
        return node.write(DeltaSink(str(path))).refresh(engine=engine)

    restart()
    DeltaTable(str(path)).alter.add_feature(
        [TableFeatures.TimestampWithoutTimezone], allow_protocol_versions_increase=True
    )
    held[:5] = []
    held.append(11)
    restart()
    assert opens(path).column("a").sort().to_pylist() == list(range(1, 12))
