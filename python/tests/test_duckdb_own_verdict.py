"""Under `semantics="duckdb"` the verdict is DuckDB's own (#3086, ruling 375).

DuckDB's `AVG` of three 0.1s is 0.10000000000000002: `a <= 0.1` holds under
the reference and not on DuckDB, whose profile leaves the order of a double
sum open. The verdict, each postcondition, the native run and every route
read the verdict of the profile the route realizes.
"""

from __future__ import annotations

import math
import re
import warnings
from dataclasses import replace

import duckdb
import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import routes
from sverify.conditions import MaxRows
from sverify.errors import PostconditionError, PreconditionError

SQL = "SELECT g, AVG(x) AS a FROM t GROUP BY g"
TABLES = {"t": {"g": "INTEGER NOT NULL", "x": "DOUBLE NOT NULL"}}
REQUIRES = {"t": ["x >= 0", "x <= 0.1"]}
ROWS = pa.table({"g": pa.array([1, 1, 1], pa.int32()), "x": [0.1, 0.1, 0.1]})


def _verify(semantics: str, sql: str = SQL, ensures: list | None = None) -> sv.Report:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return sv.verify(
            sql,
            tables=TABLES,
            requires=REQUIRES,
            ensures=["a <= 0.1"] if ensures is None else ensures,
            semantics=semantics,
            counterexamples=0,
        )


def test_the_verdict_is_duckdbs_own():
    portable, duck = _verify("portable"), _verify("duckdb")
    assert portable.verdict == sv.Verdict.PROVED
    assert duck.verdict == sv.Verdict.UNPROVED
    [c] = duck.ensures
    assert not c.proved and c.reason == "profile_open"
    assert "sum_order" in c._profile_open
    assert duck._profile == "duckdb" and portable._profile == "reference"
    assert "Known about the output under the portable semantics:" in str(duck)


def test_an_option_duckdb_leaves_open_reads_as_other_values():
    [c] = _verify("duckdb").ensures
    pinned, _, opened = c.why.partition("may compute other values at ")
    assert opened == "sum_order" and "sum_order" not in pinned, c.why


def test_an_option_duckdb_pins_otherwise_reads_as_not_covered_yet():
    """DuckDB's `list` keeps NULLs where the reference's skips them: one
    value, not an open one, which the proof does not cover yet (#3175). The
    reason names it on a condition that reads the list (ruling 384);
    `test_duckdb_per_condition.py` has those that don't."""
    sql = "SELECT g, array_agg(x) AS xs FROM t GROUP BY g"
    ensures = ["coalesce(len(xs), 0) >= 0"]
    portable = _verify("portable", sql, ensures)
    assert all(c.proved for c in portable.ensures)
    duck = _verify("duckdb", sql, ensures)
    for c in duck.ensures:
        assert not c.proved and c.reason == "profile_open", c
        assert "agg_nulls" in c._profile_open
        assert "DuckDB sets agg_nulls differently, which the proof does not cover yet" in c.why
        assert "other values" not in c.why
    back = sv.Report.from_json(duck.to_json())
    assert [c.why for c in back.ensures] == [c.why for c in duck.ensures]


@pytest.mark.parametrize(
    ("sql", "requires"),
    [
        (
            "SELECT x / y AS q FROM d",
            ["x between -100 and 100", "y between -100 and 100", "y <> 0"],
        ),
        (
            "SELECT x / y AS q FROM d WHERE y <> 0",
            ["x between -100 and 100", "y between -100 and 100"],
        ),
        ("SELECT x / y AS q FROM d", ["y <> 0"]),
        ("SELECT x / 3.0::DOUBLE AS q FROM d", []),
        *(
            (
                f"SELECT x / y AS q, {other} AS h FROM d",
                ["x between -100 and 100", "y between -100 and 100", "y <> 0"],
            )
            for other in (
                "x * y",
                "x + y",
                "k / 2",
                "x % 3.0::DOUBLE",
                "x % y",
                "x < y",
                "sum(x) OVER (PARTITION BY k)",
            )
        ),
    ],
    ids=[
        "required",
        "filtered",
        "unbounded",
        "literal",
        "times",
        "plus",
        "int",
        "mod",
        "mod-column",
        "less",
        "sum",
    ],
)
def test_a_division_of_doubles_keeps_its_duckdb_verdict(sql, requires):
    """DuckDB's `/` is the model's IEEE quotient on every input, an overflow to
    `±∞` by a divisor near zero included, so a proof over one is DuckDB's own
    (#5114), also beside another operation whose options DuckDB's profile opens.
    No catalogue query states a postcondition on a quotient."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = sv.verify(
            sql,
            tables={"d": {"k": "INTEGER NOT NULL", "x": "DOUBLE NOT NULL", "y": "DOUBLE NOT NULL"}},
            requires={"d": requires} if requires else None,
            ensures=["q IS NOT NULL"],
            semantics="duckdb",
            counterexamples=0,
        )
    assert report.verdict == sv.Verdict.PROVED, [c.why for c in report.ensures]
    assert routes.choose(report, "duckdb").taken == "native"
    assert routes.choose(report, "polars", "transfer").refused
    assert routes.choose(report, "spark", "transfer").refused


def test_a_check_on_the_data_reports_the_violation():
    """The run stays native and checks the unproved postcondition on the
    data: three rows of 0.1 average to more than 0.1 on DuckDB."""
    con = sv.connect()
    con.put("t", ROWS)

    @sv.transform(requires=REQUIRES, ensures=["a <= 0.1"], semantics="duckdb", on_unproved="check")
    def means(t):
        return sv.sql(SQL, semantics="duckdb", tables={"t": t})

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with pytest.raises(PostconditionError, match=r"a <= 0\.1"):
            means(con.table("t")).to_pyarrow()


def test_a_proved_duckdb_verdict_runs_natively():
    report = _verify("duckdb", "SELECT g, MAX(x) AS a FROM t GROUP BY g")
    assert report.verdict == sv.Verdict.PROVED
    assert routes.choose(report, "duckdb").taken == "native"


@pytest.mark.parametrize(
    ("kind", "source", "cited"),
    [
        ("translated", "portable", "reference"),
        ("native", "duckdb", "duckdb"),
        ("transfer", "substrait", "substrait"),
        ("transfer", "portable", "reference"),
    ],
)
def test_each_route_cites_the_verdict_of_the_profile_it_realizes(kind, source, cited):
    assert routes._cited_profile(kind, "duckdb", source) == cited


def test_recheck_is_refused_as_an_unknown_route():
    """#4916 (ruling 478, amendment H, R10): no proof stands behind
    `"recheck"`, so it left the routes and is refused as any unknown name is."""
    report = _verify("duckdb", "SELECT g, MAX(x) AS a FROM t GROUP BY g")
    with pytest.raises(ValueError, match=r"one of native, translated, transfer, not 'recheck'"):
        routes.choose(report, "duckdb", route="recheck")  # type: ignore[arg-type]


def test_native_is_refused_on_a_verdict_of_another_profile():
    """A report under semantics="duckdb" whose verdict is labelled the
    reference's (one written before ruling 375, read back) runs nowhere
    natively."""
    report = _verify("duckdb", "SELECT g, MAX(x) AS a FROM t GROUP BY g")
    stale = replace(report, _profile="reference")
    got = routes.choose(stale, "duckdb", route="native")
    assert got.taken is None
    assert "cites the verdict under duckdb's profile" in got.why


def test_a_report_read_back_keeps_its_verdicts_profile():
    report = _verify("duckdb", "SELECT g, MAX(x) AS a FROM t GROUP BY g")
    assert sv.Report.from_json(report.to_json())._profile == "duckdb"
    unproved = sv.Report.from_json(_verify("duckdb").to_json())
    assert unproved.ensures[0].reason == "profile_open"


def test_a_node_refreshes_on_duckdbs_verdict():
    """Nodes and refresh go through the same `choose` (ruling 375 A4): a
    proved step runs natively, and an unproved one is checked on the data."""
    from sverify.io import StaticSource

    @sv.transform(requires=REQUIRES, ensures=["a <= 0.1"], semantics="duckdb")
    def maxes(t):
        return sv.sql(
            "SELECT g, MAX(x) AS a FROM t GROUP BY g", semantics="duckdb", tables={"t": t}
        )

    @sv.transform(requires=REQUIRES, ensures=["a <= 0.1"], semantics="duckdb", on_unproved="check")
    def means(t):
        return sv.sql(SQL, semantics="duckdb", tables={"t": t})

    src = StaticSource(ROWS, name="t")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        out = src.pipe(maxes).refresh()
        assert out["maxes"].route is not None and out["maxes"].route.taken == "native"
        with pytest.raises(PostconditionError, match=r"a <= 0\.1"):
            src.pipe(means).refresh()


def test_an_unlabelled_answer_fails_closed():
    """An answer that names no profile is no verdict a route can cite, nor a
    proof (ruling 375 S4)."""
    report = replace(_verify("duckdb", "SELECT g, MAX(x) AS a FROM t GROUP BY g"), _profile=None)
    assert report.verdict == sv.Verdict.UNPROVED
    assert any("names no profile" in r for r in report._unproved_reasons())
    assert routes.choose(report, "duckdb", route="native").taken is None


def test_an_open_option_leaves_the_native_run_undetermined():
    """The reference's determinism stands for DuckDB's only where its profile
    leaves no option open (ruling 375 S5): where one is, a native run is not
    deterministic."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # DuckDB's profile leaves an integer division by zero open; its
        # decimal rounding is pinned (ruling 376).
        duck = sv.verify(
            "SELECT g, x / y AS a FROM t",
            tables={
                "t": {"g": "INTEGER NOT NULL", "x": "INTEGER NOT NULL", "y": "INTEGER NOT NULL"}
            },
            semantics="duckdb",
            counterexamples=0,
        )
    assert duck.deterministic and duck._own_open == ("on_division_by_zero",)
    assert not routes.choose(duck, "duckdb", route="native").deterministic
    proved = _verify("duckdb", "SELECT g, MAX(x) AS a FROM t GROUP BY g")
    assert not proved._own_open and proved.verdict == sv.Verdict.PROVED
    assert routes.choose(proved, "duckdb", route="native").deterministic
    # Read back from its JSON, it routes as the live report (ruling 497, #4949).
    back = sv.Report.from_json(duck.to_json())
    assert back.meaning == duck.meaning and back._own_open == ("on_division_by_zero",)
    assert not routes.choose(back, "duckdb", route="native").deterministic


def test_a_limit_by_a_double_sum_is_open_on_duckdb_and_its_rows_are_not_exact():
    """Ruling 521 W5: the portable semantics fixes which group has the smallest sum, so the
    flag is true; DuckDB's profile leaves the order of additions open, and the checker says
    that DuckDB's rows may differ. The check of the assumed `SUM(n)` would read the rows of
    another group than the run, so the run is refused (amendment Z, #5272)."""

    t = ibis.table({"g": "!int64", "x": "!float64", "n": "!int64"}, name="t")
    least = t.group_by("g").aggregate(s=t.x.sum()).order_by(["s", "g"]).limit(1)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        duck = sv.verify(
            t.semi_join(least, "g").aggregate(m=t.n.sum()),
            requires={"t": [ibis._.x.between(-10, 10)]},
            semantics="duckdb",
            counterexamples=0,
        )
    assert duck.deterministic and "sum_order" in duck._own_open
    assert duck._rows_exact is not None and duck._rows_exact["duckdb"] is False
    con = sv.connect()
    con.put("t", _GROUPS)
    with pytest.raises(PreconditionError, match="depend on a sum or mean of doubles.*requires"):
        duck.run(con, "duckdb")


_GROUPS = pa.table(
    {
        "g": pa.array([1, 1, 2], pa.int64()),
        "x": [0.1, 0.2, 9.0],
        "n": pa.array([1, 2, 3], pa.int64()),
    }
)
_SUMS = "(SELECT g, SUM(x) AS s, SUM(n) AS m FROM t GROUP BY g)"


@pytest.mark.parametrize(
    ("sql", "option"),
    [
        (f"SELECT g, m FROM {_SUMS} WHERE s > 1", None),
        (f"SELECT g, m, rank() OVER (ORDER BY s) AS r FROM {_SUMS}", None),
        (f"SELECT SUM(m) AS q FROM {_SUMS} WHERE s > 1", "sum_order"),
        (
            f"SELECT SUM(m) AS q FROM (SELECT m, rank() OVER (ORDER BY s, g) AS r FROM {_SUMS})"
            " WHERE r = 1",
            "sum_order",
        ),
        (f"SELECT g, SUM(m) OVER (ORDER BY s, g) AS q FROM {_SUMS}", "sum_order"),
        (f"SELECT SUM(m) FILTER (WHERE s > 1) AS q FROM {_SUMS}", "sum_order"),
        ("SELECT SUM(n) AS q FROM t WHERE sqrt(x) > 1", None),
        (
            "SELECT SUM(CASE WHEN a > 1 THEN n END) AS q FROM t, (SELECT AVG(x) AS a FROM t) z",
            "sum_order",
        ),
        (f"SELECT SUM(CASE WHEN s > 1 THEN m END) AS q FROM {_SUMS}", "sum_order"),
        (
            f"SELECT SUM(CASE WHEN s > 1 THEN m::DECIMAL(30, 2) END) AS q FROM {_SUMS}",
            "sum_order",
        ),
        (
            f"SELECT SUM(CAST(least(greatest(s, 0.0), 1000.0) AS BIGINT)) AS q FROM {_SUMS}",
            "sum_order",
        ),
        (f"SELECT g, SUM(CASE WHEN s > 1 THEN m END) OVER () AS q FROM {_SUMS}", "sum_order"),
        ("SELECT SUM(n) AS q FROM t", None),
        ("SELECT SUM(CASE WHEN x > 1 THEN n END) AS q FROM t", None),
    ],
    ids=[
        "below a HAVING",
        "below a rank",
        "above a HAVING",
        "above a rank's filter",
        "a window over the sum's order",
        "a measure's filter",
        "above a function of one row",
        "values a mean decides",
        "values a sum decides",
        "decimals a sum decides",
        "a cast of a sum",
        "a window over values a sum decides",
        "a column of the table",
        "values a column of the table decides",
    ],
)
def test_an_assumed_check_over_what_a_rounded_value_decided_is_refused(sql, option):
    """Ruling 521, amendments Z and AB: the check and the run each add the doubles up, so only a
    check below the choice reads the run's rows, and a `SUM` over it may add up other values.
    With `on_inferred="warn"` the run warns."""

    def verify(**more) -> sv.Report:
        return sv.verify(
            sql,
            tables={"t": _GROUPS.schema},
            requires={"t": ["x BETWEEN 0 AND 10", "g IS NOT NULL"]},
            semantics="duckdb",
            counterexamples=0,
            **more,
        )

    con = sv.connect()
    con.put("t", _GROUPS)
    report = verify()
    assert report.assumed and not report.errors, report.errors
    if option is None:
        assert not report._assumed_moved
        assert report.run(con, "duckdb").num_rows > 0
        return
    assert {o for *_, options in report._assumed_moved for o in options} == {option}
    with pytest.raises(PreconditionError, match="may pass on rows or values the run"):
        report.run(con, "duckdb")
    with pytest.warns(UserWarning, match="may pass on rows or values the run"):
        assert verify(on_inferred="warn").run(con, "duckdb").num_rows > 0


@pytest.mark.parametrize("measure", ["SUM({y})", "AVG({y})"])
def test_an_overflow_in_a_value_the_run_reads_raises_without_the_check(measure, monkeypatch):
    """The stated limit of the check (docs/trusted-base.md; ruling 521, amendments AA and AB): a
    rounded value may move the doubles that a checked sum adds up. The run's own guard
    still stops an overflow in what it reads, here with the check switched off."""
    q = measure.format(y="CASE WHEN a > 1 THEN y END")
    schema = pa.schema([("x", pa.float64()), ("y", pa.float64())])
    report = sv.verify(
        f"SELECT {q} AS q FROM t, (SELECT AVG(x) AS a FROM t) z",
        tables={"t": schema},
        requires={"t": ["x BETWEEN 0 AND 10", "y IS NOT NULL"]},
        semantics="duckdb",
        counterexamples=0,
    )
    assert report.assumed and not report._assumed_moved
    monkeypatch.setattr(sv.Report, "_check_assumed", lambda self, con, engine: None)
    con = sv.connect()
    con.put("t", pa.table({"x": [2.0, 2.0], "y": [1.0, 2.0]}, schema=schema))
    assert report.run(con, "duckdb").num_rows == 1
    con.put("t", pa.table({"x": [2.0, 2.0], "y": [1e308, 1e308]}, schema=schema))
    with pytest.raises(Exception, match="(?i)overflow|out of range|infinit"):
        report.run(con, "duckdb")


def test_a_raise_duckdbs_profile_adds_is_an_error():
    """Where DuckDB's profile allows a raise the reference's does not, with no
    basis, the report lists it as an error (ruling 378 R1): `MIN % -1` raises
    on DuckDB and is 0 under the reference. A plan lifted from DuckDB's SQL
    carries the raise as a guard already (D54), which a literal divisor
    discharges; a literal divisor other than -1 is a basis on any plan."""

    t = ibis.table({"a": "int64", "b": "int64"}, name="t")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        duck = sv.verify(t.select(m=t.a % t.b), semantics="duckdb", counterexamples=0)
        lifted = sv.verify(
            "SELECT a % 3 AS m FROM t", tables={"t": t}, semantics="duckdb", counterexamples=0
        )
    assert duck.verdict == sv.Verdict.UNPROVED
    assert any(
        e.kind == "own_raise" and "may raise at min_mod_neg_one (int.mod)" in str(e)
        for e in duck.errors
    )
    assert not any(e.kind == "own_raise" for e in lifted.errors)
    # A literal divisor other than -1 never meets `MIN % -1`, the lift's own
    # rule: an Ibis plan's `% 2` or `% -3` has no error there, `% -1` and a
    # column divisor beside a literal one keep it.
    for expr, raises in [
        (t.select(m=t.a % 2), False),
        (t.select(m=t.a % -3), False),
        (t.select(m=t.a % -1), True),
        (t.select(m=t.a % 2, n=t.a % t.b), True),
    ]:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            r = sv.verify(expr, semantics="duckdb", counterexamples=0)
        assert any("min_mod_neg_one" in str(e) for e in r.errors if e.kind == "own_raise") is raises
    # The lift guards no other option: a correlation keeps its issue.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        corr = sv.verify(
            "SELECT g, corr(x, x) AS s FROM t GROUP BY g",
            tables=TABLES,
            semantics="duckdb",
            counterexamples=0,
        )
    assert any("`corr` is NaN" in str(e) for e in corr.errors if e.kind == "own_raise")
    # The sums' open options raise less on DuckDB (NaN, infinity): no error.
    assert not _verify("duckdb", ensures=[]).errors


VARIANCES = ["var_samp", "var_pop", "stddev_samp", "stddev_pop"]


@pytest.mark.parametrize("fn", VARIANCES)
@pytest.mark.parametrize("window", [False, True])
def test_a_variance_is_proved_unless_it_may_meet_a_nan(fn, window):
    """Too few values are NULL on DuckDB as well. A population's variance of one NaN is 0 there
    (DD-3) and NaN here, so a column that may hold one is refused for that (ruling 662)."""
    call = (
        f"SELECT g, {fn}(x) OVER (PARTITION BY g) AS s FROM t"
        if window
        else f"SELECT g, {fn}(x) AS s FROM t GROUP BY g"
    )

    def verify(bound):
        return sv.verify(
            call,
            tables={"t": {"g": "BIGINT", "x": "DOUBLE"}},
            requires={"t": [bound]},
            semantics="duckdb",
            counterexamples=0,
        )

    report = verify("x IS NULL OR x BETWEEN -1000 AND 1000")
    assert not report.errors
    data = pa.table({"g": [1, 2, 3, 3], "x": [None, 1.0, 2.0, 4.0]})
    con, own = sv.connect(), duckdb.connect()
    con.put("t", data)
    own.register("t", data)
    ran = [tuple(r.values()) for r in report.run(con, "duckdb").to_pylist()]
    assert sorted(ran, key=str) == sorted(own.sql(call).fetchall(), key=str)

    refused = verify("x IS NULL OR isnan(x) OR x BETWEEN -1000 AND 1000")
    dd3 = [e for e in refused.errors if "single NaN or infinity" in str(e)]
    assert refused.errors and bool(dd3) is fn.endswith("_pop")


#: Per case, an expression over the means `a` of `x` and `b` of `y`, `x`'s largest value, and the
#: rows whose native statistic is NaN (ruling 665, C6). The last makes the infinity by rounding: the
#: mean of three equal values is above them, and the product past the largest double.
EDGE = 3.9001979951054198
INFINITE = {
    "a sum overflows": ("a", 1.7e308, [1.7e308, 1.7e308]),
    "scaled back": ("a * 1e-300", 1.7e308, [1.7e308, 1.7e308]),
    "a product rounds past the largest double": ("a * 4.609235575010149e307", EDGE, [EDGE] * 3),
}


def _of_means(call: str, most: float) -> sv.Report:
    return sv.verify(
        f"SELECT {call} AS s FROM (SELECT g, avg(x) AS a, avg(y) AS b FROM t GROUP BY g)",
        tables={"t": {"g": "BIGINT", "x": "DOUBLE", "y": "DOUBLE"}},
        requires={
            "t": [
                f"x IS NOT NULL AND x BETWEEN {-most!r} AND {most!r}",
                "y IS NOT NULL AND y BETWEEN -10 AND 10",
                sv.max_rows(1000),
            ]
        },
        semantics="duckdb",
        counterexamples=0,
    )


@pytest.mark.parametrize("case", INFINITE)
@pytest.mark.parametrize("fn", [*VARIANCES, "covar_pop", "covar_samp"])
def test_a_statistic_of_an_infinity_duckdb_makes_is_refused(fn, case):
    """The reference's argument is finite, so the plan has no domain error."""
    arg, most, xs = INFINITE[case]
    call = f"{fn}({arg}, b)" if fn.startswith("covar") else f"{fn}({arg})"
    con = duckdb.connect()
    con.execute("CREATE TABLE t (g BIGINT, x DOUBLE, y DOUBLE)")
    con.executemany("INSERT INTO t VALUES (?, ?, ?)", [(1, x, 1.0) for x in xs] + [(2, 1.0, 2.0)])
    [(native,)] = con.execute(
        f"SELECT {call} FROM (SELECT g, avg(x) AS a, avg(y) AS b FROM t GROUP BY g)"
    ).fetchall()
    assert math.isnan(native)
    errors = [str(e) for e in _of_means(call, most).errors if e.kind == "own_raise"]
    assert any("single NaN or infinity" in e or "overflow to infinity" in e for e in errors), errors


@pytest.mark.parametrize("fn", VARIANCES)
def test_a_variance_of_small_means_is_proved(fn):
    """No sum of them overflows, so DuckDB's own means are finite, and the run gives its value."""
    report = _of_means(f"{fn}(a)", 1000.0)
    assert not report.errors
    data = pa.table({"g": [1, 1, 1, 2], "x": [0.1, 0.1, 0.1, 5.0], "y": [1.0, 1.0, 1.0, 2.0]})
    own, con = duckdb.connect(), sv.connect()
    own.register("t", data)
    con.put("t", data)
    [(native,)] = own.sql(
        f"SELECT {fn}(a) FROM (SELECT g, avg(x) AS a FROM t GROUP BY g)"
    ).fetchall()
    [row] = report.run(con, "duckdb").to_pylist()
    # DuckDB adds the two means up in either order.
    assert math.isfinite(native) and math.isclose(row["s"], native, rel_tol=1e-12)


STATISTICS = [*VARIANCES, "covar_pop", "covar_samp"]
SUMS = "SELECT g, h, sum(x) AS a, sum(y) AS b FROM t GROUP BY g, h"
NESTED = f"SELECT g, sum(a) AS a, sum(b) AS b FROM ({SUMS}) GROUP BY g"
WINDOW = "SELECT g, sum(x) OVER (PARTITION BY g) AS a, sum(y) OVER (PARTITION BY g) AS b FROM t"


def _of_sums(fn: str, arg: str, most: float, *cap: MaxRows, sums: str = SUMS) -> sv.Report:
    call = f"{fn}({arg}, b)" if fn.startswith("covar") else f"{fn}({arg})"
    return sv.verify(
        f"SELECT {call} AS s FROM ({sums})",
        tables={"t": {"g": "BIGINT", "h": "BIGINT", "x": "DOUBLE", "y": "DOUBLE"}},
        requires={
            "t": [*(f"{c} IS NOT NULL AND {c} BETWEEN {-most!r} AND {most!r}" for c in "xy"), *cap]
        },
        semantics="duckdb",
        counterexamples=0,
    )


def _of_infinity(report: sv.Report) -> list[str]:
    return [e for e in map(str, report.errors) if "infinity" in e]


@pytest.mark.parametrize("fn", STATISTICS)
@pytest.mark.parametrize(
    ("arg", "sums"),
    [("a", SUMS), ("a + a", SUMS), ("a * 1.2", SUMS), ("a - b", SUMS), ("a", NESTED)],
    ids=["a sum", "twice a sum", "a scaled sum", "a difference", "a sum of sums"],
)
def test_a_statistic_of_sums_over_a_table_of_any_size(fn, arg, sums):
    """No sum of up to 2^64 small values overflows, so `stddev(sum(x))` needs no row cap
    (ruling 665, H), and the run gives DuckDB's own value."""
    report = _of_sums(fn, arg, 10.0, sums=sums)
    assert not _of_infinity(report)
    if fn.startswith("covar"):
        # `COVAR_*` at one pair or a constant side is refused for itself (#6362).
        assert all("stat_degenerate" in str(e) for e in report.errors), report.errors
        return
    assert not report.errors
    n = 60
    data = pa.table(
        {
            "g": [i % 7 for i in range(n)],
            "h": [i % 3 for i in range(n)],
            "x": [(i * 37 % 100) / 10 - 5 for i in range(n)],
            "y": [(i * 53 % 100) / 10 - 5 for i in range(n)],
        }
    )
    own, con = duckdb.connect(), sv.connect()
    own.register("t", data)
    con.put("t", data)
    [(native,)] = own.sql(f"SELECT {fn}({arg}) FROM ({sums})").fetchall()
    [row] = report.run(con, "duckdb").to_pylist()
    assert math.isfinite(native) and math.isclose(row["s"], native, rel_tol=1e-9)


@pytest.mark.parametrize("fn", STATISTICS)
@pytest.mark.parametrize(
    ("arg", "most", "sums", "capped"),
    [
        ("a", 1e150, SUMS, False),
        ("a", 1e30, NESTED, True),
        ("a", 10.0, WINDOW, True),
    ],
    ids=["large values", "a large inner sum", "a window's sum"],
)
def test_a_statistic_of_sums_that_may_overflow_is_refused(fn, arg, most, sums, capped):
    """The text names what clears it: a size, and a row cap for a sum."""
    texts = _of_infinity(_of_sums(fn, arg, most, sums=sums))
    assert texts
    assert all("single NaN or infinity" in t or ("sv.max_rows" in t and "1e38" in t) for t in texts)
    assert (not _of_infinity(_of_sums(fn, arg, most, sv.max_rows(1000), sums=sums))) is capped


@pytest.mark.parametrize("fn", STATISTICS)
def test_a_large_factor_of_an_uncapped_sum_is_the_plans_own_overflow(fn):
    """`a * 1e300` may overflow in the plan too, whatever DuckDB adds up (ruling 665, H5)."""
    errors = _of_sums(fn, "a * 1e300", 10.0).errors
    assert any("domain error" in str(e) for e in errors), errors


def test_a_cast_of_an_uncapped_sum_still_needs_a_row_cap():
    """Only a statistic reads the size that 2^64 rows give (ruling 665, H3)."""

    def of_cast(*cap: MaxRows) -> sv.Report:
        return sv.verify(
            "SELECT g, CAST(sum(x) AS BIGINT) AS n FROM t GROUP BY g",
            tables={"t": {"g": "BIGINT", "x": "DOUBLE"}},
            requires={"t": ["x IS NOT NULL AND x BETWEEN -10 AND 10", *cap]},
            semantics="duckdb",
            counterexamples=0,
        )

    assert of_cast().errors and not of_cast(sv.max_rows(1000)).errors


@pytest.mark.parametrize("fn", ["var_pop", "stddev_pop"])
def test_a_population_variance_of_means_that_may_be_nan_is_refused(fn):
    report = sv.verify(
        f"SELECT {fn}(a) AS s FROM (SELECT g, avg(x) AS a FROM t GROUP BY g)",
        tables={"t": {"g": "BIGINT", "x": "DOUBLE"}},
        requires={"t": ["x IS NULL OR isnan(x) OR x BETWEEN -1000 AND 1000"]},
        semantics="duckdb",
        counterexamples=0,
    )
    assert any("single NaN or infinity" in str(e) for e in report.errors), report.errors


@pytest.mark.parametrize("fn", ["var_pop", "stddev_pop"])
def test_dd_3_a_population_variance_of_one_nan_is_zero_on_duckdb(fn):
    """When DuckDB fixes DD-3 this fails: then take out DD-3's case of
    `Epsilon.ownStatistics` and the guard `nan_through` (#6362)."""
    data = pa.table({"x": pa.array([math.nan])})
    own, con = duckdb.connect(), sv.connect()
    own.register("t", data)
    con.put("t", data)
    sql = f"SELECT {fn}(x) AS s FROM t"
    assert own.sql(sql).fetchall() == [(0.0,)]
    report = sv.verify(sql, tables={"t": {"x": "DOUBLE"}}, counterexamples=0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        (row,) = report.run(con, "duckdb", unverified=True).to_pylist()
    assert math.isnan(row["s"])


#: Per case, the pairs (ruling 665).
PAIRS = {
    "one pair": [(1.0, 2.0)],
    "a constant side": [(1.0, 2.0), (1.0, 3.0)],
    "no pairs": [(None, 1.0), (2.0, None)],
    "underflow": [(1e-200, -1e-200), (-1e-200, 1e-200)],
}


def _pairs(case: str) -> pa.Table:
    x, y = zip(*PAIRS[case], strict=True)
    return pa.table({"x": pa.array(x, pa.float64()), "y": pa.array(y, pa.float64())})


def _statistic(fn: str, ibis_plan: bool) -> sv.Report:
    """`fn` of two bounded columns, under DuckDB's own semantics."""
    how = {"corr": "pop", "covar_pop": "pop", "covar_samp": "sample"}[fn]
    t = ibis.table({"x": "float64", "y": "float64"}, name="t")
    call = t.x.corr(t.y, how=how) if fn == "corr" else t.x.cov(t.y, how=how)
    bound = "(x IS NULL OR x BETWEEN -1000 AND 1000) AND (y IS NULL OR y BETWEEN -1000 AND 1000)"
    return sv.verify(
        t.aggregate(s=call) if ibis_plan else f"SELECT {fn}(x, y) AS s FROM t",
        tables=None if ibis_plan else {"t": {"x": "DOUBLE", "y": "DOUBLE"}},
        requires={"t": [bound, sv.max_rows(1000)]},
        semantics="duckdb",
        counterexamples=0,
    )


@pytest.mark.parametrize("ibis_plan", [False, True], ids=["sql", "ibis"])
def test_a_correlation_is_refused_for_what_duckdb_gives(ibis_plan):
    [e] = _statistic("corr", ibis_plan).errors
    assert e.kind == "own_raise" and "`corr` is NaN for one pair" in str(e), e


@pytest.mark.parametrize("case", PAIRS)
def test_duckdbs_own_correlation_is_nan_where_the_plans_is_not(case):
    """When this fails, look at `Epsilon.ownCorrelations` again (#6362)."""
    own = duckdb.connect()
    own.register("t", _pairs(case))
    [(value,)] = own.sql("SELECT corr(x, y) FROM t").fetchall()
    assert value is None if case == "no pairs" else math.isnan(value)


@pytest.mark.parametrize("ibis_plan", [False, True], ids=["sql", "ibis"])
@pytest.mark.parametrize("fn", ["covar_pop", "covar_samp"])
def test_a_covariance_of_too_few_pairs_is_duckdbs(fn, ibis_plan):
    """No option of the profile refuses it. Its run gives native DuckDB's value and the portable
    semantics' own."""
    report = _statistic(fn, ibis_plan)
    assert not report.errors, report.errors
    assert report.route("duckdb").taken == "native"
    portable = sv.verify(
        f"SELECT {fn}(x, y) AS s FROM t",
        tables={"t": {"x": "DOUBLE", "y": "DOUBLE"}},
        counterexamples=0,
    )
    for case in PAIRS:
        own, con = duckdb.connect(), sv.connect()
        own.register("t", _pairs(case))
        con.put("t", _pairs(case))
        [(native,)] = own.sql(f"SELECT {fn}(x, y) FROM t").fetchall()
        [row] = report.run(con, "duckdb").to_pylist()
        [written] = portable.run(con, "duckdb", unverified=True).to_pylist()
        assert row["s"] == native == written["s"], case


@pytest.mark.parametrize("ibis_plan", [False, True], ids=["sql", "ibis"])
@pytest.mark.parametrize("over_means", [False, True], ids=["column", "mean"])
@pytest.mark.parametrize("fn", ["covar_pop", "covar_samp"])
def test_a_covariance_that_may_read_an_infinity_is_refused(fn, over_means, ibis_plan):
    """The reference raises there, by a rule that has nothing to do with too few pairs (ruling
    665, B4)."""
    t = ibis.table({"g": "int64", "x": "float64", "y": "float64"}, name="t")
    how = "pop" if fn == "covar_pop" else "sample"
    if ibis_plan:
        src = t.group_by("g").aggregate(x=t.x.mean(), y=t.y.mean()) if over_means else t
        query = src.aggregate(s=src.x.cov(src.y, how=how))
    else:
        means = "(SELECT g, avg(x) AS x, avg(y) AS y FROM t GROUP BY g)"
        query = f"SELECT {fn}(x, y) AS s FROM {means if over_means else 't'}"
    report = sv.verify(
        query,
        tables=None if ibis_plan else {"t": {"g": "BIGINT", "x": "DOUBLE", "y": "DOUBLE"}},
        requires={"t": ["x IS NULL OR x >= 0", "y IS NULL OR y BETWEEN 0 AND 1"]},
        semantics="duckdb",
        counterexamples=0,
    )
    assert "domain error" in [e.kind for e in report.errors], report.errors


#: Three `0.1`s, whose exact mean is `0.1` and DuckDB's above it (#5309): per expression over
#: the mean `a`, how the report names the call, and the same with its argument clamped.
ROUNDED = {
    "sqrt": ("sqrt(0.1 - a)", "sqrt of", "sqrt(greatest(0.1 - a, 0))"),
    "ln": ("ln(0.1 - a + 1e-18)", "ln of", "ln(greatest(0.1 - a, 1e-300))"),
    "log with a base": (
        "log(3, 0.1 - a + 1e-18)",
        "log of",
        "log(3, greatest(0.1 - a, 1e-300))",
    ),
    "acos": ("acos(a * 10)", "acos of", "acos(least(a * 10, 1))"),
    "pow": ("pow(0.1 - a, 0.5)", "pow of", "pow(greatest(0.1 - a, 0), 0.5)"),
    "divisor": (
        "1.0 / (0.1 - a + 1.3877787807814457e-17)",
        "a division by",
        "1.0 / greatest(0.1 - a, 1e-300)",
    ),
}
TABLE = ibis.table({"g": "!int32", "x": "!float64"}, name="t")
CAPPED = {"t": ["x >= 0", "x <= 0.1", sv.max_rows(1000)]}


def _over_a_mean(what: str, rest: str = "") -> sv.Report:
    sql = f"SELECT g, {what} AS q FROM (SELECT g, AVG(x) AS a FROM t GROUP BY g) {rest}"
    return sv.verify(sql, tables=TABLES, requires=CAPPED, semantics="duckdb", counterexamples=0)


def _run(report: sv.Report, rows: pa.Table = ROWS) -> list[dict]:
    con = sv.connect()
    con.put("t", rows.cast(pa.schema([f.with_nullable(False) for f in rows.schema])))
    return report.run(con, "duckdb").to_pylist()


@pytest.mark.parametrize("name", ROUNDED)
def test_a_domain_the_engines_rounding_may_leave_is_an_error(name):
    """The exact argument stays in the domain and DuckDB's does not, so the run would raise
    (ruling 527). Clamped, the plan is proved and runs on the same rows."""
    what, call, clamped = ROUNDED[name]
    report = _over_a_mean(what)
    assert report.verdict == sv.Verdict.UNPROVED
    [e] = report.errors
    assert e.kind == "own_raise" and "in a computed column" in str(e) and call in str(e)
    assert "DuckDB rounds such a value in its own way" in str(e)
    kept = _over_a_mean(clamped)
    assert kept.verdict == sv.Verdict.PROVED and not kept.errors
    assert len(_run(kept)) == 1


def test_a_z_score_and_a_ratio_of_sums_get_no_error_for_their_divisor():
    """Two everyday forms (#5309's census): a deviation divided by `NULLIF` of the standard
    deviation, which DuckDB may compute otherwise, and a ratio under a filter on a date that the
    engine computes."""
    cols = {"g": "!int32", "x": "!float64", "d": "!date", "p": "!decimal(12, 2)"}
    t = ibis.table(cols, name="t")
    by = ibis.window(group_by=t.g)
    score = t.mutate(m=t.x.mean().over(by), s=t.x.std(how="pop").over(by))
    score = score.select(z=(score.x - score.m) / score.s.nullif(0.0))
    day = ibis.date(2020, 1, 1)
    late = t.filter(t.d < day + ibis.interval(months=1))
    ratio = late.group_by("g").aggregate(a=late.p.sum(), b=late.p.sum())
    ratio = ratio.select(q=ratio.a.cast("float64") / ratio.b.cast("float64"))
    requires = {"t": [_.x.between(0, 100), _.p.between(1, 100), sv.max_rows(1000)]}
    for query in (score, ratio):
        report = sv.verify(query, requires=requires, semantics="duckdb", counterexamples=0)
        assert not [e for e in report.errors if "may fail on DuckDB" in str(e)], report.errors


def test_the_unproved_plans_do_raise_on_duckdb():
    """The errors above are no false alarms: each of these runs stops on three rows of 0.1."""
    con = sv.connect()
    con.put("t", ROWS)
    for name in ("sqrt", "ln", "acos", "divisor"):
        with pytest.raises(Exception, match="domain error|division by zero"):
            _over_a_mean(ROUNDED[name][0]).run(con, "duckdb", unverified=True)


@pytest.mark.parametrize(
    ("rest", "at"),
    [
        ("WHERE sqrt(0.1 - a) < 1", "a filter's condition"),
        ("JOIN (SELECT 1 AS k) AS u ON sqrt(0.1 - a) < k", "a join's condition"),
    ],
)
def test_a_domain_in_a_condition_is_an_error_too(rest, at):
    report = _over_a_mean("a", rest)
    assert any(e.kind == "own_raise" and f"in {at}" in str(e) for e in report.errors)


KEEPS = {"t": {"a": "SMALLINT", "k": "BIGINT"}}
KEYED = {"t": [sv.unique("k"), "k IS NOT NULL"]}


@pytest.mark.parametrize(
    ("what", "rest", "rows", "value"),
    [
        ("any_value(a)", "", [(None, 1), (7, 2)], 7),
        ("first(a ORDER BY k)", "", [(None, 1), (7, 2)], None),
        ("first(a ORDER BY k DESC)", "", [(None, 1), (7, 2)], 7),
        ("last(a ORDER BY k)", "", [(7, 1), (None, 2)], None),
        ("first(a ORDER BY k) FILTER (WHERE k > 5)", "", [(3, 1), (7, 2)], None),
        ("first(a ORDER BY k)", "WHERE k > 5", [(3, 1), (7, 2)], None),
        ("array_agg(a ORDER BY k)[1]", "", [(None, 1), (7, 2)], None),
        ("array_agg(a ORDER BY k)[2]", "", [(None, 1), (7, 2)], 7),
        ("array_agg(a ORDER BY k)[1]", "WHERE k > 5", [(3, 1)], None),
    ],
)
def test_a_cast_of_a_value_that_first_or_a_list_kept_is_proved(what, rest, rows, value):
    """DuckDB's `first` and `array_agg` keep a NULL that the portable semantics skips, and their
    value is one of the argument's or NULL either way. No theorem covers that (ruling 655)."""
    sql = f"SELECT CAST({what} AS SMALLINT) AS o FROM t {rest}"
    report = sv.verify(sql, tables=KEEPS, requires=KEYED, semantics="duckdb", counterexamples=0)
    assert report.verdict == sv.Verdict.PROVED, report.errors
    assert report.route("duckdb").evidence == "tested"
    a, k = zip(*rows, strict=True)
    con = sv.connect()
    con.put("t", pa.table({"a": pa.array(a, pa.int16()), "k": pa.array(k, pa.int64())}))
    out = report.run(con, "duckdb")
    assert out.schema.field("o").type == pa.int16() and out["o"].to_pylist() == [value]


@pytest.mark.parametrize(
    ("nulls", "frame", "values"),
    [
        # The first row's frame is empty, and the second's starts with a NULL.
        ("", "ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING", [None, None, None]),
        ("IGNORE NULLS", "ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING", [None, None, 7]),
        ("", "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW", [None, None, None]),
        ("IGNORE NULLS", "ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW", [None, 7, 7]),
    ],
)
def test_a_cast_of_a_windows_first_value_is_proved(nulls, frame, values):
    """With `IGNORE NULLS` it is `first` over the frame, which reads `agg_nulls` as a group's does
    (ruling 655, A)."""
    report = sv.verify(
        f"SELECT k, CAST(first_value(a {nulls}) OVER (ORDER BY k {frame}) AS SMALLINT) AS o FROM t",
        tables=KEEPS,
        requires=KEYED,
        semantics="duckdb",
        counterexamples=0,
    )
    assert report.verdict == sv.Verdict.PROVED, report.errors
    if nulls:
        assert report.route("duckdb").evidence == "tested"
    con = sv.connect()
    a = pa.array([None, 7, 8], pa.int16())
    con.put("t", pa.table({"a": a, "k": pa.array([1, 2, 3], pa.int64())}))
    rows = sorted(report.run(con, "duckdb").to_pylist(), key=lambda r: r["k"])
    assert [r["o"] for r in rows] == values


def test_a_range_from_first_through_a_second_equality_is_tested():
    """`z` is safe only because `v = z` and `v` is one of `x`'s values (ruling 655, R1)."""
    report = sv.verify(
        """SELECT sqrt(z) AS o
        FROM (SELECT a.v AS v, b.v AS z FROM w a JOIN w b ON a.v = b.v) p,
             (SELECT first(x ORDER BY k) AS f FROM t) q
        WHERE p.v = f""",
        tables={"w": {"v": "DOUBLE"}, "t": {"x": "DOUBLE", "k": "BIGINT"}},
        requires={"t": [*KEYED["t"], "x IS NULL OR x BETWEEN 1 AND 9"]},
        semantics="duckdb",
        counterexamples=0,
    )
    assert report.verdict == sv.Verdict.PROVED, report.errors
    assert report.route("duckdb").evidence == "tested"
    con = sv.connect()
    con.put("w", pa.table({"v": pa.array([4.0, -1.0, None])}))
    con.put("t", pa.table({"x": pa.array([4.0, None]), "k": pa.array([1, 2], pa.int64())}))
    assert report.run(con, "duckdb")["o"].to_pylist() == [2.0]


@pytest.mark.parametrize("what", ["first(a ORDER BY k)", "array_agg(a ORDER BY k)[1]"])
def test_a_cast_that_does_not_fit_what_first_kept_is_an_error(what):
    report = sv.verify(
        f"SELECT CAST({what} AS TINYINT) AS o FROM t",
        tables=KEEPS,
        requires=KEYED,
        semantics="duckdb",
        counterexamples=0,
    )
    assert report.verdict == sv.Verdict.UNPROVED and report.errors


def test_a_domain_kept_by_a_step_without_a_theorem_makes_the_native_route_tested():
    """The clamp's argument is DuckDB's rounded double, so what keeps it in the domain is a step
    of the engine's description (ruling 527, R7). The mean's own column rests on theorems."""
    assert _over_a_mean("sqrt(greatest(0.1 - a, 0))").route("duckdb").evidence == "tested"
    mean = TABLE.group_by("g").aggregate(a=TABLE.x.mean())
    own = sv.verify(mean.mutate(q=mean.a.sqrt()), requires=CAPPED, semantics="duckdb")
    assert own.verdict == sv.Verdict.PROVED and own.route("duckdb").evidence is None


@pytest.mark.parametrize(
    "what",
    [
        "CASE WHEN 0.1 - a >= 0 THEN sqrt(0.1 - a) END",
        "1.0 / NULLIF(0.1 - a, 0)",
        "CASE WHEN 0.1 - a <> 0 THEN 1.0 / (0.1 - a) END",
    ],
)
def test_a_guard_on_the_same_value_keeps_the_proof(what):
    """The engine computes the guarded value once more from the same column, so what the
    condition says of it holds in the branch."""
    report = _over_a_mean(what)
    assert report.verdict == sv.Verdict.PROVED and not report.errors
    assert len(_run(report)) == 1


@pytest.mark.parametrize("what", ["a * 1e300", "a / 1e-300", "exp(a)", "pow(a, 2)", "a + 1e308"])
def test_an_operation_past_the_largest_double_does_not_raise_on_duckdb(what):
    """Why the checker leaves such an operation out of the own verdict's errors: DuckDB gives
    infinity there, and the native run writes no check of its own (ruling 527, R4)."""
    sql = f"SELECT g, {what} AS q FROM (SELECT g, AVG(x) AS a FROM t GROUP BY g)"
    report = sv.verify(
        sql,
        tables=TABLES,
        requires={"t": ["x >= 0", "x <= 1.7e308", sv.max_rows(4)]},
        semantics="duckdb",
        counterexamples=0,
    )
    assert not [e for e in report.errors if e.kind == "own_raise"]
    big = pa.table({"g": pa.array([1], pa.int32()), "x": [1.7e308]})
    con = sv.connect()
    con.put("t", big)
    [row] = report.run(con, "duckdb", unverified=True).to_pylist()
    assert row["q"] == float("inf")


#: Over the mean `a` of values up to 0.7, whose exact mean is 0.7 and DuckDB's above it for some
#: number of rows: `ceil(a * 10)` is 7 and 8. What stops, the words of the error, what DuckDB
#: says, and the same with the double clamped.
CEILED = "CAST(ceil(a * 10) AS BIGINT)"
KEPT = "CAST(ceil(least(a * 10, 7)) AS BIGINT)"
CASTS = {
    "a sum of integers": (
        "9223372036854775800 + {n}",
        "result may leave its type",
        "Overflow in addition",
    ),
    "a divisor": ("10 // (8 - {n})", "a division by", "Division by zero"),
    "a remainder's divisor": ("10 % (8 - {n})", "a division by", "division by zero"),
    "a narrow cast": (
        "CAST({n} + 120 AS TINYINT)",
        "a cast may fail",
        "out of range",
    ),
    "a decimal": ("CAST({n} + 92 AS DECIMAL(2, 0))", "result may leave its type", "DECIMAL"),
}
SEVEN = {"t": ["x >= 0", "x <= 0.7", sv.max_rows(1000)]}


def _sevens() -> pa.Table:
    """The fewest 0.7s whose mean by group DuckDB rounds above 0.7. It adds up a mean without
    groups otherwise."""
    import duckdb

    for n in range(2, 100):
        t = pa.table({"g": pa.array([1] * n, pa.int32()), "x": [0.7] * n})
        con = duckdb.connect()
        con.register("t", t)
        if con.execute("SELECT AVG(x) > 0.7::DOUBLE FROM t GROUP BY g").fetchone() == (True,):
            return t
    raise AssertionError("DuckDB rounds no mean of 0.7s up")


def _verified(what: str, source: str | None = None) -> sv.Report:
    source = source or "SELECT g, AVG(x) AS a FROM t GROUP BY g"
    sql = f"SELECT {what} AS q FROM ({source})"
    return sv.verify(sql, tables=TABLES, requires=SEVEN, semantics="duckdb", counterexamples=0)


@pytest.mark.parametrize("name", CASTS)
def test_arithmetic_on_a_cast_of_a_rounded_double_is_an_error(name):
    """Ruling 527, R6: the exact mean gives 7 and DuckDB's 8, one past what the operation takes.
    Clamped before the cast, the plan is proved and runs on the same rows."""
    what, words, stops = CASTS[name]
    report = _verified(what.format(n=CEILED))
    assert report.verdict == sv.Verdict.UNPROVED
    assert all(e.kind == "own_raise" for e in report.errors)
    assert any(words in str(e) for e in report.errors), report.errors
    con = sv.connect()
    con.put("t", _sevens())
    with pytest.raises(Exception, match=stops):
        report.run(con, "duckdb", unverified=True)
    kept = _verified(what.format(n=KEPT))
    assert kept.verdict == sv.Verdict.PROVED and not kept.errors, kept.errors
    assert kept.route("duckdb").evidence == "tested"
    assert len(_run(kept, _sevens())) == 1


def test_a_sum_of_casts_that_leaves_its_type_is_an_error():
    """`SUM` of one 7 times 2**60 fits 64 bits, of one 8 it doesn't."""
    source = f"SELECT {CEILED} AS n FROM (SELECT AVG(x) AS a FROM t)"
    report = _verified("SUM(n * 1152921504606846976)", source)
    assert any("a sum that may leave its type" in str(e) for e in report.errors), report.errors
    assert report.verdict == sv.Verdict.UNPROVED


@pytest.mark.parametrize(
    ("what", "words", "stops"),
    [
        ("10 // (CASE WHEN {a} > 0.7 THEN 0 ELSE 1 END)", "a division by", "Division by zero"),
        (
            "(CASE WHEN {a} > 0.7 THEN 9223372036854775807 ELSE 0 END) + 1",
            "before it is cast or compared",
            "Overflow in addition",
        ),
    ],
)
def test_a_value_that_a_rounded_comparison_picks_is_an_error(what, words, stops):
    """`a > 0.7` is false of the exact mean and true of DuckDB's. Clamped before the comparison,
    the plan is proved and runs on the same rows."""
    report = _verified(what.format(a="a"))
    assert [e.kind for e in report.errors] == ["own_raise"]
    assert words in str(report.errors[0])
    con = sv.connect()
    con.put("t", _sevens())
    with pytest.raises(Exception, match=stops):
        report.run(con, "duckdb", unverified=True)
    kept = _verified(what.format(a="least(a, 0.7)"))
    assert kept.verdict == sv.Verdict.PROVED and not kept.errors, kept.errors
    assert len(_run(kept, _sevens())) == 1


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT CAST(x AS BIGINT) + 1 AS q FROM t",
        "SELECT repeat('a', CAST(x AS BIGINT)) AS q FROM t",
        "SELECT CAST(x AS DECIMAL(10, 2)) + 1 AS q FROM t",
        "SELECT g, CAST(a * 100 AS BIGINT) + 1 AS q FROM (SELECT g, AVG(x) AS a FROM t GROUP BY g)",
        "SELECT g, CAST(round(a) AS INTEGER) + 1 AS q "
        "FROM (SELECT g, AVG(x) AS a FROM t GROUP BY g)",
        "SELECT g, n + 1 AS q FROM (SELECT g, COUNT(*) AS n, AVG(x) AS a FROM t GROUP BY g) "
        "WHERE a > 0.5",
    ],
)
def test_a_cast_away_from_the_edge_keeps_the_proof(sql):
    report = sv.verify(sql, tables=TABLES, requires=SEVEN, semantics="duckdb", counterexamples=0)
    assert report.verdict == sv.Verdict.PROVED and not report.errors, report.errors


@pytest.mark.parametrize(
    ("what", "top", "words"),
    [
        ("CAST(AVG(x) AS BIGINT)", 100, None),
        ("CAST(AVG(x) AS BIGINT) + 1", 100, None),
        ("CAST(AVG(x) AS DECIMAL(10, 2))", 100, None),
        ("CAST(AVG(x) AS BIGINT)", 4e18, "a cast may fail"),
        ("acos(AVG(x))", 0.3, "acos of"),
        ("100 // (500 - CAST(AVG(x) AS BIGINT))", 100, "a division by"),
    ],
)
def test_the_size_of_a_mean_answers_only_whether_a_value_leaves_its_type(what, top, words):
    """Without a row cap DuckDB's mean is within three times the bound of its values, by theorem
    (ruling 536). That clears a cast and no domain or divisor. A row cap clears the large cast."""
    sql = f"SELECT g, {what} AS q FROM t GROUP BY g"
    bounds = ["x >= 0", f"x <= {float(top)!r}"]

    def errors(*more) -> list:
        requires = {"t": [*bounds, *more]}
        report = sv.verify(
            sql, tables=TABLES, requires=requires, semantics="duckdb", counterexamples=0
        )
        assert (report.verdict == sv.Verdict.PROVED) == (not report.errors)
        return report.errors

    found = errors()
    assert not found if words is None else [e for e in found if words in str(e)], found
    assert not errors(sv.max_rows(1000))


HUGE = 1.7976931348623157e298


@pytest.mark.parametrize("to", ["BIGINT", "DECIMAL(10, 2)"])
def test_a_cast_that_an_overflow_reaches_is_an_error(to):
    """Infinity times 0 is NaN, which DuckDB casts to no integer and no decimal."""
    big = "(SELECT a * 1e10 AS b FROM (SELECT g, AVG(x) AS a FROM t GROUP BY g))"
    sql = f"SELECT CAST(b * 0.0 + 1.0 AS {to}) AS q FROM {big}"
    requires = {"t": ["x >= 1", f"x <= {HUGE!r}", sv.max_rows(1000)]}
    report = sv.verify(sql, tables=TABLES, requires=requires, semantics="duckdb", counterexamples=0)
    assert report.verdict == sv.Verdict.UNPROVED
    assert any("arithmetic on a sum" in str(e) for e in report.errors), report.errors
    con = sv.connect()
    con.put("t", pa.table({"g": pa.array([1] * 3, pa.int32()), "x": [HUGE] * 3}))
    with pytest.raises(Exception, match="nan"):
        report.run(con, "duckdb", unverified=True)


@pytest.mark.parametrize("steps", [1, 2])
@pytest.mark.parametrize("call", ["sqrt", "ln"])
def test_an_overflow_a_function_with_a_domain_reads_is_an_error(call, steps):
    """DuckDB's mean of three values at the bound times 1e10 is infinite, though the exact one is
    not: infinity times 0 is NaN, which the function's guard rejects."""
    mean = TABLE.group_by("g").aggregate(a=TABLE.x.mean())
    if steps == 1:
        out = mean.select("g", q=getattr((mean.a * 1e10) * 0.0 + 1.0, call)())
    else:
        big = mean.mutate(b=mean.a * 1e10)
        out = big.select("g", q=getattr(big.b * 0.0 + 1.0, call)())
    report = sv.verify(
        out,
        requires={"t": [_.x.between(1, HUGE), sv.max_rows(1000)]},
        semantics="duckdb",
        counterexamples=0,
    )
    assert report.verdict == sv.Verdict.UNPROVED
    assert any("arithmetic on a sum" in str(e) for e in report.errors), report.errors
    con = sv.connect()
    con.put("t", pa.table({"g": pa.array([1] * 3, pa.int32()), "x": [HUGE] * 3}))
    with pytest.raises(Exception, match="domain error"):
        report.run(con, "duckdb", unverified=True)


@needs_repo
def test_one_definition_of_a_raise():
    """`_RAISES` is `behaviourRaises`'s list, and every other behaviour the
    core names returns a value: a new raising behaviour fails here until it
    is classified."""
    from sverify.contracts import _RAISES

    options = (ROOT / "core/Sverify/Core/Options.lean").read_text()
    raises = re.search(r"def behaviourRaises [^\n]*", options)
    assert raises and set(re.findall(r'"([A-Z_]+)"', raises.group())) == _RAISES
    named = {
        b
        for lst in re.findall(r"core := \[([^\]]*)\]", options)
        for b in re.findall(r'"([A-Z_0-9]+)"', lst)
    }
    returns_a_value = named - _RAISES
    assert not {b for b in returns_a_value if re.search(r"ERROR|THROW|RAISE|FAIL|ABORT", b)}
    assert named >= _RAISES


def test_the_checker_in_use_states_whose_own_verdict_stands_for_its_run():
    """`NATIVE_VERDICT` comes from the tables sverify ships: the checker in use says the
    same, and it is DuckDB's alone (rulings 375 and 451)."""
    from sverify._checker import lean_table
    from sverify.plan_json import NATIVE_VERDICT

    profiles = lean_table("options")["profiles"]
    assert NATIVE_VERDICT == ("duckdb",)
    assert tuple(e for e, p in profiles.items() if p.get("own_verdict")) == NATIVE_VERDICT


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT g, SUM(x) AS s FROM t GROUP BY g",
        "SELECT SUM(x) AS s FROM t",
        "SELECT g, SUM(x) OVER (PARTITION BY g) AS s FROM t",
        "SELECT g FROM t GROUP BY g HAVING SUM(x) > 0",
    ],
    ids=["grouped", "global", "window", "having"],
)
def test_a_native_run_refuses_a_sum_past_64_bits(sql: str) -> None:
    """DuckDB's own `SUM` of a BIGINT is a wider integer and raises nothing there
    (duckdb-R6), while the proof assumes that the sum fits: the run checks it first
    (ruling 631)."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = sv.verify(
            sql,
            tables={"t": {"g": "BIGINT NOT NULL", "x": "BIGINT NOT NULL"}},
            semantics="duckdb",
            counterexamples=0,
        )
    assert [i.kind for i in report.assumed] == ["SUM overflow"]
    con = sv.connect()
    con.put("t", pa.table({"g": [1, 1, 1], "x": [1, 2, 3]}))
    assert report.run(con).num_rows > 0
    assert report.routes["duckdb"].taken == "native"
    con.put("t", pa.table({"g": [1, 1, 1], "x": [2**62] * 3}))
    with pytest.raises(PreconditionError, match="breaks an assumed precondition"):
        report.run(con)


@pytest.mark.parametrize(
    ("sql", "kind", "without_assumed"),
    [
        ("SELECT g, SUM(x) AS s FROM t GROUP BY g", "DOUBLE", True),
        ("SELECT g FROM t GROUP BY g HAVING SUM(x) > 0", "BIGINT", False),
        ("SELECT g, SUM(x) AS s FROM t GROUP BY g", "BIGINT", True),
        ("SELECT g, SUM(x) AS s FROM t GROUP BY g", "DECIMAL(18, 2)", True),
        ("SELECT DISTINCT g FROM (SELECT g, SUM(x) AS s FROM t GROUP BY g)", "BIGINT", True),
        ("SELECT g FROM (SELECT g, SUM(x) AS s FROM t GROUP BY g) WHERE s > 0", "BIGINT", False),
        ("SELECT s AS g FROM (SELECT SUM(x) AS s FROM t GROUP BY g) GROUP BY s", "BIGINT", False),
    ],
    ids=["double", "having", "integer", "decimal", "dropped", "filter", "group-key"],
)
def test_what_holds_whatever_an_assumed_sum_gives(
    sql: str, kind: str, without_assumed: bool
) -> None:
    """A double past its range is an infinity, as DuckDB's table says. An integer or a decimal
    past its type is a wider one, which the table doesn't say: whatever it is, it changes no
    column but its own while no filter and no key reads it (ruling 631, #6353)."""
    tables = {"t": {"g": "BIGINT NOT NULL", "x": f"{kind} NOT NULL"}}
    ensures = ["g IS NOT NULL", sv.unique("g")]
    report = sv.verify(sql, tables=tables, ensures=ensures, semantics="duckdb", counterexamples=0)
    assert report.assumed
    assert [(c.proved, c.without_assumed) for c in report.ensures] == [(True, without_assumed)] * 2
    # The portable semantics raises there, and says nothing of what the engine gives.
    portable = sv.verify(sql, tables=tables, ensures=ensures, counterexamples=0)
    assert not any(c.without_assumed for c in portable.ensures)


def test_a_window_sum_past_its_type_leaves_the_other_columns() -> None:
    """What the window's own column holds rests on the assumption (#6353)."""
    tables = {"t": {"g": "BIGINT NOT NULL", "x": "BIGINT NOT NULL"}}
    report = sv.verify(
        "SELECT g, SUM(x) OVER (PARTITION BY g) AS s FROM t",
        tables=tables,
        ensures=["g IS NOT NULL", "s IS NULL OR g IS NOT NULL"],
        semantics="duckdb",
        counterexamples=0,
    )
    assert [i.kind for i in report.assumed] == ["SUM overflow"]
    assert [(c.proved, c.without_assumed) for c in report.ensures] == [(True, True), (True, False)]


@needs_repo
def test_the_tests_of_jaffle_shop_hold_whatever_its_sums_give() -> None:
    """The five tests sverify-dbt proves of the project as published (#6353)."""
    files = ROOT / "python" / "tests" / "sql_files" / "jaffle_shop"
    customers = {"customer_id": "INTEGER", "first_name": "VARCHAR", "last_name": "VARCHAR"}
    orders = {
        "order_id": "INTEGER",
        "customer_id": "INTEGER",
        "order_date": "DATE",
        "status": "VARCHAR",
    }
    payments = {
        "payment_id": "INTEGER",
        "order_id": "INTEGER",
        "payment_method": "VARCHAR",
        "amount": "DOUBLE",
    }
    tables = {"stg_customers": customers, "stg_orders": orders, "stg_payments": payments}
    status = "status IN ('placed', 'shipped', 'completed', 'return_pending', 'returned')"
    requires = {
        "stg_customers": ["customer_id IS NOT NULL", sv.unique("customer_id")],
        "stg_orders": ["order_id IS NOT NULL", sv.unique("order_id"), status],
        "stg_payments": ["payment_id IS NOT NULL", sv.unique("payment_id")],
    }
    asked = {
        "customers": ["customer_id IS NOT NULL", sv.unique("customer_id")],
        "orders": ["order_id IS NOT NULL", sv.unique("order_id"), status],
    }
    for model, ensures in asked.items():
        report = sv.verify(
            (files / f"{model}.sql").read_text(encoding="utf-8"),
            tables=tables,
            requires=requires,
            ensures=ensures,
            semantics="duckdb",
            counterexamples=0,
        )
        assert {i.kind for i in report.assumed} == {"overflow to infinity"}
        assert all(c.portable and c.without_assumed for c in report.ensures), str(report)
