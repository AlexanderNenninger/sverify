"""Polars's named renderings (#2824 R3, ruling 314): each one function the
Polars translation writes as a fixed composition of Polars expressions over
the call's own arguments, against the reference's function (`Rel.eval`)
over the function's edge classes. `docs/trusted-base.md` names each under
row 86's entry, with its fact.

- P2 `greatest`/`least` of doubles (polars-min-max-nan)
- P3 the integer power `ipow` (polars-int-pow-exponent)
- P4 `regexp_extract`, `''` where nothing matches (polars-regex)
- P5 `regexp_replace`'s replacement as the `regex` crate's (polars-regex)
- P6 `replace` of an empty pattern (polars-string-natives, D44)
- P7 `trim` of a NULL character set (polars-trim)
- P8 `reverse` by code points, `ascii`, `repeat` (polars-reverse,
  polars-string-functions-missing)
- P10 `any_match`/`all_match`, Kleene (polars-list-any-null)
- P11 a double to a decimal, half away from zero (polars-decimal-casts)
- P12 `abs` of a double, `-0.0` kept (polars-abs-zero)
- an element of a list, by a slice (polars-list-index)
- a time bucket in integer microseconds (polars-date-parts)
- the temporal, decimal and text functions the translation composes or checks"""

import datetime as dt
import json
import math
import re
from decimal import Decimal
from typing import Any

import ibis
import pyarrow as pa
import pytest

from _pipelines import CHECKS, assert_reference_raises, check_plan, integer_powers, match_counts
from sverify._lean_eval import LeanRaised, inline_tables, lean_values
from sverify._lean_tables import issue_name
from sverify.engine import connect, plan_json, put_table, run_plan, substrait_json, written_plan
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import arrow_rows
from sverify_polars import engine as polars_engine

#: Doubles `lean_values` reads back (it prints six decimals).
DOUBLES = [None, math.nan, -math.nan, 0.0, -0.0, math.inf, -math.inf, 1.0, -1.0, 2.5]
TEXTS = [None, "", "a", "ab", "aXbX", "Ünï", "é", "👩‍💻", "日本語", "$\\", " a ", "xxax"]


def _same(lean: list, got: list) -> None:
    assert len(got) == len(lean)
    for a, b in zip(lean, got, strict=True):
        if isinstance(a, float) and isinstance(b, float) and math.isnan(a):
            assert math.isnan(b), (a, b)
        elif isinstance(a, float) and isinstance(b, float):
            assert a == b and math.copysign(1, a) == math.copysign(1, b), (a, b)
        else:
            assert a == b, (a, b)


def _sql(sql: str, schema: dict[str, pa.DataType], rows: list[tuple]) -> tuple[list, list]:
    """The plan of `sql` over `r` (DuckDB's SQL lifted under the reference):
    `Rel.eval`'s column `o` and Polars's."""
    con = connect()
    names = list(schema)
    table = pa.table({n: pa.array([r[i] for r in rows], schema[n]) for i, n in enumerate(names)})
    put_table(con, "r", table)
    plan = substrait_json(con, sql, "portable")
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"r": rows})))
    got = run_plan(con, written_plan(plan), "polars").column("o").to_pylist()
    return [r[0] for r in lean], got


# P2
@pytest.mark.parametrize("fn", ["greatest", "least"])
def test_p2_greatest_least_of_doubles(fn):
    rows = [(a, b) for a in DOUBLES for b in DOUBLES]
    lean, got = _sql(f"SELECT {fn}(a, b) AS o FROM r", {"a": pa.float64(), "b": pa.float64()}, rows)
    _same(lean, got)


@pytest.mark.parametrize("op", ["=", "<"])
def test_a_comparison_of_doubles(op):
    """One zero and one NaN, above every number and equal to itself."""
    rows = [(a, b) for a in DOUBLES for b in DOUBLES]
    lean, got = _sql(f"SELECT a {op} b AS o FROM r", {"a": pa.float64(), "b": pa.float64()}, rows)
    _same(lean, got)


# P4, P5
@pytest.mark.parametrize(
    "sql",
    ["SELECT regexp_extract(s, '(X)?b', 1) AS o FROM r",
     "SELECT regexp_extract(s, 'z', 0) AS o FROM r",
     "SELECT regexp_extract(s, '(.)$', 1) AS o FROM r",
     "SELECT regexp_replace(s, 'X', '\\0\\0', 'g') AS o FROM r",
     "SELECT regexp_replace(s, 'a', '$1$$\\\\', 'g') AS o FROM r",
     "SELECT regexp_replace(s, '', '-', 'g') AS o FROM r",
     "SELECT regexp_replace(s, '(a)(X)?', '[\\2|\\1]') AS o FROM r"],
)  # fmt: skip
def test_p4_p5_regex_rewrites(sql):
    lean, got = _sql(sql, {"s": pa.string()}, [(s,) for s in TEXTS])
    _same(lean, got)


# P6: the plan's pattern and replacement are constants (`UnFn.replace`).
@pytest.mark.parametrize("pattern", ["''", "'a'", "'xx'", "'X'", "'日本'"])
@pytest.mark.parametrize("replacement", ["'-'", "''", "'$1'"])
def test_p6_replace(pattern, replacement):
    sql = f"SELECT replace(s, {pattern}, {replacement}) AS o FROM r"
    lean, got = _sql(sql, {"s": pa.string()}, [(s,) for s in TEXTS])
    _same(lean, got)


# P7
@pytest.mark.parametrize("fn", ["trim", "ltrim", "rtrim"])
def test_p7_trim_of_a_character_set(fn):
    sets = [None, "", " ", "ax", "Ü", "👩"]
    rows = [(s, c) for s in TEXTS for c in sets]
    lean, got = _sql(f"SELECT {fn}(s, c) AS o FROM r", {"s": pa.string(), "c": pa.string()}, rows)
    _same(lean, got)


# P8: `ascii` raises past ASCII in the reference (`Issue.nonAscii`).
ASCII = [None, "", "a", "ab", "$\\", " a ", "~"]


@pytest.mark.parametrize(("call", "texts"), [("ascii(s)", ASCII), ("repeat(s, n)", TEXTS)])
def test_p8_ascii_repeat(call, texts):
    rows = [(s, n) for s in texts for n in (None, -1, 0, 1, 3)]
    lean, got = _sql(f"SELECT {call} AS o FROM r", {"s": pa.string(), "n": pa.int64()}, rows)
    _same(lean, got)


def _reverse_plan(texts: list) -> tuple:
    con = connect()
    put_table(con, "t", pa.table({"s": pa.array(texts, pa.string())}))
    t = con.table("t")
    return con, plan_json(con, t.select(o=t.s.reverse()))


def test_p8_reverse_by_code_points():
    con, plan = _reverse_plan(ASCII)
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": [(s,) for s in ASCII]})))
    got = run_plan(con, written_plan(plan), "polars").column("o").to_pylist()
    _same([r[0] for r in lean], got)


# P10
LISTS = [None, [], [None], [1], [1, None], [None, 2], [2, 2], [1, 2, 3]]


@pytest.mark.parametrize("quantifier", ["any_match", "all_match"])
@pytest.mark.parametrize("predicate", ["is_not_distinct_from", "equal"])
@pytest.mark.parametrize("value", [2, None])
def test_p10_any_all_match(quantifier, predicate, value):
    """Kleene `any_match`/`all_match` (`HoFn.apply`): Ibis writes
    `contains(v)` as `any_match(l, x -> x IS NOT DISTINCT FROM v)`; the other
    quantifier and `=`, which is NULL on a NULL element, are its plan renamed.
    The producer refuses `contains(NULL)` (#4352 M22), so a NULL `v` is the
    plan of `contains(2)` with its literal made NULL."""
    con = connect()
    put_table(con, "t", pa.table({"l": pa.array(LISTS, pa.list_(pa.int64()))}))
    t = con.table("t")
    doc = json.loads(plan_json(con, t.select(o=t.l.contains(ibis.literal(2, "int64")))))
    if value is None:
        text = json.dumps(doc)
        two = re.findall(r'\{"literal": \{"i64": "?2"?[^{}]*\}\}', text)
        assert len(two) == 1, two
        null = {"literal": {"null": {"i64": {"nullability": "NULLABILITY_NULLABLE"}}}}
        doc = json.loads(text.replace(two[0], json.dumps(null)))
    names = {"any_match": quantifier, "is_not_distinct_from": predicate}
    for e in doc["extensions"]:
        f = e["extensionFunction"]
        f["name"] = names.get(f["name"], f["name"])
    plan = json.dumps(doc)
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": [(v,) for v in LISTS]})))
    got = arrow_rows(run_plan(con, written_plan(plan), "polars"))
    assert sorted(map(repr, got)) == sorted(map(repr, lean))


# P12
def test_p12_abs_of_a_double():
    lean, got = _sql("SELECT abs(a) AS o FROM r", {"a": pa.float64()}, [(a,) for a in DOUBLES])
    _same(lean, got)


# P3: `BinFn.ipow`, exact within 64 bits (Int128, the exponent clipped, the
# sign by parity: polars-int-pow-exponent); overflow and a negative exponent
# raise, as the reference does. `integer_powers` makes the lifted `pow` the
# integer power, as test_polars_shims does.
BASES = [0, 1, -1, 2, -2, 3, 10, -10, 2**31, -(2**31), 2**62, -(2**63)]
EXPONENTS = [0, 1, 2, 31, 32, 62, 63, 64, 65, 200, -1]


def _ipow_plan(con, b: int, e: int) -> str:
    put_table(con, "r", pa.table({"b": pa.array([b], pa.int64()), "e": pa.array([e], pa.int64())}))
    plan = integer_powers(
        json.loads(substrait_json(con, "SELECT pow(b, e) AS o FROM r", "portable"))
    )
    return json.dumps(plan)


@pytest.mark.parametrize("b", BASES)
def test_p3_integer_power(b):
    con = connect()
    for e in EXPONENTS:
        plan = _ipow_plan(con, b, e)
        written = written_plan(plan)
        try:
            want = lean_values(json.dumps(inline_tables(json.loads(plan), {"r": [(b, e)]})))
        except LeanRaised as raised:
            # The reference raises: Polars must raise the same issue (#3736).
            with pytest.raises(polars_engine.RuntimeIssue) as got:
                run_plan(con, written, "polars")
            assert got.value.issue == issue_name(str(raised).rsplit(".", 1)[-1]), (b, e)
            continue
        got = run_plan(con, written, "polars").column("o").to_pylist()
        assert got == [want[0][0]], (b, e)


ELEMENTS = [0, 1, 2, 3, -1, -2, -3, -4, 2**31, 2**32, -(2**32) - 1]


@pytest.mark.parametrize(
    ("dtype", "a", "b"),
    [(pa.int64(), 1, 2), (pa.string(), "a", ""), (pa.list_(pa.int64()), [1, None], [])],
)
def test_an_element_of_a_list(dtype, a, b):
    """`lowering.list_element`: from either end, out of range, of a NULL and an empty list, and
    an element of an element."""
    lists = [[a, b, a], [None], [], None, [None, b], [a, None, b], [b]]
    t = ibis.table({"l": ibis.dtype(pa.list_(dtype))}, name="r")
    expr = t.select(**{f"e{i}": t.l[k] for i, k in enumerate(ELEMENTS)})
    if pa.types.is_list(dtype):
        expr = expr.mutate(inner=t.l[-1][0], past=t.l[0][5])
    plan = written_plan(to_substrait_json(expr))
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"r": [(v,) for v in lists]})))
    con = connect()
    put_table(con, "r", pa.table({"l": pa.array(lists, pa.list_(dtype))}))
    assert arrow_rows(run_plan(con, plan, "polars")) == [tuple(r) for r in lean]


#: The ends of the reference's timestamps (D32), and instants around the epoch
#: and around a 15-minute boundary, before it and after.
TIMES = [None, -62135596800000000, -62135596799999999, -900_000_001, -900_000_000, -1, 0, 1,
         899_999_999, 900_000_000, 1_609_650_367_123_456, 253402300799999999]  # fmt: skip


@pytest.mark.parametrize("width", [{"seconds": 1}, {"minutes": 15}, {"days": 1}])
def test_a_bucket_floors_before_the_epoch_too(width):
    r = ibis.table({"ts": "timestamp"}, name="r")
    plan = written_plan(to_substrait_json(r.select(o=r.ts.bucket(**width))))
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"r": [(v,) for v in TIMES]})))
    con = connect()
    put_table(con, "r", pa.table({"ts": pa.array(TIMES, pa.timestamp("us"))}))
    column = run_plan(con, plan, "polars").column("o")
    assert column.cast(pa.int64()).to_pylist() == [row[0] for row in lean]


# Functions the translation composes, or checks beside the engine's own call.


def _code(v: Any) -> Any:
    """A value as the reference prints it: a timestamp's microseconds since 1970, a date's days."""
    if isinstance(v, dt.datetime):
        return (v.replace(tzinfo=None) - dt.datetime(1970, 1, 1)) // dt.timedelta(microseconds=1)
    if isinstance(v, dt.date):
        return (v - dt.date(1970, 1, 1)).days
    if isinstance(v, dt.timedelta):
        return v // dt.timedelta(microseconds=1)
    return v


def _agree_ibis(build: Any, types: dict[str, tuple[str, pa.DataType]], rows: list[tuple]) -> list:
    """Polars's column `o` of `build(r)` over `rows` is the reference's, row by row; the plan is
    Ibis's, or its text where `build` gives one."""
    full = [(i, *row) for i, row in enumerate(rows)]
    r = ibis.table({"i": "int64", **{n: t for n, (t, _) in types.items()}}, name="r")
    built = build(r)
    plan = built if isinstance(built, str) else to_substrait_json(r.select("i", o=built))
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"r": full})))
    con = connect()
    arrays = {
        n: pa.array([row[k + 1] for row in full], t) for k, (n, (_, t)) in enumerate(types.items())
    }
    put_table(con, "r", pa.table({"i": [row[0] for row in full], **arrays}))
    got = run_plan(con, written_plan(plan), "polars").to_pylist()
    have = [_code(row["o"]) for row in sorted(got, key=lambda row: row["i"])]
    assert have == [row[1] for row in sorted(lean)]
    return have


TS = {"ts": ("timestamp", pa.timestamp("us"))}
DAY = {"d": ("date", pa.date32())}
#: The first and last week of the reference's years, month ends, a leap day, either side of 1970.
DATES = [None, *(dt.date(1, 1, d) for d in range(1, 8)),
         *(dt.date(9999, 12, d) for d in range(25, 32)), dt.date(1969, 12, 31),
         dt.date(1970, 1, 1), dt.date(2020, 12, 31), dt.date(2024, 1, 31), dt.date(2024, 2, 29),
         dt.date(2024, 12, 30)]  # fmt: skip
INSTANTS = [
    *TIMES,
    *(
        _code(dt.datetime.combine(d, t))
        for d in DATES
        if d is not None
        for t in (dt.time(0), dt.time(12, 34, 56, 789_012), dt.time(23, 59, 59, 999_999))
    ),
]
#: The parts of `Time.datePart`, by Ibis's name.
PARTS = ["year", "quarter", "month", "week_of_year", "day", "day_of_year", "hour", "minute",
         "second", "millisecond", "microsecond"]  # fmt: skip


@pytest.mark.parametrize("part", [*PARTS, "day_of_week"])
def test_a_timestamps_and_a_dates_parts(part):
    def of(x):
        return x.day_of_week.index() if part == "day_of_week" else getattr(x, part)()

    _agree_ibis(lambda r: of(r.ts), TS, [(v,) for v in INSTANTS])
    if part not in ("hour", "minute", "second", "millisecond", "microsecond"):
        _agree_ibis(lambda r: of(r.d), DAY, [(v,) for v in DATES])


@pytest.mark.parametrize("unit", ["Y", "Q", "M", "W", "D", "h", "m", "s", "ms", "us"])
def test_a_timestamps_and_a_dates_truncations(unit):
    _agree_ibis(lambda r: r.ts.truncate(unit), TS, [(v,) for v in INSTANTS])
    if unit in "YQMWD":
        _agree_ibis(lambda r: r.d.truncate(unit), DAY, [(v,) for v in DATES])


def test_a_timestamps_date_and_time_of_day():
    rows = [(v,) for v in INSTANTS]
    _agree_ibis(lambda r: r.ts.date(), TS, rows)
    # A TIME prints as its microseconds, so it is read by its parts, moved past midnight too.
    for part in ("hour", "minute", "second", "microsecond"):
        _agree_ibis(lambda r, p=part: getattr(r.ts.time(), p)(), TS, rows)
        hour = ibis.interval(hours=1)
        _agree_ibis(lambda r, p=part, h=hour: getattr(r.ts.time() + h, p)(), TS, rows)
        _agree_ibis(lambda r, p=part, h=hour: getattr(r.ts.time() - h, p)(), TS, rows)


@pytest.mark.parametrize("months", [1, -1, 12, -12])
def test_months_added_clamp_to_the_months_end(months):
    m = ibis.interval(months=abs(months))
    inside = [d for d in DATES if d is None or 1 < d.year < 9999]

    def moved(x):
        return x + m if months > 0 else x - m

    _agree_ibis(lambda r: moved(r.d), DAY, [(v,) for v in inside])
    at = [
        None if d is None else dt.datetime.combine(d, dt.time(12, 34, 56, 789_012)) for d in inside
    ]
    _agree_ibis(lambda r: moved(r.ts), TS, [(v,) for v in at])


def test_days_added_and_the_days_between():
    inside = [(d,) for d in DATES if d is None or 1 < d.year < 9999]
    for days in (ibis.interval(days=1), ibis.interval(weeks=1)):
        _agree_ibis(lambda r, n=days: r.d + n, DAY, inside)
        _agree_ibis(lambda r, n=days: r.d - n, DAY, inside)
    two = {"a": DAY["d"], "b": DAY["d"]}
    _agree_ibis(lambda r: r.a.delta(r.b, unit="day"), two, [(a, b) for a in DATES for b in DATES])


def test_a_timestamp_plus_an_interval():
    inside = [(v,) for v in INSTANTS if v is None or abs(v) < 2 * 10**15]
    for by in (ibis.interval(hours=1), ibis.interval(days=1), ibis.interval(microseconds=1)):
        _agree_ibis(lambda r, k=by: r.ts + k, TS, inside)
        _agree_ibis(lambda r, k=by: r.ts - k, TS, inside)


def test_the_negation_of_an_integer():
    rows = [(v,) for v in (None, 0, 1, -1, 2**63 - 1, -(2**63 - 1))]
    _agree_ibis(lambda r: -r.x, {"x": ("int64", pa.int64())}, rows)


@pytest.mark.parametrize("bits", [32, 16, 8])
def test_a_try_cast_is_null_outside_the_type(bits):
    top = 2 ** (bits - 1)
    values = [None, 0, top - 1, top, -top, -top - 1, 2**63 - 1, -(2**63)]
    ints = {"x": ("int64", pa.int64())}
    _agree_ibis(lambda r: r.x.try_cast(f"int{bits}"), ints, [(v,) for v in values])


def test_a_try_cast_of_a_double_is_null_where_it_has_no_integer():
    values = [*DOUBLES, 1.9, -1.9, 2.0**63, -(2.0**63), 9223372036854774784.0, 1e300]
    doubles = {"x": ("float64", pa.float64())}
    _agree_ibis(lambda r: r.x.try_cast("int64"), doubles, [(v,) for v in values])


@pytest.mark.parametrize("pattern", ["b", "(a)(X)?b", "^$", "$"])
def test_a_regular_expressions_match_counts_its_groups(pattern):
    def counted(r):
        return match_counts(to_substrait_json(r.select("i", o=r.s.re_search(pattern))))

    texts = [None, "", "ab", "aXb", "b", "xyz", "a\n"]
    got = _agree_ibis(counted, {"s": ("string", pa.string())}, [(s,) for s in texts])
    assert max(c or 0 for c in got) >= 1


@pytest.mark.parametrize("pattern", ["a", "A%", "a\\", "%b", "a\\%", "\\%", "A\\_B", "_", ""])
def test_ilike_folds_case(pattern):
    subjects = [None, "", "a", "A\\", "aB", "a\nB", "%", "a_b"]
    _agree_ibis(
        lambda r: r.s.ilike(pattern), {"s": ("string", pa.string())}, [(s,) for s in subjects]
    )


def test_decimal_results_at_their_types_digits():
    top = Decimal("99999999.99")
    values = [None, top, -top, Decimal("0.00"), Decimal("1.25"), Decimal("-0.05")]
    d = ("decimal(10, 2)", pa.decimal128(10, 2))
    rows = [(a, b) for a in values for b in values]
    for build in (lambda r: r.a + r.b, lambda r: r.a - r.b, lambda r: r.a * r.b):
        _agree_ibis(build, {"a": d, "b": d}, rows)
    fits = [(a, b) for a, b in rows if a is None or abs(a) < 10**7]
    for to in ("decimal(12, 4)", "decimal(9, 1)", "decimal(8, 0)"):
        _agree_ibis(lambda r, t=to: r.a.cast(t), {"a": d, "b": d}, fits)
    _agree_ibis(
        lambda r: r.x.cast("decimal(20, 1)"), {"x": ("int64", pa.int64())}, [(None,), (-7,)]
    )


@pytest.mark.parametrize("fn", ["covar_pop(x, y)", "covar_samp(x, y)", "corr(x, y)"])
def test_a_pair_with_a_null_part_is_left_out(fn):
    groups = [
        [(1.0, 2.0), (2.0, 4.0), (None, 9.0), (3.0, None), (None, None), (4.0, 8.0)],
        [(1.0, 2.0), (1.0, 3.0), (5.0, None)],  # a flat side: `corr` is NULL
        [(1.0, 2.0), (2.0, 3.0), (math.inf, None), (None, -math.inf)],  # no domain error
    ]
    for rows in groups:
        lean, got = _sql(f"SELECT {fn} AS o FROM r", {"x": pa.float64(), "y": pa.float64()}, rows)
        assert got == pytest.approx(lean, abs=1e-6), rows


@pytest.mark.parametrize("check", [c for c in CHECKS if c != "levenshtein"])
def test_a_check_raises_where_the_reference_does(check: str, monkeypatch: Any) -> None:
    """Each check the writer holds beside a call (`CHECKS`) raises one step past its bound, where
    the reference raises. Sverify refuses such dates and timestamps
    when it reads a table, so they are put past that check here."""
    monkeypatch.setattr("sverify.engine._check_calendar", lambda _table: None)
    plan, arrow, values = check_plan(check)
    for value in values:
        assert_reference_raises(plan, value)
        con = connect()
        put_table(con, "r", pa.table({"i": [0], "x": pa.array([value], arrow)}))
        with pytest.raises(Exception, match="flagged row"):
            run_plan(con, written_plan(plan), "polars")
