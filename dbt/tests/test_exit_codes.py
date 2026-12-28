"""`sverify-dbt check`'s exit codes and what gates them (#891, 1.2, 1.3)."""

from __future__ import annotations

import json

import pytest
from sverify.errors import UnsupportedError

from sverify_dbt import cli
from sverify_dbt.cli import main
from sverify_dbt.result import CheckResult, ContractIssue, ModelResult, Status, TestResult


def _t(label: str, status: Status, kind: str = "test") -> TestResult:
    return TestResult(test=None, name=None, label=label, kind=kind, status=status)


def _project(**models: ModelResult) -> CheckResult:
    return CheckResult(project="p", root="/p", models=list(models.values()))


def _model(name: str) -> ModelResult:
    return ModelResult(
        name=name, unique_id=f"model.p.{name}", path=f"models/{name}.sql", ref=f"ref('{name}')"
    )


def _refused() -> ModelResult:
    m = _model("rec")
    m.constraints = [_t("primary_key(id)", "pending", "constraint")]
    return m.refuse("no WITH RECURSIVE")


def _run(monkeypatch: pytest.MonkeyPatch, result: CheckResult, *flags: str) -> int:
    monkeypatch.setattr(cli, "check", lambda *a, **k: result)
    return main(["check", ".", *flags])


def test_a_refused_model_with_an_enforced_contract_fails_the_default_gate(monkeypatch, capsys):
    rec = _refused()
    rec.enforced = True
    result = _project(rec=rec)
    assert _run(monkeypatch, result) == cli.NOT_PROVED
    captured = capsys.readouterr()
    assert "refused: no WITH RECURSIVE" in captured.out and "primary_key(id)" in captured.out
    assert "rec has an enforced contract" in captured.err and "no WITH RECURSIVE" in captured.err
    assert _run(monkeypatch, result, "--fail-on", "never") == 0


def test_a_refused_model_without_a_contract_does_not_fail_the_default_gate(monkeypatch):
    assert _run(monkeypatch, _project(rec=_model("rec").refuse("no WITH RECURSIVE"))) == 0


def test_refused_models_gate_only_where_asked(monkeypatch):
    result = _project(rec=_model("rec").refuse("no WITH RECURSIVE"))
    assert _run(monkeypatch, result, "--fail-on", "unproved") == 0
    assert _run(monkeypatch, result, "--fail-on", "refused") == cli.REFUSED


def test_an_unproved_test_fails_unproved_with_1(monkeypatch):
    m = _model("bad")
    m.tests = [_t("not_null(x)", "not_proved")]
    result = _project(bad=m)
    assert _run(monkeypatch, result) == 0
    assert _run(monkeypatch, result, "--fail-on", "unproved") == cli.NOT_PROVED
    both = _project(bad=m, rec=_refused())
    # `refused` includes `unproved`: the unproved test comes first, as exit 1.
    assert _run(monkeypatch, both, "--fail-on", "refused") == cli.NOT_PROVED
    plain = _project(rec=_model("rec").refuse("x"))
    assert _run(monkeypatch, plain, "--fail-on", "refused") == cli.REFUSED
    assert _run(monkeypatch, both, "--fail-on", "unproved") == cli.NOT_PROVED


def test_a_contract_mismatch_and_an_unproved_constraint_fail_the_default_gate(monkeypatch):
    m = _model("c")
    m.contract = [ContractIssue(column="z", problem="declared int, found text")]
    assert _run(monkeypatch, _project(c=m)) == cli.NOT_PROVED
    k = _model("k")
    k.constraints = [_t("not_null(x)", "not_proved", "constraint")]
    assert _run(monkeypatch, _project(k=k)) == cli.NOT_PROVED
    assert _run(monkeypatch, _project(k=k), "--fail-on", "never") == 0


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (UnsupportedError("not readable"), cli.REFUSED),
        (ValueError("no model named x"), cli.USAGE),
        (FileNotFoundError("substrait-check is missing"), cli.ERROR),
        (RuntimeError("the checker died"), cli.ERROR),
    ],
)
def test_failures_have_sverifys_exit_codes_and_no_traceback(monkeypatch, capsys, error, code):
    def boom(*args: object, **kw: object) -> None:
        raise error

    monkeypatch.setattr(cli, "check", boom)
    assert main(["check", "."]) == code
    assert capsys.readouterr().err.startswith("sverify-dbt:")


def test_a_constraint_sverify_did_not_check_on_a_read_model_still_fails_the_gate(monkeypatch):
    """Only a refused model's constraints are excused: one that sverify could not
    read the condition of, on a model that was checked, is not a pass."""
    m = _model("k")
    m.constraints = [_t("check(x > 0)", "not_checked", "constraint")]
    assert _run(monkeypatch, _project(k=m)) == cli.NOT_PROVED


def test_the_json_of_a_result_has_the_exit_the_cli_gives(monkeypatch, capsys):
    """`CheckResult.to_dict()` without an exit is the default gate's (#4270): a
    refused enforced contract is exit 1, not "proved"."""
    rec = _refused()
    rec.enforced = True
    result = _project(rec=rec)
    doc = result.to_dict()
    assert (doc["exit"], doc["status"]) == (cli.NOT_PROVED, "not_proved")
    assert doc["exit"] == _run(monkeypatch, result, "--format", "json")
    assert result.to_dict(0)["exit"] == 0  # an explicit exit stays


@pytest.mark.parametrize("fail_on", ["contract", "never"])
def test_a_passed_gate_is_no_proof(monkeypatch, capsys, fail_on):
    """With exit 0 the `status` says what was proved, and `exit` alone what the
    gate decided (#6325)."""
    proved, bad = _model("good"), _model("bad")
    proved.tests = [_t("not_null(x)", "proved")]
    bad.tests = [_t("not_null(x)", "not_proved")]
    result = _project(good=proved)
    several = CheckResult(
        project="p", root="/p", models=[proved], project_tests=[_t("total", "not_checked")]
    )
    for given, status in (
        (result, "proved"),
        (_project(good=proved, bad=bad), "not_proved"),
        (_project(good=proved, rec=_refused()), "unsupported"),
        (_project(bad=bad, rec=_refused()), "not_proved"),
        (several, "not_proved"),
        (_project(), "ok"),
    ):
        assert _run(monkeypatch, given, "--fail-on", fail_on, "--format", "json") == 0
        doc = json.loads(capsys.readouterr().out)
        assert (doc["exit"], doc["status"]) == (0, status)
    broken, unchecked = _model("c"), _refused()
    unchecked.enforced = True
    assert _project(rec=unchecked).to_dict(0)["status"] == "not_proved"
    broken.contract = [ContractIssue(column="z", problem="declared int, found text")]
    assert _project(c=broken).to_dict(0)["status"] == "not_proved"


def test_the_json_is_one_compact_line(monkeypatch, capsys):
    """One document on one line, as `sverify check` prints it, so a reader of the
    last line finds it whether the project is the only target or one of several
    (#4944, ruling 504)."""
    _run(monkeypatch, _project(), "--format", "json")
    out = capsys.readouterr().out
    assert len(out.splitlines()) == 1 and json.loads(out)["command"] == "check"


def test_the_scratch_database_runs_under_the_memory_budget(monkeypatch):
    """The adapter's DuckDB takes `--memory-limit`, and running out of it is
    the budget's error, not a model DuckDB cannot plan (#4270)."""
    import duckdb
    from sverify.engines import plugins

    from sverify_dbt.adapters import DuckDBEngine, Unplannable

    monkeypatch.setenv("SVERIFY_MEMORY_LIMIT", "64MB")
    engine = DuckDBEngine(plugins()["duckdb"])
    row = engine.con.execute("SELECT current_setting('memory_limit')").fetchone()
    assert row is not None and str(row[0]).startswith("61")  # 64 MB in MiB

    class Full:
        def execute(self, sql: str) -> None:
            raise duckdb.OutOfMemoryException("Out of Memory Error: could not allocate")

    engine.con = Full()  # type: ignore[assignment]
    with pytest.raises(duckdb.OutOfMemoryException):
        engine.plan("SELECT 1", [])
    assert not isinstance(Unplannable("x"), duckdb.Error)


def test_running_out_of_memory_planning_exits_with_the_budgets_code(monkeypatch):
    import duckdb

    def full(*a: object, **k: object) -> CheckResult:
        raise duckdb.OutOfMemoryException("Out of Memory Error: could not allocate")

    monkeypatch.setattr(cli, "check", full)
    assert main(["check", ".", "--memory-limit", "64MB"]) == cli.BUDGET
