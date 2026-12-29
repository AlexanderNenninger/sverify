"""A NULL struct with a NOT NULL field (#6614): an engine marks the field NULL as well, and
Arrow's own cast to the table's schema then refuses it."""

from collections.abc import Callable
from typing import Any

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from pyiceberg.catalog.sql import SqlCatalog

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify._to_schema import to_schema
from sverify.incremental import fitted
from sverify.io import DeltaSource, IcebergSource

INT, TEXT = pa.int64(), pa.string()


def need(name: str, t: pa.DataType) -> pa.Field:
    return pa.field(name, t, nullable=False)


ROW = pa.struct([need("p", INT), ("q", INT)])
KINDS: dict[str, tuple[pa.DataType, list[Any]]] = {
    "struct": (ROW, [None, {"p": 1, "q": None}]),
    "text": (pa.struct([need("p", TEXT)]), [None, {"p": "a"}, {"p": ""}]),
    "in a list": (pa.list_(ROW), [[None, {"p": 1, "q": 2}], None, [], [{"p": 3, "q": None}]]),
    "in a map": (pa.map_(TEXT, ROW), [[("k", None), ("l", {"p": 1, "q": 2})], None, []]),
    "in a struct": (pa.struct([("s", ROW), ("n", INT)]), [None, {"s": None, "n": 1}]),
    "a struct": (pa.struct([need("s", ROW)]), [None, {"s": {"p": 1, "q": None}}]),
    "a list": (pa.struct([need("l", pa.list_(need("e", INT)))]), [None, {"l": [1, 2]}, {"l": []}]),
    "a map": (pa.struct([need("m", pa.map_(TEXT, INT))]), [None, {"m": [("k", 1)]}]),
}
MORE: dict[str, tuple[pa.DataType, list[Any]]] = {
    "large list": (pa.large_list(ROW), [[None], None, [{"p": 1, "q": 2}]]),
    "bool": (pa.struct([need("p", pa.bool_())]), [None, {"p": True}, {"p": False}]),
    "view": (pa.struct([need("p", pa.string_view())]), [None, {"p": "longer than twelve"}]),
    "dictionary": (pa.struct([need("p", pa.dictionary(pa.int32(), TEXT))]), [None, {"p": "a"}]),
    "empty struct": (pa.struct([need("p", pa.struct([]))]), [None, {"p": {}}]),
}
FALSE: dict[str, tuple[pa.DataType, list[Any]]] = {
    "struct": (ROW, [None, {"p": None, "q": 1}]),
    "in a list": (pa.list_(ROW), [None, [None, {"p": None, "q": 2}]]),
    "in a map": (pa.map_(TEXT, ROW), [None, [("k", {"p": None, "q": 2})]]),
    "in a struct": (pa.struct([("s", ROW)]), [None, {"s": {"p": None, "q": 1}}]),
    "a struct": (pa.struct([need("s", ROW)]), [None, {"s": None}]),
    # Arrow's own cast lets these two through, where no struct in the column is NULL.
    "an element": (pa.struct([need("l", pa.list_(need("e", INT)))]), [None, {"l": [1, None]}]),
    "a map's value": (
        pa.struct([need("m", pa.map_(TEXT, need("value", INT)))]),
        [None, {"m": [("k", None)]}],
    ),
}


def loose(t: pa.DataType) -> pa.DataType:
    """`t` as an engine gives it back: nothing in it is NOT NULL."""
    if pa.types.is_struct(t):
        return pa.struct([pa.field(f.name, loose(f.type)) for f in t])
    if pa.types.is_map(t):
        return pa.map_(t.key_type, loose(t.item_type))
    if pa.types.is_list(t) or pa.types.is_large_list(t):
        return pa.list_(loose(t.value_type))
    return t


def marked(t: pa.DataType, values: list[Any]) -> pa.Array:
    """`values` with each field of a NULL struct marked NULL, as DuckDB gives them."""
    a = pa.array(values, loose(t))
    return a if not pa.types.is_struct(a.type) else _marked(a)


def _marked(a: pa.Array) -> pa.Array:
    if not pa.types.is_struct(a.type) or not a.type.num_fields:
        return a
    parts = [_marked(x) for x in a.flatten()]
    return pa.StructArray.from_arrays(parts, fields=[*a.type], mask=a.is_null())


@pytest.mark.parametrize("cut", [0, 1])
@pytest.mark.parametrize("name", [*KINDS, *MORE])
def test_the_values_stay(name: str, cut: int) -> None:
    """Also of a slice, of two chunks and of none."""
    t, values = (KINDS | MORE)[name]
    schema = pa.schema([("s", t)])
    a = marked(t, [*values, *values])[cut:]
    for chunks in ([a], [a, a[1:]], []):
        got = to_schema(pa.table({"s": pa.chunked_array(chunks, a.type)}), schema)
        got.validate(full=True)
        assert got.schema == schema
        want = [v for c in chunks for v in c.to_pylist()]
        assert got["s"].to_pylist() == want
        if name not in ("dictionary", "empty struct"):
            again = got.cast(schema)  # as rows that pyarrow built, which its own cast takes
            assert again["s"].to_pylist() == want


@pytest.mark.parametrize("name", FALSE)
def test_a_real_null_in_a_not_null_field_still_stops(name: str) -> None:
    t, values = FALSE[name]
    with pytest.raises(pa.ArrowInvalid, match=r"NOT NULL and holds a NULL|non-nullable"):
        to_schema(pa.table({"s": marked(t, values)}), pa.schema([("s", t)]))


@pytest.mark.parametrize("name", KINDS)
def test_a_sinks_rows_keep_such_values(name: str) -> None:
    """`fitted`, which also stops a value that would lose digits, casts by the same rule."""
    t, values = KINDS[name]
    out = fitted(pa.table({"n": marked(t, values)}), pa.schema([("s", t)]))
    assert out.schema.field("s").type == t
    assert out.column("s").to_pylist() == pa.array(values, t).to_pylist()


def test_another_failure_of_the_cast_stays_arrows() -> None:
    schema = pa.schema([("s", ROW), ("n", pa.int8())])
    rows = pa.table({"s": marked(ROW, [None]), "n": pa.array([300], INT)})
    with pytest.raises(pa.ArrowInvalid, match="300"):
        to_schema(rows, schema)


@sv.transform()
def counts(t):
    return t.group_by("id").aggregate(n=t.count())


@sv.transform()
def whole(t):
    return t.select("id", "s")


def _delta(tmp_path: Any, rows: Callable[..., pa.Table], feed: bool) -> tuple[Any, ...]:
    path = str(tmp_path / "t")
    write_deltalake(
        path, rows(1, 2), configuration={"delta.enableChangeDataFeed": "true"} if feed else None
    )
    return (
        lambda where: DeltaSource(path, name="t", where=where),
        lambda: DeltaTable(path).delete("id = 1"),
        lambda: write_deltalake(path, rows(3), mode="append"),
    )


def _iceberg(tmp_path: Any, rows: Callable[..., pa.Table]) -> tuple[Any, ...]:
    catalog = SqlCatalog("c", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    catalog.create_namespace("db")
    catalog.create_table("db.t", schema=rows(1).schema).append(rows(1, 2))
    return (
        lambda where: IcebergSource(catalog, "db.t", name="t", where=where),
        lambda: catalog.load_table("db.t").delete("id = 1"),
        lambda: catalog.load_table("db.t").append(rows(3)),
    )


@pytest.mark.parametrize("where", [None, "id < 9"])
@pytest.mark.parametrize("table", ["delta", "delta's change feed", "iceberg"])
@pytest.mark.parametrize("kind", ["struct", "in a list", "in a map", "a struct"])
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_node_over_such_a_table(tmp_path, engine, kind, table, where) -> None:
    """At the first load, after a delete and after an append; then for a new job."""
    if engine == "duckdb" and kind == "in a list":
        pytest.skip("its SQL refuses a table with such a column")
    t, values = KINDS[kind]

    def rows(*ids: int) -> pa.Table:
        return pa.table({"id": pa.array(ids, INT), "s": pa.array([values[0]] * len(ids), t)})

    made = _iceberg(tmp_path, rows) if table == "iceberg" else _delta(tmp_path, rows, "'" in table)
    source, delete, append = made
    query = whole if engine == "polars" else counts  # DuckDB's SQL selects no struct
    node = query(source(where))
    for step, ids in ((lambda: None, [1, 2]), (delete, [2]), (append, [2, 3])):
        step()
        for n in (node, query(source(where))):
            n.refresh(engine=engine)
            got = sorted(n.to_arrow().to_pylist(), key=lambda r: r["id"])
            want = rows(*ids).to_pylist() if query is whole else [{"id": i, "n": 1} for i in ids]
            assert got == want


@pytest.mark.parametrize("audit", [False, True])
@pytest.mark.parametrize("value", ["a value", "NULL"])
@pytest.mark.parametrize("table", ["delta", "delta's change feed", "iceberg"])
@pytest.mark.parametrize("kind", ["struct", "in a struct", "a list"])
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_node_that_doesnt_read_the_column(tmp_path, engine, kind, table, value, audit) -> None:
    """The store fills a column that no view reads with NULLs (#6633)."""
    t, values = KINDS[kind]
    held = values[1] if value == "a value" else None

    def rows(*ids: int) -> pa.Table:
        return pa.table({"id": pa.array(ids, INT), "s": pa.array([held] * len(ids), t)})

    made = _iceberg(tmp_path, rows) if table == "iceberg" else _delta(tmp_path, rows, "'" in table)
    source, delete, append = made
    node = counts(source("id < 9"))
    for step, ids in ((lambda: None, [1, 2]), (append, [1, 2, 3]), (delete, [2, 3])):
        step()
        node.refresh(engine=engine, audit=audit)
        got = sorted(node.to_arrow().to_pylist(), key=lambda r: r["id"])
        assert got == [{"id": i, "n": 1} for i in ids]
