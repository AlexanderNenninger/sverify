"""The engine-plugin tutorial's package, installed and run (#4912).

`docs/build-an-engine-plugin.md` builds the toy package
`docs/templates/engine/toysql/` step by step. Each file it shows is a block
whose first line names the file (`# src/sverify_toysql/dialect.py`, or a
Lean file from the repository's root after `--`), and the lines of such a
block appear in that file, in order. The tutorial's other
Python blocks run as `test_readme.py` runs a page's, with their printed
output checked, in one process where the package is installed: its
distribution's metadata and entry points, made from its `pyproject.toml`,
beside its sources on the path, as `pip install -e .` lays them out. The
package's own tests run there too, but for those that need Toy SQL's checker,
which only the Outside engine workflow builds.
"""

import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

from _repo import ROOT, needs_repo
from test_readme import _blocks

PACKAGE = ROOT / "docs" / "templates" / "engine" / "toysql"
PAGE = ROOT / "docs" / "build-an-engine-plugin.md"
TESTS = Path(__file__).resolve().parent

#: A block's first line that names one of the package's files.
FILE = re.compile(r"# ((?:src|tests)/\S+|pyproject\.toml)\n")
#: A Lean block's first line, which names its file from the repository's root.
LEAN_FILE = re.compile(r"-- (docs/\S+\.lean)\n")


def shown_files(text: str) -> list[tuple[Path, str]]:
    """The blocks of the page that show a file: (its path, the block's body)."""
    return [
        (PACKAGE / m.group(1), body[m.end() :])
        for lang in ("python", "toml")
        for _, body in _blocks(lang, text)
        if (m := FILE.match(body))
    ] + [
        (ROOT / m.group(1), body[m.end() :])
        for _, body in _blocks("lean", text)
        if (m := LEAN_FILE.match(body))
    ]


def _install(site: Path) -> dict[str, str]:
    """The environment of a process with the package installed: its
    `.dist-info` in `site`, made from its `pyproject.toml`, and its sources
    on the path."""
    project = tomllib.loads((PACKAGE / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    info = site / f"{project['name'].replace('-', '_')}-{project['version']}.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text(
        f"Metadata-Version: 2.1\nName: {project['name']}\nVersion: {project['version']}\n",
        encoding="utf-8",
    )
    (info / "entry_points.txt").write_text(
        "".join(
            f"[{group}]\n" + "".join(f"{k} = {v}\n" for k, v in points.items())
            for group, points in project["entry-points"].items()
        ),
        encoding="utf-8",
    )
    path = [str(site), str(PACKAGE / "src"), str(TESTS), os.environ.get("PYTHONPATH", "")]
    return {
        **os.environ,
        "PYTHONPATH": os.pathsep.join(p for p in path if p),
    }


@needs_repo
def test_the_tutorial_shows_the_package_s_files() -> None:
    """Each block that names a file shows lines of it, in order: the
    package's files, and Toy SQL's Lean side on the explanation page."""
    shown = [
        shown
        for page in (PAGE, ROOT / "docs/engine-profiles.md")
        for shown in shown_files(page.read_text(encoding="utf-8"))
    ]
    assert {path for path, _ in shown} >= {
        PACKAGE / "pyproject.toml",
        PACKAGE / "src/sverify_toysql/__init__.py",
        PACKAGE / "src/sverify_toysql/dialect.py",
        PACKAGE / "src/sverify_toysql/runner.py",
        ROOT / "docs/templates/engine/SubstraitCheckExamples/ToyEngine.lean",
    }
    for path, body in shown:
        lines = iter(path.read_text(encoding="utf-8").splitlines())
        missing = [line for line in body.splitlines() if line.strip() and line not in lines]
        assert not missing, f"{path}: the tutorial shows lines it lacks, or out of order: {missing}"


@needs_repo
def test_the_installed_package_and_the_tutorial_run(tmp_path: Path) -> None:
    """The package's tests, and the page's Python blocks that show no file,
    in order and printing what their comments say, in one process with the
    package installed."""
    text = PAGE.read_text(encoding="utf-8")
    runs = "".join(
        f"```python\n{body}```\n"
        for reason, body in _blocks("python", text)
        if not reason and not FILE.match(body)
    )
    assert runs, "the tutorial runs no example"
    (tmp_path / "pytest.ini").write_text("[pytest]\n", encoding="utf-8")
    (tmp_path / "test_the_tutorial.py").write_text(
        # The examples run with the record the reader has before the step that adds
        # the profile: from there on Toy SQL needs its checker.
        "from dataclasses import replace\nfrom pathlib import Path\n\n"
        "import sverify_toysql\nfrom sverify import _plugins\n"
        "from test_readme import run_blocks\n\n\n"
        "def test_the_tutorial_s_examples_run(monkeypatch):\n"
        "    record = replace(sverify_toysql.PLUGIN, profile=None)\n"
        "    monkeypatch.setattr(sverify_toysql, 'PLUGIN', record)\n"
        "    _plugins._changed()\n"
        f"    run_blocks(Path({str(PAGE)!r}), {runs!r})\n",
        encoding="utf-8",
    )
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-c",
            str(tmp_path / "pytest.ini"),
            "-p",
            "no:cacheprovider",
            "-q",
            str(PACKAGE / "tests"),
            str(tmp_path / "test_the_tutorial.py"),
        ],  # fmt: skip
        capture_output=True,
        text=True,
        cwd=tmp_path,
        # The tests use no pytest plugin: loading none saves a second. CI's
        # options (`--cov`) need plugins, so the inner run takes none of them.
        env={
            **_install(tmp_path / "site"),
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PYTEST_ADDOPTS": "",
        },
        timeout=600,
    )
    assert done.returncode == 0, done.stdout + done.stderr
