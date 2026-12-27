"""A `DeltaSink` on S3 (moto's server, `conftest.py`): writes, maintenance and
a restart past another writer's compaction."""

from datetime import timedelta

import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import DUCKDB_POLARS
from _pipelines import doubled, make_orders, paid, recomputed, rows
from sverify.io import DeltaSink, DeltaSource

pytest.importorskip("moto.server")


def job(tmp_path, uri, store, src=None, **options):
    if src is None:
        src = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "bob", 7)])
    sink = DeltaSink(uri, storage_options=store, **options)
    return src, doubled(paid(src)).write(sink)


def grow(src):
    from deltalake import write_deltalake

    from _pipelines import orders_table

    n = DeltaTable(src.uri).to_pyarrow_table().num_rows
    write_deltalake(src.uri, orders_table([(10 + n, "cy", 1)]), mode="append")


@pytest.mark.slow
def test_maintenance_on_s3(tmp_path, lake):
    root, store = lake
    uri = f"{root}/big"
    src, stored = job(
        tmp_path,
        uri,
        store,
        checkpoint_interval=2,
        compact_every=2,
        vacuum_retention=timedelta(0),
    )
    for _ in range(3):
        stored.refresh()
        grow(src)
    stored.refresh()
    dt = DeltaTable(uri, storage_options=store.options())
    assert dt.metadata().configuration["delta.checkpointInterval"] == "2"
    assert "OPTIMIZE" in [c["operation"] for c in dt.history()]
    assert len(dt.file_uris()) <= 2
    _, again = job(tmp_path, uri, store, src)
    entry = again.refresh()["big"]
    assert entry.started is not None and entry.started.startswith("resumed from")
    assert rows(again) == recomputed(doubled(paid(src)), src)


@pytest.mark.slow
def test_a_restart_on_s3_resumes_past_another_writers_compaction(tmp_path, lake):
    root, store = lake
    uri = f"{root}/big"
    src, stored = job(tmp_path, uri, store)
    stored.refresh()
    grow(src)
    stored.refresh()
    DeltaTable(uri, storage_options=store.options()).optimize.compact()
    assert DeltaSource(uri, storage_options=store).stored() is not None
    grow(src)
    _, again = job(tmp_path, uri, store, src)
    entry = again.refresh()["big"]
    assert entry.started is not None and entry.started.startswith("resumed from")
    assert entry.write is not None and entry.write.mode == "merge"
    assert rows(again) == recomputed(doubled(paid(src)), src)


@pytest.mark.slow
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("feed", [True, False], ids=["change feed", "compared"])
@pytest.mark.parametrize("change", ["updated", "compacted"])
@pytest.mark.parametrize("audit", [False, True])
def test_a_running_job_goes_on_where_a_source_on_s3_was_vacuumed(lake, engine, feed, change, audit):
    """#5739: the files of the version that the job holds are gone, which only a read
    shows on S3. Each refresh stopped until the job was restarted."""
    root, store = lake
    options = store.options()

    def put(name, **row):
        table = pa.table({c: [v] for c, v in row.items()})
        config = {"delta.enableChangeDataFeed": "true"} if feed else None
        uri = f"{root}/{name}"
        write_deltalake(uri, table, mode="append", configuration=config, storage_options=options)

    @sv.transform()
    def both(o, c):
        return o.join(c, "k").select("k", "v", "w")

    for k in (1, 2):
        put("o", k=k, v=k)
        put("c", k=k, w=k)
    sources = (DeltaSource(f"{root}/{n}", name=n, storage_options=store) for n in ("o", "c"))
    node = both(*sources).write(DeltaSink(f"{root}/both", storage_options=store))
    node.refresh(engine=engine)
    table = DeltaTable(f"{root}/c", storage_options=options)
    if change == "updated":
        table.update({"w": "w + 10"})
    else:
        table.optimize.compact()
    table.vacuum(retention_hours=0, dry_run=False, enforce_retention_duration=False)
    put("c", k=2, w=7)
    node.refresh(engine=engine, audit=audit)
    stored = DeltaTable(f"{root}/both", storage_options=options).to_pyarrow_table().to_pylist()
    old = [(1, 1, 11), (2, 2, 12)] if change == "updated" else [(1, 1, 1), (2, 2, 2)]
    assert sorted((r["k"], r["v"], r["w"]) for r in stored) == sorted([*old, (2, 2, 7)])
