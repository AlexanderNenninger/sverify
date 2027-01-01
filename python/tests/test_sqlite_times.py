"""SQLite keeps a timestamp or a time of day as text and compares the text, so on the caller's own
SQLite connection a transform that has one is refused (#6982, ruling 686, amendment K)."""

import sqlite3
from datetime import UTC, date, datetime
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify.engine import keeps_times_as_text
from sverify.errors import UnsupportedError

NOON = ibis.timestamp("2024-01-01 12:00:00")
MIDNIGHT = ibis.timestamp("2024-01-01 00:00:00")
NOON_UTC = ibis.timestamp("2024-01-01 12:00:00+00:00")
HOUR = ibis.interval(hours=1)
#: Ibis adds an interval on SQLite 3.46 and later.
needs_shift = pytest.mark.skipif(
    sqlite3.sqlite_version_info < (3, 46), reason="Ibis needs SQLite 3.46 to add an interval"
)
REFUSED = "sqlite keeps a timestamp or a time of day as text"


def sqlite(type_, *rows):
    con = ibis.sqlite.connect()
    con.raw_sql(f"CREATE TABLE t (y {type_}, n INTEGER, d DATE, s TEXT)")
    for y in rows:
        con.con.execute("INSERT INTO t VALUES (?, 1, '2024-01-01', 'a')", (y,))
    return con.table("t")


def duckdb(type_, *rows):
    con = ibis.duckdb.connect()
    con.raw_sql(f"CREATE TABLE t (y {type_}, n INTEGER, d DATE, s TEXT)")
    for y in rows:
        con.con.execute("INSERT INTO t VALUES (?, 1, '2024-01-01', 'a')", [y])
    return con.table("t")


# The column's type, its values, the body, its postconditions and its preconditions. Before the
# refusal, each was proved and returned rows that broke a postcondition.
BROKEN: dict[str, Any] = {
    "T for a space": (
        "TIMESTAMP",
        ["2024-01-01T00:00:00"],
        lambda t: t.filter(t.y >= NOON).select("y"),
        [lambda t: t.y >= NOON],
    ),
    "no seconds": (
        "TIMESTAMP",
        ["2024-01-01 12:00", "2024-01-01 12:00:00"],
        lambda t: t.select("y"),
        [sv.unique("y")],
        [sv.unique("y")],
    ),
    "an hour added": (
        "TIMESTAMP",
        ["2024-01-01 11:00:00"],
        lambda t: t.select(z=t.y + HOUR).filter(_.z > NOON),
        [lambda t: t.z > NOON],
    ),
    "a date cast": (
        "DATE",
        ["2024-01-01"],
        lambda t: t.select(z=t.y.cast("timestamp")).filter(_.z > MIDNIGHT),
        [lambda t: t.z > MIDNIGHT],
    ),
    "a date against a timestamp": (
        "DATE",
        ["2024-01-01"],
        lambda t: t.filter(t.y < MIDNIGHT).select("y"),
        [lambda t: t.y < MIDNIGHT],
    ),
    "an offset": (
        "TIMESTAMPTZ",
        ["2024-01-01 13:00:00+05:00"],
        lambda t: t.filter(t.y >= NOON_UTC).select("y"),
        [lambda t: t.y >= NOON_UTC],
    ),
    "an aware datetime": (
        "TIMESTAMPTZ",
        [datetime(2024, 1, 1, 12, tzinfo=UTC)],
        lambda t: t.filter(t.y > NOON_UTC).select("y"),
        [lambda t: t.y > NOON_UTC],
    ),
    "a time without seconds": (
        "TIME",
        ["12:00", "12:00:00"],
        lambda t: t.select("y"),
        [sv.unique("y")],
        [sv.unique("y")],
    ),
    "a time with a fraction": (
        "TIME",
        ["12:00:00.0"],
        lambda t: t.filter(t.y > ibis.time("12:00:00")).select("y"),
        [lambda t: t.y > ibis.time("12:00:00")],
    ),
}


def transform(body, ensures, requires=(), **options):
    @sv.transform(ensures=ensures, requires=list(requires), **options)
    def go(t):
        return body(t)

    return go


@pytest.mark.filterwarnings("ignore:The default datetime adapter")
@pytest.mark.parametrize("check", [True, False])
@pytest.mark.parametrize("case", BROKEN)
def test_a_time_is_refused_on_sqlite(case, check):
    type_, rows, body, *conditions = BROKEN[case]
    with pytest.raises(UnsupportedError, match=REFUSED):
        transform(body, *conditions, check_requires=check)(sqlite(type_, *rows))


@pytest.mark.parametrize("case", [c for c, (_t, _r, _b, *cs) in BROKEN.items() if len(cs) == 1])
def test_duckdb_proves_it_and_keeps_the_condition(case):
    type_, rows, body, ensures = BROKEN[case]
    go = transform(body, ensures)
    out = go(duckdb(type_, *rows))
    assert go.report and go.report.verdict == "proved"
    assert out.filter(~ensures[0](out)).count().execute() == 0


def test_duckdb_refuses_two_texts_for_one_time():
    """It keeps the time, so the precondition on the data fails."""
    _type, rows, body, *conditions = BROKEN["no seconds"]
    with pytest.raises(sv.errors.PreconditionError):
        transform(body, *conditions)(duckdb("TIMESTAMP", *rows))


def test_a_table_that_ibis_wrote_is_refused():
    """Its `insert` writes a `T`, and its literals a space (IB-34)."""
    con = ibis.sqlite.connect()
    con.create_table("t", schema=ibis.schema({"y": "timestamp"}))
    con.insert("t", pa.table({"y": [datetime(2024, 1, 1)]}))
    with pytest.raises(UnsupportedError, match=f"{REFUSED}.* go reads y"):
        transform(lambda t: t.filter(t.y >= NOON), [lambda t: t.y >= NOON])(con.table("t"))


@pytest.mark.parametrize("rows", [[], [None], ["2024-01-01 12:00:00"]])
def test_the_type_decides_and_not_the_values(rows):
    with pytest.raises(UnsupportedError, match=REFUSED):
        transform(lambda t: t.select("y"), [])(sqlite("TIMESTAMP", *rows))


TIMES_IN_THE_BODY = {
    "a cast of text": lambda t: t.filter(t.s.cast("timestamp") > MIDNIGHT).select("n"),
    "a timestamp of numbers": lambda t: t.select(z=ibis.timestamp(t.n, 1, 1, 0, 0, 0)),
}
SQL_STEPS = [
    "SELECT n FROM t WHERE d < TIMESTAMP '2024-01-01 12:00:00'",
    "SELECT n FROM t WHERE d < CAST('2024-01-01' AS DATETIME)",
    "SELECT n FROM t WHERE d < TIMESTAMP '2024-01-01 00:00:00'",
    "SELECT n FROM t WHERE CAST(d AS TIMESTAMP) < '2024-01-02'",
    "SELECT n FROM t WHERE s::TIMESTAMP IS NULL",
    "SELECT n FROM t WHERE d + INTERVAL 1 HOUR > d",
    "SELECT n FROM t WHERE y IS NULL",
    "SELECT n FROM t WHERE TIME '12:00:00' > TIME '11:00:00'",
]


@pytest.mark.parametrize("body", TIMES_IN_THE_BODY)
def test_a_time_that_the_body_computes_is_refused(body):
    with pytest.raises(UnsupportedError, match=REFUSED):
        transform(TIMES_IN_THE_BODY[body], [])(sqlite("TEXT"))


def test_a_midnight_in_a_sql_step_is_refused():
    """Its plan compares dates. It was proved and returned the row of the day itself, as
    `2024-01-01` sorts before `2024-01-01 00:00:00`."""
    pytest.importorskip("sqlglot")
    query = "SELECT d FROM q WHERE d < TIMESTAMP '2024-01-01 00:00:00'"
    day = ibis.date("2024-01-01")
    go = transform(lambda t: sv.sql(query, tables={"q": t}), [lambda t: t.d < day])
    with pytest.raises(UnsupportedError, match=REFUSED):
        go(sqlite("TEXT", "a"))
    assert go(duckdb("TEXT", "a")).count().execute() == 0


def test_a_date_in_a_sql_step_runs():
    pytest.importorskip("sqlglot")
    query = "SELECT d FROM q WHERE d >= DATE '2024-01-01' AND n > 0"
    go = transform(lambda t: sv.sql(query, tables={"q": t}), [lambda t: t.d.notnull()])
    assert go(sqlite("TEXT", "a")).count().execute() == 1


@pytest.mark.parametrize(
    "where",
    [
        "s <> 'TIMESTAMP'",
        "s <> 'CAST(d AS TIMESTAMP)'",
        "s <> 'b' /* TIMESTAMP '2024-01-01 00:00:00' */",
    ],
)
def test_the_word_in_a_constant_of_a_sql_step_is_no_reason(where):
    """The check reads the types that the text names, and not its characters (ruling 686 K1)."""
    pytest.importorskip("sqlglot")
    query = f"SELECT d FROM q WHERE {where}"
    go = transform(lambda t: sv.sql(query, tables={"q": t}), [])
    assert go(sqlite("TEXT", "a")).count().execute() == 1


@pytest.mark.parametrize(
    "time",
    [
        "TIMESTAMP '2024-01-01 00:00:00'",
        "CAST('2024-01-01 00:00:00' AS TIMESTAMP)",
        "'2024-01-01 00:00:00'::timestamp",
    ],
)
def test_a_literal_and_a_cast_in_a_sql_step_are_refused(time):
    pytest.importorskip("sqlglot")
    query = f"SELECT d FROM q WHERE d < {time}"
    go = transform(lambda t: sv.sql(query, tables={"q": t}), [])
    with pytest.raises(UnsupportedError, match=REFUSED):
        go(sqlite("TEXT", "a"))


@pytest.mark.parametrize("query", SQL_STEPS)
def test_a_time_in_a_sql_step_is_refused(query):
    pytest.importorskip("sqlglot")
    go = transform(lambda t: sv.sql(query, tables={"t": t}), [])
    with pytest.raises(UnsupportedError, match=REFUSED):
        go(sqlite("TIMESTAMP"))


@pytest.mark.parametrize(
    "conditions",
    [
        {"ensures": [lambda t: t.d < ibis.timestamp("2024-01-02 00:00:00")]},
        {"ensures": [], "requires": [lambda t: t.d < ibis.timestamp("2024-01-02 00:00:00")]},
    ],
)
def test_a_time_that_only_a_condition_names_is_refused(conditions):
    go = transform(lambda t: t.select("d"), on_unproved="check", **conditions)
    with pytest.raises(UnsupportedError, match=REFUSED):
        go(sqlite("DATE", "2024-01-01"))


def test_a_time_in_an_argument_is_refused():
    """It failed with SQLite's own error before: the bound that sverify inferred was written as
    DuckDB's SQL."""
    t = sqlite("TIMESTAMP", "2024-01-01 11:00:00")
    go = transform(lambda t: t.filter(t.y > NOON), [lambda t: t.y > NOON])
    with pytest.raises(UnsupportedError, match=REFUSED):
        go(t.select(y=t.y + HOUR))


@pytest.mark.parametrize("check", [True, False])
@pytest.mark.parametrize("rows", [[], [None], ["2024-01-01 12:30:00"]])
@pytest.mark.parametrize(
    "argument",
    [
        lambda t: t.filter(t.y > NOON).select("n"),
        lambda t: t.select("n", z="y"),
        lambda t: t.filter(t.y.notnull()).drop("y"),
    ],
)
def test_a_time_that_an_argument_reads_is_refused(argument, rows, check):
    """Whatever the rows, and not with the advice to filter the text out, which each one is."""
    go = transform(lambda t: t.filter(t.n > 0), [lambda t: t.n > 0], check_requires=check)
    with pytest.raises(UnsupportedError, match=f"{REFUSED}.* reads y"):
        go(argument(sqlite("TIMESTAMP", *rows)))


def test_a_time_that_is_dropped_is_no_reason():
    t = sqlite("TIMESTAMP", "2024-01-01T00:00:00", None)
    go = transform(lambda t: t.filter(t.n > 0), [lambda t: t.n > 0])
    assert go(t.drop("y")).count().execute() == 2
    inside = transform(lambda t: t.drop("y").filter(_.n > 0), [lambda t: t.n > 0])
    assert inside(t).count().execute() == 2


def test_an_unused_time_and_other_types_run_as_before():
    t = sqlite("TIMESTAMP", "2024-01-01T00:00:00", None)
    go = transform(
        lambda t: t.filter(t.d >= ibis.date("2024-01-01")).select("n", "d", "s"),
        [lambda t: t.d >= ibis.date("2024-01-01")],
    )
    assert go(t).execute()["n"].tolist() == [1, 1]
    assert go.report and go.report.verdict == "proved"


@needs_shift
@pytest.mark.parametrize("rows", [[], [None], ["2024-01-01"]])
def test_a_day_added_to_a_date_in_an_argument_runs(rows):
    """sverify infers a bound on `y` for it, and SQLite has no `DATE '9999-01-01'`."""
    second = ibis.date("2024-01-02")
    go = transform(lambda t: t.filter(t.z >= second), [lambda t: t.z >= second])
    t = sqlite("DATE", *rows)
    found = go(t.select(z=t.y + ibis.interval(days=1))).to_pyarrow()["z"].to_pylist()
    assert found == [date(2024, 1, 2) for y in rows if y]


@needs_shift
@pytest.mark.filterwarnings("ignore")
def test_the_bound_it_infers_is_checked_on_sqlite():
    """SQLite gives NULL for the day after 9999-12-31, where the proof has an overflow."""
    go = transform(
        lambda t: t.select(z=t.y + ibis.interval(days=1)),
        [lambda t: t.z.notnull()],
        [lambda t: t.y.notnull()],
        on_inferred="warn",
    )
    with pytest.raises(sv.errors.PreconditionError, match="9999"):
        go(sqlite("DATE", "9999-12-31"))
    assert go(sqlite("DATE", "2024-01-01")).count().execute() == 1


def test_a_table_called_time_is_no_time():
    con = ibis.sqlite.connect()
    con.raw_sql("CREATE TABLE time (time INTEGER)")
    con.raw_sql("INSERT INTO time VALUES (1)")
    go = transform(lambda t: t.filter(t.time > 0), [lambda t: t.time > 0])
    assert go(con.table("time")).execute()["time"].tolist() == [1]


def test_the_backend_says_how_it_keeps_a_time():
    assert keeps_times_as_text(ibis.sqlite.connect())
    assert not keeps_times_as_text(ibis.duckdb.connect())
    pytest.importorskip("polars")
    assert not keeps_times_as_text(ibis.polars.connect())
