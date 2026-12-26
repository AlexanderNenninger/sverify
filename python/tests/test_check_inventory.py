"""`scripts/release/check_inventory.py`: a publisher refuses a release missing a file (#4257)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from _repo import ROOT, needs_repo

pytestmark = needs_repo

SCRIPT = ROOT / "python" / "scripts" / "release" / "check_inventory.py"


@pytest.fixture(scope="module")
def inventory():
    spec = importlib.util.spec_from_file_location("check_inventory", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_missing_platform_wheel_is_reported(inventory, tmp_path: Path):
    for name in (
        "sverify-1-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "sverify-1-py3-none-macosx_11_0_arm64.whl",
        "sverify-1.tar.gz",
    ):
        (tmp_path / name).touch()
    assert inventory.missing("1", tmp_path, ["core"]) == ["sverify-1-*manylinux*aarch64*.whl"]
    (tmp_path / "sverify-1-py3-none-manylinux2014_aarch64.manylinux_2_17_aarch64.whl").touch()
    assert inventory.missing("1", tmp_path, ["core"]) == []
    assert inventory.missing("1", tmp_path, ["polars"]) == [
        "sverify_polars-1-*.whl",
        "sverify_polars-1.tar.gz",
    ]


def test_a_file_no_package_of_the_release_names_is_reported(inventory, tmp_path: Path):
    """The publisher uploads every wheel and sdist of its directory (#6098)."""
    for name in (
        "sverify_snowflake-1-py3-none-manylinux2014_x86_64.manylinux_2_17_x86_64.whl",
        "sverify_snowflake-1-py3-none-manylinux2014_aarch64.manylinux_2_17_aarch64.whl",
        "sverify_snowflake-1-py3-none-macosx_11_0_arm64.whl",
        "notes.txt",
    ):
        (tmp_path / name).touch()
    assert inventory.missing("1", tmp_path, ["snowflake"]) == []
    assert inventory.unexpected("1", tmp_path, ["snowflake"]) == []  # not a distribution file
    (tmp_path / "sverify_snowflake-1.tar.gz").touch()  # Snowflake has no sdist
    (tmp_path / "sverify_snowflake-0.9-py3-none-any.whl").touch()  # another version
    assert inventory.unexpected("1", tmp_path, ["snowflake"]) == [
        "sverify_snowflake-0.9-py3-none-any.whl",
        "sverify_snowflake-1.tar.gz",
    ]
    with pytest.raises(SystemExit, match="no package of this release has"):
        inventory.main(["1", str(tmp_path), "snowflake"])
