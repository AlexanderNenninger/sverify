"""`scripts/ci/docs_navbar.py` groups the docs site's navbar into menus (#3319)."""

import importlib.util
import sys

import pytest

from _repo import ROOT, needs_repo

SCRIPT = ROOT / "python" / "scripts" / "ci" / "docs_navbar.py"

pytestmark = needs_repo


@pytest.fixture(scope="module")
def nav():
    spec = importlib.util.spec_from_file_location("docs_navbar", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["docs_navbar"] = module
    spec.loader.exec_module(module)
    return module


def _links(*texts):
    return [{"text": t, "href": f"{t.lower().replace(' ', '-')}/index.qmd"} for t in texts]


def _name(entry):
    """A menu entry's name, without the line under it."""
    return entry["text"].split("<span", 1)[0]


def _shape(left):
    return [(i["text"], [_name(m) for m in i["menu"]]) if "menu" in i else i["text"] for i in left]


def test_main_navbar_has_six_entries(nav, tmp_path):
    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "how-to-openlineage.qmd").write_text("", encoding="utf-8")
    left = _links(
        "Getting started", "Engines", "CI and containers", "Semantics", "Design", "dbt",
        "Ledgers", "Reference", "Changelog",
    )  # fmt: skip
    grouped = nav.group(left, tmp_path)
    assert _shape(grouped) == [
        "Get started",
        "Engines",
        ("Integrations", ["dbt", "CI and containers", "OpenLineage"]),
        ("Concepts", ["Semantics", "Design", "Ledgers"]),
        "Reference",
        "Changelog",
    ]
    assert grouped[2]["menu"][2]["href"] == "examples/how-to-openlineage.qmd"
    assert grouped[3]["menu"][0] == {**left[3], "text": nav.label("Semantics")}


def test_every_menu_entry_has_its_line(nav, tmp_path):
    (tmp_path / "examples").mkdir()
    (tmp_path / "examples" / "how-to-openlineage.qmd").write_text("", encoding="utf-8")
    left = _links(
        "Semantics", "Design", "dbt", "CI and containers", "Ledgers", "Reference", "Packages",
    )  # fmt: skip
    entries = [m for i in nav.group(left, tmp_path) if "menu" in i for m in i["menu"]]
    assert {_name(m) for m in entries} == set(nav.ABOUT)
    for m in entries:
        assert m["text"] == f'{_name(m)}<span class="nav-about">{nav.ABOUT[_name(m)]}</span>'


def test_packages_join_the_reference(nav, tmp_path):
    left = _links("Getting started", "Reference", "Packages", "Changelog")
    grouped = nav.group(left, tmp_path)
    assert _shape(grouped) == ["Get started", ("Reference", ["API", "Packages"]), "Changelog"]
    assert grouped[1]["menu"][0]["href"] == left[1]["href"]


def test_a_menu_of_one_stays_a_link(nav, tmp_path):
    left = _links("dbt", "Reference")
    assert nav.group(left, tmp_path) == left


def test_a_release_gets_the_menus_it_can_fill(nav, tmp_path):
    left = _links("Getting started", "Semantics", "Design", "Ledgers", "Reference", "Changelog")
    assert _shape(nav.group(left, tmp_path)) == [
        "Get started",
        ("Concepts", ["Semantics", "Design", "Ledgers"]),
        "Reference",
        "Changelog",
    ]


def test_main_rewrites_quarto_yml(nav, tmp_path):
    yaml12 = pytest.importorskip("yaml12")
    config = {
        "project": {"type": "website"},
        "website": {"navbar": {"left": _links("Design", "Ledgers")}},
    }
    yaml12.write_yaml(config, str(tmp_path / "_quarto.yml"))
    nav.main(tmp_path)
    left = yaml12.read_yaml(str(tmp_path / "_quarto.yml"))["website"]["navbar"]["left"]
    assert _shape(left) == [("Concepts", ["Design", "Ledgers"])]
