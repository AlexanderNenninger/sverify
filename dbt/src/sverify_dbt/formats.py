"""`sverify-dbt check` for CI systems (#891): GitHub's workflow commands,
SARIF 2.1.0 and JUnit XML, written by `sverify.cli`'s `github`, `sarif` and
`junit`. Each is a view of the same findings: one per unproved test or
constraint, per refused model and per contract mismatch."""

from __future__ import annotations

from typing import Any

from sverify.cli import github as _github
from sverify.cli import junit as _junit
from sverify.cli import sarif as _sarif

from sverify_dbt.result import CheckResult, ModelResult


def findings(result: CheckResult) -> list[dict[str, Any]]:
    """What is wrong with the project, one dict per finding: `file` (the
    model's file), `code` (sverify's, `sverify explain CODE`), `level`,
    `item`, `message`, `nodes` and `line` (None), as `cli.schema.json` has them."""
    out: list[dict[str, Any]] = []
    for m in result.models:
        file = m.path or m.ref
        if m.refused:
            out.append(_f(m, file, "unsupported", "warning", m.name, f"refused: {m.refused}"))
        for issue in m.contract or []:
            item = f"{m.name}.{issue.column}"
            out.append(_f(m, file, "contract_mismatch", "error", item, issue.problem))
        for t in m.tests + m.constraints:
            if t.status == "proved":
                continue
            checked = t.status == "not_proved"
            code = t.reason or ("may_be_false" if t.counterexample else "unknown")
            code = code if checked else "unchecked"
            f = _f(m, file, code, "error" if checked else "warning", t.label, _text(t))
            if t.counterexample:
                f["counterexample"] = t.counterexample
            out.append(f)
    # A test of no model (a singular test) fails the `unproved` gate, so it is listed (Q56).
    for t in result.project_tests:
        out.append(
            {
                "file": "dbt_project.yml",
                "code": "unchecked",
                "level": "warning",
                "message": _text(t),
                "item": t.label,
                "nodes": [],
                "line": None,
            }
        )
    return out


def _f(m: ModelResult, file: str, code: str, level: str, item: str, message: str) -> dict[str, Any]:
    return {
        "file": file,
        "code": code,
        "level": level,
        "message": message,
        "item": item,
        "nodes": [m.name],
        "line": None,
    }


def _text(t: Any) -> str:
    return f"{t.status}: {t.label}" + (f": {t.why}" if t.why else "")


def github(result: CheckResult) -> str:
    """One workflow command per finding: `::error file=models/x.sql,title=…::…`."""
    return _github(findings(result))


def sarif(result: CheckResult, version: str) -> str:
    """A SARIF 2.1.0 log with one run: sverify's rules and one result per finding."""
    return _sarif(findings(result), version=version, tool="sverify-dbt")


def junit(result: CheckResult) -> str:
    """JUnit XML: a suite per model, a case per test or constraint; a test
    that is not proved fails, one not checked is skipped."""
    suites: dict[str, list[dict[str, Any]]] = {}
    names = [m.name for m in result.models]
    for m in result.models:
        cases: list[dict[str, Any]] = []
        for t in m.tests + m.constraints:
            case: dict[str, Any] = {"name": t.label, "status": "passed"}
            if t.status == "not_proved":
                text = _text(t) + (
                    f"\ncounterexample: {t.counterexample}" if t.counterexample else ""
                )
                case |= {"status": "failed", "message": t.why or t.status, "text": text}
            elif t.status != "proved":
                case |= {"status": "skipped", "message": t.why or t.status}
            cases.append(case)
        cases += [
            {"name": f"contract {i.column}", "status": "failed", "message": i.problem}
            for i in m.contract or []
        ]
        if m.refused:
            cases.append({"name": "read", "status": "skipped", "message": m.refused})
        # The versions of a model share its name: the unique id keeps each one's suite (Q57).
        suites[m.name if names.count(m.name) == 1 else m.unique_id] = cases
    if result.project_tests:
        suites["(project)"] = [
            {"name": t.label, "status": "skipped", "message": t.why or t.status}
            for t in result.project_tests
        ]
    return _junit(suites)
