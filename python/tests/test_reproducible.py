"""What a rerun must reproduce (`q_det`, #444 D20): the engine's run-to-run
variation (the `"rerun"` column of its choices) must refine the observation
the consumer requires, or the route is refused."""

from __future__ import annotations

import ibis
import pyarrow as pa
import pytest
from deltalake import DeltaTable
from ibis import _

import sverify as sv
from _pipelines import make_orders
from sverify import routes
from sverify.errors import RouteError
from sverify.io import DeltaSink
from sverify.observation import PLAN_BOUND


@pytest.fixture
def con() -> sv.engine.Connection:
    c = sv.connect()
    c.put("t", pa.table({"k": [1, 1, 2], "x": [0.1, 0.2, 0.3]}))
    return c


def _float_sum(con) -> sv.Report:
    """A double sum with a row cap: Polars's `sum_order` varies between runs
    within the plan's bound (`ObsRow.fsumOrder`), here abs=111.023 and
    rel=2.22045e-10, both proved."""
    t = con.table("t")
    return sv.verify(
        t.group_by("k").aggregate(total=t.x.sum()),
        requires={"t": [_.x.between(0, 1e6), sv.max_rows(1_000_000)]},
    )


def test_a_float_sum_on_polars_streaming(con) -> None:
    """Polars's streaming engine sums in an order that varies between runs:
    a consumer that accepts the plan's bound gets the run, one that needs
    exact values does not. The checker decides (`Realize.rerunCheck`); its
    cases with made-up rows are `#guard`s there."""
    report = _float_sum(con)
    ok = routes.choose(report, "polars", reproducible=sv.equivalent(floats=sv.within(abs=1e3)))
    # The other options' reruns rest on recorded facts, which a proof takes as given.
    assert ok.taken == "translated" and ok.rerun_evidence == "proved"
    assert (
        routes.choose(
            report, "polars", reproducible=sv.equivalent(floats=sv.within(rel=1e-9))
        ).taken
        == "translated"
    )
    exact = routes.choose(report, "polars", reproducible=sv.equivalent())
    assert exact.refused
    assert "a rerun must give the same result" in exact.why
    # Two runs are within twice each run's absolute bound, and the relative bound as it is
    # (#2631).
    assert "two runs on polars are within abs=222.045, rel=2.22045e-10 of each other" in exact.why
    assert exact.reproducible == sv.equivalent()
    # Without a requirement, the route only reports.
    assert routes.choose(report, "polars").taken == "translated"
    with pytest.raises(RouteError, match="rerun must give the same result"):
        report.run(con, "polars", route="auto", reproducible=sv.equivalent())


def test_a_stated_tolerance_against_the_plans_bound(con) -> None:
    """Ruling 281: a stated `reproducible=` stricter than the plan's bound is
    refused, one looser is met, and the sinks' default asks nothing more."""
    report = _float_sum(con)
    strict = sv.equivalent(floats=sv.within(abs=1.0))
    problems, _ = routes.reproducibility(report, "polars", strict)
    assert len(problems) == 1 and "within abs=222.045" in problems[0]
    assert "pass reproducible=sv.equivalent(floats=sv.within(rel=3e-10)) or looser" in problems[0]
    loose = sv.equivalent(floats=sv.within(abs=1e3))
    assert routes.reproducibility(report, "polars", loose) == ([], "proved")
    assert routes.reproducibility(report, "polars", sv.equivalent(floats="plan")) == (
        [],
        "proved",
    )


def test_two_runs_are_within_twice_the_absolute_bound(con) -> None:
    """D20: a stated tolerance holds between runs. Each run is within ε = 111.023 of the
    reference, so two runs are within 2ε of each other: a tolerance with ε ≤ τ < 2ε is
    refused (#2631), and the row cap it suggests meets 2ε."""
    report = _float_sum(con)
    between = routes.choose(report, "polars", reproducible=sv.equivalent(floats=sv.within(abs=150)))
    assert between.refused and "within abs=222.045" in between.why
    cap = int(between.why.split("sv.max_rows(")[1].split(")")[0].replace("_", ""))
    assert 670_000 < cap < 680_000, "the cap scales 150 against 2ε, not ε"
    met = routes.choose(report, "polars", reproducible=sv.equivalent(floats=sv.within(abs=223)))
    assert met.taken == "translated"


def test_the_relative_bound_between_runs_is_the_references(con) -> None:
    """The reference's relative ε is already between two runs (`Epsilon.PairwiseRel`), and
    the rerun check reads it, not `epsilon_by_engine`'s, which is per run against the
    reference (ruling 281 Z6, Q1)."""
    import json

    from sverify.engine import run_checker

    t = con.table("t")
    report = sv.verify(
        t.group_by("k").aggregate(total=t.x.sum()),
        requires={"t": [_.x.between(1, 1e6), sv.max_rows(1_000_000)]},
    )
    code, out, err = run_checker(("--contract",), json.dumps(report._contract))
    assert code in (0, 4), err
    raw = json.loads(out)
    reference = raw["epsilon"]["total"]["rel"]
    per_engine = raw["epsilon_by_engine"]["polars"]["total"]["rel"]
    assert per_engine > 1e3 * reference, "the two sources differ here"
    problems = routes.reproducibility(report, "polars", sv.equivalent())[0]
    # The double SUM's zero is a refusal of its own here (ruling 411).
    (bound,) = [p for p in problems if "rel=" in p]
    assert f"rel={reference:g}" in bound
    assert f"rel={per_engine:g}" not in bound


def test_a_stated_lens_asks_the_checker_once(monkeypatch, con) -> None:
    """The default lenses' answer is the report's own; another lens asks the
    checker once per plan and lenses in a process."""
    from sverify import engine

    report = _float_sum(con)
    routes._rerun_request.cache_clear()
    calls: list[tuple[str, ...]] = []
    run = engine.run_checker

    def counted(flags, stdin):
        calls.append(flags)
        return run(flags, stdin)

    monkeypatch.setattr(engine, "run_checker", counted)
    routes.reproducibility(report, "polars", PLAN_BOUND)
    assert calls == [], "the sinks' default is answered at verify time"
    strict = sv.equivalent(floats=sv.within(abs=1.0))
    first = routes.reproducibility(report, "polars", strict)
    assert first == routes.reproducibility(report, "polars", strict)
    routes.reproducibility(report, "duckdb", strict)
    assert calls == [("--contract",)]
    assert routes._rerun_request.cache_info().hits == 2


def test_an_open_choice_fails_every_requirement(con) -> None:
    """A result not determined up to row order (a LIMIT without an ORDER
    BY, ties) is reproduced by no rerun, however coarse the requirement."""
    t = con.table("t")
    report = sv.verify(t.limit(2))
    assert not report.deterministic
    coarse = sv.equivalent(floats=sv.within(abs=1e9), zeros="canon", elements="multiset")
    for q in (sv.equivalent(), coarse):
        r = routes.choose(report, "duckdb", reproducible=q)
        assert r.refused and "not determined up to row order" in r.why


def test_a_limit_without_order_by_is_refused(con) -> None:
    """A rerun requirement names the LIMIT that leaves the rows open (D24)."""
    t = con.table("t")
    report = sv.verify(t.limit(2))
    assert not report.deterministic
    assert [p.op for p in report._tie_places] == ["fetch"]
    with pytest.raises(RouteError, match="the plan leaves open the fetch at relation 0"):
        report.run(con, "duckdb", route="auto", reproducible=sv.equivalent(rows="multiset"))


@sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1_000]})
def mean_amount(orders):
    return orders.group_by("customer").aggregate(mean=orders.amount.cast("float64").mean())


@sv.transform(requires={"orders": [_.amount >= 0, _.amount < 1_000, sv.max_rows(1_000)]})
def capped_mean(orders):
    return orders.group_by("customer").aggregate(mean=orders.amount.cast("float64").mean())


@pytest.mark.polars_uninspectable
def test_a_sink_states_what_a_rerun_must_reproduce(tmp_path) -> None:
    """A sink commits each epoch once: by default a rerun must reproduce
    doubles within the plan's bound, and a mean without a row cap has none, so
    nothing is asked of its distance; a sink that asks exact values or a tolerance says so,
    and a tolerance needs the bound a row cap gives."""
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7)])
    unbounded = mean_amount(orders).write(DeltaSink(str(tmp_path / "unbounded")))
    out = unbounded.refresh(engine="polars", route="auto")
    assert out["unbounded"].route is not None
    assert out["unbounded"].route.rerun_evidence == "proved"
    exact = mean_amount(orders).write(
        DeltaSink(str(tmp_path / "exact"), reproducible=sv.equivalent())
    )
    with pytest.raises(
        RouteError, match=r"mean_amount \(stored as exact\): a rerun must give the same result"
    ):
        exact.refresh(engine="polars")
    with pytest.raises(Exception):  # noqa: B017 - nothing was written
        DeltaTable(str(tmp_path / "exact"))
    tolerance = sv.equivalent(floats=sv.within(rel=1e-9))
    uncapped = mean_amount(orders).write(
        DeltaSink(str(tmp_path / "uncapped"), reproducible=tolerance)
    )
    with pytest.raises(
        RouteError, match="mean has no bound on its distance to the portable profile's value"
    ):
        uncapped.refresh(engine="polars")
    loose = capped_mean(orders).write(DeltaSink(str(tmp_path / "loose"), reproducible=tolerance))
    out = loose.refresh(engine="polars", route="auto")
    assert out["loose"].route is not None and out["loose"].route.reproducible is not None
    assert DeltaTable(str(tmp_path / "loose")).to_pyarrow_table().num_rows == 1
    # The refresh's requirement adds to the sink's: the plan's bound and the
    # tolerance, neither finer than the other, are both met (ruling 499).
    again = capped_mean(orders).write(DeltaSink(str(tmp_path / "again")))
    again.refresh(engine="polars", reproducible=tolerance)
    assert DeltaTable(str(tmp_path / "again")).to_pyarrow_table().num_rows == 1


@pytest.mark.polars_uninspectable
def test_a_refresh_cannot_relax_a_sinks_requirement(tmp_path) -> None:
    """A stored node meets its sink's `reproducible` and the refresh's, both
    (ruling 499, #4937): a looser refresh value lets no strict sink through,
    a stricter one refuses a default sink, and the refusal names the
    requirement it misses."""
    orders = make_orders(tmp_path / "orders", [(1, "ada", 5), (2, "ada", 7)])
    strict = mean_amount(orders).write(
        DeltaSink(str(tmp_path / "strict"), reproducible=sv.equivalent())
    )
    with pytest.raises(
        RouteError,
        match=r"mean_amount \(stored as strict\), as its sink's reproducible asks: a rerun must "
        r"give the same result: .*; state it on the sink, whose reproducible= a refresh only "
        r"adds to$",
    ):
        strict.refresh(engine="polars", reproducible=PLAN_BOUND)
    with pytest.raises(Exception):  # noqa: B017 - nothing was written
        DeltaTable(str(tmp_path / "strict"))

    default = mean_amount(orders).write(DeltaSink(str(tmp_path / "default")))
    with pytest.raises(
        RouteError,
        match=r"mean_amount \(stored as default\), as refresh\(reproducible=\.\.\.\) asks: "
        "a rerun must give the same result",
    ):
        default.refresh(engine="polars", reproducible=sv.equivalent())
    with pytest.raises(Exception):  # noqa: B017
        DeltaTable(str(tmp_path / "default"))

    # Neither finer than the other: a tolerance on the sink, the plan's bound
    # with one zero on the refresh.
    tolerance = sv.equivalent(floats=sv.within(rel=1e-9))
    canon = sv.equivalent(floats="plan", zeros="canon")
    assert not tolerance.refines(canon) and not canon.refines(tolerance)
    missed = mean_amount(orders).write(DeltaSink(str(tmp_path / "missed"), reproducible=tolerance))
    with pytest.raises(
        RouteError,
        match=r"mean_amount \(stored as missed\), as its sink's reproducible asks: .*mean has "
        "no bound",
    ):
        missed.refresh(engine="polars", reproducible=canon)
    met = capped_mean(orders).write(DeltaSink(str(tmp_path / "met"), reproducible=tolerance))
    out = met.refresh(engine="polars", reproducible=canon)
    assert out["met"].route is not None and out["met"].route.reproducible == tolerance
    assert DeltaTable(str(tmp_path / "met")).to_pyarrow_table().num_rows == 1


def test_a_float_sum_on_polars_against_the_checkers_tables(con) -> None:
    """Polars's float sum is approx within the plan's bound (#612's rows), so
    the postcondition states a tolerance (`q_post`) and the rerun's `q_det`
    decides the route."""
    t = con.table("t")
    report = sv.verify(
        t.group_by("k").aggregate(total=t.x.sum()),
        requires={"t": [_.x.between(0, 1e6), sv.max_rows(1_000_000)]},
        ensures=[sv.equivalent(floats=sv.within(abs=1e3, rel=1e-6))],
    )
    assert report._epsilon, "the plan's bound on the sum"
    loose = sv.equivalent(floats=sv.within(abs=1.0, rel=1e-6))
    assert routes.choose(report, "polars", reproducible=loose).taken == "translated"
    exact = routes.choose(report, "polars", reproducible=sv.equivalent())
    assert exact.refused and "sum_order" in exact.why


def test_ties_permuted_sits_between_sequence_and_multiset(con) -> None:
    """#612's rows level: two runs agree up to permutations of tied rows."""
    ties = sv.equivalent(rows="ties permuted")
    assert sv.equivalent(rows="sequence").refines(ties)
    assert ties.refines(sv.equivalent(rows="multiset"))
    assert not ties.refines(sv.equivalent(rows="sequence"))
    # Polars's `tie_order`: a list ordered by a key reruns up to tied rows.
    con.put("u", pa.table({"k": [1, 1, 2], "n": [1, 2, 3]}))
    u = con.table("u")
    report = sv.verify(
        u.group_by("k").aggregate(l=u.n.collect(order_by=u.n)),
        requires={"u": [sv.unique("n")]},
    )
    assert routes.choose(report, "polars", reproducible=sv.equivalent()).taken == "translated"
    r = routes.choose(report, "polars", reproducible=sv.equivalent(rows="sequence"))
    assert r.refused and "two runs on polars agree only up to" in r.why and "rows" in r.why


def test_deterministic_is_gone():
    t = ibis.table({"k": "int64"}, name="t")
    report = sv.verify(t.select("k"))
    con = sv.connect()
    con.put("t", pa.table({"k": [1, 2]}))
    with pytest.raises(TypeError):
        report.run(con, "duckdb", deterministic=True)  # type: ignore[call-arg]
    with pytest.raises(TypeError):
        routes.choose(report, "duckdb", deterministic=True)  # type: ignore[call-arg]


# -- ruling 291: what reruns give where no row said -----------------------------------------


def test_a_min_of_integers_reads_no_zero_sign(con) -> None:
    """A `MIN` of integers picks no zero: the dependency report drops `zero_sign` in
    `agg.order`, so no rerun refuses it (ruling 291, by ruling 282's per-function scopes)."""
    t = con.table("t")
    report = sv.verify(t.group_by("x").aggregate(m=t.k.min()))
    assert not any(
        d.get("group") == "agg.order" and d["option"] == "zero_sign" for d in report._depends or []
    )


def test_a_window_sum_reruns_within_the_plans_bound(con) -> None:
    """DuckDB adds a whole-partition frame's per-thread partials (duckdb-window-sum-order):
    two runs agree within the plan's bound, which exact doubles don't meet, so they are
    refused and the sinks' default is met."""
    t = con.table("t")
    report = sv.verify(
        t.mutate(s=t.x.sum().over(ibis.window(group_by="k"))),
        requires={"t": [_.x.between(0, 1e6), sv.max_rows(1_000_000)]},
    )
    exact = routes.choose(report, "duckdb", reproducible=sv.equivalent())
    assert exact.refused and "window_sum_algo" in exact.why
    assert not any(
        "window_sum_algo" in p for p in routes.reproducibility(report, "duckdb", PLAN_BOUND)[0]
    )


def test_a_degenerate_corr_on_polars_is_exact_on_reruns(con) -> None:
    """Polars's own ungrouped `CORR` with an equal side gives NaN, 0 or a number by the
    threads and morsels (polars-corr-degenerate-ungrouped); the writer decides that case
    itself from counts, `min` and `max` (ruling 374), so a rerun gives the same value."""
    con.put("p", pa.table({"k": [1, 1], "x": [1.0, 2.0], "y": [3.0, 5.0]}))
    p = con.table("p")
    report = sv.verify(p.aggregate(c=p.x.corr(p.y)))
    problems, _ = routes.reproducibility(report, "polars", PLAN_BOUND)
    assert not any("another kind of value" in q for q in problems), problems
    assert not routes.reproducibility(report, "duckdb", PLAN_BOUND)[0]


def test_an_engine_without_a_profile_refuses_reruns(con) -> None:
    """Ruling 291: an engine the checker has no profile of states nothing about what two runs
    give, so a rerun on it is refused under every lens, the sinks' default included, with one
    problem that names the missing profile."""
    import json

    from sverify.engine import run_checker

    t = con.table("t")
    report = sv.verify(t.group_by("k").aggregate(n=t.k.count()))
    assert report._contract is not None
    for lenses in (PLAN_BOUND, sv.equivalent()):
        request = {
            **report._contract,
            "engines": sorted({*report._contract["engines"], "no-profile"}),
            "rerun_lenses": lenses._checker_json(),
        }
        code, out, err = run_checker(("--contract",), json.dumps(request))
        assert code in (0, 4), err
        engine = json.loads(out)["engines"]["no-profile"]
        assert engine["profile"] is False
        problems = engine["rerun"]["problems"]
        assert problems == [{"code": "rerun_unknown", "profile": False}], problems
        words = routes._rerun_problem("no-profile", problems[0], report, lenses)
        assert words.startswith("sverify has no profile of no-profile"), words


def test_an_unverified_run_keeps_what_a_rerun_must_reproduce(con) -> None:
    """#4502 Z16: `unverified=True` runs a plan that is not proved; it does
    not drop `reproducible=`, which a refresh keeps too."""
    t = con.table("t")
    report = sv.verify(
        t.group_by("k").aggregate(total=t.x.sum()),
        requires={"t": [_.x.between(0, 1e6), sv.max_rows(1_000_000)]},
        ensures=[_.total > 1e20],
    )
    assert report.verdict == "unproved"
    with pytest.raises(RouteError, match="rerun must give the same result"):
        report.run(con, "polars", unverified=True, reproducible=sv.equivalent())


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT g FROM t GROUP BY g HAVING SUM(x) > 1",
        "SELECT g, x FROM (SELECT g, x, SUM(x) OVER (PARTITION BY g) AS s FROM t) WHERE s > 1",
    ],
)
def test_a_double_sums_open_zero_leaves_the_keys_and_inputs_fixed(sql) -> None:
    """A double `SUM` leaves its own zero open (ruling 411), not the grouping key's or
    the window input's: a plan that outputs only those is determined exactly (#4263)."""
    t = ibis.table({"g": "!int64", "x": "!float64"}, name="t")
    report = sv.verify(sql, tables={"t": t}, requires={"t": ["x >= 0", "x <= 100"]})
    assert report._exact


def test_a_refusal_for_another_reason_names_no_requirement(tmp_path) -> None:
    """With a sink's `reproducible` and a refresh's, neither finer, a plan
    that is not proved is refused as such, under the stage's own name, with
    no requirement named and no hint to state it on the sink (ruling 499)."""
    from sverify._hooks import collecting
    from sverify.errors import UnverifiedRunError

    @sv.transform(ensures=[_.amount > 20])
    def paid(orders):
        return orders.filter(orders.amount > 10)

    orders = make_orders(tmp_path / "orders", [(1, "ada", 15), (2, "bob", 30)])
    with collecting():
        node = orders.pipe(paid)
    node = node.write(
        DeltaSink(str(tmp_path / "paid"), reproducible=sv.equivalent(floats=sv.within(rel=1e-9)))
    )
    with pytest.raises(UnverifiedRunError, match=r"^refused on duckdb: paid: not verified") as e:
        node.refresh(reproducible=sv.equivalent(floats="plan", zeros="canon"))
    assert "asks" not in str(e.value) and "on the sink" not in str(e.value)
