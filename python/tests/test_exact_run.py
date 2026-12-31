"""The exact run (#3811, ruling 478 amendment H): a run on Polars by the
translated route, of a plan on Polars's exact route as written, names the
theorem that covers it end to end (`routes.with_exact_run`). Nothing else about
the route changes."""

from __future__ import annotations

import json

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import sverify as sv
from sverify import _engine_settings, _lean_tables, routes
from sverify._checker import run_checker
from sverify._scan import Scan
from sverify.engine import written_plan
from sverify.errors import SverifyWarning
from sverify.io import StaticSource

POST = "ContractCheck.verified_polars_runs_exact"
KEYS = "ContractCheck.keys_polars_runs_exact"


def test_the_entry_names_the_theorems() -> None:
    assert _lean_tables.exact_runs("polars") == (POST, KEYS)
    assert _lean_tables.exact_runs("nope") is None


@pytest.fixture
def con() -> sv.engine.Connection:
    c = sv.connect()
    c.put(
        "t", pa.table({"k": pa.array([1, 2, 3], pa.int64()), "x": pa.array([4, 5, 6], pa.int64())})
    )
    return c


def _plain(con) -> sv.Report:
    t = con.table("t")
    return sv.verify(
        t.select("k", "x"), ensures=["k IS NOT NULL"], requires={"t": ["k IS NOT NULL"]}
    )


def test_a_plan_on_the_exact_route_names_the_theorem(con) -> None:
    """A plain projection is on Polars's exact route; run as written, its
    route names the theorem, in F1's words, and stays the translated route."""
    report = _plain(con)
    report.run(con, "polars", optimize=False)
    r = report.routes["polars"]
    assert r.taken == "translated" and r.exact_run == (POST,), r
    assert POST in r.theorems
    assert f"exact run: covered end to end by {POST}" in str(r)
    assert "runs the plan the checker writes, lowered (Engine.RunsWritten" in str(r)
    assert "one trusted claim" not in str(r)


def test_a_run_on_duckdb_on_the_exact_route_names_the_theorem(con) -> None:
    """DuckDB's exact run too (#5021): its theorem is about the default settings, which
    `check_settings` holds the session to before the run reaches the route's line."""
    report = _plain(con)
    report.run(con, "duckdb", optimize=False)
    r = report.routes["duckdb"]
    assert r.taken == "translated" and r.exact_run == (
        "ContractCheck.verified_duckdb_runs_exact",
    ), r


def test_duckdb_names_no_theorem_where_a_setting_differs(con, monkeypatch) -> None:
    """DuckDB's theorem is stated for its default settings: where the session's differ,
    also in a setting the plan does not rely on, the route names none (#5021)."""
    monkeypatch.setattr(routes, "exact_route", lambda report, e: True)
    report = _plain(con)
    plan = written_plan(report.internal_plan or "")

    read = _engine_settings.current("duckdb")
    route = routes.Route("duckdb", "translated", "portable", "", cls="exact")

    def named(settings: dict) -> tuple[str, ...]:
        r = routes.replace(route, settings=tuple(settings.items()))
        return routes.with_exact_run(report, r, plan, checked=True).exact_run

    assert named(read)
    name = next(iter(read))
    assert not named({**read, name: "a value the profile was not probed under"})
    assert not named({k: v for k, v in read.items() if k != name})  # nobody read it


def test_an_ieee_division_by_a_constant_is_off_polars_exact_route() -> None:
    """Polars divides by a constant through its reciprocal, so its table is not
    within the reference's at the division's rounding (#5114, ruling 517
    H): sverify writes the division otherwise (#6687), and the exact route takes no
    shim. The same plan without the division is on the route."""

    def polars(expr: str) -> tuple[bool, str]:
        lifted = sv.verify(
            f"SELECT {expr} AS q FROM t",
            tables={"t": {"x": "DOUBLE NOT NULL"}},
            requires={"t": ["x between 1 and 100"]},
            ensures=["q IS NOT NULL"],
            semantics="duckdb",
        )
        assert lifted._contract is not None
        request = {k: v for k, v in lifted._contract.items() if k != "profile"}
        code, out, err = run_checker(("--contract",), json.dumps({**request, "exact_route": True}))
        assert code in (0, 4), err
        answer = json.loads(out)
        return answer["exact_route"]["polars"]["route"], answer["engines"]["polars"]["class"]

    assert polars("x / 3.0::DOUBLE") == (False, "shim")
    assert polars("x")[0]


def test_the_route_is_otherwise_unchanged(con, monkeypatch) -> None:
    """Kind, class and evidence are the translated route's (R2, M7)."""
    plain = _plain(con)
    monkeypatch.setattr(routes, "exact_route", lambda report, engine: False)
    plain.run(con, "polars", optimize=False)
    before = plain.routes["polars"]
    monkeypatch.undo()
    named = _plain(con)
    named.run(con, "polars", optimize=False)
    after = named.routes["polars"]
    assert (after.taken, after.cls, after.evidence) == (before.taken, before.cls, before.evidence)
    assert not before.exact_run and after.exact_run


@pytest.mark.parametrize(
    "answer",
    [
        None,
        {},
        {"route": False, "columns": [True]},
        {"route": "true", "columns": [True]},
        {"route": 1, "columns": [True]},
        {"route": True, "columns": [True, False]},
        {"route": True, "columns": None},
    ],
)
def test_only_an_explicit_true_with_every_column_carried_is_a_yes(con, monkeypatch, answer) -> None:
    """A non-true answer, or a postcondition column the run does not carry, is a no (R5)."""
    report = _plain(con)
    got = {} if answer is None else {"polars": answer}
    monkeypatch.setattr(routes, "_exact_request", lambda contract, build: got)
    assert not routes.exact_route(report, "polars")
    report.run(con, "polars", optimize=False)
    assert not report.routes["polars"].exact_run


def test_a_rewritten_plan_does_not_name_the_theorem(con) -> None:
    """The theorem is about the plan as written: a run of another plan has no
    exact run (R3)."""
    report = _plain(con)
    route = routes.choose(report, "polars")
    other = sv.verify(con.table("t").select("x")).internal_plan
    assert other is not None
    assert not routes.with_exact_run(report, route, other, checked=True).exact_run


def test_unchecked_preconditions_do_not_name_the_theorem(con) -> None:
    """The theorem rests on data that meets the preconditions (`DataMeets`)."""
    report = _plain(con)
    report.run(con, "polars", optimize=False, check_requires=False)
    assert not report.routes["polars"].exact_run


@pytest.mark.parametrize(("origin", "named"), [("", False), ("t@v3", True)])
def test_a_file_that_may_change_does_not_name_the_theorem(con, tmp_path, origin, named) -> None:
    """The check of the preconditions and the run are two reads (ruling 512,
    amendment A): over a plain Parquet file the run goes on by the same route
    and names no theorem; over a file of a table at one version it does."""
    data = con.get("t")
    pq.write_table(data, tmp_path / "t.parquet")
    files = sv.connect()
    files.put("t", Scan((str(tmp_path / "t.parquet"),), data.schema, origin=origin))
    report = _plain(con)
    out = report.run(files, "polars", optimize=False)
    r = report.routes["polars"]
    assert out.num_rows == 3 and r.taken == "translated" and r.cls == "exact"
    assert r.exact_run == ((POST,) if named else ()), r
    assert ("covered end to end" in str(r)) == named


def test_one_snapshot_reads_every_table_a_check_reads(con, tmp_path) -> None:
    """A referenced table is read by the check alone, and it counts too."""
    data = con.get("t")
    pq.write_table(data, tmp_path / "p.parquet")
    con.put("p", data)
    t = con.table("t")
    report = sv.verify(
        t.select("k", "x"),
        ensures=["k IS NOT NULL"],
        requires={"t": ["k IS NOT NULL", sv.references("k", to=("p", "k"))]},
        tables={"p": con.table("p").schema()},
    )
    assert report.internal_plan is not None
    plan = written_plan(report.internal_plan)
    assert report._one_snapshot(con, plan)
    con.put("p", Scan((str(tmp_path / "p.parquet"),), data.schema))
    assert not report._one_snapshot(con, plan)


def test_reported_keys_name_the_keys_theorem(con) -> None:
    t = con.table("t")
    report = sv.verify(
        t.select("k", "x"), ensures=[sv.unique("k")], requires={"t": [sv.unique("k")]}
    )
    report.run(con, "polars", optimize=False)
    assert report.routes["polars"].exact_run == (POST, KEYS)


@pytest.mark.parametrize("entry", ["snowflake", "toysql"])
def test_engines_without_the_flag_are_never_asked(con, monkeypatch, entry) -> None:
    """An engine whose entry states no exact run is not asked (R5)."""
    asked: list[str] = []
    monkeypatch.setattr(routes, "exact_route", lambda report, e: asked.append(e) or True)
    report = _plain(con)
    route = routes.Route(entry, "translated", "portable", "")
    assert routes.with_exact_run(report, route, report.internal_plan or "", checked=True) is route
    assert asked == []


def _translated(engine: str = "polars") -> routes.Route:
    """An exact route whose settings were read, as `routes.choose` gives."""
    settings = tuple(_engine_settings.current(engine).items())
    return routes.Route(engine, "translated", "portable", "", cls="exact", settings=settings)


@pytest.mark.parametrize("engine", ["duckdb", "polars", "spark"])
def test_each_builtin_engine_names_its_theorems(con, monkeypatch, engine) -> None:
    """Every built-in engine's entry states an exact run (#5021): a translated, exact
    route on its exact route names the engine's two theorems, the reported keys' too."""
    monkeypatch.setattr(routes, "exact_route", lambda report, e: True)
    t = con.table("t")
    report = sv.verify(
        t.select("k", "x"), ensures=[sv.unique("k")], requires={"t": [sv.unique("k")]}
    )
    assert report.internal_plan is not None
    route = _translated(engine)
    named = routes.with_exact_run(report, route, written_plan(report.internal_plan), checked=True)
    assert named.exact_run == (
        f"ContractCheck.verified_{engine}_runs_exact",
        f"ContractCheck.keys_{engine}_runs_exact",
    )


def test_an_unproved_postcondition_does_not_name_the_theorem(con, monkeypatch) -> None:
    """The theorem needs every postcondition proved (`Verified`): a report whose
    postcondition is only checked on the output data (`on_unproved="check"`) runs
    by the translated route, and names no exact run."""
    monkeypatch.setattr(routes, "exact_route", lambda report, e: True)

    @sv.transform(ensures=["x > 4"], on_unproved="check", on_inferred="off")
    def ident(t):
        return t

    node = StaticSource(pa.table({"x": pa.array([5, 6], pa.int64())}), name="t").pipe(ident)
    report = node.report
    assert report is not None and report.internal_plan is not None
    assert not all(c.proved for c in report.ensures)
    plan = written_plan(report.internal_plan)
    assert not routes.with_exact_run(report, _translated(), plan, checked=True).exact_run
    proved = _plain(con)
    assert proved.internal_plan is not None
    named = routes.with_exact_run(
        proved, _translated(), written_plan(proved.internal_plan), checked=True
    )
    assert named.exact_run == (POST,)


def test_a_failed_lookup_is_a_no_with_a_warning(con, monkeypatch) -> None:
    """Where the checker's extra call fails, the run goes on and names no exact run."""
    import sverify.engine as engine

    report = _plain(con)
    monkeypatch.setattr(engine, "run_checker", lambda flags, stdin: (1, "", "boom"))
    routes._exact_request.cache_clear()
    with pytest.warns(SverifyWarning, match="could not be looked up.*boom"):
        assert not routes.exact_route(report, "polars")
    routes._exact_request.cache_clear()


def test_a_route_of_another_class_does_not_name_the_theorem(con, monkeypatch) -> None:
    """Only a run of class exact names the theorem: a shimmed run is not the
    lowered plan it trusts."""
    monkeypatch.setattr(routes, "exact_route", lambda report, e: True)
    report = _plain(con)
    assert report.internal_plan is not None
    plan = written_plan(report.internal_plan)
    shim = routes.Route("polars", "translated", "portable", "", cls="shim")
    assert not routes.with_exact_run(report, shim, plan, checked=True).exact_run
