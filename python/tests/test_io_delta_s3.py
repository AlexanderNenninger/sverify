"""A `DeltaSink` on S3 (moto's server, `conftest.py`): writes, maintenance and
a restart past another writer's compaction."""

import io
from datetime import timedelta

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable, write_deltalake

import sverify as sv
from _engines import DUCKDB_POLARS
from _pipelines import doubled, make_orders, paid, recomputed, rows
from sverify._scan import Scan
from sverify.io import DeltaSink, DeltaSource, IcebergSource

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


#: Partition values that a path holds percent-encoded, and that a second decoding, a URI
#: parser or a file pattern would take for something else.
ODD = [
    "a",
    "a b",
    "ü",
    "a+b",
    "a%b",
    "a%20b",
    "a=b",
    "a#b",
    "a?b",
    "a/b",
    "a&b",
    "a*b",
    "a[b]c",
    None,
]


@pytest.mark.slow
@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("kind", ["delta", "iceberg"])
@pytest.mark.parametrize("on_s3", [True, False], ids=["s3", "local"])
def test_a_partition_value_can_hold_any_character(tmp_path, lake, on_s3, kind, engine):
    """#6300: on S3, a Delta file whose path is percent-encoded in the log wasn't found."""
    root, store = lake if on_s3 else (str(tmp_path), None)

    def rows_at(x):
        return pa.table({"p": ODD, "x": pa.array([x] * len(ODD), pa.int64())})

    if kind == "delta":
        uri, options = f"{root}/t", store.options() if store else None

        def put(x):
            write_deltalake(
                uri, rows_at(x), mode="append", partition_by=["p"], storage_options=options
            )

        def source():
            return DeltaSource(uri, name="t", storage_options=store)

        def change():
            table = DeltaTable(uri, storage_options=options)
            table.update({"x": "x + 10"})
            table.vacuum(retention_hours=0, dry_run=False, enforce_retention_duration=False)

    else:
        from pyiceberg.catalog.sql import SqlCatalog
        from pyiceberg.transforms import IdentityTransform

        from test_io_iceberg_s3 import catalog

        if on_s3:
            cat = catalog(tmp_path, lake)
        else:
            cat = SqlCatalog("l", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{root}/wh")
            cat.create_namespace("db")
        made = cat.create_table("db.t", schema=rows_at(1).schema)
        with made.update_spec() as spec:
            spec.add_field("p", IdentityTransform(), "p")

        def put(x):
            cat.load_table("db.t").append(rows_at(x))

        def source():
            return IcebergSource(cat, "db.t", name="t")

        def change():
            cat.load_table("db.t").overwrite(rows_at(11))

    @sv.transform()
    def copy(t):
        return t.select("p", "x")

    def job():
        return copy(source()).write(DeltaSink(str(tmp_path / "out")))

    def check(*xs):
        got = DeltaTable(str(tmp_path / "out")).to_pyarrow_table().to_pylist()
        want = [(str(p), x) for p in ODD for x in xs]
        assert sorted((str(r["p"]), r["x"]) for r in got) == sorted(want)

    put(1)
    running = job()
    running.refresh(engine=engine)
    check(1)
    change()
    running.refresh(engine=engine)
    check(11)
    put(2)
    job().refresh(engine=engine, audit=True)
    check(11, 2)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
def test_a_name_in_s3_is_no_pattern(lake, engine):
    """An object's key can hold `*`, `?` or `[`, and the reader opens that object only."""
    boto3 = pytest.importorskip("boto3")
    root, store = lake
    options = store.options()
    s3 = boto3.client(
        "s3",
        endpoint_url=options["AWS_ENDPOINT_URL"],
        aws_access_key_id="test",
        aws_secret_access_key="test",
        region_name="us-east-1",
    )
    names = ["a*b", "a[b]c", "a?b", "a#b %20"]
    for x, name in enumerate([*names, "a_b", "abc", "ab"]):
        file = io.BytesIO()
        pq.write_table(pa.table({"x": pa.array([x], pa.int64())}), file)
        s3.put_object(Bucket=root.removeprefix("s3://"), Key=f"{name}/f", Body=file.getvalue())
    schema = pa.schema([("x", pa.int64())])
    for some in (names, *([n] for n in names)):
        scan = Scan(tuple(f"{root}/{n}/f" for n in some), schema, None, None, "t", storage=store)
        if engine == "duckdb":
            from sverify_duckdb.scan import read_scan

            got = read_scan(scan)
        else:
            from sverify_polars.scan import lazy_scan

            got = lazy_scan(scan).collect().to_arrow()
        assert sorted(got["x"].to_pylist()) == [names.index(n) for n in some]
        assert scan._found_lost() is None
