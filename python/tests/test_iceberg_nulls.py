"""pyiceberg 0.12 makes a NULL list of structs, or a NULL map with struct values, an empty one
(`PI-3`, #5794). sverify refuses what would lose one, and only what reads the column (ruling
653). The refusal ends with the release of pyiceberg that keeps them."""

import json
import warnings
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pyiceberg.io.pyarrow as projection
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _
from pyiceberg.catalog.sql import SqlCatalog

import sverify as sv
from sverify._unsupported import SverifyWarning
from sverify.errors import UnsupportedError
from sverify.io import DeltaSink, DeltaSource, IcebergSink, IcebergSource, StaticSource
from sverify.io._iceberg_nulls import loses

INT = pa.int64()
S = pa.struct([("a", INT)])
L = pa.list_(S)
LOST: dict[str, tuple[pa.DataType, Any]] = {
    "list of structs": (L, [{"a": 1}]),
    "such a list in a struct": (pa.struct([("l", L)]), {"l": [{"a": 1}]}),
    "map to a struct": (pa.map_(INT, S), [(1, {"a": 1})]),
    "list of structs with a list": (pa.list_(pa.struct([("l", pa.list_(INT))])), [{"l": [1]}]),
}
KEPT: dict[str, tuple[pa.DataType, Any]] = {
    "list": (pa.list_(INT), [1]),
    "list of lists of structs": (pa.list_(L), [[{"a": 1}]]),
    "map to a list of structs": (pa.map_(INT, L), [(1, [{"a": 1}])]),
    "struct": (S, {"a": 1}),
}


def _null(t: pa.DataType) -> Any:
    """A value that has a NULL list or map: the value itself, or the one in a struct."""
    return {"l": None} if t == LOST["such a list in a struct"][0] else None


def _table(t: pa.DataType, *values: Any, start: int = 0) -> pa.Table:
    ids = pa.array(range(start, start + len(values)), INT)
    return pa.table({"id": ids, "v": pa.array(values, t)})


@pytest.fixture
def catalog(tmp_path):
    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    return cat


@pytest.fixture
def mended(monkeypatch):
    """A pyiceberg that keeps the NULLs, once called; what its fixes do (#4065, #4118)."""

    def keeping(old):
        def visit(self, of, array, *parts):
            out = old(self, of, array, *parts)
            if array is None or out is None or not array.null_count:
                return out
            pairs = zip(array.is_null().to_pylist(), out.to_pylist(), strict=True)
            return pa.array([None if null else x for null, x in pairs], out.type)

        return visit

    def mend() -> None:
        visitor = projection.ArrowProjectionVisitor
        monkeypatch.setattr(visitor, "list", keeping(visitor.list))
        monkeypatch.setattr(visitor, "map", keeping(visitor.map))
        loses.cache_clear()

    yield mend
    loses.cache_clear()


def _add(catalog, name: str, rows: pa.Table, path) -> None:
    """Add `rows` as a file that another writer made: with the table's field ids, so that the
    engines read it themselves, or without where its name mapping gives them."""
    t = catalog.load_table(name)
    schema = t.schema().as_arrow()
    columns = [rows[f.name].cast(f.type) for f in schema]
    pq.write_table(pa.Table.from_arrays(columns, schema=schema), path)
    if t.properties.get("schema.name-mapping.default") is None:
        file = projection.parquet_file_to_data_file(t.io, t.metadata, f"file://{path}")
        with t.transaction() as tx, tx.update_snapshot().fast_append() as snapshot:
            snapshot.append_data_file(file)
    else:
        pq.write_table(rows, path)
        t.add_files([f"file://{path}"])


def _create(catalog, name: str, schema: pa.Schema, *, ids: bool) -> None:
    t = catalog.create_table(name, schema=schema)
    if not ids:
        with t.transaction() as tx:
            names = t.schema().name_mapping.model_dump_json()
            tx.set_properties({"schema.name-mapping.default": names})


def _rows(table: pa.Table) -> list[dict]:
    return sorted(table.to_pylist(), key=repr)


@sv.transform()
def keep(t):
    return t.select("id", "v")


@sv.transform()
def ids(t):
    return t.select("id")


def test_the_pinned_pyiceberg_loses_nulls():
    """When this fails, the installed pyiceberg has both fixes: remove `_iceberg_nulls` with its
    uses, `noting_lost` and `Pipeline._refuse_lost` (#5794). `#5794` stays in `MEANING_CHANGES`."""
    assert {k: loses(t) for k, (t, _v) in (LOST | KEPT).items()} == {
        **dict.fromkeys(LOST, True),
        **dict.fromkeys(KEPT, False),
    }


def test_a_pyiceberg_with_the_fixes_is_trusted(mended):
    mended()
    assert not any(loses(t) for t, _v in (LOST | KEPT).values())


@pytest.mark.parametrize("kind", LOST | KEPT)
def test_a_sink_refuses_the_null_before_it_writes(catalog, tmp_path, kind):
    of, value = (LOST | KEPT)[kind]
    empty = {"l": []} if kind == "such a list in a struct" else (value if of == S else [])
    good = _table(of, value, empty)
    write_deltalake(tmp_path / "s", good, configuration={"delta.enableChangeDataFeed": "true"})
    source = DeltaSource(str(tmp_path / "s"), name="t")
    keep(source).write(IcebergSink(catalog, "db.o")).refresh(engine="polars")
    before = catalog.load_table("db.o").metadata
    assert _rows(catalog.load_table("db.o").scan().to_arrow()) == _rows(good)
    write_deltalake(tmp_path / "s", _table(of, _null(of), start=2), mode="append")
    node = keep(source).write(IcebergSink(catalog, "db.o"))
    new = keep(source).write(IcebergSink(catalog, "db.new"))
    if kind in KEPT:
        node.refresh(engine="polars")
        assert len(_rows(catalog.load_table("db.o").scan().to_arrow())) == 3
        return
    with pytest.raises(UnsupportedError, match="would store other values in column 'v'"):
        node.refresh(engine="polars")
    assert catalog.load_table("db.o").metadata == before
    with pytest.raises(UnsupportedError, match="Nothing was written"):
        new.refresh(engine="polars")
    assert not catalog.table_exists("db.new")


@pytest.mark.parametrize("has_ids", [True, False])
@pytest.mark.parametrize("kind", LOST | KEPT)
def test_a_source_refuses_only_what_reads_the_null(catalog, tmp_path, kind, has_ids):
    of, value = (LOST | KEPT)[kind]
    schema = _table(of).schema
    _create(catalog, "db.s", schema, ids=has_ids)
    _add(catalog, "db.s", _table(of, value, value), tmp_path / "a.parquet")
    source = IcebergSource(catalog, "db.s", name="t")
    # A nullable column with no NULL is read: the footer says so, or the file's values.
    assert len(source.snapshot().table) == 2
    empty = _table(of, {"l": []} if kind == "such a list in a struct" else value, start=2)
    _add(catalog, "db.s", empty, tmp_path / "b.parquet")
    assert len(source.snapshot().table) == 3
    whole = keep(source).write(DeltaSink(str(tmp_path / "o")))
    whole.refresh(engine="polars")
    part = ids(source).write(DeltaSink(str(tmp_path / "ids")))
    part.refresh(engine="polars")
    since = source.latest()
    _add(catalog, "db.s", _table(of, _null(of), start=3), tmp_path / "c.parquet")
    part.refresh(engine="polars")
    again = ids(IcebergSource(catalog, "db.s", name="t"))
    again.refresh(engine="polars")
    assert again.to_arrow().num_rows == 4
    assert DeltaTable(str(tmp_path / "ids")).to_pyarrow_table().num_rows == 4
    if kind in KEPT:
        whole.refresh(engine="polars")
        assert _null(of) in source.snapshot().table["v"].to_pylist()
        return
    said = r"column 'v' may have one: .*c\.parquet holds one"
    with pytest.raises(UnsupportedError, match=said):
        source.snapshot()
    with pytest.raises(UnsupportedError, match=said):
        source.changes(since)
    with pytest.raises(UnsupportedError, match=said):
        whole.refresh(engine="polars")
    assert DeltaTable(str(tmp_path / "o")).to_pyarrow_table().num_rows == 3


def test_a_first_load_reads_the_null_where_the_engine_reads_the_files(catalog, tmp_path):
    """Files with field ids are Polars's to read, and it keeps the NULL."""
    _create(catalog, "db.s", _table(L).schema, ids=True)
    _add(catalog, "db.s", _table(L, None, []), tmp_path / "a.parquet")
    node = keep(IcebergSource(catalog, "db.s", name="t"))
    node.refresh(engine="polars")
    assert _rows(node.to_arrow()) == [{"id": 0, "v": None}, {"id": 1, "v": []}]


@pytest.mark.parametrize("audit", [False, True])
def test_a_deleted_row_with_the_null_is_refused_by_name(catalog, tmp_path, audit):
    """Polars loaded the NULL and pyiceberg deletes `[]`, so no row is found, also where the
    node doesn't read the column. An audit applies the change earlier than the refresh does."""
    _create(catalog, "db.s", _table(L).schema, ids=True)
    _add(catalog, "db.s", _table(L, None, [{"a": 1}]), tmp_path / "a.parquet")
    node = ids(IcebergSource(catalog, "db.s", name="t")).write(DeltaSink(str(tmp_path / "o")))
    node.refresh(engine="polars")
    t = catalog.load_table("db.s")
    (old,) = [task.file for task in t.scan().plan_files()]
    left = _table(L, [{"a": 1}], start=1).cast(t.schema().as_arrow())
    pq.write_table(left, tmp_path / "b.parquet")
    new = projection.parquet_file_to_data_file(t.io, t.metadata, f"file://{tmp_path}/b.parquet")
    with t.transaction() as tx, tx.update_snapshot().overwrite() as snapshot:
        snapshot.delete_data_file(old)
        snapshot.append_data_file(new)
    with pytest.raises(UnsupportedError, match="column 'v' may have one"):
        node.refresh(engine="polars", audit=audit)
    assert DeltaTable(str(tmp_path / "o")).to_pyarrow_table().num_rows == 2


def _distinct(t):
    return t.select("id").distinct()


def _count(t):
    return t.group_by("id").aggregate(n=t.count())


def _refreshed(catalog, tmp_path, kind: str, query: Any) -> list[dict]:
    """The rows of `query` over a table `t` that another writer adds the NULL to."""
    of, value = LOST[kind]
    _create(catalog, "db.s", _table(of).schema, ids=True)
    _add(catalog, "db.s", _table(of, value, value), tmp_path / "a.parquet")
    step = sv.sql(query, name="t") if isinstance(query, str) else query
    source = IcebergSource(catalog, "db.s", name="t")
    node = source.pipe(step).write(DeltaSink(str(tmp_path / "o")))
    node.refresh(engine="polars")
    _add(catalog, "db.s", _table(of, _null(of), start=1), tmp_path / "b.parquet")
    node.refresh(engine="polars")
    return _rows(DeltaTable(str(tmp_path / "o")).to_pyarrow_table())


@pytest.mark.parametrize("kind", LOST)
@pytest.mark.parametrize(
    "query, want",
    [
        ("SELECT sum(id) AS total FROM t", [{"total": 2}]),
        ("SELECT DISTINCT id FROM t", [{"id": 0}, {"id": 1}]),
        (_count, [{"id": 0, "n": 1}, {"id": 1, "n": 2}]),
    ],
    ids=["sum", "distinct", "ibis"],
)
def test_an_aggregate_that_does_not_read_the_column_goes_on(catalog, tmp_path, kind, query, want):
    """Its plan leaves the column out, and what it reads is the plan's to say (ruling 656). The
    message names the last two instead of an Ibis `distinct()`."""
    assert _refreshed(catalog, tmp_path, kind, query) == want


@pytest.mark.parametrize(
    "query",
    [
        "SELECT count(v) AS n FROM t",
        "SELECT DISTINCT * FROM t",
        lambda t: t.select("id").distinct(),
    ],
    ids=["count", "whole rows", "ibis distinct"],
)
def test_an_aggregate_whose_plan_names_the_column_is_refused(catalog, tmp_path, query):
    """The plan of the Ibis `distinct()` names every column of the table, though it needs `id`
    alone (#6584)."""
    with pytest.raises(UnsupportedError, match="column 'v' may have one.*write it as SQL's"):
        _refreshed(catalog, tmp_path, "list of structs", query)


def test_a_distinct_over_a_stored_select_goes_on(catalog, tmp_path):
    """The other way that the message names."""
    _create(catalog, "db.s", _table(L).schema, ids=True)
    _add(catalog, "db.s", _table(L, []), tmp_path / "a.parquet")
    some = ids(IcebergSource(catalog, "db.s", name="t")).write(DeltaSink(str(tmp_path / "ids")))
    node = sv.transform()(_distinct)(some).write(DeltaSink(str(tmp_path / "o")))
    node.refresh(engine="polars")
    _add(catalog, "db.s", _table(L, None, start=1), tmp_path / "b.parquet")
    node.refresh(engine="polars")
    assert DeltaTable(str(tmp_path / "o")).to_pyarrow_table().num_rows == 2


def test_a_condition_or_a_quarantine_reads_the_column(catalog, tmp_path):
    _create(catalog, "db.s", _table(L).schema, ids=False)
    _add(catalog, "db.s", _table(L, None, []), tmp_path / "a.parquet")
    source = IcebergSource(catalog, "db.s", name="t")
    conditioned = sv.transform(requires={"t": [_.v.length() < 9]})(lambda t: t.select("id"))
    with pytest.raises(UnsupportedError, match="column 'v'"):
        conditioned(source).refresh(engine="polars")
    aside = sv.transform(requires={"t": [_.id > 0]}, on_violation="quarantine")(
        lambda t: t.select("id")
    )
    with pytest.raises(UnsupportedError, match="column 'v'"):
        aside(source).write(DeltaSink(str(tmp_path / "o"))).refresh(engine="polars")


def test_a_null_in_a_deleted_row_is_refused_too(catalog, tmp_path):
    """More than needed (ruling 653, R5): the look into a file doesn't apply its deletes."""
    sink = IcebergSink(catalog, "db.o")
    keep(StaticSource(_table(L, [], [{"a": 1}]), name="t")).write(sink).refresh(engine="polars")
    _add(catalog, "db.o", _table(L, None, [], start=7), tmp_path / "a.parquet")
    t = catalog.load_table("db.o")
    from sverify.io.iceberg import _commit_rows, _position_deletes, _tasks

    path = f"file://{tmp_path}/a.parquet"
    file = _tasks(t, t.current_snapshot())[path].file
    with t.transaction() as tx:
        _commit_rows(tx, t, [], _position_deletes(t, {path: [0]}, {path: file}), {})
    assert catalog.load_table("db.o").scan().to_arrow()["id"].to_pylist().count(7) == 0
    with pytest.raises(UnsupportedError, match="perhaps in a row that was deleted"):
        IcebergSource(catalog, "db.o").snapshot()


def test_the_column_is_found_by_its_id(catalog, tmp_path):
    """A rename keeps the field; a name used again is another field, which the older file
    lacks and pyiceberg rightly gives as NULL (ruling 653, R6)."""
    _create(catalog, "db.s", _table(L).schema, ids=True)
    _add(catalog, "db.s", _table(L, None, []), tmp_path / "a.parquet")
    t = catalog.load_table("db.s")
    kind = t.schema().find_field("v").field_type
    with t.update_schema() as update:
        update.rename_column("v", "w")
    with pytest.raises(UnsupportedError, match="column 'w'"):
        IcebergSource(catalog, "db.s").snapshot()
    with t.update_schema() as update:
        update.add_column("v", kind)
    with t.update_schema() as update:
        update.delete_column("w")
    assert IcebergSource(catalog, "db.s").snapshot().table["v"].to_pylist() == [None, None]


@pytest.mark.parametrize("kind", LOST)
def test_a_column_added_later_is_null_in_the_older_files(catalog, tmp_path, kind):
    """Such a file has ids, and not this one. pyiceberg gives NULL there, not an empty value
    (ruling 653, A6)."""
    of, value = LOST[kind]
    flat = pa.schema([("id", INT)])
    _create(catalog, "db.s", flat, ids=True)
    _add(catalog, "db.s", pa.table({"id": [0, 1]}, flat), tmp_path / "a.parquet")
    donor = catalog.create_table("db.donor", schema=_table(of).schema)
    with catalog.load_table("db.s").update_schema() as update:
        update.add_column("v", donor.schema().find_field("v").field_type)
    _add(catalog, "db.s", _table(of, value, start=2), tmp_path / "b.parquet")
    got = {r["id"]: r["v"] for r in IcebergSource(catalog, "db.s").snapshot().table.to_pylist()}
    assert got == {0: None, 1: None, 2: value}
    node = keep(IcebergSource(catalog, "db.s", name="t"))
    node.refresh(engine="polars")
    assert _rows(node.to_arrow()) == _rows(IcebergSource(catalog, "db.s").snapshot().table)


@pytest.mark.parametrize("how", ["two tables", "another name mapping"])
def test_what_one_look_found_is_no_answer_for_another_column(catalog, tmp_path, how):
    """A file without ids has `x` and a NULL `v`. Each table, or mapping, gives the ids 1 and 2
    to these columns the other way round, so an answer by file and id is the other column's."""
    path = tmp_path / "shared.parquet"
    rows = {"x": pa.array([[{"a": 1}]], L), "v": pa.array([None], L)}
    pq.write_table(pa.table(rows), path)

    def made(name: str, *columns: str) -> Any:
        t = catalog.create_table(name, schema=pa.schema([(c, L) for c in columns]))
        t.add_files([f"file://{path}"])
        return t

    def refused(name: str) -> None:
        with pytest.raises(UnsupportedError, match="column 'v' may have one"):
            IcebergSource(catalog, name, name="t").snapshot()

    first = made("db.p", "x", "v")
    refused("db.p")
    if how == "two tables":
        made("db.q", "v", "x")
        refused("db.q")
        return
    key = "schema.name-mapping.default"
    mapping = json.loads(first.properties[key])
    for field in mapping:
        field["names"] = [{"x": "v", "v": "x"}[n] for n in field["names"]]
    with first.transaction() as tx:
        tx.set_properties({key: json.dumps(mapping)})
    # The table's `x` is the file's `v` now.
    with pytest.raises(UnsupportedError, match="column 'x' may have one"):
        IcebergSource(catalog, "db.p", name="t").snapshot()


def test_a_file_whose_ids_nothing_gives_is_refused(catalog, tmp_path):
    _create(catalog, "db.s", _table(L).schema, ids=False)
    _add(catalog, "db.s", _table(L, []), tmp_path / "a.parquet")
    with catalog.load_table("db.s").transaction() as tx:
        tx.remove_properties("schema.name-mapping.default")
    with pytest.raises(UnsupportedError, match="has no field ids"):
        IcebergSource(catalog, "db.s").snapshot()


def test_a_compaction_leaves_the_null_alone(catalog, tmp_path):
    sink = IcebergSink(catalog, "db.o")
    keep(StaticSource(_table(L, []), name="t")).write(sink).refresh(engine="polars")
    _add(catalog, "db.o", _table(L, None, start=7), tmp_path / "a.parquet")
    before = catalog.load_table("db.o").metadata
    with pytest.warns(SverifyWarning, match=r"leaves .*a\.parquet as they are.*holds one"):
        sink.maintain()
    assert catalog.load_table("db.o").metadata == before


def test_a_restarted_sink_reads_its_own_rows(catalog, tmp_path):
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(tmp_path / "s", _table(L, [], [{"a": 1}]), configuration=feed)

    def job():
        source = DeltaSource(str(tmp_path / "s"), name="t")
        return keep(source).write(IcebergSink(catalog, "db.o"))

    job().refresh(engine="polars")
    DeltaTable(str(tmp_path / "s")).delete("id = 0")
    # A change that deletes writes a table with such a column anew (#5734).
    assert job().refresh(engine="polars").writes[0].mode == "overwrite"
    assert _rows(catalog.load_table("db.o").scan().to_arrow()) == [{"id": 1, "v": [{"a": 1}]}]
    _add(catalog, "db.o", _table(L, None, start=7), tmp_path / "a.parquet")
    # Another writer's rows aren't read: the node's replace them.
    job().refresh(engine="polars")
    assert _rows(catalog.load_table("db.o").scan().to_arrow()) == [{"id": 1, "v": [{"a": 1}]}]


@pytest.mark.parametrize("has_ids", [True, False])
@pytest.mark.parametrize("sink", ["delta", "iceberg"])
def test_rows_of_a_lost_null_are_computed_again(
    catalog, tmp_path, mended, monkeypatch, sink, has_ids
):
    """A node of an earlier release stored `[]` for a NULL. A filter and a count per group kept a
    deleted row for good, without a stop: the retraction, computed from the NULL, met neither.
    So #5794 is in `MEANING_CHANGES`, and the node is computed again at its next refresh."""
    from sverify import incremental
    from sverify.io import iceberg

    _create(catalog, "db.s", _table(L).schema, ids=has_ids)
    _add(catalog, "db.s", _table(L, [], [{"a": 1}], start=1), tmp_path / "a.parquet")

    @sv.transform()
    def filled(t):
        return t.filter(t.v.notnull()).select("id")

    def job():
        to = DeltaSink(str(tmp_path / "o")) if sink == "delta" else IcebergSink(catalog, "db.o")
        return filled(IcebergSource(catalog, "db.s", name="t")).write(to)

    def stored() -> list[int]:
        if sink == "delta":
            return sorted(DeltaTable(str(tmp_path / "o")).to_pyarrow_table()["id"].to_pylist())
        return sorted(catalog.load_table("db.o").scan().to_arrow()["id"].to_pylist())

    changes = incremental.MEANING_CHANGES
    with monkeypatch.context() as earlier:
        earlier.setattr(iceberg, "refuse_lost_in", lambda t, files: None)
        earlier.setattr(incremental, "MEANING_CHANGES", changes[: changes.index("#5794")])
        job().refresh(engine="polars")
        # A change is read through pyiceberg, whoever reads the first load.
        _add(catalog, "db.s", _table(L, None), tmp_path / "b.parquet")
        job().refresh(engine="polars")
    assert stored() == [0, 1, 2]
    if has_ids:  # Polars reads the files itself, and right
        assert "#5794" in str(job().refresh(engine="polars"))
        assert stored() == [1, 2]
        assert "#5794" not in str(job().refresh(engine="polars"))
        return
    # Refused while pyiceberg loses the NULL: the sink keeps its record, and so the change.
    with pytest.raises(UnsupportedError, match="holds one"):
        job().refresh(engine="polars")
    assert stored() == [0, 1, 2]
    mended()
    catalog.load_table("db.s").delete("id == 0")
    said = str(job().refresh(engine="polars"))
    assert "#5794" in said
    assert stored() == [1, 2]
    assert "#5794" not in str(job().refresh(engine="polars"))


def test_only_a_node_over_such_an_iceberg_table_is_computed_again(catalog):
    import ibis

    from sverify.incremental import known_changes

    lists = ibis.table({"id": "int64", "v": "array<struct<a: int64>>"}, name="t")
    flat = ibis.table({"id": "int64", "v": "array<int64>"}, name="t")
    iceberg, static = IcebergSource(catalog, "db.s", name="t"), StaticSource(_table(L), name="t")
    assert "#5794" in known_changes(lists.select("id"), [iceberg])
    assert "#5794" not in known_changes(flat.select("id"), [iceberg])
    assert "#5794" not in known_changes(lists.select("id"), [static])
