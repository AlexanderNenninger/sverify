"""Decimals in the Ibis producer (#67, #27).

Ibis types decimal arithmetic loosely (`decimal(15, 2) * decimal(15, 2)` is a
`decimal(15, 2)` to it), but its SQL computes exactly, and writes a float
constant next to a decimal as a SQL numeral, which is a decimal. The plans
follow the SQL: Lean's values agree with DuckDB running Ibis's own SQL.
"""

import json
from decimal import Decimal as D
from typing import Any

import ibis
import ibis.expr.operations as ops
import pyarrow as pa
import pytest
from ibis import _

from sverify._lean_eval import inline_tables, lean_values
from sverify.contracts import decode_double
from sverify.engine import connect, put_table, run_plan, written_plan
from sverify.ibis_substrait import exact, to_substrait
from sverify.plan_json import Unsupported

li = ibis.table(
    {
        "k": "string",
        "price": "decimal(15, 2)",
        "disc": "decimal(15, 2)",
        "qty": "int64",
        "f": "float64",
    },
    name="li",
)

ROWS = [
    ("a", D("901.00"), D("0.05"), 3, 0.5),
    ("a", D("1234.56"), D("0.07"), 1, -1.25),
    ("b", D("0.01"), D("0.00"), 7, 2.0),
    ("b", D("-12.35"), D("0.10"), 2, 0.1),
    ("c", None, D("0.06"), 5, None),
]
TABLE = pa.table(
    {
        "k": pa.array([r[0] for r in ROWS]),
        "price": pa.array([r[1] for r in ROWS], pa.decimal128(15, 2)),
        "disc": pa.array([r[2] for r in ROWS], pa.decimal128(15, 2)),
        "qty": pa.array([r[3] for r in ROWS], pa.int64()),
        "f": pa.array([r[4] for r in ROWS], pa.float64()),
    }
)

CASES = {
    "product": lambda: li.select(x=li.price * (1 - li.disc)),
    "sum of a product": lambda: li.group_by("k").aggregate(
        s=(li.price * (1 - li.disc) * (1 + li.disc)).sum()
    ),
    "between float constants": lambda: li.filter(li.disc.between(0.05, 0.07)).select("price"),
    "float constant": lambda: li.select(x=li.price * 0.0001, y=li.price > 900.5),
    "integer column": lambda: li.select(x=li.price * li.qty, y=li.price + li.qty),
    "double column": lambda: li.select(x=li.price * li.f),
    "case": lambda: li.group_by("k").aggregate(s=(li.qty > 2).ifelse(li.price, 0).sum()),
    "coalesce": lambda: li.select(x=li.price.fill_null(0) + li.disc),
    "mean": lambda: li.group_by("k").aggregate(m=li.price.mean()),
    "divide": lambda: li.group_by("k").aggregate(r=li.price.sum() / li.disc.sum()),
    "derived column": lambda: (
        li.mutate(v=li.price * (1 - li.disc)).group_by("k").aggregate(s=_.v.sum()).filter(_.s > 0.5)
    ),
    "aggregate arithmetic": lambda: li.group_by("k").aggregate(
        spread=li.price.max() - li.price.min(), share=li.price.sum() * 0.0001
    ),
}


def number(v: object, double: bool) -> object:
    """Decimals and doubles compare as numbers, to the 6 places Lean prints
    doubles with (DuckDB's `AVG` and decimal × double are doubles). Lean
    writes small doubles as their codes."""
    if double and isinstance(v, int):
        v = decode_double(v)
    if isinstance(v, float | D):
        return round(float(v), 6)
    return v


@pytest.fixture(scope="module")
def con():
    c = connect()
    put_table(c, "li", TABLE)
    return c


#: A 38-digit decimal beside a narrow one, for the type of a CASE of both (#2693).
_BIG = D("-9999999999999999999999999999.4999443457")
_CASE_ROWS = [(True, D("1.00"), D("1.0")), (False, D("2.00"), _BIG), (False, None, D("3"))]


@pytest.mark.parametrize("label", ["sum of a case", "constant plus a case"])
def test_a_decimal_case_has_its_widest_branchs_digits(label):
    """The parser typed a CASE by its first branch: `ifelse(b, d2, dw)` as
    `DECIMAL(18, 10)`, so a `SUM` or `+` of it overflowed on `dw`'s 38 digits,
    where Ibis on DuckDB gives the value (#2693)."""
    import duckdb

    t = ibis.table({"b": "boolean", "d2": "decimal(10, 2)", "dw": "decimal(38, 10)"}, name="t")
    wide: Any = ibis.ifelse(t.b, t.d2, t.dw)
    narrow: Any = ibis.ifelse(ibis.literal(False), ibis.literal(D("1.5")), t.dw)
    one_half: Any = ibis.literal(D("1.5"))
    e = {
        "sum of a case": t.aggregate(r=wide.sum()),
        "constant plus a case": t.select(r=one_half + narrow),
    }[label]
    data = pa.table(
        {
            "b": [r[0] for r in _CASE_ROWS],
            "d2": pa.array([r[1] for r in _CASE_ROWS], pa.decimal128(10, 2)),
            "dw": pa.array([r[2] for r in _CASE_ROWS], pa.decimal128(38, 10)),
        }
    )
    dc = duckdb.connect()
    dc.register("t", data)
    want = sorted(
        tuple(r.values()) for r in ibis.duckdb.from_connection(dc).to_pyarrow(e).to_pylist()
    )
    plan = json.dumps(to_substrait(e))
    lean = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": _CASE_ROWS}))))
    c = connect()
    put_table(c, "t", data)
    ran = sorted(tuple(r.values()) for r in run_plan(c, written_plan(plan), "duckdb").to_pylist())
    assert lean == ran == want


@pytest.mark.parametrize("label", list(CASES))
def test_plans_mean_what_ibis_sql_means(con, label):
    expr = CASES[label]()
    duck = con._ibis.con.sql(ibis.to_sql(expr, dialect="duckdb")).to_arrow_table()
    op: Any = expr.op()
    doubles = [exact(ops.Field(op, n)).is_floating() for n in op.schema.names]

    def rows(rs: list) -> list[tuple]:
        out = [tuple(number(v, d) for v, d in zip(r, doubles, strict=True)) for r in rs]
        return sorted(out, key=repr)

    plan = inline_tables(to_substrait(expr), {"li": ROWS})
    got = rows(lean_values(json.dumps(plan)))
    assert got == rows([tuple(r.values()) for r in duck.to_pylist()])


@pytest.mark.parametrize("rounding", ["floor", "ceil", "round"])
def test_a_rounded_decimal_constant_in_a_branch_is_refused_with_a_reason(rounding):
    """Ibis types `floor`, `ceil` and `round` of a decimal constant as a decimal of
    unknown precision; as a branch of `fill_null` the producer raised a TypeError
    computing the common type (#2691)."""
    t = ibis.table({"i": "int64"}, name="t")
    e = t.select(r=getattr(ibis.literal(D("1.5")), rounding)().fill_null(0))
    with pytest.raises(Unsupported, match="unknown precision"):
        to_substrait(e)


def test_decimal_arithmetic_is_exact():
    """`price * (1 - disc)` is a decimal of scale 4 in the plan, not Ibis's
    `decimal(15, 2)`: no cast rounds it."""
    plan = json.dumps(to_substrait(li.select(x=li.price * (1 - li.disc))))
    assert '"scale": 2' in plan
    assert "cast" not in plan


def _decimal_types(plan: str) -> set[tuple[int, int]]:
    """The `(precision, scale)` of every decimal type a plan declares."""
    found: set[tuple[int, int]] = set()

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            d = x.get("decimal")
            if isinstance(d, dict) and "precision" in d:
                found.add((d["precision"], d.get("scale", 0)))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(json.loads(plan))
    return found


def test_an_integer_literal_counts_at_its_own_digits():
    """D79: TPC-H q03's `price * (1 - disc)` for `DECIMAL(15, 2)` columns is a
    `DECIMAL(16, 2)` times a `DECIMAL(15, 2)`, a `DECIMAL(32, 4)`, as the
    producer counts the literal; a `BIGINT` column stays a `DECIMAL(19, 0)`."""
    written = written_plan(json.dumps(to_substrait(li.select(x=li.price * (1 - li.disc)))))
    types = _decimal_types(written)
    assert {(16, 2), (32, 4)} <= types
    assert not types & {(22, 2), (38, 4)}
    column = _decimal_types(written_plan(json.dumps(to_substrait(li.select(x=li.qty - li.price)))))
    assert (22, 2) in column


# --------------------------------------------------------------------------
# DuckDB runs decimal plans as the reference computes them (#27)

ed = ibis.table({"k": "string", "x": "decimal(15, 2)", "y": "decimal(5, 4)"}, name="ed")
#: `AVG` of one ±0.01 and 31 zeros is ±0.0003125: half away from zero at
#: scale 6 is ±0.000313, where truncating or a double's rounding differ.
ED_ROWS = (
    [("h", D("0.01"), D("1.0000"))]
    + [("h", D("0.00"), D("0.0001"))] * 31
    + [("n", D("-0.01"), D("-1.0000"))]
    + [("n", D("0.00"), D("0.0000"))] * 31
    + [
        ("t", D("2.57"), D("9.9999")),
        ("t", D("-2.57"), D("-9.9999")),
        ("t", D("9999999999999.99"), D("9.9999")),
        ("t", None, None),
    ]
)
ED_TABLE = pa.table(
    {
        "k": pa.array([r[0] for r in ED_ROWS]),
        "x": pa.array([r[1] for r in ED_ROWS], pa.decimal128(15, 2)),
        "y": pa.array([r[2] for r in ED_ROWS], pa.decimal128(5, 4)),
    }
)

ENGINE_CASES = {
    **CASES,
    "avg rounds half away from zero": lambda: ed.group_by("k").aggregate(m=ed.x.mean()),
    "cast to an integer truncates": lambda: ed.filter(ed.k == "t").select(i=ed.x.cast("int64")),
    # 9999999999999.99² has 30 digits; DuckDB types the product of two
    # `DECIMAL(15, 2)`s with 18 unless it is widened.
    "a product wider than DuckDB's type": lambda: ed.select(p=ed.x * ed.x, q=ed.y * ed.y),
    "sum of squares": lambda: ed.group_by("k").aggregate(s=(ed.x * ed.x).sum()),
    "cast to a double": lambda: ed.select(f=ed.x.cast("float64"), g=(ed.x * ed.x).cast("float64")),
    "cast to a smaller scale": lambda: ed.select(r=ed.y.cast("decimal(6, 2)")),
}


@pytest.fixture(scope="module")
def con_ed(con):
    put_table(con, "ed", ED_TABLE)
    return con


@pytest.mark.parametrize("label", list(ENGINE_CASES))
def test_duckdb_runs_decimal_plans_as_the_reference(con_ed, label):
    """The written plan on DuckDB gives `Rel.eval`'s rows: decimals exactly,
    doubles as Lean prints them."""
    expr = ENGINE_CASES[label]()
    plan = to_substrait(expr)
    op: Any = expr.op()
    doubles = [exact(ops.Field(op, n)).is_floating() for n in op.schema.names]

    def rows(rs: list) -> list[tuple]:
        out = [
            tuple(number(v, True) if d else v for v, d in zip(r, doubles, strict=True)) for r in rs
        ]
        return sorted(out, key=repr)

    def duckdb(plan: dict) -> list[tuple]:
        out = run_plan(con_ed, written_plan(json.dumps(plan)), "duckdb")
        return rows([tuple(r.values()) for r in out.to_pylist()])

    on_tables = duckdb(plan)
    # The tables as `VALUES` (`inline_tables` changes the plan in place).
    inlined = inline_tables(plan, {"li": ROWS, "ed": ED_ROWS})
    lean = rows(lean_values(json.dumps(inlined)))
    assert on_tables == lean
    assert duckdb(inlined) == lean


#: A decimal constant past the 28 digits of Python's default context.
WIDE = D("-9999999999999999999999999999999.99")


@pytest.mark.parametrize("label", ["coalesce", "case", "isin"])
def test_a_constant_past_28_digits_is_brought_to_a_scale_exactly(label):
    """`rescaled` tested a constant against its new scale in the default
    context, which raised `InvalidOperation` past 28 digits (#2680); the plan
    now gives what DuckDB runs."""
    t = ibis.table({"a": "decimal(38, 4)", "i": "int64"}, name="t")
    e = {
        "coalesce": t.select(r=t.a.fill_null(WIDE)),
        "case": t.select(r=ibis.cases((t.i > 0, t.a), else_=WIDE)),
        "isin": t.select(r=t.a.isin([WIDE, D(1)])),
    }[label]
    rows = [(D("1.5000"), 1), (None, -1)]
    c = connect()
    put_table(
        c, "t", pa.table({"a": pa.array([r[0] for r in rows], pa.decimal128(38, 4)), "i": [1, -1]})
    )
    plan = json.dumps(to_substrait(e))
    lean = [r[0] for r in lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows})))]
    assert run_plan(c, written_plan(plan), "duckdb").column(0).to_pylist() == lean
