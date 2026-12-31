"""The engine-plugin tutorial's package, installed and run (#4912).

`docs/build-an-engine-plugin.md` builds the toy package
`docs/templates/engine/toysql/` step by step. Each file it shows is a block
whose first line names the file (`# src/sverify_toysql/dialect.py`, or a
Lean file from the repository's root after `--`), and the lines of such a
block appear in that file, in order. The tutorial's other
Python blocks run as `test_readme.py` runs a page's, with their printed
output checked, where the package is installed: its distribution's metadata and
entry points, made from its `pyproject.toml`, beside a copy of its sources on the
path, as `pip install -e .` lays them out. A new process on the page is a new one
here. The package's own tests run there too. Its manifest is DuckDB's under Toy
SQL's name; the Outside engine workflow runs the tests with the one its Lean build prints.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

from _repo import ROOT, needs_repo
from test_load_manifests import _copy, _sealed
from test_readme import _blocks

PACKAGE = ROOT / "docs" / "templates" / "engine" / "toysql"
PAGE = ROOT / "docs" / "build-an-engine-plugin.md"
TESTS = Path(__file__).resolve().parent

#: A block's first line that names one of the package's files.
FILE = re.compile(r"# ((?:src|tests)/\S+|pyproject\.toml)\n")
#: A Lean block's first line, which names its file from the repository's root.
LEAN_FILE = re.compile(r"-- (docs/\S+\.lean)\n")
#: Where the page has its reader start a new Python process.
NEW_PROCESS = re.compile(r"In a new Python process|Restart Python")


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
    `.dist-info` in `site`, made from its `pyproject.toml`, and a copy of its
    sources, its manifest among them, on the path."""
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
    src = shutil.copytree(PACKAGE / "src", site.parent / "src")
    manifest = _copy("duckdb", project["name"].removeprefix("sverify-"))
    manifest["header"]["versions"] = [project["version"]]
    (src / "sverify_toysql" / "toysql.json").write_text(
        json.dumps(_sealed(manifest)), encoding="utf-8"
    )
    path = [str(site), str(src), str(TESTS), os.environ.get("PYTHONPATH", "")]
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
    """The package's tests, and the page's Python blocks that show no file, in
    order and printing what their comments say, each process of the page in one
    of its own, with the package installed."""
    env = _install(tmp_path / "site")
    tests = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q", str(PACKAGE / "tests")]
    processes = [tests]
    for k, text in enumerate(NEW_PROCESS.split(PAGE.read_text(encoding="utf-8"))):
        blocks = [
            f"```python\n{body}```\n"
            for reason, body in _blocks("python", text)
            if not reason and not FILE.match(body)
        ]
        assert blocks, f"the tutorial's process {k + 1} runs no example"
        examples = tmp_path / f"process{k + 1}.py"
        examples.write_text(
            "from pathlib import Path\n\nfrom test_readme import run_blocks\n\n"
            f"run_blocks(Path({str(PAGE)!r}), {''.join(blocks)!r})\n",
            encoding="utf-8",
        )
        processes.append([sys.executable, str(examples)])
    # The inner pytest uses no plugin: loading none saves a second. CI's options
    # (`--cov`) need plugins, so it takes none of them.
    env |= {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_ADDOPTS": ""}
    env.pop("TOYSQL_TOKEN", None)
    for command in processes:
        done = subprocess.run(
            command, capture_output=True, text=True, cwd=tmp_path, env=env, timeout=600
        )
        assert done.returncode == 0, done.stdout + done.stderr
