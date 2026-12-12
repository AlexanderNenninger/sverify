"""Second and millisecond timestamps are read as microseconds, exactly (#323, D61):
the result is `timestamp(6)` and equals the same instants read at microseconds."""

import datetime as dt_

import ibis
import ibis.expr.datatypes as dt
import pyarrow as pa
import pytest

import sverify as sv
from _engines import DUCKDB_POLARS

EPOCH = dt_.datetime(1970, 1, 1)
UNITS = {"s": 1_000_000, "ms": 1000}


def run(engine, unit, counts):
    ty = {"s": "timestamp(0)", "ms": "timestamp(3)"}[unit]
    t = ibis.table({"x": ty}, name="t")
    report = sv.verify(t.select(x=t.x, y=t.x.year()), on_inferred="ignore")
    con = sv.connect()
    con.put("t", pa.table({"x": pa.array(counts, pa.timestamp(unit))}))
    return report, report.run(con, engine)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize("unit", UNITS)
def test_a_coarser_timestamp_is_read_as_microseconds(engine, unit):
    counts = [0, 1500, -1, None]
    report, out = run(engine, unit, counts)
    assert report.output["x"] == dt.Timestamp(scale=6)
    assert out.schema.field("x").type == pa.timestamp("us")
    got = out.column("x").to_pylist()
    want = [
        None if c is None else EPOCH + dt_.timedelta(microseconds=c * UNITS[unit]) for c in counts
    ]
    assert got == want


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize(("ty", "per"), [("timestamp(3)", 1000), ("timestamp(0)", 1_000_000)])
def test_a_narrowing_cast_floors_on_the_timeline(engine, ty, per):
    """DuckDB's cast rounds to the nearest unit, ties away from the epoch
    (`duckdb-ts-narrow-rounds`); the reference floors, as `date_trunc` does."""
    t = ibis.table({"x": "timestamp(6)"}, name="t")
    report = sv.verify(t.select(y=t.x.cast(ty)), on_inferred="ignore")
    counts = [1999, -1, -1_500_001, 0, None]
    con = sv.connect()
    con.put("t", pa.table({"x": pa.array(counts, pa.timestamp("us"))}))
    got = report.run(con, engine).column("y").to_pylist()
    want = [
        None if c is None else EPOCH + dt_.timedelta(microseconds=c // per * per) for c in counts
    ]
    assert report.output["y"] == dt.Timestamp(scale=6)
    assert got == want


def test_typeof_of_a_widened_column_is_refused():
    t = ibis.table({"x": "timestamp(3)"}, name="t")
    with pytest.raises(Exception, match="typeof of a"):
        sv.verify(t.select(y=t.x.typeof()), on_inferred="ignore")


def test_a_scan_with_a_millisecond_column_is_refused(tmp_path):
    """Only an Arrow table is widened at the read; a table an engine reads where
    it is would meet two units in one comparison (`polars-ts-units-compare-coarse`)."""
    import pyarrow.parquet as pq

    from sverify._scan import Scan
    from sverify.plan_json import Unsupported

    f = tmp_path / "t.parquet"
    schema = pa.schema([("x", pa.timestamp("ms"))])
    pq.write_table(pa.table({"x": pa.array([0, 1500], pa.timestamp("ms"))}, schema=schema), f)
    with pytest.raises(Unsupported, match="timestamp in milliseconds"):
        sv.connect().put("t", Scan((str(f),), schema))


#: The instants +500 µs and -1500 µs, in each source kind a cast to a timestamp reads:
#: seconds as a double, a microsecond timestamp, a string. Ibis reads an integer as
#: whole seconds, so it has no part below a second and gives the floor on every backend.
SOURCES = {
    "double": pa.array([0.0005, -0.0015], pa.float64()),
    "timestamp": pa.array([500, -1500], pa.timestamp("us")),
    "string": pa.array(["1970-01-01 00:00:00.0005", "1969-12-31 23:59:59.9985"]),
}

#: What Ibis 12.0 gives for those instants, in microseconds, by backend, source and
#: target; None where it raises. On DuckDB a double goes through `to_timestamp`,
#: which keeps the microseconds, and the others through `CAST`, which rounds ties
#: away from the epoch (`duckdb-ts-narrow-rounds`). Polars has no second unit, so
#: its `timestamp(0)` keeps a timestamp's microseconds and refuses a string.
IBIS = {
    ("duckdb", "double", "timestamp(3)"): [500, -1500],
    ("duckdb", "double", "timestamp(0)"): [500, -1500],
    ("duckdb", "timestamp", "timestamp(3)"): [1000, -2000],
    ("duckdb", "timestamp", "timestamp(0)"): [0, 0],
    ("duckdb", "string", "timestamp(3)"): [1000, -2000],
    ("duckdb", "string", "timestamp(0)"): [0, 0],
    ("polars", "double", "timestamp(3)"): [0, -2000],
    ("polars", "double", "timestamp(0)"): [0, -1_000_000],
    ("polars", "timestamp", "timestamp(3)"): [0, -2000],
    ("polars", "timestamp", "timestamp(0)"): [500, -1500],
    ("polars", "string", "timestamp(3)"): [0, -2000],
    ("polars", "string", "timestamp(0)"): None,
}


def instants(micros):
    return [EPOCH + dt_.timedelta(microseconds=us) for us in micros]


@pytest.mark.parametrize("source", SOURCES)
@pytest.mark.parametrize(("ty", "per"), [("timestamp(3)", 1000), ("timestamp(0)", 1_000_000)])
def test_a_narrowing_cast_floors_where_ibis_keeps_or_rounds(source, ty, per):
    """D74's listed exception for a cast to a second or millisecond timestamp
    (D61, ruling 421): the frontend floors from every source, where Ibis on
    DuckDB keeps a double's microseconds and rounds the others. A string runs
    unverified: it may not parse, so the plan is not proved."""
    col = SOURCES[source]
    t = ibis.table({"x": ibis.dtype(col.type)}, name="t")
    requires = {"t": ['"x" IS NULL OR "x" BETWEEN -1e10 AND 1e10']} if source == "double" else None
    report = sv.verify(t.select(y=t.x.cast(ty)), requires=requires, on_inferred="ignore")
    con = sv.connect()
    con.put("t", pa.table({"x": col}))
    floor = instants(us // per * per for us in (500, -1500))
    # Polars has no string-to-timestamp parse yet.
    for engine in ("duckdb",) if source == "string" else DUCKDB_POLARS:
        ours = report.run(con, engine, unverified=source == "string").column("y").to_pylist()
        assert ours == floor
    expr = ibis.memtable(pa.table({"x": col})).x.cast(ty).name("y")
    for backend in ("duckdb", "polars"):
        want = IBIS[backend, source, ty]
        if want is None:
            with pytest.raises(ValueError, match="time_unit"):
                getattr(ibis, backend).connect().execute(expr)
        else:
            theirs = getattr(ibis, backend).connect().execute(expr)
            assert [v.to_pydatetime() for v in theirs] == instants(want)
    assert floor != instants(IBIS["duckdb", source, ty])


def test_a_cast_to_a_zoned_millisecond_timestamp_is_refused_with_the_zone_cast():
    """The zone conversion is D53's and the checker refuses it (#1725); the
    precision does not lift that: the floor is not applied around a refused cast."""
    t = ibis.table({"x": "timestamp(6)"}, name="t")
    with pytest.raises(Exception, match="1725"):
        sv.verify(t.select(y=t.x.cast(dt.Timestamp(timezone="UTC", scale=3))), on_inferred="ignore")
