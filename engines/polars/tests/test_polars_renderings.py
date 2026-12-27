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
- a time bucket in integer microseconds (polars-date-parts)"""

import json
import math
import re

import ibis
import pyarrow as pa
import pytest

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
    from _pipelines import integer_powers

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
