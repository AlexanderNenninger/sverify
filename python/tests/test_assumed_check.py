"""Assumed issues are checked by values an engine returns (#2018, ruling 195).

An assumed issue (a `SUM` that leaves 64 bits, an operation on finite doubles
that gives `±∞`) raises in the reference wherever the plan as written
evaluates it, whatever sits above it (`Rel.HasIssue`). An engine evaluates
lazily: it prunes a column nothing reads, pushes a filter or a limit below a
projection, skips one side of a join whose other side is empty and counts
rows without computing them. A guard inside the plan is then never evaluated
(duckdb-unread-raise-skipped, spark-unread-raise-skipped).
The run checks each assumed issue first, by a statement whose result is the
verdict (`Report._check_assumed`), on the run's own engine.

Each shape, on each engine, with an integer `SUM` and a product of doubles:
the run is refused before it runs where the plan as written overflows, and
runs where it does not.
"""

import json
import math
import warnings
from collections.abc import Callable
from typing import Any

import duckdb
import ibis
import pyarrow as pa
import pytest
import sqlglot
from hypothesis import given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _engines import PROFILED
from _snowflake import snowflake_param
from sverify import report_json, routes
from sverify._lean_eval import lean_assumed, with_tables
from sverify.engine import connect, put_table, written_plan
from sverify.errors import PreconditionError
from sverify.io import StaticSource

EXACT = [sv.equivalent(zeros="canon")]
FINITE = {"t": [_.f >= -1.5e308, _.f <= 1.5e308]}


def _verify(shape: str) -> sv.Report:
    doubles = shape.split("-")[0] in ("fsum", "variance")
    # An aggregate of doubles has no bound without a row cap, so exact doubles are not met
    # on any engine (#2486); these tests are about the overflow check, not the doubles' lens.
    ensures = [sv.equivalent(floats="plan")] if doubles else EXACT
    return sv.verify(SHAPES[shape](), requires=FINITE if doubles else None, ensures=ensures)


T = ibis.table({"a": "int64", "x": "int64", "f": "float64"}, name="t")
E = ibis.table({"a": "int64", "s": "string"}, name="e")

# The group a = -1 overflows: its x sum leaves 64 bits, its sum of |f| and its
# variance of f are past the largest double, and its f times 10 is ±inf. The
# row with a > 0 does not.
BAD = pa.table({"a": [1, -1, -1], "x": [1, 2**62, 2**62], "f": [1.0, 1e308, -1e308]})
GOOD = pa.table({"a": [1, -1, -1], "x": [1, 2, 3], "f": [1.0, 2.0, 3.0]})


#: NULL on the rows of `BAD` whose product overflows.
NULL_BELOW_ZERO = ibis.ifelse(T.a > 0, 1.0, ibis.null("float64"))


def _sums():
    return T.group_by("a").aggregate(s=T.x.sum())


def _product():
    return T.select("a", g=T.f * 10.0)


SHAPES = {
    # (a) #2018: a left join on a key, of whose right input no column is used.
    "sum-unused-join": lambda: T.select("a").left_join(s := _sums(), _.a == s.a).select(T.a),
    "product-unused-join": lambda: (
        T.select("a")
        .left_join(p := _product().group_by("a").aggregate(m=_.g.max()), _.a == p.a)
        .select(T.a)
    ),
    # (b) a filter above the guarded column, which the output reads.
    "sum-filter": lambda: _sums().filter(_.a > 0),
    "product-filter": lambda: _product().filter(_.a > 0),
    # (c) a limit above it.
    "sum-limit": lambda: _sums().order_by("a").limit(1),
    "product-limit": lambda: _product().order_by("a").limit(1),
    # (d) a join to an empty input.
    "sum-empty-join": lambda: _sums().join(E, "a"),
    "product-empty-join": lambda: _product().join(E, "a"),
    # The product above a left join, under a filter: the check reads the join's loose
    # rows, so a row of NULLs with the right side's types (`Rel.padRow`, #6378).
    "product-left-join-filter": lambda: (
        T.left_join(E, "a").select(T.a, E.s, g=T.f * 10.0).filter(_.a > 0)
    ),
    # A SUM of doubles per group, and a VARIANCE, under a filter: their checks
    # fail closed near the largest double (`Measure.infCheck`). The inputs are
    # finite (`FINITE`), or an infinity among them is a domain error.
    "fsum-filter": lambda: T.group_by("a").aggregate(s=T.f.abs().sum()).filter(_.a > 0),
    "variance-filter": lambda: T.group_by("a").aggregate(v=T.f.var()).filter(_.a > 0),
    # A window's SUM, per frame the plan computes, under a filter.
    "sum-window-filter": lambda: T.select("a", w=T.x.sum().over(group_by="a", order_by="x")).filter(
        _.a > 0
    ),
    # (e) a count above it.
    "sum-count": lambda: (s := _sums()).aggregate(n=s.count()),
    "product-count": lambda: (p := _product()).aggregate(n=p.count()),
    # (f) beside an operand that decides the result: NULL on the left, or the first of a COALESCE
    # (spark-exec-evaluation-order, duckdb-exec-short-circuit).
    "product-add-null": lambda: T.select("a", q=NULL_BELOW_ZERO + T.f * 10.0),
    "product-less-than-null": lambda: T.select("a", q=NULL_BELOW_ZERO < T.f * 10.0),  # noqa: SIM300
    "product-coalesce": lambda: T.select("a", q=ibis.coalesce(T.f, T.f * 10.0)),
}


def _con(t: pa.Table):
    con = connect()
    put_table(con, "t", t)
    put_table(con, "e", pa.table({"a": pa.array([], pa.int64()), "s": pa.array([], pa.string())}))
    return con


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("shape", SHAPES)
def test_an_assumed_issue_the_output_does_not_need_refuses_the_run(engine, shape):
    report = _verify(shape)
    assert report.assumed, report.issues
    report.run(_con(GOOD), engine, optimize=False)
    with pytest.raises(PreconditionError, match="assumed"):
        report.run(_con(BAD), engine, optimize=False)


@pytest.mark.parametrize("dialect", ["duckdb", "spark"])
@pytest.mark.parametrize("shape", SHAPES)
def test_the_sql_names_what_a_run_would_check(dialect, shape):
    """Nothing checks the data that exported SQL runs on, and an engine skips the query's own
    check where it doesn't need the value (#6944)."""
    report = _verify(shape)
    notes = [line for line in report.to_sql(dialect).splitlines() if line.startswith("--")]
    assert notes
    for issue in report.assumed:
        condition = issue.assumption.partition(" (checked at run time")[0]
        assert [n for n in notes if f"where {condition} (over t" in n], notes
    # A run raises and commits nothing; this query may do neither.
    assert all("; this query may return rows where it doesn't (" in n for n in notes)
    assert not any(word in n for n in notes for word in ("checked at run time", "commits"))


def test_duckdb_runs_exported_sql_on_data_that_breaks_its_assumption():
    """Why the SQL needs the note: DuckDB returns rows here, and `run` refuses the data."""
    report = _verify("product-coalesce")
    con = duckdb.connect()
    con.register("t", BAD)
    assert con.execute(report.to_sql("duckdb")).fetchall() == [(1, 1.0), (-1, 1e308), (-1, -1e308)]


def test_the_notes_leave_the_sql_usable_inside_a_statement():
    """A line comment ends with its line, so what stands before or after the SQL still counts."""
    report = _verify("product-coalesce")
    con = duckdb.connect()
    con.register("t", GOOD)
    sql = report.to_sql("duckdb")
    con.execute(f"CREATE TABLE made AS {sql}")
    assert con.execute(f"SELECT count(*) FROM ({sql}\n) AS q").fetchall() == [(3,)]
    assert con.execute("SELECT * FROM made").fetchall() == con.execute(sql).fetchall()


@pytest.mark.parametrize("dialect", ["duckdb", "spark", snowflake_param("snowflake")])
def test_the_sql_with_notes_is_one_query(dialect):
    if dialect == "snowflake":
        # The package can be there without its manifest, which bounds the doubles.
        from sverify_snowflake import manifest

        if manifest() is None:
            pytest.skip("no Snowflake manifest built")
    [tree] = sqlglot.parse(_verify("product-coalesce").to_sql(dialect), read=dialect)
    assert isinstance(tree, sqlglot.exp.Query)


def test_a_note_about_an_assumption_is_one_line_and_said_once():
    t = ibis.table({"a": "int64", "v\nDROP TABLE t; --": "int64"}, name="t")
    total = t["v\nDROP TABLE t; --"].sum()
    report = sv.verify(t.group_by("a").aggregate(p=total, q=total + 0.5), ensures=EXACT)
    first, rest = report.to_sql("duckdb").split("\n", 1)
    assert report.assumed and first.startswith("-- the proof holds where ")
    assert rest.startswith(("SELECT", "WITH"))


@sv.transform(ensures=[_.a.notnull()], requires={"t": [_.a.notnull()]})
def _totals(t):
    return t.group_by("a").aggregate(s=t.x.sum())


@sv.transform(ensures=[_.a.notnull()])
def _keys(t):
    return t.select("a")


def test_a_nodes_sql_names_what_an_earlier_step_assumes():
    node = StaticSource(GOOD.select(["a", "x"]), name="orders").pipe(_totals).pipe(_keys)
    assert node.report is not None and not node.report.assumed
    notes = [line for line in node.to_sql("duckdb").splitlines() if line.startswith("--")]
    assert len(notes) == 1 and "fits 64 bits" in notes[0] and "(over orders)" in notes[0]


@sv.transform()
def _all(totals):
    return totals.aggregate(n=totals.s.sum())


def test_a_note_says_which_table_the_query_computes_itself():
    """A step's check reads the result of the step before, which is no table here."""
    from sverify.io import StaticSource

    node = StaticSource(GOOD.select(["a", "x"]), name="orders").pipe(_totals).pipe(_all)
    notes = [line for line in node.to_sql("duckdb").splitlines() if line.startswith("--")]
    assert len(notes) == 2, notes
    assert "(over _totals, which this query computes)" in notes[0] and "(over orders)" in notes[1]


def test_sql_without_an_assumption_says_nothing():
    assert sv.verify(T.select("a"), ensures=EXACT).to_sql("duckdb").startswith("SELECT")


def _flags(n: int, col: pa.Array) -> pa.Table:
    return pa.table({f"c{i}": col for i in range(n)})


@pytest.mark.parametrize(
    "result",
    [
        pytest.param(lambda n: pa.table({}), id="no-columns"),
        pytest.param(lambda n: _flags(n, pa.array([], pa.int64())), id="no-rows"),
        pytest.param(lambda n: pa.table({f"c{i}": [0, 0] for i in range(n)}), id="two-rows"),
        pytest.param(lambda n: pa.table({f"c{i}": [0] for i in range(n + 1)}), id="extra-column"),
        pytest.param(lambda n: pa.table({f"c{i}": [2] for i in range(n)}), id="value-two"),
    ],
)
def test_an_assumed_check_that_gives_no_answer_refuses_before_the_run(monkeypatch, result):
    """The assumed check is read strictly (ruling 482, F5, amendment J): one
    row, one column per issue, each 1, 0 or NULL. Anything else is no answer,
    never a pass, and never a broken assumption."""
    from sverify import report as rep

    report = _verify("sum-filter")
    assert report._assumed_check is not None
    n = len(report._assumed_check[1])
    monkeypatch.setattr(rep, "run_plan", lambda *a, **k: result(n))
    with pytest.raises(PreconditionError, match="no answer, refused before the run"):
        report._assumed_broken(_con(GOOD), "duckdb")


def test_a_null_flag_is_no_issue(monkeypatch):
    """NULL is a site with no rows (`Site.verdict`): no issue (amendment J, L2)."""
    from sverify import report as rep

    report = _verify("sum-filter")
    assert report._assumed_check is not None
    n = len(report._assumed_check[1])
    monkeypatch.setattr(rep, "run_plan", lambda *a, **k: _flags(n, pa.array([None], pa.int64())))
    assert report._assumed_broken(_con(GOOD), "duckdb") == []


@pytest.mark.parametrize("engine", PROFILED)
def test_an_assumed_issue_in_a_branch_no_row_takes_runs(engine):
    # The product is in the branch for a > 0, and only row 2 (a = -1) would
    # overflow: the plan as written evaluates the product on no row that
    # overflows (`Expr.issues` counts the branch a CASE takes).
    expr = T.select(g=ibis.cases((T.a > 0, T.f * 10.0), else_=0.0))
    report = sv.verify(expr, ensures=EXACT)
    assert report.assumed
    assert report.run(_con(BAD), engine, optimize=False).num_rows == 3


D = ibis.table({"id": "int64", "d": "float64", "l": "array<float64>"}, name="t")


def _quotient(top: float, *, guard=lambda d: d > 0) -> Any:
    return ibis.ifelse(guard(D.d), top / D.d, 0.0)


GUARDED = {
    "greater": lambda top: _quotient(top),
    "differs": lambda top: _quotient(top, guard=lambda d: d != 0),
    "else": lambda top: ibis.ifelse(D.d == 0, 0.0, top / D.d),
    "nested": lambda top: ibis.ifelse(D.id >= 0, _quotient(top), 1.0),
    "operand": lambda top: 0.5 * _quotient(top),
    "sum": lambda top: _quotient(top).sum(),
    "and": lambda top: (D.d > 0) & (top / D.d < 5.0),
    "lambda": lambda top: D.l.map(lambda e: ibis.ifelse(e > 0, top / e, 0.0)),
}


def _divisors(*ds: float | None):
    con = connect()
    rows = [{"id": i, "d": d, "l": [d]} for i, d in enumerate(ds)]
    schema = pa.schema([("id", pa.int64()), ("d", pa.float64()), ("l", pa.list_(pa.float64()))])
    put_table(con, "t", pa.Table.from_pylist(rows, schema=schema))
    return con


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", GUARDED)
def test_the_check_divides_only_where_the_guard_lets_the_plan_divide(engine, name):
    """The check of `top / d` keeps the guard that keeps `d = 0` out (#6678): the parser reads a
    boolean `CASE` as evaluating every branch, and Polars then stopped on the zero."""

    def verified(top):
        value: Any = GUARDED[name](top)
        of = D.aggregate(x=value) if name == "sum" else D.select("id", x=value)
        return sv.verify(of, counterexamples=0)

    report = verified(1.0)
    assert report.verdict is sv.Verdict.PROVED_WITH_CHECKS
    if routes.choose(report, engine).refused:
        # A lambda has no SQL form (#348); a comparison of Polars's quotient isn't exact.
        assert (name, engine) in {("lambda", "duckdb"), ("lambda", "spark"), ("and", "polars")}
        return
    zero, two, null = {
        "else": (0.0, 0.5, None),
        "operand": (0.0, 0.25, 0.0),
        "and": (False, True, None),
        "lambda": ([0.0], [0.5], [0.0]),
    }.get(name, (0.0, 0.5, 0.0))
    got = report.run(_divisors(0.0, 2.0, None), engine)
    if name == "sum":
        assert got.column("x").to_pylist() == [0.5]
    else:
        rows = sorted(got.to_pylist(), key=lambda r: r["id"])
        assert [r["x"] for r in rows] == [zero, two, null]
    # A quotient past the largest double is still caught, before the run.
    with pytest.raises(PreconditionError, match="assumed"):
        verified(1e300).run(_divisors(0.0, 1e-300), engine)


@pytest.mark.parametrize("engine", PROFILED)
def test_a_zero_that_the_guard_lets_through_still_refuses_the_run(engine):
    report = sv.verify(D.select(x=_quotient(1.0, guard=lambda d: d >= 0)), counterexamples=0)
    assert report.verdict is sv.Verdict.UNPROVED
    with pytest.raises(sv.errors.UnverifiedRunError):
        report.run(_divisors(0.0, 2.0), engine)


# The values around the edges: sums past 64 bits, products past the largest
# double, and operands that are not finite (whose product is no overflow).
_INTS = st.sampled_from([0, 1, -1, 2**62, -(2**62), 2**63 - 1, -(2**63)])
_FLOATS = st.sampled_from([0.0, 1.0, -1.0, 2e307, 1e308, -1e308, math.inf, -math.inf, math.nan])
_ROWS = st.lists(st.tuples(st.sampled_from([-1, 0, 1]), _INTS, _FLOATS), max_size=4)
_REPORTS: dict[str, sv.Report] = {}


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
# The oracle evaluates no window (`--assumed`), and an aggregate of doubles is
# checked failing closed (`Measure.infCheck`): those are tested one way, below.
@pytest.mark.parametrize(
    "shape", [k for k in SHAPES if k.split("-")[0] in ("sum", "product") and "window" not in k]
)
@settings(deadline=None)
@given(rows=_ROWS)
def test_the_run_refuses_exactly_where_the_reference_runs_into_an_assumed_issue(
    engine, shape, rows
):
    # The oracle is the Lean evaluator (`--assumed`: `Expr.issues` on every
    # row an operator evaluates and the groups' true sums, `Rel.HasIssue`).
    report = _REPORTS.get(shape) or _REPORTS.setdefault(shape, _verify(shape))
    assert report.internal_plan is not None
    plan = json.loads(written_plan(report.internal_plan))
    expected = lean_assumed(json.dumps(with_tables(plan, {"t": rows, "e": []})))
    data = pa.table(
        {k: [r[i] for r in rows] for i, k in enumerate("axf")},
        schema=pa.schema([("a", pa.int64()), ("x", pa.int64()), ("f", pa.float64())]),
    )
    if expected is None:
        report.run(_con(data), engine, optimize=False)
    else:
        with pytest.raises(PreconditionError, match="assumed"):
            report.run(_con(data), engine, optimize=False)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("shape", ["fsum-filter", "variance-filter"])
@settings(deadline=None)
@given(rows=_ROWS)
def test_an_aggregate_of_doubles_refuses_wherever_the_reference_overflows(engine, shape, rows):
    # Failing closed: the run refuses wherever the reference's value of the
    # aggregate overflows, and may refuse near the largest double where it
    # does not.
    report = _REPORTS.get(shape) or _REPORTS.setdefault(shape, _verify(shape))
    assert report.internal_plan is not None
    plan = json.loads(written_plan(report.internal_plan))
    expected = lean_assumed(json.dumps(with_tables(plan, {"t": rows, "e": []})))
    data = pa.table(
        {k: [r[i] for r in rows] for i, k in enumerate("axf")},
        schema=pa.schema([("a", pa.int64()), ("x", pa.int64()), ("f", pa.float64())]),
    )
    if expected is not None:
        # Refused: by the check, or by `FINITE` on data that breaks it.
        with pytest.raises(PreconditionError):
            report.run(_con(data), engine, optimize=False)


def _cross_depth(plan: object) -> int:
    """How many `CrossRel`s nest in `plan`, at most (its own stack)."""
    deepest, todo = 0, [(plan, 0)]
    while todo:
        node, d = todo.pop()
        if isinstance(node, dict):
            d += "cross" in node
            deepest = max(deepest, d)
            todo.extend((v, d) for v in node.values())
        elif isinstance(node, list):
            todo.extend((v, d) for v in node)
    return deepest


@pytest.mark.slow
def test_the_check_of_a_thousand_sites_is_a_balanced_tree():
    """A thousand products of doubles, each a site where the product may
    overflow to `±∞`: the check crosses their one-row verdicts as a balanced
    tree (`crossTree`, #2769), not a chain one level per site, which a writer
    and an engine's planner recurse over. (Ibis's `describe` of 400 columns
    has about 800 sites, and verifying it takes minutes.)"""
    t = ibis.table({"x": "float64"}, name="t")
    report = sv.verify(
        t.select(**{f"c{i}": t.x * float(i + 2) for i in range(1000)}), on_inferred="warn"
    )
    assert report._assumed_check is not None
    plan, issues = report._assumed_check
    assert len(issues) == 1000
    assert _cross_depth(plan) <= math.ceil(math.log2(len(issues)))
    con = connect()
    put_table(con, "t", pa.table({"x": [1.0, -2.5]}))
    assert report.run(con, "duckdb").num_rows == 2


def _over_a_limit(**kw) -> sv.Report:
    """`x * 2.0` above a `LIMIT 1` without an order, and only `y` read (ruling 463
    Q3, whose `x * x` also has a domain error): over `(1e308, 7)` and `(1.0, 5)`
    the reference allows `[5]` only, while a check and a run that pick their rows
    apart may pass on `1.0` and return 7."""
    t = ibis.table({"x": "float64", "y": "int64"}, name="t")
    inner = t.limit(1)
    return sv.verify(inner.select(z=inner.x * 2.0, y=inner.y).select("y"), **kw)


def test_the_assumed_check_over_open_rows_is_refused_where_the_runner_leaves_them_open(
    monkeypatch,
):
    """The check speaks of the reference's choices (`assumedCheck_sound`): on a runner
    whose rows are open (Spark's `rows="multiset"`), a check over a `LIMIT` is refused
    with the margin check's rule, and warns under `on_inferred="warn"` (#4261)."""
    from sverify import _plugins
    from sverify.errors import InferredWarning

    if _plugins.find("spark") is None:
        pytest.skip("Spark is not installed")
    r = _over_a_limit()
    assert r.assumed and r._assumed_check is not None and not r.deterministic
    assert r._assumed_choices() == ["a LIMIT"]
    con = connect()
    with pytest.raises(
        PreconditionError, match=r"each evaluate a LIMIT on spark.*declare an order key unique"
    ):
        r._check_assumed(con, "spark")
    monkeypatch.setattr("sverify.report.run_plan", lambda *a, **k: pa.table({"c0": [0]}))
    r._on_inferred = "warn"
    with pytest.warns(InferredWarning, match="the check may pass on rows the run does not keep"):
        r._check_assumed(con, "spark")


def _over_a_window(**kw) -> sv.Report:
    """`LAG(x) * y` over an order by `k`, which may tie: the rows the site
    evaluates are the same under every tie order, and only `LAG(x)` on tied rows
    differs (ruling 463, amendment A)."""
    t = ibis.table({"k": "int64", "x": "float64", "y": "float64"}, name="t")
    w = t.x.lag().over(order_by="k")
    return sv.verify(t.select("k", z=w * t.y), **kw)


def test_the_assumed_check_over_a_window_warns_where_the_runner_leaves_ties_open(
    monkeypatch,
):
    """A window over ties below a site is a stated limit, not a refusal: on a
    runner with open rows the check runs and warns, naming the ways out; with
    the order key declared unique the report is deterministic and nothing warns
    (ruling 463, amendment A)."""
    from sverify import _plugins
    from sverify.errors import InferredWarning

    if _plugins.find("spark") is None:
        pytest.skip("Spark is not installed")
    monkeypatch.setattr("sverify.report.run_plan", lambda *a, **k: pa.table({"c0": [0]}))
    con = connect()
    r = _over_a_window()
    assert r.assumed and not r.deterministic
    assert r._assumed_choices() == ["a window"]
    with pytest.warns(InferredWarning, match="declare an order key unique, sum over a RANGE frame"):
        r._check_assumed(con, "spark")
    unique = _over_a_window(requires={"t": [sv.unique("k")]})
    assert unique.assumed and unique._assumed_choices() == []
    with warnings.catch_warnings():
        warnings.simplefilter("error", InferredWarning)
        unique._check_assumed(con, "spark")


def test_the_assumed_check_over_a_limit_runs_where_the_runner_keeps_leans_order():
    """DuckDB numbers the rows for both statements (`rows="sequence"`), so the check
    and the run keep one row: the check refuses the batch whose kept row overflows."""
    r = _over_a_limit(on_inferred="warn")
    con = connect()
    con.put("t", pa.table({"x": [1e308, 1.0], "y": [7, 5]}))
    with pytest.raises(PreconditionError, match="breaks an assumed precondition"):
        r.run(con, "duckdb")
    con.put("t", pa.table({"x": [1.0, 1e308], "y": [5, 7]}))
    assert r.run(con, "duckdb").to_pylist() == [{"y": 5}]


def test_a_pick_is_an_open_choice():
    """`ANY_VALUE`, `FIRST` and `LAST` pick from tied rows (`AggFn.pick`): the margin
    and the assumed check read it as an open choice (ruling 463 X3)."""
    from sverify.sql import parse_plan
    from sverify.sql.core import open_choices

    t = ibis.table({"g": "int64", "x": "float64"}, name="t")
    r = sv.verify(t.group_by("g").aggregate(v=t.x.first()))
    assert r.internal_plan is not None
    root = parse_plan(json.loads(written_plan(r.internal_plan))).root
    assert open_choices(root) == ["a pick (ANY_VALUE, FIRST or LAST)"]


def _over_row_numbers(keep=lambda t: t.filter(t.rn == 0), **kw) -> sv.Report:
    """`x * 2.0` above a filter `keep` over `ROW_NUMBER() OVER (ORDER BY k)`, and
    only `y` read (#4629): over `(0, 1e308, 7)` and `(0, 1.0, 5)` the tie order
    decides which row reaches `x * 2.0`, as a `LIMIT 1` would."""
    t = ibis.table({"k": "int64", "x": "float64", "y": "int64"}, name="t")
    numbered = t.mutate(rn=ibis.row_number().over(order_by=t.k))
    kept = keep(numbered)
    return sv.verify(kept.select(z=kept.x * 2.0, y=kept.y).select("y"), **kw)


def _choices(report: sv.Report) -> list[str]:
    from sverify.sql.core import ROW_WINDOW_CHOICE

    return [c for c in report._assumed_choices() if c == ROW_WINDOW_CHOICE]


def test_a_filter_on_a_row_number_over_ties_is_refused_where_the_runner_leaves_them_open(
    monkeypatch,
):
    """A window over ties whose value a filter reads decides which rows reach a
    site, as a `LIMIT` does: on a runner whose rows are open the check is
    refused, it warns under `on_inferred="warn"`, and with the order key
    declared unique it runs (ruling 480 B1, D1)."""
    from sverify import _plugins
    from sverify.errors import InferredWarning

    if _plugins.find("spark") is None:
        pytest.skip("Spark is not installed")
    monkeypatch.setattr("sverify.report.run_plan", lambda *a, **k: pa.table({"c0": [0]}))
    con = connect()
    r = _over_row_numbers()
    assert r.assumed and not r.deterministic
    assert _choices(r)
    with pytest.raises(PreconditionError, match="a window that chooses rows on spark"):
        r._check_assumed(con, "spark")
    r._on_inferred = "warn"
    with pytest.warns(InferredWarning, match="the check may pass on rows the run does not keep"):
        r._check_assumed(con, "spark")
    unique = _over_row_numbers(requires={"t": [sv.unique("k")]})
    assert unique.assumed and unique._assumed_choices() == []
    unique._check_assumed(con, "spark")


@pytest.mark.parametrize(
    ("keep", "chooses"),
    [
        pytest.param(lambda t: t.filter(t.rn == 0), True, id="row-number"),
        pytest.param(
            lambda t: (p := t.mutate(r1=t.rn + 1)).filter(p.r1 == 1),
            True,
            id="through-a-projection",
        ),
        pytest.param(lambda t: t.filter(t.y > 0), False, id="another-column"),
    ],
)
def test_a_row_choice_is_a_filter_reading_a_tie_dependent_column(keep, chooses):
    """The walk follows a row number through a projection to the filter that
    reads it; a filter on a column the window does not compute leaves the
    window a value only, which warns (ruling 480 B2, D1)."""
    r = _over_row_numbers(keep)
    assert r.assumed
    assert bool(_choices(r)) is chooses
    # A window the plan keeps is still an open choice, which warns.
    assert not chooses or "a window" in r._assumed_choices()


def test_a_filter_on_a_rank_is_no_choice():
    """`RANK()` gives tied rows one value, so a filter on it keeps the same rows
    under every tie order (ruling 480 D1)."""
    t = ibis.table({"k": "int64", "x": "float64", "y": "int64"}, name="t")
    ranked = t.mutate(rk=ibis.rank().over(order_by=t.k))
    kept = ranked.filter(ranked.rk == 0)
    r = sv.verify(kept.select(z=kept.x * 2.0, y=kept.y).select("y"))
    assert r.assumed
    assert r._assumed_choices() == []


def _limit_over_groups(**kw) -> sv.Report:
    """`MAX(x)` by `y`, then `LIMIT 1` without an order, an unused `x * 2.0`, and
    `y` returned (#4629, F34)."""
    t = ibis.table({"x": "float64", "y": "int64"}, name="t")
    g = t.group_by("y").aggregate(x=t.x.max()).limit(1)
    return sv.verify(g.select(z=g.x * 2.0, y=g.y).select("y"), **kw)


def test_the_run_keeps_the_numbering_where_the_assumed_check_holds_a_choice():
    """On a runner that numbers the rows (DuckDB), the run keeps the numbering
    where the assumed check's plan holds an open choice, so the check and the
    run take one row and one tie order, and the route says why and how to drop
    it. A window whose value is only a value keeps it too, and an order key
    declared unique drops it (ruling 480, amendment D, #4672)."""
    r = _limit_over_groups(on_inferred="warn")
    assert r.assumed and "a LIMIT" in r._assumed_choices()
    rows, why = r._run_rows("duckdb", checked=True, reproducible=None)
    assert rows is None and why is not None and "assumed preconditions" in why
    window = _over_a_window()
    assert window.assumed and window._assumed_choices() == ["a window"]
    rows, why = window._run_rows("duckdb", checked=True, reproducible=None)
    assert rows is None and why is not None
    assert "a window" in why and "declare an order key unique" in why
    unique = _over_a_window(requires={"t": [sv.unique("k")]})
    assert unique._run_rows("duckdb", checked=True, reproducible=None) == ("multiset", None)
    con = connect()
    for x, y in (([1.0, 1e308], [5, 7]), ([1e308, 1.0], [7, 5])):
        con.put("t", pa.table({"x": x, "y": y}))
        try:
            got = r.run(con, "duckdb").column("y").to_pylist()
        except PreconditionError:
            continue
        assert got == [5]


def test_a_determined_report_over_a_limit_keeps_no_choice(monkeypatch):
    """`ORDER BY y LIMIT 1` over a unique `y`, an unused `x * 2.0`, and `y`
    returned: the report is determined, so its one result is what every choice
    free of the issue gives. No refusal on an open-rows runner and no numbering
    kept (ruling 480, amendment B, E1)."""
    from sverify import _plugins

    t = ibis.table({"x": "float64", "y": "int64"}, name="t")
    inner = t.order_by("y").limit(1)
    r = sv.verify(
        inner.select(z=inner.x * 2.0, y=inner.y).select("y"), requires={"t": [sv.unique("y")]}
    )
    assert r.assumed and r.deterministic
    assert r._assumed_choices() == []
    assert r._run_rows("duckdb", checked=True, reproducible=None) == ("multiset", None)
    if _plugins.find("spark") is not None:
        monkeypatch.setattr("sverify.report.run_plan", lambda *a, **k: pa.table({"c0": [0]}))
        r._check_assumed(connect(), "spark")


# -- the checker decides whether the check runs as a statement of its own (#4641) -----


def _over_a_unique_limit_beside_ties(**kw) -> sv.Report:
    """`ORDER BY y LIMIT 1` over a unique `y` below an unused `x * 2.0`, beside a
    `LAG` over a key that may tie: the report is not determined, while the
    check's plan reads only the first branch, which holds no choice."""
    t = ibis.table({"x": "float64", "y": "int64"}, name="t")
    s = ibis.table({"k": "int64", "v": "float64"}, name="s")
    inner = t.order_by("y").limit(1)
    kept = inner.select(z=inner.x * 2.0, y=inner.y).select(c=_.y.cast("float64"))
    lagged = s.select(c=s.v.lag().over(order_by=s.k))
    return sv.verify(kept.union(lagged), requires={"t": [sv.unique("y")]}, **kw)


def test_a_standalone_check_below_the_class_level_runs_where_the_runner_leaves_rows_open(
    monkeypatch,
):
    """The checker finds the check's plan free of choices (`standalone`), so it
    runs as a statement of its own on a runner whose rows are open, and the run
    drops the numbering on DuckDB, although the report is not determined: its
    `LAG` is not below a site (ruling 482, amendment R Y1, Y8)."""
    from sverify import _plugins

    r = _over_a_unique_limit_beside_ties()
    assert r.assumed and not r.deterministic and r._standalone
    assert r._assumed_choices() == []
    assert r._run_rows("duckdb", checked=True, reproducible=None) == ("multiset", None)
    if _plugins.find("spark") is not None:
        monkeypatch.setattr("sverify.report.run_plan", lambda *a, **k: pa.table({"c0": [0]}))
        r._check_assumed(connect(), "spark")


def test_ruling_480s_row_number_check_is_not_standalone(monkeypatch):
    """`WHERE ROW_NUMBER() OVER (ORDER BY k) = 0` over a `k` that may tie: the
    checker finds a choice in the check's plan, and the run on a runner whose
    rows are open is refused (ruling 480, ruling 482 amendment R Y8)."""
    from sverify import _plugins

    r = _over_row_numbers()
    assert r.assumed and not r._standalone and not r.deterministic
    if _plugins.find("spark") is None:
        pytest.skip("Spark is not installed")
    monkeypatch.setattr("sverify.report.run_plan", lambda *a, **k: pa.table({"c0": [0]}))
    with pytest.raises(PreconditionError, match="a window that chooses rows on spark"):
        r._check_assumed(connect(), "spark")


def test_a_check_without_the_checkers_answer_is_not_standalone(monkeypatch):
    """An older checker gives no `standalone`: the report reads it as false, and
    the walk words the check's choice again (ruling 482, amendment Q W4)."""
    from sverify import contracts

    real = contracts.run_checker

    def without_the_key(args, text):
        code, stdout, stderr = real(args, text)
        out = json.loads(stdout)
        if out.get("assumed_check"):
            out["assumed_check"].pop("standalone", None)
        return code, json.dumps(out), stderr

    assert _over_a_unique_limit_beside_ties()._standalone
    monkeypatch.setattr(contracts, "run_checker", without_the_key)
    r = _over_a_unique_limit_beside_ties()
    assert r.assumed and not r._standalone
    assert r._assumed_choices() == ["a LIMIT"]


def _over_a_quantile() -> sv.Report:
    """`QUANTILE_CONT(v)` by `g` beside `MAX(x)`, an unused `MAX(x) * 2.0`, and the
    quantile returned: ties of `-0.0` and `0.0` interpolate to either sign, so
    the report is not determined, and the walk names no choice (ruling 482,
    amendment S)."""
    t = ibis.table({"g": "int64", "v": "float64", "x": "float64"}, name="t")
    agg = t.group_by("g").aggregate(q=t.v.quantile(0.5), m=t.x.max())
    return sv.verify(agg.select(z=agg.m * 2.0, g=agg.g, q=agg.q).select("g", "q"))


def test_a_check_over_an_open_measure_is_refused_where_the_runner_leaves_rows_open(
    monkeypatch,
):
    """The checker judges the check's plan by its structure: the open measure
    below the site is a choice the walk does not name. On a runner whose rows
    are open the check is refused, naming only the exits that hold for any
    choice, and warns under `on_inferred="warn"`; DuckDB keeps the numbering
    (ruling 482, amendments R Y3 and S V4)."""
    from sverify import _plugins
    from sverify.errors import InferredWarning

    r = _over_a_quantile()
    assert r.assumed and not r._standalone and not r.deterministic
    assert r._assumed_choices() == ["a choice the checker finds in the check's plan"]
    rows, why = r._run_rows("duckdb", checked=True, reproducible=None)
    assert rows is None and why is not None and "declare" not in why
    if _plugins.find("spark") is None:
        pytest.skip("Spark is not installed")
    monkeypatch.setattr("sverify.report.run_plan", lambda *a, **k: pa.table({"c0": [0]}))
    con = connect()
    with pytest.raises(
        PreconditionError,
        match=r"a choice the checker finds in the check's plan on spark.*numbers its rows",
    ):
        r._check_assumed(con, "spark")
    r._on_inferred = "warn"
    with pytest.warns(InferredWarning, match="a choice the run does not take"):
        r._check_assumed(con, "spark")


def _running_sum(rows: bool = True) -> Callable:
    """A running `SUM` over `o`, which ties: over `ROWS`, or over `RANGE`."""

    def view(t):
        frame = {"rows" if rows else "range": (None, 0)}
        return t.select("n", s=t.i.sum().over(ibis.window(order_by="o", **frame)))

    return view


_TIED = {"n": "int64", "o": "int64", "i": "int64"}


def test_the_json_says_why_an_assumed_check_is_tested():
    """Ruling 692, D3: `to_json` carries what the printed report leaves out, and no part of the
    report or of a run's route names a theorem that needs a covered check."""
    t = ibis.table(_TIED, name="t")
    tied = sv.verify(_running_sum()(t))
    check = report_json.to_json(tied)["assumed_check"]
    assert check["covered"] is False
    assert ["RANGE frame" in why for why in check["tested_because"]] == [True]
    con = connect()
    con.put("t", pa.table({"n": [0, 1], "o": [7, 7], "i": [1, 2]}))
    for engine in ("duckdb", "polars"):
        tied.run(con, engine)
        assert tied.routes[engine].evidence
    for text in (str(tied), *map(str, tied.routes.values()), json.dumps(report_json.to_json(tied))):
        assert "check_unmarked_issues_sound" not in text
        assert "contract_sound_profile_assumed" not in text
    covered = sv.verify(_running_sum(rows=False)(t))
    assert report_json.to_json(covered)["assumed_check"] == {"covered": True, "tested_because": []}
    assert "assumed_check" not in report_json.to_json(sv.verify(t.select("o")))
    for report in (tied, covered):
        wrote = report_json.to_json(report)
        back = report_json.to_json(sv.Report.from_json(wrote))
        assert back["assumed_check"] == wrote["assumed_check"]
    older = report_json.to_json(tied)
    del older["assumed_check"]
    assert "assumed_check" not in report_json.to_json(sv.Report.from_json(older))


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("through", ["report", "view"])
def test_the_check_and_the_result_read_tied_rows_in_one_order(engine, through):
    """Ruling 692, E6: two statements, one order. A partial sum overflows in one order of the ties
    and fits in the other: the first stops at the check, the second gives that order's sums."""

    def run(*i: int) -> list[int] | None:
        """The sums, or None where the check stopped the run."""
        data = pa.table({"n": [0, 1, 2], "o": [7, 7, 7], "i": pa.array(i, pa.int64())})
        if through == "report":
            con = connect()
            con.put("t", data)
            report = sv.verify(_running_sum()(ibis.table(_TIED, name="t")))
            try:
                out = report.run(con, engine)
            except PreconditionError as err:
                assert "breaks an assumed precondition" in str(err)
                return None
        else:
            node = sv.transform()(_running_sum())(StaticSource(data, name="t"))
            refresh = node.refresh(engine=engine)
            if refresh.outcome == "held":
                assert "breaks an assumed precondition" in str(refresh)
                return None
            out = node.to_arrow()
        return [row["s"] for row in sorted(out.to_pylist(), key=lambda row: row["n"])]

    big = 2**62
    assert run(big, big, -big) is None
    assert run(big, -big, big) == [big, 0, big]
