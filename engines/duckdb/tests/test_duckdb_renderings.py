"""DuckDB's named renderings (ruling 314, #2824): each writer hook that composes
DuckDB's functions for one model function, run on DuckDB against the reference
(`Rel.eval`) past the edge it compensates. `Lowering.duckdbRenderings` names
them and `docs/trusted-base.md` lists them. `ddiv`, `round(x, d)` and the
integer `AVG` have tests of their own."""

from __future__ import annotations

import datetime as dt
import json
import math
import random
from collections.abc import Callable
from dataclasses import replace
from decimal import ROUND_FLOOR, Decimal, localcontext
from pathlib import Path
from typing import Any

import duckdb
import ibis
import pyarrow as pa
import pytest

from sverify._fired import fired_check
from sverify._lean_eval import inline_tables, lean_values
from sverify.engine import connect, plan_json, put_table, run_plan, substrait_json, written_plan
from sverify.ibis_substrait import to_substrait_json
from sverify_duckdb import dialect


def _both(sql: str, schema: dict[str, pa.DataType], rows: list[tuple]) -> tuple[list, list]:
    """The column `o` of `sql` over `r`: the reference's and DuckDB's, by the
    row number `i` in the first column."""
    con = connect()
    names = list(schema)
    columns = {n: pa.array([r[i] for r in rows], schema[n]) for i, n in enumerate(names)}
    put_table(con, "r", pa.table(columns))
    plan = substrait_json(con, sql, "portable")
    lean = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"r": rows}))))
    got = run_plan(con, written_plan(plan), "duckdb").to_pylist()
    return [r[1] for r in lean], [r["o"] for r in sorted(got, key=lambda r: r["i"])]


def _agree(sql: str, schema: dict[str, pa.DataType], rows: list[tuple]) -> list:
    want, got = _both(sql, schema, [(i, *r) for i, r in enumerate(rows)])
    assert got == want, sql
    return got


def _typed(**types: pa.DataType) -> dict[str, pa.DataType]:
    return {"i": pa.int64(), **types}


def test_list_contains_of_a_null_needle_is_null() -> None:
    """DuckDB 2.0.1's `list_contains([], NULL)` is FALSE (duckdb-list-contains-null)."""
    lists = [None, [], [1], [None], [1, None]]
    rows = [(a, x) for a in lists for x in (None, 1, 2)]
    got = _agree(
        "SELECT i, list_contains(l, x) AS o FROM r",
        _typed(l=pa.list_(pa.int64()), x=pa.int64()),
        rows,
    )
    assert got[rows.index(([], None))] is None


@pytest.mark.parametrize("fn", ["covar_pop(x, y)", "covar_samp(x, y)", "corr(x, y)"])
def test_a_pair_with_a_null_part_is_left_out(fn: str) -> None:
    """`pair` is NULL where either part is, where `list_value(a, NULL)` keeps
    the NULL (duckdb-list-value-null). The writer counts the pairs and
    reads a side's `MIN` and `MAX`, so a half-NULL pair must not be one: an
    `x` that differs, and an infinite one, only beside a NULL."""
    groups = [
        [(1.0, 2.0), (2.0, 4.0), (None, 9.0), (3.0, None), (None, None), (4.0, 8.0)],
        [(1.0, 2.0), (1.0, 3.0), (5.0, None)],  # a flat side: `corr` is NULL
        [(1.0, 2.0), (2.0, 3.0), (math.inf, None), (None, -math.inf)],  # no domain error
    ]
    for rows in groups:
        # `lean_values` prints a double with six decimals.
        want, got = _both(
            f"SELECT i, o FROM (SELECT 0 AS i, {fn} AS o FROM r)",
            _typed(x=pa.float64(), y=pa.float64()),
            [(i, *r) for i, r in enumerate(rows)],
        )
        assert got == pytest.approx(want, abs=1e-6), rows


def test_substring_from_a_start_below_one() -> None:
    """DuckDB counts a negative start from the end (duckdb-R13); the reference
    takes the characters at the positions `a … a+n-1` that exist."""
    starts = [None, -(2**31), -7, -3, -1, 0, 1, 2, 5, 6, 2**31 - 1]
    lengths = [0, 1, 3, 10]
    rows = [(s, a) for s in (None, "", "abcde") for a in starts]
    schema = _typed(s=pa.string(), a=pa.int64())
    for n in lengths:
        _agree(f"SELECT i, substring(s, a, {n}) AS o FROM r", schema, rows)
    _agree("SELECT i, substring(s, a) AS o FROM r", schema, rows)


@pytest.mark.parametrize("op", ["=", "<", ">", "<=", ">="])
def test_decimals_of_different_scales_compare_past_what_one_cast_holds(op: str) -> None:
    """DuckDB casts both sides to one `DECIMAL(38, 10)` and raises on 38 nines
    (duckdb-decimal-compare-scale)."""
    big, small = Decimal("9" * 38), Decimal("-" + "9" * 38)
    wide = [None, big, small, Decimal(0), Decimal(2), Decimal(-2)]
    fine = [None, Decimal("1.5000000000"), Decimal("-2.0000000000"), Decimal("2.0000000001"),
            Decimal("0E-10")]  # fmt: skip
    rows = [(a, b) for a in wide for b in fine]
    schema = _typed(a=pa.decimal128(38, 0), b=pa.decimal128(38, 10))
    _agree(f"SELECT i, a {op} b AS o FROM r", schema, rows)
    _agree(f"SELECT i, b {op} a AS o FROM r", schema, rows)


LITERALS = ["1", "-1", "0", "1.5", "-2.50", "999.99", "-999.99", "1000", "1.005", "-1000.01"]
"""Constants against a `DECIMAL(5, 2)` column: integers, a lower-scale and a same-scale
decimal, a negative one, the largest the column holds (`999.99`) and one past it
(`1000`, which takes the unscaled form), and a finer one (`1.005`)."""


@pytest.mark.parametrize("op", ["=", "<", ">", "<=", ">=", "<>"])
def test_a_decimal_column_against_a_constant_equals_the_reference(op: str) -> None:
    """A constant that fits the column's type is compared in that type, with the
    constant on either side and a NULL column value; one past it or finer than
    it keeps the unscaled form (duckdb-decimal-compare-scale)."""
    values = [None, Decimal("0.00"), Decimal("1.00"), Decimal("-1.00"), Decimal("1.50"),
              Decimal("-2.50"), Decimal("999.99"), Decimal("-999.99"), Decimal("1.01")]  # fmt: skip
    rows = [(v,) for v in values]
    for c in LITERALS:
        schema = _typed(a=pa.decimal128(5, 2))
        _agree(f"SELECT i, a {op} {c} AS o FROM r", schema, rows)
        _agree(f"SELECT i, {c} {op} a AS o FROM r", schema, rows)


def test_between_constants_equals_the_reference() -> None:
    rows = [
        (v,) for v in [None, Decimal("0.99"), Decimal("1.00"), Decimal("50.00"), Decimal("50.01")]
    ]
    _agree("SELECT i, a BETWEEN 1 AND 50 AS o FROM r", _typed(a=pa.decimal128(15, 2)), rows)


def test_a_constant_that_fits_is_written_without_the_unscaled_form() -> None:
    from sverify.sql.core import Dec
    from sverify_duckdb.dialect import DUCKDB

    fits = DUCKDB.decimal_compare("lt", "x", Dec(5, 2), "1", "int", (None, (1, 0)))
    assert "HUGEINT" not in fits and "DECIMAL(5, 2)" in fits
    past = DUCKDB.decimal_compare("lt", "x", Dec(5, 2), "1000", "int", (None, (1000, 0)))
    assert "HUGEINT" in past


def _agree_ibis(expr: ibis.Table, columns: dict[str, pa.DataType], rows: list[tuple]) -> None:
    """The column `o` of an Ibis `expr` over `r`, by the row number `i`."""
    plan = written_plan(to_substrait_json(expr))
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"r": rows})))
    con = connect()
    arrays = {n: pa.array([x[k] for x in rows], t) for k, (n, t) in enumerate(columns.items())}
    put_table(con, "r", pa.table(arrays))
    got = run_plan(con, plan, "duckdb").to_pylist()
    have = [_micros(r["o"]) for r in sorted(got, key=lambda r: r["i"])]
    assert have == [x[1] for x in sorted(lean)]


def _micros(v: object) -> object:
    """A timestamp as the reference prints it, its microseconds since 1970."""
    if isinstance(v, dt.datetime):
        return (v - dt.datetime(1970, 1, 1)) // dt.timedelta(microseconds=1)
    return v


#: The ends of the reference's timestamps (D32), and instants around the epoch
#: and around a 15-minute boundary, before it and after.
TIMES = [None, -62135596800000000, -62135596799999999, -900_000_001, -900_000_000, -1, 0, 1,
         899_999_999, 900_000_000, 1_609_650_367_123_456, 253402300799999999]  # fmt: skip


def _times(build: Callable[[Any], Any]) -> None:
    r = ibis.table({"i": "int64", "ts": "timestamp"}, name="r")
    columns = {"i": pa.int64(), "ts": pa.timestamp("us")}
    _agree_ibis(r.select("i", o=build(r.ts)), columns, list(enumerate(TIMES)))


@pytest.mark.parametrize("width", [{"seconds": 1}, {"minutes": 15}, {"days": 1}])
def test_a_bucket_floors_before_the_epoch_too(width: dict) -> None:
    """`Time.bucket` in integer microseconds: DuckDB's `%` takes the dividend's
    sign, so the written floor adds the width and takes `%` again."""
    _times(lambda ts: ts.bucket(**width))


def test_strftime_is_written_from_the_date_parts() -> None:
    """`Time.strftime` of the reference's fields, the year padded to four digits."""
    _times(lambda ts: ts.strftime("%Y-%m-%d %H:%M:%S|%j|%F %T %%|x'y"))


def test_like_of_a_pattern_ending_in_a_backslash() -> None:
    """DuckDB refuses a pattern that ends in a lone escape; the written pattern
    doubles it, a literal backslash as the reference reads it."""
    subjects = [None, "", "a", "a\\", "ab", "a\\\\"]
    patterns = [None, "a", "a\\", "a\\\\", "a\\\\\\", "%\\", "_\\"]
    rows = [(i, s, p) for i, (s, p) in enumerate((s, p) for s in subjects for p in patterns)]
    r = ibis.table({"i": "int64", "s": "string", "p": "string"}, name="r")
    columns = {"i": pa.int64(), "s": pa.string(), "p": pa.string()}
    _agree_ibis(r.select("i", o=r.s.like(r.p)), columns, rows)


def test_a_decimal_product_past_64_bits() -> None:
    """DuckDB multiplies two `DECIMAL(15, 2)` in 64 bits, which overflows
    (duckdb-decimal-arith): the writer widens the left operand first."""
    top = Decimal("9999999999999.99")
    values = [None, top, -top, Decimal("0.00"), Decimal("1.25"), Decimal("-0.01")]
    rows = [(i, a, b) for i, (a, b) in enumerate((a, b) for a in values for b in values)]
    r = ibis.table({"i": "int64", "a": "decimal(15, 2)", "b": "decimal(15, 2)"}, name="r")
    d = pa.decimal128(15, 2)
    _agree_ibis(r.select("i", o=r.a * r.b), {"i": pa.int64(), "a": d, "b": d}, rows)


def _near_midpoints(p: int, s: int, rng: random.Random) -> list[Decimal]:
    """Values of `DECIMAL(p, s)`: its ends, and the two on either side of a
    midpoint between two doubles, where rounding twice would differ."""
    top = 10**p - 1
    units = {0, 1, -1, top, -top}
    with localcontext() as ctx:
        ctx.prec = 120
        for _ in range(40):
            d = float(Decimal(rng.randrange(1, top + 1)).scaleb(-s))
            mid = ((Decimal(d) + Decimal(math.nextafter(d, math.inf))) / 2).scaleb(s)
            low = int(mid.to_integral_value(ROUND_FLOOR))
            units |= {u * rng.choice([1, -1]) for u in (low, low + 1) if u <= top}
        return [Decimal(u).scaleb(-s) for u in sorted(units)]


def test_a_decimal_casts_to_the_nearest_double() -> None:
    """`dtof` is correctly rounded (`FloatCode.ofDecimal`). DuckDB 2.0.0's own
    cast of a decimal is not, so the writer goes through the decimal's text
    (duckdb-decimal-to-double). Python's `float` of the exact decimal is the
    same rounding."""
    con = connect()
    rng = random.Random(2824)
    types = [(p, s) for p in range(1, 39) for s in sorted({0, 1, p // 2, p - 1, p}) if s <= p]
    for p, s in types:
        values = _near_midpoints(p, s, rng)
        table = pa.table({"i": range(len(values)), "d": pa.array(values, pa.decimal128(p, s))})
        put_table(con, "r", table)
        sql = "SELECT i, CAST(d AS DOUBLE) AS o FROM r"
        got = run_plan(con, written_plan(plan_json(con, sql)), "duckdb").to_pylist()
        have = [r["o"] for r in sorted(got, key=lambda r: r["i"])]
        assert have == [float(v) for v in values], (p, s)


def test_a_position_past_32_bits_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """DuckDB gives a position past 2^31 - 1 as a negative number, without an error
    (duckdb-list-position-32-bits), so sverify raises where a list is longer, also without
    guards. The limit is lowered here: such a list doesn't fit a test."""
    # Every place that writes the call: the function and the order of two lists, both below,
    # and the order of a scan's files, whose list is the scan's own.
    source = Path(dialect.__file__).parent
    calls = {p.name: p.read_text("utf-8").count("list_position(") for p in source.rglob("*.py")}
    assert {n: c for n, c in calls.items() if c} == {"dialect.py": 2, "scan.py": 1}

    monkeypatch.setattr(dialect, "POSITIONS", 2)
    con = duckdb.connect()

    def value(sql: str, a: list[int], b: list[int]) -> Any:
        return con.execute(f"SELECT {sql} FROM (SELECT ? AS a, ? AS b)", [a, b]).fetchall()[0][0]

    for writer in (dialect.DUCKDB, replace(dialect.DUCKDB, guards=False)):
        position = writer.list_fn("list_position", ["a", "b[1]"])
        assert [value(position, [5, 6], b) for b in ([6], [7])] == [2, None]
        assert con.execute(
            f"SELECT typeof({position}) FROM (SELECT [1] AS a, [1] AS b)"
        ).fetchone() == ("INTEGER",)
        # The shorter list bounds the position of the first difference.
        ordered = writer.list_lt("a", "b")
        assert value(ordered, [5, 6, 7], [5, 7]) is True
        for sql in (position, ordered):
            with pytest.raises(duckdb.Error, match="sverify: list longer than 2 elements") as fired:
                value(sql, [5, 6, 7], [5, 6, 7])
            assert fired_check(fired.value) == "list longer than 2 elements"
