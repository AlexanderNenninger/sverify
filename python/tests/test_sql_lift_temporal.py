"""Dates, timestamps and intervals in DuckDB SQL through sverify's own lift
(`sverify.sql_lift`): the eval and round-trip checks, and the refusals."""

import datetime as dt_
import itertools
import json

import duckdb
import ibis
import pyarrow as pa
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from _sql_lift import SCHEMAS, TABLES
from sverify.engine import run_checker
from sverify.plan_json import Unsupported as Refused
from sverify_dev.lift import check
from sverify_duckdb.sql import lift_duckdb as lift

pytestmark = pytest.mark.backend("duckdb")

#: Months, and a DATE: from 2000-01 by default or the origin's month; a DATE
#: stays a DATE unless the origin is a timestamp. Their eval takes 20 to 50 s
#: in CI (#3558), so it is `slow`.
BUCKETS = [
    "SELECT time_bucket(INTERVAL 1 MONTH, placed) AS a,"
    " time_bucket(INTERVAL 5 MONTHS, placed) AS b,"
    " time_bucket(INTERVAL 3 MONTHS, placed, TIMESTAMP '2000-02-15 10:00:00') AS c,"
    " time_bucket(INTERVAL 1 YEAR, placed, DATE '1999-07-01') AS d FROM orders",
    "SELECT time_bucket(INTERVAL 2 MONTHS, day) AS a, time_bucket(INTERVAL 7 DAYS, day) AS b,"
    " time_bucket(INTERVAL 1 MONTH, day, TIMESTAMP '2000-01-02 12:00:00') AS c,"
    " time_bucket(INTERVAL 7 DAYS, day, DATE '2000-01-02') AS d,"
    " time_bucket(INTERVAL 7 DAYS, day, INTERVAL 1 DAY) AS e FROM orders",
]

#: Queries of the subset, each through the eval and round-trip checks.
QUERIES = [
    # A count of an interval (dbt's `dateadd`, dbt-real): days on a DATE are
    # its midnight, other units a TIMESTAMP, as DuckDB adds them.
    "SELECT id, day + qty * INTERVAL 1 DAY AS a, day - INTERVAL 1 DAY * id AS b,"
    " day + INTERVAL (id) DAY AS c, day + qty * INTERVAL 90 MINUTE AS d,"
    " 3 * INTERVAL 1 MONTH + day AS e FROM orders",
    "SELECT id, placed + qty * INTERVAL 1 HOUR AS a, placed - id * INTERVAL '1 day 2 hours' AS b,"
    " day + (placed - placed) AS c FROM orders",
    "SELECT id FROM orders WHERE placed > day + qty * INTERVAL 1 DAY",
    # `epoch_ms`: the epoch plus n milliseconds.
    "SELECT id, epoch_ms(id * 1000000000) AS a, epoch_ms(-qty) AS b,"
    " epoch_ms(1700000000123) AS c FROM orders",
    # `DATE ± INTEGER` adds days and is a DATE (#319); a constant count.
    "SELECT id, day + 3 AS a, day - 10 AS b, 2 + day AS c, DATE '2024-02-28' + 2 AS d,"
    " DATE '2024-03-01' - 1 AS e FROM orders",
    # #1991: strftime with a constant format, of a timestamp and of a date.
    "SELECT id, strftime(placed, '%Y-%m') AS ym, strftime(placed, '%Y-%m-%d %H:%M:%S') AS t,"
    " strftime(day, '%Y/%m/%d') AS d, strftime(placed, '%j %%') AS j FROM orders",
    # #347: time_bucket of a constant width of days or less, from the default origin, a constant
    # timestamp origin and the default plus an interval.
    "SELECT id, time_bucket(INTERVAL 15 MINUTES, placed) AS q, time_bucket(INTERVAL 2 DAYS, placed)"
    " AS d, time_bucket(INTERVAL 1 WEEK, placed) AS w FROM orders",
    "SELECT time_bucket(INTERVAL 2 DAYS, placed, INTERVAL 1 HOUR) AS a,"
    " time_bucket(INTERVAL 1 HOUR, placed, TIMESTAMP '1990-05-06 00:20:00') AS b FROM orders",
    *BUCKETS,
    "SELECT id FROM orders WHERE day >= DATE '2024-01-01' AND day < '2024-02-01'",
    "SELECT id, date_trunc('day', placed) AS d, date_trunc('week', placed) AS w,"
    " date_trunc('quarter', placed) AS q, date_trunc('hour', placed) AS h FROM orders",
    "SELECT id, placed + INTERVAL 1 DAY AS tomorrow, placed - INTERVAL '90' MINUTES AS before,"
    " INTERVAL 2 MONTHS + placed AS later FROM orders"
    " WHERE placed >= TIMESTAMP '2024-01-08' - INTERVAL 1 WEEK",
    "SELECT date_trunc('month', placed) AS m, count(*) AS n FROM orders GROUP BY 1 ORDER BY 1",
    # DuckDB's DATE ± INTERVAL and date_trunc of a DATE are TIMESTAMPs at
    # midnight: held as dates, compared exactly.
    "SELECT id FROM orders WHERE day <= DATE '2024-03-31' - INTERVAL 90 DAY",
    "SELECT id FROM orders WHERE day >= DATE '2023-12-31' AND day < DATE '2023-12-31'"
    " + INTERVAL 1 MONTH",
    "SELECT id FROM orders WHERE day + INTERVAL 1 MONTH > DATE '2024-02-15'",
    "SELECT DATE '2024-01-31' + INTERVAL 1 MONTH AS m, DATE '2024-01-01' + INTERVAL 1 HOUR AS h",
    "SELECT id FROM orders WHERE date_trunc('month', day) = DATE '2024-01-01'",
    "SELECT id, extract(year FROM day) AS y, extract(quarter FROM day) AS q, month(day) AS m,"
    " day(day) AS d, dayofweek(day) AS dw, dayofyear(day) AS dy, week(day) AS w FROM orders",
    "SELECT id, date_part('hour', placed) AS h, minute(placed) AS mi, second(placed) AS s,"
    " extract(dow FROM placed) AS dw FROM orders",
    "SELECT id, day - DATE '2024-01-01' AS since, datediff('day', DATE '2024-01-01', day) AS dd"
    " FROM orders",
    "SELECT extract(year FROM day) AS y, count(*) AS n FROM orders GROUP BY 1 ORDER BY 1",
    "SELECT id, placed + INTERVAL '1 month 2 days 3 hours' AS later FROM orders"
    " WHERE day >= ' 2024-01-01'",
    # A DATE as a TIMESTAMP is its midnight (#807): the cast, and where DuckDB
    # types a date's arithmetic or truncation as a TIMESTAMP.
    "SELECT id, CAST(day AS TIMESTAMP) AS t, date_trunc('day', day) AS d,"
    " date_trunc('month', day) AS m, day + INTERVAL 1 DAY AS n, day - INTERVAL 1 MONTH AS p,"
    " day + INTERVAL 1 HOUR AS h, day - INTERVAL '1 day 90 minutes' AS q FROM orders",
    "SELECT id FROM orders WHERE day < placed OR day >= TIMESTAMP '2024-02-01 12:00'",
    "SELECT max(date_trunc('month', day)) AS m, min(day + INTERVAL 1 DAY) AS n FROM orders",
    # An operand at midnight is the TIMESTAMP DuckDB types it (#4334, #4335): its time
    # parts are NULL where it is, and functions of it keep its type.
    "SELECT id, extract(hour FROM day + INTERVAL 1 DAY) AS h, minute(date_trunc('month', day))"
    " AS mi, second(day - INTERVAL 1 DAY) AS s FROM orders",
    "SELECT id, greatest(day + INTERVAL 1 DAY, day + INTERVAL 2 DAY) AS g,"
    " coalesce(day + INTERVAL 1 DAY, day) AS c, nullif(day + INTERVAL 1 DAY, day) AS n,"
    " lag(day + INTERVAL 1 DAY) OVER (ORDER BY id) AS l FROM orders",
    # date_diff in every unit (#809): the boundaries crossed, weeks from Monday.
    "SELECT id, date_diff('microsecond', placed, TIMESTAMP '2024-01-01') AS us,"
    " date_diff('millisecond', placed, TIMESTAMP '2024-01-01 00:00:00.0005') AS ms,"
    " date_diff('second', placed, day) AS s, date_diff('minute', placed, day) AS mi,"
    " date_diff('hour', day, placed) AS h, date_diff('day', placed, day) AS d,"
    " date_diff('week', placed, day) AS w, date_diff('month', DATE '2023-11-30', placed) AS mo,"
    " date_diff('quarter', placed, day) AS q, datediff('year', day, placed) AS y FROM orders",
    "SELECT id, date_diff('hour', day, DATE '2024-03-01') AS h, date_diff('weeks', day,"
    " DATE '2024-03-01') AS w, date_diff('mins', day, DATE '1969-12-31') AS m FROM orders",
    # epoch, a DOUBLE of seconds; parts and names (#809).
    "SELECT id, epoch(placed) AS e, extract(epoch FROM day) AS f, epoch_us(placed) AS u,"
    " date_part('epoch', placed) AS g FROM orders",
    "SELECT id, dayname(day) AS dn, monthname(placed) AS mn, isodow(day) AS i,"
    " isoyear(placed) AS y, extract(isoyear FROM day) AS z, last_day(day) AS l,"
    " last_day(placed) AS lp FROM orders",
    "SELECT id, make_date(2024, amount, 1) AS a, make_date(2023 + id // 3, 2, 28 + id // 4) AS b,"
    " make_date(2024, 2, 29) = DATE '2024-02-29' AS c FROM orders WHERE amount BETWEEN 1 AND 12",
    # TIMESTAMP - TIMESTAMP, an interval from columns, compared with a constant one and added
    # to a timestamp (#342): sessionization's `ts - lag(ts) > INTERVAL 30 MINUTE`.
    "SELECT id, placed - lag(placed) OVER (ORDER BY placed, id) > INTERVAL 30 MINUTE AS gap,"
    " placed - lag(placed) OVER (ORDER BY placed, id) <= INTERVAL '2 days' AS near FROM orders",
    "SELECT id FROM orders WHERE placed - TIMESTAMP '2024-01-01' > INTERVAL '5 minutes'"
    " AND TIMESTAMP '2024-03-01' - placed >= INTERVAL 1 DAY",
    "SELECT id, placed + (placed - TIMESTAMP '2024-01-01') AS twice,"
    " placed - (placed - TIMESTAMP '2024-01-01 12:00:00') AS noon FROM orders",
    # The last month of year 9999 (#4351, L68).
    "SELECT DATE '9999-12-20' + INTERVAL 5 DAY AS v",
    # `date_trunc` of a written DATE, which SQLGlot reads as `DateTrunc` (#4351, L56).
    "SELECT date_trunc('month', DATE '2024-03-05') AS m, date_trunc('year', CAST(day AS DATE))"
    " AS y FROM orders",
]


@pytest.mark.parametrize(
    "query", [pytest.param(q, marks=pytest.mark.slow) if q in BUCKETS else q for q in QUERIES]
)
def test_eval_and_round_trip(query):
    # A: DuckDB on the SQL, and Lean on the lifted plan. C: DuckDB on the
    # plan Lean writes back.
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize("query", [q for q in QUERIES if isinstance(q, str)])
def test_the_reference_lift_is_checked_too(query):
    plan = json.dumps(lift(query, SCHEMAS, "portable").plan)
    code, out, err = run_checker((), plan)
    assert code == 0, err or out


@pytest.mark.parametrize(
    ("query", "message"),
    [
        ("SELECT INTERVAL 2 DAYS AS x", "INTERVAL output column"),
        # TIMESTAMP - TIMESTAMP is an interval: no output column yet (#342).
        ("SELECT placed - placed AS d FROM orders", "INTERVAL output column"),
        ("SELECT qty * INTERVAL 1 DAY AS a FROM orders", "INTERVAL output column"),
        ("SELECT qty * INTERVAL 1 MONTH + day AS a FROM orders", "count of months"),
        ("SELECT price * INTERVAL 1 DAY + day AS a FROM orders", "multiplied by an integer"),
        ("SELECT to_timestamp(id) FROM orders", "TO_TIMESTAMP"),
        ("SELECT date_diff('decade', day, day) FROM orders", "datediff in decade"),
        # A unit built from a string and a column was read as its first part (#4598).
        (
            "SELECT date_diff('m' || customer, day, day) FROM orders",
            "date_diff in the unit 'm' \\|\\| orders.customer",
        ),
        ("SELECT dayname(customer) FROM orders", "not a date or a timestamp"),
        ("SELECT day + qty FROM orders", "not a constant"),
        ("SELECT 1 - day FROM orders", "not supported yet"),
        ("SELECT day + 9999999999 FROM orders", "date range"),
        ("SELECT make_date(2024, 2, 30) AS d", "DuckDB raises"),
        ("SELECT make_date(2024, price, 1) AS d FROM orders", "make_date of a float64"),
        ("SELECT placed + INTERVAL 'a while' FROM orders", "integers, each with a unit"),
        # #1991: DuckDB rejects %F and %T; the model's other directives are not read.
        ("SELECT strftime(placed, '%F') FROM orders", "%F is not supported"),
        ("SELECT strftime(placed, '%A') FROM orders", "%A is not supported"),
        ("SELECT strftime(placed, customer) FROM orders", "constant format"),
        ("SELECT time_bucket(INTERVAL '1 month 1 day', placed) FROM orders", "constant width"),
        (
            "SELECT time_bucket(INTERVAL 1 MONTH, placed, INTERVAL 1 DAY) FROM orders",
            "constant origin",
        ),
        ("SELECT time_bucket(INTERVAL 12 HOURS, day) FROM orders", "whole days or months"),
        ("SELECT time_bucket(INTERVAL 1 DAY, placed, placed) FROM orders", "not supported yet"),
        # DuckDB 2.0.0 has no date_bin; SQLGlot reads it as time_bucket's node.
        ("SELECT date_bin(INTERVAL 1 DAY, placed, placed) FROM orders", "no function date_bin"),
        # `ago` negates; SQLGlot drops it from one unit (#626, SG-8).
        ("SELECT placed + INTERVAL '1 day ago' AS p FROM orders", "ago"),
        ("SELECT placed + INTERVAL '-3 microseconds ago' AS p FROM orders", "ago"),
        ("SELECT placed + INTERVAL '1 day 2 hours ago' AS p FROM orders", "ago"),
        # A unit read from a column (#4351, L29, L30).
        ("SELECT date_diff(o.customer, day, day + 1) AS n FROM orders o", "must be a string"),
        ("SELECT date_trunc(customer, day) AS n FROM orders", "must be a string"),
        # Text Python's fromisoformat reads and DuckDB rejects (#4599).
        ("SELECT TIMESTAMP '2024-01-01x10:00:00' AS t", "cannot read '2024-01-01x10:00:00'"),
        ("SELECT CAST('2024-01-01 10' AS TIMESTAMP) AS t", "cannot read '2024-01-01 10'"),
        ("SELECT CAST('20240101' AS DATE) AS t", "cannot read '20240101'"),
        ("SELECT CAST('2024-W01-1' AS DATE) AS t", "cannot read '2024-W01-1'"),
        # An offset after a bare date, which `fromisoformat` reads as an hour.
        ("SELECT TIMESTAMP '2024-01-01+05' AS t", r"cannot read '2024-01-01\+05'"),
        ("SELECT CAST('2024-01-01Z' AS TIMESTAMP) AS t", "cannot read '2024-01-01Z'"),
        ("SELECT DATE '9999-12-20' + INTERVAL 20 DAY AS v", "years 1 to 9999"),
        # A month offset of a fixed width (#4351, L28).
        (
            "SELECT time_bucket(INTERVAL 2 DAY, placed, INTERVAL '1 month') FROM orders",
            "constant origin",
        ),
    ],
)
def test_refusals_say_what(query, message):
    with pytest.raises(Refused, match=message):
        lift(query, SCHEMAS)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT LEAST(DATE '1992-01-01', DATE '1994-02-02', DATE '1991-01-01') AS x",
        "SELECT LEAST(DATE '1992-01-01', NULL, DATE '1991-01-01') AS x",
        "SELECT GREATEST(TIMESTAMP '1992-01-01 13:45:21.890123', TIMESTAMP '1991-01-01 01:23:45')"
        " AS x",
        "SELECT id, GREATEST(day, DATE '2024-01-15') AS d, LEAST(placed, TIMESTAMP"
        " '2024-01-02 00:00:00') AS t FROM orders",
    ],
)
def test_greatest_and_least_keep_dates_and_timestamps(query):
    # #381: of constants alone, the written plan held the dates' and
    # timestamps' integer codes, and DuckDB gave 7670 for 1991-01-01.
    result = check(query, TABLES)
    assert result.ok, f"{result.stage}: {result.detail}"


def test_greatest_and_least_of_times_run_on_polars_as_on_duckdb():
    import datetime as dt

    import ibis
    import pyarrow as pa

    from sverify.engine import connect, put_table, run_plan, written_plan

    table = pa.table(
        {
            "d": pa.array([dt.date(1992, 1, 1), None, dt.date(1980, 5, 5)], pa.date32()),
            "ts": pa.array([dt.datetime(1992, 1, 1, 13, 45), None, dt.datetime(2001, 1, 1)]),
            "tm": pa.array([dt.time(13, 45), None, dt.time(1, 2)], pa.time64("us")),
            "tn": pa.array([dt.time(2, 0), dt.time(3, 0), None], pa.time64("us")),
        }
    )
    con = connect()
    put_table(con, "t", table)
    sql = (
        "SELECT LEAST(DATE '1992-01-01', DATE '1991-01-01') AS c, GREATEST(d, DATE '1985-01-01')"
        " AS d, LEAST(ts, TIMESTAMP '1995-01-01 00:00:00') AS ts, GREATEST(tm, tn) AS tm FROM t"
    )
    plan = written_plan(json.dumps(lift(sql, {"t": ibis.Schema.from_pyarrow(table.schema)}).plan))
    assert run_plan(con, plan, "polars").to_pylist() == run_plan(con, plan, "duckdb").to_pylist()


#: A table with TIME columns (#386).
TIMES = {
    "t": pa.table(
        {
            "tm": pa.array(
                [dt_.time(4), dt_.time(6, 30, 1, 5), None, dt_.time(23, 59, 59, 999999)],
                pa.time64("us"),
            ),
            "tn": pa.array([dt_.time(1), dt_.time(7), dt_.time(2), None], pa.time64("us")),
        }
    )
}


@pytest.mark.parametrize(
    "query",
    [
        "SELECT TIME '13:45:21' AS x",
        "SELECT CAST('13:45:21' AS TIME) AS x",
        "SELECT TIME '1:02' AS x, TIME ' 13:45:21.5 ' AS y, TIME '00:00:00.000001' AS z",
        "SELECT LEAST(tm, TIME '05:00:00') AS x FROM t",
        "SELECT tm FROM t WHERE tm > TIME '05:00:00'",
        "SELECT tm FROM t WHERE tm > '05:00' AND tm <= '23:59:59.999999'",
        "SELECT GREATEST(tm, tn) AS x FROM t",
    ],
)
def test_time_constants(query):
    # #386: a TIME constant is a `precisionTime` literal, in microseconds
    # since midnight; Lean has no cast of a string to a time of day.
    result = check(query, TIMES)
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize(
    "query",
    [
        "SELECT tm + INTERVAL 1 HOUR AS x, tm - INTERVAL 1 HOUR AS y FROM t",
        "SELECT INTERVAL '90 minutes' + tm AS x, tm + INTERVAL '-49 hours' AS y FROM t",
        "SELECT tm + INTERVAL 1 MICROSECOND AS x, tm - INTERVAL 25 HOUR AS y FROM t",
        # DuckDB drops the days and months of the interval.
        "SELECT tm + INTERVAL '1 month 2 days 3 hours' AS x FROM t",
        "SELECT TIME '23:30' + INTERVAL 1 HOUR AS x",
        "SELECT tm FROM t WHERE tm + INTERVAL 1 HOUR < TIME '05:00'",
    ],
)
def test_time_plus_interval_wraps_around_midnight(query):
    # #507: TIME ± INTERVAL wraps around midnight (`duckdb-time-plus-interval`).
    result = check(query, TIMES)
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize(
    ("query", "message"),
    [
        # DuckDB raises on these.
        ("SELECT TIME '25:00:00' AS x", "out of range"),
        ("SELECT TIME '13' AS x", "HH:MM:SS"),
        # DuckDB reads these, as values the model has no literal for.
        ("SELECT TIME '24:00:00' AS x", "out of range"),
        ("SELECT TIME '13:45:21+02' AS x", "HH:MM:SS"),
        # DuckDB negates the interval of TIME - INTERVAL, which overflows here (#507).
        (
            "SELECT TIME '12:00:00' - INTERVAL '-4611686018427387904 microseconds"
            " -4611686018427387904 microseconds' AS x",
            "DuckDB raises",
        ),
    ],
)
def test_time_constants_outside_the_model_are_refused(query, message):
    with pytest.raises(Refused, match=message):
        lift(query, {})


#: Timestamps from 1900 to 2100, in microseconds since 1970-01-01.
_US = st.integers(-2_208_988_800_000_000, 4_102_444_800_000_000)


@settings(max_examples=40, deadline=None)
@given(rows=st.lists(st.tuples(st.one_of(st.none(), _US), _US), max_size=8))
def test_date_diff_and_epoch_on_random_timestamps(rows):
    # Boundaries crossed, flooring before 1970 too; epoch as a double (#809).
    t = pa.table(
        {"a": pa.array([a for a, _ in rows], pa.timestamp("us")),
         "b": pa.array([b for _, b in rows], pa.timestamp("us"))}
    )  # fmt: skip
    units = ("microsecond", "millisecond", "second", "minute", "hour", "day", "week", "month",
             "quarter", "year")  # fmt: skip
    cols = ", ".join(f"date_diff('{u}', a, b) AS {u}" for u in units)
    query = f"SELECT {cols}, epoch(a) AS e, CAST(CAST(b AS DATE) AS TIMESTAMP) AS d FROM t"
    result = check(query, {"t": t})
    assert result.ok, f"{result.stage}: {result.detail}"


@settings(max_examples=30, deadline=None)
@given(rows=st.lists(st.tuples(st.integers(1, 9999), st.integers(1, 12), st.integers(1, 28)),
                     max_size=6))  # fmt: skip
def test_make_date_on_random_dates(rows):
    # H. Hinnant's days_from_civil, as DuckDB's (#809).
    t = pa.table({k: pa.array([r[i] for r in rows], pa.int64()) for i, k in enumerate("ymd")})
    result = check("SELECT make_date(y, m, d) AS x, isoyear(make_date(y, m, d)) AS i FROM t",
                   {"t": t})  # fmt: skip
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT make_date(2024, amount, 1) AS d FROM orders",
        "SELECT make_date(2024, 2, amount + 26) AS d FROM orders",
    ],
)
def test_make_date_outside_the_calendar_raises(sql):
    """DuckDB raises for a month or day outside the calendar; `verify`
    reports it unless `requires` bounds them."""
    import sverify as sv

    report = sv.verify(sql, tables=SCHEMAS, counterexamples=0, on_inferred="off")
    assert report.errors, report


@pytest.mark.parametrize(
    # Every unit the lift reads (`_TRUNC_UNITS`).
    "unit", ["second", "minute", "hour", "day", "week", "month", "quarter", "year"],
)  # fmt: skip
def test_date_trunc_of_a_date_cast_to_a_timestamp_is_a_timestamp(unit):
    """`date_trunc(unit, CAST(d AS TIMESTAMP))` truncates the timestamp: the parser read it
    as `date_trunc` of the date, a DATE where the plan states a TIMESTAMP, and refused the
    units below a day (#2675)."""
    result = check(
        f"SELECT id, date_trunc('{unit}', CAST(day AS TIMESTAMP)) AS r FROM orders", TABLES
    )
    assert result.ok, f"{result.stage}: {result.detail}"


@pytest.mark.parametrize(
    "part", ["year", "quarter", "month", "week", "day", "dow", "isodow", "doy", "hour", "minute",
             "second", "millisecond", "microsecond"],
)  # fmt: skip
def test_date_part_of_a_date_cast_to_a_timestamp(part):
    """`date_part` of a date's midnight, every part, as DuckDB computes it (#2675)."""
    result = check(
        f"SELECT id, date_part('{part}', CAST(day AS TIMESTAMP)) AS r FROM orders", TABLES
    )
    assert result.ok, f"{result.stage}: {result.detail}"


def test_a_whole_day_timestamp_minus_a_date_names_its_issue():
    with pytest.raises(Refused, match="TIMESTAMP minus a DATE"):
        lift("SELECT (day + INTERVAL 1 DAY) - day AS d FROM orders", SCHEMAS)


@pytest.mark.parametrize(
    "query",
    [
        "SELECT a - b > INTERVAL 1 MINUTE AS g FROM t",
        "SELECT c + (a - b) AS x FROM t",
        "SELECT a + (c - c) AS x FROM t",
        "SELECT m - m > INTERVAL 1 SECOND AS g FROM t",
    ],
)
def test_an_interval_from_columns_needs_microsecond_timestamps(query):
    """DuckDB's difference of `TIMESTAMP_NS` truncates to microseconds, and the model
    holds it as microseconds: other precisions are refused (#323)."""
    schemas = {
        "t": ibis.schema(
            {"a": "timestamp(9)", "b": "timestamp(9)", "c": "timestamp(6)", "m": "timestamp(3)"}
        )
    }
    with pytest.raises(Refused, match="only microsecond timestamps"):
        lift(query, schemas)


@pytest.mark.parametrize("engine", ["duckdb", "spark"])
def test_the_time_guards_overflow_only_where_the_reference_does(engine, request):
    """#4492: a bucket whose width is near 2^63 µs adds the width to a
    negative remainder only (Y35); a NULL timestamp minus the least interval
    is NULL (Y36)."""
    import datetime as dt

    from sverify.engine import connect, run_plan, substrait_json, written_plan

    target = request.getfixturevalue("spark") if engine == "spark" else engine
    con = connect()
    one = dt.datetime(1970, 1, 1, 0, 0, 0, 1)
    con.create("u", ibis.schema({"i": "int64", "ts": "timestamp"}), [(0, one), (1, None)])

    def rows(sql):
        plan = written_plan(substrait_json(con, sql))
        return sorted(tuple(r.values()) for r in run_plan(con, plan, target).to_pylist())

    width = "INTERVAL '9223372036854775807' MICROSECOND"
    bucket = f"SELECT i, time_bucket({width}, ts, TIMESTAMP '1970-01-01') AS b FROM u"
    assert rows(bucket) == [(0, dt.datetime(1970, 1, 1)), (1, None)]
    least = "SELECT i, ts - INTERVAL '-9223372036854775808' MICROSECOND AS m FROM u WHERE i = 1"
    assert rows(least) == [(1, None)]


@pytest.mark.parametrize("test", ["d = {}", "d < {}", "d IN ({})", "d BETWEEN {} AND {}"])
def test_a_date_against_a_zoned_constant_is_refused(test):
    """#4351: DuckDB takes the DATE's midnight in the session's time zone, so
    a constant at midnight UTC is no date. Without a zone it is one."""
    schemas = {"t": ibis.schema({"d": "date"})}
    query = "SELECT " + test + " AS v FROM t"
    zoned = "TIMESTAMPTZ '2024-01-01 00:00:00+00'"
    with pytest.raises(Refused, match="session time zone"):
        lift(query.format(zoned, zoned), schemas)
    plain = "TIMESTAMP '2024-01-01 00:00:00'"
    lift(query.format(plain, plain), schemas)


def test_between_reads_the_mixes_of_text_and_dates_that_duckdb_binds() -> None:
    """DuckDB types the operand with the lower bound first, so two texts are
    VARCHAR, which it refuses beside a date or a time (#5461)."""
    con = duckdb.connect()
    con.execute("CREATE TABLE t (d DATE, ts TIMESTAMP, tm TIME)")
    schema = {"t": ibis.schema({"d": "date", "ts": "timestamp(6)", "tm": "time"})}
    refused = 0
    for column, text in (("d", "'2024-02-29'"), ("ts", "'2024-02-29'"), ("tm", "'01:00:00'")):
        for x, low, high in itertools.product((column, text, "NULL"), repeat=3):
            query = f"SELECT {x} BETWEEN {low} AND {high} AS r FROM t"
            try:
                con.execute(f"EXPLAIN {query}")
            except duckdb.BinderException:
                refused += 1
                with pytest.raises(Refused, match="mixes text with a .*, which DuckDB refuses"):
                    lift(query, schema)
            else:
                lift(query, schema)
    assert refused == 9
