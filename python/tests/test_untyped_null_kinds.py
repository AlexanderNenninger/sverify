"""Beside a column of NULLs without a type, a value's type is its own in every later step (#7112,
ruling 695). The plan states such a column as an integer, so a cast of `coalesce(u, f)` to BIGINT
was dropped: the plan was proved, and it gave 1.25 in place of 1."""

import datetime as dt
from collections.abc import Callable

import duckdb
import ibis
import ibis.expr.types as ir
import pyarrow as pa
import pytest

import sverify as sv
from _engines import PROFILED
from sverify.errors import SverifyError

TABLE = pa.table(
    {
        "a": pa.array([1, 2, 3, 4], pa.int64()),
        # An Ibis cast to an integer truncates and DuckDB's rounds (D54): these give one value.
        "f": [1.25, 2.25, None, -3.0],
        "b": [True, False, None, True],
        "s": ["007", "x", None, ""],
        "d": [dt.date(2024, 1, 2), dt.date(1999, 5, 6), None, dt.date(2024, 1, 2)],
        "ts": [dt.datetime(2024, 1, 2, 3), dt.datetime(1999, 5, 6), None, dt.datetime(2024, 1, 2)],
        "tod": [dt.time(1, 2), dt.time(3), None, dt.time(1, 2)],
        "l": pa.array([[1, 2], [], None, [3, None]], pa.list_(pa.int64())),
        # A source column says its type, whatever it holds.
        "z": pa.nulls(4, pa.int64()),
    }
)
T = ibis.table(ibis.schema(TABLE.schema), name="t")
U = T.mutate(u=ibis.null())
BOUNDED = [T.f.between(-9, 9) | T.f.isnull()]

Form = Callable[[ir.Table, str], ir.Value]
FORMS: dict[str, Form] = {
    "coalesce": lambda t, x: ibis.coalesce(t.u, t[x]),
    "the value first": lambda t, x: ibis.coalesce(t[x], t.u),
    "fill_null": lambda t, x: t.u.fill_null(t[x]),
    "ifelse": lambda t, x: (t.a > 2).ifelse(t.u, t[x]),
    "greatest": lambda t, x: ibis.greatest(t.u, t[x]),
}


def check(query: ir.Table, engine: str, table: pa.Table = TABLE) -> pa.Table:
    """`query` is proved, and its rows are those of Ibis's SQL on DuckDB."""
    report = sv.verify(query, requires=BOUNDED, on_inferred="ignore")
    assert report.verdict is sv.Verdict.PROVED
    own = duckdb.connect()
    own.register("t", table)
    want = own.sql(ibis.to_sql(query, dialect="duckdb")).fetchall()
    con = sv.connect("duckdb")
    con.put("t", table)
    out = report.run(con, engine)
    assert sorted(repr(tuple(row.values())) for row in out.to_pylist()) == sorted(map(repr, want))
    return out


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("column", ["f", "b"])
@pytest.mark.parametrize("form", FORMS)
def test_a_cast_to_an_integer_stays(form: str, column: str, engine: str) -> None:
    value = FORMS[form]
    if form == "greatest" and column == "b":
        pytest.skip("no engine but DuckDB compares booleans here")
    later = U.select("a", o=value(U, column))
    for query in (
        U.select("a", r=value(U, column).cast("int64")),
        later.select("a", r=later.o.cast("int64")),
        later.filter(later.a < 4).select("a", r=ibis._.o.cast("int64")),
    ):
        assert check(query, engine)["r"].type == pa.int64()


def check_sql(sql: str, engine: str) -> None:
    """`sql` is proved, and its rows are DuckDB's."""
    report = sv.verify(sql, tables={"t": T}, requires=BOUNDED, on_inferred="ignore")
    assert report.verdict is sv.Verdict.PROVED
    own, con = duckdb.connect(), sv.connect("duckdb")
    own.register("t", TABLE)
    con.put("t", TABLE)
    got = [tuple(row.values()) for row in report.run(con, engine).to_pylist()]
    assert sorted(map(repr, got)) == sorted(map(repr, own.sql(sql).fetchall()))


TWICE = U.select("a", "f", "u").select("a", "f", "u")
CARRIED = {
    "two projections": TWICE,
    "a filter": U.filter(U.a < 4),
    "a union": U.select("a", "f", "u").union(U.select("a", "f", "u")),
    "a group": U.group_by("a", "u").agg(f=U.f.max()),
    "a measure": U.group_by("a").agg(u=U.u.max(), f=U.f.max()),
    "a window": U.select("a", "f", u=U.u.lag().over(ibis.window(order_by=U.a))),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("carried", CARRIED)
def test_a_null_carried_through_steps(carried: str, engine: str) -> None:
    q = CARRIED[carried]
    o = q.select("a", o=ibis.coalesce(q.u, q.f))
    check(o.select("a", r=o.o.cast("int64")), engine)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("null_first", [True, False])
def test_a_union_with_a_double(null_first: bool, engine: str) -> None:
    """In SQL: Ibis makes no union of an untyped column with a typed one."""
    arms = ["SELECT a, NULL AS o FROM t", "SELECT a, f AS o FROM t"]
    union = " UNION ALL ".join(arms if null_first else reversed(arms))
    check_sql(f"SELECT a, o::BIGINT AS r FROM ({union}) q", engine)


@pytest.mark.parametrize("engine", PROFILED)
def test_conditions_and_keys(engine: str) -> None:
    o = U.mutate(o=ibis.coalesce(U.u, U.f), y=ibis.coalesce(U.u, U.b))
    check(o.filter(o.o > 2).select("a"), engine)
    check(o.filter(o.y).select("a"), engine)
    keys = T.select(k="f")
    check(o.join(keys, o.o == keys.k).select("a"), engine)
    check(o.order_by("o").limit(2).select("a", "o"), engine)
    check(o.group_by("o").agg(n=o.a.max()), engine)
    check(o.select("a", r=ibis.dense_rank().over(ibis.window(order_by=o.o))), engine)


@pytest.mark.parametrize("engine", PROFILED)
def test_later_steps_read_the_values_type(engine: str) -> None:
    """Each was refused, or proved and then refused by every engine."""
    for column, use in [
        ("f", lambda o: o.agg(r=o.o.sum())),
        ("f", lambda o: o.select("a", r=o.o + 1)),
        ("f", lambda o: o.select("a", r=o.o == 1.25)),
        ("s", lambda o: o.select("a", r=o.o.length())),
        ("s", lambda o: o.select("a", r=ibis.coalesce(o.o, "none"))),
        ("d", lambda o: o.select("a", r=o.o.year())),
        ("ts", lambda o: o.agg(r=o.o.max())),
        ("b", lambda o: o.select("a", r=~o.o)),
        ("l", lambda o: o.select("a", r=o.o.length())),
    ]:
        check(use(U.select("a", o=ibis.coalesce(U.u, U[column]))), engine)


@pytest.mark.parametrize("step", ["the same", "a later", "behind a filter"])
@pytest.mark.parametrize(
    ("column", "use"),
    [
        *((c, lambda v: v.cast("int64")) for c in ("l", "tod", "d")),
        *((c, lambda v: v.max()) for c in ("l", "tod")),
        *((c, lambda v: v.min()) for c in ("l", "tod")),
    ],
)
def test_what_the_type_refuses_stays_refused(
    column: str, use: Callable[[ir.Value], ir.Value], step: str
) -> None:
    """The model has no such cast, and no order of lists and times in `max`. Each was proved."""
    t = U.select("a", "u", x=column)
    if step == "the same":
        query = t.select(r=use(ibis.coalesce(t.u, t.x)))
    else:
        o = t.select("a", o=ibis.coalesce(t.u, t.x))
        o = o.filter(o.a < 4) if step == "behind a filter" else o
        query = o.select(r=use(o.o))
    with pytest.raises(SverifyError, match="not supported|unsupported"):
        sv.verify(query)


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("null", ["NULL", "NULL::BIGINT", "NULL::DOUBLE"])
def test_the_sql_lift(null: str, engine: str) -> None:
    sql = f"""WITH q AS (SELECT a, {null} AS n, f FROM t),
        o AS (SELECT a, coalesce(n, f) AS o FROM q)
        SELECT a, o::BIGINT AS r, o + 1 AS p FROM o"""
    check_sql(sql, engine)


@pytest.mark.parametrize("engine", PROFILED)
def test_a_null_alone_and_a_source_column_keep_their_type(engine: str) -> None:
    alone = check(U.select("a", "u").select("a", r="u", n=ibis._.u.isnull()), engine)
    assert alone["r"].type == pa.int8()
    source = check(
        T.select("a", o=ibis.coalesce(T.z, T.a)).select(r=ibis._.o.cast("int64")), engine
    )
    assert source["r"].to_pylist() != [None] * 4


@pytest.mark.parametrize("engine", PROFILED)
def test_an_empty_table(engine: str) -> None:
    o = U.select(o=ibis.coalesce(U.u, U.f))
    out = check(o.select(r=o.o.cast("int64")), engine, TABLE.slice(0, 0))
    assert out["r"].type == pa.int64()
