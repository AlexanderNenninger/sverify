"""A missing, mistyped or contradictory answer of the checker is an error, never a yes
(#3539, #3542, #3536, #3541, #3533, #3594, #3640)."""

from __future__ import annotations

import copy
import json
import subprocess
from typing import Any

import ibis
import pytest
from ibis import _

import sverify as sv
from sverify import _checker, _lean_tables, _reply, contracts, engine, report_json, routes
from sverify._checker import CheckerVersionError
from sverify.errors import ExportError
from sverify.sql import lowering
from sverify.sql_lift import toolkit

T = ibis.table({"k": "!int64", "x": "!int64"}, name="t")
QUERY = T.filter(_.x > 0).select("k", "x")
ENSURES = [_.x > 0, _.x >= 0, sv.unique("k")]
REQUIRES = {"t": [sv.unique("k")]}


def _verify() -> sv.Report:
    return sv.verify(QUERY, requires=REQUIRES, ensures=ENSURES, counterexamples=0)


def _answers(monkeypatch, change) -> None:
    """The checker's own answers to `--contract`, each changed by `change`."""
    real = _checker.run_checker

    def run(flags, stdin):
        code, out, err = real(flags, stdin)
        if flags == ("--contract",):
            doc = json.loads(out)
            change(doc)
            out = json.dumps(doc)
        return code, out, err

    for module in (contracts, engine):
        monkeypatch.setattr(module, "run_checker", run)


def _set(*path: Any, to: Any):
    def change(doc: Any) -> None:
        for p in path[:-1]:
            doc = doc[p]
        doc[path[-1]] = to

    return change


CHANGES = {
    "a string": _set("ensures", 0, "proved", to="false"),
    "a number": _set("ensures", 0, "proved", to=1),
    "null": _set("ensures", 0, "proved", to=None),
    "a key's string": _set("keys", 0, "proved", to="false"),
    "allowed": _set("ensures", 1, "allowed", to="false"),
    "without_assumed": _set("ensures", 0, "without_assumed", to="false"),
    "robust": _set("robust", 0, to={"robust": "false"}),
    "no row": lambda d: d["ensures"].pop(),
    "a row too many": lambda d: d["ensures"].append(copy.deepcopy(d["ensures"][0])),
    "no key": lambda d: d["keys"].clear(),
    "a key too many": lambda d: d["keys"].append(copy.deepcopy(d["keys"][0])),
    "no list": lambda d: d.pop("ensures"),
    "a list of nothing": _set("ensures", 0, to=None),
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_one_changed_field_proves_nothing(monkeypatch, change):
    assert _verify().verdict == sv.Verdict.PROVED
    exported = _verify().to_substrait()
    _answers(monkeypatch, change)
    with pytest.raises(CheckerVersionError, match="answer to --contract is malformed"):
        _verify()
    with pytest.raises(CheckerVersionError, match="answer to --contract is malformed"):
        sv.Report.from_substrait(exported)


CONTRADICTIONS = {
    "no reason": ("transfer", lambda d: d["transfer"].pop("failures")),
    "one, as an earlier checker": (
        "transfer.failures",
        _set("transfer", to={"ok": False, "failure": {"option": "overflow"}}),
    ),
    "an empty reason": ("transfer", _set("transfer", "failures", to=[])),
    "a yes with a reason": ("transfer", _set("transfer", "ok", to=True)),
    "a string": ("transfer.ok|transfer is", _set("transfer", "ok", to="false")),
    "null": ("transfer is null", _set("transfer", to=None)),
    "left out": ("transfer is null", lambda d: d.pop("transfer")),
    "an engine's": (
        "engines.polars.transfer.duckdb",
        _set("engines", "polars", "transfer", "duckdb", to={"ok": False}),
    ),
    "a flag": ("deterministic", _set("deterministic", to="false")),
    "guard-free": ("guard_free", _set("guard_free", to="false")),
}


@pytest.mark.parametrize(("at", "change"), CONTRADICTIONS.values(), ids=CONTRADICTIONS)
def test_a_no_without_its_reason_is_no_proof(monkeypatch, at, change):
    """Read as no failure, it would be a proof (#6853)."""

    def verify() -> sv.Report:
        # Substrait leaves the overflow of a sum open, so the proof doesn't carry over.
        return sv.verify(
            T.select(n=_.k + _.x),
            requires=[_.k.between(0, 10), _.x.between(-10, 10)],
            semantics="substrait",
        )

    report = verify()
    assert report.verdict == sv.Verdict.UNPROVED and report._transfer
    _answers(monkeypatch, change)
    with pytest.raises(CheckerVersionError, match=rf"--contract is malformed: ({at})"):
        verify()


NO_BOOLEANS = (None, 0, 1, "", "false", [], {})
ISSUES = [
    *(
        (rf"issues\[0\]\.{k}", _set("issues", 0, k, to=x))
        for k in ("error", "assumed")
        for x in NO_BOOLEANS
    ),
    *((r"issues\[0\]\.kind", _set("issues", 0, "kind", to=x)) for x in (None, 0, [])),
    (r"issues\[0\]\.error is null", lambda d: d["issues"][0].pop("error")),
    (r"issues\[0\] is", _set("issues", 0, to="overflow")),
    *(("issues is", _set("issues", to=x)) for x in (None, {}, "")),
]


@pytest.mark.parametrize(("at", "change"), ISSUES)
def test_an_issue_that_does_not_say_whether_it_is_an_error_is_refused(monkeypatch, at, change):
    """The sum may be NaN. With `error` null, the report said "proved_with_checks"."""
    t = ibis.table({"k": "!int64", "f": "float64"}, name="t")

    def verify() -> sv.Report:
        return sv.verify(t.group_by("k").agg(s=_.f.sum()), counterexamples=0)

    assert verify().verdict == sv.Verdict.UNPROVED
    _answers(monkeypatch, change)
    with pytest.raises(CheckerVersionError, match=f"--contract is malformed: {at}"):
        verify()


@pytest.mark.parametrize("found", [None, "x", [2], [-1], [True], ["0"], {"0": 1}])
def test_the_entries_an_answer_names_are_entries_asked_about(found):
    """What a rewrite reads is named in its SQL's comment, so a lost entry would be a condition
    nobody is told of."""
    out = {"ensures": [], "keys": [], "run_plan_reads": found}
    with pytest.raises(CheckerVersionError, match="run_plan_reads is .* not positions below 2"):
        _reply.entries({}, out, "run_plan_reads", 2)
    assert _reply.entries({}, {**out, "run_plan_reads": [1, 0]}, "run_plan_reads", 2) == [1, 0]


def test_a_field_the_checker_may_leave_out_is_a_no(monkeypatch):
    """Without `allowed` a proof covers one result only."""

    def change(doc):
        for row in (*doc["ensures"], *doc["keys"]):
            row.pop("allowed", None)

    _answers(monkeypatch, change)
    assert not any(c.allowed for c in _verify().ensures)


@pytest.mark.parametrize(
    "answer",
    [
        '{"ok": false}',
        '{"ok": false, "failures": []}',
        '{"ok": "true", "failures": []}',
        '{"ok": 1}',
        '{"failures": []}',
        '{"ok": true, "failures": [{"function": "f"}]}',
        '{"ok": false, "failures": "none"}',
        '{"ok": false, "failures": [1]}',
        "[]",
        "",
    ],
)
def test_a_transfer_that_contradicts_itself_exports_nothing(monkeypatch, answer):
    report = _verify()
    monkeypatch.setattr(routes, "_transfer", lambda checker, request: answer)
    with pytest.raises(CheckerVersionError, match="answer to --transfer is malformed"):
        report.to_substrait()


def test_a_transfer_with_its_reasons_is_read():
    one = {"option": "overflow", "from": ["ERROR"], "to": None}
    assert _reply.transfer(json.dumps({"ok": False, "failure": one})) == {
        "ok": False,
        "failures": [one],
    }
    assert _reply.transfer('{"ok": true}') == {"ok": True, "failures": []}


def test_a_rebuilt_checker_is_asked_again(monkeypatch):
    """Each kept answer is of one build (#3640): the transfer, the rerun and the engine's
    plan."""
    report = _verify()
    build = [("a", 1, 1, 1)]
    for module in (routes, engine):
        monkeypatch.setattr(module, "checker_build", lambda: build[0])
    asked: list[str] = []

    def run(args, **kwargs):
        asked.append("--transfer")
        ok = build[0][1] == 1
        failures = [] if ok else [{"function": "unmapped"}]
        out = json.dumps({"ok": ok, "failures": failures})
        return subprocess.CompletedProcess(args, 0, stdout=out)

    routes._answer.cache_clear()
    monkeypatch.setattr(subprocess, "run", run)
    report.to_substrait()
    report.to_substrait()
    assert asked == ["--transfer"]
    build[0] = ("a", 2, 1, 1)
    with pytest.raises(ExportError, match="unmapped has no Substrait form"):
        report.to_substrait()
    routes._answer.cache_clear()

    calls: list[tuple[str, ...]] = []

    def write(flags, stdin):
        calls.append(flags)
        return 0, f"plan of build {build[0][1]}", ""

    monkeypatch.setattr(engine, "_shims_open", lambda e: True)
    monkeypatch.setattr(engine, "run_checker", write)
    engine._engine_plan.cache_clear()
    plan = json.dumps({"aggregate": {}})
    assert engine.engine_plan(plan, "duckdb") == engine.engine_plan(plan, "duckdb")
    build[0] = ("a", 3, 1, 1)
    assert engine.engine_plan(plan, "duckdb") == "plan of build 3"
    assert len(calls) == 2
    engine._engine_plan.cache_clear()


@pytest.mark.parametrize(
    ("exact", "yes"),
    [
        (None, False),
        ({}, False),
        ({"spark": True}, False),
        ({"polars": False}, False),
        ({"polars": "false"}, False),
        ({"polars": 1}, False),
        ("polars", False),
        ({"polars": True}, True),
    ],
)
def test_an_engine_drops_its_checks_on_an_explicit_yes_only(exact, yes):
    report = _verify()
    written = json.dumps({"a": "plan"})
    report._exact_lowering = exact
    assert report._lowered_exactly(written, "polars") is yes
    # Every engine is asked alike (ruling 580): one the answer doesn't name keeps them.
    assert not report._lowered_exactly(written, "mydb")
    report._run_plan, report._run_exact_lowering = {"a": "plan"}, exact
    assert report._lowered_exactly(written, "polars") is yes
    assert not report._lowered_exactly(written, "mydb")


def test_a_saved_report_says_what_its_findings_say():
    unproved = sv.verify(QUERY, ensures=[_.x > 5], counterexamples=0)
    doc = json.loads(unproved.to_json())
    assert report_json.from_json({**doc, "a_later_key": 1}).verdict == sv.Verdict.UNPROVED
    with pytest.raises(ValueError, match="says proved: false.*adds up to true"):
        sv.Report.from_json({**doc, "ensures": []})
    with pytest.raises(ValueError, match="says proved: true.*adds up to false"):
        sv.Report.from_json({**doc, "proved": True})
    for key in ("ensures", "proved"):
        with pytest.raises(ValueError, match=f"has {key}|says {key}"):
            sv.Report.from_json({k: v for k, v in doc.items() if k != key})
    with pytest.raises(ValueError, match="not true or false"):
        sv.Report.from_json({**doc, "proved": "false"})


@pytest.mark.parametrize("value", [None, {}, "x", 1])
@pytest.mark.parametrize("key", ["ensures", "requires"])
def test_the_checker_refuses_a_request_whose_lists_are_none(key, value):
    """Read as empty, the request would lose what it asks to be proved."""
    request = json.loads(json.dumps(_verify()._contract))
    code, _out, err = _checker.run_checker(("--contract",), json.dumps({**request, key: value}))
    assert code == 1 and f"'{key}' must be an array" in err
    # Left out or empty, a list is a request for nothing.
    plan = {"transform": request["transform"]}
    for asks in (plan, {**plan, key: []}):
        assert _checker.run_checker(("--contract",), json.dumps(asks))[0] == 0


def test_the_checker_refuses_a_transfer_request_whose_lists_are_none():
    row = {"option": "overflow", "group": None}
    for asks in (
        {"depends": {}},
        {"depends": None},
        {"depends": [{**row, "behaviours": "ERROR"}]},
        {"depends": [], "functions": "f"},
    ):
        out = subprocess.run(
            [str(_checker.checker_path()), "--transfer"],
            input=json.dumps({"from": "reference", "to": "duckdb", **asks}),
            capture_output=True,
            text=True,
        )
        assert out.returncode == 1 and "must be an array" in out.stderr


TABLES = _lean_tables.EXPORTS


def _no_process(monkeypatch) -> None:
    def refuse(args, **kwargs):
        raise subprocess.TimeoutExpired(args, 60)

    monkeypatch.setattr(_checker.subprocess, "run", refuse)


@pytest.mark.parametrize("flag", TABLES)
def test_the_shipped_checkers_tables_start_no_process(monkeypatch, flag):
    """They are in the snapshot (#3595), so no failed call can lose one (#3594): DuckDB's
    `first` keeps a NULL, and a writer that didn't know would give NULL for the first value."""
    monkeypatch.setattr(_checker, "_checker_source", lambda: ("a-checker", "bundled"))
    _no_process(monkeypatch)
    assert _checker.lean_table(flag) == _lean_tables.export(flag)
    assert _checker.keeps_nulls("duckdb", "first")


def test_another_checker_that_gives_no_table_is_refused(monkeypatch, tmp_path):
    """Its tables may differ from the released ones, so these don't stand in for them."""
    path = tmp_path / "substrait-check"
    path.touch()
    monkeypatch.setattr(_checker, "_checker_source", lambda: (path, "env"))
    monkeypatch.setattr(_checker, "checker_path", lambda: path)
    _no_process(monkeypatch)
    for ask in (
        lambda: _checker.keeps_nulls("duckdb", "first"),
        lambda: _checker.observations(),
        lambda: lowering.table("duckdb"),
        lambda: toolkit.lift_table(),
        lambda: routes._functions_json(),
    ):
        with pytest.raises(CheckerVersionError, match="gave no table for --"):
            ask()


def test_a_checker_that_is_not_there_keeps_its_own_message(monkeypatch, tmp_path):
    """The path is wrong, so rebuilding it is not the way out."""
    monkeypatch.setenv("SVERIFY_CHECKER", str(tmp_path / "nowhere"))
    with pytest.raises(FileNotFoundError, match="cannot run the checker at .*nowhere"):
        _checker.lean_table("options")
