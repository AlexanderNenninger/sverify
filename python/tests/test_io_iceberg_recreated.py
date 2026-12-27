"""An Iceberg source dropped and created again under the same identifier
(#533, the Iceberg case of #516): its sequence numbers start over, and its
table UUID is new. A sink holds rows of the old table, so it must be
rewritten from the new one, whatever the epochs say."""

import warnings
from datetime import UTC

import pyarrow as pa
import pytest
from ibis import _
from pyiceberg.catalog.sql import SqlCatalog

import sverify as sv
from sverify.io import IcebergSink, IcebergSource

SCHEMA = pa.schema([("id", pa.int64()), ("amount", pa.int64())])
ORDERS, SINK = "db.orders", "db.paid"


@sv.transform(requires={"orders": [_.amount >= 0]})
def paid(orders):
    return orders.filter(orders.amount > 0)


def create(catalog, ids: list[int]) -> None:
    catalog.create_table(ORDERS, schema=SCHEMA)
    append(catalog, ids)


def append(catalog, ids: list[int]) -> None:
    rows = pa.table({"id": ids, "amount": [5] * len(ids)}, schema=SCHEMA)
    catalog.load_table(ORDERS).append(rows)


def ids(catalog) -> list[int]:
    return sorted(r["id"] for r in catalog.load_table(SINK).scan().to_arrow().to_pylist())


def job(catalog):
    return paid(IcebergSource(catalog, ORDERS, name="orders")).write(IcebergSink(catalog, SINK))


@pytest.fixture
def lake(tmp_path):
    """orders at v4 (ids 1-5), and `paid` stored from it."""
    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    create(cat, [1, 2])
    for i in (3, 4, 5):
        append(cat, [i])
    node = job(cat)
    node.refresh()
    assert ids(cat) == [1, 2, 3, 4, 5]
    return cat, node


def recreate(catalog, ids: list[int], more: int = 0) -> None:
    catalog.drop_table(ORDERS)
    create(catalog, ids)
    for i in range(more):
        append(catalog, [100 + i])


def test_recreated_at_lower_versions_same_process(lake):
    cat, node = lake
    recreate(cat, [10, 11])  # now at v1, below the sink's epoch 4
    report = node.refresh()
    assert report.writes[0].mode == "overwrite"
    assert report.writes[0].cause == (
        "the table holds rows computed from another table of a source's name"
    )
    assert ids(cat) == sorted(node.to_arrow().column("id").to_pylist()) == [10, 11]
    # The next refresh skips: the sink holds this state.
    assert node.refresh().writes[0].mode == "skipped"
    append(cat, [12])
    node.refresh()
    assert ids(cat) == [10, 11, 12]


def test_recreated_at_lower_versions_restarted_job(lake):
    cat, _node = lake
    recreate(cat, [10, 11])
    assert job(cat).refresh().writes[0].mode == "overwrite"
    assert ids(cat) == [10, 11]
    assert job(cat).refresh().writes[0].mode == "skipped"


def test_recreated_at_higher_versions_same_process(lake):
    cat, node = lake
    recreate(cat, [10, 11], more=4)  # now at v5: v4 is the new table's
    report = node.refresh()
    assert "created again" in str(report)
    assert (
        ids(cat) == sorted(node.to_arrow().column("id").to_pylist()) == [10, 11, 100, 101, 102, 103]
    )


def test_recreated_at_higher_versions_restarted_job(lake):
    cat, _node = lake
    recreate(cat, [10, 11], more=4)
    report = job(cat).refresh()
    assert "resumed" not in str(report)
    assert report.writes[0].mode == "overwrite"
    assert ids(cat) == [10, 11, 100, 101, 102, 103]


def test_the_contract_records_the_table_uuid(lake):
    cat, _node = lake
    contract = IcebergSource(cat, SINK).contract()
    assert contract is not None
    assert contract.table_ids == {"orders": str(cat.load_table(ORDERS).metadata.table_uuid)}


def test_recreated_at_the_same_version(lake):
    """Back at the version the pipeline holds (#3751): the new table's rows
    replace the old ones, though the version says unchanged."""
    cat, node = lake
    recreate(cat, [10, 11], more=3)  # v4 again
    node.refresh()
    assert ids(cat) == sorted(node.to_arrow().column("id").to_pylist()) == [10, 11, 100, 101, 102]
    assert node.refresh().writes[0].mode == "skipped"


def test_a_sink_created_again_empty_is_written_in_full(lake):
    """The sink's table dropped and created empty (#3751): with no record,
    the next write replaces the rows rather than add the change."""
    cat, node = lake
    schema = cat.load_table(SINK).schema()
    cat.drop_table(SINK)
    cat.create_table(SINK, schema=schema)
    append(cat, [6])
    assert node.refresh().writes[0].mode == "overwrite"
    assert ids(cat) == [1, 2, 3, 4, 5, 6]
    assert node.refresh().writes[0].mode == "skipped"


def rollback(catalog, version: int) -> None:
    """Roll the orders back to the snapshot of sequence number `version`."""
    t = catalog.load_table(ORDERS)
    s = next(s for s in t.snapshots() if s.sequence_number == version)
    t.manage_snapshots().rollback_to_snapshot(s.snapshot_id).commit()


@pytest.mark.parametrize("restart", [False, True])
def test_a_source_rolled_back_rewrites_the_sink(lake, restart):
    """Ruling 515: rolled back under the same table id, the orders' version
    goes down. The sink's rows read a version the table no longer holds:
    they are replaced, and the write says why, where a slower writer at a
    lower version skips (#517). The next refresh skips; a commit after the
    rollback is written on."""
    cat, node = lake
    rollback(cat, 2)  # ids 1-3
    if restart:
        node = job(cat)
    w = node.refresh().writes[0]
    assert w.mode == "overwrite"
    assert w.cause is not None and "orders no longer holds" in w.cause
    assert ids(cat) == [1, 2, 3]
    again = node.refresh().writes[0]
    assert again.mode == "skipped" and again.cause is None
    append(cat, [6])
    assert node.refresh().writes[0].cause is None
    assert ids(cat) == [1, 2, 3, 6]


@pytest.mark.parametrize("kept", [True, False])
def test_a_record_of_0_11_stops_once_at_a_rolled_back_source(lake, kept, tmp_path, monkeypatch):
    """#5247: the sink is a DeltaSink, which may hold rows that no source has
    any more, and a record of 0.11 doesn't say. The rows of the versions that
    were rolled back look the same. Written by this release, the sink follows
    its source as ruling 515 has it."""
    pytest.importorskip("deltalake")
    from sverify import _meta
    from sverify.io import DeltaSink, DeltaSource

    cat, _node = lake
    path = str(tmp_path / "paid")

    def delta():
        return paid(IcebergSource(cat, ORDERS, name="orders")).write(DeltaSink(path))

    with monkeypatch.context() as patch:
        if kept:
            patch.setattr(_meta, "VERSION", "0.11.0")
        delta().refresh()
    rollback(cat, 2)  # ids 1-3
    if kept:
        with pytest.raises(ValueError, match=r"and orders is at v2\). Nothing was written"):
            delta().refresh()
    else:
        delta().refresh()
    left = sorted(DeltaSource(path).snapshot().table["id"].to_pylist())
    assert left == ([1, 2, 3, 4, 5] if kept else [1, 2, 3])


def test_a_commit_after_a_rollback_is_written_on(lake):
    """Ruling 515: rolled back, then committed to: the new version is above
    the recorded one, and the sink takes the rows of the new history."""
    cat, node = lake
    rollback(cat, 2)
    append(cat, [6])  # sequence number 5, above the sink's 4
    node.refresh()
    assert ids(cat) == [1, 2, 3, 6]


def test_an_iceberg_source_says_which_versions_it_gave_up(tmp_path):
    """Ruling 515: a version is given up where the current snapshot's
    history reaches back past it without it; one an expiry cut off is not."""
    from datetime import datetime

    from sverify.io._common import rolled_back

    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    create(cat, [1])
    for i in (2, 3, 4):
        append(cat, [i])
    src = IcebergSource(cat, ORDERS)
    assert not any(rolled_back(src, v) for v in (1, 4))
    rollback(cat, 2)
    assert [rolled_back(src, v) for v in (1, 2, 3, 4)] == [False, False, True, True]
    append(cat, [5])  # sequence number 5
    assert [rolled_back(src, v) for v in (2, 4, 5)] == [False, True, False]
    append(cat, [6])
    t = cat.load_table(ORDERS)
    head = t.current_snapshot()
    assert head is not None
    now = datetime.fromtimestamp(head.timestamp_ms / 1000, UTC)
    t.maintenance.expire_snapshots().older_than(now).commit()
    assert not any(rolled_back(src, v) for v in (5, 6))


def test_a_refresh_pinned_back_is_refused_where_the_table_holds_its_version(lake):
    """#4320: pinned to an older version the table still holds, the change
    would keep the newer rows under the older version; after a rollback past
    the pipeline's version, the pin is where the table is."""
    cat, node = lake
    pipe = node._view().pipeline
    with pytest.raises(ValueError, match="is before version 4, which the reader holds"):
        pipe.refresh(until={"orders": 2})
    rollback(cat, 2)
    pipe.refresh(until={"orders": 2})
    assert pipe.versions["orders"] == 2


def test_recreated_behind_the_same_source_object(lake):
    """A new node over the source object that read the old table sees that the
    table is another one (G2, #5697): the object's cache of ids is not asked."""
    cat, _node = lake
    source = IcebergSource(cat, ORDERS, name="orders")
    paid(source).write(IcebergSink(cat, SINK)).refresh()
    recreate(cat, [10, 11])
    paid(source).write(IcebergSink(cat, SINK)).refresh()
    assert ids(cat) == [10, 11]
