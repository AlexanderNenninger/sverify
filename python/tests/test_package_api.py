"""The packages besides `sverify` document their public API on the site
(`scripts/ci/docs_pages.py`, `PACKAGES`): every name in the `__all__` of a
package's modules has a docstring (a class or function), a `#:` comment or a
mention in its module's docstring (any other value), and an entry with text
on the package's reference page. A new public name without one fails here."""

import importlib
import importlib.util
import inspect
import re
import runpy
import sys
from pathlib import Path

import pytest

from _repo import ROOT, needs_repo

SCRIPT = ROOT / "python" / "scripts" / "ci" / "docs_pages.py"


def _docs_pages():
    spec = importlib.util.spec_from_file_location("docs_pages", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["docs_pages"] = module
    spec.loader.exec_module(module)
    return module


def _packages():
    return _docs_pages().PACKAGES if SCRIPT.is_file() else []


MODULES = [(dist, m) for dist, _, modules, _ in _packages() for m in modules]


def _commented(module, name: str) -> bool:
    """Whether a `#:` comment sits above the module-level assignment of `name`."""
    lines = Path(inspect.getsourcefile(module) or "").read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        if re.match(rf"{re.escape(name)}\b\s*[:=]", line):
            return i > 0 and lines[i - 1].startswith("#:")
    return False


def _documented(module, name: str) -> bool:
    obj = getattr(module, name)
    if inspect.isclass(obj) or inspect.isfunction(obj):
        return bool(obj.__doc__)
    return f"`{name}`" in (module.__doc__ or "") or _commented(module, name)


@needs_repo
def test_every_released_package_has_a_page():
    """A package left out of the list has no reference on the site (#6104)."""
    script = ROOT / "python" / "scripts" / "release" / "check_inventory.py"
    released = runpy.run_path(str(script))["PACKAGES"].values()
    names = {name.replace("_", "-") for name, _, _ in released}
    assert {dist for dist, *_ in _packages()} == names - {"sverify"}


@pytest.mark.parametrize(("dist", "name"), MODULES)
def test_every_public_name_is_documented(dist, name):
    module = pytest.importorskip(name)
    assert module.__doc__, f"{name} has no docstring"
    assert hasattr(module, "__all__"), f"{name} has no __all__"
    assert len(set(module.__all__)) == len(module.__all__)
    missing = [n for n in module.__all__ if not _documented(module, n)]
    assert not missing, f"{name}: undocumented public names {missing}"


@needs_repo
@pytest.mark.parametrize(("dist", "name"), MODULES)
def test_every_public_name_has_an_entry_with_text(dist, name):
    pytest.importorskip("griffe")
    module = pytest.importorskip(name)
    pages = _docs_pages()
    row = next(p for p in pages.PACKAGES if p[0] == dist)
    page = pages.package_page(row[0], row[1], row[2], row[3], ROOT)
    for n in module.__all__:
        m = re.search(
            rf"^#{{2,3}} `{re.escape(n)}` \{{#[^}}]+\}}\n+```python\n.*?\n```\n+(.*?)(?=^#|\Z)",
            page,
            re.M | re.S,
        )
        assert m, f"{dist}: no entry for {n}"
        assert m.group(1).strip(), f"{dist}: the entry of {n} has no text"
