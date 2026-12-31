"""A cast of an interval is refused (#6055): the plan holds the interval as its microseconds, so
its text was `259200000000` where DuckDB gives `3 days`, also in a proved query."""

import datetime as dt

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify.errors import UnsupportedError

T = ibis.table({"id": "int64", "k": "int64", "a": "timestamp(6)", "b": "timestamp(6)"}, name="t")
SCHEMA = T.schema().to_pyarrow()
THREE = "SELECT id, INTERVAL 3 DAY AS z FROM t"
REFUSED = "a cast of an interval to .* is not supported; use date_diff in SQL .* or b.delta"

SOURCES = {
    "a step": THREE,
    "a filter": f"SELECT * FROM ({THREE}) WHERE id > 1",
    "a join": f"SELECT t.id, u.z FROM t JOIN ({THREE}) u ON t.id = u.id",
    "a left join": f"SELECT t.id, u.z FROM t LEFT JOIN ({THREE}) u ON t.id = u.id + 1",
    "a union": f"{THREE} UNION ALL SELECT id, INTERVAL 1 HOUR FROM t",
    "except": f"{THREE} EXCEPT SELECT id, INTERVAL 1 DAY FROM t",
    "distinct": f"SELECT DISTINCT * FROM ({THREE})",
    "a CASE": "SELECT id, CASE WHEN k > 1 THEN INTERVAL 1 HOUR ELSE INTERVAL 3 DAY END AS z FROM t",
    "a count of days": "SELECT id, k * INTERVAL 1 DAY AS z FROM t",
    "timestamps": "SELECT id, b - a AS z FROM t",
    "a lag": f"SELECT id, lag(z) OVER (ORDER BY id) AS z FROM ({THREE})",
}


@pytest.mark.parametrize("source", SOURCES.values(), ids=SOURCES)
def test_the_text_of_an_interval_column_is_refused(source):
    for q in (
        f"SELECT id, CAST(z AS VARCHAR) AS r FROM ({source}) s",
        f"SELECT string_agg(z::VARCHAR, ',') AS r FROM ({source}) s",
        f"SELECT id FROM ({source}) s WHERE CAST(z AS VARCHAR) = '3 days'",
    ):
        with pytest.raises(UnsupportedError, match=REFUSED):
            sv.verify(q, tables={"t": SCHEMA})


@pytest.mark.parametrize("to", ["VARCHAR", "BIGINT", "INTEGER", "DOUBLE", "DECIMAL(38, 0)",
                                "TIMESTAMP", "DATE", "BOOLEAN"])  # fmt: skip
@pytest.mark.parametrize("value", ["INTERVAL 3 DAY", "k * INTERVAL 1 DAY", "b - a"])
def test_every_cast_of_an_interval_is_refused(value, to):
    """DuckDB has no cast of an interval to a number or a timestamp."""
    for cast in ("CAST", "TRY_CAST"):
        with pytest.raises(UnsupportedError, match=REFUSED):
            sv.verify(f"SELECT {cast}({value} AS {to}) AS r FROM t", tables={"t": SCHEMA})


@pytest.mark.parametrize("to", ["string", "int64", "float64", "decimal(38, 0)", "timestamp"])
@pytest.mark.parametrize(
    "value", [ibis.interval(days=3), T.k.as_interval("D"), T.b - T.a], ids=["constant", "n", "ts"]
)
def test_every_cast_of_an_interval_in_ibis_is_refused(value, to):
    column = T.select("id", z=value)
    for q in (T.select(r=value.cast(to)), column.select(r=_.z.cast(to))):
        with pytest.raises(UnsupportedError, match=REFUSED):
            sv.verify(q)
    with pytest.raises(UnsupportedError, match=REFUSED):
        sv.verify(column.select(r=_.z.try_cast(to)))


@pytest.mark.parametrize("to", ["string", "int64", "float64"])
@pytest.mark.parametrize(
    ("value", "refused"),
    [
        (ibis.interval(days=3), REFUSED),
        (T.k.as_interval("D"), REFUSED),
        (T.b - T.a, "collect of the time between two timestamps"),  # before the cast (#6744)
    ],
    ids=["constant", "n", "ts"],
)
def test_a_cast_of_a_list_of_intervals_is_refused(value, refused, to):
    column = T.select("id", z=value)
    one = column.agg(r=column.z.collect())
    by_id = column.group_by("id").agg(r=column.z.collect()).filter(_.id > 1)
    for lists in (one, by_id):
        for r in (_.r.cast(f"array<{to}>"), _.r.try_cast(f"array<{to}>")):
            with pytest.raises(UnsupportedError, match=refused):
                sv.verify(lists.select(r=r))


def test_another_unit_of_an_interval_is_refused():
    """Ibis writes `as_unit` as a cast to an integer: the hours were the microseconds."""
    with pytest.raises(UnsupportedError, match=REFUSED):
        sv.verify(T.select(r=T.a + T.k.as_interval("D").as_unit("h")))


NOON = dt.datetime(2024, 1, 1, 12)
ROWS = [
    {"id": 1, "k": 1, "a": NOON, "b": NOON + dt.timedelta(days=3)},
    {"id": 2, "k": None, "a": None, "b": NOON},
]


@pytest.mark.parametrize("rows", [ROWS, []], ids=["rows", "empty"])
@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_the_uses_of_an_interval_column_that_agree_still_run(engine, rows):
    con = sv.connect(engine)
    con.put("t", pa.Table.from_pylist(rows, schema=SCHEMA))
    sql = (
        "SELECT id, a + z AS later, z = INTERVAL 72 HOUR AS same, b - a > INTERVAL 1 DAY AS long"
        " FROM (SELECT *, INTERVAL 3 DAY AS z FROM t)"
    )
    got = sv.verify(sql, tables={"t": SCHEMA}).run(con, engine, unverified=True).to_pylist()
    assert (
        sorted(got, key=lambda r: r["id"])
        == [
            {"id": 1, "later": NOON + dt.timedelta(days=3), "same": True, "long": True},
            {"id": 2, "later": None, "same": True, "long": None},
        ][: len(rows)]
    )


@pytest.mark.parametrize("rows", [ROWS, []], ids=["rows", "empty"])
def test_what_the_refusal_names_gives_the_seconds(rows):
    con = sv.connect("duckdb")
    con.put("t", pa.Table.from_pylist(rows, schema=SCHEMA))
    sql = sv.verify("SELECT id, date_diff('second', a, b) AS s FROM t", tables={"t": SCHEMA})
    for r in (sql, sv.verify(T.select("id", s=T.b.delta(T.a, unit="second")))):
        out = r.run(con, "duckdb", unverified=True).to_pylist()
        assert {x["id"]: x["s"] for x in out} == ({1: 259200, 2: None} if rows else {})
