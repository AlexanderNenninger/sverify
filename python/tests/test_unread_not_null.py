"""A NOT NULL column of a source that no node reads: the pipeline keeps NULL for it, and the
node goes on; a NULL that the source really has is refused (#5891)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify.errors import PreconditionError, SchemaError
from sverify.incremental import Snapshot, SourceBatch
from sverify.io import DeltaSink, DeltaSource, IcebergSource

pytest.importorskip("deltalake")
from deltalake import DeltaTable, write_deltalake  # noqa: E402

ENGINES = [*DUCKDB_POLARS, pytest.param("spark", marks=pytest.mark.spark)]
FORMATS = ["delta", "delta-feed", "iceberg"]
INT = pa.int64()


def schema(*more: pa.Field, nullable: bool = False) -> pa.Schema:
    return pa.schema(
        [
            pa.field("id", INT, False),
            pa.field("g", INT, nullable),
            pa.field("s", pa.string(), nullable),
            pa.field("x", INT, False),
            *more,
        ]
    )


MAP = pa.field("m", pa.map_(pa.string(), INT), nullable=False)
MORE = pa.field("more", INT)


def rows(of: pa.Schema, *ids: int, null: bool = False) -> pa.Table:
    """A row for each of `ids`; `null`: without `g`, whatever the schema says."""
    at = [{"id": i, "g": None if null else i, "s": f"s{i}", "x": i, "m": [("k", i)]} for i in ids]
    return pa.table([pa.array([r.get(f.name) for r in at], f.type) for f in of], schema=of)


class Table:
    def __init__(self, root: Any, kind: str, of: pa.Schema) -> None:
        self.path, self.kind, self.of = f"{root}/t", kind, of
        if kind == "iceberg":
            sql = pytest.importorskip("pyiceberg.catalog.sql")
            self.catalog = sql.SqlCatalog(
                "c", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}"
            )
            self.catalog.create_namespace("db")
            self.catalog.create_table("db.t", schema=of)
        else:
            feed = {"delta.enableChangeDataFeed": "true"} if kind == "delta-feed" else None
            DeltaTable.create(self.path, of, configuration=feed)

    def rows(self, *ids: int, null: bool = False) -> pa.Table:
        return rows(self.of, *ids, null=null)

    def append(self, *ids: int, null: bool = False) -> None:
        if self.kind == "iceberg":
            self.catalog.load_table("db.t").append(self.rows(*ids, null=null))
        else:
            write_deltalake(self.path, self.rows(*ids, null=null), mode="append")

    def delete(self, i: int) -> None:
        if self.kind == "iceberg":
            self.catalog.load_table("db.t").delete(f"id = {i}")
        else:
            DeltaTable(self.path).delete(f"id = {i}")

    def add_column(self) -> None:
        self.of = self.of.append(MORE)
        if self.kind == "iceberg":
            from pyiceberg.types import LongType

            with self.catalog.load_table("db.t").update_schema() as u:
                u.add_column("more", LongType())
        else:
            write_deltalake(self.path, self.of.empty_table(), mode="append", schema_mode="merge")

    def loosen(self) -> None:
        """`g` and `s` may be NULL from now on."""
        self.of = pa.schema([f.with_nullable(f.nullable or f.name in ("g", "s")) for f in self.of])
        if self.kind == "iceberg":
            with self.catalog.load_table("db.t").update_schema() as u:
                u.make_column_optional("g")
                u.make_column_optional("s")
        else:
            have = DeltaTable(self.path).to_pyarrow_table().cast(self.of)
            write_deltalake(self.path, have, mode="overwrite", schema_mode="overwrite")

    def source(self, **kw: Any) -> Any:
        if self.kind == "iceberg":
            return IcebergSource(self.catalog, "db.t", name="t", **kw)
        return DeltaSource(self.path, name="t", **kw)


def ids(node: Any) -> list[int]:
    return sorted(node.to_arrow()["id"].to_pylist())


@sv.transform()
def plain(t: ibis.Table) -> ibis.Table:
    return t.select("id", "x")


@sv.transform()
def filtered(t: ibis.Table) -> ibis.Table:
    return t.filter(t.x > 0).select("id")


@sv.transform()
def summed(t: ibis.Table) -> ibis.Table:
    return t.group_by("id").aggregate(n=t.x.sum())


@sv.transform(ensures=[ibis._.id.notnull()])
def plain_kept(t: ibis.Table) -> ibis.Table:
    return t.select("id", "x")


@sv.transform(ensures=[ibis._.id.notnull()])
def filtered_kept(t: ibis.Table) -> ibis.Table:
    return t.filter(t.x > 0).select("id")


SHAPES: dict[str, tuple[Callable[..., Any], str | None, tuple[pa.Field, ...]]] = {
    "plain": (plain, None, ()),
    "filter": (filtered, None, ()),
    "where": (plain, "id < 900", ()),
    "groups": (summed, None, ()),
    "map": (plain, None, (MAP,)),
    "map-filter": (filtered, None, (MAP,)),
    "map-where": (plain, "id < 900", (MAP,)),
}


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("kind", FORMATS)
@pytest.mark.parametrize("shape", SHAPES)
@pytest.mark.parametrize("added", [False, True])
def test_a_node_goes_on(tmp_path, engine, kind, shape, added) -> None:
    """Rows arrive and leave, before and after a column was added, in a job that goes on and
    in one that starts again."""
    step, where, more = SHAPES[shape]
    if more and (engine == "spark" or (engine, kind) == ("polars", "iceberg")):
        pytest.skip("0.13 doesn't read a map column there")
    table = Table(tmp_path, kind, schema(*more))
    table.append(1, 2)

    def job() -> Any:
        return step(table.source(where=where)).write(DeltaSink(tmp_path / "out"))

    node = job()
    node.refresh(engine=engine)
    if added:
        table.add_column()
        node.refresh(engine=engine)
    table.append(3)
    node.refresh(engine=engine)
    assert ids(node) == [1, 2, 3]
    table.delete(1)
    node.refresh(engine=engine)
    assert ids(node) == [2, 3]
    node = job()
    for i in (4, 5):
        table.append(i)
        node.refresh(engine=engine)
    table.delete(4)
    node.refresh(engine=engine)
    out = DeltaTable(tmp_path / "out").to_pyarrow_table()
    assert sorted(out["id"].to_pylist()) == [2, 3, 5]


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("kind", FORMATS)
@pytest.mark.parametrize("shape", ["plain", "filter", "where"])
@pytest.mark.parametrize("added", [False, True])
@pytest.mark.parametrize("contract", [False, True])
def test_a_column_that_becomes_nullable(tmp_path, engine, kind, shape, added, contract) -> None:
    """A row without a value there: a node with a contract was proved with the column NOT NULL
    and stops, and one without is planned again."""
    step, where, more = SHAPES[shape]
    if contract:
        step = plain_kept if step is plain else filtered_kept
    table = Table(tmp_path, kind, schema(*more))
    table.append(1, 2)
    node = step(table.source(where=where))
    node.refresh(engine=engine)
    table.loosen()
    if added:
        table.add_column()
    node.refresh(engine=engine)
    table.append(3)
    node.refresh(engine=engine)
    assert ids(node) == [1, 2, 3]
    table.append(4, null=True)
    if contract:
        with pytest.raises(SchemaError, match="`t.g` became nullable"):
            node.refresh(engine=engine)
        assert ids(node) == [1, 2, 3]
        return
    node.refresh(engine=engine)
    table.append(5, null=True)
    node.refresh(engine=engine)
    assert ids(node) == [1, 2, 3, 4, 5]


class Given:
    """The tables of a source in turn, compared whole or (`feed`) as the rows added."""

    def __init__(self, feed: bool, first: pa.Table) -> None:
        self.name, self.feed, self.tables = "t", feed, [first]

    def schema(self) -> pa.Schema:
        return self.tables[-1].schema

    def latest(self) -> int:
        return len(self.tables) - 1

    def snapshot(self, version: int | None = None) -> Snapshot:
        at = self.latest() if version is None else version
        return Snapshot(version=at, table=self.tables[at], facts=[])

    def changes(self, since: int, until: int | None = None) -> SourceBatch:
        end = self.latest() if until is None else until
        old, new = self.tables[since], self.tables[end]
        if not self.feed:
            return SourceBatch.from_snapshot(since, end, new, why="no feed")
        added = new.slice(len(old))
        return SourceBatch.from_changes(since, end, inserts=added, assumes="the rows added")


@pytest.mark.parametrize("engine", ENGINES)
@pytest.mark.parametrize("feed", [False, True])
@pytest.mark.parametrize("step", [plain, filtered], ids=["plain", "filter"])
def test_a_null_that_the_schema_rules_out(engine, step, feed) -> None:
    """The source says NOT NULL and gives a NULL, which no store may hide."""
    source = Given(feed, rows(schema(), 1, 2))
    node = step(source)
    node.refresh(engine=engine)
    source.tables.append(rows(schema(), 1, 2, 3))
    node.refresh(engine=engine)
    assert ids(node) == [1, 2, 3]
    more = rows(schema(), 4, null=True)
    source.tables.append(pa.concat_tables([source.tables[-1], more]))
    with pytest.raises(PreconditionError, match="'g' holds 1 NULL"):
        node.refresh(engine=engine)
    assert ids(node) == [1, 2, 3]
