"""A user's SQL text with a qualified name, such as `t.id`, over a table with a struct or map
column of that name (#6612, ruling 663). In a source's `where` it is the column's field, on
every path. In a condition it is refused, as sverify reads no field there yet, and `t.` stays
a name for the table where no such column exists."""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any

import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify import incremental
from sverify.conditions import qualified_names
from sverify.errors import ConditionError
from sverify.io import DeltaSink, DeltaSource, IcebergSource, StaticSource
from sverify.io._common import filter_rows

pytest.importorskip("deltalake")
pytest.importorskip("pyiceberg")
from deltalake import DeltaTable, write_deltalake  # noqa: E402
from pyiceberg.catalog.sql import SqlCatalog  # noqa: E402

INT = pa.int64()
FEED = {"delta.enableChangeDataFeed": "true"}
MAPPED = {
    "delta.columnMapping.mode": "name",
    "delta.minReaderVersion": "2",
    "delta.minWriterVersion": "5",
}
BEFORE = incremental.MEANING_CHANGES[: incremental.MEANING_CHANGES.index("#6612")]


def struct(*values: int) -> pa.Array:
    return pa.array([{"id": v} for v in values], pa.struct([("id", INT)]))


def rows(name: str | None, ids: list[int], fields: list[int]) -> pa.Table:
    more = {} if name is None else {name: struct(*fields)}
    return pa.table({"id": pa.array(ids, INT), **more})


@sv.transform()
def ids(t: Any) -> Any:
    return t.select("id")


def held(out: str) -> list[int]:
    return sorted(DeltaTable(out).to_pyarrow_table()["id"].to_pylist())


class Delta:
    """A Delta table: rows 1, 2 and 3, and then a change that adds 4 and 5 and deletes 3."""

    def __init__(self, root: Path, name: str | None, conf: dict[str, str]):
        self.path, self.name, self.conf = str(root / "delta"), name, conf
        write_deltalake(self.path, rows(name, [1, 2, 3], [1, 2, 1]), configuration=conf)

    def source(self, where: str) -> Any:
        return DeltaSource(self.path, name="t", where=where)

    def change(self) -> None:
        write_deltalake(self.path, rows(self.name, [4, 5], [1, 2]), mode="append")
        DeltaTable(self.path).delete("id = 3")


class Iceberg:
    """The same on an Iceberg table."""

    def __init__(self, root: Path, name: str | None, conf: dict[str, str]):
        self.name = name
        self.cat = SqlCatalog("c", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}")
        self.cat.create_namespace("db")
        first = rows(name, [1, 2, 3], [1, 2, 1])
        self.table = self.cat.create_table("db.t", schema=first.schema)
        self.table.append(first)

    def source(self, where: str) -> Any:
        return IcebergSource(self.cat, "db.t", name="t", where=where)

    def change(self) -> None:
        self.table.append(rows(self.name, [4, 5], [1, 2]))
        self.table.delete("id = 3")


TABLES: dict[str, tuple[Any, dict[str, str]]] = {
    "delta": (Delta, {}),
    "change feed": (Delta, FEED),
    "column mapping": (Delta, MAPPED),
    "iceberg": (Iceberg, {}),
}
FIELDS = [
    ("t", "t.id = 1"),
    ("t", "T.id = 1"),
    ("t", '"t"."id" = 1'),
    ("T", "t.id = 1"),
    ("t", "(t).id = 1"),
    ("t", "t['id'] = 1"),
    ("u", "u.id = 1"),
    ("file", "file.id = 1"),
    ("t", "len(list_filter([t], lambda t: t.id = 1)) = 1"),
    ("u", "len([t FOR t IN [u] IF t.id = 1]) = 1"),
]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("kind", TABLES)
@pytest.mark.parametrize(("name", "where"), FIELDS)
def test_a_where_reads_the_field(
    tmp_path: Path, name: str, where: str, kind: str, engine: str
) -> None:
    """At the first load, over a change, and for a new job over the changed table."""
    make, conf = TABLES[kind]
    table = make(tmp_path, name, conf)
    job = lambda out: ids(table.source(where)).write(DeltaSink(str(tmp_path / out)))  # noqa: E731
    job("o").refresh(engine=engine)
    assert held(str(tmp_path / "o")) == [1, 3]
    if kind != "column mapping":  # delta-rs doesn't write to such a table
        table.change()
        for out in ("o", "new"):  # a restarted job, and one that starts now
            job(out).refresh(engine=engine)
            assert held(str(tmp_path / out)) == [1, 4]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("kind", TABLES)
def test_a_where_that_names_the_table_is_refused(tmp_path: Path, kind: str, engine: str) -> None:
    make, conf = TABLES[kind]
    node = ids(make(tmp_path, None, conf).source("t.id = 1"))
    with pytest.raises(ValueError, match="has no struct column 't'.*write 'id' without the table"):
        node.refresh(engine=engine)


def test_a_file_is_skipped_by_the_field_only(tmp_path: Path) -> None:
    """A file's statistics say `id = 4`, which rules out `id = 1` for the table's column only."""
    table = Delta(tmp_path, "t", {})
    table.change()
    source = table.source("t.id = 1")
    assert sorted(source.snapshot().table["id"].to_pylist()) == [1, 4]
    assert source.skipped == []


def test_deeper_names_and_nulls() -> None:
    deep = pa.array(
        [{"t": {"id": 1}, "id": 7}, None, {"t": None, "id": 1}, {"t": {"id": 2}, "id": 7}]
    )
    t = pa.table({"id": pa.array([2, 1, 1, 1], INT), "t": deep, "main": deep})
    for where, kept in (("t.t.id = 1", [0]), ("main.t.id = 1", [0]), ("t.id = 7", [0, 3])):
        assert filter_rows(t, where).equals(t.take(kept)), where
        assert filter_rows(t.slice(0, 0), where).num_rows == 0


# -- conditions ---------------------------------------------------------------------------


def node_of(place: str, cond: str, **columns: pa.Array) -> Any:
    data = pa.table({"id": pa.array([1, 2], INT), **columns})
    if place == "ensures":

        @sv.transform(requires={"src": ["id > 0"]}, ensures=[cond])
        def result(src: Any) -> Any:
            return src

        return result(StaticSource(data, name="src"))

    @sv.transform(
        requires={"src": [cond]}, on_violation="quarantine" if place == "quarantine" else None
    )
    def reads(src: Any) -> Any:
        return src.select("id")

    return reads(StaticSource(data, name="src"))


PLACES = ["requires", "quarantine", "ensures"]


@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize(
    ("name", "cond"),
    [
        ("t", "t.id > 0"),
        ("t", "T.id > 0"),
        ("T", "t.id > 0"),
        ("t", '"t"."id" > 0'),
        ("t", "t.t.id > 0"),
        ("t", "id > 0 AND (id < 9 OR abs(t.id) > 0)"),
        ("main", "main.t.id > 0"),
        ("u", "u.id > 0"),
    ],
)
def test_a_condition_with_two_readings_is_refused(place: str, name: str, cond: str) -> None:
    """Every `id` is positive and every field negative: 0.13.0 ran the first six."""
    with pytest.raises(ConditionError, match="may be a field of the column .* write 'id' alone"):
        node_of(place, cond, **{name: struct(-1, -2)}).refresh(engine="polars")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("place", PLACES)
def test_a_condition_may_name_the_table(place: str, engine: str) -> None:
    """Without a column `t`, and beside a plain one, which has no fields."""
    for more in ({}, {"t": pa.array([-1, -2], INT)}):
        node = node_of(place, "t.id > 0", **more)
        node.refresh(engine=engine)
        assert sorted(node.to_arrow()["id"].to_pylist()) == [1, 2]


@pytest.mark.parametrize("column", ["id", "t"])
def test_a_condition_on_sql(column: str) -> None:
    """The result of a query in SQL, whose columns only the query says."""
    tables = {"src": {"id": "int64", "s": "struct<id: int64>"}}
    query = "SELECT id, s AS t FROM src WHERE id > 0"
    if column == "id":
        assert sv.verify(query, tables=tables, ensures=["id > 0"]).verdict is sv.Verdict.PROVED
        return
    with pytest.raises(ConditionError, match="may be a field of the column 't'"):
        sv.verify(query, tables=tables, ensures=["t.id > 0"])
    with pytest.raises(ConditionError, match="may be a field of the column 's'"):
        sv.verify(query, tables=tables, requires={"src": ["s.id > 0"]})


def test_the_qualified_names_of_a_text() -> None:
    for text, names in (
        ("t.id = 1", [("t", "id")]),
        ('"T".id IS NULL', [("T", "id")]),
        ("a.b.c.d.e.f", [tuple("abcdef")]),
        ("t.ts.year() > 1", [("t", "ts")]),
        ("CAST(t.a.b AS INT) = id", [("t", "a", "b")]),
        ("list_filter(l, x -> x.id = t.id)", [("t", "id")]),
        ("list_filter(l, lambda x: x.id = 1)", []),
        ('list_filter(l, lambda T: T.id = "t".id)', []),
        ("[x.a for x in l] = []", []),
        ("ts.year() > 1", []),
        ("(t).id = 1", []),
        ("t['id'] = 1", []),
        ("x = 't.id'", []),
        ("(", None),
    ):
        assert qualified_names(text) == names, text
    for text in ("list_filter(l, lambda T: T.id = 1)", "[T.id FOR T IN l] = []"):
        assert qualified_names(text, variables=True) == [("T", "id")]


# -- sinks of an earlier release ----------------------------------------------------------


def before(patch: pytest.MonkeyPatch) -> None:
    """The release before the fix: `t` was the name of a change feed's rows, no `where` was
    refused, and a sink's digest held no entry of #6612."""
    import duckdb

    def old(table: pa.Table, where: str) -> pa.Table:
        con = duckdb.connect()
        con.register("t", table)
        return con.sql(f"SELECT * FROM t WHERE {where}").fetch_arrow_table().cast(table.schema)

    patch.setattr("sverify.io.delta.filter_rows", old)
    patch.setattr(incremental, "MEANING_CHANGES", BEFORE)
    patch.setattr(incremental, "KNOWABLE", tuple(k for k in incremental.KNOWABLE if k in BEFORE))


def started(node: Any, engine: str = "duckdb") -> str:
    return str(node.refresh(engine=engine).nodes[0].started)


@pytest.mark.parametrize(
    ("where", "again"),
    [
        ("t.id = 1", True),
        ("T.id = 1", True),
        ("len(list_filter([t], lambda t: t.id = 1)) = 1", True),
        ("len(list_filter([t], lambda T: T.id = 1)) = 1", True),
        ("len([t FOR t IN [t] IF t.id = 1]) = 1", True),
        ("len(list_filter([t], lambda x: x.id = 1)) = 1", False),
        ("(t).id = 1", False),
        ("id < 9", False),
    ],
)
def test_a_sink_under_such_a_where_is_computed_again_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, where: str, again: bool
) -> None:
    out = str(tmp_path / "o")
    table = Delta(tmp_path, "t", FEED)
    node = lambda: ids(table.source(where)).write(DeltaSink(out))  # noqa: E731
    with monkeypatch.context() as patch:
        before(patch)
        started(node())
        table.change()
        started(node())
        stored = held(out)
    if again:
        assert stored == [1, 3]  # row 4 is missing, and the deleted row 3 is there
    assert ("#6612" in started(node())) is again
    assert held(out) == ([1, 4] if where != "id < 9" else [1, 2, 4, 5])
    assert started(node()).startswith("resumed")


def test_a_sink_whose_source_forgot_rows_stops(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Computing it again would drop the final buckets whose rows the source deleted."""
    path, out = str(tmp_path / "s"), str(tmp_path / "o")
    start = dt.datetime(2026, 1, 1)

    @sv.transform(requires={"t": [sv.arrives_within("ts", dt.timedelta(hours=3))]})
    def hourly(t: Any) -> Any:
        return t.group_by(h=t.ts.truncate("h")).agg(n=t.count())

    def put(*hours: int) -> None:
        ts = pa.array([start + dt.timedelta(hours=h) for h in hours], pa.timestamp("us"))
        table = pa.table({"ts": ts, "t": struct(*[1] * len(hours))})
        write_deltalake(path, table, mode="append", configuration=FEED)

    def node() -> Any:
        return hourly(DeltaSource(path, name="t", where="t.id = 1")).write(DeltaSink(out))

    with monkeypatch.context() as patch:
        before(patch)
        # The rows have no column `id`, so the old release read the field here too.
        for hours in ((0, 1, 5, 9, 10), (11,)):
            put(*hours)
            started(node())
        DeltaTable(path).delete("ts < '2026-01-01T03:00:00'")
        started(node())
    stored = DeltaTable(out).to_pyarrow_table()
    with pytest.raises(sv.errors.SinkKept):
        node().refresh(engine="duckdb")
    assert DeltaTable(out).to_pyarrow_table().equals(stored)


@pytest.mark.parametrize("place", ["requires", "quarantine"])
def test_a_node_under_such_a_condition_is_written_anew(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, place: str
) -> None:
    """The old definition is refused, and the one with the bare name is computed again."""
    out = str(tmp_path / "o")
    columns = {"t": struct(-1, -2)}
    with monkeypatch.context() as patch:
        patch.setattr("sverify.report._refuse_a_field", lambda *_: None)
        node_of(place, "t.id > 0", **columns).write(DeltaSink(out)).refresh(engine="polars")
    with pytest.raises(ConditionError):
        node_of(place, "t.id > 0", **columns).write(DeltaSink(out)).refresh(engine="polars")
    node = node_of(place, "id > 0", **columns).write(DeltaSink(out))
    node.refresh(engine="polars")
    assert held(out) == [1, 2]
