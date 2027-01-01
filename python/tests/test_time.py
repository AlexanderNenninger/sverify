"""`date_part` and `date_trunc`.

* Lean's semantics (`core/Sverify/Core/Time.lean`) agrees with DuckDB, also for
  timestamps before 1970 and at the ends of the reference's timestamps,
  0001-01-01 to 9999-12-31 (D32).
* `date_part` and truncating to a week, month, quarter or year outside that
  range are reported as errors.
* Polars and DuckDB, which run the plan Lean writes, agree with Lean, and
  raise outside the range.
* Contracts use that years and truncations grow with the timestamp.
* Dates: adding days and months (clamped to the end of a shorter month),
  parts and truncation give Lean's rows on Polars and DuckDB, and fail
  outside the reference's dates; Ibis's date operations agree with
  Python's calendar.
* Times of day (`CAST(ts AS TIME)`, clock parts) and `strftime` (chrono's
  formats) give Lean's rows on Polars and DuckDB within the reference's
  timestamps, Lean's agree with Python's calendar, and they fail outside
  them.
* Time-based windows mean what Polars' `rolling_sum_by` and
  `group_by_dynamic` compute.
"""

import json
import re
from datetime import date, datetime, timedelta

import duckdb
import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _repo import ROOT, needs_repo
from sverify._lean_eval import inline_tables, lean_values
from sverify._plan_read import TS_COUNT_MAX, TS_MAX, TS_MIN
from sverify.engine import (
    connect,
    put_table,
    run_checker,
    run_plan,
    substrait_json,
    written_plan,
)
from sverify.errors import UnsupportedError
from sverify.ibis_substrait import Unsupported, to_substrait, to_substrait_json
from sverify.plan_json import Unsupported as LiftRefused
from sverify.testing import LeanRaised, canonical, duckdb_sql
from sverify_duckdb import engine as duckdb_engine
from sverify_polars import engine as polars_engine

MIN, MAX = -(2**63), 2**63 - 1
#: The nanosecond range, which is inside the reference's timestamps.
NS_MIN, NS_MAX = -9223372036854775, 9223372036854775
DAY = 86_400_000_000

PARTS = [
    "year",
    "quarter",
    "month",
    "week",
    "day",
    "hour",
    "minute",
    "second",
    "millisecond",
    "microsecond",
    "dow",
    "doy",
]
UNITS = [
    "microsecond",
    "millisecond",
    "second",
    "minute",
    "hour",
    "day",
    "week",
    "month",
    "quarter",
    "year",
]


def micros(out: pa.Table) -> list[tuple]:
    """Rows, with timestamps as microseconds (Python's datetime stops at 9999)."""
    columns = [c.cast(pa.int64()) if pa.types.is_timestamp(c.type) else c for c in out.columns]
    return [tuple(x.values()) for x in pa.table(columns, names=out.column_names).to_pylist()]


#: DuckDB's timestamps: `MAX` is its infinity, and it starts in 290309 BC.
DUCKDB_MIN = -9223372022400000000


def engines(sql: str, values: list[int | None]) -> dict[str, list[tuple]]:
    """Rows from Polars and DuckDB (on the timestamps DuckDB has)."""
    con = connect()
    put_table(con, "r", pa.table({"ts": pa.array(values, pa.timestamp("us"))}))
    plan = written_plan(substrait_json(con, sql, semantics="duckdb"))
    out = {"polars": micros(run_plan(con, plan, "polars"))}
    if all(v is None or DUCKDB_MIN <= v < MAX for v in values):
        out["duckdb"] = micros(run_plan(con, plan, "duckdb"))
    return out


def lean_and_duckdb(sql: str, values: list[int | None]) -> tuple[list, list]:
    """Rows from both; timestamps as microseconds."""
    con = connect()
    put_table(con, "r", pa.table({"ts": pa.array(values, pa.timestamp("us"))}))
    out = duckdb_sql(con, sql)
    columns = [c.cast(pa.int64()) if pa.types.is_timestamp(c.type) else c for c in out.columns]
    out = pa.table(columns, names=out.column_names)
    expected = [tuple(x.values()) for x in out.to_pylist()]
    plan = inline_tables(
        json.loads(substrait_json(con, sql, semantics="duckdb")), {"r": [(v,) for v in values]}
    )
    return lean_values(json.dumps(plan)), expected


edges = st.sampled_from(
    [
        0,
        -1,
        1,
        MIN,
        MAX,
        TS_MIN - 1,
        TS_MIN,
        TS_MAX,
        TS_MAX + 1,
        NS_MIN,
        NS_MAX,
        951782400000005,
        -62135596800000000,
        1700000000123456,
    ]
)
#: Timestamps a source can hold: the reference's 0001 to 9999 (D32); a read of
#: one outside fails (`test_timestamps_outside_the_range_fail_the_read`).
anywhere = st.one_of(
    edges.filter(lambda v: TS_MIN <= v <= TS_MAX),
    st.integers(TS_MIN, TS_MAX),
    st.integers(-400 * 365 * DAY, 400 * 365 * DAY),
)


@settings(max_examples=40, deadline=None)
@given(values=st.lists(st.one_of(st.none(), anywhere), max_size=8))
def test_date_part_matches_duckdb(values):
    # Outside the reference's timestamps, Lean reports an overflow
    # (`test_times_outside_the_range_fail`); DuckDB computes there.
    values = [v for v in values if v is None or TS_MIN <= v <= TS_MAX]
    sql = "SELECT " + ", ".join(f"date_part('{p}', ts) AS {p}" for p in PARTS) + " FROM r"
    got, expected = lean_and_duckdb(sql, values)
    assert canonical(got) == canonical(expected)
    for engine, rows in engines(sql, values).items():
        assert canonical(rows) == canonical(expected), engine


#: The units below a second, which the lift refuses in `date_trunc` (#3636).
SUBSECOND = ("microsecond", "millisecond")


@pytest.mark.parametrize("unit", SUBSECOND)
def test_date_trunc_below_a_second_is_refused(unit):
    con = connect()
    put_table(con, "r", pa.table({"ts": pa.array([0], pa.timestamp("us"))}))
    with pytest.raises(LiftRefused, match=f"date_trunc to {unit.upper()} is not supported"):
        substrait_json(con, f"SELECT date_trunc('{unit}', ts) AS x FROM r", semantics="duckdb")


@pytest.mark.slow
@pytest.mark.parametrize("unit", [u for u in UNITS if u not in SUBSECOND])
@settings(
    max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(values=st.lists(st.one_of(st.none(), anywhere), max_size=8))
def test_date_trunc_matches_duckdb_where_no_issue(unit, values):
    sql = f"SELECT date_trunc('{unit}', ts) AS x FROM r"
    # Only where there is no issue.
    # DuckDB reads ±(2⁶³ - 1) as the timestamps ±infinity, which it does not
    # truncate.
    calendar = unit in ("week", "month", "quarter", "year")
    lo, hi = (TS_MIN, TS_MAX) if calendar else (MIN + DAY, MAX - 1)
    values = [v for v in values if v is None or lo <= v <= hi]
    got, expected = lean_and_duckdb(sql, values)
    assert canonical(got) == canonical(expected)
    for engine, rows in engines(sql, values).items():
        assert canonical(rows) == canonical(expected), engine


#: D32's probe points, each at 23:59:59.999999: the ends of the reference's
#: timestamps, leap days (1900 is not a leap year), and both sides of the
#: Gregorian switch, which the proleptic calendar does not skip. The facts
#: `<engine>-calendar-range` record the same rows on DuckDB, Polars and Spark.
D32_POINTS: dict[str, int | None] = {
    "0001-01-01": -62135510400000001,
    "0004-02-29": -62035804800000001,
    "1582-10-04": -12220156800000001,
    "1582-10-15": -12219206400000001,
    "1600-02-29": -11670912000000001,
    "1900-02-28": -2203891200000001,
    "1900-03-01": -2203804800000001,
    "2000-02-29": 951868799999999,
    "9999-12-31": 253402300799999999,
}


def test_d32_probe_points():
    """At D32's probe points, Lean, DuckDB and Polars give the same calendar
    parts and truncations: 0001-01-01 is a Monday, its own week; the week of
    9999-12-31 starts 9999-12-27, in ISO week 52."""
    values = list(D32_POINTS.values())
    sql = (
        "SELECT "
        + ", ".join(f"date_trunc('{u}', ts) AS t_{u}" for u in ("week", "month", "quarter", "year"))
        + ", "
        + ", ".join(
            f"date_part('{p}', ts) AS {p}"
            for p in ("year", "quarter", "month", "week", "day", "dow", "doy")
        )
        + " FROM r"
    )
    got, expected = lean_and_duckdb(sql, values)
    assert canonical(got) == canonical(expected)
    for engine, rows in engines(sql, values).items():
        assert canonical(rows) == canonical(expected), engine
    days = 86_400_000_000
    first, last = got[0], got[-1]
    assert first[:4] == (TS_MIN,) * 4 and first[4:] == (1, 1, 1, 1, 1, 1, 1)
    assert last[0] == TS_MAX + 1 - 5 * days and last[4:] == (9999, 4, 12, 52, 31, 5, 365)


@pytest.mark.parametrize("ts", [TS_MAX + 1, TS_MIN - 1, MIN])
def test_timestamps_outside_the_range_fail_the_read(ts):
    """A TIMESTAMP of the reference lies in 0001 to 9999 by its type (D32):
    a source value outside it fails the read, naming the column."""
    con = connect()
    with pytest.raises(
        UnsupportedError, match=r"ts holds timestamps outside 0001–9999 \(1, e\.g\. "
    ):
        put_table(con, "r", pa.table({"ts": pa.array([ts, 0], pa.timestamp("us"))}))
    with pytest.raises(UnsupportedError, match=r"d holds dates outside 0001–9999 \(2, e\.g\. "):
        put_table(
            con,
            "r",
            pa.table({"d": pa.array([DAY_MAX + 1, DAY_MIN - 1, 0], pa.int32()).cast(pa.date32())}),
        )


def test_a_scan_outside_the_range_fails_the_read(tmp_path):
    """A table read where it lies (`Scan`): its Parquet statistics discharge
    the range where they cover it, and one range predicate decides it
    otherwise (D32)."""
    import pyarrow.parquet as pq

    from sverify._scan import Scan

    ok, bad = tmp_path / "ok.parquet", tmp_path / "bad.parquet"
    schema = pa.schema([("d", pa.date32())])
    pq.write_table(pa.table({"d": pa.array([0, DAY_MAX], pa.int32()).cast(pa.date32())}), ok)
    pq.write_table(pa.table({"d": pa.array([0, DAY_MAX + 1], pa.int32()).cast(pa.date32())}), bad)
    con = connect()
    con.put("ok", Scan(files=(str(ok),), schema=schema))
    assert con.rows("ok") == [(date(1970, 1, 1),), (date(9999, 12, 31),)]
    with pytest.raises(
        UnsupportedError, match=r"d holds dates outside 0001–9999 \(1, e\.g\. 10000-01-01\)"
    ):
        con.put("bad", Scan(files=(str(bad),), schema=schema))
    assert "bad" not in con._tables


def test_a_scan_with_a_nested_date_outside_the_range_is_refused(tmp_path):
    """A list's or struct's dates in a table read where it lies: the checker
    takes them in range by their type (`typeEnv`), and no engine checks
    nested values at its read, so the Parquet statistics must show the range
    (#4475). Before, `t.l[0].year()` proved `<= 9999` and the run gave 10000."""
    import pyarrow.parquet as pq

    from sverify._scan import Scan

    def nested(days: list[int]) -> pa.Table:
        d = pa.array(days, pa.int32()).cast(pa.date32())
        return pa.table(
            {
                "l": pa.array([[x] for x in days], pa.list_(pa.int32())).cast(
                    pa.list_(pa.date32())
                ),
                "s": pa.StructArray.from_arrays([d], ["at"]),
            }
        )

    ok, bad = tmp_path / "ok.parquet", tmp_path / "bad.parquet"
    pq.write_table(nested([0, DAY_MAX]), ok)
    pq.write_table(nested([0, DAY_MAX + 1]), bad)
    con = connect()
    con.put("ok", Scan(files=(str(ok),), schema=nested([0]).schema))
    assert con.rows("ok")[1][0] == [date(9999, 12, 31)]
    with pytest.raises(UnsupportedError, match=r"has dates, timestamps or .* inside l, s"):
        con.put("bad", Scan(files=(str(bad),), schema=nested([0]).schema))
    assert "bad" not in con._tables


def test_a_refused_replacement_keeps_the_table_it_would_replace(tmp_path):
    """`put` refuses a table out of the calendar whether it reads the rows
    (Arrow) or the engine does (a `Scan`), and the table already under that
    name stays as it was (#4502, Z36)."""
    import pyarrow.parquet as pq

    from sverify._scan import Scan

    bad = tmp_path / "bad.parquet"
    pq.write_table(pa.table({"d": pa.array([DAY_MAX + 1], pa.int32()).cast(pa.date32())}), bad)
    con = connect()
    kept = pa.table({"d": pa.array([0], pa.int32()).cast(pa.date32())})
    con.put("t", kept)
    with pytest.raises(UnsupportedError, match="outside 0001–9999"):
        con.put("t", pa.table({"d": pa.array([DAY_MAX + 1], pa.int32()).cast(pa.date32())}))
    assert con.rows("t") == [(date(1970, 1, 1),)]
    with pytest.raises(UnsupportedError, match="outside 0001–9999"):
        con.put("t", Scan(files=(str(bad),), schema=kept.schema))
    assert con.rows("t") == [(date(1970, 1, 1),)]


def test_calendar_truncation_of_a_computed_timestamp_outside_the_range_fails():
    """`Issue.overflow`: a computed timestamp past 9999-12-31 raises when it
    is truncated (D32); a column read is in range by its type."""
    sql = "SELECT date_trunc('month', ts + INTERVAL 2 DAY) AS x FROM r"
    with pytest.raises(polars_engine.Overflow):
        engines(sql, [TS_MAX - DAY])


T = ibis.table({"ts": "timestamp", "n": "int64"}, name="t")


def kinds(expr) -> tuple[list[str], list[str]]:
    """What Lean reports, without the bounds `verify` would infer (#244)."""
    r = sv.verify(expr, on_inferred="off")
    return [i.kind for i in r.errors], [i.kind for i in r.issues if not i.error]


SINCE_2000 = T.ts.between(datetime(2000, 1, 1), datetime(2100, 1, 1))


@pytest.mark.parametrize(
    ("label", "expr", "errs", "warns"),
    [
        # A column read lies in 0001 to 9999 by its type (D32).
        ("year, column read", T.select(y=T.ts.year()), [], []),
        ("year, bounded", T.filter(SINCE_2000).select(y=T.ts.year()), [], []),
        ("hour, column read", T.select(h=T.ts.truncate("h")), [], []),
        ("hour, bounded", T.filter(SINCE_2000).select(h=T.ts.truncate("h")), [], []),
        ("month, column read", T.select(m=T.ts.truncate("M")), [], []),
        # A computed timestamp may leave it, so truncating it may raise.
        (
            "month, computed",
            T.select(m=(T.ts + ibis.interval(days=1)).truncate("M")),
            ["overflow"],
            [],
        ),
        ("month, bounded", T.filter(SINCE_2000).select(m=T.ts.truncate("M")), [], []),
        ("week, bounded", T.filter(SINCE_2000).select(w=T.ts.truncate("W")), [], []),
    ],
)
def test_runtime_issues(label, expr, errs, warns):
    assert kinds(expr) == (errs, warns), label


# An integer count of seconds, milliseconds or microseconds is a timestamp of
# the reference only inside 0001 to 9999 (D32, #1947): the cast reaches the
# range check once the count is in microseconds.
_COUNTS = [("s", 1_000_000), ("ms", 1_000), ("us", 1)]


@pytest.mark.parametrize(("unit", "per"), _COUNTS)
def test_a_count_past_year_9999_is_reported(unit, per):
    expr = T.select(t=T.n.as_timestamp(unit))
    assert kinds(expr) == (["overflow"], [])
    # Bounded so that the count in microseconds fits 64 bits: only the range of
    # 0001 to 9999 is left to report, which main did not.
    wide = T.filter(T.n.between(0, 9_000_000_000_000_000_000 // per))
    assert kinds(wide.select(t=wide.n.as_timestamp(unit))) == (["overflow"], [])
    inside = T.filter(T.n.between(0, 4_000_000_000_000 // per)).select(t=T.n.as_timestamp(unit))
    assert kinds(inside) == ([], [])


@pytest.mark.parametrize(("unit", "per"), _COUNTS)
def test_a_count_past_year_9999_fails_on_every_engine(unit, per):
    count = (TS_MAX + 1) // per + (0 if per == 1 else 1)
    assert count * per > TS_MAX
    expr = T.select(t=T.n.as_timestamp(unit))
    plan = written_plan(to_substrait_json(expr))
    for engine, error in [("polars", polars_engine.Overflow), ("duckdb", Exception)]:
        con = connect()
        put_table(con, "t", pa.table({"ts": pa.array([0], pa.timestamp("us")), "n": [count]}))
        with pytest.raises(error):
            run_plan(con, plan, engine)


def _delta_probes() -> list[tuple[str, datetime, datetime, int]]:
    """The probe pairs of the fact `duckdb-timestamp-date-diff`: DuckDB's
    `date_diff(unit, start, end)`, as (unit, start, end, observed)."""
    path = ROOT / "engines/duckdb/facts/duckdb-timestamp-date-diff.json"
    if not path.is_file():
        return []
    fact = json.loads(path.read_text())
    pat = re.compile(r"date_diff\('(\w+)', TIMESTAMP '([^']+)', TIMESTAMP '([^']+)'\)")
    out = []
    for ev in fact["provenance"][0]["evidence"]:
        m = pat.search(ev["sql"])
        assert m is not None, ev["sql"]
        unit, a, b = m.groups()
        out.append(
            (unit, datetime.fromisoformat(a), datetime.fromisoformat(b), int(ev["observed"]))
        )
    return out


@needs_repo
@pytest.mark.parametrize("reverse", [False, True], ids=["forward", "reversed"])
@pytest.mark.parametrize("probe", _delta_probes())
def test_timestamp_delta_matches_the_fact(probe, reverse):
    """`a.delta(b, unit)` is the unit boundaries crossed from `b` to `a`
    (D58): Lean's floor from the epoch and DuckDB's `date_diff` (the writer
    swaps its arguments) give the fact's numbers, 1 µs across a boundary,
    almost a unit inside one, before 1970 and at an exact boundary, and
    the opposite order gives the negation."""
    unit, start, end, observed = probe
    a, b, expected = (start, end, -observed) if reverse else (end, start, observed)
    # `a.delta(b)` is `a - b`: DuckDB's `date_diff(start, end)` is `end - start`.
    r = ibis.table({"a": "timestamp", "b": "timestamp"}, name="r")
    plan = to_substrait_json(r.select(x=r.a.delta(r.b, unit=unit)))
    rows = inline_tables(json.loads(plan), {"r": [(_micros(a), _micros(b))]})
    assert lean_values(json.dumps(rows)) == [(expected,)]
    con = connect()
    put_table(
        con,
        "r",
        pa.table({"a": pa.array([a], pa.timestamp("us")), "b": pa.array([b], pa.timestamp("us"))}),
    )
    out = run_plan(con, written_plan(plan), "duckdb")
    assert out.column("x").to_pylist() == [expected]


def _micros(t: datetime) -> int:
    return (t - datetime(1970, 1, 1)) // timedelta(microseconds=1)


def test_timestamp_plus_column_interval_at_the_edge():
    """`ts + n.as_interval("h")` is `ts + n * 3_600_000_000`, microseconds as
    Lean reads every timestamp plus integer. The verdict reports the 64-bit
    overflow the product may have; a sum past the reference's 9999 is a
    computed timestamp, which Lean and DuckDB give as the same microseconds
    and which a range-sensitive operation then reports (D32); DuckDB raises
    where the product or the sum leaves 64 bits."""
    expr = T.select(x=T.ts + T.n.as_interval("h"))
    assert kinds(expr) == (["overflow"], [])
    plan = to_substrait_json(expr)
    written = written_plan(plan)

    def both(ts, n):
        rows = inline_tables(json.loads(plan), {"t": [(ts, n)]})
        con = connect()
        put_table(
            con,
            "t",
            pa.table({"ts": pa.array([ts], pa.timestamp("us")), "n": [n]}),
        )
        out = run_plan(con, written, "duckdb")
        return lean_values(json.dumps(rows)), out

    # Past 9999-12-31 within 64 bits: the same microseconds.
    (lean,), duck = both(TS_MAX, 10)
    assert lean == (TS_MAX + 10 * 3_600_000_000,)
    assert duck.column("x").cast(pa.int64()).to_pylist() == [lean[0]]
    # The product leaves 64 bits, then the sum does: DuckDB raises, and the
    # verdict above reported the overflow.
    for ts, n in [(0, 2**62), (TS_MAX, 2_500_000_000)]:
        with pytest.raises(duckdb.Error):
            both(ts, n)


#: Seconds that take a timestamp of 1970 to the far ends of 64 bits.
_FAR = TS_COUNT_MAX // 1_000_000


@pytest.mark.parametrize(
    ("ts", "minus", "raises"),
    [
        (TS_COUNT_MAX - _FAR * 1_000_000, False, False),
        (TS_COUNT_MAX - _FAR * 1_000_000 + 1, False, True),
        (-TS_COUNT_MAX + _FAR * 1_000_000, True, False),
        (-TS_COUNT_MAX + _FAR * 1_000_000 - 1, True, True),
        (-TS_COUNT_MAX + _FAR * 1_000_000 - 2, True, True),
    ],
)
def test_a_timestamp_moved_past_its_last_count_raises_everywhere(ts, minus, raises):
    """D82: a timestamp plus or minus a count raises where the result is more
    than 2⁶³ − 2 µs from 1970: at 2⁶³ − 1 and −(2⁶³ − 1), DuckDB's infinities,
    and at −2⁶³. Polars gives a value there: the reference raises, and Lean,
    Polars and DuckDB's written plans raise with it. A table's timestamps are
    in 0001 to 9999, so the count of seconds takes them there."""
    n = _FAR
    shift = T.n.as_interval("s")
    expr = T.select(x=T.ts - shift if minus else T.ts + shift)
    plan = to_substrait_json(expr)
    written = written_plan(plan)
    rows = inline_tables(json.loads(plan), {"t": [(ts, n)]})
    con = connect()
    put_table(con, "t", pa.table({"ts": pa.array([ts], pa.timestamp("us")), "n": [n]}))
    want = ts + (-n if minus else n) * 1_000_000
    if not raises:
        assert lean_values(json.dumps(rows)) == [(want,)]
        for engine in ("polars", "duckdb"):
            out = run_plan(con, written, engine)
            assert out.column("x").cast(pa.int64()).to_pylist() == [want]
        return
    with pytest.raises(LeanRaised):
        lean_values(json.dumps(rows))
    with pytest.raises(polars_engine.IntegerOverflow):
        run_plan(con, written, "polars")
    with pytest.raises(duckdb.Error, match="sverify"):
        run_plan(con, written, "duckdb")


@pytest.mark.parametrize(
    ("minus", "lo", "hi"),
    [(False, -9_000_000_000_000, 8_796_093_022_208), (True, -8_796_093_022_208, 9_000_000_000_000)],
)
def test_the_need_on_a_count_of_seconds_is_as_before_d82(minus, lo, hi):
    """D82 moves the bound on a timestamp's sum by one or two microseconds, which
    the inferred need on the count of seconds, rounded, does not show: it is
    the one before D82, and it proves the plan."""
    shift = T.n.as_interval("s")
    expr = T.select(x=T.ts - shift if minus else T.ts + shift)
    r = sv.verify(expr, on_inferred="ignore")
    assert [str(c) for c in r.suggested_requires["t"]] == [
        f"(_['n'].isnull() | (_['n'] >= {lo}))",
        f"(_['n'].isnull() | (_['n'] < {hi}))",
    ]
    assert sv.verify(expr, requires=r.suggested_requires).verdict == sv.Verdict.PROVED


def test_a_date_plus_a_day_count_runs_on_a_date_in_the_calendar():
    """A date the preconditions leave anywhere in the calendar is no bound to
    split `d + n` by: it left `n` only `[0, 0]`, and the run refused `n = 2`
    (#4383). The suggested bound now admits it, and proves the plan."""
    D = ibis.table({"d": "date", "n": "int64"}, name="t")
    expr = D.select(x=D.d + D.n.as_interval("D"))
    r = sv.verify(expr, on_inferred="ignore")
    report = sv.verify(expr, requires=r.suggested_requires)
    assert report.verdict == sv.Verdict.PROVED
    con = sv.connect()
    con.put("t", pa.table({"d": [date(2024, 1, 1)], "n": [2]}))
    # The run checks the suggested bound on the data: `n = 2` meets it.
    got = report.run(con, "duckdb").column("x").to_pylist()
    assert got == [date(2024, 1, 3)]


def test_a_date_fixed_near_the_calendars_end_bounds_the_day_count():
    """A date the preconditions fix is used to bound `n` in `d + n` wherever it
    lies: 9000-01-01 is outside the calendar's middle half, and the run of
    `(9000-01-01, 2)` goes ahead under the suggested bound (#4388 review)."""
    D = ibis.table({"d": "date", "n": "int64"}, name="t")
    expr = D.select(x=D.d + D.n.as_interval("D"))
    fixed = {"t": [_.d == date(9000, 1, 1)]}
    r = sv.verify(expr, requires=fixed, on_inferred="ignore")
    report = sv.verify(expr, requires=r.suggested_requires)
    assert report.verdict == sv.Verdict.PROVED
    con = sv.connect()
    con.put("t", pa.table({"d": [date(9000, 1, 1)], "n": [2]}))
    assert report.run(con, "duckdb").column("x").to_pylist() == [date(9000, 1, 3)]


@pytest.mark.parametrize("unit", ["D", "h", "m", "s"])
def test_an_integer_cast_to_an_interval_is_its_count(unit):
    """An integer cast to an interval is the integer's count of the unit (#1926,
    Ibis's own `test_interval_add_cast_column`): the plan of
    `n.as_interval(unit)`, whose multiplication is checked. Weeks are refused,
    since Ibis's DuckDB compiler raises on them (ruling 467,
    `test_ibis_window_temporal_forms.py`)."""
    expected = to_substrait(T.select(x=T.ts + T.n.as_interval(unit)))
    assert to_substrait(T.select(x=T.ts + T.n.cast(f"interval('{unit}')"))) == expected


def test_a_date_plus_a_cast_count_of_days():
    """A NULL count gives NULL and a negative one goes back (ruling 186 T4). A
    count may leave the dates, so the report shows the overflow (T3)."""
    expr = T.select(
        x=T.ts.date() + T.n.cast("interval('D')"), y=T.ts.date() - T.n.cast("interval('D')")
    )
    report = sv.verify(expr)
    assert [i.kind for i in report.issues] == ["overflow", "overflow"]
    con = sv.connect()
    data = pa.table(
        {"ts": pa.array([datetime(2020, 1, 1, 5)] * 3, pa.timestamp("us")), "n": [10, -10, None]}
    )
    con.put("t", data)
    for engine in ["duckdb", "polars"]:
        got = report.run(con, engine, unverified=True)
        assert got.column("x").to_pylist() == [date(2020, 1, 11), date(2019, 12, 22), None]
        assert got.column("y").to_pylist() == [date(2019, 12, 22), date(2020, 1, 11), None]


@pytest.mark.parametrize("unit", ["M", "Y", "ms"])
def test_a_cast_count_of_months_or_milliseconds_is_refused(unit):
    with pytest.raises(Unsupported, match="interval"):
        to_substrait(T.select(x=T.ts + T.n.cast(f"interval('{unit}')")))


def test_years_and_truncations_grow_with_the_timestamp():
    report = sv.verify(
        T.filter(T.ts >= datetime(2024, 1, 1), T.ts < datetime(2025, 1, 1)).select(
            y=T.ts.year(), m=T.ts.month(), d=T.ts.day(), t=T.ts.truncate("M")
        ),
        ensures=[_.y == 2024, _.m.between(1, 12), _.d.between(1, 31), _.t >= datetime(2024, 1, 1)],
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)
    assert str(report.facts["y"]) == "the integer 2024"


def test_parts_of_a_column_read_are_not_null():
    """A timestamp column lies in 0001 to 9999 by its type, where `date_part`
    is total (D32), so a part of a non-NULL column is not NULL."""
    report = sv.verify(
        T.select(y=T.ts.year()), requires={"t": [_.ts.notnull()]}, ensures=[_.y.notnull()]
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)


# --------------------------------------------------------------------------
# Dates: arithmetic with days and months, parts and truncation

#: The reference's dates, 0001-01-01 to 9999-12-31 (`Time.dayMin`, #251).
DAY_MIN, DAY_MAX = -719162, 2932896

#: Date arithmetic and parts, in Ibis: Lean gets the Ibis producer's plan
#: and the engines run the plan Lean writes.
R_DATES = ibis.table({"d": "date"}, name="r")
DATE_EXPR = R_DATES.select(
    a=R_DATES.d + ibis.interval(months=1),
    b=R_DATES.d - ibis.interval(months=13),
    c=R_DATES.d + ibis.interval(days=3),
    e=R_DATES.d + ibis.interval(months=1) + ibis.interval(days=2),
    f=R_DATES.d - ibis.interval(months=1) - ibis.interval(days=2),
    g=R_DATES.d + ibis.interval(years=2),
    y=R_DATES.d.year(),
    m=R_DATES.d.month(),
    dd=R_DATES.d.day(),
    w=R_DATES.d.day_of_week.index(),
    doy=R_DATES.d.day_of_year(),
    wk=R_DATES.d.week_of_year(),
)
TRUNC_EXPR = R_DATES.select(
    w=R_DATES.d.truncate("W"),
    m=R_DATES.d.truncate("M"),
    q=R_DATES.d.truncate("Q"),
    y=R_DATES.d.truncate("Y"),
)


def days_of(out: pa.Table) -> list[tuple]:
    """Rows, with dates as days and timestamps as whole days."""
    columns = []
    for c in out.columns:
        if pa.types.is_date(c.type):
            c = c.cast(pa.int32()).cast(pa.int64())
        elif pa.types.is_timestamp(c.type):
            us = c.cast(pa.timestamp("us")).cast(pa.int64()).to_pylist()
            c = pa.array([None if v is None else v // DAY for v in us], pa.int64())
        columns.append(c)
    return [tuple(x.values()) for x in pa.table(columns, names=out.column_names).to_pylist()]


def date_runs(expr: ibis.Table, values: list[int | None]) -> dict[str, list[tuple]]:
    """Rows from Lean's semantics of `expr`'s plan, and from Polars and
    DuckDB running the plan Lean writes."""
    con = connect()
    put_table(con, "r", pa.table({"d": pa.array(values, pa.int32()).cast(pa.date32())}))
    plan = to_substrait(expr)
    written = written_plan(json.dumps(plan))
    inline_tables(plan, {"r": [(v,) for v in values]})
    return {
        "lean": lean_values(json.dumps(plan)),
        "polars": days_of(run_plan(con, written, "polars")),
        "duckdb": days_of(run_plan(con, written, "duckdb")),
    }


day_edges = st.sampled_from(
    [0, -1, 19753, 19782, 19813, 11016, 10957, DAY_MIN + 800, DAY_MAX - 800]
)
dates = st.one_of(day_edges, st.integers(DAY_MIN + 800, DAY_MAX - 800))


@settings(max_examples=25, deadline=None)
@given(values=st.lists(st.one_of(st.none(), dates), max_size=8))
def test_date_arithmetic(values):
    """Months clamp to the end of a shorter month and come before days;
    Polars and DuckDB give Lean's rows."""
    runs = date_runs(DATE_EXPR, values)
    expected = canonical(runs.pop("lean"))
    for engine, rows in runs.items():
        assert canonical(rows) == expected, engine


@settings(max_examples=30, deadline=None)
@given(values=st.lists(st.one_of(st.none(), st.integers(DAY_MIN, DAY_MAX)), max_size=8))
def test_date_trunc_of_dates(values):
    """Within the reference's dates, Polars and DuckDB give Lean's rows."""
    runs = date_runs(TRUNC_EXPR, values)
    expected = canonical(runs.pop("lean"))
    for engine, rows in runs.items():
        assert canonical(rows) == expected, engine


@pytest.mark.parametrize(
    ("x", "d"),
    [
        (R_DATES.d + ibis.interval(days=1), DAY_MAX),
        (R_DATES.d - ibis.interval(days=1), DAY_MIN),
        (R_DATES.d + ibis.interval(months=1), DAY_MAX - 10),
    ],
)
def test_dates_outside_the_range_fail(x, d):
    """`rangeIssue`: date arithmetic that leaves the reference's dates (#251),
    and `date_trunc` outside them (D32): the checker reports an error and the
    engines raise."""
    con = connect()
    put_table(con, "r", pa.table({"d": pa.array([d], pa.int32()).cast(pa.date32())}))
    expr = R_DATES.select(x=x)
    report = sv.verify(expr, on_inferred="off")
    assert "overflow" in [i.kind for i in report.errors]
    written = written_plan(to_substrait_json(expr))
    with pytest.raises(polars_engine.Overflow):
        run_plan(con, written, "polars")
    with pytest.raises(duckdb.Error, match="sverify"):
        run_plan(con, written, "duckdb")


@pytest.mark.parametrize("k", [-7, -1, 1, 7, 10**6])
@pytest.mark.parametrize("d", [DAY_MIN, DAY_MIN + 6, DAY_MAX - 6, DAY_MAX])
def test_a_constant_day_shift_raises_exactly_where_it_leaves_the_dates(k, d):
    """`date + k` for a constant `k` checks one range of the date (#1608 item 10):
    DuckDB raises just where `d + k` leaves the reference's dates, and gives
    `d + k` elsewhere."""
    con = connect()
    put_table(con, "r", pa.table({"d": pa.array([d], pa.int32()).cast(pa.date32())}))
    written = written_plan(to_substrait_json(R_DATES.select(x=R_DATES.d + ibis.interval(days=k))))
    if DAY_MIN <= d + k <= DAY_MAX:
        got = run_plan(con, written, "duckdb").column("x").cast(pa.int32()).to_pylist()
        assert got == [d + k]
    else:
        with pytest.raises(duckdb.Error, match="sverify"):
            run_plan(con, written, "duckdb")


@pytest.mark.parametrize("unit", ["W", "M", "Q", "Y"])
def test_date_trunc_keeps_the_first_and_last_dates(unit):
    """A truncation keeps a date of the reference's range in it, so its check
    reads the date alone (#1608 item 10): the first and last dates truncate on
    DuckDB without raising. (A date outside the range never reaches it: the
    read refuses one, D32.)"""
    con = connect()
    written = written_plan(to_substrait_json(R_DATES.select(x=R_DATES.d.truncate(unit))))
    days = pa.array([DAY_MIN, DAY_MAX], pa.int32()).cast(pa.date32())
    put_table(con, "r", pa.table({"d": days}))
    got = run_plan(con, written, "duckdb").column("x").cast(pa.int32()).to_pylist()
    assert got[0] == DAY_MIN and DAY_MIN <= got[1] <= DAY_MAX


D = ibis.table({"d": "date", "ts": "timestamp", "n": "int64"}, name="t")


@st.composite
def d_rows(draw: st.DrawFn) -> list[tuple]:
    n = draw(st.integers(0, 6))
    day = st.one_of(st.none(), st.integers(-200_000, 200_000))
    # Within Python's years 1 to 9999.
    us = st.one_of(st.none(), st.integers(-(10**13), 10**13), st.integers(-6 * 10**16, 2 * 10**17))
    count = st.one_of(st.none(), st.integers(-1000, 1000))
    return [(draw(day), draw(us), draw(count)) for _ in range(n)]


def python_date(days: int) -> date:
    return date(1970, 1, 1) + timedelta(days=days)


def reference(d: int | None, ts: int | None, n: int | None) -> tuple:
    """What Ibis means by the operations below."""
    if ts is None:
        epoch = ms = us_ = iso_ts = None
    else:
        # Whole seconds, rounding toward zero.
        epoch = ts // 10**6 + (1 if ts < 0 and ts % 10**6 else 0)
        us_ = ts % 10**6
        ms = us_ // 1000
        iso_ts = python_date(ts // DAY).isocalendar().year
    if d is None:
        iso = delta = back = None
    else:
        iso = python_date(d).isocalendar().year
        delta = d - 19727
        back = None if n is None else d - n
    return (epoch, ms, us_, iso_ts, iso, delta, back)


@settings(max_examples=40, deadline=None)
@given(rows=d_rows())
def test_ibis_temporal_ops_match_python(rows):
    """Ibis's temporal operations (`epoch_seconds`, `iso_year`, …), against
    Python's calendar."""
    expr = D.select(
        e=D.ts.epoch_seconds(),
        ms=D.ts.millisecond(),
        us=D.ts.microsecond(),
        it=D.ts.iso_year(),
        i=D.d.iso_year(),
        k=D.d.delta(ibis.literal(date(2024, 1, 5)), unit="day"),
        b=D.d - D.n.as_interval("D"),
    )
    plan = inline_tables(to_substrait(expr), {"t": rows})
    assert lean_values(json.dumps(plan)) == [reference(*r) for r in rows]


# --------------------------------------------------------------------------
# Times of day, formatting, timestamps from numbers

#: Times of day and formats, in Ibis (`to_char` in SQL).
R_TS = ibis.table({"ts": "timestamp"}, name="r")
TOD_EXPR = R_TS.select(
    t=R_TS.ts.time(),
    s=R_TS.ts.strftime("%Y-%m-%d %H:%M:%S"),
    f=R_TS.ts.strftime("%F %T %j %%"),
    h=R_TS.ts.time().hour(),
)


def tod_runs(
    expr: ibis.Table,
    values: list[int | None],
    engines: tuple[str, ...] = ("polars", "duckdb"),
) -> dict[str, list[tuple]]:
    """As `date_runs`, over a timestamp column `ts`; times as microseconds.
    Lean always runs; `engines` picks the others."""

    def plain(out: pa.Table) -> list[tuple]:
        columns = []
        for c in out.columns:
            if pa.types.is_time(c.type):
                c = c.cast(pa.time64("us")).cast(pa.int64())
            columns.append(c)
        return [tuple(x.values()) for x in pa.table(columns, names=out.column_names).to_pylist()]

    con = connect()
    put_table(con, "r", pa.table({"ts": pa.array(values, pa.timestamp("us"))}))
    plan = to_substrait(expr)
    written = written_plan(json.dumps(plan))
    inline_tables(plan, {"r": [(v,) for v in values]})
    runs = {
        "polars": lambda: plain(run_plan(con, written, "polars")),
        "duckdb": lambda: plain(run_plan(con, written, "duckdb")),
    }
    return {"lean": lean_values(json.dumps(plan))} | {e: runs[e]() for e in engines}


@pytest.mark.parametrize("fmt", ["%%", "x", "", "%% x %%"])
def test_a_format_without_a_field_is_null_for_a_null_timestamp(fmt):
    """A format that reads no part of the timestamp is its text, and NULL for a NULL
    timestamp, as the reference has every `strftime` (#2837): the SQL writers rendered
    it as a constant."""
    text = fmt.replace("%%", "%")
    runs = tod_runs(R_TS.select(s=R_TS.ts.strftime(fmt)), [None, 0])
    for engine, got in runs.items():
        assert sorted(got, key=repr) == sorted([(None,), (text,)], key=repr), engine


#: Within the reference's timestamps (D32).
in_range = st.one_of(edges.filter(lambda v: TS_MIN <= v <= TS_MAX), st.integers(TS_MIN, TS_MAX))


def python_tod(v: int) -> tuple:
    """`TOD_EXPR` of a timestamp in years 1000 to 9999, by Python's calendar."""
    d = datetime(1970, 1, 1) + timedelta(microseconds=v)
    clock = d.strftime("%Y-%m-%d %H:%M:%S")
    return (v % US_PER_DAY, clock, f"{clock} {d.strftime('%j')} %", d.hour)


#: Years 1000 to 9999, where chrono's `%Y` is Python's.
FOUR_DIGITS = (
    int((datetime(1000, 1, 1) - datetime(1970, 1, 1)) / timedelta(microseconds=1)),
    int((datetime(9999, 12, 31, 23, 59, 59) - datetime(1970, 1, 1)) / timedelta(microseconds=1)),
)


@settings(max_examples=40, deadline=None)
@given(values=st.lists(st.one_of(st.none(), in_range), max_size=8))
def test_times_of_day_and_formats_match_the_reference(values):
    """`CAST(ts AS TIME)`, `to_char` (`%Y` in four digits) and clock parts of
    a time: Polars and DuckDB give Lean's rows, and Lean's are Python's in
    years 1000 to 9999."""
    runs = tod_runs(TOD_EXPR, values)
    expected = runs.pop("lean")
    for engine, rows in runs.items():
        assert canonical(rows) == canonical(expected), engine
    for v, row in zip(values, expected, strict=True):
        if v is not None and FOUR_DIGITS[0] <= v <= FOUR_DIGITS[1]:
            assert row == python_tod(v), v


US_PER_DAY = 86_400_000_000
#: A time of day plus intervals (#507), as (name, Ibis interval, microseconds).
TIME_SHIFTS = [
    ("p", ibis.interval(hours=1), 3_600_000_000),
    ("m", -ibis.interval(minutes=90), -5_400_000_000),
    ("d", ibis.interval(hours=25), 90_000_000_000),
    ("u", ibis.interval(microseconds=1), 1),
]
TIME_UNITS = {"h": 3_600_000_000, "m": 60_000_000, "s": 1_000_000, "ms": 1_000}


@pytest.mark.backend("duckdb")
@settings(max_examples=40, deadline=None)
@given(values=st.lists(st.one_of(st.none(), in_range), max_size=8))
def test_time_arithmetic_wraps_around_midnight(values):
    """#507: a time of day plus an interval wraps around midnight, both ways,
    and truncation floors it, in Lean as in DuckDB (`duckdb-time-plus-interval`)."""
    t = R_TS.ts.time()
    expr = R_TS.select(
        **{f"a{n}": t + iv for n, iv, _ in TIME_SHIFTS},
        s=t - ibis.interval(hours=1),
        **{f"t{u}": t.truncate(u) for u in TIME_UNITS},
    )
    runs = tod_runs(expr, values, engines=("duckdb",))

    def expected(v: int | None) -> tuple:
        if v is None:
            return (None,) * (len(TIME_SHIFTS) + 1 + len(TIME_UNITS))
        tod = v % US_PER_DAY
        shifted = [(tod + us) % US_PER_DAY for _, _, us in TIME_SHIFTS]
        return (*shifted, (tod - 3_600_000_000) % US_PER_DAY,
                *[tod // k * k for k in TIME_UNITS.values()])  # fmt: skip

    want = [expected(v) for v in values]
    for engine, rows in runs.items():
        assert rows == want, engine


def test_time_arithmetic_outside_the_model_is_refused():
    t = R_TS.ts.time()
    with pytest.raises(Unsupported, match="to a nanosecond"):
        to_substrait_json(R_TS.select(x=t.truncate("ns")))
    # Ibis has no months of a time; DuckDB drops them, and Lean refuses them.
    plan = to_substrait_json(R_TS.select(x=t + ibis.interval(hours=1)))
    day_to_second = '{"intervalDayToSecond": {"seconds": 3600, "subseconds": "0", "precision": 6}}'
    months = plan.replace(day_to_second, '{"intervalYearToMonth": {"months": 1}}')
    assert months != plan
    code, out, err = run_checker((), months)
    assert code != 0 and "months" in out + err


@pytest.mark.parametrize(("unit", "step"), [("ms", 1000), ("us", 1)])
def test_ibis_truncates_a_timestamp_to_milliseconds_or_microseconds(unit, step):
    """`ts.truncate("ms")` and `("us")` (#1929) floor to the unit, before 1970
    too, in Lean and on DuckDB; nanoseconds stay refused."""
    values = [None, 0, 1, 999, 1001, -1, -999, -1001, 1700000000123456, -62135596799999999]
    expr = R_TS.select(x=R_TS.ts.truncate(unit))
    plan = to_substrait(expr)
    lean = lean_values(json.dumps(inline_tables(plan, {"r": [(v,) for v in values]})))
    want = [(None if v is None else v // step * step,) for v in values]
    assert canonical(lean) == canonical(want)
    con = connect()
    put_table(con, "r", pa.table({"ts": pa.array(values, pa.timestamp("us"))}))
    got = micros(run_plan(con, written_plan(to_substrait_json(expr)), "duckdb"))
    assert canonical(got) == canonical(want)
    with pytest.raises(Unsupported, match="nanoseconds"):
        to_substrait_json(R_TS.select(x=R_TS.ts.truncate("ns")))


EARLIER = R_TS.ts - ibis.interval(days=1)


@pytest.mark.parametrize("t", [EARLIER.time(), EARLIER.strftime("%Y")])
def test_times_outside_the_range_fail(t):
    """A computed timestamp before 0001-01-01 raises in a calendar function."""
    con = connect()
    put_table(con, "r", pa.table({"ts": pa.array([TS_MIN], pa.timestamp("us"))}))
    expr = R_TS.select(t=t)
    report = sv.verify(expr, on_inferred="off")
    assert "overflow" in [i.kind for i in report.errors]
    with pytest.raises(polars_engine.Overflow):
        run_plan(con, written_plan(to_substrait_json(expr)), "polars")


def test_unsupported_formats_are_refused():
    expr = R_TS.select(s=R_TS.ts.strftime("%A %e"))
    code, out, err = run_checker((), to_substrait_json(expr))
    assert code != 0 and "format" in out + err


def test_constructors_of_constants():
    """`ibis.date(2024, 2, 29)` and friends are constants; a bad date is
    refused. A date of columns is computed
    (#809, `tests/test_sql_lift_temporal.py`), and so is a timestamp of
    integer columns."""
    expr = D.select(
        a=ibis.date(2024, 2, 29), b=ibis.timestamp(2024, 1, 2, 3, 4, 5), c=ibis.time(9, 30, 0)
    )
    plan = inline_tables(to_substrait(expr), {"t": [(None, None, None)]})
    got = lean_values(json.dumps(plan))
    assert got == [(19782, 1704164645000000, 34200000000)]
    # The reason after the colon is CPython's: "day is out of range for month"
    # up to 3.13, "day 30 must be in range 1..29 …" from 3.14.
    with pytest.raises(Unsupported, match=r"DateFromYMD of \[2024, 2, 30\]: day "):
        to_substrait(D.select(a=ibis.date(2024, 2, 30)))
    to_substrait(D.select(a=ibis.timestamp(D.n, 1, 1, 0, 0, 0)))


# --------------------------------------------------------------------------
# Time-based windows, to Polars lazy's level (#95)

W = ibis.table({"g": "int64", "ts": "timestamp", "x": "int64"}, name="t")
#: Polars' `closed="right"`: the window (t - 7d, t], microsecond timestamps.
SEVEN_DAYS = ibis.interval(days=7) - ibis.interval(microseconds=1)
ROLLING = W.select(
    "g",
    "ts",
    "x",
    s=W.x.sum().over(
        ibis.range_window(group_by="g", order_by="ts", preceding=SEVEN_DAYS, following=0)
    ),
)
BUCKETED = W.mutate(b=W.ts.bucket(minutes=15))
DYNAMIC = BUCKETED.group_by(["g", "b"]).aggregate(s=BUCKETED.x.sum(), n=BUCKETED.x.count())

minutes = st.sampled_from([0, 7, 15, 600, 10080, 10081, 20000])


@st.composite
def w_rows(draw: st.DrawFn) -> list[tuple]:
    n = draw(st.integers(0, 8))
    start = datetime(2024, 1, 1)
    return [
        (
            draw(st.one_of(st.none(), st.integers(1, 2))),
            start + timedelta(minutes=draw(minutes), microseconds=draw(st.sampled_from([0, 1]))),
            draw(st.one_of(st.none(), st.integers(1, 2))),
        )
        for _ in range(n)
    ]


def as_micros(v: object) -> object:
    return (v - datetime(1970, 1, 1)) // timedelta(microseconds=1) if isinstance(v, datetime) else v


def polars_sums(rows: list[tuple]) -> list[tuple]:
    """Polars sums no values to 0; SQL (and Lean) to NULL."""
    return [(*r[:-2], None if r[-1] == 0 else r[-2], r[-1]) for r in rows]


def test_time_windows_of_no_values_are_null_on_polars():
    """A time window's `SUM` over a frame without values, and a time bucket's,
    are NULL through Polars's runner (`run_plan`; the writer reads the plan
    through `engine_plan`), as the reference gives (#2791's review): the range window's
    first row holds only NULLs, and so does the second bucket."""
    rows = [(1, datetime(2024, 1, 1), None), (1, datetime(2024, 1, 9), 3),
            (1, datetime(2024, 1, 9, 0, 30), None)]  # fmt: skip
    table = pa.table({
        "g": pa.array([r[0] for r in rows], pa.int64()),
        "ts": pa.array([r[1] for r in rows], pa.timestamp("us")),
        "x": pa.array([r[2] for r in rows], pa.int64()),
    })  # fmt: skip
    con = connect()
    put_table(con, "t", table)
    for expr in (ROLLING, DYNAMIC):
        lean = lean_values(json.dumps(inline_tables(to_substrait(expr), {"t": rows})))
        got = run_plan(con, written_plan(to_substrait_json(expr)), "polars").to_pylist()
        assert canonical([tuple(as_micros(v) for v in r.values()) for r in got]) == canonical(lean)
        assert any(None in r[2:3] for r in lean)


@settings(max_examples=40, deadline=None)
@given(rows=w_rows())
def test_time_windows_match_polars(rows):
    """A rolling sum over the last seven days (`rolling_sum_by(ts, "7d",
    closed="right")`, peers with equal times included) and 15-minute buckets
    (`group_by_dynamic(ts, every="15m")`) mean what Polars' own operations
    compute, and Polars and DuckDB running Lean's plans agree."""
    import polars as pl

    table = pa.table(
        {
            "g": pa.array([r[0] for r in rows], pa.int64()),
            "ts": pa.array([r[1] for r in rows], pa.timestamp("us")),
            "x": pa.array([r[2] for r in rows], pa.int64()),
        }
    )
    df = pl.DataFrame(table).sort("ts")
    rolling = df.with_columns(
        s=pl.col("x").rolling_sum_by("ts", "7d", closed="right", min_samples=0).over("g")
    )
    # The rolling sum's emptiness, by counting the non-NULL values in the window.
    counts = df.with_columns(
        c=pl.col("x")
        .is_not_null()
        .cast(pl.Int64)
        .rolling_sum_by("ts", "7d", closed="right")
        .over("g")
    )["c"].to_list()
    native_rolling = [
        (g, as_micros(ts), x, s if c else None)
        for (g, ts, x, s), c in zip(rolling.select("g", "ts", "x", "s").rows(), counts, strict=True)
    ]
    native_dynamic = (
        polars_sums(
            [
                tuple(as_micros(v) for v in r)
                for r in df.group_by_dynamic("ts", every="15m", group_by="g")
                .agg(s=pl.col("x").sum(), n=pl.col("x").count())
                .select("g", "ts", "s", "n")
                .rows()
            ]
        )
        if rows
        else []
    )
    for expr, native in ((ROLLING, native_rolling), (DYNAMIC, native_dynamic)):
        lean = lean_values(json.dumps(inline_tables(to_substrait(expr), {"t": rows})))
        assert canonical(lean) == canonical(native)
        plan = written_plan(to_substrait_json(expr))
        for engine in (polars_engine, duckdb_engine):
            got = [
                tuple(as_micros(v) for v in r.values())
                for r in engine.run(plan, {"t": table}).to_pylist()
            ]
            assert canonical(got) == canonical(lean), engine.__name__


def test_calendar_offsets_and_truncation():
    """`dt.offset_by("1mo2d")`, `dt.truncate("1mo" / "1w" / "1q")` and
    `dt.month_end` as interval arithmetic and truncation (`Time.addMonths`
    clamps to the end of a shorter month)."""
    expr = D.select(
        o=D.ts + ibis.interval(months=1) + ibis.interval(days=2),
        m=D.ts.truncate("M"),
        w=D.ts.truncate("W"),
        q=D.ts.truncate("Q"),
        e=D.d.truncate("M") + ibis.interval(months=1) - ibis.interval(days=1),
    )
    rows = [(19753, 19753 * DAY + 3_600_000_000, 0)]  # 2024-01-31 01:00
    plan = inline_tables(to_substrait(expr), {"t": rows})
    assert lean_values(json.dumps(plan)) == [
        (19784 * DAY + 3_600_000_000, 19723 * DAY, 19751 * DAY, 19723 * DAY, 19753)
    ]


def test_overlapping_windows_are_refused():
    """`group_by_dynamic` with `period > every` puts a row into several
    windows: an array of window starts, then UNNEST (#94), which is refused."""
    starts = ibis.range(
        W.ts.bucket(minutes=15) - ibis.interval(minutes=15), W.ts, ibis.interval(minutes=15)
    )
    with pytest.raises(Unsupported):
        to_substrait(W.mutate(start=starts.unnest()))


def test_constant_date_arithmetic_has_no_guard():
    """`DATE '1994-01-01' + INTERVAL 1 YEAR` (TPC-H Q6) stays within the
    reference's dates, which is decided when the plan is written: the SQL
    has no range guard. A column's arithmetic keeps it (#251)."""
    from sverify.sql import to_sql as plan_sql
    from sverify_duckdb.dialect import DUCKDB

    t = ibis.table({"d": "date"}, name="t")
    for expr, guarded in [
        (t.filter(t.d < ibis.date("1994-01-01") + ibis.interval(years=1)), False),
        (t.filter(t.d < ibis.date("1994-01-01") + ibis.interval(days=365)), False),
        (t.select(e=t.d + ibis.interval(years=1)), True),
    ]:
        sql = plan_sql(json.loads(written_plan(to_substrait_json(expr))), DUCKDB)
        assert ("outside the portable profile" in sql) == guarded, sql


def test_times_in_nanoseconds_are_refused():
    """DuckDB's `TIME_NS` is `time64[ns]` in Arrow; Ibis's time has no unit,
    so the plan read it as microseconds and the engine kept the nanoseconds,
    dropping a `::TIME` cast (#627)."""
    from sverify.engine import connect
    from sverify.plan_json import Unsupported

    rel = duckdb.sql("SELECT '13:00:00.12345678'::TIME_NS AS tns")
    assert rel is not None
    ns = rel.to_arrow_table()
    nested = pa.table({"l": pa.array([[1]], pa.list_(pa.time64("ns")))})
    con = connect()
    for table in (ns, nested):
        with pytest.raises(Unsupported, match="nanoseconds"):
            con.put("times", table)
    con.put("times", pa.table({"t": pa.array([1], pa.time64("us"))}))
