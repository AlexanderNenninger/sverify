"""The written SQL of nested functions grows by a constant for each level (#6723)."""

import itertools
import json
import math

import duckdb
import ibis
import pytest

from sverify.ibis_substrait import to_substrait_json
from sverify.sql import to_sql
from sverify_duckdb.dialect import DUCKDB
from sverify_spark.dialect import SPARK

T = ibis.table({"x": "float64", "k": "int64"}, name="t")
FUNCTIONS = {
    "abs": lambda e: e.abs(),
    "log10": lambda e: ibis.greatest(e.abs(), 1.0).log10(),  # pyrefly: ignore[missing-attribute]
    "exp": lambda e: ibis.least(e, 1.0).exp(),  # pyrefly: ignore[missing-attribute]
    "sqrt": lambda e: e.abs().sqrt(),
    "sin": lambda e: e.sin(),
    "negate": lambda e: -e,
    "add": lambda e: e + T.x,
    "multiply": lambda e: e * T.x,
    "divide": lambda e: T.x / e,
    "greatest": lambda e: ibis.greatest(e, T.x),
    "integer and back": lambda e: e.cast("int64").cast("float64"),
}
PLACES = {
    "projection": lambda e: T.select(q=e),
    "filter": lambda e: T.filter(e > 0.5),
    "aggregate": lambda e: T.group_by("k").agg(q=e.max()),
}


def sql_of(t: ibis.Table, dialect=DUCKDB) -> str:
    return to_sql(json.loads(to_substrait_json(t)), dialect)


def nested(f, depth: int):
    e = T.x
    for _ in range(depth):
        e = f(e)
    return e


@pytest.mark.parametrize("dialect", [DUCKDB, SPARK], ids=lambda d: d.name)
@pytest.mark.parametrize("place", PLACES)
@pytest.mark.parametrize("name", FUNCTIONS)
def test_each_level_adds_as_much_as_the_one_before(name, place, dialect):
    # A second copy of the operand for each level would double the size five times.
    small, large = (len(sql_of(PLACES[place](nested(FUNCTIONS[name], n)), dialect)) for n in (3, 8))
    assert large < 5 * small


@pytest.mark.parametrize("dialect", [DUCKDB, SPARK], ids=lambda d: d.name)
def test_one_function_of_a_column_needs_no_layer(dialect):
    assert "ABS(" in sql_of(T.select(q=T.x.abs()), dialect)
    plain = sql_of(T.select(q=-T.x), dialect).count("SELECT")
    for f in (FUNCTIONS["abs"], FUNCTIONS["log10"]):
        assert sql_of(T.select(q=f(T.x)), dialect).count("SELECT") == plain


def run(t: ibis.Table, rows: list[tuple]) -> list[tuple]:
    con = duckdb.connect()
    con.execute("CREATE TABLE t (x DOUBLE, k BIGINT)")
    con.executemany("INSERT INTO t VALUES (?, ?)", rows)
    return con.execute(sql_of(t)).fetchall()


def test_abs_clears_the_sign_of_a_zero_and_keeps_nan_and_null():
    xs = [-0.0, 0.0, -2.5, 2.5, -math.inf, math.nan, None]
    out = [
        q for (q,) in run(T.order_by(T.k).select(q=T.x.abs()), [(x, i) for i, x in enumerate(xs)])
    ]
    assert repr(out) == repr([0.0, 0.0, 2.5, 2.5, math.inf, math.nan, None])


@pytest.mark.parametrize("name", ["log10", "exp"])
def test_the_layers_compute_the_function(name):
    step = {
        "log10": lambda x: math.log10(max(abs(x), 1.0)),
        "exp": lambda x: math.exp(min(x, 1.0)),
    }[name]
    xs = [-1e300, -3.0, 0.0, 0.5, 7.0, 1e10]
    want = []
    for x in xs:
        for _ in range(5):
            x = step(x)
        want.append(x)
    rows = [(x, i) for i, x in enumerate(xs)]
    e = nested(FUNCTIONS[name], 5)
    assert [q for (q,) in run(T.select(q=e), rows)] == pytest.approx(want, rel=1e-14)
    grouped = dict(run(T.group_by("k").agg(q=e.max()), rows))
    assert [grouped[i] for i in range(len(xs))] == pytest.approx(want, rel=1e-14)
    kept = {k for _, k in run(T.filter(e > 0.5), rows)}
    assert kept == {i for i, q in enumerate(want) if q > 0.5}


DEEP = (T.x.log10() + 1.0).log10()
"""It raises where `x` is not above 0, and its text is long enough to bind."""


@pytest.mark.parametrize(
    "t",
    [
        T.select(q=ibis.cases((T.k > 0, (DEEP + 1.0).log10()), else_=0.0)),
        T.select(q=ibis.coalesce(T.k.cast("float64"), (DEEP + 1.0).log10())),
        T.group_by("k").agg(q=(DEEP + 1.0).log10().max(where=T.k > 0)),
    ],
    ids=["case", "coalesce", "filtered measure"],
)
def test_an_operand_that_no_row_reads_raises_nothing(t):
    assert run(t, [(-1.0, 0), (1e10, 0)])
    with pytest.raises(duckdb.Error, match="domain"):
        run(T.select(q=(DEEP + 1.0).log10()), [(-1.0, 0)])


R = ibis.table(
    {
        "i": "int64",
        "j": "int64",
        "s": "string",
        "u": "string",
        "x": "float64",
        "ts": "timestamp(6)",
    },
    name="r",
)
CHAINS = {
    "remainder": (R.i, lambda e: e % R.j),
    "remainder on the right": (R.i, lambda e: R.j % e),
    "absolute value": (R.i, lambda e: (e - R.j).abs()),
    "shift": (R.i, lambda e: e << 1),
    "coalesce": (R.i, lambda e: ibis.coalesce(e, R.j)),
    "day later": (R.ts, lambda e: e + ibis.interval(days=1)),
    "upper": (R.s, lambda e: e.upper()),
    "lower of upper": (R.s, lambda e: e.upper().lower()),
}
"""Operations that a guard or a `CASE` repeats, over a chain of the same one (#6902)."""


@pytest.mark.parametrize("dialect", [DUCKDB, SPARK], ids=lambda d: d.name)
@pytest.mark.parametrize("name", CHAINS)
def test_a_chain_adds_as_much_at_each_level(name, dialect):
    e, f = CHAINS[name]
    sizes = [len(sql_of(R.select(q=e), dialect))]
    for _ in range(9):
        e = f(e)
        sizes.append(len(sql_of(R.select(q=e), dialect)))
    steps = [b - a for a, b in itertools.pairwise(sizes)]
    assert max(steps[5:]) < 1.5 * max(steps[:4])


@pytest.mark.parametrize("dialect", [DUCKDB, SPARK], ids=lambda d: d.name)
@pytest.mark.parametrize(
    ("e", "most"),
    [
        (R.s.substr(1, 9).substr(0, 3), 2_500),
        (R.s.strip().upper().substr(0, 3), 2_500),
        (R.s.substr(0, 3).lpad(5, "0"), 5_000),
        (ibis.coalesce(R.s.strip().upper().nullif(""), "x"), 2_500),
        (R.ts + ibis.interval(days=1) + ibis.interval(hours=1) + ibis.interval(minutes=1), 2_500),
    ],
    ids=["substr twice", "substr of upper", "lpad of substr", "clean text", "three steps in time"],
)
def test_a_few_functions_in_each_other_stay_small(e, most, dialect):
    # They took 97, 14, 41, 2 and 10 kB on DuckDB.
    assert len(sql_of(R.select(q=e), dialect)) < most


def test_a_constant_start_leaves_no_arithmetic():
    sql = sql_of(R.select(q=R.s.substr(0, 3)))
    assert "SUBSTRING" in sql.upper() and "ELSE" not in sql.upper().split("SUBSTRING")[0]


@pytest.mark.parametrize("zero", [0.0, -0.0])
def test_an_arm_with_another_zero_is_not_the_operand_of_the_condition(zero):
    """`0.0 == -0.0`, but `-0.0 + -0.0` keeps the sign and `-0.0 + 0.0` doesn't."""
    long = T.x
    for _ in range(4):
        long = long.abs()
    read, other = (-long + z for z in (zero, -zero))
    t = T.select(q=ibis.ifelse(read <= 0.0, other, read))
    assert repr(run(t, [(-0.0, 0)])) == repr([(-0.0 + -zero,)])


def test_an_operand_that_only_an_arm_has_stays_there():
    """The condition computes `k + 1`; `1 // k` raises where the condition is false."""
    t = T.select(q=ibis.ifelse(T.k + 1 > 1, (1 / T.k.cast("float64")).log10() + 1.0, 0.0))
    assert run(t, [(1.0, 0)]) == [(0.0,)]


def test_an_arm_of_a_case_in_the_condition_is_not_computed_on_every_row():
    """`log10(x)` stands in an arm of the inner `CASE` and in one of the outer: `x = -1` takes
    neither."""
    long = T.x.log10()
    for _ in range(4):
        long = (long + 1.0).abs()
    t = T.select(q=ibis.ifelse(ibis.ifelse(T.x > 0, long > 1, T.k > 5), long, 7.0))
    assert run(t, [(-1.0, 1)]) == [(7.0,)]


def test_chains_give_the_same_rows_as_their_steps():
    rows = [(None, None, None), (7, "  aBcdef ", "2024-02-28 23:59:59"), (-7, "", "1969-12-31")]
    con = duckdb.connect()
    con.execute("CREATE TABLE r (i BIGINT, j BIGINT, s VARCHAR, ts TIMESTAMP)")
    con.executemany("INSERT INTO r VALUES (?, 5, ?, ?)", rows)
    t = R.select(
        a=((R.i % R.j).abs() % 3).abs(),
        b=R.s.strip().upper().substr(1, 4).substr(0, 2).lpad(3, "0"),
        c=ibis.coalesce(R.s.strip().nullif(""), "none"),
        d=R.ts + ibis.interval(days=1) + ibis.interval(seconds=1),
    )
    got = con.execute(sql_of(t)).fetchall()
    assert [(a, b, c, None if d is None else str(d)) for a, b, c, d in got] == [
        (None, None, "none", None),
        (2, "0BC", "aBcdef", "2024-03-01 00:00:00"),
        (2, "000", "none", "1970-01-01 00:00:01"),
    ]
