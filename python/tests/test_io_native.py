"""Delta and Iceberg tables read natively by DuckDB (#173).

On DuckDB, a pipeline holds a Delta or Iceberg source as the Parquet files
of its version (`sverify._scan.Scan`), which DuckDB reads itself. These
tests compare that path with the Arrow path the sources take otherwise:
the same rows at every version (deletion vectors, position deletes, added
columns, empty tables, pruned files), and the same views through a series
of refreshes, without the table passing through Python."""

import shutil
import warnings
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import pyarrow as pa
import pytest
from deltalake import DeltaTable, write_deltalake
from hypothesis import HealthCheck, given, settings
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.types import StringType

import sverify as sv
from _engines import PROFILED
from _table_histories import build_delta, build_iceberg, histories
from sverify._scan import Scan
from sverify.incremental import Pipeline, snapshot_diff
from sverify.io import (
    Changes,
    DeltaSink,
    DeltaSource,
    IcebergSink,
    IcebergSource,
    StaticSource,
)

FIXTURE_DV = Path(__file__).parent / "data" / "delta_deletion_vectors"
CDF = {"delta.enableChangeDataFeed": "true"}

SCHEMA = pa.schema(
    [
        pa.field("id", pa.int64(), nullable=False),
        pa.field("name", pa.string()),
        pa.field("x", pa.float64()),
        pa.field("ts", pa.timestamp("us")),
        pa.field("day", pa.date32()),
        pa.field("ok", pa.bool_()),
        pa.field("price", pa.decimal128(10, 2)),
        pa.field("tags", pa.list_(pa.int64())),
        pa.field("pt", pa.struct([pa.field("a", pa.int64()), pa.field("b", pa.string())])),
    ]
)
T0 = datetime(2024, 1, 1)


def wide(ids, x=0.5):
    return pa.Table.from_pylist(
        [
            {
                "id": i,
                "name": None if i % 3 == 0 else f"n{i}",
                "x": [x, float("nan"), -0.0, None][i % 4],
                "ts": T0,
                "day": date(2024, 1, 1 + i % 28),
                "ok": i % 2 == 0,
                "price": Decimal(f"{i}.25"),
                "tags": [i, i + 1] if i % 2 else None,
                "pt": {"a": i, "b": "s"},
            }
            for i in ids
        ],
        schema=SCHEMA,
    )


def flat(ids, x=0.5):
    """`wide` without the struct column, which plans cannot read yet (#94)."""
    return wide(ids, x).drop_columns(["pt"])


def same_rows(got: pa.Table, want: pa.Table) -> bool:
    """The same bag of rows, as the model compares them (one NaN, one zero)."""
    assert got.schema.names == want.schema.names
    return snapshot_diff(got.cast(want.schema), want).num_rows == 0


def native(src, version=None) -> Scan:
    snap = src._native(version)
    assert snap is not None, "the source fell back to Arrow"
    return snap.scan


def check_versions(src, versions):
    """The native scan and the source's Arrow snapshot agree at each version."""
    for v in versions:
        scan, snap = native(src, v), src.snapshot(v)
        assert src._native(v).version == snap.version
        assert same_rows(scan.to_arrow(), snap.table), f"version {v}"
        assert src._native(v).facts == snap.facts


class ArrowOnly:
    """A source without a native scan: the Arrow path."""

    def __init__(self, src):
        self._src = src
        self.name = src.name

    def schema(self):
        return self._src.schema()

    def latest(self):
        return self._src.latest()

    def snapshot(self, version=None):
        return self._src.snapshot(version)

    def changes(self, since, until=None):
        return self._src.changes(since, until)


def no_python_reads(monkeypatch):
    """Fail if a table is read into Arrow: by delta-rs, pyiceberg or a scan."""

    def fail(*args, **kwargs):
        raise AssertionError("the table was read into Python")

    monkeypatch.setattr("sverify.io.delta._read", fail)
    monkeypatch.setattr("sverify.io.iceberg._read", fail)
    monkeypatch.setattr(Scan, "to_arrow", fail)


def follow(make_source, steps, monkeypatch, view=lambda t: t.filter(t.x > 0.0), engine="duckdb"):
    """Run `view` over the source natively and on the Arrow path, through
    each of `steps` (functions changing the table, each followed by a
    refresh), and compare the views after each. The native pipeline never
    reads the table into Python."""
    pipes = []
    for src in (make_source(), ArrowOnly(make_source())):
        pipe = Pipeline(sv.connect(engine))
        v = pipe.view("v", view(pipe.source("t", src)))
        pipes.append((pipe, v))
    (native_pipe, native_view), (arrow_pipe, arrow_view) = pipes
    assert isinstance(native_pipe.con.get("t"), Scan)
    assert isinstance(arrow_pipe.con.get("t"), pa.Table)
    assert repr(native_view.rows()) == repr(arrow_view.rows())
    reports = []
    for step in steps:
        step()
        with monkeypatch.context() as m:
            no_python_reads(m)
            reports.append(native_pipe.refresh())
        arrow_pipe.refresh()
        assert isinstance(native_pipe.con.get("t"), Scan)
        assert native_pipe.versions == arrow_pipe.versions
        got = repr(native_view.rows())
        assert got == repr(arrow_view.rows()) == repr(native_view.recompute())
    return reports


# -- Delta ---------------------------------------------------------------------


def test_delta_scan_reads_the_snapshots_rows(tmp_path):
    path = tmp_path / "t"
    write_deltalake(path, wide(range(0, 8)))
    write_deltalake(path, wide(range(8, 12), x=-1.5), mode="append")
    DeltaTable(str(path)).delete("id = 3")
    src = DeltaSource(str(path))
    assert len(native(src).files) == 2
    check_versions(src, [0, 1, 2, None])


def test_delta_deletion_vectors(tmp_path):
    shutil.copytree(FIXTURE_DV, tmp_path / "dv")
    src = DeltaSource(str(tmp_path / "dv"), name="orders")
    scan = native(src)
    assert scan.deleted is not None and scan.deleted.column("pos").to_pylist() == [1, 3]
    check_versions(src, [1, 2])


def test_delta_added_column(tmp_path):
    path = tmp_path / "t"
    write_deltalake(path, pa.table({"id": [1, 2], "a": [10, 20]}))
    new = pa.table({"id": [3], "a": [30], "b": ["x"]})
    write_deltalake(path, new, mode="append", schema_mode="merge")
    src = DeltaSource(str(path))
    # The first file has no `b`: it reads as NULL.
    assert sorted(native(src).to_arrow().to_pylist(), key=lambda r: r["id"])[0]["b"] is None
    check_versions(src, [0, 1])


def test_delta_empty_tables(tmp_path):
    DeltaTable.create(str(tmp_path / "e"), SCHEMA)
    src = DeltaSource(str(tmp_path / "e"))
    assert native(src).files == ()
    check_versions(src, [0])
    write_deltalake(tmp_path / "d", wide([1, 2]))
    DeltaTable(str(tmp_path / "d")).delete("id > 0")
    check_versions(DeltaSource(str(tmp_path / "d")), [1])


def test_delta_where_prunes_the_same_files(tmp_path):
    path = tmp_path / "t"
    write_deltalake(path, pa.table({"id": [1, 2], "amount": [5, 50]}))
    write_deltalake(path, pa.table({"id": [3, 4], "amount": [60, 80]}), mode="append")
    src = DeltaSource(str(path), where="amount * 2 > 100")
    scan = native(src)
    assert len(scan.files) == 1 and len(src.skipped) == 1
    assert scan.where == "amount * 2 > 100"
    check_versions(src, [0, 1])


def test_delta_partitions_are_read_from_the_log(tmp_path):
    table = pa.table(
        {
            "id": [1, 2, 3, 4],
            "k": ["a", "b", None, "a b"],
            "n": pa.array([1, None, 3, 4], pa.int32()),
            "day": pa.array([1, 2, 3, None], pa.date32()),
            "ok": [True, False, None, True],
        }
    )
    write_deltalake(tmp_path / "p", table, partition_by=["k", "n", "day", "ok"])
    src = DeltaSource(str(tmp_path / "p"))
    scan = native(src)
    assert scan.partitions is not None and scan.partitions.num_rows == 4
    check_versions(src, [0])
    pipe = Pipeline(sv.connect())
    pipe.source("p", src)
    assert isinstance(pipe.con.get("p"), Scan)


@pytest.mark.parametrize("mode", ["name", "id"])
def test_a_column_mapped_table_reads_its_values_and_its_renames(tmp_path, mode):
    """delta-rs's Arrow reader reads a mapped column as NULL; the Arrow route
    uses its DataFusion reader, and the scan reads the files by physical name or
    field id, so a logical rename (a metadata commit) leaves them alone."""
    from _table_histories import rename_logically

    table = pa.table({"id": [1, 2, 3], "k": ["a", "b", "a"], "x": [0.5, -0.0, None]})
    write_deltalake(
        tmp_path / "m", table, partition_by=["k"], configuration={"delta.columnMapping.mode": mode}
    )
    rename_logically(tmp_path / "m", "x", "y")
    src = DeltaSource(str(tmp_path / "m"))
    want = pa.table({"id": [1, 2, 3], "k": ["a", "b", "a"], "y": [0.5, 0.0, None]})
    assert same_rows(src.snapshot().table.select(want.column_names), want)
    assert same_rows(native(src).to_arrow(), want)
    stats = src.snapshot().facts
    assert any("y" in str(f) for f in stats)  # the file statistics reach the renamed column


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("mode", ["none", "name"])
@pytest.mark.parametrize("col", ["file", "FILE", "FILENAME"])
def test_a_partition_column_may_be_named_as_the_scans_path(tmp_path, col, mode, engine):
    """With mapped columns, no folder names the partition; `FILE` was read as the path (#5801)."""
    table = pa.table({"id": [1, 2], col: ["a", None]})
    mapped = {"delta.columnMapping.mode": mode} if mode != "none" else None
    write_deltalake(tmp_path / "p", table, partition_by=[col], configuration=mapped)
    node = DeltaSource(str(tmp_path / "p"), name="t").pipe(lambda t: t.select("id", col))
    node.refresh(engine=engine)
    assert same_rows(node.to_arrow(), table)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("sink", ["delta", "iceberg"])
@pytest.mark.parametrize("col", ["__SVERIFY_POS", "__sverify_file", "file_row_number", "filename"])
def test_a_delete_finds_its_row_beside_a_column_named_like_a_position(
    tmp_path, catalog, col, sink, engine
):
    """The first row holds the second's position (#5801)."""
    src = StaticSource(pa.table({"id": [1, 2, 3], col: [1, 0, 3]}), name="t")
    path = str(tmp_path / "s")
    to = DeltaSink(path) if sink == "delta" else IcebergSink(catalog, "db.s")
    node = src.pipe(lambda t: t.select("id", col)).write(to)
    node.refresh(engine=engine)
    src.apply(Changes(deletes=pa.table({"id": [1], col: [1]})))
    node.refresh(engine=engine)
    read = DeltaSource(path) if sink == "delta" else IcebergSource(catalog, "db.s")
    assert same_rows(read.snapshot().table, pa.table({"id": [2, 3], col: [0, 3]}))


def test_delta_partitions_of_other_types_fall_back_to_arrow(tmp_path):
    table = pa.table({"id": [1, 2], "t": pa.array([1.5, None], pa.float64())})
    write_deltalake(tmp_path / "p", table, partition_by=["t"])
    assert DeltaSource(str(tmp_path / "p"))._native() is None


def test_polars_gets_a_scan_too(tmp_path):
    write_deltalake(tmp_path / "t", pa.table({"id": [1]}))
    pipe = Pipeline(sv.connect("polars"))
    pipe.source("t", DeltaSource(str(tmp_path / "t")))
    assert isinstance(pipe.con.get("t"), Scan)


@pytest.mark.backend("polars")
def test_polars_refreshes_match_the_arrow_path(tmp_path, monkeypatch):
    path = tmp_path / "t"
    write_deltalake(path, flat(range(0, 20)), configuration=CDF)

    def append():
        write_deltalake(path, flat(range(20, 30), x=2.5), mode="append")

    def delete():
        DeltaTable(str(path)).delete("id % 5 = 1")

    follow(lambda: DeltaSource(str(path)), [append, delete], monkeypatch, engine="polars")


def test_delta_refreshes_match_the_arrow_path(tmp_path, monkeypatch):
    path = tmp_path / "t"
    write_deltalake(path, flat(range(0, 20)), configuration=CDF)

    def append():
        write_deltalake(path, flat(range(20, 30), x=2.5), mode="append")

    def delete():
        DeltaTable(str(path)).delete("id % 5 = 1")

    def update():
        DeltaTable(str(path)).update({"x": "x + 1.0"}, predicate="id < 10")

    reports = follow(lambda: DeltaSource(str(path)), [append, delete, update], monkeypatch)
    assert [r.sources[0].mode for r in reports] == ["snapshot_diff"] * 3


def test_delta_where_refreshes_match_the_arrow_path(tmp_path, monkeypatch):
    path = tmp_path / "t"
    write_deltalake(path, flat(range(0, 10)), configuration=CDF)

    def append():
        write_deltalake(path, flat(range(10, 20), x=3.0), mode="append")

    follow(
        lambda: DeltaSource(str(path), where="id >= 5"),
        [append],
        monkeypatch,
        view=lambda t: t.select(t.id, t.name),
    )


def test_delta_without_a_feed_stays_native(tmp_path):
    """No Change Data Feed: the change is read from the files added, and the
    table is held as files of the new version again."""
    path = tmp_path / "t"
    write_deltalake(path, pa.table({"id": [1, 2], "x": [1.0, 2.0]}))
    pipe = Pipeline(sv.connect())
    t = pipe.source("t", DeltaSource(str(path)))
    v = pipe.view("v", t.filter(t.x > 1.0))
    write_deltalake(path, pa.table({"id": [3], "x": [3.0]}), mode="append")
    assert pipe.refresh().sources[0].mode == "snapshot_diff"
    scan = pipe.con.get("t")
    assert isinstance(scan, Scan) and scan.origin == "t@v1"
    assert v.rows() == [(2, 2.0), (3, 3.0)]


def test_vacuumed_files_recompute_the_views(tmp_path):
    """The files of the version the pipeline holds were vacuumed: the views
    are recomputed on the new snapshot, which is held as files again."""
    path = tmp_path / "t"
    write_deltalake(path, pa.table({"id": [1, 2]}), configuration=CDF)
    pipe = Pipeline(sv.connect())
    t = pipe.source("t", DeltaSource(str(path)))
    v = pipe.view("v", t.filter(t.id > 1))
    write_deltalake(path, pa.table({"id": [3, 4]}), mode="overwrite")
    DeltaTable(str(path)).vacuum(retention_hours=0, enforce_retention_duration=False, dry_run=False)
    [s] = pipe.refresh(audit=True).sources
    assert s.mode == "recomputed" and "the files of v0 are gone" in s.detail
    assert isinstance(pipe.con.get("t"), Scan)
    assert v.rows() == [(3,), (4,)]


def test_vacuumed_files_and_an_empty_snapshot_empty_the_views(tmp_path):
    """#4294: the new snapshot is empty, so its "all rows are inserts" change
    is empty too; the views reading it are still recomputed, and a view
    reading those views follows."""
    path = tmp_path / "t"
    write_deltalake(path, pa.table({"id": [1]}), configuration=CDF)
    pipe = Pipeline(sv.connect())
    t = pipe.source("t", DeltaSource(str(path)))
    v = pipe.view("v", t)
    w = pipe.view("w", v.table.filter(v.table.id > 0))
    DeltaTable(str(path)).delete("id = 1")
    DeltaTable(str(path)).vacuum(retention_hours=0, enforce_retention_duration=False, dry_run=False)
    [s] = pipe.refresh().sources
    assert "the files of v0 are gone" in s.detail
    assert v.rows() == [] and w.rows() == []
    pipe.refresh()
    assert v.rows() == [] and w.rows() == []


def test_delta_deletes_are_checked_against_the_files(tmp_path, monkeypatch):
    path = tmp_path / "t"
    write_deltalake(path, pa.table({"id": [1, 2]}), configuration=CDF)
    src = DeltaSource(str(path))
    pipe = Pipeline(sv.connect())
    pipe.view("v", pipe.source("t", src))
    DeltaTable(str(path)).delete("id = 1")
    real = DeltaSource.changes

    def wrong(self, since, *args):
        out = real(self, since, *args)
        out.changes = Changes(deletes=[(7,)])
        return out

    monkeypatch.setattr(DeltaSource, "changes", wrong)
    with pytest.raises(ValueError, match=r"cannot delete \(7,\) from t"):
        pipe.refresh()
    assert pipe.versions == {"t": 0}


# -- Iceberg -------------------------------------------------------------------


@pytest.fixture
def catalog(tmp_path):
    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    return cat


def iceberg(catalog, table: pa.Table, name="db.t") -> IcebergSource:
    t = catalog.create_table(name, schema=table.schema)
    t.append(table)
    return IcebergSource(catalog, name)


def test_iceberg_scan_reads_the_snapshots_rows(catalog):
    src = iceberg(catalog, wide(range(0, 8)))
    src.table().append(wide(range(8, 12), x=-1.5))
    src.table().delete("id = 3")
    assert native(src, 0).files == ()
    check_versions(src, [0, 1, 2, 3, None])


def test_iceberg_position_deletes(catalog):
    """A table an `IcebergSink` wrote: its changes are position delete files."""
    src = iceberg(catalog, pa.table({"id": list(range(10)), "amount": list(range(10))}), "db.o")
    node = src.pipe(lambda o: o.select(o.id, o.amount)).write(IcebergSink(catalog, "db.out"))
    node.refresh()
    src.table().delete("id IN (2, 5)")
    assert node.refresh().writes[0].mode == "row_level"
    out = IcebergSource(catalog, "db.out")
    scan = native(out)
    assert scan.deleted is not None and scan.deleted.num_rows == 2
    check_versions(out, [1, 2])


def test_iceberg_added_and_renamed_columns(catalog):
    src = iceberg(catalog, pa.table({"id": [1, 2], "a": [10, 20]}))
    with src.table().update_schema() as update:
        update.add_column("b", StringType())
    src.table().append(pa.table({"id": [3], "a": [30], "b": ["x"]}))
    # (pyiceberg's own read of version 1 fails: it casts to the new schema.)
    check_versions(src, [2])
    with src.table().update_schema() as update:
        update.rename_column("a", "c")
    # The old file has the column as `a`: read by field id, as pyiceberg does
    # (once a snapshot is written under the new schema, which it needs).
    src.table().append(pa.table({"id": [4], "c": [40], "b": ["y"]}))
    check_versions(src, [3])
    assert native(src).schema.names == ["id", "c", "b"]


def test_iceberg_partitions_fall_back_to_arrow(catalog):
    table = pa.table({"id": [1, 2], "k": ["a", "b"]})
    t = catalog.create_table("db.p", schema=table.schema)
    with t.update_spec() as update:
        update.add_identity("k")
    t.append(table)
    assert IcebergSource(catalog, "db.p")._native() is None


def test_iceberg_refreshes_match_the_arrow_path(catalog, monkeypatch):
    src = iceberg(catalog, flat(range(0, 20)))

    def append():
        src.table().append(flat(range(20, 30), x=2.5))

    def delete():
        src.table().delete("id >= 25")

    reports = follow(lambda: IcebergSource(catalog, "db.t"), [append, delete], monkeypatch)
    assert [r.sources[0].mode for r in reports] == ["change_feed", "snapshot_diff"]


def test_nans_beyond_the_file_statistics(tmp_path, monkeypatch):
    """Parquet statistics leave NaN out, and DuckDB 2.0 trusts them on a raw
    `read_parquet` column (docs/upstream/bugs/DD-4.json): the scan's columns hide
    them, so a NaN stays above every double."""
    path = tmp_path / "t"
    write_deltalake(path, pa.table({"id": [1, 2], "x": [0.5, float("nan")]}), configuration=CDF)
    reports = follow(
        lambda: DeltaSource(str(path)),
        [lambda: write_deltalake(path, pa.table({"id": [3], "x": [7.0]}), mode="append")],
        monkeypatch,
        view=lambda t: t.filter(t.x > 100.0),
    )
    assert reports[0].sources[0].mode == "snapshot_diff"
    pipe = Pipeline(sv.connect())
    t = pipe.source("t", DeltaSource(str(path)))
    assert pipe.view("v", t.filter(t.x > 100.0)).rows()[0][0] == 2
    # Ibis on the connection reads the same view of the files.
    assert t.filter(t.x > 100.0).count().execute() == 1


# Object stores (#173 N2): DuckDB reads s3:// files through `httpfs` and a temporary
# secret made from the `Storage`.


@pytest.fixture
def httpfs():
    """DuckDB's `httpfs` extension, installed for the test where it is missing
    (sverify itself installs nothing); the test skips where that fails."""
    from sverify_duckdb.scan import _loadable

    if not _loadable("httpfs"):
        try:
            duckdb.connect().execute("INSTALL httpfs")
        except duckdb.Error:
            pytest.skip("DuckDB's httpfs extension is not installed")
        _loadable.cache_clear()


def s3_orders(root, store, name="orders", mapped=True):
    """A partitioned Delta table on the moto bucket `root`: column-mapped, or with the
    keys in its paths, percent-encoded in the log (#6300)."""
    keys = ["a b", "ü+=%20#?&/", "a b", None]
    table = pa.table({"id": [1, 2, 3, 4], "k": keys, "x": [0.5, -0.0, None, 2.5]})
    write_deltalake(
        f"{root}/{name}",
        table,
        partition_by=["k"],
        storage_options=store.options(),
        configuration={"delta.columnMapping.mode": "name"} if mapped else None,
    )
    return DeltaSource(f"{root}/{name}", storage_options=store)


def test_an_s3_delta_table_is_scanned_by_duckdb(lake, httpfs):
    root, store = lake
    src = s3_orders(root, store)
    scan = native(src)
    assert all(f.startswith("s3://") for f in scan.files)
    assert same_rows(scan.to_arrow(), src.snapshot().table)
    pipe = Pipeline(sv.connect())
    pipe.source("orders", src)
    assert isinstance(pipe.con.get("orders"), Scan)
    t = pipe.con.table("orders")
    assert t.filter(t.x > 0.0).count().execute() == 2


class Spy:
    """A DuckDB connection that keeps the SQL it is given."""

    def __init__(self):
        self.db = duckdb.connect()
        self.seen: list[str] = []

    def execute(self, sql, params=None):
        self.seen.append(sql)
        return self.db.execute(sql) if params is None else self.db.execute(sql, params)

    def __getattr__(self, name):
        return getattr(self.db, name)


def test_an_s3_scan_keeps_credentials_out_of_sql_repr_and_logs(lake, httpfs, caplog):
    from sverify.io import Storage
    from sverify_duckdb.scan import attach_scan

    root, store = lake
    src = s3_orders(root, store)
    sentinel = "sentinel-token-7d3f"
    scan = native(src)
    scan.storage = Storage({**store.options(), "AWS_SESSION_TOKEN": sentinel})
    spy = Spy()
    with caplog.at_level("DEBUG"):
        attach_scan(scan, spy, "t")()  # type: ignore[arg-type]
    seen = "\n".join(spy.seen) + repr(scan) + str(scan) + repr(scan.storage) + caplog.text
    assert sentinel not in seen
    # A read that fails does not echo it either.
    scan.storage = Storage(
        {**store.options(), "AWS_ENDPOINT_URL": "http://127.0.0.1:1", "AWS_SESSION_TOKEN": sentinel}
    )
    with pytest.raises(duckdb.Error) as e:
        scan.to_arrow()
    assert sentinel not in str(e.value)


def test_the_default_credential_chain_needs_duckdbs_aws_extension(lake, httpfs):
    """Without explicit keys the scan needs `aws`; where DuckDB lacks it, DuckDB's
    runtime does not read the scan (`Store.reads`), and a pipeline keeps the
    Arrow route (sverify installs nothing)."""
    from dataclasses import replace

    from sverify._store import store_for
    from sverify.io import Storage
    from sverify_duckdb.scan import readable_here

    root, store = lake
    src = s3_orders(root, store)
    chain = {
        k: v
        for k, v in store.options().items()
        if not k.startswith("AWS_ACCESS") and k != "AWS_SECRET_ACCESS_KEY"
    }
    assert readable_here(store.options())
    if readable_here(chain):
        pytest.skip("DuckDB's aws extension is installed")
    snap = DeltaSource(src.uri, storage_options=store)._native()
    assert snap is not None
    duckdb = store_for("duckdb")
    assert duckdb.reads(snap.scan, "duckdb")
    assert not duckdb.reads(replace(snap.scan, storage=Storage(chain)), "duckdb")


# Property 5.1 of the native-scan design (#173): a scan of the descriptor is the
# Arrow route's rows, over generated table histories (`_table_histories`). A
# source falls back to Arrow where a native read does not cover the history yet
# (partitions); the property then pins that.


def agree(src, versions):
    """The native scan and the Arrow route give the same rows at each version
    (Iceberg's partitioned tables still fall back to Arrow)."""
    for v in versions:
        snap = src._native(v)
        if snap is None:
            continue
        assert same_rows(snap.scan.to_arrow(), src.snapshot(v).table), f"version {v}"


@settings(
    max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(history=histories())
def test_a_delta_scan_equals_the_arrow_route_over_histories(history, tmp_path_factory):
    path = tmp_path_factory.mktemp("h") / "t"
    src = build_delta(path, history)
    n = DeltaTable(str(path)).version()
    agree(src, [*range(n + 1), None])


@pytest.mark.parametrize("mode", ["name", "id"])
@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(history=histories(renames=True, adds=False))
def test_a_mapped_delta_scan_equals_the_arrow_route_over_histories(mode, history, tmp_path_factory):
    path = tmp_path_factory.mktemp("m") / "t"
    src = build_delta(path, history, mapping=mode)
    n = DeltaTable(str(path)).version()
    agree(src, [*range(n + 1), None])
    assert src._native() is not None  # column mapping is read natively


@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(history=histories(renames=True))
def test_an_iceberg_scan_equals_the_arrow_route_over_histories(history, tmp_path_factory):
    warnings.filterwarnings("ignore", module="pyiceberg")
    root = tmp_path_factory.mktemp("i")
    cat = SqlCatalog("test", uri=f"sqlite:///{root}/catalog.db", warehouse=f"file://{root}")
    cat.create_namespace("db")
    src = build_iceberg(cat, "db.t", history)
    agree(src, [None])
    if history.partitioned:
        assert src._native() is None


def test_widening_is_the_one_conversion_table():
    """The schema rule of the design note (section 5.2, #1540): what every engine
    reads as the declared type without changing a value."""
    from sverify._scan import Mismatch, schema_mismatches, widens

    ok = [
        (pa.int32(), pa.int64()),
        (pa.int8(), pa.int16()),
        (pa.float32(), pa.float64()),
        (pa.decimal128(10, 2), pa.decimal128(12, 2)),
        (pa.list_(pa.int32()), pa.list_(pa.int64())),
        (pa.string(), pa.string()),
        # One family, whatever Arrow's offset width (ruling 420 amendment A).
        (pa.string(), pa.large_string()),
        (pa.large_string(), pa.string()),
        (pa.binary(), pa.large_binary()),
        (pa.large_binary(), pa.binary()),
        (pa.list_(pa.int64()), pa.large_list(pa.int64())),
        (pa.large_list(pa.int64()), pa.list_(pa.int64())),
        (pa.large_list(pa.int32()), pa.list_(pa.int64())),
    ]
    refused = [
        (pa.int64(), pa.int32()),
        (pa.float64(), pa.int64()),
        (pa.int64(), pa.float64()),
        (pa.uint32(), pa.int64()),
        (pa.uint8(), pa.uint16()),
        (pa.decimal128(10, 2), pa.decimal128(12, 3)),
        (pa.decimal128(12, 2), pa.decimal128(10, 2)),
        (pa.string(), pa.int64()),
        (pa.binary(), pa.string()),
        (pa.large_list(pa.int64()), pa.list_(pa.int32())),
    ]
    assert all(widens(a, e) for a, e in ok)
    assert not any(widens(a, e) for a, e in refused)
    expected = pa.schema(
        [
            pa.field("a", pa.int64(), nullable=False),
            pa.field("b", pa.float64()),
            pa.field("c", pa.string()),
        ]
    )
    actual = pa.schema(
        [pa.field("a", pa.int32()), pa.field("b", pa.string()), pa.field("z", pa.int64())]
    )
    assert schema_mismatches(expected, actual) == [
        Mismatch("a", "nullability", "non-null", "nullable"),
        Mismatch("b", "type", "double", "string"),
        Mismatch("c", "missing", "string", ""),
    ]
    assert schema_mismatches(expected, expected) == []


def test_a_scan_groups_its_files_into_runs():
    """#3616: the scan helpers every engine shares. Files read together are
    consecutive, partitioned alike and with equal keys; a file that lost rows
    or is under an equality delete is read alone."""
    from sverify._scan import EqualityDelete

    files = tuple(f"/t/{i}.parquet" for i in range(6))
    schema = pa.schema([("a", pa.int64()), ("k", pa.string())])
    parts = pa.table({"file": list(files), "k": ["x", "x", "x", "y", "y", "y"]})
    deleted = pa.table({"file": [files[1], files[1]], "pos": pa.array([3, 0], pa.int64())})
    under = EqualityDelete(file="/t/d.parquet", ids=(1,), columns=("a",), applies_to=(files[5],))
    scan = Scan(files, schema, deleted=deleted, partitions=parts, equality=(under,))
    assert scan.partition_columns() == ["k"]
    assert scan.partition_values()[files[3]] == ("y",)
    assert scan.deleted_by_file() == {files[1]: [3, 0]}
    assert scan.runs() == [[files[0]], [files[1]], [files[2]], [files[3], files[4]], [files[5]]]
    assert scan.runs(lambda f: f == files[4]) == [[f] for f in files]
    plain = Scan(files[:3], schema)
    assert (plain.partition_columns(), plain.partition_values(), plain.deleted_by_file()) == (
        [],
        {},
        {},
    )
    assert plain.runs() == [list(files[:3])]


def test_the_types_of_a_schema_are_remembered_with_its_labels():
    """Two fields that differ only in their metadata have two DuckDB types."""
    from sverify_duckdb.scan import duckdb_types

    label = {"ARROW:extension:name": "arrow.uuid", "ARROW:extension:metadata": ""}
    plain = pa.schema([pa.field("x", pa.string())])
    uuid = pa.schema([pa.field("x", pa.string(), metadata=label)])
    for _again in range(2):
        assert duckdb_types(plain) == ("VARCHAR",)
        assert duckdb_types(uuid) == ("UUID",)
