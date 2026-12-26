"""A quarantine table only ever replaces one of sverify's own: a table of that
name that something else wrote is left as it is, and the refresh stops (#5779)."""

import json
import shutil
import warnings
from datetime import UTC, datetime
from pathlib import Path

import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import _quarantine
from sverify.io import Changes, DeltaSink, IcebergSink, StaticSource

pytest.importorskip("deltalake")
from deltalake import CommitProperties, DeltaTable, write_deltalake  # noqa: E402

FORMATS = Path(__file__).parent / "formats"
MINE = pa.table({"mine": ["a", "b"]})
KEY = _quarantine.RECORD_KEY


def _rows(*xs: int) -> pa.Table:
    return pa.table({"x": pa.array(xs, pa.int64())})


@sv.transform(requires={"t": [_.x > 0]}, on_violation="quarantine")
def clean(t):
    return t.select("x")


class Delta:
    """Tables in a folder, by name."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def sink(self, table: str, **kw) -> DeltaSink:
        return DeltaSink(str(self.root / table), **kw)

    def write(self, name: str, rows: pa.Table, record: str | None = None) -> None:
        props = None if record is None else CommitProperties(custom_metadata={KEY: record})
        write_deltalake(
            self.root / name,
            rows,
            mode="overwrite",
            schema_mode="overwrite",
            commit_properties=props,
        )

    def read(self, name: str) -> pa.Table:
        return DeltaTable(self.root / name).to_pyarrow_table()

    def exists(self, name: str) -> bool:
        return (self.root / name).exists()

    def forget(self, name: str) -> None:
        """Compact the table and clean up its log, as a job does after weeks."""
        dt = DeltaTable(self.root / name)
        dt.create_checkpoint()
        for v in range(dt.version()):
            (self.root / name / "_delta_log" / f"{v:020d}.json").unlink()


class Iceberg:
    """Tables of a catalog, by name."""

    def __init__(self, root: Path) -> None:
        pytest.importorskip("pyiceberg")
        from pyiceberg.catalog.sql import SqlCatalog

        warnings.filterwarnings("ignore", module="pyiceberg")
        self.catalog = SqlCatalog("q", uri=f"sqlite:///{root}/c.db", warehouse=f"file://{root}")
        self.catalog.create_namespace("db")

    def sink(self, table: str, **kw) -> IcebergSink:
        return IcebergSink(self.catalog, f"db.{table}", **kw)

    def write(self, name: str, rows: pa.Table, record: str | None = None) -> None:
        if not self.exists(name):
            self.catalog.create_table(f"db.{name}", schema=rows.schema)
        t = self.catalog.load_table(f"db.{name}")
        t.overwrite(rows, snapshot_properties={} if record is None else {KEY: record})

    def read(self, name: str) -> pa.Table:
        return self.catalog.load_table(f"db.{name}").scan().to_arrow()

    def exists(self, name: str) -> bool:
        return self.catalog.table_exists(f"db.{name}")

    def forget(self, name: str) -> None:
        t = self.catalog.load_table(f"db.{name}")
        for s in t.metadata.snapshots[:-1]:
            t.maintenance.expire_snapshots().by_id(s.snapshot_id).commit()


@pytest.fixture(params=[Delta, Iceberg])
def lake(request, tmp_path):
    return request.param(tmp_path)


def _aside(lake, name: str = "orders_quarantine") -> list[int]:
    return sorted(_quarantine.decode_row(r["row"])["x"] for r in lake.read(name).to_pylist())


def _handmade(*xs: int) -> pa.Table:
    """A table with the columns of a quarantine table, which something else wrote."""
    held = _quarantine.Quarantined(_rows().schema)
    for x in xs:
        row = {"x": x}
        held.entries[_quarantine._key(row)] = _quarantine.Entry(
            row, 1, ["c"], "r", 0, datetime.now(UTC)
        )
    return _quarantine.table_rows("copy", {"t": held})


@pytest.mark.parametrize("named", [False, True])
@pytest.mark.parametrize(
    "mine", [MINE, pa.table({f"c{i}": ["a"] for i in range(8)}), _handmade(-7)]
)
def test_a_table_of_something_else_is_left_alone(lake, mine, named):
    """Also one of eight columns, or of a quarantine table's very columns."""
    aside = "elsewhere" if named else "orders_quarantine"
    lake.write(aside, mine)
    before = lake.read(aside)
    source = StaticSource(_rows(1, -1), name="t")
    kw = {"quarantine": lake.sink(aside)} if named else {}
    node = clean(source).write(lake.sink("orders"), **kw)
    for _again in range(2):
        with pytest.raises(ValueError, match="holds another table: sverify did not write it"):
            node.refresh()
    assert lake.read(aside).equals(before)
    assert not lake.exists("orders")
    # The ways on that the error names.
    memory = clean(source).write(lake.sink("orders"), quarantine=False)
    memory.refresh()
    assert lake.read("orders")["x"].to_pylist() == [1] and lake.read(aside).equals(before)
    clean(source).write(lake.sink("orders"), quarantine=lake.sink("own")).refresh()
    assert _aside(lake, "own") == [-1]


def test_an_empty_table_of_something_else_keeps_its_columns(lake):
    lake.write("orders_quarantine", MINE.slice(0, 0))
    with pytest.raises(ValueError, match="sverify did not write it"):
        clean(StaticSource(_rows(-1), name="t")).write(lake.sink("orders")).refresh()
    assert lake.read("orders_quarantine").column_names == ["mine"]


def test_an_empty_table_with_the_columns_is_used(lake):
    """As a job leaves one that stopped after creating it."""
    lake.write("orders_quarantine", _quarantine.TABLE_SCHEMA.empty_table())
    clean(StaticSource(_rows(-1), name="t")).write(lake.sink("orders")).refresh()
    assert _aside(lake) == [-1]


@pytest.mark.parametrize("change", ["nothing", "deleted", "forgotten", "renamed"])
def test_a_table_of_its_own_is_replaced(lake, change):
    """Also after a restart, where somebody took rows out, the history lost
    sverify's record, or the node has another name."""
    source = StaticSource(_rows(1, -1), name="t")
    clean(source).write(lake.sink("orders")).refresh()
    if change in ("deleted", "forgotten"):
        lake.write("orders_quarantine", _quarantine.TABLE_SCHEMA.empty_table())
    if change == "forgotten":
        lake.write("orders_quarantine", _handmade(-1))
        lake.forget("orders_quarantine")
        assert lake.sink("orders_quarantine")._found_quarantine().record is None
    source.apply(Changes(inserts=_rows(-2)))
    kw = {"name": "purchases"} if change == "renamed" else {}
    node = clean(source).write(lake.sink("orders", **kw))
    node.refresh()
    assert _aside(lake) == [-2, -1]
    source.apply(Changes(inserts=_rows(-3)))
    node.refresh()
    assert _aside(lake) == [-3, -2, -1]


def test_a_table_whose_columns_were_replaced_is_somebody_elses(lake):
    source = StaticSource(_rows(-1), name="t")
    node = clean(source).write(lake.sink("orders"))
    node.refresh()
    if isinstance(lake, Iceberg):
        t = lake.catalog.load_table("db.orders_quarantine")
        with t.update_schema(allow_incompatible_changes=True) as update:
            update.delete_column("reason")
    lake.write(
        "orders_quarantine",
        lake.read("orders_quarantine").drop_columns(
            [] if isinstance(lake, Iceberg) else ["reason"]
        ),
    )
    source.apply(Changes(inserts=_rows(-2)))
    with pytest.raises(ValueError, match="another writer has replaced its columns"):
        node.refresh()


def test_two_nodes_do_not_share_a_table(lake):
    """Each write replaces the table, so one would lose the other's rows."""
    first, second = StaticSource(_rows(-1), name="t"), StaticSource(_rows(-2), name="t")
    clean(first).write(lake.sink("a"), quarantine=lake.sink("aside")).refresh()
    with pytest.raises(ValueError, match="rows that the node a set aside"):
        clean(second).write(lake.sink("b"), quarantine=lake.sink("aside")).refresh()
    assert _aside(lake, "aside") == [-1]


def test_the_sink_itself_is_no_quarantine_table(lake):
    with pytest.raises(ValueError, match="one table"):
        clean(StaticSource(_rows(1), name="t")).write(
            lake.sink("orders"), quarantine=lake.sink("orders")
        )


@pytest.mark.parametrize("version", sorted(p.parent.name for p in FORMATS.glob("*/quarantine")))
def test_a_table_of_an_earlier_release_is_its_own(tmp_path, version):
    old = tmp_path / "doubled_quarantine"
    shutil.copytree(FORMATS / version / "quarantine" / "doubled_quarantine", old)
    found = DeltaSink(str(old))._found_quarantine()
    assert found is not None and found.record is not None
    node = json.loads(found.record)["node"]
    assert _quarantine.not_ours(found, node, beside=False) is None
    clean(StaticSource(_rows(-1), name="t")).write(DeltaSink(str(tmp_path / "doubled"))).refresh()
    assert _aside(Delta(tmp_path), "doubled_quarantine") == [-1]
