"""Rows an in-place state update inserts get the read's calendar check (#4131,
ruling 448, amendment B).

A column read is taken to lie in 0001 … 9999 by its type (D32), and
`Connection.put` checks it. A view whose state DuckDB updates in place
publishes its rows before the update, so the rows the update inserts would
reach a later read unchecked, and a `date_part` on them would give a year past
9999 where the reference raises. The change's inserted rows are checked
before anything is applied."""

import datetime as dt
import re
from decimal import Decimal

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.engine import put_table
from sverify.errors import UnsupportedError
from sverify.incremental import Pipeline
from sverify.io import Changes
from sverify.plan_json import Unsupported
from sverify_duckdb.database import Resident

SCHEMA = pa.schema([("k", pa.int64()), ("ts", pa.timestamp("us"))])
#: Moved by a day, the timestamp lands in the year 10000: moving it does not
#: raise (ruling 448, amendment A).
EDGE = pa.table({"k": [2], "ts": [dt.datetime(9999, 12, 31, 12)]}, SCHEMA)
OUTSIDE = "m holds timestamps outside 0001–9999"


def moved(downstream: bool):
    con = sv.connect("duckdb")
    put_table(con, "t", pa.table({"k": [1], "ts": [dt.datetime(2024, 1, 1)]}, SCHEMA))
    pipe = Pipeline(con, "duckdb")
    t = con.table("t")
    v = pipe.view("v", t.select(t.k, m=t.ts + ibis.interval(days=1)))
    if downstream:
        pipe.view("w", v.table.select(v.table.k, y=v.table.m.year()))
    assert isinstance(v.state, Resident), "the view's state changes in place"
    return con, pipe


@pytest.mark.parametrize("downstream", [False, True], ids=["alone", "read by a view"])
def test_a_row_past_9999_an_in_place_update_inserts_is_refused_and_nothing_changes(downstream):
    con, pipe = moved(downstream)
    before = {n: v.rows() for n, v in pipe.views.items()}
    with pytest.raises(Unsupported, match=OUTSIDE):
        pipe.apply({"t": Changes(inserts=EDGE)})
    assert {n: v.rows() for n, v in pipe.views.items()} == before
    assert con.rows("t") == [(1, dt.datetime(2024, 1, 1))]
    # A plan run on the pipeline's connection reads only rows in the calendar.
    v = con.table("v")
    got = sv.verify(v.select(y=v.m.year())).run(con, "duckdb")
    assert got.column("y").to_pylist() == [2024]


def hugeints(value: str, k: int = 1) -> pa.Table:
    """A table as DuckDB gives it to Arrow: a HUGEINT as `decimal128(38, 0)`, with any digits."""
    import duckdb

    sql = f"SELECT {k}::BIGINT AS k, {value} AS h"
    return duckdb.connect().execute(sql).to_arrow_table()


WHOLE = ibis.table({"k": "int64", "h": "decimal(38, 0)"}, name="t")


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("value", [2**127 - 1, -(2**127), 10**38, -(10**38)])
def test_a_hugeint_of_more_than_38_digits_is_refused(engine, value):
    """#6872: the proofs give a `DECIMAL(38, 0)` 38 digits, and a HUGEINT holds more."""
    con = sv.connect(engine)
    con.put("t", hugeints("5::HUGEINT"))
    with pytest.raises(UnsupportedError, match=rf"^h holds integers .*\(1, e\.g\. {value}\)"):
        con.put("t", hugeints(f"('{value}')::HUGEINT"))
    assert con.rows("t") == [(1, 5)]


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("value", [10**38 - 1, 1 - 10**38, 0, None])
def test_a_hugeint_of_38_digits_runs(engine, value):
    data = hugeints("NULL::HUGEINT" if value is None else f"('{value}')::HUGEINT")
    report = sv.verify(WHOLE.select("h"))
    for table, want in ((data, [value]), (data.slice(0, 0), [])):
        con = sv.connect(engine)
        con.put("t", table)
        assert report.run(con, engine=engine).column("h").to_pylist() == want


@pytest.mark.parametrize(
    ("value", "path"),
    [
        (f"[1, NULL, ('{10**38}')::HUGEINT]", "h[]"),
        (f"{{'a': 1, 'b': ('{10**38}')::HUGEINT}}", "h.b"),
    ],
)
def test_a_nested_hugeint_of_more_than_38_digits_is_refused(value, path):
    with pytest.raises(UnsupportedError, match=rf"^{re.escape(path)} holds integers of more"):
        sv.connect().put("t", hugeints(value))


def test_a_hugeint_that_an_in_place_update_inserts_is_refused_and_nothing_changes():
    con = sv.connect("duckdb")
    con.put("t", hugeints("5::HUGEINT"))
    pipe = Pipeline(con, "duckdb")
    view = pipe.view("v", WHOLE.select("k", "h"))
    with pytest.raises(UnsupportedError, match="h holds integers of more"):
        pipe.apply({"t": Changes(inserts=hugeints(f"('{10**38}')::HUGEINT", 2))})
    assert view.rows() == [(1, 5)]


@pytest.mark.parametrize("statistics", [True, False])
def test_a_scan_with_a_hugeint_of_more_than_38_digits_is_refused(tmp_path, statistics):
    """A Parquet writer stores all 39 digits under `DECIMAL(38, 0)`. The files' statistics
    decide where they are there, and the rows otherwise."""
    import pyarrow.parquet as pq

    from sverify._scan import Scan

    def scan(name: str, value: str) -> Scan:
        path = tmp_path / f"{name}.parquet"
        pq.write_table(data := hugeints(value), path, write_statistics=statistics)
        return Scan(files=(str(path),), schema=data.schema)

    con = sv.connect("duckdb")
    for value in (10**38 - 1, 1 - 10**38):
        con.put("t", scan("ok", f"('{value}')::HUGEINT"))
        assert con.rows("t") == [(1, value)]
    for value in (2**127 - 1, -(2**127), 10**38):
        with pytest.raises(UnsupportedError, match=rf"^h holds integers .*e\.g\. {value}\)"):
            con.put("t", scan("bad", f"('{value}')::HUGEINT"))
    if statistics:
        con.put("n", scan("n", f"[('{10**38 - 1}')::HUGEINT]"))
    with pytest.raises(UnsupportedError, match=r"DECIMAL\(38, 0\) values inside h "):
        con.put("n", scan("nested", f"[('{10**38}')::HUGEINT]"))


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("first", [True, False], ids=["first load", "batch"])
def test_a_delta_table_with_a_hugeint_of_more_than_38_digits_is_refused(tmp_path, engine, first):
    deltalake = pytest.importorskip("deltalake")
    from sverify.io import DeltaSource

    @sv.transform(ensures=[f"h <= {10**38 - 1}.0"])
    def positive(t):
        return t.filter(t.h > 0)

    path, big = str(tmp_path / "t"), hugeints(f"('{2**127 - 1}')::HUGEINT", 2)
    deltalake.write_deltalake(path, big if first else hugeints("5::HUGEINT"))
    node = DeltaSource(path).pipe(positive)
    if not first:
        node.refresh(engine=engine)
        deltalake.write_deltalake(path, big, mode="append")
    with pytest.raises(UnsupportedError, match="h holds integers of more than 38 digits"):
        node.refresh(engine=engine)


NESTED = {
    "list of dates": ([dt.date(2024, 1, 1), None], pa.list_(pa.date32())),
    "list of timestamps": ([dt.datetime(2024, 1, 1)], pa.list_(pa.timestamp("us"))),
    "list of whole decimals": ([Decimal(5)], pa.list_(pa.decimal128(38, 0))),
}


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("kind", NESTED)
def test_a_view_with_nested_values_in_range_refreshes(engine, kind):
    """#6891: the view's own state has no files whose statistics could show the range."""
    from sverify.io import from_frame

    value, dtype = NESTED[kind]
    rows = [pa.table({"k": [1], "x": pa.array([value], dtype)})]

    @sv.transform()
    def keep(t):
        return t.select("k", "x")

    node = keep(from_frame(lambda: pa.concat_tables(rows), name="t"))
    node.refresh(engine=engine)
    rows.append(pa.table({"k": [2], "x": pa.array([value], dtype)}))
    node.refresh(engine=engine)
    got = node.to_arrow().sort_by("k")
    assert got.column("x").to_pylist() == [value, value]


def test_a_view_s_state_with_a_nested_value_outside_its_range_is_refused():
    from sverify_duckdb.database import cursor

    name = Resident.new_name()
    cursor().execute(f"CREATE TABLE main.{name} AS SELECT [DATE 'infinity'] AS d")
    state = Resident(name, pa.schema([("d", pa.list_(pa.date32()))]))
    with pytest.raises(Unsupported, match=r"^d\[\] holds dates outside 0001–9999"):
        sv.connect("duckdb").put("v", state)


@pytest.mark.parametrize(
    ("value", "dtype", "refusal"),
    [
        (f"('{10**38}')::HUGEINT", "decimal(38, 0)", "h holds integers of more"),
        ("DATE '9999-12-31' + 1", "date", "h holds dates outside 0001–9999"),
    ],
)
def test_run_sharded_checks_the_values_of_each_shard(value, dtype, refusal):
    """`run_sharded` puts no table on a connection, so it asks for the check itself."""
    from sverify.engines import run_sharded

    t = ibis.table({"k": "int64", "h": dtype}, name="t")
    plan = sv.verify(t.select("k", "h")).to_substrait()
    with pytest.raises(UnsupportedError, match=refusal):
        run_sharded(plan, [{"t": hugeints(value)}])


@pytest.mark.parametrize(
    ("wrap", "path"),
    [
        (lambda ts: pa.ListArray.from_arrays([0, 1], ts), "c[]"),
        (lambda ts: pa.StructArray.from_arrays([ts], ["at"]), "c.at"),
        (
            lambda ts: pa.ListArray.from_arrays([0, 1], pa.StructArray.from_arrays([ts], ["at"])),
            "c[].at",
        ),
    ],
)
def test_a_nested_timestamp_outside_the_calendar_is_refused(wrap, path):
    """#4475 X23: the checker takes a list's elements and a struct's fields
    to lie in the calendar too (`typeEnv`)."""
    ts = pa.array([-70_000_000_000_000_000], pa.int64()).cast(pa.timestamp("us"))
    with pytest.raises(Unsupported, match=rf"{re.escape(path)} holds timestamps outside 0001–9999"):
        sv.connect().put("t", pa.table({"c": wrap(ts)}))


def test_a_map_value_is_not_read_as_in_the_calendar():
    """The checker assumes nothing of a map's values, so the read leaves them."""
    ts = pa.array([-70_000_000_000_000_000], pa.int64()).cast(pa.timestamp("us"))
    sv.connect().put("t", pa.table({"c": pa.MapArray.from_arrays([0, 1], pa.array(["k"]), ts)}))
