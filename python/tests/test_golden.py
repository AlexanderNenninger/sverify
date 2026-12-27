"""The checker's golden tests (#3388): `substrait-check`'s output and exit
code on every plan in `tests/fixtures/`, every `--contract` request in
`tests/contracts/` (#1088, answered through `--serve` as sverify asks), the
generated lowering tables (#241, #271) and the lift table (#268, #866), each
against its `.expected` file. `SVERIFY_UPDATE_SNAPSHOTS=1` re-records them
(`snapshot`, `tests/_suite.py`)."""

from __future__ import annotations

import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from _repo import ROOT, needs_repo
from sverify._checker import checker_path

pytestmark = needs_repo

TESTS = ROOT / "tests"


def _names(folder: str) -> list[str]:
    return sorted(p.stem for p in (TESTS / folder).glob("*.json"))


@pytest.mark.parametrize("folder", ["fixtures", "contracts"])
def test_every_expected_file_has_its_input(folder: str) -> None:
    """Removing an input must remove its `.expected` file, not only its test."""
    expected = {p.stem for p in (TESTS / folder).glob("*.expected")}
    assert expected == set(_names(folder))


def _answer(args: list[str], stdin: bytes | None = None) -> str:
    """What the checker prints, stderr with stdout, and then its exit code, run
    from the repository's root as the files name their paths."""
    out = subprocess.run(
        [str(checker_path()), *args],
        cwd=ROOT,
        input=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        check=False,
    )
    return f"{out.stdout.decode()}[exit {out.returncode}]\n"


@pytest.mark.parametrize("name", _names("fixtures"))
def test_a_plan(name: str, snapshot: Callable[[Path, str], None]) -> None:
    got = _answer([f"tests/fixtures/{name}.json"])
    snapshot(TESTS / "fixtures" / f"{name}.expected", got)


@pytest.mark.parametrize("name", _names("contracts"))
def test_a_contract_request(name: str, snapshot: Callable[[Path, str], None]) -> None:
    request = (TESTS / "contracts" / f"{name}.json").read_bytes()
    got = _answer(["--serve"], f"--contract {len(request)}\n".encode() + request)
    snapshot(TESTS / "contracts" / f"{name}.expected", got)


@pytest.mark.parametrize(
    ("name", "flag"),
    [
        ("duckdb", "--lowering-coverage-duckdb"),
        ("polars", "--lowering-coverage-polars"),
        ("spark", "--lowering-coverage-spark"),
        ("lift", "--lift-table"),
    ],
)
def test_a_generated_table(name: str, flag: str, snapshot: Callable[[Path, str], None]) -> None:
    snapshot(TESTS / "lowering" / f"{name}.expected", _answer([flag]))
