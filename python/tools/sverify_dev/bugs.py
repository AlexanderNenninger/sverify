"""Upstream bugs (`docs/upstream/bugs/*.json`): records people and agents edit
by hand, one entry each, checked here; and the refusals of the dbt replay's ledgers
(`dbt/replay/`), each naming an issue or a design reason.

Maintainer tooling (`sverify_dev`): not in the wheel, and not part of sverify's
API.

Each upstream bug follows `docs/upstream/bug.schema.json`: the project and
version, a status, a summary, a minimal repro, how sverify handles it, how it
was found, and when it was last checked against which releases.

The documents are the record. `docs/upstream/REPORT.md` is generated from them:
the entries ready to report first, then the count of each class by project.
The command

    uv run python -m sverify_dev.bugs

checks both (`tests/test_bugs.py` runs the same check), and with `--write`
also renders `docs/upstream/REPORT.md`. The `Generated files` workflow writes it on
`main`; feature branches leave it alone.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any, NamedTuple

import jsonschema

from sverify_dev import facts

REPO = Path(__file__).resolve().parents[3]
ROOT = REPO / "docs" / "upstream"
SCHEMA = ROOT / "bug.schema.json"
#: The dbt replay's ledgers (`sverify_dbt.replay`, #859), one per source.
DBT_REPLAY = REPO / "dbt" / "replay"


Bug = dict[str, Any]


def load(root: Path = ROOT) -> dict[Path, Bug]:
    """Every upstream bug, by path."""
    return {p: json.loads(p.read_text()) for p in sorted((root / "bugs").glob("*.json"))}


def validate(docs: dict[Path, Bug], root: Path = ROOT) -> list[str]:
    """What is wrong with the documents: the schema, the file names, ids that
    repeat or don't match the project, and links to files or engine facts
    that do not exist."""
    validator = jsonschema.Draft202012Validator(json.loads((root / SCHEMA.name).read_text()))
    repo = root.parent.parent  # the repository, above `docs/upstream/`
    fact_ids = {str(f.get("id")) for f in facts.load(repo / "engines").values()}
    problems: list[str] = []
    seen: set[str] = set()
    for path, b in docs.items():
        where = path.relative_to(repo).as_posix()
        errors = sorted(validator.iter_errors(b), key=lambda e: list(e.path))
        problems += [f"{where}: {'/'.join(map(str, e.path))}: {e.message}" for e in errors]
        if errors:
            continue
        if b["id"] in seen:
            problems.append(f"{where}: id {b['id']} repeats")
        seen.add(b["id"])
        if path.name != f"{b['id']}.json":
            problems.append(f"{where}: the file is not named after its id {b['id']}")
        prefix = PROJECTS[b["project"]].prefix
        if not b["id"].startswith(f"{prefix}-"):
            problems.append(f"{where}: a {b['project']} bug's id starts with {prefix}-")
        if b.get("kind") == "spec-gap" and b["project"] != "substrait":
            problems.append(f"{where}: only Substrait's entries are spec gaps")
        for file in b.get("files", []):
            if not (repo / file).exists():
                problems.append(f"{where}: no file {file}")
        problems += [f"{where}: {m}" for m in _unlisted_workarounds(b, repo)]
        for fact in b.get("facts", []):
            if fact not in fact_ids:
                problems.append(f"{where}: no fact {fact}")
        if classify(b) == "report" and "title" not in b:
            problems.append(f"{where}: a bug to report has a title (REPORT.md lists it)")
    return problems


def _unlisted_workarounds(b: dict, repo: Path) -> list[str]:
    """The private names `handling` gives in backticks (`_check_using`) that
    none of the record's `files` defines: a workaround renamed or moved
    since the record was written (#3579)."""
    sources = [(repo / f).read_text() for f in b.get("files", []) if (repo / f).is_file()]
    handling = b.get("handling", "")
    text = handling if isinstance(handling, str) else " ".join(handling)
    out = []
    for name in dict.fromkeys(re.findall(r"`(_[A-Za-z]\w*)`", text)):
        defined = re.compile(rf"^\s*(?:def|class)\s+{name}\b|^\s*{name}\s*[:=]", re.M)
        if not any(defined.search(src) for src in sources):
            out.append(f"`{name}` in handling is defined in none of its files")
    return out


#: The classes of the report, in its order, with what each means.
CLASSES = {
    "report": "reproduces on the latest release or main, and no upstream issue reports it",
    "filed": "reported upstream, still open",
    "fixed": "fixed on the project's main, released or due in a release",
    "duplicate": "an open upstream issue covers it: a comment there with the case",
    "not-a-bug": "documented or intended, or matters only to sverify's model (an engine fact)",
    "spec-gap": "Substrait leaves it unspecified: for the spec discussion",
    "unverified": "not yet checked against the latest release",
}

_STATUS_CLASS = {
    "confirmed": "report",
    "filed": "filed",
    "fixed upstream": "fixed",
    "duplicate": "duplicate",
    "not a bug": "not-a-bug",
    "unverified": "unverified",
}


class Project(NamedTuple):
    prefix: str
    """The prefix of its entries' ids."""
    name: str
    """Its name as the report shows it."""


#: The projects, in the report's order.
PROJECTS = {
    "duckdb": Project("DD", "DuckDB"),
    "polars": Project("PL", "Polars"),
    "spark": Project("SP", "Spark"),
    "sqlglot": Project("SG", "SQLGlot"),
    "ibis": Project("IB", "Ibis"),
    "deltalake": Project("DL", "delta-rs"),
    "pyiceberg": Project("PI", "pyiceberg"),
    "great-docs": Project("GD", "Great Docs"),
    "datafusion": Project("DF", "DataFusion"),
    "substrait": Project("ST", "Substrait"),
}


def classify(b: Bug) -> str:
    """The entry's class in the report: a spec gap by its kind, every other
    entry by its status."""
    if b.get("kind") == "spec-gap":
        return "spec-gap"
    return _STATUS_CLASS[b["status"]]


def _order(b: Bug) -> tuple[int, int]:
    return list(PROJECTS).index(b["project"]), int(b["id"].split("-")[1])


def _versions(b: Bug) -> str:
    last = b["checked"][-1]
    against = ", ".join(f"{k} {v}" for k, v in last["against"].items())
    return f"{against} ({last['checked_at']})"


def _issue(url: str) -> str:
    """A link to an upstream issue, named `owner/repo#n`."""
    m = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)/(?:issues|pull)/(\d+)", url)
    return f"[{m[1]}#{m[2]}]({url})" if m else url


def _handling(b: Bug) -> str:
    """The first sentence of how sverify handles the entry, or the facts that record it."""
    text = b.get("handling") or ""
    if isinstance(text, list):
        text = text[0]
    first = re.split(r"(?<=[.;:])\s", text.strip(), maxsplit=1)[0].replace("|", "\\|")
    if len(first) > 110:
        first = first[:107].rstrip() + "..."
    return first or ", ".join(b.get("facts", [])) or "none"


#: An open thread (filed, or a duplicate of an open issue) is checked within this many days.
STALE_DAYS = 90


def stale_threads(docs: dict[Path, Bug], today: date, days: int = STALE_DAYS) -> list[str]:
    """Ids of entries with an open upstream thread whose last check is older than
    `days` (or has no date): their status may have moved upstream."""
    out = []
    for b in docs.values():
        if b["status"] not in ("filed", "duplicate") or not b.get("upstream"):
            continue
        dates = [c["checked_at"] for c in b["checked"] if c["checked_at"] != "unknown"]
        if not dates or (today - date.fromisoformat(max(dates))).days > days:
            out.append(b["id"])
    return sorted(out)


def render(docs: dict[Path, Bug]) -> str:
    """`docs/upstream/REPORT.md`: the bugs to report, the open issues to comment
    on, and the count of each class by project."""
    bugs = sorted(docs.values(), key=_order)
    by_class: dict[str, list[Bug]] = {c: [b for b in bugs if classify(b) == c] for c in CLASSES}
    link = "[{0}](bugs/{0}.json)".format
    out = [
        "# Upstream report",
        "",
        "<!-- Generated from `bugs/*.json` by `python -m sverify_dev.bugs --write`. -->",
        "",
        f"Sverify's upstream ledger holds {len(bugs)} entries ([README](README.md)). "
        f"{len(by_class['report'])} are bugs to report: each reproduces on the version "
        "named, and no upstream issue reports it. Each entry has the repro, what was "
        "searched and how sverify handles it. The `upstream-report` skill drafts the issue.",
        "",
        "## To report",
        "",
        "| Entry | Project | What goes wrong | Reproduces on |",
        "|---|---|---|---|",
    ]
    out += [
        f"| {link(b['id'])} | {PROJECTS[b['project']].name} | {b['title']} | {_versions(b)} |"
        for b in by_class["report"]
    ]
    out += [
        "",
        "## To comment on",
        "",
        "An open upstream issue covers these; the case is worth a comment there.",
        "",
        "| Entry | Project | Issue |",
        "|---|---|---|",
    ]
    out += [
        f"| {link(b['id'])} | {PROJECTS[b['project']].name} | {_issue(b['upstream'][0])} |"
        for b in by_class["duplicate"]
    ]
    threads = [b for b in bugs if classify(b) in ("filed", "fixed") and b.get("upstream")]
    out += [
        "",
        "## Filed and fixed",
        "",
        "What was reported upstream and where it stands, with how sverify handles each.",
        "",
        "| Entry | Project | Status | Upstream | Fixed in | How sverify handles it |",
        "|---|---|---|---|---|---|",
    ]
    out += [
        f"| {link(b['id'])} | {PROJECTS[b['project']].name} | {b['status']} | "
        f"{', '.join(_issue(u) for u in b['upstream'])} | {b.get('fixed_in', '')} | "
        f"{_handling(b)} |"
        for b in threads
    ]
    shown = [c for c in CLASSES if by_class[c]]
    out += [
        "",
        "## By class and project",
        "",
        "| Project | " + " | ".join(shown) + " | total |",
        "|---|" + "---:|" * (len(shown) + 1),
    ]
    for project, (_, name) in PROJECTS.items():
        row = [sum(b["project"] == project for b in by_class[c]) for c in shown]
        out.append(f"| {name} | " + " | ".join(map(str, row)) + f" | {sum(row)} |")
    totals = [len(by_class[c]) for c in shown]
    out.append("| total | " + " | ".join(map(str, totals)) + f" | {sum(totals)} |")
    out += ["", "The classes:", ""]
    out += [f"- `{c}`: {CLASSES[c]}." for c in shown]
    for c in ("filed", "fixed", "not-a-bug", "spec-gap"):
        if by_class[c]:
            out += ["", f"{c}: " + ", ".join(link(b["id"]) for b in by_class[c]) + "."]
    return "\n".join(out) + "\n"


def validate_dbt_ledgers(folder: Path = DBT_REPLAY) -> list[str]:
    """Each refusal in the dbt replay's ledgers names what it waits on: an
    issue (`issue`, a number) or a design reason (`design`), as
    `constructs.json` maps them. Whether the issue is still open needs `gh`,
    which `python -m sverify_dbt.replay --check` asks (#859)."""
    problems = []
    for path in sorted(folder.glob("*.json")):
        if path.name == "constructs.json":
            continue
        doc = json.loads(path.read_text(encoding="utf-8"))
        for key, entry in doc.get("results", {}).items():
            if entry.get("outcome") != "refused":
                continue
            if not isinstance(entry.get("issue"), int) and not entry.get("design"):
                problems.append(f"{path.name}: {key}: a refusal with no issue or design reason")
    return problems


def main(argv: list[str]) -> None:
    docs = load()
    problems = validate(docs) + validate_dbt_ledgers()
    if problems:
        sys.exit("\n".join(problems))
    print(f"{len(docs)} upstream bugs and the dbt replay's ledgers, well-formed")
    if "--write" in argv:
        from sverify_dev import generated

        generated.ENTRIES["upstream-report"].write(render(docs))
    if "--stale" in argv:
        # A warning, never a failure: a thread's age is no property of a change.
        for ident in stale_threads(docs, date.today()):
            print(f"::warning::upstream thread {ident} was not checked in {STALE_DAYS} days")


if __name__ == "__main__":
    main(sys.argv[1:])
