"""Text and binary values inside a struct, list or map, in a file that lays them out in another
way than the table's schema says (#6611). delta-rs writes `string_view` and `binary_view` when
it rewrites a file for a delete or an update, and from 1.7.0 also for a compaction."""

from collections.abc import Callable
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify._scan import widens
from sverify.io import DeltaSink, DeltaSource

INT, TEXT = pa.int64(), pa.string()


def struct(t: pa.DataType, nullable: bool = True) -> pa.DataType:
    return pa.struct([pa.field("p", t, nullable), ("n", INT)])


KINDS: dict[str, tuple[pa.DataType, Any]] = {
    "struct": (struct(TEXT), {"p": "a", "n": 1}),
    "binary": (struct(pa.binary()), {"p": b"\x00\xff", "n": 1}),
    "list in a struct": (struct(pa.list_(TEXT)), {"p": ["a", None], "n": None}),
    "struct in a struct": (struct(struct(TEXT)), {"p": {"p": "a", "n": 2}, "n": 1}),
    "struct in a list": (pa.list_(struct(TEXT)), [{"p": "a", "n": 1}, None]),
    "struct in a map": (pa.map_(TEXT, struct(TEXT)), [("k", {"p": "a", "n": 1})]),
    "NULL field": (struct(TEXT), {"p": None, "n": 1}),
    "NULL struct": (struct(TEXT), None),
}
REWRITES: dict[str, Callable[[DeltaTable], object]] = {
    "delete": lambda t: t.delete("id = 1"),
    "update": lambda t: t.update(updates={"id": "5"}, predicate="id = 1"),
    "compact": lambda t: t.optimize.compact(),
}


@sv.transform()
def counts(t):
    return t.group_by("id").aggregate(n=t.count())


@sv.transform()
def whole(t):
    return t.select("id", "s")


def table(kind: str, *ids: int) -> pa.Table:
    t, value = KINDS[kind]
    return pa.table({"id": pa.array(ids, INT), "s": pa.array([value] * len(ids), t)})


def by_id(t: pa.Table) -> list[dict]:
    return sorted(t.to_pylist(), key=lambda r: r["id"])


@pytest.mark.parametrize("rewrite", REWRITES)
@pytest.mark.parametrize("kind", KINDS)
def test_a_refresh_after_delta_rs_wrote_a_file_again(tmp_path, kind, rewrite):
    """A running node and a new one, on Polars: DuckDB and Spark select no struct."""
    path = str(tmp_path / "t")
    for ids in ((1, 2), (3,)):
        write_deltalake(path, table(kind, *ids), mode="append")
    nodes = [whole(DeltaSource(path, name="t"))]
    nodes[0].refresh(engine="polars")
    REWRITES[rewrite](DeltaTable(path))
    files = [pq.read_schema(f).field("s").type for f in DeltaTable(path).file_uris()]
    # delta-rs leaves a map as it is, and a compaction wrote plain text before 1.7.0.
    if kind != "struct in a map" and rewrite != "compact":
        assert any("view" in str(t) for t in files)  # else this tests nothing
    nodes.append(whole(DeltaSource(path, name="t")))
    want = by_id(DeltaTable(path).to_pyarrow_table())
    for node in nodes:
        node.refresh(engine="polars")
        assert by_id(node.to_arrow()) == want


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("kind", ["struct", "binary"])
def test_a_query_that_does_not_use_the_column(tmp_path, kind, engine):
    path = str(tmp_path / "t")
    write_deltalake(path, table(kind, 1, 2, 2))
    node = counts(DeltaSource(path, name="t"))
    node.refresh(engine=engine)
    DeltaTable(path).delete("id = 1")
    node.refresh(engine=engine)
    assert node.to_arrow().to_pylist() == [{"id": 2, "n": 2}]


def test_a_sink_with_such_a_column_goes_on(tmp_path):
    """delta-rs writes the sink's own files again at each delete, and a node reads that sink."""
    path, out = str(tmp_path / "t"), str(tmp_path / "o")
    write_deltalake(path, table("struct", 1, 2))
    first = whole(DeltaSource(path, name="t")).write(DeltaSink(out, name="o"))
    first.refresh(engine="polars")
    then = counts(DeltaSource(out, name="t"))
    then.refresh(engine="polars")
    DeltaTable(path).delete("id = 1")
    first.refresh(engine="polars")
    then.refresh(engine="polars")
    write_deltalake(path, table("struct", 3), mode="append")
    first.refresh(engine="polars")
    then.refresh(engine="polars")
    held = DeltaTable(out).to_pyarrow_table()
    assert by_id(held) == by_id(table("struct", 2, 3))
    assert by_id(then.to_arrow()) == [{"id": 2, "n": 1}, {"id": 3, "n": 1}]


def test_only_the_layout_may_differ_inside_a_struct_or_map():
    """No engine is shown to widen a number there, and a cast goes by the field's name."""
    view, large = pa.string_view(), pa.large_string()
    for held in (view, large):
        assert widens(struct(held), struct(TEXT))
        assert widens(pa.list_(struct(held)), pa.large_list(struct(TEXT)))
        assert widens(pa.map_(held, struct(held)), pa.map_(TEXT, struct(TEXT)))
    assert widens(struct(view, nullable=False), struct(TEXT))
    for held, want in (
        (struct(pa.int32()), struct(INT)),
        (struct(pa.float32()), struct(pa.float64())),
        (struct(pa.list_(pa.int32())), struct(pa.list_(INT))),
        (pa.map_(TEXT, pa.int32()), pa.map_(TEXT, INT)),
        (struct(pa.binary_view()), struct(TEXT)),
        (struct(view), struct(TEXT, nullable=False)),
        (pa.struct([("n", INT), ("p", view)]), struct(TEXT)),
        (pa.struct([("p", view)]), struct(TEXT)),
        (pa.struct([("P", view), ("n", INT)]), struct(TEXT)),
        (struct(view), TEXT),
    ):
        assert not widens(held, want), (held, want)
