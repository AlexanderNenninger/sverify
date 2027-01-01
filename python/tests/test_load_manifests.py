"""The manifests of installed engines, handed to the checker (#5012): each
process loads them before any other request, an engine whose manifest is
refused raises wherever it is used, and nothing kept from an earlier answer
stands in for the load. The first tests ask the checker itself, with copies of
sverify's own manifests under another engine's name. The others need manifests
that end the process or change between requests, and a log of the requests: a
stand-in for `substrait-check --serve` answers them in the same format."""

from __future__ import annotations

import functools
import hashlib
import json
import os
import stat
import subprocess
import sys
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import ibis
import pyarrow as pa
import pytest

import sverify as sv
import sverify.engines
from _pipelines import doubled, make_orders, paid
from _repo import ROOT, needs_repo
from _snowflake import needs_snowflake
from sverify import _checker, _lean_tables, _manifests, _plugins, _support, cli, routes
from sverify._checker import _CHECKER, PROTOCOL, run_checker
from sverify._plugins import PLUGIN_API, EnginePlugin, Profile, Runner
from sverify.engine import engine_plan, written_plan
from sverify.errors import (
    EngineMissingError,
    EngineVersionError,
    EngineVersionWarning,
    PluginConflictError,
    UnsupportedError,
)
from sverify.ibis_substrait import to_substrait_json
from sverify.sql.core import to_sql
from test_readme import _blocks

T = ibis.table({"id": "int64", "x": "int64"}, name="t")


def _copy(engine: str, name: str) -> dict[str, Any]:
    """The checker's manifest of its own `engine` as one of `name`, sealed
    again. It claims no verdict for its own run."""
    path = str(_checker.checker_path())
    text = subprocess.run([path, "--manifest", engine], capture_output=True, check=True).stdout
    manifest = json.loads(text)
    manifest["header"]["engine"] = name
    if "lift" in manifest:
        manifest["lift"]["ownVerdict"] = False
    return _sealed(manifest)


def generated_proofs() -> bool:
    """Did the checker's own build check the generated proofs?"""
    path = str(_checker.checker_path())
    done = subprocess.run([path, "--build"], capture_output=True, text=True, check=True)
    return done.stdout == "generated proofs checked\n"


def _derived(engine: str, name: str) -> dict[str, Any]:
    """The manifest the checker derives for `name`, which runs on `engine`."""
    args = [str(_checker.checker_path()), "--derive-manifest", engine, name]
    return json.loads(subprocess.run(args, capture_output=True, check=True).stdout)


def _sealed(manifest: dict[str, Any]) -> dict[str, Any]:
    header = {k: v for k, v in manifest["header"].items() if k != "seal"}
    text = json.dumps(
        manifest | {"header": header}, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return manifest | {"header": header | {"seal": hashlib.sha256(text.encode()).hexdigest()}}


def test_the_checker_answers_for_engines_from_their_manifests(engines) -> None:
    """Two engines from outside, side by side, each judged by its own table."""
    engines(mydb=_copy("polars", "mydb"), sparky=_copy("spark", "sparky"))
    for name in ("mydb", "sparky"):
        assert _plugins.plugins()[name].engine == name
        report = sv.verify(T.mutate(y=T.x + 1), requires=[ibis._.x < 100], semantics=name)
        assert report.verdict == "proved", report
    choices = _checker.lean_table("options")["choices"]
    stated = {e: [(r["group"], r["option"], r["choice"]) for r in choices[e]] for e in choices}
    assert stated["mydb"] == stated["polars"] != stated["sparky"] == stated["spark"]
    # A proof from outside counts where the build that printed the manifest checked its own.
    evidence = {e: {r.get("evidence") for r in choices[e]} for e in choices}
    assert ("proved" in evidence["mydb"]) == generated_proofs()
    templates = _checker.lean_table("lowering-table")
    assert templates["mydb"] == templates["polars"]
    assert routes.lean_transfer("reference", "mydb", []) == {"ok": True, "failures": []}


@pytest.fixture
def both_checkers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[str, str]]:
    """The checker of `sverify-snowflake`, which this job uses, and sverify's own. CI's
    `test (snowflake)` names the second in `SVERIFY_OWN_CHECKER`, and there it is no skip."""
    own = os.environ.get("SVERIFY_OWN_CHECKER")
    if own is None:
        assert not os.environ.get("SVERIFY_REQUIRE_SNOWFLAKE"), "SVERIFY_OWN_CHECKER is not set"
        pytest.skip("SVERIFY_OWN_CHECKER names no checker of sverify's own")
    monkeypatch.setenv("SVERIFY_CACHE_DIR", str(tmp_path / "cache"))
    yield str(_checker.checker_path()), own
    _new_process()


@needs_snowflake
def test_snowflakes_checker_states_the_model_of_sverifys_own(both_checkers) -> None:
    """Ruling 683, amendment B: a manifest's proofs hold for one where they hold for the other."""
    theirs, own = (
        json.loads(subprocess.run([path, "--model"], capture_output=True, check=True).stdout)
        for path in both_checkers
    )
    assert theirs == own
    assert own["model"]["hash"]


@needs_snowflake
@pytest.mark.parametrize("vouched", [True, False], ids=["proved", "capped"])
def test_snowflakes_checker_judges_another_packages_engine_as_sverifys_own(
    engines, both_checkers, monkeypatch, vouched
) -> None:
    """#6844: `sverify-snowflake` brings a checker of its own, which every engine then uses."""
    manifest = _copy("polars", "mydb")
    manifest["header"] |= {"generated_proofs": vouched, "axioms": ["propext"]}
    engines(mydb=_sealed(manifest))
    found = []
    for path in both_checkers:
        monkeypatch.setenv("SVERIFY_CHECKER", path)
        _new_process()
        report = sv.verify(T.mutate(y=T.x + 1), requires=[ibis._.x < 100], semantics="mydb")
        assert sv.verify(T.select("id")).verdict == "proved"  # it names no engine
        rows = _checker.lean_table("options")["observations"]["mydb"]
        answer = dict(routes.verdict(report, "mydb") or {})
        # Snowflake's checker also names its own engine there; the rest is compared.
        answer["transfer"] = {e: v for e, v in answer["transfer"].items() if e != "snowflake"}
        found.append((report.verdict, answer, rows))
    assert found[0] == found[1]
    _, answer, rows = found[0]
    assert answer["evidence"] == ("proved" if vouched else "tested")
    assert any("proved" in (r["row"]["evidence"] or {}) for r in rows) == vouched


@needs_snowflake
def test_snowflakes_checker_refuses_a_manifest_of_another_model(engines) -> None:
    manifest = _copy("polars", "mydb")
    manifest["header"]["model"] = {"hash": "0" * 64, "sverify": "9.9.9"}
    engines(mydb=_sealed(manifest))
    named = r"header\.model: sverify 9\.9\.9 \(0{12}\), and this checker's is sverify \d"
    with pytest.raises(PluginConflictError, match=named):
        _plugins.plugins()["mydb"]


@pytest.mark.parametrize("query", [T.select("id"), T.mutate(y=T.x + 1)], ids=["no option", "+"])
def test_a_manifest_nothing_vouches_for_proves_no_route(engines, query) -> None:
    """Ruling 576, M12: neither a plan that reads no option nor one whose rows have facts."""
    manifest = _copy("polars", "mydb")
    manifest["header"] |= {"generated_proofs": False}
    engines(mydb=_sealed(manifest))
    report = sv.verify(query, requires=[ibis._.x < 100], semantics="mydb")
    verdict = routes.verdict(report, "mydb") or {}
    assert (verdict["evidence"], verdict["tested_because"]) == ("tested", ["unvouched"])
    assert routes._tested_because(verdict)[0].startswith("nothing vouches for the proofs")


def test_the_checker_refuses_an_edited_manifest_alone(engines) -> None:
    edited = _copy("polars", "mydb")
    edited["header"]["generated_proofs"] = not edited["header"]["generated_proofs"]
    engines(mydb=edited, sparky=_copy("spark", "sparky"), broken="{")
    with pytest.raises(PluginConflictError, match=r"is refused: header\.seal: "):
        _plugins.plugins()["mydb"]
    with pytest.raises(PluginConflictError, match="is refused: not JSON"):
        _plugins.plugins()["broken"]
    assert _plugins.plugins()["sparky"].engine == "sparky"
    # sverify's own engines answer as before.
    assert sv.verify(T.select("id")).verdict == "proved"


def _refused(name: str, reason: str, **tracked: Any) -> dict[str, Any]:
    return {"name": name, "reason": reason, "ids": None, "issue": None} | tracked


def test_a_function_the_manifest_refuses_is_refused(install_plugins, tmp_path: Path) -> None:
    """#6842: with the manifest's reason, for a scalar function and an aggregate."""
    manifest = _copy("duckdb", "mydb")
    manifest["functions"]["refused"] = [
        _refused("add", "it adds in decimals", issue=2849),
        _refused("sum", "it rounds", ids=["mydb-sum"]),
        _refused("subtract", "it has none"),
    ]
    _write(path := tmp_path / "mydb.json", _sealed(manifest))
    install_plugins(("mydb", _run_as("mydb", "duckdb", path)[0]))
    for query, why in ((T.mutate(y=T.x + 1), "in decimals"), (T.agg(s=T.x.sum()), "it rounds")):
        with pytest.raises(UnsupportedError, match=why):
            plan = json.loads(written_plan(to_substrait_json(query)))
            _support.check(plan, "mydb", UnsupportedError)
    assert _support.supported("multiply", "mydb") and not _support.supported("add", "mydb")
    # What tracks it, by the issue or by the facts; nothing of one refused for good.
    for name, tracks in {
        "add": "see #2849, https://github.com/AlexanderNenninger/sverify/issues/2849",
        "sum": "see mydb-sum in its package's facts",
        "subtract": "",
    }.items():
        given = _support.reason(name, "mydb")
        assert given is not None and given[1] == tracks


def test_a_refused_function_sverify_does_not_know_is_named(engines) -> None:
    manifest = _copy("polars", "mydb")
    manifest["functions"]["refused"] = [_refused("ad", "misspelt")]
    engines(mydb=_sealed(manifest))
    with pytest.raises(PluginConflictError, match="lists the function 'ad', which sverify"):
        _checker.engine_entry(_plugins.plugins()["mydb"])


@pytest.mark.parametrize(
    ("version", "outcome"), [("1.2.3", None), ("1.2.9", "warns"), ("1.3", "refused")]
)
def test_the_manifests_version_range_decides_which_versions_run(engines, version, outcome) -> None:
    """#6842: 1.3 is another minor, and the range ends there."""
    manifest = _copy("polars", "mydb")
    manifest["header"] |= {"versions": ["1.2.3"], "version_range": ["1.0", "1.3"]}
    engines(mydb=_sealed(manifest))
    if outcome == "refused":
        with pytest.raises(EngineVersionError, match=r">=1\.0,<1\.3"):
            routes.check_version("mydb", version)
    elif outcome == "warns":
        with pytest.warns(EngineVersionWarning, match="1.2.9"):
            assert routes.check_version("mydb", version)
    else:
        assert routes.check_version("mydb", version) is None
    if outcome is None:  # below the probed minor, and inside the range
        with pytest.warns(EngineVersionWarning):
            routes.check_version("mydb", "1.1")


def test_a_refused_manifest_stops_no_plan_of_another_engine(tmp_path, install_plugins) -> None:
    """#6843: `verify` asked for a verdict on every engine a portable plan can run on."""
    edited = _copy("polars", "mydb")
    edited["header"]["generated_proofs"] = not edited["header"]["generated_proofs"]
    records = []
    for engine, manifest in {"mydb": edited, "sparky": _copy("spark", "sparky")}.items():
        _write(tmp_path / engine, manifest)
        record = _record(engine, tmp_path / engine)
        assert record.profile is not None
        profile = replace(record.profile, translation="its lowering")
        records.append((engine, replace(record, profile=profile)))
    install_plugins(*records)
    report = sv.verify(T.mutate(y=T.x + 1), requires=[ibis._.x < 100])
    assert report.verdict == "proved"
    assert report.route("sparky").taken == "translated"
    with pytest.raises(PluginConflictError, match=r"engine 'mydb' .* refused: header\.seal: "):
        report.route("mydb")


@pytest.mark.parametrize("manifest", [_copy, _derived])
def test_a_report_names_the_manifests_it_rests_on(engines, monkeypatch, manifest) -> None:
    """#5018: each loaded engine's package and seal, which a report read back keeps, also for a
    manifest derived from another engine's (#6885)."""
    query = T.mutate(y=T.x + 1)
    assert "manifests" not in json.loads(sv.verify(query).to_json())["checker"]
    mydb = manifest("polars", "mydb")
    engines(mydb=mydb, broken="{")
    monkeypatch.setitem(_plugins._registry().packages, "mydb", "acme-mydb==1.2")
    report = sv.verify(query, requires=[ibis._.x < 100], semantics="mydb")
    seal = mydb["header"]["seal"]
    written = report.to_json()
    named = {"mydb": {"package": "acme-mydb==1.2", "seal": seal}}
    assert json.loads(written)["checker"]["manifests"] == named
    line = f"manifest of mydb: acme-mydb==1.2, seal {seal}"
    assert line in report.details().splitlines()
    back = sv.Report.from_json(written)
    assert json.loads(back.to_json())["checker"]["manifests"] == named
    assert line in back.details().splitlines()


def test_a_record_and_a_printed_manifest_write_a_theorem_alike(
    install_plugins, tmp_path: Path
) -> None:
    """#5011: Polars's record names its guard-free theorem as the checker prints it."""
    polars = _plugins.plugins()["polars"].profile
    assert polars is not None and polars.guard_free_theorem
    records = []
    for engine, theorem in {
        "mydb": polars.guard_free_theorem,
        "misspelt": polars.guard_free_theorem + "_",
    }.items():
        _write(path := tmp_path / f"{engine}.json", _copy("polars", engine))
        profile = Profile(manifest=path, guard_free_theorem=theorem)
        records.append((engine, EnginePlugin(engine=engine, profile=profile, built_for=PLUGIN_API)))
    install_plugins(*records)
    assert _plugins.plugins()["mydb"].engine == "mydb"
    with pytest.raises(PluginConflictError, match=f"guardFree: {polars.guard_free_theorem}, and"):
        _plugins.plugins()["misspelt"]


def test_a_loaded_engines_doubles_have_its_own_bound(engines) -> None:
    """Ruling 547: the report's bound speaks for sverify's engines alone."""
    m = ibis.table({"g": "int64", "v": "float64"}, name="m")
    mean = m.group_by("g").agg(a=m.v.mean())
    conditions = [ibis._.v.between(-1000, 1000), sv.max_rows(1000)]
    before = sv.verify(mean, requires=conditions)
    assert before._epsilon
    engines(mydb=_copy("polars", "mydb"))
    after = sv.verify(mean, requires=conditions)
    own = (routes.verdict(after, "mydb") or {})["epsilon"]
    assert own and routes.epsilon_on(after, "mydb") == own
    with pytest.raises(UnsupportedError, match="bounds no doubles on mydb.*sv.verify"):
        routes.epsilon_on(before, "mydb")
    assert routes.epsilon_on(before, "polars")


def _without(option: str, name: str) -> dict[str, Any]:
    """Spark's manifest as `name`, with no word on `option`."""
    manifest = _copy("spark", name)
    manifest["table"]["choices"] = [c for c in manifest["table"]["choices"] if c[1][0] != option]
    if option == "sum_order":  # what its window sums then say more than the model reads
        manifest["profile"]["unmodelled"] = [["win.agg", "window_sum_algo"]]
    return _sealed(manifest)


def test_a_bound_is_proved_only_from_what_the_manifest_states(engines) -> None:
    """#6327: an option that a manifest leaves out proves no bound that rests on it."""
    m = ibis.table({"g": "int64", "i": "int64", "v": "float64"}, name="m")
    window = ibis.window(group_by="g", order_by="i", preceding=2, following=0)
    queries = {
        "sum_order": m.group_by("g").agg(a=m.v.sum()),
        "window_sum_algo": m.select(a=m.v.sum().over(window)),
        "stat_algo": m.group_by("g").agg(a=m.v.var()),
    }
    engines(whole=_copy("spark", "whole"), **{o: _without(o, o) for o in queries})
    conditions = [ibis._.v.between(-10, 10), sv.max_rows(1000)]
    for option, query in queries.items():
        report = sv.verify(query, requires=conditions)
        for engine in ("spark", "whole", option):
            bounds = (routes.verdict(report, engine) or {})["epsilon"]["a"]["bounds"]
            proved = bool(bounds) and all(b["proved"] for b in bounds.values())
            assert proved == (engine != option), (option, engine, bounds)


def test_what_a_table_leaves_out_is_not_exact(engines) -> None:
    """Ruling 456, A4: a table that doesn't say how the engine divides, or in what order it adds
    up doubles, refuses the plan whose rows depend on it. The whole table runs the plan."""
    m = ibis.table({"g": "int64", "v": "float64"}, name="m")
    queries = {
        "rounding": m.filter(m.v / 49 >= 1),
        "sum_order": m.group_by("g").agg(s=m.v.sum()).filter(ibis._.s < 1e9),
    }
    engines(whole=_copy("spark", "whole"), **{o: _without(o, o) for o in queries})
    for option, query in queries.items():
        report = sv.verify(query, requires=[ibis._.v.between(1, 100), sv.max_rows(1000)])
        refused = {
            e: (routes.verdict(report, e) or {})["class"] == "refused"
            for e in ("spark", "whole", option)
        }
        assert refused == {"spark": False, "whole": False, option: True}


def test_a_manifest_states_how_close_its_exp_is(engines) -> None:
    """#6327: without the portable `libm`, `exp`'s bound rests on what the engine states."""
    m = ibis.table({"v": "float64"}, name="m")
    query, conditions = m.select(a=m.v.exp()), [ibis._.v.between(-10, 10), sv.max_rows(1000)]
    ulps = _copy("spark", "x")["profile"]["elemUlps"]

    def stating(name: str, exp: list[list[str]]) -> dict[str, Any]:
        manifest = _copy("spark", name)
        manifest["profile"]["elemUlps"] = [e for e in ulps if e[0] != "exp"] + exp
        return _sealed(manifest)

    engines(
        silent=stating("silent", []),
        close=stating("close", [["exp", "2/1"]]),
        far=stating("far", [["exp", "3/1"]]),
    )
    with pytest.raises(PluginConflictError, match=r"profile\.elemUlps: no bound for exp: "):
        _plugins.plugins()["silent"]
    report = sv.verify(query, requires=conditions)
    found = {
        e: (routes.verdict(report, e) or {})["epsilon"]["a"] for e in ("spark", "close", "far")
    }
    assert found["spark"] == found["close"]
    assert found["close"]["bounds"]["abs"]["proved"]
    assert found["far"]["unbounded"] and not found["far"]["bounds"]


def _checked(manifest: dict[str, Any], proofs: bool = True) -> dict[str, Any]:
    """`manifest` as a build prints it that checked the generated proofs, or didn't. A plain
    `lake build` of the checker lists the proofs it left out as `sorryAx`."""
    header = manifest["header"]
    axioms = [a for a in header["axioms"] if a != "sorryAx"]
    return _sealed(manifest | {"header": header | {"generated_proofs": proofs, "axioms": axioms}})


X = ibis.table({"k": "int64", "x": "float64", "y": "float64"}, name="t")
BOUNDED = {"t": [ibis._.x.between(-1e6, 1e6), ibis._.y.between(1.0, 1e6)]}


def test_a_loaded_engine_has_the_theorems_its_manifest_names(engines) -> None:
    """Ruling 584: what a run on it may leave out is what the compiled entry's may, and
    nothing where the build that printed the manifest didn't check its proofs."""
    engines(
        mydb=_checked(_copy("duckdb", "mydb")),
        capped=_checked(_copy("duckdb", "capped"), proofs=False),
        lazy=_checked(_copy("polars", "lazy")),
        lazy_capped=_checked(_copy("polars", "lazy_capped"), proofs=False),
    )
    report = sv.verify(X.select(v=X.x * X.y + X.x / X.y), requires=BOUNDED)
    answers = report._engines or {}
    names = ("guard_free_theorem", "marks_theorem")
    # An engine whose checker isn't this one may answer from its package's record.
    stated = {e: tuple(answers[e].get(n) for n in names) for e in answers}
    assert stated["mydb"] == stated["duckdb"] == (None, "Rel.duckdb_marks_written")
    assert stated["lazy"] == stated["polars"] == ("Rel.polars_sound_divided", None)
    assert stated["capped"] == stated["lazy_capped"] == (None, None)
    for marks in (report._unchecked_on or {}).values():
        assert (marks or {}).get("mydb") == (marks or {}).get("duckdb")
        assert "capped" not in (marks or {})


def _run_as(engine: str, own: str, path: Path, **profile: str) -> tuple[EnginePlugin, list[Any]]:
    """A record of `engine` that runs as sverify's `own`, and the keywords of its runs."""
    ran: list[Any] = []
    runner = _plugins.plugins()[own].runner
    assert runner is not None and runner.run_tables is not None
    run, run_tables = runner.run, runner.run_tables

    @functools.wraps(run)
    def spy(*args: Any, **kw: Any) -> Any:
        ran.append(kw)
        return run(*args, **kw)

    def tables(*args: Any, **kw: Any) -> Any:
        ran.append(kw)
        return run_tables(*args, **kw)

    record = EnginePlugin(
        engine=engine,
        profile=Profile(manifest=path, translation=f"{own}'s", **profile),  # type: ignore[arg-type]
        runner=replace(runner, run=spy, run_tables=tables, session=None),
        built_for=PLUGIN_API,
    )
    return record, ran


def test_a_loaded_engine_runs_marked_expressions_without_their_checks(
    install_plugins, tmp_path: Path
) -> None:
    """Ruling 584 R5: DuckDB's runner under another name gets DuckDB's marks, and gives its
    rows, the rows of a run with every check."""
    _write(path := tmp_path / "mydb.json", _checked(_copy("duckdb", "mydb")))
    record, ran = _run_as("mydb", "duckdb", path)
    install_plugins(("mydb", record))
    report = sv.verify(X.select(X.k, v=X.x * X.y + X.x / X.y), requires=BOUNDED)
    con = sv.connect()
    con.put("t", pa.table({"k": [0, 1, 2], "x": [1.0, -2.5, 0.0], "y": [1.0, 2.0, 1e6]}))
    rows = report.run(con, "mydb").to_pylist()
    marks = ran[-1]["unchecked"]
    assert report._run_plan is None and report.internal_plan is not None
    assert marks is not None
    assert marks == report._marks_of(written_plan(report.internal_plan), "duckdb")
    plan = report._plan_to_run("translated", checked=True, engine="mydb")
    assert "overflow to infinity" in to_sql(plan, "duckdb")
    assert "overflow to infinity" not in to_sql(plan, "duckdb", unchecked=marks)
    assert rows == report.run(con, "duckdb").to_pylist()
    assert rows == report.run(con, "mydb", check_requires=False).to_pylist()
    assert ran[-1].get("unchecked") is None


def test_a_runner_that_takes_no_marks_runs_with_every_check(
    install_plugins, tmp_path: Path
) -> None:
    """The manifest names a marks theorem, and the package's runner declares no `unchecked`."""
    _write(path := tmp_path / "mydb.json", _checked(_copy("duckdb", "mydb")))
    record, _ = _run_as("mydb", "duckdb", path)
    ran: list[Any] = []
    own = _plugins.plugins()["duckdb"].runner
    assert own is not None and record.runner is not None

    def run(
        con: Any,
        plan: str,
        session: Any,
        *,
        keep: Any,
        finite: Any,
        tie_free: Any,
        rows: Any = "sequence",
    ) -> Any:
        ran.append(plan)
        return own.run(con, plan, session, keep=keep, finite=finite, tie_free=tie_free, rows=rows)

    install_plugins(("mydb", replace(record, runner=replace(record.runner, run=run))))
    report = sv.verify(X.select(X.k, v=X.x * X.y + X.x / X.y), requires=BOUNDED)
    assert (report._engines or {})["mydb"]["marks_theorem"]
    con = sv.connect()
    con.put("t", pa.table({"k": [0, 1], "x": [1.0, -2.5], "y": [1.0, 2.0]}))
    assert report.run(con, "mydb").to_pylist() == [{"k": 0, "v": 2.0}, {"k": 1, "v": -6.25}]
    assert ran


@pytest.mark.parametrize("proofs", [True, False])
def test_a_loaded_engines_exact_run_names_its_theorems(
    install_plugins, tmp_path: Path, proofs: bool
) -> None:
    """#6849: as the same run on Polars does, and only where the build checked the
    manifest's proofs."""
    _write(path := tmp_path / "mydb.json", _checked(_copy("polars", "mydb"), proofs=proofs))
    record, _ = _run_as("mydb", "polars", path)
    install_plugins(("mydb", record))
    con = sv.connect()
    con.put("t", pa.table({"id": [1, 2], "x": [3, 4]}))
    report = sv.verify(T.select("id", "x"), requires=["id IS NOT NULL"], ensures=["id IS NOT NULL"])
    for engine in ("polars", "mydb"):
        assert report.run(con, engine, optimize=False).num_rows == 2
    polars, mydb = (report.routes[e].exact_run for e in ("polars", "mydb"))
    assert polars
    assert mydb == (polars if proofs else ())


@pytest.mark.parametrize("proofs", [True, False])
def test_a_loaded_engine_runs_the_plan_its_kind_divides(
    install_plugins, tmp_path: Path, proofs: bool
) -> None:
    """Ruling 585: an engine whose manifest selects a kind runs the plan the checker
    rewrites. Without its guards only where the build checked the manifest's proofs; the
    plan and the rows are the same with them."""
    _write(path := tmp_path / "lazy.json", _checked(_copy("polars", "lazy"), proofs=proofs))
    record, ran = _run_as("lazy", "polars", path, guard_free_theorem="Rel.polars_sound_divided")
    install_plugins(("lazy", record))
    con = sv.connect()
    values = pa.array([Decimal("12.35"), Decimal("-0.05"), None], pa.decimal128(10, 2))
    con.put("t", pa.table({"a": values}))
    t = con.table("t")
    report = sv.verify(t.aggregate(m=t.a.mean()))
    assert report._guard_free, report
    exact = report._exact_lowering or {}
    assert (exact["polars"], exact["lazy"]) == (True, proofs)
    assert report._run_plan is None and report.internal_plan is not None
    plan = written_plan(report.internal_plan)
    assert engine_plan(plan, "lazy") == engine_plan(plan, "polars")
    assert "sverify_decimal_avg" in engine_plan(plan, "lazy")
    assert report.run(con, "lazy").to_pylist() == [{"m": Decimal("6.150000")}]
    assert bool(ran[-1].get("guard_free")) is proofs


@pytest.mark.parametrize("named", ["Rel.polars_sound_divided", ""])
def test_a_guard_free_run_needs_the_theorem_of_manifest_and_record(
    install_plugins, tmp_path: Path, named: str
) -> None:
    """A record that names no theorem has no writer without guards, so its runs keep them."""
    _write(path := tmp_path / "lazy.json", _checked(_copy("polars", "lazy")))
    record, ran = _run_as("lazy", "polars", path, guard_free_theorem=named)
    install_plugins(("lazy", record))
    t = ibis.table({"a": "int64", "b": "int64"}, name="t")
    bounded = {"t": [ibis._.a.between(0, 1000), ibis._.b.between(1, 1000)]}
    report = sv.verify(t.select(q=t.a // t.b), requires=bounded)
    con = sv.connect()
    con.put("t", pa.table({"a": [6, 9, 1000], "b": [3, 1, 100]}))
    assert report.run(con, "lazy").to_pylist() == [{"q": 2}, {"q": 9}, {"q": 10}]
    assert ran[-1].get("guard_free", False) is bool(named)


def test_a_report_runs_on_an_engine_only_under_the_manifest_it_was_made_with(
    install_plugins, tmp_path: Path
) -> None:
    """Ruling 689 (#6836): a report said "proved" and ran without guards after the file's proofs
    stopped counting, and it ran where the file no longer says what the plan needs."""
    first = _checked(_copy("polars", "lazy"))
    unproved = _checked(first, proofs=False)
    silent = json.loads(json.dumps(unproved))
    silent["table"]["choices"] = [c for c in silent["table"]["choices"] if c[1][0] != "overflow"]
    silent["rows"] = [r for r in silent["rows"] if r[1][0] != "overflow"]
    other = _checked(_copy("polars", "other"))
    records = []
    paths = {"lazy": tmp_path / "lazy.json", "other": tmp_path / "other.json"}
    for engine, manifest in (("lazy", first), ("other", other)):
        _write(paths[engine], manifest)
        record, _ = _run_as(engine, "polars", paths[engine])
        records.append((engine, record))
    install_plugins(*records)
    con = sv.connect()
    con.put("t", pa.table({"id": [1, 2], "x": pa.array([7, None], pa.int64())}))
    query = T.mutate(y=T.x // 2).select("id", "y")
    rows = [{"id": 1, "y": 3}, {"id": 2, "y": None}]

    def verify() -> sv.Report:
        return sv.verify(query, requires={"t": [ibis._.x.isnull() | ibis._.x.between(0, 100)]})

    old = verify()
    read_back = sv.Report.from_json(old.to_json())
    assert old.run(con, "lazy").to_pylist() == rows
    for changed in (unproved, _sealed(silent)):
        _write(paths["lazy"], changed)
        for report in (old, read_back):
            route = report.route("lazy")
            assert route.refused
            assert first["header"]["seal"] in route.why
            assert changed["header"]["seal"] in route.why
            assert not report.route("polars").refused
            assert report.verdict == sv.Verdict.PROVED
        # A report read back keeps no plan, so it runs nowhere.
        with pytest.raises(routes.RouteError, match=r"manifest of lazy .*`sv\.verify`"):
            old.run(con, "lazy")
        with pytest.raises(routes.RouteError, match="manifest of lazy"):
            old.run(con, "lazy", check_requires=False)
        for engine in ("polars", "duckdb", "other"):
            assert old.run(con, engine).to_pylist() == rows
        if changed is unproved:
            assert verify().run(con, "lazy").to_pylist() == rows
        else:  # what a new report refuses, for its own reason
            with pytest.raises(routes.RouteError, match="overflow"):
                verify().run(con, "lazy")
    _write(paths["lazy"], first)
    assert old.run(con, "lazy").to_pylist() == rows


#: A stand-in for the checker. A manifest here is `{"engine", "seal"}`, with
#: `refused` for one it refuses and `dies` for one that ends the process. Its
#: other answers name the seals it loaded. It logs the flag of each request.
FAKE = f"""#!{sys.executable}
import json, os, sys
if sys.argv[1:] == ["--version"]:
    print("substrait-check protocol {PROTOCOL}")
    sys.exit(0)
if sys.argv[1:] != ["--serve"]:
    sys.exit(2)
log = open(LOG, "a")
print("start", file=log, flush=True)
loaded = {{}}
asked = False

def load(texts):
    out = []
    for text in texts:
        try:
            m = json.loads(text)
        except ValueError:
            out.append({{"engine": None, "refused": "not JSON"}})
            continue
        if m.get("dies"):
            os._exit(3)
        what = "refused" if "refused" in m else "seal"
        out.append({{k: m[k] for k in ("engine", what) if k in m}})
    names = [e["engine"] for e in out]
    for e in out:
        if "seal" in e and names.count(e["engine"]) > 1:
            del e["seal"]
            e["refused"] = "two manifests name this engine"
    loaded.update({{e["engine"]: e["seal"] for e in out if "seal" in e}})
    return json.dumps({{"manifests": out}})

while line := sys.stdin.buffer.readline():
    flag, n = line.decode().split()
    text = sys.stdin.buffer.read(int(n)).decode()
    print(flag, file=log, flush=True)
    code, err = 0, ""
    if flag == "--load-manifests":
        if asked:
            code, out, err = 1, "", "error: --load-manifests comes first and once"
        else:
            out = load(json.loads(text))
    elif flag == "--options":
        keys = ("choices", "functions", "observations", "options", "profiles")
        out = json.dumps({{k: {{}} for k in keys}}
                         | {{"loaded": loaded}})
    else:
        out = json.dumps(loaded)
    asked = True
    out, err = out.encode(), err.encode()
    sys.stdout.buffer.write(b"%d %d %d\\n" % (code, len(out), len(err)) + out + err)
    sys.stdout.buffer.flush()
"""


@pytest.fixture
def log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The stand-in as the checker in use, and the file it logs to."""
    log = tmp_path / "log"
    log.touch()
    _install(tmp_path / "substrait-check", log)
    monkeypatch.setenv("SVERIFY_CHECKER", str(tmp_path / "substrait-check"))
    monkeypatch.setenv("SVERIFY_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.delenv("SVERIFY_CACHE", raising=False)
    _new_process()
    yield log
    _new_process()


def _install(path: Path, log: Path) -> None:
    path.write_text(FAKE.replace("LOG", repr(str(log))), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


def _new_process() -> None:
    """Forget what a new Python process would not know."""
    _CHECKER.close()
    _CHECKER.fatal.clear()
    for memo in (_checker._run_checker, _checker._answers, _checker._loaded_table):
        memo.cache_clear()


@pytest.fixture
def engines(tmp_path: Path, install_plugins: Callable[..., None]) -> Callable[..., dict[str, Path]]:
    """Install an engine for each keyword, whose manifest holds its value."""

    def install(**manifests: object) -> dict[str, Path]:
        paths = {}
        for engine, manifest in manifests.items():
            paths[engine] = tmp_path / f"{engine}.json"
            _write(paths[engine], manifest)
        install_plugins(*((e, _record(e, p)) for e, p in paths.items()))
        return paths

    return install


def _record(engine: str, path: Path) -> EnginePlugin:
    return EnginePlugin(engine=engine, profile=Profile(manifest=path), built_for=PLUGIN_API)


def _write(path: Path, manifest: object) -> None:
    text = manifest if isinstance(manifest, str) else json.dumps(manifest)
    path.write_text(text, encoding="utf-8")


def _named(engine: str, **more: object) -> dict[str, object]:
    return {"engine": engine, "seal": f"seal-{engine}"} | more


def _loaded(stdin: str = "x", flag: str = "--rows") -> dict[str, str]:
    """The seals the process that answers a request has loaded."""
    return json.loads(run_checker((flag,), stdin)[1])


def test_without_a_manifest_nothing_is_loaded(log: Path) -> None:
    assert _loaded() == {}
    assert log.read_text(encoding="utf-8").split() == ["start", "--rows"]
    assert _checker.checker_build() == _checker._build(os.environ["SVERIFY_CHECKER"])


def test_a_process_loads_the_manifests_first_and_once(log: Path, engines) -> None:
    engines(mydb=_named("mydb"), other=_named("other"))
    assert _loaded("a") == _loaded("b") == {"mydb": "seal-mydb", "other": "seal-other"}
    assert _plugins.plugins()["mydb"].engine == "mydb"
    assert log.read_text(encoding="utf-8").split() == [
        "start",
        "--load-manifests",
        "--rows",
        "--rows",
    ]


def test_the_checker_record_names_the_manifests_that_were_taken(log: Path, engines) -> None:
    """The seals are the checker's, and a refused manifest has none."""
    assert "manifests" not in _checker.checker_record()
    assert log.read_text(encoding="utf-8") == ""  # no process is started for the record
    engines(mydb=_named("mydb"), bad=_named("bad", refused="seal: it does not match"))
    assert _checker.checker_record()["manifests"] == {
        "mydb": {"package": None, "seal": "seal-mydb"}
    }


def test_a_restarted_process_loads_them_again(log: Path, engines) -> None:
    engines(mydb=_named("mydb"))
    _loaded("a")
    _CHECKER.close()
    assert _loaded("b") == {"mydb": "seal-mydb"}
    assert log.read_text(encoding="utf-8").split() == ["start", "--load-manifests", "--rows"] * 2


def test_other_installed_engines_get_another_process(log: Path, engines, tmp_path: Path) -> None:
    engines(mydb=_named("mydb"))
    assert _loaded() == {"mydb": "seal-mydb"}
    more = tmp_path / "more.json"
    _write(more, _named("more"))
    with sv.engines.installed(_record("more", more)):
        assert _loaded() == {"mydb": "seal-mydb", "more": "seal-more"}
    assert _loaded("again") == {"mydb": "seal-mydb"}


REFUSED = {
    "the checker refuses it": (_named("mydb", refused="rows[3]: no such option"), "rows"),
    "malformed": ("{", "not JSON"),
    "it ends the process": (_named("mydb", dies=True), "the checker stopped while it read"),
    "another engine's": (_named("theirs"), "the file is the engine 'theirs''s"),
}


@pytest.mark.parametrize(("manifest", "why"), REFUSED.values(), ids=REFUSED)
def test_a_refused_manifest_stops_its_engine_alone(log: Path, engines, manifest, why) -> None:
    engines(mydb=manifest, other=_named("other"))
    for _ in range(2):  # at every use, not only the first
        with pytest.raises(PluginConflictError, match="the manifest of the engine 'mydb'") as e:
            _plugins.plugins()["mydb"]
        assert why in str(e.value)
    assert _plugins.plugins()["other"].engine == "other"
    assert _loaded() == {"other": "seal-other"}


def test_a_refused_engine_is_refused_by_what_takes_its_name(log: Path, engines) -> None:
    engines(mydb=_named("mydb", refused="seal: it does not match"))
    t = ibis.table({"id": "int64"}, name="t")
    for use in (
        lambda: sv.connect("mydb"),
        lambda: sv.verify(t, semantics="mydb"),
        lambda: sv.sql("SELECT id FROM t", dialect="mydb", tables={"t": {"id": "int64"}}),
    ):
        with pytest.raises(PluginConflictError, match="seal: it does not match"):
            use()


def test_a_file_that_ends_the_process_is_tried_once(log: Path, engines) -> None:
    engines(bad=_named("bad", dies=True), good=_named("good"))
    assert _loaded("a") == {"good": "seal-good"}
    first = Counter(log.read_text(encoding="utf-8").split())
    # Both; each alone; the good one.
    assert (first["start"], first["--load-manifests"]) == (4, 4)
    _CHECKER.close()
    assert _loaded("b") == {"good": "seal-good"}
    assert Counter(log.read_text(encoding="utf-8").split())["start"] == first["start"] + 1


def test_a_file_under_a_wrong_record_leaves_the_right_one(log: Path, engines) -> None:
    """Both name `mydb`, so the checker refuses both. Only the record that
    names another engine's file is at fault."""
    engines(imposter=_named("mydb"), mydb=_named("mydb"))
    assert _plugins.plugins()["mydb"].engine == "mydb"
    with pytest.raises(PluginConflictError, match="the file is the engine 'mydb''s"):
        _plugins.plugins()["imposter"]
    assert _loaded() == {"mydb": "seal-mydb"}


def test_a_file_that_cannot_be_read_is_refused(log: Path, engines) -> None:
    paths = engines(mydb=_named("mydb"), other=_named("other"))
    paths["mydb"].write_bytes(b"\xff")
    with pytest.raises(PluginConflictError, match="mydb.json: it is not UTF-8"):
        _plugins.plugins()["mydb"]
    paths["mydb"].unlink()
    with pytest.raises(PluginConflictError, match="cannot read .*mydb.json: No such file"):
        _plugins.plugins()["mydb"]
    assert _loaded() == {"other": "seal-other"}


def test_an_edited_file_is_loaded_again(log: Path, engines) -> None:
    """The edit leaves the stated seal, as a hand edit does: neither the
    memo's answer nor the disk's is taken for the new contents."""
    paths = engines(mydb=_named("mydb"))
    before = _checker.checker_build(), _checker.tables_at()
    assert _loaded(flag="--contract") == {"mydb": "seal-mydb"}
    _write(paths["mydb"], _named("mydb", refused="seal: it does not match"))
    assert _loaded(flag="--contract") == {}
    assert _checker.checker_build() != before[0] and _checker.tables_at() != before[1]
    with pytest.raises(PluginConflictError, match="seal: it does not match"):
        _plugins.plugins()["mydb"]


def test_an_answer_on_disk_is_no_word_on_the_manifest(log: Path, engines) -> None:
    """A new process takes the plan's answer from the disk and asks the
    checker about the manifest all the same."""
    engines(mydb=_named("mydb"))
    _loaded(flag="--contract")
    _new_process()
    log.write_text("", encoding="utf-8")
    assert _loaded(flag="--contract") == {"mydb": "seal-mydb"}
    assert log.read_text(encoding="utf-8") == ""
    _plugins.plugins()["mydb"]
    assert log.read_text(encoding="utf-8").split() == ["start", "--load-manifests"]


def test_a_first_use_without_a_checker_leaves_the_engine_unusable(
    log: Path, engines, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    engines(mydb=_named("mydb"))
    monkeypatch.setenv("SVERIFY_CHECKER", str(tmp_path / "none"))
    for _ in range(2):
        with pytest.raises(FileNotFoundError):
            _plugins.plugins()["mydb"]
    monkeypatch.setenv("SVERIFY_CHECKER", str(tmp_path / "substrait-check"))
    assert _plugins.plugins()["mydb"].engine == "mydb"


def test_the_tables_with_rows_by_engine_come_from_the_process(log: Path, engines) -> None:
    engines(mydb=_named("mydb"))
    assert _checker.lean_table("options")["loaded"] == {"mydb": "seal-mydb"}
    assert _manifests.TABLES & set(_lean_tables.EXPORTS) == {
        "options",
        "lowering-table",
        "lift-table",
    }


def test_a_transfer_is_asked_of_the_process(log: Path, engines) -> None:
    engines(mydb=_named("mydb"))
    assert json.loads(routes._transfer("unused", "{}") or "") == {"mydb": "seal-mydb"}
    assert log.read_text(encoding="utf-8").split() == ["start", "--load-manifests", "--transfer"]


GUARD_FREE = {"theorems": {"guardFree": "Rel.mydb_sound"}}


def test_a_changed_manifest_is_one_of_another_seal(log: Path, engines) -> None:
    """Ruling 689: compared by the seal, and to have none counts (R6)."""

    def changed(engine: str, **made: str) -> str | None:
        manifests = {e: {"package": None, "seal": seal} for e, seal in made.items()}
        report: Any = SimpleNamespace(_checker={"manifests": manifests} if made else {})
        return routes.outdated(report, engine)

    engines(mydb=_named("mydb"), broken=_named("broken", refused="no"))
    assert changed("mydb", mydb="seal-mydb") is None
    assert changed("mydb", mydb="seal-mydb", other="gone") is None
    assert changed("duckdb", mydb="gone") is None
    another = changed("mydb", mydb="gone")
    assert another is not None and "seal gone" in another and "seal seal-mydb" in another
    assert "made with no manifest of mydb" in (changed("mydb") or "")
    assert "none is loaded now" in (changed("duckdb", duckdb="gone") or "")
    assert "none is loaded now" in (changed("broken", broken="gone") or "")


@pytest.mark.parametrize(
    ("named", "manifest", "stated"),
    [
        ("Rel.mydb_sond", GUARD_FREE, "Rel.mydb_sound"),
        ("Rel.mydb_sound", {"theorems": {"guardFree": None}}, "none"),
        ("Rel.mydb_sound", {}, "none"),
        ("Rel.mydb_sound", GUARD_FREE, None),
        ("", GUARD_FREE, None),
    ],
)
def test_a_misspelt_guard_free_theorem_is_refused(
    log: Path, install_plugins, tmp_path: Path, named: str, manifest: Any, stated: str | None
) -> None:
    """#5011: the name would otherwise fail the first guard-free run."""
    _write(path := tmp_path / "mydb.json", _named("mydb", **manifest))
    profile = Profile(manifest=path, guard_free_theorem=named)
    install_plugins(("mydb", EnginePlugin(engine="mydb", profile=profile, built_for=PLUGIN_API)))
    if stated is None:
        assert _plugins.plugins()["mydb"].profile is profile
        return
    for _ in range(2):  # at every use, not only the first
        with pytest.raises(PluginConflictError, match=f"{stated}, and the .* names {named} "):
            _plugins.plugins()["mydb"]


def test_a_profile_names_a_checker_or_a_manifest(install_plugins, tmp_path: Path) -> None:
    both = Profile(checker=tmp_path / "check", manifest=tmp_path / "mydb.json")
    with pytest.warns(_plugins.EnginePluginWarning, match="names a checker and a manifest"):
        install_plugins(("mydb", EnginePlugin(engine="mydb", profile=both, built_for=PLUGIN_API)))
        found = _plugins.plugins()
    assert "mydb" not in found


@pytest.mark.parametrize(
    "answer",
    [
        '{"manifests": []}',
        '{"manifests": [{"engine": "mydb"}]}',
        '{"manifests": [{"engine": "mydb", "seal": "s", "refused": "r"}]}',
        '{"manifests": [{"engine": null, "seal": "s"}]}',
    ],
)
def test_an_answer_in_another_shape_is_a_fault(tmp_path: Path, answer: str) -> None:
    handed = _manifests.Handed("mydb", "0", str(tmp_path))
    with pytest.raises(RuntimeError, match="--load-manifests gave"):
        _manifests.answers([handed], 0, answer, "")


@pytest.mark.usefixtures("install_plugins")  # which loads the records again at the end
def test_sverifys_own_records_ask_the_checker_nothing(monkeypatch) -> None:
    """`semantics_names` runs before each `verify`: where no engine from outside is installed, a
    checker that can't answer `--options` stops nothing there (#6846)."""

    def asked() -> dict:
        raise AssertionError("the checker was asked")

    own = ("duckdb", "polars", "spark", "substrait")
    found = [e for e in _plugins.entry_points(group=_plugins.GROUP) if e.name in own]
    monkeypatch.setattr(
        _plugins, "entry_points", lambda group: found if group == _plugins.GROUP else []
    )
    _plugins.plugins.cache_clear()
    monkeypatch.setattr(_checker, "_options", asked)
    names = sv.contracts.semantics_names()
    assert "substrait" in names and names == ("portable", *sorted(e.name for e in found))


def _small(engine: str, name: str) -> dict[str, Any]:
    """The manifest of an engine without a profile: which functions it runs, and no table."""
    m = _copy(engine, name)
    lowering = {
        k: [e for e in v if "refused" in json.dumps(e)] if isinstance(v, list) else v
        for k, v in m["lowering"].items()
    }
    kept = {k: v for k, v in m.items() if k in ("header", "functions", "schema")}
    return _sealed(kept | {"lowering": lowering})


def _outside(profile: Profile | None) -> EnginePlugin:
    """The engine `mydb`, which runs a plan as Polars does."""
    polars = _plugins.plugins()["polars"].runner
    assert polars is not None
    runner = replace(polars, session=None)
    return EnginePlugin(engine="mydb", profile=profile, runner=runner, built_for=PLUGIN_API)


@pytest.mark.parametrize(
    "profile", [None, Profile(), Profile(translation="its own SQL")], ids=["none", "empty", "words"]
)
def test_an_engine_without_a_manifest_has_no_route(install_plugins, profile) -> None:
    """Ruling 688 A (#6846): the refusal says what its package leaves out, and an unverified
    run still runs the plan, proved as it is."""
    install_plugins(("mydb", _outside(profile)))
    con = sv.connect()
    con.put("t", pa.table({"id": [1, 2], "x": [3, 4]}))
    report = sv.verify(T.select("id"))
    assert report.verdict == "proved"
    route = report.route("mydb")
    assert route.refused and "its package names no manifest" in route.why
    with pytest.raises(routes.RouteError, match="names no manifest"):
        report.run(con, "mydb")
    with pytest.warns(routes.UnverifiedRunWarning, match="names no manifest"):
        assert report.run(con, "mydb", unverified=True).num_rows == 2
    assert report.routes["mydb"].taken == "unverified"
    assert "mydb" not in sv.contracts.semantics_names()
    with pytest.raises(ValueError, match="semantics must be one of"):
        sv.verify(T.select("id"), semantics="mydb")


@needs_repo
def test_the_manifest_that_the_docs_write_by_hand(install_plugins, tmp_path: Path) -> None:
    """The one of `docs/engine-profiles.md`: sealed as it stands, it routes verified plans and
    refuses the function it names with its reason, and one it doesn't list."""
    (shown,) = _blocks("json", (ROOT / "docs/engine-profiles.md").read_text(encoding="utf-8"))
    path = tmp_path / "mydb.json"
    path.write_text(shown[1], encoding="utf-8")
    assert cli.main(["manifest", "seal", str(path), "-o", str(path)]) == 0
    install_plugins(("mydb", replace(_outside(Profile(manifest=path)), runner=Runner(run=print))))
    t = ibis.table({"id": "int64", "s": "string"}, name="t")
    route = sv.verify(t.select(m=t.s.hexdigest("md5"))).route("mydb")
    assert (route.taken, route.evidence) == ("translated", "tested"), route.why
    ascii_only = t.s.isnull() | ~t.s.re_search(r"[^\x00-\x7f]")  # what REVERSE needs
    for query, why in (
        (t.select(r=t.s.reverse()), "MyDB has no REVERSE"),
        (t.select(h=t.s.hexdigest("sha256")), "mydb does not run it"),
    ):
        refused = sv.verify(query, requires=[ascii_only]).route("mydb")
        assert refused.refused and why in refused.why, refused.why


def test_a_profile_without_a_manifest_names_the_command(install_plugins, monkeypatch) -> None:
    """Ruling 683, C2: what to do where the checker in use doesn't know the engine."""
    record = _outside(Profile(checker="/no/such/checker"))
    install_plugins(("mydb", record))
    monkeypatch.setattr(_checker, "knows", lambda engine: False)
    with pytest.raises(EngineMissingError, match="sverify manifest derive BASE mydb`"):
        _checker.need_profile("mydb")


@pytest.mark.parametrize("profile", [None, Profile()], ids=["none", "empty"])
def test_a_refresh_runs_unverified_on_an_engine_without_a_manifest(
    install_plugins, tmp_path: Path, profile
) -> None:
    """As a report's run does; the refusal names what a refresh takes."""
    store = _plugins.plugins()["polars"].store
    install_plugins(("mydb", replace(_outside(profile), store=store)))
    node = doubled(paid(make_orders(tmp_path / "orders", [(1, "ada", 5)])))
    with pytest.raises(routes.RouteError, match=r"refresh\(unverified=True\)"):
        node.refresh(engine="mydb")
    with pytest.warns(routes.UnverifiedRunWarning, match="names no manifest"):
        out = node.refresh(engine="mydb", unverified=True)
    assert {r.route.taken for r in out.nodes if r.route} == {"unverified"}


def test_warn_runs_no_proved_plan_that_has_no_route(install_plugins, tmp_path: Path) -> None:
    """`on_unproved="warn"` accepts a contract that isn't proved. An engine that no route
    reaches takes `refresh(unverified=True)`, and the refusal names only that."""

    @sv.transform(
        requires={"orders": [ibis._.id.notnull()]},
        ensures=[ibis._.id.notnull()],
        on_unproved="warn",
    )
    def ids(orders):
        return orders.select("id")

    store = _plugins.plugins()["polars"].store
    install_plugins(("mydb", replace(_outside(None), store=store)))
    node = ids(make_orders(tmp_path / "orders", [(1, "ada", 5)]))
    assert node.report.verdict == "proved"
    with pytest.raises(routes.RouteError, match=r"refresh\(unverified=True\) runs") as refused:
        node.refresh(engine="mydb")
    assert "on_unproved" not in str(refused.value)
    with pytest.warns(routes.UnverifiedRunWarning, match="names no manifest"):
        node.refresh(engine="mydb", unverified=True)


@pytest.mark.parametrize("words", ["", "its lowering"])
@pytest.mark.parametrize("small", [False, True], ids=["table", "small"])
def test_the_manifest_decides_the_route(install_plugins, tmp_path: Path, small, words) -> None:
    """Ruling 688 A and B: `translation` only supplies the words of the route's line, and only
    a manifest with a table makes the engine a semantics."""
    manifest = (_small if small else _copy)("polars", "mydb")
    _write(path := tmp_path / "mydb.json", manifest)
    install_plugins(("mydb", _outside(Profile(manifest=path, translation=words))))
    report = sv.verify(T.select("id"))
    route = report.route("mydb")
    assert (route.taken, route.cls) == ("translated", "exact"), route.why
    shown = words or "its package's own"
    assert f"the translation to mydb is {shown}" in route.why
    assert ("mydb" in sv.contracts.semantics_names()) is not small
    if not small:
        return
    assert route.evidence == "tested" and "sverify has no profile of the engine" in route.why
    # Ruling 456: rows that depend on a computed double, by a key and by a threshold.
    sums = X.group_by("k").agg(s=X.x.sum())
    for query in (sums.group_by("s").agg(n=ibis._.count()), sums.filter(ibis._.s > 3.3)):
        refused = sv.verify(query, requires=BOUNDED).route("mydb")
        assert refused.refused and "the plan's rows depend" in refused.why
    with pytest.raises(ValueError, match="mydb"):
        sv.verify(T.select("id"), semantics="mydb")


SETTINGS = {"settings": [{"name": "mydb_mode"}]}


@pytest.mark.parametrize(
    ("runner", "manifest", "refused"),
    [
        (Runner(run=print), SETTINGS, True),
        (Runner(run=print, read_settings=lambda names, session: {}), SETTINGS, False),
        (Runner(run=print), {}, False),
        (None, SETTINGS, False),
    ],
    ids=["no reader", "a reader", "no settings", "no runner"],
)
def test_an_engine_with_settings_and_no_reader_is_refused(
    log: Path, install_plugins, tmp_path: Path, runner: Any, manifest: Any, refused: bool
) -> None:
    """Ruling 687, R4: nobody would read the settings its facts hold under."""
    _write(path := tmp_path / "mydb.json", _named("mydb", **manifest))
    record = replace(_record("mydb", path), runner=runner)
    install_plugins(("mydb", record))
    if refused:
        with pytest.raises(PluginConflictError, match=r"'mydb'.*mydb_mode.*Runner\.read_settings"):
            _plugins.plugins()["mydb"]
    else:
        assert _plugins.plugins()["mydb"] is record


class _Session:
    version = "2.2.0"


@pytest.mark.parametrize("hook", [True, False], ids=["run_tables", "no run_tables"])
def test_a_run_on_the_callers_session_goes_there(install_plugins, tmp_path: Path, hook) -> None:
    """#6847: a guard-free plan ran by `Runner.run_tables`, which takes no session, so the
    settings checked on the caller's session were not those of the run."""
    polars = _plugins.plugins()["polars"]
    own, profile = polars.runner, polars.profile
    assert own is not None and own.run_tables is not None and profile is not None
    own_tables = own.run_tables
    _write(path := tmp_path / "lazy.json", _copy("polars", "lazy"))
    ran: list[tuple[str, Any]] = []

    def run(con: Any, plan: str, session: Any, **how: Any) -> Any:
        ran.append(("run", session))
        return own.run(con, plan, None, **how)

    def run_tables(plan: str, tables: Any, **how: Any) -> Any:
        ran.append(("run_tables", None))
        return own_tables(plan, tables, **how)

    runner = replace(
        own,
        run=run,
        run_tables=run_tables if hook else None,
        session=lambda obj: isinstance(obj, _Session),
    )
    profile = replace(profile, checker=None, manifest=path)
    install_plugins(("lazy", replace(polars, engine="lazy", runner=runner, profile=profile)))
    con = sv.connect("duckdb")
    con.put("t", pa.table({"id": [1, 2], "x": [3, 4]}))
    report = sv.verify(T.mutate(y=T.x + 1), requires=[ibis._.x.between(-100, 100)])
    # The check of `requires` runs first, by `run` on the same session.
    assert report.run(con, "lazy").column("y").to_pylist() == [4, 5]
    assert ran == [("run", None), ("run_tables" if hook else "run", None)]
    ran.clear()
    session = _Session()
    assert report.run(con, session).column("y").to_pylist() == [4, 5]
    assert ran == [("run", session)] * 2
