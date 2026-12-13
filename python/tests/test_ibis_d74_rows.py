"""D74's rows five to ten and the cases that need none (ruling 425, #3831):
each asserts Ibis on DuckDB, at the versions `uv.lock` pins, beside the
frontend's value, from the cases the coverage tests' Ibis oracle skips."""

import datetime as dt
import math

import ibis
import pyarrow as pa
import pytest

import sverify as sv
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
    """No row: Ibis's `execute` gives the integer it declares, truncated toward
    zero, the frontend's value; only the raw SQL, `epoch(ts)`, is a double."""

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
