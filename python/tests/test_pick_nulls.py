"""Pick-like aggregates with a NULL at the picked place (#3843): first, last,
any_value, arg_min and arg_max, grouped and over a window, on every engine
against the reference evaluator. A checker from another commit once wrote
DuckDB's `first` without its keep filter (ruling 347), and DuckDB returned
the NULL."""

import json

import ibis
import pytest
from ibis import _

import sverify as sv
from _engines import PROFILED
from sverify._lean_eval import inline_tables, lean_values
from sverify.engine import connect, run_plan, written_plan
from sverify.ibis_substrait import to_substrait_json

T = ibis.table({"k": "int64", "x": "int64", "o": "int64"}, name="t")
# Group 1 holds one value, 7, between NULLs at the first and last places by
# `o`; group 2 holds only a NULL.
ROWS = [(1, None, 1), (1, 7, 2), (1, None, 3), (2, None, 1)]

GROUPED = {
    "first": T.x.first(),
    "last": T.x.last(),
    "first by o": T.x.first(order_by=T.o),
    "last by o": T.x.last(order_by=T.o),
    "first by o desc": T.x.first(order_by=T.o.desc()),
    "first with NULLs": T.x.first(include_null=True, order_by=T.o),
    "last with NULLs": T.x.last(include_null=True, order_by=T.o),
    "any_value": T.x.arbitrary(),
    "arg_min": T.x.argmin(T.o),
    "arg_max": T.x.argmax(T.o),
}
# Over a window Ibis keeps the NULL at the picked place: the first and last
# rows of group 1 read NULL.
WINDOWED = {"first over o": T.x.first(), "last over o": T.x.last()}
EXPRS = {
    **{n: T.group_by("k").aggregate(v=e) for n, e in GROUPED.items()},
    **{n: T.select("k", "o", v=e.over(group_by="k", order_by="o")) for n, e in WINDOWED.items()},
}


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("name", list(EXPRS))
def test_a_null_at_the_picked_place_is_the_references(name, engine, target):
    plan = to_substrait_json(EXPRS[name])
    lean = sorted(lean_values(json.dumps(inline_tables(json.loads(plan), {"t": ROWS}))), key=repr)
    con = connect()
    con.create("t", T.schema(), ROWS)
    got = run_plan(con, written_plan(plan), target).to_pylist()
    assert sorted((tuple(r.values()) for r in got), key=repr) == lean


@pytest.mark.parametrize("engine", PROFILED)
@pytest.mark.parametrize("pick", ["first", "last"])
def test_two_measures_may_read_different_rows(pick, engine):
    """With `a = b` on every row, `first(a)` and `first(b)` are equal only if both measures read
    one row. No engine's profile says so, since each measure takes its own order of the rows
    (ruling 655, B5)."""
    t = ibis.table({"k": "int64", "a": "int64", "b": "int64"}, name="t")
    both = t.group_by("k").aggregate(p=getattr(t.a, pick)(), q=getattr(t.b, pick)())
    report = sv.verify(
        both,
        requires={"t": [_.a == _.b]},
        ensures=[_.p == _.q],
        semantics=engine,
        counterexamples=0,
    )
    assert report.verdict != sv.Verdict.PROVED, report


def test_a_mode_without_an_order_is_one_of_the_groups_values():
    """Which of the most frequent values DuckDB gives is open, but it is one of the group's or
    NULL, so a bound on the column holds of it (`tie_pick`, ruling 655 B3)."""
    report = sv.verify(
        T.group_by("k").aggregate(v=T.x.mode()),
        requires={"t": [_.x.isnull() | _.x.between(0, 9)]},
        ensures=[_.v.isnull() | _.v.between(0, 9)],
        semantics="duckdb",
        counterexamples=0,
    )
    assert report.verdict == sv.Verdict.PROVED, report


def test_a_mode_over_doubles_picks_a_member_of_a_class():
    """The portable semantics leaves open which zero or NaN a `mode` gives, as it does for `max`,
    and the report names the pick (D45, F655.D). An integer is alone in its class."""
    t = ibis.table({"k": "int64", "x": "float64", "i": "int64"}, name="t")
    modes = {c: sv.verify(t.group_by("k").aggregate(v=t[c].mode())) for c in ("x", "i")}
    assert [p.kind for p in modes["x"]._tie_places] == ["class"]
    assert modes["i"]._tie_places == [] and modes["i"].deterministic


@pytest.mark.parametrize("name", ["first", "last", "arbitrary"])
def test_duckdbs_pick_over_a_list_is_in_the_class_of_the_references(name):
    """DuckDB gives a list's canonical value, `[0.0]` for `[-0.0]`, which no row holds: equal to
    the reference's up to the class (`duckdb-first-last-ties`)."""
    t = ibis.table({"k": "int64", "a": "array<float64>"}, name="t")
    plan = to_substrait_json(t.group_by("k").aggregate(v=getattr(t.a, name)()))
    rows = [(1, [-0.0])]
    lean = lean_values(json.dumps(inline_tables(json.loads(plan), {"t": rows})))
    con = connect()
    con.create("t", t.schema(), rows)
    got = run_plan(con, written_plan(plan), "duckdb").to_pylist()
    assert [tuple(r.values()) for r in got] == lean == [(1, [0.0])]
