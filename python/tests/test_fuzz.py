"""Random queries with Lean as the oracle (`sverify_dev.fuzz`), on a small budget.

Every random query and input either falls outside the model or gives no
finding. The examples are fixed (`derandomize`); `poe fuzz-queries`
runs a long, random budget and prints the shrunk findings.
"""

import dataclasses
import datetime as dt
import itertools
import json
import math
from types import SimpleNamespace

import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings

from sverify import routes, verify
from sverify._stops import INFINITE, route_line
from sverify.errors import PreconditionError, UnsupportedError
from sverify_dev import fuzz
from sverify_dev.checked import tag_of
from sverify_dev.fuzz import Finding, Query, Refused, check, check_contract, same_rows
from sverify_polars import expr as polars_expr

# The same examples on every run, so that CI is not flaky; `poe fuzz-queries` explores.
CHEAP = settings(
    max_examples=60,
    derandomize=True,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
)


def unexplained(findings: list[Finding]) -> list[str]:
    return [str(f) for f in findings]


@CHEAP
@given(case=fuzz.cases)
def test_random_queries_agree_with_lean(case):
    query, tables = case
    try:
        findings = check(query, tables)
    except Refused:
        return
    assert not unexplained(findings)


@pytest.mark.parametrize("engine", ["spark"])
@settings(CHEAP, max_examples=20)
@given(case=fuzz.cases)
def test_random_queries_agree_with_lean_on_spark(engine, case):
    """The written plans on Spark meet Lean on random queries (#3727)."""
    query, tables = case
    try:
        findings = check(query, tables, oracles=("engines",), engines=(engine,))
    except Refused:
        return
    assert not unexplained(findings)


@pytest.mark.slow
@CHEAP
@given(case=fuzz.contract_cases())
def test_proved_postconditions_hold(case):
    try:
        findings = check_contract(*case)
    except Refused:
        return
    assert not unexplained(findings)


def test_same_rows_is_a_bag_comparison_with_approximate_doubles():
    assert same_rows([(1, 0.5), (None, math.nan)], [(None, math.nan), (1, 0.5000001)])
    assert not same_rows([(1,)], [(1,), (1,)])
    assert not same_rows([(True,)], [(1,)])
    assert not same_rows([(1,), (2,)], [(2,), (1,)], ordered=True)


def test_chained_left_joins_agree_with_lean():
    # #3072's shape: three chained left joins, each right side matching some
    # rows of the left only, so a value put on the wrong row shows.
    sql = (
        "SELECT i AS c0, v AS c1, w1 AS c2, w2 AS c3 FROM (SELECT t.i, t.j, t.s, u.k, u.v,"
        " u1.v AS w1, u2.v AS w2 FROM t LEFT JOIN u ON t.i = u.k"
        " LEFT JOIN u AS u1 ON t.j = u1.k LEFT JOIN u AS u2 ON u1.k = u2.k) AS q"
    )
    out = {"c0": fuzz.INT, "c1": fuzz.STRING, "c2": fuzz.STRING, "c3": fuzz.STRING}
    t = [(i, i % 5, None, None, None, None) for i in range(-3, 4)]
    u = [(k, str(k)) for k in (-3, -1, 0, 2, 3)]
    # The engine may build a bag in another order each run.
    for _ in range(3):
        assert check(Query(sql, out), {"t": t, "u": u}) == []


def test_the_cases_reach_chained_joins_and_wide_tables():
    seen = set()

    @settings(max_examples=200, derandomize=True, database=None, deadline=None)
    @given(src=fuzz.source(), tables=fuzz.tables())
    def draw(src, tables):
        seen.add("chain" if " u AS u2 " in src[0] else "")
        seen.add("wide" if len(tables["t"]) >= 64 else "")

    draw()
    assert {"chain", "wide"} <= seen


def test_the_cases_reach_a_sum_of_an_earlier_steps_constant():
    """#6053: nothing read a column that an earlier step had computed."""
    seen = set()

    @settings(max_examples=1000, derandomize=True, database=None, deadline=None)
    @given(q=fuzz.queries())
    def draw(q):
        first = q.sql.partition(" FROM ")
        seen.update(k for k in ("SUM(z", "UNION ALL SELECT q.", "CROSS JOIN") if k in q.sql)
        seen.add("two" if "z1" in q.sql and first[2].count("AS q) AS q") else "")

    draw()
    assert {"SUM(z", "UNION ALL SELECT q.", "CROSS JOIN", "two"} <= seen


STEPPED = Query(
    "SELECT SUM(z0) AS c0 FROM (SELECT q.k, 1.5::DOUBLE AS z0 FROM u AS q) AS q",
    {"c0": fuzz.DOUBLE},
)


def test_a_wrong_run_under_the_default_semantics_is_a_finding(monkeypatch):
    """#6056: a proved plan gave 4 for 4.5. The other oracles verify with DuckDB's semantics,
    which writes the sum otherwise."""
    rows = {"u": [(1, "a"), (2, "b"), (3, None)]}
    rounded = SimpleNamespace(run=lambda *a, **k: pa.table({"c0": [4]}))
    monkeypatch.setattr(fuzz, "portable_report", lambda sql: rounded)
    findings = check(STEPPED, rows)
    assert {f.oracle for f in findings} == {f"portable:{e}" for e in fuzz.ENGINES}


@pytest.mark.parametrize(
    ("sql", "error"),
    [
        ("SUM(d)", RuntimeError("Invalid Input Error: sverify: domain error: -inf")),
        ("0.0::DOUBLE % 0.0::DOUBLE", RuntimeError("sverify: division by zero: 0.0")),
        ("SUM(i)", RuntimeError("sverify: integer overflow in SUM: 1")),
        ("d + d", polars_expr.InfiniteResult("add")),
        ("i + 1", PreconditionError("1 row(s) of t violate it", source="t")),
        ("SUM(i)", PreconditionError("the batch breaks an assumed precondition")),
    ],
)
def test_a_raise_that_the_report_lists_is_not_a_finding(sql, error):
    s = fuzz.Session({"t": [(2**63 - 1, None, None, None, None, None)], "u": []})
    report = verify(f"SELECT {sql} AS c0 FROM t AS q", tables=fuzz.SCHEMAS)
    assert fuzz.report_explains(s, report, error)


def test_a_raise_that_the_report_does_not_list_is_a_finding(monkeypatch):
    """A check that fires for no reason, by DuckDB's tag, Polars's class or a precondition."""
    s = fuzz.Session({"t": [(1, None, None, None, None, None)], "u": []})
    typed = polars_expr.IntegerOverflow("sum")
    tag = RuntimeError("sverify: overflow in integer arithmetic")
    source = PreconditionError("1 row(s) of t violate it", source="t")
    raises = [tag, typed, source, PreconditionError("breaks an assumed precondition")]

    def explained(sql):
        return [fuzz.report_explains(s, verify(sql, tables=fuzz.SCHEMAS), e) for e in raises]

    assert explained("SELECT i AS c0 FROM t AS q") == [False] * 4
    # The rows meet the bound that the second report infers on `t`.
    assert explained("SELECT i + 1 AS c0 FROM t AS q") == [False] * 4

    def run(*args, **kwargs):
        raise tag

    alarm = SimpleNamespace(run=run, issues=[], assumed=[], needs=[])
    monkeypatch.setattr(fuzz, "portable_report", lambda sql: alarm)
    q = Query("SELECT i AS c0 FROM t AS q", {"c0": fuzz.INT})
    assert {f.oracle for f in check(q, s.tables)} == {f"portable:{e}" for e in fuzz.ENGINES}


@pytest.mark.parametrize(
    ("column", "source", "slack"),
    [
        ("i", "t AS q", {}),
        ("z0", "(SELECT q.*, (q.i * q.j) AS z0 FROM t AS q) AS q", {0: 5 * 2.0**9}),
        ("z0", "(SELECT 9223372036854775807 AS z0 FROM t AS q) AS q", {0: 5 * 2.0**10}),
        ("z", "(SELECT i * j AS z FROM t UNION ALL SELECT 0 FROM t) AS q", {0: 9 * 2.0**9}),
        ("z0", "(SELECT 1e300 AS z0 FROM t AS q) AS q", {}),
    ],
)
def test_a_portable_mean_is_rounded_only_beyond_the_doubles_integers(column, source, slack):
    """It adds the integers as doubles, exactly while the sum stays below 2**53 (D35, #1608).
    A step computes larger ones than the tables hold."""
    top, low = 2**31 - 1, -(2**31)
    pairs = [(top, low), (top, low), (top, top), (low, low)]
    rows = {"t": [(i, j, None, None, None, None) for i, j in pairs]}
    query = Query(f"SELECT AVG({column}) AS c0 FROM {source}", {"c0": fuzz.DOUBLE})
    assert fuzz.average_slack(fuzz.Session(rows).con, query.sql) == slack
    assert check(query, rows) == []


def test_a_listed_overflow_is_no_finding_where_the_writer_refuses_the_plan():
    """The report lists the sum's check, but `EXCEPT` beside a decimal isn't written (#2508)."""
    query = Query(
        "SELECT SUM(x) AS c0 FROM (SELECT q.x, 1.25 AS z FROM"
        " (SELECT i AS x FROM t EXCEPT SELECT k AS x FROM u) AS q) AS q",
        {"c0": fuzz.INT},
    )
    rows = {"t": [(x, None, None, None, None, None) for x in (2**63 - 1, 2**62)]}
    with pytest.raises(UnsupportedError, match="#27"):
        fuzz.written_plan(fuzz.Session(rows).plan(query.sql))
    assert check(query, rows) == []


def test_proved_postconditions_are_checked_on_the_output():
    q = Query("SELECT i AS c0 FROM t AS q WHERE i > 0", {"c0": fuzz.INT})
    rows = {"t": [(1, None, None, None, None, None), (-1, None, None, None, None, None)]}
    report = fuzz.verify(q.sql, ensures=["c0 > 0"], tables=fuzz.SCHEMAS)
    assert report.ensures[0].proved
    assert check_contract(q, rows, None, "c0 > 0") == []


def test_a_proved_postcondition_broken_on_the_output_is_a_finding(monkeypatch):
    # #3731: the oracle must fail when DuckDB's output breaks a postcondition
    # `verify` proved. Plant a wrong proof: the report claims `c0 > 5`.
    q = Query("SELECT i AS c0 FROM t AS q WHERE i > 0", {"c0": fuzz.INT})
    rows = {"t": [(1, None, None, None, None, None)]}
    proved = SimpleNamespace(ensures=[SimpleNamespace(proved=True)])
    monkeypatch.setattr(fuzz, "verify", lambda *args, **kwargs: proved)
    [f] = check_contract(q, rows, None, "c0 > 5")
    assert f.oracle == "ensures"


def test_a_recorded_case_round_trips_and_replays():
    ts = dt.datetime(2026, 11, 19, 1, 2, 3)
    row = (1, None, math.inf, "a", True, ts)
    q = Query("SELECT i AS c0 FROM t AS q", {"c0": fuzz.INT})
    f = Finding("rows", q.sql, {"t": [row]}, "detail", case=(q, {"t": [row], "u": []}))
    record = json.loads(json.dumps(fuzz.to_json(f, seed=5)))
    assert record["seed"] == 5 and record["tables"]["t"][0][2] == {"float": "inf"}
    assert [fuzz._decode(v) for v in record["tables"]["t"][0]] == list(row)
    assert fuzz.replay(record) == []


def test_a_checker_over_its_cap_is_a_finding_not_an_exception(monkeypatch, tmp_path):
    from sverify._checker import CheckerMemoryError

    def runaway(*case, **kwargs):
        raise CheckerMemoryError("substrait-check used 5000 MB on one request, over its cap")

    monkeypatch.setattr(fuzz, "check", runaway)
    monkeypatch.setenv("SVERIFY_FUZZ_PROGRESS", str(tmp_path / "progress.json"))
    q = Query("SELECT i AS c0 FROM t AS q", {"c0": fuzz.INT})
    (f,) = fuzz._findings((q, {"t": [], "u": []}))
    assert f.oracle == "checker" and f.detail.startswith("memory cap:")
    assert "plan" in f.extra and f.case is not None
    # The case was written before the check, for a batch the watchdog stops.
    assert json.loads((tmp_path / "progress.json").read_text())["sql"] == q.sql


def test_a_reference_raise_that_verify_flags_is_not_a_finding():
    # Lean raises divByZero; verify reports the possible runtime error, so
    # this is the reference's designed raise, not a disagreement (the nightly
    # run's first batch crashed on this case before).
    q = Query("SELECT (k // 0) AS c0 FROM u AS q", {"c0": fuzz.INT})
    assert fuzz._findings((q, {"t": [], "u": [(1, "a")]})) == []


def test_a_raise_on_data_that_breaks_an_inferred_precondition_is_not_a_finding():
    # `k // k` at k = 0: verify infers `k IS NULL OR k <> 0` and does not prove
    # the plan without it, so the raise is covered (#638, #2101); where the
    # data meets the precondition, nothing raises.
    q = Query("SELECT COUNT(k) AS c0 FROM u AS q WHERE (k = (k // k))", {"c0": fuzz.INT})
    assert fuzz._findings((q, {"t": [], "u": [(0, "a")]})) == []


def test_a_guards_raise_is_covered_by_the_bound_that_rules_it_out(monkeypatch):
    # `k % -1` raises in Lean by its guard at k = -2^63, which the bound verify
    # infers for `k // k` keeps out. On data within the bound, or by an error
    # that is only listed, the guard's raise is not explained.
    monkeypatch.setattr(fuzz, "EXCUSED", [])
    q = Query("SELECT COUNT(k) AS c0 FROM u AS q WHERE ((k // k) = (k % -1))", {"c0": fuzz.INT})
    assert fuzz._findings((q, {"t": [], "u": [(-(2**63), None)]})) == []
    assert [("guard", "Lean", q.sql)] == fuzz.EXCUSED
    guard = frozenset({"raised by a guard"})
    assert not fuzz.guard_ruled_out(fuzz.Session({"u": [(5, None)]}), q.sql, guard)
    s = fuzz.Session({"u": [(-(2**63), None)]})
    listed = "SELECT (k % 0) AS c0 FROM u"
    assert fuzz.reports_runtime_error(s, listed, frozenset({"division by zero"}))
    assert not fuzz.reports_runtime_error(s, listed, guard)
    assert not fuzz.guard_ruled_out(s, listed, guard)
    # Nor does the bound explain a raise that is no guard's.
    assert not fuzz.guard_ruled_out(s, q.sql, frozenset({"cast out of range"}))


def test_a_sum_agrees_up_to_the_order_of_its_terms(monkeypatch):
    huge = 1.7e308
    sql = "SELECT i AS c0, SUM(d) AS c1 FROM t AS q GROUP BY i"
    q = Query(sql, {"c0": fuzz.INT, "c1": fuzz.DOUBLE})
    monkeypatch.setattr(fuzz, "HELD", [])
    monkeypatch.setattr(fuzz, "ADDED", [])

    def agree(terms: list[float], lean: float, got: object, query: Query = q, i: int = 2) -> bool:
        rows = [(2, None, d, None, None, None) for d in terms]
        return fuzz.rows_agree("polars", query, {"t": rows}, [(2, lean)], [(i, got)])

    cancel = [-huge, huge, 2.0, 2.0]
    assert agree(cancel, 4.0, 4.0) and fuzz.HELD == []
    assert [sql] == fuzz.ADDED
    assert agree(cancel, 4.0, 2.0)
    [kept] = fuzz.HELD
    assert (kept["engine"], kept["sql"], kept["blind"]) == ("polars", sql, True)
    assert kept["rule"] == "order" and kept["cells"] == [[4.0, 2.0]]
    assert kept["columns"] == ["SUM"]
    assert kept["tables"]["t"][0][2] == -huge
    # The integers stay exact, and a NULL, an infinity or a NaN is no small error.
    assert not agree(cancel, 4.0, 4.0, i=3)
    assert not any(agree(cancel, 4.0, v) for v in (None, math.inf, math.nan))
    # A bound below the values still tells them apart: here it is 6.7e-4.
    assert agree([1e12, -1e12, 1e4], 1e4, 1e4 + 6e-4) and not fuzz.HELD[1]["blind"]
    assert not agree([1e12, -1e12, 1e4], 1e4, 1e4 + 1e-3)
    # Without huge terms, or where no order is open, the values must agree.
    assert not agree([2.0, 2.0], 4.0, 2.0)
    counted = len(fuzz.ADDED)
    assert not agree(cancel, 4.0, 2.0, Query("SELECT i AS c0, d AS c1 FROM t AS q", q.out))
    assert len(fuzz.ADDED) == counted


@pytest.mark.parametrize(
    "sql, lean, got",
    [
        ("SELECT i, MIN(d) AS lo, SUM(d) AS s FROM t GROUP BY i", (2, 1.5, 4.0), (2, -3.25, 4.0)),
        ("SELECT d, SUM(d) AS s FROM t GROUP BY d", (1.5, 1.5), (-3.25, 1.5)),
        ("SELECT AVG(i) AS a, SUM(d) AS s FROM t", (2.0, 4.0), (1.5, 4.0)),
        ("SELECT i, SUM(d) * 2 AS s FROM t GROUP BY i", (2, 4.0), (2, 2.0)),
        (
            "SELECT first(lo ORDER BY s, i) AS c0 FROM "
            "(SELECT i, MIN(d) AS lo, SUM(d) AS s FROM t GROUP BY i) AS q",
            (0.5,),
            (1.5,),
        ),
    ],
    ids=["minimum beside it", "key beside it", "integer mean", "computed from it", "picked by it"],
)
def test_only_a_sums_own_column_has_the_bound(monkeypatch, sql, lean, got):
    # The bound of a cancelling sum is larger than any other double of the row
    # (ruling 236, amendment G); so is a sum that may overflow part-way.
    choices = frozenset({"sum_order", "float_overflow", "nan_creation"})
    monkeypatch.setattr(fuzz, "open_choices", lambda _sql: choices)
    rows = [(2, None, d, None, None, None) for d in (-1.7e308, 1.7e308, 2.0, 2.0)]
    for own in (False, True):
        wrong = [got, tuple(math.inf if a != b else b for a, b in zip(lean, got, strict=True))]
        for engine_row in wrong:
            assert not fuzz.rows_agree("d", Query(sql, {}), {"t": rows}, [lean], [engine_row], own)


def test_a_sum_that_overflows_part_way_agrees_in_duckdbs_own_sql_only(monkeypatch):
    h, inf, nan = 1.7e308, math.inf, math.nan
    sql = "SELECT i AS c0, SUM(d) AS c1 FROM t AS q GROUP BY i"
    q = Query(sql, {"c0": fuzz.INT, "c1": fuzz.DOUBLE})
    monkeypatch.setattr(fuzz, "HELD", [])

    def agree(
        terms: list[float],
        lean: object,
        got: object,
        query: Query = q,
        own: bool = True,
        i: int = 2,
    ) -> bool:
        rows = [(2, None, d, None, None, None) for d in terms]
        return fuzz.rows_agree("d", query, {"t": rows}, [(2, lean)], [(i, got)], own_sql=own)

    part = [-h, -h, h]
    assert agree(part, -h, -inf) and agree([h, h, -inf], -inf, nan)
    assert [r["rule"] for r in fuzz.HELD] == ["overflow"] * 2
    # A written plan has its check, and the other cells compare as ever.
    assert not agree(part, -h, -inf, own=False)
    assert not agree(part, -h, -inf, i=3) and not agree(part, None, -inf)
    # The input cannot overflow, or the report leaves no sum open.
    assert not agree([1.0, 2.0], 3.0, inf) and not agree([1.0, inf], inf, nan)
    assert not agree(part, -h, -inf, Query("SELECT i AS c0, d AS c1 FROM t AS q", q.out))
    some = frozenset({"sum_order", "float_overflow"})
    monkeypatch.setattr(fuzz, "open_choices", lambda _sql: some)
    assert agree(part, -h, -inf) and not agree([h, h, -inf], -inf, nan)
    for missing in some:
        monkeypatch.setattr(fuzz, "open_choices", lambda _sql, m=missing: some - {m})
        assert not agree(part, -h, -inf)


def test_an_assumed_issue_does_not_cover_an_unrelated_raise():
    # The report assumes the `SUM` fits 64 bits: an assumption is no cover for
    # a raise, which `checked` ties to its own issue (#2162).
    s = fuzz.Session({"t": [(2**62, None, None, None, None, None)] * 3, "u": []})
    assert not fuzz.reports_runtime_error(s, "SELECT SUM(i) AS c0 FROM t", frozenset({"overflow"}))


def test_a_reported_issue_covers_only_a_raise_of_its_kind():
    # The report lists a division by zero only (`%` cannot overflow): that
    # explains DuckDB's or Lean's division error, not an overflow (#3731).
    s = fuzz.Session({"u": [(1, "a")]})
    sql = "SELECT (k % 0) AS c0 FROM u"
    assert fuzz.reports_runtime_error(s, sql, fuzz.duckdb_kinds(ValueError("Division by zero")))
    overflow = ValueError("Out of Range Error: Overflow in multiplication of INT64")
    assert not fuzz.reports_runtime_error(s, sql, fuzz.duckdb_kinds(overflow))
    assert not fuzz.reports_runtime_error(s, sql, fuzz.duckdb_kinds(ValueError("Parser Error")))


def test_integers_and_timestamps_compare_exactly():
    # #3731: one second, or one unit past 2**53, is a different value.
    assert not same_rows([(dt.datetime(2024, 1, 1),)], [(1704067201000000,)])
    assert same_rows([(dt.datetime(2024, 1, 1, 0, 0, 1),)], [(1704067201000000,)])
    assert not same_rows([(2**63 - 1,)], [(2**63 - 2,)])
    assert not same_rows([(10**15,)], [(10**15 + 1,)])
    assert same_rows([(2**63 - 1, 1), (2**63 - 2, 2)], [(2**63 - 2, 2), (2**63 - 1, 1)])
    assert same_rows([(1.0000001,)], [(1.0,)])


def test_a_tagged_raise_of_a_reported_assumption_is_not_a_finding():
    # A sum past 64 bits: the written plan's guard raises "integer overflow in
    # SUM", the report lists "SUM overflow" and Lean finds it on this data
    # (ruling 230, #2162). With a small sum nothing raises.
    q = Query("SELECT SUM(i) AS c0 FROM t AS q", {"c0": fuzz.INT})
    big = 2**62
    row = (big, None, None, None, None, None)
    engines = ("rows", "engines", "runtime")
    assert check(q, {"t": [row, row, row], "u": []}, engines) == []
    assert check(q, {"t": [(1, None, None, None, None, None)], "u": []}, engines) == []


def test_duckdbs_raise_on_a_broken_assumption_is_not_a_finding():
    # DuckDB's own SQL sums BIGINT as HUGEINT and raises casting the result
    # back: the report assumes the SUM fits 64 bits and the data breaks that,
    # so the raise is DuckDB's own, as a value there would be (#2162).
    q = Query("SELECT SUM(k) AS c0 FROM u AS q", {"c0": fuzz.INT})
    assert check(q, {"u": [(2**63 - 1, "a"), (3, "")]}, ("runtime",)) == []


def test_a_step_the_writer_refuses_is_not_a_finding():
    # The writer refuses a decimal rescale and names its issue (#27): outside
    # the model, as for the producer; the other oracles still run.
    cast = "CAST(1.25 AS DECIMAL(10, 2))"
    sql = f"SELECT COUNT(b) AS c0 FROM t AS q WHERE ({cast} IS DISTINCT FROM {cast})"
    q = Query(sql, {"c0": fuzz.INT})
    assert check(q, {"t": [(1, 2, 0.5, "a", True, None)], "u": []}) == []


def test_a_checked_sum_under_an_integer_avg_is_not_a_finding():
    # DuckDB's semantics lifts AVG of integers as an exact SUM and COUNT; the
    # written plans check the SUM's 64 bits, and the report of that plan, under
    # the same semantics, lists it (#4147). The reference's report, of a mean
    # of doubles, lists nothing.
    q = Query("SELECT AVG(i) AS c0 FROM t AS q", {"c0": fuzz.DOUBLE})
    row = (2**63 - 1, None, None, None, None, None)
    assert check(q, {"t": [row, row], "u": []}, ("rows", "engines")) == []


def test_a_typed_raise_stands_for_the_tag_of_its_kind():
    # Polars raises `SumOverflow`, of kind "SUM overflow" (#4147).
    assert tag_of("SUM overflow") == "integer overflow in SUM"
    assert tag_of("overflow") == "overflow"
    assert tag_of("cast out of range") == "CAST to"
    assert tag_of("no such kind") is None


def test_a_checked_double_sum_overflow_is_not_a_finding():
    # The written plans check the assumed "overflow to infinity" of a SUM of
    # doubles and raise, DuckDB by its tagged error, Polars by its typed one;
    # Lean finds the same issue on the data (#3730's pools reach it).
    q = Query("SELECT SUM(d) AS c0 FROM t AS q", {"c0": fuzz.DOUBLE})
    row = (1, None, 1.7e308, None, None, None)
    assert check(q, {"t": [row, row], "u": []}, ("rows", "engines")) == []


@pytest.mark.parametrize(
    ("sql", "out"),
    [
        # The report assumes that each of two sums fits, and one does not.
        ("SELECT AVG(i) AS c0, SUM(j) AS c1 FROM t AS q", {"c0": fuzz.DOUBLE, "c1": fuzz.INT}),
        # `--may-raise` names the doubles' overflow first, `--assumed` the sum's.
        (
            "SELECT SUM(d) AS c0, AVG(i) AS c1 FROM t AS q HAVING SUM(d) IS NOT NULL",
            {"c0": fuzz.DOUBLE, "c1": fuzz.DOUBLE},
        ),
    ],
)
def test_a_raise_of_a_kind_the_data_breaks_is_not_a_finding(monkeypatch, sql, out):
    # Ruling 236, amendment B: counted for the nightly's summary.
    monkeypatch.setattr(fuzz, "EXCUSED", [])
    rows = [(2**63 - 1, 1, d, None, None, None) for d in (1.7e308, 1.7e308, -1.7e308)]
    assert check(Query(sql, out), {"t": rows, "u": []}, ("rows", "engines")) == []
    # Polars may raise the doubles' overflow first, which `checked` excuses itself.
    assert ("tagged", "duckdb", sql) in fuzz.EXCUSED


def test_a_raise_the_data_or_the_report_does_not_explain_stays_a_finding():
    s = fuzz.Session({"t": [(1, 1, None, None, None, None)], "u": []})
    sql = "SELECT AVG(i) AS c0, SUM(j) AS c1 FROM t AS q"
    fits = s.written_with_data(s.plan(sql))
    listed = fuzz.listed_issues(sql)
    # The sums fit; and the report lists no issue of a cast's kind.
    assert not fuzz.breaks_its_kind("sverify: integer overflow in SUM: 1", listed, fits)
    assert not fuzz.breaks_its_kind("sverify: CAST to 32 bits", listed, fits)


@pytest.mark.parametrize(
    ("where", "i", "found"),
    [
        # The report lists the overflow of `i + i`.
        ("i = (i + i)", None, []),
        # The inferred precondition on `t.i` holds: Spark filters `u` by `k = -k` (#5151).
        ("i = (- i)", 1, ["rows:spark"]),
    ],
)
def test_an_engines_own_raise_is_a_finding_where_verify_predicts_none(
    monkeypatch, tmp_path, capsys, where, i, found
):
    class SparkError(ArithmeticError):
        def getCondition(self) -> str:  # noqa: N802 - PySpark's name
            return condition

    def overflow(*_a, **_k):
        raise SparkError("long overflow")

    condition = "ARITHMETIC_OVERFLOW"
    for kept_here in ("EXCUSED", "REPORT_ONLY", "HELD", "ADDED"):
        monkeypatch.setattr(fuzz, kept_here, [])
    monkeypatch.setattr(fuzz, "_run_plan", overflow)
    joined = "SELECT t.i, u.k FROM t JOIN u ON t.i = u.k"
    sql = f"SELECT COUNT(i) AS c0 FROM ({joined}) AS q WHERE {where}"
    q = Query(sql, {"c0": fuzz.INT})
    tables = {"t": [(i, None, None, None, None, None)], "u": [(2**63 - 1, None)]}

    def oracles() -> list[str]:
        return [f.oracle for f in check(q, tables, ("rows", "engines"), engines=("spark",))]

    assert oracles() == found
    # No row of the plan overflows, so the checker finds none: the query is kept.
    record = json.loads(json.dumps(fuzz.excused_record()))
    kept = record.pop("report only")
    assert record == {"tagged": 0, "on the data": 0, "guard": 0, "held": [], "added": 0}
    assert [k["engine"] for k in kept] == ([] if found else ["spark"])
    for k in kept:  # with its data, so that it can run again
        query, data = fuzz.case_of(k)
        assert query == q and data["t"] == tables["t"] and data["u"] == tables["u"]
        (tmp_path / "case.json").write_text(json.dumps(k))
        with pytest.raises(SystemExit) as again:  # on Spark, the engine it was kept for
            fuzz.main(["--replay", str(tmp_path / "case.json")])
        assert again.value.code == 0
        assert "spark raises, excused" in (said := capsys.readouterr().out)
        assert "long overflow" in said
    # An error class that the table does not hold explains nothing.
    condition = "INTERNAL_ERROR"
    assert oracles() == ["rows:spark"]


@pytest.mark.parametrize("engine", fuzz.ENGINES)
def test_a_plan_of_the_fuzz_has_no_check_that_a_route_keeps(monkeypatch, engine):
    """Ruling 236's amendment H explains a raise of a check that a route keeps though the plan is
    proved (`Route.kept_checks`): of an operation's overflow to infinity. The fuzz runs plans as
    `Report.run` does under DuckDB's semantics, `finite="aggregates"`, which writes no such check,
    so it has no such rule. Under the portable semantics the check is there, and it needs one."""
    kept = "SELECT AVG(CASE WHEN d BETWEEN 0 AND 1e290 THEN d ELSE 0.0 END) * 1e18 AS c0 FROM t"
    route = routes.choose(verify(kept, tables=fuzz.SCHEMAS, counterexamples=0), "duckdb")
    assert route.kept_checks == tuple(route_line(INFINITE, op) for op in ("multiply", "avg"))
    q = Query("SELECT d * 1e18 AS c0 FROM t", {"c0": fuzz.DOUBLE})
    tables = {"t": [(None, None, 1e300, None, None, None)], "u": []}
    assert check(q, tables, ("rows", "engines"), engines=(engine,)) == []
    monkeypatch.setattr(fuzz, "_finite", lambda _portable: True)
    [found] = check(q, tables, ("rows", "engines"), engines=(engine,))
    assert found.oracle == f"rows:{engine}" and "infinity" in found.detail


def test_an_error_class_outside_the_table_is_a_finding(monkeypatch):
    """Also where the data breaks a precondition that names no issue, which
    explains an error of any kind."""

    class SparkError(ArithmeticError):
        def getCondition(self) -> str:  # noqa: N802 - PySpark's name
            return condition

    def fails(*_a, **_k):
        raise SparkError("no")

    need = SimpleNamespace(table="t", sql="i < 0", issue=None)
    monkeypatch.setattr(fuzz, "report_of", lambda _sql: SimpleNamespace(errors=[], needs=[need]))
    monkeypatch.setattr(fuzz, "EXCUSED", [])
    monkeypatch.setattr(fuzz, "REPORT_ONLY", [])
    monkeypatch.setattr(fuzz, "_run_plan", fails)
    q = Query("SELECT i AS c0 FROM t", {"c0": fuzz.INT})
    tables = {"t": [(1, None, None, None, None, None)]}

    def oracles() -> list[str]:
        return [f.oracle for f in check(q, tables, ("rows", "engines"), engines=("spark",))]

    condition = "ARITHMETIC_OVERFLOW"
    assert oracles() == []
    condition = "INTERNAL_ERROR"
    assert oracles() == ["rows:spark"]


def test_infinity_is_a_value_under_duckdbs_semantics():
    # The plans run with the checks `Report.run` writes under the fuzz's
    # semantics: DuckDB's gives `±∞` for `d + d`, and the report assumes nothing.
    q = Query("SELECT DISTINCT (d + d) AS c0 FROM t AS q ORDER BY c0", {"c0": fuzz.DOUBLE}, True)
    rows = [(1, None, d, None, None, None) for d in (1.7e308, -1.7e308, 1.5, None)]
    assert check(q, {"t": rows, "u": []}, ("rows", "engines")) == []


def test_a_finding_that_does_not_come_again_is_kept_and_the_search_goes_on(monkeypatch):
    # An engine's transient error: Hypothesis raises `FlakyFailure` where a second run
    # of the case passes, which ended a nightly batch with all it had found.
    seen = []

    def once(case, engines=()):
        seen.append(case)
        q, tables = case[0], case[1]
        found = Finding("rows:spark", q.sql, dict(tables), "spark raises")
        return [found] if len(seen) == 1 else []

    monkeypatch.setattr(fuzz, "_findings", once)
    # A clock that moves on by 1 s each time the search reads it: two rounds on any machine.
    clock = itertools.count()
    monkeypatch.setattr(fuzz, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    (f,) = fuzz.search(3, contracts=False)
    assert f.oracle == "flaky:rows:spark" and f.detail == "spark raises"
    assert f.case is seen[0] and len(seen) > 200


def test_a_tlp_predicate_that_raises_is_not_a_finding():
    # The partition `WHERE (k // k) = 1` raises on k = 0 where the whole query
    # doesn't: no partition to compare, and no harness error (the first
    # nightly run's four `core:harness` signatures).
    base = "SELECT * FROM u AS q"
    q = Query(
        "SELECT TRUE AS c0 FROM u AS q", {"c0": fuzz.BOOL}, base=base, tlp_pred="(k // k) = 1"
    )
    assert fuzz._findings((q, {"t": [], "u": [(0, "a")]})) == []


T_ROW = (1, 2, 0.5, "a", True, None)


def finding(sql: str, oracle: str, tables: dict) -> list[Finding]:
    return check(Query(sql, {}), tables, oracles=(oracle,), refusals=True)


@pytest.mark.parametrize("value", ["1.5::DOUBLE", "-2.0::DOUBLE", "0.25::DOUBLE"])
def test_written_bare_double_literal(value):
    """#96: a bare double is written as an `fp64` literal, not its code. (In
    DuckDB's SQL, `1.5` alone is a DECIMAL.)"""
    assert not finding(f"SELECT {value} AS c0 FROM t AS q", "engines", {"t": [T_ROW]})


@pytest.mark.parametrize(
    "value",
    [
        "0.0::DOUBLE",
        "CAST(NULL AS DOUBLE)",
        "- CAST(NULL AS DOUBLE)",
        "TIMESTAMP '2024-01-01 00:00:00'",
        "CAST(NULL AS TIMESTAMP)",
        "DATE '2024-01-01'",
        "CAST(NULL AS BOOLEAN)",
        "CAST(NULL AS VARCHAR)",
        "CASE WHEN b THEN 0.0::DOUBLE ELSE 1.5::DOUBLE END",
        "CASE WHEN b THEN TIMESTAMP '2024-01-01 00:00:00' ELSE TIMESTAMP '2024-01-02 00:00:00' END",
    ],
)
def test_written_projected_literal(value):
    """#96: a projected literal has the type its source plan declares. The
    model has `0.0` as code 0, a timestamp as microseconds and a typed NULL
    as NULL; the engines check the values and the column types."""
    assert not finding(f"SELECT {value} AS c0 FROM t AS q", "engines", {"t": [T_ROW]})


_REFERENCE_TYPES = [
    # #4149: an integer literal, INTEGER in DuckDB's SQL and the lift alike.
    ("SELECT 0 AS c0 FROM u AS q", {"u": [(1, "a")]}),
    ("SELECT DISTINCT 0 AS c0 FROM u AS q", {"u": [(1, "a")]}),
    # #4148: a decimal SUM, DECIMAL(38, 2) in DuckDB's SQL and the reference's
    # DECIMAL(20, 2) in `Report.output`.
    ("SELECT SUM(CAST(i AS DECIMAL(10, 2))) AS c0 FROM t AS q", {"t": [T_ROW]}),
]


@pytest.mark.parametrize(("sql", "tables"), _REFERENCE_TYPES)
def test_a_run_has_the_types_its_report_declares(sql, tables):
    """#4148, #4149: the written plan's result has `Report.output`'s types, the
    reference's (ruling 452), and the lift declares DuckDB's SQL's own."""
    assert not check(Query(sql, {}), tables, oracles=("rows", "engines"), refusals=True)


def test_the_types_oracle_finds_a_run_without_the_declared_widths(monkeypatch):
    """A run that keeps the written plan's 64-bit integer, which `Report.run`
    narrows to the declared INTEGER, is a `types` finding."""
    monkeypatch.setattr(fuzz.Report, "_declared_widths", lambda _self, out: out)
    found = finding("SELECT 0 AS c0 FROM u AS q", "engines", {"u": [(1, "a")]})
    assert {f.oracle for f in found} == {f"types:{e}" for e in fuzz.ENGINES}


def test_the_lift_types_oracle_finds_a_lift_off_duckdbs_types(monkeypatch):
    """A lift that declared another type than DuckDB's SQL gives is a
    `types:lift` finding."""
    real = fuzz.lifted
    wrong = ibis.schema({"c0": "int64"})
    monkeypatch.setattr(
        fuzz, "lifted", lambda sql, schemas: dataclasses.replace(real(sql, schemas), schema=wrong)
    )
    found = finding("SELECT 0 AS c0 FROM u AS q", "rows", {"u": [(1, "a")]})
    assert [f.oracle for f in found] == ["types:lift"]


def test_written_projected_literal_read_by_a_filter():
    """#96: the declared kind carries through to the relation reading it."""
    sql = "SELECT c0 FROM (SELECT 0.0::DOUBLE AS c0 FROM t) AS q WHERE c0 = 0.0::DOUBLE"
    assert not finding(sql, "engines", {"t": [T_ROW]})


def test_written_typed_null():
    """#96: a NULL under NOT is written as a boolean NULL."""
    assert not finding(
        "SELECT NOT CAST(NULL AS BOOLEAN) AS c0 FROM t AS q", "engines", {"t": [T_ROW]}
    )


@pytest.mark.parametrize("neg", ["- ", "- (- (- (- "])
@pytest.mark.parametrize("cast", ["DOUBLE", "BOOLEAN", "BIGINT"])
def test_written_typed_null_beside_a_bound_projection(cast, neg):
    """#2102: a projection the writer rewrites to bind a nested call (`-(d + d)`) keeps the
    declared type of a typed NULL beside it."""
    close = ")" * (neg.count("(") + 1)
    sql = f"SELECT ({neg}(d + d){close} AS c0, CAST(NULL AS {cast}) AS c1 FROM t AS q"
    assert not finding(sql, "engines", {"t": [T_ROW]})


#: The nightly fuzz's shapes of #2764: the source plan projects `(- d)` on its
#: own, and the writer binds `(d + d)` in a projection between that one and
#: the typed NULL's.
_NULL_OVER_TWO_PROJECTIONS = [
    "SELECT DISTINCT b AS c0, CAST(NULL AS BOOLEAN) AS c1, ((- d) + (d + d)) AS c2 FROM t AS q",
    "SELECT DISTINCT b AS c0, CAST(NULL AS DOUBLE) AS c1, ((- d) + (d + d)) AS c2 FROM t AS q"
    " ORDER BY c0, c1, c2",
    "SELECT DISTINCT CAST(NULL AS DOUBLE) AS c0, ((- d) + (d + d)) AS c1 FROM t AS q"
    " ORDER BY c0, c1",
    "SELECT CAST(NULL AS DOUBLE) AS c0, (abs(d) + (d + d)) AS c1 FROM t AS q",
    "SELECT CAST(NULL AS BIGINT) AS c0, ((d * 2) + (d + d)) AS c1 FROM t AS q",
]


@pytest.mark.parametrize("engine", fuzz.ENGINES)
@pytest.mark.parametrize("rows", [[], [T_ROW]], ids=["empty", "row"])
@pytest.mark.parametrize("sql", _NULL_OVER_TWO_PROJECTIONS)
def test_written_typed_null_above_two_projections(sql, rows, engine):
    """#2764: a typed NULL keeps its declared type where the writer binds a
    nested call in a projection between the NULL's and one of the source
    plan's own: the declared kinds are looked up at each level of unbinding."""
    found = finding(sql, "engines", {"t": rows})
    assert not [f for f in found if f.oracle.endswith(f":{engine}")]


def test_written_not_null_condition_takes_the_else_branch():
    """#2103: `NOT NULL` is NULL, not TRUE, so a CASE on it takes ELSE."""
    for sql in (
        "SELECT CASE WHEN (NOT CAST(NULL AS BOOLEAN)) THEN TRUE ELSE FALSE END AS c0 FROM t AS q",
        "SELECT CASE WHEN (NOT CAST(NULL AS BOOLEAN)) THEN i ELSE 0 END AS c0 FROM t AS q",
    ):
        assert not finding(sql, "engines", {"t": [T_ROW]})


@pytest.mark.parametrize("fn", ["upper", "lower"])
def test_written_string_null(fn):
    """#96: a NULL under a string function is written as a string NULL."""
    sql = f"SELECT {fn}(CAST(NULL AS VARCHAR)) AS c0 FROM t AS q"
    assert not finding(sql, "engines", {"t": [T_ROW]})


def test_written_string_null_under_length():
    """#96: `length`'s NULL argument is a string NULL, so every engine runs
    the plan. (DataFusion's SQL gives an `int32` result, the plan `int64`.)"""
    sql = "SELECT length(CAST(NULL AS VARCHAR)) AS c0 FROM t AS q"
    found = finding(sql, "engines", {"t": [T_ROW]})
    assert not [f for f in found if f.oracle.startswith("rows:")]


def test_written_timestamp_literal_in_case():
    sql = (
        "SELECT CASE WHEN b THEN CASE WHEN b THEN TIMESTAMP '2024-01-01 00:00:00' "
        "ELSE TIMESTAMP '2024-01-01 00:00:00' END ELSE ts END AS c0 FROM t AS q"
    )
    assert not finding(sql, "engines", {"t": [T_ROW]})


def test_smallest_bigint_is_printed_as_an_integer():
    row = (None, -(2**63), None, None, None, None)
    assert not finding("SELECT MIN(j) AS c0 FROM t AS q", "rows", {"t": [row]})


def test_double_literal_arithmetic():
    assert not finding("SELECT 3.0 / 2.0 AS c0 FROM t AS q", "rows", {"t": [T_ROW]})


def test_double_literal_arithmetic_proofs():
    q = Query("SELECT 1.5 * 2.0 AS c0 FROM t AS q", {"c0": fuzz.DOUBLE})
    assert not check_contract(q, {"t": [T_ROW]}, None, "c0 <> 3.0")


def test_join_condition_over_one_side():
    """#98: the written plan moves `t.i = t.j` out of the join's keys."""
    sql = "SELECT COUNT(*) AS c0 FROM t JOIN u ON t.i = u.k AND t.i = t.j"
    assert not finding(sql, "engines", {"t": [T_ROW], "u": [(1, "x")]})


def test_limit_on_the_engines():
    """#109: Lean writes `FetchRel.countExpr`, which the engines read."""
    assert not finding("SELECT i AS c0 FROM t AS q ORDER BY c0 LIMIT 1", "engines", {"t": [T_ROW]})


def test_full_join_on_the_engines():
    """#96: a FULL JOIN's NULL padding takes the other branch's types."""
    sql = "SELECT COUNT(i) AS c0 FROM (SELECT t.i, u.k FROM t FULL JOIN u ON t.i = u.k) AS q"
    assert not finding(sql, "engines", {"t": [T_ROW], "u": [(2, "x")]})


def test_null_divided_by_zero_on_duckdb():
    """#111: `NULL / 0` is NULL; the DuckDB guard raises only on a number."""
    row = (0, None, None, None, None, None)
    assert not finding("SELECT j / i AS c0 FROM t AS q", "engines", {"t": [row]})


def test_boolean_ordering():
    row = (1, 2, 0.5, "a", False, None)
    assert not finding("SELECT (b <= b) AS c0 FROM t AS q", "rows", {"t": [row]})


def test_findings_print_a_reproduction():
    f = Finding("rows", "SELECT 1", {"t": [(1,)], "u": []}, "Lean: [] DataFusion: [(1,)]")
    assert str(f) == "[rows] SELECT 1\n  t: [(1,)]\nLean: [] DataFusion: [(1,)]"


def test_a_replay_runs_on_the_engines_the_finding_was_recorded_with(monkeypatch):
    q = Query("SELECT i AS c0 FROM t AS q", {"c0": fuzz.INT})
    f = Finding("rows", q.sql, {"t": []}, "detail", case=(q, {"t": [], "u": []}))
    record = fuzz.to_json(f, seed=5, engines=("spark",))
    assert record["engines"] == ["spark"]
    seen = []
    monkeypatch.setattr(fuzz, "_findings", lambda case, engines: seen.append(engines) or [])
    fuzz.replay(record)
    fuzz.replay(record, ("polars",))
    assert seen == [("spark",), ("polars",)]


def test_a_duckdb_fuzz_ledger_holds_the_checker_memory_cases():
    from sverify_dev import duckdb_fuzz

    memory = {"sql": "SELECT 1", "detail": "memory cap", "plan": "{}"}
    duckdb_fuzz.MEMORY[:] = [memory]
    duckdb_fuzz.AGREE[:] = [7, 3]
    try:
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            path = duckdb_fuzz.write("eval_order", "x", [], 10, Path(tmp))
            ledger = json.loads(path.read_text())
    finally:
        duckdb_fuzz.MEMORY.clear()
    assert ledger["summary"]["agree"] == 7 and ledger["summary"]["disagree"] == 3
    assert [r["cls"] for r in ledger["results"]] == ["checker_memory"]
