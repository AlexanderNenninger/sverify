"""Polars reads a scan descriptor itself (#173, native scans N4).

Property 5.1 of the design note: the engine's scan of a descriptor equals the
engine's ingestion of the descriptor's `to_arrow()`, as a multiset, over
generated table histories, and for position deletes, equality deletes and
renamed Iceberg columns. Files whose column types do not widen must raise."""

import itertools
import warnings
from collections import Counter
from typing import Any

import ibis
import polars as pl
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from deltalake import DeltaTable, write_deltalake
from hypothesis import HealthCheck, given, settings
from pyiceberg.catalog.sql import SqlCatalog
from pyiceberg.types import LongType

from _table_histories import build_delta, build_iceberg, histories
from sverify._scan import Scan
from sverify._unsupported import Unsupported
from sverify.ibis_substrait import to_substrait_json
from sverify_polars import engine as E
from sverify_polars.scan import lazy_scan
from test_io_iceberg_equality import delete_where_equal, rows
from test_io_native import FIXTURE_DV

pytestmark = pytest.mark.backend("polars")


def plan_of(schema: pa.Schema) -> str:
    t = ibis.table(ibis.Schema.from_pyarrow(schema), name="t")
    return to_substrait_json(t.select(*t.columns))


def key(v):
    if isinstance(v, float) and v != v:
        return "nan"
    return tuple(map(key, v)) if isinstance(v, list) else v


def bag(t: pa.Table) -> Counter:
    return Counter(tuple(map(key, r.values())) for r in t.to_pylist())


def ordered(t: pa.Table) -> list:
    return [
        tuple("nan" if isinstance(v, float) and v != v else v for v in r.values())
        for r in t.to_pylist()
    ]


def agree(scan: Scan) -> None:
    """Polars's scan of `scan` and its ingestion of `scan.to_arrow()` give the same rows."""
    plan = plan_of(scan.schema)
    got = E.run(plan, {"t": lazy_scan(scan)})
    want = E.run(plan, {"t": scan.to_arrow()})
    assert got.schema.equals(want.schema)
    assert bag(got) == bag(want)
    # The descriptor's file order, rows in the files' order, as DuckDB reads them
    # (its join with the partition values may reorder, so those scans compare as bags).
    if scan.partitions is None:
        assert ordered(lazy_scan(scan).collect().to_arrow()) == ordered(scan.to_arrow())


@settings(
    max_examples=20, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(history=histories())
def test_a_delta_scan_over_histories(history, tmp_path_factory):
    path = tmp_path_factory.mktemp("d") / "t"
    src = build_delta(path, history)
    for v in [*range(DeltaTable(str(path)).version() + 1), None]:
        snap = src._native(v)
        if snap is None:
            continue
        agree(snap.scan)


@pytest.mark.parametrize("mode", ["name", "id"])
@settings(
    max_examples=15, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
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


def test_delta_deletion_vectors():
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
    got = lazy_scan(snap.scan).collect()
    assert sorted(got["id"].to_list()) == [2, 3, 4]


@pytest.mark.parametrize("named", ["by id", "by physical name", "by name"])
@pytest.mark.parametrize("deleted", [False, True])
def test_only_some_files_have_a_dropped_column(tmp_path, named, deleted):
    """In every order of the files (#6606): Polars takes the first one's columns, and
    stopped at a later file with another."""
    ids = {"id": 1, "x": 2, "z": 3, "w": 4}
    extra = {"none": {}, "int": {"z": [7, 7]}, "text": {"z": ["a", "b"], "w": [[1], None]}}
    files, rows_of = {}, {}
    for i, (label, more) in enumerate(extra.items()):
        held = pa.table({"id": [2 * i, 2 * i + 1], "x": [f"x{i}", None], **more})
        marked = [f.with_metadata({"PARQUET:field_id": str(ids[f.name])}) for f in held.schema]
        held = held.cast(pa.schema(marked))
        if named == "by physical name":
            held = held.rename_columns([f"col-{c}" for c in held.column_names])
        files[label] = str(tmp_path / f"{label}.parquet")
        pq.write_table(held, files[label])
        rows_of[files[label]] = [(2 * i, f"x{i}"), (2 * i + 1, None)]
    schema = pa.schema([("id", pa.int64()), ("x", pa.string())])
    how: dict[str, Any] = {
        "by id": {"field_ids": (1, 2)},
        "by physical name": {"physical": ("col-id", "col-x")},
    }
    gone = pa.table({"file": [files["int"]], "pos": pa.array([0], pa.int64())})
    for order in itertools.permutations(files.values()):
        scan = Scan(order, schema, deleted=gone if deleted else None, **how.get(named, {}))
        got = lazy_scan(scan).collect()
        assert got.columns == ["id", "x"]
        # The files in the scan's order, which DuckDB's join with the deleted rows may change.
        held = [r for f in order for r in rows_of[f] if not (deleted and r[0] == 2)]
        assert got.rows() == held
        assert bag(scan.to_arrow()) == Counter(held)


def test_a_refresh_over_an_iceberg_table_with_a_dropped_column(tmp_path):
    """The order of the files is the table's, so each of several tables has its own."""
    import sverify as sv
    from sverify.io import IcebergSource

    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    for n in range(8):
        t = cat.create_table(f"db.t{n}", schema=rows([1]).schema)
        t.append(rows([1, 2]))
        with t.update_schema() as update:
            update.add_column("z", LongType())
        t.append(rows([3]).append_column("z", pa.array([5], pa.int64())))
        with t.update_schema() as update:
            update.delete_column("z")
        node = sv.transform()(lambda t: t.select("id"))(IcebergSource(cat, f"db.t{n}", name="t"))
        node.refresh(engine="polars")
        t.append(rows([4]))
        node.refresh(engine="polars")
        assert sorted(node.to_arrow().column("id").to_pylist()) == [1, 2, 3, 4]


def test_a_scan_reads_each_footer_once(tmp_path, monkeypatch):
    """Over S3 each read is a request."""
    from sverify_polars import scan as polars_scan

    files = [str(tmp_path / f"{i}.parquet") for i in range(3)]
    for f in files:
        pq.write_table(pa.table({"a": [1], "b": ["x"], "c": [0.5]}), f)
    seen = []
    read = pq.read_schema
    monkeypatch.setattr(polars_scan.pq, "read_schema", lambda f, **kw: seen.append(f) or read(f))
    schema = pa.schema([("a", pa.int64()), ("b", pa.string()), ("c", pa.float64())])
    assert lazy_scan(Scan(tuple(files), schema)).collect().height == 3
    assert seen == files


def test_a_type_that_does_not_widen_raises(tmp_path):
    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": pa.array(["x"], pa.string())}), f)
    scan = Scan((str(f),), pa.schema([("id", pa.int64())]))
    with pytest.raises(Unsupported, match="column 'id'"):
        lazy_scan(scan)


def test_an_iceberg_table_with_binary_and_list_columns_is_read_natively(tmp_path):
    """pyiceberg's schema has `large_binary` and `large_list` where the files say
    `binary` and `list`; a Parquet file stores no offset width, so `Scan.widens`
    takes them as one type (ruling 420 amendment A) and Polars reads the files."""
    from sverify.io import IcebergSource

    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    table = pa.table(
        {
            "id": pa.array([1, 2, 3], pa.int64()),
            "b": pa.array([b"", b"\x00\xff", None], pa.binary()),
            "tags": pa.array([[1, None], [], None], pa.list_(pa.int64())),
        }
    )
    cat.create_table("db.t", schema=table.schema).append(table)
    snap = IcebergSource(cat, "db.t")._native()
    assert snap is not None
    assert pa.types.is_large_binary(snap.scan.schema.field("b").type)
    agree(snap.scan)


def test_a_narrower_integer_widens(tmp_path):
    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": pa.array([1, 2], pa.int32())}), f)
    assert lazy_scan(Scan((str(f),), pa.schema([("id", pa.int64())]))).collect()[
        "id"
    ].to_list() == [
        1,
        2,
    ]
    assert isinstance(pl.scan_parquet(f), pl.LazyFrame)


def test_a_string_column_is_not_read_as_a_date(tmp_path):
    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"d": pa.array(["2024-01-01"], pa.string())}), f)
    for want in (pa.date32(), pa.timestamp("us"), pa.bool_()):
        with pytest.raises(Unsupported, match="column 'd'"):
            lazy_scan(Scan((str(f),), pa.schema([("d", want)])))
    # large strings are the one extra pair
    assert lazy_scan(Scan((str(f),), pa.schema([("d", pa.large_string())]))).collect().rows() == [
        ("2024-01-01",)
    ]


def test_a_where_is_duckdb_sql_and_stays_on_the_arrow_route(tmp_path):
    from sverify_polars import _table

    f = tmp_path / "a.parquet"
    pq.write_table(pa.table({"id": [1, 2, 3], "d": [None, 5, 7]}), f)
    scan = Scan((str(f),), pa.schema([("id", pa.int64()), ("d", pa.int64())]), where="d > 4")
    with pytest.raises(Unsupported, match="DuckDB SQL"):
        lazy_scan(scan)

    class Con:
        def get(self, name):
            return scan

        _arrow = {"t": scan.to_arrow()}

    got = _table(Con(), "t")
    assert isinstance(got, pa.Table) and got.column("id").to_pylist() == [2, 3]


def test_a_partitioned_delta_table_reads_natively_on_polars(tmp_path):
    import sverify as sv
    from sverify.incremental import Pipeline
    from sverify.io.delta import DeltaSource
    from sverify_polars import _table

    t = pa.table({"id": [1, 2, 3], "k": ["a", "b", "a"]})
    write_deltalake(tmp_path / "p", t, partition_by=["k"])
    pipe = Pipeline(sv.connect())
    pipe.source("p", DeltaSource(str(tmp_path / "p")))
    scan = pipe.con.get("p")
    assert isinstance(scan, Scan) and scan.partitions is not None
    assert isinstance(_table(pipe.con, "p"), pl.LazyFrame)
    assert bag(lazy_scan(scan).collect().to_arrow()) == bag(scan.to_arrow())


def test_partition_values_with_awkward_characters_reach_their_rows(tmp_path):
    """Delta percent-encodes `k=a%20b/` directories; the values are keyed by the
    descriptor's own file string, so no spelling of a path decides a row's value."""
    from sverify.io.delta import DeltaSource

    ks = ["a b", "50%", "x=y", "p/q", "é"]
    t = pa.table({"id": list(range(len(ks))), "k": ks})
    write_deltalake(tmp_path / "p", t, partition_by=["k"])
    snap = DeltaSource(str(tmp_path / "p"))._native()
    assert snap is not None
    scan = snap.scan
    assert scan.partitions is not None
    got = lazy_scan(scan).collect().to_arrow()
    assert sorted(zip(got["id"].to_pylist(), got["k"].to_pylist(), strict=True)) == list(
        enumerate(ks)
    )


def test_a_file_without_partition_values_raises(tmp_path):
    from dataclasses import replace

    from sverify.io.delta import DeltaSource

    write_deltalake(tmp_path / "p", pa.table({"id": [1, 2], "k": ["a", "b"]}), partition_by=["k"])
    snap = DeltaSource(str(tmp_path / "p"))._native()
    assert snap is not None
    scan = snap.scan
    assert scan.partitions is not None
    short = replace(scan, partitions=scan.partitions.slice(1))
    with pytest.raises(ValueError, match="no partition values for"):
        lazy_scan(short)


def test_equality_deletes_find_a_file_whose_path_has_a_space_and_percent(tmp_path):
    """The delete applies to the files the descriptor names, by its own strings: a
    path with a space and `%25` matches, and a file it does not name keeps its rows."""
    from sverify._scan import EqualityDelete

    d = tmp_path / "dir with space%25"
    d.mkdir()
    data, other, dele = d / "data file.parquet", d / "other.parquet", d / "del.parquet"
    schema = pa.schema([pa.field("id", pa.int64(), metadata={"PARQUET:field_id": "1"})])
    pq.write_table(pa.table({"id": [1, 2, 3]}, schema=schema), data)
    pq.write_table(pa.table({"id": [2, 4]}, schema=schema), other)
    pq.write_table(pa.table({"id": [2]}, schema=schema), dele)
    scan = Scan(
        (str(data), str(other)),
        pa.schema([("id", pa.int64())]),
        field_ids=(1,),
        equality=(EqualityDelete(str(dele), (1,), ("id",), (str(data),)),),
    )
    got = lazy_scan(scan).collect().to_arrow()
    assert got.column("id").to_pylist() == [1, 3, 2, 4]
    assert bag(got) == bag(scan.to_arrow())
