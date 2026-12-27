"""Everyday Ibis forms (#60) whose SQL form the lift already read: each gives
Ibis's own rows on DuckDB. The coverage cases (`sverify_dev.coverage_cases`)
compare the same forms on every engine."""

from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify.engine import run_plan, written_plan
from sverify.ibis_substrait import to_substrait_json
from sverify.plan_json import ProducerUnsupported

pytestmark = pytest.mark.backend("duckdb")

ROWS = pa.table(
    {
        "k": ["a", "a", "a", "b", "b", None, None, "c"],
        "o": [1, 2, 3, 1, 2, 1, 2, 1],
        "v": [5, 7, 7, None, 4, 9, 1, None],
    }
)


def ibis_on_duckdb(build, *tables: pa.Table) -> list[dict]:
    inputs = [ibis.memtable(t) for t in tables or (ROWS,)]
    return ibis.duckdb.connect().to_pyarrow(build(*inputs)).to_pylist()


def frontend(build, *tables: pa.Table, engine: str = "duckdb") -> list[dict]:
    con = sv.connect()
    for i, t in enumerate(tables or (ROWS,)):
        con.put(f"t{i}", t)
    inputs = [con.table(f"t{i}") for i in range(len(tables or (ROWS,)))]
    report = sv.verify(build(*inputs), on_inferred="ignore")
    return report.run(con, engine, unverified=True).to_pylist()


def bag(rows: list[dict]) -> list[str]:
    return sorted(map(repr, rows))


def first_per_key(t):
    return ibis.row_number().over(group_by=t.k, order_by=t.o) == 0


@pytest.mark.parametrize(
    "build",
    [
        lambda t: t.filter(first_per_key(t)),
        # Ibis filters on the plain predicate first, wherever it stands: the
        # windows number and compare only the rows it keeps.
        lambda t: t.filter(first_per_key(t), t.o > 1),
        lambda t: t.filter(t.o > 1, first_per_key(t)),
        # Ibis splits a top-level `&` into two predicates.
        lambda t: t.filter(first_per_key(t) & (t.o > 1)),
        # In a later filter it comes after the window.
        lambda t: t.filter(first_per_key(t)).filter(_.o > 1),
        lambda t: t.filter((t.v == t.v.max().over(group_by=t.k)) | (t.o == 1)),
        # A NULL predicate drops its row; the key is an expression.
        lambda t: t.filter(t.v > t.v.lag().over(order_by=(t.k.fill_null("z"), t.o))),
        lambda t: t.filter(ibis.rank().over(order_by=-t.o) < 3, t.k.notnull()),
        lambda t: t.filter(first_per_key(t), t.k.isin(t.filter(t.o == 3).k)),
    ],
)
def test_a_filter_on_a_window_function_keeps_ibis_rows(build):
    assert bag(frontend(build)) == bag(ibis_on_duckdb(build))


def test_a_plain_predicate_beside_a_window_changes_its_rows():
    """The two orders differ on `ROWS`, so the test above tells them apart."""
    beside = ibis_on_duckdb(lambda t: t.filter(first_per_key(t), t.o > 1))
    joined = ibis_on_duckdb(lambda t: t.filter(first_per_key(t) & (t.o > 1)))
    after = ibis_on_duckdb(lambda t: t.filter(first_per_key(t)).filter(_.o > 1))
    assert (len(beside), len(joined), len(after)) == (3, 3, 0)


OUTER = pa.table({"a": ["x", "y", "z"]})
INNER = pa.table({"k": ["x", "x", "y", "y"], "ts": [1, 2, 3, 4], "y": [10, 20, 30, 40]})


def first_row(u):
    return ibis.row_number().over(order_by=u.ts) == 0


@pytest.mark.parametrize(
    "build",
    [
        lambda t, u: t.mutate(s=u.filter(u.k == t.a, first_row(u)).y.sum().as_scalar()),
        lambda t, u: t.filter(u.filter(u.k == t.a, first_row(u)).y.sum().as_scalar() > 0),
        lambda t, u: t.mutate(
            s=u.filter(u.k == t.a, u.ts == u.ts.max().over()).y.sum().as_scalar()
        ),
    ],
)
def test_a_window_filter_in_a_correlated_subquery_is_refused(build):
    """Ibis's window reads the rows of one outer row's key; the join the
    subquery becomes would leave it all of them."""
    t = ibis.table(ibis.memtable(OUTER).schema(), name="t")
    u = ibis.table(ibis.memtable(INNER).schema(), name="u")
    with pytest.raises(ProducerUnsupported, match="with a window function in its filter"):
        sv.verify(build(t, u))


def test_a_correlated_filter_over_a_window_filter_gives_ibis_rows():
    def build(t, u):
        first = u.filter(first_row(u))
        return t.mutate(s=first.filter(first.k == t.a).y.sum().as_scalar())

    assert bag(frontend(build, OUTER, INNER)) == bag(ibis_on_duckdb(build, OUTER, INNER))


@pytest.mark.parametrize(
    "build",
    [
        lambda t: t.k.topk(1),
        lambda t: t.k.topk(9),
        lambda t: t.k.topk(9, name="n"),
        lambda t: t.k.topk(1, by=t.v.sum().name("s")),
        lambda t: t.k.topk(9, by=t.v.cast("decimal(5, 2)").sum().name("s")),
        lambda t: t.filter(t.k.isin(t.k.topk(1).k)),
        lambda t: t.semi_join(t.k.topk(1), "k"),
    ],
)
def test_topk_gives_ibis_rows(build):
    assert bag(frontend(build)) == bag(ibis_on_duckdb(build))


def test_the_ties_of_topk_are_the_engines_choice():
    """`a` counts 3, `b` and NULL 2 each: which of the two is second is open."""
    t = ibis.table(ibis.memtable(ROWS).schema(), name="t")
    assert not sv.verify(t.k.topk(2)).deterministic


def test_topk_is_the_plan_of_its_sql():
    t = ibis.table(ibis.memtable(ROWS).schema(), name="t")
    named = t.group_by("k").aggregate(k_count=_.count()).order_by(ibis.desc("k_count")).limit(3)
    assert to_substrait_json(t.k.topk(3)) == to_substrait_json(named)


#: Two left rows with one key and time, a NULL key and a NULL time; no two
#: right rows with one key and time.
TRADES = pa.table(
    {"k": ["a", "a", "a", "b", None, "a", "b"], "t": [1, 5, 5, 3, 4, None, 9], "x": range(7)}
)
QUOTES = pa.table(
    {"k": ["a", "a", None, "b", "b", "a"], "t": [1, 4, 4, 9, 2, None], "y": range(10, 16)}
)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize(
    "build",
    [
        lambda x, q: x.asof_join(q, "t", predicates="k"),
        lambda x, q: x.asof_join(q.filter(q.k == "a"), "t"),
        lambda x, q: x.asof_join(q, x.t > q.t, predicates="k"),
        lambda x, q: x.asof_join(q, x.t <= q.t, predicates="k"),
        lambda x, q: x.asof_join(q, q.t > x.t, predicates="k", rname="{name}_q"),
        lambda x, q: x.asof_join(q, x.t >= q.t + 1, predicates=[x.k == q.k]),
        # A further condition leaves right rows out before the latest is picked.
        lambda x, q: x.asof_join(q, x.t >= q.t, predicates=[x.k == q.k, q.y != 11]),
        lambda x, q: x.asof_join(q, (x.t >= q.t) & (x.k == q.k)),
        # Between other joins, and read on by the ones after it.
        lambda x, q: x.asof_join(q, "t", predicates="k").left_join(q.view(), "k", rname="{name}_2"),
        lambda x, q: x.inner_join(q.view(), "k").asof_join(
            q, x.t >= q.t, predicates=x.k == q.k, rname="{name}_2"
        ),
    ],
)
def test_asof_join_gives_ibis_rows(build, engine):
    if engine == "polars":
        pytest.importorskip("sverify_polars")
    got = frontend(build, TRADES, QUOTES, engine=engine)
    assert bag(got) == bag(ibis_on_duckdb(build, TRADES, QUOTES))


def test_an_asof_join_in_a_correlated_subquery_gives_ibis_rows():
    def build(t, x, q):
        joined = x.asof_join(q, "t", predicates="k")
        return t.mutate(s=joined.filter(joined.k == t.a).y.sum().as_scalar())

    keys = pa.table({"a": ["a", "b", "c", None]})
    assert bag(frontend(build, keys, TRADES, QUOTES)) == bag(
        ibis_on_duckdb(build, keys, TRADES, QUOTES)
    )


def test_asof_join_with_a_tolerance_repeats_left_rows_of_one_key_as_ibis_does():
    """Ibis joins the matches back on the key and time, so the two trades at
    5 give four rows (`sverify.asof_join` gives one per trade)."""

    def build(x, q):
        return x.asof_join(q, "t", predicates="k", tolerance=1)

    got = frontend(build, TRADES, QUOTES)
    assert bag(got) == bag(ibis_on_duckdb(build, TRADES, QUOTES))
    assert (len(got), TRADES.num_rows) == (9, 7)


X = ibis.table({"k": "string", "t": "int64", "x": "int64"}, name="x")
Q = ibis.table({"k": "string", "t": "int64", "y": "int64"}, name="q")


def test_asof_join_is_the_plan_of_its_sql():
    sql = sv.sql(
        "SELECT x.k, x.t, x.x, q.k AS k_right, q.t AS t_right, q.y "
        "FROM x ASOF LEFT JOIN q ON x.t >= q.t AND x.k = q.k",
        tables={"x": X, "q": Q},
    )
    ours = to_substrait_json(X.asof_join(Q, "t", predicates="k"))
    assert written_plan(ours) == written_plan(to_substrait_json(sql))


def test_an_asof_match_is_open_until_the_right_key_is_unique():
    expr = X.asof_join(Q, "t", predicates="k")
    assert not sv.verify(expr).deterministic
    assert sv.verify(expr, requires={"q": [sv.unique("k", "t")]}).deterministic


@pytest.mark.parametrize(
    ("on", "keys", "match"),
    [
        (X.t == Q.t, "k", "needs exactly one of"),
        (X.t >= Q.t, [X.x < Q.y], "needs exactly one of"),
        (X.t + Q.y >= Q.t, "k", "between the left and the right table"),
    ],
)
def test_asof_joins_duckdb_does_not_run_are_refused(on, keys, match):
    with pytest.raises(ProducerUnsupported, match=match):
        sv.verify(X.asof_join(Q, on, predicates=keys))
    with pytest.raises(Exception):  # noqa: B017, PT011  (a Binder error)
        ibis_on_duckdb(
            lambda x, q: (
                X.asof_join(Q, on, predicates=keys)
                .op()
                .replace({X.op(): x.op(), Q.op(): q.op()})
                .to_expr()
            ),
            TRADES,
            QUOTES,
        )


@pytest.mark.parametrize(
    "build",
    [
        lambda t: t.group_by("k").aggregate(
            f=_.v.first(order_by="o", include_null=True),
            l=_.v.last(order_by=ibis.desc("o"), include_null=True),
            c=_.v.collect(order_by="o", include_null=True),
            # `where=` leaves some groups no row: NULL, not an empty list.
            fw=_.v.first(order_by="o", include_null=True, where=_.o > 1),
            cw=_.v.collect(order_by="o", include_null=True, where=_.o > 1),
            n=_.v.collect(include_null=True).length(),
            skipped=_.v.collect(order_by="o"),
        ),
        lambda t: t.filter(t.o > 9).aggregate(
            f=_.v.last(include_null=True), c=_.v.collect(include_null=True)
        ),
        lambda t: t.group_by("o").aggregate(c=_.k.collect(order_by="v", include_null=True)),
        lambda t: (
            t.group_by("o")
            .aggregate(c=_.v.collect(order_by="k"), n=_.count())
            .aggregate(c=_.c.collect(order_by="n", include_null=True).flatten())
        ),
    ],
)
def test_aggregates_that_keep_nulls_give_ibis_rows(build):
    assert bag(frontend(build)) == bag(ibis_on_duckdb(build))


def test_distinct_values_kept_with_their_nulls_are_refused():
    t = ibis.table({"v": "int64"}, name="t")
    for keys in ((), "v"):
        x = t.v.collect(distinct=True, include_null=True, order_by=keys)
        with pytest.raises(ProducerUnsupported, match=r"collect\(distinct=True\)"):
            sv.verify(t.aggregate(x=x))


def test_a_decimal_kept_with_its_nulls_is_refused():
    t = ibis.table({"d": "decimal(5, 2)"}, name="t")
    for x in (t.d.first(include_null=True), t.d.collect(include_null=True)):
        with pytest.raises(ProducerUnsupported, match="of a decimal"):
            sv.verify(t.aggregate(x=x))


def test_collect_with_its_nulls_over_a_window_names_a_join_that_works():
    t = ibis.table({"k": "string", "o": "int64", "v": "int64"}, name="t")
    x = t.v.collect(order_by="o", include_null=True)
    with pytest.raises(ProducerUnsupported, match=r"over a window .* join the result back"):
        sv.verify(t.mutate(x=x.over(group_by="k")))

    def joined(t):
        lists = t.group_by("k").aggregate(x=_.v.collect(order_by="o", include_null=True))
        return t.join(lists, "k")

    rows = bag(ibis_on_duckdb(joined))
    assert bag(frontend(joined)) == rows
    # The lists are the window's: each row of a key has its whole group.
    whole = {k: [r["v"] for r in ROWS.to_pylist() if r["k"] == k] for k in "abc"}
    assert rows == bag([{**r, "x": whole[r["k"]]} for r in ROWS.to_pylist() if r["k"]])


INTS = pa.list_(pa.list_(pa.int64()))
#: Lists of lists: NULL ones, empty ones, NULL and empty lists inside, NULL elements.
NESTED = pa.table(
    {
        "i": range(8),
        "two": pa.array(
            [[[1], [2, None], []], [[1], None], [], None, [None], [[]], [[None]], [None, [3]]],
            INTS,
        ),
        "text": pa.array(
            [[["a", ""], None], [["é"]], None, [], [[None]], [[]], [None], [["b"], ["a"]]],
            pa.list_(pa.list_(pa.string())),
        ),
        "three": pa.array(
            [
                [[[1, 2], [3]], [[4]]],
                [[[1], None], None, []],
                [None],
                [],
                None,
                [[None], [[]]],
                [[[None]], [[5]]],
                [[]],
            ],
            pa.list_(INTS),
        ),
    }
)


@pytest.mark.parametrize(
    "build",
    [
        lambda t: t.select("i", x=t.two.flatten()),
        lambda t: t.select("i", x=t.text.flatten()),
        # One level a call: a list of lists of lists keeps its inner lists.
        lambda t: t.select("i", x=t.three.flatten()),
        lambda t: t.select("i", x=t.three.flatten().flatten()),
        lambda t: t.select("i", n=t.two.flatten().length(), first=t.two.flatten()[0]),
    ],
    ids=["lists", "text", "one-level", "two-levels", "read"],
)
def test_flatten_gives_ibis_rows(build):
    assert bag(frontend(build, NESTED)) == bag(ibis_on_duckdb(build, NESTED))


MONEY = pa.table(
    {
        "g": [1, 1, 1, 1, 2],
        "k": [1, 1, 2, 2, 3],
        "m": pa.array(["1.25", None, "-3.10", "12345.67", None]).cast(pa.decimal128(9, 2)),
        "two": pa.array(
            [[["1.25", None], None, ["7.50"]], [], None, [[]], [["-0.01"]]],
            pa.list_(pa.list_(pa.string())),
        ).cast(pa.list_(pa.list_(pa.decimal128(9, 2)))),
    }
)


@pytest.mark.parametrize(
    "build",
    [
        lambda t: (
            t.group_by("g", "k")
            .aggregate(c=_.m.collect(order_by="m"))
            .group_by("g")
            .aggregate(v=_.c.collect(order_by="k").flatten())
        ),
        lambda t: t.select("k", x=t.two.flatten()),
    ],
    ids=["collected", "read"],
)
def test_flatten_of_decimals_keeps_their_scale(build):
    """No decimal is put in a list here, which is what `include_null` refuses."""
    assert bag(frontend(build, MONEY)) == bag(ibis_on_duckdb(build, MONEY))


@pytest.mark.parametrize("engine", [e for e in PROFILED if e != "duckdb"])
def test_flatten_runs_on_duckdb_only(engine, target):
    con = sv.connect()
    con.put("t", NESTED)
    t = con.table("t")
    plan = written_plan(to_substrait_json(t.select("i", x=t.two.flatten())))
    with pytest.raises(ValueError, match=r"flatten\(\) .* runs on duckdb only"):
        run_plan(con, plan, target)


def test_flatten_goes_one_level():
    expected = [[[1, 2], [3], [4]], [[1], None], [], [], None, [None, []], [[None], [5]], []]
    rows = ibis_on_duckdb(lambda t: t.select("i", x=t.three.flatten()).order_by("i"), NESTED)
    assert [r["x"] for r in rows] == expected


def ts(text: str) -> Any:
    return ibis.timestamp(text)


def span(*bounds: Any) -> Any:
    """The elements of a range; Ibis's own signature types only some calls."""
    ibis_range: Any = ibis.range
    return ibis_range(*bounds).unnest()


SPINES = {
    "numbers": lambda: span(10),
    "stepped": lambda: span(2, 10, 3),
    "down": lambda: span(5, 0, -2),
    "no numbers": lambda: span(5, 0),
    "step of 0": lambda: span(0, 5, 0),
    "wide": lambda: span(-300, 300, 100),
    "computed": lambda: span(3) + 100,
    "days": lambda: span(ts("2024-02-27"), ts("2024-03-02"), ibis.interval(days=1)),
    "days as dates": lambda: span(ts("2024-02-27"), ts("2024-03-02"), ibis.interval(days=1)).date(),
    "days from a number": lambda: ibis.date("2024-02-27") + span(5).as_interval("D"),
    "days back": lambda: span(ts("2024-03-02"), ts("2024-02-27"), ibis.interval(days=-1)),
    "no days": lambda: span(ts("2024-03-02"), ts("2024-02-27"), ibis.interval(days=1)),
    "hours": lambda: span(ts("2024-01-01 06:30"), ts("2024-01-02"), ibis.interval(hours=7)),
    # Each month from the one before: 31 January, 29 February, 29 March.
    "month ends": lambda: span(ts("2024-01-31"), ts("2024-06-01"), ibis.interval(months=1)),
    "months back": lambda: span(ts("2024-05-31"), ts("2023-11-01"), ibis.interval(months=-1)),
    "quarters": lambda: span(ts("2023-11-30"), ts("2025-01-01"), ibis.interval(quarters=1)),
    "years": lambda: span(ts("2024-02-29"), ts("2029-01-01"), ibis.interval(years=1)),
    "from a date": lambda: span(
        ibis.date("2024-01-01").cast("timestamp"), ts("2024-01-04"), ibis.interval(days=1)
    ),
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", list(SPINES))
def test_a_spine_gives_ibis_rows(name, engine, target):
    spine = SPINES[name]().name("i").as_table()
    if engine == "polars" and name in ("computed", "days from a number"):
        # Ibis types a short range int8, which the Polars writer computes little of.
        with pytest.raises(ValueError, match="Int8"):
            run_plan(sv.connect(), written_plan(to_substrait_json(spine)), target)
        return
    got = run_plan(sv.connect(), written_plan(to_substrait_json(spine)), target).to_pylist()
    assert bag(got) == bag(ibis.duckdb.connect().to_pyarrow(spine).to_pylist())


def test_arithmetic_over_a_spine_is_proved_within_its_type():
    """The spine's rows bound its values (#5415): a shift that keeps them inside the type is
    proved and runs, and one that leaves it is still reported."""
    con = sv.connect()
    assert sv.verify(span(3).name("i").as_table()).verdict == sv.Verdict.PROVED
    report = sv.verify((span(3) + 100).name("i").as_table())
    assert report.verdict == sv.Verdict.PROVED
    assert [r["i"] for r in report.run(con).to_pylist()] == [100, 101, 102]
    past = sv.verify((span(3).cast("int64") + (2**63 - 2)).name("i").as_table())
    assert past.verdict != sv.Verdict.PROVED
    assert "overflow" in str(past.errors)


def test_a_spine_fills_the_gaps_of_a_join():
    def build(x):
        days = span(1, 10).name("t").as_table()
        return days.left_join(x, "t").group_by("t").aggregate(n=_.x.count()).order_by("t")

    assert frontend(build, TRADES) == ibis_on_duckdb(build, TRADES)


def test_a_spine_has_the_values_of_its_sql():
    days = span(ts("2024-01-01"), ts("2024-02-01"), ibis.interval(days=1))
    sql = sv.sql(
        "SELECT d FROM range(TIMESTAMP '2024-01-01', TIMESTAMP '2024-02-01', INTERVAL 1 DAY) r(d)",
        tables={},
    )
    con = sv.connect()
    rows = [
        run_plan(con, written_plan(to_substrait_json(e)), "duckdb").to_pylist()
        for e in (days.name("d").as_table(), sql)
    ]
    assert rows[0] == rows[1] and len(rows[0]) == 31


@pytest.mark.parametrize(
    ("spine", "match"),
    [
        (lambda: span(20_000), "more than 10000 rows"),
        (lambda: span(ts("2024-01-01").year()), "bounds that are not constants"),
        (lambda: span(0, 5, ts("2024-01-01").day()), "a constant step"),
        (lambda: span(3) + span(2), "only supported of one"),
        (lambda: ibis.array([1, 2]).unnest(), "only supported of one"),
    ],
)
def test_other_ranges_are_refused(spine, match):
    with pytest.raises(ProducerUnsupported, match=match):
        sv.verify(spine().name("i").as_table())


VALUES = pa.table(
    {
        "i": [1, 2, 3, 4, 5, 6],
        "a": pa.array([[1, 2], [], None, [None, 3], [None], [3, 3, None]], pa.list_(pa.int64())),
        "b": pa.array([[5], None, [7], [], [None], [1]], pa.list_(pa.int64())),
        "small": pa.array([[1], [], None, [3], [None], [4, 5]], pa.list_(pa.int8())),
        "f": pa.array([[1.5, None], [], None, [0.5], [-1.0], [1e300]], pa.list_(pa.float64())),
        "s": ["a,b", "", None, ",", "abc", "a,,b"],
        "sep": [",", ",", ",", "b", "", ",,"],
        "x": [-1.0, 0.0, 5.0, 10.0, 10.5, None],
        "n": [0, 5, 10, 11, None, -3],
        "m": pa.array(["-0.01", "0.00", "2.50", "2.51", "10.00", None]).cast(pa.decimal128(9, 2)),
        "d": pa.array(["2024-02-29", "1999-12-31", None, "2024-01-01", "0001-01-01", "9999-12-31"])
        .cast(pa.date32()),
    }
)  # fmt: skip


VALUE_FORMS = {
    "split": lambda t: t.s.split(","),
    "split by a column": lambda t: t.s.split(t.sep),
    "a piece": lambda t: t.s.split(",")[1],
    "last piece": lambda t: t.s.split(",")[-1],
    "pieces": lambda t: t.s.split(",").length(),
    "piece found": lambda t: t.s.split(",").index("b"),
    # NULL where a list is, unlike SQL's `list_concat`.
    "concat": lambda t: t.a.concat(t.b),
    "concat of three": lambda t: t.a.concat(t.b, t.a),
    "concat with constants": lambda t: [9] + t.a + [None],
    "concat with NULL": lambda t: t.a.concat(ibis.null("array<int64>")),
    "concat of two widths": lambda t: t.small.concat(t.a),
    "concat with other constants": lambda t: t.f.concat([1, 2]),
    "concat of text": lambda t: t.s.split(",").concat(["z"]),
    # From 0, and -1 where the value is not in the list.
    "index": lambda t: t.a.index(3),
    "index of a column": lambda t: t.a.index(t.n),
    "index of NULL": lambda t: t.a.index(ibis.null("int64")),
    "index of a wider value": lambda t: t.small.index(300),
    "strftime": lambda t: t.d.strftime("%Y-%m-%d %H:%M:%S %j %%"),
    "bucket": lambda t: t.x.bucket([0, 5, 10]),
    "bucket of integers": lambda t: t.n.bucket([0, 5, 10]),
    "bucket of decimals": lambda t: t.m.bucket([0, 2.5, 10]),
    "bucket closed right": lambda t: t.x.bucket([0, 5, 10], closed="right"),
    "bucket open ends": lambda t: t.x.bucket([0, 5, 10], close_extreme=False),
    "bucket under and over": lambda t: t.x.bucket(
        [0, 5, 10], include_under=True, include_over=True
    ),
    "bucket right, over": lambda t: t.n.bucket(
        [0, 5, 10], closed="right", close_extreme=False, include_under=True, include_over=True
    ),
    "bucket of one edge": lambda t: t.n.bucket([5], include_under=True, include_over=True),
    "bucket of a window": lambda t: t.n.sum().over(order_by=t.i).bucket([0, 10, 20]),
}  # fmt: skip


@pytest.mark.parametrize("name", list(VALUE_FORMS))
def test_a_value_gives_ibis_rows(name):
    def build(t):
        return t.select("i", r=VALUE_FORMS[name](t))

    assert bag(frontend(build, VALUES)) == bag(ibis_on_duckdb(build, VALUES))


@pytest.mark.parametrize(
    "build",
    [
        lambda t: t.a.index(3),
        lambda t: ibis.array([1, 2, 3]).index(t.x),
        lambda t: t.a.length() - 1,
    ],
    ids=["index in a column", "index in a list of the query", "length"],
)
def test_the_length_of_a_list_is_bounded(build):
    """A list has fewer than 2^62 elements, so a number one off its length or a position in it
    doesn't overflow (#5484)."""
    t = ibis.table({"a": "array<int64>", "x": "int64"}, name="t")
    assert sv.verify(t.select(r=build(t))).verdict == sv.Verdict.PROVED


def test_a_condition_on_a_lists_length_narrows_it():
    """An upper bound below 2^62 on a list's length bounds what is computed from it (#5484)."""
    t = ibis.table({"a": "array<int64>"}, name="t")
    product = t.select(r=t.a.length() * 2**40)
    bounded = sv.verify(product, requires={"t": [_.a.length() <= 1000]})
    assert bounded.verdict == sv.Verdict.PROVED, bounded
    free = sv.verify(product, on_inferred="ignore")
    assert free.verdict == sv.Verdict.UNPROVED
    assert "overflow" in str(free.errors)


def test_buckets_are_counted_like_ibis():
    def build(t):
        return t.group_by(b=t.x.bucket([0, 5, 10])).aggregate(n=_.count())

    assert bag(frontend(build, VALUES)) == bag(ibis_on_duckdb(build, VALUES))


@pytest.mark.parametrize(
    ("build", "match"),
    [
        (lambda t: t.f.index(1.0), "compares float64 values"),
        (lambda t: t.a.index(1.5), "compares float64 values"),
        (lambda t: t.a.cast("array<decimal(9, 2)>").concat(t.a), "lists of decimals"),
        (lambda t: t.small.concat(t.f), "a list of int8 where one of float64"),
    ],
)
def test_lists_compared_or_joined_otherwise_are_refused(build, match):
    t = ibis.memtable(VALUES)
    with pytest.raises(ProducerUnsupported, match=match):
        to_substrait_json(t.select(r=build(t)))
