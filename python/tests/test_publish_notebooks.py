"""The notebooks as `scripts/release/publish_notebooks.py` writes them for the
`published` branch: they install the release from PyPI, not the checkout."""

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "python" / "scripts" / "release" / "publish_notebooks.py"
NOTEBOOKS = ROOT / "docs" / "notebooks"

#: The Wheels workflow runs these tests against the installed wheel, with only
#: `python/tests` copied out: there the notebooks and the script are not here.
pytestmark = pytest.mark.skipif(
    not (SCRIPT.is_file() and NOTEBOOKS.is_dir()), reason="the repository is not here"
)


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("publish_notebooks", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["publish_notebooks"] = module
    spec.loader.exec_module(module)
    return module


def test_every_notebook_installs_the_release(script, tmp_path):
    written = script.publish("0.2.0", NOTEBOOKS, tmp_path)
    assert len(written) == len(list(NOTEBOOKS.glob("[0-9]*.py")))
    for nb in written:
        meta = script.header(nb.read_text())
        assert "uv" not in meta.get("tool", {}), nb.name
        deps = [d for d in meta["dependencies"] if d.startswith("sverify")]
        assert deps, nb.name
        assert all(d.endswith("==0.2.0") for d in deps), (nb.name, deps)
        assert "](../" not in nb.read_text(), nb.name
        assert "/main/" not in nb.read_text(), nb.name
    assert (tmp_path / "README.md").read_text().startswith("# Published notebooks")


def test_extras_are_kept_and_only_the_header_changes(script):
    nb = """# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "marimo",
#     "sverify[delta,polars]",
# ]
#
# [tool.uv.sources]
# sverify = { path = "../../python", editable = true }
# ///

"sverify"  # not the header
mo.md("[catalogue](../../catalogue/INDEX.md), [chapter 5](05_keys.py)")
mo.md("[the guide](../how-to-nodes.md)")
"""
    assert (
        script.rewrite(nb, "0.2.0")
        == f"""# /// script
# requires-python = ">=3.12"
# dependencies = [
#     "marimo",
#     "sverify[delta,polars]==0.2.0",
# ]
# ///

"sverify"  # not the header
mo.md("[catalogue]({script.REPO}/blob/v0.2.0/catalogue/INDEX.md), [chapter 5](05_keys.py)")
mo.md("[the guide]({script.REPO}/blob/v0.2.0/docs/how-to-nodes.md)")
"""
    )


def test_other_sources_are_kept(script):
    nb = """# /// script
# dependencies = ["sverify", "other"]
#
# [tool.uv.sources]
# sverify = { path = "../../python", editable = true }
# other = { git = "https://example.com/other" }
# ///
"""
    with pytest.raises(ValueError, match="one sverify dependency"):
        script.rewrite(nb, "0.2.0")  # inline lists are not rewritten
    nb = nb.replace('["sverify", "other"]', '[\n#     "sverify",\n#     "other",\n# ]')
    meta = script.header(script.rewrite(nb, "0.2.0"))
    assert meta["dependencies"] == ["sverify==0.2.0", "other"]
    assert meta["tool"]["uv"]["sources"] == {"other": {"git": "https://example.com/other"}}


def test_sverify_dbt_is_pinned_with_sverify(script):
    nb = """# /// script
# dependencies = [
#     "dbt-duckdb",
#     "sverify[duckdb]",
#     "sverify-dbt",
# ]
#
# [tool.uv.sources]
# sverify = { path = "../../python", editable = true }
# sverify-dbt = { path = "../../dbt", editable = true }
# ///
"""
    assert script.header(script.rewrite(nb, "0.2.0"))["dependencies"] == [
        "dbt-duckdb",
        "sverify[duckdb]==0.2.0",
        "sverify-dbt==0.2.0",
    ]


def test_links_to_main_point_at_the_release(script):
    nb = f"""# /// script
# dependencies = [
#     "sverify",
# ]
# ///

mo.md("[guide]({script.REPO}/blob/main/docs/tasks.md), [tour]({script.REPO}/tree/main/notebooks)")
"""
    assert script.rewrite(nb, "0.7.0").endswith(
        f'mo.md("[guide]({script.REPO}/blob/v0.7.0/docs/tasks.md),'
        f' [tour]({script.REPO}/tree/v0.7.0/notebooks)")\n'
    )


def test_wheels_of_one_distribution_at_two_versions_are_both_seen(script, tmp_path):
    """Two wheel folders holding one distribution at different versions are a
    conflict, not a last-one-wins."""
    spec = importlib.util.spec_from_file_location(
        "notebooks_from_wheels", SCRIPT.with_name("notebooks_from_wheels.py")
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    (a / "sverify-1.0.0-py3-none-any.whl").touch()
    (b / "sverify-1.0.1-py3-none-any.whl").touch()
    assert module.wheels([a, b]) == {"sverify": {"1.0.0", "1.0.1"}}
