"""Spark reads a scan descriptor itself (#173, native scans N5).

Property 5.1 of the design note: the engine's scan of a descriptor equals the
engine's ingestion of the descriptor's `to_arrow()`, as a multiset, over
generated table histories, and for position deletes, equality deletes and
renamed Iceberg columns. Files whose column types do not widen must raise."""

import warnings
from collections import Counter

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable
from hypothesis import HealthCheck, given, settings
from pyiceberg.catalog.sql import SqlCatalog

from _table_histories import build_delta, build_iceberg, histories
from spark_session import session
from sverify._scan import Scan
from sverify._unsupported import Unsupported
from sverify_spark import engine as E
from sverify_spark.scan import spark_scan
from test_io_iceberg_equality import delete_where_equal, rows
from test_io_native import FIXTURE_DV

pytestmark = pytest.mark.backend("spark")


def bag(t: pa.Table) -> Counter:
    return Counter(
        tuple("nan" if isinstance(v, float) and v != v else v for v in r.values())
        for r in t.to_pylist()
    )


def agree(scan: Scan) -> None:
    """Spark's read of `scan` and its ingestion of `scan.to_arrow()` give the same rows."""
    spark = session()
    E.put_tables({"t": scan, "u": scan.to_arrow()}, spark)
    got, want = spark.sql("SELECT * FROM t").toArrow(), spark.sql("SELECT * FROM u").toArrow()
    assert got.schema.equals(want.schema)
    assert bag(got) == bag(want)


@settings(
    max_examples=20, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(history=histories())
def test_a_delta_scan_over_histories(history, tmp_path_factory):
    path = tmp_path_factory.mktemp("d") / "t"
    src = build_delta(path, history)
    for v in [*range(DeltaTable(str(path)).version() + 1), None]:
        snap = src._native(v)
        if snap is not None:
            agree(snap.scan)


@pytest.mark.parametrize("mode", ["name", "id"])
@settings(
    max_examples=10, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(history=histories(renames=True, adds=False))
def test_a_mapped_delta_scan_over_histories(mode, history, tmp_path_factory):
    path = tmp_path_factory.mktemp("m") / "t"
    src = build_delta(path, history, mapping=mode)
    for v in [*range(DeltaTable(str(path)).version() + 1), None]:
        snap = src._native(v)
        if snap is not None:
            agree(snap.scan)


@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(history=histories(renames=True))
def test_an_iceberg_scan_over_histories(history, tmp_path_factory):
    warnings.filterwarnings("ignore", module="pyiceberg")
    root = tmp_path_factory.mktemp("i")
    cat = SqlCatalog("test", uri=f"sqlite:///{root}/catalog.db", warehouse=f"file://{root}")
    cat.create_namespace("db")
    snap = build_iceberg(cat, "db.t", history)._native()
    if snap is not None:
        agree(snap.scan)


def test_delta_deletion_vectors(tmp_path):
    from sverify.io import DeltaSource

    snap = DeltaSource(str(FIXTURE_DV))._native()
    assert snap is not None and snap.scan.deleted is not None
    agree(snap.scan)


def test_equality_deletes_and_a_rename(tmp_path):
    from sverify.io import IcebergSource

    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    t = cat.create_table("db.t", schema=rows([1]).schema)
    t.append(rows([1, 2, 3, 4], [None, "a", None, "b"]))
    with t.update_schema() as update:
        update.rename_column("k", "key")
    t = cat.load_table("db.t")
    delete_where_equal(t, ["id", "key"], rows([1, 2], [None, "b"]).rename_columns(["id", "key"]))
    snap = IcebergSource(cat, "db.t")._native()
    assert snap is not None and snap.scan.equality
    agree(snap.scan)
    got = spark_scan(session(), snap.scan).toArrow()
    assert sorted(got.column("id").to_pylist()) == [2, 3, 4]


def test_a_type_that_does_not_widen_raises(tmp_path):
    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": pa.array(["x"], pa.string())}), f)
    with pytest.raises(Unsupported, match="column 'id'"):
        spark_scan(session(), Scan((str(f),), pa.schema([("id", pa.int64())])))


def test_a_narrower_integer_widens(tmp_path):
    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": pa.array([1, 2], pa.int32())}), f)
    df = spark_scan(session(), Scan((str(f),), pa.schema([("id", pa.int64())])))
    assert sorted(df.toArrow().column("id").to_pylist()) == [1, 2]


def test_a_string_column_is_not_read_as_a_date(tmp_path):
    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"d": pa.array(["2024-01-01"], pa.string())}), f)
    for want in (pa.date32(), pa.timestamp("us"), pa.bool_()):
        with pytest.raises(Unsupported, match="column 'd'"):
            spark_scan(session(), Scan((str(f),), pa.schema([("d", want)])))


def test_doubles_are_read_raw(tmp_path):
    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"x": pa.array([-0.0, float("nan"), None, 1.5])}), f)
    got = spark_scan(session(), Scan((str(f),), pa.schema([("x", pa.float64())]))).toArrow()
    xs = sorted((v for v in got.column("x").to_pylist() if v == v and v is not None), key=str)
    assert [str(v) for v in xs] == ["-0.0", "1.5"]


def test_nans_beyond_the_file_statistics(tmp_path):
    """Parquet statistics leave NaN out (min = max = 0.5 here), and Spark skips
    row groups by them on a bare column (docs/upstream/bugs/DD-4.json): the scan's
    columns hide them, so a NaN stays above every double."""
    from pyspark.sql import functions as F

    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"x": pa.array([0.5, float("nan")])}), f)
    got = spark_scan(session(), Scan((str(f),), pa.schema([("x", pa.float64())])))
    assert got.filter(F.col("x") > 100.0).count() == 1


def test_a_where_is_duckdb_sql_and_stays_on_the_arrow_route(tmp_path):
    from sverify_spark import _table

    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": [1, 2, 3], "d": [None, 5, 7]}), f)
    scan = Scan((str(f),), pa.schema([("id", pa.int64()), ("d", pa.int64())]), where="d > 4")
    with pytest.raises(Unsupported, match="DuckDB SQL"):
        spark_scan(session(), scan)

    class Con:
        def get(self, name):
            return scan

        _arrow = {"t": scan.to_arrow()}

    got = _table(Con(), "t", _Classic("local[2]"))
    assert isinstance(got, pa.Table) and got.column("id").to_pylist() == [2, 3]


def test_equality_deletes_find_a_file_whose_path_the_session_encodes(tmp_path):
    """The session reports a path percent-encoded (`a%20b`), and as `file:///`; the
    descriptor holds the plain local path. Nothing matches paths as text."""
    from sverify._scan import EqualityDelete

    d = tmp_path / "dir with space%25"
    d.mkdir()
    data, dele = d / "data file.parquet", d / "del.parquet"
    schema = pa.schema([pa.field("id", pa.int64(), metadata={"PARQUET:field_id": "1"})])
    pq.write_table(pa.table({"id": [1, 2, 3]}, schema=schema), data)
    pq.write_table(pa.table({"id": [2]}, schema=schema), dele)
    scan = Scan(
        (str(data),),
        pa.schema([("id", pa.int64())]),
        equality=(EqualityDelete(str(dele), (1,), ("id",), (str(data),)),),
    )
    got = spark_scan(session(), scan).toArrow()
    assert sorted(got.column("id").to_pylist()) == [1, 3]


@pytest.mark.parametrize("order", [("a", "b"), ("b", "a")])
def test_files_of_different_integer_widths_read_together(tmp_path, order):
    pq.write_table(pa.table({"id": pa.array([1, 2], pa.int32())}), tmp_path / "a.parquet")
    pq.write_table(pa.table({"id": pa.array([3, 4], pa.int64())}), tmp_path / "b.parquet")
    files = tuple(str(tmp_path / f"{n}.parquet") for n in order)
    got = spark_scan(session(), Scan(files, pa.schema([("id", pa.int64())]))).toArrow()
    assert sorted(got.column("id").to_pylist()) == [1, 2, 3, 4]


def test_many_deleted_positions_become_an_anti_join(tmp_path, monkeypatch):
    import sverify_spark.scan as scan_module

    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": pa.array(range(100), pa.int64())}), f)
    deleted = pa.table({"file": [str(f)] * 60, "pos": pa.array(range(0, 120, 2), pa.int64())})
    scan = Scan((str(f),), pa.schema([("id", pa.int64())]), deleted)
    want = sorted(set(range(100)) - set(range(0, 100, 2)))
    for bound in (10_000, 5):  # a literal list, then a DataFrame
        monkeypatch.setattr(scan_module, "POSITIONS_IN_PLAN", bound)
        got = spark_scan(session(), scan).toArrow()
        assert sorted(got.column("id").to_pylist()) == want


class _Classic:
    """A classic session with the given master (the parts the route reads)."""

    def __init__(self, master):
        self.sparkContext = type("C", (), {"master": master})()


class _Connect:
    pass


_Connect.__module__ = "pyspark.sql.connect.session"


def test_a_path_the_driver_cannot_open_is_refused_by_session_kind(tmp_path):
    scan = Scan((str(tmp_path / "missing.parquet"),), pa.schema([("id", pa.int64())]))
    with pytest.raises(Unsupported, match="does not see the server's filesystem"):
        spark_scan(_Connect(), scan)
    with pytest.raises(Unsupported, match="driver cannot open it"):
        spark_scan(_Classic("local[2]"), scan)


def test_a_path_with_a_scheme_is_refused_before_any_open():
    scan = Scan(("s3://bucket/a.parquet",), pa.schema([("id", pa.int64())]))
    for spark in (_Connect(), _Classic("local[2]")):
        with pytest.raises(Unsupported, match="N12"):
            spark_scan(spark, scan)


def test_a_scan_the_route_does_not_cover_depends_on_the_session(tmp_path):
    from sverify_spark import _table

    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": [1, 2]}), f)
    scan = Scan((str(f),), pa.schema([("id", pa.int64())]), where="id > 1")

    class Con:
        def get(self, name):
            return scan

        _arrow = {"t": scan.to_arrow()}

    assert isinstance(_table(Con(), "t", _Classic("local[2]")), pa.Table)
    for spark in (_Connect(), _Classic("spark://cluster:7077")):
        with pytest.raises(Unsupported, match="N12"):
            _table(Con(), "t", spark)


def test_a_scan_of_remote_files_reads_through_arrow_on_a_local_session(tmp_path):
    from sverify_spark import _table

    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": [1, 2]}), f)
    remote = Scan(("s3://bucket/a.parquet",), pa.schema([("id", pa.int64())]))

    class Con:
        def get(self, name):
            return remote

        _arrow = {"t": pa.table({"id": [1, 2]})}

    remote.readable = lambda: True  # type: ignore[method-assign]
    assert isinstance(_table(Con(), "t", _Classic("local[2]")), pa.Table)
    with pytest.raises(Unsupported, match="N12"):
        _table(Con(), "t", _Connect())


def test_partition_values_with_awkward_characters_reach_their_rows(tmp_path):
    from deltalake import write_deltalake

    from sverify.io.delta import DeltaSource

    ks = ["a b", "50%", "x=y", "p/q", "é"]
    t = pa.table({"id": list(range(len(ks))), "k": ks})
    write_deltalake(tmp_path / "p", t, partition_by=["k"])
    snap = DeltaSource(str(tmp_path / "p"))._native()
    assert snap is not None
    scan = snap.scan
    got = spark_scan(session(), scan).toArrow()
    assert sorted(zip(got["id"].to_pylist(), got["k"].to_pylist(), strict=True)) == list(
        enumerate(ks)
    )


def test_a_file_without_partition_values_raises(tmp_path):
    from dataclasses import replace

    from deltalake import write_deltalake

    from sverify.io.delta import DeltaSource

    write_deltalake(tmp_path / "p", pa.table({"id": [1, 2], "k": ["a", "b"]}), partition_by=["k"])
    snap = DeltaSource(str(tmp_path / "p"))._native()
    assert snap is not None
    scan = snap.scan
    assert scan.partitions is not None
    short = replace(scan, partitions=scan.partitions.slice(1))
    with pytest.raises(ValueError, match="no partition values for"):
        spark_scan(session(), short)


def test_a_pipeline_on_spark_reads_a_delta_source_as_its_files(tmp_path):
    """#2907: on a session that shares the driver's filesystem, a Delta source is
    held as its version's files (`Scan`); the pipeline keeps no copy, and the
    report rests its deletes on the change log (ruling 325, V4)."""
    from deltalake import write_deltalake

    import sverify as sv
    from sverify.io import DeltaSource

    @sv.transform()
    def per_group(o):
        return o.group_by("g").aggregate(s=o.a.sum(), n=o.count())

    uri = str(tmp_path / "o")
    first = pa.table({"id": [1, 2, 3], "g": [1, 1, 2], "a": [5, 6, 7]})
    write_deltalake(uri, first, configuration={"delta.enableChangeDataFeed": "true"})
    node = per_group(DeltaSource(uri, name="o"))
    node.refresh(engine="spark")
    write_deltalake(uri, pa.table({"id": [4], "g": [2], "a": [8]}), mode="append")
    DeltaTable(uri).delete("id = 1")
    report = str(node.refresh(engine="spark"))
    assert "o read as its v2 files; deletes valid by the change log of o, v0→v2" in report
    assert node._stage is not None
    pipe = node._stage.pipe
    assert "o" not in pipe.inputs
    assert isinstance(pipe.con.get("o"), Scan)
    got = sorted(tuple(r.values()) for r in node.to_arrow().to_pylist())
    assert got == [(1, 6, 1), (2, 15, 2)]


def test_a_scan_of_remote_files_keeps_the_store_copy():
    """A `Scan` in an object store is not one Spark's route reads (`spark_scan`),
    so `SparkStore.reads` says no and the pipeline keeps its copy."""
    from sverify_spark.store import SparkStore

    remote = Scan(("s3://bucket/a.parquet",), pa.schema([("id", pa.int64())]))
    assert not SparkStore().reads(remote, "spark")


def test_a_session_that_cannot_read_the_files_gets_the_store_copy(tmp_path, monkeypatch):
    """#2907: where the views' engine does not read a source's files (a Spark
    session that does not share the driver's filesystem), the pipeline seals the
    rows into the store and says so, instead of handing the engine a `Scan` it
    refuses."""
    from deltalake import write_deltalake

    import sverify as sv
    from sverify.io import DeltaSource
    from sverify_spark.store import SparkStore

    monkeypatch.setattr(SparkStore, "reads", lambda self, scan, engine: False)

    @sv.transform()
    def per_group(o):
        return o.group_by("g").aggregate(s=o.a.sum())

    uri = str(tmp_path / "o")
    write_deltalake(uri, pa.table({"id": [1, 2], "g": [1, 2], "a": [5, 6]}),
                    configuration={"delta.enableChangeDataFeed": "true"})  # fmt: skip
    node = per_group(DeltaSource(uri, name="o"))
    node.refresh(engine="spark")
    write_deltalake(uri, pa.table({"id": [3], "g": [2], "a": [7]}), mode="append")
    report = str(node.refresh(engine="spark"))
    assert "input copy kept: the views' engine does not read the source's files" in report
    assert node._stage is not None
    assert "o" in node._stage.pipe.inputs
    assert sorted(tuple(r.values()) for r in node.to_arrow().to_pylist()) == [(1, 5), (2, 13)]


def test_a_spark_pipeline_on_a_local_session_keeps_no_copy(tmp_path):
    """#2907: `Pipeline(engine="spark")` on a session that shares the driver's
    filesystem holds a Delta source as its files, as the local engines do."""
    from deltalake import write_deltalake

    import sverify as sv
    from sverify.incremental import Pipeline
    from sverify.io import DeltaSource

    uri = str(tmp_path / "o")
    write_deltalake(uri, pa.table({"id": [1, 2], "a": [5, 6]}),
                    configuration={"delta.enableChangeDataFeed": "true"})  # fmt: skip
    pipe = Pipeline(sv.connect(), engine="spark")
    o = pipe.source("o", DeltaSource(uri, name="o"))
    big = pipe.view("big", o.filter(o.a > 5))
    write_deltalake(uri, pa.table({"id": [3], "a": [7]}), mode="append")
    pipe.refresh()
    assert not pipe.inputs
    assert isinstance(pipe.con.get("o"), Scan)
    assert sorted(r["id"] for r in big.table.to_pyarrow().to_pylist()) == [2, 3]


def test_the_view_s_own_session_decides(tmp_path):
    """#2907: `SparkStore.reads` asks the session the view runs on, so a session
    passed as the engine that does not share the driver's filesystem (Spark
    Connect, a cluster) is not handed files it refuses, while sverify's own
    local session is."""
    from sverify_spark.store import SparkStore

    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": [1]}), f)
    scan = Scan((str(f),), pa.schema([("id", pa.int64())]))
    store = SparkStore()
    assert store.reads(scan, "spark")
    assert store.reads(scan, session())
    cluster = type("SparkSession", (_Classic,), {"__module__": "pyspark.sql.session"})
    for remote in (_Connect(), cluster("spark://cluster:7077")):
        assert not store.reads(scan, remote)
