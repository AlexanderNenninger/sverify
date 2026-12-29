"""pyiceberg 0.12 maps the fields inside a list or map that is in another one by name, so after a
rename a node read NULL, or another field's values, and a compaction stored them (`PI-4`, #6578).
sverify refuses what reads such a column, and a compaction leaves the file (ruling 657)."""

import itertools
import warnings
from typing import Any

import ibis
import polars as pl
import pyarrow as pa
import pytest
from deltalake import DeltaTable
from pyiceberg.io.pyarrow import schema_to_pyarrow
from pyiceberg.schema import Schema, index_by_id
from pyiceberg.types import (
    BooleanType,
    DecimalType,
    DoubleType,
    FixedType,
    FloatType,
    IcebergType,
    IntegerType,
    ListType,
    LongType,
    MapType,
    NestedField,
    StringType,
    StructType,
    TimestamptzType,
    UUIDType,
)

from sverify import incremental
from sverify._unsupported import SverifyWarning
from sverify.errors import UnsupportedError
from sverify.io import DeltaSink, IcebergSource, StaticSource
from sverify.io import iceberg as store
from sverify.io._iceberg_renames import _column, _values, at_risk, misreads
from test_iceberg_nulls import _rows, catalog, ids, keep  # noqa: F401 - `catalog` is a fixture

INT = pa.int64()
S = pa.struct([("a", INT), ("b", INT)])
ROW = {"a": 1, "b": 2}
#: Each type, a value of it, and the path to the struct in it.
WRONG: dict[str, tuple[pa.DataType, Any, str]] = {
    "list of lists": (pa.list_(pa.list_(S)), [[ROW]], "v.element.element"),
    "map to a list": (pa.map_(INT, pa.list_(S)), [(1, [ROW])], "v.value.element"),
    "list of maps": (pa.list_(pa.map_(INT, S)), [[(1, ROW)]], "v.element.value"),
}
IN_A_STRUCT = pa.struct([("l", pa.list_(S))])
RIGHT: dict[str, tuple[pa.DataType, Any, str]] = {
    "struct": (S, ROW, "v"),
    "list": (pa.list_(S), [ROW], "v.element"),
    "map": (pa.map_(INT, S), [(1, ROW)], "v.value"),
    "struct with a list": (IN_A_STRUCT, {"l": [ROW]}, "v.l.element"),
    "list of structs with a list": (
        pa.list_(IN_A_STRUCT),
        [{"l": [ROW]}],
        "v.element.l.element",
    ),
}
KINDS = WRONG | RIGHT


def _create(catalog, kind: str, name: str = "db.s"):  # noqa: F811
    t = KINDS[kind][0]
    return catalog.create_table(name, schema=pa.schema([("id", INT), ("v", t)]))


def _append(table, kind: str, *ids: int, value: Any = ...) -> None:
    """Rows of `ids` in a file of their own, in the table's own names for the fields."""
    t, given, _path = KINDS[kind]
    rows = pa.array([given if value is ... else value] * len(ids), t)
    schema = table.schema().as_arrow()
    v = rows if value is not ... or schema.field("v").type == t else _named(rows, schema)
    table.append(pa.table({"id": pa.array(ids, INT), "v": v}, schema=schema))


def _named(rows: pa.Array, schema: pa.Schema) -> pa.Array:
    """`rows` with the field names of the table, one for one."""
    to = schema.field("v").type

    def rename(x: Any, had: pa.DataType, want: pa.DataType) -> Any:
        if pa.types.is_struct(had):
            pairs = zip(had, want, strict=True)
            return {w.name: rename(x[h.name], h.type, w.type) for h, w in pairs}
        if pa.types.is_map(had):
            return [(k, rename(v, had.item_type, want.item_type)) for k, v in x]
        if pa.types.is_list(had) or pa.types.is_large_list(had):
            return [rename(v, had.value_type, want.value_type) for v in x]
        return x

    return pa.array([rename(x, rows.type, to) for x in rows.to_pylist()], to)


def _rename(table, kind: str) -> None:
    """`a` is `old_a`, and `b` is `a`: a reader by name finds one in no file, the other wrong."""
    path = KINDS[kind][2]
    with table.update_schema() as change:
        change.rename_column(f"{path}.a", "old_a")
        change.rename_column(f"{path}.b", "a")


def _by_polars(table) -> list[dict]:
    """The table's rows by Polars's own reader, which maps the fields at any depth by id."""
    scan = pl.scan_iceberg(table.refresh(), reader_override="native")
    return _rows(scan.collect().to_arrow())


def _field(of: IcebergType, *names: str, kind: str = "list of lists", start: int = 100, **ids: int):
    """The column `v` of `kind`, whose struct has the fields `names` of type `of`, with an id by
    name in `ids` or by position."""
    fields = [NestedField(ids.get(n, start + i), n, of) for i, n in enumerate(names)]
    struct = StructType(*fields)
    given = {
        "struct": lambda: struct,
        "list": lambda: ListType(10, struct),
        "map": lambda: MapType(11, LongType(), 12, struct),
        "struct with a list": lambda: StructType(NestedField(13, "l", ListType(10, struct))),
        "list of structs with a list": lambda: ListType(
            14, StructType(NestedField(13, "l", ListType(10, struct)))
        ),
        "list of lists": lambda: ListType(14, ListType(10, struct)),
        "map to a list": lambda: MapType(11, LongType(), 12, ListType(10, struct)),
        "list of maps": lambda: ListType(14, MapType(11, LongType(), 12, struct)),
    }
    return NestedField(1, "v", given[kind]())


def test_the_pinned_pyiceberg_misreads_a_rename():
    """When this fails, the installed pyiceberg maps the fields at any depth by id: remove
    `_iceberg_renames` with its uses (#6578). `#6578` stays in `MEANING_CHANGES`."""
    int_, was = LongType(), ("a", "b")
    now = {
        "renamed": (("old_a", "a"), {}),
        "swapped": (("b", "a"), {}),
        "a name used again": (("b", "a"), {"b": 101, "a": 102}),
        "added": (("a", "b", "c"), {}),
        "dropped": (("b",), {"b": 101}),
        "in another order": (("b", "a"), {"b": 101, "a": 100}),
    }
    found = {
        kind: {
            how
            for how, (names, by) in now.items()
            if misreads(_field(int_, *was, kind=kind), _field(int_, *names, kind=kind, **by))
        }
        for kind in KINDS
    }
    wrong = {"renamed", "swapped", "a name used again"}
    assert found == {**dict.fromkeys(WRONG, wrong), **dict.fromkeys(RIGHT, set())}
    assert {k for k in KINDS if at_risk(_field(int_, *was, kind=k))} == set(WRONG)


@pytest.mark.parametrize("kind", KINDS)
def test_the_shortcut_agrees_with_a_file_that_differs_in_more_than_names(kind):
    """`at_risk` asks with other names alone, for a file that can have other fields too."""
    was = _field(LongType(), "a", "b", "c", kind=kind)
    by = {"new": 103, "b": 102, "x": 100}  # `b` dropped, `c` named `b` and moved, `a` renamed
    now = _field(LongType(), "new", "b", "x", kind=kind, **by)
    assert misreads(was, now) == at_risk(now) == at_risk(was) == (kind in WRONG)


def _nestings(levels: int) -> dict[str, IcebergType]:
    """A struct in every nesting of up to `levels` structs, lists and maps, a map around its key
    or around its value."""
    ids = itertools.count(1000)
    wraps = {
        "struct": lambda t: StructType(
            NestedField(next(ids), "p", t), NestedField(next(ids), "q", LongType())
        ),
        "list": lambda t: ListType(next(ids), t),
        "map": lambda t: MapType(next(ids), LongType(), next(ids), t),
        "key": lambda t: MapType(next(ids), t, next(ids), LongType()),
    }
    leaf = StructType(NestedField(100, "a", LongType()), NestedField(101, "b", LongType()))
    out: dict[str, IcebergType] = {}
    for n in range(levels + 1):
        for around in itertools.product(wraps, repeat=n):
            t: IcebergType = leaf
            for how in reversed(around):
                t = wraps[how](t)
            out[" of ".join((*around, "struct"))] = t
    return out


def test_the_entry_counts_for_every_type_that_is_misread(catalog):  # noqa: F811
    """A type that the probe finds, and the entry's test doesn't, would keep the wrong rows that
    an earlier release stored."""
    source = IcebergSource(catalog, "db.s", name="t")
    risky, counted = set(), set()
    for name, of in _nestings(3).items():
        if at_risk(NestedField(1, "v", of)):
            risky.add(name)
        arrow = pa.schema([("v", schema_to_pyarrow(of, include_field_ids=False))])
        query = ibis.table(ibis.Schema.from_pyarrow(arrow), name="t")
        if "#6578" in incremental.known_changes(query, [source]):
            counted.add(name)
    assert "list of list of struct" in risky
    assert risky <= counted, sorted(risky - counted)


@pytest.mark.parametrize(
    "of",
    [BooleanType(), StringType(), TimestamptzType(), UUIDType(), FixedType(3), DecimalType(2, 2)],
    ids=str,
)
def test_every_type_can_be_asked(of):
    """Two booleans have no two values each: a row for each field tells them apart. The list,
    which is read right, shows that the sample was read at all: what can't be asked is lost."""
    pair = [_field(of, "a", "b", kind="list"), _field(of, "b", "a", kind="list")]
    assert not misreads(*pair)
    assert misreads(_field(of, "a", "b"), _field(of, "b", "a"))


@pytest.mark.parametrize(
    ("had", "want"),
    [
        (IntegerType(), LongType()),
        (FloatType(), DoubleType()),
        (DecimalType(4, 2), DecimalType(9, 2)),
    ],
    ids=str,
)
def test_a_wider_type_alone_is_read_right(had, want):
    assert not misreads(_field(had, "a", "b"), _field(want, "a", "b"))
    assert misreads(_field(had, "a", "b"), _field(want, "b", "a"))


@pytest.mark.parametrize("kind", KINDS)
def test_the_mapping_by_id_is_the_one_of_polars(catalog, kind):  # noqa: F811
    """What pyiceberg's answer is compared with (`_column`), beside a reader that is right."""
    table = _create(catalog, kind)
    had = table.schema().find_field("v")
    known = index_by_id(Schema(had))
    values = _values(known)
    sample = _column(had, values, known).cast(table.schema().as_arrow().field("v").type)
    rows = pa.table({"id": pa.array(range(len(sample)), INT), "v": sample})
    table.append(rows.cast(table.schema().as_arrow()))
    _rename(table, kind)
    with table.update_schema() as change:
        change.add_column((*KINDS[kind][2].split("."), "c"), LongType())
    want = _column(table.schema().find_field("v"), values, known)
    got = sorted(_by_polars(table), key=lambda r: r["id"])
    assert "'c': None" in str(got)
    assert [r["v"] for r in got] == want.to_pylist()


@pytest.mark.parametrize("kind", KINDS)
def test_only_what_reads_the_renamed_field_is_refused(catalog, tmp_path, kind):  # noqa: F811
    table = _create(catalog, kind)
    _append(table, kind, 0)
    _rename(table, kind)
    source = IcebergSource(catalog, "db.s", name="t")
    other = ids(source).write(DeltaSink(str(tmp_path / "ids")))
    other.refresh(engine="polars")
    assert DeltaTable(str(tmp_path / "ids")).to_pyarrow_table()["id"].to_pylist() == [0]
    node = keep(source).write(DeltaSink(str(tmp_path / "o")))
    if kind in RIGHT:
        node.refresh(engine="polars")
        got = _rows(DeltaTable(str(tmp_path / "o")).to_pyarrow_table())
        assert got == _rows(source.table().scan().to_arrow())
        assert "'old_a': 1" in str(got)
        return
    for read in (lambda: node.refresh(engine="polars"), source.snapshot):
        with pytest.raises(UnsupportedError, match=r"column 'v', .*names for them than the table"):
            read()
    assert not DeltaTable.is_deltatable(str(tmp_path / "o"))


@pytest.mark.parametrize("kind", WRONG)
def test_a_file_written_after_the_rename_is_read(catalog, tmp_path, kind):  # noqa: F811
    table = _create(catalog, kind)
    _rename(table, kind)
    _append(table, kind, 0)
    keep(IcebergSource(catalog, "db.s", name="t")).write(DeltaSink(str(tmp_path / "o"))).refresh(
        engine="polars"
    )
    (row,) = DeltaTable(str(tmp_path / "o")).to_pyarrow_table().to_pylist()
    assert "'old_a': 1" in str(row)
    assert "'a': 2" in str(row)


@pytest.mark.parametrize("value", [None, []], ids=["NULL", "empty"])
def test_a_file_without_a_value_in_the_field_is_refused_too(catalog, value):  # noqa: F811
    """More than is needed: the file's schema decides, and its values aren't read (R2)."""
    kind = "list of lists"
    table = _create(catalog, kind)
    _append(table, kind, 0, value=value)
    _rename(table, kind)
    with pytest.raises(UnsupportedError, match="names for them than the table"):
        IcebergSource(catalog, "db.s", name="t").snapshot()


@pytest.mark.parametrize("kind", WRONG)
@pytest.mark.parametrize("deleted", [False, True])
def test_a_compaction_leaves_the_files_from_before_the_rename(catalog, kind, deleted):  # noqa: F811
    """It read NULL, or the other field's values, wrote them, and removed the right file."""
    table = _create(catalog, kind)
    _append(table, kind, 0, 1)
    _append(table, kind, 2)
    old = {task.file.file_path: task.file for task in table.scan().plan_files()}
    if deleted:  # a row of an old file, by a position delete, which only that file reads
        path = next(p for p, f in old.items() if f.record_count == 2)
        gone = store._position_deletes(table, {path: [1]}, old)
        with table.transaction() as tx:
            store._commit_rows(tx, table, [], gone, {})
    _rename(table, kind)
    _append(table, kind, 3)
    _append(table, kind, 4)
    before = _by_polars(table)
    assert [r["id"] for r in sorted(before, key=lambda r: r["id"])] == (
        [0, 2, 3, 4] if deleted else [0, 1, 2, 3, 4]
    )
    with pytest.warns(SverifyWarning, match="the compaction leaves") as said:
        done = store._compact(table.refresh(), {})
    (warning,) = [w for w in said if issubclass(w.category, SverifyWarning)]
    assert all(path in str(warning.message) for path in old)
    # The two files from after the rename are one.
    assert done == {"data_files_removed": 2, "delete_files_removed": 0, "data_files_added": 1}
    tasks = list(table.refresh().scan().plan_files())
    assert old.keys() < {task.file.file_path for task in tasks}
    assert len(tasks) == 3
    assert sum(len(task.delete_files) for task in tasks) == deleted
    assert _by_polars(table) == before
    with pytest.warns(SverifyWarning, match="the compaction leaves"):
        assert not any(store._compact(table, {}).values())


def test_a_compaction_without_such_a_file_says_nothing(catalog):  # noqa: F811
    table = _create(catalog, "list of lists")
    _append(table, "list of lists", 0)
    _append(table, "list of lists", 1)
    with warnings.catch_warnings():
        warnings.simplefilter("error", SverifyWarning)
        assert store._compact(table.refresh(), {})["data_files_removed"] == 2


@pytest.mark.parametrize("renamed", [False, True])
def test_rows_stored_after_a_rename_are_computed_again(
    catalog,  # noqa: F811
    tmp_path,
    monkeypatch,
    renamed,
):
    """A node of an earlier release may hold rows of the wrong field, and nothing in its source
    changes. So #6578 is in `MEANING_CHANGES`: the node is computed again once, and stops with
    its record as it was where a file is from before the rename."""
    kind = "list of lists"
    table = _create(catalog, kind)
    _append(table, kind, 0)
    if renamed:
        _rename(table, kind)

    def job():
        source = IcebergSource(catalog, "db.s", name="t")
        return keep(source).write(DeltaSink(str(tmp_path / "o")))

    changes = incremental.MEANING_CHANGES
    with monkeypatch.context() as earlier:
        earlier.setattr(store, "refuse_lost_in", lambda t, files: None)
        earlier.setattr(incremental, "MEANING_CHANGES", changes[: changes.index("#6578")])
        job().refresh(engine="polars")
    stored = DeltaTable(str(tmp_path / "o"))
    had = stored.to_pyarrow_table().to_pylist()
    if renamed:
        assert had == [{"id": 0, "v": [[{"old_a": None, "a": 1}]]}]
        with pytest.raises(UnsupportedError, match="names for them than the table"):
            job().refresh(engine="polars")
        assert DeltaTable(str(tmp_path / "o")).version() == stored.version()
        return
    assert "#6578" in str(job().refresh(engine="polars"))
    assert DeltaTable(str(tmp_path / "o")).to_pyarrow_table().to_pylist() == had
    assert "#6578" not in str(job().refresh(engine="polars"))


def test_a_running_node_stops_at_the_rename(catalog, tmp_path):  # noqa: F811
    """What was found in a file before the rename is no answer after it."""
    kind = "list of lists"
    table = _create(catalog, kind)
    _append(table, kind, 0)
    # A partition's field sends the table through pyiceberg from the start.
    with table.update_spec() as spec:
        spec.add_identity("id")
    source = IcebergSource(catalog, "db.s", name="t")
    node = keep(source).write(DeltaSink(str(tmp_path / "o")))
    node.refresh(engine="polars")
    _rename(table.refresh(), kind)
    with pytest.raises(UnsupportedError, match="names for them than the table"):
        node.refresh(engine="polars")


def test_only_a_node_over_such_a_type_is_computed_again(catalog):  # noqa: F811
    s = "struct<a: int64>"
    moved = {
        s: set(),
        f"array<{s}>": {"#5794"},
        f"map<int64, {s}>": {"#5794"},
        f"array<struct<l: array<{s}>>>": {"#5794"},
        "array<array<int64>>": set(),
        f"array<array<{s}>>": {"#5794", "#6578"},
        f"map<int64, array<{s}>>": {"#5794", "#6578"},
        f"struct<l: array<map<int64, {s}>>>": {"#5794", "#6578"},
        f"map<{s}, int64>": {"#5794", "#6578"},
    }
    iceberg = IcebergSource(catalog, "db.s", name="t")
    static = StaticSource(pa.table({"id": [1]}), name="t")
    for of, entries in moved.items():
        query = ibis.table({"id": "int64", "v": of}, name="t").select("id")
        assert set(incremental.known_changes(query, [iceberg])) == entries, of
        assert not incremental.known_changes(query, [static]), of
