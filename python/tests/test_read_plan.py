"""Reading a plan to ask something about it: a struct column or a lambda, which have no SQL
form, is no reason to stop (#6730). Polars runs both."""

import json
import warnings

import ibis
import pyarrow as pa
import pytest
from ibis import _

import sverify as sv
from sverify.errors import PreconditionError
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import Pipeline
from sverify.io import Changes
from sverify.sql.core import UNNAMED_CHOICE, Unsupported, open_choices, parse_plan, plan_choices
from sverify.sql.core import read_plan as read

T = ibis.table(
    {
        "id": "int64",
        "g": "int64",
        "k": "int64",
        "x": "float64",
        "s": "struct<a: int64, d: float64, t: string, c: decimal(10, 2), w: timestamp(6)>",
        "l": "array<int64>",
    },
    name="t",
)
ORDER = ibis.window(order_by="k")


def _row(i: int) -> dict:
    s = {"a": i, "d": i / 2, "t": "a", "c": None, "w": None}
    return {"id": i, "g": i // 4, "k": i // 3, "x": float(i // 4 + 1), "s": s, "l": [i, i + 1]}


ROWS = pa.Table.from_pylist([_row(i) for i in range(8)], schema=T.schema().to_pyarrow())
REQUIRES = {
    "t": [
        _.id.notnull(),
        _.id.between(0, 1000),
        sv.unique("id"),
        _.g.notnull(),
        _.x.notnull(),
        _.x.between(-10.0, 10.0),
    ]
}


def _plan(q: ibis.Table) -> dict:
    return json.loads(to_substrait_json(q))


def _carries_struct(t: ibis.Table) -> ibis.Table:
    return t.mutate(c=_.id + 0)


def _reads_struct(t: ibis.Table) -> ibis.Table:
    return t.filter(_.s.a >= 0)


def _lambda(t: ibis.Table) -> ibis.Table:
    return t.drop("s").filter(_.l.contains(3) | (_.id >= 0))


NESTED = pytest.mark.parametrize("nested", [_carries_struct, _reads_struct, _lambda])


def _con():
    con = sv.connect("polars")
    con.put("t", ROWS)
    return con


@pytest.mark.parametrize(
    "value",
    [
        T.s.a + 1,
        T.s.d.round(2),
        T.s.c.cast("float64"),
        T.s.w.year(),
        T.s.t.upper(),
        T.s.isnull(),
        T.l.map(lambda e: e * 2)[0] + 1,
        T.l.filter(lambda e: e > 2).length(),
        ibis.ifelse(T.id > 1, T.s, ibis.null(T.s.type())),
        T.s.a.sum().over(ibis.window(group_by="g")),
    ],
)
def test_a_value_of_a_nested_column_is_read(value):
    plan = _plan(T.select("id", v=value))
    with pytest.raises(Unsupported, match="no SQL form yet"):
        parse_plan(plan)
    assert open_choices(read(plan)) == []


@pytest.mark.parametrize("function", ["sum", "mean", "max", "median", "var"])
def test_a_measure_of_a_struct_field_is_read(function):
    q = T.group_by("g").agg(v=getattr(_.s.d, function)())
    assert open_choices(read(_plan(q))) == []


def test_a_condition_on_a_struct_or_lambda_that_reads_a_tie_chooses_rows():
    """What an expression without a SQL form reads is kept: here a window's value over ties."""
    last = T.mutate(p=_.s.lag().over(ORDER), q=_.l.lag().over(ORDER))
    for cond in (last.p.a > 1, last.q.contains(3)):
        assert "a window that chooses rows" in open_choices(read(_plan(last.filter(cond))))


@pytest.mark.parametrize("change", ["function", "lambda"])
def test_a_plan_that_cannot_be_read_may_hold_any_choice(change):
    plan = _plan(T.select("id", v=T.l.map(lambda e: e * 2)))
    if change == "function":
        plan["extensions"] = []
    else:  # a lambda that reads a column, which the model has none of
        text = json.dumps(plan).replace('"lambdaParameterReference"', '"rootReference"')
        plan = json.loads(text)
    with pytest.raises(Unsupported):
        read(plan)
    assert plan_choices(json.dumps(plan)) == (UNNAMED_CHOICE,)


# -- the four callers, on Polars ---------------------------------------------


def _limited_sum(nested) -> sv.Report:
    """A sum the report assumes doesn't overflow, over rows a `LIMIT` picks among ties."""
    q = nested(T).order_by("k").limit(7).agg(q=(_.k * 1).sum())
    r = sv.verify(q, requires={"t": [_.id.notnull()]}, on_inferred="warn", counterexamples=0)
    assert r._assumed_check is not None and not r.deterministic
    return r


@NESTED
def test_the_assumed_check_finds_its_choices(nested):
    r = _limited_sum(nested)
    assert r._assumed_choices() == ["a LIMIT"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # The rows stay numbered: the check and the run pick the same ones.
        assert r.run(_con(), "polars").to_pylist() == [{"q": 0 * 3 + 1 * 3 + 2}]
    assert any("a LIMIT in a statement of its own" in w for w in r.routes["polars"].warnings)


@pytest.mark.parametrize("readable", [True, False])
def test_the_assumed_check_is_refused_where_the_runner_leaves_rows_open(readable, monkeypatch):
    from sverify import report as report_module

    r = _limited_sum(_carries_struct)
    r._on_inferred = "off"
    monkeypatch.setattr(report_module, "_rows_open", lambda target: True)
    if not readable:
        assert r._assumed_check is not None
        plan, issues = r._assumed_check
        r._assumed_check = ({**plan, "relations": [{"root": {"input": {"new": {}}}}]}, issues)
    choice = "a LIMIT" if readable else UNNAMED_CHOICE
    with pytest.raises(PreconditionError, match=f"each evaluate {choice} on polars"):
        r._assumed_broken(_con(), "polars")


@NESTED
def test_a_margin_check_finds_its_choices(nested):
    top = nested(T).order_by("k").limit(6)
    q = top.group_by("g").agg(s=_.x.sum()).filter(_.s > 3.0)
    r = sv.verify(q, requires=REQUIRES, counterexamples=0)
    assert [c for _chk, c in r._open_margin_checks("polars")] == [["a LIMIT"]]


def test_a_margin_check_over_a_struct_runs():
    top = _carries_struct(T).order_by("k").limit(6)
    q = top.group_by("g").agg(s=_.x.sum()).filter(_.s > 3.0)
    r = sv.verify(q, requires=REQUIRES, counterexamples=0)
    # Of the first six rows by `k`, four are in group 0 and two in group 1.
    assert sorted(x["s"] for x in r.run(_con(), "polars").to_pylist()) == [4.0, 4.0]


@NESTED
def test_the_checkers_marks_fit_the_plan(nested):
    from sverify.engine import written_plan

    r = sv.verify(nested(T).mutate(z=_.id * 2), requires=REQUIRES, counterexamples=0)
    assert r.internal_plan is not None
    assert r._marks_of(written_plan(r.internal_plan), "polars") is not None


@NESTED
def test_a_view_is_open_only_where_its_plan_has_a_choice(nested):
    """A collected list is one of several, and holds no tie: the view is kept by its touched
    groups, as it is without the nested column. A `ROW_NUMBER` over ties is computed as a
    whole."""
    con = sv.connect("polars")
    con.create("t", T.schema(), [tuple(_row(i).values()) for i in range(8)])
    pipe = Pipeline(con, "polars")
    kept = pipe.view("kept", nested(con.table("t")).group_by("g").agg(c=_.id.collect()))
    tied = pipe.view("tied", nested(con.table("t")).select("id", n=ibis.row_number().over(ORDER)))
    assert not kept.ties_open and kept.touched is not None
    assert tied.ties_open and tied.touched is None
    pipe.apply({"t": Changes(inserts=[tuple(_row(9).values())])})
    assert kept.rows() == kept.recompute() and tied.rows() == tied.recompute()
