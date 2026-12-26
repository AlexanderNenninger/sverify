"""`scripts/release/set_version.py` and the places that carry sverify's version (#1606)."""

from __future__ import annotations

import importlib.util
import re
import shutil
from pathlib import Path

import pytest

from _repo import needs_repo

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "python" / "scripts" / "release" / "set_version.py"


def _script():
    spec = importlib.util.spec_from_file_location("set_version", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _copy(mod, root: Path) -> None:
    """The files `set_version` writes, copied under `root`."""
    for name in (*mod.PINS, mod.LEAN, *mod.MINOR, *mod.ACTION, mod.ACTION_YML):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / name, root / name)


def _versions(root: Path) -> set[str]:
    """Every version string and `sverify…==` pin of the packages' pyprojects."""
    found = set()
    for name in _script().PINS:
        text = (root / name).read_text()
        own = re.search(r'(?m)^version = "([^"]*)"', text)
        assert own is not None
        found.add(own[1])
        found |= set(re.findall(r'"sverify(?:-\w+)?(?:\[\w+\])?==([^"]*)"', text))
    return found


@needs_repo
def test_the_packages_carry_one_version():
    assert len(_versions(REPO)) == 1


@needs_repo
@pytest.mark.parametrize("version", ["0.9.0", "0.10.0.dev0", "1.0.0rc1"])
def test_set_version_moves_every_place_at_once(tmp_path, version):
    mod = _script()
    _copy(mod, tmp_path)
    mod.set_version(version, tmp_path)
    assert _versions(tmp_path) == {version}
    assert mod.versions(tmp_path)[mod.LEAN] == {version}
    assert mod.minor_pins(tmp_path) == dict.fromkeys(mod.MINOR, {mod.minor_range(version)})


@needs_repo
@pytest.mark.parametrize("package", ["polars", "spark", "snowflake", "fabric"])
def test_set_version_moves_the_duckdb_pin_of_an_engine(tmp_path, package):
    """Each engine package pins `sverify-duckdb`, which reads SQL (#3396), and
    Polars's and Spark's `run` extras `sverify-duckdb[run]` (ruling 403, C-3):
    the bump moves them with their `sverify` pin."""
    mod = _script()
    name = f"engines/{package}/pyproject.toml"
    (tmp_path / name).parent.mkdir(parents=True)
    shutil.copy(REPO / name, tmp_path / name)
    text = mod.rewrite((tmp_path / name).read_text(), "9.9.9", mod.PINS[name])
    assert '"sverify-duckdb==9.9.9"' in text
    assert ('"sverify-duckdb[run]==9.9.9"' in text) == (package in ("polars", "spark"))
    assert '"sverify==9.9.9"' in text


@needs_repo
def test_set_version_refuses_what_is_no_version(tmp_path):
    with pytest.raises(SystemExit):
        _script().set_version("main", tmp_path)


@needs_repo
def test_a_missing_version_line_raises_even_under_python_O():
    with pytest.raises(ValueError, match="no version line"):
        _script().rewrite("name = 'x'\n", "1.0.0", [])


@needs_repo
def test_check_passes_on_the_repository():
    assert _script().check() == []


@needs_repo
def test_a_failed_bump_leaves_every_file_as_it_was(tmp_path):
    """A place that fails (here the last action file has no tag) writes nothing."""
    mod = _script()
    _copy(mod, tmp_path)
    broken = tmp_path / mod.ACTION[-1]
    broken.write_text("no tag here\n")
    before = {p: p.read_text() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(ValueError, match="no action tag"):
        mod.set_version("1.0.0", tmp_path)
    assert {p: p.read_text() for p in before} == before


@needs_repo
def test_check_names_a_single_quoted_version_it_cannot_read(tmp_path):
    """TOML allows `version = '9.9.9'`; it is read, and a missing version is named."""
    mod = _script()
    _copy(mod, tmp_path)
    path = tmp_path / "engines" / "polars" / "pyproject.toml"
    path.write_text(re.sub(r'(?m)^version = "([^"]*)"', r"version = '9.9.9'", path.read_text()))
    (expected,) = {v for v in mod.versions(tmp_path)["python/pyproject.toml"] if v[0].isdigit()}
    assert mod.check(root=tmp_path) == [
        f"engines/polars/pyproject.toml: 9.9.9 where {expected} was expected"
    ]
    path.write_text(re.sub(r"(?m)^version = .*\n", "", path.read_text()))
    (problem,) = mod.check(root=tmp_path)
    assert "no version" in problem


@needs_repo
def test_a_pin_in_single_quotes_is_set_and_checked(tmp_path):
    """TOML allows `'sverify[duckdb]==0.9.0'` as well: it is rewritten and checked (#5281)."""
    mod = _script()
    _copy(mod, tmp_path)
    mod.set_version("1.0.0", tmp_path)
    dbt = tmp_path / "dbt" / "pyproject.toml"
    dbt.write_text(dbt.read_text().replace('"sverify[duckdb]==1.0.0"', "'sverify[duckdb]==0.9.0'"))
    assert mod.check(root=tmp_path) == ["dbt/pyproject.toml: 0.9.0 where 1.0.0 was expected"]
    mod.set_version("1.0.1", tmp_path)
    assert mod.check("1.0.1", tmp_path) == []
    assert "'sverify[duckdb]==1.0.1'" in dbt.read_text()


@needs_repo
def test_a_nightly_version_is_set_and_checked(tmp_path):
    """The Wheels workflow's nightly: a dev release with a local part."""
    mod = _script()
    _copy(mod, tmp_path)
    nightly = "0.12.0.dev4321+gabc1234"
    assert mod.check(nightly, tmp_path)
    mod.set_version(nightly, tmp_path)
    assert mod.check(nightly, tmp_path) == []
    assert _versions(tmp_path) == {nightly}


@needs_repo
def test_check_names_a_pin_left_behind(tmp_path):
    mod = _script()
    _copy(mod, tmp_path)
    mod.set_version("1.0.0", tmp_path)
    dbt = tmp_path / "dbt" / "pyproject.toml"
    dbt.write_text(dbt.read_text().replace('"sverify[duckdb]==1.0.0"', '"sverify[duckdb]==0.9.0"'))
    assert mod.check(root=tmp_path) == ["dbt/pyproject.toml: 0.9.0 where 1.0.0 was expected"]


@needs_repo
def test_a_release_moves_the_action_tag_and_a_dev_version_keeps_it(tmp_path):
    """A release names its own tag in every file that names the action
    (#3707); reopening main at a `.dev0` keeps the release's tag, since
    `@main` is no pin."""
    mod = _script()
    _copy(mod, tmp_path)
    mod.set_version("1.0.0", tmp_path)
    assert mod.action_tags(tmp_path) == {name: {"1.0.0"} for name in mod.ACTION}
    assert mod.check("1.0.0", tmp_path) == []
    mod.set_version("1.1.0.dev0", tmp_path)
    assert mod.action_tags(tmp_path) == {name: {"1.0.0"} for name in mod.ACTION}
    assert mod.check("1.1.0.dev0", tmp_path) == []


@needs_repo
def test_check_names_an_action_tag_left_behind(tmp_path):
    mod = _script()
    _copy(mod, tmp_path)
    mod.set_version("1.0.0", tmp_path)
    guide = tmp_path / "docs" / "how-to-command-line.md"
    guide.write_text(guide.read_text().replace("github-action@v1.0.0", "github-action@v0.9.0", 1))
    assert mod.check("1.0.0", tmp_path) == [
        "docs/how-to-command-line.md: 0.9.0 where 1.0.0 was expected"
    ]


@needs_repo
def test_every_file_that_names_the_action_at_a_tag_is_listed():
    """`ACTION` is every tracked file that pins the check action, so a new
    guide or template moves with the release."""
    import subprocess

    out = subprocess.run(
        [
            "git",
            "grep",
            "-l",
            "-E",
            "distribution/github-action@v[0-9]",
            "--",
            ".",
            ":!docs/CHANGELOG.md",
            ":!docs/changelog.d",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert set(out) == set(_script().ACTION)


@needs_repo
@pytest.mark.parametrize(
    ("version", "expected"),
    [
        ("0.12.0.dev0", "0.12.0.dev0,<0.13"),
        ("0.12.0.dev4321+gabc1234", "0.12.0.dev0,<0.13"),
        ("1.0.0rc1", "1.0.0.dev0,<1.1"),
        ("1.9.3", "1.9.0.dev0,<1.10"),
    ],
)
def test_the_minor_pin_admits_the_versions_minor_release(version, expected):
    """A plugin pins the minor release its `PLUGIN_API` comes from, dev
    releases included, so a copy of the template installs beside main."""
    assert _script().minor_range(version) == expected


@needs_repo
def test_check_names_a_minor_pin_left_behind(tmp_path):
    mod = _script()
    _copy(mod, tmp_path)
    mod.set_version("1.1.0.dev0", tmp_path)
    (name,) = mod.MINOR
    path = tmp_path / name
    path.write_text(path.read_text().replace("1.1.0.dev0,<1.2", "1.0.0.dev0,<1.1"))
    assert mod.check(root=tmp_path) == [
        f"{name}: 1.0.0.dev0,<1.1 where 1.1.0.dev0,<1.2 was expected"
    ]


@needs_repo
def test_every_versioned_file_is_listed():
    """Every workspace member's version and every tracked pin of a sverify
    package is in `PINS` or `MINOR`, so `set_version` moves it with the
    release."""
    import subprocess
    import tomllib

    mod = _script()
    members = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["uv"]["workspace"]
    assert {f"{m}/pyproject.toml" for m in members["members"]} == set(mod.PINS)
    pinned = subprocess.run(
        [
            "git",
            "grep",
            "-l",
            "-E",
            r'"sverify(-[a-z]+)?(\[[a-z,]+\])?(==|>=|~=)',
            "--",
            "*pyproject.toml",
        ],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    assert set(pinned) == set(mod.PINS) | set(mod.MINOR)


@needs_repo
def test_the_template_is_built_for_this_plugin_api():
    """The toysql template's `BUILT_FOR` is the `PLUGIN_API` it imports
    under: a bump of the API moves the template too, or its import raises
    for everyone who copies it."""
    from sverify.engines import PLUGIN_API

    init = REPO / "docs/templates/engine/toysql/src/sverify_toysql/__init__.py"
    built_for = re.search(r"(?m)^BUILT_FOR = ([0-9]+)$", init.read_text())
    assert built_for is not None
    assert int(built_for[1]) == PLUGIN_API


@needs_repo
def test_a_release_writes_itself_as_the_actions_default_and_main_keeps_it_empty(tmp_path):
    """At a release tag the action installs that release unless `version:` says
    otherwise; the step that reopens main empties the default again (#4960)."""
    mod = _script()
    _copy(mod, tmp_path)
    mod.set_version("0.12.0", tmp_path)
    assert mod.action_defaults(tmp_path) == {mod.ACTION_YML: {"0.12.0"}}
    assert mod.check("0.12.0", tmp_path) == []
    mod.set_version("0.13.0.dev0", tmp_path)
    assert mod.action_defaults(tmp_path) == {mod.ACTION_YML: {""}}
    assert mod.check("0.13.0.dev0", tmp_path) == []


@needs_repo
def test_check_fails_where_a_releases_action_names_another_version(tmp_path):
    mod = _script()
    _copy(mod, tmp_path)
    mod.set_version("0.12.0", tmp_path)
    yml = tmp_path / mod.ACTION_YML
    yml.write_text(yml.read_text().replace('default: "0.12.0"', 'default: "0.11.0"'))
    (problem,) = mod.check("0.12.0", tmp_path)
    assert mod.ACTION_YML in problem and "0.11.0" in problem
