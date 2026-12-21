"""sverify-dbt reaches into sverify through its public API only (#891 1.9)."""

from __future__ import annotations

import ast
import importlib
import re
from pathlib import Path

SRC = Path(__file__).parent.parent / "src" / "sverify_dbt"
PUBLIC = (
    "sverify",
    "sverify.io",
    "sverify.engines",
    "sverify.types",
    "sverify.testing",
    "sverify.errors",
    "sverify.cli",
    "sverify.odcs",
    "sverify.openlineage",
    "sverify.profiles",
)
#: What it still takes from outside the public API. It takes none; a name
#: added here needs an entry in API-NOTES.md.
PRIVATE: set[tuple[str, str]] = {
    # The check action's SARIF merge (distribution/github-action/action.yml, Q77).
    ("sverify.cli._formats", "merge_sarif"),
}
ACTION = Path(__file__).parents[2] / "distribution" / "github-action" / "action.yml"


def _used() -> set[tuple[str, str]]:
    """The (module, name) pairs sverify-dbt takes from `sverify` and `ibis`:
    `from m import n`, and `sv.n` for `import sverify as sv`."""
    out: set[tuple[str, str]] = set()
    for path in SRC.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in ("sverify", "ibis"):
                    out |= {(node.module, a.name) for a in node.names}
            elif (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "sv"
            ):
                out.add(("sverify", node.attr))
    # The action's Python takes names from sverify too (Q77).
    if ACTION.is_file():
        for m in re.finditer(r"^\s*from (sverify[\w.]*) import (\w+)", ACTION.read_text(), re.M):
            out.add((m.group(1), m.group(2)))
    return out


def test_imports_are_public_or_recorded() -> None:
    private = {
        (m, n) for m, n in _used() if m not in PUBLIC or n not in importlib.import_module(m).__all__
    }
    assert private <= PRIVATE, f"sverify-dbt takes non-public names: {sorted(private - PRIVATE)}"


def test_recorded_names_are_still_used() -> None:
    assert _used() >= PRIVATE, f"drop from PRIVATE: {sorted(PRIVATE - _used())}"


def test_sverify_names_exist() -> None:
    for m, n in _used():
        if m in PUBLIC:
            assert hasattr(importlib.import_module(m), n), (m, n)


def test_the_result_types_take_keywords_and_say_snake_case():
    """#891 2.6: the result types are keyword-only, a status is one of four
    snake_case values, `NeededTest` is not sverify's `Needed`, and the
    manifest's nodes stay internal."""
    import dataclasses
    import typing

    import pytest

    import sverify_dbt
    from sverify_dbt import result
    from sverify_dbt.result import (
        CheckResult,
        ContractIssue,
        ModelResult,
        NeededTest,
        Suggestion,
        TestResult,
    )

    for cls in (TestResult, NeededTest, ContractIssue, ModelResult, CheckResult, Suggestion):
        assert all(f.kw_only for f in dataclasses.fields(cls)), cls.__name__
    with pytest.raises(TypeError):
        TestResult(None, None, "x", "test")  # type: ignore[misc]
    assert typing.get_args(result.Status) == ("pending", "proved", "not_proved", "not_checked")
    assert "Needed" not in sverify_dbt.__all__ and "NeededTest" in sverify_dbt.__all__
    for cls in (NeededTest, Suggestion):
        assert "why" in {f.name for f in dataclasses.fields(cls)}, cls.__name__
    public = {f.name for f in dataclasses.fields(CheckResult) if not f.name.startswith("_")}
    assert not {"tests", "relations"} & public
