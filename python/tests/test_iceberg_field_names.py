"""pyiceberg changes the name of a field that Avro doesn't allow in a data file, and 0.12 then
finds no such field inside a list or map that is in another one: an `IcebergSink` stored NULL for
`first-name` in a `list<list<struct>>` (`PI-4`, #6595). Such a sink is refused at the node's first
refresh, by the column's type (ruling 659)."""

import sys
from typing import Any, Literal

import ibis
import polars as pl
import pyarrow as pa
import pyiceberg.io.pyarrow as projection
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _
from pyiceberg.schema import make_compatible_name

import sverify as sv
import sverify.errors
from _engines import PROFILED
from sverify import incremental
from sverify._quarantine import TABLE_SCHEMA
from sverify.errors import SverifyWarning, UnsupportedError
from sverify.io import DeltaSink, DeltaSource, IcebergSink, StaticSource
from sverify.io import iceberg as store
from sverify.io._iceberg_renames import at_risk, misreads, miswritten
from test_iceberg_nulls import _add, _create, _rows, catalog, ids, keep  # noqa: F401 - `catalog` is a fixture

INT = pa.int64()
NAMES = ["first-name", "first name", "1st"]
LOST = ["list of lists", "map to a list", "list of maps", "map's key"]
REFUSED = r"stores NULL in column 'v' .*Nothing was written"


def _of(kind: str, name: str) -> tuple[pa.DataType, Any]:
    """The type `kind` around a struct with a field `name`, and a value with 7 in it."""
    struct, value = pa.struct([(name, INT), ("ok", INT)]), {name: 7, "ok": 8}
    return {
        "list": (pa.list_(struct), [value]),
        "list of lists": (pa.list_(pa.list_(struct)), [[value]]),
        "map to a list": (pa.map_(INT, pa.list_(struct)), [(1, [value])]),
        "list of maps": (pa.list_(pa.map_(INT, struct)), [[(1, value)]]),
        "map's key": (pa.map_(struct, INT), [(value, 1)]),
    }[kind]


def _table(kind: str, name: str, *, null: bool = False) -> pa.Table:
    t, value = _of(kind, name)
    v = pa.array([None if null else value], t)
    return pa.table({"id": pa.array([0], INT), "v": v})


@pytest.fixture
def mended(monkeypatch):
    """A pyiceberg that finds the fields at any depth by id, once called: it builds each list and
    map around its projected children, as its open fix does."""

    def lists(self, of, array, values):
        if array is None or values is None:
            return None
        values = self._cast_if_needed(of.element_field, values)
        field = self._construct_field(of.element_field, values.type)
        t = pa.large_list(field) if pa.types.is_large_list(array.type) else pa.list_(field)
        parts = array.buffers()[:2], array.null_count, array.offset, [values]
        return pa.Array.from_buffers(t, len(array), *parts)

    def maps(self, of, array, keys, values):
        if array is None or keys is None or values is None:
            return None
        keys = self._cast_if_needed(of.key_field, keys)
        values = self._cast_if_needed(of.value_field, values)
        fields = [
            self._construct_field(of.key_field, keys.type),
            self._construct_field(of.value_field, values.type),
        ]
        entries = pa.StructArray.from_arrays([keys, values], fields=fields)
        parts = array.buffers()[:2], array.null_count, array.offset, [entries]
        return pa.Array.from_buffers(pa.map_(*fields), len(array), *parts)

    def forget() -> None:
        for asked in (miswritten, misreads, at_risk):
            asked.cache_clear()

    def mend() -> None:
        monkeypatch.setattr(projection.ArrowProjectionVisitor, "list", lists)
        monkeypatch.setattr(projection.ArrowProjectionVisitor, "map", maps)
        forget()

    yield mend
    forget()


@pytest.mark.parametrize("kind", ["list", *LOST])
def test_the_pinned_pyiceberg_miswrites_such_a_name(kind, mended):
    """When this fails, the installed pyiceberg writes the fields at any depth right: see
    `test_the_pinned_pyiceberg_misreads_a_rename`."""
    for name in (*NAMES, "plain"):
        lost = [name] if kind in LOST and name != "plain" else []
        assert miswritten(pa.field("v", _of(kind, name)[0])) == lost, name
    mended()
    for name in NAMES:
        assert not miswritten(pa.field("v", _of(kind, name)[0]))


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("kind", LOST)
@pytest.mark.parametrize("null", [False, True], ids=["a value", "only NULL"])
def test_such_a_sink_is_refused_at_the_first_refresh(catalog, tmp_path, kind, name, null):  # noqa: F811
    """By the type: with only a NULL in the column nothing would be lost, and it is refused too,
    not at the first value that comes later."""
    before = {*tmp_path.rglob("*")}
    source = StaticSource(_table(kind, name, null=null), name="t")
    node = keep(source).write(IcebergSink(catalog, "db.o"))
    for _again in range(2):
        with pytest.raises(UnsupportedError, match=REFUSED) as e:
            node.refresh(engine="polars")
        assert repr(name) in str(e.value)
        assert "'ok'" not in str(e.value)
    assert not catalog.table_exists("db.o")
    assert {*tmp_path.rglob("*")} == before
    # Another column of the same source, and the other way on.
    ids(source).write(IcebergSink(catalog, "db.ids")).refresh(engine="polars")
    keep(source).write(DeltaSink(str(tmp_path / "d"))).refresh(engine="polars")


@pytest.mark.parametrize(
    ("kind", "name"), [(k, "plain") for k in LOST] + [("list", n) for n in NAMES]
)
def test_other_names_and_types_are_written_right(catalog, kind, name):  # noqa: F811
    rows = _table(kind, name)
    keep(StaticSource(rows, name="t")).write(IcebergSink(catalog, "db.o")).refresh(engine="polars")
    assert _rows(catalog.load_table("db.o").scan().to_arrow()) == rows.to_pylist()


@pytest.mark.parametrize("engine", [e for e in PROFILED if e != "polars"])
def test_no_node_over_such_a_column_runs_elsewhere(catalog, engine):  # noqa: F811
    """The engine refuses the node before it reaches the sink, so none of its rows are at risk."""
    for kind in LOST:
        node = keep(StaticSource(_table(kind, "first-name"), name="t"))
        with pytest.raises(sverify.errors.SverifyError) as e:
            node.write(IcebergSink(catalog, "db.o")).refresh(engine=engine)
        assert "stores NULL" not in str(e.value)
        assert not catalog.table_exists("db.o")


VIEWS = {
    "projection": lambda t: t.select("id", "v"),
    "group": lambda t: t.group_by("v").aggregate(n=t.count()),
    "sql": sv.sql("SELECT id, v FROM t"),
}


def _job(catalog, tmp_path, view: str, to: str = "db.o"):  # noqa: F811
    source = DeltaSource(str(tmp_path / "s"), name="t")
    return source.pipe(VIEWS[view]).write(IcebergSink(catalog, to))


def _put(tmp_path, *rows: tuple[int, int], mode: Literal["append", "error"] = "append") -> None:
    """Rows of an id and the field's value."""
    t = _of("list of lists", "first-name")[0]
    values = pa.array([[[{"first-name": x, "ok": 8}]] for _id, x in rows], t)
    table = pa.table({"id": pa.array([i for i, _x in rows], INT), "v": values})
    feed = {"delta.enableChangeDataFeed": "true"}
    write_deltalake(tmp_path / "s", table, mode=mode, configuration=feed)


def _stored_by_0_13_0(catalog, tmp_path, monkeypatch, view: str) -> None:  # noqa: F811
    """A sink with NULL where the source has 7 and 9."""
    _put(tmp_path, (0, 7), (1, 7), (2, 9), mode="error")
    changes = incremental.MEANING_CHANGES
    with monkeypatch.context() as earlier:
        earlier.setattr(store, "refuse_miswritten", lambda schema, where: None)
        earlier.setattr(incremental, "MEANING_CHANGES", changes[: changes.index("#6578")])
        _job(catalog, tmp_path, view).refresh(engine="polars")
    got = catalog.load_table("db.o").scan().to_arrow()["v"].to_pylist()
    assert all(v == [[{"first-name": None, "ok": 8}]] for v in got)


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("changed", [False, True], ids=["unchanged", "a new row"])
def test_a_stored_sink_is_refused_at_its_next_refresh(
    catalog,  # noqa: F811
    tmp_path,
    monkeypatch,
    view,
    changed,
):
    """Whether its source changed or not, and the table stays as it is."""
    _stored_by_0_13_0(catalog, tmp_path, monkeypatch, view)
    before = catalog.load_table("db.o").metadata
    if changed:
        _put(tmp_path, (3, 9))
    with pytest.raises(UnsupportedError, match=REFUSED):
        _job(catalog, tmp_path, view).refresh(engine="polars")
    # Without the column too: the table's rows can't be read back. A new table can hold it.
    others = ids(DeltaSource(str(tmp_path / "s"), name="t"))
    with pytest.raises(UnsupportedError, match=REFUSED):
        others.write(IcebergSink(catalog, "db.o")).refresh(engine="polars")
    assert catalog.load_table("db.o").metadata == before
    others.write(IcebergSink(catalog, "db.new")).refresh(engine="polars")


@pytest.mark.parametrize("view", VIEWS)
@pytest.mark.parametrize("how", ["unchanged", "deleted", "updated", "a new row"])
def test_a_pyiceberg_with_the_fix_computes_the_rows_again(
    catalog,  # noqa: F811
    tmp_path,
    monkeypatch,
    mended,
    view,
    how,
):
    """A node that went on over the NULLs stopped at a change that takes back a row of a
    projection. For a group, it left the row with the NULL beside the right one, without a stop.
    So `#6578` of `MEANING_CHANGES` counts for a view with such a column too (ruling 659, R5)."""
    _stored_by_0_13_0(catalog, tmp_path, monkeypatch, view)
    mended()
    source = DeltaTable(str(tmp_path / "s"))
    if how == "deleted":
        source.delete("id = 0")
    elif how == "updated":
        source.update(updates={"id": "5"}, predicate="id = 0")
    elif how == "a new row":
        _put(tmp_path, (3, 11))
    assert "#6578" in str(_job(catalog, tmp_path, view).refresh(engine="polars"))
    _job(catalog, tmp_path, view, "db.right").refresh(engine="polars")
    got, right = (_rows(catalog.load_table(t).scan().to_arrow()) for t in ("db.o", "db.right"))
    assert got == right
    assert "None" not in str(got)
    assert "#6578" not in str(_job(catalog, tmp_path, view).refresh(engine="polars"))


def _counts(of: pa.DataType, tables: Any = None, *, text: bool = False) -> bool:
    """Whether `#6578` is in the digest of a view with a column of the type `of`."""
    source = StaticSource(pa.table({"id": [1]}), name="t")
    query = ibis.table(ibis.Schema.from_pyarrow(pa.schema([("v", of)])), name="t")
    asked = "SELECT v FROM t" if text else query
    return "#6578" in incremental.known_changes(asked, [source], tables)


def test_the_entry_counts_for_every_view_that_was_miswritten():
    """Also over a source that isn't an Iceberg table: for each name that the pinned pyiceberg
    changes, of all of one or two characters from a sample of those that matter."""
    of = "aZ_09 -.,/:é²٣ß½Ⅷ中\u0301\u200d\U0001f600"
    names = ["", *NAMES, "plain", *of, *(a + b for a in of for b in of)]
    counted = [n for n in names if _counts(_of("list of lists", n)[0])]
    assert not {n for n in names if n and make_compatible_name(n) != n} - {*counted}
    assert not {"a", "Z", "_", "a0", "_9", "plain"} & {*counted}
    for kind in ("list", *LOST):
        for name in (*NAMES, "plain"):
            t = _of(kind, name)[0]
            assert _counts(t) == (kind in LOST and name != "plain"), (kind, name)
            assert _counts(t) or not miswritten(pa.field("v", t)), (kind, name)


def test_the_entry_asks_nothing_of_pyiceberg(monkeypatch):
    """Its answer is in stored digests, so no release of pyiceberg may move it."""
    monkeypatch.setitem(sys.modules, "pyiceberg", None)
    monkeypatch.setitem(sys.modules, "pyiceberg.schema", None)
    assert _counts(_of("list of lists", "first-name")[0])
    assert not _counts(_of("list of lists", "plain")[0])


def test_the_entry_counts_for_a_text_over_such_a_table():
    """A text's own columns aren't known before it runs. It can't build a struct, so it has such
    a column only from a table that it reads."""
    risky, plain = (_of("list of lists", n)[0] for n in ("first-name", "plain"))
    assert _counts(INT, [pa.schema([("v", risky)])], text=True)
    assert not _counts(INT, [pa.schema([("v", plain)])], text=True)
    assert _counts(INT, None, text=True)
    con = sv.connect(engine="polars")
    pipe = incremental.Pipeline(con, "polars")
    pipe.source("t", StaticSource(_table("list of lists", "first-name"), name="t"))
    pipe.source("u", StaticSource(_table("list of lists", "plain"), name="u"))
    assert "#6578" in pipe.view("a", "SELECT v, count(*) AS n FROM t GROUP BY v").known
    assert "#6578" not in pipe.view("b", "SELECT v, count(*) AS n FROM u GROUP BY v").known
    assert "#6578" in pipe.view("c", "SELECT n FROM a").known  # through the view it reads


@pytest.mark.parametrize("view", VIEWS)
def test_a_delta_sink_is_computed_again_with_the_same_rows(tmp_path, monkeypatch, view):
    """The entry doesn't know the sink: a `DeltaSink` never lost such a field, and its node is
    computed again once too."""

    def job():
        source = DeltaSource(str(tmp_path / "s"), name="t")
        return source.pipe(VIEWS[view]).write(DeltaSink(str(tmp_path / "o")))

    def rows():
        return _rows(DeltaTable(str(tmp_path / "o")).to_pyarrow_table())

    _put(tmp_path, (0, 7), (1, 7), (2, 9), mode="error")
    changes = incremental.MEANING_CHANGES
    with monkeypatch.context() as earlier:
        earlier.setattr(incremental, "MEANING_CHANGES", changes[: changes.index("#6578")])
        job().refresh(engine="polars")
    before = rows()
    assert "None" not in str(before)
    assert "#6578" in str(job().refresh(engine="polars"))
    assert rows() == before
    assert "#6578" not in str(job().refresh(engine="polars"))


@pytest.mark.parametrize("has_ids", [True, False], ids=["field ids", "a name mapping"])
@pytest.mark.parametrize(
    ("kind", "name"),
    [(k, "first-name") for k in ("list", *LOST)] + [("list of lists", "1st"), (LOST[0], "plain")],
)
def test_a_compaction_leaves_another_writers_files(
    catalog,  # noqa: F811
    tmp_path,
    mended,
    kind,
    name,
    has_ids,
):
    """Another writer's files have the field's own name, so pyiceberg reads them right. It would
    write the rows back with a NULL. `maintain()` attaches no sink, which would be refused."""
    rows = [_table(kind, name).set_column(0, "id", pa.array([i], INT)) for i in range(2)]
    _create(catalog, "db.o", rows[0].schema, ids=has_ids)
    for i, r in enumerate(rows):
        _add(catalog, "db.o", r, tmp_path / f"{i}.parquet")

    def read(*, polars: bool = True) -> list[dict]:
        table = catalog.load_table("db.o")
        if polars:
            return _rows(pl.scan_iceberg(table).collect().to_arrow())
        return _rows(table.scan().to_arrow())

    before, metadata = read(), catalog.load_table("db.o").metadata
    assert len(before) == 2
    assert "None" not in str(before)
    if kind in LOST and name != "plain":
        with pytest.warns(SverifyWarning, match="leaves .*0.parquet, .*1.parquet as they are") as w:
            IcebergSink(catalog, "db.o").maintain()
        assert repr(name) in str(w[0].message)
        assert catalog.load_table("db.o").metadata == metadata
        mended()
    IcebergSink(catalog, "db.o").maintain()
    assert catalog.load_table("db.o").metadata != metadata
    # Polars finds no field of a map's key under the name that pyiceberg gave it.
    assert read(polars=kind != "map's key") == before


def test_a_quarantine_holds_such_a_row_as_text(catalog, tmp_path):  # noqa: F811
    """Its table has columns of its own, none of them nested deeper than a list."""
    assert not any(map(miswritten, TABLE_SCHEMA))
    there = sv.transform(requires={"t": [_.id > 0]}, on_violation="quarantine")
    node = there(lambda t: t.select("id"))(StaticSource(_table("list of lists", "1st"), name="t"))
    aside = IcebergSink(catalog, "db.aside")
    node.write(DeltaSink(str(tmp_path / "o")), quarantine=aside).refresh(engine="polars")
    (row,) = catalog.load_table("db.aside").scan().to_arrow().to_pylist()
    assert "7" in row["row"]
