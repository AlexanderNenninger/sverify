"""Contracts: postconditions are proved from preconditions, or refused."""

import warnings
from datetime import date, datetime

import ibis
import pyarrow as pa
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _engines import DUCKDB_POLARS
from _pipelines import bound_orders
from sverify import contracts
from sverify.conditions import Postcondition
from sverify.errors import PostconditionError, PreconditionError, VerificationError
from sverify.report import OVERFLOW_HINT, ColumnFacts, violations
from sverify_dev.examples import customers, orders


@sv.transform(
    requires={"orders": [_.amount >= 0, _.amount < 2**62, _.id.notnull()]},
    ensures=[_.doubled >= 0, _.doubled.notnull(), "id IS NOT NULL", _.doubled > 20],
)
def doubled(orders):
    return orders.filter(orders.amount > 10).select(orders.id, doubled=orders.amount * 2)


def test_postconditions_are_proved():
    doubled(orders)
    report = doubled.report
    assert report is not None
    assert report.verdict == sv.Verdict.PROVED
    assert str(report.facts["doubled"]) == "an integer ≥ 22"
    assert "(_.amount < 4611686018427387904)" in report.requires["orders"]  # stated (#655)
    assert report._inferred == {}
    assert str(report.facts["id"]) == "any integer"  # never NULL, by the precondition


def test_unprovable_postcondition_is_refused():
    @sv.transform(requires={"orders": [_.amount >= 0]}, ensures=[_.total > 5])
    def plus_one(orders):
        return orders.select(orders.id, total=orders.amount + 1)

    with pytest.raises(VerificationError) as e:
        plus_one(orders)
    assert e.value.report.unproved[0].value == "TRUE or FALSE"
    assert str(e.value.report.facts["total"]) == "an integer ≥ 1"


def test_null_propagates_unless_ruled_out():
    # Without a precondition, `amount + 1` can be NULL...
    report = sv.verify(orders.select(t=orders.amount + 1), ensures=[_.t.notnull()])
    assert report.verdict == sv.Verdict.UNPROVED
    # ...and a filter on `amount` rules that out (NULL > 0 is not TRUE).
    report = sv.verify(
        orders.filter(orders.amount > 0).select(t=orders.amount + 1),
        requires={"orders": [_.amount < 1_000_000]},
        ensures=[_.t.notnull()],
    )
    assert report.verdict == sv.Verdict.PROVED


def test_equality_uses_intervals():
    zero = orders.select(t=orders.amount * 0)
    assert (
        sv.verify(zero, requires={"orders": [_.amount.notnull()]}, ensures=[_.t == 0]).verdict
        == sv.Verdict.PROVED
    )
    big = orders.filter(orders.amount > 10).select("amount")
    report = sv.verify(big, ensures=[_.amount != 5, _.amount == 5, _.amount == 11])
    assert [c.proved for c in report.ensures] == [True, False, False]
    assert report.ensures[1].value == "FALSE"  # 5 is outside [11, ∞)
    assert report.ensures[2].value == "TRUE or FALSE"


def test_inner_join_keeps_facts_left_join_does_not():
    inner = orders.join(customers, orders.customer == customers.name).select(
        orders.id, customers.city
    )
    left = orders.left_join(customers, orders.customer == customers.name).select(
        orders.id, customers.city
    )
    pre = {"customers": [_.city.notnull()]}
    assert sv.verify(inner, requires=pre, ensures=[_.city.notnull()]).verdict == sv.Verdict.PROVED
    report = sv.verify(left, requires=pre, ensures=[_.city.notnull()])
    assert report.verdict == sv.Verdict.UNPROVED
    assert "NULL" in str(report.facts["city"])


def test_sql_transform_and_conditions():
    report = sv.verify(
        "select id, amount - 5 as rest from orders where amount >= 5",
        tables={"orders": orders},
        ensures=["rest >= 0", "rest IS NOT NULL"],
    )
    assert report.verdict == sv.Verdict.PROVED


def test_sql_transform_with_ibis_ensures():
    # #438: an Ibis condition binds to the lifted query's output schema.
    jobs = ibis.table({"workflow": "!string"}, name="jobs")
    report = sv.verify(
        "SELECT workflow, count(*) AS n FROM jobs GROUP BY workflow",
        tables={"jobs": jobs},
        ensures=[_.n >= 1, sv.unique("workflow")],
    )
    assert report.verdict == sv.Verdict.PROVED
    assert [c.label for c in report.ensures] == ["(_.n >= 1)", "unique(workflow)"]
    assert (
        sv.verify(
            "SELECT workflow, count(*) - 1 AS n FROM jobs GROUP BY workflow",
            tables={"jobs": jobs},
            ensures=[_.n >= 1],
            counterexamples=0,
        ).verdict
        == sv.Verdict.UNPROVED
    )


def test_sql_transform_with_ibis_requires():
    # #438: an Ibis precondition binds to its input table's schema, beside SQL ones.
    report = sv.verify(
        "select id, amount - 5 as rest from orders",
        tables={"orders": orders, "customers": customers},
        requires={"orders": [_.amount >= 5, "amount <= 100"]},
        ensures=[_.rest >= 0, "rest <= 95"],
    )
    assert report.verdict == sv.Verdict.PROVED
    assert report.requires["orders"] == ["(_.amount >= 5)", "amount <= 100"]
    assert (
        sv.verify(
            "select id, amount - 5 as rest from orders",
            tables={"orders": orders},
            requires={"orders": [_.amount >= 4]},
            ensures=[_.rest >= 0],
            counterexamples=0,
        ).verdict
        == sv.Verdict.UNPROVED
    )


def test_report_runs_the_plan_it_checked():
    # #461: verify, then run exactly that plan, for Ibis and for SQL.
    import pyarrow as pa

    con = sv.connect("duckdb")
    con.put("t", pa.table({"host": ["a", "a", "b"], "cpu": [1, 5, 7]}))
    t = con.table("t")
    expected = [{"host": "a", "m": 5}, {"host": "b", "m": 7}]
    ibis_q = t.filter(_.cpu > 3).group_by("host").agg(m=_.cpu.max())
    sql_q = "SELECT host, max(cpu) AS m FROM t WHERE cpu > 3 GROUP BY host"
    for report in (
        sv.verify(ibis_q, ensures=[sv.unique("host")]),
        sv.verify(sql_q, tables={"t": t}, ensures=[sv.unique("host")]),
    ):
        assert report.verdict == sv.Verdict.PROVED
        assert report.internal_plan is not None
        for engine in (None, "polars"):
            assert report.run(con, engine).sort_by("host").to_pylist() == expected


def test_report_runs_with_its_params():
    import pyarrow as pa

    con = sv.connect("duckdb")
    con.put("t", pa.table({"cpu": [1, 5, 7]}))
    t = con.table("t")
    p = ibis.param(ibis.dtype("int64"))
    report = sv.verify(t.filter(_.cpu > p), params={p: 4})
    assert sorted(report.run(con).column("cpu").to_pylist()) == [5, 7]


def test_report_without_plan_refuses_to_run():
    with pytest.raises(ValueError, match="no plan"):
        sv.Report(requires={}, ensures=[]).run(sv.connect())


def test_non_nullable_schema_is_used():
    strict = ibis.table({"id": "!int64", "amount": "int64"}, name="strict")
    assert sv.verify(strict.select("id"), ensures=[_.id.notnull()]).verdict == sv.Verdict.PROVED
    assert (
        sv.verify(strict.select("amount"), ensures=[_.amount.notnull()]).verdict
        == sv.Verdict.UNPROVED
    )


def test_preconditions_are_checked_on_data():
    with pytest.raises(PreconditionError, match="amount >= 0"):
        doubled(bound_orders([(1, "ada", -3)]))
    doubled(bound_orders([(1, "ada", 30)]))


def test_runtime_fallback_checks_unproved_postconditions():
    @sv.transform(ensures=[_.amount < 100], on_unproved="check")
    def passthrough(orders):
        return orders.select(orders.amount)

    passthrough(bound_orders([(1, "ada", 30)]))
    with pytest.raises(PostconditionError):
        passthrough(bound_orders([(1, "ada", 300)]))


def test_report_run_checks_the_postconditions_left_to_the_output():
    """#4267: `on_unproved="check"` lets a node's report run; the run checks
    the unproved postcondition on its result and withholds a result that
    breaks it."""
    pa = pytest.importorskip("pyarrow")

    @sv.transform(ensures=[sv.unique("id")], on_unproved="check")
    def ids(t):
        return t.select(t.id)

    node = ids(sv.io.StaticSource(pa.table({"id": [1, 2]}), name="t"))
    assert [c.checked for c in node.report.ensures] == [True]
    con = sv.connect("duckdb")
    con.put("t", pa.table({"id": [1, 2]}))
    assert node.report.run(con).column("id").to_pylist() == [1, 2]
    con.put("t", pa.table({"id": [1, 1]}))
    with pytest.raises(PostconditionError, match=r"1 output row\(s\) violate unique\(id\)"):
        node.report.run(con)


def test_a_function_condition_is_proved_again_when_its_state_changes():
    """#4325: a function condition whose captured state changed since states
    another condition, so it is proved again, not checked under the old
    proof."""
    pa = pytest.importorskip("pyarrow")
    low = {"a": 0}

    def above(t):
        return t.a > low["a"]

    @sv.transform(requires={"t": [above]}, ensures=[_.a > 0])
    def keep(t):
        return t.select("a")

    con = sv.connect("duckdb")
    con.put("t", pa.table({"a": [5]}))
    assert keep(con.table("t")).to_pyarrow().column("a").to_pylist() == [5]
    low["a"] = -100
    con.put("t", pa.table({"a": [-1]}))
    with pytest.raises(VerificationError, match=r"not proved: \(_\.a > 0\)"):
        keep(con.table("t"))
    low["a"] = 0  # the first state again: its proof is the cached one
    con.put("t", pa.table({"a": [7]}))
    assert keep(con.table("t")).to_pyarrow().column("a").to_pylist() == [7]


def test_a_consumer_assumes_what_its_producer_proved_not_what_its_function_says_now():
    """#4470: the producer proved `x >= 0`, with `limit` 0. Its guarantee is
    that condition as proved, so a consumer composed after `limit` became 10
    doesn't assume `x >= 10`."""
    t = ibis.table({"x": "int64"}, name="t")
    limit = 0

    def positive(u):
        return u.x >= limit

    @sv.transform(ensures=[positive])
    def producer(u):
        return u.filter(u.x >= 0)

    @sv.transform(ensures=[_.x >= 10])
    def consumer(u):
        return u.select("x")

    out = producer(t)
    limit = 10
    with pytest.raises(VerificationError, match=r"not proved: \(_\.x >= 10\)"):
        consumer(out)


class _AtLeast:
    """A condition object of the user's own class, reading class state."""

    limit = 0

    def __call__(self, u):
        return u.x >= self.limit


def _stateful_conditions():
    """`x >= limit` as a callable object and as an `sv.approx` of a closure,
    with a function that sets `limit`."""
    low = {"x": 0}

    def at_least(limit):
        _AtLeast.limit = low["x"] = limit

    return at_least, [_AtLeast(), sv.approx(lambda u: u.x >= low["x"], abs=0.1)]


@pytest.mark.parametrize("which", [0, 1], ids=["callable object", "approx of a closure"])
def test_every_stateful_condition_is_proved_again_when_its_state_changes(which):
    """#4325 for each other kind of function condition: a callable object and
    an `sv.approx` of a closure state another condition once their state
    changes, so the cached proof isn't reused."""
    pa = pytest.importorskip("pyarrow")
    at_least, conds = _stateful_conditions()

    # -1, not 0: the approx relaxes `x >= 0` to `x >= -0.1`.
    @sv.transform(requires={"t": [conds[which]]}, ensures=[_.x >= -1])
    def keep(t):
        return t.select("x")

    con = sv.connect("duckdb")
    con.put("t", pa.table({"x": [5.0]}))
    at_least(0)
    try:
        keep(con.table("t"))
        at_least(-100)
        con.put("t", pa.table({"x": [-2.0]}))
        with pytest.raises(VerificationError, match=r"not proved: \(_\.x >= -1\)"):
            keep(con.table("t"))
    finally:
        at_least(0)


@pytest.mark.parametrize("which", [0, 1], ids=["callable object", "approx of a closure"])
def test_a_consumer_assumes_every_stateful_condition_as_proved(which):
    """#4470 for each other kind of function condition: the producer's
    guarantee is the condition as proved, before `limit` became 10."""
    t = ibis.table({"x": "float64"}, name="t")
    at_least, conds = _stateful_conditions()

    @sv.transform(ensures=[conds[which]])
    def producer(u):
        return u.filter(u.x >= 0)

    @sv.transform(ensures=[_.x >= 9])
    def consumer(u):
        return u.select("x")

    at_least(0)
    try:
        out = producer(t)
        at_least(10)
        with pytest.raises(VerificationError, match=r"not proved: \(_\.x >= 9\)"):
            consumer(out)
    finally:
        at_least(0)


def test_verify_reads_a_function_condition_once():
    """Codex on #4437: the proof and the later check of the inputs state one
    reading of the function, here one that changes on every call."""
    pa = pytest.importorskip("pyarrow")
    cuts = iter([0])
    t = ibis.table({"x": "int64"}, name="t")
    report = sv.verify(
        t.select("x"), requires={"t": [lambda q: q.x > next(cuts, -100)]}, ensures=[_.x > 0]
    )
    assert report.verdict == sv.Verdict.PROVED
    con = sv.connect("duckdb")
    con.put("t", pa.table({"x": [-1]}))
    with pytest.raises(PreconditionError):
        report.check_inputs(con)


def test_a_transform_reads_each_function_condition_once_per_call():
    """Codex on #4437: the cache key, the proof and the guarantee of a call
    state one reading of the function, here one that changes on every call."""
    t = ibis.table({"x": "int64"}, name="t")
    cuts = iter([10, 0])

    @sv.transform(ensures=[lambda q: q.x >= next(cuts, 10)])
    def nonneg(u):
        return u.filter(u.x >= 0)

    @sv.transform(ensures=[_.x >= 10])
    def consumer(u):
        return u.select("x")

    with pytest.raises(VerificationError):
        nonneg(t)  # reads x >= 10
    out = nonneg(t)  # reads x >= 0, and guarantees that
    with pytest.raises(VerificationError, match=r"not proved: \(_\.x >= 10\)"):
        consumer(out)
    with pytest.raises(VerificationError):
        nonneg(t)  # reads x >= 10 again: the first call's failed proof


def test_a_report_run_checks_a_function_postcondition_as_verified():
    """Codex on #4437: `Report.run` checks the postcondition left to the
    output as the transform read it, not as the function reads it now."""
    pa = pytest.importorskip("pyarrow")
    limit = {"a": 0.1}
    data = pa.table({"g": [1, 1, 1], "x": [0.1, 0.1, 0.1]})

    @sv.transform(
        requires=[_.x.between(0, 0.1), _.x.notnull(), sv.max_rows(10)],
        ensures=[sv.equivalent(floats=sv.within(abs=1e-3)), lambda q: q.a <= limit["a"]],
        on_unproved="check",
    )
    def means(t):
        return t.group_by("g").aggregate(a=t.x.mean())

    node = means(sv.io.StaticSource(data, name="t"))
    limit["a"] = 1
    con = sv.connect("duckdb")
    con.put("t", data)
    with pytest.raises(PostconditionError):
        node.report.run(con)


def test_a_requirement_on_a_derived_input_is_assumed_as_proved():
    """Codex on #4437: a transform's requirement on another expression's
    result is what a consumer assumes, as it read when applied."""
    limit = {"x": 0}
    t = ibis.table({"x": "int64"}, name="t")

    @sv.transform(requires={"u": [lambda q: q.x >= limit["x"]]})
    def proj(u):
        return u.select("x")

    out = proj(t.filter(t.x >= 0))
    limit["x"] = 10

    @sv.transform(requires={"v": [_.x >= 10]})
    def consumer(v):
        return v.select("x")

    with pytest.raises(VerificationError):
        consumer(out)


def test_a_transform_proves_again_under_its_sql_steps_semantics():
    """#4472: under DuckDB's semantics the average's sum order is open, so the
    bound is not proved; a portable proof of the same SQL isn't reused."""
    t = ibis.table({"g": "int64", "x": "float64"}, name="t")

    @sv.transform(
        requires={"t": ["x >= 0", "x <= 0.1", "x IS NOT NULL", "g IS NOT NULL"]},
        ensures=["a <= 0.1"],
    )
    def agg(t, semantics):
        return sv.sql(
            "SELECT g, AVG(x) AS a FROM t GROUP BY g", tables={"t": t}, semantics=semantics
        )

    agg(t, "portable")
    with pytest.raises(VerificationError):
        agg(t, "duckdb")


def test_a_postcondition_resting_on_ignored_floats_is_checked_not_guaranteed():
    """#4471: `a <= 0.1` is proved up to the floats the observation ignores,
    not portably, so "check" checks it on the data, where DuckDB's mean of
    three 0.1s is 0.10000000000000002."""
    pa = pytest.importorskip("pyarrow")

    @sv.transform(
        requires=[_.x.between(0, 0.1), _.x.notnull(), sv.max_rows(10)],
        ensures=[sv.equivalent(floats=sv.within(abs=1e-3)), _.a <= 0.1],
        on_unproved="check",
    )
    def means(t):
        return t.group_by("g").aggregate(a=t.x.mean())

    con = sv.connect("duckdb")
    con.put("t", pa.table({"g": [1, 1, 1], "x": [0.1, 0.1, 0.1]}))
    with pytest.raises(PostconditionError, match=r"violate \(_\.a <= 0\.1\)"):
        means(con.table("t"))
    assert means.report is not None
    (a,) = means.report.ensures
    assert a.proved and not a.portable


def test_a_postcondition_resting_on_ignored_floats_is_no_guarantee():
    """#4471, where nothing raises first: a postcondition proved only up to
    the floats the observation ignores is left out of the guarantees."""
    from sverify.contracts import UnprovedWarning, provenance

    t = ibis.table({"g": "int64", "x": "float64"}, name="t")

    @sv.transform(
        requires=[_.x.between(0, 0.1), _.x.notnull(), sv.max_rows(10)],
        ensures=[sv.equivalent(floats=sv.within(abs=1e-3)), _.a <= 0.1],
        on_unproved="warn",
    )
    def means(t):
        return t.group_by("g").aggregate(a=t.x.mean())

    with pytest.warns(UnprovedWarning):
        out = means(t)
    prov = provenance(out)
    assert prov is not None and prov.guarantees == []


def test_a_link_does_not_prove_what_the_producers_observation_ignores():
    """#4623: `means` guarantees its output only within 1e-3, so `a <= 0.1`
    on it is not proved by the link, and `use` checks it on the data. DuckDB
    gives a mean of three 0.1s as 0.10000000000000002."""
    import pyarrow as pa

    from sverify.contracts import UnprovedWarning

    @sv.transform(
        requires=[_.x.between(0, 0.1), _.x.notnull(), sv.max_rows(10)],
        ensures=[sv.equivalent(floats=sv.within(abs=1e-3)), _.a <= 0.1],
        on_unproved="warn",
    )
    def means(t):
        return t.group_by("g").aggregate(a=t.x.mean())

    @sv.transform(requires={"m": [_.a <= 0.1]}, on_unproved="check")
    def use(m):
        return m.select("a")

    con = sv.connect()
    con.put("t", pa.table({"g": [1, 1, 1], "x": [0.1, 0.1, 0.1]}))
    with pytest.warns(UnprovedWarning):
        m = means(con.table("t"))
    with pytest.raises(PreconditionError, match=r"1 row\(s\) of m violate"):
        use(m)


def test_checks_on_data_do_not_warn_through_pandas():
    # Ibis 12 converts `execute()`'s scalar through pandas, which warns under
    # pandas 3.1 (#479): the counts are fetched through Arrow.
    pandas_errors = pytest.importorskip("pandas.errors")
    with warnings.catch_warnings():
        warnings.simplefilter("error", getattr(pandas_errors, "Pandas4Warning", FutureWarning))
        warnings.filterwarnings("error", message="The 'future.infer_string' option")
        con = sv.connect()
        schema = ibis.schema({"id": "int64", "amount": "int64"})
        con.create("orders_479", schema, [(1, 30), (1, 300)])

        @sv.transform(ensures=[_.amount < 100], on_unproved="check")
        def passthrough(orders):
            return orders.select("id", "amount")

        with pytest.raises(PostconditionError):
            passthrough(con.table("orders_479")).to_pyarrow()
        t = con.table("orders_479")
        assert violations(t, sv.unique("id")) == 1
        assert violations(t, sv.max_rows(1)) == 1
        assert violations(t, _.amount < 100) == 1


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
def test_a_condition_plan_counts_as_ibis_does(engine: str) -> None:
    """The condition's plan, run on the engine, counts the rows where it is
    not TRUE inside the engine, as the Ibis path does: FALSE and NULL both
    break it, and a SQL condition too (#881 1.7)."""
    pytest.importorskip(f"sverify_{engine}")
    con = sv.connect(engine)
    schema = ibis.schema({"x": "int64", "s": "string"})
    con.create("t", schema, [(-1, "a"), (None, None), (5, "b"), (7, "c")])
    t = con.table("t")
    for cond, n in ((_.x >= 0, 2), (_.s.notnull(), 1), ("x > 6", 3)):
        assert violations(t, cond) == violations(t, cond, engine) == n, cond


# Soundness on data: whatever Lean proves must hold on any input that satisfies
# the preconditions.
CONTRACTS = [
    (
        {"orders": [_.amount >= 0, _.id.notnull()]},
        lambda o: o.filter(o.amount > 10).select(o.id, d=o.amount * 2 - 3),
        [_.d > 15, _.d.notnull(), _.id.notnull(), _.d >= 19, _.d > 19, _.d != 0, _.d == 19],
    ),
    (
        {"orders": [_.amount <= 50]},
        lambda o: o.filter(o.amount >= -5).select(n=-o.amount, s=o.amount - 7),
        [_.n >= -50, _.n <= 5, _.s <= 43, _.s >= -12, _.n.notnull(), _.n > -50],
    ),
    (
        {"orders": []},
        lambda o: o.filter(o.amount == 7).select(z=o.amount * 0, e=o.amount),
        [_.z == 0, _.e == 7, _.e != 8, _.e == 8, _.z != 0],
    ),
]
#: The contracts' edges besides any amount, so each filter keeps rows (#3729).
amounts = st.one_of(st.none(), st.integers(-100, 100), st.sampled_from([-5, 0, 7, 10, 11, 50]))


@pytest.mark.parametrize("engine", ["duckdb", "polars"])
@pytest.mark.parametrize("index", range(len(CONTRACTS)))
@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=st.data())
def test_proved_postconditions_hold_on_data(index, engine, data):
    requires, make, ensures = CONTRACTS[index]
    report = sv.verify(make(orders), requires=requires, ensures=ensures)
    assert any(c.proved for c in report.ensures)
    rows = data.draw(
        st.lists(st.tuples(st.integers(0, 5) | st.none(), st.just("ada"), amounts), min_size=1)
    )
    # The rows that meet the preconditions (row conditions all): the others
    # are dropped, not the whole draw (#3729).
    table = bound_orders(rows)
    for c in requires["orders"]:
        table = table.filter(c)
    result = make(table)
    for cond, checked in zip(ensures, report.ensures, strict=True):
        if checked.proved:
            assert violations(result, cond, engine) == 0, checked.label


# IoT: per-sensor cleaning, a wide join on time, and a two-step window.
ERR, STEP = -9999, 60
sensor1 = ibis.table({"ts": "int64", "value": "int64"}, name="sensor1")
sensor2 = ibis.table({"ts": "int64", "value": "int64"}, name="sensor2")


def iot_windows(s1, s2):
    a = s1.filter((s1.value != ERR) & s1.value.notnull())
    b = s2.filter((s2.value != ERR) & s2.value.notnull())
    wide = a.join(b, a.ts == b.ts).select(ts=a.ts, s1=a.value, s2=b.value)
    w0, w1 = wide.view(), wide.view()
    return w0.join(w1, w1.ts == w0.ts + STEP).select(
        t0=w0.ts, t1=w1.ts, a0=w0.s1, a1=w1.s1, b0=w0.s2, b1=w1.s2
    )


IOT_ENSURES = [
    _.t1 - _.t0 == STEP,
    _.t1 > _.t0,
    _.t0.notnull(),
    _.a0 != ERR,
    _.a1 != ERR,
    _.b0 != ERR,
    _.b1.notnull(),
    _.t1 - _.t0 == 2 * STEP,  # wrong on purpose
]


def test_iot_windows_are_proved_complete_and_consecutive():
    report = sv.verify(iot_windows(sensor1, sensor2), ensures=IOT_ENSURES)
    assert [c.proved for c in report.ensures] == [True] * 7 + [False]
    assert report.ensures[-1].value == "FALSE"


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=st.data())
def test_iot_proved_postconditions_hold_on_data(data):
    readings = st.lists(
        st.tuples(st.sampled_from([0, 60, 120, 180, 300]), st.sampled_from([None, ERR, 1, 7, 42])),
        max_size=8,
    )
    db = sv.connect()
    for name in ["sensor1", "sensor2"]:
        db.create(name, sensor1.schema(), data.draw(readings))
    report = sv.verify(iot_windows(sensor1, sensor2), ensures=IOT_ENSURES)
    result = iot_windows(db.table("sensor1"), db.table("sensor2"))
    for cond, checked in zip(IOT_ENSURES, report.ensures, strict=True):
        if checked.proved:
            assert violations(result, cond) == 0, checked.label


KEYS = {"sensor1": [sv.unique("ts")], "sensor2": [sv.unique("ts")]}


def test_keys_flow_through_joins_and_windows():
    report = sv.verify(
        iot_windows(sensor1, sensor2),
        requires=KEYS,
        ensures=[sv.unique("t0"), sv.unique("t0", "a0"), sv.unique("a0")],
    )
    assert [c.proved for c in report.ensures] == [True, True, False]
    # Without a key on sensor2, duplicate readings could duplicate windows.
    report = sv.verify(
        iot_windows(sensor1, sensor2),
        requires={"sensor1": [sv.unique("ts")]},
        ensures=[sv.unique("t0")],
    )
    assert report.verdict == sv.Verdict.UNPROVED


def test_unique_precondition_is_checked_on_data():
    @sv.transform(requires={"orders": [sv.unique("id")]}, ensures=[sv.unique("id")])
    def big(orders):
        return orders.filter(orders.amount > 10)

    with pytest.raises(PreconditionError, match="unique"):
        big(bound_orders([(1, "ada", 30), (1, "bob", 40)]))
    big(bound_orders([(1, "ada", 30), (2, "bob", 40)]))
    assert big.report is not None and big.report.verdict == sv.Verdict.PROVED


@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(data=st.data())
def test_proved_keys_hold_on_data(data):
    readings = st.lists(
        st.tuples(st.sampled_from([0, 60, 120, 180, 240]), st.sampled_from([None, ERR, 1, 7])),
        max_size=5,
        unique_by=lambda r: r[0],
    )
    db = sv.connect()
    for name in ["sensor1", "sensor2"]:
        db.create(name, sensor1.schema(), data.draw(readings))
    result = iot_windows(db.table("sensor1"), db.table("sensor2"))
    assert violations(result, sv.unique("t0")) == 0


# -- hints that name the bound to add (#379) ------------------------------------


SAMPLES = ibis.table(
    {"host": "string", "ts": "timestamp", "day": "date", "cpu": "int64"}, name="samples"
)


@pytest.mark.parametrize(
    ("expr", "col", "low", "high"),
    [
        (
            SAMPLES.select(m=(SAMPLES.ts + ibis.interval(days=1)).truncate("M")),
            "ts",
            datetime(2000, 1, 1),
            datetime(2100, 1, 1),
        ),
        (
            SAMPLES.select(m=(SAMPLES.day + ibis.interval(days=1)).truncate("M")),
            "day",
            date(2000, 1, 1),
            date(2100, 1, 1),
        ),
    ],
)
def test_a_truncation_hint_names_the_bounds_that_clear_it(expr, col, low, high):
    # Inferred (#244), needed by default (#655); without inference, the
    # issue's hint names them. A column read lies in 0001 to 9999 by its type
    # (D32), so the truncation is of a computed value.
    assert sv.verify(expr, on_inferred="ignore").verdict == sv.Verdict.PROVED
    assert sv.verify(expr).verdict == sv.Verdict.UNPROVED
    report = sv.verify(expr, on_inferred="off")
    [issue] = report.errors
    assert issue.kind == "overflow" and issue.hint is not None
    hint = issue.hint
    assert f"`_.{col}.isnull() | (_.{col} " in hint and "the requires of 'samples'" in hint
    assert OVERFLOW_HINT not in str(report)  # the hint covers the overflow
    bounded = sv.verify(expr, requires={"samples": [_[col] >= low, _[col] < high]})
    assert not bounded.issues


def test_a_sum_hint_proposes_a_bound_and_the_largest_group():
    expr = SAMPLES.group_by("host").aggregate(total=_.cpu.sum())
    [hint] = sv.verify(expr)._hints
    assert hint.startswith("SUM of `cpu`: the job checks the sum as it runs. To prove it, bound it")
    assert "in `requires` of samples" in hint
    assert "`_.cpu <= 1_000_000_000` and `_.cpu >= -1_000_000_000`" in hint
    assert "up to 9,223,372,036 rows" in hint
    [hint] = sv.verify(expr, requires={"samples": [_.cpu >= 0, _.cpu <= 100]})._hints
    assert "it is in [0, 100]" in hint and "up to 92,233,720,368,547,758 rows" in hint
    # The example cap is one anyone would write, below the largest that proves it.
    assert "a row cap in `requires` of samples proves it: `sv.max_rows(1_000_000_000)`" in hint
    assert "92_233_720_368_547_758" not in hint
    # With a row cap, the sum is proved to fit.
    cap = sv.max_rows(1_000_000_000)
    proved = sv.verify(expr, requires={"samples": [_.cpu >= 0, _.cpu <= 100, cap]})
    assert not proved.issues and not proved.assumed


def test_an_overflow_of_two_columns_suggests_a_split():
    report = sv.verify(SAMPLES.select(d=SAMPLES.cpu * SAMPLES.cpu))
    [issue] = report.errors
    assert issue.hint is not None and issue.hint.startswith("no single bound rules it out")
    assert report._inferred == {} and not report._hints
    assert OVERFLOW_HINT not in str(report)


def test_a_date_beyond_year_9999_is_described_without_overflow():
    # A DATE cast from a TIMESTAMP ranges past what Python's `date` holds (#435).
    jobs = ibis.table({"started_at": "!timestamp"}, name="jobs")
    sql = "SELECT CAST(started_at AS DATE) AS day, count(*) AS n FROM jobs GROUP BY day"
    facts = sv.verify(sql, tables={"jobs": jobs.schema()}).facts
    assert str(facts["day"]) == "any date"
    assert (facts["day"].lower, facts["day"].upper) == (None, None)


def test_sql_facts_describe_timestamps_and_dates():
    # The lift knows the SQL's types: no integer codes in the facts (#452).
    t = ibis.table({"host": "string", "minute": "timestamp", "day": "date"}, name="t")
    facts = sv.verify("SELECT host, minute, day FROM t", tables={"t": t.schema()}).facts
    ibis_facts = sv.verify(t.select("host", "minute", "day")).facts
    # The same values and the same words (`ColumnFacts` compares no text).
    assert facts == ibis_facts
    assert {c: str(f) for c, f in facts.items()} == {c: str(f) for c, f in ibis_facts.items()}
    assert str(facts["minute"]) == "any timestamp or NULL"
    assert str(facts["day"]) == "any date or NULL"
    assert facts["minute"] == ColumnFacts(nullable=True)
    bounded = sv.verify(
        "SELECT minute FROM t WHERE minute >= TIMESTAMP '2026-01-01 00:00:00'",
        tables={"t": t.schema()},
    ).facts
    assert str(bounded["minute"]) == "a timestamp ≥ 2026-01-01 00:00:00"
    assert bounded["minute"].lower == datetime(2026, 1, 1)


def test_a_bound_on_abs_bounds_the_value():
    # `abs(x) < c` bounds `x` between `-c` and `c`, so a window SUM or AVG of
    # it raises no domain error, as under `x.between(-c, c)`.
    t = ibis.table({"k": "int64", "ts": "int64", "x": "float64"}, name="t")
    w = ibis.window(group_by="k", order_by="ts", preceding=1, following=0)
    for cond, shown in [
        (_.x.abs() < 1e300, "a double > -1e+300 and < 1e+300"),
        (_.x.abs() <= 1e300, "a double ≥ -1e+300 and ≤ 1e+300"),
    ]:
        for agg in (t.x.sum(), t.x.mean()):
            report = sv.verify(
                t.mutate(s=agg.over(w)), requires={"t": [cond, _.x.notnull()]}, ensures=[]
            )
            assert not report.issues
            assert str(report.facts["x"]) == shown


def test_contracts_re_exports_no_public_name():
    """`sverify.contracts` is internal and re-exports nothing it imports
    (#2622): a public name of `sverify`, `sverify.types`, `sverify.io` or
    `sverify.errors` is importable from it only where it is defined there."""
    import sverify.contracts
    import sverify.errors
    import sverify.io
    import sverify.types

    public = {*sv.__all__, *sverify.types.__all__, *sverify.io.__all__, *sverify.errors.__all__}
    imported = {
        name
        for name in public
        if hasattr(sverify.contracts, name)
        and getattr(getattr(sverify.contracts, name), "__module__", None) != "sverify.contracts"
    }
    assert imported == set()
    for name in ("unique", "Report", "Unique", "Lenses", "Issue"):
        with pytest.raises(ImportError, match=f"cannot import name '{name}'"):
            exec(f"from sverify.contracts import {name}")


def test_a_defaulted_input_has_its_preconditions_checked() -> None:
    """#4475 X5: an input the function takes by default is checked like a
    given one."""
    pa = pytest.importorskip("pyarrow")
    con = sv.connect()
    con.put("t", pa.table({"id": [1, 1, 2]}))
    table = con.table("t")

    @sv.transform(requires={"x": [sv.unique("id")]}, ensures=[sv.unique("id")])
    def keyed(x=table):
        return x.select("id")

    for call in (keyed, lambda: keyed(table)):
        with pytest.raises(PreconditionError, match=r"1 row\(s\) of x violate unique\(id\)"):
            call()


def test_a_table_replaced_with_another_schema_is_taken_again() -> None:
    """#4475 X22: a proof from the old table's NOT NULL would not hold of
    the new table's rows."""
    pa = pytest.importorskip("pyarrow")
    con = sv.connect()
    strict = pa.schema([pa.field("id", pa.int64(), nullable=False)])
    con.put("t", pa.table({"id": [1, 2]}, schema=strict))
    old = con.table("t")
    con.put("t", pa.table({"id": pa.array([1, None], pa.int64())}))
    keep = sv.transform(ensures=[_.id.notnull()])(lambda x: x.select("id"))
    with pytest.raises(ValueError, match=r"table 't' was replaced .* con.table\('t'\)"):
        keep(old)
    with pytest.raises(VerificationError):
        keep(con.table("t"))


def test_a_replaced_table_loses_its_metadata_facts() -> None:
    """#4475 X6: the facts a table format's metadata gave about a table
    don't discharge its replacement's preconditions."""
    pa = pytest.importorskip("pyarrow")
    from sverify import contracts
    from sverify.io import Fact

    con = sv.connect()
    con.put("t", pa.table({"x": pa.array([5], pa.int64())}))
    contracts.register_facts(con, "t", [Fact("x IS NOT NULL", "Delta constraint")])
    assert contracts.table_facts(con.table("t"))
    con.put("t", pa.table({"x": pa.array([None], pa.int64())}))
    assert contracts.table_facts(con.table("t")) is None
    need = sv.transform(requires={"x": [_.x.notnull()]})(lambda x: x)
    with pytest.raises(PreconditionError):
        need(con.table("t"))


def test_a_postcondition_states_the_nullability_of_the_facts_it_reports() -> None:
    """#4475 X41: with the inferred NOT NULL withdrawn, `nullable` follows
    the facts the report keeps."""
    t = ibis.table({"x": "int64"}, name="t")
    r = sv.verify(t.select("x"), ensures=[_.x * 0 == 0], on_inferred="error")
    assert r.facts["x"].nullable
    assert r.ensures[0].nullable == ("x",)


def test_a_variadic_parameter_checks_its_tables_preconditions() -> None:
    """#4502 Z5: each table of a `*args` takes the parameter's `requires`."""
    pa = pytest.importorskip("pyarrow")
    con = sv.connect()
    con.put("t", pa.table({"x": [-1, 2]}))

    @sv.transform(requires={"ts": [_.x > 0]})
    def first(*ts):
        return ts[0]

    with pytest.raises(PreconditionError, match=r"1 row\(s\) of ts violate"):
        first(con.table("t"))


def test_a_contracted_transform_checks_its_options_as_the_decorator_does() -> None:
    """#4502 Z32: `ContractedTransform` refuses what `sv.transform` refuses."""
    from sverify.contracts import ContractedTransform

    with pytest.raises(ValueError, match="on_unproved must be"):
        ContractedTransform(lambda t: t, on_unproved="sometimes")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="check_requires=False turns off"):
        ContractedTransform(lambda t: t, check_requires=False, on_violation="quarantine")


def test_a_negative_counterexamples_budget_is_refused() -> None:
    """#4502 Z79: as `SVERIFY_COUNTEREXAMPLES` is."""
    t = ibis.table({"x": "int64"}, name="t")
    with pytest.raises(ValueError, match="counterexamples must be 0 or more"):
        sv.verify(t, counterexamples=-1)


def test_a_budget_below_three_still_searches() -> None:
    """#4502 Z78: the budget is spread over the three input sizes."""
    t = ibis.table({"x": "!int64"}, name="t")  # every row breaks the postcondition
    report = sv.verify(t, ensures=[_.x.isnull()], counterexamples=1)
    assert report.ensures[0].counterexample is not None


def test_two_identity_transforms_keep_their_own_proofs() -> None:
    """#4498 Z3: each identity transform's result is its own, so the second
    does not replace the first's proof."""
    pa = pytest.importorskip("pyarrow")
    from sverify.contracts import provenance
    from sverify.io import StaticSource

    bad = sv.transform(ensures=["x > 0"], on_unproved="warn")(lambda t: t)
    ok = sv.transform()(lambda t: t)
    src = StaticSource(pa.table({"x": [-1]}), name="t")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        a, b = src.pipe(bad), src.pipe(ok)
        assert [n.report and n.report.verdict for n in (a, b)] == ["unproved", "proved"]
        t = ibis.table({"x": "int64"}, name="t")
        first, second = bad(t), ok(t)
    assert [p and p.transform for p in map(provenance, (first, second))] == [bad, ok]
    assert provenance(t) is None  # the input itself carries no proof


def test_a_stacked_transform_keeps_and_proves_its_own_contract() -> None:
    """#4502 Z6: the outer `ensures` are not replaced by the inner's."""

    @sv.transform(ensures=[_.x >= 5])
    @sv.transform(ensures=[_.x >= 0])
    def f(t):
        return t.filter(t.x >= 0)

    assert [str(c) for c in f.ensures] == ["(_.x >= 5)"]
    with pytest.raises(VerificationError):
        f(ibis.table({"x": "int64"}, name="t"))


#: One BIGINT the preconditions pin to its largest value.
_AT_MAX = ["x = 9223372036854775807"]


def _ensure(ensure: str, requires: list[str], **kw) -> Postcondition:
    (c,) = sv.verify(
        "SELECT x, y FROM t",
        tables={"t": {"x": "BIGINT NOT NULL", "y": "BIGINT NOT NULL"}},
        requires=requires,
        ensures=[ensure],
        **kw,
    ).ensures
    return c


@pytest.mark.parametrize("ensure", ["x + 1 > 0", "x * 2 > 0"])
def test_a_postcondition_that_overflows_is_not_proved(ensure):
    """On the one row `x = 2**63 - 1` allows, `x + 1` and `x * 2` overflow: the
    condition has no value there, so it is not proved, though it is TRUE in
    the integers (#4469, ruling 475). The reason names the operation."""
    c = _ensure(ensure, _AT_MAX)
    assert (c.proved, c.reason) == (False, "may_raise")
    assert "overflow in `(x " in c.why
    # Neither another order of ties nor the engines' doubles would prove it.
    assert not c.ties and not c.robust


def test_a_bounded_postcondition_with_arithmetic_stays_proved():
    assert _ensure("x + 1 > 0", ["x >= 0", "x <= 100"]).proved


def test_a_postcondition_dividing_by_a_column_that_may_be_zero_is_not_proved():
    c = _ensure("x / y >= 0", ["x >= 0", "y >= 0", "y <= 10"])
    assert (c.proved, c.reason) == (False, "may_raise")
    assert _ensure("x / y >= 0", ["x >= 0", "y >= 1", "y <= 10"]).proved


def test_an_overflow_to_infinity_is_a_value_under_duckdb():
    """DuckDB's lens reads a double's overflow to ±inf as the value (ruling 475
    K2): `d * 2 >= 0` stays proved there, and not under the portable semantics,
    where it raises."""

    def check(semantics: str) -> Postcondition:
        (c,) = sv.verify(
            "SELECT d FROM t",
            tables={"t": {"d": "DOUBLE NOT NULL"}},
            requires=["d >= 0", "d <= 1.7976931348623157e308"],
            ensures=["d * 2 >= 0"],
            semantics=semantics,
        ).ensures
        return c

    assert check("duckdb").proved
    assert check("portable").reason == "may_raise"


def test_an_overflowing_predicate_discharges_no_precondition():
    """Metadata that pins `x` to its largest value proves no precondition
    whose own arithmetic overflows there (`_prove_from`, ruling 475 K4)."""
    t = ibis.table({"x": "int64"}, name="orders")
    contracts._proved_from.clear()
    assert contracts._prove_from(t, ["x IS NOT NULL", *_AT_MAX], [_.x + 1 > 0, _.x > 0]) == (
        False,
        True,
    )


def test_concurrent_verify_calls_return_their_own_reports(monkeypatch) -> None:
    """#4502 Z7: two `verify` calls on one transform, run at once, each return
    the report of their own inputs. Each call waits for the other just before
    it returns, after both have proved."""
    import contextlib
    import threading

    @sv.transform(ensures=[_.a.notnull()])
    def keep(t):
        return t

    meet = threading.Barrier(2)
    real = contracts._register

    def waits(*args, **kwargs):
        real(*args, **kwargs)
        with contextlib.suppress(threading.BrokenBarrierError):
            meet.wait(timeout=2)

    monkeypatch.setattr(contracts, "_register", waits)
    got: dict[str, object] = {}

    def verify(dtype: str) -> None:
        got[dtype] = keep.verify({"a": dtype}).inputs["t"]["a"]

    threads = [threading.Thread(target=verify, args=(d,)) for d in ("int64", "float64")]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert {d: str(t) for d, t in got.items()} == {"int64": "int64", "float64": "float64"}


def test_a_precondition_on_a_table_the_query_does_not_read() -> None:
    """A table the transform takes and does not read, with a precondition of its
    own, is proved like any other: its schema comes with the call (#6013)."""

    @sv.transform(requires={"customers": [_.name.notnull()]})
    def one(orders, customers):
        return orders.select("id", "amount")

    one(orders, customers)


@pytest.mark.parametrize("engine", DUCKDB_POLARS)
@pytest.mark.parametrize(
    "condition, bad",
    [(_.reg.notnull(), (2, None)), (_.cid < 50, (99, "b")), (sv.unique("cid"), (1, "b"))],
    ids=["not null", "range", "unique"],
)
def test_a_table_the_query_does_not_read_is_checked_at_each_refresh(
    tmp_path, condition, bad, engine
) -> None:
    """#6013: at the first build, for a new batch and after a restart; nothing is written."""
    pytest.importorskip("deltalake")
    from sverify.io import Changes, DeltaSink, DeltaSource, StaticSource

    schema = pa.schema([("cid", pa.int64()), ("reg", pa.string())])

    def region(cid, reg):
        return pa.table({"cid": [cid], "reg": [reg]}, schema)

    @sv.transform(requires={"c": [condition]})
    def one(o, c):
        return o.select("id", "amt")

    o = StaticSource(pa.table({"id": [1], "amt": [1]}), name="o")
    c = StaticSource(region(1, "a"), name="c")
    node = one(o, c).write(DeltaSink(str(tmp_path / "out")))
    node.refresh(engine=engine)
    o.apply(Changes(inserts=pa.table({"id": [2], "amt": [2]})))
    c.apply(Changes(inserts=region(*bad)))
    for job in (node, one(o, c).write(DeltaSink(str(tmp_path / "out")))):
        with pytest.raises(PreconditionError):
            job.refresh(engine=engine)
        assert DeltaSource(str(tmp_path / "out")).snapshot().table.num_rows == 1
    first = one(o, c).write(DeltaSink(str(tmp_path / "new")))
    with pytest.raises(PreconditionError):
        first.refresh(engine=engine)
    c.apply(Changes(deletes=region(*bad)))
    node.refresh(engine=engine)
    assert DeltaSource(str(tmp_path / "out")).snapshot().table.num_rows == 2
