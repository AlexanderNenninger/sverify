"""An Iceberg column is the field its id names. A column dropped and added again
under its name, or renamed onto another, is another field: rows read, stored or
promised under the name before are none of it (#5732). An older snapshot is
read by field id too (#5733)."""

import json
import warnings
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable, write_deltalake
from ibis import _
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.table import Table
from pyiceberg.table.update import RemoveSchemasUpdate, RemoveSnapshotsUpdate
from pyiceberg.types import LongType, StringType

import sverify as sv
from _engines import DUCKDB_POLARS, PROFILED
from sverify._lineage import same_table
from sverify.errors import PreconditionError, SverifyWarning
from sverify.io import (
    Changes,
    DeltaSink,
    DeltaSource,
    IcebergSink,
    IcebergSource,
    StaticSource,
    from_query,
    iceberg,
)
from sverify.io._common import FIELDS_KEY
from sverify.nodes import SinkKept

XY = pa.schema([("x", pa.int64()), ("y", pa.int64())])


@pytest.fixture
def catalog(tmp_path):
    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    return cat


def _table(rows, schema=XY) -> pa.Table:
    return pa.Table.from_pylist([dict(zip(schema.names, r, strict=True)) for r in rows], schema)


def _rows(table: pa.Table) -> list[dict]:
    return sorted(table.to_pylist(), key=lambda r: repr(sorted(r.items())))


def _now(catalog, name: str) -> list[dict]:
    """The table as pyiceberg reads it."""
    return _rows(catalog.load_table(name).scan().to_arrow())


def _add_long(t: Table, name: str = "y") -> None:
    with t.update_schema() as update:
        update.add_column(name, LongType())


def _drop(t: Table, name: str = "y") -> None:
    with t.update_schema(allow_incompatible_changes=True) as update:
        update.delete_column(name)


def _readd(t: Table) -> None:
    _drop(t)
    _add_long(t)


def _rename(t: Table, old: str = "y", new: str = "b") -> None:
    with t.update_schema() as update:
        update.rename_column(old, new)


def _swap(t: Table) -> None:
    for old, new in (("x", "tmp"), ("y", "x"), ("tmp", "y")):
        _rename(t, old, new)


def _add(t: Table) -> None:
    with t.update_schema() as update:
        update.add_column("note", StringType())


@sv.transform()
def both(t):
    return t.select("x", "y")


def _job(catalog):
    return both(IcebergSource(catalog, "db.t", name="t")).write(IcebergSink(catalog, "db.out"))


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("append", [False, True])
@pytest.mark.parametrize("change", [_readd, _swap])
def test_a_name_that_is_another_field_is_read_again(catalog, change, append, restart, engine):
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7), (2, 8)]))
    node = _job(catalog)
    node.refresh(engine=engine)
    change(catalog.load_table("db.t"))
    if append:
        t = catalog.load_table("db.t")
        t.append(_table([(3, 9)]).select(t.schema().column_names))
    if restart:
        node = _job(catalog)
    report = node.refresh(engine=engine)
    assert (
        _now(catalog, "db.out")
        == _rows(node.to_arrow())
        == [{"x": r["x"], "y": r["y"]} for r in _now(catalog, "db.t")]
    )
    if not restart:
        assert "a column name of db.t stands for another field since v1" in str(report)
    assert node.refresh(engine=engine, audit=True).writes[0].mode == "skipped"
    again = _job(catalog).refresh(engine=engine).writes[0]
    # After the swap `y` comes first, which is another plan to a new job.
    assert again.mode == "skipped" or again.cause == "the table holds another plan's rows"


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("restart", [False, True])
def test_a_table_created_again_with_a_new_column(catalog, restart, engine):
    """At the version the job had, with a column added before the next rows
    (#6050): the new table's rows, written without it, are read. A filter in
    the view would read them another way, which never failed."""
    catalog.create_table("db.t", schema=XY).append(_table([(1, 10), (2, 10)]))
    node = _job(catalog)
    node.refresh(engine=engine)
    catalog.drop_table("db.t")
    catalog.create_table("db.t", schema=XY).append(_table([(1, 20), (2, 20)]))
    _add(catalog.load_table("db.t"))
    if restart:
        node = _job(catalog)
    report = node.refresh(engine=engine)
    rows = [{"x": 1, "y": 20}, {"x": 2, "y": 20}]
    assert _now(catalog, "db.out") == _rows(node.to_arrow()) == rows
    if not restart:
        assert "db.t was created again since v1" in str(report)
    assert node.refresh(engine=engine).writes[0].mode == "skipped"


@sv.transform()
def counted(t):
    return t.group_by("y").aggregate(n=t.count(), top=t.x.max())


@sv.transform()
def looked_up(t, d):
    return t.join(d, t.y == d.k).select("x", "y", "name")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("audit", [False, True])
@pytest.mark.parametrize("view", [both, counted, looked_up])
@pytest.mark.parametrize("change", [_readd, _swap])
def test_a_restart_reads_the_recorded_snapshot_as_the_job_before(
    catalog, tmp_path, change, view, audit, engine
):
    """The change adds no snapshot, so the record names the one from before it, and
    the stored rows were computed from that one in the new columns."""
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7), (2, 8), (7, 1)]))
    names = pa.table({"k": [1, 7, 3], "name": ["a", "b", "c"]})
    write_deltalake(str(tmp_path / "d"), names)

    def job(out="db.out"):
        sources: list = [IcebergSource(catalog, "db.t", name="t", where="y >= 0")]
        if view is looked_up:
            sources.append(DeltaSource(str(tmp_path / "d"), name="d"))
        return view(*sources).write(IcebergSink(catalog, out))

    job().refresh(engine=engine)
    change(catalog.load_table("db.t"))
    job().refresh(engine=engine)
    for i in range(2):
        t = catalog.load_table("db.t")
        t.append(_table([(3, 9), (1, i)]).select(t.schema().column_names))
        write_deltalake(
            str(tmp_path / "d"), pa.table({"k": [9 - 9 * i], "name": ["z"]}), mode="append"
        )
        job().refresh(engine=engine, audit=audit)
        job(f"db.fresh{i}").refresh(engine=engine)
        assert _now(catalog, "db.out") == _now(catalog, f"db.fresh{i}")


def test_a_table_an_earlier_release_stored_wrongly_is_computed_again(catalog, monkeypatch):
    """0.12 recorded the UUID alone and kept the old values; its record is no
    longer this table's id."""
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7)]))
    with monkeypatch.context() as m:
        m.setattr(iceberg, "_table_id", lambda t, known=None: str(t.metadata.table_uuid))
        node = _job(catalog)
        node.refresh()
        _readd(catalog.load_table("db.t"))
        catalog.load_table("db.t").append(_table([(2, 8)]))
        node.refresh()
        assert _now(catalog, "db.out") == [{"x": 1, "y": 7}, {"x": 2, "y": 8}]
    assert _job(catalog).refresh().writes[0].mode == "overwrite"
    assert _now(catalog, "db.out") == [{"x": 1, "y": None}, {"x": 2, "y": 8}]


def _clean_up(catalog, *, all_snapshots: bool = True) -> None:
    """What an expiry with `cleanExpiredMetadata` does to the metadata of db.t: it
    drops each schema that no snapshot left names."""
    t = catalog.load_table("db.t")
    m = t.metadata
    old = [] if all_snapshots else [s.snapshot_id for s in m.snapshots[:-1]]
    named = {s.schema_id for s in m.snapshots if s.snapshot_id not in old}
    gone = [s.schema_id for s in m.schemas if s.schema_id not in {*named, m.current_schema_id}]
    updates = [RemoveSnapshotsUpdate(snapshot_ids=old)] * bool(old)
    catalog.commit_table(t, (), (*updates, RemoveSchemasUpdate(schema_ids=gone)))
    assert not iceberg._whole_history(catalog.load_table("db.t"))


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("delta", [False, True], ids=["iceberg", "delta"])
@pytest.mark.parametrize("append", [False, True])
@pytest.mark.parametrize("change", [_readd, _swap])
@pytest.mark.parametrize("how", ["running", "restarted", "maintained"])
def test_a_name_used_again_is_seen_without_its_schemas(
    catalog, tmp_path, how, change, append, delta, engine
):
    """The snapshot was read under names that it wasn't written with, so the clean-up
    drops the schema of those names (#5853)."""
    ab = pa.schema([("x" if change is _readd else "a", pa.int64()), ("b", pa.int64())])
    catalog.create_table("db.t", schema=ab).append(_table([(1, 7), (2, 8)], ab))
    for old, new in zip(ab.names, "xy", strict=True):
        if old != new:
            _rename(catalog.load_table("db.t"), old, new)

    def job():
        sink = DeltaSink(str(tmp_path / "out")) if delta else IcebergSink(catalog, "db.out")
        return both(IcebergSource(catalog, "db.t", name="t")).write(sink), sink

    node, sink = job()
    node.refresh(engine=engine)
    if how == "maintained":
        sink.maintain()
    change(catalog.load_table("db.t"))
    _clean_up(catalog)
    if append:
        t = catalog.load_table("db.t")
        t.append(_table([(3, 9)]).select(t.schema().column_names))
    if how != "running":
        node, sink = job()
    node.refresh(engine=engine)
    now = [{"x": r["x"], "y": r["y"]} for r in _now(catalog, "db.t")]
    assert _rows(sink.source().snapshot().table) == _rows(node.to_arrow()) == now
    assert job()[0].refresh(engine=engine).writes[0].mode == "skipped" or change is _swap


@pytest.mark.parametrize("lost", ["schema-id", "schema"])
def test_a_snapshot_that_shows_no_schema_leaves_its_names_to_the_sink(catalog, tmp_path, lost):
    """A snapshot's `schema-id` is optional, and what it names may be gone: a restarted
    job then knows the fields it read from the sink's record alone (#5853)."""
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7), (2, 8)]))
    path = Path(catalog.load_table("db.t").metadata_location.removeprefix("file://"))
    metadata = json.loads(path.read_text(encoding="utf-8"))
    (snapshot,) = metadata["snapshots"]
    if lost == "schema-id":
        del snapshot["schema-id"]
    else:
        snapshot["schema-id"] = 99
    path.write_text(json.dumps(metadata), encoding="utf-8")

    def job():
        source = IcebergSource(catalog, "db.t", name="t")
        return both(source).write(DeltaSink(str(tmp_path / "out")))

    job().refresh()
    _readd(catalog.load_table("db.t"))
    _clean_up(catalog)
    node = job()
    node.refresh()
    assert _rows(node.to_arrow()) == _now(catalog, "db.t")


@pytest.mark.parametrize("restart", [False, True])
def test_a_reuse_dealt_with_is_not_computed_again_without_its_schemas(catalog, restart):
    """The record's id names the reused columns. The sink keeps what tells them (#5853)."""
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7)]))
    _readd(catalog.load_table("db.t"))
    catalog.load_table("db.t").append(_table([(2, 8)]))
    node = _job(catalog)
    node.refresh()
    _clean_up(catalog, all_snapshots=False)
    if restart:
        node = _job(catalog)
    assert node.refresh().writes[0].mode == "skipped"


def test_a_sink_keeps_no_field_ids_that_the_table_shows(catalog, tmp_path):
    """An ordinary commit is what it was: the snapshot's own schema names the fields."""
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7)]))
    source = IcebergSource(catalog, "db.t", name="t")
    out = str(tmp_path / "out")
    both(source).write(DeltaSink(out)).refresh()
    assert FIELDS_KEY not in next(iter(DeltaTable(out).history(1)))
    _rename(catalog.load_table("db.t"), "y", "z")
    source.snapshot()
    assert source._field_ids_at(1) == {"z": [2]}


@pytest.mark.parametrize("change", [_add, _rename])
def test_a_new_name_keeps_the_table_id(catalog, change):
    """No old row holds another value, so the change since is still read as one."""
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7)]))
    source = IcebergSource(catalog, "db.t")
    source.snapshot()
    was = source._table_id()
    change(catalog.load_table("db.t"))
    t = catalog.load_table("db.t")
    t.append(pa.table({"x": [2]}, schema=pa.schema([("x", pa.int64())])))
    batch = source.changes(1)
    assert source._table_id() == was == str(t.metadata.table_uuid)
    assert batch.changes is not None and batch.mode == "change_feed"


def test_without_every_earlier_schema_the_id_is_the_uuid(catalog):
    """An expiry may drop schemas from the metadata, and with them the sign
    that a name was reused. A source that hasn't read the old field can't tell
    then, but no contract is believed for a schema that is gone either."""
    t = catalog.create_table("db.t", schema=XY)
    _readd(t)
    t = catalog.load_table("db.t")
    assert iceberg._reused(t) == {"y": 3}
    last = t.metadata.schemas[-1:]
    t.metadata = t.metadata.model_copy(update={"schemas": last})
    assert not iceberg._whole_history(t)
    assert iceberg._table_id(t) == str(t.metadata.table_uuid)
    gone = SimpleNamespace(schema_id=0)
    assert not iceberg._same_fields(t, [gone])  # type: ignore[list-item]


@pytest.mark.parametrize("change", [_readd, _rename, _add, _drop, _swap])
def test_a_snapshot_is_read_in_the_columns_of_today(catalog, change):
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7)]))
    change(catalog.load_table("db.t"))
    source = IcebergSource(catalog, "db.t")
    assert _rows(source.snapshot().table) == _rows(source.snapshot(1).table)
    assert _rows(source.snapshot().table) == _now(catalog, "db.t")
    assert source.snapshot().table.schema == source.schema()


def test_an_older_snapshot_has_todays_names_unless_one_was_another_fields(catalog):
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7)]))
    source = IcebergSource(catalog, "db.t")
    _rename(catalog.load_table("db.t"))
    catalog.load_table("db.t").append(pa.table({"x": [2], "b": [8]}))
    assert _rows(source.snapshot(1).table) == [{"x": 1, "b": 7}]
    # `y` again, as another field: v1 has the `y` it was written with.
    _drop(catalog.load_table("db.t"), "b")
    _add_long(catalog.load_table("db.t"))
    catalog.load_table("db.t").append(_table([(3, 9)]))
    assert _rows(source.snapshot(1).table) == [{"x": 1, "y": 7}]
    native = source._native(1)
    assert native is not None and _rows(native.scan.to_arrow()) == [{"x": 1, "y": 7}]
    assert [r["y"] for r in _rows(source.snapshot().table)] == [None, None, 9]


def test_an_older_snapshot_with_nulls_in_a_column_that_is_not_null_now(catalog):
    catalog.create_table("db.t", schema=XY).append(_table([(1, None)]))
    t = catalog.load_table("db.t")
    t.delete("x = 1")
    _rename(t)
    with catalog.load_table("db.t").update_schema(allow_incompatible_changes=True) as update:
        update.update_column("b", required=True)
        update.add_column("c", LongType(), required=True)
    source = IcebergSource(catalog, "db.t")
    then = source.snapshot(1)
    assert then.table.to_pylist() == [{"x": 1, "b": None, "c": None}]
    # `b` was NULL in every file then, and nothing is known of `c`.
    assert [f.condition for f in then.facts if "x" not in f.condition] == ['"b" IS NULL', "TRUE"]
    native = source._native(1)
    assert native is not None and native.scan.to_arrow().to_pylist() == then.table.to_pylist()
    assert not source.snapshot().table.schema.field("b").nullable


@sv.transform(requires={"s": [_.x > 0]}, ensures=[_.x > 0])
def positive(s):
    return s.select("x", "y")


@sv.transform(requires={"m": [_.x > 0]})
def down(m):
    return m.select("x", "y")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_contract_says_nothing_of_a_field_that_took_the_name(catalog, engine):
    source = StaticSource(_table([(5, -1)]), name="s")
    positive(source).write(IcebergSink(catalog, "db.mid")).refresh(engine=engine)
    mid = IcebergSource(catalog, "db.mid", name="m")
    down(mid).refresh(engine=engine)
    _swap(catalog.load_table("db.mid"))
    assert mid.stored() is None
    with pytest.raises(PreconditionError, match="violate"):
        down(IcebergSource(catalog, "db.mid", name="m")).refresh(engine=engine)


def test_a_contract_says_nothing_of_rows_written_before_the_swap(catalog):
    """A later write under the same record, by a release that didn't look:
    the older rows still lack the promise, also once their snapshot expired."""
    source = StaticSource(_table([(5, -1)]), name="s")
    positive(source).write(IcebergSink(catalog, "db.mid")).refresh()
    t = catalog.load_table("db.mid")
    assert any("x > 0" in f.condition for f in iceberg.contract_facts(t))
    first = t.current_snapshot()
    _swap(t)
    record = {
        k: v for k, v in first.summary.additional_properties.items() if k.startswith("sverify.")
    }
    t = catalog.load_table("db.mid")
    names = t.schema().column_names
    t.append(_table([(6, 1)]).select(names).cast(t.schema().as_arrow()), snapshot_properties=record)
    assert iceberg.contract_facts(catalog.load_table("db.mid")) == []
    t.maintenance.expire_snapshots().by_id(first.snapshot_id).commit()
    assert iceberg.contract_facts(catalog.load_table("db.mid")) == []


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("partition_by", [None, [("x", "identity")]])
@pytest.mark.parametrize("restart", [False, True])
@pytest.mark.parametrize("change", [_readd, _rename, _drop, _add])
def test_a_sink_whose_columns_changed(catalog, change, restart, partition_by, engine):
    """The sink's rows are replaced where a column is another field than the
    one they were written to. A column added beside them stays."""
    source = StaticSource(_table([(1, 7), (2, 8)]), name="t")

    def job():
        return both(source).write(IcebergSink(catalog, "db.out", partition_by=partition_by))

    node = job()
    node.refresh(engine=engine)
    change(catalog.load_table("db.out"))
    source.apply(Changes(deletes=[(1, 7)]))
    report = (job() if restart else node).refresh(engine=engine)
    write = report.writes[0]
    kept = change is _add and not restart  # a new job can't read the source's change
    assert _now(catalog, "db.out") == [{"x": 2, "y": 8} | ({"note": None} if kept else {})]
    if change is _add:
        assert write.mode == ("row_level" if kept else "overwrite")
    else:
        cause = "another writer dropped or renamed the column y (replacing the rows restores it)"
        assert (write.mode, write.cause) == ("overwrite", cause) and cause in str(report)
    assert job().refresh(engine=engine).writes[0].mode == "skipped"


def test_maintenance_leaves_the_sign_of_a_changed_column(catalog):
    """A compaction after the change is no write of the sink's."""
    node = both(StaticSource(_table([(1, 7)]), name="t")).write(IcebergSink(catalog, "db.out"))
    node.refresh()
    catalog.load_table("db.out").append(_table([]))
    _readd(catalog.load_table("db.out"))
    IcebergSink(catalog, "db.out").maintain()
    assert node.refresh().writes[0].mode == "overwrite"
    assert _now(catalog, "db.out") == [{"x": 1, "y": 7}]


@sv.transform()
def joined(events, t):
    return events.join(t, events.k == t.x).select("k", "y")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("purge", [False, True])
def test_rows_that_another_source_no_longer_has_are_kept(catalog, purge, engine):
    """The node is computed again unasked, so it stops where the sink may have
    the only copy: beside a query, whose old rows may be gone."""
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7), (2, 8)]))
    events = [1, 2]

    def query(k):
        return pa.table({"k": pa.array([x for x in events if k is None or x > k], pa.int64())})

    def job():
        source = IcebergSource(catalog, "db.t", name="t")
        return joined(from_query(query, cursor_on="k", name="events"), source).write(
            IcebergSink(catalog, "db.out")
        )

    job().refresh(engine=engine)
    if purge:
        events.remove(1)
    _readd(catalog.load_table("db.t"))
    with pytest.raises(SinkKept, match="a column name of a source table stands for another field"):
        job().refresh(engine=engine)
    assert _now(catalog, "db.out") == [{"k": 1, "y": 7}, {"k": 2, "y": 8}]


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("purge", [False, True])
def test_a_sink_whose_columns_changed_keeps_the_only_copy(catalog, purge, engine):
    """Its rows are replaced only where the sources still give them (ruling 541)."""
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7), (2, 8)]))
    events = [1, 2]

    def query(k):
        return pa.table({"k": pa.array([x for x in events if k is None or x > k], pa.int64())})

    def job():
        source = IcebergSource(catalog, "db.t", name="t")
        return joined(from_query(query, cursor_on="k", name="events"), source).write(
            IcebergSink(catalog, "db.out")
        )

    job().refresh(engine=engine)
    _rename(catalog.load_table("db.out"))
    if not purge:
        assert job().refresh(engine=engine).writes[0].mode == "overwrite"
        assert _now(catalog, "db.out") == [{"k": 1, "y": 7}, {"k": 2, "y": 8}]
        return
    events.remove(1)
    before = catalog.load_table("db.out").metadata
    with pytest.raises(SinkKept, match="dropped or renamed the column y .*Nothing was written"):
        job().refresh(engine=engine)
    assert catalog.load_table("db.out").metadata == before


def test_rows_deleted_from_the_table_itself_go(catalog):
    """An Iceberg table's delete is a change like any other, so it stops nothing."""
    catalog.create_table("db.t", schema=XY).append(_table([(1, 7), (2, 8)]))
    _job(catalog).refresh()
    _readd(catalog.load_table("db.t"))
    catalog.load_table("db.t").delete("x = 1")
    with pytest.warns(SverifyWarning, match="stands for another field"):
        assert _job(catalog).refresh().writes[0].mode == "overwrite"
    assert _now(catalog, "db.out") == [{"x": 2, "y": None}]


def test_ids_of_one_table():
    fields = 'u-1 fields {"a} where b": 3}'
    assert same_table("u-1", fields) and same_table("u-1 where x > 0", f"{fields} where x > 0")
    assert same_table("u-1 where a = ' fields '", "u-1 where a = ' fields '")
    assert not same_table("u-1", "u-2") and not same_table("u-1", fields.replace("u-1", "u-2"))
    assert not same_table("u-1 where x > 0", "u-1 where x > 1")
    assert not same_table("u-1", f"{fields} where x > 0")


def test_final_buckets_are_kept(catalog, tmp_path):
    pytest.importorskip("deltalake")
    schema = pa.schema([("ts", pa.timestamp("us")), ("y", pa.int64())])
    start = datetime(2026, 1, 1)
    rows = [{"ts": start + timedelta(hours=h), "y": 1} for h in range(10)]
    catalog.create_table("db.t", schema=schema).append(pa.Table.from_pylist(rows, schema))

    @sv.transform(requires={"t": [sv.arrives_within("ts", timedelta(hours=2))]})
    def hourly(t):
        return t.group_by(t.ts.truncate("h").name("hour")).aggregate(n=t.count(), s=t.y.sum())

    def job():
        source = IcebergSource(catalog, "db.t", name="t")
        return hourly(source).write(DeltaSink(str(tmp_path / "out")))

    job().refresh()
    _readd(catalog.load_table("db.t"))
    with pytest.raises(SinkKept, match="final buckets"):
        job().refresh()


def test_a_struct_field_dropped_and_added_again(catalog):
    """Polars finds what is inside a struct by name, so the driver reads it."""
    pytest.importorskip("sverify_polars")
    inner = pa.struct([("z", pa.int64()), ("code", pa.int64())])
    schema = pa.schema([("id", pa.int64()), ("c", inner)])
    t = catalog.create_table("db.t", schema=schema)
    t.append(pa.table({"id": [1], "c": [{"z": 1, "code": 7}]}, schema=schema))

    @sv.transform()
    def field(t):
        return t.select("id", code=t.c.code)

    kept = field(IcebergSource(catalog, "db.t", name="t"))
    kept.refresh(engine="polars")
    assert iceberg._by_id(t)
    with t.update_schema(allow_incompatible_changes=True) as update:
        update.delete_column(("c", "code"))
    with t.update_schema() as update:
        update.add_column(("c", "code"), LongType())
    t = catalog.load_table("db.t")
    assert not iceberg._by_id(t)
    for node in (kept, field(IcebergSource(catalog, "db.t", name="t"))):
        node.refresh(engine="polars")
        assert node.to_arrow().to_pylist() == [{"id": 1, "code": None}]


def test_a_replaced_sink_keeps_the_field_whose_nullability_alone_changes(catalog):
    """So a rollback finds the column's values."""
    rows = _table([(1, 7)])
    positive(StaticSource(rows, name="s")).write(IcebergSink(catalog, "db.out")).refresh()
    first = catalog.load_table("db.out")
    both(StaticSource(rows, name="t")).write(IcebergSink(catalog, "db.out")).refresh()
    t = catalog.load_table("db.out")
    assert first.schema().find_field("x").required and not t.schema().find_field("x").required
    assert iceberg._fields(t.schema()) == iceberg._fields(first.schema())
    t.manage_snapshots().rollback_to_snapshot(first.current_snapshot().snapshot_id).commit()
    assert _now(catalog, "db.out") == [{"x": 1, "y": 7}]


@sv.transform()
def above(t):
    return t.filter(t.y > 3).select("k", "y")


@sv.transform()
def every(t):
    return t.select("k", "y")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("given", [False, True], ids=["query", "where"])
def test_a_file_the_old_column_ruled_out_is_read(catalog, given, engine):
    """In one running job: `y` is 0 in the file, so its statistics rule it out,
    and `x` is 4, which then takes the name. The names and types stay the same."""
    schema = pa.schema([(n, pa.int64()) for n in "kyx"])
    catalog.create_table("db.t", schema=schema).append(_table([(1, 0, 4)], schema))
    source = IcebergSource(catalog, "db.t", name="t", where="y > 3" if given else None)
    node = (every if given else above)(source).write(IcebergSink(catalog, "db.out"))
    node.refresh(engine=engine)
    assert _rows(node.to_arrow()) == []
    t = catalog.load_table("db.t")
    _drop(t)
    _rename(t, "x", "y")
    _add_long(t, "x")
    node.refresh(engine=engine)
    assert _now(catalog, "db.out") == _rows(node.to_arrow()) == [{"k": 1, "y": 4}]


def _add_bare_file(t: Table, at, *, mapping: bool) -> None:
    """A Parquet file without field ids joins the table, and its name mapping
    stays or goes."""
    file = f"{at}/bare.parquet"
    pq.write_table(_table([(1, 5), (2, 6)]), file)
    t.add_files([f"file://{file}"])
    if not mapping:
        with t.transaction() as change:
            change.remove_properties("schema.name-mapping.default")


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("when", ["at first", "while it runs", "before a restart"])
def test_a_file_without_field_ids_is_refused(catalog, tmp_path, when, engine) -> None:
    """#5922: DuckDB and Polars gave NULLs in every column."""
    t = catalog.create_table("db.t", XY)
    t.append(_table([(8, 9)]))
    job = _job(catalog)
    if when != "at first":
        job.refresh(engine=engine)
    _add_bare_file(t, tmp_path, mapping=False)
    if when == "before a restart":
        job = _job(catalog)
    for _again in range(2):
        with pytest.raises(Exception, match="(?i)field.?ids"):
            job.refresh(engine=engine)
    if when != "at first":
        assert _now(catalog, "db.out") == _rows(_table([(8, 9)]))


@pytest.mark.parametrize("engine", PROFILED)
def test_a_file_without_field_ids_is_read_by_the_name_mapping(catalog, tmp_path, engine) -> None:
    t = catalog.create_table("db.t", XY)
    t.append(_table([(8, 9)]))
    _add_bare_file(t, tmp_path, mapping=True)
    _job(catalog).refresh(engine=engine)
    assert _now(catalog, "db.out") == _rows(_table([(1, 5), (2, 6), (8, 9)]))
