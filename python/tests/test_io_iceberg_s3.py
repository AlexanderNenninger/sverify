"""Iceberg tables in S3, read by each engine itself (#3760, ruling 445): data
files, position deletes and equality deletes on moto's S3 server, with the
options of the table's FileIO. Also Delta on Polars with the source's
`Storage` (Q4).

pyiceberg reads no equality delete, so the expected rows are the table spec's
rule, written out by hand as in `test_io_iceberg_equality.py`."""

import uuid
import warnings
from types import SimpleNamespace

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.manifest import DataFile, DataFileContent, FileFormat
from pyiceberg.table.snapshots import Operation
from pyiceberg.typedef import Record

import sverify as sv
from _engines import DUCKDB_POLARS
from sverify._scan import Scan
from sverify.engines import UnsupportedError
from sverify.incremental import Pipeline
from sverify.io import DeltaSink, IcebergSource
from sverify.io.iceberg import _file_uris, _RowLevel, _s3_options, _s3_unmapped
from test_io_iceberg_equality import delete_where_equal
from test_io_native import httpfs, native, s3_orders  # noqa: F401  # httpfs is a fixture

SENTINEL = "planted-token-3760"


def catalog(tmp_path, lake, **more):
    """A SQL catalog whose warehouse is the moto bucket, with S3 options in
    its FileIO properties, as a user's catalog configuration gives them."""
    warnings.filterwarnings("ignore", module="pyiceberg")
    root, store = lake
    o = store.options()
    cat = SqlCatalog(
        "lake",
        uri=f"sqlite:///{tmp_path}/catalog.db",
        warehouse=f"{root}/wh",
        **{
            "s3.endpoint": o["AWS_ENDPOINT_URL"],
            "s3.access-key-id": o["AWS_ACCESS_KEY_ID"],
            "s3.secret-access-key": o["AWS_SECRET_ACCESS_KEY"],
            "s3.region": o["AWS_REGION"],
            **more,
        },
    )
    cat.create_namespace("db")
    return cat


def rows(ids):
    return pa.table({"id": pa.array(ids, pa.int64()), "k": [f"k{i}" for i in ids]})


def delete_positions(t, path: str, positions: list[int]) -> None:
    """Commit a position delete file deleting `positions` of data file `path`."""
    schema = pa.schema(
        [
            pa.field("file_path", pa.string(), False, {"PARQUET:field_id": "2147483546"}),
            pa.field("pos", pa.int64(), False, {"PARQUET:field_id": "2147483545"}),
        ]
    )
    name = t.location_provider().new_data_location(f"{uuid.uuid4()}-pos-deletes.parquet")
    with t.io.new_output(name).create(overwrite=True) as f:
        deletes = pa.table({"file_path": [path] * len(positions), "pos": positions}, schema)
        pq.write_table(deletes, f)
    data = DataFile.from_args(
        content=DataFileContent.POSITION_DELETES,
        file_path=name,
        file_format=FileFormat.PARQUET,
        partition=Record(),
        record_count=len(positions),
        file_size_in_bytes=len(t.io.new_input(name)),
        column_sizes={},
        value_counts={},
        null_value_counts={},
        nan_value_counts={},
        lower_bounds={},
        upper_bounds={},
        spec_id=t.spec().spec_id,
    )
    with t.transaction() as tx:
        _RowLevel(
            [data], operation=Operation.OVERWRITE, transaction=tx, io=t.io, snapshot_properties={}
        ).commit()


def orders(cat) -> IcebergSource:
    """ids 1-6 in two files, id 2 deleted by position and id 5 by equality."""
    t = cat.create_table("db.orders", schema=rows([1]).schema)
    t.append(rows([1, 2, 3, 4]))
    first = t.inspect.files().column("file_path").to_pylist()[0]
    t.append(rows([5, 6]))
    delete_positions(t, first, [1])
    delete_where_equal(t, ["id"], rows([5]))
    return IcebergSource(cat, "db.orders")


WANT = [1, 3, 4, 6]


def ids(table) -> list[int]:
    return sorted(table.column("id").to_pylist())


def test_an_s3_iceberg_scan_names_its_files_in_s3(tmp_path, lake):
    scan = native(orders(catalog(tmp_path, lake)))
    assert scan.files and all(f.startswith("s3://") for f in scan.files)
    assert scan.equality and scan.equality[0].file.startswith("s3://")
    assert scan.deleted is not None and scan.deleted.num_rows == 1
    assert scan.deleted.column("file").to_pylist()[0] in scan.files
    assert scan.storage is not None
    assert scan.storage.options()["AWS_ENDPOINT_URL"].startswith("http://")
    assert scan.storage.options()["AWS_ALLOW_HTTP"] == "true"


@pytest.mark.backend("duckdb")
def test_duckdb_reads_an_s3_iceberg_table_itself(tmp_path, lake, httpfs):  # noqa: F811
    from sverify_duckdb import _read_route
    from sverify_duckdb.scan import reaches, read_scan

    src = orders(catalog(tmp_path, lake))
    scan = native(src)
    assert reaches(scan)
    assert ids(read_scan(scan)) == WANT
    pipe = Pipeline(sv.connect())
    pipe.source("orders", src)
    assert isinstance(pipe.con.get("orders"), Scan)
    assert _read_route(pipe.con, "orders")[0] == "native"


@pytest.mark.backend("polars")
def test_polars_reads_an_s3_iceberg_table_itself(tmp_path, lake):
    from sverify_polars.scan import lazy_scan

    scan = native(orders(catalog(tmp_path, lake)))
    assert ids(lazy_scan(scan).collect().to_arrow()) == WANT


@pytest.mark.backend("polars")
def test_polars_reads_an_s3_delta_table_with_the_sources_storage(lake):
    """Polars is given the scan's options (ruling 445, Q4): before #3760 it read
    S3 with the default chain alone, which has no moto endpoint."""
    from sverify_polars.scan import lazy_scan

    root, store = lake
    src = s3_orders(root, store)
    scan = native(src)
    assert ids(lazy_scan(scan).collect().to_arrow()) == ids(src.snapshot().table)


@pytest.mark.backend("spark")
def test_a_spark_cluster_refuses_positions_too_many_for_the_plan(tmp_path, lake):
    """Ruling 445, P2 and amendment A: off a local session, deleted positions go
    into the plan as literals up to a bound per file and in all; past it they
    would reach the session as a table built in the driver, which is refused."""
    pytest.importorskip("pyspark")
    from dataclasses import replace

    from sverify_spark.scan import (
        POSITIONS_IN_PLAN,
        POSITIONS_IN_PLANS,
        positions_off_driver,
        spark_scan,
    )

    scan = native(orders(catalog(tmp_path, lake)))
    cluster = SimpleNamespace(sparkContext=SimpleNamespace(master="spark://h:7077"))
    local = SimpleNamespace(sparkContext=SimpleNamespace(master="local[2]"))
    assert positions_off_driver(cluster, scan) is None  # one position: in the plan
    n = POSITIONS_IN_PLAN + 1
    many = pa.table({"file": [scan.files[0]] * n, "pos": pa.array(range(n), pa.int64())})
    big = replace(scan, deleted=many)
    assert positions_off_driver(local, big) is None
    with pytest.raises(UnsupportedError, match="compact the table"):
        spark_scan(cluster, big)
    # In all: ten files at the bound fit, eleven don't.
    files = [f"s3://b/t/{i}.parquet" for i in range(11)]
    each = pa.array(range(POSITIONS_IN_PLAN), pa.int64())

    def spread(k):
        return pa.table(
            {
                "file": [f for f in files[:k] for _ in range(POSITIONS_IN_PLAN)],
                "pos": pa.concat_arrays([each] * k),
            }
        )

    assert 10 * POSITIONS_IN_PLAN <= POSITIONS_IN_PLANS < 11 * POSITIONS_IN_PLAN
    assert positions_off_driver(cluster, replace(scan, deleted=spread(10))) is None
    assert positions_off_driver(cluster, replace(scan, deleted=spread(11))) is not None


def test_only_s3_files_are_read_in_place():
    """Another store keeps the route through the driver (ruling 445, C4)."""
    assert _file_uris(["s3://b/t/a.parquet"]) == {"s3://b/t/a.parquet": "s3://b/t/a.parquet"}
    assert _file_uris(["gs://b/t/a.parquet"]) is None
    assert _file_uris(["abfss://c@a.dfs.core.windows.net/t/a.parquet"]) is None
    assert _file_uris(["s3://b/t/a.parquet", "/tmp/t/b.parquet"]) is None
    assert _s3_options({"gcs.oauth2.token": "x", "s3.region": "eu-west-1"}) == {
        "AWS_REGION": "eu-west-1"
    }


def test_a_remote_signing_catalog_reads_through_its_fileio(tmp_path, lake, monkeypatch):
    """A FileIO that signs through the catalog, or picks a role, profile or
    addressing style, reaches S3 in a way the scan's options can't carry: the
    table keeps the Arrow route, which reads through that FileIO."""
    src = orders(catalog(tmp_path, lake))
    t = src.table()
    t.io.properties["s3.signer.uri"] = "https://catalog.example/v1/sign"
    monkeypatch.setattr(src, "table", lambda: t)
    assert src._native() is None
    assert _s3_unmapped({"s3.signer.uri": "u", "s3.role-arn": "r", "s3.region": "x"}) == [
        "s3.role-arn",
        "s3.signer.uri",
    ]


@pytest.mark.backend("duckdb")
def test_a_fileio_credential_is_written_nowhere(tmp_path, lake, httpfs, caplog):  # noqa: F811
    """Ruling 445, C1: the FileIO's credentials reach the engine's read and
    nothing else: no repr, report, route reason, log, written SQL, state part
    or checkpoint holds them."""
    from sverify_duckdb import _read_route

    polars_route = pytest.importorskip("sverify_polars")._read_route
    cat = catalog(tmp_path, lake, **{"s3.session-token": SENTINEL})
    src = orders(cat)
    scan = native(src)
    assert scan.storage is not None
    assert scan.storage.options()["AWS_SESSION_TOKEN"] == SENTINEL  # it does reach the read
    with caplog.at_level("DEBUG"):
        node = src.pipe(lambda o: o.select(o.id, o.k)).write(DeltaSink(str(tmp_path / "out")))
        report = node.refresh()
        pipe = Pipeline(sv.connect())
        pipe.source("orders", src)
        routes = [_read_route(pipe.con, "orders"), polars_route(pipe.con, "orders")]
    assert ids(node.to_arrow()) == WANT
    seen = "\n".join(
        [repr(scan), str(scan), repr(scan.storage), str(report), report.to_json(), str(routes)]
    )
    assert SENTINEL not in seen + caplog.text
    written = [p for p in tmp_path.rglob("*") if p.is_file() and p.name != "catalog.db"]
    assert written
    assert not [p for p in written if SENTINEL.encode() in p.read_bytes()]


@pytest.mark.backend("polars")
def test_a_local_iceberg_table_keeps_its_deleted_positions(tmp_path):
    """The positions map to the scan's local paths (Arrow compute, P1)."""
    from sverify_polars.scan import lazy_scan

    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("t", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    scan = native(orders(cat))
    assert scan.storage is None
    assert scan.deleted is not None and scan.deleted.column("file").to_pylist()[0] in scan.files
    assert ids(scan.to_arrow()) == ids(lazy_scan(scan).collect().to_arrow()) == WANT


def test_a_held_scan_takes_the_credentials_of_the_latest_load(tmp_path, lake, monkeypatch):
    """A refresh keeps the scan of an unchanged input, and loads its table: the
    scan opens its files with that load's credentials (#4323, K30)."""
    cat = catalog(tmp_path, lake)
    src = orders(cat)
    load, token = cat.load_table, ["old"]

    def vending(identifier):
        t = load(identifier)
        t.io.properties["s3.session-token"] = token[0]
        return t

    monkeypatch.setattr(cat, "load_table", vending)
    scan = native(src)
    assert scan.storage is not None
    assert scan.storage.options()["AWS_SESSION_TOKEN"] == "old"
    token[0] = "new"
    src.changes(src.latest())
    assert scan.storage.options()["AWS_SESSION_TOKEN"] == "new"


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("audit", [False, True])
def test_a_running_job_goes_on_where_old_files_of_a_source_are_gone(tmp_path, lake, engine, audit):
    """#5739, for an Iceberg table whose old snapshot was expired and its files deleted."""
    cat = catalog(tmp_path, lake)
    tables = {
        name: cat.create_table(f"db.{name}", schema=pa.schema([("k", pa.int64()), (v, pa.int64())]))
        for name, v in (("o", "v"), ("c", "w"))
    }
    tables["o"].append(pa.table({"k": [1, 2], "v": [1, 2]}))
    c = tables["c"]
    c.append(pa.table({"k": [1, 2], "w": [1, 2]}))
    old = c.current_snapshot()
    assert old is not None
    files = c.inspect.files().column("file_path").to_pylist()

    @sv.transform()
    def both(o, c):
        return o.join(c, "k").select("k", "v", "w")

    out = tmp_path / "both"
    sources = (IcebergSource(cat, f"db.{n}", name=n) for n in tables)
    node = both(*sources).write(DeltaSink(str(out)))
    node.refresh(engine=engine)
    c.overwrite(pa.table({"k": [1, 2], "w": [11, 12]}))
    c.maintenance.expire_snapshots().by_id(old.snapshot_id).commit()
    for f in files:
        c.io.delete(f)
    c.append(pa.table({"k": [2], "w": [7]}))
    node.refresh(engine=engine, audit=audit)
    stored = DeltaSink(str(out)).source().snapshot().table.to_pylist()
    assert sorted((r["k"], r["v"], r["w"]) for r in stored) == [(1, 1, 11), (2, 2, 7), (2, 2, 12)]
