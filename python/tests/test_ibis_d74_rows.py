"""D74's rows five to nineteen and the cases that need none (rulings 425, 465,
466 and 467): each asserts Ibis on DuckDB, at the versions `uv.lock` pins,
beside the frontend's value. Rows five to ten come from the cases the coverage
tests' Ibis oracle skips, rows eleven to nineteen from Codex's review."""

import datetime as dt
import decimal
import math

import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify.errors import UnsupportedError
from sverify.plan_json import ProducerUnsupported


def ibis_on_duckdb(table: pa.Table, build) -> list[dict]:
    """Ibis on DuckDB's rows of `build` over `table` as `t`."""
    return ibis.duckdb.connect().execute(build(ibis.memtable(table))).to_dict("records")


def frontend(table: pa.Table, build) -> list[dict]:
    """The frontend's rows of `build` over `table` as `t`, run on DuckDB."""
    con = sv.connect()
    con.put("t", table)
    report = sv.verify(build(con.table("t")), on_inferred="ignore")
    return report.run(con, "duckdb", unverified=True).to_pylist()


TS = pa.table(
    {
        "ts": pa.array(
            [
                dt.datetime(1969, 12, 31, 23, 59, 59, 500000),
                dt.datetime(1970, 1, 1, 0, 0, 1, 700000),
                dt.datetime(2024, 5, 5, 13, 45, 1),
            ],
            pa.timestamp("us"),
        )
    }
)


def test_row_5_time_truncate():
    def build(t):
        return t.select(x=t.ts.time().truncate("h"))

    with pytest.raises(Exception):  # noqa: B017 - IB-2: DuckDB has no date_trunc of a TIME
        ibis_on_duckdb(TS, build)
    ours = frontend(TS, build)
    assert [r["x"] for r in ours] == [dt.time(23), dt.time(0), dt.time(13)]


def test_row_6_date_minus_date():
    day0 = ibis.date("1970-01-01")

    def build(t):
        return t.filter(t.ts.date() - day0 > ibis.interval(days=3))

    with pytest.raises(Exception):  # noqa: B017 - IB-15: a day count compared with an interval
        ibis_on_duckdb(TS, build)
    ours = frontend(TS, build)
    assert [r["ts"] for r in ours] == [dt.datetime(2024, 5, 5, 13, 45, 1)]


def test_row_7_a_left_shift_of_a_negative_number():
    q = pa.table({"qty": pa.array([-3, 5], pa.int64())})

    def build(t):
        return t.select(a=t.qty << 1)

    with pytest.raises(Exception, match="left-shift negative"):  # duckdb-R15-shift-left
        ibis_on_duckdb(q, build)
    ours = frontend(q, build)
    assert [r["a"] for r in ours] == [-6, 10]


def test_row_8_corr_of_one_pair_or_a_flat_side():
    g = pa.table(
        {
            "name": ["a", "b", "b", "c", "c"],
            "amount": [1.0, 2.0, 3.0, 4.0, 4.0],
            "qty": pa.array([1, 5, 6, 7, 8], pa.int64()),
        }
    )

    def build(t):
        return t.group_by("name").aggregate(r=t.amount.corr(t.qty, how="pop"))

    ibis_rows, ours = ibis_on_duckdb(g, build), frontend(g, build)
    ibis_r = {r["name"]: r["r"] for r in ibis_rows}
    ours_r = {r["name"]: r["r"] for r in ours}
    assert math.isnan(ibis_r["a"]) and math.isnan(ibis_r["c"])
    assert ours_r["a"] is None and ours_r["c"] is None
    assert ibis_r["b"] == pytest.approx(ours_r["b"])


def test_row_9_sign_of_nan():
    a = pa.table({"amount": [math.nan, -2.0, 0.0, 3.0]})

    def build(t):
        return t.select(x=t.amount.sign())

    ibis_rows, ours = ibis_on_duckdb(a, build), frontend(a, build)
    assert [r["x"] for r in ibis_rows] == [0.0, -1.0, 0.0, 1.0]  # duckdb-sign-nan
    assert math.isnan(ours[0]["x"]) and [r["x"] for r in ours[1:]] == [-1.0, 0.0, 1.0]


def test_row_10_argmin_and_argmax_with_nulls():
    m = pa.table(
        {
            "name": ["a", "a", "b", "b"],
            "qty": pa.array([None, 7, None, None], pa.int64()),
            "amount": [1.0, 2.0, None, 1.0],
            "id": pa.array([1, 2, 3, 4], pa.int64()),
        }
    )

    def build(t):
        return t.group_by("name").aggregate(a=t.qty.argmin(t.amount), b=t.id.argmax(t.qty))

    ibis_rows, ours = ibis_on_duckdb(m, build), frontend(m, build)
    ibis_ab = {r["name"]: (r["a"], r["b"]) for r in ibis_rows}
    ours_ab = {r["name"]: (r["a"], r["b"]) for r in ours}
    # Ibis's FIRST(x ORDER BY y) keeps the NULL x at the smallest y, and gives
    # a value where every y is NULL (IB-3); the frontend skips both.
    assert ibis_ab["a"][0] is None or math.isnan(ibis_ab["a"][0])
    assert ibis_ab["b"][1] == 3
    assert ours_ab == {"a": (7, 2), "b": (None, None)}


def test_epoch_seconds_agrees_under_ibis_execute():
    """No row at the result: Ibis's `execute` gives the integer it declares,
    truncated toward zero, the frontend's value. Inside an expression the raw
    SQL, `epoch(ts)`, is a double: row 12."""

    def build(t):
        return t.select(x=t.ts.epoch_seconds())

    ibis_rows, ours = ibis_on_duckdb(TS, build), frontend(TS, build)
    assert [r["x"] for r in ibis_rows] == [0, 1, 1714916701]
    assert [r["x"] for r in ours] == [0, 1, 1714916701]


def test_find_in_set_agrees():
    """No row: NULL for NULL and -1 for an absent value on both sides."""
    s = pa.table({"name": ["bob", "carl", None, "ada"]})

    def build(t):
        return t.select(x=t.name.find_in_set(["bob", "ada"]))

    ibis_rows, ours = ibis_on_duckdb(s, build), frontend(s, build)
    norm = [None if v is None or v != v else int(v) for v in (r["x"] for r in ibis_rows)]
    assert norm == [r["x"] for r in ours] == [0, -1, None, 1]


def test_find_from_a_literal_start_agrees_and_another_start_is_refused():
    f = pa.table({"name": ["abcabc", None], "qty": pa.array([-2, 1], pa.int64())})

    def build(t):
        return t.select(x=t.name.find("a", 2))

    ibis_rows, ours = ibis_on_duckdb(f, build), frontend(f, build)
    assert [r["x"] for r in ibis_rows] == [r["x"] for r in ours] == [3, -1]
    t = ibis.table({"name": "string", "qty": "int64"}, name="t")
    for start in (t.qty, -2):
        with pytest.raises(ProducerUnsupported, match="non-negative integer literal"):
            sv.verify(t.select(x=t.name.find("a", start)))


def narrow(width: int, *values: int) -> pa.Table:
    return pa.table({"a": pa.array(values, getattr(pa, f"int{width}")())})


#: Each operation of row 11, on a column or an int, with an operand whose result fits the
#: operands' width and one whose result is past it, for the width's largest value `hi`.
NARROW_EDGES = {
    "+": (lambda a: a + 1, lambda hi: hi - 1, lambda hi: hi),
    "-": (lambda a: -a - 2, lambda hi: hi - 1, lambda hi: hi),
    "*": (lambda a: a * 2, lambda hi: hi // 2, lambda hi: hi // 2 + 1),
}


@pytest.mark.parametrize("op", NARROW_EDGES)
@pytest.mark.parametrize("width", [8, 16, 32])
def test_row_11_narrow_integer_arithmetic(width, op):
    """Ruling 465: inside the operands' width both give the value; past it and
    inside Ibis's wider result type, Ibis on DuckDB raises at the operands' width
    (duckdb-coerce-int-literal-width, IB-18) and the frontend gives the value. A
    cast of an operand to the result type makes both agree."""
    f, fits, past = NARROW_EDGES[op]
    hi = 2 ** (width - 1) - 1

    def build(t):
        return t.select(x=f(t.a))

    ok = narrow(width, fits(hi))
    assert [r["x"] for r in ibis_on_duckdb(ok, build)] == [r["x"] for r in frontend(ok, build)]
    over = narrow(width, past(hi))
    with pytest.raises(Exception, match=f"Overflow in .* of INT{width} "):  # noqa: B017
        ibis_on_duckdb(over, build)
    (ours,) = [r["x"] for r in frontend(over, build)]
    assert ours == f(past(hi))
    assert abs(ours) > hi

    def cast(t):
        return t.select(x=f(t.a.cast(f(t.a).type())))

    assert [r["x"] for r in ibis_on_duckdb(over, cast)] == [r["x"] for r in frontend(over, cast)]


HALF = pa.table(
    {
        "ts": pa.array(
            [
                dt.datetime(1970, 1, 1, 0, 0, 0, 500000),
                dt.datetime(1970, 1, 1, 0, 0, 1),
                dt.datetime(1969, 12, 31, 23, 59, 59, 500000),
            ],
            pa.timestamp("us"),
        )
    }
)


def test_row_12_epoch_seconds_inside_an_expression():
    """Ruling 466: the frontend reads the integer Ibis declares, truncated toward
    zero; Ibis's DuckDB SQL keeps the fraction of the second (IB-19). The two
    agree on whole seconds, and once the timestamp is truncated to seconds."""

    def at(seconds):
        return lambda t: t.filter(t.ts.epoch_seconds() == seconds)

    def ts(rows):
        return [r["ts"] for r in rows]

    assert ts(ibis_on_duckdb(HALF, at(0))) == []
    assert ts(frontend(HALF, at(0))) == [HALF["ts"][0].as_py(), HALF["ts"][2].as_py()]
    assert ts(ibis_on_duckdb(HALF, at(1))) == ts(frontend(HALF, at(1))) == [HALF["ts"][1].as_py()]

    def twice(t):
        return t.select(x=t.ts.truncate("s").epoch_seconds() * 2)

    assert [r["x"] for r in ibis_on_duckdb(HALF, twice)] == [0, 2, -2]
    assert [r["x"] for r in frontend(HALF, twice)] == [0, 2, -2]


def decimals(*values: str) -> pa.Table:
    return pa.table({"d": pa.array([decimal.Decimal(v) for v in values], pa.decimal128(10, 2))})


def test_row_13_a_decimal_mean():
    """Ruling 466: the frontend's mean of a `decimal(10, 2)` is the exact mean at
    six places; Ibis's DuckDB SQL has a double `AVG`, which it compares inside an
    expression and rounds to the declared scale at the result (IB-20). The two
    agree on a mean exact at two places, and once the mean is cast to
    `decimal(14, 6)`; a cast to the declared type changes nothing in Ibis."""
    thirds, exact = decimals("0", "0", "1"), decimals("0", "1", "0.5")

    def above(t):
        return t.aggregate(x=t.d.mean() > 0.333333, m=t.d.mean())

    def rows(rows):
        return [(r["x"], r["m"]) for r in rows]

    assert rows(ibis_on_duckdb(thirds, above)) == [(True, decimal.Decimal("0.33"))]
    assert rows(frontend(thirds, above)) == [(False, decimal.Decimal("0.333333"))]
    assert rows(ibis_on_duckdb(exact, above)) == rows(frontend(exact, above)) == [(True, 0.5)]

    for ty, theirs in (("decimal(10, 2)", True), ("decimal(14, 6)", False)):

        def cast(t, ty=ty):
            return t.aggregate(x=t.d.mean().cast(ty) > 0.333333)

        assert [r["x"] for r in ibis_on_duckdb(thirds, cast)] == [theirs]
        assert [r["x"] for r in frontend(thirds, cast)] == [False]


def test_row_14_round_of_a_double_at_a_tie_of_the_double_product():
    """`2.675 * 100` is `267.5` as a double, and the exact product is below it:
    DuckDB's `round` lets the exact product decide (duckdb-round-digits-3), the
    reference rounds the double product half away from zero (ruling 467).
    Under `semantics="duckdb"` the digits are refused."""
    x = pa.table({"x": [2.675, 0.125]})

    def build(t):
        return t.select(r=t.x.round(2))

    assert ibis_on_duckdb(x, build) == [{"r": 2.67}, {"r": 0.13}]
    assert frontend(x, build) == [{"r": 2.68}, {"r": 0.13}]
    t = ibis.table({"x": "float64"}, name="t")
    with pytest.raises(UnsupportedError, match="duckdb-round-digits-3"):
        sv.verify(build(t), semantics="duckdb")


def test_row_15_typeof_names_the_type_ibis_declares():
    """`length` is `int32` in Ibis and a `BIGINT` in DuckDB: the frontend's
    `typeof` names the type it computes at, on every engine (ruling 467)."""
    s = pa.table({"s": ["hello"]})

    def build(t):
        return t.select(n=t.s.length()).select(x=lambda u: u.n.typeof())

    assert ibis_on_duckdb(s, build) == [{"x": "BIGINT"}]
    assert frontend(s, build) == [{"x": "INTEGER"}]


def test_row_16_a_decimal_with_a_double():
    """Ibis declares `d * f` as the decimal, and `execute` rounds the double
    its SQL computes to it; the frontend returns the double, and the report
    says so (ruling 467, IB-21)."""
    d = pa.table({"d": pa.array([decimal.Decimal("0.75")], pa.decimal128(10, 2)), "f": [0.5]})

    def build(t):
        return t.select(x=t.d * t.f)

    assert ibis_on_duckdb(d, build) == [{"x": decimal.Decimal("0.38")}]
    assert frontend(d, build) == [{"x": 0.375}]


def test_row_17_corr_of_a_sample():
    """Ibis's DuckDB compiler implements only `how="pop"`; a correlation is
    the same number for a sample and a population (ruling 467)."""
    c = pa.table({"a": [1.0, 2.0, 3.0], "b": [1.0, 3.0, 2.0]})
    with pytest.raises(Exception, match="only implements `pop`"):
        ibis_on_duckdb(c, lambda t: t.aggregate(c=t.a.corr(t.b)))
    pop = ibis_on_duckdb(c, lambda t: t.aggregate(c=t.a.corr(t.b, how="pop")))
    assert frontend(c, lambda t: t.aggregate(c=t.a.corr(t.b))) == pop == [{"c": 0.5}]


def test_row_18_an_integer_past_32_bits_cast_to_seconds():
    """Ibis's SQL casts the count to `INTEGER` first and raises past 32 bits;
    the reference adds the seconds (ruling 467, IB-22)."""
    n = pa.table(
        {
            "n": pa.array([3_000_000_000, 2], pa.int64()),
            "ts": pa.array([dt.datetime(2000, 1, 1)] * 2, pa.timestamp("us")),
        }
    )

    def build(t):
        return t.select(x=t.ts + t.n.cast("interval('s')"))

    with pytest.raises(Exception, match="out of range for the destination type INT32"):
        ibis_on_duckdb(n, build)
    assert frontend(n, build) == [
        {"x": dt.datetime(2095, 1, 24, 5, 20)},
        {"x": dt.datetime(2000, 1, 1, 0, 0, 2)},
    ]
    small = n.slice(1)
    assert ibis_on_duckdb(small, build) == [{"x": dt.datetime(2000, 1, 1, 0, 0, 2)}]


def test_row_19_microseconds_as_a_timestamp():
    """Ibis's DuckDB compiler refuses `as_timestamp("us")`, the reference's own
    unit (D61): the frontend gives the instant (ruling 467, IB-23)."""
    e = pa.table({"e": pa.array([1_700_000_000_123_456], pa.int64())})

    def build(t):
        return t.select(x=t.e.as_timestamp("us"))

    with pytest.raises(Exception, match="'us' unit is not supported"):
        ibis_on_duckdb(e, build)
    assert frontend(e, build) == [{"x": dt.datetime(2023, 11, 14, 22, 13, 20, 123456)}]


def test_first_and_last_over_a_window_keep_nulls():
    """IB-24: Ibis's SQL drops `include_null=False` from `first` and `last` over a
    window, and the frontend reads them as that SQL does. Outside a window both
    skip NULLs. A fixed Ibis fails this test: then the frontend follows it."""
    t = pa.table({"i": [1, 2, 3, 4], "x": pa.array([10, None, 40, None], pa.int64())})

    def last(t):
        w = ibis.cumulative_window(order_by=t.i)
        return t.select(t.i, v=t.x.last(include_null=False).over(w)).order_by("i")

    def first(t):
        w = ibis.window(order_by=ibis.desc(t.i), rows=(None, 0))
        return t.select(t.i, v=t.x.first(include_null=False).over(w)).order_by("i")

    def last_of_all(t):
        return t.aggregate(v=t.x.last(include_null=False, order_by=t.i))

    def values(rows: list[dict]) -> list:
        return [None if v is None or v != v else int(v) for v in (r["v"] for r in rows)]

    # Skipping NULLs would give [10, 10, 40, 40] and [40, 40, 40, None].
    for build, keeps_nulls in ((last, [10, None, 40, None]), (first, [None] * 4)):
        assert values(ibis_on_duckdb(t, build)) == keeps_nulls, build.__name__
        assert values(frontend(t, build)) == keeps_nulls, build.__name__
    assert values(ibis_on_duckdb(t, last_of_all)) == values(frontend(t, last_of_all)) == [40]
