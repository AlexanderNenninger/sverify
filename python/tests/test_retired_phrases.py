"""Docstrings and docs do not repeat what a later decision replaced (#1484).

`docs/decisions.md` keeps the retired wording as history, under its
`Amended` and `Correction` lines; everywhere else the live decision's wording
stands.

User-facing text also drops names the user retired from it
(`USER_RETIRED`): the site's pages, the READMEs, the notebooks, the shipped
skills, and the strings and docstrings of the packages' sources. Lean, the
contributor docs and the ledger keep them.
"""

import importlib.util
import io
import re
import tokenize
from pathlib import Path

from _repo import ROOT, needs_repo

RETIRED = {
    "`SUM` and `AVG` of doubles, with native floats": "D25: correctly rounded exact sums",
    "the model claims only some double": "D30: exact moments rounded once",
    "to every input and output": "D36 as corrected by D31: `canon` at identity boundaries",
    "`1.0 / -0.0 = inf`": "D39: `1.0 / -0.0 = -∞` under `IEEE`",
}

#: Retired from user-facing text, case aside: the phrase, and what replaced it.
USER_RETIRED = {
    "reference semantics": "U-2026-12-14: the portable semantics",
    "reference profile": "U-2026-12-14: the portable profile",
}


def _site_pages() -> list[Path]:
    """The files of `docs/` the site renders (`docs_pages.site_names`)."""
    script = ROOT / "python" / "scripts" / "ci" / "docs_pages.py"
    spec = importlib.util.spec_from_file_location("_docs_pages_for_phrases", script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return [ROOT / path for path in module.site_names() if (ROOT / path).is_file()]


def _strings(path: Path) -> str:
    """The string literals and docstrings of a Python file; its comments are for
    contributors."""
    tokens = tokenize.generate_tokens(io.StringIO(path.read_text(encoding="utf-8")).readline)
    kinds = {tokenize.STRING, getattr(tokenize, "FSTRING_MIDDLE", tokenize.STRING)}
    return "\n".join(t.string for t in tokens if t.type in kinds)


def _user_facing() -> dict[Path, str]:
    readmes = [ROOT / "README.md", ROOT / "python" / "README.md", ROOT / "dbt" / "README.md"]
    readmes += ROOT.glob("engines/*/README.md")
    prose = [
        *_site_pages(),
        *readmes,
        *ROOT.glob("docs/notebooks/*.py"),
        *ROOT.glob("python/src/sverify/skills/**/*.md"),
    ]
    sources = [ROOT / "python" / "src", ROOT / "dbt" / "src", *ROOT.glob("engines/*/src")]
    code = [p for src in sources for p in src.rglob("*.py") if "_lean_tables" not in p.parts]
    texts = {p: p.read_text(encoding="utf-8") for p in prose}
    texts.update({p: _strings(p) for p in code})
    return texts


@needs_repo
def test_no_retired_phrase_outside_the_decision_record() -> None:
    files = [*ROOT.joinpath("core").rglob("*.lean"), *ROOT.joinpath("docs").glob("*.md")]
    files = [f for f in files if f.name != "decisions.md" and ".lake" not in f.parts]
    assert files
    found = [
        f"{f.relative_to(ROOT)}: {phrase!r} ({why})"
        for f in files
        for phrase, why in RETIRED.items()
        if phrase in f.read_text()
    ]
    assert not found, "\n".join(found)


@needs_repo
def test_no_retired_name_in_user_facing_text() -> None:
    texts = _user_facing()
    assert len(texts) > 100
    found = [
        f"{path.relative_to(ROOT)}: {phrase!r} ({why})"
        for path, text in texts.items()
        for phrase, why in USER_RETIRED.items()
        if re.search(re.escape(phrase).replace(r"\ ", r"\s+"), text, re.IGNORECASE)
    ]
    assert not found, "\n".join(found)
