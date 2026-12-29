"""Routes from a verified plan to an engine, and engine versions (#444 D10, D13, D14)."""

from __future__ import annotations

import os
from dataclasses import replace

import ibis
import pyarrow as pa
import pytest
from hypothesis import given
from hypothesis import strategies as st
from ibis import _

import sverify as sv
from _repo import ROOT, needs_repo
from sverify import routes
from sverify.errors import PreconditionError


@pytest.fixture
def con() -> sv.engine.Connection:
    c = sv.connect()
    c.put("t", pa.table({"k": [1, 1, None], "i": [-7, 2, 3]}))
    return c


def test_native_and_reference(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select("k", j=t.i + 1), requires={"t": [_.i.between(-100, 100)]})
    assert report.verdict == sv.Verdict.PROVED
    for engine in ("duckdb", "polars"):
        out = report.run(con, engine, route="auto")
        r = report.routes[engine]
        assert r.taken == "translated" and r.semantics == "portable", r
        assert sorted(out.column("j").to_pylist()) == [-6, 3, 4]
    assert "route on polars: exact" in report.details()
    duck = sv.verify("SELECT k, i % 3 AS m FROM t", tables={"t": t}, semantics="duckdb")
    assert routes.choose(duck, "duckdb").taken == "native"


def test_explicit_route_is_taken_or_refused(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select("k", j=t.i + 1), requires={"t": [_.i.between(-100, 100)]})
    assert routes.choose(report, "duckdb", "translated").taken == "translated"
    r = routes.choose(report, "duckdb", "native")
    assert r.refused and 'not verified under semantics="duckdb"' in r.why
    with pytest.raises(routes.RouteError, match="refused on duckdb"):
        report.run(con, "duckdb", route="native")
    with pytest.raises(ValueError, match="route must be"):
        routes.choose(report, "duckdb", "sideways")  # type: ignore[arg-type]


def test_explicit_route_refusal_names_its_exit(con) -> None:
    """A refused explicit route says how to reach the engine (#1046)."""
    duck = sv.verify(
        "SELECT k, i % 3 AS m FROM t", tables={"t": con.table("t")}, semantics="duckdb"
    )
    r = routes.choose(duck, "polars", "translated")
    assert r.refused and "verify with semantics='portable' to run on polars" in r.why
    ref = sv.verify("SELECT k, i % 3 AS m FROM t", tables={"t": con.table("t")})
    r = routes.choose(ref, "duckdb", "native")
    assert r.refused and 'route="auto" tries every route' in r.why


def test_run_chooses_a_route_by_default(con) -> None:
    duck = sv.verify(
        "SELECT k, i % 3 AS m FROM t", tables={"t": con.table("t")}, semantics="duckdb"
    )
    duck.run(con, "duckdb")
    assert duck.routes["duckdb"].taken == "native"


def test_transfer_check(con) -> None:
    """The transfer route takes the checker's check (`transferB`, proved
    sound by `Rel.transfer_of_transferB`) over every option the plan reads."""
    duck = sv.verify(
        "SELECT k, i % 3 AS m FROM t", tables={"t": con.table("t")}, semantics="duckdb"
    )
    r = routes.choose(duck, "polars", "transfer")
    assert r.refused
    assert {
        "group": "int.mod",
        "option": "division_type",
        "preferences": [],
        "from": ["TRUNCATE"],
        "to": ["FLOOR"],
        "facts": ["polars-int-modulus"],
    } in r.failures
    assert (
        "int.mod's division_type: duckdb gives TRUNCATE, polars gives FLOOR (polars-int-modulus)"
        in r.why
    )
    # #655: under "auto", the refusal leads with what to do. The checker
    # cannot prove under `Profile.polars` yet (#271), so there is no re-check.
    auto = routes.choose(duck, "polars")
    assert auto.why.startswith("verify with semantics='portable' to run on polars")
    # Where the check passes, the route is taken.
    assert duck._engines is not None
    duck._engines["polars"]["transfer"]["duckdb"] = {"ok": True, "failures": []}
    assert routes.choose(duck, "polars", "transfer").taken == "transfer"


def test_a_list_proved_for_polars_does_not_carry_over_to_spark(con) -> None:
    """Polars keeps a NULL in a list and Spark skips it (`agg_nulls`), so the
    transfer of a `collect` is refused: Spark's table had no row for it, which
    passed as agreement (#5114). The run stays possible as a translation, since
    the checker takes no list without a filter on NULLs."""
    t = con.table("t")
    report = sv.verify(
        t.group_by("k").aggregate(v=t.i.collect()),
        requires={"t": [_.k.notnull()]},
        ensures=[_.k.notnull()],
        semantics="polars",
    )
    assert report.verdict == sv.Verdict.PROVED
    assert report._engines is not None
    transfer = report._engines["spark"]["transfer"]["polars"]
    assert not transfer["ok"]
    [nulls] = [f for f in transfer["failures"] if f["option"] == "agg_nulls"]
    assert (nulls["group"], nulls["from"], nulls["to"]) == ("agg.list", ["KEEP"], ["SKIP"])
    assert nulls["facts"] == ["spark-collect-empty"]
    assert routes.choose(report, "spark").taken == "translated"


def test_a_division_of_doubles_is_checked_at_its_options() -> None:
    """A plan lifted with `semantics="duckdb"` divides doubles by IEEE's `/`,
    which reads the options of `/` (#4441 W4): Polars may divide by a literal
    through its reciprocal, an ulp off a postcondition proved on DuckDB, and
    Spark raises on a zero divisor. The check reads the option and not the
    data, so Spark is refused where `y >= 1` too. DuckDB's own verdict stands,
    since it gives what the plan asks for there."""
    tables = {"t": {"x": "DOUBLE NOT NULL", "y": "DOUBLE NOT NULL"}}
    bounds = ["x >= 2.1", "x <= 2.1", "y >= 0", "y <= 100"]
    third = sv.verify(
        "SELECT x / 3.0::DOUBLE AS q FROM t",
        tables=tables,
        requires={"t": bounds},
        ensures=["q >= 0.7000000000000001"],
        semantics="duckdb",
    )
    assert third.verdict == sv.Verdict.PROVED
    assert routes.choose(third, "duckdb").taken == "native"
    polars = routes.choose(third, "polars", "transfer")
    assert polars.refused, polars
    assert ("fp.div", "rounding") in {(f["group"], f["option"]) for f in polars.failures}
    # Enough rows for Polars's reciprocal: it returned 0.7.
    con = sv.connect()
    con.put("t", pa.table({"x": [2.1] * 6000, "y": [1.0] * 6000}))
    assert third.run(con, "duckdb").column("q").unique().to_pylist() == [0.7000000000000001]
    with pytest.raises(routes.RouteError, match=r"fp\.div's rounding"):
        third.run(con, "polars")

    ratio = sv.verify(
        "SELECT x / y AS q FROM t",
        tables=tables,
        requires={"t": ["x >= 1", "x <= 100", "y >= 1", "y <= 100"]},
        ensures=["q IS NOT NULL"],
        semantics="duckdb",
    )
    assert ratio.verdict == sv.Verdict.PROVED
    assert routes.choose(ratio, "duckdb").taken == "native"
    spark = routes.choose(ratio, "spark", "transfer")
    assert spark.refused, spark
    [zero] = [f for f in spark.failures if f["option"] == "on_division_by_zero"]
    assert (zero["group"], zero["from"], zero["to"]) == ("fp.div", ["IEEE"], ["ERROR"])
    # Spark's row for the option is native, for a division that asks for an error. So the
    # refusal has to come from the routes: none carries this plan to Spark (#5114).
    for route in ("auto", *routes.ROUTES):
        assert routes.choose(ratio, "spark", route).refused, route


def test_transfer_without_a_verdict_is_refused_with_the_reason(con) -> None:
    duck = sv.verify(
        "SELECT k, i % 3 AS m FROM t", tables={"t": con.table("t")}, semantics="duckdb"
    )
    duck._engines = None
    r = routes.choose(duck, "polars", "transfer")
    assert r.refused and "gave no transfer check" in r.why
    # `auto` has no re-check to go on to: the checker reports `polars` as
    # pending (#271), so it names the reference as the way.
    auto = routes.choose(duck, "polars")
    assert auto.refused and auto.why.startswith("verify with semantics='portable'"), auto


def test_unproved_plan_is_refused(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select("k", j=t.i * t.i), on_inferred="off")
    assert report.verdict == sv.Verdict.UNPROVED
    reason = routes.choose(report, "duckdb").why
    assert reason.startswith("not verified: may fail: overflow: i * i (see report.errors)")
    assert "unverified=True" in reason


def test_run_refuses_an_unproved_plan_unless_asked(con) -> None:
    """#655: an unproved plan does not run silently; `unverified=True` runs
    it, and the result, the routes and a warning say so."""
    t = con.table("t")
    report = sv.verify(t.select("k", j=t.i * t.i), on_inferred="off")
    with pytest.raises(routes.RouteError, match=r"refused on duckdb: not verified: may fail"):
        report.run(con)
    with pytest.warns(routes.UnverifiedRunWarning, match="running on duckdb unverified"):
        out = report.run(con, unverified=True)
    assert out.schema.metadata[b"sverify.verified"] == b"false"
    assert report.routes["duckdb"].taken == "unverified"
    assert "route on duckdb: unverified: not verified" in report.details()


def test_determinism_is_reported_and_required_on_request() -> None:
    t = ibis.table({"k": "int64", "o": "int64", "v": "int64"}, name="t")
    expr = t.group_by("k").aggregate(f=t.v.first(order_by=t.o))
    report = sv.verify(expr)
    assert report.verdict == sv.Verdict.PROVED and not report.deterministic
    r = routes.choose(report, "duckdb")
    assert r.taken == "translated" and not r.deterministic
    assert any("ties stay open" in w for w in r.warnings)
    strict = routes.choose(report, "duckdb", reproducible=sv.equivalent())
    assert strict.refused and "rerun must give the same result" in strict.why


def test_sequence_needs_a_total_sort(con) -> None:
    """`rows="sequence"` needs a result the plan orders without ties: sorted
    on columns that contain a key of its input (`check_sequence_determined_sound`).
    A result sorted on a non-key keeps its ties open."""
    t = con.table("t")
    req = {"t": [_.i.between(-100, 100)]}
    seq = sv.equivalent(rows="sequence")
    unsorted = sv.verify(t.select("k", "i"), requires=req, ensures=[seq])
    why = routes.choose(unsorted, "duckdb").why
    assert "not sorted" in why and "order_by" in why and 'rows="multiset"' in why
    order = [ibis.asc("k", nulls_first=True), "i"]
    tied = sv.verify(t.select("k", "i").order_by(order), requires=req, ensures=[seq])
    assert not tied._sequence_determined
    assert "not sorted on a key" in routes.choose(tied, "duckdb").why
    keyed = {"t": [*req["t"], sv.unique("k", "i")]}
    total = sv.verify(t.select("k", "i").order_by(order), requires=keyed, ensures=[seq])
    assert total._sequence_determined
    assert routes.choose(total, "duckdb").taken == "translated"


def test_engine_versions(monkeypatch: pytest.MonkeyPatch) -> None:
    """D70: a probed version claims in full, an unprobed patch warns, an
    unprobed minor or major is refused."""
    versions = {"duckdb": "2.0.0", "polars": "2.1.0", "spark": "4.3.0"}
    monkeypatch.setattr(
        routes,
        "_options_json",
        lambda: {"profiles": {e: {"engine": e, "versions": [v]} for e, v in versions.items()}},
    )
    assert routes.check_version("duckdb", "2.0.0") is None
    assert routes.check_version("outside", "1.0.0") is None
    with pytest.warns(
        routes.EngineVersionWarning,
        match="2.1.0 does, and an unproved run relies on 2.1.3's own errors",
    ):
        assert routes.check_version("polars", "2.1.3")
    for v in ("2.2.0", "2.0.9", "3.0.0", "nightly"):
        with pytest.raises(
            routes.EngineVersionError, match=r"install a version of polars in >=2\.1\.0,<2\.2"
        ):
            routes.check_version("polars", v)
    with pytest.raises(routes.EngineVersionError, match="unverified=True"):
        routes.check_version("duckdb", "2.1.0")
    # The checker's profiles are the only source of the versions.
    monkeypatch.setattr(
        routes,
        "_options_json",
        lambda: {"profiles": {"duckdb": {"engine": "duckdb", "versions": ["3.0.0"]}}},
    )
    assert routes.check_version("duckdb", "3.0.0") is None


#: Installed versions that are not yet probed versions, with the issue that closes each.
UNPROBED = {"duckdb": "2.0.1"}


def test_the_range_is_the_probed_minors() -> None:
    assert routes._version_ranges(("2.0.0",)) == [("2.0.0", "2.1")]
    # Each probed minor has its own floor, and a minor between two is in none.
    assert routes._version_ranges(("2.0.2", "2.0.1", "2.2.3")) == [
        ("2.0.1", "2.1"),
        ("2.2.3", "2.3"),
    ]
    assert routes._version_ranges(("py-1.2.3",)) == [("1.2.3", "1.3")]
    assert routes._version_ranges(()) == []
    probed = ("2.0.1", "2.1.0")
    assert [routes._in_range(v, probed) for v in ("2.0.0", "2.0.1", "2.0.7", "2.1.4", "2.2.0")] == [
        False,
        True,
        True,
        True,
        False,
    ]


#: Each engine package's own dependency on its engine (D70, V1), and
#: sverify-dbt's on DuckDB.
_BOUNDS = {
    "duckdb": ("engines/duckdb/pyproject.toml", "duckdb"),
    "polars": ("engines/polars/pyproject.toml", "polars"),
    "spark": ("engines/spark/pyproject.toml", "pyspark"),
    "dbt": ("dbt/pyproject.toml", "duckdb"),
}


@needs_repo
@pytest.mark.parametrize("package", sorted(_BOUNDS))
def test_the_package_bound_is_the_profiles_range(package: str) -> None:
    """The bound is the profile's range, written in the profile once: a bump
    of the probed versions moves the bound with it, and no released package
    allows an install its guard refuses (V7)."""
    import tomllib

    from packaging.requirements import Requirement

    path, dist = _BOUNDS[package]
    meta = tomllib.loads((ROOT / path).read_text())
    reqs = [
        *meta["project"].get("dependencies", ()),
        *(r for rs in meta["project"].get("optional-dependencies", {}).values() for r in rs),
    ]
    found = {str(Requirement(r).specifier) for r in reqs if Requirement(r).name == dist}
    engine = "duckdb" if package == "dbt" else package
    versions = routes.profiles()[engine].versions
    # One probed minor (D70 at 1.0): only then is the range one bound.
    ((floor, ceiling),) = routes._version_ranges(versions)
    assert found == {f"<{ceiling},>={floor}"}, path


def test_installed_versions_are_the_probed_ones() -> None:
    """The pinned engines match their profiles' facts; bump the facts with the pins."""
    found = {e: p for e, p in routes.profiles().items() if e in ("duckdb", "polars", "spark")}
    assert set(found) == {"duckdb", "polars", "spark"}
    for engine, prof in found.items():
        installed = routes.installed_version(engine)
        # The engine release canary (#2053) installs the release under test.
        canary = os.environ.get("WHEEL_TESTS_ENGINE", "")
        if canary.partition("==")[0] == ("pyspark" if engine == "spark" else engine):
            assert installed == canary.partition("==")[2], engine
            continue
        # DuckDB 2.0.1 is locked, with facts probed; its `alsoProbed` follows C2′ (#2045).
        assert installed in prof.versions or installed == UNPROBED.get(engine), engine


def _verdict(cls="exact", evidence="proved", shims=(), problems=(), **kw) -> dict:
    """A checker verdict on Polars (`"engines"`, `SubstraitLean/Realize.lean`)."""
    return {
        "class": cls,
        "evidence": evidence,
        "shims": list(shims),
        "problems": list(problems),
        "theorems": [],
        "facts": [],
        "issues": [],
        "proved_facts": [],
        "version": "",
        "transfer": {},
        **kw,
    }


def _on_polars(report, **kw) -> routes.Route:
    report._engines = {"polars": _verdict(**kw)}
    return routes.choose(report, "polars")


def test_the_route_carries_the_checker_s_evidence(con) -> None:
    """The class, the evidence and what it cites are the checker's (#1166):
    a route takes them as they are, and names them."""
    t = con.table("t")
    report = sv.verify(t.select("k"))
    assert _on_polars(report, evidence="tested").evidence == "tested"
    r = _on_polars(report, theorems=["Polars.a", "Polars.b"], facts=["polars-a"])
    assert (r.evidence, r.theorems, r.engine_facts) == (
        "proved",
        ("Polars.a", "Polars.b"),
        ("polars-a",),
    )
    assert "evidence: polars exact, proved by Polars.a, Polars.b" in report.details()
    from sverify import report_json

    assert report_json.route(report_json.route_json(r)) == r
    # A tested row names its engine version and its tracking issue (#1170).
    r = _on_polars(
        report, evidence="tested", facts=["polars-a", "polars-b"], version="2.1.1", issues=[1166]
    )
    assert (r.probed_version, r.issues) == ("2.1.1", (1166,))
    assert str(r).endswith("; evidence tested at 2.1.1 (facts polars-a, polars-b; #1166)")
    assert report_json.route(report_json.route_json(r)) == r
    # Another engine's number is no issue of sverify's tracker (ruling 586).
    assert str(replace(r, engine="mydb")).endswith("at 2.1.1 (facts polars-a, polars-b)")


def test_a_tested_route_says_why(con) -> None:
    """Every reason the checker gives is worded, and a row's own words are kept as they are."""
    from sverify import report_json

    t = con.table("t")
    report = sv.verify(t.select("k"))
    r = _on_polars(
        report,
        evidence="tested",
        tested_because=["without_row", "domain_by_rule", "robust_by_facts", "row_without_facts"],
        without_row=[{"group": "agg.stat", "option": "stat_degenerate"}],
        realized={
            "class": "exact",
            "evidence": "tested",
            "tested_because": ["bound"],
            "shims": [],
            "problems": [],
            "observation": None,
            "bound_proved": None,
        },
    )
    assert r.evidence == "tested"
    assert "; tested: no recorded fact says what the engine does at" in r.why
    assert "stat_degenerate" in r.why and r.why.endswith("a column's error bound has no theorem")
    line = next(x for x in report.details().splitlines() if x.startswith("evidence: polars"))
    assert line.endswith(r.why.split("; tested: ")[1])
    assert report_json.route(report_json.route_json(r)) == r
    # A proved row's facts say what the engine does, with or without a theorem.
    r = _on_polars(report, proved_facts=["polars-a"])
    assert str(r).endswith("; evidence proved on polars's model (facts polars-a)")


def test_a_proof_of_the_engine_s_model_names_its_facts(con) -> None:
    """A theorem about the engine's model reaches the engine only through the
    facts that say the engine is that model (#900): the evidence names them.
    A theorem without such facts is plainly proved."""
    t = con.table("t")
    report = sv.verify(t.select("k"))
    r = _on_polars(report, theorems=["Rel.polars_sound"], proved_facts=["polars-int-arith"])
    assert str(r).endswith(
        "; evidence proved by Rel.polars_sound on polars's model (facts polars-int-arith)"
    )
    assert (
        "evidence: polars exact, proved by Rel.polars_sound on polars's model" in report.details()
    )
    from sverify import report_json

    assert report_json.route(report_json.route_json(r)) == r
    r = _on_polars(report, theorems=["Lowering.lower_correct"])
    assert str(r).endswith("; evidence proved by Lowering.lower_correct")


def test_the_class_and_the_refusals_are_the_checker_s(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select("k"))
    shim = {"group": "", "option": "b", "shim": "CASE", "text": "a CASE written"}
    r = _on_polars(report, cls="shim", evidence="tested", shims=[shim], facts=["polars-b"])
    assert (r.taken, r.cls, r.evidence, r.shims) == ("translated", "shim", "tested", ("b: CASE",))
    assert r.shim_texts == ("a CASE written",)
    assert str(r).startswith("shim (") and str(r).endswith(
        "; evidence tested at 2.2.0 (facts polars-b)"
    )
    refused = {"code": "option_refused", "group": "", "option": "b", "facts": ["polars-b"]}
    r = _on_polars(report, cls="refused", problems=[refused])
    assert r.refused and r.cls == "refused" and "b is refused on polars (polars-b)" in r.why
    # An option the engine's table leaves out (#5011): nothing is known of the engine there.
    unstated = {"code": "option_unstated", "group": "", "option": "b"}
    r = _on_polars(report, cls="refused", problems=[unstated])
    assert r.refused and "polars's profile doesn't state what b does" in r.why
    report._engines = None
    r = routes.choose(report, "polars")
    assert r.refused and "gave no verdict on polars" in r.why


def test_the_observation_problems_are_worded(con) -> None:
    """The checker decides whether an engine's observation meets the postcondition's
    (`Realize.lean`, #1071); the route words its problems as data, with the way out."""
    t = con.table("t")
    report = sv.verify(t.select("k"), ensures=[sv.equivalent(floats="plan")])
    where = {"group": "", "option": "zero_sign", "facts": ["polars-zero_sign"]}
    missed = {
        "code": "observation_missed",
        "components": ["zeros"],
        "observed": {"zeros": "canon"},
        **where,
    }
    r = _on_polars(report, cls="observed", problems=[missed])
    assert r.refused and "observes its zeros" in r.why and "sv.equivalent" in r.why
    bounds = [
        {"kind": "abs", "value": 222.0, "proved": False},
        {"kind": "rel", "value": 1e-10, "proved": False},
    ]
    tol = sv.verify(t.select("k"), ensures=[sv.equivalent(floats=sv.within(rel=1e-15, abs=1.0))])
    not_met = {"code": "not_met", "column": "total", "bounds": bounds, **where}
    r = _on_polars(tol, cls="observed", problems=[not_met])
    assert r.refused and "total is within abs=222 (tested), rel=1e-10 (tested)" in r.why
    held = {"code": "held", "column": "total", "condition": 0, "bounds": bounds, **where}
    named = sv.verify(t.select("k"), ensures=[_.k > 0])
    text = routes._problem("polars", held, named)
    assert "reads total" in text and "sv.approx" in text
    unbounded = {"code": "unbounded", "column": "total", "why": "a SUM", **where}
    r = _on_polars(tol, cls="observed", problems=[unbounded])
    why = "total has no bound on its distance to the portable profile's value (a SUM)"
    assert r.refused and why in r.why


def test_the_route_takes_the_realization_the_checker_gives(con) -> None:
    """A verdict's `"realized"` is the class, evidence and observation the route takes (#1071)."""
    t = con.table("t")
    report = sv.verify(t.select("k"))
    realized = {
        "class": "observed",
        "evidence": "tested",
        "shims": [],
        "problems": [],
        "observation": {"floats": {"abs": 1e-6}},
        "bound_proved": False,
    }
    report._engines = {"polars": _verdict(realized=realized)}
    r = routes.choose(report, "polars")
    assert (r.cls, r.evidence, r.bound_proved) == ("observed", "tested", False)
    assert r.lenses is not None and r.lenses.floats == sv.within(abs=1e-6)


def test_unsupported_functions_are_refused(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select(h=t.k.cast("string").hexdigest("md5")))
    r = routes.choose(report, "polars")
    assert r.refused and r.cls == "refused" and "polars-string-functions-missing.json" in r.why


def test_inputs_are_checked_before_the_run(con) -> None:
    t = con.table("t")
    report = sv.verify(t.select("k", j=t.i + 1), requires={"t": [_.i <= 2]})
    with pytest.raises(PreconditionError, match=r"violate \(_.i <= 2\): refused before"):
        report.run(con, "polars", route="auto")
    # Without a route too (#604), unless the caller opts out.
    with pytest.raises(PreconditionError, match=r"violate \(_.i <= 2\): refused before"):
        report.run(con, "polars")
    report.run(con, "polars", check_requires=False)


def test_rows_that_may_flip_under_the_bound_are_refused(con) -> None:
    """#568's threshold rule, as the checker applies it: where a filter, key
    or sort on a double may keep other rows on the engine than on the
    reference, the route is refused."""
    t = con.table("t")
    report = sv.verify(t.select("k"), ensures=[sv.equivalent(floats=sv.within(abs=1e3))])
    r = _on_polars(report, cls="refused", problems=[{"code": "threshold"}])
    assert r.refused and "may keep other rows or give other values on polars" in r.why


def test_a_threshold_computed_from_the_data_names_exact_columns() -> None:
    """The refusal's two exits (#1608): a constant threshold takes a
    precondition, a mean or sum takes exact columns."""
    from sverify import routes

    text = routes._THRESHOLD.format(engine="duckdb")
    assert "for a constant threshold, state a precondition" in text
    assert "`x * COUNT(y) > SUM(y)`" in text
    assert "compares the exact mean, not the rounded one" in text
    assert "its product must fit BIGINT" in text


def test_a_failed_transfer_check_is_not_kept(monkeypatch) -> None:
    """The checker's transfer answer is kept per process, a failure is not:
    a timeout once does not stick (#862)."""
    import subprocess

    from sverify import routes

    calls = []

    def run(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise subprocess.TimeoutExpired("substrait-check", 60)
        return subprocess.CompletedProcess(args, 0, stdout='{"ok": true}')

    routes._answer.cache_clear()
    monkeypatch.setattr(subprocess, "run", run)
    assert routes._transfer("checker", "{}") is None
    assert routes._transfer("checker", "{}") == '{"ok": true}'
    assert routes._transfer("checker", "{}") == '{"ok": true}'
    assert len(calls) == 2
    routes._answer.cache_clear()


# -- the engine version a report's profile describes (#710) ---------------------------


def test_engine_version_is_the_profiles():
    sql, tables = "select k from t", {"t": {"k": "BIGINT"}}
    r = sv.verify(sql, tables=tables, semantics="duckdb")
    assert r.engine_version == routes.probed_version("duckdb") is not None
    assert sv.Report.from_json(r.to_json()).engine_version == r.engine_version
    assert sv.verify(sql, tables=tables).engine_version is None


def test_a_sessions_own_version_decides() -> None:
    """V6: a session of the caller's (a Spark session) reports its version."""

    class Session:
        version = "4.3.1"

    assert routes.session_version(Session()) == "4.3.1"
    assert routes.session_version("spark") is None


@given(st.decimals(min_value=0, max_value=1000, allow_nan=False, allow_infinity=False, places=30))
def test_a_printed_bound_rounds_up_to_the_least_double(d) -> None:
    """`_up` gives the least double at or above the decimal the checker printed, so a
    tolerance at or above it meets the bound exactly (ruling 274)."""
    import math
    from decimal import Decimal

    text = str(d)
    got = routes._up(routes.Printed(text))
    assert Decimal(got) >= Decimal(text)
    assert Decimal(math.nextafter(got, -math.inf)) < Decimal(text)


@given(st.floats(min_value=0, max_value=1e300, allow_nan=False, allow_infinity=False))
def test_a_double_printed_exactly_is_unchanged(x) -> None:
    """A double printed as its exact value is its own least double above it. (`repr(x)` is
    the shortest text that reads back as `x`, which may lie below `x`: it rounds up to
    the next double then.)"""
    import math
    from decimal import Decimal

    assert routes._up(routes.Printed(str(Decimal(x)))) == x
    assert x <= routes._up(routes.Printed(repr(x))) <= math.nextafter(x, math.inf)


def test_a_suggested_tolerance_meets_the_printed_bound(con) -> None:
    """The tolerance a problem suggests is at or above the bound the checker printed,
    also where the nearest double of that text lies below it (ruling 274)."""
    import re
    from decimal import Decimal

    t = con.table("t")
    report = sv.verify(t.select("k"), ensures=[sv.equivalent(floats=sv.within(rel=1e-15))])
    text = str(Decimal(2e-10) + Decimal("1e-30"))  # just above the double 2e-10
    bound = {"kind": "rel", "value": routes.Printed(text), "proved": True}
    p = {"code": "not_met", "column": "total", "group": "", "option": "o", "bounds": [bound]}
    suggested = re.search(r"floats=sv\.within\(rel=([^)]*)\)", routes._problem("polars", p, report))
    assert suggested and Decimal(float(suggested[1])) >= Decimal(text)


def _unbounded_means():
    """A mean of values in [0, 100] with no row cap (so no bound on its
    distance to the reference) and the same with a cap."""
    import ibis

    t = ibis.table({"k": "int64", "x": "float64"}, name="t")
    s = t.group_by("k").aggregate(avg=t.x.mean()).select("k", "avg")
    base = [_.x >= 0, _.x <= 100, _.x.notnull(), _.k.notnull()]
    return s, {"t": base}, {"t": [*base, sv.max_rows(1000)]}


def test_a_postcondition_that_reads_an_unbounded_double_is_refused_as_for_a_bounded_one() -> None:
    """#1045: `avg <= 100` is proved of the reference's exact mean, which an
    engine's is only near. With a row cap the route refused it; without one,
    where the checker has no bound at all, it ran. Both refuse now, naming
    `sv.approx` as the exit, and the uncapped one also names the cap."""
    s, uncapped, capped = _unbounded_means()
    for requires, what in ((capped, "is within"), (uncapped, "has no bound on its distance")):
        report = sv.verify(s, requires=requires, ensures=[_.avg <= 100], on_inferred="warn")
        r = routes.choose(report, "duckdb")
        assert r.refused and "reads avg" in r.why and what in r.why, r.why
        assert "sv.approx((_.avg <= 100))" in r.why
    assert (
        "sv.max_rows(n)"
        in routes.choose(
            sv.verify(s, requires=uncapped, ensures=[_.avg <= 100], on_inferred="warn"), "duckdb"
        ).why
    )


@pytest.mark.parametrize("spelling", ["a", "A"])
def test_a_sql_postcondition_reads_its_column_in_any_case(spelling: str) -> None:
    """#4473: SQL resolves `A` to the output `a`, and so do the reads the route
    judges by. They dropped the name, and the route ran a mean that DuckDB
    computes above the proved bound (three rows of 0.1 average to
    0.10000000000000002)."""
    report = sv.verify(
        "SELECT g, AVG(x) AS a FROM t GROUP BY g",
        tables={"t": {"g": "INTEGER NOT NULL", "x": "DOUBLE NOT NULL"}},
        requires=["x >= 0", "x <= 0.1"],
        ensures=[f"{spelling} <= 0.1"],
        counterexamples=0,
    )
    assert report.ensures[0].reads == ("a",) and report.ensures[0].nullable == ()
    r = routes.choose(report, "duckdb")
    assert r.refused and "reads a," in r.why, r.why


def test_what_the_engine_keeps_of_an_unbounded_double_still_runs() -> None:
    """The sign of a sum of values of one sign holds of every engine's value
    (`TreeSum.sign`): a postcondition that reads only that is not held, and
    `sv.approx` states the claim that is."""
    import ibis

    t = ibis.table({"k": "int64", "x": "float64"}, name="t")
    s = t.group_by("k").aggregate(total=t.x.sum()).select("k", "total")
    requires = {"t": [_.x >= 0, _.x.notnull(), _.k.notnull()]}
    sign = sv.verify(s, requires=requires, ensures=[_.total >= 0], on_inferred="warn")
    assert not routes.choose(sign, "duckdb").refused
    s2, uncapped, _capped = _unbounded_means()
    stated = sv.verify(s2, requires=uncapped, ensures=[sv.approx(_.avg <= 100)], on_inferred="warn")
    assert not routes.choose(stated, "duckdb").refused


@pytest.mark.parametrize("tolerance", [{"rel": None, "abs": 0.0}, {"rel": None, "abs": 1e-300}])
def test_an_approx_that_moves_no_bound_is_held_as_exact(tolerance) -> None:
    """#4475 X12: an `approx` whose tolerance moves no bound (zero, or below the
    doubles' spacing at 100) is the exact `avg <= 100`, which the route refuses
    as it refuses the comparison written without `approx`."""
    s, uncapped, _capped = _unbounded_means()

    def refused(ensures) -> bool:
        report = sv.verify(s, requires=uncapped, ensures=ensures, on_inferred="warn")
        return routes.choose(report, "duckdb").refused

    assert refused([_.avg <= 100])
    assert refused([sv.approx(_.avg <= 100, **tolerance)])
    assert not refused([sv.approx(_.avg <= 100)])


def test_an_unbounded_double_under_exact_doubles_is_a_problem_like_a_bound_above_zero(con) -> None:
    """#2486: with no bound at all a plan is no better off than with one above zero, which
    an exact observation does not meet. The message names the exits."""
    t = con.table("t")
    report = sv.verify(t.select("k"), ensures=[sv.equivalent(floats="exact")])
    unbounded = {"code": "unbounded", "column": "total", "why": "a SUM", "group": "", "option": "o"}
    r = _on_polars(report, cls="observed", problems=[unbounded])
    assert r.refused and "asks exact doubles" in r.why
    assert 'floats="plan"' in r.why and "sv.max_rows(n)" in r.why and "unverified=True" in r.why


def test_an_unbounded_mean_under_exact_doubles_is_refused_on_polars() -> None:
    s, uncapped, capped = _unbounded_means()
    for requires, what in ((uncapped, "has no bound on its distance"), (capped, "is within")):
        report = sv.verify(s, requires=requires, ensures=[sv.equivalent(floats="exact")])
        why = routes.choose(report, "polars").why
        assert "avg" in why and what in why, why


def test_the_checker_bounds_every_double_output_column() -> None:
    """The realization meets a row that bounds doubles per plan against the plan's `ε`, so
    `ε` must name every double output column (#2486): an empty one would meet nothing."""
    s, uncapped, capped = _unbounded_means()
    for requires in (uncapped, capped):
        report = sv.verify(s, requires=requires)
        doubles = {c for c, t in report.output.items() if t.is_floating()}
        assert doubles and doubles <= set(report._epsilon or {})


def _ranked(amount: str):
    """Each customer's rank by the sum of its amounts, descending (the census's `rank-by-sum`)."""
    t = ibis.table({"c": "int64", amount: "float64" if amount == "x" else "int64"}, name="t")
    s = t.group_by("c").aggregate(total=t[amount].sum())
    return s.mutate(rk=ibis.rank().over(order_by=ibis.desc(s.total)))


def test_a_rank_over_a_double_sum_is_refused_where_the_sum_is_inexact() -> None:
    """#2573: a rank orders near-equal sums, and an engine whose `sum_order` is not the
    reference's can order two customers the other way round, so the window's sort key is a
    threshold decision (rule #568). With integer amounts the sum is exact and nothing changes."""
    inexact = sv.verify(_ranked("x"), requires={"t": [_.x.between(0, 100), sv.max_rows(1000)]})
    for engine in ("polars", "spark"):
        r = routes.choose(inexact, engine)
        assert r.refused and "may keep other rows" in r.why, (engine, r.why)
    exact = sv.verify(_ranked("n"), requires={"t": [_.n.between(0, 100), sv.max_rows(1000)]})
    for engine in ("polars", "spark"):
        assert not routes.choose(exact, engine).refused, engine


def test_two_engines_rank_the_same_double_sums_differently() -> None:
    """The counterexample behind it (#2573): customers who hold the same amounts in another row
    order. Their sums differ in the last bits by engine, and so do their ranks."""
    import random

    duckdb = pytest.importorskip("duckdb")
    pl = pytest.importorskip("polars")
    random.seed(1)
    rows = []
    for p in range(60):
        amounts = [round(random.uniform(0.01, 9.99), 2) for _ in range(40)]
        shuffled = amounts[:]
        random.shuffle(shuffled)
        for customer, xs in ((f"a{p}", amounts), (f"b{p}", shuffled)):
            rows += [(customer, x) for x in xs]
    df = pl.DataFrame(rows, schema=["c", "x"], orient="row")
    con = duckdb.connect()
    con.register("t", df.to_arrow())
    ranked = con.sql("select c, rank() over (order by sum(x) desc) from t group by c").fetchall()
    on_duckdb = dict(ranked)
    summed = df.group_by("c").agg(pl.col("x").sum().alias("total"))
    ranked_on_polars = summed.with_columns(
        pl.col("total").rank("min", descending=True).cast(pl.Int64).alias("rk")
    )
    on_polars = {r["c"]: r["rk"] for r in ranked_on_polars.iter_rows(named=True)}
    assert sum(on_duckdb[c] != on_polars[c] for c in on_duckdb) > 0


@pytest.mark.parametrize("grouped", [False, True], ids=["ungrouped", "grouped"])
@pytest.mark.parametrize("bounded", [False, True], ids=["unbounded", "bounded"])
def test_polars_routes_corr_as_duckdb_does(grouped, bounded) -> None:
    """#2628, ruling 374. Where one side's values are all equal, the reference's `CORR` is
    NULL (D30), Polars's grouped `corr` is NaN, and its ungrouped one has no fixed kind
    (polars-corr-degenerate-ungrouped). The writer decides that case itself, so `CORR`
    needs no variance precondition on Polars: its route is taken exactly where DuckDB's
    is."""
    t = ibis.table({"k": "int64", "x": "float64", "y": "float64"}, name="t")
    source = t.group_by("k") if grouped else t
    requires = [_.x.between(-1000.0, 1000.0), _.y.between(-1000.0, 1000.0)] if bounded else []
    report = sv.verify(source.aggregate(c=t.x.corr(t.y)), requires=requires, on_inferred="ignore")
    route = report.route("polars")
    assert route.refused == report.route("duckdb").refused, route.why
    if bounded:
        assert route.taken is not None


def test_a_route_and_a_meaning_say_semantics():
    """#3390, F405: `Route.profile` and `Meaning.profile` are `semantics`, as the
    report's JSON already says; the old names raise."""
    import dataclasses

    from sverify.types import Meaning, Route

    route = Route("duckdb", "native", "duckdb", "why")
    assert route.semantics == "duckdb"
    with pytest.raises(AttributeError, match="profile"):
        getattr(route, "profile")  # noqa: B009
    with pytest.raises(TypeError, match="profile"):
        Route("duckdb", "native", why="why", profile="duckdb")  # type: ignore[call-arg]
    names = {f.name for f in dataclasses.fields(Meaning)}
    assert "semantics" in names and "profile" not in names
