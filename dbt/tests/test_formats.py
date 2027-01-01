"""`sverify-dbt check --format github|sarif|junit` (#891)."""

from __future__ import annotations

import dataclasses
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
import sverify

from sverify_dbt import formats
from sverify_dbt.cli import BUDGET, main
from sverify_dbt.result import CheckResult, ContractIssue, ModelResult, Status, TestResult


def _result() -> CheckResult:
    def t(
        label: str, status: Status, why: str | None = None, counterexample: str | None = None
    ) -> TestResult:
        return TestResult(
            test=None,
            name=None,
            label=label,
            kind="test",
            status=status,
            why=why,
            counterexample=counterexample,
        )

    ok = ModelResult(name="ok", unique_id="model.p.ok", path="models/ok.sql", ref="ref('ok')")
    ok.tests = [t("unique(id)", "proved")]
    bad = ModelResult(name="bad", unique_id="model.p.bad", path="models/bad.sql", ref="ref('bad')")
    bad.tests = [
        t("not_null(x)", "not_proved", why="a row may be NULL", counterexample="x = NULL"),
        t("unique(y)", "not_checked", why="the model was refused"),
    ]
    bad.contract = [ContractIssue(column="z", problem="declared int, found text")]
    refused = ModelResult(
        name="rec",
        unique_id="model.p.rec",
        path="models/rec.sql",
        ref="ref('rec')",
        refused="no WITH RECURSIVE",
    )
    return CheckResult(project="p", root="/p", models=[ok, bad, refused])


def test_github_has_one_annotation_per_finding() -> None:
    lines = formats.github(_result()).splitlines()
    assert len(lines) == 4
    assert lines[0].startswith("::error file=models/bad.sql,title=sverify contract_mismatch")
    assert any("counterexample: x = NULL" in line.replace("%0A", "\n") for line in lines)
    assert any(line.startswith("::warning file=models/rec.sql") for line in lines)


def test_sarif_is_a_log_with_a_result_per_finding() -> None:
    log = json.loads(formats.sarif(_result(), "1.0"))
    run = log["runs"][0]
    assert log["version"] == "2.1.0" and len(run["results"]) == 4
    assert {r["ruleId"] for r in run["results"]} <= {
        r["id"] for r in run["tool"]["driver"]["rules"]
    }
    uris = {
        r["locations"][0]["physicalLocation"]["artifactLocation"]["uri"] for r in run["results"]
    }
    assert uris == {"models/bad.sql", "models/rec.sql"}


def test_junit_fails_what_is_not_proved_and_skips_what_is_not_checked() -> None:
    root = ET.fromstring(formats.junit(_result()))
    suites = {s.get("name"): s for s in root}
    assert suites["ok"].get("failures") == "0"
    assert suites["bad"].get("failures") == "2" and suites["bad"].get("skipped") == "1"
    assert suites["rec"].get("skipped") == "1"


def test_a_check_past_its_time_budget_exits_4(tmp_path, monkeypatch, capsys) -> None:
    def slow(*args: object, **kw: object) -> None:
        raise TimeoutError("time budget exceeded (1 s)")

    monkeypatch.setattr("sverify_dbt.cli.check", slow)
    assert main(["check", str(tmp_path), "--timeout", "1"]) == BUDGET
    assert "time budget exceeded" in capsys.readouterr().err


def test_a_bad_memory_limit_is_a_usage_error(tmp_path, capsys) -> None:
    assert main(["check", str(tmp_path), "--memory-limit", "lots"]) == 2
    assert "memory limit" in capsys.readouterr().err


def test_the_time_budget_is_off_unless_asked_for(tmp_path, monkeypatch) -> None:
    """`budget` gets no default time limit: only `--timeout` or `$SVERIFY_TIMEOUT` sets one."""
    import contextlib

    seen: dict = {}

    @contextlib.contextmanager
    def record(timeout, **kw):
        seen.update(timeout=timeout, **kw)
        yield

    def stop(*args: object, **kw: object) -> None:
        raise TimeoutError("stop here")

    monkeypatch.setattr("sverify_dbt.cli.budget", record)
    monkeypatch.setattr("sverify_dbt.cli.check", stop)
    main(["check", str(tmp_path)])
    assert seen["timeout"] is None and seen["default_timeout"] == 0.0


def test_json_is_sverifys_envelope() -> None:
    """`--format json` is `cli.schema.json`'s document: one tool reads both (#891 1.5)."""
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((Path(sverify.__file__).parent / "schemas" / "cli.schema.json").read_text())
    doc = _result().to_dict(1)
    jsonschema.validate(doc, schema)
    assert (doc["format"], doc["command"], doc["exit"], doc["status"]) == (
        2,
        "check",
        1,
        "not_proved",
    )
    assert [i["status"] for i in doc["items"]] == ["proved", "not_proved", "refused"]
    assert {f["code"] for f in doc["findings"]} >= {"may_be_false", "unsupported"}
    assert doc["dbt_version"] == "unknown" and doc["adapter"] == "unknown"


def test_a_model_with_nothing_to_prove_is_not_proved() -> None:
    """#6915: a model without tests, constraints or an enforced contract is `ok`."""
    jsonschema = pytest.importorskip("jsonschema")
    schema = json.loads((Path(sverify.__file__).parent / "schemas" / "cli.schema.json").read_text())
    result = _result()
    bare = ModelResult(name="bare", unique_id="model.p.bare", path=None, ref="ref('bare')")
    agrees = dataclasses.replace(bare, name="agrees", contract=[])
    result.models = [bare]
    doc = result.to_dict()
    jsonschema.validate(doc, schema)
    assert (doc["status"], [i["status"] for i in doc["items"]]) == ("ok", ["ok"])
    result.models = [bare, agrees]
    doc = result.to_dict()
    assert (doc["status"], [i["status"] for i in doc["items"]]) == ("proved", ["ok", "proved"])


def _project_test() -> TestResult:
    return TestResult(
        test="test.p.reconcile",
        name="reconcile",
        label="reconcile",
        kind="test",
        status="not_checked",
        why="a singular test of no model",
    )


def test_a_project_test_is_a_finding_and_a_junit_case() -> None:
    """A singular test of no model fails `--fail-on unproved`, so every format lists it (Q56)."""
    result = _result()
    result.project_tests = [_project_test()]
    (found,) = (f for f in formats.findings(result) if f["item"] == "reconcile")
    assert found["level"] == "warning" and found["file"] == "dbt_project.yml"
    suites = {s.get("name"): s for s in ET.fromstring(formats.junit(result))}
    assert suites["(project)"].get("skipped") == "1"


def test_junit_keeps_each_model_versions_suite() -> None:
    """The versions of a model share its name; one suite overwrote the other (Q57)."""
    result = _result()
    v1 = ModelResult(name="dim", unique_id="model.p.dim.v1", path="d1.sql", ref="ref('dim', v=1)")
    v2 = ModelResult(name="dim", unique_id="model.p.dim.v2", path="d2.sql", ref="ref('dim', v=2)")
    v1.contract = [ContractIssue(column="a", problem="int vs text")]
    result.models += [v1, v2]
    suites = {s.get("name"): s for s in ET.fromstring(formats.junit(result))}
    assert suites["model.p.dim.v1"].get("failures") == "1"
    assert suites["model.p.dim.v2"].get("failures") == "0"


def test_a_bare_name_of_several_versions_is_an_error() -> None:
    """`result["dim"]` returned the first version silently (Q71)."""
    result = _result()
    result.models += [
        ModelResult(name="dim", unique_id=f"model.p.dim.v{n}", path=None, ref=f"ref('dim', v={n})")
        for n in (1, 2)
    ]
    with pytest.raises(KeyError, match="several models"):
        result["dim"]
    assert result["model.p.dim.v2"].ref == "ref('dim', v=2)"
    assert result["ok"].name == "ok"


def test_a_selector_that_cannot_be_written_is_the_only_output(
    tmp_path, monkeypatch, capsys
) -> None:
    """The JSON went out and then the write failed: two outcomes for one run (Q58)."""
    from sverify_dbt.cli import ERROR

    def boom(self: CheckResult, path: object) -> None:
        raise OSError("read-only file system")

    monkeypatch.setattr("sverify_dbt.cli.check", lambda *a, **k: _result())
    monkeypatch.setattr(CheckResult, "write_selectors", boom)
    assert main(["check", str(tmp_path), "--format", "json", "--selectors"]) == ERROR
    out = capsys.readouterr()
    assert "could not write the selectors" in out.err
    assert json.loads(out.out)["error"]["code"] == "error"
