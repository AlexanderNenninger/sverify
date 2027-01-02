"""Virtual tables with the same rows and other column types each keep their own types (#7076)."""

import datetime as dt
from decimal import Decimal

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.engine import connect
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import plan_digest, written_plan
from sverify.io import DeltaSink, DeltaSource, IcebergSink

deltalake = pytest.importorskip("deltalake")

UTC = pa.timestamp("us", "UTC")
#: Two types of a column, and a value of both.
TWINS = {
    "integers": (pa.int32(), pa.int64(), 2**31 - 1),
    "small integers": (pa.int8(), pa.int16(), 100),
    "lists": (pa.list_(pa.int32()), pa.list_(pa.int64()), [2**31 - 1]),
    "precisions": (pa.decimal128(5, 2), pa.decimal128(38, 2), Decimal("999.99")),
    "scales": (pa.decimal128(5, 1), pa.decimal128(6, 2), Decimal("1.5")),
    "time zones": (pa.timestamp("us"), UTC, dt.datetime(2026, 1, 1)),
}
#: Two types whose NULLs alone are the same rows.
NULLS = {"kinds": (pa.string(), pa.date32(), None), "double": (pa.float64(), pa.int64(), None)}
CASES = [(k, h) for k in TWINS for h in ("values", "only NULLs", "empty")]
CASES += [(k, h) for k in NULLS for h in ("only NULLs", "empty")]
IDS = pa.table({"a": pa.array([1, 2], pa.int64())})


def small(of: pa.DataType, value: object, held: str) -> pa.Table:
    """The memtable: `a` is a key, and `s` has the type."""
    s = {"values": [value, None], "only NULLs": [None], "empty": []}[held]
    return pa.table({"a": pa.array(range(1, len(s) + 1), pa.int64()), "s": pa.array(s, of)})


def both(t: ibis.Table, x: pa.Table, y: pa.Table) -> ibis.Table:
    first = t.join(ibis.memtable(x), "a").select("a", "s")
    return first.join(ibis.memtable(y).rename(d="s"), "a").select("a", "s", "d")


def plain(of: pa.DataType) -> pa.DataType:
    """The type without the name of a list's element, which each engine picks."""
    return pa.list_(of.value_type) if pa.types.is_list(of) else of


def check(got: pa.Table, x: pa.Table, y: pa.Table) -> None:
    string = {pa.large_string(): pa.string()}
    assert [string.get(t, plain(t)) for t in got.schema.types] == [
        pa.int64(),
        x.schema.field("s").type,
        y.schema.field("s").type,
    ]
    want = list(zip(*(c.to_pylist() for c in (x["a"], x["s"], y["s"])), strict=True))
    assert sorted(tuple(r.values()) for r in got.select(["a", "s", "d"]).to_pylist()) == want


def tables(kind: str, held: str, flip: bool) -> tuple[pa.Table, pa.Table]:
    one, two, value = (TWINS | NULLS)[kind]
    x, y = small(one, value, held), small(two, value, held)
    return (y, x) if flip else (x, y)


@pytest.mark.parametrize("flip", [False, True])
@pytest.mark.parametrize("kind, held", CASES)
@pytest.mark.parametrize("engine", PROFILED)
def test_each_memtable_keeps_its_types(engine, kind, held, flip):
    x, y = tables(kind, held, flip)
    con = connect()
    con.put("t", IDS)
    report = sv.verify(both(ibis.table({"a": "int64"}, name="t"), x, y))
    assert report.verdict == sv.Verdict.PROVED
    check(report.run(con, engine), x, y)


def test_a_memtable_read_once_or_twice_keeps_its_digest():
    """The digests from before #7076, which sinks have stored."""
    x = pa.table({"a": IDS["a"], "s": pa.array([7, None], pa.int32())})
    t, m = ibis.table({"a": "int64"}, name="t"), ibis.memtable(x)
    once = t.join(m, "a").select("a", "s")
    twice = once.join(m.rename(d="s"), "a").select("a", "s", "d")
    assert [plan_digest(written_plan(to_substrait_json(q))) for q in (once, twice)] == [
        "e3d1964276209afaee08217f251dc36f56af3ac1be2422489fa69651089dfc20",
        "fb838f6b011dad59657fcc08ef9379d78ba7cba3526f1193e523cb19e8674b81",
    ]


@pytest.mark.parametrize("sink", ["delta", "iceberg"])
@pytest.mark.parametrize("kind, held", [("integers", "values"), ("precisions", "values")])
@pytest.mark.parametrize("engine", PROFILED)
def test_a_sink_stores_the_types_and_refreshes(engine, kind, held, sink, tmp_path):
    x, y = tables(kind, held, True)
    deltalake.write_deltalake(
        tmp_path / "t", IDS.slice(0, 1), configuration={"delta.enableChangeDataFeed": "true"}
    )
    view = sv.transform()(lambda t: both(t, x, y))(DeltaSource(str(tmp_path / "t"), name="t"))
    if sink == "delta":
        node = view.write(DeltaSink(str(tmp_path / "v")))
    else:
        sql = pytest.importorskip("pyiceberg.catalog.sql")
        catalog = sql.SqlCatalog(
            "c", uri=f"sqlite:///{tmp_path}/c.db", warehouse=f"file://{tmp_path}"
        )
        catalog.create_namespace("n")
        node = view.write(IcebergSink(catalog, "n.v"))
    # As stored: `to_arrow` reads an INTEGER column as a BIGINT one.
    stored = (
        (lambda: deltalake.DeltaTable(str(tmp_path / "v")).to_pyarrow_table())
        if sink == "delta"
        else (lambda: catalog.load_table("n.v").scan().to_arrow())
    )
    node.refresh(engine=engine)
    check(stored(), x.slice(0, 1), y.slice(0, 1))
    deltalake.write_deltalake(tmp_path / "t", IDS.slice(1, 1), mode="append")
    report = node.refresh(engine=engine).nodes[0].report
    assert report is not None and [s.mode for s in report.sources] == ["change_feed"]
    check(stored(), x, y)


@pytest.mark.parametrize("engine", PROFILED)
def test_a_wide_integer_does_not_overflow_as_the_narrow_one(engine):
    """`s + s` of the BIGINT was read at the INTEGER's width, and stopped."""
    x, y = tables("integers", "values", True)
    con = connect()
    con.put("t", IDS)
    q = both(ibis.table({"a": "int64"}, name="t"), x, y)
    report = sv.verify(q.select(u=q.s + q.s))
    assert report.verdict == sv.Verdict.PROVED
    assert {r["u"] for r in report.run(con, engine).to_pylist()} == {2**32 - 2, None}


@pytest.mark.parametrize("first, second", [("INT", "BIGINT"), ("BIGINT", "INT")])
def test_sql_values(first, second):
    """SQL's `VALUES`, against DuckDB's own answer: the INTEGER overflows, the BIGINT doesn't."""
    duckdb = pytest.importorskip("duckdb")
    lists = f"(VALUES (2147483647::{first})) x(s), (VALUES (2147483647::{second})) y(d)"
    sql = f"SELECT x.s, y.d FROM {lists}"
    own = duckdb.sql(sql).to_arrow_table()
    got = sv.verify(sql).run(connect(), "duckdb")
    assert got.schema.types == own.schema.types and got.to_pylist() == own.to_pylist()
    for column, of in (("x.s", first), ("y.d", second)):
        report = sv.verify(f"SELECT {column} + {column} AS u FROM {lists}")
        assert (report.verdict == sv.Verdict.PROVED) == (of == "BIGINT"), (column, of)


@pytest.mark.parametrize("engine", PROFILED)
def test_three_tables_with_the_same_rows(engine):
    types = [pa.int16(), pa.int64(), pa.int32()]
    x, y, z = (small(t, 7, "values") for t in types)
    con = connect()
    con.put("t", IDS)
    last = ibis.memtable(z).rename(e="s")
    q = both(ibis.table({"a": "int64"}, name="t"), x, y).join(last, "a").select("s", "d", "e")
    got = sv.verify(q).run(con, engine)
    assert got.schema.types == types
    assert sorted(got.to_pylist(), key=str) == [
        {"s": 7, "d": 7, "e": 7},
        {"s": None, "d": None, "e": None},
    ]


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("held", ["values", "only NULLs", "empty"])
def test_a_memtable_keeps_its_time_zone(engine, held):
    """A cell was written without its column's time zone."""
    t = small(UTC, dt.datetime(2026, 1, 1), held)
    got = sv.verify(ibis.memtable(t)).run(connect(), engine)
    assert got.schema.types == t.schema.types
    assert sorted(got.to_pylist(), key=lambda r: r["a"]) == t.to_pylist()
