"""The protocol check on `substrait-check` (`engine.checker_path`)."""

import json
import re
import stat
import sys
from pathlib import Path

import pytest

from sverify import _checker, engine
from sverify.errors import CheckerVersionError


def fake_checker(tmp_path: Path, output: str) -> str:
    """A checker that prints `output` for `--version`."""
    if sys.platform == "win32":
        pytest.skip("a fake checker is a /bin/sh script, which Windows cannot run")
    path = tmp_path / "substrait-check"
    path.write_text(f"#!/bin/sh\nprintf '%s\\n' '{output}'\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


def test_the_built_checker_speaks_this_protocol() -> None:
    engine.checker_path()


@pytest.mark.parametrize(
    ("output", "message"),
    [
        # A checker from before `--version` reads it as a file name.
        ("", "older than this sverify (it does not report its protocol)"),
        (f"substrait-check protocol {engine.PROTOCOL - 1}", "older than this sverify"),
        (f"substrait-check protocol {engine.PROTOCOL + 1}", "newer than this sverify"),
    ],
)
def test_another_protocol_fails_clearly(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, output: str, message: str
) -> None:
    monkeypatch.setenv("SVERIFY_CHECKER", fake_checker(tmp_path, output))
    with pytest.raises(CheckerVersionError, match=re.escape(message)) as e:
        engine.checker_path()
    if "older" in message:
        assert "lake build substrait-check" in str(e.value)


def test_the_checker_answers_every_key_and_row_sverify_reads() -> None:
    """What the writers read of `--options` (`_checker.OPTIONS_KEYS`, and each
    table's `agg_nulls` row for `keeps_nulls`), against what the checker prints."""
    table = engine.checker_table("--options")
    assert isinstance(table, dict)
    assert set(_checker.OPTIONS_KEYS) <= set(table)
    for name, rows in table["choices"].items():
        assert any(r.get("option") == "agg_nulls" for r in rows), name


def answering_checker(tmp_path: Path, options: dict) -> str:
    """A checker of this protocol whose `--options` prints `options`."""
    if sys.platform == "win32":
        pytest.skip("a fake checker is a /bin/sh script, which Windows cannot run")
    path = tmp_path / "substrait-check"
    path.write_text(
        "#!/bin/sh\n"
        f'if [ "$1" = --version ]; then echo "substrait-check protocol {engine.PROTOCOL}"; '
        f"else printf '%s\\n' '{json.dumps(options)}'; fi\n"
    )
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return str(path)


@pytest.fixture
def fresh_tables():
    _checker._options.cache_clear()
    _checker.keeps_nulls.cache_clear()
    yield
    _checker._options.cache_clear()
    _checker.keeps_nulls.cache_clear()


@pytest.mark.usefixtures("fresh_tables")
def test_an_answer_without_a_key_sverify_reads_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SVERIFY_CHECKER", answering_checker(tmp_path, {"choices": {}}))
    with pytest.raises(CheckerVersionError, match="has no observations, options, profiles"):
        _checker.keeps_nulls("duckdb", "first")


@pytest.mark.usefixtures("fresh_tables")
def test_a_table_without_its_agg_nulls_row_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A checker older than the `agg_nulls` rows: the writer would read its
    DuckDB `first` as skipping NULLs and write a mask DuckDB keeps (#3843)."""
    options = {
        "choices": {"duckdb": [{"option": "overflow", "group": None}]},
        "observations": {},
        "options": [],
        "profiles": {},
    }
    monkeypatch.setenv("SVERIFY_CHECKER", answering_checker(tmp_path, options))
    with pytest.raises(CheckerVersionError, match="its duckdb table has no agg_nulls row"):
        _checker.keeps_nulls("duckdb", "first")
    assert not _checker.keeps_nulls("an-engine-from-outside", "first")
