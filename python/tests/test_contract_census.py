"""The contract census (`catalogue/contracts.toml`) holds as recorded.

Each case, a contract on an aggregate of doubles or a control, is verified
and routed to every engine again exactly as
`python -m sverify_dev.contract_census --write` recorded it in
`catalogue/contracts.json`: proved, tested (with its causes) or refused (with
the reason). A change to the checker, the routes or the engines' tables that
moves a contract from one outcome to another shows up here; regenerate with
`--write` and review the diff.
"""

import json
from decimal import Decimal

import ibis
import pytest

import sverify as sv
from sverify.engines import PLUGIN_API, EnginePlugin
from sverify_dev import contract_census as cc

if not cc.CASES.is_file():
    # An installed wheel (as the Wheels workflow tests it) has no repository.
    pytest.skip("the census lives in the repository, not in the wheel", allow_module_level=True)

CASES = cc.load_cases()
RESULTS = json.loads(cc.RESULTS.read_text())


def test_well_formed():
    ids = [c.id for c in CASES]
    assert len(ids) == len(set(ids))
    assert 30 <= len(ids) <= 60
    assert sorted(RESULTS) == sorted(ids)
    # Every outcome falls into one of the table's classes.
    known = {"proved"} | {name for _, name in cc.TESTED + cc.REFUSED}
    found = {cc.cause_of(r) for res in RESULTS.values() for r in res["engines"].values()}
    assert found <= known
    assert "| total refused" in cc.table(RESULTS)


def test_every_outcome_names_an_exit():
    """#1205: every refusal and every tested route names the issue or the
    option that lifts it."""
    assert cc.unnamed(RESULTS) == []


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_outcome_holds(case):
    got = cc.census_case(case, cc.cat.load_schemas())
    assert got == RESULTS[case.id]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_epsilon_names_every_double_output(case):
    """#2573: the realization meets a row that bounds doubles per plan against the plan's `ε`,
    so the checker's `ε` names every double output column, with no bound where it cannot bound
    one and zero where every engine computes it exactly. No plan is exempt."""
    report = cc.report_of(case, cc.cat.load_schemas())
    doubles = {c for c, t in report.output.items() if t.is_floating()}
    assert doubles <= set(report._epsilon or {}), (doubles, report._epsilon)


#: A census case per condition under which an engine without a profile is
#: refused (#4171, ruling 456), and one with no computed double in play.
NO_PROFILE = {
    "avg-range": "the postcondition",
    "having-stddev": "the plan's rows depend",
    # The margin check runs only on an engine with a profile.
    "having-sum": "the plan's rows depend",
    "having-avg": "the plan's rows depend",
    "control-int-sum": None,
    "control-int-having": None,
}


@pytest.mark.parametrize("case", NO_PROFILE, ids=str)
def test_an_engine_without_a_profile_has_no_bound_on_its_doubles(
    monkeypatch, install_plugins, case
):
    """An engine with a translation and no profile in the checker has no
    bound on its doubles and no exactness of its rows (#4171, ruling 456): a
    postcondition that holds a double the plan computes, or rows that depend
    on one, refuse it; elsewhere its route stays tested."""
    from sverify import routes

    install_plugins(("outside", EnginePlugin(engine="outside", built_for=PLUGIN_API)))
    found = routes.translations()
    monkeypatch.setattr(routes, "translations", lambda: {**found, "outside": "its translation"})
    report = cc.report_of(next(c for c in CASES if c.id == case), cc.cat.load_schemas())
    v = (report._engines or {})["outside"]
    assert v["profile"] is False
    # What it computes has no bound, and what every engine reads as it is has no proof (#6327).
    for column in v["epsilon"].values():
        assert column["unbounded"] or [b["value"] for b in column["bounds"].values()] == [0]
        assert not any(b["proved"] for b in column["bounds"].values())
    route = routes.choose(report, "outside")
    if (words := NO_PROFILE[case]) is None:
        assert not route.refused, route.why
        assert v["problems"] == []
        assert (route.cls, route.evidence) == ("exact", "tested")
    else:
        assert route.refused
        assert {p["code"] for p in v["problems"]} == {"no_profile_doubles"}
        assert "sverify has no profile of outside, so nothing bounds its doubles" in route.why
        assert words in route.why


_ = ibis._
D = ibis.table({"id": "int64", "g": "int64", "x": "float64", "y": "float64"}, name="t")
SUMS = D.group_by("g").agg(s=D.x.sum(), a=D.x.mean(), d=D.x.std())
WINDOW = D.mutate(w=D.x.sum().over(group_by="g"))
RANKED = D.mutate(r=ibis.row_number().over(order_by=["x", "id"]))
#: Plans whose rows depend on a double the plan computes, and plans whose rows depend on a stored
#: one alone (ruling 456, amendment A).
COMPUTED = {
    "add": D.filter(D.x + D.y > 3),
    "multiply": D.filter(D.x * 0.1 > 1),
    "far from the threshold": D.filter(D.x * 0.1 < 1e5),
    "root": D.filter(D.x.sqrt() > 3),
    "divide": D.filter(D.x / 49 >= 1),
    "divide by a column": D.filter(D.x / (D.y + 1) > 1.1),
    "exp": D.filter(D.x.exp() > 30),
    "floor to an integer": D.select(z=(D.x / 49).floor().cast("int64")),
    "integer cast to a double": D.filter(D.id.cast("float64") * 0.5 > 1),
    "sum": SUMS.filter(_.s < 1e9).select("g"),
    "avg": SUMS.filter(_.a < 1e6).select("g"),
    "stddev": SUMS.filter(_.d < 1e6).select("g"),
    "window sum": WINDOW.filter(_.w < 1e9).select("id"),
    "null by a comparison": D.filter((D.x * 0.1).nullif(1.0).isnull()),
    "null by a case": D.filter(ibis.cases((D.x * 0.1 > 1, 1)).notnull()),
    "integer cast from a double": D.filter(D.x.cast("int64") > 3),
    "key": D.group_by(k=D.x * 0.1).agg(n=_.count()),
    "distinct": D.select(k=D.x * 0.1).distinct(),
    "sort": D.mutate(k=D.x * 0.1).order_by("k").limit(3).select("id"),
}
STORED = {
    "filter": D.filter(D.x > 3),
    "integer literal": D.filter(D.x > ibis.literal(2**53).cast("float64")),
    # The checker rounds these casts when it reads the plan, not the engine.
    "integer literal past 2^53": D.filter(D.x > ibis.literal(2**53 + 1).cast("float64")),
    "decimal literal": D.filter(D.x > ibis.literal(Decimal("0.1")).cast("float64")),
    "folded literal": f"SELECT id FROM t WHERE x > {2**53 + 1}",
    "null": D.filter(D.x.notnull()),
    "null of a computed double": D.filter((D.x * 0.1).isnull()),
    "key": D.group_by("x").agg(n=_.count()),
    "maximum": D.group_by("g").agg(m=D.x.max()).filter(_.m > 3),
    "sort": RANKED.filter(_.r <= 3).select("id"),
    "computed, and no decision": D.mutate(k=D.x * 0.1),
    "integers": D.filter(D.id + D.g > 3),
}
BOUNDED = [_.x.between(1, 100), _.y.between(1, 100), _.id.between(0, 9), _.g.between(0, 9)]


@pytest.fixture
def outside(monkeypatch, install_plugins) -> None:
    """An engine with a translation that the checker has no entry for."""
    from sverify import routes

    install_plugins(("outside", EnginePlugin(engine="outside", built_for=PLUGIN_API)))
    found = routes.translations()
    monkeypatch.setattr(routes, "translations", lambda: {**found, "outside": "its translation"})


@pytest.mark.parametrize("name", COMPUTED)
def test_rows_that_depend_on_a_computed_double_need_a_profile(outside, name) -> None:
    """#6888: nothing says how the engine rounds. One that divides by multiplying with the
    reciprocal drops the row with `x = 49` from `x / 49 >= 1`."""
    report = sv.verify(COMPUTED[name], requires=[*BOUNDED, sv.max_rows(1000)])
    route = report.route("outside")
    assert route.refused
    assert "the plan's rows depend on a double it computes" in route.why


@pytest.mark.parametrize("name", STORED)
def test_rows_that_depend_on_stored_doubles_need_none(outside, name) -> None:
    tables = {"t": dict(D.schema().items())} if isinstance(STORED[name], str) else None
    report = sv.verify(STORED[name], tables=tables, requires=[*BOUNDED, sv.max_rows(1000)])
    route = report.route("outside")
    assert not route.refused, route.why
    assert route.evidence == "tested"


#: A column, a condition that holds of it, and whether the plan computes the column's double.
HELD = {
    "divide": (D.x / 49, _.z <= 3, True),
    "multiply": (D.x * 0.1, _.z <= 10, True),
    "add": (D.x + D.y, _.z <= 200, True),
    "multiply and add": (D.x * D.y + D.x, _.z <= 10100, True),
    "integer cast to a double": (D.id.cast("float64"), _.z <= 9, True),
    "stored": (D.x, _.z <= 100, False),
    "greatest": (ibis.greatest(D.x, D.y), _.z <= 100, False),
    "coalesce": (ibis.coalesce(D.x, D.y), _.z <= 100, False),
}


@pytest.mark.parametrize("name", HELD)
def test_a_postcondition_on_a_computed_double_needs_a_profile(outside, name) -> None:
    """The bound of zero that sverify's own engines have there says nothing of another."""
    column, condition, refused = HELD[name]
    report = sv.verify(D.select(z=column), requires=BOUNDED, ensures=[condition])
    assert report.verdict == "proved"
    route = report.route("outside")
    assert route.refused is refused, route.why
    assert ("reads z, which the plan computes" in route.why) is refused


@pytest.mark.parametrize("floats", ["exact", sv.within(rel=1e-9)], ids=str)
def test_a_stated_tolerance_on_a_computed_double_needs_a_profile(outside, floats) -> None:
    observed = sv.equivalent(floats=floats, zeros="canon")
    for query, refused in {D.select(z=D.x * 0.1): True, D.select("x"): False}.items():
        report = sv.verify(query, requires=BOUNDED, ensures=[observed])
        route = report.route("outside")
        assert route.refused is refused, route.why
        assert ("of z, which the plan computes" in route.why) is refused


def _writers() -> list[str]:
    from sverify import _plugins

    return [e for e in cc.ENGINES if (p := _plugins.find(e)) is not None and p.dialect]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.id)
def test_a_route_that_is_not_refused_is_written(case):
    """A route that is not refused claims the plan can be written for its
    engine (ruling 456, W1): on every engine with a writer, a census case
    whose route is not refused has SQL its writer writes."""
    from sverify import routes

    report = cc.report_of(case, cc.cat.load_schemas())
    for e in _writers():
        prof = routes.profiles().get(e)
        version = prof.versions[0] if prof is not None and prof.versions else None
        if not routes.choose(report, e, version=version).refused:
            assert report.to_sql(e), e
