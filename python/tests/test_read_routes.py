"""The report names how each engine read each input table (F53's N11, #3685):
natively with its own reader, through Arrow and why, or refused. Each
engine's `Runtime.read_route` is the one decision its run and the report
share."""

import json

import ibis
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import sverify as sv
from sverify import _plugins
from sverify._scan import Scan
from sverify.engine import connect

T = ibis.table({"id": "int64", "x": "int64"}, name="t")
U = ibis.table({"id": "int64"}, name="u")


#: Why every engine reads a table the connection holds as Arrow through Arrow.
ARROW = "an Arrow table, given as one or read by sverify's reader"


def _con(tmp_path, *, where: str | None = None):
    """`t` as a `Scan` of a local Parquet file, `u` as an Arrow table."""
    f = tmp_path / "t.parquet"
    pq.write_table(pa.table({"id": [1, 2, 3], "x": [10, 20, 30]}), f)
    con = connect()
    con.put("t", Scan((str(f),), pq.read_schema(f), where=where))
    con.put("u", pa.table({"id": [1, 3]}))
    return con


def _route(engine: str):
    plugin = _plugins.find(engine)
    assert plugin is not None and plugin.runtime is not None
    assert plugin.runtime.read_route is not None
    return plugin.runtime.read_route


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_local_scan_is_native_and_an_arrow_table_is_arrow(engine, tmp_path):
    read = _route(engine)
    con = _con(tmp_path)
    assert read(con, "t", None)[0] == "native"
    assert read(con, "u", None) == ("arrow", ARROW)


def test_polars_reads_a_scan_with_a_where_through_arrow(tmp_path):
    route, why = _route("polars")(_con(tmp_path, where="x > 10"), "t", None)
    assert route == "arrow" and "`where`" in why


def test_duckdb_reads_a_scan_with_a_where_natively(tmp_path):
    """A `where` is DuckDB SQL: DuckDB applies it over its own read."""
    assert _route("duckdb")(_con(tmp_path, where="x > 10"), "t", None)[0] == "native"


def test_a_scan_whose_files_are_gone_reads_through_arrow_on_polars(tmp_path):
    con = _con(tmp_path)
    (tmp_path / "t.parquet").unlink()
    assert _route("polars")(con, "t", None) == ("arrow", "some of its files are gone")


@pytest.mark.parametrize("shares", [True, False])
def test_spark_reads_a_where_through_arrow_or_refuses_it(shares, tmp_path, monkeypatch):
    """No JVM: Spark's choice for a scan its reader doesn't cover hangs on
    whether the session shares the driver's filesystem."""
    pytest.importorskip("pyspark")
    import sverify_spark.scan

    monkeypatch.setattr(sverify_spark.scan, "shares_filesystem", lambda session: shares)
    read = _route("spark")
    con = _con(tmp_path, where="x > 10")
    session = object()  # the session `run` was given; never started here
    assert read(con, "u", session) == ("arrow", ARROW)
    route, why = read(con, "t", session)
    assert route == ("arrow" if shares else "refused")
    assert ("local session" in why) if shares else ("`where` is DuckDB SQL" in why)
    assert read(_con(tmp_path), "t", session) == ("native", "local Parquet files")


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_the_report_names_each_tables_read_route(engine, tmp_path):
    report = sv.verify("SELECT t.id, t.x FROM t JOIN u ON t.id = u.id", tables={"t": T, "u": U})
    con = _con(tmp_path)
    report.run(con, engine)
    reads = report.routes[engine].read_routes
    assert reads["t"][0] == "native"
    # The run read it so: the connection still holds the files, not an Arrow copy.
    assert isinstance(con.get("t"), Scan)
    assert reads["u"] == ("arrow", ARROW)
    # The JSON form carries them, and reads them back.
    doc = json.loads(report.to_json())
    assert doc["routes"][engine]["read_routes"]["u"] == {
        "route": "arrow",
        "why": ARROW,
    }
    assert sv.Report.from_json(report.to_json()).routes[engine].read_routes == reads
    # The text report prints them under the route.
    assert f"  reads u: arrow ({ARROW})" in report.details()
    assert "  reads t: native (" in report.details()


@pytest.mark.backend("spark")
def test_the_report_names_spark_read_routes(spark, tmp_path):
    report = sv.verify("SELECT t.id, t.x FROM t JOIN u ON t.id = u.id", tables={"t": T, "u": U})
    report.run(_con(tmp_path), spark)
    reads = report.routes["spark"].read_routes
    assert reads == {
        "t": ("native", "local Parquet files"),
        "u": ("arrow", ARROW),
    }
    assert "  reads t: native (local Parquet files)" in report.details()


def test_a_report_before_a_run_has_no_reads():
    report = sv.verify("SELECT id FROM u", tables={"u": U})
    assert all(not r.read_routes for r in report.routes.values())
    assert all("read_routes" not in r for r in json.loads(report.to_json())["routes"].values())


def test_polars_fallbacks_read_a_scan_as_a_lazy_scan(tmp_path):
    """Polars's fallbacks see the plan it runs: a `Scan` stays a lazy scan
    (`_lazy`), a streaming plan has no in-memory node, and one that has
    is still found and refused under `streaming="require"`."""
    from sverify.errors import RouteError

    con = _con(tmp_path)
    summed = sv.verify(T.group_by("id").aggregate(total=T.x.sum()))
    out = summed.run(con, "polars", streaming="require")
    assert sorted(out.column("total").to_pylist()) == [10, 20, 30]
    assert summed.routes["polars"].fallbacks == ()
    assert summed.routes["polars"].read_routes["t"][0] == "native"
    listed = sv.verify(T.group_by("id").aggregate(xs=T.x.collect()))
    listed.run(con, "polars")
    (node,) = listed.routes["polars"].fallbacks
    assert "implode" in node
    with pytest.raises(RouteError, match="in-memory engine"):
        listed.run(con, "polars", streaming="require")
    assert isinstance(con.get("t"), Scan)


def test_an_engine_without_read_route_is_never_reported_native(monkeypatch, tmp_path):
    """`read_route` is optional: an engine without it records no read route,
    so none is claimed native, and its tables are handed over as Arrow."""
    from sverify.engine import _as_read

    plugin = _plugins.find("polars")
    assert plugin is not None and plugin.runtime is not None
    monkeypatch.setattr(plugin.runtime, "read_route", None)
    con = _con(tmp_path)
    tables = _as_read(con, ["t", "u"], plugin.runtime)
    assert all(isinstance(t, pa.Table) for t in tables.values())
    report = sv.verify("SELECT t.id, t.x FROM t JOIN u ON t.id = u.id", tables={"t": T, "u": U})
    report.run(_con(tmp_path), "polars")
    assert report.routes["polars"].read_routes == {}
    assert "read_routes" not in json.loads(report.to_json())["routes"]["polars"]
