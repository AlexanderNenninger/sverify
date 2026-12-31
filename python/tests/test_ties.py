"""Tie order (D24, #679): the reference leaves `tie_order` and `tie_pick`
open, and a rerun that must reproduce the result needs them closed.

Under the reference a plan whose ties stay open is proved for every order
and runs natively; under a rerun requirement (`reproducible=sv.equivalent()`, a
sink's `reproducible=`) it is refused, and the refusal names each place.
`lean_choices` lists the values every order allows, and `allows_rows`
accepts an engine's rows when they are one of them."""

from __future__ import annotations

import json
import math
import struct
from typing import Any

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify import routes
from sverify._lean_eval import allows_rows, inline_tables, lean_choices
from sverify.engine import connect, run_plan
from sverify.engines import PLUGIN_API, EnginePlugin
from sverify.ibis_substrait import to_substrait_json
from sverify.observation import PLAN_BOUND
from sverify.routes import RouteError

T = ibis.table({"k": "int64", "x": "int64", "s": "string", "o": "int64"}, name="t")
_ON_ENGINES = ["duckdb", "polars", pytest.param("spark", marks=pytest.mark.backend("spark"))]
#: Two rows of group 1 tie at o = 2, the largest.
ROWS = [(1, 10, "a", 1), (1, 20, "b", 2), (1, 30, "c", 2), (2, 40, "d", 5)]


def choices(expr: ibis.Table) -> list[list[tuple]] | None:
    plan = json.loads(to_substrait_json(expr))
    return lean_choices(json.dumps(inline_tables(plan, {"t": ROWS})))


def test_a_pick_over_ties_allows_each_tied_row() -> None:
    expr = T.group_by("k").aggregate(last=T.x.argmax(T.o))
    got = choices(expr)
    assert got is not None
    assert sorted(got, key=lambda r: r[0][1]) == [
        [("v", 1), ("any", [20, 30])],
        [("v", 2), ("v", 40)],
    ]
    assert allows_rows([(1, 20), (2, 40)], got)
    assert allows_rows([(2, 40), (1, 30)], got)
    assert not allows_rows([(1, 10), (2, 40)], got)
    assert not allows_rows([(1, 20)], got)


def test_a_near_tie_matches_as_relation_near_does() -> None:
    """#929 step 6: two rows tie on the exact column `s` order, and their
    doubles swap order under a perturbation within the tolerance. Sorting
    both results and comparing row by row pairs "a" with "b"; the matching,
    `Relation.Near`'s (the near-tie example in `Lipschitz.lean`), pairs each
    row with its own."""
    want = [[("v", 1.0 + 2e-9), ("v", "a")], [("v", 1.0), ("v", "b")]]
    got = [(1.0, "a"), (1.0 + 2e-9, "b")]

    def near(a: object, b: object) -> bool:
        if isinstance(a, float) and isinstance(b, float):
            return abs(a - b) <= 4e-9
        return a == b

    assert allows_rows(got, want, near)
    pairs = zip(sorted(got), sorted((r[0][1], r[1][1]) for r in want), strict=True)
    assert not all(near(a, b) and s == t for (a, s), (b, t) in pairs)
    assert not allows_rows(got, want)  # exactly, the doubles differ
    assert not allows_rows([(1.0, "a"), (1.0, "a")], want, near)


def test_the_index_on_fixed_columns_keeps_every_answer() -> None:
    """`allows_rows` looks only at the choice rows that agree on the columns
    every choice row fixes: the same answers as trying every pair."""
    import itertools

    want = [[("v", 1), ("any", [10, 20])], [("v", 1), ("v", 30)], [("v", 2), ("v", None)]]
    values = [(1, 10), (1, 20), (1, 30), (2, None), (2, 10), (1, None)]
    for got in itertools.permutations(values, 3):
        slow = allows_rows(got, want, lambda a, b: a == b)
        assert allows_rows(got, want) == slow
    assert allows_rows([(1, [1]), (2, [2])], [[("v", 1), ("v", [1])], [("v", 2), ("v", [2])]])


def test_an_unordered_string_agg_allows_every_order() -> None:
    expr = T.group_by("k").aggregate(s=T.s.group_concat(","))
    got = choices(expr)
    assert got is not None
    for joined in ("a,b,c", "c,a,b", "b,c,a"):
        assert allows_rows([(1, joined), (2, "d")], got)
    assert not allows_rows([(1, "a,b"), (2, "d")], got)
    assert not allows_rows([(1, "a,a,c"), (2, "d")], got)


def test_an_ordered_string_agg_allows_the_ties_in_any_order() -> None:
    expr = T.group_by("k").aggregate(s=T.s.group_concat(",", order_by=T.o))
    got = choices(expr)
    assert got is not None
    assert allows_rows([(1, "a,b,c"), (2, "d")], got)
    assert allows_rows([(1, "a,c,b"), (2, "d")], got)
    assert not allows_rows([(1, "b,a,c"), (2, "d")], got)


def test_no_ties_leave_one_result() -> None:
    expr = T.group_by("k").aggregate(first=T.x.argmin(T.x))
    got = choices(expr)
    assert got is not None and all(c[0] == "v" for row in got for c in row)


def test_ties_in_a_window_are_not_listed() -> None:
    w = ibis.window(group_by="k", order_by="o")
    assert choices(T.mutate(rn=ibis.row_number().over(w))) is None


def test_duckdbs_own_pick_is_allowed() -> None:
    """DuckDB's own `arg_max` over the ties is one the reference allows."""
    expr = T.group_by("k").aggregate(last=T.x.argmax(T.o))
    got = choices(expr)
    assert got is not None
    con = connect()
    con.create("t", T.schema(), ROWS)
    native = con._ibis.con.sql(ibis.to_sql(expr, dialect="duckdb")).to_arrow_table()
    assert allows_rows([tuple(r.values()) for r in native.to_pylist()], got)
    written = run_plan(con, to_substrait_json(expr), "duckdb")
    assert allows_rows([tuple(r.values()) for r in written.to_pylist()], got)


# -- Both profiles -----------------------------------------------------------

W = ibis.window(group_by="k", order_by="o")
RANKED = T.mutate(rn=ibis.row_number().over(W))


def test_the_reference_proves_every_order_and_runs_natively() -> None:
    report = sv.verify(RANKED, ensures=[_.rn >= 0])
    assert report.verdict == sv.Verdict.PROVED and not report.deterministic
    r = routes.choose(report, "duckdb")
    assert not r.refused
    assert any("ties stay open:" in w for w in r.warnings)


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_rerun_requirement_refuses_open_ties_and_names_the_place(engine) -> None:
    report = sv.verify(RANKED, ensures=[_.rn >= 0])
    r = routes.choose(report, engine, reproducible=sv.equivalent())
    assert r.refused
    assert "the window at relation" in r.why
    assert "ROW_NUMBER() over rows that tie in PARTITION BY [$0] ORDER BY [$3]" in r.why
    assert "sv.unique('k', 'o')" in r.why


def test_a_rerun_requirement_takes_a_total_order() -> None:
    report = sv.verify(RANKED, requires={"t": [sv.unique("k", "o")]}, ensures=[_.rn >= 0])
    assert report.deterministic and report._tie_places == []
    assert not routes.choose(report, "duckdb", reproducible=sv.equivalent()).refused


def test_an_ordered_aggregate_is_named_too() -> None:
    report = sv.verify(T.group_by("k").aggregate(last=T.x.argmax(T.o)))
    assert [p.op for p in report._tie_places] == ["aggregate"]
    r = routes.choose(report, "duckdb", reproducible=sv.equivalent())
    assert r.refused and "the aggregate at relation" in r.why


def test_a_sink_that_must_reproduce_refuses_open_ties() -> None:
    con = connect()
    con.create("t", T.schema(), ROWS)
    report = sv.verify(RANKED, ensures=[_.rn >= 0])
    with pytest.raises(RouteError, match="the plan leaves open the window"):
        report.run(con, "duckdb", reproducible=sv.equivalent())
    assert report.run(con, "duckdb").num_rows == len(ROWS)


# -- Tie-free ranks and keys through joins (the API critique, #686) ----------


@pytest.mark.parametrize(
    "fn", [ibis.rank, ibis.dense_rank, ibis.percent_rank, ibis.cume_dist], ids=lambda f: f.__name__
)
def test_ranks_over_the_window_order_are_tie_free(fn) -> None:
    """Tied rows get the same rank whatever their arrangement (`window_tieFree`),
    so the result is determined without a key; `ROW_NUMBER` is not."""
    ranked = T.mutate(r=fn().over(ibis.window(group_by="k", order_by="o")))
    report = sv.verify(ranked)
    assert report.deterministic and report._tie_places == []
    assert not routes.choose(report, "duckdb", reproducible=sv.equivalent()).refused
    numbered = T.mutate(r=ibis.row_number().over(ibis.window(group_by="k", order_by="o")))
    assert not sv.verify(numbered).deterministic


SQL_TABLES = {
    "orders": ibis.table({"customer_id": "int64", "amount": "float64"}, name="orders"),
    "customers": ibis.table({"customer_id": "int64", "name": "string"}, name="customers"),
}
SQL_REQUIRES = {
    "orders": ["customer_id IS NOT NULL"],
    "customers": ["customer_id IS NOT NULL", sv.unique("customer_id")],
}


@pytest.mark.parametrize("side", ["p", "c"])
def test_a_key_is_seen_through_the_columns_a_join_equates(side) -> None:
    """`p.customer_id = c.customer_id`: a key on either column is a key on the
    other (`KeyOn.eqVariants`)."""
    q = (
        f"SELECT {side}.customer_id, c.name FROM (SELECT customer_id, count(*) n FROM orders "
        "GROUP BY customer_id) p JOIN customers c ON c.customer_id = p.customer_id"
    )
    report = sv.verify(
        q, tables=SQL_TABLES, requires=SQL_REQUIRES, ensures=[sv.unique("customer_id")]
    )
    assert report.verdict == sv.Verdict.PROVED, str(report)


def test_a_key_through_a_join_breaks_the_ties_of_a_window() -> None:
    """The critique's mart: ROW_NUMBER over revenue, ties broken by the
    dimension's customer_id, is determined once the key is seen through the
    join."""
    q = """
    SELECT c.customer_id, p.revenue,
           row_number() OVER (ORDER BY p.revenue DESC, c.customer_id) AS rn
    FROM (SELECT customer_id, sum(amount) AS revenue FROM orders GROUP BY customer_id) p
    JOIN customers c ON c.customer_id = p.customer_id
    """
    report = sv.verify(q, tables=SQL_TABLES, requires=SQL_REQUIRES, ensures=["rn >= 1"])
    # No ties left; the double SUM's zero is open at the exact level only (ruling 411).
    assert report.deterministic and report._tie_free
    assert [t.kind for t in report._tie_places] == ["zero"]


def _checker_reports(monkeypatch):
    """The checker's raw `--contract` reports while `sv.verify` runs."""
    import sverify.contracts as contracts

    seen: list[dict] = []
    run = contracts.run_checker

    def spy(flags, stdin):
        code, out, err = run(flags, stdin)
        if flags == ("--contract",) and code == 0:
            seen.append(json.loads(out))
        return code, out, err

    monkeypatch.setattr(contracts, "run_checker", spy)
    return seen


_T = ibis.table({"k": "int64", "x": "float64", "n": "int64"}, name="t")


@pytest.mark.parametrize(
    "expr",
    [_T.group_by("k").aggregate(m=_T.x.max()), _T.group_by("x").aggregate(c=_T.k.count())],
    ids=["max of doubles", "group by a double"],
)
def test_a_class_pick_is_determined_up_to_the_class(monkeypatch, expr):
    """D48: a place that only picks a member of a class (`-0.0` or `0.0`, a
    NaN) leaves the result determined up to the class, though not exactly."""
    seen = _checker_reports(monkeypatch)
    sv.verify(expr)
    (out,) = seen
    assert not out["deterministic"]
    assert out["class_determined"]
    assert [p["kind"] for p in out["tie_places"]] == ["class"]
    assert out["class_places"] == []


def test_atan2_of_a_picked_double_is_not_determined_up_to_the_class(monkeypatch):
    """An expression over a picked double drops the class level, and the report
    names it: the level reads a bare column or literal only (`Expr.classCongr`).
    `atan2(±0.0, 1)` is `±0.0`, one class, yet it is named; `atan2(±0.0, -1)`,
    which tells the members apart, raises in the reference (D76)."""
    seen = _checker_reports(monkeypatch)
    mins = _T.group_by("k").aggregate(m=_T.x.min())
    sv.verify(mins.mutate(a=mins.m.atan2(1.0)))
    (out,) = seen
    assert not out["class_determined"]
    (place,) = out["class_places"]
    assert "ATAN2" in place["what"] and "picked from a class" in place["what"]


def test_a_cast_of_a_picked_double_to_a_string_is_refused():
    """D48 §2.5's second counterexample, `CAST(MIN(x) AS VARCHAR)`, tells
    `-0.0` from `0.0` with a string result. The reference refuses every cast
    of a double to a string, so no plan reaches the class level with one;
    were the cast admitted, its expression is not a bare column, and
    `Expr.classCongr` would name it as `atan2`'s is named above."""
    from sverify.errors import UnsupportedError

    mins = _T.group_by("k").aggregate(m=_T.x.min())
    with pytest.raises(UnsupportedError, match="unsupported cast from .*float to .*str"):
        sv.verify(mins.mutate(s=mins.m.cast("string")))


#: A pick, the suggested tie-down over it (ruling 301), and each operator above
#: the tied-down column one CTE down (#2785); the right input of a join is
#: integer keys, determined exactly.
_PICKED = "(SELECT k, MIN(x) AS m FROM t GROUP BY k)"
_TIE = "CASE WHEN m = 0.0 THEN 0.0 WHEN isnan(m) THEN CAST('NaN' AS DOUBLE) ELSE m END"
_KEYS = "(SELECT DISTINCT k AS k2 FROM t) AS u"
_ABOVE = {
    "project": "SELECT s.k, s.m FROM {s}",
    "cross": "SELECT s.k, s.m, u.k2 FROM {s} CROSS JOIN " + _KEYS,
    "inner": "SELECT s.k, s.m FROM {s} JOIN " + _KEYS + " ON s.k = u.k2",
    "left": "SELECT s.k, s.m, u.k2 FROM {s} LEFT JOIN " + _KEYS + " ON s.k = u.k2",
    "semi": "SELECT s.k, s.m FROM {s} WHERE s.k IN (SELECT k FROM t)",
    "anti": "SELECT s.k, s.m FROM {s} WHERE NOT EXISTS "
    "(SELECT 1 FROM t AS t2 WHERE t2.k = s.k + 1)",
}


def test_the_suggested_tie_down_makes_a_pick_exact():
    """Ruling 301: the report names each class pick with the projection that fixes
    its member, and that projection, written as the report gives it over the
    picked column, makes the plan determined exactly; without its NaN test it
    does not. (The zero-only form is class-congruent too, but `Expr.classCongr`
    does not yet admit a `CASE`, so its class level is not asserted here.)"""
    import re

    picks = sv.verify(_T.group_by("k").aggregate(m=_T.x.min()))
    (place,) = [p for p in picks._tie_places if p.kind == "class"]
    suggestion = place.what.split("fixes the member: ")[1].split(", with c")[0]
    tie = re.sub(r"\bc\b", "m", suggestion)
    picked = f"{_PICKED} AS s"
    tied = sv.verify(f"SELECT k, {tie} AS m FROM {picked}", tables={"t": _T}, on_inferred="off")
    assert tied._exact and tied._tie_places == []
    zero_only = sv.verify(
        f"SELECT k, CASE WHEN m = 0.0 THEN 0.0 ELSE m END AS m FROM {picked}",
        tables={"t": _T},
        on_inferred="off",
    )
    assert not zero_only._exact


@pytest.mark.parametrize("op", sorted(_ABOVE))
def test_a_tied_down_pick_is_determined_and_reruns(op):
    """Ruling 301: above a tie-down the pick's member is fixed, through a projection
    or a join whose condition no open member can change (#2785). The plan is then
    determined exactly, names no class place and no longer depends on `agg.order`'s
    `zero_sign`, and a rerun that reads the members (`zeros="exact"`) is not refused
    for the pick on any engine; without the tie-down it is refused. A projection
    of the bare pick is determined up to the class; a join over it is not, since
    the class level reads a join only where its inputs are determined exactly
    (`Rel.detClass`)."""
    tied_s = f"(SELECT k, {_TIE} AS m FROM {_PICKED} AS p) AS s"
    bare_s = f"(SELECT k, m FROM {_PICKED} AS p) AS s"
    tied = sv.verify(_ABOVE[op].format(s=tied_s), tables={"t": _T}, on_inferred="off")
    bare = sv.verify(_ABOVE[op].format(s=bare_s), tables={"t": _T}, on_inferred="off")
    assert tied.deterministic and tied._exact and tied._class_places == []
    assert bare.deterministic == (op == "project") and not bare._exact

    def zero_sign(report) -> bool:
        return any(
            d.get("group") == "agg.order" and d["option"] == "zero_sign"
            for d in report._depends or []
        )

    assert zero_sign(bare) and not zero_sign(tied)

    def refusals(report, engine: str) -> list[str]:
        return routes.reproducibility(report, engine, sv.equivalent(zeros="exact"))[0]

    for engine in ("duckdb", "polars", "spark"):
        assert refusals(bare, engine), (op, engine)
        picks = [p for p in refusals(tied, engine) if "zero_sign" in p or "class of doubles" in p]
        assert not picks, (op, engine)


def test_a_double_key_says_a_tie_down_goes_above_the_aggregate():
    """A tie-down below an aggregate is not carried through its keys (#2949), and the
    report's suggestion at a key says so."""
    keyed = sv.verify(_T.group_by("x").aggregate(c=_T.k.count()))
    (place,) = [p for p in keyed._tie_places if p.kind == "class"]
    assert "GROUP BY" in place.what and "not carried through its keys" in place.what


def test_an_open_tie_is_open_at_both_levels(monkeypatch):
    seen = _checker_reports(monkeypatch)
    sv.verify(_T.group_by("k").aggregate(f=_T.x.first()))
    (out,) = seen
    assert not out["deterministic"] and not out["class_determined"]
    assert [p["kind"] for p in out["tie_places"]] == ["tie"]


# -- D48 in Python: `Report.deterministic` is the class level -----------------


def test_the_report_reads_the_class_level():
    """`Report.deterministic` is the class level; the exact level stays the
    writers' (`_exact`)."""
    picks = sv.verify(_T.group_by("k").aggregate(m=_T.x.max()))
    assert picks.deterministic and not picks._exact
    assert [p.kind for p in picks._tie_places] == ["class"] and picks._class_places == []
    mins = _T.group_by("k").aggregate(m=_T.x.min())
    reads = sv.verify(mins.mutate(a=mins.m.atan2(-1.0)))
    assert not reads.deterministic
    assert any("picked from a class" in p.what for p in reads._class_places)
    tie = sv.verify(_T.group_by("k").aggregate(f=_T.x.first()))
    assert not tie.deterministic and not tie._exact


def test_a_report_read_back_keeps_both_levels():
    report = sv.verify(_T.group_by("x").aggregate(c=_T.k.count()))
    again = sv.Report.from_json(report.to_json())
    assert (again.deterministic, again._exact) == (True, False)
    assert again._tie_places == report._tie_places


@pytest.mark.parametrize(
    "expr",
    [_T.group_by("k").aggregate(m=_T.x.max()), _T.group_by("x").aggregate(c=_T.k.count())],
    ids=["max of doubles", "group by a double"],
)
def test_a_class_pick_reruns_under_the_default_and_not_under_exact_zeros(expr):
    """D48: the default observation reads one zero and one NaN, so a rerun
    that picks another member reproduces the result; an observation that
    reads the members refuses the pick, names it and gives the two ways out. A
    rerun at `zeros="exact"` is refused there too: the engines' picks among equal
    zeros vary from run to run (ruling 301)."""
    report = sv.verify(expr)
    for q in (sv.equivalent(floats="plan", zeros="canon"), sv.equivalent(zeros="canon")):
        assert not routes.choose(report, "duckdb", reproducible=q).refused
    assert routes.choose(report, "duckdb", reproducible=sv.equivalent(floats="plan")).refused
    # The engines' rerun rows are compared component by component, and the
    # default keeps `zeros` as one: no row may refuse the default on its zeros
    # (Fable's ruling on #1642, item 3).
    for engine in ("duckdb", "polars", "spark"):
        problems, _ = routes.reproducibility(report, engine, PLAN_BOUND)
        assert not [p for p in problems if "zeros" in p or "class of doubles" in p], engine
    r = routes.choose(report, "duckdb", reproducible=sv.equivalent())
    assert r.refused and "reads the members of a class of doubles" in r.why
    assert "picks one at the aggregate" in r.why and routes.CLASS_PICKS in r.why
    assert "unique(" not in r.why


# -- Ruling 411: a double SUM's or AVG's zero is the engine's ------------------

_SUMMED = "(SELECT k, SUM(x) AS m FROM t GROUP BY k)"
#: #3029's window: a frame from the current row to the end of its partition.
_WINDOWED = (
    "(SELECT k, SUM(x) OVER (PARTITION BY k, n ROWS BETWEEN CURRENT ROW AND "
    "UNBOUNDED FOLLOWING) AS m FROM t)"
)


@pytest.mark.parametrize(
    "expr",
    [
        _T.group_by("k").aggregate(m=_T.x.sum()),
        _T.group_by("k").aggregate(m=_T.x.mean()),
        _T.mutate(m=_T.x.sum().over(ibis.window(group_by="k"))),
    ],
    ids=["sum", "avg", "window sum"],
)
def test_a_double_sum_is_open_at_the_exact_level_only(expr):
    """Ruling 411 Z3, Z4: a double `SUM` or `AVG`, grouped or windowed, leaves
    its zero to the engine's order of additions, so the exact level names it
    open with the tie-down; the class level, and the writers' and runs'
    tie-free sorts, do not move."""
    report = sv.verify(expr)
    assert report.deterministic and not report._exact and report._tie_free
    assert [p.kind for p in report._tie_places] == ["zero"]
    assert "order of additions" in report._tie_places[0].what
    assert "isnan(c)" in report._tie_places[0].what and report._class_places == []


@pytest.mark.parametrize("fn", ["sum", "mean"])
def test_a_double_sum_is_not_exact_on_polars_under_exact_zeros(fn):
    """Polars returns `-0.0` for a group whose only value is `-0.0`, where its table allows
    `0.0` (polars-sum-negative-zero). `docs/trusted-base.md` names the place, and no route
    claims the sign: exact doubles refuse the sum, the plan's bound carries it as
    observed, and a rerun that reads the sign is refused (#5115)."""
    query = _T.group_by("k").aggregate(m=getattr(_T.x, fn)())
    requires = [_T.x.between(-1e6, 1e6), sv.max_rows(1000)]
    reads_sign = sv.equivalent(zeros="exact")
    exact = routes.choose(sv.verify(query, requires=requires, ensures=[reads_sign]), "polars")
    assert exact.refused and "sum_order" in exact.why
    lenses = sv.equivalent(floats="plan", zeros="exact")
    bound = sv.verify(query, requires=requires, ensures=[lenses])
    assert bound.verdict == "proved" and routes.choose(bound, "polars").cls == "observed"
    problems, _ = routes.reproducibility(bound, "polars", reads_sign)
    assert any("gives -0.0 or 0.0" in p for p in problems), problems


@pytest.mark.parametrize("inner", [_SUMMED, _WINDOWED], ids=["sum", "window sum"])
def test_the_suggested_tie_down_makes_a_double_sum_exact(inner):
    """Ruling 411 Z5, Z6, C2 (#3029): the report's tie-down, written over the
    sum's column, makes the plan determined exactly, and a rerun that reads the
    members (`zeros="exact"`) is then not refused for it on any engine; the bare
    sum is refused there, and reruns under the sinks' default (`PLAN_BOUND`)."""
    import re

    bare = sv.verify(f"SELECT k, m FROM {inner} AS s", tables={"t": _T}, on_inferred="off")
    # The window's ROWS frame without an ORDER BY also leaves its row order open.
    (place,) = [p for p in bare._tie_places if p.kind == "zero"]
    others = [p.kind for p in bare._tie_places if p.kind != "zero"]
    suggestion = place.what.split("fixes the zero: ")[1].split(", with c")[0]
    tie = re.sub(r"\bc\b", "m", suggestion)
    tied = sv.verify(f"SELECT k, {tie} AS m FROM {inner} AS s", tables={"t": _T}, on_inferred="off")
    assert tied.deterministic == bare.deterministic and tied._exact == (others == [])
    # The places are dropped only where every one is tied down
    # (`Request.tiePlacesIn`): with the window's row order still open, the
    # zero below the projection stays listed beside it.
    assert [p.kind for p in tied._tie_places] == (others + ["zero"] if others else [])

    def refusals(report, engine: str) -> list[str]:
        problems = routes.reproducibility(report, engine, sv.equivalent(zeros="exact"))[0]
        return [p for p in problems if "class of doubles" in p]

    for engine in ("duckdb", "polars", "spark"):
        # The window's open row order refuses it first, for a reason of its own.
        if not others:
            assert refusals(bare, engine), engine
            assert not refusals(tied, engine), engine
        else:
            assert routes.reproducibility(bare, engine, sv.equivalent(zeros="exact"))[0], engine
        problems, _ = routes.reproducibility(bare, engine, PLAN_BOUND)
        assert not [p for p in problems if "class of doubles" in p], engine


def test_a_refresh_of_a_max_of_doubles(tmp_path):
    """`SELECT region, MAX(price) … GROUP BY region` with a double price
    refreshes under the sink's default (D48); exact zeros refuse it."""
    from deltalake import DeltaTable, write_deltalake

    from sverify.errors import RouteError as Refused
    from sverify.io import DeltaSink, DeltaSource

    write_deltalake(
        str(tmp_path / "prices"),
        pa.table({"region": ["n", "n", "s", "s"], "price": [1.5, 2.5, -0.0, 0.0]}),
    )

    @sv.transform()
    def top(prices):
        return prices.group_by("region").aggregate(top=prices.price.max())

    node = top(DeltaSource(str(tmp_path / "prices"))).write(DeltaSink(str(tmp_path / "out")))
    node.refresh(engine="duckdb")
    out = DeltaTable(str(tmp_path / "out")).to_pyarrow_table().sort_by("region")
    assert out.column("top").to_pylist() == [2.5, 0.0]
    exact = top(DeltaSource(str(tmp_path / "prices"))).write(
        DeltaSink(str(tmp_path / "exact"), reproducible=sv.equivalent())
    )
    with pytest.raises(Refused, match="reads the members of a class") as err:
        exact.refresh(engine="duckdb")
    assert routes.CLASS_PICKS in str(err.value) and "unique(" not in str(err.value)


def test_keys_are_groups_up_to_canonical_codes() -> None:
    """`-0.0` and `0.0` are one key (D31): `lean_choices` lists one group and one
    `DISTINCT` row, as `Rel.eval` does, where it listed one per spelling and
    `allows_rows` then rejected the single row an engine returns."""
    t = ibis.table({"k": "float64", "x": "int64", "o": "int64"}, name="t")
    rows = [(-0.0, 1, 1), (0.0, 2, 2)]

    def listed(expr: ibis.Table) -> list[list[tuple]] | None:
        plan = json.loads(to_substrait_json(expr))
        return lean_choices(json.dumps(inline_tables(plan, {"t": rows})))

    grouped = listed(t.group_by("k").aggregate(last=t.x.argmax(t.o)))
    assert grouped is not None and len(grouped) == 1
    assert allows_rows([(0.0, 2)], grouped)
    distinct = listed(t.select("k").distinct())
    assert distinct is not None and len(distinct) == 1
    assert allows_rows([(0.0,)], distinct)


# -- A route under lenses that read the members (#5394, ruling 517 J3 and K) ---


_ADDED = "(SELECT k, x + 0.0 AS m FROM t) AS s"
_EXACT = sv.equivalent(zeros="exact")


def _tied(frm: str) -> str:
    return f"SELECT k, {routes.TIE_DOWN.replace('c ', 'm ').replace('(c)', '(m)')} AS m FROM {frm}"


def _route(query: Any, engine: str, *ensures: Any, **kwargs: Any) -> routes.Route:
    report = sv.verify(query, ensures=list(ensures), **kwargs)
    assert report.verdict == "proved"
    return routes.choose(report, engine)


def test_an_added_zero_is_not_exact_on_polars() -> None:
    """Polars keeps `-0.0` in `x + 0.0` (polars-zero-sign-streaming), so no route carries it
    under a postcondition that reads the sign; a bare `sv.equivalent()` does."""
    added = _T.select("k", m=_T.x + 0.0)
    for lenses in (_EXACT, sv.equivalent()):
        r = _route(added, "polars", lenses)
        assert r.refused and "fp.arith's zero_sign" in r.why
        assert routes.TIE_DOWN in r.why and 'zeros="canon"' in r.why
        assert [_route(added, e, lenses).cls for e in ("duckdb", "spark")] == ["exact"] * 2
    # Nothing moves where the postcondition reads one zero, or none is stated.
    assert _route(added, "polars", sv.equivalent(zeros="canon")).cls == "exact"
    assert _route(added, "polars").cls == "exact"
    # Verified under Polars's own profile, the engine is the same.
    assert _route(added, "polars", _EXACT, semantics="polars").refused


def test_a_tie_down_carries_an_added_zero_to_polars() -> None:
    """The message's `CASE`, in an outer query in SQL and in Ibis, makes the route exact, and
    each engine then returns the portable profile's zero."""
    import math

    m = _T.select("k", m=_T.x + 0.0)
    in_ibis = m.select("k", m=ibis.cases((m.m == 0.0, 0.0), (m.m.isnan(), math.nan), else_=m.m))
    data = pa.table({"k": range(500), "x": [-0.0] * 500, "n": range(500)})
    for query, tables in ((_tied(_ADDED), {"t": _T}), (in_ibis, None)):
        kwargs: dict[str, Any] = {"tables": tables} if tables else {}
        report = sv.verify(query, ensures=[_EXACT], **kwargs)
        for engine in ("duckdb", "polars", "spark"):
            assert routes.choose(report, engine).cls == "exact", engine
        con = sv.connect()
        con.put("t", data)
        for engine in ("duckdb", "polars"):
            got = report.run(con, engine)["m"].to_pylist()
            assert [math.copysign(1, v) for v in got] == [1.0] * 500, engine


@pytest.mark.parametrize("expr", ["x + 0.0", "x - 0.0", "0.0 - x"])
def test_every_zero_the_check_drops_is_the_portable_one(expr) -> None:
    """The shapes `Epsilon.memberRead` drops, run on DuckDB and Polars over both zeros: a
    sum or a difference under a tie-down, and one that only a comparison with a literal reads."""
    import math

    rows = [0.0, -0.0] * 250
    con = sv.connect()
    con.put("t", pa.table({"k": range(500), "x": rows, "n": range(500)}))
    inner = f"(SELECT k, {expr} AS m FROM t) AS s"
    tied = sv.verify(_tied(inner), tables={"t": _T}, ensures=[_EXACT])
    kept = sv.verify(f"SELECT k FROM {inner} WHERE m > -1", tables={"t": _T}, ensures=[_EXACT])
    for engine in ("duckdb", "polars"):
        got = tied.run(con, engine)["m"].to_pylist()
        assert [math.copysign(1, v) for v in got] == [1.0] * 500, engine
        assert kept.run(con, engine).num_rows == 500, engine


def test_a_tie_down_in_the_same_select_leaves_the_zero_open() -> None:
    """The analysis knows a tested column, not a tested expression, so the message says to
    write the `CASE` in an outer query."""
    query = "SELECT k, CASE WHEN x + 0.0 = 0 THEN 0.0 ELSE x + 0.0 END AS m FROM t"
    assert _route(query, "polars", _EXACT, tables={"t": _T}).refused


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_a_picked_double_is_not_exact_under_exact_zeros(engine) -> None:
    """`MIN` and a double key keep any member of a class. A tie-down fixes the first. At a
    key and at a product the engine's choice stays, so the message offers the `CASE` only
    where it works."""
    least = "(SELECT k, MIN(x) AS m FROM t GROUP BY k) AS s"
    r = _route(f"SELECT k, m FROM {least}", engine, _EXACT, tables={"t": _T})
    assert r.refused and "agg.order's zero_sign" in r.why and routes.TIE_DOWN in r.why
    assert not _route(_tied(least), engine, _EXACT, tables={"t": _T}).refused
    product = _T.select("k", m=_T.x * 2.0)
    for bare, names in ((_T.select(m=_T.x).distinct(), ["m"]), (product, ["k", "m"])):
        requires = [_T.x.between(-1e6, 1e6)]
        r = _route(bare, engine, _EXACT, requires=requires)
        m = bare.m
        tied = bare.mutate(m=ibis.cases((m == 0.0, 0.0), (m.isnan(), float("nan")), else_=m))
        works = not _route(tied.select(names), engine, _EXACT, requires=requires).refused
        assert not r.refused or (routes.TIE_DOWN in r.why) == works, r.why
        canon = sv.equivalent(zeros="canon")
        assert not _route(bare, engine, canon, requires=requires).refused


def test_a_limit_keeps_a_tied_down_pick_open() -> None:
    """The analysis doesn't carry a pick's fixed member through a `LIMIT`, so the message
    offers `zeros="canon"` and no `CASE` there. An addition's zero is closed beside one."""
    least = "(SELECT k, MIN(x) AS m FROM t GROUP BY k) AS s"
    query = f"{_tied(least)} ORDER BY k LIMIT 3"
    r = _route(query, "duckdb", _EXACT, tables={"t": _T})
    assert r.refused and "CASE" not in r.why and 'zeros="canon"' in r.why
    canon = sv.equivalent(zeros="canon")
    assert not _route(query, "duckdb", canon, tables={"t": _T}).refused
    limit = " ORDER BY k LIMIT 3"
    r = _route(f"SELECT k, m FROM {_ADDED}{limit}", "polars", _EXACT, tables={"t": _T})
    assert r.refused and routes.TIE_DOWN in r.why
    assert _route(_tied(_ADDED) + limit, "polars", _EXACT, tables={"t": _T}).cls == "exact"


def test_an_engine_that_states_no_rerun_is_not_exact(monkeypatch, install_plugins) -> None:
    """Silence is no statement (ruling 517, L): an engine without a profile states nothing about
    the zero it returns, so no route carries a plan that reads the sign (#5558)."""
    install_plugins(("outside", EnginePlugin(engine="outside", built_for=PLUGIN_API)))
    found = routes.translations()
    monkeypatch.setattr(routes, "translations", lambda: {**found, "outside": "its translation"})
    added = _T.select("k", m=_T.x + 0.0)
    r = _route(added, "outside", sv.equivalent(floats="plan"))
    assert r.refused and "Nothing says which one outside returns" in r.why
    assert "fp.arith's zero_sign" in r.why and routes.TIE_DOWN in r.why
    assert _route(added, "outside", sv.equivalent(floats="plan", zeros="canon")).cls == "exact"
    # Nothing bounds the sum's value either, so the same bits of it, or a `CASE` on it, are
    # refused (ruling 456, amendment A).
    computed = "sverify has no profile of outside, so nothing bounds its doubles"
    assert computed in _route(added, "outside", sv.equivalent(zeros="canon")).why
    assert computed in _route(_tied(_ADDED), "outside", _EXACT, tables={"t": _T}).why
    assert _route(_T.select("k", "n"), "outside", sv.equivalent()).cls == "exact"
    # A comparison returns no double, `GREATEST` does.
    assert _route(_T.filter(_T.x > 1).select("k"), "outside", sv.equivalent()).cls == "exact"
    greatest = _T.select("k", m=ibis.greatest(_T.x, 0.0))
    assert "cmp's zero_sign" in _route(greatest, "outside", sv.equivalent()).why


def test_greatest_and_least_return_the_same_zero_on_every_engine() -> None:
    """Of two zeros, `GREATEST` and `LEAST` keep the first, as each engine's rerun statement at
    `cmp` (exact) lets `zeros="exact"` carry them."""
    import math

    con = sv.connect()
    con.put("t", pa.table({"k": [0, 1] * 200, "x": [0.0, -0.0] * 200, "n": [0] * 400}))
    flipped = _T.select("k", x=_T.x, y=-_T.x)
    for fn in (ibis.greatest, ibis.least):
        report = sv.verify(flipped.select("k", m=fn(flipped.x, flipped.y)), ensures=[_EXACT])
        for engine in ("duckdb", "polars"):
            got = report.run(con, engine).to_pydict()
            assert {(k, math.copysign(1, m)) for k, m in zip(got["k"], got["m"], strict=True)} == {
                (0, 1.0),
                (1, -1.0),
            }, engine


def test_the_tie_down_is_the_checkers() -> None:
    (place,) = sv.verify(_T.group_by("k").aggregate(m=_T.x.min()))._tie_places
    assert routes.TIE_DOWN in place.what


# -- What a plan depends on inside a list's lambda (#5604) --------------------


def _comparing(t: ibis.Table, u: ibis.Table) -> dict[str, ibis.Table]:
    """A plan for each place that compares the values of a column `x`."""
    over_x = ibis.window(group_by=t.x)
    return {
        "=": t.select("k", v=t.x == t.y),
        "not distinct": t.select("k", v=t.x.identical_to(t.y)),
        "filter": t.filter(t.x == t.y).select("k"),
        "case": t.select("k", v=ibis.cases((t.x == t.y, 1), else_=0)),
        "measure's filter": t.group_by("k").aggregate(n=t.count(where=t.x == t.y)),
        "distinct": t.select("x").distinct(),
        "group": t.group_by("x").aggregate(n=t.count()),
        "count distinct": t.aggregate(n=t.x.nunique()),
        "window": t.select("k", n=t.k.count().over(over_x)),
        "join": t.join(u, t.x == u.x).select(t.k),
        "left join": t.left_join(u, t.x == u.x).select(t.k),
        "semi join": t.semi_join(u, t.x == u.x).select("k"),
        "anti join": t.anti_join(u, t.x == u.x).select("k"),
        "union": t.select("x").union(u.select("x"), distinct=True),
        "intersect": t.select("x").intersect(u.select("x")),
        "difference": t.select("x").difference(u.select("x")),
    }


@pytest.mark.parametrize("nested", ["array<{}>", "array<array<{}>>", "struct<i: int64, f: {}>"])
def test_values_within_a_value_are_compared_too(nested: str) -> None:
    """A list or a struct of doubles depends on what a double does, wherever it is compared, and
    one of integers on neither NaN nor the zeros (#5621)."""

    def options(ty: str) -> dict[str, set[tuple[str, str]]]:
        schema = {"k": "int64", "x": ty, "y": ty}
        plans = _comparing(ibis.table(schema, name="t"), ibis.table(schema, name="u"))
        return {
            place: {
                (d["group"], d["option"])
                for d in sv.verify(plan, on_inferred="ignore")._depends or ()
                if d["group"] in ("cmp", "rel.keys")
            }
            for place, plan in plans.items()
        }

    plain = options("float64")
    assert [place for place, read in plain.items() if not read] == []
    assert options(nested.format("float64")) == plain
    assert not any(options(nested.format("int64")).values())


#: Both zeros and two NaNs of different bits, then groups with one of the two pairs.
_ZEROS_AND_NANS = [
    *((1, x) for x in (0.0, -0.0, math.nan, -math.nan, 1.0, None)),
    *((2, x) for x in (0.0, -0.0, 1.0)),
    *((3, x) for x in (math.nan, -math.nan, 1.0)),
]


@pytest.mark.parametrize("engine", _ON_ENGINES)
def test_a_measure_compares_values_as_a_grouping_key_does(
    request: pytest.FixtureRequest, engine: str
) -> None:
    """The two zeros are one value and so are all NaNs, for `DISTINCT` in a measure and for `MODE`.
    `Measure.reads` rests on it (ruling 550). No front end reads either over a window."""
    t = ibis.table({"k": "int64", "x": "float64"}, name="t")
    target = request.getfixturevalue("spark") if engine == "spark" else engine
    con = connect()
    x = pa.array([x for _, x in _ZEROS_AND_NANS], pa.float64(), from_pandas=False)
    values = [v for v in x.to_pylist() if v is not None]
    assert len({struct.pack("<d", v) for v in values if math.isnan(v)}) == 2
    con.put("t", pa.table({"k": [k for k, _ in _ZEROS_AND_NANS], "x": x}))

    def by_key(expr: Any) -> dict[int, Any]:
        # A sum of doubles without bounds isn't proved, and runs unverified.
        report = sv.verify(expr, on_inferred="ignore")
        rows = report.run(con, target, unverified=True).to_pydict()
        return dict(zip(rows["k"], rows["v"], strict=True))

    two = t.filter(t.k == 2)
    # Ungrouped: Polars runs a grouped `SUM(DISTINCT x)` in memory (#5627).
    summed = sv.sql("SELECT sum(DISTINCT x) AS v FROM t WHERE k = 2", tables={"t": t}).mutate(
        k=ibis.literal(2)
    )
    assert by_key(t.group_by("k").aggregate(v=t.x.nunique())) == {1: 3, 2: 2, 3: 2}
    assert by_key(two.aggregate(v=two.x.nunique()).mutate(k=ibis.literal(2))) == {2: 2}
    assert by_key(summed) == {2: 1.0}
    tied = t.filter(t.k > 1)
    modes = by_key(tied.group_by("k").aggregate(v=tied.x.mode()))
    assert modes[2] == 0.0 and math.isnan(modes[3])


@pytest.mark.parametrize("engine", _ON_ENGINES)
def test_is_null_reads_no_value(request: pytest.FixtureRequest, engine: str) -> None:
    """NaN and the zeros are values, so `IS NULL` depends on no option of theirs, where `=` does
    (ruling 550, amendment A)."""
    t = ibis.table({"k": "int64", "x": "float64"}, name="t")
    target = request.getfixturevalue("spark") if engine == "spark" else engine
    con = connect()
    xs = [math.nan, -math.nan, -0.0, 0.0, None]
    x = pa.array(xs, pa.float64(), from_pandas=False)
    con.put("t", pa.table({"k": list(range(5)), "x": x}))

    def compared(expr: ibis.Table) -> set[str]:
        report = sv.verify(expr, on_inferred="ignore")
        return {d["option"] for d in report._depends or () if d["group"] == "cmp"}

    null = t.select("k", v=t.x.isnull())
    rows = sv.verify(null).run(con, target).to_pydict()
    assert dict(zip(rows["k"], rows["v"], strict=True)) == {i: i == 4 for i in range(5)}
    kept = sv.verify(t.filter(t.x.notnull()).select("k")).run(con, target).to_pydict()
    assert sorted(kept["k"]) == [0, 1, 2, 3]
    assert compared(null) == compared(t.filter(t.x.notnull())) == set()
    assert "nan_equality" in compared(t.filter(t.x == t.x))


def test_a_lambda_depends_on_what_its_body_reads() -> None:
    """A comparison of doubles, and a remainder, read the same options in a list's lambda as
    outside one. A lambda over integers reads none of a double's."""
    t = ibis.table({"k": "int64", "x": "float64", "i": "int64", "l": "array<float64>"}, name="t")

    def options(value: Any) -> set[tuple[str, str]]:
        report = sv.verify(t.select("k", m=value), on_inferred="ignore")
        return {(d["group"], d["option"]) for d in report._depends or ()}

    def listed(column: Any, body: Any) -> Any:
        return ibis.array([column]).map(body)

    for body in (lambda v: ibis.greatest(v, 0.0), lambda v: v < 0.5, lambda v: v == 1.0):
        plain = options(body(t.x))
        assert ("cmp", "zero_sign") in plain
        assert plain <= options(listed(t.x, body)) and plain <= options(t.l.map(body))
    remainder = options(t.i % -1)
    assert "min_mod_neg_one" in {o for _, o in remainder}
    assert remainder <= options(listed(t.i, lambda v: v % -1))
    assert not {g for g, _ in options(listed(t.i, lambda v: v > 1))} & {"cmp"}
