"""The upstream bugs (`docs/upstream/bugs/*.json`) are well-formed: each follows
`bug.schema.json`, ids are unique, name their files and match their project,
and the files and engine facts they link to exist."""

import json
import shutil
from pathlib import Path

import pytest

# A dev dependency: the installed wheel's tests go without it.
pytest.importorskip("jsonschema")

from sverify_dev import bugs, facts  # noqa: E402

pytestmark = pytest.mark.skipif(
    not bugs.SCHEMA.is_file() or not facts.SCHEMA.is_file(),
    reason="docs/upstream/ and engines/ of the repository are not here",
)


def test_bugs_are_well_formed():
    docs = bugs.load()
    assert len(docs) >= 23
    assert bugs.validate(docs) == []


def _bug(**changes):
    bug = {
        "id": "DD-1",
        "project": "duckdb",
        "version": "2.0.0",
        "status": "confirmed",
        "status_note": "confirmed on 2.0.0",
        "summary": "s",
        "repro": "r",
        "found_by": "a probe",
        "files": ["python/missing.py"],
        "facts": ["duckdb-X9"],
        "checked": [{"checked_at": "2026-11-03", "against": {"duckdb": "2.0.0"}}],
    }
    return bug | changes


def test_validate_finds_problems(tmp_path):
    root = tmp_path / "docs" / "upstream"
    (root / "bugs").mkdir(parents=True)
    (tmp_path / "engines").mkdir()
    shutil.copy(facts.SCHEMA, tmp_path / "engines" / facts.SCHEMA.name)
    shutil.copy(bugs.SCHEMA, root / bugs.SCHEMA.name)
    docs = {
        "DD-0": _bug(),
        "SG-1": _bug(id="SG-1"),
        "DD-2": _bug(id="DD-2", status="filed"),
        "DD-3": _bug(id="DD-3", status="fixed upstream"),
        "DD-4": _bug(id="DD-4", status="wontfix"),
        "DD-5": _bug(id="DD-5", kind="spec-gap"),
    }
    for name, doc in docs.items():
        (root / "bugs" / f"{name}.json").write_text(json.dumps(doc))
    problems = "\n".join(bugs.validate(bugs.load(root), root))
    assert "not named after its id" in problems
    assert "a duckdb bug's id starts with DD-" in problems
    assert "no file python/missing.py" in problems
    assert "no fact duckdb-X9" in problems
    assert "'upstream' is a required property" in problems
    assert "'fixed_in' is a required property" in problems
    assert "'wontfix' is not one of" in problems
    assert "only Substrait's entries are spec gaps" in problems
    assert "a bug to report has a title" in problems


def test_a_workaround_named_in_handling_is_defined_in_the_records_files(tmp_path):
    """#3579: a private name in backticks must be defined in one of `files`,
    so a renamed or moved workaround fails the check."""
    (tmp_path / "lift.py").write_text("def _check_using(tree):\n    pass\n_KEPT = 1\n")
    bug = _bug(
        files=["lift.py"],
        handling="Refuses it (`_check_using`, `_KEPT`, `_check_using_stars`, `t.*`).",
    )
    assert bugs._unlisted_workarounds(bug, tmp_path) == [
        "`_check_using_stars` in handling is defined in none of its files"
    ]


def test_classify():
    assert bugs.classify(_bug()) == "report"
    assert bugs.classify(_bug(status="fixed upstream")) == "fixed"
    assert bugs.classify(_bug(status="not a bug")) == "not-a-bug"
    assert bugs.classify(_bug(id="ST-1", project="substrait", kind="spec-gap")) == "spec-gap"


def test_report_renders():
    """`docs/upstream/REPORT.md` renders on this branch: every bug to report has a
    row, and the classes add up to the ledger. Whether the committed file is
    current is not checked here: the `Generated files` workflow rewrites it on
    `main`, so feature branches leave it alone."""
    docs = bugs.load()
    text = bugs.render(docs)
    assert text.startswith("# Upstream report")
    for b in docs.values():
        if bugs.classify(b) == "report":
            assert f"| [{b['id']}](bugs/{b['id']}.json) |" in text
    (total,) = [line for line in text.splitlines() if line.startswith("| total |")]
    assert total.endswith(f"| {len(docs)} |")


def test_stale_threads_finds_an_old_check():
    from datetime import date

    old = _bug(status="filed", upstream=["https://github.com/o/r/issues/1"])
    old["checked"] = [{"checked_at": "2026-01-01", "against": {"duckdb": "1"}}]
    fresh = _bug(id="DD-2", status="filed", upstream=["https://github.com/o/r/issues/2"])
    fresh["checked"] = [{"checked_at": "2026-11-01", "against": {"duckdb": "1"}}]
    docs = {Path("a"): old, Path("b"): fresh}
    assert bugs.stale_threads(docs, date(2026, 11, 20)) == [old["id"]]


def test_dbt_ledgers_name_what_each_refusal_waits_on(tmp_path):
    """#859: every refusal in `dbt/replay/` names an issue or a design reason."""
    assert bugs.validate_dbt_ledgers() == []
    (tmp_path / "constructs.json").write_text('{"constructs": []}')
    (tmp_path / "src.json").write_text(
        json.dumps(
            {
                "results": {
                    "a": {"outcome": "refused", "issue": 1},
                    "b": {"outcome": "refused", "design": "by design"},
                    "c": {"outcome": "refused"},
                    "d": {"outcome": "proved"},
                }
            }
        )
    )
    assert bugs.validate_dbt_ledgers(tmp_path) == [
        "src.json: c: a refusal with no issue or design reason"
    ]
