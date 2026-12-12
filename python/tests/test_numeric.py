"""Integer division, remainder and powers, rounding and casts of doubles, and
runtime errors.

* The reference's rounding and casts of doubles agree with Python's.
* `sverify` compiles Ibis's integer `//` to exact integer floor division.
* The runtime-error check (`Rel.mayIssues_sound`) reports what it should, and
  whenever DuckDB running the plan fails on random data, the
  check had reported an error: this tests the trusted part, the model of when
  an engine evaluates what.
"""

import json
import math

import duckdb
import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from sverify._lean_eval import inline_tables, lean_values
from sverify._unsupported import Unsupported
from sverify.contracts import decode_double
from sverify.engine import (
    connect,
    put_table,
    run_plan,
    substrait_json,
    written_plan,
)
from sverify.errors import VerificationError
from sverify.ibis_substrait import to_substrait_json
from sverify.testing import canonical, duckdb_rows, duckdb_sql
from sverify_duckdb.sql import lift_duckdb as lift

R = ibis.schema({"a": "int64", "b": "int64"})
MIN = -(2**63)

INT_QUERIES = [
    "SELECT a, b, a // b AS q, a % b AS m FROM r WHERE b <> 0",
    "SELECT a, CASE WHEN b <> 0 THEN a // b END AS q FROM r",
    "SELECT a // NULLIF(b, 0) AS q, a % NULLIF(b, 0) AS m FROM r",
    "SELECT power(a, 2) AS p, power(b, 3) AS c FROM r",
    "SELECT CAST(a AS VARCHAR) AS s FROM r",
]

small = st.one_of(st.none(), st.integers(-7, 7))


@pytest.mark.backend("duckdb")
@pytest.mark.parametrize("sql", INT_QUERIES)
@settings(
    max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(rows=st.lists(st.tuples(small, small), max_size=8))
def test_integer_semantics_match_duckdb(sql, rows):
    con = connect()
    con.create("r", R, rows)
    expected = [tuple(x.values()) for x in duckdb_sql(con, sql).to_pylist()]
    plan = inline_tables(json.loads(substrait_json(con, sql, semantics="duckdb")), {"r": rows})
    out = lean_values(json.dumps(plan))
    assert canonical(out) == canonical(expected)
    assert canonical(duckdb_rows(json.dumps(plan))) == canonical(expected)


#: Finite doubles where rounding could go wrong: halves, results of -0.0
#: (`CEIL(-0.5)`), the largest doubles a BIGINT holds. (JSON has no -0.0, so it
#: can't be an input here; `FloatCode` checks it in Lean.)
DOUBLES = [0.0, 0.5, -0.5, 1.5, -1.5, 2.5, -2.5, 2.7, -2.7, 1e15 + 0.5, 9.2e18, -9.2e18, 3.0]
F = ibis.schema({"f": "float64"})


def test_rounding_semantics():
    sql = "SELECT f, floor(f) AS x, ceil(f) AS y, round(f) AS z FROM r"
    con = connect()
    rows = [(f,) for f in DOUBLES]
    con.create("r", F, rows)
    # ROUND is half away from zero (DuckDB's round), and CEIL of a negative value that
    # rounds to zero is IEEE's -0.0, the reference's (D75).
    half_away = {f: math.copysign(math.floor(abs(f) + 0.5), f) + 0.0 for f in DOUBLES}
    expected = [
        (f, math.floor(f) + 0.0, math.copysign(float(math.ceil(f)), f), half_away[f])
        for f in DOUBLES
    ]
    plan = inline_tables(json.loads(substrait_json(con, sql, "portable")), {"r": rows})
    got = lean_values(json.dumps(plan))
    # Doubles come back printed, or as codes when tiny (±0.0).
    decoded = [
        tuple(
            decode_double(v) if isinstance(e, float) and isinstance(v, int) else v
            for v, e in zip(row, want, strict=True)
        )
        for row, want in zip(got, expected, strict=True)
    ]
    for d, e in zip(decoded, expected, strict=True):
        for x, y in zip(d, e, strict=True):
            assert x == y and math.copysign(1, x) == math.copysign(1, y), (d, e)


@given(
    pairs=st.lists(
        st.tuples(
            st.one_of(st.integers(-10, 10), st.integers(-(2**62), 2**62), st.just(MIN + 1)),
            st.one_of(st.integers(-4, 4), st.integers(1, 2**40)).filter(bool),
        ),
        min_size=1,
        max_size=10,
    )
)
@settings(max_examples=30, deadline=None)
def test_integer_floor_division_is_exact(pairs):
    t = ibis.table(R, name="r")
    plan = to_substrait_json(t.select(q=t.a // t.b))
    want = [(a // b,) for a, b in pairs]
    assert lean_values(json.dumps(inline_tables(json.loads(plan), {"r": pairs}))) == want
    assert (
        duckdb_rows(
            written_plan(plan),
            {"r": pa.table({"a": [a for a, _ in pairs], "b": [b for _, b in pairs]})},
        )
        == want
    )


T = ibis.table({"qty": "int64", "n": "int64", "amount": "float64"}, name="t")


def errors(expr) -> list[str]:
    """What Lean reports, without the bounds `verify` would infer (#244)."""
    return [i.kind for i in sv.verify(expr, on_inferred="off").errors]


@pytest.mark.parametrize(
    ("label", "expr", "kinds"),
    [
        ("constant divisor", T.select(x=T.qty // 2, y=T.qty % 3), []),
        ("column divisor", T.select(x=T.qty // T.n), ["division by zero", "overflow"]),
        ("filter n != 0", T.filter(T.n != 0).select(x=T.qty % T.n), []),
        ("filter n != 0, divide", T.filter(T.n != 0).select(x=T.qty // T.n), ["overflow"]),
        ("filter n > 0", T.filter(T.n > 0).select(x=T.qty // T.n), []),
        ("nullif", T.select(x=T.qty % T.n.nullif(0)), []),
        ("case guard", T.select(x=ibis.cases((T.n > 0, T.qty // T.n), else_=0)), []),
        (
            "guard in an earlier filter",
            T.filter(T.n != 0).filter((T.qty % T.n) > 1),
            ["division by zero"],
        ),
        ("guard in the same AND", T.filter((T.n != 0) & ((T.qty % T.n) > 1)), []),  # D50
        # `fmod(±inf, 2.5)` would be NaN, which no operation creates (#257).
        ("double modulus, constant", T.select(x=T.amount % 2.5), ["domain error"]),
        (
            "double modulus, finite",
            T.filter((T.amount > -1e300) & (T.amount < 1e300)).select(x=T.amount % 2.5),
            [],
        ),
        ("double modulus, column", T.select(x=T.qty % T.amount), ["division by zero"]),
        ("double modulus, filter", T.filter(T.amount > 0).select(x=T.qty % T.amount), []),
        ("unbounded cast", T.select(x=T.amount.round()), ["cast out of range"]),
        (
            "bounded cast",
            T.filter((T.amount >= 0) & (T.amount <= 100)).select(x=T.amount.round()),
            [],
        ),
        ("square", T.select(x=T.qty**2), ["overflow"]),
        ("bounded square", T.filter(T.qty.between(-1000, 1000)).select(x=T.qty**2), []),
    ],
)
def test_runtime_errors_are_reported(label, expr, kinds):
    assert sorted(set(errors(expr))) == sorted(kinds), label


def test_bounded_round_gives_bounded_integers():
    report = sv.verify(
        T.filter((T.amount >= 0) & (T.amount <= 100)).select(x=T.amount.round()),
        ensures=[_.x >= 0, _.x <= 100],
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)
    assert str(report.facts["x"]) == "an integer in [0, 100]"


def test_contracts_fail_on_possible_errors():
    @sv.transform(ensures=[], on_inferred="off")
    def ratio(t):
        return t.select(x=t.qty // t.n)

    with pytest.raises(VerificationError, match="division by zero"):
        ratio(T)


def test_overflow_is_an_error():
    """An integer result that does not fit its declared width raises (#202)."""
    report = sv.verify(T.select(x=T.qty + 1), on_inferred="off")
    assert report.verdict == sv.Verdict.UNPROVED
    assert [i.kind for i in report.errors] == ["overflow"]


#: Pipelines over `t(qty, n)`; small values plus the extremes where division
#: overflows.
PIPELINES = [
    T.select(x=T.qty // T.n),
    T.select(x=T.qty % T.n),
    T.filter(T.n != 0).select(x=T.qty // T.n),
    T.filter(T.n != 0).filter((T.qty // T.n) > 1),
    T.filter((T.n != 0) & ((T.qty % T.n) > 0)),
    T.filter(T.n > 0).select(x=T.qty // T.n, y=T.qty % T.n),
    T.select(x=T.qty // T.n.nullif(0)),
    T.select(x=ibis.cases((T.n != 0, T.qty % T.n), else_=-1)),
    T.select(x=T.qty**T.n),
    T.filter(T.n.between(0, 3) & T.qty.between(-100, 100)).select(x=T.qty**T.n),
    T.mutate(m=T.qty % T.n.nullif(0)).filter(_.m > 0),
]
values = st.one_of(st.integers(-3, 3), st.sampled_from([MIN, 2**63 - 1, -1]), st.none())


@pytest.mark.backend("duckdb")
@pytest.mark.parametrize("i", range(len(PIPELINES)))
@settings(
    max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(rows=st.lists(st.tuples(values, values), max_size=6))
def test_duckdb_fails_only_where_reported(i, rows):
    """The generated SQL raises where the reference raises (a reported
    error) or an engine would wrap around (a warning)."""
    expr = PIPELINES[i]
    report = sv.verify(expr, on_inferred="off")
    reported = report.issues
    table = pa.table(
        {
            "qty": pa.array([q for q, _ in rows], pa.int64()),
            "n": pa.array([n for _, n in rows], pa.int64()),
            "amount": pa.array([1.0 for _ in rows], pa.float64()),
        }
    )
    con = connect()
    put_table(con, "t", table)
    plan = written_plan(to_substrait_json(expr))
    try:
        duckdb_rows(plan, {"t": table})
    except duckdb.Error as e:
        assert reported, f"DuckDB failed ({e}) but nothing was reported"


D = ibis.table({"a": "int64", "b": "int64", "c": "int64"}, name="d")
#: `b` and `c` small enough that `b * c` fits in 64 bits.
SMALL = [_.b < 1_000_000, _.b > -1_000_000, _.c < 1_000_000, _.c > -1_000_000]


@pytest.mark.parametrize(
    ("label", "requires", "expr"),
    [
        ("an OR of both signs", [(_.b < 0) | (_.b > 0)], D.select(r=D.a % D.b)),
        ("both signs, reversed", [(_.b > 0) | (_.b < 0)], D.select(r=D.a % D.b)),
        ("non-zero or NULL", [(_.b != 0) | _.b.isnull()], D.select(r=D.a % D.b)),
        ("NULL or non-zero", [_.b.isnull() | (_.b != 0)], D.select(r=D.a % D.b)),
        (
            "a product of non-zero factors",
            [_.b != 0, _.c != 0, *SMALL],
            D.select(r=D.a % (D.b * D.c)),
        ),
    ],
)
def test_preconditions_prove_a_divisor_non_zero(label, requires, expr):
    report = sv.verify(expr, requires={"d": requires})
    assert "division by zero" not in [i.kind for i in report.issues], label


@pytest.mark.parametrize(
    ("label", "requires", "expr"),
    [
        # The gap leaves out 0 only when it covers it.
        ("an OR above zero", [(_.b < 1) | (_.b > 1)], D.select(r=D.a % D.b)),
        ("one factor may be zero", [_.b != 0, *SMALL], D.select(r=D.a % (D.b * D.c))),
        ("either may be zero", [(_.b != 0) | (_.c != 0)], D.select(r=D.a % D.b)),
    ],
)
def test_preconditions_that_leave_zero_possible(label, requires, expr):
    report = sv.verify(expr, requires={"d": requires}, on_inferred="off")
    assert "division by zero" in [i.kind for i in report.issues], label


# #334: `MIN // -1` does not fit the declared width: DuckDB raises at every
# width, so `verify` reports an overflow and the written plan raises too.
@pytest.mark.parametrize(
    ("ty", "dtype", "lo"),
    [
        ("TINYINT", "int8", -(2**7)),
        ("SMALLINT", "int16", -(2**15)),
        ("INTEGER", "int32", -(2**31)),
        ("BIGINT", "int64", -(2**63)),
    ],
)
def test_division_overflow_is_reported_at_every_width(ty, dtype, lo):
    sql = f"SELECT ({lo})::{ty} // (-1)::{ty} AS x"
    with pytest.raises(duckdb.Error):
        duckdb.connect().execute(sql).fetchall()
    assert "overflow" in [i.kind for i in sv.verify(sql).issues]
    schema = ibis.schema({"a": dtype, "b": dtype})
    con = connect()
    con.create("t", schema, [(lo, -1)])
    plan = written_plan(json.dumps(lift("SELECT a // b AS x FROM t", {"t": schema}, "duckdb").plan))
    with pytest.raises(Exception, match="(?i)out of range|overflow"):
        run_plan(con, plan, "duckdb")


# #335: `round(x, d)` is DuckDB's for every `d`, to the bit: Lean (as codes),
# DuckDB's own `round`, and the plan Lean writes on DuckDB and on Polars.
@settings(max_examples=40, deadline=None, suppress_health_check=list(HealthCheck))
@given(
    xs=st.lists(st.none() | st.floats(allow_nan=True, allow_infinity=True), min_size=1, max_size=6),
    d=st.one_of(
        st.integers(-25, 25), st.sampled_from([-(2**31), -1000, -309, -308, 308, 309, 400])
    ),
)
def test_round_to_digits_is_duckdbs(xs, d):
    from sverify_dev import probe

    p = probe.Probe("round({0}, {1})", "round", ("float64",), "float64", constants=((d, "int64"),))
    rows = [(x,) for x in xs]
    native = duckdb.connect()
    # Bit for bit under DuckDB's semantics: a negative value that rounds to
    # zero is its `-0.0`, the reference's too (D75).
    assert probe.lean_outcomes(p, rows, None, semantics="duckdb") == [
        probe.duckdb_outcome(native, p, r) for r in rows
    ]
    con = connect()
    con.create("r", F, rows)
    plan = written_plan(
        json.dumps(lift(f"SELECT round(f, {d}) AS x FROM r", {"r": F}, "duckdb").plan)
    )
    sql = f"SELECT round(x, ({d})::INT) FROM (SELECT unnest(?::DOUBLE[]) AS x)"

    # The written plan's `round` is DuckDB's own, the reference's bit for bit, the
    # zero's sign included (D75).
    def code(v: float | None) -> int | None:
        return None if v is None else probe.encode_double(v)

    want = [("ok", code(v)) for (v,) in native.execute(sql, [xs]).fetchall()]
    for engine in ("duckdb", "polars"):
        if engine == "polars" and not 0 <= d <= 22:
            # Polars rounds exactly for 0 ≤ d ≤ 22 only (polars-round-digits,
            # #1270): other digits are refused.
            with pytest.raises(Unsupported, match="polars-round-digits"):
                run_plan(con, plan, engine)
            continue
        got = [r["x"] for r in run_plan(con, plan, engine).to_pylist()]
        assert [("ok", code(v)) for v in got] == want, engine


# #58: TRY_CAST gives NULL where CAST raises, and is then no error: a double
# to BIGINT (truncating, as the reference's CAST does) and an integer to a
# narrower one.
TC = ibis.table({"f": "float64", "i": "int64"}, name="t")


def try_casts(t):
    return t.select(a=t.f.try_cast("int64"), b=t.i.try_cast("int8"), c=t.i.try_cast("int32"))


def expected_try_cast(f, i) -> tuple:
    def fits(v, bits):
        return v is not None and -(2 ** (bits - 1)) <= v < 2 ** (bits - 1)

    a = math.trunc(f) if f is not None and math.isfinite(f) else None
    return (a if fits(a, 64) else None, i if fits(i, 8) else None, i if fits(i, 32) else None)


@settings(max_examples=40, deadline=None, suppress_health_check=list(HealthCheck))
@given(
    rows=st.lists(
        st.tuples(
            st.none() | st.floats(allow_nan=True, allow_infinity=True),
            st.none() | st.integers(-(2**63), 2**63 - 1) | st.integers(-300, 300),
        ),
        max_size=6,
    )
)
def test_try_cast_is_null_where_cast_fails(rows):
    plan = to_substrait_json(try_casts(TC))
    want = [expected_try_cast(f, i) for f, i in rows]
    assert lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows}))) == want
    con = connect()
    con.create("t", TC.schema(), rows)
    for engine in ("duckdb", "polars"):  # Polars runs TRY_CAST (#2540)
        got = run_plan(con, written_plan(plan), engine).to_pylist()
        assert [tuple(r.values()) for r in got] == want, engine


def test_try_cast_is_no_error_and_cast_is():
    assert sv.verify(try_casts(TC)).issues == []
    plain = TC.select(a=TC.f.cast("int64"), b=TC.i.cast("int8"))
    assert [i.kind for i in sv.verify(plain, on_inferred="off").issues] == ["cast out of range"] * 2
    with pytest.raises(Exception, match="TRY_CAST to DECIMAL"):
        written_plan(to_substrait_json(TC.select(d=TC.f.try_cast("decimal(10, 2)"))))


# #419: the result of narrow arithmetic on constants keeps its declared width,
# so the next operation is checked at that width too
# (`overflow/table_overflow.test:96`).
@pytest.mark.parametrize(
    "expr",
    [
        "(i * 10::TINYINT) * 10::TINYINT",
        "(i::SMALLINT * 100::SMALLINT) * 100::SMALLINT",
        "(10::TINYINT * 10::TINYINT) * i",
        "-(100::TINYINT + 27::TINYINT) - i",
        "(100::TINYINT - 28::TINYINT) + i * 10::TINYINT",
        "(1000::INTEGER * 1000::INTEGER) * i::INTEGER * 10000::INTEGER",
    ],
)
def test_nested_narrow_arithmetic_overflows_as_duckdb(expr):
    con = connect()
    put_table(con, "t", pa.table({"i": pa.array([1, 10], pa.int8())}))
    sql = f"SELECT {expr} AS x FROM t"
    native = duckdb.connect()
    native.register("t", pa.table({"i": pa.array([1, 10], pa.int8())}))
    with pytest.raises(duckdb.Error, match="Overflow"):
        native.execute(sql).fetchall()
    assert "overflow" in [
        i.kind for i in sv.verify(sql, tables={"t": {"i": "TINYINT"}}, on_inferred="off").issues
    ]
    with pytest.raises(duckdb.Error, match="out of range"):
        run_plan(con, written_plan(substrait_json(con, sql, semantics="duckdb")), "duckdb")


LB = ibis.table({"k": "int64", "x": "float64", "b": "float64"}, name="t")


@pytest.mark.parametrize(
    ("x", "b", "raises"),
    [
        (None, 0.0, False), (None, 1.0, False), (None, -1.0, False),  # NULL before the domain
        (-1.0, None, False), (0.0, None, False),
        (1.0, 0.0, True), (5.0, 1.0, True), (-1.0, 2.0, True),
    ],
)  # fmt: skip
def test_log_of_a_null_argument_is_null_before_the_domain_is_read(x, b, raises):
    """`Expr.issues` reads `log(x, b)` with both arguments present (#1990): `log(NULL, 0)` is NULL,
    where DuckDB's written plan raised."""
    con = connect("duckdb")
    con.create("t", LB.schema(), [(0, x, b)])
    plan = written_plan(to_substrait_json(LB.select(LB.k, v=LB.x.log(LB.b))))
    if raises:
        with pytest.raises(Exception, match="domain error"):
            run_plan(con, plan, "duckdb")
    else:
        assert run_plan(con, plan, "duckdb").to_pylist() == [{"k": 0, "v": None}]
