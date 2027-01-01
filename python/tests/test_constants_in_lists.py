"""A constant inside a list or a struct keeps its value and its type, as it does on its own."""

import datetime

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.errors import UnsupportedError

TIME = datetime.time(1, 2, 3, 4)
ROWS = pa.table(
    {
        "id": pa.array([1, 2], pa.int64()),
        "c": pa.array([TIME, None], pa.time64("us")),
        "l": pa.array([[None], None], pa.list_(pa.time64("us"))),
    }
)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_time_in_a_list_is_its_time(engine: str) -> None:
    """Polars counted its microseconds as nanoseconds (#6816)."""
    con = sv.connect(engine=engine)
    con.put("t", ROWS)
    for x, want in {
        "[TIME '01:02:03.000004']": [[TIME]] * 2,
        "[NULL, TIME '01:02:03.000004']": [[None, TIME]] * 2,
        "[[TIME '01:02:03.000004']]": [[[TIME]]] * 2,
        "([TIME '01:02:03.000004'])[1]": [TIME] * 2,
        "([TIME '01:02:03.000004'])[1] = c": [True, None],
        "coalesce(l, [TIME '01:02:03.000004'])": [[None], [TIME]],
        "coalesce(c, TIME '01:02:03.000004')": [TIME] * 2,
    }.items():
        query = f"SELECT {x} AS o FROM t ORDER BY id"
        got = sv.verify(query, tables={"t": ROWS.schema}).run(con, engine)
        assert got["o"].to_pylist() == want, query


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_time_in_an_ibis_constant_is_its_time(engine: str) -> None:
    con = sv.connect(engine=engine)
    con.put("t", ROWS)
    t = ibis.table({"id": "int64"}, name="t")
    listed = ibis.literal([TIME, None], type="array<time>")
    got = sv.verify(t.select(l=listed)).run(con, engine)
    assert got["l"].to_pylist() == [[TIME, None]] * 2


def test_a_time_in_a_struct_is_its_time() -> None:
    """On Polars, since DuckDB's writer has no struct constant."""
    con = sv.connect(engine="polars")
    fields = pa.struct([("a", pa.time64("us")), ("b", pa.time64("us"))])
    con.put("t", ROWS.append_column("s", pa.nulls(2, fields)))
    t = con.table("t")
    struct = ibis.literal({"a": TIME, "b": TIME}, type="struct<a: time, b: time>")
    # The table's struct gives the names: one without them is refused (#6896).
    got = sv.verify(t.select(s=t.s.fill_null(struct))).run(con, "polars")
    assert got["s"].to_pylist() == [{"a": TIME, "b": TIME}] * 2


def test_a_time_zone_in_a_constant_list_is_refused() -> None:
    """The column came back without its time zone, and the report said it had one (#6817)."""
    for x in (
        "[TIMESTAMPTZ '2024-05-06 07:08:09+00']",
        "[NULL, TIMESTAMPTZ '2024-05-06 07:08:09+00']",
        "[[TIMESTAMPTZ '2024-05-06 07:08:09+00']]",
        "([TIMESTAMPTZ '2024-05-06 07:08:09+00'])[1]",
    ):
        with pytest.raises(UnsupportedError, match="constant with a time zone in a list or struct"):
            sv.verify(f"SELECT {x} AS o FROM t", tables={"t": ROWS.schema})
    t = ibis.table({"id": "int64"}, name="t")
    instant = datetime.datetime(2024, 5, 6, 7, 8, 9, tzinfo=datetime.UTC)
    for literal in (
        ibis.literal({"a": instant}, type="struct<a: timestamp('UTC')>"),
        ibis.literal([None, instant], type="array<timestamp('UTC')>"),
    ):
        with pytest.raises(UnsupportedError, match="constant with a time zone in a list or struct"):
            sv.verify(t.select(o=literal))
    # Outside a list it keeps its time zone.
    con = sv.connect(engine="duckdb")
    con.put("t", ROWS)
    got = sv.verify(t.select(o=ibis.literal(instant, type="timestamp('UTC')"))).run(con, "duckdb")
    assert got.schema.field("o").type == pa.timestamp("us", "UTC")
    assert got["o"].to_pylist() == [instant] * 2
