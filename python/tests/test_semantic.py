"""Rewrites from contracts (`analysis/Sverify/Analysis/Semantic.lean`): the report's
`optimized` plan gives the same rows as the transformation on data that meets
the preconditions (`Rel.optimize_sound`), and is simpler."""

import json

import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _snowflake import snowflake_param
from sverify.engine import connect, plan_json, run_checker
from sverify.report import violations
from sverify.sql import to_sql
from sverify.testing import canonical
from sverify_dev.examples import orders
from sverify_duckdb import engine as duckdb_engine
from sverify_duckdb.dialect import DUCKDB
from sverify_polars import engine as polars_engine

pytestmark = pytest.mark.backend("duckdb")

T = ibis.table({"a": "int64", "b": "int64"}, name="t")
KEYED = {"t": [sv.unique("a")]}

SETTINGS = settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture, HealthCheck.too_slow],
)

# Each query, and the rewrite the key `a` allows.
REWRITTEN = [
    (T.distinct(), "distinct_key"),
    (T.select("a").distinct(), "distinct_key"),
    (T.filter(T.b > 0).select("b", "a").distinct(), "distinct_key"),
    (T.group_by("b").agg(n=T.a.nunique()), "distinct_agg_key"),
    (T.group_by(["a", (T.b + 1).name("c")]).agg(), "group_by_key"),
]


def has_aggregate(plan: dict) -> bool:
    return '"aggregate":' in json.dumps(plan)


@pytest.mark.parametrize(("expr", "rewrite"), REWRITTEN)
def test_keys_rewrite(expr, rewrite):
    report = sv.verify(expr, requires=KEYED)
    assert rewrite in report._optimized_rules


@pytest.mark.parametrize(("expr", "rewrite"), REWRITTEN)
def test_without_keys_nothing_is_rewritten(expr, rewrite):
    report = sv.verify(expr)
    assert report._optimized_rules == []


@pytest.mark.parametrize("expr", [T.distinct(), T.select("a").distinct(), REWRITTEN[4][0]])
def test_rewritten_plan_has_no_aggregate(expr):
    report = sv.verify(expr, requires=KEYED)
    assert has_aggregate(json.loads(plan_json(connect(), expr)))
    assert report._optimized is not None and not has_aggregate(report._optimized)
    assert "DISTINCT" not in to_sql(report._optimized, DUCKDB).upper()


def test_count_distinct_becomes_count():
    report = sv.verify(T.group_by("b").agg(n=T.a.nunique()), requires=KEYED)
    assert report._optimized is not None
    assert "DISTINCT" not in to_sql(report._optimized, DUCKDB).upper()


def test_key_on_another_column_does_not_rewrite():
    report = sv.verify(T.select("b").distinct(), requires=KEYED)
    assert report._optimized_rules == []


keyed_rows = st.lists(st.integers(-5, 5), max_size=20).flatmap(
    lambda bs: st.permutations(range(len(bs))).map(lambda a: list(zip(a, bs, strict=True)))
)


@pytest.mark.parametrize(("expr", "rewrite"), REWRITTEN)
@SETTINGS
@given(rows=keyed_rows)
def test_optimized_runs_agree(expr, rewrite, rows):
    tables = {
        "t": pa.table(
            {"a": [r[0] for r in rows], "b": [r[1] for r in rows]},
            schema=pa.schema([("a", pa.int64()), ("b", pa.int64())]),
        )
    }
    report = sv.verify(expr, requires=KEYED)
    want = canonical(
        tuple(r.values()) for r in duckdb_engine.run(plan_json(connect(), expr), tables).to_pylist()
    )
    assert report._optimized is not None
    for run in (duckdb_engine.run, polars_engine.run):
        got = run(report._optimized, tables)
        assert canonical(tuple(r.values()) for r in got.to_pylist()) == want


# Filters the contract implies (#78).

BOUNDED = {"t": [_.a >= 1, _.b.notnull()]}


@pytest.mark.parametrize(
    "expr",
    [
        T.filter(T.a >= 0),
        T.filter(T.b.notnull(), T.a > 0).select("b"),
    ],
)
def test_implied_filter_goes(expr):
    report = sv.verify(expr, requires=BOUNDED)
    assert report._optimized_rules == ["filter_implied"]
    assert report._optimized is not None
    assert "WHERE" not in to_sql(report._optimized, DUCKDB).upper()


def test_a_filter_goes_only_where_it_cannot_raise():
    """Dropping a filter refines the reference only where its condition cannot
    raise (#4469, ruling 475 A1): `a + 1` may overflow under `a >= 1` alone, so
    that filter stays, and with `a` bounded it goes."""
    expr = T.filter((T.a + 1) > 1)
    report = sv.verify(expr, requires=BOUNDED, on_inferred="off")
    assert report._optimized_rules == []
    bounded = {"t": [_.a >= 1, _.a <= 100, _.b.notnull()]}
    assert sv.verify(expr, requires=bounded)._optimized_rules == ["filter_implied"]
    # A filter it rules out stays where it may raise too.
    report = sv.verify(T.filter((T.a + 1) < 0), requires=BOUNDED, on_inferred="off")
    assert report._optimized_rules == []


def test_filter_the_contract_rules_out_is_empty():
    report = sv.verify(T.filter(T.a < 0).select("b"), requires=BOUNDED)
    assert report._optimized_rules == ["filter_ruled_out"]
    tables = {"t": pa.table({"a": [1, 2], "b": [3, 4]})}
    assert report._optimized is not None
    assert duckdb_engine.run(report._optimized, tables).num_rows == 0


def test_filter_on_other_rows_stays():
    report = sv.verify(T.filter(T.a >= 2), requires=BOUNDED)
    assert report._optimized_rules == []


@sv.transform(requires={"orders": [_.amount >= 0]}, ensures=[_.amount >= 0, _.amount.notnull()])
def paid(orders):
    return orders.filter(orders.amount.notnull())


@sv.transform(requires={"t": [_.amount.notnull()]}, ensures=[_.amount.notnull()])
def recheck(t):
    # A defensive re-check of what `paid` guarantees.
    return t.filter(t.amount.notnull(), t.amount >= 0)


def test_composed_pipeline_drops_the_downstream_check():
    recheck(paid(orders))
    report = recheck.report
    assert report is not None and report.verdict == sv.Verdict.PROVED
    assert report._optimized_rules == ["filter_implied"]


# Left joins that are inner joins (#77).

ORDERS = ibis.table({"id": "int64", "cust": "int64", "amount": "int64"}, name="o")
CUSTOMERS = ibis.table({"cid": "int64", "name": "string"}, name="c")
LEFT = ORDERS.left_join(CUSTOMERS, ORDERS.cust == CUSTOMERS.cid).select(
    ORDERS.id, ORDERS.amount, CUSTOMERS.name
)
FK = {"o": [_.cust.notnull(), sv.references("cust", to=("c", "cid"))]}


def test_left_join_on_a_foreign_key_is_inner():
    report = sv.verify(LEFT, requires=FK)
    assert report._optimized_rules == ["left_foreign_key"]
    # The rule is off, so the rewrite a run is given has none of it (ruling 426 R1).
    assert report.rewrites.rules == () and report.rewrites.gate == "no_rewrite"
    assert report._optimized is not None
    assert "LEFT" not in to_sql(report._optimized, DUCKDB).upper()


@pytest.mark.parametrize(
    "requires",
    [
        {"o": [sv.references("cust", to=("c", "cid"))]},
        {"o": [_.cust.notnull()]},
        {"o": [_.cust.notnull(), sv.references("amount", to=("c", "cid"))]},
    ],
)
def test_left_join_stays_without_a_not_null_foreign_key(requires):
    assert sv.verify(LEFT, requires=requires)._optimized_rules == []


def test_left_join_under_a_null_rejecting_filter_is_inner():
    expr = (
        ORDERS.left_join(CUSTOMERS, ORDERS.cust == CUSTOMERS.cid)
        .filter(CUSTOMERS.name.notnull())
        .select(ORDERS.id, CUSTOMERS.name)
    )
    report = sv.verify(expr)
    assert report._optimized_rules == ["left_null_rejecting"]


def test_left_join_under_another_filter_stays():
    expr = (
        ORDERS.left_join(CUSTOMERS, ORDERS.cust == CUSTOMERS.cid)
        .filter(CUSTOMERS.name.isnull())
        .select(ORDERS.id)
    )
    assert sv.verify(expr)._optimized_rules == []


def test_rewritten_left_join_is_incremental():
    """`Rel.Incremental` excludes left joins; the inner join is maintainable."""
    report = sv.verify(LEFT, requires=FK)
    assert run_checker(("--delta",), plan_json(connect(), LEFT))[0] == 3
    assert run_checker(("--delta",), json.dumps(report._optimized))[0] == 0


fk_tables = st.lists(st.text("ab", max_size=2), min_size=1, max_size=5).flatmap(
    lambda names: st.lists(
        st.tuples(st.integers(-3, 3), st.integers(0, len(names) - 1)), max_size=15
    ).map(lambda orders: (names, orders))
)


@SETTINGS
@given(data=fk_tables)
def test_left_join_on_a_foreign_key_runs_agree(data):
    names, rows = data
    tables = {
        "o": pa.table(
            {
                "id": list(range(len(rows))),
                "cust": [r[1] for r in rows],
                "amount": [r[0] for r in rows],
            },
            schema=pa.schema([("id", pa.int64()), ("cust", pa.int64()), ("amount", pa.int64())]),
        ),
        "c": pa.table(
            {"cid": list(range(len(names))), "name": names},
            schema=pa.schema([("cid", pa.int64()), ("name", pa.string())]),
        ),
    }
    report = sv.verify(LEFT, requires=FK)
    assert report._optimized is not None
    want = canonical(
        tuple(r.values()) for r in duckdb_engine.run(plan_json(connect(), LEFT), tables).to_pylist()
    )
    for run in (duckdb_engine.run, polars_engine.run):
        got = run(report._optimized, tables)
        assert canonical(tuple(r.values()) for r in got.to_pylist()) == want


def test_foreign_keys_are_checked_on_the_data():
    con = sv.connect()
    con.create("c", CUSTOMERS.schema(), [(1, "x")])
    con.create("o", ORDERS.schema(), [(1, 1, 5), (2, None, 6), (3, 2, 7)])
    assert violations(con.table("o"), sv.references("cust", to=("c", "cid"))) == 1


# Joins that only check a key (#75).

KEYED_FK = {
    "o": [_.cust.notnull(), sv.references("cust", to=("c", "cid"))],
    "c": [sv.unique("cid")],
}
ON = ORDERS.cust == CUSTOMERS.cid
ELIMINATED = [
    (ORDERS.left_join(CUSTOMERS, ON).select(ORDERS.id, ORDERS.amount), {"c": [sv.unique("cid")]}),
    (ORDERS.join(CUSTOMERS, ON).select(ORDERS.id, x=ORDERS.amount + 1), KEYED_FK),
    (ORDERS.join(CUSTOMERS, ON).group_by(ORDERS.cust).agg(n=ORDERS.amount.sum()), KEYED_FK),
    (ORDERS.left_join(CUSTOMERS, ON).select(ORDERS.cust).distinct(), {"c": [sv.unique("cid")]}),
]


@pytest.mark.parametrize("dialect", [DUCKDB, snowflake_param()])
@pytest.mark.parametrize(("expr", "requires"), ELIMINATED)
def test_join_that_only_checks_a_key_goes(expr, requires, dialect):
    report = sv.verify(expr, requires=requires)
    assert any(r.endswith("_unused") for r in report._optimized_rules)
    assert report._optimized is not None
    assert "JOIN" not in to_sql(report._optimized, dialect).upper()


@pytest.mark.parametrize(
    ("expr", "requires"),
    [
        (ELIMINATED[0][0], {}),
        (ELIMINATED[1][0], {"c": [sv.unique("cid")]}),
        (
            ELIMINATED[1][0],
            {"o": [sv.references("cust", to=("c", "cid"))], "c": [sv.unique("cid")]},
        ),
        (ELIMINATED[1][0], {"o": [_.cust.notnull(), sv.references("cust", to=("c", "cid"))]}),
        (ORDERS.left_join(CUSTOMERS, ON).select(ORDERS.id, CUSTOMERS.name), KEYED_FK),
    ],
)
def test_join_stays_without_the_contract(expr, requires):
    report = sv.verify(expr, requires=requires)
    assert not any(r.endswith("_unused") for r in report._optimized_rules)


@pytest.mark.parametrize(("expr", "requires"), ELIMINATED)
@SETTINGS
@given(data=fk_tables)
def test_eliminated_join_runs_agree(expr, requires, data):
    names, rows = data
    tables = {
        "o": pa.table(
            {
                "id": list(range(len(rows))),
                "cust": [r[1] for r in rows],
                "amount": [r[0] for r in rows],
            },
            schema=pa.schema([("id", pa.int64()), ("cust", pa.int64()), ("amount", pa.int64())]),
        ),
        "c": pa.table(
            {"cid": list(range(len(names))), "name": names},
            schema=pa.schema([("cid", pa.int64()), ("name", pa.string())]),
        ),
    }
    report = sv.verify(expr, requires=requires)
    assert report._optimized is not None
    want = canonical(
        tuple(r.values()) for r in duckdb_engine.run(plan_json(connect(), expr), tables).to_pylist()
    )
    for run in (duckdb_engine.run, polars_engine.run):
        got = run(report._optimized, tables)
        assert canonical(tuple(r.values()) for r in got.to_pylist()) == want


# GROUP BY columns that others determine (#79).

LINES = ibis.table({"l_orderkey": "int64", "l_line": "int64", "l_price": "int64"}, name="lineitem")
ORDS = ibis.table({"o_orderkey": "int64", "o_date": "int64", "o_prio": "string"}, name="ord")
Q3 = (
    LINES.join(ORDS, LINES.l_orderkey == ORDS.o_orderkey)
    .group_by([LINES.l_orderkey, ORDS.o_date, ORDS.o_prio])
    .agg(rev=LINES.l_price.sum(), n=LINES.l_line.count())
)
ORD_KEY = {"ord": [sv.unique("o_orderkey")]}


def test_group_by_shrinks_to_the_key():
    report = sv.verify(Q3, requires=ORD_KEY)
    assert report._optimized_rules == ["group_by_determined"]
    assert report._optimized is not None
    sql = to_sql(report._optimized, DUCKDB)
    assert sql.count("MIN(") == 2


@pytest.mark.parametrize(
    "expr",
    [
        Q3,
        # The date does not determine the order key.
        LINES.join(ORDS, LINES.l_orderkey == ORDS.o_orderkey)
        .group_by([ORDS.o_date, ORDS.o_prio])
        .agg(n=LINES.l_line.count()),
    ],
)
def test_group_by_stays_without_a_dependency(expr):
    requires = {} if expr is Q3 else ORD_KEY
    assert sv.verify(expr, requires=requires)._optimized_rules == []


q3_tables = st.lists(
    st.tuples(st.integers(0, 3), st.sampled_from([None, "x", "y"])), min_size=1, max_size=4
).flatmap(
    lambda ords: st.lists(
        st.tuples(st.integers(0, len(ords)), st.integers(-5, 5)), max_size=15
    ).map(lambda lines: (ords, lines))
)


@SETTINGS
@given(data=q3_tables)
def test_group_by_on_the_key_runs_agree(data):
    ords, lines = data
    tables = {
        "lineitem": pa.table(
            {
                "l_orderkey": [r[0] for r in lines],
                "l_line": list(range(len(lines))),
                "l_price": [r[1] for r in lines],
            },
            schema=pa.schema(
                [("l_orderkey", pa.int64()), ("l_line", pa.int64()), ("l_price", pa.int64())]
            ),
        ),
        "ord": pa.table(
            {
                "o_orderkey": list(range(len(ords))),
                "o_date": [o[0] for o in ords],
                "o_prio": [o[1] for o in ords],
            },
            schema=pa.schema(
                [("o_orderkey", pa.int64()), ("o_date", pa.int64()), ("o_prio", pa.string())]
            ),
        ),
    }
    report = sv.verify(Q3, requires=ORD_KEY)
    assert report._optimized is not None
    want = canonical(
        tuple(r.values()) for r in duckdb_engine.run(plan_json(connect(), Q3), tables).to_pylist()
    )
    for run in (duckdb_engine.run, polars_engine.run):
        got = run(report._optimized, tables)
        assert canonical(tuple(r.values()) for r in got.to_pylist()) == want


# Eager aggregation below a join on a key (#80).

EAGER = (
    LINES.join(ORDS, LINES.l_orderkey == ORDS.o_orderkey)
    .group_by(LINES.l_orderkey)
    .agg(rev=LINES.l_price.sum(), n=LINES.l_line.count(), hi=LINES.l_price.max())
)


def test_aggregate_goes_below_a_join_on_a_key():
    report = sv.verify(EAGER, requires=ORD_KEY)
    assert report._optimized_rules == ["aggregate_below_join"]
    assert report._optimized is not None
    sql = to_sql(report._optimized, DUCKDB)
    # The join reads the grouped rows.
    assert sql.index("GROUP BY") < sql.index("JOIN")


@pytest.mark.parametrize(
    ("expr", "requires"),
    [
        (EAGER, {}),
        # The condition reads a left column that is not grouped.
        (
            LINES.join(ORDS, LINES.l_line == ORDS.o_orderkey)
            .group_by(LINES.l_orderkey)
            .agg(n=LINES.l_price.sum()),
            ORD_KEY,
        ),
        # A measure reads a right column.
        (
            LINES.join(ORDS, LINES.l_orderkey == ORDS.o_orderkey)
            .group_by(LINES.l_orderkey)
            .agg(d=ORDS.o_date.max()),
            ORD_KEY,
        ),
    ],
)
def test_aggregate_stays_above_the_join(expr, requires):
    assert "aggregate_below_join" not in sv.verify(expr, requires=requires)._optimized_rules


@SETTINGS
@given(data=q3_tables)
def test_eager_aggregation_runs_agree(data):
    ords, lines = data
    tables = {
        "lineitem": pa.table(
            {
                "l_orderkey": [r[0] for r in lines],
                "l_line": list(range(len(lines))),
                "l_price": [r[1] for r in lines],
            },
            schema=pa.schema(
                [("l_orderkey", pa.int64()), ("l_line", pa.int64()), ("l_price", pa.int64())]
            ),
        ),
        "ord": pa.table(
            {
                "o_orderkey": list(range(len(ords))),
                "o_date": [o[0] for o in ords],
                "o_prio": [o[1] for o in ords],
            },
            schema=pa.schema(
                [("o_orderkey", pa.int64()), ("o_date", pa.int64()), ("o_prio", pa.string())]
            ),
        ),
    }
    report = sv.verify(EAGER, requires=ORD_KEY)
    assert report._optimized is not None
    want = canonical(
        tuple(r.values())
        for r in duckdb_engine.run(plan_json(connect(), EAGER), tables).to_pylist()
    )
    for run in (duckdb_engine.run, polars_engine.run):
        got = run(report._optimized, tables)
        assert canonical(tuple(r.values()) for r in got.to_pylist()) == want
