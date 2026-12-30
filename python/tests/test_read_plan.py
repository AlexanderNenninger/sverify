"""Reading a plan to ask something about it: a struct column or a lambda, which have no SQL
form, is no reason to stop (#6730). Polars runs both."""

import json
import random
import warnings

import ibis
import pyarrow as pa
import pytest
from deltalake import write_deltalake
from ibis import _

import sverify as sv
from sverify.errors import PreconditionError
from sverify.ibis_substrait import to_substrait_json
from sverify.incremental import Pipeline
from sverify.io import Changes, DeltaSource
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


ELEMENTS = {
    "filter": lambda t: t.l.filter(lambda e: e > 2)[0],
    "map": lambda t: t.l.map(lambda e: e + 1)[0],
    "map to a double": lambda t: t.l.map(lambda e: e.cast("float64"))[0],
    "filter of a map": lambda t: t.l.map(lambda e: e + 1).filter(lambda e: e > 2)[0],
}


@pytest.mark.parametrize("to", ["decimal(38, 0)", "decimal(18, 2)", "float64", "int32"])
@pytest.mark.parametrize("element", ELEMENTS.values(), ids=ELEMENTS)
def test_a_cast_of_a_lambdas_element_is_read(element, to):
    """#6738: the overflow check of a sum has such a cast. A tie below it is still found."""
    assert open_choices(read(_plan(T.select("id", v=element(T).cast(to))))) == []
    tied = T.mutate(l=_.l.lag().over(ORDER))
    v = element(tied).cast(to)
    assert open_choices(read(_plan(tied.select("id", v=v)))) == ["a window"]
    assert "a window that chooses rows" in open_choices(read(_plan(tied.filter(v.notnull()))))


@pytest.mark.parametrize("function", ["sum", "min", "max", "mean"])
@pytest.mark.parametrize("element", ELEMENTS.values(), ids=ELEMENTS)
def test_a_measure_of_a_lambdas_element_is_read(element, function):
    assert open_choices(read(_plan(T.agg(v=getattr(element(T), function)())))) == []


def test_an_element_has_the_kind_of_a_column():
    """A cast of a double to text, which the parser refuses of a column, stays refused of an
    element that a `filter` keeps or a `transform` computes."""
    t = ibis.table({"f": "array<float64>", "l": "array<int64>", "x": "float64"}, name="t")
    kept, double = t.f.filter(lambda e: e > 0)[0], t.l.map(lambda e: e.cast("float64"))[0]
    for v in (t.x, t.f[0], kept, double):
        assert plan_choices(json.dumps(_plan(t.select(v=v.cast("string"))))) == (UNNAMED_CHOICE,)


def test_an_element_whose_kind_the_parser_does_not_know_is_not_cast():
    """The parser reads no TRY_CAST to a decimal, so it doesn't know this body's kind."""
    tried = T.l.map(lambda e: e.try_cast("decimal(10, 2)"))[0]
    assert plan_choices(json.dumps(_plan(T.select(v=tried)))) == ()
    assert plan_choices(json.dumps(_plan(T.select(v=tried.cast("int32"))))) == (UNNAMED_CHOICE,)


def test_a_sum_of_doubles_that_a_lambda_gives_is_a_sum_of_doubles():
    def functions(q):
        return [f for f in ("fsum", "sum") if f"fn='{f}'" in repr(read(_plan(q)))]

    assert functions(T.agg(v=ELEMENTS["map"](T).sum())) == functions(T.agg(v=T.k.sum())) == ["sum"]
    doubles = T.agg(v=ELEMENTS["map to a double"](T).sum())
    assert functions(doubles) == functions(T.agg(v=T.x.sum())) == ["fsum"]


CAST_I64 = {"type": {"i64": {}}, "failureBehavior": "FAILURE_BEHAVIOR_THROW_EXCEPTION"}


def test_a_lambda_with_a_subquery_is_unreadable_though_its_kind_is_known():
    plan = _plan(T.select("id", v=T.l.map(lambda e: e * 2)[0].cast("decimal(38, 0)")))
    assert plan_choices(json.dumps(plan)) == ()
    (call,) = _calls(plan)
    subquery = {"subquery": {"scalar": {"input": LIMIT_ROWS}}}
    call["arguments"][1]["value"]["lambda"]["body"] = {"cast": {**CAST_I64, "input": subquery}}
    assert plan_choices(json.dumps(plan)) == (UNNAMED_CHOICE,)


def test_an_inner_lambda_never_takes_the_kind_of_a_column():
    """The inner body reads the outer element, a list, where the table's first column is an
    integer: a cast of it is refused. Its own element is an integer."""
    t = ibis.table({"id": "int64", "ll": "array<array<int64>>"}, name="t")
    inner = t.ll.map(lambda e: e.map(lambda x: x + 1))[0][0]
    for steps, cast, choices in (
        (0, True, ()),
        (1, False, ()),
        (1, True, (UNNAMED_CHOICE,)),
        (2, False, (UNNAMED_CHOICE,)),
    ):
        plan = _plan(t.select(v=inner.cast("decimal(38, 0)") if cast else inner))
        _outer, call = _calls(plan)
        reads = {**ELEMENT, "lambdaParameterReference": {"stepsOut": steps}}
        call["arguments"][1]["value"]["lambda"]["body"] = {"selection": reads}
        assert plan_choices(json.dumps(plan)) == choices, (steps, cast)


def test_a_cast_of_a_flat_column_of_an_unknown_type_stays_unread():
    plan = _plan(T.select(v=T.id.cast("decimal(38, 0)")))
    plan["relations"][0]["root"]["input"]["project"]["input"]["read"]["baseSchema"]["struct"][
        "types"
    ] = [{"binary": {}}] * len(T.columns)
    assert plan_choices(json.dumps(plan)) == (UNNAMED_CHOICE,)


N = ibis.table(
    {
        "id": "int64",
        "g": "int64",
        "k": "int64",
        "x": "float64",
        "l": "array<int64>",
        "f": "array<float64>",
        "d": "array<decimal(10, 2)>",
        "s": "struct<a: int64, l: array<int64>>",
        "ll": "array<array<int64>>",
    },
    name="t",
)
#: A value of a nested column, and one of a flat column of the same type.
TWINS = [
    (lambda t: t.l.filter(lambda e: e > 2)[0], lambda t: t.k),
    (lambda t: t.l.map(lambda e: e + 1)[0], lambda t: t.k),
    (lambda t: t.l.map(lambda e: e.cast("float64"))[0], lambda t: t.x),
    (lambda t: t.f.filter(lambda e: e > 2)[1], lambda t: t.x),
    (lambda t: t.d.filter(lambda e: e > 2)[1], lambda t: t.k.cast("decimal(10, 2)")),
    (lambda t: t.s.l.filter(lambda e: e > 2)[1], lambda t: t.k),
    (lambda t: t.l.map(lambda e: e + 1).filter(lambda e: e > 2)[1], lambda t: t.k),
    (lambda t: t.ll.map(lambda e: e.map(lambda x: x + 1))[0][0], lambda t: t.k),
    (lambda t: t.s.a, lambda t: t.k),
]
TO = ["decimal(38, 0)", "decimal(18, 2)", "float64", "int32", "int64", "string", None]


def _shaped(value, to, r: random.Random) -> ibis.Table:
    """A query over `value` cast to `to`, whose shape `r` picks."""
    shape, order, measure = r.randrange(7), r.choice(["g", "id"]), r.choice(["sum", "max", "min"])
    q = N.mutate(q=_.id.lag().over(ibis.window(order_by=order))) if shape == 6 else N
    v = value(q) if to is None else value(q).cast(to)
    if shape == 0:
        return q.filter(v.notnull()).group_by("g").agg(o=_.id.collect())
    t = q.mutate(v=v)
    return [
        lambda: t.group_by("g").agg(o=getattr(t.v, "min" if to == "string" else measure)()),
        lambda: t.select("id", o=t.v.lag().over(ibis.window(order_by=order))),
        lambda: t.order_by("v").limit(3).select("id", "v"),
        lambda: t.select("id", o=ibis.row_number().over(ibis.window(group_by="g", order_by="v"))),
        lambda: t.select("g", "v").distinct(),
        lambda: t.group_by("v").agg(o=t.q.sum()),
    ][shape - 1]()


def test_a_nested_value_has_the_choices_of_a_flat_one():
    """1,500 pairs of plans of one shape. #6738: 858 of 1,341 such pairs differed, as the
    nested one was unreadable."""
    compared = 0
    for seed in range(1500):
        r = random.Random(seed)
        twins, to, shape = r.choice(TWINS), r.choice(TO), r.random()
        nested, flat = (_shaped(v, to, random.Random(shape)) for v in twins)
        try:
            plans = [to_substrait_json(q) for q in (nested, flat)]
        except Unsupported:
            continue  # the producer refuses one, such as a cast of a double to text
        compared += 1
        assert set(plan_choices(plans[0])) == set(plan_choices(plans[1])), seed
    assert compared > 1200


@pytest.mark.parametrize("function", ["sum", "mean", "max", "median", "var"])
def test_a_measure_of_a_struct_field_is_read(function):
    q = T.group_by("g").agg(v=getattr(_.s.d, function)())
    assert open_choices(read(_plan(q))) == []


def test_a_condition_on_a_struct_or_lambda_that_reads_a_tie_chooses_rows():
    """What an expression without a SQL form reads is kept: here a window's value over ties."""
    last = T.mutate(p=_.s.lag().over(ORDER), q=_.l.lag().over(ORDER))
    for v in (last.p.a, last.q.contains(3).ifelse(1, 0)):
        summed = last.mutate(v=v).group_by("g").agg(n=_.v.sum())
        for q in (
            last.filter(v > 0),
            last.group_by(v=v).agg(n=_.id.sum()),
            summed.filter(_.n > 1),
        ):
            assert "a window that chooses rows" in open_choices(read(_plan(q)))


def _calls(node) -> list[dict]:
    """The function calls in a plan that take a lambda."""
    found = []
    if isinstance(node, dict):
        args = node.get("arguments")
        if isinstance(args, list) and any("lambda" in a.get("value", ()) for a in args):
            found.append(node)
    for x in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        found += _calls(x)
    return found


def test_a_lambda_over_two_lists_reads_both():
    """Only the second list is a window's value over ties."""
    last = T.mutate(q=_.l.lag().over(ORDER))
    plan = _plan(last.filter(last.l.contains(3)))
    assert "a window that chooses rows" not in open_choices(read(plan))
    (call,) = _calls(plan)
    tied = {"directReference": {"structField": {"field": len(T.columns)}}, "rootReference": {}}
    call["arguments"].insert(1, {"value": {"selection": tied}})
    assert "a window that chooses rows" in open_choices(read(plan))


ELEMENT = {"directReference": {"structField": {"field": 0}}, "lambdaParameterReference": {}}
LIMIT_ROWS = {"fetch": {"input": {"read": {}}, "count": 1}}


def _with_body(body: dict) -> str:
    plan = _plan(T.select("id", v=T.l.map(lambda e: e * 2)))
    (call,) = _calls(plan)
    call["arguments"][1]["value"]["lambda"]["body"] = body
    return json.dumps(plan)


@pytest.mark.parametrize(
    "body",
    [
        {"selection": ELEMENT},
        {"literal": {"i64": 1}},
        {"cast": {"type": {"fp64": {}}, "input": {"selection": ELEMENT}}},
        {
            "ifThen": {
                "ifs": [{"if": {"literal": {"boolean": True}}, "then": {"selection": ELEMENT}}]
            }
        },
    ],
)
def test_a_lambda_of_its_element_and_constants_is_read(body):
    assert plan_choices(_with_body(body)) == ()


@pytest.mark.parametrize(
    "body",
    [
        {"subquery": {"scalar": {"input": LIMIT_ROWS}}},
        {"cast": {"input": {"subquery": {"scalar": {"input": LIMIT_ROWS}}}}},
        {"selection": {**ELEMENT, "lambdaParameterReference": {"stepsOut": 1}}},
        {
            "selection": {
                "directReference": {"structField": {"field": 0}},
                "outerReference": {"stepsOut": 1},
            }
        },
        {"selection": {"directReference": {"structField": {"field": 0}}, "rootReference": {}}},
        {"windowFunction": {}},
        {},
    ],
)
def test_a_lambda_that_may_read_more_makes_the_plan_unreadable(body):
    assert plan_choices(_with_body(body)) == (UNNAMED_CHOICE,)


def test_a_lambda_in_a_lambda_is_read():
    t = ibis.table({"id": "int64", "ll": "array<array<int64>>"}, name="t")
    q = t.select("id", v=t.ll.map(lambda e: e.map(lambda x: x + 1)))
    assert open_choices(read(_plan(q))) == []


def test_a_window_over_an_expression_is_read_only_for_a_struct_or_lambda():
    """The reading mode takes no more of the plans that hold neither."""
    by_g = ibis.window(group_by="g")
    assert plan_choices(json.dumps(_plan(T.select(v=T.s.a.sum().over(by_g))))) == ()
    flat = T.drop("s", "l")
    plan = _plan(flat.select(v=(flat.id * flat.k).sum().over(by_g)))
    assert plan_choices(json.dumps(plan)) == (UNNAMED_CHOICE,)


@pytest.mark.parametrize("dialect", ["duckdb", "spark"])
@pytest.mark.parametrize("ctx", [None, "int"])
def test_a_writer_refuses_an_expression_without_a_sql_form(dialect, ctx):
    from sverify.sql import dialect_of
    from sverify.sql.core import _base

    writer = _base._Writer(dialect_of(dialect))
    for e in (_base.Opaque((_base.Field(0),)), _base.Un("neg", _base.Opaque((_base.Field(0),)))):
        with pytest.raises(Unsupported):
            writer.expr(e, str, ["int"], ctx)


@pytest.mark.parametrize(
    "q, message",
    [
        (T.select(v=T.s.a), "struct columns have no SQL form yet (#94)"),
        (T.select(v=T.l.map(lambda e: e + 1)), "lambdas have no SQL form yet (#348)"),
        (
            T.agg(v=ELEMENTS["filter"](T).cast("decimal(38, 0)").sum()),
            "lambdas have no SQL form yet (#348)",
        ),
        (T.filter(_.l.contains(3)).select("s"), "struct columns have no SQL form yet (#94)"),
    ],
)
def test_a_writers_refusal_is_as_before(q, message):
    with pytest.raises(Unsupported) as e:
        parse_plan(_plan(q))
    assert str(e.value).startswith(message)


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


@pytest.mark.parametrize("element", [ELEMENTS["filter"], ELEMENTS["map"]])
def test_the_assumed_check_of_a_sum_of_elements_finds_its_choices(element):
    """Over lists that are NULL or empty too, whose element is NULL."""
    t = T.drop("s")
    top = t.order_by("k").limit(7)
    q = top.agg(q=(element(top) * 1).sum())
    r = sv.verify(q, requires={"t": [_.id.notnull()]}, on_inferred="warn", counterexamples=0)
    assert r._assumed_check is not None and r._assumed_choices() == ["a LIMIT"]
    rows = pa.Table.from_pylist(
        [{**_row(i), "l": x} for i, x in enumerate([[3], None, [], [4, 5]])],
        schema=T.schema().to_pyarrow(),
    )
    want = {True: 7, False: 9}[element is ELEMENTS["filter"]]
    for data, total in ((rows, want), (rows.slice(0, 0), None)):
        con = sv.connect("polars")
        con.put("t", data)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            assert r.run(con, "polars", unverified=True).to_pylist() == [{"q": total}]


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


def test_a_choice_the_walk_does_not_name_is_refused_over_a_struct(monkeypatch):
    """A quantile over `-0.0` and `0.0` has either sign: the report isn't determined, and the
    walk names nothing. A determined report over a struct isn't asked."""
    from sverify import report as report_module

    monkeypatch.setattr(report_module, "_rows_open", lambda target: True)
    t = _carries_struct(T)
    agg = t.group_by("g").agg(q=_.x.quantile(0.5), m=t.s.d.max())
    r = sv.verify(agg.select(z=agg.m * 2.0, g=agg.g, q=agg.q).select("g", "q"), counterexamples=0)
    assert r.assumed and not r.deterministic
    assert r._assumed_check is not None and plan_choices(json.dumps(r._assumed_check[0])) == ()
    assert r._assumed_choices() == [UNNAMED_CHOICE]
    with pytest.raises(PreconditionError, match=f"each evaluate {UNNAMED_CHOICE} on polars"):
        r._assumed_broken(_con(), "polars")
    total = sv.verify(t.group_by("g").agg(q=(_.id * 2).sum()), counterexamples=0)
    assert total.assumed and total.deterministic and total._assumed_choices() == []
    assert total._assumed_broken(_con(), "polars") == []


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


def _collected(nested):
    return lambda t: nested(t).group_by("g").agg(c=_.id.collect())


def _summed_element(t: ibis.Table) -> ibis.Table:
    v = t.l.filter(lambda e: e >= 0)[0].cast("decimal(38, 0)")
    return t.mutate(v=v).group_by("g").agg(c=_.id.collect(), n=_.v.max())


@pytest.mark.parametrize(
    "query", [*map(_collected, (_carries_struct, _reads_struct, _lambda)), _summed_element]
)
def test_a_view_stored_when_its_ties_counted_as_open_resumes(query, monkeypatch, tmp_path):
    """0.13.1 recomputed such a view at every batch. Its stored rows are the view's either
    way, so the view goes on from them by its touched groups."""
    from sverify import incremental
    from test_record_runtime import stored_by

    def rows(ids) -> pa.Table:
        return pa.Table.from_pylist(
            [{"id": i, "g": i // 4, "s": {"a": i}, "l": [i, i + 1]} for i in ids]
        )

    def view(resume=None):
        pipe = Pipeline(sv.connect("polars"), "polars")
        t = pipe.source("t", DeltaSource(str(tmp_path / "t")))
        return pipe, pipe.view("v", query(t), resume=resume)

    write_deltalake(
        str(tmp_path / "t"), rows(range(8)), configuration={"delta.enableChangeDataFeed": "true"}
    )
    with monkeypatch.context() as m:
        m.setattr(incremental, "plan_choices", lambda plan: (UNNAMED_CHOICE,))
        _pipe, old = view()
    assert old.ties_open and old.strategy == "recompute and diff"
    pipe, new = view(stored_by(old))
    assert new.resumed is not None and new.resumed.startswith("resumed from")
    assert not new.ties_open and new.strategy == "touched groups"
    write_deltalake(str(tmp_path / "t"), rows([8, 9]), mode="append")
    pipe.refresh()
    assert new.rows() == new.recompute() and len(new.rows()) == 3
