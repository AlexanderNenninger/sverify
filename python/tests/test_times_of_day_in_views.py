"""A view's time-of-day column: Polars and Spark give times in nanoseconds, and the model has
microseconds, which is what a view, a run and an Iceberg table hold (#7061)."""

import datetime as dt
import warnings
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from pyiceberg.catalog.sql import SqlCatalog

import sverify as sv
from sverify._to_schema import times_in_micros
from sverify._weighted import modelled
from sverify.errors import RouteError, UnsupportedError
from sverify.io import DeltaSink, IcebergSink, IcebergSource, StaticSource

TIME = pa.time64("us")
ONE, LAST = dt.time(1, 2, 3, 4), dt.time(23, 59, 59, 999999)
KINDS = {
    "time": (TIME, ONE, LAST),
    "list": (pa.list_(TIME), [ONE, None], []),
    "map": (pa.map_(pa.int64(), TIME), [(1, ONE)], []),
    "struct": (pa.struct([("x", TIME)]), {"x": ONE}, {"x": None}),
}
#: No view there holds such a column, of whatever type is in it.
NEVER = {("duckdb", "struct"), ("spark", "struct"), ("spark", "map")}


@sv.transform()
def keep(t):
    return t.select("a", "s")


@pytest.fixture(params=["duckdb", "polars", "spark"])
def engine(request):
    pytest.importorskip({"spark": "pyspark"}.get(request.param, request.param))
    return request.param


@pytest.fixture
def catalog(tmp_path):
    warnings.filterwarnings("ignore", module="pyiceberg")
    cat = SqlCatalog("test", uri=f"sqlite:///{tmp_path}/catalog.db", warehouse=f"file://{tmp_path}")
    cat.create_namespace("db")
    return cat


def _rows(ty: pa.DataType, *values, start: int = 1) -> pa.Table:
    ids = pa.array(range(start, start + len(values)), pa.int64())
    return pa.table({"a": ids, "s": pa.array(values, ty)})


def _same(got: pa.Table, want: pa.Table) -> bool:
    a, b = (sorted(map(repr, t.select(["a", "s"]).to_pylist())) for t in (got, want))
    return a == b


def _nanos(t: pa.DataType) -> bool:
    return "time64[ns]" in str(t)


@pytest.mark.parametrize("kind", KINDS)
def test_a_view_with_times_is_read(engine, kind):
    ty, one, other = KINDS[kind]
    rows = _rows(ty, one, other, None)
    node = keep(StaticSource(rows, name="t"))
    if (engine, kind) in NEVER:
        with pytest.raises((RouteError, UnsupportedError)):
            node.refresh(engine=engine)
        return
    node.refresh(engine=engine)
    got = node.to_arrow()
    assert not _nanos(got.schema.field("s").type)
    assert _same(got, rows)


def test_a_run_gives_microseconds(engine):
    con = sv.connect("polars")
    con.put("t", rows := _rows(TIME, ONE, LAST, None))
    got = sv.verify(con.table("t").select("a", "s")).run(con, engine)
    assert got.schema.field("s").type == TIME
    assert _same(got, rows)


@pytest.mark.parametrize("kind", ["time", "list"])
def test_an_iceberg_sink_holds_times(engine, catalog, tmp_path, kind):
    """The first load, appended rows, and deleted rows after a restart."""
    ty, one, other = KINDS[kind]
    source = catalog.create_table("db.src", schema=_rows(ty).schema)
    source.append(_rows(ty, one, other, None))

    def refresh(**options):
        node = keep(IcebergSource(catalog, "db.src", name="t")).write(
            IcebergSink(catalog, "db.out")
        )
        node.refresh(engine=engine, **options)
        want = catalog.load_table("db.src").scan().to_arrow()
        assert _same(catalog.load_table("db.out").scan().to_arrow(), want)
        assert _same(node.to_arrow(), want)
        assert not _nanos(node.to_arrow().schema.field("s").type)

    refresh()
    catalog.load_table("db.src").append(_rows(ty, one, None, start=4))
    refresh()
    catalog.load_table("db.src").delete("a == 1 or a == 5")
    refresh(audit=True)
    files = [t.file.file_path for t in catalog.load_table("db.out").scan().plan_files()]
    assert files
    for f in files:  # the format's times are in microseconds
        assert "nanoseconds" not in str(pq.ParquetFile(f.removeprefix("file://")).schema)


def test_a_delta_sink_refuses_times_before_there_is_a_table(engine, tmp_path):
    node = keep(StaticSource(_rows(TIME, ONE), name="t")).write(DeltaSink(str(tmp_path / "out")))
    with pytest.raises(Exception, match="Invalid data type for Delta Lake: Time64"):
        node.refresh(engine=engine)
    assert not Path(tmp_path / "out" / "_delta_log").exists()


def test_digits_below_a_microsecond_are_refused(engine):
    fine = _rows(pa.time64("ns"), 1_001)
    with pytest.raises(UnsupportedError, match="times in nanoseconds"):
        keep(StaticSource(fine, name="t")).refresh(engine=engine)
    with pytest.raises(pa.ArrowInvalid, match="would lose data"):
        modelled(fine)
    assert modelled(_rows(pa.time64("ns"), 1_000, None)).equals(_rows(TIME, 1, None))


@pytest.mark.parametrize(
    "of",
    [
        lambda t: pa.list_(pa.field("x", t, nullable=False)),
        lambda t: pa.large_list(pa.field("x", t, nullable=False)),
        lambda t: pa.list_(pa.field("x", t, nullable=False), 2),
        lambda t: pa.map_(t, pa.field("v", t, nullable=False)),
        lambda t: pa.struct([pa.field("x", pa.list_(t), nullable=False)]),
    ],
    ids=["list", "large list", "fixed-size list", "map", "struct"],
)
def test_a_nested_type_keeps_all_but_the_unit(of):
    assert times_in_micros(of(pa.time64("ns"))) == of(TIME)
    for t in (TIME, pa.int64(), pa.time32("ms"), pa.timestamp("ns")):
        assert times_in_micros(of(t)) == of(t)


def test_a_sharded_run_gives_microseconds():
    from sverify.engines import run_sharded

    shards = [_rows(TIME, ONE), _rows(TIME, LAST, None, start=2)]
    plan = sv.verify("SELECT a, s FROM t", tables={"t": {"a": "int64", "s": "time"}}).internal_plan
    assert plan is not None
    got = run_sharded(plan, [{"t": rows} for rows in shards])
    assert got.schema.field("s").type == TIME
    assert _same(got, pa.concat_tables(shards))
