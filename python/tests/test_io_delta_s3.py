"""A `DeltaSink` on S3 (moto's server, `conftest.py`): writes, maintenance and
a restart past another writer's compaction."""

import os
from datetime import timedelta

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable, write_deltalake
from pyarrow.fs import LocalFileSystem, S3FileSystem

import sverify as sv
from _engines import DUCKDB_POLARS
from _pipelines import doubled, make_orders, paid, recomputed, rows
from sverify._scan import Scan
from sverify.io import DeltaSink, DeltaSource, IcebergSource
from test_io_native import httpfs  # noqa: F401  # a fixture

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


#: File names that a reader could take for a pattern, and other names that it would match.
NAMES = ["a*b", "a[b]c", "a?b", "a#b %20", "a\\b", "a\\*b", "a*\\b", "a?*b"]
DECOYS = ["aXb", "abc", "ab", "a\\Xb", "aXXb"]
WINDOWS = pytest.mark.skipif(os.name == "nt", reason="Windows allows no such name")


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("on_s3", [True, pytest.param(False, marks=WINDOWS)], ids=["s3", "local"])
def test_a_files_name_is_no_pattern(request, tmp_path, lake, on_s3, engine):
    """A reader opens the file of that name only, in S3 and on a disk."""
    if on_s3 and engine == "duckdb":
        request.getfixturevalue("httpfs")
    root, store = lake if on_s3 else (str(tmp_path), None)
    fs = S3FileSystem(**_arrow_s3(store)) if store else LocalFileSystem()
    for x, name in enumerate([*NAMES, *DECOYS]):
        at = f"{root}/{name}".removeprefix("s3://")
        if not on_s3:
            fs.create_dir(at)
        pq.write_table(pa.table({"x": pa.array([x], pa.int64())}), f"{at}/f", filesystem=fs)
    schema = pa.schema([("x", pa.int64())])
    for some in (NAMES, *([n] for n in NAMES)):
        scan = Scan(tuple(f"{root}/{n}/f" for n in some), schema, None, None, "t", storage=store)
        if engine == "duckdb":
            from sverify_duckdb.scan import read_scan

            got = read_scan(scan)
        else:
            from sverify_polars.scan import lazy_scan

            got = lazy_scan(scan).collect().to_arrow()
        assert sorted(got["x"].to_pylist()) == [NAMES.index(n) for n in some]
        assert scan.readable() and scan._found_lost() is None


def _arrow_s3(store):
    options = store.options()
    return {
        "access_key": options["AWS_ACCESS_KEY_ID"],
        "secret_key": options["AWS_SECRET_ACCESS_KEY"],
        "region": options["AWS_REGION"],
        "endpoint_override": options["AWS_ENDPOINT_URL"],
    }


@WINDOWS
@pytest.mark.backend("duckdb")
def test_a_rewritten_file_has_no_other_files_rows(tmp_path):
    """`DeltaSink` copies a file without its deleted rows, and named by a pattern it
    copied the rows of each file that matches."""
    from sverify_duckdb.sink import rewrite

    for x, name in enumerate([*NAMES, *DECOYS]):
        pq.write_table(pa.table({"x": pa.array([x, 99], pa.int64())}), tmp_path / name)
    gone = pa.table({"pos": pa.array([1], pa.int64())})
    for x, name in enumerate(NAMES):
        assert rewrite(str(tmp_path / name), gone, str(tmp_path / "new")) == 1
        assert pq.read_table(tmp_path / "new")["x"].to_pylist() == [x]
