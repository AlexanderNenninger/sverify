"""`scripts/release/pin_readme_links.py` pins the PyPI pages' links to a release's tag
and unpins them for main; the pages link only to files that exist (#3715)."""

import importlib.util
import re
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

from _repo import needs_repo

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "python" / "scripts" / "release" / "pin_readme_links.py"

pytestmark = needs_repo


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("pin_readme_links", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["pin_readme_links"] = module
    spec.loader.exec_module(module)
    return module


def _on_main(text: str) -> str:
    """A release branch carries the READMEs pinned to its tag: main's form."""
    return re.sub(r"/(blob|tree)/v[0-9][^/]*/", r"/\1/main/", text)


def test_pin_and_unpin_round_trip(script):
    text = _on_main((ROOT / "python" / "README.md").read_text(encoding="utf-8"))
    assert "blob/main/" in text
    pinned = script.pin(text, "0.9.0")
    assert "blob/main/" not in pinned and "tree/main/" not in pinned
    assert "blob/v0.9.0/docs/" in pinned
    assert script.pin(pinned, "0.9.0", unpin=True) == text


def test_a_patch_release_moves_the_earlier_tags_links(script):
    repo = script.REPO
    text = f"[a]({repo}/blob/main/d.md) [b]({repo}/tree/v0.11.0/dbt)"
    patched = script.pin(script.pin(text, "0.11.0"), "0.11.1")
    assert patched == f"[a]({repo}/blob/v0.11.1/d.md) [b]({repo}/tree/v0.11.1/dbt)"
    assert script.pin(patched, "0.11.1", unpin=True) == (
        f"[a]({repo}/blob/main/d.md) [b]({repo}/tree/main/dbt)"
    )


def test_other_links_stay(script):
    repo = script.REPO
    text = f"[a](https://example.org/blob/main/x) [b]({repo}/issues/1) [c]({repo}/blob/main/d.md)"
    assert script.pin(text, "1.0.0") == (
        f"[a](https://example.org/blob/main/x) [b]({repo}/issues/1) [c]({repo}/blob/v1.0.0/d.md)"
    )


def test_the_script_pins_every_package_readme(script):
    """The packages the Wheels workflow publishes are sverify, sverify-dbt
    and the engines of `publish-engines`; each one's `readme` is pinned.
    An engine package no workflow publishes yet (Fabric, Snowflake) isn't."""
    wheels = yaml.safe_load((ROOT / ".github/workflows/wheels.yml").read_text(encoding="utf-8"))
    engines = wheels["jobs"]["publish-engines"]["strategy"]["matrix"]["engine"]
    declared = set()
    for manifest in (ROOT / "python", ROOT / "dbt", *(ROOT / "engines" / e for e in engines)):
        path = manifest / "pyproject.toml"
        readme = tomllib.loads(path.read_text(encoding="utf-8"))["project"]["readme"]
        declared.add(manifest / readme)
    assert declared == set(script.READMES)


# A markdown link's target, `](target)`.
_TARGET = re.compile(r"\]\(\s*([^)\s]+)")


PAGES = ["python", "dbt", "engines/duckdb", "engines/polars", "engines/spark"]


@pytest.mark.parametrize("readme", PAGES)
def test_a_pypi_page_has_no_relative_link(readme):
    """PyPI resolves a relative link against pypi.org, where it 404s."""
    text = (ROOT / readme / "README.md").read_text(encoding="utf-8")
    relative = [t for t in _TARGET.findall(text) if not re.match(r"(https?:|mailto:|#)", t)]
    assert relative == []


def test_every_main_link_names_a_file_that_exists(script):
    """The READMEs' and the tour's links into this repository on main."""
    link = re.compile(re.escape(script.REPO) + r"/(?:blob|tree)/main/([^)\s\"'#>`]+)")
    files = [*script.READMES, *sorted((ROOT / "docs" / "notebooks").glob("*.py"))]
    missing = [
        (f.relative_to(ROOT).as_posix(), path)
        for f in files
        for path in link.findall(_on_main(f.read_text(encoding="utf-8")))
        if not (ROOT / path.rstrip(".,;")).exists()
    ]
    assert missing == []


def test_the_published_packages_share_their_classifiers():
    """sverify, sverify-dbt and the engine packages go out together: one set
    of Python versions and platforms on every PyPI page."""
    classifiers = {
        page: tomllib.loads((ROOT / page / "pyproject.toml").read_text(encoding="utf-8"))[
            "project"
        ].get("classifiers")
        for page in PAGES
    }
    assert classifiers["python"]
    assert all(c == classifiers["python"] for c in classifiers.values()), classifiers
