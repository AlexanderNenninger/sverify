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
D = ibis.table({"id": "int64", "x": "float64", "y": "float64"}, name="t")
SUMS = D.group_by("id").agg(s=D.x.sum())
#: Plans whose rows or values depend on a double, and whether an engine without a profile runs
#: each. IEEE 754 fixes the value of `*` and `sqrt`; of a division only on an engine that divides
#: so, and of a sum on none.
DOUBLES = {
    "division": (D.filter(D.x / 49 >= 1), False),
    "division by a column": (D.filter(D.x / (D.y + 1) > 1.1), False),
    "floor of a division": (D.select(z=(D.x / 49).floor()), False),
    "far from a sum": (SUMS.filter(_.s < 1e9).select("id"), False),
    "read": (D.filter(D.x > 3), True),
    "product": (D.filter(D.x * 0.1 > 1), True),
    "root": (D.filter(D.x.sqrt() > 3), True),
}


@pytest.mark.parametrize("name", DOUBLES)
def test_no_other_engines_table_speaks_for_an_engine_without_a_profile(
    monkeypatch, install_plugins, name
) -> None:
    """#6888: one that multiplies by the reciprocal drops the row with `x = 49` from the first."""
    from sverify import routes

    install_plugins(("outside", EnginePlugin(engine="outside", built_for=PLUGIN_API)))
    found = routes.translations()
    monkeypatch.setattr(routes, "translations", lambda: {**found, "outside": "its translation"})
    query, runs = DOUBLES[name]
    bounded = [_.x.between(1, 100), _.y.between(1, 100), sv.max_rows(1000)]
    report = sv.verify(query, requires=bounded)
    route = report.route("outside")
    assert route.refused is not runs, route.why
    assert runs or "sverify has no profile of outside" in route.why
    # The built-in engines' own entries decide for them, as before.
    assert not report.route("duckdb").refused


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
