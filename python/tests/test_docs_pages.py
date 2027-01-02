"""The docs site's generated pages (`scripts/ci/docs_pages.py`, run by `poe docs-build`):
every ledger entry has its anchor, and every link between entries resolves."""

import html
import importlib.util
import json
import posixpath
import re
import sys
from pathlib import Path

import pytest


def _facts():
    """`sverify_dev.facts`, which needs jsonschema: the repository's tests
    import it where they use it (the wheel's tests skip those)."""
    from sverify_dev import facts

    return facts


ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "python" / "scripts" / "ci" / "docs_pages.py"

#: The Wheels workflow runs these tests against the installed wheel, with only
#: `python/tests` copied out: there the ledgers and the script are not here.
pytestmark = pytest.mark.skipif(not SCRIPT.is_file(), reason="the repository is not here")


@pytest.fixture(scope="module")
def pages(tmp_path_factory):
    spec = importlib.util.spec_from_file_location("docs_pages", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["docs_pages"] = module
    spec.loader.exec_module(module)
    out = tmp_path_factory.mktemp("site")
    module.write(out)
    return {p.relative_to(out).as_posix(): p.read_text() for p in out.rglob("*.*")}


def _ids(pattern: str) -> set[str]:
    return {json.loads(p.read_text())["id"] for p in ROOT.glob(pattern)}


def _page(name: str) -> str:
    """A section page's name on the site: Great Docs drops the number."""
    return re.sub(r"^\d+-", "", name)


def test_landing_page_shows_the_example_and_the_ledgers_counts(pages):
    """The landing page is `docs/landing.md` with the example's transform and
    verdict, counterexample included, and the ledgers' counts filled in."""
    module = sys.modules["docs_pages"]
    index = pages["index.md"]
    code, _ = module.example()
    assert f"```python\n{code}\n```" in index
    assert "orders(id, customer, amount) = [(0, &#x27;&#x27;, 11)]" in index
    bugs = len(list(ROOT.glob("docs/upstream/bugs/*.json")))
    facts = len(_facts().load())
    assert f"{bugs} upstream bugs and spec gaps, and {facts}\nengine facts" in index
    assert not module._FILL.search(index)
    assert "Substrait" not in index and "Lean" not in index


def test_landing_page_links_resolve(pages):
    """Each link of the landing page to another page names one the site has."""
    have = {f"{Path(k).parent}/{_page(Path(k).stem)}.md" for k in pages} | {"ledgers/"}
    for target in re.findall(r"\]\(([^)#\s]+)", pages["index.md"]):
        if not re.match(r"^[a-z]+:", target):
            assert target in have, target


def test_landing_dbt_card_runs_the_readmes_commands():
    """The landing page's dbt card runs the commands sverify-dbt's README gives, so the
    selector it excludes is one `sverify-dbt check --selectors` wrote (#3724)."""
    landing = (ROOT / "docs" / "landing.md").read_text(encoding="utf-8")
    card = landing.split("### dbt", 1)[1].split("```bash\n", 1)[1].split("```", 1)[0]
    readme = (ROOT / "dbt" / "README.md").read_text(encoding="utf-8")
    lines = [" ".join(line.split()) for line in readme.replace("\\\n", "").splitlines()]
    commands = [" ".join(c.split()) for c in card.replace("\\\n", "").splitlines()]
    assert set(commands) <= set(lines), commands
    # The check that writes the selector comes right before the build that excludes it.
    build = lines.index(commands[-1])
    assert lines[build - 1] == commands[-2]


#: The pages a reader works from, whose headings don't start with "The".
READER_PAGES = [
    *(ROOT / name for name in ("README.md", "python/README.md", "dbt/README.md")),
    *(ROOT / "docs" / name for name in ("landing.md", "getting-started.md", "action-check.md")),
    *sorted((ROOT / "docs").glob("how-to-*.md")),
    *(
        ROOT / "docs" / f"engine-{engine}.md"
        for engine in ("duckdb", "polars", "spark", "snowflake")
    ),
]

#: A label that names a thing ("The contract") or turns its verb into a noun
#: ("Using the command line"). "Bring" is an imperative.
_NO_ACTION = re.compile(r"(?:The|An?|(?!Bring\s)[A-Z][a-z]+ing)\s")


def _headings(text: str) -> list[str]:
    """A page's headings, without the comments of its code blocks."""
    prose = re.sub(r"(?ms)^```.*?^```", "", text)
    return re.findall(r"(?m)^#{1,6} (.+)$", prose)


def test_reader_pages_headings_do_not_start_with_the():
    wrong = [
        f"{page.relative_to(ROOT)}: {heading}"
        for page in READER_PAGES
        for heading in _headings(page.read_text(encoding="utf-8"))
        if heading.startswith("The ")
    ]
    assert not wrong, wrong


def test_labels_say_what_the_reader_does():
    """The landing page's headings, steps and links, and the tutorial's steps
    (`.claude/skills/write-docs/reference/voice.md`, "Headings")."""
    landing = (ROOT / "docs" / "landing.md").read_text(encoding="utf-8")
    labels = _headings(landing)
    steps = re.findall(r"(?m)^\[\d\]\{\.svl-step\} (.+)$", landing)
    links = re.findall(r"\[([^]]+)\]\([^)]*\)\{\.svl-[^}]*\}", landing)
    tutorial = re.findall(
        r"(?m)^## \d+\. (.+)$", (ROOT / "docs" / "getting-started.md").read_text(encoding="utf-8")
    )
    assert steps and links and tutorial
    wrong = [label for label in labels + steps + links + tutorial if _NO_ACTION.match(label)]
    assert not wrong, wrong


#: The site's address, as the READMEs (PyPI's pages) link it.
SITE = "https://alexandernenninger.github.io/sverify/"


def test_readme_links_to_the_site_resolve(pages):
    """Each link of a README to a page of the site names one the build writes, after
    Great Docs drops the number (#3725); the API reference and the skills page come
    from Great Docs itself."""
    have = {f"{Path(k).parent}/{_page(Path(k).stem)}".removeprefix("./") for k in pages}
    have |= {str(Path(k).parent) for k in pages}
    readmes = [ROOT / "README.md", *ROOT.glob("*/README.md"), *ROOT.glob("engines/*/README.md")]
    for readme in readmes:
        for path in re.findall(re.escape(SITE) + r"([^)#\s]*)", readme.read_text()):
            path = path.removesuffix(".html").rstrip("/")
            if path and not path.startswith(("reference", "skills")):
                assert path in have, (readme.relative_to(ROOT).as_posix(), path)


def test_landing_example_gets_its_verdict():
    """The verdict the landing page shows is the checker's: applying the example
    refuses it, and its report reads `VERDICT`."""
    sv = pytest.importorskip("sverify")
    path = ROOT / "docs" / "landing_example.py"
    spec = importlib.util.spec_from_file_location("landing_example", path)
    assert spec is not None and spec.loader is not None
    example = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(example)
    with pytest.raises(sv.errors.VerificationError):
        example.orders.pipe(example.big_orders)
    assert example.big_orders.report.details() == example.VERDICT


def test_the_site_links_its_own_pages(pages):
    """A link to a page the site renders, or to the site's address, stays in the
    version of the site it is built into (#3346): the README's links to the how-to
    pages land on the site's pages."""
    index = pages["index.md"]
    assert "](examples/how-to-install.md)" in index
    assert "](examples/examples.md)" in index
    for name, text in pages.items():
        assert "](https://alexandernenninger.github.io/" not in text, name
        assert not re.search(r"/blob/main/docs/(how-to-[a-z-]+|tasks)\.md", text), name


def test_schema_links_stay_absolute(pages):
    """A schema's address on the site is its id, the same in every version."""
    module = sys.modules["docs_pages"]
    link = f"[schema]({module.SITE}schemas/report.json)"
    assert module.rewrite_links(link, module.ROOT / "docs" / "x.md", "design") == link


def test_github_links_name_the_release(pages, monkeypatch):
    """On a tag's build the links to GitHub name the release's tag, so a reader of
    a release's site sees that release's files (#3346); `main` on any other build."""
    module = sys.modules["docs_pages"]
    version = module.tomllib.loads((ROOT / "python" / "pyproject.toml").read_text())
    monkeypatch.setenv("GITHUB_REF_TYPE", "tag")
    assert module.ref() == f"v{version['project']['version']}"
    monkeypatch.setenv("GITHUB_REF_TYPE", "branch")
    assert module.ref() == "main"


def test_the_how_to_pages_follow_getting_started(pages):
    """The how-to pages follow Getting started in its section: `docs/tasks.md` and
    each page its table lists, but for those another section has; every how-to
    page of `docs/` is on the site."""
    module = sys.modules["docs_pages"]
    on_site = {p for entries in module.DOC_SECTIONS.values() for p, _, _ in entries}
    how_to = {p.relative_to(ROOT).as_posix() for p in ROOT.glob("docs/how-to-*.md")}
    assert how_to | {"docs/tasks.md"} <= on_site
    assert module.DOC_SECTIONS["examples"][0][0] == "docs/tasks.md"


def test_every_entry_has_an_anchor(pages):
    text = "\n".join(pages.values())
    anchors = set(re.findall(r"\{#([A-Za-z0-9_.-]+)\}", text))
    assert _ids("docs/upstream/bugs/*.json") <= anchors
    assert {f["id"] for f in _facts().load().values()} <= anchors


def test_links_between_pages_resolve(pages):
    names = {_page(Path(k).name): v for k, v in pages.items() if k.startswith("ledgers/")}
    for name, text in names.items():
        for page, anchor in re.findall(r"\]\(([a-z-]+\.md)#([A-Za-z0-9_.-]+)\)", text):
            assert page in names, (name, page)
            assert f"{{#{anchor}}}" in names[page], (name, page, anchor)


def test_links_between_sections_resolve(pages):
    """A link from one page to another the site has names a page that is there:
    `name.md` in its own section, `../section/name.md` in another, `section/name.md`
    from the landing page."""
    have = {(Path(k).parent / _page(Path(k).name)).as_posix() for k in pages}
    for key, text in pages.items():
        section = Path(key).parent.as_posix()
        for target in re.findall(r"\]\(((?:\.\./)?(?:[a-z-]+/)?[a-z-]+\.md)(?:#[^)]*)?\)", text):
            assert posixpath.normpath(f"{section}/{target}") in have, (key, target)


def test_no_relative_links_to_the_repository(pages):
    """Links to other files of the repository point at GitHub: the site has
    only these pages, and the pages Great Docs writes (`skills.html`, `reference/`)."""
    for name, text in pages.items():
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if re.match(r"^[a-z]+:|^#|^<", target):
                continue
            page = r"((\.\./)?([a-z-]+/)?[a-z-]+\.(md|html)|(\.\./)?[a-z-]+/)(#|$)"
            assert re.match(page, target), (name, target)


def test_the_docs_pages_are_on_the_site(pages):
    """Each page of `DOC_SECTIONS` is rendered with GitHub's anchors, so the
    links of `docs/` (`decisions.md#d13-choosing-the-route`) land."""
    module = sys.modules["docs_pages"]
    for section, entries in module.DOC_SECTIONS.items():
        for n, (path, title, _) in enumerate(entries, start=1):
            page = pages[f"{section}/{n:02d}-{Path(path).stem}.md"]
            assert page.startswith(f'---\ntitle: "{title}"'), path
            assert "from: markdown+gfm_auto_identifiers" in page, path


def test_the_map_lists_every_page_once():
    """`docs/README.md` maps every page of `docs/` and every notebook to its
    kind, once (#751)."""
    text = (ROOT / "docs" / "README.md").read_text()
    targets = re.findall(r"\]\(([^)#\s]+)", text)
    pages = sorted(ROOT.glob("docs/*.md")) + sorted(ROOT.glob("docs/notebooks/0*.py"))
    for page in pages:
        if page.name == "README.md":
            continue
        link = page.relative_to(ROOT / "docs").as_posix()
        rows = [
            line for line in text.splitlines() if line.startswith("| [") and f"]({link})" in line
        ]
        assert len(rows) == 1, (link, len(rows))
    for target in targets:
        if not re.match(r"^[a-z]+:", target):
            assert (ROOT / "docs" / target).resolve().exists(), target


def test_the_map_names_each_page_s_site_section(pages):
    """`docs/README.md`'s Site column names the section `docs_pages.py` builds
    each page into, by its title in `great-docs.yml`, and is empty for a page the
    site leaves out (#3385)."""
    module = sys.modules["docs_pages"]
    config = (ROOT / "python" / "great-docs.yml").read_text(encoding="utf-8")
    sections = re.findall(r"^  - title: (.+)\n    dir: (\S+)$", config, re.M)
    titles = {folder: title for title, folder in sections} | {"": "landing page"}
    site = module.site_names()
    checked = 0
    for line in (ROOT / "docs" / "README.md").read_text(encoding="utf-8").splitlines():
        row = re.match(r"^\| \[[^\]]+\]\(([a-z0-9-]+\.md)\) \|.*\| ([^|]*) \|$", line)
        if row:
            page, cell = f"docs/{row[1]}", row[2].strip()
            expected = titles[site[page][0]] if page in site else ""
            assert cell == expected, (page, cell, expected)
            checked += 1
    assert checked > 40, checked


def test_no_page_shows_a_note_to_the_test_runner(pages):
    """`# skip: reason` is for `test_readme.py`; the code after it stays."""
    assert not [name for name, text in pages.items() if "# skip:" in text]
    [snowflake] = [text for name, text in pages.items() if "engine-snowflake" in name]
    assert "```bash\npip install 'sverify[snowflake]'" in snowflake


def test_the_examples_page_is_getting_started(pages):
    page = pages["examples/00-examples.md"]
    assert page.startswith('---\ntitle: "Getting started"')
    assert "## 8. Check a plan under Substrait's semantics" in page


def test_the_index_has_one_row_per_entry(pages):
    """The index's table is HTML with a plain summary per entry, so no entry's
    Markdown (an unbalanced backtick, a `|`) can break it. A summary is its
    entry's first sentence; one cut short keeps its whole text in `title`."""
    module = sys.modules["docs_pages"]
    index = pages["ledgers/index.qmd"]
    rows = re.findall(r'^<tr data-kind=.*?<a class="lg-id" href="[^"]+#([^"]+)">', index, re.M)
    ids = _ids("docs/upstream/bugs/*.json") | {f["id"] for f in _facts().load().values()}
    assert sorted(rows) == sorted(ids)
    for cell in re.findall(r"<span(?: title=\"[^\"]*\")?>([^<]*)</span><", index):
        assert len(html.unescape(cell)) <= module.SUMMARY_MAX, cell
        assert "`" not in cell, cell
    for whole, shown in re.findall(r'<span title="([^"]*)">([^<]*)</span>', index):
        assert shown.endswith(" …") and whole.startswith(shown[:-2]), (whole, shown)


def test_the_status_scale_has_every_status(pages):
    """`STATUS` places each status the bug and fact schemas allow on the scale
    the ledger pages share, and nothing else."""
    module = sys.modules["docs_pages"]
    enums = set()
    for schema in ("docs/upstream/bug.schema.json", "engines/fact.schema.json"):
        enums |= set(json.loads((ROOT / schema).read_text())["properties"]["status"]["enum"])
    assert set(module.STATUS) == enums
    assert {group for _, group in module.STATUS.values()} == set(module.GROUPS)


def test_every_project_has_its_name(pages):
    """Each engine and upstream project is named by `PROJECTS`, so the pages
    spell it one way ("Fabric", never "fabric")."""
    module = sys.modules["docs_pages"]
    projects = {
        json.loads(p.read_text())["project"] for p in ROOT.glob("docs/upstream/bugs/*.json")
    }
    engines = {f["engine"] for f in _facts().load().values()}
    assert projects | engines <= set(module.PROJECTS)


def test_html_links_resolve(pages):
    """The links of the pages' HTML (the index's rows, the facts' tables, the
    coverage matrix) land on an anchor of a ledger page."""
    names = {_page(Path(k).name): v for k, v in pages.items() if k.startswith("ledgers/")}

    def anchors(text: str) -> set[str]:
        return {a or b for a, b in re.findall(r'\{#([A-Za-z0-9_.-]+)\}|id="([^"]+)"', text)}

    have = {Path(name).stem: anchors(text) for name, text in names.items()}
    for name, text in names.items():
        for page, anchor in re.findall(r'href="([a-z-]+)\.html#([^"]+)"', text):
            assert anchor in have[page], (name, page, anchor)
        for anchor in re.findall(r'href="#([^"]+)"', text):
            assert anchor in have[Path(name).stem], (name, anchor)


def test_pipe_tables_are_well_formed(pages):
    """Every row of a Markdown table has its header's columns and balanced
    code spans."""
    for name, text in pages.items():
        width = None
        for line in text.splitlines():
            if not line.startswith("|"):
                width = None
                continue
            cells = re.split(r"(?<!\\)\|", line.strip())[1:-1]
            width = width or len(cells)
            assert len(cells) == width, (name, line[:120])
            assert all(c.count("`") % 2 == 0 for c in cells), (name, line[:120])


#: The actions the site documents: each one's inputs and outputs come from its `action.yml`.
ACTIONS = [
    "distribution/github-action/action.yml",
    "docs/templates/pipelines/.github/actions/setup/action.yml",
    "docs/templates/pipelines/.github/actions/store/action.yml",
]


@pytest.mark.parametrize("path", ACTIONS)
def test_every_action_input_and_output_is_on_the_site(pages, path):
    import yaml

    action = yaml.safe_load((ROOT / path).read_text(encoding="utf-8"))
    for kind in ("inputs", "outputs"):
        if not action.get(kind):
            continue
        marker = f"<!-- action-{kind}: {path} -->"
        assert any(marker in p.read_text(encoding="utf-8") for p in ROOT.glob("docs/*.md")), marker
        for name in action[kind]:
            assert any(f"| `{name}` |" in text for text in pages.values()), (kind, name)


def test_a_link_to_a_pages_title_lands_on_the_page(pages):
    """`strip_title` removes a copied page's `# ` heading, so a link to its anchor
    points at the page (#5282)."""
    module = sys.modules["docs_pages"]
    source = ROOT / "docs/how-to-dbt.md"
    text = (
        "[a](how-to-contracts.md#contracts) [b](how-to-quarantine.md#bad-rows-quarantine-and-hold)"
    )
    out = module.rewrite_links(text, source, "how-to")
    assert "#" not in out, out
    kept = module.rewrite_links("[c](how-to-contracts.md#some-section)", source, "how-to")
    assert "#some-section" in kept, kept
