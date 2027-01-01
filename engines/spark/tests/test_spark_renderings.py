"""Spark's named renderings (ruling 314, #2824 S2 and S8): each writer hook that
composes Spark's functions for one model function, run on Spark against the
reference over that function's edge classes. `Lowering.sparkRenderings` names
them and `docs/trusted-base.md` lists them; a failure here is a bug in the
rendering."""

from __future__ import annotations

import datetime as dt
import json
import math
import random
from decimal import ROUND_FLOOR, Context, localcontext
from decimal import Decimal as D
from typing import Any

import ibis
import pyarrow as pa
import pytest

from _pipelines import (
    CHECKS,
    assert_reference_raises,
    check_plan,
    match_counts,
    values_under,
)
from sverify._lean_eval import LeanRaised, inline_tables, lean_values
from sverify.engine import written_plan
from sverify.ibis_substrait import to_substrait, to_substrait_json
from sverify.routes import EngineSettingsError
from sverify.sql import Unsupported
from sverify.sql.core import Dec
from sverify.sql.core._base import to_sql
from sverify_spark import engine as spark_engine
from sverify_spark.dialect import SPARK, SPARK_CONF

ZONE = "spark.sql.session.timeZone"
EPOCH = dt.datetime(1970, 1, 1)


def _code(v: Any) -> Any:
    """A Spark value as the reference prints it: a timestamp's microseconds
    since 1970, a date's days, a time of day's microseconds since midnight."""
    if isinstance(v, dt.datetime):
        return (v - EPOCH) // dt.timedelta(microseconds=1)
    if isinstance(v, dt.date):
        return (v - EPOCH.date()).days
    if isinstance(v, dt.time):
        return ((v.hour * 60 + v.minute) * 60 + v.second) * 1_000_000 + v.microsecond
    return v


def _agree(expr: ibis.Table, name: str, table: pa.Table) -> None:
    """Spark's rows of `expr` over `table` are the reference's (`Rel.eval`)."""
    spark = spark_engine.session()
    spark_engine.put_tables({name: table}, spark)
    plan = written_plan(json.dumps(to_substrait(expr)))
    got = sorted(tuple(map(_code, r)) for r in spark.sql(to_sql(plan, SPARK)).collect())
    rows = [tuple(r.values()) for r in table.to_pylist()]
    want = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {name: rows}))))
    assert got == want


def _raise(expr: ibis.Table, name: str, table: pa.Table) -> None:
    """Spark raises on `expr` over `table`, and so does the reference."""
    spark = spark_engine.session()
    spark_engine.put_tables({name: table}, spark)
    plan = written_plan(json.dumps(to_substrait(expr)))
    with pytest.raises(Exception, match="outside the portable profile"):
        spark.sql(to_sql(plan, SPARK)).collect()
    rows = [tuple(r.values()) for r in table.to_pylist()]
    with pytest.raises(LeanRaised):
        lean_values(json.dumps(inline_tables(json.loads(plan), {name: rows})))


def _instants(values: list[dt.datetime]) -> pa.Table:
    return pa.table({"i": range(len(values)), "ts": pa.array(values, pa.timestamp("us"))})


T = ibis.table({"i": "int64", "ts": "timestamp"}, name="t")

# -- date_part ----------------------------------------------------------------

#: All seven days in the first and the last week of the reference's years, and
#: a second's fraction at its ends, before and after 1970.
PARTS = [
    *(dt.datetime(1, 1, d, 1, 2, 3, 400_000) for d in range(1, 8)),
    *(dt.datetime(9999, 12, d, 23, 59, 59, 999_999) for d in range(25, 32)),
    dt.datetime(2023, 12, 31, 12, 34, 56, 500_000),
    dt.datetime(1970, 1, 1, 0, 0, 0, 1),
    dt.datetime(1969, 12, 31, 23, 59, 59, 999_999),
    dt.datetime(2024, 2, 29, 0, 0, 59, 999_000),
]


def test_date_part_is_the_references() -> None:
    """`date_part`'s hooks: `dow` from `dayofweek`, the week and day of the
    year, and the second, millisecond and microsecond from `extract(SECOND)`.
    A DATE's parts go through them too."""
    ts, day = T.ts, T.ts.date()
    _agree(
        T.select(
            "i",
            dow=ts.day_of_week.index(),
            doy=ts.day_of_year(),
            w=ts.week_of_year(),
            s=ts.second(),
            ms=ts.millisecond(),
            us=ts.microsecond(),
            day_dow=day.day_of_week.index(),
            day_doy=day.day_of_year(),
            day_w=day.week_of_year(),
        ),
        "t",
        _instants(PARTS),
    )


# -- date_trunc ---------------------------------------------------------------

#: The first and the last instant of a day and of a month, a leap day among
#: them, and the ends of the reference's timestamps.
EDGES = [
    dt.datetime(2024, 2, 29),
    dt.datetime(2024, 2, 29, 23, 59, 59, 999_999),
    dt.datetime(2024, 3, 1),
    dt.datetime(2024, 1, 31, 23, 59, 59, 999_999),
    dt.datetime(2023, 12, 31, 23, 59, 59, 999_999),
    dt.datetime(1969, 12, 31, 23, 59, 59, 999_999),
    dt.datetime(2021, 1, 3, 5, 6, 7, 123_456),
    dt.datetime(1, 1, 1),
    dt.datetime(9999, 12, 31, 23, 59, 59, 999_999),
]
UNITS = ["Y", "Q", "M", "W", "D", "h", "m", "s", "ms"]


def _truncations() -> ibis.Table:
    return T.select("i", **{f"u{n}": T.ts.truncate(u) for n, u in enumerate(UNITS)})


def test_date_trunc_is_the_references() -> None:
    _agree(_truncations(), "t", _instants(EDGES))
    days = {f"d{n}": T.ts.date().truncate(u) for n, u in enumerate(UNITS[:5])}
    _agree(T.select("i", **days), "t", _instants(EDGES))


def test_date_trunc_reads_no_session_time_zone() -> None:
    """Under another session time zone the renderings give the same values
    on timestamps away from the ends of the range, whose guard reads the
    instant through `TIMESTAMP_LTZ`, and so the zone. sverify refuses such a
    session (`check_pinned`, spark-time-zones)."""
    spark = spark_engine.session()
    middle = _instants(EDGES[:-2])
    for zone in ("America/Los_Angeles", "Asia/Kolkata"):
        spark.conf.set(ZONE, zone)
        try:
            _agree(_truncations(), "t", middle)
            with pytest.raises(EngineSettingsError, match="timeZone"):
                spark_engine.check_pinned(spark)
        finally:
            spark.conf.set(ZONE, SPARK_CONF[ZONE])


# -- add_months ---------------------------------------------------------------

#: Month ends, a leap day and the time of day, each way.
MONTH_ENDS = [
    dt.datetime(2024, 1, 31, 12, 34, 56, 789_000),
    dt.datetime(2023, 1, 31, 23, 59, 59, 999_999),
    dt.datetime(2024, 2, 29, 0, 0, 0, 1),
    dt.datetime(2024, 3, 31, 6, 0),
    dt.datetime(2024, 12, 31, 18, 30),
    dt.datetime(1, 1, 31),
    dt.datetime(9999, 11, 30, 23, 59, 59, 999_999),
]


def test_add_months_to_a_timestamp_is_the_references() -> None:
    """`ts + INTERVAL m MONTH` clamps to the month's end and keeps the time of
    day; the DATE of the result agrees too."""
    m = ibis.interval(months=1)
    y = ibis.interval(months=12)
    _agree(
        T.select("i", a=T.ts + m, b=T.ts - m, c=T.ts + y, d=(T.ts + m).date()),
        "t",
        _instants(MONTH_ENDS[:-2]),
    )
    _agree(T.select("i", a=T.ts + m), "t", _instants(MONTH_ENDS[-2:]))
    _agree(T.select("i", b=T.ts - m), "t", _instants(MONTH_ENDS[-1:]))
    # Past the reference's first and last month, both raise.
    _raise(T.select("i", b=T.ts - m), "t", _instants(MONTH_ENDS[-2:-1]))
    _raise(T.select("i", a=T.ts + y), "t", _instants(MONTH_ENDS[-1:]))


def test_add_months_to_a_date_is_the_references() -> None:
    days = [d.date() for d in MONTH_ENDS[:-2]]
    u = ibis.table({"i": "int64", "d": "date"}, name="u")
    m = ibis.interval(months=1)
    table = pa.table({"i": range(len(days)), "d": pa.array(days, pa.date32())})
    _agree(u.select("i", a=u.d + m, b=u.d - m), "u", table)


# -- time_add -----------------------------------------------------------------


def test_a_time_of_day_wraps_past_midnight_both_ways() -> None:
    """`TIME ± INTERVAL` is `timeOfDay (t + c)`: past midnight it wraps, where
    Spark's own raises (spark-time-type)."""
    times = [dt.time(0), dt.time(0, 0, 0, 1), dt.time(0, 30), dt.time(23, 30)]
    times += [dt.time(23, 59, 59, 999_999), dt.time(12)]
    table = pa.table({"i": range(len(times)), "t": pa.array(times, pa.time64("us"))})
    u = ibis.table({"i": "int64", "t": "time"}, name="u")
    hour, us = ibis.interval(hours=1), ibis.interval(microseconds=1)
    day = ibis.interval(hours=23, minutes=59, seconds=59, microseconds=999_999)
    _agree(
        u.select("i", a=u.t + hour, b=u.t - hour, c=u.t + us, d=u.t - us, e=u.t + day),
        "u",
        table,
    )


# -- decimal_div --------------------------------------------------------------


def _round_div(u: int, n: int) -> int | None:
    """`roundDivInt?` (`core/Sverify/Core/Expr.lean`): `u / n` rounded half
    away from zero, None for `n = 0`."""
    if n == 0:
        return None
    q = (2 * abs(u) + abs(n)) // (2 * abs(n))
    return q if (u < 0) == (n < 0) else -q


#: Unscaled dividends: zero, both signs, the halves of the divisors below, the
#: bounds of 64 bits, and a remainder just below and above a half.
UNITS_ = [0, 1, -1, 5, -5, 25, 15, -15, 7, -21, 999_999, 10**17 - 1, -(10**17) + 3, 2**62 + 1]
#: Divisors: ±1, ±2 (exact halves), the bounds of 64 bits, zero.
DIVISORS = [1, -1, 2, -2, 3, 7, -8, 14, 0, 2**63 - 1, -(2**63), 10**18 + 1]


def _quotients(p: int, s: int, k: Dec) -> list[tuple[int, int, int | None]]:
    """Dividends of `p` digits at scale `s` by each divisor, with the largest
    remainder each divisor leaves (`|n| - 1`, the rendering's largest
    intermediate), and the reference's quotient at scale `k.s`."""
    us = [u for u in UNITS_ if abs(u) < 10**p] + [10**p - 1, -(10**p) + 1]
    us += [abs(n) - 1 for n in DIVISORS if 0 < abs(n) - 1 < 10**p]
    fits = [(u, n, _round_div(u * 10 ** (k.s - s), n)) for u in us for n in DIVISORS]
    # A quotient past `k` raises on Spark and in the reference, and would fail
    # the whole query here.
    return [(u, n, w) for u, n, w in fits if w is None or abs(w) < 10**k.p]


@pytest.mark.parametrize(
    ("p", "s", "k"),
    [
        (10, 2, Dec(14, 6)),
        (20, 0, Dec(24, 4)),
        (30, 8, Dec(34, 12)),
        (18, 3, Dec(38, 6)),
        (21, 5, Dec(37, 12)),
        (6, 0, Dec(6, 0)),
        # The widest the rendering takes: 38 digits at 6 places, 37 at 12.
        (38, 6, Dec(38, 6)),
        (37, 12, Dec(37, 12)),
        (32, 0, Dec(36, 4)),
    ],
)
def test_decimal_division_is_the_exact_quotient_rounded_half_away(p: int, s: int, k: Dec) -> None:
    """`decimal_div` on Spark is `roundDivInt?` of the unscaled values at
    every divisor, where Spark's own `/` rounds at a scale of its own first
    (spark-decimal-arith)."""
    pairs = _quotients(p, s, k)
    data = pa.table(
        {
            "a": pa.array([D(f"{u}E-{s}") for u, _, _ in pairs], pa.decimal128(p, s)),
            "n": pa.array([n for _, n, _ in pairs], pa.int64()),
        }
    )
    spark = spark_engine.session()
    spark_engine.put_tables({"dd": data}, spark)
    sql = f"SELECT {SPARK.decimal_div(f'CAST(a AS DECIMAL({p}, {s}))', 'n', s, k)} AS q FROM dd"
    got = [r.q for r in spark.sql(sql).collect()]
    for (u, n, want), g in zip(pairs, got, strict=True):
        assert g == (None if want is None else D(f"{want}E-{k.s}")), (u, n, g, want)


@pytest.mark.parametrize("k", [Dec(38, 13), Dec(38, 4), Dec(38, 7)])
def test_a_quotient_past_the_renderings_bounds_is_refused(k: Dec) -> None:
    """Past 12 places, 32 integer digits, or 37 digits at more than 6 places."""
    with pytest.raises(Unsupported, match="spark-decimal-arith"):
        SPARK.decimal_div("a", "n", 0, k)


# -- integer power, round to digits, text, lists, pairs -----------------------


def _agree_by_row(columns: dict[str, pa.DataType], rows: list[tuple], build: Any) -> None:
    """Spark's column `o` of `build(r)`, a table or a plan's text, over `rows` is the
    reference's, row by row `i`; doubles to the six decimals `lean_values` prints."""
    spark = spark_engine.session()
    schema = {"i": pa.int64(), **columns}
    full = [(i, *row) for i, row in enumerate(rows)]
    arrays = {n: pa.array([row[k] for row in full], t) for k, (n, t) in enumerate(schema.items())}
    spark_engine.put_tables({"r": pa.table(arrays)}, spark)
    r = ibis.table(pa.schema(list(schema.items())), name="r")
    built = build(r)
    plan = written_plan(built if isinstance(built, str) else json.dumps(to_substrait(built)))
    rows_ = sorted(spark.sql(to_sql(plan, SPARK)).collect(), key=lambda x: x.i)
    got = [_code(row.o) for row in rows_]
    want = [
        row[1]
        for row in sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"r": full}))))
    ]
    for g, w, row in zip(got, want, rows, strict=True):
        if isinstance(w, float):
            assert g == pytest.approx(w, abs=1e-6, nan_ok=True), row
        else:
            assert g == w, row


#: Bases and exponents at the ends of 64 bits, past which the power raises.
BASES = [None, -2, -1, 0, 1, 2, 3, 10, 2**31, -(2**31), 3_037_000_499]
EXPONENTS = [None, 0, 1, 2, 3, 31, 62, 63, 64, 65, 200]


def test_an_integer_power_is_exact_and_raises_past_64_bits() -> None:
    """Spark has no integer `power` (it gives a double, spark-int-pow): the
    writer multiplies, which raises just where the result leaves 64 bits."""
    pairs = [(a, b) for a in BASES for b in EXPONENTS]
    fits = [(a, b) for a, b in pairs if a is None or b is None or -(2**63) <= a**b < 2**63]
    columns = {"a": pa.int64(), "b": pa.int64()}
    _agree_by_row(columns, fits, lambda r: r.select("i", o=(r.a**r.b).cast("int64")))
    spark = spark_engine.session()
    for a, b in [(2, 63), (3_037_000_500, 2), (-2, 64), (2, -1)]:
        spark_engine.put_tables({"r": pa.table({"i": [0], "a": [a], "b": [b]})}, spark)
        r = ibis.table({"i": "int64", "a": "int64", "b": "int64"}, name="r")
        plan = written_plan(json.dumps(to_substrait(r.select("i", o=(r.a**r.b).cast("int64")))))
        with pytest.raises(Exception, match="(?i)sverify|overflow"):
            spark.sql(to_sql(plan, SPARK)).collect()
        with pytest.raises(LeanRaised):
            lean_values(json.dumps(inline_tables(json.loads(plan), {"r": [(0, a, b)]})))


#: Doubles whose shortest decimal text rounds the other way from their value
#: (spark-round), and the ends.
MIDPOINTS = [2.675, -2.675, 1.005, 0.285, 0.125, 527.55, 858.3095, 1.5e308, -0.0,
             math.inf, -math.inf, math.nan, None]  # fmt: skip


@pytest.mark.parametrize("d", [-2, 1, 2, 3, 22])
def test_round_to_digits_is_the_formula(d: int) -> None:
    columns = {"x": pa.float64()}
    _agree_by_row(columns, [(x,) for x in MIDPOINTS], lambda r: r.select("i", o=r.x.round(d)))


#: ASCII with `I` and `i`, which a Turkish JVM locale maps otherwise, and
#: letters outside ASCII (spark-case-collated).
CASED = [None, "", "I", "i", "Istanbul", "ISTANBUL é", "déjà vu", "ÄÖÜ"]


@pytest.mark.parametrize("fn", ["upper", "lower"])
def test_upper_and_lower_are_the_references(fn: str) -> None:
    _agree_by_row(
        {"s": pa.string()}, [(s,) for s in CASED], lambda r: r.select("i", o=getattr(r.s, fn)())
    )


def test_upper_and_lower_keep_their_mapping_in_a_turkish_locale() -> None:
    """Under `tr`, Spark's plain `upper` and `lower` map `I` and `i` of a string
    with a non-ASCII letter otherwise; the written form does not (spark-case,
    spark-case-collated). The plain call shows that the input tells them apart."""
    spark = spark_engine.session()
    jvm: Any = spark._jvm
    locale = jvm.java.util.Locale
    before = locale.getDefault()
    locale.setDefault(locale("tr"))
    try:
        plain = spark.sql("SELECT upper(s) AS u FROM VALUES ('ié') t(s)").first()
        assert plain is not None and plain.u != "IÉ"
        for fn in ("upper", "lower"):
            _agree_by_row(
                {"s": pa.string()},
                [("Ié",), ("iÉ",)],
                lambda r, fn=fn: r.select("i", o=getattr(r.s, fn)()),
            )
    finally:
        locale.setDefault(before)


@pytest.mark.parametrize("offset", [0, 1, 2, 3, -1, -2, -3, -4])
def test_a_list_element_past_either_end_is_null(offset: int) -> None:
    """`element_at` raises out of range under ANSI (spark-list-index)."""
    lists = [None, [], [1], [1, None], [1, 2, 3]]
    _agree_by_row(
        {"l": pa.list_(pa.int64())},
        [(v,) for v in lists],
        lambda r: r.select("i", o=r.l[offset]),
    )


def test_like_of_a_pattern_ending_in_a_backslash() -> None:
    """Spark refuses a pattern that ends in a lone escape; the written pattern
    doubles it, a literal backslash as the reference reads it."""
    subjects = [None, "", "a", "a\\", "ab", "a\\\\"]
    patterns = [None, "a", "a\\", "a\\\\", "a\\\\\\", "%\\", "_\\"]
    _agree_by_row(
        {"s": pa.string(), "p": pa.string()},
        [(s, p) for s in subjects for p in patterns],
        lambda r: r.select("i", o=r.s.like(r.p)),
    )


@pytest.mark.parametrize("fn", ["cov", "corr"])
def test_a_pair_with_a_null_part_is_left_out(fn: str) -> None:
    """`pair` is NULL where either part is, where `array(a, NULL)` keeps the
    NULL. The writer counts the pairs and reads a side's `MIN` and `MAX`."""
    spark = spark_engine.session()
    groups = [
        [(1.0, 2.0), (2.0, 4.0), (None, 9.0), (3.0, None), (None, None), (4.0, 8.0)],
        [(1.0, 2.0), (1.0, 3.0), (5.0, None)],
        [(1.0, 2.0), (2.0, 3.0), (math.inf, None), (None, -math.inf)],
    ]
    r = ibis.table({"x": "float64", "y": "float64"}, name="r")
    stat = getattr(r.x, fn)(r.y)
    plan = written_plan(json.dumps(to_substrait(r.aggregate(o=stat))))
    for rows in groups:
        xs, ys = ([pair[k] for pair in rows] for k in (0, 1))
        table = pa.table({"x": pa.array(xs, pa.float64()), "y": pa.array(ys, pa.float64())})
        spark_engine.put_tables({"r": table}, spark)
        got = spark.sql(to_sql(plan, SPARK)).collect()[0].o
        want = lean_values(json.dumps(inline_tables(json.loads(plan), {"r": rows})))[0][0]
        assert got == pytest.approx(want, abs=1e-6), rows


def test_a_decimal_casts_to_the_nearest_double_natively() -> None:
    """Spark's own `CAST` of a decimal to a double is correctly rounded
    (spark-decimal-to-double), so the writer writes it."""
    spark = spark_engine.session()
    rng = random.Random(2824)
    for p, s in [(1, 0), (4, 2), (9, 9), (18, 0), (18, 6), (19, 19), (30, 20), (38, 0), (38, 6),
                 (38, 22), (38, 23), (38, 38)]:  # fmt: skip
        top = 10**p - 1
        units = {0, 1, -1, top, -top}
        with localcontext() as ctx:
            ctx.prec = 120
            for _ in range(40):
                d = float(D(rng.randrange(1, top + 1)).scaleb(-s))
                mid = ((D(d) + D(math.nextafter(d, math.inf))) / 2).scaleb(s)
                low = int(mid.to_integral_value(ROUND_FLOOR))
                units |= {u * rng.choice([1, -1]) for u in (low, low + 1) if u <= top}
            values = [D(u).scaleb(-s) for u in sorted(units)]
        table = pa.table({"i": range(len(values)), "d": pa.array(values, pa.decimal128(p, s))})
        spark_engine.put_tables({"r": table}, spark)
        r = ibis.table({"i": "int64", "d": f"decimal({p}, {s})"}, name="r")
        plan = written_plan(json.dumps(to_substrait(r.select("i", o=r.d.cast("float64")))))
        got = [row.o for row in sorted(spark.sql(to_sql(plan, SPARK)).collect(), key=lambda x: x.i)]
        assert got == [float(v) for v in values], (p, s)


#: The ends of the reference's timestamps (D32), and instants around the epoch
#: and around a 15-minute boundary, before it and after.
TIMES = [None, -62135596800000000, -62135596799999999, -900_000_001, -900_000_000, -1, 0, 1,
         899_999_999, 900_000_000, 1_609_650_367_123_456, 253402300799999999]  # fmt: skip


def _times(build: Any) -> None:
    spark = spark_engine.session()
    # The session time zone is UTC, so the epoch's microseconds are the wall clock.
    values = [None if v is None else EPOCH + dt.timedelta(microseconds=v) for v in TIMES]
    assert spark.conf.get(ZONE) == "UTC"
    _agree_by_row(
        {"ts": pa.timestamp("us")}, [(v,) for v in values], lambda r: r.select("i", o=build(r.ts))
    )


@pytest.mark.parametrize("width", [{"seconds": 1}, {"minutes": 15}, {"days": 1}])
def test_a_bucket_floors_before_the_epoch_too(width: dict) -> None:
    _times(lambda ts: ts.bucket(**width))


def test_strftime_is_written_from_the_date_parts() -> None:
    _times(lambda ts: ts.strftime("%Y-%m-%d %H:%M:%S|%j|%F %T %%|x'y"))


@pytest.mark.parametrize("length", [0, 1, 3, 10, None])
def test_substring_from_a_start_below_one(length: int | None) -> None:
    """Spark counts a negative start from the end, reads 0 as 1 (spark-substring) and raises on
    a `BIGINT` from 2**31 on; the reference takes the positions that exist."""
    starts = [None, -(2**31), -7, -3, -1, 0, 1, 2, 5, 6, 2**31 - 1, 2**31, 2**32 - 1]
    rows = [(s, a) for s in (None, "", "abcde") for a in starts]
    _agree_by_row(
        {"s": pa.string(), "a": pa.int64()},
        rows,
        lambda r: r.select("i", o=r.s.substr(r.a - 1, length)),
    )


def test_sparks_own_substring_counts_position_zero_as_the_first() -> None:
    """`zero_start` is `AS_FIRST` in Spark's profile (D83), and the end of `INT` is in range."""
    spark = spark_engine.session()
    call = "SELECT substring('hello', CAST({} AS BIGINT), 2) AS r"
    got = {a: spark.sql(call.format(a)).collect()[0].r for a in (0, 1, 2**31 - 1)}
    assert got == {0: "he", 1: "he", 2**31 - 1: ""}
    with pytest.raises(Exception, match="CAST_OVERFLOW"):
        spark.sql(call.format(2**31)).collect()


# -- functions the writer composes, or checks beside the engine's own call -----


@pytest.mark.parametrize("bits", [32, 16, 8])
def test_a_narrowing_try_cast_is_null_outside_the_width(bits: int) -> None:
    top = 2 ** (bits - 1)
    values = [None, 0, top - 1, top, -top, -top - 1, 2**63 - 1, -(2**63)]
    _agree_by_row(
        {"x": pa.int64()},
        [(v,) for v in values],
        lambda r: r.select("i", o=r.x.try_cast(f"int{bits}")),
    )


#: Texts with a match at either end, more than one, none, and a final line break, before
#: which Java's `$` also matches (spark-regex).
SEARCHED = [None, "", "ab", "aXb", "b", "xyz", "a\n", "b\n", "abab", "a\r"]


@pytest.mark.parametrize("pattern", ["b", "(a)(X)?b", "^$", "b$", "a."])
def test_a_regular_expressions_match_counts_its_groups(pattern: str) -> None:
    _agree_by_row(
        {"s": pa.string()},
        [(s,) for s in SEARCHED],
        lambda r: match_counts(to_substrait_json(r.select("i", o=r.s.re_search(pattern)))),
    )


@pytest.mark.parametrize(
    ("pattern", "group"), [("(a)(X)?b", 0), ("(a)(X)?b", 2), ("b$", 0), ("a", 3)]
)
def test_a_match_that_is_not_there_is_empty_text(pattern: str, group: int) -> None:
    """A group past the pattern's raises in Spark's own `regexp_extract` (spark-regex)."""
    _agree_by_row(
        {"s": pa.string()},
        [(s,) for s in SEARCHED],
        lambda r: r.select("i", o=r.s.re_extract(pattern, group)),
    )


@pytest.mark.parametrize(
    ("pattern", "replacement"), [("b", "-"), ("(a)(X)?", r"[\2|\1]"), ("b$", "$1"), ("a", "")]
)
def test_a_replaced_match_is_the_references(pattern: str, replacement: str) -> None:
    _agree_by_row(
        {"s": pa.string()},
        [(s,) for s in SEARCHED],
        lambda r: r.select("i", o=r.s.re_replace(pattern, replacement)),
    )


@pytest.mark.parametrize("every", [False, True])
def test_the_first_match_alone_or_every_match_is_replaced(every: bool) -> None:
    """Ibis always replaces every match, so the plan without the flag is its plan less the
    last argument."""

    def build(r: Any) -> str:
        doc = json.loads(to_substrait_json(r.select("i", o=r.s.re_replace("(a)(b)?", r"\2\1-"))))
        (call,) = [
            e["scalarFunction"]
            for rel in values_under(doc, "project")
            for e in rel["expressions"]
            if "scalarFunction" in e
        ]
        assert len(call["arguments"]) == 4
        if not every:
            call["arguments"].pop()
        return json.dumps(doc)

    _agree_by_row({"s": pa.string()}, [(s,) for s in SEARCHED], build)


def test_ilike_folds_case_and_reads_a_trailing_backslash_as_itself() -> None:
    subjects = [None, "", "a", "A\\", "aB", "a\nB", "%", "a_b"]
    patterns = [None, "a", "A%", "a\\", "%b", "a\\%", "\\%", "A\\_B", "_"]
    _agree_by_row(
        {"s": pa.string(), "p": pa.string()},
        [(s, p) for s in subjects for p in patterns],
        lambda r: r.select("i", o=r.s.ilike(r.p)),
    )


def test_repeat_reads_a_negative_count_as_zero() -> None:
    rows = [(s, n) for s in (None, "", "ab", "é") for n in (None, -(2**63), -1, 0, 1, 3)]
    _agree_by_row(
        {"s": pa.string(), "n": pa.int64()},
        [*rows, ("", 2**63 - 1)],
        lambda r: r.select("i", o=r.s.repeat(r.n)),
    )


def test_logb_is_the_quotient_of_two_logarithms() -> None:
    values = [None, 5e-324, 0.5, 2.0, 10.0, 1e308]
    _agree_by_row(
        {"b": pa.float64(), "x": pa.float64()},
        [(b, x) for b in values for x in [*values, 1.0]],
        lambda r: r.select("i", o=r.x.log(r.b)),
    )


def test_the_days_between_two_dates() -> None:
    days = [
        None,
        dt.date(1, 1, 1),
        dt.date(1969, 12, 31),
        dt.date(1970, 1, 1),
        dt.date(9999, 12, 31),
    ]
    _agree_by_row(
        {"a": pa.date32(), "b": pa.date32()},
        [(a, b) for a in days for b in days],
        lambda r: r.select("i", o=r.a.delta(r.b, unit="day")),
    )


@pytest.mark.parametrize(("p", "s"), [(10, 2), (34, 0), (37, 10)])
def test_a_decimals_negation_and_size_are_exact(p: int, s: int) -> None:
    """`-x` rounds past 34 digits, so a wider one is `0 - x` (spark-decimal-negate)."""
    top = D(10**p - 1).scaleb(-s, context=Context(prec=60))
    values = [None, top, top.copy_negate(), D(1).scaleb(-s), D(0).scaleb(-s)]
    for build in (lambda r: -r.d, lambda r: r.d.abs()):
        _agree_by_row(
            {"d": pa.decimal128(p, s)},
            [(v,) for v in values],
            lambda r, f=build: r.select("i", o=f(r)),
        )


def test_a_remainder_by_minus_one_is_zero() -> None:
    """The writer gives a divisor of -1 a branch of its own, for the engines whose
    `MIN % -1` raises; Spark's is 0 as well (spark-int-modulus)."""
    values = [None, 0, 1, -1, 7, -7, 2**63 - 1, -(2**63)]
    _agree_by_row(
        {"a": pa.int64(), "b": pa.int64()},
        [(a, b) for a in values for b in values if b != 0],
        lambda r: r.select("i", o=r.a % r.b),
    )


@pytest.mark.parametrize("check", CHECKS)
def test_a_check_raises_where_the_reference_does(check: str) -> None:
    """Each check the writer holds beside a call (`CHECKS`) raises one step past its bound, where
    the reference raises. The values are Spark's
    own SQL, since Python has no such date."""
    plan, arrow, values = check_plan(check)
    spark = spark_engine.session()
    for value in values:
        assert_reference_raises(plan, value)
        if pa.types.is_timestamp(arrow):
            x = f"CAST(timestamp_micros({value}) AS TIMESTAMP_NTZ)"
        elif pa.types.is_date(arrow):
            x = f"date_from_unix_date({value})"
        else:
            x = f"'{value}'" if arrow == pa.string() else f"CAST({value} AS BIGINT)"
        spark.sql(f"SELECT CAST(0 AS BIGINT) AS i, {x} AS x").createOrReplaceTempView("r")
        with pytest.raises(Exception, match="sverify: "):
            spark.sql(to_sql(written_plan(plan), SPARK)).collect()


def test_the_calendar_functions_of_a_date_inside_the_range() -> None:
    """At the reference's first and last day, each checked function gives its value."""
    days = [
        None,
        dt.date(1, 1, 1),
        dt.date(1969, 12, 31),
        dt.date(2024, 2, 29),
        dt.date(9999, 12, 31),
    ]
    for build in (lambda d: d.cast("timestamp"), lambda d: d.day_of_year()):
        _agree_by_row(
            {"d": pa.date32()}, [(d,) for d in days], lambda r, f=build: r.select("i", o=f(r.d))
        )
