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

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.engine import put_table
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
