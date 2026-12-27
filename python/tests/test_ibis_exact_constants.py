"""Ibis arithmetic of integers and constants like 0.1 (#5616, D74): Ibis writes
the constant bare, so DuckDB computes a DECIMAL, exactly, where Ibis types a
float64. The plan does as DuckDB does, and gives a double at its output."""

import json
from decimal import Decimal
from typing import Any

import duckdb
import ibis
import pyarrow as pa
import pytest

import sverify as sv
from sverify._unsupported import Unsupported
from sverify.errors import RouteError
from sverify.ibis_substrait import to_substrait_json

L: Any = ibis.literal
VALUES = [1, 2, 3, 4, 6, 7, 8, 20, -3, -7, 0, None]
D = [0.1, 0.2, 0.3, 0.4, 0.6, 0.7, 0.8, 2.0, -0.3, -0.7, 0.0, None]


def table(kind: str) -> pa.Table:
    top = {"int8": 127, "int64": 2**53 + 1}[kind]
    data = [*VALUES, top]
    n = pa.array(data, getattr(pa, kind)())
    return pa.table({"k": pa.array(range(len(data)), pa.int64()), "n": n, "d": [*D, 1.0]})


#: Values Ibis types float64 or int64, which DuckDB computes from a DECIMAL.
VALUE = {
    "product": lambda t: t.n * 0.1,
    "sum": lambda t: t.n + 0.1,
    "difference": lambda t: 0.1 - t.n,
    "remainder": lambda t: t.n % 0.1,
    "remainder by 2.5": lambda t: t.n % 2.5,
    "chain": lambda t: t.n * 0.1 * 0.1 * 0.1,
    "two constants": lambda t: L(0.1) + L(0.2),
    "an exponent": lambda t: t.n * 1e-05,
    "negated": lambda t: -(t.n * 0.1),
    "abs": lambda t: (t.n * 0.1).abs(),
    "floor": lambda t: (t.n * 0.1 * 10).floor(),
    "ceil": lambda t: (t.n * 0.1 * 10).ceil(),
    "round": lambda t: (t.n * 0.25).round(),
    "round to a place": lambda t: (t.n * 0.15).round(1),
    "round to more places": lambda t: (t.n * 0.15).round(4),
    "floor division": lambda t: (t.n * 0.1) // 0.1,
    "quotient": lambda t: t.n * 0.1 / 3,
    "square root": lambda t: (t.n * 0.1).abs().sqrt(),
    "sign": lambda t: (t.n * 0.1).sign(),
    "beside a double": lambda t: t.n * 0.1 + t.d,
    "ifelse": lambda t: ibis.ifelse(t.n > 2, t.n * 0.1, 0.25),
    "ifelse of a double": lambda t: ibis.ifelse(t.n > 2, t.n * 0.1, t.d),
    "coalesce": lambda t: (t.n * 0.1).fill_null(0.25),
    "ifelse with a NULL": lambda t: ibis.ifelse(t.n > 2, t.n * 0.1, ibis.null()),
    "coalesce with a NULL": lambda t: ibis.coalesce(ibis.null(), t.n * 0.1, 0.25),
    "greatest": lambda t: ibis.greatest(t.n * 0.1, 0.25),
    "clip": lambda t: (t.n * 0.1).clip(lower=0.25),
    "nullif": lambda t: (t.n * 0.1).nullif(0.3),
    "as text": lambda t: (t.n * 0.1).cast("string"),
    "as a decimal": lambda t: (t.n * 0.15).cast("decimal(20, 1)"),
    "is NaN": lambda t: (t.n * 0.1).isnan(),
    "window sum": lambda t: (t.n * 0.1).sum().over(ibis.window(order_by="k", preceding=1)),
}

#: Conditions, each true for other rows in double than in DECIMAL.
CONDITION = {
    "equal": lambda t: t.n * 0.1 == 0.3,
    "greater": lambda t: t.n * 0.1 > 0.3,
    "isin": lambda t: (t.n * 0.1).isin([0.3, 0.6, 0.7]),
    "between": lambda t: (t.n * 0.1).between(0.1, 0.6),
    "no remainder": lambda t: t.n % 0.1 == 0,
    "constants": lambda t: L(0.1) + L(0.2) == 0.3,
    "a branch": lambda t: ibis.ifelse(t.n > 2, t.n * 0.1, 0.0) == 0.3,
    "a quotient": lambda t: t.n * 0.1 == t.n / 10,
    "a double column": lambda t: t.n * 0.1 == t.d,
}

#: Whole queries: the DECIMAL is kept through columns, unions, joins and groups.
QUERY = {
    "a column": lambda t: t.mutate(x=t.n * 0.1).filter(lambda s: s.x == 0.3).select("k", q="x"),
    "a named constant": lambda t: t.mutate(c=L(0.1)).filter(lambda s: s.n * s.c == 0.3)[["k"]],
    "a union": lambda t: (
        t.select("k", q=t.n * 0.1).union(t.select("k", q=t.n + 0.15)).filter(lambda s: s.q == 0.3)
    ),
    "a union with a double": lambda t: t.select("k", q=t.n * 0.1).union(t.select("k", q="d")),
    "a group": lambda t: t.group_by(q=t.n * 0.1).agg(k=lambda s: s.k.min()),
    "a sum": lambda t: t.group_by(k=t.k % 2).agg(q=(t.n * 0.1).sum()).filter(lambda s: s.q > 0),
    "a sum's product": lambda t: t.group_by(k=t.k % 2).agg(q=t.n.sum() * 0.1),
    "extremes": lambda t: t.agg(q=(t.n * 0.1).max(), k=(t.n * 0.1).nunique()),
    "lag": lambda t: (
        t.mutate(x=t.n * 0.1)
        .mutate(q=lambda s: s.x.lag().over(ibis.window(order_by="k")))
        .filter(lambda s: s.q.isin([0.3, 0.6, 0.7]))
        .select("k", "q")
    ),
    "a filled table": lambda t: t.select("k", q=t.n * 0.1).fill_null({"q": 0.25}),
}


def rows(data: list[dict]) -> list[list]:
    """`data` in one order, its decimals as the nearest doubles. pyarrow's own
    cast, which Ibis's `to_pyarrow` applies, is off by a last digit."""
    plain = [[float(v) if isinstance(v, Decimal) else v for v in r.values()] for r in data]
    return sorted(plain, key=repr)


def both(data: pa.Table | str, build, exact: bool = False) -> tuple[list, list]:
    """The rows of `build` from sverify and from the SQL Ibis writes, on DuckDB."""
    data = table(data) if isinstance(data, str) else data
    con = sv.connect()
    con.put("t", data)
    query = build(ibis.table(ibis.memtable(data).schema(), name="t"))
    ours = sv.verify(query, on_inferred="ignore").run(con, "duckdb", unverified=True)
    assert all(not pa.types.is_decimal(f.type) or exact for f in ours.schema)
    duck = duckdb.connect()
    duck.register("t", data)
    cursor = duck.execute(ibis.to_sql(query, dialect="duckdb"))
    names = [c[0] for c in cursor.description]
    theirs = [dict(zip(names, r, strict=True)) for r in cursor.fetchall()]
    return rows(ours.to_pylist()), rows(theirs)


@pytest.mark.parametrize("kind", ["int8", "int64"])
@pytest.mark.parametrize("name", list(VALUE))
def test_a_value_is_duckdbs(kind, name):
    ours, ibis_rows = both(kind, lambda t: t.select("k", q=VALUE[name](t)), "decimal" in name)
    assert ours == ibis_rows


@pytest.mark.parametrize("kind", ["int8", "int64"])
@pytest.mark.parametrize("name", list(CONDITION))
def test_a_condition_keeps_duckdbs_rows(kind, name):
    ours, ibis_rows = both(kind, lambda t: t.filter(CONDITION[name](t)).select("k"))
    assert ours == ibis_rows


@pytest.mark.parametrize("name", list(QUERY))
def test_a_query_keeps_the_decimal(name):
    ours, ibis_rows = both("int64", QUERY[name])
    assert ours == ibis_rows


T = ibis.table({"n": "int64", "j": "int64", "d": "float64"}, name="t")

#: What is refused, and the same with the column cast, which computes in double.
REFUSED = {
    "past 38 decimal places": (
        lambda n: n * 0.1234567890123456 * 0.1234567890123456 * 0.1234567890123456,
        "more than 38 digits",
    ),
    "median": (lambda n: (n * 0.1).median(), "median of a number that DuckDB computes"),
    "round to tens": (lambda n: (n * 0.1).round(-1), "0 or more"),
    "a list": (lambda n: ibis.array([n * 0.1]), "Array of numbers that DuckDB computes"),
}


@pytest.mark.parametrize("name", list(REFUSED))
def test_what_has_no_decimal_is_refused_with_the_cast_to_write(name):
    build, why = REFUSED[name]

    def query(n):
        value = build(n)
        return T.agg(x=value) if name == "median" else T.select(x=value)

    with pytest.raises(Unsupported, match=why) as refused:
        to_substrait_json(query(T.n))
    assert 'cast the column with .cast("float64")' in str(refused.value)
    to_substrait_json(query(T.n.cast("float64")))


#: Whole numbers, their neighbours and exact ties of both signs, over 0.05.
EDGES = [0, 1, 2, 3, 5, 9, 10, 11, 19, 20, 21, 25, 29, 30, 31, 50, 70, 2**53 + 1, 2**63 - 1]


@pytest.mark.parametrize(
    "build",
    [
        lambda x: x.floor(),
        lambda x: x.ceil(),
        lambda x: x.round(),
        *(lambda x, k=k: x.round(k) for k in (0, 1, 2, 3)),
    ],
    ids=["floor", "ceil", "round", "round 0", "round 1", "round 2", "round 3"],
)
def test_rounding_at_the_edges_is_duckdbs(build):
    """duckdb-decimal-round, through the plan's casts."""
    n = pa.array([*EDGES, *(-v for v in EDGES)], pa.int64())
    data = pa.table({"k": pa.array(range(len(n)), pa.int64()), "n": n})
    ours, ibis_rows = both(data, lambda t: t.select("k", q=build(t.n * 0.05)))
    assert ours == ibis_rows


def test_duckdbs_median_of_a_decimal_truncates():
    """Why `median` is refused (duckdb-quantile-cont-interpolation)."""
    sql = "SELECT median(x) FROM (VALUES (0.1), (0.2)) v(x)"
    assert duckdb.connect().execute(sql).fetchall() == [(Decimal("0.1"),)]


@pytest.mark.parametrize("kind", ["int32", "int64"])
@pytest.mark.parametrize("name", ["product", "remainder"])
def test_a_product_of_columns_is_capped_at_38_digits(kind, name):
    """The model counts 41 digits for it, and checks the capped type's overflow."""
    n = pa.array([3, -7, 10**6, None], getattr(pa, kind)())
    data = pa.table({"k": pa.array(range(4), pa.int64()), "n": n})

    def build(t):
        product = t.n * 0.1 * t.n
        return t.select("k", q=product % 0.7 if name == "remainder" else product)

    ours, ibis_rows = both(data, build)
    assert ours == ibis_rows


def test_a_product_past_38_digits_raises_as_on_duckdb():
    data = pa.table({"k": pa.array([0], pa.int64()), "n": pa.array([4 * 10**18], pa.int64())})
    with pytest.raises(Exception, match="(?i)overflow"):
        both(data, lambda t: t.select("k", q=t.n * 0.1 * t.n * 0.1 * t.n))


#: A remainder of a decimal product that Ibis types as its first factor, `decimal(9, 3)` or
#: `decimal(4, 0)`: too few places, or too few whole digits.
REMAINDER: dict[str, Any] = {
    "a branch": lambda t: (t.k > 0).ifelse(t.a, (t.a * t.r) % 5),
    "coalesce": lambda t: ibis.coalesce((t.a * t.r) % 5, t.a),
    "greatest": lambda t: ibis.greatest(t.a, (t.a * t.r) % 5),
    "whole digits": lambda t: (t.w * t.r) % 900,
}


@pytest.mark.parametrize("name", list(REMAINDER))
def test_a_remainder_of_a_product_keeps_its_digits(name):
    """Beside a column of fewer places too, as Ibis's own SQL does; a refresh once stored
    3.887 for 3.88722 (#5672)."""
    data = pa.table(
        {
            "k": pa.array([0, 1, 2, 3], pa.int64()),
            "a": pa.array([Decimal("2.345"), Decimal("1.001"), None, Decimal("-7.777")]),
            "r": pa.array([Decimal("1.23"), Decimal("9.99"), Decimal("1.00"), Decimal("2.50")]),
            "w": pa.array([Decimal(100), Decimal(80), Decimal(7), Decimal(-90)]),
        },
        schema=pa.schema(
            {
                "k": pa.int64(),
                "a": pa.decimal128(9, 3),
                "r": pa.decimal128(4, 2),
                "w": pa.decimal128(4, 0),
            }.items()
        ),
    )
    for build in (
        lambda t: t.select("k", q=REMAINDER[name](t)),
        lambda t: t.agg(q=REMAINDER[name](t).sum()),
    ):
        ours, ibis_rows = both(data, build, exact=True)
        assert ours == ibis_rows
    if name == "a branch":
        assert ours == [[-3.89165]]


#: Two columns that Ibis types alike, of three places and of five.
MANY: dict[str, Any] = {
    "remainder": lambda t: t.select(x=(t.r * t.a) % 5),
    "product": lambda t: t.select(x=t.r * t.a),
}
MEET: dict[str, Any] = {
    "union, few first": lambda few, many: few.union(many),
    "union, many first": lambda few, many: many.union(few),
    "union, distinct": lambda few, many: few.union(many, distinct=True),
    "union of three": lambda few, many: few.union(few).union(many),
    "union of a union": lambda few, many: few.union(few.union(many)),
    "union of a distinct union": lambda few, many: few.union(many, distinct=True).union(few),
}


def amounts() -> pa.Table:
    rows = [("1.11", "3.502"), ("2.00", "1.500"), ("7.77", "2.345"), ("2.00", "3.000"), (None, "1")]
    return pa.table(
        {
            "a": pa.array([a and Decimal(a) for a, _ in rows], pa.decimal128(9, 2)),
            "r": pa.array([Decimal(r) for _, r in rows], pa.decimal128(12, 3)),
        }
    )


@pytest.mark.parametrize("many", MANY)
@pytest.mark.parametrize("name", MEET)
def test_columns_of_a_set_operation_have_one_scale(name, many):
    """What reads the result took the first input's places: a sum gave 12.969 for 12.96922,
    called proved (#5715)."""
    uses = {
        "rows": lambda q: q,
        "sum": lambda q: q.agg(s=q.x.sum()),
        "filter": lambda q: q.filter(q.x > Decimal("3.88721")),
    }
    for use in uses.values():

        def build(t, use=use):
            return use(MEET[name](t.select(x=t.r), MANY[many](t)))

        ours, ibis_rows = both(amounts(), build, exact=True)
        assert ours == ibis_rows


@pytest.mark.parametrize("many", MANY)
def test_in_a_subquery_of_another_scale(many):
    for build in (
        lambda t: t.filter(t.r.isin(MANY[many](t).x)).select("r"),
        lambda t: MANY[many](t).filter(lambda s: s.x.isin(t.select(x=t.r).x)),
    ):
        ours, ibis_rows = both(amounts(), build, exact=True)
        assert ours == ibis_rows and ours


@pytest.mark.parametrize("operation", ["intersect", "difference"])
def test_intersect_and_difference_of_a_product_are_refused(operation):
    """Of any computed decimal, whatever its scale (#27). If one runs, move it to `MEET`."""
    t = ibis.table({"a": "decimal(9, 2)", "r": "decimal(12, 3)"}, name="t")
    con = sv.connect()
    con.put("t", amounts())
    query = getattr(t.select(x=t.r), operation)(MANY["product"](t))
    with pytest.raises(RouteError, match="decimal arithmetic"):
        sv.verify(query, on_inferred="ignore").run(con, "duckdb", unverified=True)


def test_a_set_operation_of_one_scale_has_no_cast():
    """Its plan is as before, also where the digits before the point differ."""
    t = ibis.table({"a": "decimal(9, 2)", "b": "decimal(9, 2)"}, name="t")
    few, more = t.select(x=t.a), t.select(x=t.a + t.b)
    for query in (few.union(more), more.intersect(few), t.filter(t.a.isin(more.x))):
        assert "cast" not in to_substrait_json(query)


def test_a_remainder_whose_digits_the_model_cannot_hold_is_refused():
    with pytest.raises(Unsupported, match="more than 38 digits"):
        to_substrait_json(T.select(x=(T.n * 0.1 * T.j) % 0.1234))


def _types(plan: str) -> set[str]:
    """The numeric types a plan casts to or holds constants of."""
    found: set[str] = set()

    def walk(o):
        if isinstance(o, dict):
            if "literal" in o:
                found.update(o["literal"])
            if "cast" in o:
                found.update(o["cast"]["type"])
            o = list(o.values())
        if isinstance(o, list):
            for v in o:
                walk(v)

    walk(json.loads(plan)["relations"])
    return found


@pytest.mark.parametrize(
    "build",
    [
        lambda n: T.select(x=n * 0.1),
        lambda n: T.select(x=n % 0.1),
        lambda n: T.filter(n * 0.1 == 0.3),
        lambda n: T.group_by("j").agg(x=(n * 0.1).sum()),
    ],
    ids=["product", "remainder", "compared", "summed"],
)
def test_the_cast_column_computes_in_double(build):
    """The plan 0.12 wrote for the bare column, so its stored nodes resume."""
    assert "decimal" in _types(to_substrait_json(build(T.n)))
    assert _types(to_substrait_json(build(T.n.cast("float64")))) == {"fp64"}


def test_ibis_drops_the_cast_of_the_product():
    """Ibis types it a float64 already, so only the column's cast helps."""
    bare = to_substrait_json(T.filter(T.n * 0.1 == 0.3))
    assert to_substrait_json(T.filter((T.n * 0.1).cast("float64") == 0.3)) == bare


@pytest.mark.parametrize(
    "query",
    [
        T.select(x=L(0.5)),
        T.select(x=T.d.fill_null(0.0)),
        T.select(x=ibis.ifelse(T.d > 0.5, 0.5, 0.25)),
        T.filter(T.d * 0.1 > 0.3),
    ],
    ids=["constant", "filled", "branches", "double column"],
)
def test_constants_beside_no_integer_stay_doubles(query):
    assert _types(to_substrait_json(query)) == {"fp64"}


#: `K` is a DECIMAL to DuckDB, as Ibis writes a bare `0.1` for it.
K: Any = L(0.1, "float32")

FLOAT32_CONSTANT = {
    "a double": lambda t: t.d == K,
    "a double beside its column": lambda t: t.d == t.c,
    "its column": lambda t: t.c == 0.1,
    "isin": lambda t: t.d.isin([t.c]),
    "between": lambda t: t.d.between(t.c, 1.0),
    "ifelse": lambda t: t.d >= ibis.ifelse(t.n > 1, K, L(0.5, "float32")),
    "an integer's product": lambda t: t.n * 0.1 == K,
    "a sum": lambda t: t.d + K,
    "a cast": lambda t: K.cast("float64"),
    "greatest": lambda t: ibis.greatest(t.d, t.c),
    "fill_null": lambda t: t.d.nullif(0.5).fill_null(t.c),
    "an integer": lambda t: t.n > t.c,
    "an integer, isin": lambda t: t.n.isin([t.c, L(2.0, "float32")]),
    "an integer, between": lambda t: t.n.between(t.c, L(2.5, "float32")),
    "a float32": lambda t: t.f == K,
    "a float32, isin": lambda t: t.f.isin([K, L(0.5, "float32")]),
    "a float32, between": lambda t: t.f.between(K, 1.0),
    "a float32, fill_null": lambda t: t.f.fill_null(K),
}


@pytest.mark.parametrize("name", list(FLOAT32_CONSTANT))
def test_a_float32_constant_is_the_decimal_ibis_writes(name):
    """It was rounded to a float32 first, 0.10000000149011612."""
    single = pa.scalar(0.1, pa.float32()).as_py()
    data = pa.table({"k": [1, 2, 3], "n": [1, 2, 3], "d": [0.1, single, 0.5]})
    data = data.append_column("f", pa.array([0.1, 0.5, None], pa.float32()))
    ours, ibis_rows = both(
        data, lambda t: t.mutate(c=K).select("k", q=lambda s: FLOAT32_CONSTANT[name](s))
    )
    assert ours == ibis_rows


NESTED: dict[str, Any] = {
    "ifelse": lambda t, e: ibis.ifelse(t.k == 1, None, e),
    "ifelse first": lambda t, e: ibis.ifelse(t.k != 1, e, None),
    "cases": lambda t, e: ibis.cases((t.k == 1, None), (t.k == 2, e), else_=None),
    "coalesce": lambda t, e: ibis.coalesce(None, e),
    "greatest": lambda t, e: ibis.greatest(e, L(0.05, "float32")),
}


@pytest.mark.parametrize("inner", list(NESTED))
@pytest.mark.parametrize("outer", list(NESTED))
def test_a_float32_constant_in_nested_branches_is_a_float32(outer, inner):
    """It was the DECIMAL 0.1 where no branch says FLOAT. DuckDB casts here, as Ibis's own cast
    of a DECIMAL(3, 2) result is Arrow's, which gives 0.09999999403953552 for 0.10."""
    data = pa.table({"k": [1, 2, 3]})
    t = ibis.table(ibis.memtable(data).schema(), name="t")
    query = t.select("k", q=NESTED[outer](t, NESTED[inner](t, K)))
    con, duck = sv.connect(), duckdb.connect()
    con.put("t", data)
    duck.register("t", data)
    ours = sv.verify(query, on_inferred="ignore").run(con, "duckdb")
    theirs = duck.sql(f"SELECT k, q::FLOAT AS q FROM ({ibis.to_sql(query, 'duckdb')})")
    assert (
        ours.schema.field("q").type == query.schema().to_pyarrow().field("q").type == pa.float32()
    )
    assert rows(ours.to_pylist()) == rows(theirs.to_arrow_table().to_pylist())


def test_a_float32_constant_that_an_outer_join_may_miss_is_refused():
    """Its column holds NULL too, so it is not the constant."""
    t = ibis.table({"i": "int64"}, name="t")
    right = ibis.table({"j": "int64"}, name="r").mutate(c=K)
    joined = t.left_join(right, t.i == right.j).select("i", "c")
    with pytest.raises(Unsupported, match="write the constant as a Python float"):
        to_substrait_json(joined)


def test_the_largest_of_a_float32_constant_is_refused():
    t = ibis.table({"i": "int64"}, name="t").mutate(c=K)
    with pytest.raises(Unsupported, match="write the constant as a Python float"):
        to_substrait_json(t.aggregate(x=t.c.max()))


def test_a_value_without_a_table_is_a_double():
    """`con.execute(ibis.coalesce(...))` of constants, as Ibis's own test has it."""
    value = ibis.coalesce(ibis.null(), ibis.null(), 3.14).name("x").as_table()
    assert "decimal" not in to_substrait_json(value)


FLOAT32_SPELLING = {
    "max": lambda t: t.aggregate(k=1, q=t.c.max()),
    "union": lambda t: ibis.union(t.select("k", q="c"), t.select("k", q=t.c)),
    "a float32 beside its column": lambda t: t.select("k", q=t.f == t.c),
    "left join": lambda t: (
        t.select("k").left_join(t.select(j=t.k + 1, q=t.c), [("k", "j")]).select("k", "q")
    ),
}


@pytest.mark.parametrize("name", list(FLOAT32_SPELLING))
def test_a_cast_constant_is_a_float32_where_the_bare_one_is_refused(name):
    f = pa.array([0.1, 0.5, None], pa.float32())
    data = pa.table({"k": pa.array([1, 2, 3], pa.int64()), "f": f})

    def build(constant):
        return lambda t: FLOAT32_SPELLING[name](t.mutate(c=constant))

    with pytest.raises(Unsupported, match="float32"):
        both(data, build(K))
    ours, ibis_rows = both(data, build(L(0.1).cast("float32")))
    assert ours == ibis_rows


def test_isin_of_another_tables_column_compares_the_decimals():
    # As doubles, `2**53 * 0.1` and `(2**53 + 1) * 0.1` are one value.
    data = pa.table({"n": pa.array([2**53, 3], pa.int64()), "m": pa.array([2**53 + 1, 3])})

    def build(t):
        other = t.view()
        return t.filter((t.n * 0.1).isin(other.select(q=other.m * 0.1).q)).select("n")

    ours, ibis_rows = both(data, build)
    assert ours == ibis_rows == [[3]]


def test_d74_row_21_the_last_digit_of_the_result():
    data = pa.table({"n": pa.array([4], pa.int64())})
    t = ibis.memtable(data)
    assert ibis.duckdb.connect().to_pyarrow(t.n + 0.1).to_pylist() == [4.1000000000000005]
    ours, _ = both(data, lambda t: t.select(q=t.n + 0.1))
    assert ours == [[4.1]]


def test_d74_row_22_the_mean():
    data = pa.table({"n": pa.array([0, 1, 2], pa.int64())})
    ours, ibis_rows = both(data, lambda t: t.aggregate(q=(t.n * 0.1).mean()))
    assert ibis_rows == [[0.09999999999999999]]
    # The plan's 0.1, with the doubles summed in DuckDB's order (D35).
    assert ours == [[0.10000000000000002]]


@pytest.mark.parametrize("dtype", ["int8", "int64"])
def test_arithmetic_on_a_sum_or_a_count_verifies(dtype):
    """The analysis knows that the product's decimal holds a COUNT, and a SUM that passed its
    own check (#5642); and that an absolute value is not negative."""
    t = ibis.table({"n": dtype}, name="t")
    verdict = {
        "sum": sv.verify(t.agg(x=t.n.sum() * 0.01)).verdict,
        "count": sv.verify(t.agg(x=t.count() * 0.1)).verdict,
        "sqrt": sv.verify(t.select(x=(t.n * 0.1).abs().sqrt())).verdict,
        "ln": sv.verify(t.select(x=((t.n * 0.1).abs() + 1).ln())).verdict,
    }
    assert verdict.pop("sum") == "proved_with_checks"
    assert set(verdict.values()) == {"proved"}, verdict


SINGLES = [L(v, "float32") for v in (0.5, 99.5, 7.5)]
#: Values that are one of several decimals of one scale and other precisions (#6309).
MIXED = {
    "union": lambda t: ibis.union(*(t.select("k", v=c) for c in SINGLES)),
    "greatest of constants": lambda t: t.select("k", v=ibis.greatest(*SINGLES)),
    "greatest of columns": lambda t: t.select("k", v=ibis.greatest(t.a, t.b)),
    "ifelse": lambda t: t.select("k", v=ibis.ifelse(t.k < 2, t.a, t.b)),
}
MIXED_USE = {
    "mean": lambda u: u.aggregate(q=u.v.mean().cast("float64")),
    "mean over a window": lambda u: u.select(
        q=u.v.mean().over(ibis.window(group_by="k")).cast("float64")
    ),
    "text": lambda u: u.select(q=u.v.cast("string")),
}


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("use", list(MIXED_USE))
@pytest.mark.parametrize("name", list(MIXED))
def test_decimals_of_one_scale_have_the_digits_of_the_widest(name, use, engine):
    a = pa.array([Decimal("0.10"), Decimal("0.20")], pa.decimal128(3, 2))
    b = pa.array([Decimal("1234567.89"), Decimal("99999999.99")], pa.decimal128(18, 2))
    data = pa.table({"k": pa.array([1, 2], pa.int64()), "a": a, "b": b})
    query = MIXED_USE[use](MIXED[name](ibis.table(ibis.memtable(data).schema(), name="t")))
    con = sv.connect(engine)
    con.put("t", data)
    ours = sv.verify(query, on_inferred="ignore").run(con, engine)
    duck = duckdb.connect()
    duck.register("t", data)
    theirs = [r[0] for r in duck.execute(ibis.to_sql(query, dialect="duckdb")).fetchall()]
    assert ours.schema.field("q").type in (pa.float64(), pa.string(), pa.large_string())
    assert sorted(ours["q"].to_pylist()) == pytest.approx(sorted(theirs))


@pytest.mark.parametrize("name", ["mean", "std", "var"])
def test_a_statistic_of_float32_constants_is_duckdbs(name):
    data = pa.table({"k": pa.array([1], pa.int64()), "a": [Decimal("0.1")], "b": [Decimal("0.2")]})

    def build(t):
        u = MIXED["union"](t)
        return u.aggregate(q=getattr(u.v, name)())

    ours, ibis_rows = both(data, build)
    assert ours == [[pytest.approx(ibis_rows[0][0], rel=1e-12)]]
