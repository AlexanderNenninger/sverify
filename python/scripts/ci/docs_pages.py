"""Write the docs site's generated pages before `great-docs build` (`poe docs-build`).

Great Docs renders the directories `python/examples/`, `python/ci/`, `python/engines/`,
`python/semantics/`, `python/design/`, `python/dbt/`, `python/packages/` and
`python/ledgers/` as sections of
the site (`sections:` in `great-docs.yml`), and Quarto's search indexes them, entry by
entry. They are written here, at build time, and ignored by git (CLAUDE.md, "Generated
files"):

- `examples/`: `docs/getting-started.md`, as `examples/00-examples.md`, then the how-to
  pages (`how_to_pages`);
- `ci/`, `engines/`, `semantics/`, `design/` and `dbt/`: the action and image pages, the
  engine pages, and the portable semantics and design pages of `docs/` (`DOC_SECTIONS`;
  `python/engines/` is a generated folder, apart from the repository's top-level
  `engines/`), with GitHub's heading anchors. Links between pages the site has stay on
  the site; links to other files of the repository point at GitHub.
- `packages/`: the API reference of `sverify-dbt` and the engine packages (`PACKAGES`),
  from the `__all__` of their modules and their docstrings (griffe);
- `ledgers/`: the upstream ledger (`docs/upstream/bugs/*.json`, bugs and spec
  gaps), each engine's facts (`engines/<engine>/facts/`),
  the checklist's coverage per engine (`engines/areas.json`) and the
  realizability table (`docs/realizability.md`). Each entry is a heading with
  its id as the anchor, so search finds it by id, engine, function, option
  and text. The index lists every entry with a filter and facets, each facts
  page opens with a table per area, and the coverage page is a matrix of item
  and engine; `assets/ledgers.css` and `assets/ledgers.js` style and work
  them, and without the script every row shows.
- `index.md`: the landing page, `docs/landing.md` (its copy and layout) with
  the example's contract and verdict (`docs/landing_example.py`) and the
  ledgers' counts filled in. Great Docs takes `index.md` before the README,
  which stays the PyPI page; `great-docs.yml` turns its hero off, since the
  page has its own.

Usage, from `python/`:

    python scripts/ci/docs_pages.py            # writes index.md and the sections
    python scripts/ci/docs_pages.py --out DIR  # writes them under DIR
"""

from __future__ import annotations

import argparse
import ast
import contextlib
import functools
import html
import json
import os
import re
import shutil
import tomllib
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[3]
REPO = "https://github.com/AlexanderNenninger/sverify"
#: The site's address, as `python/README.md` and the pages of `docs/` name it.
SITE = "https://alexandernenninger.github.io/sverify/"


def ref(root: Path = ROOT) -> str:
    """The Git ref the site's links to GitHub name: on a tag's build (`GITHUB_REF_TYPE`,
    which `docs_versions.py` sets for each release), the release's tag, `v` and `version`
    in `python/pyproject.toml`; `main` otherwise. A page then links the files of the
    version it describes."""
    if os.environ.get("GITHUB_REF_TYPE") != "tag":
        return "main"
    pyproject = tomllib.loads((root / "python" / "pyproject.toml").read_text(encoding="utf-8"))
    return f"v{pyproject['project']['version']}"


BLOB = f"{REPO}/blob/{ref()}"
TREE = f"{REPO}/tree/{ref()}"
#: A link to a file of the repository on GitHub's `main`, as the READMEs write it.
_MAIN = re.compile(rf"^{re.escape(REPO)}/(?:blob|tree)/main/([^#]*)(?:#(.*))?$")
ISSUE = f"{REPO}/issues"

# The evidence levels of a fact, weakest first (engines/fact.schema.json).
EVIDENCE = ["docs", "source", "engine_test", "probe", "fuzz", "proof"]
PROJECTS = {
    "duckdb": "DuckDB",
    "polars": "Polars",
    "spark": "Spark",
    "snowflake": "Snowflake",
    "fabric": "Fabric",
    "datafusion": "DataFusion",
    "sqlglot": "SQLGlot",
    "ibis": "Ibis",
    "deltalake": "delta-rs",
    "delta-rs": "delta-rs",
    "pyiceberg": "PyIceberg",
    "great-docs": "Great Docs",
    "substrait": "Substrait",
}
#: The status scale the ledger pages share, bugs and facts alike: each status's word on the site
#: and its group (`GROUPS`). The schemas (`docs/upstream/bug.schema.json`,
#: `engines/fact.schema.json`) hold the statuses; `tests/test_docs_pages.py` holds the two equal.
STATUS = {
    "fixed upstream": ("fixed upstream", "settled"),
    "fixed": ("fixed", "settled"),
    "no-finding": ("no finding", "settled"),
    "decided": ("decided", "settled"),
    "shimmed": ("shimmed", "handled"),
    "workaround": ("workaround", "handled"),
    "confirmed": ("confirmed", "open"),
    "filed": ("filed", "open"),
    "open": ("open", "open"),
    "deviation": ("deviation", "open"),
    "not a bug": ("not a bug", "closed"),
    "duplicate": ("duplicate", "closed"),
    "unverified": ("unverified", "closed"),
}
GROUPS = {"settled": "settled", "handled": "handled by sverify", "open": "open", "closed": "closed"}
#: What each evidence level means, for the coverage page's legend.
EVIDENCE_MEANS = {
    "proof": "proved in Lean",
    "fuzz": "randomized inputs",
    "probe": "chosen cases",
    "engine_test": "the engine's own tests",
    "source": "read in the engine's source",
    "docs": "the engine's documentation",
}
#: The ledger pages' stylesheet and script, written into each page (no request to a CDN).
ASSETS = ROOT / "python" / "assets"
# The facts pages: one per engine with a profile, one for the others.
FACT_PAGES = [("duckdb", "duckdb-facts"), ("polars", "polars-facts"), ("spark", "spark-facts")]
OTHER_FACTS = "other-facts"


# -- text ---------------------------------------------------------------------


def _paragraphs(value: str | list[str] | None) -> list[str]:
    if value is None:
        return []
    return [value] if isinstance(value, str) else list(value)


_ACTION_TABLE = re.compile(r"<!-- action-(inputs|outputs): (\S+) -->")


def _code(value: object) -> str:
    return f"`{value}`" if value != "" else "empty"


def action_table(kind: str, action: Mapping[str, Any]) -> str:
    """The inputs or the outputs of a parsed `action.yml`, as a pipe table."""
    entries = action.get(kind) or {}
    if not entries:
        return f"The action has no {kind}."
    if kind == "outputs":
        rows = [f"| `{n}` | {cell(e['description'])} |" for n, e in entries.items()]
        return "\n".join(["| Output | Description |", "|---|---|", *rows])
    rows = [
        f"| `{n}` | {'yes' if e.get('required') else ''} "
        f"| {_code(e['default']) if 'default' in e else ''} | {cell(e['description'])} |"
        for n, e in entries.items()
    ]
    return "\n".join(["| Input | Required | Default | Description |", "|---|---|---|---|", *rows])


def expand_action_tables(text: str, root: Path) -> str:
    """`<!-- action-inputs: path -->` and `<!-- action-outputs: path -->`, as the
    tables of that `action.yml`: the file stays the one source of the inputs."""

    def table(m: re.Match[str]) -> str:
        action = yaml.safe_load((root / m[2]).read_text(encoding="utf-8"))
        return action_table(m[1], action)

    return _ACTION_TABLE.sub(table, text)


def md(text: str | list[str]) -> str:
    """Text from a JSON document as Markdown: `$` and `@` outside code spans
    are escaped, so Pandoc reads no math and no citations. A list is a list
    of paragraphs."""
    if not isinstance(text, str):
        return "\n\n".join(md(p) for p in text)
    parts = re.split(r"(```.*?```|`[^`]*`)", text, flags=re.S)
    for i in range(0, len(parts), 2):
        parts[i] = parts[i].replace("$", r"\$").replace("@", r"\@")
    return "".join(parts)


def item(text: str) -> str:
    """A paragraph as a list item: its later lines indented under the bullet,
    so a fenced code block in it stays inside the item."""
    return "- " + md(text).replace("\n", "\n  ")


def cell(text: str | list[str]) -> str:
    """Text for a pipe table's cell."""
    return " ".join(md(text).replace("|", r"\|").split())


def page_id(engine: str) -> str:
    return dict(FACT_PAGES).get(engine, OTHER_FACTS)


def fact_link(fact_id: str, engines: Mapping[str, str]) -> str:
    """A link to a fact's anchor, or the bare id where no fact has it."""
    engine = engines.get(fact_id)
    if engine is None:
        return f"`{fact_id}`"
    return f"[{fact_id}]({page_id(engine)}.md#{fact_id})"


def bug_link(bug_id: str, bugs: Mapping[str, dict]) -> str:
    bug = bugs.get(bug_id)
    if bug is None:
        return f"`{bug_id}`"
    page = "spec-gaps" if bug.get("kind") == "spec-gap" else "upstream-bugs"
    return f"[{bug_id}]({page}.md#{bug_id})"


def issue_links(issues: Iterable[int]) -> str:
    return ", ".join(f"[#{n}]({ISSUE}/{n})" for n in issues)


def file_link(path: str) -> str:
    return f"[`{path}`]({BLOB}/{path})"


def url_link(url: str) -> str:
    return f"<{url}>"


# -- links of copied pages ------------------------------------------------------

_LINK = re.compile(r"(\]\()([^)\s]+)(\))")


@functools.cache
def _title_anchor(rel: str) -> str:
    """The anchor of a page's `# ` title, which `strip_title` removes from the copy."""
    first = (ROOT / rel).read_text(encoding="utf-8").partition("\n")[0]
    if not first.startswith("# "):
        return ""
    return re.sub(r"[^\w\s.-]", "", first[2:].lower()).strip().replace(" ", "-")


def rewrite_links(
    text: str, source: Path, section: str, extra: Mapping[str, str] | None = None
) -> str:
    """The links of `source`, a file of the repository copied to a page of `section`
    (`""` for the landing page), kept within the version of the site it is built into.

    A link to a file the site renders, relative or on GitHub's `main`, points at its page;
    a link to the site's address, at the same page of this version, but for the schemas
    (`schemas/`), whose address is their id. A link to any other file of the repository
    points at GitHub, at this version's ref (`ref`). `extra` adds links of this page's
    own: a repository path to its target."""
    local = {**_links(section), **(extra or {})}
    up = "../" if section else ""

    def fix(m: re.Match[str]) -> str:
        target = m.group(2)
        path = target.removeprefix(SITE)
        if target.startswith(SITE) and not path.startswith("schemas/"):
            return f"{m.group(1)}{up}{path or 'index.md'}{m.group(3)}"
        if main := _MAIN.match(target):
            resolved, anchor = os.path.join(ROOT, main.group(1)), main.group(2)
        elif re.match(r"^[a-z]+:|^#|^<", target):
            return m.group(0)
        else:
            path, _, anchor = target.partition("#")
            resolved = os.path.join(source.parent, path)
        # String arithmetic, not `Path.resolve`: the repository has no symlinks, and
        # a realpath per link was most of the pages' build time.
        rel = os.path.relpath(resolved, ROOT)
        if rel == os.pardir or rel.startswith(os.pardir + os.sep):
            return m.group(0)
        if rel in local:
            new = local[rel]
        elif os.path.isdir(resolved):
            new = f"{TREE}/{rel}"
        else:
            new = f"{BLOB}/{rel}"
        if rel in local and anchor and anchor == _title_anchor(rel):
            anchor = ""  # the copy has no title heading to land on
        return f"{m.group(1)}{new}{'#' + anchor if anchor else ''}{m.group(3)}"

    return _LINK.sub(fix, text)


#: The pages' style. Tables fit the page and wrap: long code spans and lists of facts would
#: otherwise widen a table past the screen (Great Docs gives a table in its scroll wrapper
#: `width: max-content`, which this overrides). Each ledger entry (a level-2 section once Quarto
#: shifts the headings) starts below a rule; inline code is 0.875em of the text around it.
PAGE_STYLE = """```{=html}
<style>
main table, main .gd-table-scroll > table {
  table-layout: fixed; width: 100% !important; min-width: 0; font-size: 0.85rem;
}
main table th, main table td {
  overflow-wrap: anywhere; white-space: normal; vertical-align: top;
}
main table code { white-space: normal; }
main :not(pre) > code { font-size: 0.875em !important; line-height: inherit; }
main section.level2 {
  border-top: 1px solid var(--bs-border-color, #dee2e6);
  margin-top: 2.25rem; padding-top: 0.75rem;
}
</style>
```

"""


def front(
    title: str,
    description: str,
    gfm_ids: bool = False,
    full: bool = False,
    aliases: Iterable[str] = (),
) -> str:
    """The page's front matter and style. `gfm_ids` makes Pandoc give
    headings GitHub's anchors (`#d13-choosing-the-route`), so a page copied
    from `docs/` keeps the anchors its links use. Such a page opens by saying what
    it is about, so `description` is only for search engines and link previews
    there, and isn't shown under the title. `full` gives a ledger page
    the window's width, with no table of contents. `aliases` are the page's
    old URLs, relative to its section: Quarto writes a redirect page at each."""
    reader = "from: markdown+gfm_auto_identifiers\n" if gfm_ids else ""
    layout = "page-layout: full\ntoc: false\nsidebar: false\n" if full else ""
    moved = "".join(f"  - {a}\n" for a in aliases)
    moved = f"aliases:\n{moved}" if moved else ""
    key = "description-meta" if gfm_ids else "description"
    return (
        f'---\ntitle: "{title}"\n{key}: "{description}"\n{reader}{layout}{moved}---\n\n'
        + PAGE_STYLE
    )


def ledger_assets() -> str:
    """`ledgers.css` and `ledgers.js`, as one raw HTML block for a ledger page."""
    css = (ASSETS / "ledgers.css").read_text(encoding="utf-8")
    js = (ASSETS / "ledgers.js").read_text(encoding="utf-8")
    return f"```{{=html}}\n<style>\n{css}</style>\n<script>\n{js}</script>\n```\n\n"


#: The ledger pages, in the order of the site's section: name and link text.
LEDGER_PAGES = [
    ("index", "All entries"),
    ("upstream-bugs", "Upstream bugs"),
    ("spec-gaps", "Spec gaps"),
    ("duckdb-facts", "DuckDB facts"),
    ("polars-facts", "Polars facts"),
    ("spark-facts", "Spark facts"),
    ("other-facts", "Other engines"),
    ("coverage", "Coverage"),
    ("realizability", "Realizability"),
]


def ledger_nav(current: str) -> str:
    """The links between the ledger pages, with the current one marked."""
    mark = ' aria-current="page"'
    links = "".join(
        f'<a href="{name}.html"{mark if name == current else ""}>{text}</a>'
        for name, text in LEDGER_PAGES
    )
    return f'```{{=html}}\n<nav class="lg-tabs" aria-label="Ledgers">{links}</nav>\n```\n\n'


def ledger_front(title: str, description: str, current: str, full: bool = True) -> str:
    """A ledger page's front matter, style, script and links to the other ledger pages."""
    return front(title, description, full=full) + ledger_assets() + ledger_nav(current)


# -- chips ----------------------------------------------------------------------------------------

esc = html.escape


def chip(status: str) -> str:
    """A status as a chip: its word, with its group's colour and mark."""
    word, group = STATUS[status]
    return (
        f'<span class="lg-chip lg-{group}"><span class="lg-dot lg-dot-{group}"></span>'
        f"{esc(word)}</span>"
    )


def evidence_chip(evidence: str) -> str:
    return f'<span class="lg-ev lg-ev-{evidence}">{esc(evidence.replace("_", " "))}</span>'


def tag(text: str) -> str:
    return f'<span class="lg-tag">{esc(text)}</span>'


def headline(statuses: list[str], what: str) -> str:
    """The count of each status group as a bar and its legend."""
    groups = [STATUS[s][1] for s in statuses]
    counts = {g: groups.count(g) for g in GROUPS if g in groups}
    total = len(groups)
    words = ", ".join(f"{n} {GROUPS[g]}" for g, n in counts.items())
    bar = "".join(
        f'<span class="lg-g-{g}" style="width: {100 * n / total:.2f}%"></span>'
        for g, n in counts.items()
    )
    legend = "".join(
        f'<li><span class="lg-dot lg-dot-{g}"></span> <b>{n}</b> {GROUPS[g]}</li>'
        for g, n in counts.items()
    )
    return (
        '<div class="lg lg-headline">'
        f'<div class="lg-bar" role="img" aria-label="{total} {what}: {words}">{bar}</div>'
        f'<ul class="lg-legend">{legend}</ul></div>'
    )


def inline_html(text: str) -> str:
    """Plain text as HTML, its code spans as `<code>`."""
    parts = re.split(r"`([^`]*)`", " ".join(text.split()))
    return "".join(f"<code>{esc(p)}</code>" if i % 2 else esc(p) for i, p in enumerate(parts))


def strip_title(text: str) -> str:
    """A Markdown document without its first `# ` heading (the front matter
    has the title)."""
    return re.sub(r"\A# [^\n]*\n+", "", text, count=1)


def page_text(source: Path) -> str:
    """A page of `docs/` as the site shows it: without its title, and without the
    `# skip: reason` lines, which tell `tests/test_readme.py` not to run a block."""
    return re.sub(r"(?m)^ *# skip: [^\n]*\n", "", strip_title(source.read_text(encoding="utf-8")))


# -- the upstream ledger ------------------------------------------------------


def load_bugs(root: Path) -> dict[str, dict]:
    docs = [_load(p) for p in sorted((root / "docs/upstream/bugs").glob("*.json"))]
    return {d["id"]: d for d in sorted(docs, key=_id_key)}


def _load(path: Path) -> dict:
    """A JSON document, with its path (`_path`) for its relative links."""
    return {**json.loads(path.read_text(encoding="utf-8")), "_path": path.resolve()}


def _id_key(doc: dict) -> tuple:
    prefix, _, n = doc["id"].partition("-")
    return (prefix, int(n) if n.isdigit() else 0, n)


def bugs_by_project(bugs: list[dict], facts: Mapping[str, str]) -> str:
    """Entries under a heading per project: Quarto's search indexes the
    sections one level below the page's top headings."""
    out = []
    for project in sorted({b["project"] for b in bugs}, key=lambda p: PROJECTS.get(p, p)):
        out += [f"## {PROJECTS.get(project, project)}", ""]
        out += [bug_entry(b, facts) for b in bugs if b["project"] == project]
    return "\n".join(out)


def bug_entry(bug: dict, facts: Mapping[str, str]) -> str:
    project = PROJECTS.get(bug["project"], bug["project"])
    title = md(_paragraphs(bug["summary"])[0].split(". ")[0].rstrip("."))
    if len(title) > 110:
        title = title[:107].rsplit(" ", 1)[0] + " …"
    out = [f"### {bug['id']}: {title} {{#{bug['id']}}}", ""]
    meta = [chip(bug["status"]), tag(f"{project} {bug['version']}")]
    meta.append(tag("spec gap" if bug.get("kind") == "spec-gap" else "bug"))
    if bug.get("fixed_in"):
        meta.append(tag(f"fixed in {bug['fixed_in']}"))
    out += ["::: {.lg-meta}", " ".join(meta), ":::", ""]
    out += [md(p) + "\n" for p in _paragraphs(bug["summary"])]
    if repro := _paragraphs(bug.get("repro")):
        out += ["Reproduction:", ""] + [item(p) for p in repro] + [""]
    if handling := _paragraphs(bug.get("handling")):
        out += ["How sverify handles it:", ""] + [item(p) for p in handling] + [""]
    out += [f"Status: {md(bug['status_note'])}", ""]
    refs = []
    if bug.get("facts"):
        refs.append("facts " + ", ".join(fact_link(f, facts) for f in bug["facts"]))
    if bug.get("issues"):
        refs.append("issues " + issue_links(bug["issues"]))
    if bug.get("upstream"):
        refs.append("upstream " + ", ".join(url_link(u) for u in bug["upstream"]))
    if bug.get("prs"):
        refs.append("pull requests " + ", ".join(_pr(p) for p in bug["prs"]))
    if bug.get("files"):
        refs.append("files " + ", ".join(file_link(f) for f in bug["files"]))
    if refs:
        out += ["See: " + "; ".join(refs) + ".", ""]
    out += [f"Found by {md(bug['found_by'])}.", ""]
    for c in bug["checked"]:
        against = ", ".join(f"{k} {v}" for k, v in c["against"].items())
        note = f": {md(c['note'])}" if c.get("note") else ""
        out.append(f"- Checked {c['checked_at']} against {against}{note}")
    return rewrite_links("\n".join(out) + "\n", bug["_path"], "ledgers")


def _pr(p: Any) -> str:
    if isinstance(p, int):
        return f"[#{p}]({REPO}/pull/{p})"
    return url_link(str(p)) if str(p).startswith("http") else md(str(p))


# -- the characterization -------------------------------------------------------


def load_facts(root: Path) -> dict[str, dict]:
    """Every engine's facts (`engines/<engine>/facts/*.json`), by id."""
    docs = [_load(p) for p in sorted((root / "engines").glob("*/facts/*.json"))]
    return {d["id"]: d for d in sorted(docs, key=lambda d: (d["engine"], d["area"], d["id"]))}


def field(term: str, text: str) -> str:
    """A term and its text, as an item of a Pandoc definition list."""
    return f"{term}\n:   " + text.replace("\n", "\n    ") + "\n"


def fact_entry(fact: dict, bugs: Mapping[str, dict], engines: Mapping[str, str]) -> str:
    """A fact's detail: its chips, verdict and text, its fields as a definition list, and its
    provenance folded."""
    out = [f"### {fact['id']}: {md(fact['title'])} {{#{fact['id']}}}", ""]
    meta = [
        chip(fact["status"]),
        evidence_chip(fact["evidence"]),
        tag(f"{PROJECTS.get(fact['engine'], fact['engine'])} {fact['engine_version']}"),
        tag(fact["area"]),
    ]
    out += ["::: {.lg-meta}", " ".join(meta), ":::", ""]
    out += [f"Verdict: {md(fact['verdict'])}", ""]
    out += [md(p) + "\n" for p in _paragraphs(fact["description"])]
    fields = []
    if fact.get("reference"):
        fields.append(field("Reference", md(fact["reference"])))
    if fact.get("options"):
        fields.append(field("Options", ", ".join(f"`{o}`" for o in fact["options"])))
    if fact.get("rows"):
        rows = [
            " ".join(f"`{r[k]}`" for k in ("group", "option") if k in r)
            + f" ({', '.join(r['types'])}"
            + (f"; evidence {r['evidence']}" if r.get("evidence") else "")
            + ")"
            for r in fact["rows"]
        ]
        fields.append(field("Choice rows", "; ".join(rows)))
    if fact.get("constructs"):
        fields.append(field("Constructs", ", ".join(f"`{c}`" for c in fact["constructs"])))
    if fact.get("settings"):
        fields.append(field("Settings", f"`{json.dumps(fact['settings'], sort_keys=True)}`"))
    refs = []
    if cited := [b for b in bugs.values() if fact["id"] in b.get("facts", [])]:
        refs.append("upstream ledger " + ", ".join(bug_link(b["id"], bugs) for b in cited))
    if fact.get("ledger_entries"):
        refs.append(f"about {fact['ledger_entries']} entries of the replay ledger")
    if fact.get("issues"):
        refs.append("issues " + issue_links(fact["issues"]))
    if fact.get("prs"):
        refs.append("pull requests " + ", ".join(_pr(p) for p in fact["prs"]))
    for key, word in (("supersedes", "supersedes"), ("superseded_by", "superseded by")):
        if fact.get(key):
            ids = fact[key] if isinstance(fact[key], list) else [fact[key]]
            refs.append(word + " " + ", ".join(fact_link(f, engines) for f in ids))
    if refs:
        fields.append(field("See", "; ".join(refs)))
    if fields:
        out += ["::: {.lg-fields}", "\n".join(fields), ":::", ""]
    out += ['<details class="lg-prov">', "<summary>Provenance</summary>", ""]
    for p in fact["provenance"]:
        line = f"- {p['checked_at']}, {p['method']}, by {md(str(p['checked_by']))}"
        if p.get("notes"):
            line += f": {md(p['notes'])}"
        out.append(line)
        for e in p.get("evidence") or []:
            out.append(f"    - {_evidence(e)}")
    out += ["", "</details>", ""]
    return rewrite_links("\n".join(out) + "\n", fact["_path"], "ledgers")


def _evidence(e: dict) -> str:
    parts = []
    if e.get("sql"):
        parts.append(f"`{e['sql']}`" if "`" not in e["sql"] else md(e["sql"]))
    if "observed" in e:
        observed = e["observed"] if isinstance(e["observed"], str) else json.dumps(e["observed"])
        parts.append(f"gives `{observed}`" if "`" not in observed else md(observed))
    if e.get("probe"):
        parts.append(f"probe `{e['probe']}`")
    if e.get("file"):
        parts.append(f"in {file_link(e['file'])}")
    if e.get("test"):
        parts.append(f"test `{e['test']}`")
    if e.get("url"):
        parts.append(url_link(e["url"]))
    if e.get("note"):
        parts.append(md(e["note"]))
    return " ".join(parts) if parts else md(json.dumps(e))


def facts_page(
    title: str,
    current: str,
    facts: list[dict],
    bugs: Mapping[str, dict],
    engines: Mapping[str, str],
    areas: list[dict],
) -> str:
    """A facts page: its counts, an overview table per area (the first `FIRST` rows, the rest a
    button away), then each fact's detail. On a wide window an id opens its fact beside the
    tables."""
    order = [a["id"] for a in areas]
    several = len({f["engine"] for f in facts}) > 1
    groups = [
        (engine, area, [f for f in facts if f["engine"] == engine and f["area"] == area])
        for engine in sorted({f["engine"] for f in facts})
        for area in sorted(
            {f["area"] for f in facts if f["engine"] == engine}, key=lambda a: _index(order, a)
        )
    ]

    def name(engine: str, area: str) -> str:
        return f"{PROJECTS.get(engine, engine)}: {area}" if several else area

    def anchor(engine: str, area: str) -> str:
        return f"overview-{engine}-{area}" if several else f"overview-{area}"

    chips = "".join(
        f'<a class="lg-pill" href="#{anchor(e, a)}">{esc(name(e, a))} '
        f'<span class="lg-n">{len(fs)}</span></a>'
        for e, a, fs in groups
    )
    tables = "\n".join(_overview(name(e, a), anchor(e, a), fs) for e, a, fs in groups)
    out = [
        ledger_front(title, f"{len(facts)} facts: what the engine does, with provenance", current),
        "Each fact records what the engine does at a pinned version, what the portable "
        "semantics does, and the checks behind it, from "
        f"[`engines/<engine>/facts/`]({TREE}/engines) "
        f"([the format]({BLOB}/engines/fact.schema.json)). "
        "Evidence runs from `docs` to `source`, `engine_test`, `probe`, `fuzz` and `proof`. "
        "The tables list each area's facts; each id leads to its fact.",
        "",
        "```{=html}",
        headline([f["status"] for f in facts], "facts"),
        '<div class="lg" data-lg-facts>',
        f'<nav class="lg-chips" aria-label="Areas"><span class="lg-label">Area</span>{chips}</nav>',
        f'<div class="lg-split"><div>\n{tables}\n</div>',
        '<div class="lg-panel" role="complementary" hidden tabindex="-1"></div></div></div>',
        "```",
        "",
    ]
    for engine, area, mine in groups:
        out += [f"## {name(engine, area)}", ""]
        out += [fact_entry(f, bugs, engines) for f in mine]
    return "\n".join(out)


#: The rows a facts page's area table shows before its "All N facts" button.
FIRST = 6


def _overview(name: str, anchor: str, facts: list[dict]) -> str:
    rows = "\n".join(
        f'<tr><th scope="row"><a class="lg-id" href="#{f["id"]}">{esc(f["id"])}</a></th>'
        f"<td>{esc(plain(f['title'], 999))}</td><td>{chip(f['status'])}</td>"
        f"<td>{evidence_chip(f['evidence'])}</td></tr>"
        for f in facts
    )
    count = f"{len(facts)} fact{'s' if len(facts) != 1 else ''}"
    return (
        f'<section class="lg-area" data-first="{FIRST}" aria-labelledby="{anchor}">'
        f'<h2 id="{anchor}">{esc(name)} <span class="lg-sub">· {count}</span></h2>'
        '<div class="lg-wrap"><table class="lg-table"><thead><tr><th scope="col">Id</th>'
        '<th scope="col">Fact</th><th scope="col">Status</th><th scope="col">Evidence</th>'
        f"</tr></thead><tbody>\n{rows}\n</tbody></table></div>"
        f'<p class="lg-more" hidden><button type="button" aria-expanded="false">'
        f"All {count} in {esc(name)}</button></p></section>"
    )


def _index(order: list[str], item: str) -> int:
    return order.index(item) if item in order else len(order)


def coverage_page(areas: list[dict], facts: list[dict]) -> str:
    """The checklist per engine: a card per engine with its items settled, then a matrix per
    area, item by engine, each cell the strongest evidence with its facts folded."""
    engines = sorted({f["engine"] for f in facts}, key=lambda e: _index(list(PROJECTS), e))
    by_engine: dict[str, dict[str, list[dict]]] = {e: {} for e in engines}
    for f in facts:
        if f.get("superseded_by"):
            continue
        for item in f.get("options", []):
            by_engine[f["engine"]].setdefault(item, []).append(f)
    items = [i for a in areas for i in a["items"]]
    cards = []
    for e in engines:
        settled = sum(1 for i in items if by_engine[e].get(i["id"]))
        n = sum(1 for f in facts if f["engine"] == e)
        label = f"{settled} of {len(items)} items settled"
        cards.append(
            f'<li class="lg-card"><div class="lg-card-head"><b>{PROJECTS.get(e, e)}</b>'
            f'<span class="lg-sub">{n} facts</span></div>'
            f'<div class="lg-bar" role="img" aria-label="{PROJECTS.get(e, e)}: {label}">'
            f'<span class="lg-g-settled" style="width: {100 * settled / len(items):.2f}%">'
            f'</span></div><span class="lg-card-count"><b>{settled}</b> of {len(items)} items '
            "settled</span></li>"
        )
    used = {
        max((f["evidence"] for f in fs), key=lambda v: _index(EVIDENCE, v))
        for e in engines
        for fs in by_engine[e].values()
    }
    legend = "".join(
        f"<li>{evidence_chip(v)} {EVIDENCE_MEANS[v]}</li>" for v in reversed(EVIDENCE) if v in used
    )
    legend += f"<li>{evidence_chip('missing')} no fact yet</li>"
    tabs = "".join(
        f'<button type="button" class="lg-pill" data-area="area-{a["id"]}">{esc(a["id"])} '
        f'<span class="lg-n">{len(a["items"])}</span></button>'
        for a in areas
    )
    engine_ids = {f["id"]: f["engine"] for f in facts}
    sections = []
    for a in areas:
        heads = "".join(f'<th scope="col">{PROJECTS.get(e, e)}</th>' for e in engines)
        rows = []
        for i in a["items"]:
            cells = []
            for e in engines:
                fs = by_engine[e].get(i["id"], [])
                head = f'<span class="lg-cell-head">{PROJECTS.get(e, e)}</span>'
                if not fs:
                    cells.append(f'<td class="lg-cell">{head}{evidence_chip("missing")}</td>')
                    continue
                best = max((f["evidence"] for f in fs), key=lambda v: _index(EVIDENCE, v))
                strongest = sorted(fs, key=lambda f: -_index(EVIDENCE, f["evidence"]))
                links = "".join(
                    f'<li><a href="{page_id(engine_ids[f["id"]])}.html#{f["id"]}">'
                    f"{esc(f['id'])}</a></li>"
                    for f in strongest
                )
                kinds = _counts([f["evidence"] for f in strongest])
                split = ", ".join(f"{n} {v.replace('_', ' ')}" for v, n in kinds.items())
                count = f"{len(fs)} fact{'s' if len(fs) != 1 else ''}"
                cells.append(
                    f'<td class="lg-cell">{head}<details><summary>{evidence_chip(best)} '
                    f'<span class="lg-sub">{count}</span></summary><p class="lg-sub">{split}</p>'
                    f"<ul>{links}</ul></details></td>"
                )
            rows.append(
                f'<tr><th scope="row" class="lg-cell-first"><code>{esc(i["id"])}</code></th>'
                f'<td class="lg-cell-wide">{inline_html(i.get("question", ""))}</td>'
                + "".join(cells)
                + "</tr>"
            )
        body = "\n".join(rows)
        count = f"{len(a['items'])} item{'s' if len(a['items']) != 1 else ''}"
        sections.append(
            f'<section class="lg-cov-area" id="area-{a["id"]}">'
            f'<h2>{esc(a["id"])} <span class="lg-sub">· {count}</span></h2>'
            '<div class="lg-wrap"><table class="lg-table">'
            f'<thead><tr><th scope="col">Item</th><th scope="col">Question</th>{heads}</tr>'
            f"</thead><tbody>\n{body}\n</tbody></table></div></section>"
        )
    out = [
        ledger_front(
            "Coverage", "The characterization checklist, item by item, per engine", "coverage"
        ),
        "The checklist of [`engines/areas.json`]"
        f"({BLOB}/engines/areas.json): for each item, the facts that settle it on "
        "each engine and the strongest evidence among them, or `missing`. "
        "`python -m sverify_dev.facts --coverage <engine>` prints the same.",
        "",
        "```{=html}",
        '<div class="lg lg-cov" data-lg-coverage>',
        f'<ul class="lg-cards">{"".join(cards)}</ul>',
        f'<ul class="lg-cov-legend" aria-label="Evidence">{legend}</ul>',
        f'<div class="lg-areatabs" hidden>{tabs}</div>',
        *sections,
        "</div>",
        "```",
        "",
    ]
    return "\n".join(out)


# -- the index with its filter ----------------------------------------------------


def index_page(bugs: Mapping[str, dict], facts: Mapping[str, dict]) -> str:
    gaps = [b for b in bugs.values() if b.get("kind") == "spec-gap"]
    real = [b for b in bugs.values() if b.get("kind") != "spec-gap"]
    counts = {e: sum(1 for f in facts.values() if f["engine"] == e) for e, _ in FACT_PAGES}
    other = len(facts) - sum(counts.values())
    statuses = [b["status"] for b in bugs.values()] + [f["status"] for f in facts.values()]
    out = [
        ledger_front(
            "Ledgers", "What sverify knows about each engine, and what it found upstream", "index"
        ),
        "Sverify keeps two ledgers, both JSON documents in the repository with their "
        "provenance. The site renders them at build time, so the site's search finds an "
        "entry by its id, engine, function, option or text, and the table below filters them.",
        "",
        f"- [Upstream bugs](upstream-bugs.md): {len(real)} bugs found in SQLGlot, the engines, "
        "Ibis, delta-rs and Substrait's tooling, each with a reproduction and how sverify "
        f"handles it ([`docs/upstream/`]({TREE}/docs/upstream)).",
        f"- [Spec gaps](spec-gaps.md): {len(gaps)} behaviours Substrait's extension YAMLs "
        "leave unspecified though Substrait could express them.",
        f"- [DuckDB facts](duckdb-facts.md) ({counts['duckdb']}), "
        f"[Polars facts](polars-facts.md) ({counts['polars']}) and "
        f"[Spark facts](spark-facts.md) ({counts['spark']}): each engine's "
        "characterization, a diff against the portable semantics, one fact per finding; "
        f"[other engines](other-facts.md) ({other}).",
        "- [Coverage](coverage.md): the characterization checklist per engine, with the "
        "strongest evidence for each item.",
        "- [Realizability](realizability.md): how a plan verified under the portable semantics "
        "runs on DuckDB, Polars and Spark, option by option.",
        "",
        "## All entries",
        "",
        entries_table(bugs, facts, headline(statuses, "entries")),
        "",
    ]
    return "\n".join(out)


#: The index table's longest summary, in characters; a longer one keeps its whole text in the
#: cell's `title`.
SUMMARY_MAX = 320


def plain(text: str | list[str], n: int = SUMMARY_MAX) -> str:
    """One line of plain text: the first sentence of `text`, without Markdown
    (links keep their text, code spans their content), at most `n`
    characters."""
    first = _first_sentence(text)
    if len(first) <= n:
        return first
    return first[: n - 2].rsplit(" ", 1)[0] + " …"


def _first_sentence(text: str | list[str]) -> str:
    text = " ".join(_paragraphs(text) if not isinstance(text, str) else [text])
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<(https?://[^>]*)>", r"\1", text)
    text = " ".join(text.replace("`", "").split())
    return re.split(r"(?<=\.)\s", text, maxsplit=1)[0]


def _summary(text: str, options: list[str]) -> str:
    """A row's summary cell: its first sentence (its whole text in `title` when cut), then its
    options as chips."""
    whole = _first_sentence(text)
    short = plain(text)
    title = f' title="{esc(whole)}"' if short != whole else ""
    opts = "".join(f'<span class="lg-opt">{esc(o)}</span>' for o in options)
    return (
        f'<td class="lg-cell-wide"><div class="lg-summary"><span{title}>{esc(short)}</span>'
        + (f'<div class="lg-opts">{opts}</div>' if opts else "")
        + "</div></td>"
    )


def _two(top: str, below: str, sort: str) -> str:
    return (
        f'<td data-sort="{esc(sort)}"><div class="lg-two"><span>{esc(top)}</span>'
        f"<span>{esc(below)}</span></div></td>"
    )


def _facet(name: str, label: str, values: Mapping[str, int], words: Mapping[str, str]) -> str:
    buttons = "".join(
        f'<button type="button" class="lg-pill" data-facet="{name}" data-value="{esc(v)}" '
        f'aria-pressed="false">'
        + (f'<span class="lg-dot lg-dot-{v}"></span>' if name == "status" else "")
        + f'{esc(words.get(v, v))} <span class="lg-n">{n}</span></button>'
        for v, n in values.items()
    )
    return f'<fieldset class="lg-facet"><legend>{label}</legend>{buttons}</fieldset>'


def _select(name: str, label: str, every: str, values: Mapping[str, int]) -> str:
    options = "".join(
        f'<option value="{esc(v)}">{esc(v)} · {n}</option>' for v, n in values.items()
    )
    return (
        f'<label>{label} <select data-facet="{name}"><option value="">{every}</option>'
        f"{options}</select></label>"
    )


def _counts(values: list[str]) -> dict[str, int]:
    """Each value with its count, the most frequent first."""
    seen: dict[str, int] = {}
    for v in values:
        if v:
            seen[v] = seen.get(v, 0) + 1
    return dict(sorted(seen.items(), key=lambda kv: (-kv[1], kv[0])))


#: Each kind of entry: its value in a row's `data-kind` and its word.
KINDS = {"bug": "Bug", "spec-gap": "Spec gap", "fact": "Fact"}
_GROUP_ORDER = {g: str(i) for i, g in enumerate(GROUPS)}


def entries_table(bugs: Mapping[str, dict], facts: Mapping[str, dict], counts: str) -> str:
    """Every ledger entry, one row each, as HTML, with the controls `ledgers.js` works: a text
    filter, facets, sortable columns and pages of 50 rows. The cells are plain text, so no
    entry's Markdown can break the table, and without the script the table shows every row."""
    rows = []
    for b in bugs.values():
        kind = "spec-gap" if b.get("kind") == "spec-gap" else "bug"
        page = "spec-gaps" if kind == "spec-gap" else "upstream-bugs"
        rows.append(
            {
                "href": f"{page}.html#{b['id']}",
                "id": b["id"],
                "kind": kind,
                "area": "",
                "project": PROJECTS.get(b["project"], b["project"]),
                "version": b["version"],
                "status": b["status"],
                "evidence": "repro" if b.get("repro") else "",
                "summary": b["summary"],
                "options": [],
            }
        )
    for f in facts.values():
        rows.append(
            {
                "href": f"{page_id(f['engine'])}.html#{f['id']}",
                "id": f["id"],
                "kind": "fact",
                "area": f["area"],
                "project": PROJECTS.get(f["engine"], f["engine"]),
                "version": f["engine_version"],
                "status": f["status"],
                "evidence": f["evidence"],
                "summary": f"{_first_sentence(f['title'])}: {_first_sentence(f['verdict'])}",
                "options": f.get("options", [])
                + sorted({r["group"] for r in f.get("rows", []) if "group" in r}),
            }
        )
    trs = []
    for r in rows:
        word, group = STATUS[r["status"]]
        ev = evidence_chip(r["evidence"]) if r["evidence"] else ""
        trs.append(
            f'<tr data-kind="{r["kind"]}" data-project="{esc(r["project"])}" '
            f'data-area="{esc(r["area"])}" data-status="{group}">'
            f'<th scope="row" class="lg-cell-first"><a class="lg-id" href="{r["href"]}">'
            f"{esc(r['id'])}</a></th>"
            + _two(KINDS[r["kind"]], r["area"], f"{r['kind']} {r['area']}")
            + _two(r["project"], r["version"], f"{r['project']} {r['version']}")
            + f'<td data-sort="{_GROUP_ORDER[group]} {esc(word)}">{chip(r["status"])}</td>'
            + f'<td data-sort="{esc(r["evidence"])}">{ev}</td>'
            + _summary(r["summary"], r["options"])
            + "</tr>"
        )
    status_counts = _counts([STATUS[r["status"]][1] for r in rows])
    filters = (
        '<div class="lg-filters" hidden role="search" aria-label="Filter the entries">'
        '<div class="lg-row"><label class="lg-search"><span class="visually-hidden">'
        "Filter by id, engine, function, option or text</span>"
        '<input type="search" placeholder="Filter by id, engine, function, option or text">'
        "</label>"
        + _select("project", "Project", "All projects", _counts([r["project"] for r in rows]))
        + _select("area", "Area", "All areas", _counts([r["area"] for r in rows]))
        + '</div><div class="lg-row">'
        + _facet("kind", "Kind", _counts([r["kind"] for r in rows]), KINDS)
        + _facet(
            "status",
            "Status",
            {g: status_counts[g] for g in GROUPS if g in status_counts},
            {g: w.capitalize() for g, w in GROUPS.items()},
        )
        + "</div></div>"
    )
    head = "".join(
        f'<th scope="col">{h}</th>'
        for h in ("Id", "Kind · area", "Project", "Status", "Evidence", "Summary")
    )
    return "\n".join(
        [
            "```{=html}",
            counts,
            '<div class="lg" data-lg-entries>',
            filters,
            f'<p class="lg-status-line"><output aria-live="polite">{len(rows)} entries</output>'
            "</p>",
            '<div class="lg-wrap"><table id="ledger-entries" class="lg-table">',
            f"<thead><tr>{head}</tr></thead><tbody>",
            *trs,
            "</tbody></table></div>",
            '<nav class="lg-pages" hidden aria-label="Pages"><span>50 per page</span><ul></ul>'
            "</nav>",
            "</div>",
            "```",
        ]
    )


# -- the pages of docs/ ---------------------------------------------------------

#: The pages of `docs/` the site renders, by section (a directory of the site,
#: `sections:` in `great-docs.yml`), in order: the reference (what a plan
#: means, what 1.x keeps) and the design (how and why). The pages for
#: contributors (the decision log, the proof map, the coverage targets, the
#: layers) stay off the site; links to them go to GitHub. `docs/README.md` maps
#: every page to its kind.
DOC_SECTIONS: dict[str, list[tuple[str, str, str]]] = {
    "ci": [
        (
            "docs/action-check.md",
            "Check action",
            "Run sverify check in GitHub Actions, and see its findings on the pull request",
        ),
        (
            "docs/image.md",
            "Container image",
            "Build a container image with sverify, DuckDB, Delta Lake and Iceberg",
        ),
        (
            "docs/action-pipelines.md",
            "Template actions",
            "The two GitHub Actions that the pipelines template uses",
        ),
    ],
    "engines": [
        ("docs/engine-duckdb.md", "DuckDB", "Run proved plans on DuckDB, sverify's table store"),
        (
            "docs/engine-polars.md",
            "Polars",
            "Run proved plans on Polars's streaming engine",
        ),
        (
            "docs/engine-spark.md",
            "Spark",
            "Run proved plans on Spark 4.3, or write them as Spark SQL",
        ),
        (
            "docs/engine-snowflake.md",
            "Snowflake",
            "Write proved plans as Snowflake SQL, and run them in your account",
        ),
    ],
    "semantics": [
        (
            "docs/core-and-profiles.md",
            "Core and profiles",
            "How sverify describes every engine in one core, and what a profile picks from it",
        ),
        (
            "docs/portable-semantics.md",
            "Portable semantics",
            "What a Substrait plan computes under sverify's portable semantics",
        ),
        (
            "docs/stability.md",
            "Stability in 1.x",
            "Which formats, proofs, APIs and engines 1.x keeps",
        ),
        ("docs/upgrading.md", "Upgrading", "How to change your code for each breaking change"),
    ],
    "design": [
        (
            "docs/what-sverify-proves.md",
            "What sverify proves",
            "What sverify proves, and how, on one page",
        ),
        (
            "docs/verifying.md",
            "Verifying: the two paths",
            "Verify a plan under the portable semantics or under an engine's own",
        ),
        (
            "docs/report.md",
            "The Report and the trust path",
            "What a report tells you, and what each claim rests on",
        ),
        (
            "docs/rejections.md",
            "The raise set",
            "Where the portable semantics raises an error, and the precondition that prevents it",
        ),
        (
            "docs/engines.md",
            "Engines and installs",
            "Choose an engine and install it",
        ),
        (
            "docs/how-it-works.md",
            "How it works",
            "How the checker, incremental views and the engines work",
        ),
        (
            "docs/proved-theorems.md",
            "Proved theorems",
            "Which theorems back each guarantee",
        ),
        (
            "docs/engine-profiles.md",
            "Engine profiles",
            "What each engine computes, and how sverify makes up for the differences",
        ),
        (
            "docs/float-bounds.md",
            "Float error bounds",
            "How far a sum of doubles can be off, and how sverify proves the bound",
        ),
        (
            "docs/optimizations.md",
            "Proved optimizations",
            "Which optimizations sverify proves, and when a run uses them",
        ),
        (
            "docs/nested-values.md",
            "Nested values",
            "How sverify models lists, structs and lambdas",
        ),
        (
            "docs/trusted-base.md",
            "The trusted base",
            "What a result rests on that no proof checks",
        ),
        (
            "docs/comparison.md",
            "Next to other checks",
            "Sverify beside dbt tests, Great Expectations, Soda, pandera and data contracts",
        ),
        ("docs/prior-work.md", "Prior work", "The work sverify builds on, and related tools"),
        (
            "docs/how-this-is-built.md",
            "How this project is built",
            "Who writes and checks sverify, and how to disagree",
        ),
        (
            "docs/build-an-engine-plugin.md",
            "Build an engine plugin",
            "Give sverify an engine from a package of your own",
        ),
    ],
    "dbt": [
        (
            "docs/how-to-dbt.md",
            "Checking a dbt project",
            "Prove a dbt project's tests and contracts before its models run",
        ),
        (
            "docs/dbt-reference.md",
            "What sverify-dbt reads",
            "Which adapters, dbt tests and materializations sverify-dbt reads",
        ),
        (
            "docs/dbt-measurements.md",
            "Measurements",
            "How many tests sverify-dbt proves in public dbt projects",
        ),
    ],
}


def how_to_pages(root: Path = ROOT) -> list[tuple[str, str, str]]:
    """The how-to pages, after Getting started in its section: `docs/tasks.md`, the index
    of the how-to pages, then each page its table lists, under the table's name and task,
    but for those another section has (`how-to-dbt.md`, in dbt's)."""
    text = (root / "docs" / "tasks.md").read_text(encoding="utf-8")
    elsewhere = {path for pages in DOC_SECTIONS.values() for path, _, _ in pages}
    rows = re.findall(r"^\| \[([^]]+)\]\(([a-z-]+\.md)\) \| (.+) \|$", text, re.M)
    pages = [("docs/tasks.md", "How to", "One page per task, and the setup their examples share")]
    for title, name, task in rows:
        if f"docs/{name}" not in elsewhere:
            pages.append((f"docs/{name}", title, task))
    return pages


DOC_SECTIONS = {"examples": how_to_pages(), **DOC_SECTIONS}

#: The old URLs of pages that moved, relative to their section, so that links to
#: them keep working: GitHub Pages has no server redirects, so Quarto writes a
#: page at each that redirects to the new one (`aliases:` in its front matter).
MOVED: dict[str, list[str]] = {
    "docs/portable-semantics.md": ["reference-semantics.html"],
    "docs/core-and-profiles.md": ["../design/core-and-profiles.html"],
}


def site_names() -> dict[str, tuple[str, str]]:
    """Each file of the repository the site renders: its section (`""` for the landing
    page) and page name."""
    names = {
        "docs/landing.md": ("", "index"),
        "docs/getting-started.md": ("examples", "examples"),
        "docs/realizability.md": ("ledgers", "realizability"),
    }
    for section, pages in DOC_SECTIONS.items():
        for path, _, _ in pages:
            names[path] = (section, Path(path).stem)
    return names


def relative(names: Mapping[str, tuple[str, str]], section: str) -> dict[str, str]:
    """The links from a page of `section` to the site's pages: `name.md` in the
    same section, `../other/name.md` in another, `other/name.md` from the landing
    page; Quarto turns them into the pages' URLs."""
    up = "../" if section else ""

    def link(there: str, name: str) -> str:
        if there == section:
            return f"{name}.md"
        return f"{up}{there}/{name}.md" if there else f"{up}{name}.md"

    return {path: link(there, name) for path, (there, name) in names.items()}


@functools.cache
def _links(section: str) -> dict[str, str]:
    """`relative(site_names(), section)`, once per section: `rewrite_links` runs for
    every ledger entry."""
    return relative(site_names(), section)


# -- writing ----------------------------------------------------------------------


#: The landing page's example: a transform and the verdict it gets, which
#: `tests/test_docs_pages.py` checks against the checker.
EXAMPLE = ROOT / "docs" / "landing_example.py"


def example(path: Path = EXAMPLE) -> tuple[str, str]:
    """The example's transform, its decorator included, and its `VERDICT`, read
    from `path` without importing it (the docs build has no checker)."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    lines = source.splitlines()
    transform = next(n for n in tree.body if isinstance(n, ast.FunctionDef))
    start = min((d.lineno for d in transform.decorator_list), default=transform.lineno)
    code = "\n".join(lines[start - 1 : transform.end_lineno])
    verdict = next(
        ast.literal_eval(n.value)
        for n in tree.body
        if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "VERDICT"
    )
    assert isinstance(verdict, str), path
    return code, verdict


def _verdict_html(verdict: str) -> tuple[str, str, str]:
    """The verdict as three pieces of HTML: what the requires say of the input,
    what the checker derived about the output, and the postconditions."""
    requires, known, ensures = [], [], []
    lines = verdict.splitlines()
    head, rest = lines[0], lines[1:]
    in_known = False
    for line in rest:
        e = html.escape(line.strip())
        if line.startswith("requires "):
            requires.append(e.split(": ", 1)[1])
        elif line == "known about the output:":
            in_known = True
        elif in_known and line.startswith("  "):
            known.append(f"<span>{e}</span>")
        elif line.startswith("ensures "):
            in_known = False
            proved = line.endswith(": proved")
            label, _, reason = e.partition(": ")
            mark = "proved" if proved else "open"
            if proved:
                reason = '<span class="svl-proved">proved</span>'

            ensures.append(
                f'<div class="svl-post svl-post-{mark}"><span class="svl-dot"></span>'
                f"<span>{label}: {reason}</span></div>"
            )
        elif line.startswith("  counterexample: "):
            given, _, gives = e.removeprefix("counterexample: ").partition(" gives ")
            ensures.append(
                '<div class="svl-counter"><span class="svl-counter-label">Counterexample</span>'
                f"<span>{given}</span><span>gives {gives}</span></div>"
            )
        elif line.startswith("  "):
            ensures.append(f'<div class="svl-note">{e}</div>')
        else:
            in_known = False
    head_html = f'<div class="svl-head">{html.escape(head)}</div>'
    return " · ".join(requires), "".join(known), head_html + "".join(ensures)


#: The landing page's copy and layout: Quarto Markdown with the placeholders
#: `landing` fills.
LANDING = ROOT / "docs" / "landing.md"
_FILL = re.compile(r"<!-- sverify:([a-z]+) -->")


def _raw(fragment: str) -> str:
    return f"```{{=html}}\n{fragment}\n```"


def landing(bugs: int, facts: int) -> str:
    """The site's landing page: `docs/landing.md` with its placeholders filled
    (the example's contract and verdict, and the ledgers' counts `bugs` and
    `facts`), and its links kept within the site (`rewrite_links`): the ledgers
    for the upstream bugs' folder."""
    code, verdict = example()
    requires, known, ensures = _verdict_html(verdict)
    fills = {
        "contract": f"```python\n{code}\n```",
        "requires": _raw(f"<small>{requires}</small>"),
        "known": _raw(f'<div class="svl-known">{known}</div>'),
        "verdict": _raw(f'<div class="svl-verdict">{ensures}</div>'),
        "bugs": str(bugs),
        "facts": str(facts),
    }
    text = _FILL.sub(lambda m: fills[m.group(1)], LANDING.read_text(encoding="utf-8"))
    return rewrite_links(text, LANDING, "", {"docs/upstream/bugs": "ledgers/"})


def write(out: Path, root: Path = ROOT) -> None:
    bugs = load_bugs(root)
    facts = load_facts(root)
    areas = json.loads((root / "engines/areas.json").read_text())["areas"]
    engines = {f["id"]: f["engine"] for f in facts.values()}

    ledgers = out / "ledgers"
    examples = out / "examples"
    for d in (ledgers, examples, *(out / s for s in DOC_SECTIONS)):
        shutil.rmtree(d, ignore_errors=True)
        d.mkdir(parents=True)
    (out / "index.md").write_text(landing(len(bugs), len(facts)), encoding="utf-8")

    (ledgers / "index.qmd").write_text(index_page(bugs, facts))
    real = [b for b in bugs.values() if b.get("kind") != "spec-gap"]
    gaps = [b for b in bugs.values() if b.get("kind") == "spec-gap"]
    (ledgers / "01-upstream-bugs.md").write_text(
        ledger_front(
            "Upstream bugs",
            f"{len(real)} bugs found upstream, with how sverify handles each",
            "upstream-bugs",
            full=False,
        )
        + "Bugs and surprising behaviours sverify found in the projects it builds on, from "
        f"[`docs/upstream/bugs/`]({TREE}/docs/upstream/bugs) "
        f"([the format]({BLOB}/docs/upstream/bug.schema.json), "
        f"[the prefixes]({BLOB}/docs/upstream/README.md)).\n\n" + bugs_by_project(real, engines)
    )
    (ledgers / "02-spec-gaps.md").write_text(
        ledger_front(
            "Spec gaps",
            f"{len(gaps)} behaviours Substrait could express and leaves open",
            "spec-gaps",
            full=False,
        )
        + "Behaviour Substrait's extension YAMLs leave unspecified, though Substrait could "
        "express it with an option, an option's value or a default, where engines differ "
        f"([core-semantics.md]({BLOB}/docs/core-semantics.md)).\n\n"
        + bugs_by_project(gaps, engines)
    )
    n = 3
    for engine, page in FACT_PAGES:
        mine = [f for f in facts.values() if f["engine"] == engine]
        (ledgers / f"{n:02d}-{page}.md").write_text(
            facts_page(f"{PROJECTS[engine]} facts", page, mine, bugs, engines, areas)
        )
        n += 1
    others = [f for f in facts.values() if f["engine"] not in dict(FACT_PAGES)]
    (ledgers / f"{n:02d}-{OTHER_FACTS}.md").write_text(
        facts_page("Other engines' facts", OTHER_FACTS, others, bugs, engines, areas)
    )
    (ledgers / f"{n + 1:02d}-coverage.md").write_text(coverage_page(areas, list(facts.values())))
    source = root / "docs/realizability.md"
    text = rewrite_links(page_text(source), source, "ledgers")
    (ledgers / f"{n + 2:02d}-realizability.md").write_text(
        ledger_front(
            "Realizability",
            "How a plan verified under the portable semantics runs on each engine",
            "realizability",
            full=False,
        )
        + text
    )

    source = root / "docs/getting-started.md"
    text = rewrite_links(page_text(source), source, "examples")
    (examples / "00-examples.md").write_text(
        front("Getting started", "From the install to a proved plan, in ten steps", True) + text
    )

    packages = out / "packages"
    shutil.rmtree(packages, ignore_errors=True)
    packages.mkdir(parents=True)
    for n, (dist, src, modules, description) in enumerate(PACKAGES, start=1):
        (packages / f"{n:02d}-{dist}.md").write_text(
            package_page(dist, src, modules, description, root)
        )

    for section, pages in DOC_SECTIONS.items():
        for n, (path, title, description) in enumerate(pages, start=1):
            source = root / path
            text = expand_action_tables(page_text(source), root)
            text = rewrite_links(text, source, section)
            name = Path(path).stem
            (out / section / f"{n:02d}-{name}.md").write_text(
                front(title, description, True, aliases=MOVED.get(path, ())) + text
            )


# -- the packages' API reference ------------------------------------------------

#: The published packages besides `sverify` (whose reference Great Docs builds
#: from `great-docs.yml`): the distribution, its source directory and the
#: modules whose `__all__` is its public API. `tests/test_package_api.py`
#: checks every name has an entry on these pages.
PACKAGES: list[tuple[str, str, list[str], str]] = [
    ("sverify-dbt", "dbt/src", ["sverify_dbt"], "Check a dbt project's tests and contracts"),
    (
        "sverify-duckdb",
        "engines/duckdb/src",
        ["sverify_duckdb", "sverify_duckdb.dialect"],
        "DuckDB as an engine: its plugin, settings and SQL dialect",
    ),
    (
        "sverify-polars",
        "engines/polars/src",
        ["sverify_polars", "sverify_polars.engine"],
        "Polars as an engine: its plugin, settings and the error a fired check raises",
    ),
    (
        "sverify-spark",
        "engines/spark/src",
        ["sverify_spark", "sverify_spark.dialect"],
        "Spark as an engine: its plugin, settings and SQL dialect",
    ),
    (
        "sverify-snowflake",
        "engines/snowflake/src",
        ["sverify_snowflake", "sverify_snowflake.dialect"],
        "Snowflake as an engine: its plugin, manifest and SQL dialect",
    ),
]


def _comment_doc(obj: Any) -> str:
    """The `#:` comment lines above a module-level assignment of the name, as
    text (the first one, where a `try` assigns it again)."""
    try:
        lines = Path(str(obj.filepath)).read_text(encoding="utf-8").splitlines()
    except (OSError, TypeError):
        return ""
    start = next((i for i, x in enumerate(lines) if re.match(rf"{obj.name}\b\s*[:=]", x)), None)
    if start is None:
        return ""
    out: list[str] = []
    i = start - 1
    while i >= 0 and lines[i].startswith("#:"):
        out.insert(0, lines[i][2:].strip())
        i -= 1
    return " ".join(out)


def _signature(obj: Any) -> str:
    """`name(params) -> return` of a function, from griffe's parameters."""
    parts = []
    for p in obj.parameters:
        text = (
            p.name
            if p.kind is None or p.kind.value not in ("var-positional", "var-keyword")
            else (("*" if p.kind.value == "var-positional" else "**") + p.name)
        )
        if p.annotation is not None:
            text += f": {p.annotation}"
        if p.default is not None:
            text += f" = {p.default}"
        parts.append(text)
    ret = f" -> {obj.returns}" if getattr(obj, "returns", None) is not None else ""
    return f"{obj.name}({', '.join(parts)}){ret}"


def _doc(obj: Any) -> str:
    """A docstring as Markdown: its text sections, then its `Args:`,
    `Returns:`, `Raises:` and `Attributes:` as lists."""
    if obj.docstring is None:
        return ""
    out: list[str] = []
    for sec in obj.docstring.parse("google"):
        kind = sec.kind.value
        if kind == "text":
            out.append(md(sec.value))
        elif kind in ("parameters", "attributes"):
            title = "Arguments" if kind == "parameters" else "Attributes"
            rows = [f"- `{i.name}`: {' '.join(md(i.description).split())}" for i in sec.value]
            out.append(f"{title}:\n\n" + "\n".join(rows))
        elif kind == "returns":
            rows = [f"- {' '.join(md(i.description).split())}" for i in sec.value]
            out.append("Returns:\n\n" + "\n".join(rows))
        elif kind == "raises":
            rows = [f"- `{i.annotation}`: {' '.join(md(i.description).split())}" for i in sec.value]
            out.append("Raises:\n\n" + "\n".join(rows))
    return "\n\n".join(out)


def _entry(name: str, obj: Any, level: str) -> str:
    """One public name: a heading, its signature and its documentation."""
    with contextlib.suppress(Exception):  # an alias to a module outside the search path
        obj = obj.final_target
    kind = obj.kind.value
    if kind == "function":
        sig = _signature(obj)
    elif kind == "class":
        init = obj.members.get("__init__")
        sig = f"class {name}" + (f"({', '.join(str(b) for b in obj.bases)})" if obj.bases else "")
        if init is not None and init.kind.value == "function" and not obj.labels & {"dataclass"}:
            sig = "class " + _signature(init).replace("__init__(self, ", f"{name}(").replace(
                "__init__(self)", f"{name}()"
            )
    else:
        ann = f": {obj.annotation}" if getattr(obj, "annotation", None) is not None else ""
        sig = f"{name}{ann}"
    text = _doc(obj) or md(_comment_doc(obj))
    out = [f"{level} `{name}` {{#{name}}}\n", f"```python\n{sig}\n```\n"]
    if text:
        out.append(text + "\n")
    if kind == "class":
        for m_name, m in obj.members.items():
            if m_name.startswith("_") or m.docstring is None and not _comment_doc(m):
                continue
            if m.kind.value not in ("function", "attribute"):
                continue
            msig = _signature(m) if m.kind.value == "function" else m_name
            mdoc = _doc(m) or md(_comment_doc(m))
            out.append(f"{level}# `{name}.{m_name}`\n\n```python\n{msig}\n```\n\n{mdoc}\n")
    return "\n".join(out)


def package_page(dist: str, src: str, modules: list[str], description: str, root: Path) -> str:
    """The API reference of one package: each name of the `__all__` of its
    modules, with its signature and docstring."""
    import griffe

    top = modules[0]
    pkg = griffe.load(top, search_paths=[str(root / src)])
    out = [front(dist, description)]
    for module in modules:
        mod = pkg
        for part in module.split(".")[1:]:
            mod = mod[part]
        out.append(md(mod.docstring.value if mod.docstring else "") + "\n")
        if len(modules) > 1:
            out.insert(len(out) - 1, f"## `{module}`\n")
        level = "###" if len(modules) > 1 else "##"
        for name in mod.exports or []:
            name = name if isinstance(name, str) else name.name
            out.append(_entry(name, mod[name], level))
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, default=ROOT / "python")
    args = parser.parse_args()
    write(args.out)
    print(f"wrote index.md, {'/, '.join(DOC_SECTIONS)}/ and ledgers/ under {args.out}")


if __name__ == "__main__":
    main()
