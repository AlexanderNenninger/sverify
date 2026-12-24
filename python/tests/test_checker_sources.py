"""The development warning for a checker built from other Lean sources than
the checkout's (`_checker._check_sources`, #3843)."""

import shutil
import stat
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from _repo import needs_repo
from sverify import _checker, engine

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("git") is None,
    reason="a fake checker is a /bin/sh script, and the check reads git",
)
check = _checker._check_sources.__wrapped__


def blob(path: Path) -> str:
    return subprocess.run(
        ["git", "hash-object", str(path)], capture_output=True, text=True, check=True
    ).stdout.strip()


@pytest.fixture
def checkout(tmp_path: Path) -> Path:
    """A repository with two Lean sources."""
    root = tmp_path / "repo"
    (root / "core").mkdir(parents=True)
    (root / "Main.lean").write_text("def main := 0\n")
    (root / "core" / "A.lean").write_text("def a := 1\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    return root


def checker(tmp_path: Path, sources: str, code: int = 0) -> str:
    """A checker whose `--sources` prints `sources` and exits with `code`."""
    path = tmp_path / "substrait-check"
    path.write_text(f"#!/bin/sh\nprintf '%s' '{sources}'\nexit {code}\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def built_from(root: Path) -> str:
    return "".join(f"{blob(root / f)} {f}\n" for f in ("Main.lean", "core/A.lean"))


def test_a_checker_built_from_the_checkouts_sources_says_nothing(checkout, tmp_path):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        check(checker(tmp_path, built_from(checkout)), None, checkout)


def test_a_checker_built_from_other_sources_names_the_first_that_differs(checkout, tmp_path):
    path = checker(tmp_path, built_from(checkout))
    (checkout / "core" / "A.lean").write_text("def a := 2\n")
    with pytest.warns(UserWarning, match=r"core/A.lean differs, of 2\); rebuild it"):
        check(path, None, checkout)


@pytest.mark.parametrize(
    ("sources", "code"),
    [("", 0), ("error: unknown flag --sources\n", 2)],
    ids=["no git at its build", "a checker without --sources"],
)
def test_no_answer_says_nothing(checkout, tmp_path, sources, code):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        check(checker(tmp_path, sources, code), None, checkout)
        check(checker(tmp_path, built_from(checkout)), None, None)  # outside a checkout


@needs_repo
def test_the_built_checker_lists_its_sources_and_matches_the_checkout():
    path = str(engine.checker_path())
    listed = subprocess.run([path, "--sources"], capture_output=True, text=True).stdout
    files = {line.partition(" ")[2] for line in listed.splitlines()}
    assert {"Main.lean", "SubstraitCheck.lean", "lean-toolchain"} <= files
    # The packages share the root name `Sverify`: a lookup by it finds the first of them alone.
    for package in ("core", "analysis", "frontend", "engines", "engines/duckdb", "engines/polars"):
        assert any(f.startswith(f"{package}/Sverify/") for f in files), package
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        check(path, None, _checker._REPO_ROOT)


def test_a_checker_borrowed_from_another_worktree_warns(checkout, tmp_path, monkeypatch):
    """The case of #3843: `SVERIFY_CHECKER` names a checker another worktree
    built from other sources; the first `checker_path` call here warns."""
    other = tmp_path / "other"
    other.mkdir()
    (other / "Main.lean").write_text("def main := 0\n")
    (other / "core").mkdir()
    (other / "core" / "A.lean").write_text("def a := 0 -- an older tree\n")
    path = tmp_path / "substrait-check"
    path.write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = --version ]; then echo "substrait-check protocol {engine.PROTOCOL}"; '
        f"else printf '%s' '{built_from(other)}'; fi\n"
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("SVERIFY_CHECKER", str(path))
    monkeypatch.setattr(_checker, "_REPO_ROOT", checkout)
    with pytest.warns(UserWarning, match=r"core/A.lean differs"):
        engine.checker_path()
